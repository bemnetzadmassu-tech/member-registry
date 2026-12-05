import sqlite3
c = sqlite3.connect("data/members.db")
print("Existing credential rows:")
for r in c.execute(
    "SELECT MemberID, "
    "       LENGTH(PasswordHash) AS hash_len, "
    "       Iterations, "
    "       CreatedAt, "
    "       LastLoginAt, "
    "       FailedCount, "
    "       LockedUntil, "
    "       FirstLoginUsed "
    "FROM member_credentials "
    "ORDER BY CreatedAt"
):
    print(f"  {r[0]}  hash_len={r[1]:3d}  iter={r[2]:7d}  "
          f"created={r[3]}  last_login={r[4]}  "
          f"failed={r[5]}  locked={r[6]}  first_used={r[7]}")
c.close()
