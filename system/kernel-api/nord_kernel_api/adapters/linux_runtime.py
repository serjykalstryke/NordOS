"""Independent Linux compatibility environment execution."""

import os
import stat
import subprocess
import sys

from pathlib import Path
from ..api import KernelAPIError


RUNTIMES = Path("/ApplicationSpace/Linux/System/Runtime")
SUPPORTED = ("Arch", "Debian")


def execute_linux_runtime(runtime, executable, data_root, arguments):
    if os.geteuid() == 0:
        raise KernelAPIError("Applications must not execute as root.")

    if runtime not in SUPPORTED:
        raise KernelAPIError("Unsupported Linux runtime.")

    root = RUNTIMES / runtime

    for directory in (root, *root.parents):
        info = directory.lstat()

        if (
            not stat.S_ISDIR(info.st_mode)
            or info.st_uid != 0
            or info.st_mode & 0o022
        ):
            raise KernelAPIError("Untrusted Linux runtime location.")

    data = Path(data_root).resolve(strict=True)
    info = data.stat()

    if (
        not data.is_dir()
        or info.st_uid != os.geteuid()
        or info.st_mode & 0o077
        or data.is_relative_to(root)
    ):
        raise KernelAPIError("Application data must be private.")

    command = [
        "/usr/bin/bwrap",
        "--unshare-user",
        "--disable-userns",
        "--unshare-pid",
        "--unshare-net",
        "--unshare-ipc",
        "--unshare-uts",
        "--die-with-parent",
        "--new-session",
        "--cap-drop", "ALL",

        "--clearenv",
        "--setenv", "PATH", "/usr/local/bin:/usr/bin:/bin",
        "--setenv", "HOME", "/data",
        "--setenv", "LANG", "C.UTF-8",
        "--setenv", "XDG_CONFIG_HOME", "/data/config",
        "--setenv", "XDG_DATA_HOME", "/data/share",
        "--setenv", "XDG_CACHE_HOME", "/data/cache",

        "--ro-bind", str(root), "/",
        "--proc", "/proc",
        "--remount-ro", "/proc",
        "--dev", "/dev",
        "--tmpfs", "/tmp",
        "--tmpfs", "/run",
        "--bind", str(data), "/data",

        "--chdir", "/data",
        "--",
        str(executable),
        *arguments,
    ]

    return subprocess.run(
        command,
        stdin=subprocess.DEVNULL,
        stdout=sys.stderr,
        close_fds=True,
        shell=False,
        check=False,
    ).returncode
