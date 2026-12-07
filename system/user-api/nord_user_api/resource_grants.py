"""Internal NordOS resource permission contract.

Only trusted User API components may construct and authorize
resource grants. This module is not an application endpoint.
"""

import hashlib
import os
import stat
import uuid

from dataclasses import dataclass
from enum import Enum

from .catalog import valid_identifier


class ResourcePermissionError(Exception):
    pass


class AccessMode(str, Enum):
    READ = "read"
    READ_WRITE = "read-write"


class GrantLifetime(str, Enum):
    SESSION = "session"
    PERSISTENT = "persistent"


class ResourceKind(str, Enum):
    FILE = "file"
    DIRECTORY = "directory"


@dataclass(frozen=True)
class ResourceGrant:
    application: str
    kind: ResourceKind
    access: AccessMode
    lifetime: GrantLifetime
    session: uuid.UUID | None = None
    working_copy: bool = False
    directory_snapshot: bool = False

    def __post_init__(self):
        if not valid_identifier(self.application):
            raise ResourcePermissionError(
                "Invalid application identity."
            )

        if not (
            isinstance(self.kind, ResourceKind)
            and isinstance(self.access, AccessMode)
            and isinstance(self.lifetime, GrantLifetime)
            and isinstance(self.working_copy, bool)
            and isinstance(self.directory_snapshot, bool)
        ):
            raise ResourcePermissionError(
                "Invalid resource permission."
            )

        if self.lifetime == GrantLifetime.SESSION:
            if not isinstance(self.session, uuid.UUID):
                raise ResourcePermissionError(
                    "Authenticated execution session required."
                )

            if self.kind == ResourceKind.DIRECTORY:
                if (
                    not self.directory_snapshot
                    or self.access != AccessMode.READ
                    or self.working_copy
                ):
                    raise ResourcePermissionError(
                        "Temporary directory grants require "
                        "a read-only isolated snapshot."
                    )

            elif self.directory_snapshot:
                raise ResourcePermissionError(
                    "Directory snapshot grants must reference directories."
                )

            elif self.access == AccessMode.READ_WRITE:
                if not self.working_copy:
                    raise ResourcePermissionError(
                        "Temporary write access requires a working copy."
                    )

            elif self.working_copy:
                raise ResourcePermissionError(
                    "Working copies require read/write access."
                )

        elif (self.session is not None or self.working_copy or self.directory_snapshot):
            raise ResourcePermissionError(
                "Working copies must be session-bound."
            )

    def validate_descriptor(self, descriptor):
        info = os.fstat(descriptor)

        valid = (
            stat.S_ISREG(info.st_mode)
            if self.kind == ResourceKind.FILE
            else stat.S_ISDIR(info.st_mode)
        )

        if not valid:
            raise ResourcePermissionError(
                "Resource does not match approved type."
            )

    @property
    def isolation_identity(self):
        application = hashlib.sha256(
            self.application.encode("utf-8")
        ).hexdigest()

        if self.lifetime == GrantLifetime.PERSISTENT:
            return f"org.nordos.Resources.a{application}"

        return (
            f"org.nordos.Resources.a{application}"
            f".s{self.session.hex}"
        )


@dataclass(frozen=True)
class ExecutionIdentity:
    """Identity issued by a trusted application launcher."""

    application: str
    session: uuid.UUID

    def __post_init__(self):
        if not valid_identifier(self.application):
            raise ResourcePermissionError(
                "Invalid execution application identity."
            )

        if not isinstance(self.session, uuid.UUID):
            raise ResourcePermissionError(
                "Invalid execution session identity."
            )

    @classmethod
    def create(cls, application):
        return cls(application, uuid.uuid4())

    def temporary_file_grant(self):
        """Construct policy for a separately authorized share.

        Constructing this object does not authorize or
        export any resource.
        """

        return ResourceGrant(
            self.application,
            ResourceKind.FILE,
            AccessMode.READ,
            GrantLifetime.SESSION,
            self.session
        )

    def temporary_working_copy_grant(self):
        """Construct policy for an application-owned writable copy."""

        return ResourceGrant(
            self.application,
            ResourceKind.FILE,
            AccessMode.READ_WRITE,
            GrantLifetime.SESSION,
            self.session,
            working_copy=True,
        )
