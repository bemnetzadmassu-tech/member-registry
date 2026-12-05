import sqlite3, sys

DB = "data/members.db"
c = sqlite3.connect(DB)
c.row_factory = sqlite3.Row

print("Before:", c.execute("PRAGMA foreign_key_list(member_credentials)").fetchall())

# Make sure FirstLoginUsed column exists before we copy
cols = [r["name"] for r in c.execute("PRAGMA table_info(member_credentials)").fetchall()]
if "FirstLoginUsed" not in cols:
    c.execute("ALTER TABLE member_credentials ADD COLUMN FirstLoginUsed INTEGER NOT NULL DEFAULT 0")

c.executescript("""
    BEGIN;
    CREATE TABLE member_credentials_new (
        MemberID       TEXT PRIMARY KEY,
        PasswordHash   TEXT NOT NULL,
        Salt           TEXT NOT NULL,
        Iterations     INTEGER NOT NULL,
        CreatedAt      TEXT NOT NULL,
        LastLoginAt    TEXT,
        FailedCount    INTEGER NOT NULL DEFAULT 0,
        LockedUntil    TEXT,
        FirstLoginUsed INTEGER NOT NULL DEFAULT 0
    );
    INSERT INTO member_credentials_new
        (MemberID, PasswordHash, Salt, Iterations, CreatedAt,
         LastLoginAt, FailedCount, LockedUntil, FirstLoginUsed)
    SELECT MemberID, PasswordHash, Salt, Iterations, CreatedAt,
           LastLoginAt, FailedCount, LockedUntil, FirstLoginUsed
    FROM member_credentials;
    DROP TABLE member_credentials;
    ALTER TABLE member_credentials_new RENAME TO member_credentials;
    COMMIT;
""")

print("After: ", c.execute("PRAGMA foreign_key_list(member_credentials)").fetchall())
print("Columns:", [r["name"] for r in c.execute("PRAGMA table_info(member_credentials)").fetchall()])
print("Integrity:", c.execute("PRAGMA integrity_check").fetchone()[0])
c.close()
print("Done")
