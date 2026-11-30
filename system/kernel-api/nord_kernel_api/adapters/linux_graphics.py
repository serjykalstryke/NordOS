"""Linux graphical session capability."""

import os
import stat

from pathlib import Path
from ..api import KernelAPIError


def wayland_endpoint():
    runtime = os.environ.get("XDG_RUNTIME_DIR")

    display = os.environ.get(
        "WAYLAND_DISPLAY", "wayland-0"
    )

    if (
        not runtime
        or not Path(runtime).is_absolute()
        or not display
        or display in (".", "..")
        or "/" in display
        or any(ord(c) < 32 for c in display)
    ):
        raise KernelAPIError(
            "Invalid graphical session environment."
        )

    runtime = Path(runtime)

    try:
        information = runtime.lstat()

        if (
            not stat.S_ISDIR(information.st_mode)
            or information.st_uid != os.geteuid()
            or information.st_mode & 0o077
        ):
            raise KernelAPIError(
                "Graphical session directory is not private."
            )

        endpoint = runtime / display
        information = endpoint.lstat()

        if (
            not stat.S_ISSOCK(information.st_mode)
            or information.st_uid != os.geteuid()
        ):
            raise KernelAPIError(
                "Invalid graphical session socket."
            )

        return endpoint

    except OSError as error:
        raise KernelAPIError(
            "Graphical session unavailable."
        ) from error


def graphical_arguments():
    endpoint = wayland_endpoint()

    return [
        "--dir", "/run",
        "--perms", "0700",
        "--tmpfs", "/run/nord-wayland",

        "--ro-bind",
        str(endpoint),
        "/run/nord-wayland/wayland-0",

        "--setenv",
        "XDG_RUNTIME_DIR",
        "/run/nord-wayland",

        "--setenv",
        "WAYLAND_DISPLAY",
        "wayland-0",

        "--setenv",
        "XDG_SESSION_TYPE",
        "wayland",
    ]
