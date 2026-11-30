import os
import tempfile
import unittest

from pathlib import Path
from unittest.mock import Mock, patch

from nord_kernel_api import KernelAPI, KernelAPIError
from nord_kernel_api.adapters.linux import LinuxKernelAdapter


class ConfinementAPITest(unittest.TestCase):

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)

        self.root = Path(temporary.name)

        self.app = self.root / "application"
        self.data = self.root / "private-data"

        self.app.mkdir(mode=0o700)
        self.data.mkdir(mode=0o700)

        self.program = self.app / "launch"

        self.program.write_text("#!/bin/sh\nexit 0\n")
        self.program.chmod(0o755)

    def test_kernel_independent_confinement(self):
        adapter = Mock()
        adapter.execute_confined.return_value = 17

        api = KernelAPI(adapter)

        self.assertEqual(
            api.execute_confined(
                self.app,
                "launch",
                self.data,
                ["--example"]
            ),
            17
        )

        adapter.execute_confined.assert_called_once_with(
            self.app,
            Path("launch"),
            self.data,
            ("--example",)
        )

    def test_invalid_executable_paths(self):
        adapter = Mock()
        api = KernelAPI(adapter)

        for executable in (
            "/usr/bin/sh",
            "../launch",
            "subdirectory/../../launch",
            ".",
        ):
            with self.subTest(executable=executable):
                with self.assertRaises(KernelAPIError):
                    api.execute_confined(
                        self.app,
                        executable,
                        self.data
                    )

        adapter.execute_confined.assert_not_called()

    def test_nonprivate_data_is_rejected(self):
        self.data.chmod(0o777)

        with self.assertRaises(KernelAPIError):
            KernelAPI().execute_confined(
                self.app, "launch", self.data
            )

    @patch(
        "nord_kernel_api.adapters.linux_confinement.subprocess.run"
    )
    def test_confinement_never_falls_back(self, run):
        api = KernelAPI(LinuxKernelAdapter())

        run.return_value.returncode = 1

        self.assertEqual(
            api.execute_confined(
                self.app, "launch", self.data
            ),
            1
        )

        command = run.call_args.args[0]

        self.assertEqual(
            command[0], "/usr/bin/bwrap"
        )

        for option in (
            "--unshare-user",
            "--disable-userns",
            "--unshare-pid",
            "--unshare-net",
            "--cap-drop",
            "--clearenv",
        ):
            self.assertIn(option, command)

        self.assertNotIn(
            "NORD_USER_API_CHANNEL", command
        )

        run.assert_called_once()

        run.reset_mock()
        run.side_effect = FileNotFoundError()

        with self.assertRaises(KernelAPIError):
            api.execute_confined(
                self.app, "launch", self.data
            )

        run.assert_called_once()

    @unittest.skipUnless(
        os.environ.get("NORD_TEST_CONFINEMENT") == "1",
        "Live namespace validation not requested"
    )
    def test_live_kernel_confinement(self):
        secret = self.root / "host-secret"
        secret.write_text("host-only test content")

        self.program.write_text(
            '#!/usr/bin/python3\n'
            'import os\n'
            'import sys\n'
            'from pathlib import Path\n'
            'assert not Path(sys.argv[1]).exists()\n'
            'assert not Path("/UserSpace").exists()\n'
            'assert not Path("/ApplicationSpace").exists()\n'
            'assert not Path("/KernelSpace").exists()\n'
            'assert not Path("/dev/dri").exists()\n'
            'assert os.environ["HOME"] == "/data"\n'
            'assert os.stat("/proc/self/ns/net").st_ino != int(sys.argv[2])\n'
            'assert os.stat("/proc/self/ns/pid").st_ino != int(sys.argv[3])\n'
            'status = Path("/proc/self/status").read_text()\n'
            'assert "NoNewPrivs:\\t1" in status\n'
            'assert "CapEff:\\t0000000000000000" in status\n'
            'try:\n'
            '    Path("/app/unauthorized-write").touch()\n'
            'except OSError:\n'
            '    pass\n'
            'else:\n'
            '    raise RuntimeError("Payload was writable")\n'
            'Path("/data/probe").write_text("isolated")\n'
            'print("Live kernel confinement validated.")\n'
        )

        result = KernelAPI().execute_confined(
            self.app,
            "launch",
            self.data,
            [
                str(secret),
                str(os.stat("/proc/self/ns/net").st_ino),
                str(os.stat("/proc/self/ns/pid").st_ino),
            ]
        )

        self.assertEqual(result, 0)

        self.assertEqual(
            (self.data / "probe").read_text(),
            "isolated"
        )

        self.assertFalse(
            (self.app / "unauthorized-write").exists()
        )


if __name__ == "__main__":
    unittest.main()
