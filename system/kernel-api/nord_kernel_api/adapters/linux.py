"""Linux implementation of NordOS kernel capabilities."""

import os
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
