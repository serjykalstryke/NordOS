from contextlib import nullcontext
import fcntl
import json
import os
import stat
import tempfile
import unittest

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from nord_user_api.api import UserAPI
from nord_user_api.confined_session import SessionBroker
from nord_user_api.permission_manager import PermissionManager
from nord_user_api.resource_grants import ExecutionIdentity


class CapabilityProvisioningTest(unittest.TestCase):

    def setUp(self):
        self.mount = (
            Path("/run/user") / str(os.getuid()) / "doc"
        )

        self.selected = (
            self.mount / "portal-document" / "selected.txt"
        )

        self.identity = ExecutionIdentity.create(
            "test.application"
        )

        self.execution = SimpleNamespace(
            identity=self.identity,
            adapter=SimpleNamespace(
                transport=SimpleNamespace(
                    mount_point=lambda: str(self.mount)
                )
            )
        )

        self.authorizer = Mock()
        self.authorizer.select_file.return_value = self.selected

        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.home = Path(temporary.name) / "home"
        self.home.mkdir()
        self.manager = PermissionManager(self.authorizer, home=self.home)

    def provision(self):
        return self.manager.provision_capability(
            self.execution,
            "documents.read",
            "file",
            "read",
            "once",
        )

    def test_successful_file_provisioning(self):
        target = Path(
            "/run/nord/user-space/Session/test-id/selected.txt"
        )

        with (
            patch(
                "nord_user_api.permission_manager.os.open",
                side_effect=[101, 102, 103],
            ) as open_file,
            patch(
                "nord_user_api.permission_manager.os.fstat",
                return_value=SimpleNamespace(
                    st_mode=stat.S_IFREG | 0o400
                ),
            ),
            patch(
                "nord_user_api.permission_manager.os.close"
            ) as close_file,
            patch.object(
                self.manager,
                "grant_file_share",
                return_value=target,
            ) as grant,
        ):
            result = self.provision()

        self.assertEqual(result, str(target))

        permission = self.authorizer.select_file.call_args.args[0]

        self.assertEqual(
            permission.application, "test.application"
        )
        self.assertEqual(
            permission.operation, "capabilities.request"
        )

        grant.assert_called_once()

        arguments = grant.call_args.args

        self.assertIs(arguments[0], self.execution)
        self.assertEqual(arguments[2], self.selected)
        self.assertEqual(arguments[3], 103)
        self.assertEqual(arguments[4], 102)

        authorization = arguments[5]

        self.assertEqual(authorization.application, "test.application")
        self.assertEqual(authorization.session, self.identity.session)
        self.assertEqual(authorization.path, self.selected)
        self.assertEqual(authorization.decision, 0)
        self.assertEqual(authorization.access, "read")

        self.assertEqual(
            {call.args[1] & os.O_NOFOLLOW
             for call in open_file.call_args_list},
            {os.O_NOFOLLOW},
        )

        self.assertEqual(
            {call.args[0] for call in close_file.call_args_list},
            {101, 102, 103},
        )

    def test_successful_directory_provisioning(self):
        documents = self.home / "Documents"
        documents.mkdir()

        chosen = documents / "project"
        chosen.mkdir()

        selected = self.mount / "portal-document" / "project"
        self.authorizer.select_directory.return_value = selected

        self.execution.adapter.original_path = Mock(
            return_value=chosen
        )

        target = Path(
            "/run/nord/user-space/Session/test-id/project"
        )

        relative = Path("portal-document") / "project"

        with (
            patch(
                "nord_user_api.permission_manager.open_relative_directory",
                return_value=nullcontext(103),
            ) as open_directory,
            patch.object(
                self.manager,
                "grant_directory_drop",
                return_value=target,
            ) as grant,
            patch.object(
                self.manager,
                "grant_file_share",
            ) as grant_file,
        ):
            result = self.manager.provision_capability(
                self.execution,
                "directories.read",
                "directory",
                "read",
                "once",
            )

        self.assertEqual(result, str(target))

        self.authorizer.select_directory.assert_called_once()
        self.authorizer.select_file.assert_not_called()

        permission = self.authorizer.select_directory.call_args.args[0]
        self.assertEqual(permission.location, "directories.read")
        self.assertEqual(permission.filename, "directory; read; once")

        self.execution.adapter.original_path.assert_called_once_with(
            relative
        )

        open_directory.assert_called_once_with(
            self.mount,
            relative,
        )

        grant.assert_called_once()

        arguments = grant.call_args.args

        self.assertIs(arguments[0], self.execution)
        self.assertEqual(arguments[1], chosen)
        self.assertEqual(arguments[2], 103)

        authorization = arguments[3]

        self.assertEqual(authorization.application, "test.application")
        self.assertEqual(authorization.session, self.identity.session)
        self.assertEqual(authorization.path, chosen)
        self.assertEqual(authorization.decision, 0)
        self.assertEqual(authorization.access, "read")

        grant_file.assert_not_called()

    def test_denied_directory_selection_never_opens_directory(self):
        self.authorizer.select_directory.return_value = None

        with (
            patch(
                "nord_user_api.permission_manager.open_relative_directory"
            ) as open_directory,
            patch.object(
                self.manager,
                "grant_directory_drop",
            ) as grant,
        ):
            result = self.manager.provision_capability(
                self.execution,
                "directories.read",
                "directory",
                "read",
                "once",
            )

        self.assertIsNone(result)

        self.authorizer.select_directory.assert_called_once()
        self.authorizer.select_file.assert_not_called()
        open_directory.assert_not_called()
        grant.assert_not_called()

    def test_native_picker_home_file_is_granted_through_the_session(self):
        documents = self.home / "Documents"
        documents.mkdir()
        chosen = documents / "selected text.txt"
        chosen.write_bytes(b"chosen by the user")
        self.authorizer.select_file.return_value = chosen

        def create_working_copy(descriptor, filename, **options):
            mode = fcntl.fcntl(descriptor, fcntl.F_GETFL) & os.O_ACCMODE
            self.assertEqual(mode, os.O_RDONLY)
            self.assertEqual(os.read(descriptor, 64), b"chosen by the user")
            self.assertEqual(filename, chosen.name)
            self.assertEqual(options, {"read_only": True})
            return SimpleNamespace(document_id="abc123")

        self.execution.session = SimpleNamespace(
            create_working_copy=Mock(side_effect=create_working_copy),
        )

        self.assertEqual(
            self.provision(),
            "/run/nord/user-space/Session/abc123/selected text.txt",
        )
        self.execution.session.create_working_copy.assert_called_once()

    def test_documents_write_provisions_session_working_copy(self):
        documents = self.home / "Documents"
        documents.mkdir()

        chosen = documents / "selected text.txt"
        chosen.write_bytes(b"original")
        self.authorizer.select_file.return_value = chosen

        def create_copy(descriptor, filename, *, target):
            self.assertEqual(target.path, chosen)
            self.assertEqual(filename, chosen.name)

            mode = fcntl.fcntl(
                descriptor, fcntl.F_GETFL
            ) & os.O_ACCMODE

            self.assertEqual(mode, os.O_RDONLY)
            self.assertEqual(
                os.pread(descriptor, 8, 0),
                b"original",
            )

            return SimpleNamespace(document_id="copy123")

        self.execution.session = SimpleNamespace(
            create_working_copy=Mock(side_effect=create_copy),
            share_authorized_file=Mock(),
        )

        result = self.manager.provision_capability(
            self.execution,
            "documents.write",
            "file",
            "write",
            "once",
        )

        self.assertEqual(
            result,
            "/run/nord/user-space/Session/copy123/selected text.txt",
        )

        self.execution.session.create_working_copy.assert_called_once()
        self.execution.session.share_authorized_file.assert_not_called()

        permission = self.authorizer.select_file.call_args.args[0]
        self.assertEqual(permission.filename, "file; write; once")

        self.assertEqual(chosen.read_bytes(), b"original")

    def test_native_picker_only_shares_personal_regular_files(self):
        outside = self.home.parent / "other.txt"
        outside.write_text("outside")
        private = self.home / ".private"
        private.write_text("private")
        link = self.home / "shortcut"
        link.symlink_to(outside)
        directory = self.home / "folder"
        directory.mkdir()

        with patch.object(self.manager, "grant_file_share") as grant:
            for path in (outside, private, link, directory):
                with self.subTest(path=path):
                    self.authorizer.select_file.return_value = path
                    self.assertIsNone(self.provision())

        grant.assert_not_called()

    def test_denied_selection_never_opens_file(self):
        self.authorizer.select_file.return_value = None

        with (
            patch("nord_user_api.permission_manager.os.open") as open_file,
            patch.object(self.manager, "grant_file_share") as grant,
        ):
            self.assertIsNone(self.provision())

        open_file.assert_not_called()
        grant.assert_not_called()

    def test_unexpected_portal_mount_rejected(self):
        self.execution.adapter.transport.mount_point = (
            lambda: "/tmp/untrusted"
        )

        with (
            patch("nord_user_api.permission_manager.os.open") as open_file,
            patch.object(self.manager, "grant_file_share") as grant,
        ):
            self.assertIsNone(self.provision())

        open_file.assert_not_called()
        grant.assert_not_called()

    def test_symlink_component_rejected(self):
        def simulated_open(path, flags, *args, **kwargs):
            if Path(path) == self.mount:
                return 101
            raise OSError("Symlink rejected by O_NOFOLLOW")

        with (
            patch(
                "nord_user_api.permission_manager.os.open",
                side_effect=simulated_open,
            ) as open_file,
            patch("nord_user_api.permission_manager.os.close") as close_file,
            patch.object(self.manager, "grant_file_share") as grant,
        ):
            self.assertIsNone(self.provision())

        self.assertEqual(open_file.call_count, 2)
        close_file.assert_called_once_with(101)
        grant.assert_not_called()

    def test_nonregular_file_rejected(self):
        with (
            patch(
                "nord_user_api.permission_manager.os.open",
                side_effect=[101, 102, 103],
            ),
            patch(
                "nord_user_api.permission_manager.os.fstat",
                return_value=SimpleNamespace(
                    st_mode=stat.S_IFDIR | 0o700
                ),
            ),
            patch("nord_user_api.permission_manager.os.close"),
            patch.object(self.manager, "grant_file_share") as grant,
        ):
            self.assertIsNone(self.provision())

        grant.assert_not_called()

    def test_documents_write_authorization(self):
        self.authorizer.return_value = True

        self.assertTrue(
            self.manager.authorize_capability(
                self.identity,
                "documents.write",
                "file",
                "write",
                "once",
            )
        )

        permission = self.authorizer.call_args.args[0]
        self.assertEqual(permission.filename, "file; write; once")

    def test_documents_write_rejects_mismatched_access(self):
        self.authorizer.return_value = True

        self.assertFalse(
            self.manager.authorize_capability(
                self.identity,
                "documents.write",
                "file",
                "read",
                "once",
            )
        )

        self.authorizer.assert_not_called()

    def test_directories_read_authorization(self):
        self.authorizer.return_value = True

        self.assertTrue(
            self.manager.authorize_capability(
                self.identity,
                "directories.read",
                "directory",
                "read",
                "once",
            )
        )

        permission = self.authorizer.call_args.args[0]
        self.assertEqual(
            permission.filename,
            "directory; read; once",
        )

    def test_invalid_capabilities_rejected_before_selection(self):
        invalid_requests = [
            ("Documents.Read", "file", "read", "once"),
            ("documents.read", "directory", "read", "once"),
            ("directories.read", "file", "read", "once"),
            ("directories.read", "directory", "write", "once"),
            ("directories.read", "directory", "read", "persistent"),
            ("documents.read", "file", "write", "once"),
            ("documents.write", "file", "read", "once"),
            ("documents.write", "directory", "write", "once"),
            ("documents.write", "file", "write", "persistent"),
            ("documents.read", "file", "read", "persistent"),
        ]

        for request in invalid_requests:
            with self.subTest(request=request):
                self.assertIsNone(
                    self.manager.provision_capability(
                        self.execution, *request
                    )
                )

        self.authorizer.select_file.assert_not_called()
        self.authorizer.select_directory.assert_not_called()


class SessionBrokerCapabilityTest(unittest.TestCase):

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)

        self.home = Path(temporary.name)

        self.api = UserAPI(
            home=self.home,
            authorizer=Mock(),
        )

        self.identity = ExecutionIdentity.create(
            "test.application"
        )

        self.execution = SimpleNamespace(
            identity=self.identity
        )

        self.provision = Mock(
            return_value=(
                "/run/nord/user-space/Session/test-id/file.txt"
            )
        )

        self.api.permission_manager.provision_capability = (
            self.provision
        )

        self.broker = SessionBroker(
            self.api,
            "test.application",
            execution_identity=self.identity,
            execution=self.execution,
        )

    def request(self, broker=None, **overrides):
        fields = {
            "version": 1,
            "operation": "capabilities.request",
            "capability": "documents.read",
            "resource": {"kind": "file"},
            "access": "read",
            "duration": "once",
        }

        fields.update(overrides)

        return (broker or self.broker).handle(
            json.dumps(fields).encode("utf-8")
        )

    def test_authorized_capability_provisioned(self):
        response = self.request()

        self.assertTrue(response["ok"])
        self.assertTrue(response["result"]["approved"])
        self.assertTrue(response["result"]["provisioned"])

        self.provision.assert_called_once_with(
            self.execution,
            "documents.read",
            "file",
            "read",
            "once",
        )

    def test_authorized_directory_capability_provisioned(self):
        target = (
            "/run/nord/user-space/Session/test-id/project"
        )

        self.provision.return_value = target

        response = self.request(
            capability="directories.read",
            resource={"kind": "directory"},
        )

        self.assertTrue(response["ok"])
        self.assertTrue(response["result"]["approved"])
        self.assertTrue(response["result"]["provisioned"])
        self.assertEqual(response["result"]["path"], target)

        self.provision.assert_called_once_with(
            self.execution,
            "directories.read",
            "directory",
            "read",
            "once",
        )

    def test_denied_capability_rejected(self):
        self.provision.return_value = None

        response = self.request()

        self.assertFalse(response["ok"])

    def test_untrusted_resource_path_rejected(self):
        self.provision.return_value = "/tmp/untrusted.txt"

        response = self.request()

        self.assertFalse(response["ok"])

    def test_pathlike_provisioned_target_is_returned_as_string(self):
        target = Path(
            "/run/nord/user-space/Session/test-id/file.txt"
        )

        self.provision.return_value = target

        response = self.request()

        self.assertTrue(response["ok"])
        self.assertEqual(
            response["result"]["path"],
            str(target)
        )

    def test_path_traversal_is_rejected(self):
        self.provision.return_value = Path(
            "/run/nord/user-space/Session/../Connections/private.txt"
        )

        response = self.request()

        self.assertFalse(response["ok"])
        self.assertEqual(
            response["error"],
            "Resource selection or authorization denied."
        )

    def test_missing_execution_rejected(self):
        broker = SessionBroker(
            self.api,
            "test.application",
            execution_identity=self.identity,
        )

        response = self.request(broker)

        self.assertFalse(response["ok"])
        self.provision.assert_not_called()

    def test_malformed_resource_rejected(self):
        response = self.request(
            resource={
                "kind": "file",
                "path": "/tmp/untrusted.txt",
            }
        )

        self.assertFalse(response["ok"])
        self.provision.assert_not_called()


if __name__ == "__main__":
    unittest.main()
