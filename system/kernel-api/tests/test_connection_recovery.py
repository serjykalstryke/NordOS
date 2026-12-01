import tempfile
import unittest
import uuid

from pathlib import Path

from nord_user_api.connections import ConnectionRegistry
from nord_user_api.document_portal import ExportedResource

from nord_user_api.resource_grants import (
    AccessMode,
    GrantLifetime,
    ResourceKind,
    ResourceGrant,
    ResourcePermissionError,
)


class RecoveryAdapter:

    def __init__(self):
        self.resources = {}
        self.interrupt_export = False
        self.interrupt_revoke = False

    def export(self, descriptor, grant):
        identifier = uuid.uuid4().hex[:8]

        resource = ExportedResource(grant, identifier)

        self.resources[identifier] = resource

        if self.interrupt_export:
            raise RuntimeError("Interrupted after portal export.")

        return resource

    def revoke(self, resource):
        if self.interrupt_revoke:
            raise RuntimeError("Interrupted before revocation.")

        self.resources.pop(resource.document_id, None)

    def list_connections(self, grant):
        return {
            identifier
            for identifier, resource in self.resources.items()
            if resource.grant.isolation_identity
            == grant.isolation_identity
        }

    def revoke_connection(self, grant, identifier):
        if identifier not in self.list_connections(grant):
            return

        self.revoke(self.resources[identifier])


class ConnectionRecoveryTest(unittest.TestCase):

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)

        self.root = Path(temporary.name)

        self.registry = ConnectionRegistry(
            self.root / "registry"
        )

        self.adapter = RecoveryAdapter()

        self.document = self.root / "Document.txt"
        self.document.write_text("Original content.")

    def grant(self, application="chatgpt"):
        return ResourceGrant(
            application,
            ResourceKind.FILE,
            AccessMode.READ,
            GrantLifetime.PERSISTENT
        )

    def connect(self, application="chatgpt"):
        with self.document.open("rb") as document:
            return self.registry.connect(
                document.fileno(),
                self.grant(application),
                self.document.name,
                self.adapter
            )

    def recover(self, application="chatgpt"):
        return self.registry.reconcile(
            application, self.adapter
        )

    def test_orphaned_export_revoked(self):
        self.adapter.interrupt_export = True

        with self.assertRaises(RuntimeError):
            self.connect()

        self.assertEqual(len(self.adapter.resources), 1)

        result = self.recover()

        self.assertEqual(
            result["recovered_transactions"], 1
        )

        self.assertEqual(result["revoked_permissions"], 1)
        self.assertFalse(self.adapter.resources)
        self.assertFalse(self.registry.list_connections())

    def test_interrupted_revocation_completed(self):
        identifier = self.connect()

        self.adapter.interrupt_revoke = True

        with self.assertRaises(RuntimeError):
            self.registry.revoke(
                identifier, self.adapter
            )

        self.adapter.interrupt_revoke = False

        self.recover()

        self.assertFalse(self.adapter.resources)
        self.assertFalse(self.registry.list_connections())

    def test_already_revoked_transaction_recovered(self):
        identifier = self.connect()

        self.adapter.interrupt_revoke = True

        with self.assertRaises(RuntimeError):
            self.registry.revoke(
                identifier, self.adapter
            )

        self.adapter.resources.clear()
        self.recover()

        self.assertFalse(self.registry.list_connections())

    def test_unrelated_connections_preserved(self):
        first = self.connect()
        second = self.connect("nord-write")

        self.adapter.interrupt_export = True

        with self.assertRaises(RuntimeError):
            self.connect()

        self.recover()

        records = self.registry.list_connections()

        self.assertEqual(
            {row["id"] for row in records},
            {first, second}
        )

        self.assertEqual(len(self.adapter.resources), 2)

    def test_missing_active_grant_fails_closed(self):
        self.connect()

        self.adapter.resources.clear()

        with self.assertRaises(ResourcePermissionError):
            self.recover()

        self.assertEqual(
            len(self.registry.list_connections()), 1
        )

    def test_failed_recovery_preserves_pending_record(self):
        self.adapter.interrupt_export = True

        with self.assertRaises(RuntimeError):
            self.connect()

        self.adapter.interrupt_revoke = True

        with self.assertRaises(RuntimeError):
            self.recover()

        records = self.registry.list_connections()

        self.assertEqual(records[0]["state"], "pending")

    def test_recovery_is_idempotent(self):
        self.connect()

        first = self.recover()
        second = self.recover()

        self.assertEqual(first, second)
        self.assertEqual(first["active_connections"], 1)

    def test_original_document_preserved(self):
        self.adapter.interrupt_export = True

        with self.assertRaises(RuntimeError):
            self.connect()

        self.recover()

        self.assertEqual(
            self.document.read_text(),
            "Original content."
        )


if __name__ == "__main__":
    unittest.main()
