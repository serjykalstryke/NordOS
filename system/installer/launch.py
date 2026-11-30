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

from storage import installation_disks
from nord_kernel_api import KernelAPI


def main():
    executable = "/usr/bin/nord-installer"
    args = [executable]

    kernel = KernelAPI()

    # During this milestone, only advertise VM test destinations.
    if kernel.boot_option("nord.install-test") == "1":
        devices = installation_disks(kernel)

        for disk in devices:
            if (
                disk["serial"] != "NORDOS-INSTALL-TEST"
                or disk["path"] != "/dev/vda"
            ):
                continue

            size = disk["size_bytes"] / 1024**3

            args.extend([
                "--disk",
                disk["id"],
                disk["path"],
                f'{disk["model"]} - {size:.1f} GiB',
                disk["fingerprint"],
            ])

    os.execv(executable, args)


if __name__ == "__main__":
    main()
