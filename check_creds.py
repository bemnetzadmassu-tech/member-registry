import sqlite3
c = sqlite3.connect("data/members.db")
row = c.execute("SELECT name FROM sqlite_master WHERE name = ?",
                ("member_credentials",)).fetchone()
print("Table exists:", row)
if row:
    for col in c.execute("PRAGMA table_info(member_credentials)").fetchall():
        print(col)
    print("Row count:",
          c.execute("SELECT COUNT(*) FROM member_credentials").fetchone()[0])
c.close()
