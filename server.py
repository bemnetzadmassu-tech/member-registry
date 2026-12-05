import csv
import hashlib
import hmac
import io
import json
import os
import re
import secrets
import sqlite3
import threading
import time
import webbrowser

from contextlib import contextmanager
from datetime import datetime, timedelta
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from urllib.parse import urlparse, parse_qs, unquote


ROOT = os.path.dirname(os.path.abspath(__file__))
DB = os.path.join(ROOT, "data", "members.db")
PUBLIC = os.path.join(ROOT, "public")
BACKUP_DIR = os.path.join(ROOT, "backups")

HOST = "127.0.0.1"
PORT = int(os.environ.get("PORT", "8000"))

MAX_BODY_SIZE = 5 * 1024 * 1024
MAX_CSV_ROWS = 50000
MAX_CSV_COLUMNS = 100

MEMBER_TABLE = "Members"
ADMIN_TOKEN = os.environ.get("ADMIN_TOKEN", "change-me-admin-token")

PROFILE_SECRET = os.environ.get("PROFILE_SECRET", ADMIN_TOKEN)
PROFILE_TOKEN_TTL_HOURS = int(os.environ.get("PROFILE_TOKEN_TTL_HOURS", "72"))
SESSION_TOKEN_TTL_HOURS = int(os.environ.get("SESSION_TOKEN_TTL_HOURS", "12"))
PASSWORD_MIN_LENGTH = 8
PASSWORD_PBKDF2_ITERATIONS = 600_000
LOGIN_MAX_FAILED = 5
LOGIN_LOCKOUT_MINUTES = 15
USERNAME_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{2,29}$")

SIGNUP_TOKEN_TTL_HOURS = int(os.environ.get("SIGNUP_TOKEN_TTL_HOURS", "72"))
SIGNUP_FIELDS = {
    "FullName", "Gender", "Age", "ContactNumber", "Email",
    "CurrentAddress", "CurrentKefleKetema", "CurrentWoreda",
    "CurrentHouseNo", "OccupationType", "EducationStatus", "Notes",
}
SIGNUP_STATUS_PENDING = "pending"
SIGNUP_STATUS_APPROVED = "approved"
SIGNUP_STATUS_REJECTED = "rejected"
SIGNUP_INTEGER_FIELDS = {"Age", "CurrentWoreda"}
SIGNUP_MAX_LENGTH = 500

RELATED = {
    "Spouses": "MemberID",
    "Children": "MemberID",
    "CoreFamily": "MemberID",
    "MemberSiblings": "MemberID",
    "Siblings": "MemberID",
    "SpouseSiblings": "MemberID",
}
JOINED_FAMILY_TABLES = {
    "CoreFamilySpouse": "SpouseID",
    "SpouseSibling": "SpouseID",
}
PROTECTED_TABLES = {
    "Members", "Members_new", "Spouses", "Children", "CoreFamily",
    "MemberSiblings", "Siblings", "SpouseSiblings",
    "CoreFamilySpouse", "SpouseSibling",
}

DECEASED_STATUS_COLUMN = "DeceasedStatus"
DECEASED_STATUS_DEFAULT = "በሕወት ያሉ"
DECEASED_STATUS_VALUES = {"በሕወት ያሉ", "በሕወት ያሌሉ"}

MEMBER_STATUS_COLUMN = "MemberStatus"
MEMBER_STATUS_ACTIVE = "ንቁ"
MEMBER_STATUS_ARCHIVED = "ተቀምጧል"
MEMBER_STATUS_VALUES = {MEMBER_STATUS_ACTIVE, MEMBER_STATUS_ARCHIVED}
MEMBER_STATUS_DEFAULT = MEMBER_STATUS_ACTIVE

MEMBER_EDITABLE_FIELDS = {
    "ContactNumber", "Email", "Lives", "CurrentKefleKetema",
    "CurrentWoreda", "CurrentHouseNo", "CurrentAddress",
    "CondominiumAddress", "AbroadAddress", "AbroadCity",
    "AbroadContactNumber", "OccupationType", "EducationStatus",
}
MEMBER_INTEGER_FIELDS = {
    "Age", "PreviousKebele", "PreviousWoreda",
    "CurrentWoreda", "AbroadContactNumber",
}
FIELD_MAX_LENGTH = 200
ETHIOPIAN_PHONE_RE = re.compile(r"^(?:\+251|0)9\d{8}$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


@contextmanager
def conn():
    if not os.path.isfile(DB):
        raise FileNotFoundError("Database file does not exist.")
    connection = sqlite3.connect(DB, timeout=30)
    connection.row_factory = sqlite3.Row
    try:
        connection.execute("PRAGMA foreign_keys=ON")
        connection.execute("PRAGMA busy_timeout=30000")
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def normalize_username(value):
    if not isinstance(value, str):
        raise ValueError("Username is required.")
    username = value.strip().lower()
    if not USERNAME_RE.fullmatch(username):
        raise ValueError(
            "Username must be 3-30 characters using letters, numbers, "
            "periods, underscores, or hyphens."
        )
    return username


def username_is_unavailable(connection, username, member_id):
    owner = connection.execute(
        "SELECT MemberID FROM member_usernames WHERE Username = ?",
        (username,),
    ).fetchone()
    if owner and owner["MemberID"] != member_id:
        return True
    member = connection.execute(
        "SELECT MemberID FROM Members WHERE LOWER(MemberID) = ?",
        (username,),
    ).fetchone()
    return bool(member and member["MemberID"] != member_id)


def ensure_member_usernames_table():
    with conn() as c:
        c.execute("""
            CREATE TABLE IF NOT EXISTS member_usernames (
                Username  TEXT PRIMARY KEY,
                MemberID  TEXT NOT NULL UNIQUE,
                CreatedAt TEXT NOT NULL
            )
        """)


def ensure_credentials_table():
    with conn() as c:
        c.execute("""
            CREATE TABLE IF NOT EXISTS member_credentials (
                MemberID      TEXT PRIMARY KEY,
                PasswordHash  TEXT NOT NULL,
                Salt          TEXT NOT NULL,
                Iterations    INTEGER NOT NULL,
                CreatedAt     TEXT NOT NULL,
                LastLoginAt   TEXT,
                FailedCount   INTEGER NOT NULL DEFAULT 0,
                LockedUntil   TEXT,
                FirstLoginUsed INTEGER NOT NULL DEFAULT 0
            )
        """)
        cols = [r["name"] for r in c.execute(
            "PRAGMA table_info(member_credentials)"
        ).fetchall()]
        if "FirstLoginUsed" not in cols:
            c.execute(
                "ALTER TABLE member_credentials "
                "ADD COLUMN FirstLoginUsed INTEGER NOT NULL DEFAULT 0"
            )
    ensure_member_usernames_table()


def ensure_signup_tables():
    with conn() as c:
        c.execute("""
            CREATE TABLE IF NOT EXISTS signup_requests (
                RequestID       INTEGER PRIMARY KEY AUTOINCREMENT,
                FullName        TEXT NOT NULL,
                Gender          TEXT,
                Age             INTEGER,
                ContactNumber   TEXT,
                Email           TEXT,
                CurrentAddress  TEXT,
                CurrentKefleKetema TEXT,
                CurrentWoreda   INTEGER,
                CurrentHouseNo  TEXT,
                OccupationType  TEXT,
                EducationStatus TEXT,
                Notes           TEXT,
                Status          TEXT NOT NULL DEFAULT 'pending',
                InviteToken     TEXT,
                InvitedBy       TEXT,
                SubmittedAt     TEXT NOT NULL,
                ReviewedAt      TEXT,
                ReviewedBy      TEXT,
                CreatedMemberID TEXT,
                RejectReason    TEXT
            )
        """)
        c.execute("""
            CREATE INDEX IF NOT EXISTS idx_signup_status
            ON signup_requests (Status, SubmittedAt)
        """)


def qid(value):
    if not isinstance(value, str):
        raise ValueError("Invalid database identifier.")
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_ ]*", value):
        raise ValueError("Invalid database identifier.")
    return '"' + value.replace('"', '""') + '"'


def tables():
    with conn() as c:
        rows = c.execute("""
            SELECT name FROM sqlite_master
            WHERE type='table' AND name NOT LIKE 'sqlite_%'
            ORDER BY name
        """).fetchall()
        return [r["name"] for r in rows]


def columns(table):
    if table not in tables():
        raise ValueError("Table not found.")
    with conn() as c:
        return [dict(row) for row in c.execute(f"PRAGMA table_info({qid(table)})")]


def primary_key_of(table_columns):
    for c in table_columns:
        if c.get("pk"):
            return c["name"]
    return table_columns[0]["name"] if table_columns else ""


def table_count(table):
    if table not in tables():
        raise ValueError("Table not found.")
    with conn() as c:
        return c.execute(f"SELECT COUNT(*) FROM {qid(table)}").fetchone()[0]


def row_dict(row):
    return dict(row)


def member_columns():
    return [x["name"] for x in columns(MEMBER_TABLE)]


def normalize_status_value(value, allowed, default):
    if value is None:
        return default
    if not isinstance(value, str):
        return default
    v = value.strip()
    return v if v in allowed else default


def validate_deceased_status(data):
    if DECEASED_STATUS_COLUMN in data:
        data[DECEASED_STATUS_COLUMN] = normalize_status_value(
            data[DECEASED_STATUS_COLUMN],
            DECEASED_STATUS_VALUES,
            DECEASED_STATUS_DEFAULT,
        )
    return data


def validate_member_status(data):
    if MEMBER_STATUS_COLUMN in data:
        data[MEMBER_STATUS_COLUMN] = normalize_status_value(
            data[MEMBER_STATUS_COLUMN],
            MEMBER_STATUS_VALUES,
            MEMBER_STATUS_DEFAULT,
        )
    return data


def validate_status_columns(data):
    return validate_member_status(validate_deceased_status(data))


def normalize_deceased_status_row(row):
    if row and DECEASED_STATUS_COLUMN in row:
        row[DECEASED_STATUS_COLUMN] = normalize_status_value(
            row[DECEASED_STATUS_COLUMN],
            DECEASED_STATUS_VALUES,
            DECEASED_STATUS_DEFAULT,
        )
    return row


def normalize_member_status_row(row):
    if row and MEMBER_STATUS_COLUMN in row:
        row[MEMBER_STATUS_COLUMN] = normalize_status_value(
            row[MEMBER_STATUS_COLUMN],
            MEMBER_STATUS_VALUES,
            MEMBER_STATUS_DEFAULT,
        )
    return row


def normalize_row(row):
    return normalize_member_status_row(normalize_deceased_status_row(row))


def validate_data(data):
    if not isinstance(data, dict):
        raise ValueError("Expected a JSON object.")
    for key, value in data.items():
        if not isinstance(key, str):
            raise ValueError("Invalid field name.")
        if isinstance(value, (dict, list)):
            raise ValueError(f"Invalid value for field: {key}")
    return data


def parse_integer(value, default, minimum, maximum):
    try:
        result = int(value)
    except (ValueError, TypeError):
        result = default
    return min(max(result, minimum), maximum)


def is_admin(handler):
    token = handler.headers.get("X-Admin-Token", "")
    return bool(ADMIN_TOKEN) and hmac.compare_digest(token, ADMIN_TOKEN)


def normalize_phone(value):
    if not value:
        return ""
    digits = re.sub(r"\D", "", str(value))
    if digits.startswith("251"):
        digits = digits[3:]
    if digits.startswith("0"):
        digits = digits[1:]
    return digits


def _profile_sign(member_id, expires):
    payload = f"{member_id}.{expires}".encode("utf-8")
    return hmac.new(PROFILE_SECRET.encode("utf-8"), payload, hashlib.sha256).hexdigest()


def sign_profile_token(member_id):
    expires = int(time.time()) + PROFILE_TOKEN_TTL_HOURS * 3600
    return f"{member_id}.{expires}.{_profile_sign(member_id, expires)}"


def verify_profile_token(token):
    if not isinstance(token, str) or token.count(".") != 2:
        return None
    member_id, expires_str, sig = token.split(".")
    try:
        expires = int(expires_str)
    except ValueError:
        return None
    if expires < int(time.time()):
        return None
    expected = _profile_sign(member_id, expires)
    return member_id if hmac.compare_digest(sig, expected) else None


def _session_sign(member_id, expires):
    payload = f"session.{member_id}.{expires}".encode("utf-8")
    return hmac.new(PROFILE_SECRET.encode("utf-8"), payload, hashlib.sha256).hexdigest()


def sign_session_token(member_id):
    expires = int(time.time()) + SESSION_TOKEN_TTL_HOURS * 3600
    return f"{member_id}.{expires}.{_session_sign(member_id, expires)}"


def verify_session_token(token):
    if not isinstance(token, str) or token.count(".") != 2:
        return None
    member_id, expires_str, sig = token.split(".")
    try:
        expires = int(expires_str)
    except ValueError:
        return None
    if expires < int(time.time()):
        return None
    expected = _session_sign(member_id, expires)
    return member_id if hmac.compare_digest(sig, expected) else None


def _signup_sign(expires, invited_by, hint):
    payload = f"signup.{expires}.{invited_by}.{hint}".encode("utf-8")
    return hmac.new(PROFILE_SECRET.encode("utf-8"), payload, hashlib.sha256).hexdigest()


def sign_signup_token(invited_by, hint=""):
    expires = int(time.time()) + SIGNUP_TOKEN_TTL_HOURS * 3600
    return f"{expires}.{invited_by}.{hint}.{_signup_sign(expires, invited_by, hint)}"


def verify_signup_token(token):
    if not isinstance(token, str):
        return None
    parts = token.split(".", 3)
    if len(parts) != 4:
        return None
    expires_str, invited_by, hint, sig = parts
    try:
        expires = int(expires_str)
    except ValueError:
        return None
    if expires < int(time.time()):
        return None
    expected = _signup_sign(expires, invited_by, hint)
    if not hmac.compare_digest(sig, expected):
        return None
    return {"expires": expires, "invitedBy": invited_by, "hint": hint}


def _setup_sign(member_id, expires):
    payload = f"setup.{member_id}.{expires}".encode("utf-8")
    return hmac.new(PROFILE_SECRET.encode("utf-8"), payload, hashlib.sha256).hexdigest()


def sign_setup_token(member_id):
    expires = int(time.time()) + PROFILE_TOKEN_TTL_HOURS * 3600
    return f"{member_id}.{expires}.{_setup_sign(member_id, expires)}"


def verify_setup_token(token):
    if not isinstance(token, str) or token.count(".") != 2:
        return None
    member_id, expires_str, sig = token.split(".")
    try:
        expires = int(expires_str)
    except ValueError:
        return None
    if expires < int(time.time()):
        return None
    expected = _setup_sign(member_id, expires)
    return member_id if hmac.compare_digest(sig, expected) else None


def _first_login_sign(member_id, expires):
    payload = f"firstlogin.{member_id}.{expires}".encode("utf-8")
    return hmac.new(PROFILE_SECRET.encode("utf-8"), payload, hashlib.sha256).hexdigest()


def sign_first_login_token(member_id):
    expires = int(time.time()) + 300
    return f"{member_id}.{expires}.{_first_login_sign(member_id, expires)}"


def verify_first_login_token(token):
    if not isinstance(token, str) or token.count(".") != 2:
        return None
    member_id, expires_str, sig = token.split(".")
    try:
        expires = int(expires_str)
    except ValueError:
        return None
    if expires < int(time.time()):
        return None
    expected = _first_login_sign(member_id, expires)
    return member_id if hmac.compare_digest(sig, expected) else None


def resolve_profile_identity(handler):
    parsed = urlparse(handler.path)
    query = parse_qs(parsed.query)
    if is_admin(handler):
        member_id = query.get("member", [""])[0].strip()
        if member_id:
            return member_id, "admin"
    token = query.get("token", [""])[0].strip()
    if token:
        mid = verify_profile_token(token)
        if mid:
            return mid, "token"
    for part in handler.headers.get("Cookie", "").split(";"):
        k, _, v = part.strip().partition("=")
        if k == "profile_session" and v:
            mid = verify_session_token(v)
            if mid:
                return mid, "cookie"
    return None, None


def validate_profile_field(name, value):
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError(f"{name} must be text.")
    v = value.strip()
    if not v:
        return None
    if len(v) > FIELD_MAX_LENGTH:
        raise ValueError(f"{name} is too long (max {FIELD_MAX_LENGTH}).")
    if name in MEMBER_INTEGER_FIELDS:
        if not re.fullmatch(r"\d+", v):
            raise ValueError(f"{name} must contain digits only.")
        return int(v)
    if name == "ContactNumber" and not ETHIOPIAN_PHONE_RE.fullmatch(v):
        raise ValueError(
            "ContactNumber must be an Ethiopian mobile number "
            "(e.g. 0912345678 or +251912345678)."
        )
    if name == "Email" and not EMAIL_RE.fullmatch(v):
        raise ValueError("Email is not a valid email address.")
    return v


def sanitize_profile_payload(data):
    if not isinstance(data, dict):
        raise ValueError("Expected a JSON object.")
    cleaned = {}
    for key, raw in data.items():
        if key not in MEMBER_EDITABLE_FIELDS:
            continue
        cleaned[key] = validate_profile_field(key, raw)
    if not cleaned:
        raise ValueError("No editable fields were supplied.")
    return cleaned


def validate_signup_field(name, value):
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError(f"{name} must be text.")
    v = value.strip()
    if not v:
        return None
    if len(v) > SIGNUP_MAX_LENGTH:
        raise ValueError(f"{name} is too long (max {SIGNUP_MAX_LENGTH}).")
    if name in SIGNUP_INTEGER_FIELDS:
        if not re.fullmatch(r"\d+", v):
            raise ValueError(f"{name} must be digits only.")
        return int(v)
    if name == "ContactNumber" and not ETHIOPIAN_PHONE_RE.fullmatch(v):
        raise ValueError(
            "ContactNumber must be an Ethiopian mobile number "
            "(e.g. 0912345678 or +251912345678)."
        )
    if name == "Email" and not EMAIL_RE.fullmatch(v):
        raise ValueError("Email is not a valid email address.")
    if name == "Gender" and v not in ("ወንድ", "ሴት"):
        raise ValueError("Gender must be 'ወንድ' or 'ሴት'.")
    return v


def sanitize_signup_payload(data):
    if not isinstance(data, dict):
        raise ValueError("Expected a JSON object.")
    cleaned = {}
    for key, raw in data.items():
        if key not in SIGNUP_FIELDS:
            continue
        cleaned[key] = validate_signup_field(key, raw)
    if not cleaned.get("FullName"):
        raise ValueError("FullName is required.")
    return cleaned


def next_member_id():
    with conn() as c:
        rows = c.execute(
            "SELECT MemberID FROM Members WHERE MemberID LIKE 'BU-%'"
        ).fetchall()
    max_n = 0
    for r in rows:
        try:
            n = int(r["MemberID"].split("-", 1)[1])
            max_n = max(max_n, n)
        except (ValueError, IndexError):
            continue
    return f"BU-{max_n + 1:03d}"


def hash_password(password, salt=None, iterations=None):
    if salt is None:
        salt = secrets.token_hex(16)
    if iterations is None:
        iterations = PASSWORD_PBKDF2_ITERATIONS
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), bytes.fromhex(salt), iterations
    )
    return digest.hex(), salt, iterations


def verify_password(password, stored_hash, stored_salt, stored_iterations):
    candidate, _, _ = hash_password(password, stored_salt, stored_iterations)
    return hmac.compare_digest(candidate, stored_hash)


class Handler(SimpleHTTPRequestHandler):

    protocol_version = "HTTP/1.1"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=PUBLIC, **kwargs)

    def end_headers(self):
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "same-origin")
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def guess_type(self, path):
        base = super().guess_type(path)
        ext = os.path.splitext(str(path))[1].lower()
        if ext in (".html", ".htm", ".js", ".mjs", ".css", ".json",
                   ".txt", ".svg", ".xml"):
            if "charset" not in base:
                base = f"{base}; charset=utf-8"
        return base

    def send_json(self, obj, status=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def send_error_json(self, message, status):
        return self.send_json({"ok": False, "error": message}, status)

    def log_exception(self):
        import traceback
        traceback.print_exc()

    def body(self):
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            raise ValueError("Invalid request size.")
        if length < 0 or length > MAX_BODY_SIZE:
            raise ValueError("Request body is too large.")
        raw = self.rfile.read(length) if length else b""
        content_type = self.headers.get("Content-Type", "").lower()
        if "application/json" in content_type:
            try:
                data = json.loads(raw.decode("utf-8-sig") or "{}")
            except (UnicodeDecodeError, json.JSONDecodeError):
                raise ValueError("Invalid JSON request.")
            return validate_data(data)
        return raw

    # ---------------- GET ----------------

    def do_GET(self):
        parsed = urlparse(self.path)
        path = unquote(parsed.path)
        query = parse_qs(parsed.query)
        try:
            if path == "/api/health":
                with conn() as c:
                    check = c.execute("PRAGMA integrity_check").fetchone()[0]
                return self.send_json({
                    "ok": check == "ok",
                    "database": os.path.isfile(DB),
                    "integrity": check,
                    "time": datetime.now().isoformat(),
                })

            if path == "/api/admin/status":
                return self.send_json({"admin": is_admin(self)})

            if path == "/api/profile":
                return self.profile_get()

            if path == "/api/profile/setup/verify":
                return self.profile_setup_verify_get()

            if path == "/api/signup":
                return self.signup_list_get()

            if path == "/api/stats":
                names = member_columns()
                with conn() as c:
                    total = c.execute('SELECT COUNT(*) FROM "Members"').fetchone()[0]
                    male = female = 0
                    gender_other = total
                    if "Gender" in names:
                        male = c.execute(
                            "SELECT COUNT(*) FROM Members "
                            "WHERE TRIM(COALESCE(Gender, '')) IN ('Male', 'ወንድ')"
                        ).fetchone()[0]
                        female = c.execute(
                            "SELECT COUNT(*) FROM Members "
                            "WHERE TRIM(COALESCE(Gender, '')) IN ('Female', 'ሴት')"
                        ).fetchone()[0]
                        gender_other = max(0, total - male - female)
                    deceased_status_breakdown = []
                    if "DeceasedStatus" in names:
                        deceased_status_breakdown = [
                            {"status": r["status"], "count": r["count"]}
                            for r in c.execute("""
                                SELECT
                                    CASE
                                        WHEN TRIM(COALESCE(DeceasedStatus, '')) = 'በሕወት ያሌሉ'
                                            THEN 'በሕወት ያሌሉ'
                                        ELSE 'በሕወት ያሉ'
                                    END AS status,
                                    COUNT(*) AS count
                                FROM Members
                                GROUP BY status
                                ORDER BY count DESC
                            """).fetchall()
                        ]
                    archived = 0
                    if "MemberStatus" in names:
                        archived = c.execute(
                            "SELECT COUNT(*) FROM Members "
                            "WHERE TRIM(COALESCE(MemberStatus, '')) = ?",
                            (MEMBER_STATUS_ARCHIVED,),
                        ).fetchone()[0]
                return self.send_json({
                    "total": total,
                    "male": male,
                    "female": female,
                    "gender_other": gender_other,
                    "archived": archived,
                    "active": max(0, total - archived),
                    "deceased_status_breakdown": deceased_status_breakdown,
                    "member_status_values": {
                        "active": MEMBER_STATUS_ACTIVE,
                        "archived": MEMBER_STATUS_ARCHIVED,
                    },
                    "deceased_status_values": {
                        "alive": DECEASED_STATUS_DEFAULT,
                        "deceased": "በሕወት ያሌሉ",
                    },
                    "tables": len(tables()),
                })

            if path == "/api/tables":
                result = []
                for table in tables():
                    result.append({
                        "name": table,
                        "count": table_count(table),
                        "columns": len(columns(table)),
                    })
                return self.send_json({"tables": result})

            if path == "/api/table":
                table = query.get("name", [""])[0]
                if table not in tables():
                    return self.send_error_json("Table not found.", 404)
                limit = parse_integer(query.get("limit", ["100"])[0], 100, 1, 500)
                offset = parse_integer(query.get("offset", ["0"])[0], 0, 0, 100000000)
                search = query.get("search", [""])[0].strip()
                cols = columns(table)
                names = [x["name"] for x in cols]
                pk = primary_key_of(cols)
                sql = f"SELECT * FROM {qid(table)}"
                params = []
                if search and names:
                    sql += " WHERE " + " OR ".join(
                        f"CAST({qid(n)} AS TEXT) LIKE ?" for n in names
                    )
                    params = [f"%{search}%"] * len(names)
                sql += " LIMIT ? OFFSET ?"
                params.extend([limit, offset])
                with conn() as c:
                    rows = [normalize_row(row_dict(r)) for r in c.execute(sql, params)]
                    total = c.execute(
                        f"SELECT COUNT(*) FROM {qid(table)}"
                    ).fetchone()[0]
                return self.send_json({
                    "table": table,
                    "columns": cols,
                    "primary_key": pk,
                    "rows": rows,
                    "count": total,
                    "limit": limit,
                    "offset": offset,
                })

            if path == "/api/members":
                names = member_columns()
                search = query.get("search", [""])[0].strip()
                gender = query.get("gender", ["all"])[0].lower()
                status = query.get("status", ["all"])[0].lower()
                if status not in ("all", "active", "archived"):
                    status = "all"
                limit = parse_integer(query.get("limit", ["50"])[0], 50, 1, 200)
                offset = parse_integer(query.get("offset", ["0"])[0], 0, 0, 100000000)
                conditions, params = [], []
                if search:
                    searchable = [
                        n for n in ("MemberID", "FullName", "ContactNumber", "Email")
                        if n in names
                    ]
                    if searchable:
                        conditions.append(
                            "(" + " OR ".join(
                                f"CAST({qid(n)} AS TEXT) LIKE ?" for n in searchable
                            ) + ")"
                        )
                        params.extend([f"%{search}%"] * len(searchable))
                if gender == "male" and "Gender" in names:
                    conditions.append("Gender IN ('Male', 'ወንድ')")
                elif gender == "female" and "Gender" in names:
                    conditions.append("Gender IN ('Female', 'ሴት')")
                if "MemberStatus" in names:
                    if status == "active":
                        conditions.append(
                            f"TRIM(COALESCE(MemberStatus, '')) <> '{MEMBER_STATUS_ARCHIVED}'"
                        )
                    elif status == "archived":
                        conditions.append(
                            f"TRIM(COALESCE(MemberStatus, '')) = '{MEMBER_STATUS_ARCHIVED}'"
                        )
                where = (" WHERE " + " AND ".join(conditions)) if conditions else ""
                with conn() as c:
                    total = c.execute(
                        f"SELECT COUNT(*) FROM Members{where}", params
                    ).fetchone()[0]
                    order = "MemberID" if "MemberID" in names else names[0]
                    rows = [
                        normalize_row(row_dict(r))
                        for r in c.execute(
                            f"""
                            SELECT * FROM Members {where}
                            ORDER BY {qid(order)}
                            LIMIT ? OFFSET ?
                            """,
                            params + [limit, offset],
                        )
                    ]
                return self.send_json({
                    "rows": rows,
                    "total": total,
                    "columns": columns("Members"),
                    "limit": limit,
                    "offset": offset,
                    "status": status,
                })

            if path.startswith("/api/members/"):
                member_id = path.split("/api/members/", 1)[1]
                if not member_id:
                    return self.send_error_json("Member ID is required.", 400)
                with conn() as c:
                    member = c.execute(
                        "SELECT * FROM Members WHERE MemberID = ?", (member_id,)
                    ).fetchone()
                    if not member:
                        return self.send_error_json("Member not found.", 404)
                    related = {}
                    existing = tables()
                    for table, fk in RELATED.items():
                        if table not in existing:
                            continue
                        field_names = [i["name"] for i in columns(table)]
                        if fk not in field_names:
                            continue
                        related[table] = [
                            normalize_row(row_dict(r))
                            for r in c.execute(
                                f"SELECT * FROM {qid(table)} WHERE {qid(fk)} = ?",
                                (member_id,),
                            )
                        ]
                    for table, spouse_key in JOINED_FAMILY_TABLES.items():
                        if table not in existing:
                            continue
                        if spouse_key not in [i["name"] for i in columns(table)]:
                            continue
                        if "Spouses" not in existing:
                            continue
                        if "SpouseID" not in [i["name"] for i in columns("Spouses")]:
                            continue
                        related[table] = [
                            normalize_row(row_dict(r))
                            for r in c.execute(
                                f"""
                                SELECT family.*
                                FROM {qid(table)} AS family
                                INNER JOIN Spouses AS spouse
                                    ON family.{qid(spouse_key)} = spouse.SpouseID
                                WHERE spouse.MemberID = ?
                                """,
                                (member_id,),
                            )
                        ]
                return self.send_json({
                    "member": normalize_row(row_dict(member)),
                    "related": related,
                })

            return super().do_GET()
        except ValueError as error:
            return self.send_error_json(str(error), 400)
        except Exception:
            self.log_exception()
            return self.send_error_json("An internal server error occurred.", 500)

    # ---------------- PROFILE GET HELPERS ----------------

    def profile_get(self):
        member_id, mode = resolve_profile_identity(self)
        if not member_id:
            return self.send_error_json("Profile authentication required.", 401)
        ensure_credentials_table()
        with conn() as c:
            row = c.execute(
                "SELECT * FROM Members WHERE MemberID = ?", (member_id,)
            ).fetchone()
            username_row = c.execute(
                "SELECT Username FROM member_usernames WHERE MemberID = ?",
                (member_id,),
            ).fetchone()
        if not row:
            return self.send_error_json("Member not found.", 404)
        member = normalize_row(row_dict(row))
        return self.send_json({
            "ok": True,
            "mode": mode,
            "member": member,
            "username": username_row["Username"] if username_row else "",
            "editable_fields": sorted(MEMBER_EDITABLE_FIELDS),
            "read_only_fields": sorted(
                set(member.keys()) - MEMBER_EDITABLE_FIELDS
            ),
        })

    def profile_setup_verify_get(self):
        query = parse_qs(urlparse(self.path).query)
        token = query.get("token", [""])[0].strip()
        if not token:
            return self.send_error_json("Setup token is required.", 400)
        member_id = verify_setup_token(token)
        if not member_id:
            return self.send_error_json(
                "This setup link is invalid or has expired. "
                "Ask the registry office for a new one.",
                401,
            )
        ensure_credentials_table()
        with conn() as c:
            cred = c.execute(
                "SELECT FirstLoginUsed FROM member_credentials WHERE MemberID = ?",
                (member_id,),
            ).fetchone()
            if cred and cred["FirstLoginUsed"]:
                return self.send_error_json(
                    "This setup link has already been used. "
                    "Use the regular password login instead.",
                    409,
                )
            member = c.execute(
                "SELECT FullName FROM Members WHERE MemberID = ?",
                (member_id,),
            ).fetchone()
            if not member:
                return self.send_error_json("Member not found.", 404)
        return self.send_json({
            "ok": True,
            "memberId": member_id,
            "fullName": member["FullName"],
        })

    # ---------------- POST ----------------

    def do_POST(self):
        path = urlparse(self.path).path
        try:
            if path == "/api/admin/login":
                data = self.body() or {}
                token = str(data.get("token", ""))
                if ADMIN_TOKEN and hmac.compare_digest(token, ADMIN_TOKEN):
                    return self.send_json({"ok": True, "admin": True})
                return self.send_error_json("Invalid admin token.", 401)

            if path == "/api/profile/login":
                return self.profile_login_post()

            if path == "/api/profile/logout":
                return self.profile_logout_post()

            if path == "/api/profile/password":
                return self.profile_password_post()

            if path == "/api/profile/link":
                return self.profile_link_post()

            if path == "/api/profile/setup":
                return self.profile_setup_password_post()

            if path == "/api/profile/setup/regenerate":
                return self.profile_setup_regenerate_post()

            if path == "/api/profile/self-activate":
                return self.profile_self_activate_post()

            if path == "/api/profile/self-activate/complete":
                return self.profile_self_activate_complete_post()

            if path == "/api/signup":
                return self.signup_create_post()

            if path == "/api/signup/invite":
                return self.signup_invite_post()

            if path.startswith("/api/signup/") and path.endswith("/approve"):
                return self.signup_approve_post()

            if path.startswith("/api/signup/") and path.endswith("/reject"):
                return self.signup_reject_post()

            if path.startswith("/api/signup/") and path.endswith("/reopen"):
                return self.signup_reopen_post()

            if path == "/api/members":
                data = validate_status_columns(self.body())
                names = member_columns()
                member_id = str(data.get("MemberID", "")).strip()
                full_name = data.get("FullName")
                if not member_id:
                    return self.send_error_json("MemberID is required.", 400)
                if not isinstance(full_name, str) or not full_name.strip():
                    return self.send_error_json("FullName is required.", 400)
                if MEMBER_STATUS_COLUMN not in data:
                    data[MEMBER_STATUS_COLUMN] = MEMBER_STATUS_DEFAULT
                if DECEASED_STATUS_COLUMN not in data:
                    data[DECEASED_STATUS_COLUMN] = DECEASED_STATUS_DEFAULT
                fields = [
                    n for n in names if n in data and n != "MemberID"
                ]
                values = [data[n] for n in fields]
                field_sql = ", ".join(qid(n) for n in ["MemberID"] + fields)
                placeholders = ", ".join("?" for _ in range(len(fields) + 1))
                with conn() as c:
                    c.execute(
                        f"INSERT INTO Members ({field_sql}) VALUES ({placeholders})",
                        [member_id] + values,
                    )
                return self.send_json({"ok": True, "memberId": member_id}, 201)

            if path == "/api/import/csv":
                data = self.body()
                csv_text = data.get("csv")
                requested_name = data.get("table", "ImportedData")
                if not isinstance(csv_text, str):
                    return self.send_error_json("CSV content is required.", 400)
                name = re.sub(r"[^A-Za-z0-9_]+", "_", str(requested_name).strip())[:60]
                if not name:
                    name = "ImportedData"
                if not re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", name):
                    return self.send_error_json("Invalid table name.", 400)
                reader = csv.reader(io.StringIO(csv_text.lstrip("\ufeff")))
                try:
                    headers = next(reader)
                except StopIteration:
                    return self.send_error_json("CSV file is empty.", 400)
                headers = [h.strip() for h in headers]
                if not headers or any(not h for h in headers):
                    return self.send_error_json(
                        "CSV contains empty column names.", 400
                    )
                if len(headers) > MAX_CSV_COLUMNS:
                    return self.send_error_json("Too many CSV columns.", 400)
                if len(set(headers)) != len(headers):
                    return self.send_error_json("Duplicate CSV column names.", 400)
                for header in headers:
                    try:
                        qid(header)
                    except ValueError:
                        return self.send_error_json(
                            "CSV contains an invalid column name.", 400
                        )
                deceased_idx = headers.index(DECEASED_STATUS_COLUMN) if DECEASED_STATUS_COLUMN in headers else None
                member_idx = headers.index(MEMBER_STATUS_COLUMN) if MEMBER_STATUS_COLUMN in headers else None
                rows = []
                for row in reader:
                    if len(row) != len(headers):
                        return self.send_error_json(
                            "CSV contains rows with inconsistent column counts.", 400
                        )
                    if deceased_idx is not None:
                        row[deceased_idx] = normalize_status_value(
                            row[deceased_idx], DECEASED_STATUS_VALUES,
                            DECEASED_STATUS_DEFAULT,
                        )
                    if member_idx is not None:
                        row[member_idx] = normalize_status_value(
                            row[member_idx], MEMBER_STATUS_VALUES,
                            MEMBER_STATUS_DEFAULT,
                        )
                    rows.append(row)
                    if len(rows) > MAX_CSV_ROWS:
                        return self.send_error_json(
                            "CSV exceeds the maximum row limit.", 400
                        )
                with conn() as c:
                    if c.execute(
                        "SELECT name FROM sqlite_master "
                        "WHERE type = 'table' AND lower(name) = lower(?)",
                        (name,),
                    ).fetchone():
                        return self.send_error_json(
                            "A table with this name already exists.", 409
                        )
                    definitions = ", ".join(f"{qid(h)} TEXT" for h in headers)
                    c.execute(f"CREATE TABLE {qid(name)} ({definitions})")
                    placeholders = ", ".join("?" for _ in headers)
                    c.executemany(
                        f"""
                        INSERT INTO {qid(name)}
                        ({", ".join(qid(h) for h in headers)})
                        VALUES ({placeholders})
                        """,
                        rows,
                    )
                return self.send_json({
                    "ok": True, "table": name, "rowsInserted": len(rows)
                })

            if path == "/api/backup":
                os.makedirs(BACKUP_DIR, exist_ok=True)
                timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
                filename = f"members-backup-{timestamp}.db"
                target = os.path.join(BACKUP_DIR, filename)
                with conn() as source:
                    destination = sqlite3.connect(target)
                    try:
                        source.backup(destination)
                        result = destination.execute(
                            "PRAGMA integrity_check"
                        ).fetchone()[0]
                        if result != "ok":
                            raise RuntimeError(
                                "Backup integrity verification failed."
                            )
                    finally:
                        destination.close()
                return self.send_json({
                    "ok": True,
                    "file": "backups/" + filename,
                    "integrity": "ok",
                })

            if path.startswith("/api/table/"):
                if not is_admin(self):
                    return self.send_error_json("Admin token required.", 401)
                parts = path.split("/")
                if len(parts) != 4:
                    return self.send_error_json("Invalid table insert URL.", 400)
                table = unquote(parts[3])
                if table not in tables():
                    return self.send_error_json("Table not found.", 404)
                if table in PROTECTED_TABLES:
                    return self.send_error_json(
                        "This table is protected. Use the Members API instead.",
                        403,
                    )
                data = validate_status_columns(self.body())
                if not isinstance(data, dict) or not data:
                    return self.send_error_json(
                        "Expected a JSON object with at least one field.", 400
                    )
                table_cols = [i["name"] for i in columns(table)]
                fields = [n for n in table_cols if n in data]
                if not fields:
                    return self.send_error_json("No valid fields supplied.", 400)
                placeholders = ", ".join("?" for _ in fields)
                field_sql = ", ".join(qid(n) for n in fields)
                values = [data[n] for n in fields]
                with conn() as c:
                    c.execute(
                        f"INSERT INTO {qid(table)} ({field_sql}) VALUES ({placeholders})",
                        values,
                    )
                return self.send_json({"ok": True, "table": table}, 201)

            return self.send_error_json("Endpoint not found.", 404)
        except ValueError as error:
            return self.send_error_json(str(error), 400)
        except sqlite3.IntegrityError:
            return self.send_error_json(
                "The database rejected this operation. "
                "Check for duplicate IDs or invalid relationships.",
                409,
            )
        except Exception:
            self.log_exception()
            return self.send_error_json("An internal server error occurred.", 500)

    # ---------------- PROFILE POST HELPERS ----------------

    def profile_link_post(self):
        if not is_admin(self):
            return self.send_error_json("Admin token required.", 401)
        data = self.body() or {}
        member_id = str(data.get("memberId", "")).strip()
        if not member_id:
            return self.send_error_json("memberId is required.", 400)
        with conn() as c:
            exists = c.execute(
                "SELECT 1 FROM Members WHERE MemberID = ?", (member_id,)
            ).fetchone()
        if not exists:
            return self.send_error_json("Member not found.", 404)
        token = sign_profile_token(member_id)
        url = f"/profile.html?token={token}"
        expires_at = time.strftime(
            "%Y-%m-%dT%H:%M:%S",
            time.localtime(time.time() + PROFILE_TOKEN_TTL_HOURS * 3600),
        )
        return self.send_json({
            "ok": True,
            "memberId": member_id,
            "url": url,
            "token": token,
            "expiresAt": expires_at,
            "ttlHours": PROFILE_TOKEN_TTL_HOURS,
        })

    def profile_login_post(self):
        data = self.body() or {}
        login_name = str(
            data.get("username") or data.get("memberId") or ""
        ).strip()
        password = data.get("password", "")
        if not login_name or not isinstance(password, str) or not password:
            return self.send_error_json(
                "Username and password are required.", 400
            )
        ensure_credentials_table()
        with conn() as c:
            username_row = c.execute(
                "SELECT MemberID FROM member_usernames WHERE Username = ?",
                (login_name.lower(),),
            ).fetchone()
            if username_row:
                member_id = username_row["MemberID"]
            else:
                claimed_account = c.execute(
                    "SELECT 1 FROM member_usernames WHERE MemberID = ?",
                    (login_name,),
                ).fetchone()
                if claimed_account:
                    return self.send_error_json("Invalid credentials.", 401)
                member_id = login_name
            if not c.execute(
                "SELECT 1 FROM Members WHERE MemberID = ?", (member_id,)
            ).fetchone():
                return self.send_error_json("Invalid credentials.", 401)
            row = c.execute(
                "SELECT * FROM member_credentials WHERE MemberID = ?",
                (member_id,),
            ).fetchone()
            if not row:
                return self.send_error_json("Invalid credentials.", 401)
            if row["LockedUntil"]:
                try:
                    lu = datetime.fromisoformat(row["LockedUntil"])
                    if datetime.now() < lu:
                        minutes = max(
                            1,
                            int((lu - datetime.now()).total_seconds() // 60) + 1,
                        )
                        return self.send_error_json(
                            f"Too many failed attempts. "
                            f"Try again in {minutes} minute(s).",
                            429,
                        )
                except ValueError:
                    pass
            if not verify_password(
                password, row["PasswordHash"], row["Salt"], row["Iterations"]
            ):
                failed = row["FailedCount"] + 1
                if failed >= LOGIN_MAX_FAILED:
                    locked_until = (
                        datetime.now() + timedelta(minutes=LOGIN_LOCKOUT_MINUTES)
                    ).isoformat(timespec="seconds")
                    c.execute(
                        "UPDATE member_credentials "
                        "SET FailedCount = ?, LockedUntil = ? WHERE MemberID = ?",
                        (failed, locked_until, member_id),
                    )
                else:
                    c.execute(
                        "UPDATE member_credentials "
                        "SET FailedCount = ? WHERE MemberID = ?",
                        (failed, member_id),
                    )
                return self.send_error_json("Invalid credentials.", 401)
            c.execute(
                "UPDATE member_credentials "
                "SET FailedCount = 0, LockedUntil = NULL, LastLoginAt = ? "
                "WHERE MemberID = ?",
                (datetime.now().isoformat(timespec="seconds"), member_id),
            )
        token = sign_session_token(member_id)
        body = json.dumps({"ok": True, "memberId": member_id}).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header(
            "Set-Cookie",
            f"profile_session={token}; Path=/; "
            f"Max-Age={SESSION_TOKEN_TTL_HOURS * 3600}; "
            f"HttpOnly; SameSite=Strict",
        )
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def profile_logout_post(self):
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header(
            "Set-Cookie",
            "profile_session=; Path=/; Max-Age=0; HttpOnly; SameSite=Strict",
        )
        body = b'{"ok":true}'
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def profile_password_post(self):
        data = self.body() or {}
        new_password = data.get("password", "")
        if is_admin(self):
            member_id = str(data.get("memberId", "")).strip()
            if not member_id:
                return self.send_error_json("memberId is required.", 400)
            if not new_password:
                new_password = secrets.token_urlsafe(9)
            if not isinstance(new_password, str) or len(new_password) < PASSWORD_MIN_LENGTH:
                return self.send_error_json(
                    f"Password must be at least {PASSWORD_MIN_LENGTH} characters.",
                    400,
                )
            with conn() as c:
                if not c.execute(
                    "SELECT 1 FROM Members WHERE MemberID = ?", (member_id,)
                ).fetchone():
                    return self.send_error_json("Member not found.", 404)
                pwd_hash, salt, iterations = hash_password(new_password)
                c.execute("""
                    INSERT INTO member_credentials
                        (MemberID, PasswordHash, Salt, Iterations, CreatedAt,
                         FailedCount, LockedUntil, FirstLoginUsed)
                    VALUES (?, ?, ?, ?, ?, 0, NULL, 1)
                    ON CONFLICT(MemberID) DO UPDATE SET
                        PasswordHash   = excluded.PasswordHash,
                        Salt           = excluded.Salt,
                        Iterations     = excluded.Iterations,
                        CreatedAt      = excluded.CreatedAt,
                        FailedCount    = 0,
                        LockedUntil    = NULL,
                        FirstLoginUsed = 1
                """, (
                    member_id, pwd_hash, salt, iterations,
                    datetime.now().isoformat(timespec="seconds"),
                ))
            return self.send_json({
                "ok": True,
                "memberId": member_id,
                "password": new_password,
            })
        member_id, mode = resolve_profile_identity(self)
        if not member_id or mode != "cookie":
            return self.send_error_json("Authentication required.", 401)
        current = data.get("currentPassword", "")
        if not isinstance(new_password, str) or len(new_password) < PASSWORD_MIN_LENGTH:
            return self.send_error_json(
                f"New password must be at least {PASSWORD_MIN_LENGTH} characters.",
                400,
            )
        with conn() as c:
            row = c.execute(
                "SELECT * FROM member_credentials WHERE MemberID = ?",
                (member_id,),
            ).fetchone()
            if not row:
                return self.send_error_json(
                    "No password set for this account.", 409
                )
            if not verify_password(
                current, row["PasswordHash"], row["Salt"], row["Iterations"]
            ):
                return self.send_error_json(
                    "Current password is incorrect.", 401
                )
            pwd_hash, salt, iterations = hash_password(new_password)
            c.execute(
                "UPDATE member_credentials "
                "SET PasswordHash = ?, Salt = ?, Iterations = ?, "
                "    FailedCount = 0, LockedUntil = NULL "
                "WHERE MemberID = ?",
                (pwd_hash, salt, iterations, member_id),
            )
        return self.send_json({"ok": True, "memberId": member_id})

    def profile_setup_password_post(self):
        data = self.body() or {}
        token = str(data.get("token", "")).strip()
        username = normalize_username(data.get("username"))
        password = data.get("password", "")
        if not token:
            return self.send_error_json("Setup token is required.", 400)
        if not isinstance(password, str) or len(password) < PASSWORD_MIN_LENGTH:
            return self.send_error_json(
                f"Password must be at least {PASSWORD_MIN_LENGTH} characters.",
                400,
            )
        member_id = verify_setup_token(token)
        if not member_id:
            return self.send_error_json(
                "This setup link is invalid or has expired.", 401
            )
        ensure_credentials_table()
        pwd_hash, salt, iterations = hash_password(password)
        with conn() as c:
            cred = c.execute(
                "SELECT FirstLoginUsed FROM member_credentials WHERE MemberID = ?",
                (member_id,),
            ).fetchone()
            if cred and cred["FirstLoginUsed"]:
                return self.send_error_json(
                    "This setup link has already been used.", 409
                )
            if not c.execute(
                "SELECT 1 FROM Members WHERE MemberID = ?", (member_id,)
            ).fetchone():
                return self.send_error_json("Member not found.", 404)
            if username_is_unavailable(c, username, member_id):
                return self.send_error_json(
                    "That username is already in use. Choose another one.",
                    409,
                )
            c.execute("""
                INSERT INTO member_credentials
                    (MemberID, PasswordHash, Salt, Iterations, CreatedAt,
                     FailedCount, LockedUntil, FirstLoginUsed)
                VALUES (?, ?, ?, ?, ?, 0, NULL, 1)
                ON CONFLICT(MemberID) DO UPDATE SET
                    PasswordHash   = excluded.PasswordHash,
                    Salt           = excluded.Salt,
                    Iterations     = excluded.Iterations,
                    CreatedAt      = excluded.CreatedAt,
                    FailedCount    = 0,
                    LockedUntil    = NULL,
                    FirstLoginUsed = 1
            """, (
                member_id, pwd_hash, salt, iterations,
                datetime.now().isoformat(timespec="seconds"),
            ))
            c.execute("""
                INSERT INTO member_usernames (Username, MemberID, CreatedAt)
                VALUES (?, ?, ?)
                ON CONFLICT(MemberID) DO UPDATE SET
                    Username = excluded.Username
            """, (
                username,
                member_id,
                datetime.now().isoformat(timespec="seconds"),
            ))
        return self.send_json({
            "ok": True,
            "memberId": member_id,
            "username": username,
        })

    def profile_setup_regenerate_post(self):
        if not is_admin(self):
            return self.send_error_json("Admin token required.", 401)
        data = self.body() or {}
        member_id = str(data.get("memberId", "")).strip()
        if not member_id:
            return self.send_error_json("memberId is required.", 400)
        with conn() as c:
            if not c.execute(
                "SELECT 1 FROM Members WHERE MemberID = ?", (member_id,)
            ).fetchone():
                return self.send_error_json("Member not found.", 404)
            cred = c.execute(
                "SELECT FirstLoginUsed FROM member_credentials WHERE MemberID = ?",
                (member_id,),
            ).fetchone()
            if cred and cred["FirstLoginUsed"]:
                return self.send_error_json(
                    "This account has already been claimed. "
                    "Use Set password to reset it instead.",
                    409,
                )
            if not cred:
                c.execute("""
                    INSERT INTO member_credentials
                        (MemberID, PasswordHash, Salt, Iterations,
                         CreatedAt, FailedCount, LockedUntil, FirstLoginUsed)
                    VALUES (?, '', '', 0, ?, 0, NULL, 0)
                """, (
                    member_id,
                    datetime.now().isoformat(timespec="seconds"),
                ))
        setup_url = f"/activate.html?setup={sign_setup_token(member_id)}"
        expires_at = time.strftime(
            "%Y-%m-%dT%H:%M:%S",
            time.localtime(time.time() + PROFILE_TOKEN_TTL_HOURS * 3600),
        )
        return self.send_json({
            "ok": True,
            "memberId": member_id,
            "setupUrl": setup_url,
            "setupExpiresAt": expires_at,
        })

    def profile_self_activate_post(self):
        data = self.body() or {}
        member_id = str(data.get("memberId", "")).strip()
        phone = str(data.get("phone", "")).strip()
        if not member_id or not phone:
            return self.send_error_json(
                "memberId and phone are required.", 400
            )
        ensure_credentials_table()
        with conn() as c:
            member = c.execute(
                "SELECT MemberID, ContactNumber, FullName FROM Members "
                "WHERE MemberID = ?",
                (member_id,),
            ).fetchone()
            if not member:
                return self.send_error_json(
                    "Member ID not found. Check your membership card.", 404
                )
            cred = c.execute(
                "SELECT * FROM member_credentials WHERE MemberID = ?",
                (member_id,),
            ).fetchone()
            if cred and cred["PasswordHash"]:
                return self.send_error_json(
                    "This account already has a password. "
                    "Use the regular password login instead.",
                    409,
                )
            if cred and cred["LockedUntil"]:
                try:
                    locked_until = cred["LockedUntil"]
                    lu = (
                        locked_until
                        if isinstance(locked_until, datetime)
                        else datetime.fromisoformat(str(locked_until))
                    )
                    now = (
                        datetime.now(lu.tzinfo)
                        if lu.tzinfo
                        else datetime.now()
                    )
                    if now < lu:
                        minutes = max(
                            1,
                            int((lu - now).total_seconds() // 60) + 1,
                        )
                        return self.send_error_json(
                            f"Too many attempts. Try again in {minutes} minute(s).",
                            429,
                        )
                except (TypeError, ValueError):
                    pass
            stored = normalize_phone(member["ContactNumber"] or "")
            submitted = normalize_phone(phone)
            if not stored:
                return self.send_error_json(
                    "This member has no phone number on record. "
                    "Contact the registry office to set a password.",
                    409,
                )
            # Placeholder phone on file cannot be used for self-activation,
            # even if the member types the same placeholder.
            if stored == "0000000000":
                return self.send_error_json(
                    "This member has no valid phone number on record. "
                    "Contact the registry office to set a password.",
                    409,
                )

            full_match = stored == submitted
            tail_match = (
                len(submitted) >= 4 and stored.endswith(submitted[-4:])
            )
            if not (full_match or tail_match):
                if not cred:
                    c.execute("""
                        INSERT INTO member_credentials
                            (MemberID, PasswordHash, Salt, Iterations,
                             CreatedAt, FailedCount, LockedUntil, FirstLoginUsed)
                        VALUES (?, '', '', 0, ?, 1, NULL, 0)
                    """, (
                        member_id,
                        datetime.now().isoformat(timespec="seconds"),
                    ))
                else:
                    try:
                        failed = int(cred["FailedCount"]) + 1
                    except (TypeError, ValueError):
                        failed = LOGIN_MAX_FAILED
                    locked_until = None
                    if failed >= LOGIN_MAX_FAILED:
                        locked_until = (
                            datetime.now()
                            + timedelta(minutes=LOGIN_LOCKOUT_MINUTES)
                        ).isoformat(timespec="seconds")
                    c.execute(
                        "UPDATE member_credentials "
                        "SET FailedCount = ?, LockedUntil = ? "
                        "WHERE MemberID = ?",
                        (failed, locked_until, member_id),
                    )
                return self.send_error_json(
                    "Phone number does not match our records. "
                    "Try the last 4 digits of the phone on file, "
                    "or contact the office.",
                    401,
                )
            if not cred:
                c.execute("""
                    INSERT INTO member_credentials
                        (MemberID, PasswordHash, Salt, Iterations,
                         CreatedAt, FailedCount, LockedUntil, FirstLoginUsed)
                    VALUES (?, '', '', 0, ?, 0, NULL, 0)
                """, (
                    member_id,
                    datetime.now().isoformat(timespec="seconds"),
                ))
            else:
                c.execute(
                    "UPDATE member_credentials "
                    "SET FailedCount = 0, LockedUntil = NULL "
                    "WHERE MemberID = ?",
                    (member_id,),
                )
        token = sign_first_login_token(member_id)
        return self.send_json({
            "ok": True,
            "memberId": member_id,
            "fullName": member["FullName"],
            "token": token,
            "needsPassword": True,
        })

    def profile_self_activate_complete_post(self):
        data = self.body() or {}
        token = str(data.get("token", "")).strip()
        username = normalize_username(data.get("username"))
        password = data.get("password", "")
        if not token:
            return self.send_error_json("Verification token is required.", 400)
        if not isinstance(password, str) or len(password) < PASSWORD_MIN_LENGTH:
            return self.send_error_json(
                f"Password must be at least {PASSWORD_MIN_LENGTH} characters.",
                400,
            )
        member_id = verify_first_login_token(token)
        if not member_id:
            return self.send_error_json(
                "Verification expired. Please start over.", 401
            )
        ensure_credentials_table()
        pwd_hash, salt, iterations = hash_password(password)
        with conn() as c:
            cred = c.execute(
                "SELECT PasswordHash FROM member_credentials WHERE MemberID = ?",
                (member_id,),
            ).fetchone()
            if cred and cred["PasswordHash"]:
                return self.send_error_json(
                    "This account already has a password.", 409
                )
            if username_is_unavailable(c, username, member_id):
                return self.send_error_json(
                    "That username is already in use. Choose another one.",
                    409,
                )
            c.execute("""
                INSERT INTO member_credentials
                    (MemberID, PasswordHash, Salt, Iterations, CreatedAt,
                     FailedCount, LockedUntil, FirstLoginUsed)
                VALUES (?, ?, ?, ?, ?, 0, NULL, 1)
                ON CONFLICT(MemberID) DO UPDATE SET
                    PasswordHash   = excluded.PasswordHash,
                    Salt           = excluded.Salt,
                    Iterations     = excluded.Iterations,
                    CreatedAt      = excluded.CreatedAt,
                    FailedCount    = 0,
                    LockedUntil    = NULL,
                    FirstLoginUsed = 1
            """, (
                member_id, pwd_hash, salt, iterations,
                datetime.now().isoformat(timespec="seconds"),
            ))
            c.execute("""
                INSERT INTO member_usernames (Username, MemberID, CreatedAt)
                VALUES (?, ?, ?)
                ON CONFLICT(MemberID) DO UPDATE SET
                    Username = excluded.Username
            """, (
                username,
                member_id,
                datetime.now().isoformat(timespec="seconds"),
            ))
        return self.send_json({
            "ok": True,
            "memberId": member_id,
            "username": username,
        })

    # ---------------- SIGNUP ----------------

    def signup_create_post(self):
        data = self.body() or {}
        invite = data.get("invite", "")
        invited_by = ""
        hint = ""
        if invite:
            decoded = verify_signup_token(invite)
            if not decoded:
                return self.send_error_json(
                    "Invite link is invalid or expired.", 400
                )
            invited_by = decoded["invitedBy"]
            hint = decoded["hint"]
        cleaned = sanitize_signup_payload(data)
        with conn() as c:
            c.execute("""
                INSERT INTO signup_requests
                    (FullName, Gender, Age, ContactNumber, Email,
                     CurrentAddress, CurrentKefleKetema, CurrentWoreda,
                     CurrentHouseNo, OccupationType, EducationStatus, Notes,
                     Status, InviteToken, InvitedBy, SubmittedAt)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                cleaned["FullName"],
                cleaned.get("Gender"),
                cleaned.get("Age"),
                cleaned.get("ContactNumber"),
                cleaned.get("Email"),
                cleaned.get("CurrentAddress"),
                cleaned.get("CurrentKefleKetema"),
                cleaned.get("CurrentWoreda"),
                cleaned.get("CurrentHouseNo"),
                cleaned.get("OccupationType"),
                cleaned.get("EducationStatus"),
                cleaned.get("Notes"),
                SIGNUP_STATUS_PENDING,
                invite or None,
                invited_by or None,
                datetime.now().isoformat(timespec="seconds"),
            ))
        return self.send_json({
            "ok": True,
            "message": "Your request has been submitted. "
                       "Registry staff will review it shortly.",
            "hint": hint,
        }, 201)

    def signup_list_get(self):
        if not is_admin(self):
            return self.send_error_json("Admin token required.", 401)
        status = parse_qs(urlparse(self.path).query).get("status", ["pending"])[0]
        if status not in ("pending", "approved", "rejected", "all"):
            status = "pending"
        with conn() as c:
            if status == "all":
                rows = c.execute(
                    "SELECT * FROM signup_requests "
                    "ORDER BY SubmittedAt DESC LIMIT 500"
                ).fetchall()
            else:
                rows = c.execute(
                    "SELECT * FROM signup_requests WHERE Status = ? "
                    "ORDER BY SubmittedAt DESC LIMIT 500",
                    (status,),
                ).fetchall()
            pending_count = c.execute(
                "SELECT COUNT(*) FROM signup_requests WHERE Status = 'pending'"
            ).fetchone()[0]
        return self.send_json({
            "ok": True,
            "requests": [dict(r) for r in rows],
            "pendingCount": pending_count,
            "status": status,
        })

    def signup_approve_post(self):
        if not is_admin(self):
            return self.send_error_json("Admin token required.", 401)
        request_id = int(urlparse(self.path).path.rsplit("/", 2)[-2])
        data = self.body() or {}
        with conn() as c:
            req = c.execute(
                "SELECT * FROM signup_requests WHERE RequestID = ?",
                (request_id,),
            ).fetchone()
            if not req:
                return self.send_error_json("Request not found.", 404)
            if req["Status"] != SIGNUP_STATUS_PENDING:
                return self.send_error_json(
                    f"Request is already {req['Status']}.", 409
                )
            override_id = str(data.get("memberId", "")).strip()
            if override_id:
                if c.execute(
                    "SELECT 1 FROM Members WHERE MemberID = ?", (override_id,)
                ).fetchone():
                    return self.send_error_json(
                        "That MemberID already exists.", 409
                    )
                member_id = override_id
            else:
                member_id = next_member_id()
            row = {}
            for field in (
                "FullName", "Gender", "Age", "ContactNumber", "Email",
                "CurrentAddress", "CurrentKefleKetema", "CurrentWoreda",
                "CurrentHouseNo", "OccupationType", "EducationStatus",
            ):
                row[field] = req[field]
            row["MemberID"] = member_id
            row["DateJoined"] = datetime.now().strftime("%Y-%m-%d")
            row["MemberStatus"] = MEMBER_STATUS_ACTIVE
            row["DeceasedStatus"] = DECEASED_STATUS_DEFAULT
            row["CreatedAt"] = datetime.now().isoformat(timespec="seconds")
            cols = [k for k, v in row.items() if v is not None]
            placeholders = ", ".join("?" for _ in cols)
            field_sql = ", ".join(qid(k) for k in cols)
            values = [row[k] for k in cols]
            c.execute(
                f"INSERT INTO Members ({field_sql}) VALUES ({placeholders})",
                values,
            )
            c.execute("""
                UPDATE signup_requests SET
                    Status = 'approved',
                    ReviewedAt = ?,
                    ReviewedBy = ?,
                    CreatedMemberID = ?
                WHERE RequestID = ?
            """, (
                datetime.now().isoformat(timespec="seconds"),
                "admin",
                member_id,
                request_id,
            ))
            c.execute("""
                INSERT INTO member_credentials
                    (MemberID, PasswordHash, Salt, Iterations, CreatedAt,
                     FailedCount, LockedUntil, FirstLoginUsed)
                VALUES (?, '', '', 0, ?, 0, NULL, 0)
                ON CONFLICT(MemberID) DO NOTHING
            """, (
                member_id,
                datetime.now().isoformat(timespec="seconds"),
            ))
        setup_url = f"/activate.html?setup={sign_setup_token(member_id)}"
        expires_at = time.strftime(
            "%Y-%m-%dT%H:%M:%S",
            time.localtime(time.time() + PROFILE_TOKEN_TTL_HOURS * 3600),
        )
        return self.send_json({
            "ok": True,
            "memberId": member_id,
            "requestId": request_id,
            "setupUrl": setup_url,
            "setupExpiresAt": expires_at,
        })

    def signup_reject_post(self):
        if not is_admin(self):
            return self.send_error_json("Admin token required.", 401)
        request_id = int(urlparse(self.path).path.rsplit("/", 2)[-2])
        data = self.body() or {}
        reason = str(data.get("reason", "")).strip() or "Not specified"
        with conn() as c:
            req = c.execute(
                "SELECT * FROM signup_requests WHERE RequestID = ?",
                (request_id,),
            ).fetchone()
            if not req:
                return self.send_error_json("Request not found.", 404)
            if req["Status"] != SIGNUP_STATUS_PENDING:
                return self.send_error_json(
                    f"Request is already {req['Status']}.", 409
                )
            c.execute("""
                UPDATE signup_requests SET
                    Status = 'rejected',
                    ReviewedAt = ?,
                    ReviewedBy = 'admin',
                    RejectReason = ?
                WHERE RequestID = ?
            """, (
                datetime.now().isoformat(timespec="seconds"),
                reason,
                request_id,
            ))
        return self.send_json({"ok": True, "requestId": request_id})

    def signup_reopen_post(self):
        if not is_admin(self):
            return self.send_error_json("Admin token required.", 401)
        request_id = int(urlparse(self.path).path.rsplit("/", 2)[-2])
        with conn() as c:
            req = c.execute(
                "SELECT * FROM signup_requests WHERE RequestID = ?",
                (request_id,),
            ).fetchone()
            if not req:
                return self.send_error_json("Request not found.", 404)
            if req["Status"] != SIGNUP_STATUS_APPROVED:
                return self.send_error_json(
                    "Only approved requests can be reopened.", 409
                )
            member_id = req["CreatedMemberID"]
            if member_id:
                contributions = 0
                if "Contributions" in tables():
                    contributions = c.execute(
                        "SELECT COUNT(*) FROM Contributions WHERE MemberID = ?",
                        (member_id,),
                    ).fetchone()[0]
                if contributions:
                    return self.send_error_json(
                        "Cannot reopen: member has contributions.", 409
                    )
                c.execute("DELETE FROM Members WHERE MemberID = ?", (member_id,))
            c.execute("""
                UPDATE signup_requests SET
                    Status = 'pending',
                    ReviewedAt = NULL,
                    ReviewedBy = NULL,
                    CreatedMemberID = NULL
                WHERE RequestID = ?
            """, (request_id,))
        return self.send_json({"ok": True, "requestId": request_id})

    def signup_invite_post(self):
        if not is_admin(self):
            return self.send_error_json("Admin token required.", 401)
        data = self.body() or {}
        invited_by = str(data.get("invitedBy", "admin")).strip()
        hint = str(data.get("hint", "")).strip()[:80]
        token = sign_signup_token(invited_by, hint)
        url = f"/signup.html?invite={token}"
        expires_at = time.strftime(
            "%Y-%m-%dT%H:%M:%S",
            time.localtime(time.time() + SIGNUP_TOKEN_TTL_HOURS * 3600),
        )
        return self.send_json({
            "ok": True,
            "url": url,
            "token": token,
            "expiresAt": expires_at,
            "ttlHours": SIGNUP_TOKEN_TTL_HOURS,
            "invitedBy": invited_by,
            "hint": hint,
        })

    # ---------------- PUT ----------------

    def do_PUT(self):
        path = urlparse(self.path).path
        try:
            if path == "/api/profile":
                return self.profile_put()

            if path.startswith("/api/members/"):
                member_id = unquote(path.split("/api/members/", 1)[1])
                if not member_id:
                    return self.send_error_json("Member ID is required.", 400)
                data = validate_status_columns(self.body())
                if "FullName" in data:
                    fn = data["FullName"]
                    if not isinstance(fn, str) or not fn.strip():
                        return self.send_error_json(
                            "FullName cannot be empty.", 400
                        )
                names = [n for n in member_columns() if n != "MemberID"]
                fields = [n for n in names if n in data]
                if not fields:
                    return self.send_error_json(
                        "No valid fields were supplied.", 400
                    )
                assignments = ", ".join(f"{qid(n)} = ?" for n in fields)
                values = [data[n] for n in fields] + [member_id]
                with conn() as c:
                    result = c.execute(
                        f"UPDATE Members SET {assignments} WHERE MemberID = ?",
                        values,
                    )
                    if result.rowcount == 0:
                        return self.send_error_json("Member not found.", 404)
                return self.send_json({"ok": True, "memberId": member_id})

            if path.startswith("/api/table/"):
                if not is_admin(self):
                    return self.send_error_json("Admin token required.", 401)
                parts = path.split("/")
                if len(parts) != 5:
                    return self.send_error_json("Invalid table update URL.", 400)
                table = unquote(parts[3])
                record_id = unquote(parts[4])
                if table not in tables():
                    return self.send_error_json("Table not found.", 404)
                if table in PROTECTED_TABLES:
                    return self.send_error_json(
                        "This table is protected. Use the Members API instead.",
                        403,
                    )
                data = validate_status_columns(self.body())
                table_columns = columns(table)
                if not table_columns:
                    return self.send_error_json("Table has no columns.", 400)
                primary_key = primary_key_of(table_columns)
                allowed = [i["name"] for i in table_columns if i["name"] != primary_key]
                fields = [n for n in allowed if n in data]
                if not fields:
                    return self.send_error_json(
                        "No editable fields supplied.", 400
                    )
                assignments = ", ".join(f"{qid(n)} = ?" for n in fields)
                values = [data[n] for n in fields] + [record_id]
                with conn() as c:
                    result = c.execute(
                        f"UPDATE {qid(table)} SET {assignments} "
                        f"WHERE {qid(primary_key)} = ?",
                        values,
                    )
                    if result.rowcount == 0:
                        return self.send_error_json("Record not found.", 404)
                return self.send_json({"ok": True})

            return self.send_error_json("Endpoint not found.", 404)
        except ValueError as error:
            return self.send_error_json(str(error), 400)
        except sqlite3.IntegrityError:
            return self.send_error_json("Database validation failed.", 409)
        except Exception:
            self.log_exception()
            return self.send_error_json("An internal server error occurred.", 500)

    def profile_put(self):
        member_id, mode = resolve_profile_identity(self)
        if not member_id:
            return self.send_error_json("Profile authentication required.", 401)
        cleaned = sanitize_profile_payload(self.body())
        assignments = ", ".join(f"{qid(k)} = ?" for k in cleaned)
        values = list(cleaned.values()) + [member_id]
        with conn() as c:
            result = c.execute(
                f"UPDATE Members SET {assignments} WHERE MemberID = ?", values
            )
            if result.rowcount == 0:
                return self.send_error_json("Member not found.", 404)
        return self.send_json({
            "ok": True,
            "mode": mode,
            "memberId": member_id,
            "updated_fields": sorted(cleaned.keys()),
        })

    # ---------------- DELETE ----------------

    def do_DELETE(self):
        path = urlparse(self.path).path
        try:
            if path.startswith("/api/members/"):
                member_id = unquote(path.split("/api/members/", 1)[1])
                if not member_id:
                    return self.send_error_json("Member ID is required.", 400)
                if MEMBER_STATUS_COLUMN not in member_columns():
                    return self.send_error_json(
                        "This database does not contain MemberStatus. "
                        "Archiving is disabled.",
                        409,
                    )
                with conn() as c:
                    result = c.execute(
                        f"UPDATE Members SET {qid(MEMBER_STATUS_COLUMN)} = ? "
                        "WHERE MemberID = ?",
                        (MEMBER_STATUS_ARCHIVED, member_id),
                    )
                    if result.rowcount == 0:
                        return self.send_error_json("Member not found.", 404)
                return self.send_json({
                    "ok": True, "archived": True, "memberId": member_id
                })

            if path.startswith("/api/table/"):
                if not is_admin(self):
                    return self.send_error_json("Admin token required.", 401)
                parts = path.split("/")
                if len(parts) != 5:
                    return self.send_error_json("Invalid table delete URL.", 400)
                table = unquote(parts[3])
                record_id = unquote(parts[4])
                if table not in tables():
                    return self.send_error_json("Table not found.", 404)
                if table in PROTECTED_TABLES:
                    return self.send_error_json(
                        "This table is protected. Use the Members API instead.",
                        403,
                    )
                table_cols = columns(table)
                if not table_cols:
                    return self.send_error_json("Table has no columns.", 400)
                primary_key = primary_key_of(table_cols)
                with conn() as c:
                    result = c.execute(
                        f"DELETE FROM {qid(table)} WHERE {qid(primary_key)} = ?",
                        (record_id,),
                    )
                    if result.rowcount == 0:
                        return self.send_error_json("Record not found.", 404)
                return self.send_json({"ok": True, "deleted": True})

            return self.send_error_json("Endpoint not found.", 404)
        except Exception:
            self.log_exception()
            return self.send_error_json("An internal server error occurred.", 500)

    def log_message(self, fmt, *args):
        print("%s - %s" % (self.address_string(), fmt % args))


def main():
    if not os.path.isfile(DB):
        raise SystemExit("ERROR: Database not found: " + DB)
    if not os.path.isdir(PUBLIC):
        raise SystemExit("ERROR: Public folder not found: " + PUBLIC)

    with conn() as c:
        integrity = c.execute("PRAGMA integrity_check").fetchone()[0]
        if integrity != "ok":
            raise SystemExit(
                "ERROR: Database integrity check failed: " + str(integrity)
            )
        if not c.execute(
            "SELECT name FROM sqlite_master "
            "WHERE type='table' AND name='Members'"
        ).fetchone():
            raise SystemExit("ERROR: Members table not found.")

    ensure_credentials_table()
    ensure_signup_tables()

    server = ThreadingHTTPServer((HOST, PORT), Handler)
    server.daemon_threads = True

    url = f"http://{HOST}:{PORT}"
    print("=" * 55)
    print("MEMBER REGISTRY PORTAL")
    print("=" * 55)
    print("Server:", url)
    print("Database:", DB)
    print("Database integrity: OK")
    print("Admin token:", "set via ADMIN_TOKEN env var"
          if os.environ.get("ADMIN_TOKEN") else "DEV DEFAULT")
    print("Profile token TTL:", f"{PROFILE_TOKEN_TTL_HOURS}h")
    print("Profile secret:", "set via PROFILE_SECRET env var"
          if os.environ.get("PROFILE_SECRET") else "falls back to ADMIN_TOKEN")
    print(f"Password login: min {PASSWORD_MIN_LENGTH} chars, "
          f"{LOGIN_MAX_FAILED} attempts / {LOGIN_LOCKOUT_MINUTES}min lockout")
    print(f"Session TTL: {SESSION_TOKEN_TTL_HOURS}h")
    print(f"Signup: request-only, invite TTL {SIGNUP_TOKEN_TTL_HOURS}h")
    print("Member status values: configured")
    print("Deceased status values: configured")
    print("Press CTRL+C to stop the server.")
    print("=" * 55)

    if os.environ.get("NO_BROWSER") != "1":
        timer = threading.Timer(1, lambda: webbrowser.open(url))
        timer.daemon = True
        timer.start()

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping Member Registry Portal...")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()