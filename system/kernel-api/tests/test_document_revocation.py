"""Persistent document permission lifecycle tests."""

import os
import unittest

from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from nord_user_api.permission_manager import PermissionManager
from nord_user_api.permission_registry import PermissionRegistry
from nord_user_api.resource_grants import (
    ExecutionIdentity,
    ResourcePermissionError,
)
from nord_user_api.resource_session import ResourceSession

from test_resource_session import MockAdapter


class DocumentRevocationTest(unittest.TestCase):

    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)

        self.home = Path(directory.name)
        self.document = self.home / "Documents" / "Writing.md"
        self.document.parent.mkdir()
        self.document.write_bytes(b"original")

        self.registry = PermissionRegistry(
            self.home / "broker" / "permissions.sqlite3"
        )

        self.manager = PermissionManager(
            lambda request: False,
            self.registry,
            home=self.home,
        )

        # Represent a separate trusted Settings process.
        self.settings = PermissionManager(
            lambda request: False,
            PermissionRegistry(self.registry.database),
            home=self.home,
        )

        self.application = "nord-write"
        self.permission = self.grant()

    def grant(self):
        return self.registry.grant(
            self.application,
            "documents.sync",
            "file",
            str(self.document),
            "write",
        )

    @contextmanager
    def execution(self):
        identity = ExecutionIdentity.create(self.application)
        adapter = MockAdapter()

        with ResourceSession(identity, adapter) as session:
            execution = SimpleNamespace(
                identity=identity,
                adapter=adapter,
                session=session,
                provisioned_documents={},
            )

            execution.provisioned_documents = (
                self.manager.provision_persistent_documents(execution)
            )

            yield execution

    def document_id(self, execution):
        return execution.provisioned_documents[
            self.document
        ].parent.name

    def edit(self, execution, identifier, content):
        descriptor = execution.adapter.descriptors[identifier]
        os.ftruncate(descriptor, 0)
        os.pwrite(descriptor, content, 0)

    def revoke(self):
        self.assertTrue(
            self.settings.revoke_document_permission(
                self.application, self.permission
            )
        )

    def recovery_contents(self):
        return [
            path.read_bytes()
            for path in (
                self.home / ".local/share/nordos/recovery"
            ).glob("*.recovery")
        ]

    def test_wrong_application_cannot_revoke_permission(self):
        self.assertFalse(
            self.settings.revoke_document_permission(
                "other-app", self.permission
            )
        )

        self.assertEqual(
            len(self.registry.list_permissions(self.application)), 1
        )


    def delete_document(self, execution, approved):
        import json

        from nord_user_api.api import UserAPI
        from nord_user_api.confined_session import SessionBroker

        authorizer = lambda permission: approved

        api = UserAPI(
            home=self.home,
            authorizer=authorizer,
        )

        api.permission_manager = PermissionManager(
            authorizer,
            self.registry,
            home=self.home,
        )

        broker = SessionBroker(
            api,
            self.application,
            execution_identity=execution.identity,
            execution=execution,
        )

        return broker.handle(json.dumps({
            "version": 1,
            "operation": "documents.delete",
            "folder": "",
            "filename": self.document.name,
        }).encode())

    def test_denied_deletion_preserves_persistent_permission(self):
        with self.execution() as execution:
            response = self.delete_document(execution, False)

            self.assertFalse(response["ok"], response)
            self.assertEqual(
                self.document.read_bytes(), b"original"
            )

        with self.execution() as execution:
            self.assertIn(
                self.document,
                execution.provisioned_documents,
            )

    def test_deleted_document_permission_cannot_authorize_replacement(self):
        other_permission = self.registry.grant(
            "other-app",
            "documents.sync",
            "file",
            str(self.document),
            "write",
        )

        with self.execution() as execution:
            response = self.delete_document(execution, True)
            self.assertTrue(response["ok"], response)
            self.assertFalse(self.document.exists())

        self.document.write_bytes(b"new unrelated document")

        with self.execution() as execution:
            self.assertNotIn(
                self.document,
                execution.provisioned_documents,
                "A deleted document grant authorized a replacement.",
            )

        for application, identifier in (
            (self.application, self.permission),
            ("other-app", other_permission),
        ):
            self.assertFalse(any(
                record["id"] == identifier
                for record in self.registry.list_permissions(
                    application
                )
            ))

    def test_registry_failure_prevents_document_deletion(self):
        from unittest.mock import patch

        with self.execution() as execution:
            with patch.object(
                self.registry,
                "revoke_document_permissions",
                side_effect=RuntimeError("Registry unavailable"),
            ):
                response = self.delete_document(execution, True)

            self.assertFalse(response["ok"], response)
            self.assertEqual(
                self.document.read_bytes(), b"original"
            )

        self.assertTrue(any(
            record["id"] == self.permission
            for record in self.registry.list_permissions(
                self.application
            )
        ))


    def test_busy_directory_blocks_persistent_provisioning(self):
        import fcntl
        from unittest.mock import Mock, patch

        self.revoke()

        descriptor = os.open(
            self.document.parent,
            os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC,
        )

        try:
            fcntl.flock(
                descriptor,
                fcntl.LOCK_EX | fcntl.LOCK_NB,
            )

            with self.assertRaises(BlockingIOError):
                self.manager.grant_document_permission(
                    self.application,
                    self.document,
                )

            authorizer = Mock()
            authorizer.select_persistent_file.return_value = (
                self.document, "persistent"
            )

            with self.execution() as execution:
                with patch.object(
                    self.manager, "_authorizer", authorizer
                ):
                    result = self.manager.provision_capability(
                        execution,
                        "documents.sync",
                        "file",
                        "write",
                        "persistent",
                    )

                self.assertIsNone(result)
                self.assertFalse(execution.adapter.resources)

            self.assertEqual(
                self.registry.list_permissions(
                    self.application
                ),
                [],
            )

        finally:
            os.close(descriptor)

        identifier = self.manager.grant_document_permission(
            self.application,
            self.document,
        )

        self.assertIsNotNone(identifier)

    def test_busy_directory_blocks_restored_document_grant(self):
        import fcntl

        descriptor = os.open(
            self.document.parent,
            os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC,
        )

        try:
            fcntl.flock(
                descriptor,
                fcntl.LOCK_EX | fcntl.LOCK_NB,
            )

            with self.execution() as execution:
                self.assertEqual(
                    execution.provisioned_documents, {}
                )
                self.assertFalse(execution.adapter.resources)

        finally:
            os.close(descriptor)

        with self.execution() as execution:
            self.assertIn(
                self.document,
                execution.provisioned_documents,
            )

    def test_stale_permission_snapshot_cannot_grant_replacement(self):
        from unittest.mock import patch

        stale = self.registry.list_permissions(
            self.application
        )

        self.revoke()

        self.document.unlink()
        self.document.write_bytes(b"replacement document")

        with patch.object(
            self.registry,
            "list_permissions",
            return_value=stale,
        ):
            with self.execution() as execution:
                self.assertEqual(
                    execution.provisioned_documents, {}
                )
                self.assertFalse(execution.adapter.resources)

        self.assertEqual(
            self.document.read_bytes(),
            b"replacement document",
        )

    def test_revocation_excludes_document_on_launch(self):
        self.revoke()

        with self.execution() as execution:
            self.assertEqual(execution.provisioned_documents, {})
            self.assertEqual(
                self.manager.persistent_document_catalog(execution), []
            )

    def test_revocation_blocks_explicit_save(self):
        with self.execution() as execution:
            identifier = self.document_id(execution)
            self.edit(execution, identifier, b"pending changes")

            self.revoke()

            with self.assertRaises(ResourcePermissionError):
                execution.session.commit_document(identifier)

            self.assertEqual(self.document.read_bytes(), b"original")

    def test_active_revocation_withdraws_working_copy(self):
        with self.execution() as execution:
            identifier = self.document_id(execution)

            descriptor = execution.adapter.descriptors[identifier]
            copy_path = Path(
                os.readlink(f"/proc/self/fd/{descriptor}")
            )

            self.edit(execution, identifier, b"pending changes")
            self.revoke()

            removed = self.manager.reconcile_document_revocations(
                execution
            )

            self.assertIn(identifier, removed)
            self.assertFalse(copy_path.exists())
            self.assertNotIn(identifier, execution.adapter.resources)

            self.assertEqual(execution.provisioned_documents, {})
            self.assertEqual(
                self.manager.persistent_document_catalog(execution), []
            )

            self.assertIn(
                b"pending changes", self.recovery_contents()
            )

        self.assertEqual(self.document.read_bytes(), b"original")

    def test_revocation_blocks_close_synchronization(self):
        with self.execution() as execution:
            identifier = self.document_id(execution)
            self.edit(execution, identifier, b"pending close save")

            self.revoke()

        self.assertEqual(self.document.read_bytes(), b"original")
        self.assertIn(
            b"pending close save", self.recovery_contents()
        )

    def test_revocation_preserves_previously_committed_changes(self):
        with self.execution() as execution:
            identifier = self.document_id(execution)

            self.edit(execution, identifier, b"committed changes")
            execution.session.commit_document(identifier)

            self.edit(execution, identifier, b"unsynchronized changes")
            self.revoke()

        self.assertEqual(
            self.document.read_bytes(), b"committed changes"
        )
        self.assertIn(
            b"unsynchronized changes", self.recovery_contents()
        )

    def test_reauthorization_does_not_reactivate_old_session(self):
        with self.execution() as execution:
            identifier = self.document_id(execution)

            self.revoke()
            new_permission = self.grant()

            self.assertNotEqual(new_permission, self.permission)

            self.edit(execution, identifier, b"revoked session")

            with self.assertRaises(ResourcePermissionError):
                execution.session.commit_document(identifier)

            self.manager.reconcile_document_revocations(execution)

        with self.execution() as execution:
            identifier = self.document_id(execution)

            self.assertEqual(
                execution.session.document_permission_id(identifier),
                new_permission,
            )

            self.edit(execution, identifier, b"authorized again")

        self.assertEqual(
            self.document.read_bytes(), b"authorized again"
        )


    def session_catalog(self, execution):
        import json

        from nord_user_api.api import API_VERSION
        from nord_user_api.confined_session import SessionBroker

        broker = SessionBroker(
            SimpleNamespace(permission_manager=self.manager),
            self.application,
            execution_identity=execution.identity,
            execution=execution,
        )

        response = broker.handle(json.dumps({
            "version": API_VERSION,
            "operation": "documents.session",
        }).encode())

        self.assertTrue(response["ok"], response)
        return response["result"]

    def test_catalog_reports_active_revocation(self):
        with self.execution() as execution:
            before = self.session_catalog(execution)

            self.assertEqual(len(before["documents"]), 1)
            self.assertEqual(before["revoked_permission_ids"], [])

            self.revoke()

            after = self.session_catalog(execution)

            self.assertEqual(after["documents"], [])
            self.assertEqual(
                after["revoked_permission_ids"],
                [str(self.permission)],
            )

    def test_catalog_reports_revocation_after_relaunch(self):
        self.revoke()

        with self.execution() as execution:
            result = self.session_catalog(execution)

            self.assertEqual(result["documents"], [])
            self.assertEqual(
                result["revoked_permission_ids"],
                [str(self.permission)],
            )

    def test_catalog_isolates_other_application_revocations(self):
        other = self.registry.grant(
            "other-app",
            "documents.sync",
            "file",
            str(self.document),
            "write",
        )

        self.assertTrue(
            self.settings.revoke_document_permission(
                "other-app", other
            )
        )

        with self.execution() as execution:
            result = self.session_catalog(execution)

            self.assertEqual(len(result["documents"]), 1)
            self.assertEqual(result["revoked_permission_ids"], [])


    def test_trusted_management_grants_document_access(self):
        application = "unmodified-linux-app"

        identifier = self.settings.grant_document_permission(
            application, self.document
        )

        records = self.registry.list_permissions(application)

        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["id"], identifier)
        self.assertIsNone(records[0]["connection_id"])

        self.assertEqual(
            self.settings.grant_document_permission(
                application, self.document
            ),
            identifier,
        )

    def test_virtual_home_projection(self):
        with self.execution() as execution:
            projection = self.manager.virtual_home_projection(
                execution
            )

            self.assertEqual(
                set(projection),
                {Path("Documents/Writing.md")},
            )

            target = projection[Path("Documents/Writing.md")]

            self.assertNotEqual(target, self.document)

            self.assertEqual(
                target.parent.parent,
                Path("/run/nord/user-space/Session"),
            )

    def test_revoked_document_excluded_from_home_projection(self):
        with self.execution() as execution:
            self.revoke()

            self.assertEqual(
                self.manager.virtual_home_projection(execution),
                {},
            )

    def test_unauthorized_documents_excluded_from_projection(self):
        unauthorized = self.document.parent / "Private.md"
        unauthorized.write_bytes(b"private")

        with self.execution() as execution:
            projection = self.manager.virtual_home_projection(
                execution
            )

            self.assertNotIn(
                Path("Documents/Private.md"),
                projection,
            )


    def test_read_only_share_uses_independent_copy(self):
        from unittest.mock import patch
        from nord_user_api.file_transfer import selected_file
        from nord_user_api.permission_manager import FileShareAuthorization

        with self.execution() as execution:
            authorization = FileShareAuthorization(
                self.application,
                execution.identity.session,
                self.document,
                0,
                "read",
            )

            exported = []
            original_export = execution.adapter.export

            def capture_export(descriptor, grant):
                duplicate = os.dup(descriptor)
                self.addCleanup(os.close, duplicate)
                exported.append(duplicate)
                return original_export(descriptor, grant)

            with patch.object(
                execution.adapter,
                "export",
                side_effect=capture_export,
            ):
                with selected_file(self.document, self.home) as (
                    descriptor, parent
                ):
                    virtual_path = self.manager.grant_file_share(
                        execution,
                        self.home,
                        self.document,
                        descriptor,
                        parent,
                        authorization,
                    )

            self.assertIsNotNone(virtual_path)
            self.assertEqual(len(exported), 1)

            descriptor = exported[0]

            original_info = self.document.stat()
            copy_info = os.fstat(descriptor)

            self.assertNotEqual(
                (original_info.st_dev, original_info.st_ino),
                (copy_info.st_dev, copy_info.st_ino),
            )

            self.assertEqual(
                os.pread(descriptor, 65536, 0),
                b"original",
            )

            self.document.write_bytes(b"external change")

            self.assertEqual(
                os.pread(descriptor, 65536, 0),
                b"original",
            )

            with self.assertRaises(OSError):
                os.pwrite(descriptor, b"forbidden", 0)

        self.assertEqual(
            self.document.read_bytes(),
            b"external change",
        )

    def test_legacy_direct_connections_are_denied(self):
        from nord_user_api.file_transfer import selected_file
        from nord_user_api.permission_manager import FileShareAuthorization

        with self.execution() as execution:
            for decision in (3, 4, 5, 6):
                authorization = FileShareAuthorization(
                    self.application,
                    execution.identity.session,
                    self.document,
                    decision,
                    "read",
                )

                with selected_file(self.document, self.home) as (
                    descriptor, parent
                ):
                    result = self.manager.grant_file_share(
                        execution,
                        self.home,
                        self.document,
                        descriptor,
                        parent,
                        authorization,
                    )

                self.assertIsNone(result)


    def test_atomic_working_copy_replacement(self):
        with self.execution() as execution:
            identifier = self.document_id(execution)

            path = execution.session.writeback_watch_paths(
                [identifier]
            )[identifier]

            previous_inode = path.stat().st_ino

            replacement = path.with_name("temporary-save")
            replacement.write_bytes(b"atomic save")
            replacement.chmod(0o600)

            os.replace(replacement, path)

            self.assertNotEqual(
                previous_inode,
                path.stat().st_ino,
            )

            self.assertTrue(
                execution.session.commit_changed_document(
                    identifier
                )
            )

            self.assertEqual(
                self.document.read_bytes(),
                b"atomic save",
            )

            path.write_bytes(b"second save")

        self.assertEqual(
            self.document.read_bytes(),
            b"second save",
        )

    def test_atomic_replacement_detected_automatically(self):
        import time

        from nord_user_api.linux_writeback_monitor import (
            LinuxWritebackMonitor,
        )

        with self.execution() as execution:
            identifier = self.document_id(execution)

            path = execution.session.writeback_watch_paths(
                [identifier]
            )[identifier]

            monitor = LinuxWritebackMonitor(
                execution.session, [identifier]
            )

            try:
                replacement = path.with_name("temporary-save")
                replacement.write_bytes(b"automatic atomic save")
                replacement.chmod(0o600)

                os.replace(replacement, path)

                deadline = time.monotonic() + 5

                while time.monotonic() < deadline:
                    if self.document.read_bytes() == b"automatic atomic save":
                        break
                    time.sleep(0.05)

                self.assertEqual(
                    self.document.read_bytes(),
                    b"automatic atomic save",
                )

                path.write_bytes(b"subsequent ordinary save")

                deadline = time.monotonic() + 5

                while time.monotonic() < deadline:
                    if self.document.read_bytes() == b"subsequent ordinary save":
                        break
                    time.sleep(0.05)

                self.assertEqual(
                    self.document.read_bytes(),
                    b"subsequent ordinary save",
                )

            finally:
                monitor.close()

    def test_symbolic_link_replacement_rejected(self):
        with self.execution() as execution:
            identifier = self.document_id(execution)

            path = execution.session.writeback_watch_paths(
                [identifier]
            )[identifier]

            backup = path.with_name("original-copy")
            os.replace(path, backup)

            try:
                path.symlink_to(self.document)

                with self.assertRaises(ResourcePermissionError):
                    execution.session.commit_changed_document(
                        identifier
                    )

                self.assertEqual(
                    self.document.read_bytes(),
                    b"original",
                )

            finally:
                path.unlink()
                os.replace(backup, path)


    def test_same_metadata_different_content(self):
        from unittest.mock import patch

        with self.execution() as execution:
            identifier = self.document_id(execution)

            path = execution.session.writeback_watch_paths(
                [identifier]
            )[identifier]

            self.assertEqual(
                len(path.read_bytes()),
                len(b"modified"),
            )

            # Simulate identical filesystem metadata across
            # two different versions of the same file.
            with patch(
                "nord_user_api.resource_session.file_version",
                return_value=("identical metadata",),
            ):
                record = execution.session._document_targets[
                    identifier
                ]

                first = execution.session._working_copy_version(
                    record
                )

                path.write_bytes(b"modified")

                second = execution.session._working_copy_version(
                    record
                )

                self.assertNotEqual(first, second)

        self.assertEqual(
            self.document.read_bytes(),
            b"modified",
        )


if __name__ == "__main__":
    unittest.main()
