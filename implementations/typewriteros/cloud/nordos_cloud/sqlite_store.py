"""SQLite reference adapter. No SQLite details escape the storage contract."""

import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path

from .contracts import Account, ServiceError


HISTORY_LIMIT = 20
DOCUMENT_LIMIT = 1000


class SQLiteStore:
    def __init__(self, data_dir):
        directory = Path(data_dir).expanduser()
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        directory.chmod(0o700)
        self.path = directory / "cloud.sqlite3"
        fd = os.open(self.path, os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0), 0o600)
        os.close(fd)
        self.path.chmod(0o600)
        with self.connection() as db:
            db.execute("PRAGMA journal_mode=WAL")
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version not in (0, 1):
                raise RuntimeError("This cloud database uses an unsupported schema version.")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS accounts (
                    id TEXT PRIMARY KEY, email TEXT NOT NULL UNIQUE,
                    display_name TEXT NOT NULL, password_hash TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS sessions (
                    token_hash TEXT PRIMARY KEY, account_id TEXT NOT NULL REFERENCES accounts(id),
                    expires REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS session_expiry ON sessions(expires);
                CREATE TABLE IF NOT EXISTS documents (
                    id TEXT PRIMARY KEY, owner TEXT NOT NULL REFERENCES accounts(id),
                    title TEXT NOT NULL, body TEXT NOT NULL, revision INTEGER NOT NULL,
                    updated_at TEXT NOT NULL, deleted_at TEXT
                );
                CREATE INDEX IF NOT EXISTS document_owner ON documents(owner);
                CREATE TABLE IF NOT EXISTS versions (
                    document_id TEXT NOT NULL REFERENCES documents(id), revision INTEGER NOT NULL,
                    title TEXT NOT NULL, body TEXT NOT NULL, updated_at TEXT NOT NULL, deleted_at TEXT,
                    PRIMARY KEY (document_id, revision)
                );
                PRAGMA user_version=1;
            """)

    @contextmanager
    def connection(self, *, write=False):
        db = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA busy_timeout=10000")
        try:
            if write:
                db.execute("BEGIN IMMEDIATE")
            yield db
            if write:
                db.commit()
        except BaseException:
            if write:
                db.rollback()
            raise
        finally:
            db.close()

    @staticmethod
    def account(row):
        return Account(**dict(row)) if row else None

    def add_account(self, account):
        try:
            with self.connection(write=True) as db:
                db.execute("INSERT INTO accounts VALUES (?, ?, ?, ?)",
                           (account.id, account.email, account.display_name, account.password_hash))
        except sqlite3.IntegrityError:
            raise ServiceError("email_in_use", "An account already uses that email address.", 409) from None

    def account_by_email(self, email):
        with self.connection() as db:
            return self.account(db.execute("SELECT * FROM accounts WHERE email=?", (email,)).fetchone())

    def update_password_hash(self, account_id, password_hash):
        with self.connection(write=True) as db:
            db.execute("UPDATE accounts SET password_hash=? WHERE id=?", (password_hash, account_id))

    def add_session(self, token_hash, account_id, expires, now):
        with self.connection(write=True) as db:
            db.execute("INSERT INTO sessions VALUES (?, ?, ?)", (token_hash, account_id, expires))
            # Remove expired sessions without persisting an ever-growing token table.
            db.execute("DELETE FROM sessions WHERE expires<=?", (now,))
            # Bound retained simultaneous sessions for a reference account.
            db.execute("""DELETE FROM sessions WHERE account_id=? AND token_hash NOT IN
                       (SELECT token_hash FROM sessions WHERE account_id=? ORDER BY expires DESC LIMIT 20)""",
                       (account_id, account_id))

    def session_account(self, token_hash, now):
        with self.connection() as db:
            return self.account(db.execute("""SELECT a.* FROM accounts a JOIN sessions s
                                ON s.account_id=a.id WHERE s.token_hash=? AND s.expires>?""",
                                           (token_hash, now)).fetchone())

    def revoke_session(self, token_hash):
        with self.connection(write=True) as db:
            db.execute("DELETE FROM sessions WHERE token_hash=?", (token_hash,))

    @staticmethod
    def document(row):
        return {key: row[key] for key in ("id", "title", "body", "revision", "updated_at", "deleted_at")}

    def owned(self, db, owner, document_id):
        row = db.execute("SELECT * FROM documents WHERE id=? AND owner=?", (document_id, owner)).fetchone()
        if not row:
            raise ServiceError("not_found", "That document could not be found.", 404)
        return self.document(row)

    @staticmethod
    def check_revision(document, base_revision):
        if document["revision"] != base_revision:
            raise ServiceError("revision_conflict", "A newer cloud revision is available. Your draft is preserved.",
                               409, document)

    def list_documents(self, owner):
        with self.connection() as db:
            return [dict(row) for row in db.execute("""SELECT id,title,revision,updated_at,deleted_at
                    FROM documents WHERE owner=? ORDER BY updated_at DESC, id""", (owner,))]

    def get_document(self, owner, document_id):
        with self.connection() as db:
            return self.owned(db, owner, document_id)

    def snapshot(self, db, owner, document, quota):
        db.execute("INSERT INTO versions VALUES (?, ?, ?, ?, ?, ?)",
                   (document["id"], document["revision"], document["title"], document["body"],
                    document["updated_at"], document["deleted_at"]))
        db.execute("""DELETE FROM versions WHERE document_id=? AND revision NOT IN
                    (SELECT revision FROM versions WHERE document_id=? ORDER BY revision DESC LIMIT ?)""",
                   (document["id"], document["id"], HISTORY_LIMIT))
        # Quota includes retained snapshots and tombstones, not only the current text.
        used = db.execute("""SELECT COALESCE(SUM(length(CAST(v.body AS BLOB)) +
                            length(CAST(v.title AS BLOB))),0) FROM versions v JOIN documents d
                            ON d.id=v.document_id WHERE d.owner=?""", (owner,)).fetchone()[0]
        if used > quota:
            raise ServiceError("storage_full", "Your cloud storage is full. This draft remains on your device.", 413)

    def create_document(self, owner, document_id, title, body, timestamp, quota):
        with self.connection(write=True) as db:
            existing = db.execute("SELECT owner FROM documents WHERE id=?", (document_id,)).fetchone()
            if existing:
                current = self.owned(db, owner, document_id)
                if current["title"] == title and current["body"] == body and not current["deleted_at"]:
                    return current
                raise ServiceError("revision_conflict", "A cloud document already uses this identifier.", 409, current)
            count = db.execute("SELECT count(*) FROM documents WHERE owner=?", (owner,)).fetchone()[0]
            if count >= DOCUMENT_LIMIT:
                raise ServiceError("document_limit", "This account has reached its document limit.", 413)
            db.execute("INSERT INTO documents VALUES (?, ?, ?, ?, 1, ?, NULL)",
                       (document_id, owner, title, body, timestamp))
            document = self.owned(db, owner, document_id)
            self.snapshot(db, owner, document, quota)
            return document

    def update_document(self, owner, document_id, base_revision, title, body, timestamp, quota):
        with self.connection(write=True) as db:
            current = self.owned(db, owner, document_id)
            self.check_revision(current, base_revision)
            # A PUT of identical active text has no new revision and consumes no history quota.
            if current["title"] == title and current["body"] == body and not current["deleted_at"]:
                return current
            db.execute("""UPDATE documents SET title=?,body=?,revision=revision+1,
                          updated_at=?,deleted_at=NULL WHERE id=? AND owner=?""",
                       (title, body, timestamp, document_id, owner))
            document = self.owned(db, owner, document_id)
            self.snapshot(db, owner, document, quota)
            return document

    def delete_document(self, owner, document_id, base_revision, timestamp, quota):
        with self.connection(write=True) as db:
            current = self.owned(db, owner, document_id)
            self.check_revision(current, base_revision)
            if current["deleted_at"]:
                return current
            db.execute("UPDATE documents SET body='',revision=revision+1,updated_at=?,deleted_at=? WHERE id=? AND owner=?",
                       (timestamp, timestamp, document_id, owner))
            document = self.owned(db, owner, document_id)
            # The previous full text is already in history. Tombstones hold no body,
            # so deletion always works even when the text snapshot quota is full.
            self.snapshot(db, owner, document, 2**63 - 1)
            return document

    def versions(self, owner, document_id):
        with self.connection() as db:
            self.owned(db, owner, document_id)
            rows = db.execute("SELECT * FROM versions WHERE document_id=? ORDER BY revision DESC", (document_id,))
            return [{"id": row["document_id"], "title": row["title"], "body": row["body"],
                     "revision": row["revision"], "updated_at": row["updated_at"], "deleted_at": row["deleted_at"]}
                    for row in rows]
