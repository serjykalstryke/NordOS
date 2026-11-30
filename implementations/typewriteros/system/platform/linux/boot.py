"""TypewriterOS boot and installation policy."""

import sys
from pathlib import Path

sys.path.insert(
    0,
    "/ApplicationSpace/NordOS/System/Libraries/kernel-api"
)

from nord_kernel_api import KernelAPI


LIVE_MEDIUM = Path("/run/live/medium")
LIVE_ROOT = Path("/run/live/rootfs/filesystem.squashfs")


def boot_option(name, kernel_api=None):
    api = (
        kernel_api
        if kernel_api is not None
        else KernelAPI()
    )

    return api.boot_option(name)


def installer_boot(kernel_api=None):
    api = (
        kernel_api
        if kernel_api is not None
        else KernelAPI()
    )

    return (
        api.boot_option("typewriter.install") == "1"
        and api.uefi_booted()
        and api.is_mountpoint(LIVE_ROOT)
    )


def preview_app(kernel_api=None):
    api = (
        kernel_api
        if kernel_api is not None
        else KernelAPI()
    )

    if api.is_mountpoint(LIVE_ROOT):
        return api.boot_option("typewriter.app")

    return None
