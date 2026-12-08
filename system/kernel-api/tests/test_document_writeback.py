"""Verify the document save path through a confined session broker."""

import errno
import json
import os
import tempfile
import unittest

from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from nord_user_api.confined_session import SessionBroker
from nord_user_api.document_portal import DocumentPortalAdapter
from nord_user_api.file_transfer import selected_file
from nord_user_api.permission_manager import PermissionManager
from nord_user_api.resource_grants import ExecutionIdentity, ResourcePermissionError
from nord_user_api.resource_session import ResourceSession

from test_resource_session import MockAdapter


class DocumentWritebackTest(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.document = self.home / "report.txt"
        self.document.write_bytes(b"original")
        self.document.chmod(0o640)
        self.adapter = MockAdapter()
        self.adapter.transport = SimpleNamespace(
            mount_point=lambda: Path("/run/user") / str(os.getuid()) / "doc"
        )
        self.authorizer = Mock()
        self.authorizer.select_file.return_value = self.document
        identity = ExecutionIdentity.create("test.writeback")
        self.session = self.enterContext(ResourceSession(identity, self.adapter))
        execution = SimpleNamespace(
            identity=identity, adapter=self.adapter, session=self.session
        )
        api = SimpleNamespace(
            permission_manager=PermissionManager(self.authorizer, home=self.home)
        )
        self.broker = SessionBroker(api, identity.application, identity, execution)

    def request(self, operation, **fields):
        return self.broker.handle(json.dumps({
            "version": 1, "operation": operation, **fields
        }).encode())

    def edit(self, contents, capability="documents.write"):
        response = self.request(
            "capabilities.request", capability=capability,
            resource={"kind": "file"}, access="write", duration="once",
        )
        self.assertTrue(response["ok"], response)
        document_id = response["result"]["document_id"]
        self.write_copy(document_id, contents)
        return document_id

    def write_copy(self, document_id, contents):
        fd = self.adapter.descriptors[document_id]
        os.ftruncate(fd, 0)
        os.pwrite(fd, contents, 0)

    def import_file(self):
        return self.request(
            "capabilities.request", capability="documents.import",
            resource={"kind": "file"}, access="read", duration="once",
        )

    def test_import_releases_the_source_and_keeps_a_session_copy(self):
        source_descriptors = []

        @contextmanager
        def observe_selection(path, home):
            with selected_file(path, home) as opened:
                source_descriptors.extend(opened)
                yield opened

        with patch("nord_user_api.permission_manager.selected_file", observe_selection):
            response = self.import_file()

        self.assertTrue(response["ok"], response)
        result = response["result"]
        path = Path(result["path"])
        self.assertEqual(path.parent.parent, Path("/run/nord/user-space/Session"))
        self.assertEqual(path.name, self.document.name)
        self.assertNotIn("document_id", result)
        self.assertEqual(len(source_descriptors), 2)
        for descriptor in source_descriptors:
            with self.assertRaises(OSError) as caught:
                os.fstat(descriptor)
            self.assertEqual(caught.exception.errno, errno.EBADF)

        identifier = path.parent.name
        imported = self.adapter.descriptors[identifier]
        self.assertEqual(os.pread(imported, 8, 0), b"original")
        copy_path = Path(os.readlink(f"/proc/self/fd/{imported}"))
        self.assertNotEqual(copy_path, self.document)
        self.write_copy(identifier, b"independent edit")
        self.assertFalse(self.request("documents.commit", document_id=identifier)["ok"])
        self.assertEqual(self.document.read_bytes(), b"original")
        self.session.close()
        self.assertFalse(copy_path.exists())
        self.assertFalse(self.adapter.resources)
        self.assertEqual(self.document.read_bytes(), b"original")

    def test_import_denial_never_opens_the_source(self):
        self.authorizer.select_file.return_value = None
        with patch("nord_user_api.permission_manager.selected_file") as opened:
            result = self.import_file()
        self.assertFalse(result["ok"])
        opened.assert_not_called()
        self.assertFalse(self.adapter.resources)

    def test_import_resolves_a_portal_selection_before_copying(self):
        transport = self.adapter.transport
        transport.call = Mock(return_value=(os.fsencode(self.document) + b"\0", {}))
        self.adapter.original_path = DocumentPortalAdapter(transport).original_path
        self.authorizer.select_file.return_value = (
            transport.mount_point() / "by-app" / "test.selector" / "a0" / "report.txt"
        )
        response = self.import_file()
        self.assertTrue(response["ok"], response)
        identifier = Path(response["result"]["path"]).parent.name
        self.assertEqual(os.pread(self.adapter.descriptors[identifier], 8, 0), b"original")
        transport.call.assert_called_once_with("Info", "(s)", ("a0",))

    def test_save_updates_original_and_allows_another_save(self):
        original = self.document.stat()
        document_id = self.edit(b"first edit")
        self.assertEqual(self.document.read_bytes(), b"original")
        response = self.request("documents.commit", document_id=document_id)
        self.assertTrue(response["ok"], response)
        self.assertEqual(self.document.read_bytes(), b"first edit")
        current = self.document.stat()
        self.assertEqual(current.st_mode, original.st_mode)
        self.assertEqual((current.st_uid, current.st_gid), (original.st_uid, original.st_gid))

        self.write_copy(document_id, b"second edit")
        response = self.request("documents.commit", document_id=document_id)
        self.assertTrue(response["ok"], response)
        self.assertEqual(self.document.read_bytes(), b"second edit")

    def test_sync_commits_pending_edits_when_session_closes(self):
        document_id = self.edit(
            b"pending sync", capability="documents.sync"
        )

        self.assertEqual(self.document.read_bytes(), b"original")

        self.session.close()

        self.assertEqual(self.document.read_bytes(), b"pending sync")
        self.assertFalse(self.adapter.list_connections(self.session.grant))

    def test_sync_saves_during_session_and_commits_later_edits_on_close(self):
        document_id = self.edit(
            b"first synchronized save", capability="documents.sync"
        )

        response = self.request(
            "documents.commit", document_id=document_id
        )
        self.assertTrue(response["ok"], response)
        self.assertEqual(
            self.document.read_bytes(), b"first synchronized save"
        )

        self.write_copy(document_id, b"pending second save")
        self.session.close()

        self.assertEqual(
            self.document.read_bytes(), b"pending second save"
        )

    def test_sync_conflict_preserves_original_and_recovery_copy(self):
        self.edit(b"session edit", capability="documents.sync")
        self.document.write_bytes(b"independent external edit")

        with self.assertRaisesRegex(
            ResourcePermissionError, "recovery copy"
        ):
            self.session.close()

        self.assertEqual(
            self.document.read_bytes(), b"independent external edit"
        )

        recovery_directory = (
            self.home / ".local" / "share" / "nordos" / "recovery"
        )
        recovery_copies = list(
            recovery_directory.glob("report.txt.conflict-*.recovery")
        )

        self.assertEqual(len(recovery_copies), 1)
        self.assertEqual(
            recovery_copies[0].read_bytes(), b"session edit"
        )
        self.assertEqual(
            recovery_copies[0].stat().st_mode & 0o777, 0o600
        )


    def test_deleted_original_cannot_be_recreated_by_save(self):
        from nord_user_api.documents import Documents

        documents = self.home / "Documents"
        documents.mkdir()

        original = documents / "report.txt"
        self.document.rename(original)
        self.document = original
        self.authorizer.select_file.return_value = original

        document_id = self.edit(b"unsaved session edit")

        result = Documents(self.home).delete_file(
            "", original.name, lambda: True
        )

        self.assertTrue(result["deleted"])
        self.assertFalse(original.exists())

        response = self.request(
            "documents.commit", document_id=document_id
        )

        self.assertFalse(response["ok"], response)
        self.assertFalse(original.exists())

    def test_deleted_original_is_not_recreated_on_sync_close(self):
        from nord_user_api.documents import Documents

        documents = self.home / "Documents"
        documents.mkdir()

        original = documents / "report.txt"
        self.document.rename(original)
        self.document = original
        self.authorizer.select_file.return_value = original

        self.edit(
            b"pending synchronized edit",
            capability="documents.sync",
        )

        result = Documents(self.home).delete_file(
            "", original.name, lambda: True
        )

        self.assertTrue(result["deleted"])
        self.assertFalse(original.exists())

        with self.assertRaisesRegex(
            ResourcePermissionError, "recovery copy"
        ):
            self.session.close()

        self.assertFalse(original.exists())

        recovery_directory = (
            self.home / ".local" / "share"
            / "nordos" / "recovery"
        )

        copies = list(
            recovery_directory.glob(
                "report.txt.conflict-*.recovery"
            )
        )

        self.assertEqual(len(copies), 1)
        self.assertEqual(
            copies[0].read_bytes(),
            b"pending synchronized edit",
        )

        self.assertEqual(
            copies[0].stat().st_mode & 0o777,
            0o600,
        )

        self.assertFalse(
            self.adapter.list_connections(
                self.session.grant
            )
        )

    def test_deletion_cannot_interleave_with_atomic_save(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Event
        from nord_user_api.documents import Documents

        directory = self.home / "Documents"
        directory.mkdir()

        original = directory / "report.txt"
        self.document.rename(original)
        self.document = original
        self.authorizer.select_file.return_value = original

        document_id = self.edit(b"concurrent save")

        replacing = Event()
        release = Event()
        actual_replace = os.replace

        def paused_replace(*args, **kwargs):
            replacing.set()

            if not release.wait(5):
                raise RuntimeError("Concurrency test timed out.")

            return actual_replace(*args, **kwargs)

        with ThreadPoolExecutor(max_workers=1) as pool:
            with patch(
                "nord_user_api.document_writeback.os.replace",
                side_effect=paused_replace,
            ):
                future = pool.submit(
                    self.request,
                    "documents.commit",
                    document_id=document_id,
                )

                try:
                    self.assertTrue(replacing.wait(5))

                    with self.assertRaisesRegex(
                        ValueError, "operation is in progress"
                    ):
                        Documents(self.home).delete_file(
                            "", original.name, lambda: True
                        )

                    self.assertTrue(original.exists())

                finally:
                    release.set()

                response = future.result(timeout=5)
                self.assertTrue(response["ok"], response)

        self.assertEqual(
            original.read_bytes(), b"concurrent save"
        )

        deleted = Documents(self.home).delete_file(
            "", original.name, lambda: True
        )

        self.assertTrue(deleted["deleted"])
        self.assertFalse(original.exists())

        self.assertFalse(self.request(
            "documents.commit", document_id=document_id
        )["ok"])

        self.assertFalse(original.exists())

    def test_save_cannot_interleave_with_authorized_deletion(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Event
        from nord_user_api.documents import Documents

        directory = self.home / "Documents"
        directory.mkdir()

        original = directory / "report.txt"
        self.document.rename(original)
        self.document = original
        self.authorizer.select_file.return_value = original

        document_id = self.edit(b"pending save")

        deleting = Event()
        release = Event()

        def paused_deletion():
            deleting.set()

            if not release.wait(5):
                raise RuntimeError("Concurrency test timed out.")

        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(
                Documents(self.home).delete_file,
                "",
                original.name,
                lambda: True,
                before_unlink=paused_deletion,
            )

            try:
                self.assertTrue(deleting.wait(5))

                response = self.request(
                    "documents.commit",
                    document_id=document_id,
                )

                self.assertFalse(response["ok"], response)

                self.assertIn(
                    "operation is in progress",
                    response["error"],
                )

                self.assertEqual(
                    original.read_bytes(), b"original"
                )

            finally:
                release.set()

            result = future.result(timeout=5)
            self.assertTrue(result["deleted"])

        self.assertFalse(original.exists())

        self.assertFalse(self.request(
            "documents.commit", document_id=document_id
        )["ok"])

        self.assertFalse(original.exists())

    def test_sync_rejects_read_access(self):
        response = self.request(
            "capabilities.request",
            capability="documents.sync",
            resource={"kind": "file"},
            access="read",
            duration="once",
        )

        self.assertFalse(response["ok"], response)
        self.authorizer.select_file.assert_not_called()

    def test_sync_authorization_requires_write_access(self):
        self.authorizer.return_value = True
        manager = self.broker._user_api.permission_manager

        self.assertTrue(
            manager.authorize_capability(
                self.session.identity,
                "documents.sync", "file", "write", "once",
            )
        )

        self.assertFalse(
            manager.authorize_capability(
                self.session.identity,
                "documents.sync", "file", "read", "once",
            )
        )

    def test_portal_selection_saves_to_the_host_document(self):
        transport = self.adapter.transport
        transport.call = Mock(return_value=(os.fsencode(self.document) + b"\0", {}))
        self.adapter.original_path = DocumentPortalAdapter(transport).original_path
        self.authorizer.select_file.return_value = (
            transport.mount_point() / "by-app" / "test.selector" / "a0" / "report.txt"
        )
        document_id = self.edit(b"via portal")
        response = self.request("documents.commit", document_id=document_id)
        self.assertTrue(response["ok"], response)
        self.assertEqual(self.document.read_bytes(), b"via portal")
        transport.call.assert_called_once_with("Info", "(s)", ("a0",))

    def test_original_change_rejects_save(self):
        document_id = self.edit(b"session edit")
        self.document.write_bytes(b"an external edit")
        response = self.request("documents.commit", document_id=document_id)
        self.assertFalse(response["ok"], response)
        self.assertIn("changed in User Space", response["error"])
        self.assertEqual(self.document.read_bytes(), b"an external edit")

    def test_preserves_extended_attributes(self):
        try:
            os.setxattr(self.document, "user.nord-test", b"keep")
        except OSError as error:
            if error.errno == errno.ENOTSUP:
                self.skipTest("The test filesystem does not support extended attributes.")
            raise
        document_id = self.edit(b"session edit")
        response = self.request("documents.commit", document_id=document_id)
        self.assertTrue(response["ok"], response)
        self.assertEqual(os.getxattr(self.document, "user.nord-test"), b"keep")

    def test_commit_needs_a_live_writable_grant(self):
        read = self.request(
            "capabilities.request", capability="documents.read",
            resource={"kind": "file"}, access="read", duration="once",
        )
        self.assertTrue(read["ok"], read)
        read_id = Path(read["result"]["path"]).parent.name
        self.assertFalse(self.request("documents.commit", document_id=read_id)["ok"])
        document_id = self.edit(b"session edit")
        self.session.close()
        self.assertFalse(self.request("documents.commit", document_id=document_id)["ok"])
        self.assertEqual(self.document.read_bytes(), b"original")

    def test_failed_replacement_preserves_original_and_removes_staging(self):
        document_id = self.edit(b"session edit")
        with patch("nord_user_api.document_writeback.os.replace", side_effect=OSError):
            response = self.request("documents.commit", document_id=document_id)
        self.assertFalse(response["ok"], response)
        self.assertEqual(self.document.read_bytes(), b"original")
        self.assertEqual(list(self.document.parent.iterdir()), [self.document])
