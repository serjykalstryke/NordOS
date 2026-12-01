"""NordOS application catalog revision notifications."""

import json
import os
import stat
import tempfile
import time
import uuid

from pathlib import Path


CATALOG_DIRECTORY = Path(
    "/ApplicationSpace/NordOS/System/Services/"
    "ApplicationCatalog"
)

OPERATIONS = {
    "publish",
    "retire",
    "restore",
    "discovery"
}


def notify_catalog(operation, directory=CATALOG_DIRECTORY,
                   owner=0):
    """Publish an atomic, versioned catalog invalidation."""

    if operation not in OPERATIONS:
        raise ValueError("Unsupported catalog notification.")

    if os.geteuid() != owner:
        raise PermissionError(
            "Catalog publication authority required."
        )

    directory = Path(directory)

    candidates = [directory]

    if directory == CATALOG_DIRECTORY:
        candidates.extend(directory.parents)

    for candidate in candidates:
        info = candidate.lstat()

        if (
            not stat.S_ISDIR(info.st_mode)
            or info.st_uid != owner
            or info.st_mode & 0o022
        ):
            raise PermissionError(
                "Untrusted catalog notification directory."
            )

    event = {
        "version": 1,
        "revision": uuid.uuid4().hex,
        "operation": operation,
        "timestamp_ns": time.time_ns()
    }

    descriptor, temporary = tempfile.mkstemp(
        prefix=".revision-",
        dir=directory
    )

    try:
        with os.fdopen(descriptor, "w") as stream:
            json.dump(event, stream, sort_keys=True)
            stream.write("\n")
            stream.flush()

            os.fchmod(stream.fileno(), 0o644)
            os.fsync(stream.fileno())

        os.replace(
            temporary,
            directory / "revision"
        )

        descriptor = os.open(
            directory,
            os.O_RDONLY | os.O_DIRECTORY
            | os.O_NOFOLLOW | os.O_CLOEXEC
        )

        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)

        return event

    finally:
        Path(temporary).unlink(missing_ok=True)
