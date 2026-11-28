"""Behavioral integration tests for account and document service boundaries."""

import concurrent.futures
import os
import sys
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from nordos_cloud.contracts import ServiceError
from nordos_cloud.http import CSRF_COOKIE, SESSION_COOKIE, create_app


PASSWORD = "a test password with spaces"


class Browser:
    def __init__(self, app):
        self.client = app.test_client()
        self.csrf = self.client.get("/api/v1/session").json["csrf_token"]

    def request(self, method, path, data=None, **kwargs):
        headers = {"X-CSRF-Token": self.csrf, **kwargs.pop("headers", {})}
        response = self.client.open("/api/v1" + path, method=method, json=data, headers=headers, **kwargs)
        if response.is_json and "csrf_token" in response.json:
            self.csrf = response.json["csrf_token"]
        if response.status_code == 204 and path == "/session":
            self.csrf = self.client.get("/api/v1/session").json["csrf_token"]
        return response

    def signup(self, email="writer@example.com", **changes):
        return self.request("POST", "/accounts", {
            "email": email, "display_name": "A Writer", "password": PASSWORD, **changes})

    def create(self, body="First words", title="Draft", document_id=None):
        return self.request("POST", "/documents", {"id": document_id or str(uuid.uuid4()), "title": title, "body": body})


class CloudTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.now = [1800000000.0]
        self.app = create_app(self.temp.name, testing=True, clock=lambda: self.now[0])
        self.browser = Browser(self.app)

    def tearDown(self):
        self.temp.cleanup()

    def account(self):
        response = self.browser.signup()
        self.assertEqual(response.status_code, 201, response.json)
        return response.json["account"]

    def test_account_signup_normalization_and_password_hash(self):
        result = self.browser.signup(" Writer@Example.COM ")
        self.assertEqual(result.status_code, 201)
        self.assertEqual(result.json["account"]["email"], "writer@example.com")
        uuid.UUID(result.json["account"]["id"])
        stored = self.app.extensions["nord_store"].account_by_email("writer@example.com")
        self.assertTrue(stored.password_hash.startswith("$argon2id$"))
        self.assertNotIn(PASSWORD, stored.password_hash)
        self.assertNotIn("password", result.get_data(as_text=True))

    def test_signup_validates_account_fields_and_duplicate_email(self):
        for change in [{"password": "short"}, {"password": "x" * 129}, {"email": "bad"},
                       {"display_name": ""}, {"display_name": "x" * 101}]:
            self.assertEqual(self.browser.signup(**change).status_code, 400)
        self.account()
        self.assertEqual(self.browser.signup("WRITER@example.com").status_code, 409)

    def test_sign_in_out_and_session_revocation(self):
        account = self.account()
        old_cookie = self.browser.client.get_cookie(SESSION_COOKIE).value
        csrf_before = self.browser.csrf
        self.assertEqual(self.browser.request("DELETE", "/session").status_code, 204)
        self.assertNotEqual(self.browser.csrf, csrf_before)
        self.assertEqual(self.browser.request("GET", "/documents").status_code, 401)
        self.browser.client.set_cookie(SESSION_COOKIE, old_cookie)
        self.assertIsNone(self.browser.client.get("/api/v1/session").json["account"])
        for email, password in [("writer@example.com", "wrong"), ("nobody@example.com", PASSWORD)]:
            response = self.browser.request("POST", "/session", {"email": email, "password": password})
            self.assertEqual(response.status_code, 401)
            self.assertEqual(response.json["error"]["code"], "invalid_credentials")
        response = self.browser.request("POST", "/session", {"email": "writer@example.com", "password": PASSWORD})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json["account"], account)

    def test_sessions_expire_and_are_opaque_in_database(self):
        self.account()
        token = self.browser.client.get_cookie(SESSION_COOKIE).value
        with self.app.extensions["nord_store"].connection() as db:
            stored = db.execute("SELECT token_hash FROM sessions").fetchone()[0]
            self.assertNotEqual(token, stored)
            self.assertEqual(len(stored), 64)
        self.now[0] += 12 * 60 * 60 + 1
        self.assertIsNone(self.browser.client.get("/api/v1/session").json["account"])
        self.assertEqual(self.browser.request("GET", "/documents").status_code, 401)

    def test_custom_session_lifetime_does_not_prune_valid_sessions(self):
        self.app.extensions["nord_accounts"].lifetime = 24 * 60 * 60
        self.account()
        first = self.browser.client.get_cookie(SESSION_COOKIE).value
        second = Browser(self.app)
        self.now[0] += 13 * 60 * 60
        self.assertEqual(second.request("POST", "/session", {"email": "writer@example.com", "password": PASSWORD}).status_code, 200)
        self.assertIsNotNone(self.app.extensions["nord_accounts"].current(first))

    def test_csrf_and_origin_protection(self):
        self.assertEqual(self.browser.client.post("/api/v1/accounts", json={}).status_code, 403)
        for origin in ["https://evil.example", "http://[", "null", "http://localhost/unsafe"]:
            response = self.browser.request("POST", "/accounts", {}, headers={"Origin": origin})
            self.assertEqual(response.status_code, 403)
        response = self.browser.request("POST", "/accounts", {}, headers={"Sec-Fetch-Site": "cross-site"})
        self.assertEqual(response.status_code, 403)
        response = self.browser.request("POST", "/accounts", {}, headers={"X-CSRF-Token": "é" * 43})
        self.assertEqual(response.status_code, 403)
        self.browser.client.set_cookie(CSRF_COOKIE, "é" * 43)
        self.assertEqual(self.browser.request("POST", "/accounts", {}).status_code, 403)
        refreshed = self.browser.client.get("/api/v1/session").json["csrf_token"]
        self.assertTrue(refreshed.isascii())
        self.assertEqual(len(refreshed), 43)

    def test_login_rotates_csrf_and_existing_session(self):
        self.account()
        token = self.browser.client.get_cookie(SESSION_COOKIE).value
        old_csrf = self.browser.csrf
        response = self.browser.request("POST", "/session", {"email": "writer@example.com", "password": PASSWORD})
        self.assertEqual(response.status_code, 200)
        self.assertNotEqual(old_csrf, self.browser.csrf)
        self.assertIsNone(self.app.extensions["nord_accounts"].current(token))

    def test_document_create_read_update_and_versions(self):
        self.account()
        document = self.browser.create().json
        path = "/documents/" + document["id"]
        self.assertEqual(document["revision"], 1)
        self.assertEqual(self.browser.request("GET", path).json, document)
        updated = self.browser.request("PUT", path, {"base_revision": 1, "title": "Essay", "body": "Second words"})
        self.assertEqual(updated.status_code, 200)
        self.assertEqual(updated.json["revision"], 2)
        versions = self.browser.request("GET", path + "/versions").json["versions"]
        self.assertEqual([v["body"] for v in versions], ["Second words", "First words"])
        listing = self.browser.request("GET", "/documents").json["documents"]
        self.assertEqual(listing[0]["title"], "Essay")
        self.assertNotIn("body", listing[0])

    def test_all_document_operations_enforce_owner(self):
        self.account()
        document = self.browser.create().json
        other = Browser(self.app)
        self.assertEqual(other.signup("other@example.com").status_code, 201)
        path = "/documents/" + document["id"]
        self.assertEqual(other.request("GET", "/documents").json["documents"], [])
        for method, url, data in [
            ("GET", path, None), ("GET", path + "/versions", None),
            ("PUT", path, {"base_revision": 1, "title": "Stolen", "body": "No"}),
            ("DELETE", path, {"base_revision": 1}),
            ("POST", "/documents", {"id": document["id"], "title": "Stolen", "body": "No"}),
        ]:
            response = other.request(method, url, data)
            self.assertEqual(response.status_code, 404, response.json)
            self.assertNotIn("document", response.json)
        self.assertEqual(self.browser.request("GET", path).json["body"], "First words")

    def test_expected_account_header_prevents_cross_tab_draft_disclosure(self):
        account_a = self.account()
        second = Browser(self.app)
        account_b = second.signup("second@example.com").json["account"]
        response = second.request("POST", "/documents", {"id": str(uuid.uuid4()), "title": "Private A draft", "body": "A's text"},
                                  headers={"X-Nord-Account": account_a["id"]})
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json["error"]["code"], "session_changed")
        self.assertNotIn("document", response.json)
        self.assertEqual(second.request("GET", "/documents").json["documents"], [])
        response = second.request("GET", "/documents", headers={"X-Nord-Account": account_b["id"]})
        self.assertEqual(response.status_code, 200)

    def test_anonymous_document_access_is_denied(self):
        path = "/documents/" + str(uuid.uuid4())
        for method, url, data in [("GET", "/documents", None), ("GET", path, None),
                                  ("GET", path + "/versions", None), ("POST", "/documents", {}),
                                  ("PUT", path, {}), ("DELETE", path, {})]:
            self.assertEqual(self.browser.request(method, url, data).status_code, 401)

    def test_stale_edit_and_delete_return_latest_revision(self):
        self.account()
        document = self.browser.create().json
        path = "/documents/" + document["id"]
        latest = self.browser.request("PUT", path, {"base_revision": 1, "title": "Draft", "body": "Cloud update"}).json
        for method, data in [("PUT", {"base_revision": 1, "title": "Local", "body": "Unsaved local text"}),
                             ("DELETE", {"base_revision": 1})]:
            response = self.browser.request(method, path, data)
            self.assertEqual(response.status_code, 409)
            self.assertEqual(response.json["error"]["code"], "revision_conflict")
            self.assertEqual(response.json["document"], latest)
        self.assertEqual(self.browser.request("GET", path).json["body"], "Cloud update")

    def test_delete_tombstone_and_restore_preserve_history(self):
        self.account()
        document = self.browser.create().json
        path = "/documents/" + document["id"]
        deleted = self.browser.request("DELETE", path, {"base_revision": 1}).json
        self.assertEqual(deleted["revision"], 2)
        self.assertTrue(deleted["deleted_at"])
        self.assertEqual(deleted["body"], "")
        self.assertTrue(self.browser.request("GET", "/documents").json["documents"][0]["deleted_at"])
        history = self.browser.request("GET", path + "/versions").json["versions"]
        self.assertEqual(history[1]["body"], "First words")
        restored = self.browser.request("PUT", path, {"base_revision": 2, "title": "Draft", "body": history[1]["body"]}).json
        self.assertIsNone(restored["deleted_at"])
        self.assertEqual(restored["revision"], 3)

    def test_post_and_unchanged_put_are_idempotent(self):
        self.account()
        document = self.browser.create().json
        duplicate = self.browser.create(document_id=document["id"])
        self.assertEqual(duplicate.json, document)
        unchanged = self.browser.request("PUT", "/documents/" + document["id"],
                                         {"base_revision": 1, "title": document["title"], "body": document["body"]})
        self.assertEqual(unchanged.json["revision"], 1)
        conflict = self.browser.create(body="different", document_id=document["id"])
        self.assertEqual(conflict.status_code, 409)

    def test_document_inputs_size_and_unicode_validation(self):
        self.account()
        for data in [{"id": "../../secret", "title": "Draft", "body": ""},
                     {"id": str(uuid.uuid4()), "title": "", "body": ""},
                     {"id": str(uuid.uuid4()), "title": "x" * 201, "body": ""},
                     {"id": str(uuid.uuid4()), "title": "\ud800", "body": ""},
                     {"id": str(uuid.uuid4()), "title": "Draft", "body": "\ud800"},
                     {"id": str(uuid.uuid4()), "title": "Draft", "body": []}]:
            self.assertEqual(self.browser.request("POST", "/documents", data).status_code, 400)
        self.assertEqual(self.browser.create(body="x" * (1024 * 1024 + 1)).status_code, 413)
        document = self.browser.create().json
        self.assertEqual(self.browser.request("DELETE", "/documents/" + document["id"], {"base_revision": True}).status_code, 400)

    def test_malformed_account_unicode_is_not_server_error(self):
        for field in ["email", "password", "display_name"]:
            self.assertEqual(self.browser.signup(**{field: "\ud800" * 16}).status_code, 400)
        self.assertEqual(self.browser.request("POST", "/session", {"email": "a@example.com", "password": "\ud800"}).status_code, 401)

    def test_invalid_json_and_transport_limit(self):
        response = self.browser.client.post("/api/v1/accounts", json=[], headers={"X-CSRF-Token": self.browser.csrf})
        self.assertEqual(response.status_code, 400)
        response = self.browser.client.post("/api/v1/accounts", data="x", headers={"X-CSRF-Token": self.browser.csrf})
        self.assertEqual(response.status_code, 415)
        response = self.browser.client.post("/api/v1/accounts", data="x" * (2 * 1024 * 1024 + 1),
                                             content_type="application/json", headers={"X-CSRF-Token": self.browser.csrf})
        self.assertEqual(response.status_code, 413)

    def test_quota_failure_is_transactional_and_delete_is_possible(self):
        self.account()
        service = self.app.extensions["nord_documents"]
        service.quota = 25
        document = self.browser.create(body="12345", title="Draft").json
        path = "/documents/" + document["id"]
        failed = self.browser.request("PUT", path, {"base_revision": 1, "title": "Draft", "body": "x" * 20})
        self.assertEqual(failed.status_code, 413)
        self.assertEqual(self.browser.request("GET", path).json, document)
        self.assertEqual(len(self.browser.request("GET", path + "/versions").json["versions"]), 1)
        failed_create = self.browser.create(body="z" * 30)
        self.assertEqual(failed_create.status_code, 413)
        self.assertEqual(len(self.browser.request("GET", "/documents").json["documents"]), 1)
        self.assertEqual(self.browser.request("DELETE", path, {"base_revision": 1}).status_code, 200)

    def test_history_is_bounded(self):
        self.account()
        document = self.browser.create(body="0").json
        path = "/documents/" + document["id"]
        for number in range(1, 25):
            response = self.browser.request("PUT", path, {"base_revision": number, "title": "Draft", "body": str(number)})
            self.assertEqual(response.status_code, 200)
        history = self.browser.request("GET", path + "/versions").json["versions"]
        self.assertEqual(len(history), 20)
        self.assertEqual([v["revision"] for v in history], list(range(25, 5, -1)))

    def test_concurrent_edits_have_exactly_one_winner(self):
        account = self.account()
        document = self.browser.create().json
        service = self.app.extensions["nord_documents"]

        def save(text):
            try:
                return service.update(account["id"], document["id"], 1, "Draft", text)
            except ServiceError as error:
                return error

        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(save, ["Device one", "Device two"]))
        self.assertEqual(sum(isinstance(item, dict) for item in results), 1)
        errors = [item for item in results if isinstance(item, ServiceError)]
        self.assertEqual(errors[0].code, "revision_conflict")
        self.assertEqual(service.get(account["id"], document["id"])["revision"], 2)

    def test_server_restart_preserves_documents_and_sessions(self):
        self.account()
        document = self.browser.create(body="Persist after restart").json
        token = self.browser.client.get_cookie(SESSION_COOKIE).value
        restarted = create_app(self.temp.name, testing=True, clock=lambda: self.now[0])
        second = Browser(restarted)
        second.client.set_cookie(SESSION_COOKIE, token)
        self.assertEqual(second.request("GET", "/documents/" + document["id"]).json["body"], "Persist after restart")

    def test_cookies_headers_and_static_allowlist(self):
        self.account()
        cookie = self.browser.client.get_cookie(SESSION_COOKIE)
        self.assertTrue(cookie.http_only)
        self.assertEqual(cookie.same_site, "Lax")
        response = self.browser.request("GET", "/documents")
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        self.assertIn("script-src 'self'", response.headers["Content-Security-Policy"])
        self.assertEqual(response.headers["X-Frame-Options"], "DENY")
        for path in ["/requirements.txt", "/serve.py", "/cloud.sqlite3", "/nordos_cloud/http.py"]:
            self.assertEqual(self.browser.client.get(path).status_code, 404)
        self.assertEqual(self.browser.client.get("/api/v1/session", base_url="http://evil.example").status_code, 400)

    def test_application_resource_override_keeps_static_allowlist(self):
        with tempfile.TemporaryDirectory() as directory:
            resources = Path(directory)
            expected = {
                "index.html": "<!doctype html><title>Bundled Nord Write</title>",
                "style.css": "body { color: #2e3440; }",
                "app.js": "console.log('bundled');",
                "icon.svg": '<svg xmlns="http://www.w3.org/2000/svg"></svg>',
                "service-worker.js": "/* bundled worker */",
            }
            for name, body in expected.items():
                (resources / name).write_text(body)
            (resources / "private.txt").write_text("must not be published")
            app = create_app(self.temp.name, testing=True, resources_dir=resources)
            browser = app.test_client()
            for name, body in expected.items():
                with browser.get("/" + name) as response:
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(response.get_data(as_text=True), body)
            with browser.get("/") as response:
                self.assertEqual(response.get_data(as_text=True), expected["index.html"])
            with browser.get("/service-worker.js") as response:
                self.assertEqual(response.headers["Service-Worker-Allowed"], "/")
            for path in ["/private.txt", "/../private.txt", "/app.js/../private.txt"]:
                self.assertEqual(browser.get(path).status_code, 404)

    def test_secure_cookie_mode_and_private_data_permissions(self):
        self.assertEqual(os.stat(self.temp.name).st_mode & 0o777, 0o700)
        self.assertEqual(os.stat(Path(self.temp.name) / "cloud.sqlite3").st_mode & 0o777, 0o600)
        secure = create_app(self.temp.name, testing=True, secure_cookies=True)
        response = secure.test_client().get("/api/v1/session", base_url="https://localhost")
        self.assertIn("Secure;", response.headers["Set-Cookie"])

    def test_reference_auth_rate_limit(self):
        app = create_app(self.temp.name, testing=False)
        app.extensions["nord_accounts"].login = Mock(side_effect=ServiceError("invalid_credentials", "Incorrect.", 401))
        browser = Browser(app)
        codes = [browser.request("POST", "/session", {"email": "no@example.com", "password": PASSWORD}).status_code
                 for _ in range(13)]
        self.assertEqual(codes[:12], [401] * 12)
        self.assertEqual(codes[-1], 429)


if __name__ == "__main__":
    unittest.main()
