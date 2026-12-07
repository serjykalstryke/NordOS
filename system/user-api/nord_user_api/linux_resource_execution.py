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
                 identity=None,
                 registry=None, adapter=None,
                 permission_manager=None):

        if identity is None:
            identity = ExecutionIdentity.create(application)
        elif (
            not isinstance(identity, ExecutionIdentity)
            or identity.application != application
        ):
            raise ResourcePermissionError(
                "Execution identity does not match application."
            )

        self.identity = identity

        self.permission_manager = permission_manager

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
        self.provisioned_documents = {}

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

        if self.permission_manager is not None:
            reconcile = getattr(
                self.permission_manager,
                "reconcile_execution",
                None,
            )

            if not callable(reconcile):
                raise ResourcePermissionError(
                    "Permission reconciliation is unavailable."
                )

            reconcile(self)

        self.session.__enter__()

        try:
            if self.permission_manager is not None:
                self.provisioned_documents = (
                    self.permission_manager.provision_persistent_documents(self)
                )

            self._active = True

        except Exception:
            self.session.close()
            self.provisioned_documents.clear()
            raise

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
        self.provisioned_documents.clear()

        return self.session.__exit__(
            exc_type, exc_value, traceback
        )
