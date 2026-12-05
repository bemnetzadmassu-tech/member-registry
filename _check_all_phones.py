import sqlite3
c = sqlite3.connect("data/members.db")
nulls = c.execute("SELECT COUNT(*) FROM Members WHERE ContactNumber IS NULL").fetchone()[0]
empties = c.execute("SELECT COUNT(*) FROM Members WHERE ContactNumber = ''").fetchone()[0]
placeholders = c.execute("SELECT COUNT(*) FROM Members WHERE ContactNumber = '0000000000'").fetchone()[0]
plus251 = c.execute("SELECT COUNT(*) FROM Members WHERE ContactNumber LIKE '+251%'").fetchone()[0]
other = c.execute(
    "SELECT COUNT(*) FROM Members "
    "WHERE ContactNumber IS NOT NULL "
    "AND ContactNumber <> '' "
    "AND ContactNumber <> '0000000000' "
    "AND ContactNumber NOT LIKE '+251%'"
).fetchone()[0]
print(f"NULL:          {nulls}")
print(f"empty string:  {empties}")
print(f"placeholder:   {placeholders}")
print(f"+251...:       {plus251}")
print(f"other:         {other}")
print(f"TOTAL:         {nulls + empties + placeholders + plus251 + other}")
