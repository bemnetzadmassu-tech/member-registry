import sqlite3
c = sqlite3.connect("data/members.db")

# Check current state
cols = c.execute("PRAGMA foreign_key_list(member_credentials)").fetchall()
print("Current FKs:", cols)

# Rebuild without the FK
c.executescript("""
    BEGIN;
    CREATE TABLE member_credentials_new (
        MemberID      TEXT PRIMARY KEY,
        PasswordHash  TEXT NOT NULL,
        Salt          TEXT NOT NULL,
        Iterations    INTEGER NOT NULL,
        CreatedAt     TEXT NOT NULL,
        LastLoginAt   TEXT,
        FailedCount   INTEGER NOT NULL DEFAULT 0,
        LockedUntil   TEXT,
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

print("FKs after rebuild:", c.execute("PRAGMA foreign_key_list(member_credentials)").fetchall())
c.close()
print("Done")
