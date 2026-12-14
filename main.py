# main.py — Vercel entrypoint. Desktop runs app.py directly.
import os
os.environ.setdefault("DB_BACKEND", "turso")  # MUST come before importing app
os.environ.setdefault("PYTHON_DOTENV_DISABLED", "1")

_admin = os.environ.get("ADMIN_TOKEN", "").strip()
if _admin == "change-me-admin-token":
    _admin = ""
os.environ["ADMIN_TOKEN"] = _admin

from app import app  # noqa: F401 — Vercel's @vercel/python finds this

def _fail(msg):
    import sys
    print(f"[main.py] FATAL: {msg}", file=sys.stderr, flush=True)
    raise SystemExit(1)

_url = os.environ.get("TURSO_DATABASE_URL", "")
_token = os.environ.get("TURSO_AUTH_TOKEN", "")

if not _url:
    _fail("TURSO_DATABASE_URL is not set")
if not _token:
    _fail("TURSO_AUTH_TOKEN is not set")
if "database-canary-queen" in _url:
    _fail("TURSO_DATABASE_URL still points at database-canary-queen; "
          "update Vercel Dashboard -> Production env vars to the members DB")
print("[main.py] backend=turso", flush=True)
print("[main.py] configuration OK", flush=True)
if (not _admin or _admin == "change-me-admin-token") and not os.environ.get(
    "ADMIN_PASSWORD", ""
).strip():
    print(
        "[main.py] WARNING: admin access is disabled until ADMIN_TOKEN or "
        "ADMIN_PASSWORD is set",
        flush=True,
    )
