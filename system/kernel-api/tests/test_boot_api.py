import runpy
import sys
import unittest

from pathlib import Path
from unittest.mock import Mock, patch

from nord_kernel_api import KernelAPI, KernelAPIError
from nord_kernel_api.adapters.linux import LinuxKernelAdapter


class BootAPITest(unittest.TestCase):

    def test_kernel_independent_boot_contract(self):
        adapter = Mock()

        adapter.uefi_booted.return_value = True
        adapter.boot_option.return_value = "1"
        adapter.is_mountpoint.return_value = True

        api = KernelAPI(adapter)

        self.assertTrue(api.uefi_booted())

        self.assertEqual(
            api.boot_option("example.install"), "1"
        )

        self.assertTrue(
            api.is_mountpoint("/example/medium")
        )

        adapter.boot_option.assert_called_once_with(
            "example.install"
        )

        adapter.is_mountpoint.assert_called_once_with(
            Path("/example/medium")
        )

    def test_invalid_boot_requests(self):
        adapter = Mock()
        api = KernelAPI(adapter)

        for name in (
            "", None, "two words", "name=value"
        ):
            with self.subTest(name=name):
                with self.assertRaises(KernelAPIError):
                    api.boot_option(name)

        with self.assertRaises(KernelAPIError):
            api.is_mountpoint("relative/path")

        adapter.boot_option.assert_not_called()
        adapter.is_mountpoint.assert_not_called()

    def test_linux_boot_environment(self):
        api = KernelAPI(LinuxKernelAdapter())

        with patch.object(
            Path, "is_dir", return_value=True
        ):
            self.assertTrue(api.uefi_booted())

        with patch.object(
            Path, "is_dir", return_value=False
        ):
            self.assertFalse(api.uefi_booted())

        with patch.object(
            Path,
            "read_text",
            return_value=(
                "quiet typewriter.install=1 "
                "typewriter.app=nord-write"
            )
        ):
            self.assertEqual(
                api.boot_option("typewriter.install"),
                "1"
            )

            self.assertEqual(
                api.boot_option("typewriter.app"),
                "nord-write"
            )

            self.assertIsNone(
                api.boot_option("missing")
            )

        with patch.object(
            Path, "is_mount", return_value=True
        ):
            self.assertTrue(
                api.is_mountpoint("/media")
            )

    def load_boot_policy(self):
        with patch.object(
            sys, "path", sys.path.copy()
        ):
            return runpy.run_path(
                "implementations/typewriteros/"
                "system/platform/linux/boot.py"
            )

    def test_typewriter_installer_boot_policy(self):
        boot = self.load_boot_policy()

        adapter = Mock()
        api = KernelAPI(adapter)

        for option, uefi, mounted, expected in (
            ("1", True, True, True),
            ("1", False, True, False),
            ("1", True, False, False),
            ("0", True, True, False),
            (None, True, True, False),
        ):
            with self.subTest(
                option=option,
                uefi=uefi,
                mounted=mounted
            ):
                adapter.boot_option.return_value = option
                adapter.uefi_booted.return_value = uefi
                adapter.is_mountpoint.return_value = mounted

                self.assertEqual(
                    boot["installer_boot"](api),
                    expected
                )

    def test_typewriter_preview_boot_policy(self):
        boot = self.load_boot_policy()

        adapter = Mock()
        api = KernelAPI(adapter)

        adapter.is_mountpoint.return_value = True
        adapter.boot_option.return_value = "nord-write"

        self.assertEqual(
            boot["preview_app"](api),
            "nord-write"
        )

        adapter.boot_option.assert_called_once_with(
            "typewriter.app"
        )

        adapter.boot_option.reset_mock()
        adapter.is_mountpoint.return_value = False

        self.assertIsNone(
            boot["preview_app"](api)
        )

        adapter.boot_option.assert_not_called()


if __name__ == "__main__":
    unittest.main()
