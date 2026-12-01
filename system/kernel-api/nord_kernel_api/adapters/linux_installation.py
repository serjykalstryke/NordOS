"""Experimental NordOS installation capability.

Restricted to disposable QEMU/KVM installation targets.
"""

import configparser
import os
from contextlib import contextmanager
import re
import stat
import subprocess
import sys
import tempfile
import time

from pathlib import Path

from .linux import LinuxKernelAdapter
from .physical_storage import (
    installation_mode,
    validate_mode_environment,
    authorized_nvme_disk,
    hardware_identity,
)

LIVE_ROOT = Path("/run/live/rootfs/filesystem.squashfs")
LIVE_MEDIUM = Path("/run/live/medium")

TEST_SERIAL = "NORDOS-INSTALL-TEST"


def run(*command, **kwargs):
    subprocess.run(
        command,
        check=True,
        text=True,
        stdout=sys.stderr,
        **kwargs
    )


def output(*command):
    return subprocess.check_output(
        command, text=True
    ).strip()


def descendants(device):
    yield device

    for child in device.get("children", []):
        yield from descendants(child)


def validate_test_disk(devices, medium_id, expected):
    if not any(
        node["id"] == medium_id
        for disk in devices
        for node in descendants(disk)
    ):
        raise RuntimeError(
            "Cannot identify installation media."
        )

    disk = next(
        (d for d in devices if d["id"] == expected["id"]),
        None
    )

    if disk is None:
        raise RuntimeError("Installation disk disappeared.")

    for key in ("id", "path", "serial", "size_bytes"):
        if disk.get(key) != expected.get(key):
            raise RuntimeError("Installation disk changed.")

    if (
        disk["kind"] != "disk"
        or disk["read_only"]
        or disk["serial"] != TEST_SERIAL
        or disk["path"] != "/dev/vda"
        or disk["size_bytes"] < 32 * 1024**3
    ):
        raise RuntimeError(
            "Destination is not an authorized test disk."
        )

    if disk["children"]:
        raise RuntimeError(
            "Use a fresh, unpartitioned virtual disk."
        )

    if any(
        node["id"] == medium_id
        or any(node["mount_points"])
        for node in descendants(disk)
    ):
        raise RuntimeError(
            "Destination is mounted or contains boot media."
        )

    return disk


def validate_account(username, hostname, password):
    if (
        username == "root"
        or not re.fullmatch(
            r"[a-z][a-z0-9_-]{0,30}", username
        )
    ):
        raise RuntimeError("Invalid username.")

    if not re.fullmatch(
        r"[a-zA-Z0-9]([a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?",
        hostname
    ):
        raise RuntimeError("Invalid computer name.")

    if (
        not 8 <= len(password.encode()) <= 128
        or any(c in password for c in "\r\n\0")
    ):
        raise RuntimeError("Invalid password.")


def validate_environment():
    kernel = LinuxKernelAdapter()

    if os.geteuid() != 0:
        raise RuntimeError(
            "Installation requires authorized privileges."
        )

    mode = installation_mode(kernel)
    validate_mode_environment(mode)

    if (
        not kernel.uefi_booted()
        or kernel.boot_option("boot") != "live"
        or not kernel.is_mountpoint(LIVE_ROOT)
    ):
        raise RuntimeError(
            "Boot an authorized NordOS UEFI installation image."
        )

    filesystem = output(
        "/usr/bin/findmnt",
        "-nro", "FSTYPE",
        "--mountpoint", str(LIVE_ROOT)
    )

    if filesystem != "squashfs":
        raise RuntimeError(
            "Unexpected installation source filesystem."
        )

    return kernel


def partitions(disk):
    parent = Path(
        "/sys/class/block", Path(disk).name
    ).resolve(strict=True)

    for _ in range(30):
        result = {
            (child / "partition").read_text().strip():
                Path("/dev", child.name)
            for child in parent.iterdir()
            if (child / "partition").is_file()
        }

        if (
            result.keys() == {"1", "2"}
            and all(
                path.is_block_device()
                for path in result.values()
            )
        ):
            return str(result["1"]), str(result["2"])

        time.sleep(0.5)

    raise RuntimeError("New partitions did not appear.")


def uuid(device):
    value = output(
        "/usr/sbin/blkid",
        "-s", "UUID", "-o", "value", device
    )

    if not re.fullmatch(r"[a-fA-F0-9-]+", value):
        raise RuntimeError("Invalid filesystem UUID.")

    return value


def configure_account(target, username, hostname, password):
    root = str(target)
    home = f"/UserSpace/Home/{username}"

    accounts = {
        line.split(":")[0]
        for line in
        (target / "etc/passwd").read_text().splitlines()
    }

    groups = {
        line.split(":")[0]
        for line in
        (target / "etc/group").read_text().splitlines()
    }

    if username != "developer":
        if username in accounts or username in groups:
            raise RuntimeError("Username is reserved.")

        run(
            "chroot", root, "useradd",
            "--create-home",
            "--user-group",
            "--home-dir", home,
            "--skel", "/etc/skel",
            "--shell", "/bin/bash",
            "--groups", "sudo,audio,video,render",
            username
        )

        if "developer" in accounts:
            run(
                "chroot", root,
                "userdel", "-r", "developer"
            )

    run(
        "chroot", root, "chpasswd",
        input=f"{username}:{password}\n"
    )

    run("chroot", root, "chmod", "0700", home)

    for directory in (
        "Applications", "Documents", "Downloads",
        "Pictures", "Music", "Videos", "Games"
    ):
        run(
            "chroot", root, "install", "-d",
            "-o", username, "-g", username,
            "-m", "0755", f"{home}/{directory}"
        )

    (target / "etc/hostname").write_text(
        hostname + "\n"
    )

    hosts = target / "etc/hosts"

    lines = [
        line for line in hosts.read_text().splitlines()
        if not line.startswith("127.0.1.1")
    ]

    lines.append(f"127.0.1.1\t{hostname}")

    hosts.write_text("\n".join(lines) + "\n")

    # Remove live-only automatic login configuration.
    path = target / "etc/cutefish-dm.conf"

    if path.is_file():
        config = configparser.ConfigParser(interpolation=None)
        config.optionxform = str
        config.read(path)

        config.remove_section("Autologin")

        if config.sections() or config.defaults():
            with path.open("w") as file:
                config.write(file, space_around_delimiters=False)
        else:
            path.unlink()


@contextmanager
def temporary_mount_directory():
    path = tempfile.mkdtemp(
        prefix="nord-install-", dir="/run"
    )
    try:
        yield path
    finally:
        # Do not recursively remove a directory that might
        # still contain a mounted target filesystem.
        os.rmdir(path)


def install_preview_system(
    expected,
    username,
    hostname,
    password,
    progress
):
    validate_account(username, hostname, password)
    kernel = validate_environment()

    # Detect reserved names before preparing storage.
    if username != "developer":
        for database in ("passwd", "group"):
            names = {
                line.split(":")[0]
                for line in
                (LIVE_ROOT / "etc" / database)
                .read_text().splitlines()
            }

            if username in names:
                raise RuntimeError("Username is reserved.")

    # Recheck the actual destination immediately before writing.
    mode = installation_mode(kernel)

    if mode == "virtio-test":
        disk = validate_test_disk(
            kernel.storage_devices(),
            kernel.mounted_device_id(LIVE_MEDIUM),
            expected
        )
    else:
        disk = authorized_nvme_disk(kernel, mode)

        if (
            disk["id"] != expected["id"]
            or disk["path"] != expected["path"]
            or hardware_identity(disk)
                != hardware_identity(expected)
        ):
            raise RuntimeError(
                "Authorized NVMe destination changed."
            )

    path = disk["path"]
    info = os.stat(path)

    actual_id = (
        f"{os.major(info.st_rdev)}:"
        f"{os.minor(info.st_rdev)}"
    )

    if (
        not stat.S_ISBLK(info.st_mode)
        or actual_id != disk["id"]
    ):
        raise RuntimeError("Block device identity changed.")

    for node in descendants(disk):
        holders = Path(
            "/sys/dev/block", node["id"], "holders"
        )

        if not holders.is_dir() or any(holders.iterdir()):
            raise RuntimeError(
                "Destination or partition is in use."
            )

    progress("Preparing the authorized installation disk")

    run(
        "sfdisk",
        "--lock=yes",
        "--wipe", "always",
        "--wipe-partitions", "always",
        path,
        input=(
            "label: gpt\n\n"
            "size=512MiB, type=uefi\n"
            "type=linux\n"
        )
    )

    run("udevadm", "settle")

    efi, linux = partitions(path)

    run("mkfs.vfat", "-F", "32", "-n", "NORDOS-EFI", efi)
    run("mkfs.ext4", "-q", "-L", "NordOS", linux)

    with temporary_mount_directory() as mountdir:
        target = Path(mountdir)

        run("mount", linux, mountdir)

        try:
            progress("Copying NordOS system files")

            run(
                "rsync", "-aHAX", "--numeric-ids",
                f"{LIVE_ROOT}/", f"{target}/"
            )

            (target / "etc/fstab").write_text(
                f"UUID={uuid(linux)} / ext4 "
                "defaults,errors=remount-ro 0 1\n"
                f"UUID={uuid(efi)} /boot/efi vfat "
                "umask=0077 0 2\n"
            )

            (target / "etc/machine-id").write_text("")

            (
                target / "var/lib/systemd/random-seed"
            ).unlink(missing_ok=True)

            (target / "boot/efi").mkdir(exist_ok=True)

            run("mount", efi, str(target / "boot/efi"))

            for name in ("dev", "proc", "sys"):
                destination = str(target / name)

                run("mount", "--rbind", f"/{name}", destination)
                run("mount", "--make-rslave", destination)

            progress("Creating your NordOS account")

            configure_account(
                target, username, hostname, password
            )

            # Remove live-only installation authorization.
            for relative in (
                "etc/sudoers.d/nord-installer-test",
                "etc/nordos/installer-target.json",
                "usr/local/bin/nord-installer-launch",
                "usr/local/bin/nord-installer-autostart",
                "etc/xdg/autostart/nord-installer.desktop",
                "usr/local/bin/nord-installation-request",
            ):
                (target / relative).unlink(missing_ok=True)

            progress("Installing the UEFI bootloader")

            run(
                "chroot", mountdir, "update-initramfs",
                "-u", "-k", "all"
            )

            run(
                "chroot", mountdir, "grub-install",
                "--target=x86_64-efi",
                "--efi-directory=/boot/efi",
                "--removable",
                "--no-nvram"
            )

            run("chroot", mountdir, "update-grub")

            if not (
                target / "boot/efi/EFI/BOOT/BOOTX64.EFI"
            ).is_file():
                raise RuntimeError("EFI bootloader missing.")

            if not (
                target / "boot/grub/grub.cfg"
            ).is_file():
                raise RuntimeError("GRUB configuration missing.")

            progress("Synchronizing installed system")
            os.sync()

        finally:
            run("umount", "--recursive", mountdir)

    progress("Installation complete")
    return True
