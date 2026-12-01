"""Host-side Linux resource execution context."""

from pathlib import Path
import os

from .connections import ConnectionRegistry

from .document_portal import DocumentPortalAdapter

from .resource_session import ResourceSession

from .resource_grants import (
    ExecutionIdentity,
    ResourceGrant,
    ResourceKind,
    AccessMode,
    GrantLifetime,
    ResourcePermissionError,
)


class LinuxResourceExecution:

    def __init__(self, application, *,
                 registry=None, adapter=None):

        self.identity = ExecutionIdentity.create(
            application
        )

        self.registry = (
            registry if registry is not None
            else ConnectionRegistry()
        )

        self.adapter = (
            adapter if adapter is not None
            else DocumentPortalAdapter()
        )

        self.persistent = ResourceGrant(
            application,
            ResourceKind.FILE,
            AccessMode.READ,
            GrantLifetime.PERSISTENT
        )

        self.session = ResourceSession(
            self.identity,
            self.adapter
        )

        self._active = False

    def __enter__(self):
        if self._active:
            raise ResourcePermissionError(
                "Resource execution already active."
            )

        expected = (
            Path("/run/user") / str(os.getuid()) / "doc"
        )

        if self.adapter.transport.mount_point() != expected:
            raise ResourcePermissionError(
                "Unexpected document portal mount point."
            )

        self.registry.reconcile(
            self.identity.application,
            self.adapter
        )

        self.session.__enter__()
        self._active = True

        return self

    def kernel_options(self):
        if not self._active:
            raise ResourcePermissionError(
                "Resource execution is not active."
            )

        return {
            "resource_identities": (
                self.persistent.isolation_identity,
                self.session.grant.isolation_identity
            )
        }

    def __exit__(self, exc_type, exc_value, traceback):
        self._active = False

        return self.session.__exit__(
            exc_type, exc_value, traceback
        )
