"""Application environment adapters."""

import os
import plistlib
import stat
from pathlib import Path

from nord_kernel_api import KernelAPI


_TRUSTED_UID = 0

ISOLATED_PROFILES = (
    "isolated-v1",
    "isolated-graphical-v1",
)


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

    def _verify_protected_path(self, path, directory=False):
        """Reject symlinks and writable system payload paths."""

        root = self.applications.parent.parent

        try:
            relative = path.relative_to(root)
        except ValueError as error:
            raise BackendError(
                "Path outside Application Space."
            ) from error

        current = root
        components = relative.parts

        if ".." in components:
            raise BackendError(
                "Invalid Application Space path."
            )

        paths = [root]

        for component in components:
            current = current / component
            paths.append(current)

        for index, candidate in enumerate(paths):
            info = candidate.lstat()

            expect_directory = (
                index < len(paths) - 1 or directory
            )

            correct_type = (
                stat.S_ISDIR(info.st_mode)
                if expect_directory
                else stat.S_ISREG(info.st_mode)
            )

            if (
                not correct_type
                or info.st_uid != _TRUSTED_UID
                or info.st_mode & 0o022
            ):
                raise BackendError(
                    "Untrusted Application Space payload."
                )

    def verify_registration(self, app):
        """Verify a user-facing reference against its installed payload."""

        try:
            payload = Path(app["payload"])

            if (
                not payload.is_absolute()
                or payload.parent != self.applications
            ):
                raise BackendError(
                    "Invalid native application location."
                )

            manifest = payload / "Contents/Info.plist"
            launcher = payload / "Contents/MacOS/launch"

            self._verify_protected_path(manifest)
            self._verify_protected_path(launcher)

            if not os.access(launcher, os.X_OK):
                raise BackendError(
                    "Application executable unavailable."
                )

            with manifest.open("rb") as source:
                installed = plistlib.load(source)

            execution = installed["TypewriterExecution"]

            if (
                installed["TypewriterID"] != app["id"]
                or execution["environment"] != "nordos"
                or execution["architecture"] != app["architecture"]
                or installed["NordOSPayload"] != str(payload)
            ):
                raise BackendError(
                    "Application identity does not match installed payload."
                )

            profile = installed.get(
                "NordOSRuntimeProfile", "legacy"
            )

            if profile not in ("legacy", *ISOLATED_PROFILES):
                raise BackendError(
                    "Unsupported application runtime profile."
                )

            services = installed.get(
                "NordOSServiceCapabilities", []
            )

            if (
                not isinstance(services, list)
                or not all(
                    isinstance(service, str)
                    and service == "nordcloud"
                    for service in services
                )
                or len(set(services)) != len(services)
                or (
                    services
                    and profile not in ISOLATED_PROFILES
                )
            ):
                raise BackendError(
                    "Invalid application service capabilities."
                )

            outbound = installed.get(
                "NordOSOutboundNetwork", False
            )

            if (
                not isinstance(outbound, bool)
                or (
                    outbound
                    and profile not in ISOLATED_PROFILES
                )
            ):
                raise BackendError(
                    "Invalid outbound network capability."
                )

            return {
                **app,
                "runtime_profile": profile,
                "service_capabilities": tuple(services),
                "outbound_network": outbound,
                "name": installed["CFBundleDisplayName"],
                "version": installed.get(
                    "CFBundleShortVersionString", ""
                ),
            }

        except (OSError, ValueError, TypeError, KeyError) as error:
            raise BackendError(
                "Installed application identity could not be verified."
            ) from error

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
