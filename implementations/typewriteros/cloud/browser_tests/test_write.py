"""Exercise actual browser storage, account UI and multi-session conflict recovery.

Run separately from the API suite. Requires requirements-test.txt and a
Playwright Chromium installation. All accounts and server data are disposable.
"""

import argparse
from contextlib import closing
import re
import sqlite3
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import WSGIRequestHandler, make_server

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from nordos_cloud.http import create_app
NATIVE = Path(__file__).resolve().parents[2] / "native"
sys.path.insert(0, str(NATIVE))
from sync import run as native_action


ARTIFACTS = None
PASSWORD = "DisposableBrowserTest!42"


class QuietRequests(WSGIRequestHandler):
    def log_request(self, code="-", size="-"):
        pass


class WritingWorkflow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.playwright = sync_playwright().start()
        cls.browser = cls.playwright.chromium.launch(headless=True)

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.playwright.stop()

    def setUp(self):
        self.state = tempfile.TemporaryDirectory(prefix="nord-write-test-")
        self.server = make_server("127.0.0.1", 0, create_app(self.state.name, testing=True), threaded=True,
                                  request_handler=QuietRequests)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        self.contexts = []
        self.page_errors = []

    def tearDown(self):
        for context in self.contexts:
            context.close()
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)
        self.state.cleanup()
        self.assertEqual(self.page_errors, [], "Unexpected browser exceptions")

    def page(self, **kwargs):
        context = self.browser.new_context(reduced_motion="reduce", **kwargs)
        self.contexts.append(context)
        page = context.new_page()
        page.on("pageerror", lambda error: self.page_errors.append(str(error)))
        page.goto(self.url)
        expect(page.locator("#start-writing")).to_be_visible()
        return context, page

    def account(self, page, email="writer@example.test", create=True):
        page.locator("#account-button").click()
        if create:
            page.locator("#create-account-tab").click()
            page.locator("#display-name").fill("A Writer")
        else:
            page.locator("#sign-in-tab").click()
        page.locator("#email").fill(email)
        page.locator("#password").fill(PASSWORD)
        page.locator("#submit-account").click()
        expect(page.locator("#account-name")).to_have_text("A Writer")
        if page.locator("#account-dialog").is_visible():
            page.locator('[data-close-dialog="account-dialog"]').click()

    def saved_document(self, context, expected_body, timeout=12):
        deadline = time.monotonic() + timeout
        last = None
        while time.monotonic() < deadline:
            response = context.request.get(self.url + "/api/v1/documents")
            if response.ok:
                for summary in response.json()["documents"]:
                    response = context.request.get(self.url + "/api/v1/documents/" + summary["id"])
                    if response.ok:
                        last = response.json()
                        if last["body"] == expected_body and not last["deleted_at"]:
                            return last
            time.sleep(0.1)
        self.fail(f"Expected cloud text {expected_body!r}, last document was {last!r}")

    def test_local_draft_reload_offline_and_export(self):
        context, page = self.page()
        page.locator("#start-writing").click()
        page.locator("#document-title").fill("A quiet page")
        page.locator("#document-body").fill("One sentence worth keeping.\n\nA second thought.")
        expect(page.locator("#status-text")).to_contain_text("Saved", timeout=10000)
        page.reload()
        expect(page.locator("#document-body")).to_have_value("One sentence worth keeping.\n\nA second thought.")
        with page.expect_download() as download:
            page.locator("#export-document").click()
        exported = Path(download.value.path()).read_text()
        self.assertIn("One sentence worth keeping.", exported)
        self.assertIn("A second thought.", exported)
        page.evaluate("navigator.serviceWorker.ready")
        page.wait_for_function("navigator.serviceWorker.controller !== null")
        context.set_offline(True)
        page.locator("#document-body").fill("Offline words are still mine.")
        expect(page.locator("#status-text")).to_contain_text("Saved", timeout=10000)
        page.reload()
        expect(page.locator("#document-body")).to_have_value("Offline words are still mine.")
        context.set_offline(False)

    def test_browser_and_native_library_share_writing(self):
        path = Path(self.state.name) / "native-library.sqlite3"
        with closing(sqlite3.connect(path)) as db, db:
            db.executescript((NATIVE / "drafts.sql").read_text())
            db.executescript((NATIVE / "cloud-schema.sql").read_text())
            db.execute("INSERT INTO drafts(id,title,body) VALUES('local-id','Notebook','Native first draft')")
        response = native_action(path, {"action": "register", "origin": self.url,
                                        "email": "writer@example.test", "display_name": "A Writer",
                                        "password": PASSWORD})
        self.assertTrue(response["ok"], response)
        response = native_action(path, {"action": "share", "draft_id": "local-id"})
        self.assertTrue(response["ok"], response)
        context, page = self.page()
        self.account(page, create=False)
        page.locator("#cloud-scope").click()
        page.locator("#document-list .document-row").filter(has_text="Notebook").first.click()
        expect(page.locator("#document-body")).to_have_value("Native first draft")
        page.locator("#document-body").fill("Revision from the web interface")
        self.saved_document(context, "Revision from the web interface")
        response = native_action(path, {"action": "sync"})
        self.assertTrue(response["ok"], response)
        with closing(sqlite3.connect(path)) as db:
            text = db.execute("SELECT body FROM visible_drafts WHERE id='local-id'").fetchone()[0]
        self.assertEqual(text, "Revision from the web interface")

    def test_accounts_sync_conflict_and_sign_out(self):
        first, page = self.page(viewport={"width": 1360, "height": 900})
        page.locator("#start-writing").click()
        page.locator("#document-title").fill("Northern notes")
        page.locator("#document-body").fill("The first cloud draft.")
        self.account(page)
        page.locator("#local-scope").click()
        page.locator("#cloud-copy").click()
        document = self.saved_document(first, "The first cloud draft.")

        second, other = self.page()
        self.account(other, create=False)
        other.locator("#cloud-scope").click()
        other.locator("#document-list .document-row").filter(has_text="Northern notes").first.click()
        expect(other.locator("#document-body")).to_have_value("The first cloud draft.")

        first.set_offline(True)
        page.locator("#document-body").fill("My offline version must survive.")
        expect(page.locator("#status-text")).to_contain_text("device", timeout=10000)
        other.locator("#document-body").fill("The version from another session.")
        self.saved_document(second, "The version from another session.")
        first.set_offline(False)
        expect(page.locator("#conflict-banner")).to_be_visible(timeout=20000)
        expect(page.locator("#document-body")).to_have_value("My offline version must survive.")
        page.locator("#review-conflict").click()
        expect(page.locator("#local-version")).to_have_value(re.compile(r"My offline version must survive\.$"))
        expect(page.locator("#cloud-version")).to_have_value(re.compile(r"The version from another session\.$"))
        page.locator("#keep-copy").click()
        self.saved_document(first, "My offline version must survive.")
        original = first.request.get(self.url + "/api/v1/documents/" + document["id"]).json()
        self.assertEqual(original["body"], "The version from another session.")
        active = [d for d in first.request.get(self.url + "/api/v1/documents").json()["documents"] if not d["deleted_at"]]
        self.assertEqual(len(active), 2, "Conflict recovery must keep both documents")

        if ARTIFACTS:
            page.screenshot(path=str(ARTIFACTS / "Nord-Write-preview.png"), full_page=True)
        page.locator("#account-button").click()
        page.locator("#sign-out").click()
        expect(page.locator("#account-name")).not_to_have_text("A Writer")
        page.locator("#cloud-scope").click()
        expect(page.locator("#document-body")).not_to_have_value("My offline version must survive.")
        self.assertEqual(first.request.get(self.url + "/api/v1/documents").status, 401)

        outsider, outsider_page = self.page()
        self.account(outsider_page, email="other@example.test")
        self.assertEqual(outsider.request.get(self.url + "/api/v1/documents/" + document["id"]).status, 404)

    def test_small_screen_writing(self):
        context, page = self.page(viewport={"width": 390, "height": 844}, is_mobile=True, device_scale_factor=1)
        page.locator("#start-writing").click()
        page.locator("#document-title").fill("Pocket notebook")
        page.locator("#document-body").fill("There is room for a thought here, too.")
        expect(page.locator("#status-text")).to_contain_text("Saved", timeout=10000)
        self.assertLessEqual(page.evaluate("document.documentElement.scrollWidth"), 391)
        if ARTIFACTS:
            page.screenshot(path=str(ARTIFACTS / "Nord-Write-mobile.png"), full_page=True)

    def test_two_offline_tabs_keep_both_device_drafts(self):
        context, first = self.page()
        first.locator("#start-writing").click()
        first.locator("#document-title").fill("Two thoughts")
        first.locator("#document-body").fill("A shared starting point.")
        expect(first.locator("#status-text")).to_contain_text("Saved", timeout=10000)
        second = context.new_page()
        second.on("pageerror", lambda error: self.page_errors.append(str(error)))
        second.goto(self.url)
        expect(second.locator("#document-body")).to_have_value("A shared starting point.")
        for page in [first, second]:
            page.evaluate("navigator.serviceWorker.ready")
            page.wait_for_function("navigator.serviceWorker.controller !== null")
        context.set_offline(True)
        first.locator("#document-body").fill("The first offline thought must survive.")
        expect(first.locator("#status-text")).to_contain_text("Saved", timeout=10000)
        second.locator("#document-body").fill("The second offline thought must survive too.")
        expect(second.locator("#status-text")).to_contain_text("Saved", timeout=10000)
        first.reload()
        expect(first.locator("#document-list .document-row")).to_have_count(2, timeout=10000)
        texts = set()
        rows = first.locator("#document-list .document-row")
        for index in range(2):
            rows.nth(index).click()
            texts.add(first.locator("#document-body").input_value())
        self.assertEqual(texts, {"The first offline thought must survive.",
                               "The second offline thought must survive too."})
        context.set_offline(False)

    def test_other_tab_account_switch_does_not_upload_private_draft(self):
        context, first = self.page()
        self.account(first, email="first@example.test")
        first.route("**/api/v1/documents", lambda route: route.abort() if route.request.method == "POST" else route.continue_())
        first.locator("#new-document").click()
        first.locator("#document-title").fill("First account private draft")
        first.locator("#document-body").fill("Keep this with the first account only.")
        expect(first.locator("#status-text")).to_contain_text("device", timeout=10000)
        second = context.new_page()
        second.on("pageerror", lambda error: self.page_errors.append(str(error)))
        second.goto(self.url)
        expect(second.locator("#account-name")).to_have_text("A Writer")
        second.locator("#account-button").click()
        second.locator("#sign-out").click()
        expect(second.locator("#account-name")).not_to_have_text("A Writer")
        self.account(second, email="second@example.test")
        first.unroute("**/api/v1/documents")
        first.evaluate("window.dispatchEvent(new Event('online'))")
        # Allow the debounced save/retry to finish. This is an adversarial
        # shared-cookie transition, not a wait for a fixed product animation.
        first.wait_for_timeout(1800)
        session = context.request.get(self.url + "/api/v1/session").json()
        self.assertEqual(session["account"]["email"], "second@example.test")
        docs = context.request.get(self.url + "/api/v1/documents").json()["documents"]
        self.assertEqual(docs, [], "A pending draft must never follow another tab's account cookies")

    def test_cloud_draft_reopens_offline_and_resumes_after_reconnect(self):
        context, page = self.page()
        self.account(page)
        page.locator("#new-document").click()
        page.locator("#document-title").fill("Travelling notebook")
        page.locator("#document-body").fill("Before the journey.")
        self.saved_document(context, "Before the journey.")
        page.evaluate("navigator.serviceWorker.ready")
        page.wait_for_function("navigator.serviceWorker.controller !== null")
        context.set_offline(True)
        page.locator("#document-body").fill("Written on the journey, without a connection.")
        expect(page.locator("#status-text")).to_contain_text("device", timeout=10000)
        page.reload()
        expect(page.locator("#document-body")).to_have_value("Written on the journey, without a connection.")
        context.set_offline(False)
        self.saved_document(context, "Written on the journey, without a connection.")
        page.locator("#account-button").click()
        page.locator("#sign-out").click()
        expect(page.locator("#account-name")).not_to_have_text("A Writer")
        context.set_offline(True)
        page.reload()
        expect(page.locator("#account-name")).not_to_have_text("A Writer")
        expect(page.locator("#document-list .document-row")).to_have_count(0)
        expect(page.locator("#start-writing")).to_be_visible()
        context.set_offline(False)

    def test_typing_during_cloud_save_keeps_latest_text(self):
        context, page = self.page()
        self.account(page)
        page.locator("#new-document").click()
        page.locator("#document-title").fill("An unbroken thought")
        page.locator("#document-body").fill("The starting sentence.")
        self.saved_document(context, "The starting sentence.")
        intercepted = []

        def type_while_acknowledgement_waits(route):
            if route.request.method != "PUT" or intercepted:
                route.continue_()
                return
            intercepted.append(True)
            response = route.fetch()
            page.locator("#document-body").fill("The latest sentence, typed while saving.")
            route.fulfill(response=response)

        page.route("**/api/v1/documents/*", type_while_acknowledgement_waits)
        page.locator("#document-body").fill("An earlier save in flight.")
        self.saved_document(context, "The latest sentence, typed while saving.")
        self.assertEqual(intercepted, [True])
        expect(page.locator("#document-body")).to_have_value("The latest sentence, typed while saving.")
        page.reload()
        expect(page.locator("#document-body")).to_have_value("The latest sentence, typed while saving.")

    def test_remote_update_and_delete_do_not_create_recovered_ghosts(self):
        first, page = self.page()
        self.account(page)
        page.locator("#new-document").click()
        page.locator("#document-title").fill("A changing page")
        page.locator("#document-body").fill("The starting version.")
        document = self.saved_document(first, "The starting version.")
        second, other = self.page()
        self.account(other, create=False)
        other.locator("#cloud-scope").click()
        other.locator("#document-list .document-row").first.click()
        expect(other.locator("#document-body")).to_have_value("The starting version.")
        page.locator("#document-body").fill("A newer saved version.")
        self.saved_document(first, "A newer saved version.")
        other.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
        expect(other.locator("#document-body")).to_have_value("A newer saved version.")
        expect(other.locator("#document-list .document-row")).to_have_count(1)
        other.locator("#delete-document").click()
        other.locator("#confirm-delete").click()
        expect(other.locator("#document-list .document-row")).to_have_count(0)
        page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
        expect(page.locator("#document-list .document-row")).to_have_count(0)
        docs = first.request.get(self.url + "/api/v1/documents").json()["documents"]
        self.assertEqual(len(docs), 1)
        self.assertIsNotNone(docs[0]["deleted_at"])
        versions = first.request.get(self.url + "/api/v1/documents/" + document["id"] + "/versions").json()["versions"]
        self.assertTrue(any(v["body"] == "A newer saved version." for v in versions))

    def test_stale_local_delete_preserves_other_tabs_latest_writing(self):
        context, first = self.page()
        first.locator("#start-writing").click()
        first.locator("#document-title").fill("Keep this thought")
        first.locator("#document-body").fill("The starting draft.")
        expect(first.locator("#status-text")).to_contain_text("Saved", timeout=10000)
        other = context.new_page()
        other.on("pageerror", lambda error: self.page_errors.append(str(error)))
        other.goto(self.url)
        expect(other.locator("#document-body")).to_have_value("The starting draft.")
        other.locator("#document-body").fill("New work in the other window.")
        expect(other.locator("#status-text")).to_contain_text("Saved", timeout=10000)
        first.locator("#delete-document").click()
        first.locator("#confirm-delete").click()
        expect(first.locator("#delete-error")).to_be_visible()
        first.reload()
        expect(first.locator("#document-body")).to_have_value("New work in the other window.")

    def test_incoming_cloud_deletion_preserves_competing_local_draft(self):
        context, first = self.page()
        self.account(first)
        first.locator("#new-document").click()
        first.locator("#document-title").fill("A draft worth keeping")
        first.locator("#document-body").fill("The last cloud copy.")
        document = self.saved_document(context, "The last cloud copy.")
        other = context.new_page()
        other.on("pageerror", lambda error: self.page_errors.append(str(error)))
        other.goto(self.url)
        expect(other.locator("#document-body")).to_have_value("The last cloud copy.")
        other.evaluate("navigator.serviceWorker.ready")
        other.wait_for_function("navigator.serviceWorker.controller !== null")
        other.route("**/api/v1/**", lambda route: route.abort())
        other.reload()
        expect(other.locator("#document-body")).to_have_value("The last cloud copy.")
        session = context.request.get(self.url + "/api/v1/session").json()
        deleted = context.request.delete(self.url + "/api/v1/documents/" + document["id"],
                                         data={"base_revision": document["revision"]},
                                         headers={"X-CSRF-Token": session["csrf_token"],
                                                  "X-Nord-Account": session["account"]["id"]})
        self.assertEqual(deleted.status, 200)
        intercepted = []

        def save_other_window_before_delivering_tombstone(route):
            if route.request.method != "GET" or intercepted:
                route.continue_()
                return
            intercepted.append(True)
            response = route.fetch()
            other.locator("#document-body").fill("A new local thought must survive this deletion.")
            expect(other.locator("#status-text")).to_contain_text("device", timeout=10000)
            route.fulfill(response=response)

        first.route("**/api/v1/documents/" + document["id"], save_other_window_before_delivering_tombstone)
        first.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
        self.saved_document(context, "A new local thought must survive this deletion.")
        self.assertEqual(intercepted, [True])
        expect(first.locator("#document-list .document-row")).to_have_count(1)
        summaries = context.request.get(self.url + "/api/v1/documents").json()["documents"]
        active = [doc for doc in summaries if not doc["deleted_at"]]
        self.assertEqual(len(active), 1, "A tombstone must not become a blank recovered document")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--artifacts", type=Path)
    args, remaining = parser.parse_known_args()
    if args.artifacts:
        ARTIFACTS = args.artifacts.resolve()
        ARTIFACTS.mkdir(parents=True, exist_ok=True)
    unittest.main(argv=[sys.argv[0], *remaining])
