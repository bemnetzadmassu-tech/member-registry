import sqlite3
c = sqlite3.connect("data/members.db")
print("=== Members with valid +251 phones ===")
for r in c.execute(
    "SELECT MemberID, ContactNumber FROM Members "
    "WHERE ContactNumber LIKE '+251%' LIMIT 5"
):
    print(" ", r)
print()
print("=== Members with placeholder ===")
for r in c.execute(
    "SELECT MemberID, ContactNumber FROM Members "
    "WHERE ContactNumber = '0000000000' LIMIT 5"
):
    print(" ", r)
print()
print("Total placeholders:", c.execute(
    "SELECT COUNT(*) FROM Members WHERE ContactNumber = '0000000000'"
).fetchone()[0])
