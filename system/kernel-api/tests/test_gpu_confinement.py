import os
import stat
import tempfile
import unittest

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from nord_kernel_api import (
    KernelAPI, KernelAPIError
)

from nord_kernel_api.adapters.linux_graphics import (
    gpu_arguments,
    select_render_node,
    validate_render_node,
)


class GPUConfinementTest(unittest.TestCase):

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)

        self.root = Path(temporary.name)

        self.application = (
            self.root / "application"
        )

        self.data = self.root / "data"

        self.application.mkdir(mode=0o700)
        self.data.mkdir(mode=0o700)

        self.program = (
            self.application / "launch"
        )

        self.program.write_text(
            "#!/bin/sh\nexit 0\n"
        )

        self.program.chmod(0o755)

    def test_gpu_capability_contract(self):
        adapter = Mock()

        adapter.execute_confined.return_value = 0

        KernelAPI(adapter).execute_confined(
            self.application,
            "launch",
            self.data,
            gpu=True
        )

        adapter.execute_confined.assert_called_once_with(
            self.application,
            Path("launch"),
            self.data,
            (),
            gpu=True
        )

    def test_invalid_gpu_capability(self):
        adapter = Mock()

        with self.assertRaises(KernelAPIError):
            KernelAPI(adapter).execute_confined(
                self.application,
                "launch",
                self.data,
                gpu="true"
            )

        adapter.execute_confined.assert_not_called()

    def test_display_control_devices_rejected(self):
        for path in (
            "/dev/dri/card0",
            "/dev/dri/controlD64",
            "/dev/input/event0",
            "/dev/mem",
            "/dev/dri/../mem",
            "/tmp/renderD128",
        ):
            with self.subTest(path=path):
                with self.assertRaises(KernelAPIError):
                    validate_render_node(path)

    def test_regular_file_and_symlink_rejected(self):
        for mode in (
            stat.S_IFREG,
            stat.S_IFLNK,
            stat.S_IFDIR,
        ):
            with patch.object(
                Path,
                "lstat",
                return_value=SimpleNamespace(
                    st_mode=mode | 0o600
                )
            ):
                with self.assertRaises(KernelAPIError):
                    validate_render_node(
                        "/dev/dri/renderD128"
                    )

    def test_incorrect_device_number_rejected(self):
        for major, minor in (
            (1, 3),
            (226, 0),
            (226, 129),
        ):
            with patch.object(
                Path,
                "lstat",
                return_value=SimpleNamespace(
                    st_mode=stat.S_IFCHR | 0o660,
                    st_rdev=os.makedev(major, minor)
                )
            ):
                with self.assertRaises(KernelAPIError):
                    validate_render_node(
                        "/dev/dri/renderD128"
                    )

    def test_render_device_permissions(self):
        information = SimpleNamespace(
            st_mode=stat.S_IFCHR | 0o660,
            st_rdev=os.makedev(226, 128)
        )

        with patch.object(
            Path, "lstat",
            return_value=information
        ):
            with patch(
                "os.access",
                return_value=False
            ):
                with self.assertRaises(KernelAPIError):
                    validate_render_node(
                        "/dev/dri/renderD128"
                    )

            with patch(
                "os.access",
                return_value=True
            ):
                self.assertEqual(
                    validate_render_node(
                        "/dev/dri/renderD128"
                    ),
                    Path("/dev/dri/renderD128")
                )

    def test_selected_device_only(self):
        device = Path("/dev/dri/renderD128")

        with patch(
            "nord_kernel_api.adapters.linux_graphics."
            "select_render_node",
            return_value=device
        ):
            self.assertEqual(
                gpu_arguments(),
                [
                    "--dir", "/dev/dri",
                    "--dev-bind",
                    str(device),
                    str(device),
                    "--setenv",
                    "NORD_GPU_RENDER_NODE",
                    str(device),
                ]
            )

    def test_invalid_explicit_selection_fails_closed(self):
        with patch.dict(
            os.environ,
            {"NORD_RENDER_NODE": "/dev/dri/card0"}
        ):
            with self.assertRaises(KernelAPIError):
                select_render_node()

    @unittest.skipUnless(
        os.environ.get("NORD_TEST_GPU") == "1",
        "Live GPU validation not requested"
    )
    def test_live_render_device_access(self):
        selected = select_render_node()

        print(f"Selected GPU: {selected}")

        self.program.write_text(
            '#!/usr/bin/python3\n'
            'import ctypes\n'
            'import os\n'
            'import stat\n'
            'from pathlib import Path\n'
            'device = Path(os.environ["NORD_GPU_RENDER_NODE"])\n'
            'assert sorted(p.name for p in device.parent.iterdir()) == [device.name]\n'
            'assert not Path("/dev/input").exists()\n'
            'assert not Path("/dev/mem").exists()\n'
            'assert not Path("/KernelSpace").exists()\n'
            'assert not Path("/UserSpace").exists()\n'
            'assert not Path("/ApplicationSpace").exists()\n'
            'assert stat.S_ISCHR(device.stat().st_mode)\n'
            'fd = os.open(device, os.O_RDWR | os.O_CLOEXEC)\n'
            'try:\n'
            '    drm = ctypes.CDLL("libdrm.so.2")\n'
            '    drm.drmGetVersion.argtypes = [ctypes.c_int]\n'
            '    drm.drmGetVersion.restype = ctypes.c_void_p\n'
            '    drm.drmFreeVersion.argtypes = [ctypes.c_void_p]\n'
            '    drm.drmFreeVersion.restype = None\n'
            '    version = drm.drmGetVersion(fd)\n'
            '    assert version, "GPU kernel driver query failed"\n'
            '    drm.drmFreeVersion(version)\n'
            'finally:\n'
            '    os.close(fd)\n'
            'print("Restricted GPU driver access validated.")\n'
        )

        result = KernelAPI().execute_confined(
            self.application,
            "launch",
            self.data,
            gpu=True
        )

        self.assertEqual(result, 0)


    @unittest.skipUnless(
        os.environ.get("NORD_TEST_GPU") == "1"
        and os.environ.get("NORD_TEST_WAYLAND") == "1"
        and os.environ.get("NORD_NATIVE_GRAPHICS_PAYLOAD"),
        "Native graphics integration probe not supplied"
    )
    def test_live_native_accelerated_rendering(self):
        import shutil

        payload = Path(
            os.environ["NORD_NATIVE_GRAPHICS_PAYLOAD"]
        )

        for filename in (
            "launch",
            "libnord-toolkit.so.1",
            "libnord-toolkit-base.so.1",
        ):
            shutil.copy2(
                payload / filename,
                self.application / filename
            )

        self.program.rename(
            self.application / "graphics"
        )

        self.program.write_text("""#!/usr/bin/python3
import errno
import os
import stat

from pathlib import Path

render = Path(os.environ["NORD_GPU_RENDER_NODE"])

devices = list(render.parent.iterdir())

primary_nodes = [
    path for path in devices
    if path.name.startswith("card")
]

assert len(primary_nodes) == 1
assert len(devices) == 2

primary = primary_nodes[0]

assert stat.S_ISCHR(primary.stat().st_mode)

flags = os.statvfs(primary).f_flag

assert flags & os.ST_NODEV
assert flags & os.ST_RDONLY

for mode in (os.O_RDONLY, os.O_RDWR):
    try:
        fd = os.open(primary, mode | os.O_CLOEXEC)
    except OSError as error:
        assert error.errno in (
            errno.EACCES, errno.EPERM
        )
    else:
        os.close(fd)
        raise RuntimeError("Primary DRM access granted")

assert not Path("/sys/firmware").exists()
assert not Path("/sys/kernel").exists()
assert not Path("/sys/class/net").exists()
assert not Path("/sys/block").exists()

assert sorted(
    p.name for p in Path("/sys/class/drm").iterdir()
) == sorted([primary.name, render.name])

print("Restricted GPU identity validated.", flush=True)

os.execv("/app/graphics", ["/app/graphics"])
""")

        self.program.chmod(0o755)

        result = KernelAPI().execute_confined(
            self.application,
            "launch",
            self.data,
            graphical=True,
            gpu=True
        )

        self.assertEqual(result, 0)


if __name__ == "__main__":
    unittest.main()
