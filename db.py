# db.py — database abstraction. Desktop uses SQLite; Vercel uses Turso HTTP.
import os
import sqlalchemy
BACKEND = os.environ.get("DB_BACKEND", "sqlite").lower()  # "sqlite" | "turso"


# ---------- SQLite backend (desktop) ----------
if BACKEND == "sqlite":
    import sqlite3
    from contextlib import contextmanager

    ROOT = os.path.dirname(os.path.abspath(__file__))
    DB_PATH = os.path.join(ROOT, "data", "members.db")

    @contextmanager
    def conn():
        c = sqlite3.connect(DB_PATH, timeout=30)
        c.row_factory = sqlite3.Row
        try:
            c.execute("PRAGMA foreign_keys=ON")
            c.execute("PRAGMA busy_timeout=30000")
            yield c
            c.commit()
        except Exception:
            c.rollback()
            raise
        finally:
            c.close()


# ---------- Turso backend (Vercel) ----------
else:
    from sqlalchemy import create_engine, text

    TURSO_URL = os.environ["TURSO_DATABASE_URL"]     # libsql://members-...
    TURSO_TOKEN = os.environ["TURSO_AUTH_TOKEN"]

    _engine = create_engine(
        "sqlite+" + TURSO_URL + "?secure=true",
        connect_args={"auth_token": TURSO_TOKEN},
        pool_pre_ping=True,
        pool_recycle=300,
    )

    class _Result:
        def __init__(self, rows):
            self.rows = rows

    class _Conn:
        def __init__(self):
            self._ctx = _engine.connect()
            self._c = self._ctx.__enter__()

        def execute(self, sql, params=()):
            params = tuple(params) if params is not None else ()
            parts = sql.split("?")
            converted = "".join(
                f"{parts[i]}:p{i}" if i < len(parts) - 1 else parts[i]
                for i in range(len(parts))
            )
            bind = {f"p{i}": v for i, v in enumerate(params)}
            result = self._c.execute(text(converted), bind)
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

    def conn():
        # Matches the SQLite context-manager shape so routes don't care.
        from contextlib import contextmanager

        @contextmanager
        def _cm():
            c = _Conn()
            try:
                yield c
            finally:
                c.close()
        return _cm()