"""Linux implementation of NordOS resource grants.

Accepts descriptors selected and authorized by trusted User API
components. Never accepts arbitrary application-supplied paths.
"""

import os
import re

from dataclasses import dataclass
from pathlib import Path

from .resource_grants import (
    AccessMode,
    GrantLifetime,
    ResourceKind,
    ResourceGrant,
    ResourcePermissionError,
)


SERVICE = "org.freedesktop.portal.Documents"
OBJECT = "/org/freedesktop/portal/documents"

FLAG_PERSISTENT = 2
FLAG_DIRECTORY = 8


@dataclass(frozen=True)
class ExportedResource:
    grant: ResourceGrant
    document_id: str


class PortalTransport:
    """Private host-side D-Bus connection."""

    def __init__(self):
        if os.geteuid() == 0:
            raise ResourcePermissionError(
                "User resource grants must not run as root."
            )

        from gi.repository import Gio, GLib

        self.Gio = Gio
        self.GLib = GLib

        self.bus = Gio.bus_get_sync(
            Gio.BusType.SESSION, None
        )

    def call(self, method, signature=None, values=None):
        return self.bus.call_sync(
            SERVICE,
            OBJECT,
            SERVICE,
            method,
            self.GLib.Variant(signature, values)
            if signature else None,
            None,
            self.Gio.DBusCallFlags.NONE,
            10000,
            None
        ).unpack()

    def mount_point(self):
        raw = self.call("GetMountPoint")[0]

        return Path(
            os.fsdecode(bytes(raw).rstrip(b"\0"))
        )

    def export(self, descriptor, identity,
               flags, permissions):

        descriptors = self.Gio.UnixFDList.new()

        index = descriptors.append(descriptor)

        result, _ = (
            self.bus.call_with_unix_fd_list_sync(
                SERVICE,
                OBJECT,
                SERVICE,
                "AddFull",
                self.GLib.Variant(
                    "(ahusas)",
                    ([index], flags, identity, permissions)
                ),
                None,
                self.Gio.DBusCallFlags.NONE,
                10000,
                descriptors,
                None
            )
        )

        identifiers, _ = result.unpack()

        if len(identifiers) != 1:
            raise ResourcePermissionError(
                "Unexpected document portal response."
            )

        return identifiers[0]

    def delete(self, identifier):
        self.call("Delete", "(s)", (identifier,))


class DocumentPortalAdapter:

    def __init__(self, transport=None):
        self.transport = (
            transport if transport is not None
            else PortalTransport()
        )

    def view(self, grant):
        mount = self.transport.mount_point()

        if not mount.is_absolute():
            raise ResourcePermissionError(
                "Invalid document portal mount point."
            )

        return (
            mount / "by-app" / grant.isolation_identity
        )

    def original_path(self, relative):
        """Resolve a selected portal alias on the trusted side."""
        parts = relative.parts
        if parts[:1] == ("by-app",):
            parts = parts[2:]
        if len(parts) != 2 or not re.fullmatch(r"[a-f0-9]{1,64}", parts[0]):
            raise ResourcePermissionError("Invalid document portal selection.")
        raw, _ = self.transport.call("Info", "(s)", (parts[0],))
        path = Path(os.fsdecode(bytes(raw).rstrip(b"\0")))
        if not path.is_absolute() or path.name != parts[1]:
            raise ResourcePermissionError("Invalid original document location.")
        return path

    def export(self, descriptor, grant):
        if not isinstance(grant, ResourceGrant):
            raise ResourcePermissionError(
                "Authorized resource grant required."
            )

        grant.validate_descriptor(descriptor)

        flags = 0

        from .resource_grants import (
            GrantLifetime,
            ResourceKind,
            AccessMode,
        )

        # A file selected through the document portal is
        # already exported. Reuse its document identifier
        # while granting access to this execution identity.
        if (
            grant.lifetime != GrantLifetime.PERSISTENT
            and grant.kind == ResourceKind.FILE
            and grant.access == AccessMode.READ
        ):
            mount = (
                Path("/run/user") / str(os.getuid()) / "doc"
            )

            if mount.is_mount():
                if (
                    os.fstat(descriptor).st_dev
                    == mount.stat().st_dev
                ):
                    flags |= 1  # reuse_existing

        permissions = ["read"]

        if grant.lifetime == GrantLifetime.PERSISTENT:
            flags |= FLAG_PERSISTENT

        if grant.kind == ResourceKind.DIRECTORY:
            flags |= FLAG_DIRECTORY

        if grant.access == AccessMode.READ_WRITE:
            permissions.append("write")

        # Never reuse unrelated portal entries.
        # Never grant permission delegation or entry deletion.

        identifier = self.transport.export(
            descriptor,
            grant.isolation_identity,
            flags,
            permissions
        )

        if not re.fullmatch(
            r"[a-f0-9]{1,64}", identifier
        ):
            raise ResourcePermissionError(
                "Invalid exported resource identifier."
            )

        # AddFull may reuse an existing document identifier
        # without granting permissions to the target identity.
        # Explicitly authorize the new execution identity.
        if flags & 1:
            self.transport.call(
                "GrantPermissions",
                "(ssas)",
                (
                    identifier,
                    grant.isolation_identity,
                    permissions,
                ),
            )

        return ExportedResource(grant, identifier)

    def list_connections(self, grant):
        """Enumerate grants belonging to a reserved NordOS identity."""

        if (
            not isinstance(grant, ResourceGrant)
        ):
            raise ResourcePermissionError(
                "Valid resource identity required."
            )

        documents, = self.transport.call(
            "List",
            "(s)",
            (grant.isolation_identity,)
        )

        identifiers = set(documents)

        if any(
            not re.fullmatch(r"[a-f0-9]{1,64}", identifier)
            for identifier in identifiers
        ):
            raise ResourcePermissionError(
                "Invalid portal connection identifier."
            )

        return identifiers

    def revoke_connection(self, grant, identifier):
        """Idempotently revoke only this application's permissions."""

        if not re.fullmatch(r"[a-f0-9]{1,64}", identifier):
            raise ResourcePermissionError(
                "Invalid connection identifier."
            )

        if identifier not in self.list_connections(grant):
            return

        self.transport.call(
            "RevokePermissions",
            "(ssas)",
            (
                identifier,
                grant.isolation_identity,
                ["read", "write", "grant-permissions", "delete"]
            )
        )

        if identifier in self.list_connections(grant):
            raise ResourcePermissionError(
                "Portal connection remains authorized."
            )

    def revoke(self, resource):
        """Remove an internally tracked, unique portal entry."""

        if (
            not isinstance(resource, ExportedResource)
            or not re.fullmatch(
                r"[a-f0-9]{1,64}",
                resource.document_id
            )
        ):
            raise ResourcePermissionError(
                "Invalid exported resource."
            )

        self.transport.delete(resource.document_id)
