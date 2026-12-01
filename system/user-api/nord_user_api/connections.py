"""Private, host-side NordOS persistent resource registry.

Only trusted User API components may invoke these operations.
The registry is never mounted inside application runtimes.
"""

import fcntl
import os
import sqlite3
import stat
import uuid

from contextlib import contextmanager
from pathlib import Path

from .resource_grants import (
    AccessMode,
    GrantLifetime,
    ResourceKind,
    ResourceGrant,
    ResourcePermissionError,
)

from .document_portal import ExportedResource


class ConnectionRegistry:

    def __init__(self, directory=None):
        self.directory = Path(
            directory if directory is not None
            else Path.home() / ".nord-resource-broker"
        )

        self.directory.mkdir(mode=0o700, exist_ok=True)

        info = self.directory.lstat()

        if (
            not stat.S_ISDIR(info.st_mode)
            or info.st_uid != os.geteuid()
            or info.st_mode & 0o077
        ):
            raise ResourcePermissionError(
                "Untrusted resource registry directory."
            )

        self.database = self.directory / "connections.sqlite3"

        with self.locked() as database:
            database.execute("""
                CREATE TABLE IF NOT EXISTS connections (
                    id TEXT PRIMARY KEY,
                    application TEXT NOT NULL,
                    label TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    access TEXT NOT NULL,
                    device INTEGER NOT NULL,
                    inode INTEGER NOT NULL,
                    document_id TEXT UNIQUE,
                    state TEXT NOT NULL CHECK (
                        state IN ('pending', 'active', 'revoking')
                    )
                )
            """)

            database.commit()

    def private_file(self, path):
        descriptor = os.open(
            path,
            os.O_CREAT | os.O_RDWR
            | os.O_NOFOLLOW | os.O_CLOEXEC
            | os.O_NONBLOCK,
            0o600
        )

        info = os.fstat(descriptor)

        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_uid != os.geteuid()
            or info.st_mode & 0o077
            or info.st_nlink != 1
        ):
            os.close(descriptor)

            raise ResourcePermissionError(
                "Untrusted resource registry file."
            )

        return descriptor

    @contextmanager
    def locked(self):
        """Serialize registry and portal transactions."""

        lock = self.private_file(
            self.directory / "registry.lock"
        )

        try:
            fcntl.flock(lock, fcntl.LOCK_EX)

            descriptor = self.private_file(self.database)
            os.close(descriptor)

            database = sqlite3.connect(self.database)

            try:
                database.row_factory = sqlite3.Row
                database.execute("PRAGMA synchronous=FULL")

                yield database

            finally:
                database.close()

        finally:
            os.close(lock)

    def list_connections(self, application=None):
        """Return records for trusted management interfaces."""

        with self.locked() as database:
            query = "SELECT * FROM connections"
            arguments = ()

            if application is not None:
                query += " WHERE application = ?"
                arguments = (application,)

            query += " ORDER BY application, label, id"

            return [
                dict(row)
                for row in database.execute(query, arguments)
            ]

    def connect(self, descriptor, grant, label, adapter):
        """Establish an already-authorized persistent grant."""

        if (
            not isinstance(grant, ResourceGrant)
            or grant.lifetime != GrantLifetime.PERSISTENT
        ):
            raise ResourcePermissionError(
                "Persistent authorization required."
            )

        if (
            not isinstance(label, str)
            or not label.strip()
            or len(label) > 1024
            or any(ord(c) < 32 for c in label)
        ):
            raise ResourcePermissionError(
                "Invalid resource label."
            )

        grant.validate_descriptor(descriptor)

        info = os.fstat(descriptor)
        identifier = uuid.uuid4().hex

        with self.locked() as database:

            # An interrupted operation must be reconciled before
            # establishing further connections for this application.

            interrupted = database.execute("""
                SELECT id FROM connections
                WHERE application = ?
                AND state != 'active'
            """, (grant.application,)).fetchone()

            if interrupted is not None:
                raise ResourcePermissionError(
                    "Unresolved resource connection transaction."
                )

            database.execute("""
                INSERT INTO connections (
                    id, application, label, kind,
                    access, device, inode, state
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, 'pending')
            """, (
                identifier,
                grant.application,
                label,
                grant.kind.value,
                grant.access.value,
                info.st_dev,
                info.st_ino
            ))

            # Persist intent before touching external permissions.
            database.commit()

            resource = adapter.export(descriptor, grant)

            if resource.grant != grant:
                raise ResourcePermissionError(
                    "Unexpected exported resource grant."
                )

            database.execute("""
                UPDATE connections
                SET document_id = ?, state = 'active'
                WHERE id = ?
            """, (
                resource.document_id,
                identifier
            ))

            database.commit()

            return identifier

    def reconcile(self, application, adapter):
        """Recover interrupted transactions for one application.

        The persistent portal identity is reserved exclusively
        for this broker. Unrecorded permissions are revoked.
        """

        grant = ResourceGrant(
            application,
            ResourceKind.FILE,
            AccessMode.READ,
            GrantLifetime.PERSISTENT
        )

        with self.locked() as database:
            rows = database.execute("""
                SELECT * FROM connections
                WHERE application = ?
            """, (application,)).fetchall()

            active = {
                row["document_id"]
                for row in rows
                if row["state"] == "active"
            }

            if None in active:
                raise ResourcePermissionError(
                    "Invalid active connection record."
                )

            actual = adapter.list_connections(grant)

            revoked = set()

            # Includes abandoned exports and interrupted revocations.
            # Never delete another application's portal entry.
            for identifier in sorted(actual - active):
                adapter.revoke_connection(grant, identifier)
                revoked.add(identifier)

            remaining = adapter.list_connections(grant)

            if remaining - active:
                raise ResourcePermissionError(
                    "Unrecorded permissions remain authorized."
                )

            recovered = database.execute("""
                DELETE FROM connections
                WHERE application = ?
                AND state IN ('pending', 'revoking')
            """, (application,)).rowcount

            database.commit()

            if active - remaining:
                raise ResourcePermissionError(
                    "An active resource connection is missing."
                )

            return {
                "application": application,
                "recovered_transactions": recovered,
                "revoked_permissions": len(revoked),
                "active_connections": len(active)
            }

    def revoke(self, identifier, adapter):
        """Revoke an active connection without deleting user data."""

        with self.locked() as database:
            row = database.execute("""
                SELECT * FROM connections WHERE id = ?
            """, (identifier,)).fetchone()

            if row is None:
                raise ResourcePermissionError(
                    "Resource connection not found."
                )

            if row["state"] != "active":
                raise ResourcePermissionError(
                    "Resource connection requires reconciliation."
                )

            grant = ResourceGrant(
                row["application"],
                ResourceKind(row["kind"]),
                AccessMode(row["access"]),
                GrantLifetime.PERSISTENT
            )

            resource = ExportedResource(
                grant,
                row["document_id"]
            )

            # Record the revocation before calling the adapter.
            database.execute("""
                UPDATE connections SET state = 'revoking'
                WHERE id = ?
            """, (identifier,))

            database.commit()

            adapter.revoke(resource)

            database.execute("""
                DELETE FROM connections WHERE id = ?
            """, (identifier,))

            database.commit()
