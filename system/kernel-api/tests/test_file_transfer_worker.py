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


if __name__ == "__main__":
    unittest.main()
