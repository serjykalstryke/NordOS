import tempfile
import unittest

from pathlib import Path
from types import SimpleNamespace

from nord_user_api.permission_manager import PermissionManager
from nord_user_api.permission_registry import PermissionRegistry
from nord_user_api.resource_grants import ResourcePermissionError


class FakeConnectionRegistry:
    def __init__(self, records):
        self.records = records
        self.revoked = []

    def list_connections(self, application=None):
        return [
            dict(row) for row in self.records
            if application is None or row["application"] == application
        ]

    def revoke(self, identifier, adapter):
        self.revoked.append(identifier)
        self.records = [
            row for row in self.records
            if row["id"] != identifier
        ]


class PermissionManagerRevocationTest(unittest.TestCase):

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)

        self.permissions = PermissionRegistry(
            Path(self.temporary.name) / "permissions.sqlite3"
        )

        self.identifier = "connection-123"
        self.application = "test.application"
        self.resource = "/home/test/Documents/notes.txt"

        self.permissions.grant(
            self.application,
            "resources.share",
            "file",
            self.resource,
            "read_write",
            self.identifier,
        )

        self.connections = FakeConnectionRegistry([
            {
                "id": self.identifier,
                "application": self.application,
                "state": "active",
            }
        ])

        self.adapter = object()

        self.execution = SimpleNamespace(
            identity=SimpleNamespace(application=self.application),
            registry=self.connections,
            adapter=self.adapter,
        )

        self.manager = PermissionManager(
            lambda permission: True,
            permission_registry=self.permissions,
        )

    def test_revokes_resource_and_permission(self):
        self.assertTrue(
            self.manager.revoke_connection(
                self.execution,
                self.identifier,
            )
        )

        self.assertEqual(
            self.connections.revoked,
            [self.identifier],
        )

        self.assertIsNone(
            self.permissions.find(
                self.application,
                "resources.share",
                "file",
                self.resource,
                "read",
            )
        )

    def test_other_application_cannot_revoke_connection(self):
        self.execution.identity.application = "other.application"

        self.assertFalse(
            self.manager.revoke_connection(
                self.execution,
                self.identifier,
            )
        )

        self.assertEqual(self.connections.revoked, [])

    def test_missing_connection_is_rejected(self):
        self.assertFalse(
            self.manager.revoke_connection(
                self.execution,
                "unknown-connection",
            )
        )

    def test_permission_sync_failure_is_reported(self):
        class BrokenPermissionRegistry:
            def revoke_connection(self, identifier):
                raise RuntimeError("Database unavailable")

        self.manager._permission_registry = BrokenPermissionRegistry()

        with self.assertRaises(ResourcePermissionError):
            self.manager.revoke_connection(
                self.execution,
                self.identifier,
            )

        # The actual resource was revoked first.
        self.assertEqual(
            self.connections.revoked,
            [self.identifier],
        )


if __name__ == "__main__":
    unittest.main()
