import subprocess
import unittest

from unittest.mock import Mock, patch

from nord_kernel_api import KernelAPI, KernelAPIError
from nord_kernel_api.adapters.linux import LinuxKernelAdapter


class AudioAPITest(unittest.TestCase):

    def test_kernel_independent_audio_contract(self):
        adapter = Mock()

        adapter.audio_output_state.return_value = {
            "volume": 0.5,
            "muted": False,
        }

        adapter.set_audio_output_volume.return_value = True
        adapter.set_audio_output_muted.return_value = True

        api = KernelAPI(adapter)

        self.assertEqual(
            api.audio_output_state(),
            {"volume": 0.5, "muted": False}
        )

        self.assertTrue(
            api.set_audio_output_volume(0.75)
        )

        self.assertTrue(
            api.set_audio_output_muted(True)
        )

        adapter.set_audio_output_volume.assert_called_once_with(
            0.75
        )

        adapter.set_audio_output_muted.assert_called_once_with(
            True
        )

    def test_invalid_volume(self):
        adapter = Mock()
        api = KernelAPI(adapter)

        for value in (
            -0.1, 1.1, True, None, "0.5",
            float("nan"), float("inf")
        ):
            with self.subTest(value=value):
                with self.assertRaises(KernelAPIError):
                    api.set_audio_output_volume(value)

        adapter.set_audio_output_volume.assert_not_called()

    def test_invalid_mute_state(self):
        adapter = Mock()
        api = KernelAPI(adapter)

        for value in (None, 1, 0, "true", "toggle"):
            with self.subTest(value=value):
                with self.assertRaises(KernelAPIError):
                    api.set_audio_output_muted(value)

        adapter.set_audio_output_muted.assert_not_called()

    @patch(
        "nord_kernel_api.adapters.linux.subprocess.run"
    )
    def test_linux_audio_state(self, run):
        api = KernelAPI(LinuxKernelAdapter())

        for response, expected in (
            (
                "Volume: 0.50",
                {"volume": 0.5, "muted": False}
            ),
            (
                "Volume: 0.75 [MUTED]",
                {"volume": 0.75, "muted": True}
            ),
            (
                "Volume: 1.25",
                {"volume": 1.25, "muted": False}
            ),
        ):
            run.return_value.stdout = response

            self.assertEqual(
                api.audio_output_state(), expected
            )

            self.assertEqual(
                run.call_args.args[0],
                [
                    "/usr/bin/wpctl",
                    "get-volume",
                    "@DEFAULT_AUDIO_SINK@",
                ]
            )

    @patch(
        "nord_kernel_api.adapters.linux.subprocess.run"
    )
    def test_linux_audio_controls(self, run):
        run.return_value.stdout = ""

        api = KernelAPI(LinuxKernelAdapter())

        self.assertTrue(
            api.set_audio_output_volume(0.8)
        )

        self.assertEqual(
            run.call_args.args[0],
            [
                "/usr/bin/wpctl",
                "set-volume",
                "@DEFAULT_AUDIO_SINK@",
                "0.8",
            ]
        )

        for muted, value in (
            (True, "1"), (False, "0")
        ):
            self.assertTrue(
                api.set_audio_output_muted(muted)
            )

            self.assertEqual(
                run.call_args.args[0],
                [
                    "/usr/bin/wpctl",
                    "set-mute",
                    "@DEFAULT_AUDIO_SINK@",
                    value,
                ]
            )

    @patch(
        "nord_kernel_api.adapters.linux.subprocess.run"
    )
    def test_audio_service_failure(self, run):
        api = KernelAPI(LinuxKernelAdapter())

        for error in (
            FileNotFoundError(),
            subprocess.CalledProcessError(1, "wpctl"),
            subprocess.TimeoutExpired("wpctl", 5),
        ):
            run.side_effect = error

            with self.assertRaises(KernelAPIError):
                api.audio_output_state()

    @patch(
        "nord_kernel_api.adapters.linux.subprocess.run"
    )
    def test_invalid_audio_response(self, run):
        run.return_value.stdout = "Invalid response"

        with self.assertRaises(KernelAPIError):
            KernelAPI(
                LinuxKernelAdapter()
            ).audio_output_state()


if __name__ == "__main__":
    unittest.main()
