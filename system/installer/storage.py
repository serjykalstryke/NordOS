"""Read-only installation destination discovery."""

import hashlib
import json

from pathlib import Path
from nord_kernel_api import KernelAPI
from nord_kernel_api.adapters.physical_storage import (
    installation_mode,
    validate_mode_environment,
    authorized_nvme_disk,
)

LIVE_MEDIUM = Path("/run/live/medium")
LIVE_ROOT = Path("/run/live/rootfs/filesystem.squashfs")

MIN_DISK_BYTES = 32 * 1024**3


def descendants(device):
    yield device

    for child in device.get("children", []):
        yield from descendants(child)


def fingerprint(device):
    identity = {
        key: device.get(key)
        for key in (
            "id",
            "path",
            "size_bytes",
            "model",
            "serial",
        )
    }

    return hashlib.sha256(
        json.dumps(identity, sort_keys=True).encode()
    ).hexdigest()


def eligible_disks(devices, medium_id):
    known_ids = {
        node["id"]
        for device in devices
        for node in descendants(device)
    }

    if medium_id not in known_ids:
        raise RuntimeError(
            "Unable to identify installation media safely."
        )

    result = []

    for disk in devices:
        if disk["kind"] != "disk":
            continue

        if disk["read_only"]:
            continue

        if disk["size_bytes"] < MIN_DISK_BYTES:
            continue

        if any(
            node["id"] == medium_id
            or any(node["mount_points"])
            for node in descendants(disk)
        ):
            continue

        result.append({
            "id": disk["id"],
            "path": disk["path"],
            "model": (disk.get("model") or "Drive").strip(),
            "serial": (disk.get("serial") or "").strip(),
            "size_bytes": disk["size_bytes"],
            "fingerprint": fingerprint(disk),
        })

    return result


def installation_disks(kernel=None):
    kernel = kernel or KernelAPI()

    if not kernel.uefi_booted():
        raise RuntimeError("UEFI boot is required.")

    if kernel.boot_option("boot") != "live":
        raise RuntimeError("Boot from NordOS installation media.")

    if not kernel.is_mountpoint(LIVE_ROOT):
        raise RuntimeError("Live system image unavailable.")

    medium_id = kernel.mounted_device_id(LIVE_MEDIUM)

    return eligible_disks(
        kernel.storage_devices(),
        medium_id
    )



def authorized_installation_disks(kernel=None):
    kernel = kernel or KernelAPI()

    mode = installation_mode(kernel)

    if mode is None:
        return []

    validate_mode_environment(mode)

    candidates = installation_disks(kernel)

    if mode == "virtio-test":
        return [
            disk for disk in candidates
            if disk["serial"] == "NORDOS-INSTALL-TEST"
            and disk["path"] == "/dev/vda"
        ]

    approved = authorized_nvme_disk(kernel, mode)

    return [
        disk for disk in candidates
        if disk["fingerprint"] == fingerprint(approved)
    ]
