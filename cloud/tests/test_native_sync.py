"""Exercise the shipped worker against one HTTP service from independent native libraries."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
import uuid

from werkzeug.serving import make_server, WSGIRequestHandler

root = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(root / "cloud"))
sys.path.insert(0, str(root / "native"))
from nordos_cloud.http import create_app
import sync as worker


class QuietHandler(WSGIRequestHandler):
    def log_request(self, *args, **kwargs):
        pass


class NativeSync(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        basedir = Path(temp.name)
        self.app = create_app(basedir / "server", testing=True)
        server = make_server("127.0.0.1", 0, self.app, request_handler=QuietHandler)
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": .02}, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join, 2)
        self.addCleanup(server.shutdown)
        self.origin = f"http://127.0.0.1:{server.server_port}"
        self.a = basedir / "appliance.sqlite3"
        self.b = basedir / "desktop.sqlite3"
        for path in (self.a, self.b):
            with closing(sqlite3.connect(path)) as db, db:
                db.executescript((root / "native/drafts.sql").read_text())
                db.executescript((root / "native/cloud-schema.sql").read_text())
        self.credentials = dict(email="author@example.test", password="writing across devices", display_name="Author")

    def action(self, profile, action, *, ok=True, **kwargs):
        result = worker.run(profile, {"action": action, **kwargs})
        self.assertEqual(result["ok"], ok, result)
        return result

    def edit(self, profile, title, body):
        with closing(sqlite3.connect(profile)) as db, db:
            row = db.execute("SELECT id FROM visible_drafts WHERE title=?", (title,)).fetchone()
            if row:
                db.execute("UPDATE drafts SET body=?,generation=generation+1 WHERE id=?", (body, row[0]))
                return row[0]
            draft_id = str(uuid.uuid4())
            db.execute("INSERT INTO drafts(id,title,body) VALUES(?,?,?)", (draft_id, title, body))
            return draft_id

    def library(self, profile):
        with closing(sqlite3.connect(profile)) as db, db:
            return dict(db.execute("SELECT title,body FROM visible_drafts"))

    def test_two_devices_web_edits_conflict_and_account_isolation(self):
        shared = self.edit(self.a, "Chapter", "Written offline in the appliance")
        self.edit(self.a, "Private notebook", "Keep on this device")
        self.action(self.a, "register", origin=self.origin, **self.credentials)
        self.action(self.a, "share", draft_id=shared)
        self.action(self.b, "login", origin=self.origin, **self.credentials)
        self.assertEqual(self.action(self.b, "sync")["changed"], 1)
        self.assertEqual(self.library(self.b), {"Chapter": "Written offline in the appliance"})
        self.edit(self.b, "Chapter", "Revised on the desktop")
        self.action(self.b, "sync")
        self.action(self.a, "sync")
        self.assertEqual(self.library(self.a)["Chapter"], "Revised on the desktop")

        # The secondary web client uses the same API and its own session.
        browser = self.app.test_client()
        csrf = browser.get("/api/v1/session").json["csrf_token"]
        login = browser.post("/api/v1/session", json=self.credentials, headers={"X-CSRF-Token": csrf})
        self.assertEqual(login.status_code, 200)
        headers = {"X-CSRF-Token": login.json["csrf_token"], "X-Nord-Account": login.json["account"]["id"]}
        docs = browser.get("/api/v1/documents", headers=headers).json["documents"]
        self.assertEqual(len(docs), 1)
        current = docs[0]
        url = "/api/v1/documents/" + current["id"]
        self.assertEqual(browser.put(url, headers=headers, json={
            "base_revision": current["revision"], "title": "Chapter", "body": "Browser edit"
        }).status_code, 200)
        self.edit(self.b, "Chapter", "Independent offline edit")
        result = self.action(self.b, "sync")
        self.assertEqual((result["changed"], result["conflicts"]), (2, 1))
        self.assertEqual(self.library(self.b), {"Chapter": "Browser edit", "Chapter (conflict copy)": "Independent offline edit"})
        self.action(self.b, "sync")
        self.action(self.a, "sync")
        self.assertEqual(self.library(self.a)["Chapter (conflict copy)"], "Independent offline edit")
        self.action(self.a, "logout")
        self.assertEqual(self.library(self.a), {"Private notebook": "Keep on this device"})
        self.action(self.a, "register", origin=self.origin, **{**self.credentials, "email": "else@example.test"})
        self.action(self.a, "sync")
        self.action(self.a, "share", draft_id=shared, ok=False)
        self.assertEqual(self.library(self.a), {"Private notebook": "Keep on this device"})
        self.action(self.a, "logout")
        self.action(self.a, "login", origin=self.origin, **self.credentials)
        self.assertIn("Chapter", self.library(self.a))

    def test_upload_racing_local_edit_and_offline_queue(self):
        draft = self.edit(self.a, "Draft", "First version")
        self.action(self.a, "register", origin=self.origin, **self.credentials)
        with patch.object(worker.API, "request", side_effect=worker.CloudError("offline")):
            self.assertTrue(self.action(self.a, "share", draft_id=draft, ok=False)["shared"])
        original = worker.API.request

        def concurrent_save(api, method, path, payload=None):
            if method == "POST" and path == "/documents":
                self.edit(self.a, "Draft", "Written during upload")
            return original(api, method, path, payload)
        with patch.object(worker.API, "request", concurrent_save):
            self.action(self.a, "sync")
        self.action(self.a, "sync")
        self.action(self.b, "login", origin=self.origin, **self.credentials)
        self.action(self.b, "sync")
        self.assertEqual(self.library(self.b), {"Draft": "Written during upload"})

    def test_remote_deletion_preserves_offline_edit(self):
        draft = self.edit(self.a, "Essay", "Shared")
        self.action(self.a, "register", origin=self.origin, **self.credentials)
        self.action(self.a, "share", draft_id=draft)
        self.action(self.b, "login", origin=self.origin, **self.credentials)
        self.action(self.b, "sync")
        self.edit(self.a, "Essay", "Offline after last sync")
        with closing(sqlite3.connect(self.b)) as db, db:
            owner, token = db.execute("SELECT account_id,session_token FROM cloud_state").fetchone()
            remote, revision = db.execute("SELECT remote_id,revision FROM cloud_links").fetchone()
        api = worker.API(self.origin, token, owner)
        api.request("GET", "/session")
        api.request("DELETE", "/documents/" + remote, {"base_revision": revision})
        self.assertEqual(self.action(self.a, "sync")["conflicts"], 1)
        self.assertEqual(self.library(self.a), {"Essay (conflict copy)": "Offline after last sync"})
        self.action(self.b, "sync")
        self.assertEqual(self.library(self.b), {})

    def test_worker_entry_and_endpoint_boundaries(self):
        for address in ("http://write.example", "https://a:b@write.example",
                        "https://write.example/path", "https://write.example/#data"):
            self.action(self.a, "login", origin=address, ok=False, **self.credentials)
        run = subprocess.run([sys.executable, str(root / "native/sync.py"), "--database", str(self.a)],
                             input='{"action":"status"}', capture_output=True, text=True, check=True)
        self.assertTrue(json.loads(run.stdout)["ok"])
        self.assertEqual(run.stderr, "")

    def test_shared_origin_and_secure_cookie(self):
        with tempfile.TemporaryDirectory() as directory:
            app = create_app(directory, testing=True, public_origin="https://write.example", secure_cookies=True)
            browser = app.test_client()
            self.assertEqual(browser.get("/api/v1/session", base_url="https://bad.example").status_code, 400)
            session = browser.get("/api/v1/session", base_url="https://write.example")
            self.assertIn("Secure", session.headers["Set-Cookie"])
            headers = {"Origin": "https://elsewhere.example", "X-CSRF-Token": session.json["csrf_token"]}
            self.assertEqual(browser.post("/api/v1/accounts", base_url="https://write.example", headers=headers,
                                          json=self.credentials).status_code, 403)
            headers["Origin"] = "https://write.example"
            self.assertEqual(browser.post("/api/v1/accounts", base_url="https://write.example", headers=headers,
                                          json=self.credentials).status_code, 201)


if __name__ == "__main__":
    unittest.main()
