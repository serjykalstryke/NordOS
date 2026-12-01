#!/usr/bin/python3

import os
import sys

sys.path.insert(
    0,
    "/ApplicationSpace/NordOS/System/Libraries/kernel-api"
)

sys.path.insert(
    0,
    "/ApplicationSpace/NordOS/System/Services/nord-installer"
)

from storage import authorized_installation_disks
from nord_kernel_api import KernelAPI


def main():
    executable = "/usr/bin/nord-installer"
    args = [executable]

    kernel = KernelAPI()

    try:
        devices = authorized_installation_disks(kernel)
    except (RuntimeError, OSError, ValueError) as error:
        print(
            f"Installation destination unavailable: {error}",
            file=sys.stderr
        )
        devices = []

    for disk in devices:
        size = disk["size_bytes"] / 1024**3

        args.extend([
            "--disk",
            disk["id"],
            disk["path"],
            f'{disk["model"]} - {size:.1f} GiB'
            f' - Serial: {disk["serial"]}',
            disk["fingerprint"],
        ])

    os.execv(executable, args)


if __name__ == "__main__":
    main()
