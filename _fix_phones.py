import re
import sqlite3
from collections import Counter

DB = "data/members.db"
PLACEHOLDER = "0000000000"

# ---- phone normalization ----

def extract_first_valid(raw):
    """
    Pull the first valid Ethiopian mobile number out of a field that may
    contain multiple numbers (concatenated, comma-separated, space-separated,
    or with garbage). Returns the normalized +251XXXXXXXXX number,
    or None if no valid number is found.
    """
    if raw is None:
        return None
    s = str(raw).strip()
    if not s:
        return None
    # Strip everything except digits and the leading + if present
    # But keep concatenation semantics: multiple runs of 9-12 digits.
    # Strategy: find all 9-13 digit runs and test each as a phone.
    digits_only = re.sub(r"[^\d]", "", s)
    if not digits_only:
        return None
    # Try the whole thing first (already one clean number)
    candidates = [digits_only]
    # Also try sliding windows — in case the field has extra digits glued on
    for start in range(len(digits_only)):
        for length in (9, 10, 12, 13):
            chunk = digits_only[start:start+length]
            if len(chunk) == length:
                candidates.append(chunk)
    for chunk in candidates:
        normalized = _normalize_one(chunk)
        if normalized:
            return normalized
    return None


def _normalize_one(digits):
    """
    Given a digits-only string, return +251XXXXXXXXX if it's a valid
    Ethiopian mobile, else None.
    Rules accepted:
      - 09XXXXXXXX  (10 digits, starts with 09)
      - 9XXXXXXXX   (9 digits,  starts with 9)
      - 2519XXXXXXXX (12 digits, starts with 2519)
    Output is always +251 + 9 digits (13 chars total counting +).
    """
    if not digits:
        return None
    if digits.startswith("251") and len(digits) == 12 and digits[3] == "9":
        core = digits[3:]
        return "+251" + core if len(core) == 9 else None
    if digits.startswith("0") and len(digits) == 10 and digits[1] == "9":
        core = digits[1:]
        return "+251" + core if len(core) == 9 else None
    if digits.startswith("9") and len(digits) == 9:
        return "+251" + digits
    return None


def classify(raw):
    """
    Return (bucket, normalized_value, note) for the audit.
    Buckets:
      - "already_plus251"   -> already correct
      - "zero_nine"         -> 09XXXXXXXX, will be normalized
      - "nine_only"         -> 9XXXXXXXX, will be normalized
      - "placeholder"       -> 09, +251 alone, empty, "0", "00", etc.
      - "multi"             -> contains multiple valid numbers
      - "invalid"           -> none of the above (garbage, too short, etc.)
    """
    if raw is None:
        return ("placeholder", PLACEHOLDER, "empty")
    s = str(raw).strip()
    if not s:
        return ("placeholder", PLACEHOLDER, "empty")
    # Check placeholder patterns BEFORE general parse
    digits = re.sub(r"[^\d]", "", s)
    if digits in ("", "0", "00", "09", "251", "00251", "2519"):
        return ("placeholder", PLACEHOLDER, f"placeholder ({s!r})")
    # Count how many valid numbers are in the raw string
    first = extract_first_valid(s)
    # Try to count multiple
    multi_runs = re.findall(r"\d{9,13}", digits)
    valid_runs = [n for n in multi_runs if _normalize_one(n)]
    if len(valid_runs) > 1:
        return ("multi", first, f"multiple numbers in {s!r} -> keeping first")
    if first is None:
        return ("invalid", s, "no valid number found — keeping original")
    if s.startswith("+251") and len(digits) == 12:
        return ("already_plus251", first, "already +251")
    if s.startswith("09") and len(digits) == 10:
        return ("zero_nine", first, "09… format")
    if s.startswith("9") and len(digits) == 9:
        return ("nine_only", first, "9… format (missing leading 0)")
    return ("other", first, "normalized")


# ---- run the audit ----

c = sqlite3.connect(DB)
c.row_factory = sqlite3.Row

rows = c.execute(
    "SELECT MemberID, FullName, ContactNumber FROM Members ORDER BY MemberID"
).fetchall()

buckets = Counter()
examples = {}
plan = []

for r in rows:
    bucket, new_val, note = classify(r["ContactNumber"])
    buckets[bucket] += 1
    examples.setdefault(bucket, []).append(
        (r["MemberID"], r["ContactNumber"], new_val, note)
    )
    plan.append((r["MemberID"], r["ContactNumber"], new_val, bucket, note))

print(f"Total members: {len(rows)}")
print()
print("Audit breakdown:")
for b, n in buckets.most_common():
    print(f"  {b:20s} {n:3d}  members")
print()

for b in ("already_plus251", "zero_nine", "nine_only", "multi", "invalid", "other"):
    if b in examples:
        print(f"Examples of {b}:")
        for mid, old, new, note in examples[b][:5]:
            print(f"  {mid}: {old!r} -> {new!r}    ({note})")
        if len(examples[b]) > 5:
            print(f"  … and {len(examples[b]) - 5} more")
        print()

# ---- confirm before writing ----

print("Proceed with update? (yes/no)")
confirm = input().strip().lower()
if confirm != "yes":
    print("Aborted. No changes made.")
    c.close()
    raise SystemExit(0)

# ---- apply ----

updated = 0
unchanged = 0
for mid, old, new, bucket, note in plan:
    if str(old if old is not None else "") == str(new):
        unchanged += 1
        continue
    c.execute(
        "UPDATE Members SET ContactNumber = ? WHERE MemberID = ?",
        (new, mid),
    )
    updated += 1

c.commit()

print()
print(f"Updated: {updated} rows")
print(f"Unchanged: {unchanged} rows")

# ---- verify ----

final = Counter()
for r in c.execute("SELECT ContactNumber FROM Members").fetchall():
    v = r["ContactNumber"]
    if v == PLACEHOLDER:
        final["placeholder"] += 1
    elif v and v.startswith("+251") and len(v) == 13:
        final["+251…"] += 1
    elif not v:
        final["empty"] += 1
    else:
        final["other"] += 1

print()
print("Final state:")
for b, n in final.most_common():
    print(f"  {b:20s} {n:3d}  members")

# ---- integrity ----

print()
print("Integrity:", c.execute("PRAGMA integrity_check").fetchone()[0])

# ---- save the "invalid" list for staff ----

invalid = [
    (mid, old)
    for mid, old, new, bucket, note in plan
    if bucket == "invalid"
]
if invalid:
    with open("phone_cleanup_todo.txt", "w", encoding="utf-8") as f:
        f.write("Members with unparseable phone numbers (manual fix needed):\n\n")
        for mid, old in invalid:
            f.write(f"{mid}\t{old!r}\n")
    print()
    print(f"Wrote {len(invalid)} unparseable phones to phone_cleanup_todo.txt")

c.close()
