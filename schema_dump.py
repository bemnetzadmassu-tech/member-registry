import sqlite3
c = sqlite3.connect("data/members.db")
for name, sql in c.execute(
    "SELECT name, sql FROM sqlite_master "
    "WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
):
    print(f"--- {name} ---")
    print(sql)
    print()
