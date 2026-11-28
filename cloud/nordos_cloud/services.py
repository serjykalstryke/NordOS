"""Account and document policy independent of Flask, SQLite and Linux."""

import hashlib
import re
import secrets
import time
import uuid
from datetime import datetime, timezone

from argon2 import PasswordHasher
from argon2.exceptions import VerificationError

from .contracts import Account, ServiceError, Store


def valid_unicode(value):
    try:
        value.encode("utf-8")
        return True
    except UnicodeEncodeError:
        return False


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


class Accounts:
    def __init__(self, store: Store, *, lifetime=12 * 60 * 60, clock=time.time):
        self.store = store
        self.lifetime = lifetime
        self.clock = clock
        self.hasher = PasswordHasher()
        # Unknown addresses still perform the password verification work.
        self.dummy_hash = self.hasher.hash(secrets.token_urlsafe(32))

    @staticmethod
    def email(value):
        if not isinstance(value, str):
            raise ServiceError("invalid_email", "Enter an email address.")
        value = value.strip().lower()
        if len(value) > 254 or not valid_unicode(value) or not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", value):
            raise ServiceError("invalid_email", "Enter a valid email address.")
        return value

    @staticmethod
    def password(value):
        if not isinstance(value, str) or not 12 <= len(value) <= 128 or not valid_unicode(value):
            raise ServiceError("invalid_password", "Use a password with 12 to 128 characters.")
        return value

    def register(self, email, password, display_name):
        email = self.email(email)
        password = self.password(password)
        if not isinstance(display_name, str) or not 1 <= len(display_name.strip()) <= 100 or not valid_unicode(display_name):
            raise ServiceError("invalid_name", "Enter a name with 1 to 100 characters.")
        account = Account(str(uuid.uuid4()), email, display_name.strip(), self.hasher.hash(password))
        self.store.add_account(account)
        return account.public()

    def login(self, email, password):
        # Use the same visible failure for an unknown address or incorrect password.
        try:
            email = self.email(email)
        except ServiceError:
            email = ""
        account = self.store.account_by_email(email)
        supplied = password if isinstance(password, str) and len(password) <= 128 and valid_unicode(password) else ""
        try:
            self.hasher.verify(account.password_hash if account else self.dummy_hash, supplied)
        except VerificationError:
            raise ServiceError("invalid_credentials", "The email or password is incorrect.", 401) from None
        if account is None:
            raise ServiceError("invalid_credentials", "The email or password is incorrect.", 401)
        if self.hasher.check_needs_rehash(account.password_hash):
            self.store.update_password_hash(account.id, self.hasher.hash(supplied))
        return account.public()

    def start_session(self, account_id):
        token = secrets.token_urlsafe(32)
        now = self.clock()
        self.store.add_session(token_hash(token), account_id, now + self.lifetime, now)
        return token

    def current(self, token):
        if not token or len(token) > 128:
            return None
        account = self.store.session_account(token_hash(token), self.clock())
        return account.public() if account else None

    def logout(self, token):
        if token and len(token) <= 128:
            self.store.revoke_session(token_hash(token))


class Documents:
    def __init__(self, store: Store, *, body_limit=1024 * 1024,
                 quota=10 * 1024 * 1024, clock=time.time):
        self.store = store
        self.body_limit = body_limit
        self.quota = quota
        self.clock = clock

    def timestamp(self):
        return datetime.fromtimestamp(self.clock(), timezone.utc).isoformat(timespec="microseconds")

    @staticmethod
    def identity(value):
        if not isinstance(value, str):
            raise ServiceError("invalid_id", "Use a UUID document identifier.")
        try:
            parsed = uuid.UUID(value)
        except (ValueError, AttributeError):
            raise ServiceError("invalid_id", "Use a UUID document identifier.") from None
        if str(parsed) != value:
            raise ServiceError("invalid_id", "Use a canonical UUID document identifier.")
        return value

    def content(self, title, body):
        if not isinstance(title, str) or not 1 <= len(title.strip()) <= 200 or not valid_unicode(title):
            raise ServiceError("invalid_title", "Use a title with 1 to 200 characters.")
        if not isinstance(body, str):
            raise ServiceError("invalid_body", "Document text must be a string.")
        try:
            size = len(body.encode("utf-8"))
        except UnicodeEncodeError:
            raise ServiceError("invalid_body", "Document text must contain valid Unicode.") from None
        if size > self.body_limit:
            raise ServiceError("document_too_large", "This document exceeds the 1 MiB text limit.", 413)
        return title.strip(), body

    @staticmethod
    def revision(value):
        if type(value) is not int or value < 1:
            raise ServiceError("invalid_revision", "Include the document's last saved revision.")
        return value

    def list(self, owner):
        return self.store.list_documents(owner)

    def get(self, owner, document_id):
        return self.store.get_document(owner, self.identity(document_id))

    def create(self, owner, document_id, title, body):
        document_id = self.identity(document_id)
        title, body = self.content(title, body)
        return self.store.create_document(owner, document_id, title, body, self.timestamp(), self.quota)

    def update(self, owner, document_id, base_revision, title, body):
        document_id = self.identity(document_id)
        base_revision = self.revision(base_revision)
        title, body = self.content(title, body)
        return self.store.update_document(owner, document_id, base_revision, title, body,
                                          self.timestamp(), self.quota)

    def delete(self, owner, document_id, base_revision):
        return self.store.delete_document(owner, self.identity(document_id),
                                          self.revision(base_revision), self.timestamp(), self.quota)

    def history(self, owner, document_id):
        return self.store.versions(owner, self.identity(document_id))
