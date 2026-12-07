import os
import tempfile
import unittest
import uuid

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from nord_user_api.permission_manager import (
    PermissionManager,
    FileShareAuthorization,
)
from nord_user_api.permission_registry import PermissionRegistry
from nord_user_api.resource_grants import ResourcePermissionError


class PermissionManagerGrantTest(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

        self.home = self.root / "home"
        self.home.mkdir()

        self.path = self.home / "notes.txt"
        self.path.write_text("NordOS permission test")

        self.identity = SimpleNamespace(
            application="test.application",
            session=uuid.uuid4(),
        )

        self.connections = Mock()
        self.connections.connect.return_value = "connection-1"
        self.connections.list_connections.return_value = [{
            "id": "connection-1",
            "document_id": "portal-document",
        }]

        self.adapter = Mock()

        self.execution = SimpleNamespace(
            identity=self.identity,
            registry=self.connections,
            adapter=self.adapter,
            session=Mock(),
        )

        self.permissions = PermissionRegistry(
            self.root / "permissions.sqlite3"
        )

        self.manager = PermissionManager(
            lambda permission: False,
            self.permissions,
        )

        self.virtual_space = patch(
            "nord_user_api.permission_manager.VirtualUserSpace"
        ).start()

        self.addCleanup(patch.stopall)

        self.virtual_space.return_value.CONNECTIONS = (
            Path("/nord-test/connections")
        )

        self.virtual_space.return_value.session_file.return_value = (
            Path(Path("/nord-test/session-file"))
        )

    def tearDown(self):
        self.tmp.cleanup()

    def authorization(self, decision):
        return FileShareAuthorization(
            self.identity.application,
            self.identity.session,
            self.path,
            decision,
        )

    def test_legacy_connection_is_rejected(self):
        from nord_user_api.permission_manager import FileShareAuthorization
        from nord_user_api.file_transfer import selected_file

        identity = self.execution.identity

        for decision in (3, 4, 5, 6):
            with self.subTest(decision=decision):
                authorization = FileShareAuthorization(
                    identity.application,
                    identity.session,
                    self.path,
                    decision,
                    "read",
                )

                with selected_file(self.path, self.home) as (
                    descriptor, parent_fd
                ):
                    target = self.manager.grant_file_share(
                        self.execution,
                        self.home,
                        self.path,
                        descriptor,
                        parent_fd,
                        authorization,
                    )

                self.assertIsNone(target)

    def test_rejected_legacy_connection_never_records_permission(self):
        from unittest.mock import patch
        from nord_user_api.permission_manager import FileShareAuthorization
        from nord_user_api.file_transfer import selected_file

        identity = self.execution.identity

        authorization = FileShareAuthorization(
            identity.application,
            identity.session,
            self.path,
            3,
            "read",
        )

        with patch.object(
            self.manager,
            "_registry",
            side_effect=AssertionError(
                "Legacy connection attempted registry access."
            ),
        ) as registry:
            with selected_file(self.path, self.home) as (
                descriptor, parent_fd
            ):
                result = self.manager.grant_file_share(
                    self.execution,
                    self.home,
                    self.path,
                    descriptor,
                    parent_fd,
                    authorization,
                )

            self.assertIsNone(result)
            registry.assert_not_called()

    def test_temporary_share_is_not_persisted(self):
        self.execution.session.share_authorized_file.return_value = (
            SimpleNamespace(document_id="temporary-document")
        )

        descriptor = os.open(self.path, os.O_RDONLY)
        parent_fd = os.open(self.home, os.O_RDONLY | os.O_DIRECTORY)

        try:
            target = self.manager.grant_file_share(
                self.execution,
                self.home,
                self.path,
                descriptor,
                parent_fd,
                self.authorization(0),
            )
        finally:
            os.close(descriptor)
            os.close(parent_fd)

        self.assertEqual(
            target,
            Path("/nord-test/session-file"),
        )

        self.connections.connect.assert_not_called()

        self.assertIsNone(
            self.permissions.find(
                "test.application",
                "resources.share",
                "file",
                str(self.path.absolute()),
                "read",
            )
        )


if __name__ == "__main__":
    unittest.main()
