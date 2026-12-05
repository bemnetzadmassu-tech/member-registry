import sqlite3
c = sqlite3.connect("data/members.db")
rows = c.execute(
    "SELECT MemberID, FullName, ContactNumber "
    "FROM Members "
    "WHERE ContactNumber IS NOT NULL "
    "  AND ContactNumber <> '' "
    "  AND ContactNumber <> '0000000000' "
    "  AND ContactNumber NOT LIKE '+251%'"
).fetchall()
print(f"Found {len(rows)} members with 'other' phone values:")
for r in rows:
    print(f"  {r[0]}  {r[1][:30]:30s}  {r[2]!r}")
