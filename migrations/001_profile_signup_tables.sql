CREATE TABLE IF NOT EXISTS member_credentials (
    MemberID TEXT PRIMARY KEY,
    PasswordHash TEXT NOT NULL,
    Salt TEXT NOT NULL,
    Iterations INTEGER NOT NULL,
    CreatedAt TEXT NOT NULL,
    LastLoginAt TEXT,
    FailedCount INTEGER NOT NULL DEFAULT 0,
    LockedUntil TEXT,
    FirstLoginUsed INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS signup_requests (
    RequestID INTEGER PRIMARY KEY AUTOINCREMENT,
    FullName TEXT NOT NULL,
    Gender TEXT,
    Age INTEGER,
    ContactNumber TEXT,
    Email TEXT,
    CurrentAddress TEXT,
    CurrentKefleKetema TEXT,
    CurrentWoreda INTEGER,
    CurrentHouseNo TEXT,
    OccupationType TEXT,
    EducationStatus TEXT,
    Notes TEXT,
    Status TEXT NOT NULL DEFAULT 'pending',
    InviteToken TEXT,
    InvitedBy TEXT,
    SubmittedAt TEXT NOT NULL,
    ReviewedAt TEXT,
    ReviewedBy TEXT,
    CreatedMemberID TEXT,
    RejectReason TEXT
);

CREATE INDEX IF NOT EXISTS idx_signup_status
ON signup_requests (Status, SubmittedAt);
