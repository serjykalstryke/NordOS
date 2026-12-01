import json
import os
import plistlib
import tempfile
import unittest

from pathlib import Path
from unittest.mock import patch

from nord_user_api.api import UserAPI
from nord_user_api.discovery import installed_catalog


class ApplicationCatalogTest(unittest.TestCase):

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)

        root = Path(temporary.name)

        self.home = root / "home"
        self.space = root / "ApplicationSpace"

        self.apps = self.home / "Applications"
        self.apps.mkdir(parents=True)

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

        self.payload = self.create_application(
            "Editor",
            "nord.editor"
        )

    def create_application(self, name, identifier):
        payload = (
            self.space / "NordOS/Applications"
            / f"{name}.app"
        )

        launcher = payload / "Contents/MacOS/launch"
        launcher.parent.mkdir(parents=True)

        launcher.write_text("#!/bin/sh\nexit 0\n")
        launcher.chmod(0o755)

        resources = payload / "Contents/Resources"
        resources.mkdir()

        icon = resources / "icon.svg"

        icon.write_text(
            '<svg xmlns="http://www.w3.org/2000/svg"/>'
        )

        manifest = {
            "TypewriterID": identifier,
            "CFBundleDisplayName": name,
            "CFBundleIconFile": "icon.svg",
            "NordOSPayload": str(payload),
            "TypewriterExecution": {
                "environment": "nordos",
                "architecture": "amd64"
            }
        }

        info = payload / "Contents/Info.plist"
        info.write_bytes(plistlib.dumps(manifest))

        self.space.chmod(0o755)

        for item in self.space.rglob("*"):
            if item.is_dir():
                item.chmod(0o755)
            elif item.is_file():
                item.chmod(
                    0o755
                    if item.name == "launch"
                    else 0o644
                )

        return payload

    def pointer(self, name, identifier="nord.editor"):
        path = self.apps / f"{name}.nord"

        path.write_text(json.dumps({
            "format": 1,
            "application": identifier
        }))

        return path

    def test_catalog_without_pointer(self):
        self.assertIn(
            "nord.editor",
            self.api.installed_applications()
        )

        self.assertEqual(
            self.api.applications(), {}
        )

    def test_shared_identity(self):
        self.pointer("Editor")

        installed = installed_catalog(
            self.api
        )["nord.editor"]

        exposed = self.api.information(
            "nord.editor"
        )

        for key in (
            "id", "name", "payload",
            "icon", "desktop_id"
        ):
            self.assertEqual(
                installed[key], exposed[key]
            )

    def test_protected_icon(self):
        self.pointer("Editor")

        self.assertEqual(
            self.api.information("nord.editor")["icon"],
            str(
                self.payload
                / "Contents/Resources/icon.svg"
            )
        )

    def test_writable_icon_rejected(self):
        icon = (
            self.payload
            / "Contents/Resources/icon.svg"
        )

        icon.chmod(0o666)

        self.pointer("Editor")

        self.assertEqual(
            self.api.information("nord.editor")["icon"],
            "application-x-executable"
        )

    def test_duplicate_pointer(self):
        self.pointer("Editor")
        self.pointer("Editor Copy")

        self.assertEqual(
            len(self.api.applications()), 1
        )

    def test_ambiguous_installation(self):
        self.create_application(
            "Conflicting Editor",
            "nord.editor"
        )

        self.create_application(
            "Other",
            "nord.other"
        )

        self.pointer("Editor")
        self.pointer("Other", "nord.other")

        self.assertEqual(
            set(self.api.applications()),
            {"nord.other"}
        )


if __name__ == "__main__":
    unittest.main()
