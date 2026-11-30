import os
import plistlib
import tempfile
import unittest

from pathlib import Path
from unittest.mock import Mock, patch

from nord_user_api.api import UserAPI
from nord_user_api.backends import BackendError
from nord_user_api.runtime import application_data


class NativeRuntimeTest(unittest.TestCase):

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)

        self.root = Path(temporary.name)
        self.home = self.root / "home"
        self.documents = self.home / "Documents"
        self.documents.mkdir(parents=True)

        self.space = self.root / "ApplicationSpace"

        self.payload = (
            self.space / "NordOS/Applications/Test.app"
        )

        self.launcher = (
            self.payload / "Contents/MacOS/launch"
        )

        self.manifest = (
            self.payload / "Contents/Info.plist"
        )

        self.reference = (
            self.home / "Applications/Test.app"
            / "Contents/Info.plist"
        )

        self.launcher.parent.mkdir(parents=True)
        self.reference.parent.mkdir(parents=True)

        self.launcher.write_text(
            "#!/bin/sh\nexit 0\n"
        )

        self.launcher.chmod(0o755)

        for directory in (
            self.space,
            self.space / "NordOS",
            self.space / "NordOS/Applications",
            self.payload,
            self.payload / "Contents",
            self.launcher.parent,
        ):
            directory.chmod(0o755)

        self.identity = {
            "TypewriterID": "test.runtime",
            "CFBundleDisplayName": "Runtime Test",
            "CFBundleShortVersionString": "1.0",
            "NordOSPayload": str(self.payload),
            "NordOSRuntimeProfile": "isolated-v1",
            "TypewriterExecution": {
                "environment": "nordos",
                "architecture": "amd64",
            },
        }

        self.write_manifest()

        self.reference.write_bytes(
            plistlib.dumps(self.identity)
        )

        self.authorizer = Mock(return_value=True)

        owner = patch(
            "nord_user_api.backends._TRUSTED_UID",
            os.getuid()
        )

        owner.start()
        self.addCleanup(owner.stop)

        self.api = UserAPI(
            home=self.home,
            application_space=self.space,
            authorizer=self.authorizer
        )

        self.backend = self.api.backends["nordos"]

    def write_manifest(self, **overrides):
        self.manifest.write_bytes(
            plistlib.dumps({
                **self.identity,
                **overrides
            })
        )

        self.manifest.chmod(0o644)

    def test_runtime_profile_is_authoritative(self):
        reference = {
            **self.identity,
            "NordOSRuntimeProfile": "legacy",
        }

        self.reference.write_bytes(
            plistlib.dumps(reference)
        )

        app = self.api.information("test.runtime")

        self.assertEqual(
            app["runtime_profile"],
            "isolated-v1"
        )

    def test_unknown_runtime_profile_is_rejected(self):
        self.write_manifest(
            NordOSRuntimeProfile="unknown"
        )

        self.assertEqual(
            self.api.applications(), {}
        )

    def test_legacy_application_remains_compatible(self):
        self.write_manifest(
            NordOSRuntimeProfile="legacy"
        )

        with patch.object(
            self.backend, "launch"
        ) as launch:

            self.api.launch("test.runtime")

            launch.assert_called_once()

            self.assertEqual(
                launch.call_args.args[0]["runtime_profile"],
                "legacy"
            )

    def test_isolation_failure_never_falls_back(self):
        kernel = Mock()

        kernel.architecture.return_value = "amd64"
        kernel.execute_confined.return_value = 29

        with patch.object(
            self.backend, "kernel_api", kernel
        ):
            result = self.api.launch("test.runtime")

        self.assertEqual(result["exit_code"], 29)

        self.assertEqual(
            result["runtime_profile"],
            "isolated-v1"
        )

        kernel.execute_confined.assert_called_once()
        kernel.execute.assert_not_called()

    def test_direct_document_access_is_rejected(self):
        document = self.documents / "private.txt"
        document.write_text("Private user content")

        with patch.object(
            self.backend, "kernel_api"
        ) as kernel:

            kernel.architecture.return_value = "amd64"

            with self.assertRaises(BackendError):
                self.api.launch(
                    "test.runtime",
                    document=document
                )

            kernel.execute_confined.assert_not_called()
            kernel.execute.assert_not_called()

    def test_symlinked_data_root_is_rejected(self):
        destination = self.root / "external-data"
        destination.mkdir(mode=0o700)

        (self.home / ".nord-runtime").symlink_to(
            destination,
            target_is_directory=True
        )

        with self.assertRaises(BackendError):
            application_data(
                self.home, "test.runtime"
            )

    @unittest.skipUnless(
        os.environ.get("NORD_TEST_CONFINEMENT") == "1",
        "Live namespace validation not requested"
    )
    def test_live_registered_application_pipeline(self):
        self.launcher.write_text(
            '#!/usr/bin/python3\n'
            'import json\n'
            'import os\n'
            'import socket\n'
            'from pathlib import Path\n'
            'assert not Path("/UserSpace").exists()\n'
            'assert not Path("/ApplicationSpace").exists()\n'
            'channel = socket.socket(fileno=os.dup(0))\n'
            'channel.settimeout(5)\n'
            'request = {"version": 1, "operation": "documents.export_text", "filename": "runtime.txt", "text": "Native runtime validated"}\n'
            'channel.send(json.dumps(request).encode())\n'
            'assert json.loads(channel.recv(65536))["ok"]\n'
            'channel.close()\n'
            'Path("/data/launch-state").write_text("ready")\n'
            'print("Registered native application pipeline validated.")\n'
        )

        result = self.api.launch("test.runtime")

        self.assertEqual(result["exit_code"], 0)

        self.assertEqual(
            (self.documents / "runtime.txt").read_text(),
            "Native runtime validated"
        )

        self.authorizer.assert_called_once()

        permission = (
            self.authorizer.call_args.args[0]
        )

        self.assertEqual(
            permission.application,
            "test.runtime"
        )

        data = application_data(
            self.home,
            "test.runtime"
        )

        self.assertEqual(
            (data / "launch-state").read_text(),
            "ready"
        )

        self.assertEqual(
            data.stat().st_mode & 0o777,
            0o700
        )


    @unittest.skipUnless(
        os.environ.get("NORD_TEST_CONFINEMENT") == "1"
        and os.environ.get("NORD_NATIVE_PROBE")
        and os.environ.get("NORD_NATIVE_BASE_LIBRARY"),
        "Native SDK integration probe not supplied"
    )
    def test_live_native_sdk_pipeline(self):
        import shutil

        shutil.copyfile(
            os.environ["NORD_NATIVE_PROBE"],
            self.launcher
        )

        self.launcher.chmod(0o755)

        library = (
            self.launcher.parent
            / "libnord-toolkit-base.so.1"
        )

        shutil.copyfile(
            os.environ["NORD_NATIVE_BASE_LIBRARY"],
            library
        )

        library.chmod(0o644)

        self.authorizer.side_effect = (
            lambda permission:
                permission.filename != "denied.txt"
        )

        result = self.api.launch("test.runtime")

        self.assertEqual(result["exit_code"], 0)

        self.assertEqual(
            result["runtime_profile"],
            "isolated-v1"
        )

        self.assertFalse(
            (self.documents / "denied.txt").exists()
        )

        self.assertEqual(
            (self.documents / "native-sdk.md").read_text(),
            "# NordOS\n\nNative SDK validated."
        )

        self.assertEqual(
            (self.documents / "large-native.md").read_text(),
            "N" * (1024 * 1024)
        )

        self.assertEqual(
            self.authorizer.call_count, 5
        )

        for call in self.authorizer.call_args_list:
            self.assertEqual(
                call.args[0].application,
                "test.runtime"
            )


if __name__ == "__main__":
    unittest.main()
