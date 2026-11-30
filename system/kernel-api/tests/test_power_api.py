import runpy
import sys
import unittest

from unittest.mock import Mock, patch

from nord_kernel_api import KernelAPI, KernelAPIError
from nord_kernel_api.adapters.linux import LinuxKernelAdapter


class PowerAPITest(unittest.TestCase):

    def test_kernel_independent_power_operations(self):
        adapter = Mock()
        adapter.request_power.return_value = True

        api = KernelAPI(adapter)

        for action in (
            "poweroff", "reboot", "suspend"
        ):
            with self.subTest(action=action):
                self.assertTrue(
                    api.request_power(action)
                )

                adapter.request_power.assert_called_with(
                    action
                )

    def test_reject_unsupported_power_operations(self):
        adapter = Mock()
        api = KernelAPI(adapter)

        for action in (
            "hibernate",
            "PowerOff",
            "arbitrary-command",
            None,
            [],
        ):
            with self.subTest(action=action):
                with self.assertRaises(KernelAPIError):
                    api.request_power(action)

        adapter.request_power.assert_not_called()

    @patch(
        "nord_kernel_api.adapters.linux.subprocess.run"
    )
    def test_linux_power_operations(self, run):
        run.return_value.returncode = 0

        api = KernelAPI(LinuxKernelAdapter())

        for action, method in (
            ("poweroff", "PowerOff"),
            ("reboot", "Reboot"),
            ("suspend", "Suspend"),
        ):
            with self.subTest(action=action):
                self.assertTrue(
                    api.request_power(action)
                )

                run.assert_called_with(
                    [
                        "/usr/bin/busctl",
                        "--system",
                        "call",
                        "org.freedesktop.login1",
                        "/org/freedesktop/login1",
                        "org.freedesktop.login1.Manager",
                        method,
                        "b",
                        "true",
                    ],
                    shell=False,
                    check=False,
                )

    @patch(
        "nord_kernel_api.adapters.linux.subprocess.run"
    )
    def test_platform_rejection_is_preserved(self, run):
        run.return_value.returncode = 1

        api = KernelAPI(LinuxKernelAdapter())

        self.assertFalse(
            api.request_power("poweroff")
        )

    def test_typewriter_service_uses_kernel_api(self):
        service = (
            "implementations/typewriteros/"
            "system/services/power"
        )

        with patch.object(
            KernelAPI, "request_power"
        ) as request:

            for arguments, accepted, expected in (
                (["poweroff"], True, 0),
                (["poweroff"], False, 1),
                (["invalid"], True, 2),
            ):
                with self.subTest(
                    arguments=arguments,
                    accepted=accepted
                ):
                    request.reset_mock()
                    request.return_value = accepted

                    with patch.object(
                        sys, "argv",
                        [service, *arguments]
                    ), patch.object(
                        sys, "path",
                        sys.path.copy()
                    ):
                        with self.assertRaises(
                            SystemExit
                        ) as result:
                            runpy.run_path(
                                service,
                                run_name="__main__"
                            )

                    self.assertEqual(
                        result.exception.code,
                        expected
                    )

                    if arguments == ["poweroff"]:
                        request.assert_called_once_with(
                            "poweroff"
                        )
                    else:
                        request.assert_not_called()


if __name__ == "__main__":
    unittest.main()
