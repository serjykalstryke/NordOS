"""Storage contract shared by domain services and replaceable persistence adapters."""

from dataclasses import dataclass
from typing import Protocol


class ServiceError(Exception):
    def __init__(self, code: str, message: str, status: int = 400, document=None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status
        self.document = document


@dataclass(frozen=True)
class Account:
    id: str
    email: str
    display_name: str
    password_hash: str

    def public(self):
        return {"id": self.id, "email": self.email, "display_name": self.display_name}


class Store(Protocol):
    """Writes enforce ownership, revisions and quota in one transaction.

    A storage implementation must not split a revision check from its write.
    IDs are opaque UUIDs, never database row numbers or host file paths.
    """

    def add_account(self, account: Account) -> None: ...
    def account_by_email(self, email: str) -> Account | None: ...
    def update_password_hash(self, account_id: str, password_hash: str) -> None: ...
    def add_session(self, token_hash: str, account_id: str, expires: float, now: float) -> None: ...
    def session_account(self, token_hash: str, now: float) -> Account | None: ...
    def revoke_session(self, token_hash: str) -> None: ...
    def list_documents(self, owner: str) -> list[dict]: ...
    def get_document(self, owner: str, document_id: str) -> dict: ...
    def create_document(self, owner: str, document_id: str, title: str, body: str,
                        timestamp: str, quota: int) -> dict: ...
    def update_document(self, owner: str, document_id: str, base_revision: int,
                        title: str, body: str, timestamp: str, quota: int) -> dict: ...
    def delete_document(self, owner: str, document_id: str, base_revision: int,
                        timestamp: str, quota: int) -> dict: ...
    def versions(self, owner: str, document_id: str) -> list[dict]: ...
