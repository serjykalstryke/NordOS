import sys
import tempfile
import unittest

from pathlib import Path
from unittest.mock import patch

from nord_kernel_api import KernelAPI, KernelAPIError
from nord_kernel_api.adapters.linux import LinuxKernelAdapter
from nord_user_api.backends import NordOSBackend, BackendError


class FakeKernelAdapter:

    def __init__(self):
        self.calls = []

    def architecture(self):
        return "amd64"

    def system_information(self):
        return {
            "kernel": "TestKernel",
            "architecture": "amd64",
        }

    def execute(self, executable, arguments):
        self.calls.append(
            (executable, arguments)
        )

        return 17


class KernelAPITest(unittest.TestCase):

    def test_kernel_independent_contract(self):
        adapter = FakeKernelAdapter()
        api = KernelAPI(adapter)

        self.assertEqual(
            api.architecture(), "amd64"
        )

        self.assertEqual(
            api.system_information()["kernel"],
            "TestKernel"
        )

        self.assertEqual(
            api.execute(
                "/test/application",
                ("--example",)
            ),
            17
        )

        self.assertEqual(
            adapter.calls,
            [
                (
                    Path("/test/application"),
                    ("--example",)
                )
            ]
        )

    def test_reject_relative_executable(self):
        adapter = FakeKernelAdapter()
        api = KernelAPI(adapter)

        with self.assertRaises(KernelAPIError):
            api.execute("relative/application")

        self.assertEqual(adapter.calls, [])

    def test_reject_invalid_arguments(self):
        api = KernelAPI(FakeKernelAdapter())

        with self.assertRaises(KernelAPIError):
            api.execute("/application", "--argument")

        with self.assertRaises(KernelAPIError):
            api.execute("/application", [42])

    def test_linux_architecture(self):
        with patch("os.uname") as uname:
            uname.return_value.machine = "x86_64"

            self.assertEqual(
                LinuxKernelAdapter().architecture(),
                "amd64"
            )

    def test_linux_process_execution(self):
        api = KernelAPI(LinuxKernelAdapter())

        self.assertEqual(
            api.execute(
                Path(sys.executable).resolve(),
                ["-c", "raise SystemExit(23)"]
            ),
            23
        )

    def test_linux_system_information(self):
        api = KernelAPI(LinuxKernelAdapter())

        information = api.system_information()

        self.assertEqual(
            information["kernel"], "Linux"
        )

        self.assertTrue(
            information["kernel_release"]
        )

    def test_native_runtime_uses_kernel_api(self):
        adapter = FakeKernelAdapter()

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)

            payload = (
                root / "NordOS" / "Applications"
                / "Test.app"
            )

            launcher = (
                payload / "Contents/MacOS/launch"
            )

            launcher.parent.mkdir(parents=True)
            launcher.write_text("#!/bin/sh\n")
            launcher.chmod(0o755)

            backend = NordOSBackend(
                root,
                kernel_api=KernelAPI(adapter)
            )

            app = {
                "id": "test.application",
                "environment": "nordos",
                "architecture": "amd64",
                "payload": str(payload),
            }

            result = backend.launch(
                app, appliance=True
            )

            self.assertEqual(
                result["exit_code"], 17
            )

            self.assertEqual(
                result["state"], "exited"
            )

            self.assertEqual(
                adapter.calls,
                [
                    (
                        launcher.resolve(),
                        ("--appliance",)
                    )
                ]
            )

            app["architecture"] = "unsupported"

            with self.assertRaises(BackendError):
                backend.launch(app)

            self.assertEqual(
                len(adapter.calls), 1
            )


if __name__ == "__main__":
    unittest.main()
