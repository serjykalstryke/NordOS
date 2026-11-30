import array
import fcntl
import json
import os
import socket
import tempfile
import threading
import unittest

from pathlib import Path
from unittest.mock import Mock, patch

from nord_kernel_api import KernelAPI
from nord_user_api.api import UserAPI

from nord_user_api.confined_session import (
    SessionBroker,
    run_confined_session,
)

from nord_user_api.large_requests import (
    LARGE_RESPONSE_MARKER,
    MAX_MESSAGE_BYTES,
    MAX_RESPONSE_BYTES,
    REQUIRED_SEALS,
)


class DocumentImportTest(unittest.TestCase):

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)

        self.root = Path(temporary.name)
        self.home = self.root / "home"
        self.documents = self.home / "Documents"

        self.documents.mkdir(parents=True)

        self.authorizer = Mock(return_value=True)

        self.api = UserAPI(
            home=self.home,
            authorizer=self.authorizer
        )

        self.broker = SessionBroker(
            self.api, "test.import"
        )

    def request(self, **fields):
        return self.broker.handle(
            json.dumps({
                "version": 1,
                **fields
            }).encode("utf-8")
        )

    def test_authorized_file_enumeration(self):
        (self.documents / "novel.md").write_text("Text")
        (self.documents / ".hidden").touch()
        (self.documents / "folder").mkdir()

        (self.documents / "alias").symlink_to(
            self.documents / "novel.md"
        )

        os.mkfifo(self.documents / "pipe")

        response = self.request(
            operation="documents.files"
        )

        self.assertTrue(response["ok"])

        self.assertEqual(
            response["result"]["files"],
            ["novel.md"]
        )

        self.authorizer.assert_called_once()

    def test_denied_file_enumeration(self):
        self.authorizer.return_value = False

        with patch.object(
            self.api.documents, "files"
        ) as files:
            response = self.request(
                operation="documents.files"
            )

            self.assertFalse(response["ok"])
            files.assert_not_called()

    def test_authorized_document_import(self):
        folder = self.documents / "Novel"
        folder.mkdir()

        document = folder / "chapter.md"

        text = "# Chapter One\n\nA northern winter. ❄"

        document.write_text(text, encoding="utf-8")

        response = self.request(
            operation="documents.import_text",
            folder="Novel",
            filename="chapter.md"
        )

        self.assertTrue(response["ok"])

        self.assertEqual(
            response["result"]["text"], text
        )

        self.assertEqual(
            response["result"]["bytes_read"],
            len(text.encode("utf-8"))
        )

        self.assertEqual(
            document.read_text(encoding="utf-8"),
            text
        )

        permission = self.authorizer.call_args.args[0]

        self.assertEqual(
            permission.application, "test.import"
        )

        self.assertEqual(
            permission.folder, "Novel"
        )

        self.assertEqual(
            permission.filename, "chapter.md"
        )

    def test_denied_import_does_not_read_file(self):
        self.authorizer.return_value = False

        with patch.object(
            self.api.documents, "import_text"
        ) as read:
            response = self.request(
                operation="documents.import_text",
                filename="private.txt"
            )

            self.assertFalse(response["ok"])
            read.assert_not_called()

    def test_import_rejects_invalid_paths(self):
        for fields in (
            {"filename": "../secret.txt"},
            {"filename": "/etc/passwd"},
            {"filename": ".hidden"},
            {"filename": "secret.txt", "folder": ".."},
            {"filename": "secret.txt", "folder": "/tmp"},
        ):
            with self.subTest(fields=fields):
                response = self.request(
                    operation="documents.import_text",
                    **fields
                )

                self.assertFalse(response["ok"])

        self.authorizer.assert_not_called()

    def test_import_rejects_symlinks_and_special_files(self):
        secret = self.root / "secret.txt"
        secret.write_text("Protected content")

        (self.documents / "alias").symlink_to(secret)

        (self.documents / "linked-folder").symlink_to(
            self.root,
            target_is_directory=True
        )

        (self.documents / "directory").mkdir()
        os.mkfifo(self.documents / "pipe")

        for fields in (
            {"filename": "alias"},
            {"filename": "directory"},
            {"filename": "pipe"},
            {
                "filename": "secret.txt",
                "folder": "linked-folder",
            },
        ):
            with self.subTest(fields=fields):
                response = self.request(
                    operation="documents.import_text",
                    **fields
                )

                self.assertFalse(response["ok"])

    def test_import_rejects_invalid_utf8_and_size(self):
        (self.documents / "binary").write_bytes(
            b"\xff\xfe"
        )

        with (
            self.documents / "oversized"
        ).open("wb") as stream:
            stream.truncate(16 * 1024 * 1024 + 1)

        for filename in ("binary", "oversized"):
            with self.subTest(filename=filename):
                response = self.request(
                    operation="documents.import_text",
                    filename=filename
                )

                self.assertFalse(response["ok"])

    def test_invalid_response_transport(self):
        response = self.request(
            operation="documents.import_text",
            filename="test.txt",
            response_transport="unsupported"
        )

        self.assertFalse(response["ok"])
        self.authorizer.assert_not_called()

    def exchange(self, **fields):
        server, client = socket.socketpair(
            socket.AF_UNIX,
            socket.SOCK_SEQPACKET
        )

        with server, client:
            client.settimeout(5)

            worker = threading.Thread(
                target=self.broker.serve,
                args=(server,)
            )

            worker.start()

            try:
                client.send(json.dumps({
                    "version": 1,
                    **fields
                }).encode("utf-8"))

                descriptors = array.array("i")

                packet, ancillary, flags, _ = (
                    client.recvmsg(
                        MAX_MESSAGE_BYTES + 1,
                        socket.CMSG_SPACE(
                            4 * descriptors.itemsize
                        ),
                        socket.MSG_CMSG_CLOEXEC
                    )
                )

                try:
                    for level, kind, data in ancillary:
                        self.assertEqual(level, socket.SOL_SOCKET)
                        self.assertEqual(kind, socket.SCM_RIGHTS)

                        descriptors.frombytes(
                            data[
                                :len(data)
                                - len(data) % descriptors.itemsize
                            ]
                        )

                    self.assertFalse(
                        flags & (
                            socket.MSG_TRUNC
                            | socket.MSG_CTRUNC
                        )
                    )

                    if packet == LARGE_RESPONSE_MARKER:
                        self.assertEqual(len(descriptors), 1)

                        fd = descriptors[0]

                        seals = fcntl.fcntl(
                            fd, fcntl.F_GET_SEALS
                        )

                        self.assertEqual(
                            seals & REQUIRED_SEALS,
                            REQUIRED_SEALS
                        )

                        size = os.fstat(fd).st_size

                        self.assertGreater(
                            size, MAX_MESSAGE_BYTES
                        )

                        self.assertLessEqual(
                            size, MAX_RESPONSE_BYTES
                        )

                        with os.fdopen(
                            fd, "rb", closefd=False
                        ) as stream:
                            packet = stream.read()

                        self.assertEqual(
                            len(packet), size
                        )

                    else:
                        self.assertEqual(
                            len(descriptors), 0
                        )

                    return json.loads(packet)

                finally:
                    for fd in descriptors:
                        os.close(fd)

            finally:
                client.shutdown(socket.SHUT_RDWR)
                worker.join()

    def test_large_sealed_import_response(self):
        text = "Northern manuscript. ❄\n" * 65536

        (self.documents / "novel.md").write_text(
            text, encoding="utf-8"
        )

        response = self.exchange(
            operation="documents.import_text",
            filename="novel.md",
            response_transport="sealed-memfd-v1"
        )

        self.assertTrue(response["ok"])

        self.assertEqual(
            response["result"]["text"], text
        )

    def test_large_import_requires_negotiation(self):
        (self.documents / "large.txt").write_text(
            "N" * 1048576
        )

        response = self.exchange(
            operation="documents.import_text",
            filename="large.txt"
        )

        self.assertFalse(response["ok"])

        self.assertEqual(
            response["error"], "Response too large."
        )

    @unittest.skipUnless(
        os.environ.get("NORD_TEST_CONFINEMENT") == "1",
        "Live namespace validation not requested"
    )
    def test_live_confined_document_import(self):
        text = "NordOS manuscript.\n" * 65536

        (self.documents / "allowed.md").write_text(text)
        (self.documents / "denied.md").write_text(text)

        application = self.root / "application"
        data = self.root / "data"

        application.mkdir(mode=0o700)
        data.mkdir(mode=0o700)

        program = application / "launch"

        program.write_text("""#!/usr/bin/python3
import array
import fcntl
import json
import os
import socket
from pathlib import Path

assert not Path("/UserSpace").exists()
assert not Path("/ApplicationSpace").exists()
assert not Path("/KernelSpace").exists()
assert not Path("/data/Documents/allowed.md").exists()

channel = socket.socket(fileno=os.dup(0))
channel.settimeout(5)

def request(**fields):
    channel.send(json.dumps({
        "version": 1,
        **fields
    }).encode())

    descriptors = array.array("i")

    packet, ancillary, flags, _ = channel.recvmsg(
        65537,
        socket.CMSG_SPACE(4 * descriptors.itemsize),
        socket.MSG_CMSG_CLOEXEC
    )

    try:
        for level, kind, data in ancillary:
            assert level == socket.SOL_SOCKET
            assert kind == socket.SCM_RIGHTS
            descriptors.frombytes(data)

        assert not flags & (
            socket.MSG_TRUNC | socket.MSG_CTRUNC
        )

        if packet == b"NORD-USER-API-RESPONSE-FD/1":
            assert len(descriptors) == 1

            fd = descriptors[0]

            seals = (
                fcntl.F_SEAL_WRITE
                | fcntl.F_SEAL_SHRINK
                | fcntl.F_SEAL_GROW
                | fcntl.F_SEAL_SEAL
            )

            assert fcntl.fcntl(fd, fcntl.F_GET_SEALS) & seals == seals
            assert 65536 < os.fstat(fd).st_size <= 32 * 1024 * 1024

            with os.fdopen(fd, "rb", closefd=False) as stream:
                packet = stream.read()

        else:
            assert not descriptors

        return json.loads(packet)

    finally:
        for fd in descriptors:
            os.close(fd)

files = request(operation="documents.files")

assert files["ok"]
assert "allowed.md" in files["result"]["files"]

denied = request(
    operation="documents.import_text",
    filename="denied.md",
    response_transport="sealed-memfd-v1"
)

assert not denied["ok"]

allowed = request(
    operation="documents.import_text",
    filename="allowed.md",
    response_transport="sealed-memfd-v1"
)

assert allowed["ok"]

assert allowed["result"]["text"] == (
    "NordOS manuscript.\\n" * 65536
)

Path("/data/imported.md").write_text(
    allowed["result"]["text"]
)

channel.close()

print("Live authorized document import validated.")
""")

        program.chmod(0o755)

        self.authorizer.side_effect = (
            lambda permission:
            permission.filename != "denied.md"
        )

        result = run_confined_session(
            self.api,
            KernelAPI(),
            "test.import",
            application,
            "launch",
            data
        )

        self.assertEqual(result, 0)

        self.assertEqual(
            (data / "imported.md").read_text(),
            text
        )

        self.assertEqual(
            (self.documents / "allowed.md").read_text(),
            text
        )

        self.assertEqual(
            self.authorizer.call_count, 3
        )

        for call in self.authorizer.call_args_list:
            self.assertEqual(
                call.args[0].application,
                "test.import"
            )


if __name__ == "__main__":
    unittest.main()
