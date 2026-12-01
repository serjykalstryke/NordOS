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


class MockAdapter:

    def __init__(self):
        self.resources = {}
        self.fail_export = False
        self.fail_revoke = False

    def export(self, descriptor, grant):
        if self.fail_export:
            raise RuntimeError("Export interrupted.")

        identifier = uuid.uuid4().hex[:8]

        resource = ExportedResource(grant, identifier)

        self.resources[identifier] = resource

        return resource

    def revoke(self, resource):
        if self.fail_revoke:
            raise RuntimeError("Revocation interrupted.")

        del self.resources[resource.document_id]


class ConnectionRegistryTest(unittest.TestCase):

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)

        self.root = Path(temporary.name)

        self.directory = self.root / "registry"

        self.registry = ConnectionRegistry(self.directory)
        self.adapter = MockAdapter()

        self.document = self.root / "Notes.txt"

        self.document.write_text("Personal document.")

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

    def test_persistent_connection(self):
        identifier = self.connect()

        reopened = ConnectionRegistry(self.directory)

        rows = reopened.list_connections()

        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["id"], identifier)
        self.assertEqual(rows[0]["application"], "chatgpt")
        self.assertEqual(rows[0]["state"], "active")
        self.assertEqual(rows[0]["access"], "read")

    def test_application_filter(self):
        self.connect("chatgpt")
        self.connect("nord-write")

        rows = self.registry.list_connections("chatgpt")

        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["application"], "chatgpt")

    def test_revocation_preserves_original(self):
        identifier = self.connect()

        self.registry.revoke(identifier, self.adapter)

        self.assertEqual(
            self.registry.list_connections(), []
        )

        self.assertEqual(self.adapter.resources, {})

        self.assertEqual(
            self.document.read_text(),
            "Personal document."
        )

    def test_unrelated_connection_preserved(self):
        first = self.connect("chatgpt")
        second = self.connect("nord-write")

        self.registry.revoke(first, self.adapter)

        rows = self.registry.list_connections()

        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["id"], second)

    def test_interrupted_export_recorded(self):
        self.adapter.fail_export = True

        with self.assertRaises(RuntimeError):
            self.connect()

        rows = self.registry.list_connections()

        self.assertEqual(rows[0]["state"], "pending")
        self.assertIsNone(rows[0]["document_id"])

        self.adapter.fail_export = False

        with self.assertRaises(ResourcePermissionError):
            self.connect()

    def test_interrupted_revocation_recorded(self):
        identifier = self.connect()

        self.adapter.fail_revoke = True

        with self.assertRaises(RuntimeError):
            self.registry.revoke(identifier, self.adapter)

        reopened = ConnectionRegistry(self.directory)

        rows = reopened.list_connections()

        self.assertEqual(rows[0]["state"], "revoking")
        self.assertIsNotNone(rows[0]["document_id"])

    def test_session_grant_rejected(self):
        grant = ResourceGrant(
            "chatgpt",
            ResourceKind.FILE,
            AccessMode.READ,
            GrantLifetime.SESSION,
            uuid.uuid4()
        )

        with self.document.open("rb") as document:
            with self.assertRaises(ResourcePermissionError):
                self.registry.connect(
                    document.fileno(),
                    grant,
                    self.document.name,
                    self.adapter
                )

    def test_insecure_registry_rejected(self):
        self.directory.chmod(0o777)

        with self.assertRaises(ResourcePermissionError):
            ConnectionRegistry(self.directory)

    def test_symlink_registry_rejected(self):
        link = self.root / "linked-registry"

        link.symlink_to(self.directory)

        with self.assertRaises(ResourcePermissionError):
            ConnectionRegistry(link)

    def test_unknown_connection_rejected(self):
        with self.assertRaises(ResourcePermissionError):
            self.registry.revoke(
                "nonexistent", self.adapter
            )


if __name__ == "__main__":
    unittest.main()
