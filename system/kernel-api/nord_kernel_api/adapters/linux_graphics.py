"""Linux graphical session capability."""

import os
import stat
import re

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



def validate_render_node(path):
    path = Path(path)

    if (
        path.parent != Path("/dev/dri")
        or not re.fullmatch(
            r"renderD[0-9]+", path.name
        )
    ):
        raise KernelAPIError(
            "Invalid GPU render device."
        )

    try:
        information = path.lstat()

        if not stat.S_ISCHR(information.st_mode):
            raise KernelAPIError(
                "GPU render device is not a character device."
            )

        major = os.major(information.st_rdev)
        minor = os.minor(information.st_rdev)

        if (
            major != 226
            or not 128 <= minor <= 255
            or path.name != f"renderD{minor}"
        ):
            raise KernelAPIError(
                "Device is not a DRM render node."
            )

        if not os.access(
            path, os.R_OK | os.W_OK
        ):
            raise KernelAPIError(
                "GPU render device access denied."
            )

        return path

    except OSError as error:
        raise KernelAPIError(
            "GPU render device unavailable."
        ) from error


def select_render_node():
    """Select an accessible GPU render device."""

    requested = os.environ.get("NORD_RENDER_NODE")

    if requested is not None:
        return validate_render_node(requested)

    for candidate in sorted(
        Path("/dev/dri").glob("renderD*")
    ):
        try:
            return validate_render_node(candidate)
        except KernelAPIError:
            continue

    raise KernelAPIError(
        "No accessible DRM render device."
    )


def gpu_arguments():
    device = select_render_node()

    return [
        "--dir", "/dev/dri",

        "--dev-bind",
        str(device),
        str(device),

        "--setenv",
        "NORD_GPU_RENDER_NODE",
        str(device),
    ]
