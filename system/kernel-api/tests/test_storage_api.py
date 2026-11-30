import json
import runpy
import sys
import types
import unittest

from pathlib import Path
from unittest.mock import Mock, patch

from nord_kernel_api import KernelAPI, KernelAPIError
from nord_kernel_api.adapters.linux import LinuxKernelAdapter


def device(identifier, **overrides):
    result = {
        "id": identifier,
        "path": "/dev/test-" + identifier,
        "kind": "disk",
        "size_bytes": 32 * 1024**3,
        "model": "Test Drive",
        "serial": "1234",
        "read_only": False,
        "mount_points": [],
        "children": [],
    }

    result.update(overrides)
    return result


class StorageAPITest(unittest.TestCase):

    def test_kernel_independent_storage_contract(self):
        adapter = Mock()

        adapter.storage_devices.return_value = [
            device("opaque-device-id")
        ]

        adapter.mounted_device_id.return_value = (
            "opaque-device-id"
        )

        api = KernelAPI(adapter)

        self.assertEqual(
            api.storage_devices()[0]["id"],
            "opaque-device-id"
        )

        self.assertEqual(
            api.mounted_device_id("/media/boot"),
            "opaque-device-id"
        )

        adapter.mounted_device_id.assert_called_once_with(
            Path("/media/boot")
        )

        with self.assertRaises(KernelAPIError):
            api.mounted_device_id("relative/path")

    @patch(
        "nord_kernel_api.adapters.linux.subprocess.check_output"
    )
    def test_linux_storage_tree_normalization(self, output):
        partition = {
            "maj:min": "8:1",
            "path": "/dev/sda1",
            "type": "part",
            "size": 1024,
            "model": None,
            "serial": None,
            "ro": False,
            "mountpoints": ["/boot"],
        }

        disk = {
            "maj:min": "8:0",
            "path": "/dev/sda",
            "type": "disk",
            "size": 32000000000,
            "model": "Test Disk",
            "serial": "1234",
            "ro": False,
            "mountpoints": [None],
            "children": [partition],
        }

        output.return_value = json.dumps({
            "blockdevices": [disk]
        })

        devices = KernelAPI(
            LinuxKernelAdapter()
        ).storage_devices()

        self.assertEqual(devices[0]["id"], "8:0")

        self.assertEqual(
            devices[0]["size_bytes"], 32000000000
        )

        self.assertEqual(
            devices[0]["children"][0]["kind"],
            "part"
        )

        self.assertEqual(
            devices[0]["children"][0]["mount_points"],
            ["/boot"]
        )

        self.assertEqual(
            output.call_args.args[0][0],
            "/usr/bin/lsblk"
        )

    @patch("pathlib.Path.exists", return_value=True)
    @patch(
        "nord_kernel_api.adapters.linux.subprocess.check_output"
    )
    def test_linux_mount_identification(
        self, output, exists
    ):
        output.return_value = "8:1\n"

        api = KernelAPI(LinuxKernelAdapter())

        self.assertEqual(
            api.mounted_device_id("/media/boot"),
            "8:1"
        )

        exists.assert_called_once()

        output.return_value = "invalid"

        with self.assertRaises(RuntimeError):
            api.mounted_device_id("/media/boot")

    @patch("pathlib.Path.exists", return_value=False)
    @patch(
        "nord_kernel_api.adapters.linux.subprocess.check_output"
    )
    def test_missing_boot_device_is_rejected(
        self, output, exists
    ):
        output.return_value = "8:1"

        with self.assertRaises(RuntimeError):
            KernelAPI(
                LinuxKernelAdapter()
            ).mounted_device_id("/media/boot")

    def test_installer_excludes_unsafe_targets(self):
        boot = types.ModuleType("platform_linux.boot")
        boot.LIVE_MEDIUM = Path("/media/boot")
        boot.LIVE_ROOT = Path("/media/root")

        with patch.dict(
            sys.modules,
            {"platform_linux.boot": boot}
        ), patch.object(sys, "path", sys.path.copy()):

            storage = runpy.run_path(
                "implementations/typewriteros/"
                "system/platform/linux/storage.py"
            )

        adapter = Mock()

        adapter.mounted_device_id.return_value = "8:1"

        safe = device("9:0")

        adapter.storage_devices.return_value = [
            device(
                "8:0",
                children=[
                    device("8:1", kind="part")
                ]
            ),
            device(
                "10:0",
                children=[
                    device(
                        "10:1",
                        kind="part",
                        mount_points=["/home"]
                    )
                ]
            ),
            device("11:0", read_only=True),
            device("12:0", size_bytes=1024),
            device("13:0", kind="loop"),
            safe,
        ]

        api = KernelAPI(adapter)

        self.assertEqual(
            list(storage["install_disks"](api)),
            [safe]
        )

        self.assertEqual(
            storage["fingerprint"](safe),
            "9:0|" + str(32 * 1024**3) + "|1234"
        )

        adapter.mounted_device_id.return_value = None

        with self.assertRaises(RuntimeError):
            list(storage["install_disks"](api))


if __name__ == "__main__":
    unittest.main()
