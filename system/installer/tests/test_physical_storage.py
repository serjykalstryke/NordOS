import unittest

from nord_kernel_api.adapters.physical_storage import (
    hardware_identity,
    select_physical_disk,
)


def device(identifier, path, kind="disk", **kwargs):
    return {
        "id": identifier,
        "path": path,
        "kind": kind,
        "model": "Test drive",
        "serial": identifier,
        "size_bytes": 512 * 1024**3,
        "read_only": False,
        "mount_points": [],
        "children": [],
        **kwargs,
    }


class PhysicalStorageTests(unittest.TestCase):

    def setUp(self):
        self.micron = device(
            "259:0",
            "/dev/nvme1n1",
            model="Micron 2400",
            serial="MICRON-TEST",
            children=[
                device(
                    "259:1",
                    "/dev/nvme1n1p1",
                    kind="part"
                ),
                device(
                    "259:2",
                    "/dev/nvme1n1p2",
                    kind="part"
                ),
            ],
        )

        self.adata = device(
            "259:3",
            "/dev/nvme0n1",
            model="ADATA SX8100NP",
            serial="ADATA-TEST",
            size_bytes=2 * 1024**4,
        )

        self.usb = device(
            "8:0",
            "/dev/sda",
            children=[
                device(
                    "8:1",
                    "/dev/sda1",
                    kind="part",
                    mount_points=["/run/live/medium"],
                )
            ],
        )

        self.devices = [
            self.micron,
            self.adata,
            self.usb,
        ]

        self.approved = hardware_identity(self.micron)

    def select(self):
        return select_physical_disk(
            self.devices, "8:1", self.approved
        )

    def test_authorized_disk_selected(self):
        self.assertEqual(self.select(), self.micron)

    def test_games_disk_not_selected(self):
        self.assertNotEqual(self.select(), self.adata)

    def test_device_name_change(self):
        self.micron["path"] = "/dev/nvme2n1"
        self.assertEqual(self.select(), self.micron)

    def test_mounted_system_rejected(self):
        self.micron["children"][1]["mount_points"] = ["/"]

        with self.assertRaises(RuntimeError):
            self.select()

    def test_swap_rejected(self):
        self.micron["children"][1]["mount_points"] = [
            "[SWAP]"
        ]

        with self.assertRaises(RuntimeError):
            self.select()

    def test_read_only_disk_rejected(self):
        self.micron["read_only"] = True

        with self.assertRaises(RuntimeError):
            self.select()

    def test_wrong_serial_rejected(self):
        self.micron["serial"] = "DIFFERENT"

        with self.assertRaises(RuntimeError):
            self.select()

    def test_changed_capacity_rejected(self):
        self.micron["size_bytes"] *= 2

        with self.assertRaises(RuntimeError):
            self.select()

    def test_missing_boot_media_rejected(self):
        self.devices.remove(self.usb)

        with self.assertRaises(RuntimeError):
            self.select()

    def test_boot_disk_rejected(self):
        with self.assertRaises(RuntimeError):
            select_physical_disk(
                self.devices,
                "259:1",
                self.approved
            )

    def test_missing_authorization_rejected(self):
        self.approved = None

        with self.assertRaises(RuntimeError):
            self.select()

    def test_duplicate_identity_rejected(self):
        duplicate = self.micron.copy()
        duplicate["id"] = "259:7"
        duplicate["path"] = "/dev/nvme3n1"

        self.devices.append(duplicate)

        with self.assertRaises(RuntimeError):
            self.select()

    def test_active_logical_storage_rejected(self):
        self.micron["children"].append(
            device(
                "253:0",
                "/dev/dm-0",
                kind="crypt"
            )
        )

        with self.assertRaises(RuntimeError):
            self.select()


if __name__ == "__main__":
    unittest.main()
