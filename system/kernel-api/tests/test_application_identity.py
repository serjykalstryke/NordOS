import os
import json
import plistlib
import tempfile
import unittest

from pathlib import Path
from unittest.mock import patch

from nord_user_api.api import UserAPI, APIError


class ApplicationIdentityTest(unittest.TestCase):

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)

        self.root = Path(temporary.name)
        self.home = self.root / "home"

        self.space = self.root / "ApplicationSpace"

        self.payload = (
            self.space / "NordOS" / "Applications"
            / "Test.app"
        )

        self.reference = (
            self.home / "Applications" / "Test.app"
            / "Contents/Info.plist"
        )

        self.manifest = (
            self.payload / "Contents/Info.plist"
        )

        self.launcher = (
            self.payload / "Contents/MacOS/launch"
        )

        self.launcher.parent.mkdir(parents=True)
        self.launcher.write_text("#!/bin/sh\\n")
        self.launcher.chmod(0o755)

        self.reference.parent.mkdir(parents=True)

        self.data = {
            "TypewriterID": "test.application",
            "CFBundleDisplayName": "Trusted Application",
            "CFBundleShortVersionString": "1.0",
            "NordOSPayload": str(self.payload),
            "TypewriterExecution": {
                "environment": "nordos",
                "architecture": "amd64",
            },
        }

        self.manifest.write_bytes(
            plistlib.dumps(self.data)
        )

        # Explicitly establish protected fixture permissions,
        # independently of the development machine's umask.
        for directory in (
            self.space,
            self.space / "NordOS",
            self.space / "NordOS/Applications",
            self.payload,
            self.payload / "Contents",
            self.launcher.parent,
        ):
            directory.chmod(0o755)

        self.manifest.chmod(0o644)
        self.launcher.chmod(0o755)

        self.write_reference()

        # Test fixtures are owned by the test runner.
        # Production continues to require root ownership.
        owner = patch(
            "nord_user_api.backends._TRUSTED_UID",
            os.getuid()
        )

        owner.start()
        self.addCleanup(owner.stop)

        self.api = UserAPI(
            home=self.home,
            application_space=self.space
        )

    def write_reference(self, **overrides):
        data = {**self.data, **overrides}

        self.reference.write_bytes(
            plistlib.dumps(data)
        )

    def test_valid_registration(self):
        app = self.api.information("test.application")

        self.assertEqual(
            app["name"], "Trusted Application"
        )

        self.assertTrue(app["runtime_available"])

    def test_user_metadata_is_not_authoritative(self):
        self.write_reference(
            CFBundleDisplayName="Untrusted Name",
            CFBundleShortVersionString="999"
        )

        app = self.api.information("test.application")

        self.assertEqual(
            app["name"], "Trusted Application"
        )

        self.assertEqual(app["version"], "1.0")

    def test_forged_identity_is_rejected(self):
        self.write_reference(
            TypewriterID="forged.application"
        )

        self.assertEqual(self.api.applications(), {})

        with self.assertRaises(APIError):
            self.api.launch("forged.application")

    def test_incorrect_architecture_is_rejected(self):
        self.write_reference(
            TypewriterExecution={
                "environment": "nordos",
                "architecture": "arm64",
            }
        )

        self.assertEqual(self.api.applications(), {})

    def test_writable_payload_is_rejected(self):
        self.payload.chmod(0o777)

        self.assertEqual(self.api.applications(), {})

    def test_writable_manifest_is_rejected(self):
        self.manifest.chmod(0o666)

        self.assertEqual(self.api.applications(), {})

    def test_symlinked_launcher_is_rejected(self):
        destination = self.launcher.with_name("other")

        self.launcher.rename(destination)
        self.launcher.symlink_to(destination)

        self.assertEqual(self.api.applications(), {})

    def test_symlinked_manifest_is_rejected(self):
        destination = self.manifest.with_name("other.plist")

        self.manifest.rename(destination)
        self.manifest.symlink_to(destination)

        self.assertEqual(self.api.applications(), {})

    def test_payload_outside_application_space(self):
        self.write_reference(
            NordOSPayload=str(self.home)
        )

        self.assertEqual(self.api.applications(), {})


    def test_native_nord_pointer(self):
        self.reference.unlink()

        pointer = self.home / "Applications/Test.nord"

        pointer.write_text(json.dumps({
            "format": 1,
            "application": "test.application"
        }))

        app = self.api.information("test.application")

        self.assertEqual(app["reference"], str(pointer))
        self.assertEqual(app["environment"], "nordos")
        self.assertEqual(app["name"], "Trusted Application")


if __name__ == "__main__":
    unittest.main()
