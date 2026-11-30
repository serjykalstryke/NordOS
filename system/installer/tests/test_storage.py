import unittest

from storage import eligible_disks


def device(identifier, path, kind="disk", **options):
    return {
        "id": identifier,
        "path": path,
        "kind": kind,
        "size_bytes": 64 * 1024**3,
        "model": "Virtual disk",
        "serial": identifier,
        "read_only": False,
        "mount_points": [],
        "children": [],
        **options,
    }


class StorageTests(unittest.TestCase):

    def setUp(self):
        self.medium = device(
            "11:0",
            "/dev/sr0",
            kind="rom",
            read_only=True,
            mount_points=["/run/live/medium"],
        )

        self.target = device("252:0", "/dev/vda")

    def test_available_virtual_disk(self):
        disks = eligible_disks(
            [self.medium, self.target], "11:0"
        )

        self.assertEqual(len(disks), 1)
        self.assertEqual(disks[0]["path"], "/dev/vda")

    def test_mounted_partition_rejected(self):
        self.target["children"] = [
            device(
                "252:1",
                "/dev/vda1",
                kind="part",
                mount_points=["/mnt/data"],
            )
        ]

        self.assertEqual(
            eligible_disks(
                [self.medium, self.target], "11:0"
            ),
            []
        )

    def test_live_usb_rejected(self):
        self.target["children"] = [
            device("252:1", "/dev/vda1", kind="part")
        ]

        self.assertEqual(
            eligible_disks([self.target], "252:1"),
            []
        )

    def test_read_only_disk_rejected(self):
        self.target["read_only"] = True

        self.assertEqual(
            eligible_disks(
                [self.medium, self.target], "11:0"
            ),
            []
        )

    def test_small_disk_rejected(self):
        self.target["size_bytes"] = 8 * 1024**3

        self.assertEqual(
            eligible_disks(
                [self.medium, self.target], "11:0"
            ),
            []
        )

    def test_unknown_boot_medium_rejected(self):
        with self.assertRaises(RuntimeError):
            eligible_disks([self.target], "99:99")


if __name__ == "__main__":
    unittest.main()
