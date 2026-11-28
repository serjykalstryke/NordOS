"""Application environment adapters."""

import os
import subprocess
import sys
from pathlib import Path


class BackendError(Exception):
    pass


class ApplicationBackend:
    """Common contract for application environments."""

    available = False

    def launch(self, app, document=None, appliance=False):
        raise BackendError(
            f"{app['environment']} runtime is not available."
        )


class NordOSBackend(ApplicationBackend):

    available = True

    def __init__(self, application_space):
        self.applications = (
            Path(application_space) / "NordOS" / "Applications"
        )

    def resolve(self, app):
        root = self.applications.resolve()
        payload = Path(app["payload"]).resolve()

        if payload.parent != root:
            raise BackendError("Invalid native application location.")

        launcher = (
            payload / "Contents/MacOS/launch"
        ).resolve()

        if not launcher.is_relative_to(payload):
            raise BackendError("Invalid native application launcher.")

        if not os.access(launcher, os.X_OK):
            raise BackendError("Application executable unavailable.")

        return launcher

    def launch(self, app, document=None, appliance=False):

        if (app["architecture"], os.uname().machine) != (
            "amd64", "x86_64"
        ):
            raise BackendError("Unsupported architecture.")

        command = [str(self.resolve(app))]

        if appliance:
            command.append("--appliance")

        if document is not None:
            command.append(str(document))

        result = subprocess.run(
            command,
            stdout=sys.stderr,
            check=False
        )

        return {
            "application": app["id"],
            "state": "exited",
            "exit_code": result.returncode
        }


class LinuxBackend(ApplicationBackend):
    pass


class WindowsBackend(ApplicationBackend):
    pass


class MacOSBackend(ApplicationBackend):
    pass


def create_backends(application_space):
    return {
        "nordos": NordOSBackend(application_space),
        "linux": LinuxBackend(),
        "windows": WindowsBackend(),
        "macos": MacOSBackend()
    }
