import os
import socket
import tempfile
import unittest

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from nord_user_api.file_transfer import (
    FileTransferWorker,
    parse_file_uri,
)
from nord_user_api.resource_grants import (
    ExecutionIdentity,
    ResourcePermissionError,
)


class FileTransferWorkerTest(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

        self.root = Path(self.tmp.name)
        self.home = self.root / "home"
        self.home.mkdir()

        self.file = self.home / "notes.txt"
        self.file.write_text("NordOS file transfer test.")

        runtime = self.root / "runtime"
        runtime.mkdir()
        (runtime / "drops").mkdir(mode=0o700)

        server, client = socket.socketpair()
        self.addCleanup(server.close)
        self.addCleanup(client.close)

        self.connection = SimpleNamespace(
            control=server,
            endpoint=runtime / "wayland-0",
        )

        self.identity = ExecutionIdentity.create(
            "test.application"
        )

        self.manager = Mock()
        self.manager.authorize_file_share.return_value = object()

        self.target = Path(
            "/run/nord/user-space/Session/"
            "test-session/notes.txt"
        )

        self.manager.grant_file_share.return_value = self.target

        self.execution = SimpleNamespace(
            identity=self.identity,
            permission_manager=self.manager,
        )

        self.worker = FileTransferWorker(
            self.execution,
            self.connection,
            self.home,
        )

    def prepare(self):
        read_fd, write_fd = os.pipe()

        try:
            os.write(
                write_fd,
                (self.file.as_uri() + "\r\n").encode()
            )
        finally:
            os.close(write_fd)

        try:
            self.worker.prepare("1", read_fd)
        finally:
            os.close(read_fd)

    def acknowledgement(self):
        return os.pipe()

    def test_selection_does_not_authorize_automatically(self):
        self.prepare()

        self.manager.authorize_file_share.assert_not_called()
        self.manager.grant_file_share.assert_not_called()

        self.assertIn("1", self.worker.transfers)

    def test_approved_share_publishes_authorized_resource(self):
        self.prepare()

        read_fd, write_fd = self.acknowledgement()

        try:
            result = self.worker.authorize_and_publish(
                "1", write_fd
            )
        finally:
            os.close(read_fd)
            os.close(write_fd)

        self.assertTrue(result)

        self.manager.authorize_file_share.assert_called_once_with(
            self.identity,
            self.file,
        )

        self.manager.grant_file_share.assert_called_once()

        placeholder = self.worker.transfers[
            "1"
        ]["placeholder"]

        self.assertTrue(placeholder.is_symlink())
        self.assertEqual(placeholder.readlink(), self.target)

    def test_authorized_resource_uri_is_delivered(self):
        self.prepare()

        read_fd, write_fd = self.acknowledgement()

        try:
            self.assertTrue(
                self.worker.authorize_and_publish(
                    "1", write_fd
                )
            )
        finally:
            os.close(read_fd)
            os.close(write_fd)

        recipient_read, recipient_write = os.pipe()

        try:
            self.worker.deliver_authorized_uri(
                "1", recipient_write
            )

            received = os.read(recipient_read, 4096)
        finally:
            os.close(recipient_read)
            os.close(recipient_write)

        self.assertEqual(
            received,
            (self.target.as_uri() + "\r\n").encode("ascii"),
        )

    def test_denied_share_never_publishes_resource(self):
        self.manager.authorize_file_share.return_value = None

        self.prepare()

        placeholder_directory = (
            self.worker.transfers["1"]["placeholder"].parent
        )

        read_fd, write_fd = self.acknowledgement()

        try:
            result = self.worker.authorize_and_publish(
                "1", write_fd
            )
        finally:
            os.close(read_fd)
            os.close(write_fd)

        self.assertFalse(result)

        self.manager.grant_file_share.assert_not_called()
        self.assertNotIn("1", self.worker.transfers)
        self.assertFalse(placeholder_directory.exists())

    def test_cancelled_transfer_never_requests_permission(self):
        self.prepare()

        placeholder_directory = (
            self.worker.transfers["1"]["placeholder"].parent
        )

        self.worker.cancel("1")

        self.manager.authorize_file_share.assert_not_called()
        self.manager.grant_file_share.assert_not_called()

        self.assertNotIn("1", self.worker.transfers)
        self.assertFalse(placeholder_directory.exists())


    def test_worker_shutdown_cancels_outstanding_transfer_and_joins_thread(self):
        import threading
        from unittest.mock import patch
        from nord_user_api.file_transfer import file_transfer_worker

        self.prepare()

        record = self.worker.transfers["1"]
        placeholder_directory = record["placeholder"].parent
        selected_descriptor, parent_descriptor = record["selected"]

        recipient_read, recipient_write = os.pipe()

        self.worker.send_uri("1", recipient_write)
        pending_descriptor = self.worker.pending_recipients["1"][0]

        real_thread = threading.Thread
        created_threads = []

        def create_thread(*args, **kwargs):
            thread = real_thread(*args, **kwargs)
            created_threads.append(thread)
            return thread

        try:
            with (
                patch(
                    "nord_user_api.file_transfer.FileTransferWorker",
                    return_value=self.worker
                ),
                patch(
                    "nord_user_api.file_transfer.threading.Thread",
                    side_effect=create_thread
                ),
            ):
                with file_transfer_worker(
                    self.execution,
                    self.connection,
                    self.home
                ) as worker:
                    self.assertIs(worker, self.worker)
                    self.assertIn("1", worker.transfers)

            self.assertTrue(self.worker.stopped.is_set())
            self.assertEqual(self.worker.transfers, {})
            self.assertEqual(self.worker.pending_recipients, {})

            self.assertFalse(placeholder_directory.exists())

            self.assertEqual(len(created_threads), 1)
            self.assertFalse(created_threads[0].is_alive())

            for descriptor in (
                pending_descriptor,
                selected_descriptor,
                parent_descriptor,
            ):
                with self.assertRaises(OSError):
                    os.fstat(descriptor)

            self.manager.authorize_file_share.assert_not_called()
            self.manager.grant_file_share.assert_not_called()

        finally:
            os.close(recipient_read)
            os.close(recipient_write)



class MultipleFileTransferTest(FileTransferWorkerTest):

    def prepare_multiple(self):
        second = self.home / "second.txt"
        second.write_text("Second document.")

        read_fd, write_fd = os.pipe()

        try:
            payload = (
                self.file.as_uri() + "\r\n"
                + second.as_uri() + "\r\n"
            ).encode()

            os.write(write_fd, payload)
        finally:
            os.close(write_fd)

        try:
            self.worker.prepare("1", read_fd)
        finally:
            os.close(read_fd)

        return second

    def test_multiple_file_drop(self):
        self.prepare_multiple()

        second_target = (
            self.target.parent.parent
            / "second-session"
            / "second.txt"
        )

        self.manager.grant_file_share.side_effect = [
            self.target,
            second_target,
        ]

        read_fd, write_fd = os.pipe()

        try:
            self.assertTrue(
                self.worker.authorize_and_publish("1", write_fd)
            )
        finally:
            os.close(read_fd)
            os.close(write_fd)

        self.assertEqual(
            self.manager.authorize_file_share.call_count, 2
        )

        self.assertEqual(
            self.manager.grant_file_share.call_count, 2
        )

        read_fd, write_fd = os.pipe()

        try:
            self.worker.deliver_authorized_uri("1", write_fd)

            self.assertEqual(
                os.read(read_fd, 4096),
                (
                    self.target.as_uri() + "\r\n"
                    + second_target.as_uri() + "\r\n"
                ).encode("ascii"),
            )
        finally:
            os.close(read_fd)
            os.close(write_fd)

    def test_denied_file_cancels_entire_drop(self):
        self.prepare_multiple()

        self.manager.authorize_file_share.side_effect = [
            object(),
            None,
        ]

        read_fd, write_fd = os.pipe()

        try:
            self.assertFalse(
                self.worker.authorize_and_publish("1", write_fd)
            )
        finally:
            os.close(read_fd)
            os.close(write_fd)

        self.manager.grant_file_share.assert_not_called()
        self.assertNotIn("1", self.worker.transfers)

    def test_failed_provisioning_withdraws_first_copy(self):
        self.prepare_multiple()

        self.execution.session = Mock()

        self.manager.grant_file_share.side_effect = [
            self.target,
            None,
        ]

        read_fd, write_fd = os.pipe()

        try:
            self.assertFalse(
                self.worker.authorize_and_publish("1", write_fd)
            )
        finally:
            os.close(read_fd)
            os.close(write_fd)

        self.execution.session.withdraw_unpublished_drop.assert_called_once_with(
            self.target.parent.name
        )

        self.assertNotIn("1", self.worker.transfers)


class FileTransferURIValidationTest(unittest.TestCase):

    def test_accepts_single_local_file(self):
        result = parse_file_uri(
            b"file:///home/david/Documents/notes.txt\r\n"
        )

        self.assertEqual(
            result,
            Path("/home/david/Documents/notes.txt"),
        )

    def test_rejects_remote_file_uri(self):
        with self.assertRaises(ResourcePermissionError):
            parse_file_uri(
                b"file://remote-host/home/david/notes.txt"
            )

    def test_rejects_multiple_files(self):
        with self.assertRaises(ResourcePermissionError):
            parse_file_uri(
                b"file:///home/david/a.txt\n"
                b"file:///home/david/b.txt\n"
            )

    def test_rejects_parent_traversal(self):
        with self.assertRaises(ResourcePermissionError):
            parse_file_uri(
                b"file:///home/david/../secret.txt"
            )


    def test_multiple_uri_parser(self):
        from nord_user_api.file_transfer import parse_file_uris

        self.assertEqual(
            parse_file_uris(
                b"file:///home/david/a.txt\n"
                b"file:///home/david/b.txt\n"
            ),
            [
                Path("/home/david/a.txt"),
                Path("/home/david/b.txt"),
            ],
        )

    def test_multiple_uri_parser_rejects_duplicates(self):
        from nord_user_api.file_transfer import parse_file_uris

        with self.assertRaises(ResourcePermissionError):
            parse_file_uris(
                b"file:///home/david/a.txt\n"
                b"file:///home/david/a.txt\n"
            )


class DirectoryDropTest(unittest.TestCase):

    def test_snapshot_preserves_tree_and_isolates_originals(self):
        from nord_user_api.directory_drop import (
            copy_directory_snapshot,
        )

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            original = root / "Project"
            original.mkdir()

            nested = original / "src"
            nested.mkdir()

            empty = original / "empty"
            empty.mkdir()

            document = nested / "main.cpp"
            document.write_bytes(b"original source")

            private = root / "private.txt"
            private.write_bytes(b"private")

            (original / "escape.txt").symlink_to(private)
            (original / ".secret").write_bytes(b"secret")
            (original / "escape-directory").symlink_to(root)

            executable = original / "program"
            executable.write_bytes(b"executable")
            executable.chmod(0o700)

            destination = root / "VirtualProject"

            descriptor = os.open(
                original,
                os.O_RDONLY | os.O_DIRECTORY,
            )

            try:
                copy_directory_snapshot(descriptor, destination)
            finally:
                os.close(descriptor)

            copied = destination / "src" / "main.cpp"

            self.assertEqual(
                copied.read_bytes(),
                b"original source",
            )

            self.assertTrue((destination / "empty").is_dir())

            self.assertNotEqual(
                document.stat().st_ino,
                copied.stat().st_ino,
            )

            document.write_bytes(b"external change")

            self.assertEqual(
                copied.read_bytes(),
                b"original source",
            )

            self.assertFalse((destination / "escape.txt").exists())
            self.assertFalse((destination / ".secret").exists())
            self.assertFalse(
                (destination / "escape-directory").exists()
            )
            self.assertFalse((destination / "program").exists())

    def test_directory_selection_rejects_symbolic_links(self):
        from nord_user_api.file_transfer import selected_drop_resource

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            home = root / "home"
            home.mkdir()

            outside = root / "outside"
            outside.mkdir()

            link = home / "link"
            link.symlink_to(outside)

            with self.assertRaises((OSError, ResourcePermissionError)):
                with selected_drop_resource(link, home):
                    self.fail("Symbolic link was accepted.")

    def test_directory_selection_uses_directory_descriptor(self):
        import stat

        from nord_user_api.file_transfer import selected_drop_resource

        with tempfile.TemporaryDirectory() as temporary:
            home = Path(temporary).resolve()

            folder = home / "Project"
            folder.mkdir()

            with selected_drop_resource(folder, home) as (
                descriptor, parent
            ):
                self.assertTrue(
                    stat.S_ISDIR(os.fstat(descriptor).st_mode)
                )

    def test_directory_drop_routes_through_permission_manager(self):
        fixture = FileTransferWorkerTest()
        fixture.setUp()

        self.addCleanup(fixture.doCleanups)

        folder = fixture.home / "Project"
        folder.mkdir()

        target = fixture.target.parent / "Project"

        fixture.manager.grant_directory_drop.return_value = target

        read_fd, write_fd = os.pipe()

        try:
            os.write(
                write_fd,
                folder.as_uri().encode() + bytes([13, 10]),
            )
        finally:
            os.close(write_fd)

        try:
            fixture.worker.prepare("1", read_fd)
        finally:
            os.close(read_fd)

        fixture.manager.authorize_file_share.assert_not_called()

        read_fd, write_fd = os.pipe()

        try:
            self.assertTrue(
                fixture.worker.authorize_and_publish("1", write_fd)
            )
        finally:
            os.close(read_fd)
            os.close(write_fd)

        fixture.manager.authorize_file_share.assert_called_once_with(
            fixture.identity,
            folder,
            directory=True,
        )

        fixture.manager.grant_directory_drop.assert_called_once()
        fixture.manager.grant_file_share.assert_not_called()

        self.assertEqual(
            fixture.worker.transfers["1"]["targets"],
            (target,),
        )


if __name__ == "__main__":
    unittest.main()
