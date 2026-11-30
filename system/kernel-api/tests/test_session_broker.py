import json
import os
import tempfile
import unittest

from pathlib import Path
from unittest.mock import Mock

from nord_kernel_api import KernelAPI
from nord_user_api.api import UserAPI
from nord_user_api.confined_session import (
    MAX_MESSAGE_BYTES,
    SessionBroker,
    run_confined_session,
)


class SessionBrokerTest(unittest.TestCase):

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
            self.api, "test.application"
        )

    def request(self, **fields):
        return self.broker.handle(
            json.dumps({
                "version": 1,
                **fields
            }).encode("utf-8")
        )

    def test_session_identity_is_authoritative(self):
        response = self.request(
            operation="documents.folders"
        )

        self.assertTrue(response["ok"])

        permission = self.authorizer.call_args.args[0]

        self.assertEqual(
            permission.application,
            "test.application"
        )

    def test_identity_spoofing_is_rejected(self):
        response = self.request(
            operation="documents.folders",
            application="another.application"
        )

        self.assertFalse(response["ok"])
        self.authorizer.assert_not_called()

    def test_unapproved_operations_are_rejected(self):
        for operation in (
            "applications.launch",
            "applications.open",
            "kernel.execute",
            "power.request",
        ):
            with self.subTest(operation=operation):
                self.assertFalse(
                    self.request(
                        operation=operation
                    )["ok"]
                )

        self.authorizer.assert_not_called()

    def test_user_denial_prevents_document_creation(self):
        self.authorizer.return_value = False

        response = self.request(
            operation="documents.export_text",
            filename="denied.txt",
            text="Private content"
        )

        self.assertFalse(response["ok"])

        self.assertFalse(
            (self.documents / "denied.txt").exists()
        )

    def test_authorized_document_creation(self):
        response = self.request(
            operation="documents.export_text",
            filename="allowed.txt",
            text="Authorized content"
        )

        self.assertTrue(response["ok"])

        self.assertEqual(
            (self.documents / "allowed.txt").read_text(),
            "Authorized content"
        )

    def test_invalid_messages_are_rejected(self):
        for message in (
            b"not-json",
            b"null",
            b"[]",
            b'{"version":true,"operation":"documents.folders"}',
            b'{"version":1,"operation":[]}',
            b"x" * (MAX_MESSAGE_BYTES + 1),
        ):
            with self.subTest(message=message[:30]):
                self.assertFalse(
                    self.broker.handle(message)["ok"]
                )

        self.authorizer.assert_not_called()

    @unittest.skipUnless(
        os.environ.get("NORD_TEST_CONFINEMENT") == "1",
        "Live namespace validation not requested"
    )
    def test_live_confined_user_api_session(self):
        application = self.root / "application"
        data = self.root / "data"

        application.mkdir(mode=0o700)
        data.mkdir(mode=0o700)

        program = application / "launch"

        program.write_text(
            '#!/usr/bin/python3\n'
            'import json\n'
            'import os\n'
            'import socket\n'
            'from pathlib import Path\n'
            'assert not Path("/UserSpace").exists()\n'
            'assert os.environ.get("NORD_USER_API_CHANNEL") == "stdin-seqpacket-v1"\n'
            'channel = socket.socket(fileno=os.dup(0))\n'
            'channel.settimeout(5)\n'
            'def request(**fields):\n'
            '    message = {"version": 1, **fields}\n'
            '    channel.send(json.dumps(message).encode())\n'
            '    return json.loads(channel.recv(65536))\n'
            'assert not request(operation="applications.launch")["ok"]\n'
            'assert not request(operation="documents.folders", application="forged")["ok"]\n'
            'assert request(operation="documents.folders")["ok"]\n'
            'assert not request(operation="documents.export_text", filename="denied.txt", text="denied")["ok"]\n'
            'assert request(operation="documents.export_text", filename="allowed.txt", text="from sandbox")["ok"]\n'
            'channel.close()\n'
            'print("Live confined User API communication validated.")\n'
        )

        program.chmod(0o755)

        self.authorizer.side_effect = (
            lambda permission:
                permission.filename != "denied.txt"
        )

        result = run_confined_session(
            self.api,
            KernelAPI(),
            "test.application",
            application,
            "launch",
            data
        )

        self.assertEqual(result, 0)

        self.assertFalse(
            (self.documents / "denied.txt").exists()
        )

        self.assertEqual(
            (self.documents / "allowed.txt").read_text(),
            "from sandbox"
        )

        self.assertEqual(
            self.authorizer.call_count, 3
        )

        for call in self.authorizer.call_args_list:
            self.assertEqual(
                call.args[0].application,
                "test.application"
            )


if __name__ == "__main__":
    unittest.main()
