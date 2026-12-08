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


    def test_live_control_protocol_authorizes_and_delivers_drop(self):
        import array
        import select
        import threading

        self.worker.connection.close()

        server, client = socket.socketpair(
            socket.AF_UNIX,
            socket.SOCK_SEQPACKET,
        )

        self.connection.control = server
        self.worker.connection = server

        owned = []

        def make_pipe():
            read_fd, write_fd = os.pipe()
            owned.extend((read_fd, write_fd))
            return read_fd, write_fd

        def close_owned(descriptor):
            if descriptor in owned:
                os.close(descriptor)
                owned.remove(descriptor)

        def send_descriptor(command, descriptor):
            packet = f"{command} 1".encode("ascii")

            sent = client.sendmsg(
                [packet],
                [
                    (
                        socket.SOL_SOCKET,
                        socket.SCM_RIGHTS,
                        array.array("i", [descriptor]),
                    )
                ],
            )

            self.assertEqual(sent, len(packet))
            close_owned(descriptor)

        thread = threading.Thread(
            target=self.worker.serve,
            daemon=True,
        )

        try:
            thread.start()

            # Prepare the selected User Space document.
            source_read, source_write = make_pipe()

            payload = (self.file.as_uri() + "\r\n").encode("ascii")

            self.assertEqual(
                os.write(source_write, payload),
                len(payload),
            )

            close_owned(source_write)

            send_descriptor(
                "NORD-FILE-PREPARE-1",
                source_read,
            )

            # Register the destination URI recipient.
            recipient_read, recipient_write = make_pipe()

            send_descriptor(
                "NORD-FILE-URI-1",
                recipient_write,
            )

            # Commit authorization through the actual control protocol.
            acknowledgement_read, acknowledgement_write = make_pipe()

            send_descriptor(
                "NORD-FILE-COMMIT-1",
                acknowledgement_write,
            )

            ready, _, _ = select.select(
                [acknowledgement_read],
                [],
                [],
                3.0,
            )

            self.assertTrue(
                ready,
                "File transfer worker did not acknowledge authorization.",
            )

            acknowledgement = os.read(acknowledgement_read, 1)

            self.assertEqual(acknowledgement, b"1")

            ready, _, _ = select.select(
                [recipient_read],
                [],
                [],
                3.0,
            )

            self.assertTrue(
                ready,
                "Authorized resource URI was not delivered.",
            )

            received = os.read(recipient_read, 4096)

            self.assertEqual(
                received,
                (self.target.as_uri() + "\r\n").encode("ascii"),
            )

            self.manager.authorize_file_share.assert_called_once_with(
                self.identity,
                self.file,
            )

            self.manager.grant_file_share.assert_called_once()

            close_owned(acknowledgement_read)
            close_owned(recipient_read)

        finally:
            self.worker.stopped.set()
            thread.join(timeout=2)

            for descriptor in reversed(owned):
                try:
                    os.close(descriptor)
                except OSError:
                    pass

            client.close()
            server.close()

            self.assertFalse(
                thread.is_alive(),
                "File transfer worker did not terminate.",
            )


    def test_registered_execution_drives_cpp_file_drop(self):
        # MultipleFileTransferTest inherits the fixture tests.
        # Run this cross-process integration test only once.
        if type(self) is not FileTransferWorkerTest:
            self.skipTest("Cross-process integration runs in the base fixture.")

        import os
        import select
        import subprocess
        import threading
        import uuid

        from pathlib import Path
        from unittest.mock import patch

        from nord_user_api.file_transfer import FileTransferWorker
        from nord_user_api.wayland_execution import register_execution

        binary = os.environ.get(
            "NORD_EXECUTION_BRIDGE_TEST_BINARY"
        )

        if not binary:
            self.skipTest("C++ execution bridge test binary was not supplied.")

        runtime = Path("/run/user") / str(os.getuid())

        self.assertTrue(runtime.is_dir())

        display = "nord-transfer-" + uuid.uuid4().hex
        control_path = runtime / (display + "-execution.control")

        self.manager.authorize_file_share.reset_mock()
        self.manager.grant_file_share.reset_mock()

        bridge = subprocess.Popen(
            [binary, str(control_path)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
        )

        try:
            ready, _, _ = select.select(
                [bridge.stdout],
                [],
                [],
                5,
            )

            if not ready:
                bridge.kill()
                stdout, stderr = bridge.communicate(timeout=5)
                self.fail(
                    "C++ bridge did not become ready. "
                    f"stdout={stdout!r}, stderr={stderr!r}"
                )

            self.assertEqual(
                bridge.stdout.readline().strip(),
                "READY",
            )

            with patch.dict(
                os.environ,
                {"WAYLAND_DISPLAY": display},
            ):
                with register_execution(self.identity) as registered:
                    worker = FileTransferWorker(
                        self.execution,
                        registered,
                        self.home,
                    )

                    thread = threading.Thread(
                        target=worker.serve,
                        daemon=True,
                    )

                    thread.start()

                    try:
                        bridge.stdin.write(
                            str(registered.endpoint) + "\n"
                            + self.identity.application + "\n"
                            + self.identity.session.hex + "\n"
                            + self.file.as_uri() + "\n"
                            + self.target.as_uri() + "\n"
                        )

                        bridge.stdin.flush()

                        try:
                            stdout, stderr = bridge.communicate(
                                timeout=20
                            )
                        except subprocess.TimeoutExpired:
                            bridge.kill()
                            stdout, stderr = bridge.communicate(timeout=5)

                            self.fail(
                                "Cross-process file transfer timed out. "
                                f"stdout={stdout!r}, stderr={stderr!r}"
                            )

                        self.assertEqual(
                            bridge.returncode,
                            0,
                            f"C++ bridge failed. stdout={stdout!r}, "
                            f"stderr={stderr!r}",
                        )

                        self.assertIn(
                            "=== CROSS-PROCESS FILE TRANSFER PASSED ===",
                            stdout,
                        )

                    finally:
                        worker.stopped.set()
                        thread.join(timeout=2)

                        self.assertFalse(
                            thread.is_alive(),
                            "File transfer worker did not terminate.",
                        )

            self.manager.authorize_file_share.assert_called_once_with(
                self.identity,
                self.file,
            )

            self.manager.grant_file_share.assert_called_once()

        finally:
            if bridge.poll() is None:
                bridge.kill()
                bridge.communicate(timeout=5)



    def test_registered_execution_drives_compositor_file_drop(self):
        # This cross-process test runs once, not in inherited fixtures.
        if type(self) is not FileTransferWorkerTest:
            self.skipTest("Compositor integration runs in the base fixture.")

        import os
        import select
        import subprocess
        import threading
        import time
        import uuid

        from unittest.mock import patch

        from nord_user_api.wayland_execution import register_execution

        binary = os.environ.get("NORD_DND_PROTOCOL_TEST_BINARY")

        if not binary:
            self.skipTest("Compositor DND test binary was not supplied.")

        runtime = Path("/run/user") / str(os.getuid())
        self.assertTrue(runtime.is_dir())

        display = "nord-dnd-" + uuid.uuid4().hex

        self.manager.authorize_file_share.reset_mock()
        self.manager.grant_file_share.reset_mock()

        environment = os.environ.copy()
        environment.update({
            "WAYLAND_DISPLAY": display,
            "NORD_DND_PYTHON_WORKER": "1",
        })

        bridge = subprocess.Popen(
            [
                binary,
                "--gtest_filter="
                "DndProtocol.ExecutionRegisteredFileDropWaitsForAuthorization",
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            bufsize=0,
            env=environment,
        )

        ready_output = bytearray()
        marker = b"NORD-DND-READY\n"

        try:
            deadline = time.monotonic() + 5

            while marker not in ready_output:
                remaining = deadline - time.monotonic()

                if remaining <= 0:
                    break

                ready, _, _ = select.select(
                    [bridge.stdout], [], [], remaining
                )

                if not ready:
                    break

                chunk = os.read(bridge.stdout.fileno(), 4096)

                if not chunk:
                    break

                ready_output.extend(chunk)

            if marker not in ready_output:
                bridge.kill()
                stdout, stderr = bridge.communicate(timeout=5)

                self.fail(
                    "Compositor DND test did not become ready. "
                    f"stdout={bytes(ready_output) + stdout!r}, "
                    f"stderr={stderr!r}"
                )

            with patch.dict(
                os.environ,
                {"WAYLAND_DISPLAY": display},
            ):
                with register_execution(self.identity) as registered:
                    worker = FileTransferWorker(
                        self.execution,
                        registered,
                        self.home,
                    )

                    thread = threading.Thread(
                        target=worker.serve,
                        daemon=True,
                    )

                    thread.start()

                    try:
                        payload = (
                            str(registered.endpoint) + "\n"
                            + self.identity.application + "\n"
                            + self.identity.session.hex + "\n"
                            + self.file.as_uri() + "\n"
                            + self.target.as_uri() + "\n"
                        ).encode()

                        try:
                            stdout, stderr = bridge.communicate(
                                input=payload,
                                timeout=20,
                            )
                        except subprocess.TimeoutExpired:
                            bridge.kill()
                            stdout, stderr = bridge.communicate(timeout=5)

                            self.fail(
                                "Compositor DND integration timed out. "
                                f"stdout={bytes(ready_output) + stdout!r}, "
                                f"stderr={stderr!r}"
                            )

                    finally:
                        worker.stopped.set()
                        thread.join(timeout=2)

                        self.assertFalse(
                            thread.is_alive(),
                            "File transfer worker did not terminate.",
                        )

            combined_output = bytes(ready_output) + stdout

            self.assertEqual(
                bridge.returncode,
                0,
                f"Compositor DND failed. stdout={combined_output!r}, "
                f"stderr={stderr!r}",
            )

            self.assertIn(
                b"ExecutionRegisteredFileDropWaitsForAuthorization",
                combined_output,
            )

            self.assertIn(
                b"[  PASSED  ] 1 test.",
                combined_output,
            )

            self.manager.authorize_file_share.assert_called_once_with(
                self.identity,
                self.file,
            )

            self.manager.grant_file_share.assert_called_once()

        finally:
            if bridge.poll() is None:
                bridge.kill()
                bridge.communicate(timeout=5)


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

    def test_portal_directory_open_rejects_symlinks_and_traversal(self):
        import stat

        from nord_user_api.file_transfer import open_relative_directory

        with tempfile.TemporaryDirectory() as temporary:
            mount = Path(temporary).resolve()

            document = mount / "portal-document"
            document.mkdir()

            folder = document / "Project"
            folder.mkdir()

            with open_relative_directory(
                mount,
                Path("portal-document/Project"),
            ) as descriptor:
                self.assertTrue(
                    stat.S_ISDIR(os.fstat(descriptor).st_mode)
                )

            link = mount / "shortcut"
            link.symlink_to(folder, target_is_directory=True)

            with self.assertRaises(OSError):
                with open_relative_directory(
                    mount, Path("shortcut")
                ):
                    self.fail("Symbolic directory was accepted.")

            with self.assertRaises(ResourcePermissionError):
                with open_relative_directory(
                    mount, Path("../Project")
                ):
                    self.fail("Directory traversal was accepted.")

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
