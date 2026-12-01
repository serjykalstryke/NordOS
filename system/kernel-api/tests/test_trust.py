import stat
import unittest

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from nord_user_api.trust import (
    TrustError,
    assert_application_caller,
    payload_file_allowed,
)


class ApplicationTrustTest(unittest.TestCase):

    def setUp(self):
        self.owner = 987
        self.runtime = Path(
            "NordOS/Applications/Editor.app/"
            "Contents/Runtime/editor"
        )

    def file(self, mode=0o555, links=1, owner=None):
        return SimpleNamespace(
            st_uid=self.owner if owner is None else owner,
            st_mode=stat.S_IFREG | mode,
            st_nlink=links
        )

    def test_protected_nonroot_content(self):
        self.assertTrue(payload_file_allowed(
            self.runtime, self.file(), self.owner
        ))

    def test_writable_payload_rejected(self):
        for mode in (0o755, 0o575, 0o557):
            self.assertFalse(payload_file_allowed(
                self.runtime,
                self.file(mode),
                self.owner
            ))

    def test_privileged_payload_rejected(self):
        for mode in (0o4555, 0o2555):
            self.assertFalse(payload_file_allowed(
                self.runtime,
                self.file(mode),
                self.owner
            ))

    def test_hardlinked_payload_rejected(self):
        self.assertFalse(payload_file_allowed(
            self.runtime,
            self.file(links=2),
            self.owner
        ))

    def test_unrecognized_owner_rejected(self):
        self.assertFalse(payload_file_allowed(
            self.runtime,
            self.file(owner=1234),
            self.owner
        ))

    def test_registration_metadata_protected(self):
        manifest = Path(
            "NordOS/Applications/Editor.app/"
            "Contents/Info.plist"
        )

        self.assertFalse(payload_file_allowed(
            manifest, self.file(), self.owner
        ))

    def test_launcher_metadata_protected(self):
        launcher = Path(
            "NordOS/Applications/Editor.app/"
            "Contents/MacOS/launch"
        )

        self.assertFalse(payload_file_allowed(
            launcher, self.file(), self.owner
        ))

    def test_linux_runtime_not_implicitly_trusted(self):
        executable = Path(
            "Linux/System/Runtime/Debian/usr/bin/editor"
        )

        self.assertFalse(payload_file_allowed(
            executable, self.file(), self.owner
        ))

    @patch("nord_user_api.trust.account_uid", return_value=None)
    @patch("nord_user_api.trust.os.geteuid", return_value=0)
    def test_root_cannot_launch(self, uid, account):
        with self.assertRaises(TrustError):
            assert_application_caller()

    @patch("nord_user_api.trust.account_uid", return_value=987)
    @patch("nord_user_api.trust.os.geteuid", return_value=987)
    def test_installation_identity_cannot_launch(
        self, uid, account
    ):
        with self.assertRaises(TrustError):
            assert_application_caller()

    @patch("nord_user_api.trust.account_uid", return_value=987)
    @patch("nord_user_api.trust.os.geteuid", return_value=1000)
    def test_normal_user_can_launch(self, uid, account):
        assert_application_caller()


if __name__ == "__main__":
    unittest.main()
