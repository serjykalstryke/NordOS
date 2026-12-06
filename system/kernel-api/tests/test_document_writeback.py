"""Verify the document save path through a confined session broker."""

import errno
import json
import os
import tempfile
import unittest

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from nord_user_api.confined_session import SessionBroker
from nord_user_api.document_portal import DocumentPortalAdapter
from nord_user_api.permission_manager import PermissionManager
from nord_user_api.resource_grants import ExecutionIdentity
from nord_user_api.resource_session import ResourceSession

from test_resource_session import MockAdapter


class DocumentWritebackTest(unittest.TestCase):
    def setUp(self):
        home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.document = home / "report.txt"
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
            permission_manager=PermissionManager(self.authorizer, home=home)
        )
        self.broker = SessionBroker(api, identity.application, identity, execution)

    def request(self, operation, **fields):
        return self.broker.handle(json.dumps({
            "version": 1, "operation": operation, **fields
        }).encode())

    def edit(self, contents):
        response = self.request(
            "capabilities.request", capability="documents.write",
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
