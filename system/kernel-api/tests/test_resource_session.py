import os
import tempfile
import unittest
import uuid

from nord_user_api.document_portal import ExportedResource

from nord_user_api.resource_session import ResourceSession

from nord_user_api.resource_grants import (
    ExecutionIdentity,
    ResourceGrant,
    ResourceKind,
    AccessMode,
    GrantLifetime,
    ResourcePermissionError,
)


class MockAdapter:

    def __init__(self):
        self.resources = {}
        self.descriptors = {}
        self.fail_export = False
        self.fail_revoke = False

    def export(self, descriptor, grant):
        resource = ExportedResource(
            grant, uuid.uuid4().hex[:8]
        )

        self.resources[resource.document_id] = resource

        if grant.working_copy:
            self.descriptors[resource.document_id] = os.dup(
                descriptor
            )

        if self.fail_export:
            raise RuntimeError("Interrupted export.")

        return resource

    def list_connections(self, grant):
        return {
            identifier
            for identifier, resource in self.resources.items()
            if resource.grant.isolation_identity
            == grant.isolation_identity
        }

    def revoke_connection(self, grant, identifier):
        if self.fail_revoke:
            raise RuntimeError("Interrupted revocation.")

        if identifier in self.list_connections(grant):
            self.resources.pop(identifier, None)

            descriptor = self.descriptors.pop(identifier, None)
            if descriptor is not None:
                os.close(descriptor)


class ResourceSessionTest(unittest.TestCase):

    def setUp(self):
        self.adapter = MockAdapter()

        self.identity = ExecutionIdentity.create("chatgpt")

        self.session = ResourceSession(
            self.identity, self.adapter
        )

        self.file = tempfile.TemporaryFile()
        self.addCleanup(self.file.close)

    def share(self, session=None):
        return (session or self.session).share_authorized_file(
            self.file.fileno()
        )

    def test_grant_matches_execution(self):
        resource = self.share()

        self.assertEqual(
            resource.grant.session,
            self.identity.session
        )

        self.assertEqual(
            resource.grant.access,
            AccessMode.READ
        )

    def test_working_copy_is_writable_and_preserves_original(self):
        self.file.write(b"original")
        self.file.flush()

        resource = self.session.create_working_copy(
            self.file.fileno(),
            "selected text.txt",
        )

        self.assertEqual(resource.grant.access, AccessMode.READ_WRITE)
        self.assertTrue(resource.grant.working_copy)

        working_copy = self.session._working_copies[0]
        working_copy_path = working_copy.name
        working_directory = self.session._working_copy_directory.name

        self.assertEqual(
            os.path.basename(working_copy_path),
            "selected text.txt",
        )

        exported_fd = self.adapter.descriptors[resource.document_id]
        self.assertEqual(
            os.path.basename(
                os.readlink(f"/proc/self/fd/{exported_fd}")
            ),
            "selected text.txt",
        )

        self.assertTrue(os.path.isfile(working_copy_path))
        self.assertNotEqual(os.path.dirname(working_copy_path), "/tmp")
        self.assertEqual(
            os.stat(working_copy_path).st_mode & 0o777,
            0o600,
        )
        self.assertEqual(
            os.stat(working_directory).st_mode & 0o777,
            0o700,
        )

        working_fd = self.adapter.descriptors[resource.document_id]

        self.assertEqual(os.pread(working_fd, 8, 0), b"original")

        os.pwrite(working_fd, b"modified", 0)

        self.assertEqual(os.pread(working_fd, 8, 0), b"modified")
        self.assertEqual(
            os.pread(self.file.fileno(), 8, 0),
            b"original",
        )

        self.session.close()

        self.assertTrue(working_copy.closed)
        self.assertFalse(os.path.exists(working_copy_path))
        self.assertFalse(os.path.exists(working_directory))
        self.assertFalse(self.adapter.resources)
        self.assertFalse(self.adapter.descriptors)

    def test_working_copy_rejects_nonregular_file(self):
        reader, writer = os.pipe()

        try:
            with self.assertRaises(ResourcePermissionError):
                self.session.create_working_copy(reader)
        finally:
            os.close(reader)
            os.close(writer)

    def test_closed_session_rejects_working_copy(self):
        self.session.close()

        with self.assertRaises(ResourcePermissionError):
            self.session.create_working_copy(
                self.file.fileno()
            )

    def test_working_copy_export_failure_is_cleaned_up(self):
        self.file.write(b"original")
        self.file.flush()
        self.adapter.fail_export = True

        with self.assertRaises(RuntimeError):
            self.session.create_working_copy(
                self.file.fileno()
            )

        working_copy_path = self.session._working_copies[0].name
        working_directory = self.session._working_copy_directory.name

        self.adapter.fail_export = False
        self.session.close()

        self.assertFalse(os.path.exists(working_copy_path))
        self.assertFalse(os.path.exists(working_directory))
        self.assertFalse(self.adapter.resources)
        self.assertFalse(self.adapter.descriptors)

    def test_normal_exit_revokes_permissions(self):
        with self.session:
            self.share()
            self.share()

        self.assertFalse(self.adapter.resources)

    def test_exceptional_exit_revokes_permissions(self):
        with self.assertRaises(RuntimeError):
            with self.session:
                self.share()
                raise RuntimeError("Application failed.")

        self.assertFalse(self.adapter.resources)

    def test_interrupted_export_is_revoked(self):
        self.adapter.fail_export = True

        with self.assertRaises(RuntimeError):
            with self.session:
                self.share()

        self.assertFalse(self.adapter.resources)

    def test_other_execution_preserved(self):
        other = ResourceSession(
            ExecutionIdentity.create("chatgpt"),
            self.adapter
        )

        resource = self.share(other)

        self.share()
        self.session.close()

        self.assertEqual(
            set(self.adapter.resources),
            {resource.document_id}
        )

        other.close()

    def test_persistent_connection_preserved(self):
        persistent = ResourceGrant(
            "chatgpt",
            ResourceKind.FILE,
            AccessMode.READ_WRITE,
            GrantLifetime.PERSISTENT
        )

        resource = self.adapter.export(
            self.file.fileno(), persistent
        )

        self.share()
        self.session.close()

        self.assertEqual(
            set(self.adapter.resources),
            {resource.document_id}
        )

    def test_closed_session_rejects_export(self):
        self.session.close()

        with self.assertRaises(ResourcePermissionError):
            self.share()

    def test_cleanup_can_be_retried(self):
        self.share()
        self.adapter.fail_revoke = True

        with self.assertRaises(RuntimeError):
            self.session.close()

        self.adapter.fail_revoke = False
        self.session.close()

        self.assertFalse(self.adapter.resources)

    def test_cleanup_is_idempotent(self):
        self.share()

        self.session.close()
        self.session.close()

        self.assertFalse(self.adapter.resources)


if __name__ == "__main__":
    unittest.main()
