import json
import tempfile
import unittest

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from nord_user_api.discovery import (
    desktop_command,
    read_desktop,
    provision,
)


class ApplicationDiscoveryTest(unittest.TestCase):

    def test_desktop_command(self):
        self.assertEqual(
            desktop_command({
                "Exec": "/usr/bin/editor --new %F"
            }),
            ("/usr/bin/editor", ["--new"])
        )

    def test_shell_launcher_rejected(self):
        self.assertIsNone(
            desktop_command({
                "Exec": "sh -c 'echo test'"
            })
        )

    def test_hidden_application_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "example.desktop"

            path.write_text(
                "[Desktop Entry]\n"
                "Type=Application\n"
                "Name=Example\n"
                "Exec=example\n"
                "NoDisplay=true\n"
            )

            self.assertIsNone(read_desktop(path))

    def test_pointer_reconciliation(self):
        with tempfile.TemporaryDirectory() as temporary:
            home = Path(temporary)

            api = SimpleNamespace(
                home=home,
                applications=lambda: {}
            )

            catalog = {
                "example": {
                    "id": "example",
                    "name": "Example"
                }
            }

            with patch(
                "nord_user_api.discovery.installed_catalog",
                return_value=catalog
            ):
                provision(api)

                pointer = (
                    home / "Applications/Example.nord"
                )

                self.assertEqual(
                    json.loads(pointer.read_text()),
                    {
                        "format": 1,
                        "application": "example"
                    }
                )

                provision(api)

                self.assertEqual(
                    len(list(
                        pointer.parent.glob("*.nord")
                    )),
                    1
                )

                pointer.unlink()

                # Respect deliberate pointer removal.
                provision(api)

                self.assertFalse(pointer.exists())

                catalog["second"] = {
                    "id": "second",
                    "name": "Second"
                }

                provision(api)

                self.assertTrue(
                    (
                        pointer.parent / "Second.nord"
                    ).is_file()
                )


if __name__ == "__main__":
    unittest.main()
