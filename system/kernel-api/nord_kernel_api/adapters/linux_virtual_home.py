"""Linux projection of an application's Virtual User Space."""

import os
import stat
from pathlib import Path
from ..api import KernelAPIError


VIRTUAL_HOME = Path("/home/nord")
SESSION_ROOT = Path("/run/nord/user-space/Session")

PERSONAL_DIRECTORIES = frozenset({
    "Documents",
    "Downloads",
    "Development",
    "Desktop",
    "Pictures",
    "Music",
    "Videos",
})


def virtual_home_arguments(projection, mounts=None):
    """Create conventional paths to broker-owned session copies."""

    if not isinstance(projection, dict):
        raise KernelAPIError("Invalid virtual home projection.")

    files = {}
    directories = {
        VIRTUAL_HOME / name
        for name in PERSONAL_DIRECTORIES
    }

    for relative, source in projection.items():
        relative = Path(relative)
        source = Path(source)

        if (
            relative.is_absolute()
            or len(relative.parts) < 2
            or relative.parts[0] not in PERSONAL_DIRECTORIES
            or ".." in relative.parts
            or source.parent.parent != SESSION_ROOT
            or ".." in source.parts
            or source.name != relative.name
        ):
            raise KernelAPIError(
                "Invalid virtual home document mapping."
            )

        destination = VIRTUAL_HOME / relative

        if destination in files:
            raise KernelAPIError(
                "Duplicate virtual document path."
            )

        files[destination] = source

        for parent in destination.parents:
            if parent == VIRTUAL_HOME:
                break
            directories.add(parent)

    if set(files).intersection(directories):
        raise KernelAPIError(
            "Conflicting virtual home paths."
        )

    if mounts is None:
        mounts = {}

    if not isinstance(mounts, dict):
        raise KernelAPIError("Invalid virtual directory mounts.")

    validated_mounts = {}

    for relative, source in mounts.items():
        relative = Path(relative)
        source = Path(source)

        destination = VIRTUAL_HOME / relative

        if (
            relative.is_absolute()
            or ".." in relative.parts
            or destination not in directories
            or not source.is_absolute()
            or not source.name.startswith("projected-")
            or not source.parent.name.startswith("nord-working-copy-")
            or source.resolve(strict=True) != source
        ):
            raise KernelAPIError(
                "Invalid session directory mount."
            )

        for directory in (source, source.parent):
            info = directory.lstat()

            if (
                not stat.S_ISDIR(info.st_mode)
                or info.st_uid != os.geteuid()
                or stat.S_IMODE(info.st_mode) & 0o077
            ):
                raise KernelAPIError(
                    "Untrusted session directory."
                )

        validated_mounts[destination] = source

    arguments = [
        "--dir", str(VIRTUAL_HOME),
        "--dir", str(VIRTUAL_HOME / ".local"),
        "--symlink", "/data/config",
        str(VIRTUAL_HOME / ".config"),
        "--symlink", "/data/cache",
        str(VIRTUAL_HOME / ".cache"),
        "--symlink", "/data/share",
        str(VIRTUAL_HOME / ".local/share"),
    ]

    for directory in sorted(
        directories,
        key=lambda path: (len(path.parts), str(path)),
    ):
        if directory in validated_mounts:
            arguments.extend([
                "--bind",
                str(validated_mounts[directory]),
                str(directory),
            ])
        else:
            arguments.extend([
                "--dir", str(directory),
            ])

    for destination, source in sorted(files.items()):
        if destination.parent in validated_mounts:
            continue

        arguments.extend([
            "--symlink",
            str(source),
            str(destination),
        ])

    return arguments
