"""Application-specific document filesystem mounts."""

import os
import re

from pathlib import Path
from ..api import KernelAPIError


IDENTITY = re.compile(
    r"org\.nordos\.Resources\.a[a-f0-9]{64}"
)


def validate_identities(identities):
    """Accept only paired NordOS resource identities."""

    if (
        not isinstance(identities, tuple)
        or len(identities) != 2
        or not all(
            isinstance(value, str)
            for value in identities
        )
    ):
        raise KernelAPIError(
            "Invalid resource mount request."
        )

    persistent, session = identities

    if (
        not IDENTITY.fullmatch(persistent)
        or not re.fullmatch(
            re.escape(persistent) + r"\.s[a-f0-9]{32}",
            session
        )
    ):
        raise KernelAPIError(
            "Resource execution identity mismatch."
        )

    return persistent, session


def resource_arguments(identities):
    persistent, session = validate_identities(
        identities
    )

    mount = (
        Path("/run/user") / str(os.getuid()) / "doc"
    )

    if not mount.is_mount():
        raise KernelAPIError(
            "Document portal filesystem unavailable."
        )

    connections = mount / "by-app" / persistent
    temporary = mount / "by-app" / session

    for view in (connections, temporary):
        if (
            not view.is_dir()
            or view.is_symlink()
        ):
            raise KernelAPIError(
                "Application resource view unavailable."
            )

    return [
        "--dir", "/run/nord",
        "--dir", "/run/nord/user-space",
        "--dir", "/run/nord/user-space/Connections",
        "--dir", "/run/nord/user-space/Session",
        "--bind",
        str(connections),
        "/run/nord/user-space/Connections",
        "--ro-bind",
        str(temporary),
        "/run/nord/user-space/Session",
    ]
