
import csv
import hmac
import io
import json
import telegramtemplates as tg
import os
import re
import sys
import telegram
from collections.abc import Mapping
from contextlib import contextmanager
from io import BytesIO
from datetime import datetime

from flask import Flask, Response, request, jsonify, send_from_directory
from dotenv import load_dotenv
from itsdangerous import BadSignature, URLSafeTimedSerializer
from werkzeug.datastructures import Headers

load_dotenv()

# ============================================================
# CONFIG  (must come BEFORE the backend branch that reads env)
# ============================================================

PUBLIC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "public")

TURSO_URL   = os.environ.get("TURSO_DATABASE_URL", "")
TURSO_TOKEN = os.environ.get("TURSO_AUTH_TOKEN", "")


def _configured_admin_token(value):
    token = str(value or "").strip()
    return "" if token == "change-me-admin-token" else token


ADMIN_TOKEN = _configured_admin_token(os.environ.get("ADMIN_TOKEN"))
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "")
ADMIN_SESSION_COOKIE = "admin_session"
ADMIN_SESSION_MAX_AGE = 8 * 60 * 60
os.environ["ADMIN_TOKEN"] = ADMIN_TOKEN


def _admin_session_serializer():
    secret = (
        os.environ.get("ADMIN_SESSION_SECRET")
        or ADMIN_PASSWORD
        or ADMIN_TOKEN
    )
    if not secret:
        return None
    return URLSafeTimedSerializer(secret, salt="member-registry-admin")


def _admin_cookie_is_secure():
    return request.is_secure or bool(os.environ.get("VERCEL"))


def _matches_admin_credential(credential):
    if not isinstance(credential, str) or not credential:
        return False
    return any(
        secret and hmac.compare_digest(credential, secret)
        for secret in (ADMIN_TOKEN, ADMIN_PASSWORD)
    )


MAX_CSV_ROWS    = 50000
MAX_CSV_COLUMNS = 100

MEMBER_TABLE = "Members"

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
    "Members", "Spouses", "Children", "CoreFamily",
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

# ============================================================
# DATABASE BACKEND (sqlite for desktop, turso for Vercel)
# ============================================================

DB_BACKEND = os.environ.get("DB_BACKEND", "sqlite").lower()


class _Result:
    """Minimal ResultSet: only .rows is used by the routes."""
    __slots__ = ("rows",)
    def __init__(self, rows):
        self.rows = rows


if DB_BACKEND == "sqlite":
    import sqlite3

    _DB_FILE = os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "data", "members.db"
    )

    class _SqliteConn:
        def __init__(self, path):
            self._c = sqlite3.connect(path, timeout=30)
            self._c.row_factory = sqlite3.Row
            self._c.execute("PRAGMA foreign_keys=ON")
            self._c.execute("PRAGMA busy_timeout=30000")

        def execute(self, sql, params=()):
            params = tuple(params) if params is not None else ()
            cur = self._c.execute(sql, params)
            if cur.description is None:          # INSERT/UPDATE/DELETE/PRAGMA-write
                self._c.commit()
                return _Result([])
            return _Result([tuple(r) for r in cur.fetchall()])

        def close(self):
            try:
                self._c.close()
            except Exception:
                pass

    def get_conn():
        return _SqliteConn(_DB_FILE)

else:  # turso
    from sqlalchemy import create_engine, text

    if not TURSO_URL or not TURSO_TOKEN:
        raise RuntimeError(
            "DB_BACKEND=turso requires TURSO_DATABASE_URL and TURSO_AUTH_TOKEN"
        )

    # Module-scope engine; secure=true makes sqlalchemy-libsql use HTTPS.
    _engine = create_engine(
        "sqlite+" + TURSO_URL + "?secure=true",
        connect_args={"auth_token": TURSO_TOKEN},
        pool_pre_ping=True,
        pool_recycle=300,
    )

    class _TursoConn:
        def __init__(self):
            self._ctx = _engine.connect()
            self._c = self._ctx.__enter__()

        def execute(self, sql, params=()):
            params = tuple(params) if params is not None else ()
            if params:
                parts = sql.split("?")
                converted = "".join(
                    f"{parts[i]}:p{i}" if i < len(parts) - 1 else parts[i]
                    for i in range(len(parts))
                )
                bind = {f"p{i}": v for i, v in enumerate(params)}
                result = self._c.execute(text(converted), bind)
            else:
                result = self._c.execute(text(sql))
            self._c.commit()
            try:
                rows = [tuple(r) for r in result.fetchall()]
            except Exception:
                rows = []
            return _Result(rows)

        def close(self):
            try:
                self._ctx.__exit__(None, None, None)
            except Exception:
                pass

    def get_conn():
        return _TursoConn()

# ============================================================
# HELPERS
# ============================================================

def qid(value):
    if not isinstance(value, str):
        raise ValueError("Invalid database identifier.")
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_ ]*", value):
        raise ValueError("Invalid database identifier.")
    return '"' + value.replace('"', '""') + '"'


def row_to_dict(row, columns):
    return {columns[i]: row[i] for i in range(len(columns))}


def tables_list(conn):
    rs = conn.execute("""
        SELECT name FROM sqlite_master
        WHERE type='table' AND name NOT LIKE 'sqlite_%'
        ORDER BY name
    """).rows
    return [r[0] for r in rs]


def columns_list(conn, table):
    rs = conn.execute(f"PRAGMA table_info({qid(table)})").rows
    return [dict(zip(
        ["cid", "name", "type", "notnull", "dflt_value", "pk"], r
    )) for r in rs]


def primary_key_of(table_columns):
    for c in table_columns:
        if c.get("pk"):
            return c["name"]
    return table_columns[0]["name"] if table_columns else ""


def table_count(conn, table):
    return conn.execute(f"SELECT COUNT(*) FROM {qid(table)}").rows[0][0]


def member_columns(conn):
    return [x["name"] for x in columns_list(conn, MEMBER_TABLE)]


def normalize_status(value, allowed, default):
    if not isinstance(value, str):
        return default
    v = value.strip()
    return v if v in allowed else default


def validate_deceased_status(data):
    if DECEASED_STATUS_COLUMN in data:
        data[DECEASED_STATUS_COLUMN] = normalize_status(
            data[DECEASED_STATUS_COLUMN],
            DECEASED_STATUS_VALUES,
            DECEASED_STATUS_DEFAULT,
        )
    return data


def validate_member_status(data):
    if MEMBER_STATUS_COLUMN in data:
        data[MEMBER_STATUS_COLUMN] = normalize_status(
            data[MEMBER_STATUS_COLUMN],
            MEMBER_STATUS_VALUES,
            MEMBER_STATUS_DEFAULT,
        )
    return data


def validate_status_columns(data):
    return validate_member_status(validate_deceased_status(data))


def normalize_row(row, columns):
    if DECEASED_STATUS_COLUMN in row:
        row[DECEASED_STATUS_COLUMN] = normalize_status(
            row[DECEASED_STATUS_COLUMN],
            DECEASED_STATUS_VALUES,
            DECEASED_STATUS_DEFAULT,
        )
    if MEMBER_STATUS_COLUMN in row:
        row[MEMBER_STATUS_COLUMN] = normalize_status(
            row[MEMBER_STATUS_COLUMN],
            MEMBER_STATUS_VALUES,
            MEMBER_STATUS_DEFAULT,
        )
    return row


def is_admin():
    if _matches_admin_credential(request.headers.get("X-Admin-Token", "")):
        return True

    session_cookie = request.cookies.get(ADMIN_SESSION_COOKIE, "")
    serializer = _admin_session_serializer()
    if not session_cookie or serializer is None:
        return False
    try:
        session = serializer.loads(
            session_cookie, max_age=ADMIN_SESSION_MAX_AGE
        )
    except BadSignature:
        return False
    return isinstance(session, dict) and session.get("admin") is True


def require_admin():
    if not is_admin():
        return jsonify({
            "ok": False,
            "error": "Admin authentication required.",
        }), 401
    return None


# ============================================================
# APP
# ============================================================

app = Flask(__name__, static_folder=PUBLIC, static_url_path="")
app.config["MAX_CONTENT_LENGTH"] = 5 * 1024 * 1024


@app.after_request
def add_headers(response):
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "same-origin"
    response.headers["Cache-Control"] = "no-store"
    return response


# ============================================================
# GET
# ============================================================
@app.route("/api/debug/migrate", methods=["POST"])
def debug_migrate():
    if not is_admin():
        return jsonify({"ok": False, "error": "Admin required"}), 401

    conn = get_conn()
    results = []
    try:
        cols = [r[1] for r in conn.execute("PRAGMA table_info(Members)").rows]
        if "ProfileToken" not in cols:
            conn.execute("ALTER TABLE Members ADD COLUMN ProfileToken TEXT")
            results.append("Members.ProfileToken added")
        else:
            results.append("Members.ProfileToken exists")

        conn.execute("""
            CREATE TABLE IF NOT EXISTS pending_verifications (
                TelegramID TEXT PRIMARY KEY,
                MemberID TEXT NOT NULL,
                Stage TEXT,
                ExpiresAt TEXT NOT NULL
            )
        """)
        results.append("pending_verifications ensured")

        return jsonify({"ok": True, "results": results})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e), "results": results}), 500
    finally:
        conn.close()
@app.route("/api/telegram/webhook", methods=["POST"])
def telegram_webhook():
    update = request.get_json(silent=True)
    if not update:
        return jsonify({"ok": True})

    try:
        return jsonify(telegram.handle_update(update, get_conn=get_conn))
    except Exception as exc:
        import traceback
        print(f"[telegram_webhook] Error: {exc}", flush=True)
        traceback.print_exc()
        return jsonify({"ok": True})
@app.route("/api/telegram/set-webhook")
def set_webhook():
    import urllib.request
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "")
    url = (
        f"https://api.telegram.org/bot{token}/setWebhook"
        f"?url=https://memberregistyry.vercel.app/api/telegram/webhook"
    )
    try:
        with urllib.request.urlopen(url, timeout=10) as resp:
            return jsonify({"ok": True, "response": resp.read().decode()})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500 
@app.route("/api/telegram/reset-webhook")
def reset_webhook():
    import urllib.request
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "")
    delete_url = f"https://api.telegram.org/bot{token}/deleteWebhook?drop_pending_updates=true"
    set_url = f"https://api.telegram.org/bot{token}/setWebhook?url=https://memberregistyry.vercel.app/api/telegram/webhook"
    try:
        with urllib.request.urlopen(delete_url, timeout=10) as r1:
            res1 = r1.read().decode()
        with urllib.request.urlopen(set_url, timeout=10) as r2:
            res2 = r2.read().decode()
        return f"Deleted: {res1}<br>Set: {res2}"
    except Exception as e:
        return f"Error: {str(e)}", 500       
@app.route("/api/admin/notify", methods=["POST"])

def admin_send_notification():
    if not is_admin():
        return jsonify({
            "ok": False,
            "error": "Admin authentication required.",
        }), 401

    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"ok": False, "error": "A JSON object is required."}), 400
    message = data.get("message")
    if not isinstance(message, str) or not message.strip():
        return jsonify({"ok": False, "error": "Message is required."}), 400

    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    if not chat_id or not token:
        app.logger.error("Telegram notification environment is not configured.")
        return jsonify({
            "ok": False,
            "error": "Telegram notifications are not configured.",
        }), 503

    success = tg.send_telegram_message(
        chat_id, tg.tpl_announcement("ማስታወቂያ", message.strip())
    )
    if success:
        return jsonify({"ok": True, "message": "Sent to Telegram!"})
    return jsonify({
        "ok": False,
        "error": "Telegram delivery failed. Check application logs.",
    }), 502

@app.route("/api/health")

def health():
    conn = None
    try:
        conn = get_conn()
        integrity = conn.execute("PRAGMA integrity_check").rows[0][0]
        if integrity != "ok":
            app.logger.warning("Database health check reported an integrity failure")
            return jsonify({
                "ok": False,
                "status": "error",
                "database": "unavailable",
                "backend": DB_BACKEND,
            }), 503
        return jsonify({
            "ok": True,
            "status": "ok",
            "database": "connected",
            "backend": DB_BACKEND,
            "integrity": integrity,
            "time": datetime.now().isoformat(),
        })
    except Exception as exc:
        app.logger.warning(
            "Database health check failed (%s)", type(exc).__name__
        )
        return jsonify({
            "ok": False,
            "status": "error",
            "database": "unavailable",
            "backend": DB_BACKEND,
        }), 503
    finally:
        if conn is not None:
            conn.close()


@app.route("/api/admin/status")
def admin_status():
    return jsonify({"admin": is_admin()})

@app.route("/api/debug/credentials")
def debug_credentials():
    # TEMPORARY — remove before going to production
    member_id = request.args.get("memberId", "").strip()
    if not member_id:
        return jsonify({"ok": False, "error": "memberId required"}), 400
    conn = get_conn()
    try:
        cred_rows = conn.execute(
            "SELECT MemberID, PasswordHash, Salt, Iterations, "
            "FailedCount, LockedUntil, FirstLoginUsed "
            "FROM member_credentials WHERE MemberID = ?",
            (member_id,),
        ).rows
        member_rows = conn.execute(
            "SELECT MemberID, FullName FROM Members WHERE MemberID = ?",
            (member_id,),
        ).rows
        username_rows = conn.execute(
            "SELECT * FROM member_usernames WHERE MemberID = ?",
            (member_id,),
        ).rows
        return jsonify({
            "ok": True,
            "memberId": member_id,
            "member": list(member_rows[0]) if member_rows else None,
            "credentials": list(cred_rows[0]) if cred_rows else None,
            "username": list(username_rows[0]) if username_rows else None,
        })
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500
    finally:
        conn.close()
@app.route("/api/stats")
def stats():
    conn = get_conn()
    try:
        names = member_columns(conn)
        total = conn.execute('SELECT COUNT(*) FROM "Members"').rows[0][0]

        male = female = 0
        gender_other = total
        if "Gender" in names:
            male = conn.execute(
                "SELECT COUNT(*) FROM Members "
                "WHERE TRIM(COALESCE(Gender, '')) IN ('Male', 'ወንድ')"
            ).rows[0][0]
            female = conn.execute(
                "SELECT COUNT(*) FROM Members "
                "WHERE TRIM(COALESCE(Gender, '')) IN ('Female', 'ሴት')"
            ).rows[0][0]
            gender_other = max(0, total - male - female)

        breakdown = []
        if "DeceasedStatus" in names:
            rs = conn.execute("""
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
            """).rows
            breakdown = [{"status": r[0], "count": r[1]} for r in rs]

        archived = 0
        if "MemberStatus" in names:
            archived = conn.execute(
                "SELECT COUNT(*) FROM Members "
                "WHERE TRIM(COALESCE(MemberStatus, '')) = ?",
                (MEMBER_STATUS_ARCHIVED,),
            ).rows[0][0]

        return jsonify({
            "total": total,
            "male": male,
            "female": female,
            "gender_other": gender_other,
            "archived": archived,
            "active": max(0, total - archived),
            "deceased_status_breakdown": breakdown,
            "member_status_values": {
                "active": MEMBER_STATUS_ACTIVE,
                "archived": MEMBER_STATUS_ARCHIVED,
            },
            "deceased_status_values": {
                "alive": DECEASED_STATUS_DEFAULT,
                "deceased": "በሕወት ያሌሉ",
            },
            "tables": len(tables_list(conn)),
        })
    finally:
        conn.close()


@app.route("/api/tables")
def list_tables():
    conn = get_conn()
    try:
        result = []
        for t in tables_list(conn):
            result.append({
                "name": t,
                "count": table_count(conn, t),
                "columns": len(columns_list(conn, t)),
            })
        return jsonify({"tables": result})
    finally:
        conn.close()


@app.route("/api/table")
def table_content():
    auth_error = require_admin()
    if auth_error:
        return auth_error

    name = request.args.get("name", "")
    conn = get_conn()
    try:
        if name not in tables_list(conn):
            return jsonify({"ok": False, "error": "Table not found."}), 404

        limit = min(max(int(request.args.get("limit", 100)), 1), 500)
        offset = max(int(request.args.get("offset", 0)), 0)
        search = request.args.get("search", "").strip()

        cols = columns_list(conn, name)
        col_names = [c["name"] for c in cols]
        pk = primary_key_of(cols)

        sql = f"SELECT * FROM {qid(name)}"
        params = []
        if search and col_names:
            conditions = [f"CAST({qid(c)} AS TEXT) LIKE ?" for c in col_names]
            sql += " WHERE " + " OR ".join(conditions)
            params = [f"%{search}%"] * len(col_names)

        sql += " LIMIT ? OFFSET ?"
        params.extend([limit, offset])

        rs = conn.execute(sql, tuple(params)).rows
        rows = [normalize_row(row_to_dict(r, col_names), col_names) for r in rs]
        total = table_count(conn, name)

        return jsonify({
            "table": name,
            "columns": cols,
            "primary_key": pk,
            "rows": rows,
            "count": total,
            "limit": limit,
            "offset": offset,
        })
    finally:
        conn.close()


@app.route("/api/members")
def list_members():
    auth_error = require_admin()
    if auth_error:
        return auth_error

    conn = get_conn()
    try:
        names = member_columns(conn)
        search = request.args.get("search", "").strip()
        gender = request.args.get("gender", "all").lower()
        status = request.args.get("status", "all").lower()
        if status not in ("all", "active", "archived"):
            status = "all"

        limit = min(max(int(request.args.get("limit", 50)), 1), 200)
        offset = max(int(request.args.get("offset", 0)), 0)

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
        order = "MemberID" if "MemberID" in names else names[0]

        sql = f"SELECT * FROM Members{where} ORDER BY {qid(order)} LIMIT ? OFFSET ?"
        rs = conn.execute(sql, tuple(params + [limit, offset])).rows
        rows = [normalize_row(row_to_dict(r, names), names) for r in rs]
        total = conn.execute(
            f"SELECT COUNT(*) FROM Members{where}", tuple(params)
        ).rows[0][0]

        return jsonify({
            "rows": rows,
            "total": total,
            "columns": columns_list(conn, "Members"),
            "limit": limit,
            "offset": offset,
            "status": status,
        })
    finally:
        conn.close()


@app.route("/api/members/<member_id>")
def member_detail(member_id):
    auth_error = require_admin()
    if auth_error:
        return auth_error

    conn = get_conn()
    try:
        names = member_columns(conn)
        rs = conn.execute(
            "SELECT * FROM Members WHERE MemberID = ?", (member_id,)
        ).rows
        if not rs:
            return jsonify({"ok": False, "error": "Member not found."}), 404

        member = normalize_row(row_to_dict(rs[0], names), names)
        related = {}
        existing = tables_list(conn)

        for table, fk in RELATED.items():
            if table not in existing:
                continue
            field_names = [c["name"] for c in columns_list(conn, table)]
            if fk not in field_names:
                continue
            rrs = conn.execute(
                f"SELECT * FROM {qid(table)} WHERE {qid(fk)} = ?", (member_id,)
            ).rows
            related[table] = [
                normalize_row(row_to_dict(r, field_names), field_names)
                for r in rrs
            ]

        for table, spouse_key in JOINED_FAMILY_TABLES.items():
            if table not in existing:
                continue
            field_names = [c["name"] for c in columns_list(conn, table)]
            if spouse_key not in field_names:
                continue
            spouse_cols = (
                [c["name"] for c in columns_list(conn, "Spouses")]
                if "Spouses" in existing else []
            )
            if "SpouseID" not in spouse_cols:
                continue
            rrs = conn.execute(f"""
                SELECT family.* FROM {qid(table)} AS family
                INNER JOIN Spouses AS spouse
                    ON family.{qid(spouse_key)} = spouse.SpouseID
                WHERE spouse.MemberID = ?
            """, (member_id,)).rows
            related[table] = [
                normalize_row(row_to_dict(r, field_names), field_names)
                for r in rrs
            ]

        return jsonify({"member": member, "related": related})
    finally:
        conn.close()


# ============================================================
# POST
# ============================================================

@app.route("/api/admin/login", methods=["POST"])
def admin_login():
    data = request.get_json(silent=True) or {}
    credential = data.get("password")
    if not isinstance(credential, str):
        credential = data.get("token")
    if not _matches_admin_credential(credential):
        return jsonify({"ok": False, "error": "Invalid admin password."}), 401

    serializer = _admin_session_serializer()
    if serializer is None:
        return jsonify({
            "ok": False,
            "error": "Admin session signing is not configured.",
        }), 503
    response = jsonify({"ok": True, "admin": True})
    response.set_cookie(
        ADMIN_SESSION_COOKIE,
        serializer.dumps({"admin": True}),
        max_age=ADMIN_SESSION_MAX_AGE,
        httponly=True,
        secure=_admin_cookie_is_secure(),
        samesite="Lax",
        path="/",
    )
    return response


@app.route("/api/admin/logout", methods=["POST"])
def admin_logout():
    response = jsonify({"ok": True})
    response.delete_cookie(
        ADMIN_SESSION_COOKIE,
        httponly=True,
        secure=_admin_cookie_is_secure(),
        samesite="Lax",
        path="/",
    )
    return response


@app.route("/api/members", methods=["POST"])
def create_member():
    auth_error = require_admin()
    if auth_error:
        return auth_error

    data = validate_status_columns(request.get_json() or {})
    conn = get_conn()
    try:
        names = member_columns(conn)
        member_id = str(data.get("MemberID", "")).strip()
        full_name = data.get("FullName")
        if not member_id or not full_name:
            return jsonify({
                "ok": False,
                "error": "MemberID and FullName are required."
            }), 400

        data.setdefault(MEMBER_STATUS_COLUMN, MEMBER_STATUS_DEFAULT)
        data.setdefault(DECEASED_STATUS_COLUMN, DECEASED_STATUS_DEFAULT)

        fields = [n for n in names if n in data and n != "MemberID"]
        values = [data[n] for n in fields]
        placeholders = ", ".join("?" for _ in range(len(fields) + 1))
        field_sql = ", ".join(qid(n) for n in ["MemberID"] + fields)

        conn.execute(
            f"INSERT INTO Members ({field_sql}) VALUES ({placeholders})",
            tuple([member_id] + values),
        )
        return jsonify({"ok": True, "memberId": member_id}), 201
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500
    finally:
        conn.close()


@app.route("/api/import/csv", methods=["POST"])
def import_csv():
    auth_error = require_admin()
    if auth_error:
        return auth_error

    data = request.get_json() or {}
    csv_text = data.get("csv")
    requested_name = data.get("table", "ImportedData")

    if not isinstance(csv_text, str):
        return jsonify({"ok": False, "error": "CSV content is required."}), 400

    name = re.sub(r"[^A-Za-z0-9_]+", "_", str(requested_name).strip())[:60] or "ImportedData"
    if not re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", name):
        return jsonify({"ok": False, "error": "Invalid table name."}), 400

    reader = csv.reader(io.StringIO(csv_text.lstrip("\ufeff")))
    try:
        headers = next(reader)
    except StopIteration:
        return jsonify({"ok": False, "error": "CSV file is empty."}), 400

    headers = [h.strip() for h in headers]
    if not headers or any(not h for h in headers):
        return jsonify({"ok": False, "error": "CSV contains empty column names."}), 400
    if len(headers) > MAX_CSV_COLUMNS:
        return jsonify({"ok": False, "error": "Too many CSV columns."}), 400
    if len(set(headers)) != len(headers):
        return jsonify({"ok": False, "error": "Duplicate CSV column names."}), 400

    for h in headers:
        try:
            qid(h)
        except ValueError:
            return jsonify({
                "ok": False, "error": "CSV contains an invalid column name."
            }), 400

    deceased_idx = headers.index(DECEASED_STATUS_COLUMN) if DECEASED_STATUS_COLUMN in headers else None
    member_idx = headers.index(MEMBER_STATUS_COLUMN) if MEMBER_STATUS_COLUMN in headers else None

    rows = []
    for row in reader:
        if len(row) != len(headers):
            return jsonify({
                "ok": False,
                "error": "CSV contains rows with inconsistent column counts."
            }), 400
        if deceased_idx is not None:
            row[deceased_idx] = normalize_status(
                row[deceased_idx], DECEASED_STATUS_VALUES, DECEASED_STATUS_DEFAULT
            )
        if member_idx is not None:
            row[member_idx] = normalize_status(
                row[member_idx], MEMBER_STATUS_VALUES, MEMBER_STATUS_DEFAULT
            )
        rows.append(row)
        if len(rows) > MAX_CSV_ROWS:
            return jsonify({
                "ok": False, "error": "CSV exceeds the maximum row limit."
            }), 400

    conn = get_conn()
    try:
        existing = conn.execute(
            "SELECT name FROM sqlite_master "
            "WHERE type='table' AND lower(name) = lower(?)",
            (name,),
        ).rows
        if existing:
            return jsonify({
                "ok": False, "error": "A table with this name already exists."
            }), 409

        definitions = ", ".join(f"{qid(h)} TEXT" for h in headers)
        conn.execute(f"CREATE TABLE {qid(name)} ({definitions})")

        if rows:
            col_sql = ", ".join(qid(h) for h in headers)
            # Batch into chunks of 50 rows per INSERT (multi-row VALUES).
            # Avoids 1 HTTPS round-trip per row on Turso.
            chunk = 50
            for start in range(0, len(rows), chunk):
                batch = rows[start:start + chunk]
                value_placeholders = "(" + ", ".join(
                    "?" for _ in headers
                ) + ")"
                values_sql = ", ".join(value_placeholders for _ in batch)
                flat = [v for r in batch for v in r]
                conn.execute(
                    f"INSERT INTO {qid(name)} ({col_sql}) VALUES {values_sql}",
                    tuple(flat),
                )

        return jsonify({"ok": True, "table": name, "rowsInserted": len(rows)})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500
    finally:
        conn.close()


@app.route("/api/table/<table_name>", methods=["POST"])
def generic_insert(table_name):
    if not is_admin():
        return jsonify({"ok": False, "error": "Admin token required."}), 401
    conn = get_conn()
    try:
        if table_name not in tables_list(conn):
            return jsonify({"ok": False, "error": "Table not found."}), 404
        if table_name in PROTECTED_TABLES:
            return jsonify({"ok": False, "error": "This table is protected."}), 403

        data = validate_status_columns(request.get_json() or {})
        table_cols = [c["name"] for c in columns_list(conn, table_name)]
        fields = [n for n in table_cols if n in data]
        if not fields:
            return jsonify({"ok": False, "error": "No valid fields supplied."}), 400

        placeholders = ", ".join("?" for _ in fields)
        field_sql = ", ".join(qid(n) for n in fields)
        conn.execute(
            f"INSERT INTO {qid(table_name)} ({field_sql}) VALUES ({placeholders})",
            tuple(data[n] for n in fields),
        )
        return jsonify({"ok": True, "table": table_name}), 201
    finally:
        conn.close()


# ============================================================
# PUT
# ============================================================

@app.route("/api/members/<member_id>", methods=["PUT"])
def update_member(member_id):
    auth_error = require_admin()
    if auth_error:
        return auth_error

    data = validate_status_columns(request.get_json() or {})
    conn = get_conn()
    try:
        names = [n for n in member_columns(conn) if n != "MemberID"]
        fields = [n for n in names if n in data]
        if not fields:
            return jsonify({"ok": False, "error": "No valid fields were supplied."}), 400

        assignments = ", ".join(f"{qid(n)} = ?" for n in fields)
        values = [data[n] for n in fields] + [member_id]
        conn.execute(
            f"UPDATE Members SET {assignments} WHERE MemberID = ?",
            tuple(values),
        )
        return jsonify({"ok": True, "memberId": member_id})
    finally:
        conn.close()


@app.route("/api/table/<table_name>/<record_id>", methods=["PUT"])
def generic_update(table_name, record_id):
    if not is_admin():
        return jsonify({"ok": False, "error": "Admin token required."}), 401
    conn = get_conn()
    try:
        if table_name not in tables_list(conn):
            return jsonify({"ok": False, "error": "Table not found."}), 404

        data = validate_status_columns(request.get_json() or {})
        table_columns = columns_list(conn, table_name)
        pk = primary_key_of(table_columns)
        allowed = [c["name"] for c in table_columns if c["name"] != pk]
        fields = [n for n in allowed if n in data]
        if not fields:
            return jsonify({"ok": False, "error": "No editable fields supplied."}), 400

        assignments = ", ".join(f"{qid(n)} = ?" for n in fields)
        values = [data[n] for n in fields] + [record_id]
        conn.execute(
            f"UPDATE {qid(table_name)} SET {assignments} WHERE {qid(pk)} = ?",
            tuple(values),
        )
        return jsonify({"ok": True})
    finally:
        conn.close()


# ============================================================
# DELETE
# ============================================================

@app.route("/api/members/<member_id>", methods=["DELETE"])
def archive_member(member_id):
    auth_error = require_admin()
    if auth_error:
        return auth_error

    conn = get_conn()
    try:
        names = member_columns(conn)
        if MEMBER_STATUS_COLUMN not in names:
            return jsonify({"ok": False, "error": "MemberStatus column missing."}), 409
        conn.execute(
            f"UPDATE Members SET {qid(MEMBER_STATUS_COLUMN)} = ? "
            "WHERE MemberID = ?",
            (MEMBER_STATUS_ARCHIVED, member_id),
        )
        return jsonify({"ok": True, "archived": True, "memberId": member_id})
    finally:
        conn.close()


@app.route("/api/table/<table_name>/<record_id>", methods=["DELETE"])
def generic_delete(table_name, record_id):
    if not is_admin():
        return jsonify({"ok": False, "error": "Admin token required."}), 401
    conn = get_conn()
    try:
        if table_name not in tables_list(conn):
            return jsonify({"ok": False, "error": "Table not found."}), 404
        if table_name in PROTECTED_TABLES:
            return jsonify({"ok": False, "error": "This table is protected."}), 403

        table_cols = columns_list(conn, table_name)
        pk = primary_key_of(table_cols)
        conn.execute(
            f"DELETE FROM {qid(table_name)} WHERE {qid(pk)} = ?", (record_id,)
        )
        return jsonify({"ok": True, "deleted": True})
    finally:
        conn.close()


# ============================================================
# BACKUP — not available on Turso
# ============================================================

@app.route("/api/backup", methods=["POST"])
def backup():
    return jsonify({
        "ok": False,
        "error": "Backup is not available on Vercel+Turso. "
                 "Use `turso db shell <db> .dump` or Turso's built-in backups.",
    }), 501


# ============================================================
# DESKTOP PROFILE AND SIGNUP LOGIC
# ============================================================

import server as desktop

# Keep the desktop handler's token check compatible with deployments that use
# ADMIN_PASSWORD for Flask session login without configuring ADMIN_TOKEN.
if not desktop.ADMIN_TOKEN and ADMIN_PASSWORD:
    desktop.ADMIN_TOKEN = ADMIN_PASSWORD


class _LegacyRow(Mapping):
    def __init__(self, row):
        self._row = row
        self._mapping = row._mapping

    def __getitem__(self, key):
        if isinstance(key, int):
            return tuple(self._row)[key]
        return self._mapping[key]

    def __iter__(self):
        return iter(self._mapping)

    def __len__(self):
        return len(self._mapping)


class _LegacyResult:
    def __init__(self, result):
        self._rows = []
        if result.returns_rows:
            row = result.fetchone()
            while row is not None:
                self._rows.append(_LegacyRow(row))
                row = result.fetchone()
        self.rowcount = result.rowcount

    def fetchone(self):
        return self._rows[0] if self._rows else None

    def fetchall(self):
        return self._rows

    def __iter__(self):
        return iter(self._rows)


class _LegacyTursoConnection:
    def __init__(self, connection):
        self._connection = connection

    @staticmethod
    def _bind(sql, params):
        values = tuple(params) if params is not None else ()
        parts = sql.split("?")
        if len(parts) - 1 != len(values):
            raise ValueError("Database parameter count does not match query.")
        converted = "".join(
            f"{parts[i]}:p{i}" if i < len(parts) - 1 else parts[i]
            for i in range(len(parts))
        )
        return converted, {f"p{i}": value for i, value in enumerate(values)}

    def execute(self, sql, params=()):
        from sqlalchemy import text

        statement, values = self._bind(sql, params)
        result = self._connection.execute(text(statement), values)
        return _LegacyResult(result)

    def executemany(self, sql, rows):
        from sqlalchemy import text

        rows = list(rows)
        if not rows:
            return _LegacyResult(self._connection.execute(text(sql)))
        statement, _ = self._bind(sql, rows[0])
        values = [
            {f"p{i}": value for i, value in enumerate(row)}
            for row in rows
        ]
        return _LegacyResult(self._connection.execute(text(statement), values))


@contextmanager
def _legacy_turso_connection():
    with _engine.begin() as connection:
        yield _LegacyTursoConnection(connection)


if DB_BACKEND == "turso":
    desktop.conn = _legacy_turso_connection


class _FlaskDesktopHandler(desktop.Handler):
    def __init__(self):
        self.path = request.full_path.rstrip("?")
        self.headers = Headers(request.headers)
        # The desktop API authenticates admin operations with X-Admin-Token.
        # Flask login uses a signed HttpOnly session cookie, so pass an
        # internal token only after that session has been validated.
        password_data = request.get_json(silent=True) or {}
        if (
            request.path == "/api/profile/password"
            and password_data.get("memberId")
            and is_admin()
        ):
            self.headers["X-Admin-Token"] = desktop.ADMIN_TOKEN
        self.rfile = BytesIO(request.get_data(cache=True))
        self.wfile = BytesIO()
        self.status = 200
        self.response_headers = []

    def send_response(self, status, message=None):
        self.status = status

    def send_header(self, name, value):
        if (
            name.lower() == "set-cookie"
            and (
                request.is_secure
                or request.headers.get("X-Forwarded-Proto") == "https"
            )
            and "secure" not in [part.strip() for part in value.lower().split(";")]
        ):
            value += "; Secure"
        self.response_headers.append((name, value))

    def end_headers(self):
        pass

    def log_exception(self):
        import traceback

        exc_type, _, tb = sys.exc_info()
        frames = traceback.extract_tb(tb) if tb else []
        if exc_type and frames:
            frame = frames[-1]
            app.logger.error(
                "Desktop API request failed (%s at %s:%d)",
                exc_type.__name__,
                frame.name,
                frame.lineno,
            )
        else:
            app.logger.error("Desktop API request failed.")


def _dispatch_desktop_api():
    path = request.path
    method = request.method
    allowed = {
        "GET": {"/api/profile", "/api/profile/setup/verify", "/api/signup"},
        "POST": {
            "/api/profile/login",
            "/api/profile/logout",
            "/api/profile/password",
            "/api/profile/link",
            "/api/profile/setup",
            "/api/profile/setup/regenerate",
            "/api/profile/self-activate",
            "/api/profile/self-activate/complete",
            "/api/signup",
            "/api/signup/invite",
        },
        "PUT": {"/api/profile"},
    }
    is_review_action = re.fullmatch(
        r"/api/signup/\d+/(approve|reject|reopen)", path
    )
    if path not in allowed.get(method, set()) and not (
        method == "POST" and is_review_action
    ):
        return jsonify({"ok": False, "error": "Endpoint not found."}), 404

    handler = _FlaskDesktopHandler()
    dispatch = {
        "GET": desktop.Handler.do_GET,
        "POST": desktop.Handler.do_POST,
        "PUT": desktop.Handler.do_PUT,
    }
    dispatch[method](handler)
    return Response(
        handler.wfile.getvalue(),
        status=handler.status,
        headers=handler.response_headers,
    )


@app.route("/api/profile", methods=["GET", "PUT"])
@app.route("/api/profile/<path:subpath>", methods=["GET", "POST", "PUT", "DELETE"])
@app.route("/api/signup", methods=["GET", "POST"])
@app.route("/api/signup/<path:subpath>", methods=["GET", "POST", "PUT", "DELETE"])
def desktop_account_api(subpath=""):
    if request.content_length and request.content_length > desktop.MAX_BODY_SIZE:
        return jsonify({"ok": False, "error": "Request body is too large."}), 413
    return _dispatch_desktop_api()


# ============================================================
# STATIC FILES
# ============================================================

@app.route("/")
def index():
    return send_from_directory(PUBLIC, "index.html")


@app.route("/portal")
def portal():
    return send_from_directory(PUBLIC, "portal.html")


@app.route("/<path:path>")
def static_files(path):
    return send_from_directory(PUBLIC, path)


# ============================================================
# LOCAL DEV
# ============================================================

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=8000, debug=True)
