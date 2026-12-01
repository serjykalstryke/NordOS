#!/usr/bin/python3

import fcntl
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

from nord_kernel_api import KernelAPI
from storage import authorized_installation_disks


def progress(message):
    print(f"Progress: {message}", flush=True)


def main():
    if os.geteuid() != 0:
        raise RuntimeError(
            "Installation service requires authorization."
        )

    if len(sys.argv) != 6 or sys.argv[5] != "ERASE":
        raise RuntimeError("Explicit confirmation required.")

    disk_id, fingerprint, username, hostname = sys.argv[1:5]

    password = sys.stdin.readline(130).removesuffix("\n")

    with open("/run/nord-installer.lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)

        kernel = KernelAPI()

        disk = next(
            (
                d for d in authorized_installation_disks(kernel)
                if d["id"] == disk_id
                and d["fingerprint"] == fingerprint
            ),
            None
        )

        if disk is None:
            raise RuntimeError(
                "Installation destination changed."
            )

        kernel.install_preview_system(
            disk,
            username,
            hostname,
            password,
            progress
        )


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print(f"Installation failed: {error}", file=sys.stderr)
        sys.exit(1)
