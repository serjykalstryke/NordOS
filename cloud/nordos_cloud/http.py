"""Same-origin HTTP transport and reference composition for the cloud services."""

import secrets
import threading
import time
from collections import defaultdict, deque
from pathlib import Path
from urllib.parse import urlsplit

from flask import Flask, g, jsonify, request, send_from_directory
from werkzeug.exceptions import HTTPException

from .contracts import ServiceError
from .services import Accounts, Documents
from .sqlite_store import SQLiteStore


SESSION_COOKIE = "nord_session"
CSRF_COOKIE = "nord_csrf"


def create_app(data_dir, testing=False, *, secure_cookies=False,
               session_lifetime=12 * 60 * 60, clock=time.time,
               body_limit=1024 * 1024, quota=10 * 1024 * 1024,
               resources_dir=None, public_origin=None):
    resources = (Path(resources_dir).expanduser().resolve() if resources_dir is not None
                 else Path(__file__).resolve().parents[2] / "applications/Nord Write.app/Contents/Resources")
    app = Flask(__name__, static_folder=None)
    app.config.update(TESTING=testing, MAX_CONTENT_LENGTH=2 * 1024 * 1024,
                      TRUSTED_HOSTS=["localhost", "127.0.0.1", "[::1]"],
                      SECURE_COOKIES=secure_cookies)
    if public_origin:
        url = urlsplit(public_origin)
        if (url.scheme != "https" or not url.hostname or url.username or url.password
                or url.path or url.query or url.fragment or not secure_cookies):
            raise ValueError("Configure one HTTPS origin and enable secure cookies.")
        app.config["TRUSTED_HOSTS"] = [url.hostname]
    store = SQLiteStore(data_dir)
    accounts = Accounts(store, lifetime=session_lifetime, clock=clock)
    documents = Documents(store, clock=clock, body_limit=body_limit, quota=quota)
    app.extensions["nord_store"] = store
    app.extensions["nord_accounts"] = accounts
    app.extensions["nord_documents"] = documents
    attempts = defaultdict(deque)
    attempt_lock = threading.Lock()

    def cookie(response, name, value, **kwargs):
        response.set_cookie(name, value, httponly=True, secure=secure_cookies,
                            samesite="Lax", path="/", **kwargs)

    def csrf_token():
        token = request.cookies.get(CSRF_COOKIE, "")
        if len(token) != 43 or not token.isascii() or not all(c.isalnum() or c in "-_" for c in token):
            token = secrets.token_urlsafe(32)
        return token

    def payload():
        value = request.get_json(silent=True)
        if not isinstance(value, dict):
            raise ServiceError("invalid_json", "Send a JSON object with this request.")
        return value

    def owner():
        if not g.account:
            raise ServiceError("sign_in_required", "Sign in to access your cloud documents.", 401)
        expected = request.headers.get("X-Nord-Account")
        if expected is not None and expected != g.account["id"]:
            raise ServiceError("session_changed", "The signed-in account changed. Refresh your account session.", 409)
        return g.account["id"]

    def auth_limit():
        # Single-process loopback prototype protection. Public hosting needs a
        # shared limiter, abuse controls and verified account/recovery flows.
        if testing:
            return
        now = time.monotonic()
        key = request.remote_addr or "unknown"
        with attempt_lock:
            if len(attempts) > 1000:
                attempts.clear()
            queue = attempts[key]
            while queue and queue[0] <= now - 60:
                queue.popleft()
            if len(queue) >= 12:
                raise ServiceError("too_many_attempts", "Wait a minute before trying again.", 429)
            queue.append(now)

    @app.before_request
    def protect_request():
        if not request.path.startswith("/api/"):
            return
        g.account = accounts.current(request.cookies.get(SESSION_COOKIE))
        if request.method in ("POST", "PUT", "PATCH", "DELETE"):
            origin = request.headers.get("Origin")
            if origin and origin != (public_origin or f"{request.scheme}://{request.host}"):
                raise ServiceError("cross_origin", "This request must come from the writing application.", 403)
            if request.headers.get("Sec-Fetch-Site") == "cross-site":
                raise ServiceError("cross_origin", "This request must come from the writing application.", 403)
            expected = request.cookies.get(CSRF_COOKIE, "")
            supplied = request.headers.get("X-CSRF-Token", "")
            if (len(expected) != 43 or len(supplied) != 43 or not expected.isascii()
                    or not supplied.isascii() or not secrets.compare_digest(expected, supplied)):
                raise ServiceError("csrf_failed", "Refresh your account session and try again.", 403)
            # Requiring JSON also keeps ordinary HTML form posts out of the API.
            if request.method != "DELETE" and not request.is_json:
                raise ServiceError("invalid_json", "Send a JSON object with this request.", 415)

    @app.after_request
    def security_headers(response):
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
            "connect-src 'self'; worker-src 'self'; object-src 'none'; base-uri 'none'; "
            "frame-ancestors 'none'; form-action 'self'"
        )
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        response.headers["Cache-Control"] = "no-store" if request.path.startswith("/api/") else "no-cache"
        return response

    @app.errorhandler(ServiceError)
    def service_error(error):
        result = {"error": {"code": error.code, "message": error.message}}
        if error.document is not None:
            result["document"] = error.document
        return jsonify(result), error.status

    @app.errorhandler(HTTPException)
    def http_error(error):
        message = "This request is too large." if error.code == 413 else "This request could not be completed."
        return jsonify(error={"code": f"http_{error.code}", "message": message}), error.code

    @app.get("/api/v1/session")
    def session_info():
        token = csrf_token()
        response = jsonify(account=g.account, csrf_token=token)
        cookie(response, CSRF_COOKIE, token)
        return response

    def signed_in(account):
        accounts.logout(request.cookies.get(SESSION_COOKIE))
        token = accounts.start_session(account["id"])
        csrf = secrets.token_urlsafe(32)
        response = jsonify(account=account, csrf_token=csrf)
        cookie(response, SESSION_COOKIE, token, max_age=session_lifetime)
        cookie(response, CSRF_COOKIE, csrf)
        return response

    @app.post("/api/v1/accounts")
    def register():
        auth_limit()
        data = payload()
        account = accounts.register(data.get("email"), data.get("password"), data.get("display_name"))
        response = signed_in(account)
        response.status_code = 201
        return response

    @app.post("/api/v1/session")
    def sign_in():
        auth_limit()
        data = payload()
        return signed_in(accounts.login(data.get("email"), data.get("password")))

    @app.delete("/api/v1/session")
    def sign_out():
        accounts.logout(request.cookies.get(SESSION_COOKIE))
        response = app.response_class(status=204)
        response.delete_cookie(SESSION_COOKIE, path="/", secure=secure_cookies, httponly=True, samesite="Lax")
        cookie(response, CSRF_COOKIE, secrets.token_urlsafe(32))
        return response

    @app.get("/api/v1/documents")
    def list_documents():
        return jsonify(documents=documents.list(owner()))

    @app.post("/api/v1/documents")
    def create_document():
        account_id = owner()
        data = payload()
        result = documents.create(account_id, data.get("id"), data.get("title"), data.get("body"))
        return jsonify(result), 201

    @app.get("/api/v1/documents/<document_id>")
    def get_document(document_id):
        return jsonify(documents.get(owner(), document_id))

    @app.put("/api/v1/documents/<document_id>")
    def update_document(document_id):
        account_id = owner()
        data = payload()
        return jsonify(documents.update(account_id, document_id, data.get("base_revision"),
                                         data.get("title"), data.get("body")))

    @app.delete("/api/v1/documents/<document_id>")
    def delete_document(document_id):
        account_id = owner()
        data = payload()
        return jsonify(documents.delete(account_id, document_id, data.get("base_revision")))

    @app.get("/api/v1/documents/<document_id>/versions")
    def document_versions(document_id):
        return jsonify(versions=documents.history(owner(), document_id))

    @app.get("/")
    @app.get("/index.html")
    def index():
        return send_from_directory(resources, "index.html")

    @app.get("/<name>")
    def static_asset(name):
        if name not in {"style.css", "app.js", "icon.svg", "service-worker.js"}:
            raise ServiceError("not_found", "That resource could not be found.", 404)
        response = send_from_directory(resources, name)
        if name == "service-worker.js":
            response.headers["Service-Worker-Allowed"] = "/"
        return response

    return app
