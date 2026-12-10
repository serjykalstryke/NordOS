"""Validate the public application discovery contract."""

import json
import tempfile
import unittest

from pathlib import Path
from unittest.mock import patch

from nord_user_api.api import UserAPI, API_VERSION


class ApplicationDiscoveryTest(unittest.TestCase):

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)

        self.root = Path(temporary.name)
        self.home = self.root / "UserSpace"
        self.space = self.root / "ApplicationSpace"

        self.home.mkdir()
        self.space.mkdir()

        (self.home / "Applications").mkdir()
        (self.home / "Games").mkdir()

        self.api = UserAPI(
            home=self.home,
            application_space=self.space,
        )

        self.catalog = {
            "software.nord.write": {
                "id": "software.nord.write",
                "name": "Nord Write",
                "version": "1.0.0",
                "environment": "nordos",
                "architecture": "amd64",
                "icon": "nord-write",
                "runtime_available": True,
                "payload": "/protected/payload",
                "executable": "/protected/executable",
                "arguments": ["private"],
                "runtime_profile": "isolated-v1",
                "service_capabilities": [],
            }
        }

    def pointer(self, identifier, category="Applications"):
        path = self.home / category / f"{identifier}.nord"

        path.write_text(json.dumps({
            "format": 1,
            "application": identifier,
        }))

        return path

    def discover(self):
        with patch.object(
            self.api,
            "installed_applications",
            return_value=self.catalog,
        ):
            return self.api.request({
                "version": API_VERSION,
                "operation": "applications.discover",
            })

    def test_registered_application_is_discoverable(self):
        self.pointer("software.nord.write")

        applications = self.discover()

        self.assertEqual(len(applications), 1)
        app = applications[0]

        self.assertEqual(app["id"], "software.nord.write")
        self.assertEqual(app["name"], "Nord Write")
        self.assertEqual(app["icon"], "nord-write")
        self.assertEqual(app["environment"], "nordos")
        self.assertEqual(app["status"], "installed")
        self.assertTrue(app["runtime_available"])

    def test_unregistered_installation_is_not_exposed(self):
        self.assertEqual(self.discover(), [])

    def test_stale_pointer_is_not_exposed(self):
        self.pointer("software.nord.missing")
        self.assertEqual(self.discover(), [])

    def test_duplicate_pointers_are_deduplicated(self):
        self.pointer("software.nord.write")
        self.pointer("software.nord.write", "Games")

        self.assertEqual(len(self.discover()), 1)

    def test_execution_metadata_is_not_exposed(self):
        self.pointer("software.nord.write")

        app = self.discover()[0]

        for field in (
            "payload",
            "executable",
            "arguments",
            "runtime_profile",
            "service_capabilities",
            "reference",
        ):
            self.assertNotIn(field, app)

        json.dumps(app)

    def test_unavailable_runtime_is_reported(self):
        self.pointer("software.nord.write")

        self.catalog["software.nord.write"][
            "runtime_available"
        ] = False

        app = self.discover()[0]

        self.assertFalse(app["runtime_available"])
        self.assertEqual(app["status"], "installed")

    def test_discovery_is_sorted_by_display_name(self):
        self.pointer("software.nord.write")
        self.pointer("software.nord.browser")

        self.catalog["software.nord.browser"] = {
            **self.catalog["software.nord.write"],
            "id": "software.nord.browser",
            "name": "Nord Browser",
        }

        self.assertEqual(
            [app["name"] for app in self.discover()],
            ["Nord Browser", "Nord Write"],
        )


if __name__ == "__main__":
    unittest.main()
