"""Application environment adapters."""

import os
from pathlib import Path

from nord_kernel_api import KernelAPI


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

    def __init__(self, application_space, kernel_api=None):
        self.kernel_api = (
            kernel_api
            if kernel_api is not None
            else KernelAPI()
        )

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

        if (
            app["architecture"],
            self.kernel_api.architecture()
        ) != ("amd64", "amd64"):
            raise BackendError("Unsupported architecture.")

        command = [str(self.resolve(app))]

        if appliance:
            command.append("--appliance")

        if document is not None:
            command.append(str(document))

        exit_code = self.kernel_api.execute(
            Path(command[0]),
            command[1:]
        )

        return {
            "application": app["id"],
            "state": "exited",
            "exit_code": exit_code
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
