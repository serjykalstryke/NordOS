import array
import fcntl
import json
import os
import shutil
import socket
import subprocess
import tempfile
import unittest

from pathlib import Path
from unittest.mock import Mock

from nord_kernel_api import KernelAPI
from nord_user_api.api import UserAPI
from nord_user_api.confined_session import (
    run_confined_session,
)

from nord_user_api.large_requests import (
    LARGE_RESPONSE_MARKER,
    MAX_RESPONSE_BYTES,
    REQUIRED_SEALS,
)


@unittest.skipUnless(
    os.environ.get("NORD_NATIVE_IMPORT_PROBE"),
    "Native import probe not supplied"
)
class NativeImportTest(unittest.TestCase):

    def setUp(self):
        self.probe = Path(
            os.environ["NORD_NATIVE_IMPORT_PROBE"]
        )

        self.large = json.dumps({
            "version": 1,
            "ok": True,
            "result": {
                "text": "N" * 1048576
            },
        }).encode()

        self.small = json.dumps({
            "version": 1,
            "ok": True,
            "result": {"text": "NordOS"},
        }).encode()

    def response_file(
        self, sealed=True, oversized=False
    ):
        fd = os.memfd_create(
            "native-import-test",
            os.MFD_CLOEXEC |
            os.MFD_ALLOW_SEALING
        )

        self.addCleanup(os.close, fd)

        with os.fdopen(
            fd, "wb", closefd=False
        ) as stream:
            stream.write(self.large)

        # Deliberately leave the cursor at EOF.

        if oversized:
            os.ftruncate(
                fd, MAX_RESPONSE_BYTES + 1
            )

        if sealed:
            fcntl.fcntl(
                fd,
                fcntl.F_ADD_SEALS,
                REQUIRED_SEALS
            )

        return fd

    def exchange(
        self, mode, packet, descriptors=()
    ):
        server, client = socket.socketpair(
            socket.AF_UNIX,
            socket.SOCK_SEQPACKET
        )

        with server, client:
            server.settimeout(5)

            environment = {
                **os.environ,
                "NORD_USER_API_CHANNEL":
                    "stdin-seqpacket-v1",
            }

            with subprocess.Popen(
                [str(self.probe), mode],
                stdin=client,
                env=environment,
            ) as process:
                client.close()

                try:
                    request = json.loads(
                        server.recv(65536)
                    )

                    self.assertNotIn(
                        "application", request
                    )

                    if mode == "unsolicited":
                        self.assertEqual(
                            request["operation"],
                            "documents.files"
                        )

                        self.assertNotIn(
                            "response_transport",
                            request
                        )
                    else:
                        self.assertEqual(
                            request["operation"],
                            "documents.import_text"
                        )

                        self.assertEqual(
                            request["response_transport"],
                            "sealed-memfd-v1"
                        )

                    ancillary = []

                    if descriptors:
                        ancillary.append((
                            socket.SOL_SOCKET,
                            socket.SCM_RIGHTS,
                            array.array(
                                "i", descriptors
                            ),
                        ))

                    server.sendmsg(
                        [packet], ancillary
                    )

                    self.assertEqual(
                        process.wait(timeout=15),
                        0
                    )

                finally:
                    if process.poll() is None:
                        process.kill()
                        process.wait()

    def test_small_response(self):
        self.exchange("small", self.small)

    def test_sealed_response_at_end(self):
        self.exchange(
            "large",
            LARGE_RESPONSE_MARKER,
            [self.response_file()]
        )

    def test_unsealed_response(self):
        self.exchange(
            "reject",
            LARGE_RESPONSE_MARKER,
            [self.response_file(sealed=False)]
        )

    def test_oversized_response(self):
        self.exchange(
            "reject",
            LARGE_RESPONSE_MARKER,
            [self.response_file(oversized=True)]
        )

    def test_missing_descriptor(self):
        self.exchange(
            "reject",
            LARGE_RESPONSE_MARKER
        )

    def test_multiple_descriptors(self):
        self.exchange(
            "reject",
            LARGE_RESPONSE_MARKER,
            [
                self.response_file(),
                self.response_file()
            ]
        )

    def test_unexpected_descriptor(self):
        self.exchange(
            "reject",
            self.small,
            [self.response_file()]
        )

    def test_unsolicited_response(self):
        self.exchange(
            "unsolicited",
            LARGE_RESPONSE_MARKER,
            [self.response_file()]
        )

    def test_invalid_json_response(self):
        self.exchange(
            "reject",
            b"not-json"
        )

    @unittest.skipUnless(
        os.environ.get("NORD_TEST_CONFINEMENT") == "1",
        "Live confinement validation not requested"
    )
    def test_live_confined_native_import(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)

            home = root / "home"
            documents = home / "Documents"
            documents.mkdir(parents=True)

            application = root / "application"
            data = root / "data"

            application.mkdir(mode=0o700)
            data.mkdir(mode=0o700)

            shutil.copy2(
                self.probe,
                application / "launch"
            )

            shutil.copy2(
                self.probe.parent /
                "libnord-toolkit-base.so.1",
                application /
                "libnord-toolkit-base.so.1"
            )

            text = "N" * 1048576

            for filename in (
                "allowed.md",
                "denied.md",
            ):
                (documents / filename).write_text(text)

            authorizer = Mock(
                side_effect=lambda permission:
                    permission.filename != "denied.md"
            )

            api = UserAPI(
                home=home,
                authorizer=authorizer
            )

            for mode in ("large", "denied"):
                result = run_confined_session(
                    api,
                    KernelAPI(),
                    "test.native.import",
                    application,
                    "launch",
                    data,
                    (mode,)
                )

                self.assertEqual(result, 0)

            self.assertEqual(
                authorizer.call_count, 2
            )

            for call in authorizer.call_args_list:
                self.assertEqual(
                    call.args[0].application,
                    "test.native.import"
                )

            self.assertEqual(
                (documents / "allowed.md").read_text(),
                text
            )

            print(
                "Live native C++ import validated."
            )


if __name__ == "__main__":
    unittest.main()
