"""Host-side management of temporary execution resource grants."""

from threading import RLock

from .resource_grants import (
    ExecutionIdentity,
    ResourcePermissionError,
)


class ResourceSession:
    """Manage temporary grants for a trusted execution.

    Only trusted host components may use this interface.
    Resource selection and user authorization must occur
    before share_authorized_file is called.
    """

    def __init__(self, identity, adapter):
        if not isinstance(identity, ExecutionIdentity):
            raise ResourcePermissionError(
                "Trusted execution identity required."
            )

        self.identity = identity
        self.adapter = adapter
        self.grant = identity.temporary_file_grant()

        self._lock = RLock()
        self._closed = False

    def share_authorized_file(self, descriptor):
        """Export an already-authorized read-only file."""

        with self._lock:
            if self._closed:
                raise ResourcePermissionError(
                    "Resource session has ended."
                )

            self.grant.validate_descriptor(descriptor)

            resource = self.adapter.export(
                descriptor, self.grant
            )

            if resource.grant != self.grant:
                raise ResourcePermissionError(
                    "Unexpected resource session identity."
                )

            return resource

    def view(self):
        """Return the host-side session-specific portal view."""

        with self._lock:
            if self._closed:
                raise ResourcePermissionError(
                    "Resource session has ended."
                )

            return self.adapter.view(self.grant)

    def close(self):
        """Revoke every grant belonging to this execution.

        Enumerating portal state also catches exports that
        succeeded externally but failed before returning.

        Cleanup can be retried if the portal is unavailable.
        """

        with self._lock:
            self._closed = True

            identifiers = self.adapter.list_connections(
                self.grant
            )

            for identifier in sorted(identifiers):
                self.adapter.revoke_connection(
                    self.grant, identifier
                )

            if self.adapter.list_connections(self.grant):
                raise ResourcePermissionError(
                    "Execution resource cleanup incomplete."
                )

    def __enter__(self):
        with self._lock:
            if self._closed:
                raise ResourcePermissionError(
                    "Resource session has ended."
                )

            return self

    def __exit__(self, exc_type, exc_value, traceback):
        self.close()
        return False
