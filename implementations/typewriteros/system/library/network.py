"""NordOS network capability client."""

import sys

sys.path.insert(
    0,
    "/ApplicationSpace/NordOS/System/Libraries/kernel-api"
)

from nord_kernel_api import KernelAPI


def NetworkService():
    return KernelAPI().network_service()
