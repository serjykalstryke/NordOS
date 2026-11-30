"""Linux implementation of NordOS kernel capabilities."""

import json
import os
import re
from pathlib import Path
import subprocess
import sys


class LinuxKernelAdapter:

    def architecture(self):
        machine = os.uname().machine.lower()

        return {
            "x86_64": "amd64",
            "aarch64": "arm64",
            "i686": "i386",
        }.get(machine, machine)

    def system_information(self):
        information = os.uname()

        return {
            "kernel": information.sysname,
            "kernel_release": information.release,
            "architecture": self.architecture(),
        }

    def execute(self, executable, arguments):
        result = subprocess.run(
            [str(executable), *arguments],
            stdout=sys.stderr,
            shell=False,
            check=False,
        )

        return result.returncode

    def request_power(self, action):
        methods = {
            "poweroff": "PowerOff",
            "reboot": "Reboot",
            "suspend": "Suspend",
        }

        method = methods[action]

        result = subprocess.run(
            [
                "/usr/bin/busctl",
                "--system",
                "call",
                "org.freedesktop.login1",
                "/org/freedesktop/login1",
                "org.freedesktop.login1.Manager",
                method,
                "b",
                "true",
            ],
            shell=False,
            check=False,
        )

        return result.returncode == 0

    @staticmethod
    def _storage_device(node):
        mountpoints = node["mountpoints"]

        if mountpoints is None:
            mountpoints = []

        if not isinstance(mountpoints, list):
            raise RuntimeError(
                "Invalid storage mountpoint information."
            )

        return {
            "id": node["maj:min"],
            "path": node["path"],
            "kind": node["type"],
            "size_bytes": node["size"],
            "model": node["model"],
            "serial": node["serial"],
            "read_only": bool(node["ro"]),
            "mount_points": mountpoints,
            "children": [
                LinuxKernelAdapter._storage_device(child)
                for child in node.get("children", [])
            ],
        }

    def storage_devices(self):
        result = subprocess.check_output(
            [
                "/usr/bin/lsblk",
                "--json",
                "--bytes",
                "--output",
                "NAME,PATH,TYPE,SIZE,MODEL,SERIAL,RO,MAJ:MIN,MOUNTPOINTS",
            ],
            text=True,
        )

        return [
            self._storage_device(device)
            for device in json.loads(result)["blockdevices"]
        ]

    def mounted_device_id(self, mountpoint):
        identifier = subprocess.check_output(
            [
                "/usr/bin/findmnt",
                "-nro",
                "MAJ:MIN",
                "--mountpoint",
                str(mountpoint),
            ],
            text=True,
        ).strip()

        if (
            not re.fullmatch(r"[0-9]+:[0-9]+", identifier)
            or not Path(
                "/sys/dev/block", identifier
            ).exists()
        ):
            raise RuntimeError(
                "Could not identify the mounted storage device."
            )

        return identifier

    def network_service(self):
        from .linux_network import NetworkService

        return NetworkService()

    def uefi_booted(self):
        return Path("/sys/firmware/efi").is_dir()

    def boot_option(self, name):
        for option in Path(
            "/proc/cmdline"
        ).read_text().split():

            key, _, value = option.partition("=")

            if key == name:
                return value

        return None

    def is_mountpoint(self, path):
        return path.is_mount()
