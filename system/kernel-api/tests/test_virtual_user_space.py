import unittest
from unittest.mock import patch

from pathlib import Path

from nord_user_api.resource_grants import (
    ExecutionIdentity,
    ResourcePermissionError,
)
from nord_user_api.virtual_user_space import VirtualUserSpace

import nord_kernel_api.adapters.linux_resources as linux_resources


class VirtualUserSpaceTest(unittest.TestCase):

    def setUp(self):
        self.identity = ExecutionIdentity.create(
            "test.application"
        )
        self.space = VirtualUserSpace(self.identity)

    def test_session_file_projection(self):
        self.assertEqual(
            self.space.session_file(
                "document-123",
                "report.txt"
            ),
            Path(
                "/run/nord/user-space/Session/"
                "document-123/report.txt"
            )
        )

    def test_connection_root(self):
        self.assertEqual(
            self.space.CONNECTIONS,
            Path("/run/nord/user-space/Connections")
        )

    def test_untrusted_identity_rejected(self):
        with self.assertRaises(ResourcePermissionError):
            VirtualUserSpace(object())

    def test_path_traversal_rejected(self):
        for value in ("..", ".", "../private", "", "/etc/passwd", "\x00"):
            with self.subTest(value=value):
                with self.assertRaises(ResourcePermissionError):
                    self.space.session_file(
                        value,
                        "document.txt"
                    )

    def test_invalid_filename_rejected(self):
        with self.assertRaises(ResourcePermissionError):
            self.space.session_file(
                "document-123",
                "../private.txt"
            )

    def test_kernel_mounts_unified_projection(self):
        with (
            patch.object(
                linux_resources,
                "validate_identities",
                return_value=("persistent-id", "session-id")
            ),
            patch.object(
                linux_resources.os,
                "getuid",
                return_value=1000
            ),
            patch.object(
                linux_resources.Path,
                "is_mount",
                return_value=True
            ),
            patch.object(
                linux_resources.Path,
                "is_dir",
                return_value=True
            ),
            patch.object(
                linux_resources.Path,
                "is_symlink",
                return_value=False
            )
        ):
            arguments = linux_resources.resource_arguments(
                ("persistent", "session")
            )

        expected = [
            "--dir", "/run/nord/user-space",
            "--dir", "/run/nord/user-space/Connections",
            "--dir", "/run/nord/user-space/Session",
            "--bind",
            "/run/user/1000/doc/by-app/persistent-id",
            "/run/nord/user-space/Connections",
            "--ro-bind",
            "/run/user/1000/doc/by-app/session-id",
            "/run/nord/user-space/Session",
        ]

        for argument in expected:
            self.assertIn(argument, arguments)

        self.assertNotIn("/run/nord/resources", arguments)


if __name__ == "__main__":
    unittest.main()
