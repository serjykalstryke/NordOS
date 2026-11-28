#!/usr/bin/env python3
"""Nord Write's optional sync worker. One JSON request and response per invocation."""
import argparse
from contextlib import closing
import fcntl
import http.client
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
from http.cookies import SimpleCookie
from urllib.parse import urlsplit
import uuid


class CloudError(Exception):
    def __init__(self, message, code=None, document=None):
        super().__init__(message)
        self.code = code
        self.document = document


def origin_url(value):
    try:
        url = urlsplit(value)
        port = url.port
        host = url.hostname or ""
        if (not value.isascii() or any(ord(c) < 33 or ord(c) > 126 for c in value)
                or url.username is not None or url.password is not None
                or url.path not in ("", "/") or url.query or url.fragment
                or not re.fullmatch(r"[a-z0-9.:-]+", host)
                or url.scheme not in ("http", "https")
                or (url.scheme == "http" and host not in ("localhost", "127.0.0.1", "::1"))):
            raise ValueError()
    except (ValueError, TypeError, AttributeError):
        raise CloudError("Enter the HTTPS address of your Nord Cloud server. Local testing can use http://127.0.0.1.") from None
    authority = f"[{host}]" if ":" in host else host
    if port is not None and port != (443 if url.scheme == "https" else 80):
        authority += f":{port}"
    return f"{url.scheme}://{authority}"


class API:
    def __init__(self, origin, session="", account_id=""):
        self.origin = origin_url(origin)
        self.account_id = account_id
        self.cookies = {"nord_session": session} if session else {}

    def request(self, method, path, payload=None):
        # Open only the configured origin. Responses cannot redirect credentials.
        url = urlsplit(self.origin)
        transport = http.client.HTTPSConnection if url.scheme == "https" else http.client.HTTPConnection
        conn = transport(url.hostname, url.port, timeout=8)
        headers = {"Accept": "application/json"}
        if self.cookies:
            headers["Cookie"] = "; ".join(f"{k}={v}" for k, v in self.cookies.items())
        if self.account_id:
            headers["X-Nord-Account"] = self.account_id
        if method != "GET":
            headers["X-CSRF-Token"] = self.cookies.get("nord_csrf", "")
        raw = None
        if payload is not None:
            raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"
        try:
            conn.request(method, "/api/v1" + path, body=raw, headers=headers)
            response = conn.getresponse()
            status = response.status
            if 300 <= status < 400:
                raise CloudError("Enter the final Nord Cloud server address. This address redirects.")
            if status == 204:
                return {}
            if response.getheader("Content-Type", "").split(";")[0] != "application/json":
                raise CloudError("This address did not return a Nord Cloud API response.")
            # JSON escaping can expand the server's 1 MiB UTF-8 body.
            limit = 8 * 1024 * 1024
            data = response.read(limit + 1)
            if len(data) > limit:
                raise CloudError("The server response exceeds the supported size.")
            result = json.loads(data)
            if not isinstance(result, dict):
                raise ValueError()
            if status >= 400:
                error = result.get("error", {})
                if not isinstance(error, dict):
                    raise ValueError()
                raise CloudError(error.get("message", "The server declined this request."),
                                 error.get("code"), result.get("document"))
            for key, value in response.getheaders():
                if key.lower() == "set-cookie":
                    jar = SimpleCookie()
                    jar.load(value)
                    for name in ("nord_session", "nord_csrf"):
                        if name in jar and re.fullmatch(r"[A-Za-z0-9_-]{43}", jar[name].value):
                            self.cookies[name] = jar[name].value
            return result
        except (OSError, http.client.HTTPException):
            raise CloudError("Could not reach Nord Cloud. Your local work is saved. Check the address, network and TLS certificate.") from None
        except (ValueError, UnicodeError):
            raise CloudError("The server returned an invalid response.") from None
        finally:
            conn.close()


LINKED = """SELECT d.id,d.title,d.body,d.generation,l.remote_id,l.revision,l.synced_generation
            FROM drafts d JOIN cloud_links l ON l.draft_id=d.id
            WHERE l.origin=? AND l.account_id=?"""


def new_id():
    return str(uuid.uuid4())


def checked_doc(doc, *, remote_id=None, summary=False):
    try:
        if (str(uuid.UUID(doc["id"])) != doc["id"] or (remote_id and doc["id"] != remote_id)
                or type(doc["revision"]) is not int or doc["revision"] < 1
                or not isinstance(doc["title"], str) or not doc["title"].strip()
                or len(doc["title"]) > 200 or doc["deleted_at"] is not None and not isinstance(doc["deleted_at"], str)
                or not summary and not isinstance(doc["body"], str)):
            raise ValueError()
    except (AttributeError, ValueError, TypeError, KeyError):
        raise CloudError("The server returned an invalid document.") from None
    return doc


def insert_draft(db, title, body):
    draft_id = new_id()
    db.execute("INSERT INTO drafts(id,title,body) VALUES(?,?,?)", (draft_id, title, body))
    return draft_id


def link(db, scope, draft_id, remote_id, revision=0, generation=0):
    db.execute("INSERT INTO cloud_links(draft_id,origin,account_id,remote_id,revision,synced_generation) "
               "VALUES(?,?,?,?,?,?)", (draft_id, *scope, remote_id, revision, generation))


def receive(db, scope, remote, result):
    """Fold one server snapshot into the library, re-reading edits under the write lock."""
    with db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute(LINKED + " AND l.remote_id=?", (*scope, remote["id"])).fetchone()
        deleted = remote["deleted_at"] is not None
        if row is None:
            if not deleted:
                draft_id = insert_draft(db, remote["title"], remote["body"])
                link(db, scope, draft_id, remote["id"], remote["revision"], 1)
                result["changed"] += 1
            return
        if row["revision"] >= remote["revision"]:
            return
        equal = (not deleted and row["title"].strip() == remote["title"] and row["body"] == remote["body"])
        conflict = not equal and row["generation"] != row["synced_generation"]
        if conflict:
            suffix = " (conflict copy)"
            copy = insert_draft(db, row["title"][:200-len(suffix)] + suffix, row["body"])
            link(db, scope, copy, new_id())
        if deleted:
            db.execute("DELETE FROM drafts WHERE id=?", (row["id"],))
        else:
            generation = row["generation"]
            if not equal:
                generation += 1
                db.execute("UPDATE drafts SET title=?,body=?,generation=?,updated_at=unixepoch() WHERE id=?",
                           (remote["title"], remote["body"], generation, row["id"]))
            db.execute("UPDATE cloud_links SET revision=?,synced_generation=? WHERE draft_id=?",
                       (remote["revision"], generation, row["id"]))
    result["changed"] += int(not equal) + int(conflict)
    result["conflicts"] += int(conflict)


def sync_library(db, api, scope, result):
    summaries = api.request("GET", "/documents").get("documents")
    if not isinstance(summaries, list):
        raise CloudError("The server returned an invalid library.")
    remote = {doc["id"]: doc for doc in (checked_doc(item, summary=True) for item in summaries)}
    deferred = []
    # Keep network requests outside write transactions so autosave always works.
    ids = [row[0] for row in db.execute("SELECT draft_id FROM cloud_links WHERE origin=? AND account_id=?", scope)]
    for draft_id in ids:
        row = db.execute(LINKED + " AND d.id=?", (*scope, draft_id)).fetchone()
        if row is None:
            continue
        key = row["remote_id"]
        path = "/documents/" + key
        summary = remote.pop(key, None)
        if summary and summary["revision"] > row["revision"]:
            receive(db, scope, checked_doc(api.request("GET", path), remote_id=key), result)
            continue
        if row["revision"] and (not summary or summary["revision"] < row["revision"]):
            deferred.append("The server is missing a known revision. Your device copy has been kept.")
            continue
        if row["generation"] == row["synced_generation"]:
            continue
        payload = {"title": row["title"], "body": row["body"]}
        try:
            if row["revision"]:
                payload["base_revision"] = row["revision"]
                sent = api.request("PUT", path, payload)
            else:
                payload["id"] = key
                sent = api.request("POST", "/documents", payload)
        except CloudError as exc:
            if exc.code in ("invalid_title", "invalid_body", "document_too_large", "storage_full",
                            "document_limit", "http_413"):
                deferred.append(str(exc))
                continue
            if exc.code != "revision_conflict":
                raise
            receive(db, scope, checked_doc(exc.document, remote_id=key), result)
            continue
        checked_doc(sent, remote_id=key)
        if sent["deleted_at"] or sent["title"] != payload["title"].strip() or sent["body"] != payload["body"]:
            raise CloudError("The server did not confirm the submitted text. Your device copy has been kept.")
        with db:
            # The editor may have written a new generation during this upload.
            db.execute("UPDATE cloud_links SET revision=?,synced_generation=? WHERE draft_id=?",
                       (sent["revision"], row["generation"], draft_id))
    for key, summary in remote.items():
        if summary["deleted_at"] is None:
            receive(db, scope, checked_doc(api.request("GET", "/documents/" + key), remote_id=key), result)
    if deferred:
        raise CloudError(deferred[0])


def current(db):
    return db.execute("SELECT * FROM cloud_state WHERE singleton=1").fetchone()


def status(db, draft_id):
    state = current(db)
    shared = bool(state and db.execute(
        "SELECT 1 FROM cloud_links WHERE draft_id=? AND origin=? AND account_id=?",
        (draft_id, state["origin"], state["account_id"])).fetchone())
    return dict(signed_in=bool(state), email=state["email"] if state else "",
                origin=state["origin"] if state else "", shared=shared)


def perform(db, command, result):
    action = command.get("action")
    state = current(db)
    if action in ("login", "register"):
        if state:
            raise CloudError("Sign out of the current account before connecting another one.")
        api = API(command.get("origin"))
        api.request("GET", "/session")
        payload = {k: command.get(k) for k in ("email", "password")}
        if action == "register":
            payload["display_name"] = command.get("display_name")
        account = api.request("POST", "/accounts" if action == "register" else "/session", payload)["account"]
        session = api.cookies.get("nord_session")
        if (not session or str(uuid.UUID(account["id"])) != account["id"] or not isinstance(account["email"], str)):
            raise CloudError("The server did not return a usable session.")
        with db:
            db.execute("INSERT OR REPLACE INTO cloud_state VALUES(1,?,?,?,?)",
                       (api.origin, account["id"], account["email"], session))
        return "Signed in. Sync your library to download your writing."
    if not state:
        raise CloudError("Sign in to your Nord Cloud account first.")
    scope = (state["origin"], state["account_id"])
    api = API(state["origin"], state["session_token"], state["account_id"])
    if action == "logout":
        message = "Signed out. Account drafts are hidden on this device."
        try:
            api.request("GET", "/session")
            api.request("DELETE", "/session")
        except CloudError:
            message = "Signed out on this device. The server session will expire."
        with db:
            db.execute("DELETE FROM cloud_state")
        return message
    if action not in ("share", "sync"):
        raise CloudError("Unknown Nord Cloud action.")
    if action == "share":
        draft_id = command.get("draft_id")
        with db:
            db.execute("BEGIN IMMEDIATE")
            if not db.execute("SELECT 1 FROM visible_drafts WHERE id=?", (draft_id,)).fetchone():
                raise CloudError("Open a device draft before sharing it.")
            if not db.execute("SELECT 1 FROM cloud_links WHERE draft_id=?", (draft_id,)).fetchone():
                link(db, scope, draft_id, new_id())
    session = api.request("GET", "/session")
    if (session.get("account") or {}).get("id") != scope[1]:
        raise CloudError("Your session expired. Sign out and sign in again to resume syncing.")
    sync_library(db, api, scope, result)
    count = result["conflicts"]
    if count:
        return "Preserved a conflict copy in your library." if count == 1 else f"Preserved {count} conflict copies in your library."
    return "Library synced."


def run(database, command):
    """Use a short-lived advisory lock across helpers, never across editor saves."""
    result = dict(ok=False, message="", conflicts=0, changed=0, signed_in=False, origin="", email="", shared=False)
    if not isinstance(command, dict) or not database.is_file():
        result["message"] = "Open the Nord Write library before connecting."
        return result
    with closing(sqlite3.connect(database, timeout=5)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        try:
            if command.get("action") == "status":
                result["ok"] = True
            else:
                fd = os.open(str(database) + ".sync-lock", os.O_CREAT | os.O_RDWR, 0o600)
                with os.fdopen(fd, "rb") as lock:
                    try:
                        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    except BlockingIOError:
                        raise CloudError("Another sync is running. Try again after it finishes.") from None
                    result["message"] = perform(db, command, result)
                    result["ok"] = True
        except CloudError as exc:
            result["message"] = str(exc)
        except (ValueError, TypeError, UnicodeError, KeyError):
            result["message"] = "The server returned invalid account or document data."
        result.update(status(db, command.get("draft_id")))
    return result


if __name__ == "__main__":
    args = argparse.ArgumentParser()
    args.add_argument("--database", required=True, type=Path)
    try:
        options = args.parse_args()
        response = run(options.database, json.load(sys.stdin))
    except (ValueError, OSError, sqlite3.Error):
        response = {"ok": False, "message": "Could not open the local writing library.",
                    "conflicts": 0, "changed": 0, "signed_in": False, "origin": "", "email": "", "shared": False}
    print(json.dumps(response))
