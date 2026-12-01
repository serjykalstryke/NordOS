"""Physical storage policy for the NordOS Developer Preview."""

import re
import json
import stat
import subprocess

from pathlib import Path


MIN_DISK_BYTES = 32 * 1024**3


def descendants(device):
    yield device

    for child in device.get("children", []):
        yield from descendants(child)


def hardware_identity(device):
    return {
        "model": (device.get("model") or "").strip(),
        "serial": (device.get("serial") or "").strip(),
        "size_bytes": device.get("size_bytes"),
    }


def select_physical_disk(devices, medium_id, approved):
    """Select only the explicitly approved physical destination."""

    if not isinstance(approved, dict):
        raise RuntimeError(
            "No physical installation destination authorized."
        )

    if (
        not approved.get("serial")
        or not approved.get("model")
        or not isinstance(approved.get("size_bytes"), int)
    ):
        raise RuntimeError(
            "Incomplete authorized hardware identity."
        )

    known_ids = {
        node["id"]
        for disk in devices
        for node in descendants(disk)
    }

    if medium_id not in known_ids:
        raise RuntimeError(
            "Cannot identify installation media."
        )

    matching = [
        disk for disk in devices
        if hardware_identity(disk) == approved
    ]

    if len(matching) != 1:
        raise RuntimeError(
            "Authorized destination missing or ambiguous."
        )

    disk = matching[0]

    if (
        disk.get("kind") != "disk"
        or disk.get("read_only")
        or disk["size_bytes"] < MIN_DISK_BYTES
        or not re.fullmatch(
            r"/dev/nvme[0-9]+n[0-9]+",
            disk.get("path", "")
        )
    ):
        raise RuntimeError(
            "Unsupported physical installation destination."
        )

    for node in descendants(disk):
        if node["id"] == medium_id:
            raise RuntimeError(
                "Destination contains installation media."
            )

        if any(node.get("mount_points") or []):
            raise RuntimeError(
                "Destination contains a mounted filesystem."
            )

        if node.get("read_only"):
            raise RuntimeError(
                "Destination contains read-only storage."
            )

        if node is not disk and node.get("kind") != "part":
            raise RuntimeError(
                "Destination contains active logical storage."
            )

    return disk


TARGET_CONFIG = Path("/etc/nordos/installer-target.json")

INSTALLATION_MODES = {
    "nord.install-test": "virtio-test",
    "nord.install-nvme-test": "nvme-rehearsal",
    "nord.install-physical": "physical",
}


def installation_mode(kernel):
    modes = [
        mode
        for option, mode in INSTALLATION_MODES.items()
        if kernel.boot_option(option) == "1"
    ]

    if len(modes) > 1:
        raise RuntimeError(
            "Conflicting installation modes."
        )

    return modes[0] if modes else None


def virtualization_kind():
    result = subprocess.run(
        ["/usr/bin/systemd-detect-virt", "--vm"],
        capture_output=True,
        text=True
    )

    kind = result.stdout.strip()

    if result.returncode == 0 and kind:
        return kind

    if result.returncode == 1 and kind == "none":
        return "none"

    raise RuntimeError(
        "Cannot determine installation environment."
    )


def validate_mode_environment(mode):
    kind = virtualization_kind()

    if mode in ("virtio-test", "nvme-rehearsal"):
        if kind not in ("qemu", "kvm"):
            raise RuntimeError(
                "Installation rehearsal requires QEMU/KVM."
            )

    elif mode == "physical":
        if kind != "none":
            raise RuntimeError(
                "Physical installation requires bare metal."
            )

    else:
        raise RuntimeError(
            "No installation mode authorized."
        )


def approved_identity(mode):
    if mode not in ("nvme-rehearsal", "physical"):
        raise RuntimeError("Invalid NVMe installation mode.")

    info = TARGET_CONFIG.lstat()

    if (
        not stat.S_ISREG(info.st_mode)
        or info.st_uid != 0
        or info.st_mode & 0o022
    ):
        raise RuntimeError(
            "Unsafe installation authorization file."
        )

    config = json.loads(TARGET_CONFIG.read_text())

    if config.get("mode") != mode:
        raise RuntimeError(
            "Installation authorization mode mismatch."
        )

    identity = config.get("identity")

    if not isinstance(identity, dict):
        raise RuntimeError("Missing hardware authorization.")

    if set(identity) != {"model", "serial", "size_bytes"}:
        raise RuntimeError("Invalid hardware authorization.")

    return identity


def authorized_nvme_disk(kernel, mode):
    validate_mode_environment(mode)

    return select_physical_disk(
        kernel.storage_devices(),
        kernel.mounted_device_id(
            Path("/run/live/medium")
        ),
        approved_identity(mode)
    )
