import os
import tempfile
import unittest
import uuid

from pathlib import Path

from nord_user_api.resource_grants import (
    AccessMode,
    GrantLifetime,
    ResourceKind,
    ResourceGrant,
    ResourcePermissionError,
)

from nord_user_api.document_portal import (
    DocumentPortalAdapter,
    FLAG_PERSISTENT,
    FLAG_DIRECTORY,
)


class MockPortal:

    def __init__(self):
        self.exports = []
        self.deleted = []

    def mount_point(self):
        return Path("/run/user/1000/doc")

    def export(self, fd, identity, flags, permissions):
        self.exports.append(
            (identity, flags, permissions)
        )

        return "1234abcd"

    def delete(self, identifier):
        self.deleted.append(identifier)


class ResourceGrantTest(unittest.TestCase):

    def setUp(self):
        self.portal = MockPortal()
        self.adapter = DocumentPortalAdapter(self.portal)
        self.session = uuid.uuid4()

    def session_grant(self, application="chatgpt"):
        return ResourceGrant(
            application,
            ResourceKind.FILE,
            AccessMode.READ,
            GrantLifetime.SESSION,
            self.session
        )

    def persistent_grant(
        self, kind=ResourceKind.FILE,
        access=AccessMode.READ
    ):
        return ResourceGrant(
            "chatgpt",
            kind,
            access,
            GrantLifetime.PERSISTENT
        )

    def test_session_identity_stable(self):
        self.assertEqual(
            self.session_grant().isolation_identity,
            self.session_grant().isolation_identity
        )

    def test_distinct_application_identities(self):
        self.assertNotEqual(
            self.session_grant().isolation_identity,
            self.session_grant("other-app").isolation_identity
        )

    def test_distinct_session_identities(self):
        first = self.session_grant()

        self.session = uuid.uuid4()

        self.assertNotEqual(
            first.isolation_identity,
            self.session_grant().isolation_identity
        )

    def test_persistent_identity_independent_of_session(self):
        first = self.persistent_grant()

        self.session = uuid.uuid4()

        self.assertEqual(
            first.isolation_identity,
            self.persistent_grant().isolation_identity
        )

        self.assertNotEqual(
            first.isolation_identity,
            self.session_grant().isolation_identity
        )

    def test_session_requires_identity(self):
        with self.assertRaises(ResourcePermissionError):
            ResourceGrant(
                "chatgpt",
                ResourceKind.FILE,
                AccessMode.READ,
                GrantLifetime.SESSION
            )

    def test_temporary_write_rejected(self):
        with self.assertRaises(ResourcePermissionError):
            ResourceGrant(
                "chatgpt",
                ResourceKind.FILE,
                AccessMode.READ_WRITE,
                GrantLifetime.SESSION,
                self.session
            )

    def test_temporary_working_copy_grant(self):
        grant = ResourceGrant(
            "chatgpt",
            ResourceKind.FILE,
            AccessMode.READ_WRITE,
            GrantLifetime.SESSION,
            self.session,
            working_copy=True,
        )

        self.assertEqual(grant.access, AccessMode.READ_WRITE)
        self.assertEqual(grant.lifetime, GrantLifetime.SESSION)
        self.assertTrue(grant.working_copy)

    def test_persistent_working_copy_rejected(self):
        with self.assertRaises(ResourcePermissionError):
            ResourceGrant(
                "chatgpt",
                ResourceKind.FILE,
                AccessMode.READ_WRITE,
                GrantLifetime.PERSISTENT,
                working_copy=True,
            )

    def test_temporary_directory_rejected(self):
        with self.assertRaises(ResourcePermissionError):
            ResourceGrant(
                "chatgpt",
                ResourceKind.DIRECTORY,
                AccessMode.READ,
                GrantLifetime.SESSION,
                self.session
            )

    def test_invalid_application_identity(self):
        with self.assertRaises(ResourcePermissionError):
            self.session_grant("../untrusted")

    def test_read_only_session_export(self):
        grant = self.session_grant()

        with tempfile.TemporaryFile() as document:
            resource = self.adapter.export(
                document.fileno(), grant
            )

        self.assertEqual(
            self.portal.exports,
            [(grant.isolation_identity, 0, ["read"])]
        )

        self.adapter.revoke(resource)

        self.assertEqual(
            self.portal.deleted, ["1234abcd"]
        )

    def test_persistent_write_export(self):
        grant = self.persistent_grant(
            access=AccessMode.READ_WRITE
        )

        with tempfile.TemporaryFile() as document:
            self.adapter.export(
                document.fileno(), grant
            )

        self.assertEqual(
            self.portal.exports,
            [(
                grant.isolation_identity,
                FLAG_PERSISTENT,
                ["read", "write"]
            )]
        )

    def test_temporary_working_copy_export(self):
        grant = ResourceGrant(
            "chatgpt",
            ResourceKind.FILE,
            AccessMode.READ_WRITE,
            GrantLifetime.SESSION,
            self.session,
            working_copy=True,
        )

        with tempfile.TemporaryFile() as document:
            self.adapter.export(document.fileno(), grant)

        self.assertEqual(
            self.portal.exports,
            [(grant.isolation_identity, 0, ["read", "write"])]
        )

    def test_session_directory_snapshot_grant_is_read_only(self):
        grant = ResourceGrant(
            "chatgpt",
            ResourceKind.DIRECTORY,
            AccessMode.READ,
            GrantLifetime.SESSION,
            self.session,
            directory_snapshot=True,
        )

        self.assertEqual(grant.kind, ResourceKind.DIRECTORY)
        self.assertEqual(grant.access, AccessMode.READ)
        self.assertFalse(grant.working_copy)
        self.assertTrue(grant.directory_snapshot)

    def test_directory_snapshot_cannot_authorize_writes(self):
        with self.assertRaises(ResourcePermissionError):
            ResourceGrant(
                "chatgpt",
                ResourceKind.DIRECTORY,
                AccessMode.READ_WRITE,
                GrantLifetime.SESSION,
                self.session,
                working_copy=True,
                directory_snapshot=True,
            )

    def test_directory_snapshot_marker_rejected_for_files(self):
        with self.assertRaises(ResourcePermissionError):
            ResourceGrant(
                "chatgpt",
                ResourceKind.FILE,
                AccessMode.READ,
                GrantLifetime.SESSION,
                self.session,
                directory_snapshot=True,
            )

    def test_persistent_directory_export(self):
        grant = self.persistent_grant(
            kind=ResourceKind.DIRECTORY
        )

        with tempfile.TemporaryDirectory() as directory:
            fd = os.open(
                directory,
                os.O_RDONLY | os.O_DIRECTORY
            )

            try:
                self.adapter.export(fd, grant)
            finally:
                os.close(fd)

        self.assertEqual(
            self.portal.exports,
            [(
                grant.isolation_identity,
                FLAG_PERSISTENT | FLAG_DIRECTORY,
                ["read"]
            )]
        )

    def test_descriptor_type_mismatch_rejected(self):
        with tempfile.TemporaryFile() as document:
            with self.assertRaises(ResourcePermissionError):
                self.adapter.export(
                    document.fileno(),
                    self.persistent_grant(
                        kind=ResourceKind.DIRECTORY
                    )
                )

        self.assertFalse(self.portal.exports)

    def test_special_file_rejected(self):
        reader, writer = os.pipe()

        try:
            with self.assertRaises(ResourcePermissionError):
                self.adapter.export(
                    reader, self.session_grant()
                )
        finally:
            os.close(reader)
            os.close(writer)

        self.assertFalse(self.portal.exports)

    def test_application_specific_view(self):
        grant = self.session_grant()

        self.assertEqual(
            self.adapter.view(grant),
            Path("/run/user/1000/doc/by-app")
            / grant.isolation_identity
        )


if __name__ == "__main__":
    unittest.main()
