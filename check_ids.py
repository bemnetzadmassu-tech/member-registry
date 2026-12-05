import sqlite3
c = sqlite3.connect("data/members.db")
total = c.execute("SELECT COUNT(*) FROM Members").fetchone()[0]
with_id = c.execute(
    "SELECT COUNT(*) FROM Members WHERE TRIM(COALESCE(IDNumber,'')) <> ''"
).fetchone()[0]
print(f"Members with IDNumber: {with_id} / {total}")
for r in c.execute(
    "SELECT MemberID, IDNumber FROM Members "
    "WHERE TRIM(COALESCE(IDNumber,'')) <> '' LIMIT 5"
):
    print(r)
