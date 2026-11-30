"""User-facing installation request interface."""

import os
import re
import sys

SERVICE = (
    "/ApplicationSpace/NordOS/System/Services/"
    "nord-installer/authorized-install"
)


def main():
    if os.geteuid() == 0:
        raise RuntimeError(
            "Installation requests must originate from User Space."
        )

    if len(sys.argv) != 6:
        raise RuntimeError("Invalid installation request.")

    disk, fingerprint, username, hostname, confirmation = sys.argv[1:]

    if not re.fullmatch(r"[0-9]+:[0-9]+", disk):
        raise RuntimeError("Invalid destination identifier.")

    if not re.fullmatch(r"[a-f0-9]{64}", fingerprint):
        raise RuntimeError("Invalid destination fingerprint.")

    if confirmation != "ERASE":
        raise RuntimeError("Installation was not confirmed.")

    # The password remains on standard input.
    # Never include it in arguments or environment variables.
    os.execv(
        "/usr/bin/sudo",
        [
            "sudo", "-n", "--", SERVICE,
            disk, fingerprint,
            username, hostname, confirmation
        ]
    )


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        sys.exit(str(error))
