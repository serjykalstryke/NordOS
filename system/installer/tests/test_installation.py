import unittest

from nord_kernel_api.adapters.linux_installation import (
    validate_test_disk,
    validate_account,
    TEST_SERIAL,
)


class InstallationTests(unittest.TestCase):

    def setUp(self):
        self.medium = {
            "id": "11:0",
            "path": "/dev/sr0",
            "kind": "rom",
            "children": [],
        }

        self.disk = {
            "id": "252:0",
            "path": "/dev/vda",
            "kind": "disk",
            "serial": TEST_SERIAL,
            "size_bytes": 64 * 1024**3,
            "read_only": False,
            "children": [],
            "mount_points": [],
        }

        self.expected = self.disk.copy()

    def validate(self):
        return validate_test_disk(
            [self.medium, self.disk],
            "11:0",
            self.expected
        )

    def test_fresh_virtual_disk(self):
        self.assertEqual(self.validate(), self.disk)

    def test_wrong_serial(self):
        self.disk["serial"] = "OTHER-DISK"
        self.expected["serial"] = "OTHER-DISK"

        with self.assertRaises(RuntimeError):
            self.validate()

    def test_changed_identity(self):
        self.disk["size_bytes"] *= 2

        with self.assertRaises(RuntimeError):
            self.validate()

    def test_existing_partitions(self):
        self.disk["children"] = [{"id": "252:1"}]

        with self.assertRaises(RuntimeError):
            self.validate()

    def test_mounted_disk(self):
        self.disk["mount_points"] = ["/mnt/data"]

        with self.assertRaises(RuntimeError):
            self.validate()

    def test_missing_medium(self):
        with self.assertRaises(RuntimeError):
            validate_test_disk(
                [self.disk], "11:0", self.expected
            )

    def test_valid_account(self):
        validate_account(
            "developer", "nordos", "test-password"
        )

    def test_root_rejected(self):
        with self.assertRaises(RuntimeError):
            validate_account(
                "root", "nordos", "test-password"
            )

    def test_invalid_hostname(self):
        with self.assertRaises(RuntimeError):
            validate_account(
                "developer", "bad hostname", "test-password"
            )

    def test_invalid_password(self):
        with self.assertRaises(RuntimeError):
            validate_account(
                "developer", "nordos", "invalid\npassword"
            )


if __name__ == "__main__":
    unittest.main()
