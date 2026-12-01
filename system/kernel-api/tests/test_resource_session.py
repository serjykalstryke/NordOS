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
        self.fail_export = False
        self.fail_revoke = False

    def export(self, descriptor, grant):
        resource = ExportedResource(
            grant, uuid.uuid4().hex[:8]
        )

        self.resources[resource.document_id] = resource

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
