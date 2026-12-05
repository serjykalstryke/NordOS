import stat
import tempfile
import unittest

from pathlib import Path

from nord_user_api.permission_registry import (
    PermissionRegistry,
    PermissionRegistryError,
)


class PermissionRegistryTest(unittest.TestCase):

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)

        self.database = Path(self.temporary.name) / "permissions.sqlite3"
        self.registry = PermissionRegistry(self.database)

        self.application = "test.application"
        self.capability = "documents.access"
        self.resource = "/home/test/Documents/notes.txt"

    def grant(self, access="read_write"):
        return self.registry.grant(
            self.application,
            self.capability,
            "file",
            self.resource,
            access,
            "connection-123",
        )

    def find(self, application=None, scope=None, access="read"):
        return self.registry.find(
            application or self.application,
            self.capability,
            "file",
            scope or self.resource,
            access,
        )

    def test_persistent_grant(self):
        self.grant()

        reopened = PermissionRegistry(self.database)

        self.assertIsNotNone(
            reopened.find(
                self.application,
                self.capability,
                "file",
                self.resource,
                "read",
            )
        )

    def test_application_isolation(self):
        self.grant()

        self.assertIsNone(
            self.find(application="other.application")
        )

    def test_exact_resource_scope(self):
        self.grant()

        self.assertIsNone(
            self.find(scope="/home/test/Documents/other.txt")
        )

    def test_read_write_grant_allows_read_and_write(self):
        self.grant()

        self.assertIsNotNone(self.find(access="read"))
        self.assertIsNotNone(self.find(access="write"))
        self.assertIsNotNone(self.find(access="read_write"))

    def test_read_only_grant_cannot_authorize_write(self):
        self.grant(access="read")

        self.assertIsNotNone(self.find(access="read"))
        self.assertIsNone(self.find(access="write"))

    def test_write_only_grant_cannot_authorize_read(self):
        self.grant(access="write")

        self.assertIsNotNone(self.find(access="write"))
        self.assertIsNone(self.find(access="read"))

    def test_revocation(self):
        identifier = self.grant()

        self.assertTrue(self.registry.revoke(identifier))
        self.assertIsNone(self.find())

        self.assertFalse(self.registry.revoke(identifier))

    def test_revoked_records_can_be_inspected(self):
        identifier = self.grant()
        self.registry.revoke(identifier)

        records = self.registry.list_permissions(
            self.application,
            include_revoked=True,
        )

        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["state"], "revoked")

    def test_connection_id_is_recorded(self):
        self.grant()

        record = self.find()

        self.assertEqual(
            record["connection_id"],
            "connection-123",
        )

    def test_invalid_access_rejected(self):
        with self.assertRaises(PermissionRegistryError):
            self.registry.grant(
                self.application,
                self.capability,
                "file",
                self.resource,
                "unrestricted",
            )

    def test_connection_revocation(self):
        self.grant()

        self.registry.grant(
            self.application,
            self.capability,
            "file",
            self.resource,
            "read_write",
            "connection-456",
        )

        self.assertEqual(
            self.registry.revoke_connection("connection-123"),
            1,
        )

        record = self.find()

        self.assertEqual(
            record["connection_id"],
            "connection-456",
        )

        self.assertEqual(
            self.registry.revoke_connection("connection-123"),
            0,
        )

    def test_connection_revocation_rejects_invalid_identifier(self):
        with self.assertRaises(PermissionRegistryError):
            self.registry.revoke_connection("")

    def test_private_database_permissions(self):
        mode = stat.S_IMODE(self.database.stat().st_mode)
        self.assertEqual(mode, 0o600)


if __name__ == "__main__":
    unittest.main()
