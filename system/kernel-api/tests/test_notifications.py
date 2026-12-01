import json
import os
import tempfile
import unittest

from pathlib import Path
from unittest.mock import patch

from nord_user_api.notifications import notify_catalog


class CatalogNotificationTest(unittest.TestCase):

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)

        self.directory = Path(temporary.name)
        self.directory.chmod(0o755)

        self.owner = os.getuid()

    def notify(self, operation):
        return notify_catalog(
            operation,
            self.directory,
            owner=self.owner
        )

    def test_revision_publication(self):
        event = self.notify("publish")

        recorded = json.loads(
            (self.directory / "revision").read_text()
        )

        self.assertEqual(event, recorded)
        self.assertEqual(recorded["version"], 1)

    def test_unique_revisions(self):
        first = self.notify("publish")
        second = self.notify("restore")

        self.assertNotEqual(
            first["revision"],
            second["revision"]
        )

    def test_supported_operations(self):
        for operation in (
            "publish", "retire", "restore", "discovery"
        ):
            self.assertEqual(
                self.notify(operation)["operation"],
                operation
            )

    def test_invalid_operation(self):
        with self.assertRaises(ValueError):
            self.notify("execute")

    def test_untrusted_directory(self):
        self.directory.chmod(0o777)

        with self.assertRaises(PermissionError):
            self.notify("publish")

    def test_unauthorized_publication(self):
        with patch(
            "nord_user_api.notifications.os.geteuid",
            return_value=self.owner + 1
        ):
            with self.assertRaises(PermissionError):
                self.notify("publish")

    def test_no_temporary_files_remaining(self):
        self.notify("discovery")

        self.assertEqual(
            sorted(
                path.name
                for path in self.directory.iterdir()
            ),
            ["revision"]
        )


if __name__ == "__main__":
    unittest.main()
