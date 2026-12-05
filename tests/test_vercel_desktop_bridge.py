import os
import pathlib
import sqlite3
import unittest
import json
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

os.environ["DB_BACKEND"] = "sqlite"

from sqlalchemy import create_engine

import app
import telegramtemplates as tg


class DesktopBridgeTests(unittest.TestCase):
    @contextmanager
    def activation_database(self):
        engine = create_engine("sqlite:///:memory:")
        try:
            with engine.begin() as connection:
                connection.exec_driver_sql("""
                    CREATE TABLE Members (
                        MemberID TEXT PRIMARY KEY,
                        ContactNumber TEXT,
                        FullName TEXT
                    )
                """)
                connection.exec_driver_sql(
                    "INSERT INTO Members VALUES (?, ?, ?)",
                    ("TEST-001", "0911917570", "Test Member"),
                )

            @contextmanager
            def connect():
                with engine.begin() as connection:
                    yield app._LegacyTursoConnection(connection)

            with patch.object(app.desktop, "conn", connect):
                yield
        finally:
            engine.dispose()

    def test_turso_adapter_handles_writes_and_mapping_rows(self):
        engine = create_engine("sqlite:///:memory:")
        with engine.begin() as connection:
            db = app._LegacyTursoConnection(connection)
            db.execute("CREATE TABLE bridge_test (id INTEGER, name TEXT)")
            db.executemany(
                "INSERT INTO bridge_test VALUES (?, ?)",
                [(1, "first"), (2, "second")],
            )
            result = db.execute(
                "SELECT id, name FROM bridge_test ORDER BY id"
            )
            self.assertEqual(
                [dict(row) for row in result.fetchall()],
                [{"id": 1, "name": "first"}, {"id": 2, "name": "second"}],
            )
        engine.dispose()

    def test_desktop_routes_keep_authentication_and_validation(self):
        client = app.app.test_client()
        self.assertEqual(client.get("/api/profile").status_code, 401)
        self.assertEqual(
            client.get("/api/profile/setup/verify?token=invalid").status_code,
            401,
        )
        self.assertEqual(client.get("/api/signup").status_code, 401)
        self.assertEqual(
            client.post("/api/signup/invite", json={}).status_code,
            401,
        )
        self.assertEqual(
            client.post("/api/signup/1/approve", json={}).status_code,
            401,
        )
        self.assertEqual(
            client.post("/api/signup", json={}).status_code,
            400,
        )

    def test_community_home_and_member_portal_are_both_served(self):
        client = app.app.test_client()

        home = client.get("/")
        try:
            self.assertEqual(home.status_code, 200)
            self.assertIn(b'css/style.css', home.data)
            self.assertIn(b'assets/images/logo.jpg', home.data)
            self.assertIn(b'href="/profile.html"', home.data)
            self.assertIn(
                b'class="pill primary header-login" href="/profile.html"',
                home.data,
            )
            self.assertIn(b'href="/portal"', home.data)
            self.assertNotIn(
                "በቀጣይ ደረጃ ይገነባል".encode("utf-8"), home.data
            )
        finally:
            home.close()

        portal = client.get("/portal")
        try:
            self.assertEqual(portal.status_code, 200)
            self.assertIn(b"Member Registry Web", portal.data)
            self.assertIn(b"/portal.css", portal.data)
            self.assertIn(b"/portal.js", portal.data)
        finally:
            portal.close()

        for path in (
            "/profile.html",
            "/profile.js",
            "/activate.html",
            "/activation.js",
            "/manifest.webmanifest",
            "/service-worker.js",
            "/pwa.js",
            "/offline.html",
            "/assets/images/app-icon-192.png",
            "/assets/images/app-icon-512.png",
            "/assets/images/community-gathering.jpg",
            "/assets/images/hero-community.jpg",
            "/assets/images/meeting-2.jpg",
            "/assets/images/meeting-3.jpg",
            "/assets/images/memory-group.jpg",
            "/assets/images/old-memory.jpg",
            "/member-profile.html",
            "/member-profile.js",
            "/signup.html",
            "/portal.css",
            "/portal.js",
            "/css/style.css",
            "/js/app.js",
            "/assets/images/logo.jpg",
        ):
            response = client.get(path)
            try:
                self.assertEqual(response.status_code, 200, path)
            finally:
                response.close()

        profile_script = client.get("/profile.js")
        try:
            self.assertNotIn(b"Activate your account", profile_script.data)
        finally:
            profile_script.close()

        manifest = client.get("/manifest.webmanifest")
        try:
            self.assertEqual(manifest.status_code, 200)
            manifest_data = json.loads(manifest.data)
            self.assertEqual(manifest_data["start_url"], "/profile.html")
            self.assertEqual(
                {icon["sizes"] for icon in manifest_data["icons"]},
                {"192x192", "512x512"},
            )
        finally:
            manifest.close()

        profile_page = client.get("/profile.html")
        try:
            self.assertIn(b'/manifest.webmanifest', profile_page.data)
            self.assertIn(b'/pwa.js', profile_page.data)
        finally:
            profile_page.close()

        home_script = client.get("/js/app.js")
        try:
            self.assertIn(b"manifest.webmanifest", home_script.data)
            self.assertIn(b"serviceWorker.register", home_script.data)
        finally:
            home_script.close()

        legacy_page = client.get("/member-profile.html")
        try:
            self.assertIn(b'http-equiv="refresh"', legacy_page.data)
            self.assertIn(b"/profile.html", legacy_page.data)
        finally:
            legacy_page.close()

        activation_script = client.get("/activation.js")
        try:
            self.assertIn(b"/api/profile/self-activate", activation_script.data)
            self.assertIn(
                b"/api/profile/self-activate/complete", activation_script.data
            )
        finally:
            activation_script.close()

        service_worker = client.get("/service-worker.js")
        try:
            self.assertEqual(service_worker.status_code, 200)
            self.assertIn(b"url.pathname.startsWith(\"/api/\")", service_worker.data)
            self.assertIn(b"/offline.html", service_worker.data)
        finally:
            service_worker.close()

        health = client.get("/api/health")
        try:
            self.assertEqual(health.status_code, 200)
            self.assertTrue(health.json["ok"])
        finally:
            health.close()

    def test_missing_or_default_admin_token_disables_admin_access(self):
        client = app.app.test_client()
        original_token = app.ADMIN_TOKEN
        original_password = app.ADMIN_PASSWORD
        try:
            app.ADMIN_PASSWORD = ""
            for token in ("", "change-me-admin-token"):
                app.ADMIN_TOKEN = app._configured_admin_token(token)
                self.assertEqual(
                    client.post(
                        "/api/admin/login",
                        json={"token": "change-me-admin-token"},
                    ).status_code,
                    401,
                )
                self.assertFalse(client.get("/api/admin/status").json["admin"])
        finally:
            app.ADMIN_TOKEN = original_token
            app.ADMIN_PASSWORD = original_password

    def test_member_data_and_mutations_require_admin(self):
        client = app.app.test_client()
        original_token = app.ADMIN_TOKEN
        app.ADMIN_TOKEN = ""
        try:
            requests = (
                client.get("/api/members"),
                client.get("/api/members/test-member"),
                client.post("/api/members", json={}),
                client.put("/api/members/test-member", json={}),
                client.delete("/api/members/test-member"),
                client.post("/api/import/csv", json={}),
                client.get("/api/table?name=Members"),
                client.post("/api/table/ImportedData", json={}),
            )
            self.assertEqual(
                [response.status_code for response in requests],
                [401] * 8,
            )
        finally:
            app.ADMIN_TOKEN = original_token

    def test_admin_token_authenticates_member_routes(self):
        client = app.app.test_client()
        original_token = app.ADMIN_TOKEN
        original_password = app.ADMIN_PASSWORD
        app.ADMIN_TOKEN = "test-admin-token"
        app.ADMIN_PASSWORD = ""
        try:
            status = client.get(
                "/api/admin/status",
                headers={"X-Admin-Token": "test-admin-token"},
            )
            self.assertTrue(status.json["admin"])
            response = client.get(
                "/api/members",
                headers={"X-Admin-Token": "test-admin-token"},
            )
            self.assertEqual(response.status_code, 200)
        finally:
            app.ADMIN_TOKEN = original_token
            app.ADMIN_PASSWORD = original_password

    def test_admin_password_authenticates_admin_api(self):
        client = app.app.test_client()
        original_token = app.ADMIN_TOKEN
        original_password = app.ADMIN_PASSWORD
        app.ADMIN_TOKEN = ""
        app.ADMIN_PASSWORD = "test-admin-password"
        try:
            login = client.post(
                "/api/admin/login",
                json={"password": "test-admin-password"},
            )
            self.assertEqual(login.status_code, 200, login.json)
            self.assertIn("HttpOnly", login.headers["Set-Cookie"])
            self.assertIn("SameSite=Lax", login.headers["Set-Cookie"])
            status = client.get("/api/admin/status")
            self.assertTrue(status.json["admin"])
            self.assertEqual(
                client.post(
                    "/api/admin/login",
                    json={"password": "wrong-password"},
                ).status_code,
                401,
            )
            logout = client.post("/api/admin/logout")
            self.assertEqual(logout.status_code, 200, logout.json)
            self.assertFalse(client.get("/api/admin/status").json["admin"])
        finally:
            app.ADMIN_TOKEN = original_token
            app.ADMIN_PASSWORD = original_password

    def test_first_time_activation_can_set_password(self):
        client = app.app.test_client()
        with self.activation_database():
            activation = client.post(
                "/api/profile/self-activate",
                json={"memberId": "TEST-001", "phone": "7570"},
            )
            self.assertEqual(activation.status_code, 200, activation.json)
            self.assertTrue(activation.json["needsPassword"])

            completion = client.post(
                "/api/profile/self-activate/complete",
                json={
                    "token": activation.json["token"],
                    "username": "test.member",
                    "password": "TestPassword123",
                },
            )
            self.assertEqual(completion.status_code, 200, completion.json)
            self.assertEqual(completion.json["username"], "test.member")
            self.assertNotIn("Set-Cookie", completion.headers)

            profile = client.get("/api/profile")
            self.assertEqual(profile.status_code, 401, profile.json)

            login = client.post(
                "/api/profile/login",
                json={
                    "username": "TEST.MEMBER",
                    "password": "TestPassword123",
                },
            )
            self.assertEqual(login.status_code, 200, login.json)
            profile = client.get("/api/profile")
            self.assertEqual(profile.status_code, 200, profile.json)
            self.assertEqual(profile.json["member"]["MemberID"], "TEST-001")
            self.assertEqual(profile.json["username"], "test.member")

    def test_existing_credential_without_username_can_sign_in_by_member_id(self):
        client = app.app.test_client()
        with self.activation_database():
            app.desktop.ensure_credentials_table()
            password_hash, salt, iterations = app.desktop.hash_password(
                "LegacyPassword123"
            )
            with app.desktop.conn() as connection:
                connection.execute(
                    """
                    INSERT INTO member_credentials
                        (MemberID, PasswordHash, Salt, Iterations, CreatedAt,
                         FailedCount, FirstLoginUsed)
                    VALUES (?, ?, ?, ?, ?, 0, 1)
                    """,
                    (
                        "TEST-001",
                        password_hash,
                        salt,
                        iterations,
                        datetime.now().isoformat(timespec="seconds"),
                    ),
                )

            login = client.post(
                "/api/profile/login",
                json={
                    "username": "TEST-001",
                    "password": "LegacyPassword123",
                },
            )
            self.assertEqual(login.status_code, 200, login.json)
            profile = client.get("/api/profile")
            self.assertEqual(profile.status_code, 200, profile.json)
            self.assertEqual(profile.json["username"], "")

    def test_activation_rejects_case_insensitive_username_collision(self):
        client = app.app.test_client()
        with self.activation_database():
            with app.desktop.conn() as connection:
                connection.execute(
                    "INSERT INTO Members VALUES (?, ?, ?)",
                    ("TEST-002", "0922917570", "Second Member"),
                )

            first = client.post(
                "/api/profile/self-activate",
                json={"memberId": "TEST-001", "phone": "7570"},
            )
            first_completion = client.post(
                "/api/profile/self-activate/complete",
                json={
                    "token": first.json["token"],
                    "username": "test.member",
                    "password": "TestPassword123",
                },
            )
            self.assertEqual(first_completion.status_code, 200)

            second = client.post(
                "/api/profile/self-activate",
                json={"memberId": "TEST-002", "phone": "7570"},
            )
            second_completion = client.post(
                "/api/profile/self-activate/complete",
                json={
                    "token": second.json["token"],
                    "username": "TEST.MEMBER",
                    "password": "TestPassword123",
                },
            )
            self.assertEqual(second_completion.status_code, 409)

    def test_first_time_activation_handles_timezone_aware_lockout(self):
        client = app.app.test_client()
        with self.activation_database():
            app.desktop.ensure_credentials_table()
            with app.desktop.conn() as connection:
                connection.execute(
                    """
                    INSERT INTO member_credentials
                        (MemberID, PasswordHash, Salt, Iterations, CreatedAt,
                         FailedCount, LockedUntil, FirstLoginUsed)
                    VALUES (?, '', '', 0, ?, 1, ?, 0)
                    """,
                    (
                        "TEST-001",
                        datetime.now().isoformat(timespec="seconds"),
                        (datetime.now(timezone.utc) + timedelta(minutes=5))
                        .isoformat(timespec="seconds"),
                    ),
                )

            response = client.post(
                "/api/profile/self-activate",
                json={"memberId": "TEST-001", "phone": "0000"},
            )
            self.assertEqual(response.status_code, 429, response.json)

    def test_first_time_activation_fails_closed_for_invalid_attempt_counter(self):
        client = app.app.test_client()
        with self.activation_database():
            app.desktop.ensure_credentials_table()
            with app.desktop.conn() as connection:
                connection.execute(
                    """
                    INSERT INTO member_credentials
                        (MemberID, PasswordHash, Salt, Iterations, CreatedAt,
                         FailedCount, LockedUntil, FirstLoginUsed)
                    VALUES (?, '', '', 0, ?, ?, NULL, 0)
                    """,
                    (
                        "TEST-001",
                        datetime.now().isoformat(timespec="seconds"),
                        "invalid",
                    ),
                )

            first_attempt = client.post(
                "/api/profile/self-activate",
                json={"memberId": "TEST-001", "phone": "0000"},
            )
            self.assertEqual(first_attempt.status_code, 401, first_attempt.json)

            locked_attempt = client.post(
                "/api/profile/self-activate",
                json={"memberId": "TEST-001", "phone": "0000"},
            )
            self.assertEqual(locked_attempt.status_code, 429, locked_attempt.json)

    def test_telegram_sender_uses_runtime_environment_and_checks_response(self):
        class FakeResponse:
            status = 200

            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc_value, traceback):
                return False

            @staticmethod
            def read():
                return b'{"ok": true}'

        with patch.dict(os.environ, {"TELEGRAM_BOT_TOKEN": "unit-test-token"}):
            with patch(
                "telegramtemplates.urllib.request.urlopen",
                return_value=FakeResponse(),
            ) as urlopen:
                self.assertTrue(
                    tg.send_telegram_message("test-chat", "Test message")
                )
                request = urlopen.call_args.args[0]
                self.assertIn("unit-test-token", request.full_url)

    def test_telegram_sender_skips_when_token_is_missing(self):
        with patch.dict(os.environ, {"TELEGRAM_BOT_TOKEN": ""}):
            with patch("telegramtemplates.urllib.request.urlopen") as urlopen:
                self.assertFalse(
                    tg.send_telegram_message("test-chat", "Test message")
                )
                urlopen.assert_not_called()

    def test_admin_telegram_endpoint_uses_configured_environment(self):
        original_token = app.ADMIN_TOKEN
        original_password = app.ADMIN_PASSWORD
        app.ADMIN_TOKEN = ""
        app.ADMIN_PASSWORD = "test-admin-password"
        try:
            client = app.app.test_client()
            with patch.dict(os.environ, {
                "TELEGRAM_BOT_TOKEN": "unit-test-token",
                "TELEGRAM_CHAT_ID": "test-chat",
            }):
                with patch.object(tg, "send_telegram_message", return_value=True) as send:
                    login = client.post(
                        "/api/admin/login",
                        json={"password": "test-admin-password"},
                    )
                    self.assertEqual(login.status_code, 200, login.json)
                    response = client.post(
                        "/api/admin/notify",
                        json={"message": "Test announcement"},
                    )
            self.assertEqual(response.status_code, 200, response.json)
            send.assert_called_once()
            self.assertEqual(send.call_args.args[0], "test-chat")
        finally:
            app.ADMIN_TOKEN = original_token
            app.ADMIN_PASSWORD = original_password

    def test_support_table_migration_is_valid_sqlite(self):
        migration = pathlib.Path(
            "migrations/001_profile_signup_tables.sql"
        ).read_text(encoding="utf-8")
        connection = sqlite3.connect(":memory:")
        connection.executescript(migration)
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
        self.assertTrue(
            {"member_credentials", "signup_requests"}.issubset(tables)
        )
        connection.close()


if __name__ == "__main__":
    unittest.main()
