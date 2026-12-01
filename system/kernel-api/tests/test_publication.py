import os
import plistlib
import tempfile
import unittest

from pathlib import Path

from nord_user_api.publication import (
    PublicationError,
    prepare_snapshot,
)


class PackagePublicationTest(unittest.TestCase):

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)

        root = Path(temporary.name)

        self.staging = root / "staging"
        self.quarantine = root / "quarantine"

        self.staging.mkdir(mode=0o700)
        self.quarantine.mkdir(mode=0o700)

        self.bundle = self.staging / "Editor.app"

        self.launcher = (
            self.bundle / "Contents/MacOS/launch"
        )

        self.launcher.parent.mkdir(parents=True)

        self.launcher.write_text("#!/bin/sh\nexit 0\n")
        self.launcher.chmod(0o755)

        self.manifest = (
            self.bundle / "Contents/Info.plist"
        )

        self.data = {
            "TypewriterID": "nord.editor",
            "CFBundleDisplayName": "Editor",
            "TypewriterExecution": {
                "environment": "nordos",
                "architecture": "amd64"
            },
            "NordOSRuntimeProfile":
                "isolated-graphical-v1"
        }

        self.write_manifest()

        for item in self.bundle.rglob("*"):
            if item.is_dir():
                item.chmod(0o755)

        self.bundle.chmod(0o755)

    def write_manifest(self):
        self.manifest.write_bytes(
            plistlib.dumps(self.data)
        )

        self.manifest.chmod(0o644)

    def prepare(self, name="Editor.app"):
        return prepare_snapshot(
            self.staging,
            name,
            self.quarantine,
            os.getuid()
        )

    def test_valid_snapshot(self):
        snapshot, receipt = self.prepare()

        self.assertEqual(
            receipt["identity"]["id"],
            "nord.editor"
        )

        self.assertEqual(
            len(receipt["sha256"]), 64
        )

        copied = (
            snapshot / "payload.app/Contents/MacOS/launch"
        )

        self.assertEqual(
            copied.read_bytes(),
            self.launcher.read_bytes()
        )

        self.assertEqual(
            copied.stat().st_mode & 0o777,
            0o555
        )

    def test_snapshot_independent_of_staging(self):
        snapshot, receipt = self.prepare()

        self.launcher.write_text("changed")

        copied = (
            snapshot / "payload.app/Contents/MacOS/launch"
        )

        self.assertNotEqual(
            copied.read_bytes(),
            self.launcher.read_bytes()
        )

    def test_repeatable_integrity_digest(self):
        _, first = self.prepare()
        _, second = self.prepare()

        self.assertEqual(
            first["sha256"],
            second["sha256"]
        )

    def test_symbolic_link_rejected(self):
        link = self.bundle / "link"
        link.symlink_to("/etc/passwd")

        with self.assertRaises(PublicationError):
            self.prepare()

        self.assertEqual(
            list(self.quarantine.iterdir()), []
        )

    def test_hardlink_rejected(self):
        os.link(
            self.launcher,
            self.bundle / "duplicate"
        )

        with self.assertRaises(PublicationError):
            self.prepare()

    def test_special_file_rejected(self):
        os.mkfifo(self.bundle / "fifo")

        with self.assertRaises(PublicationError):
            self.prepare()

    def test_privileged_executable_rejected(self):
        self.launcher.chmod(0o4755)

        with self.assertRaises(PublicationError):
            self.prepare()

    def test_writable_by_group_rejected(self):
        self.launcher.chmod(0o775)

        with self.assertRaises(PublicationError):
            self.prepare()

    def test_traversal_rejected(self):
        with self.assertRaises(PublicationError):
            self.prepare("../Editor.app")

    def test_legacy_execution_rejected(self):
        self.data["NordOSRuntimeProfile"] = "legacy"

        self.write_manifest()

        with self.assertRaises(PublicationError):
            self.prepare()

    def test_unapproved_network_rejected(self):
        self.data["NordOSOutboundNetwork"] = True

        self.write_manifest()

        with self.assertRaises(PublicationError):
            self.prepare()


if __name__ == "__main__":
    unittest.main()
