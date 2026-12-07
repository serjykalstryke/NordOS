"""Central authorization authority for the Nord User API."""

from dataclasses import dataclass
import os
from pathlib import Path
from .document_writeback import DocumentTarget
from .file_transfer import open_relative_file, selected_file
from .virtual_user_space import VirtualUserSpace

from .permissions import PermissionRequest
from .permission_registry import PermissionRegistry
from .resource_grants import (
    AccessMode,
    GrantLifetime,
    ResourceGrant,
    ResourceKind,
    ResourcePermissionError,
)


@dataclass(frozen=True)
class FileShareAuthorization:
    application: str
    session: object
    path: Path
    decision: int
    access: str = "read"


class PermissionManager:
    """Central authority for application permission decisions."""

    def __init__(self, authorizer, permission_registry=None, *, home=None):
        self._authorizer = authorizer
        self._home = Path(home) if home is not None else Path.home()
        self._permission_registry = permission_registry

    def _registry(self):
        if self._permission_registry is None:
            self._permission_registry = PermissionRegistry()
        return self._permission_registry

    def authorize(self, permission):
        """Authorize an existing User API permission request."""
        return self._authorizer(permission) is True

    def authorize_file_share(self, identity, path):
        """Request authorization for a selected User Space file."""

        path = Path(path)

        permission = PermissionRequest(
            application=identity.application,
            operation="resources.share",
            location=str(path.parent),
            folder="",
            filename=path.name,
        )

        authorize = getattr(
            self._authorizer,
            "authorize_resource_share",
            None,
        )

        if not callable(authorize):
            return None

        try:
            decision = authorize(permission)
        except Exception:
            return None

        if type(decision) is not int or decision not in (0, 3, 4, 5, 6):
            return None

        return FileShareAuthorization(
            identity.application,
            identity.session,
            path,
            decision,
        )


    def revoke_connection(self, execution, identifier):
        """Revoke an application-owned persistent resource connection."""

        if execution is None:
            return False

        identity = getattr(execution, "identity", None)
        registry = getattr(execution, "registry", None)
        adapter = getattr(execution, "adapter", None)

        application = getattr(identity, "application", None)

        if (
            not isinstance(application, str)
            or not application.strip()
            or not isinstance(identifier, str)
            or not identifier
            or len(identifier) > 200
            or registry is None
            or adapter is None
        ):
            return False

        records = registry.list_connections(application)

        record = next(
            (
                row for row in records
                if row.get("id") == identifier
            ),
            None,
        )

        if (
            record is None
            or record.get("application") != application
            or record.get("state") != "active"
        ):
            return False

        # Revoke the actual resource before updating policy records.
        registry.revoke(identifier, adapter)

        try:
            self._registry().revoke_connection(identifier)
        except Exception as error:
            raise ResourcePermissionError(
                "Resource was revoked, but permission records "
                "could not be synchronized."
            ) from error

        return True

    def reconcile_execution(self, execution):
        """Synchronize persistent permissions with active resource connections."""

        if execution is None:
            return False

        identity = getattr(execution, "identity", None)
        registry = getattr(execution, "registry", None)
        application = getattr(identity, "application", None)

        if (
            not isinstance(application, str)
            or not application.strip()
            or registry is None
        ):
            return False

        try:
            connections = registry.list_connections(application)

            active_ids = {
                row["id"]
                for row in connections
                if row.get("state") == "active"
            }

            permissions = self._registry().list_permissions(
                application
            )

            permission_connection_ids = {
                row["connection_id"]
                for row in permissions
                if row.get("connection_id") is not None
            }

            stale_ids = {
                identifier
                for identifier in permission_connection_ids
                if identifier not in active_ids
            }

            unrecorded_connection_ids = (
                active_ids - permission_connection_ids
            )

            revoked = 0

            # Remove permission records whose resource connections
            # no longer exist.
            for identifier in stale_ids:
                revoked += self._registry().revoke_connection(
                    identifier
                )

            # An active resource without an active permission record
            # must never remain accessible.
            for identifier in unrecorded_connection_ids:
                if not self.revoke_connection(execution, identifier):
                    raise ResourcePermissionError(
                        "Unrecorded resource connection could not "
                        "be revoked."
                    )

            return revoked

        except Exception as error:
            raise ResourcePermissionError(
                "Could not reconcile persistent application permissions."
            ) from error

    def persistent_document_catalog(self, execution):
        """Expose authorized session copies, never original host paths."""

        documents = getattr(execution, "provisioned_documents", {})
        permissions = self._registry().list_permissions(
            execution.identity.application
        )

        result = []
        seen = set()

        for permission in permissions:
            if (
                permission["capability"] != "documents.sync"
                or permission["resource_kind"] != "file"
                or permission["access"] not in ("write", "read_write")
                or permission["lifetime"] != "persistent"
                or permission["state"] != "active"
                or permission["connection_id"] is not None
            ):
                continue

            original = Path(permission["resource_scope"])
            target = documents.get(original)

            if target is None or original in seen:
                continue

            target = Path(target)

            if target.parent.parent != VirtualUserSpace.SESSION:
                continue

            seen.add(original)

            result.append({
                "permission_id": str(permission["id"]),
                "document_id": target.parent.name,
                "path": str(target),
            })

        return result

    def persistent_document_catalog(self, execution):
        """Expose authorized session copies, never original host paths."""

        documents = getattr(execution, "provisioned_documents", {})
        permissions = self._registry().list_permissions(
            execution.identity.application
        )

        result = []
        seen = set()

        for permission in permissions:
            if (
                permission["capability"] != "documents.sync"
                or permission["resource_kind"] != "file"
                or permission["access"] not in ("write", "read_write")
                or permission["lifetime"] != "persistent"
                or permission["state"] != "active"
                or permission["connection_id"] is not None
            ):
                continue

            original = Path(permission["resource_scope"])
            target = documents.get(original)

            if target is None or original in seen:
                continue

            target = Path(target)

            if target.parent.parent != VirtualUserSpace.SESSION:
                continue

            seen.add(original)

            result.append({
                "permission_id": str(permission["id"]),
                "document_id": target.parent.name,
                "path": str(target),
            })

        return result

    def provision_persistent_documents(self, execution):
        """Materialize authorized documents for a new application session."""

        identity = execution.identity
        virtual_space = VirtualUserSpace(identity)
        provisioned = {}

        permissions = self._registry().list_permissions(
            identity.application
        )

        for permission in permissions:
            if (
                permission["capability"] != "documents.sync"
                or permission["resource_kind"] != "file"
                or permission["access"] not in ("write", "read_write")
                or permission["lifetime"] != "persistent"
                or permission["state"] != "active"
                or permission["connection_id"] is not None
            ):
                continue

            path = Path(permission["resource_scope"])

            if not path.is_absolute() or path in provisioned:
                continue

            # The host resolves the authorized resource.
            # Never export its original descriptor to the application.
            try:
                with selected_file(path, self._home) as (descriptor, parent_fd):
                    target = DocumentTarget.capture(
                        self._home, path, descriptor, parent_fd
                    )

                    resource = execution.session.create_working_copy(
                        descriptor,
                        path.name,
                        target=target,
                        sync_on_close=True,
                    )

                    provisioned[path] = virtual_space.session_file(
                        resource.document_id,
                        path.name,
                    )

            except FileNotFoundError:
                # A deleted document is no longer available.
                continue

        return provisioned

    def authorize_capability(
        self, identity, capability, resource_kind, access, duration
    ):
        """Authorize a generic application capability request.

        This records approval only. It does not provision a
        resource or create a filesystem grant.
        """

        application = getattr(identity, "application", None)

        if (
            not isinstance(application, str)
            or not application.strip()
        ):
            return False

        if (
            not isinstance(capability, str)
            or not 1 <= len(capability) <= 96
        ):
            return False

        allowed_characters = (
            "abcdefghijklmnopqrstuvwxyz"
            "0123456789._-"
        )

        if (
            capability[0] not in allowed_characters[:26]
            or any(
                character not in allowed_characters
                for character in capability
            )
        ):
            return False

        # Writable session access is restricted to private working copies.
        if (
            resource_kind != "file"
            or access not in ("read", "write")
            or duration != "once"
            or (
                access == "write"
                and capability not in ("documents.write", "documents.sync")
            )
            or (
                capability in ("documents.write", "documents.sync")
                and access != "write"
            )
            or (
                capability in ("documents.read", "documents.import")
                and access != "read"
            )
        ):
            return False

        permission = PermissionRequest(
            application=application,
            operation="capabilities.request",
            location=capability,
            folder="",
            filename=f"{resource_kind}; {access}; {duration}",
        )

        try:
            return self._authorizer(permission) is True
        except Exception:
            return False

    def provision_capability(
        self, execution, capability, resource_kind, access, duration
    ):
        """Provision session access to a selected file or its private copy."""

        if (
            execution is None
            or resource_kind != "file"
            or access not in ("read", "write")
            or (
                duration != "once"
                and not (
                    duration == "persistent"
                    and capability == "documents.sync"
                    and access == "write"
                )
            )
            or (
                access == "write"
                and capability not in ("documents.write", "documents.sync")
            )
            or (
                capability in ("documents.write", "documents.sync")
                and access != "write"
            )
            or (
                capability in ("documents.read", "documents.import")
                and access != "read"
            )
        ):
            return None

        identity = execution.identity

        allowed = (
            "abcdefghijklmnopqrstuvwxyz"
            "0123456789._-"
        )

        if (
            not isinstance(capability, str)
            or not 1 <= len(capability) <= 96
            or capability[0] not in allowed[:26]
            or any(character not in allowed for character in capability)
        ):
            return None

        permission = PermissionRequest(
            application=identity.application,
            operation="capabilities.request",
            location=capability,
            folder="",
            filename=f"{resource_kind}; {access}; {duration}",
        )

        persistent_request = duration == "persistent"

        select = getattr(
            self._authorizer,
            "select_persistent_file" if persistent_request else "select_file",
            None,
        )

        if not callable(select):
            return None

        try:
            selected = select(permission)

            if selected is None:
                return None

            remember = False

            if persistent_request:
                if (
                    not isinstance(selected, tuple)
                    or len(selected) != 2
                    or selected[1] not in ("once", "persistent")
                ):
                    return None

                selected, approved_duration = selected
                remember = approved_duration == "persistent"

            path = Path(selected)

            mount = Path(
                execution.adapter.transport.mount_point()
            )

            expected = (
                Path("/run/user") / str(os.getuid()) / "doc"
            )

            if mount != expected or not path.is_absolute():
                return None

            if capability == "documents.import":
                if path.is_relative_to(mount):
                    path = execution.adapter.original_path(
                        path.relative_to(mount)
                    )
                with selected_file(path, self._home) as (descriptor, _):
                    resource = execution.session.create_working_copy(
                        descriptor, path.name
                    )
                return str(VirtualUserSpace(identity).session_file(
                    resource.document_id, path.name
                ))

            if access == "write" and path.is_relative_to(mount):
                path = execution.adapter.original_path(path.relative_to(mount))
            if access == "read" and path.is_relative_to(mount):
                selection = open_relative_file(mount, path.relative_to(mount))
            else:
                selection = selected_file(path, self._home)

            with selection as (descriptor, parent_fd):
                authorization = FileShareAuthorization(
                    identity.application,
                    identity.session,
                    path,
                    0,
                    access,
                )

                documents = getattr(
                    execution, "provisioned_documents", None
                )

                existing = (
                    documents.get(path)
                    if capability == "documents.sync"
                    and isinstance(documents, dict)
                    else None
                )

                target = existing

                if target is None:
                    target = self.grant_file_share(
                        execution,
                        self._home,
                        path,
                        descriptor,
                        parent_fd,
                        authorization,
                        sync_on_close=(capability == "documents.sync"),
                    )

                if target is None:
                    return None

                if remember:
                    try:
                        registry = self._registry()

                        previous = registry.find(
                            identity.application,
                            "documents.sync",
                            "file",
                            str(path),
                            "write",
                        )

                        if previous is None or previous["connection_id"] is not None:
                            registry.grant(
                                identity.application,
                                "documents.sync",
                                "file",
                                str(path),
                                "write",
                            )

                    except Exception as error:
                        if existing is None:
                            execution.session.discard_document(
                                Path(target).parent.name
                            )

                        raise ResourcePermissionError(
                            "Could not record persistent document permission."
                        ) from error

                if (
                    capability == "documents.sync"
                    and isinstance(documents, dict)
                ):
                    documents[path] = Path(target)

                return str(target)

        except (
            OSError,
            ValueError,
            TypeError,
            AttributeError,
            ResourcePermissionError,
        ):
            return None

    def grant_file_share(
        self, execution, home, path,
        descriptor, parent_fd, authorization, *,
        sync_on_close=False,
    ):
        """Issue and provision an authorized resource grant."""

        if not isinstance(authorization, FileShareAuthorization):
            return None

        identity = execution.identity
        path = Path(path)

        if (
            authorization.application != identity.application
            or authorization.session != identity.session
            or authorization.path != path
        ):
            raise ResourcePermissionError(
                "File authorization does not match execution identity."
            )

        if authorization.access not in ("read", "write"):
            return None

        decision = authorization.decision

        if decision == 0:
            if authorization.access == "read":
                resource = execution.session.share_authorized_file(
                    descriptor
                )
            else:
                target = DocumentTarget.capture(home, path, descriptor, parent_fd)
                copy_options = (
                    {"sync_on_close": True} if sync_on_close else {}
                )
                resource = execution.session.create_working_copy(
                    descriptor,
                    path.name,
                    target=target,
                    **copy_options,
                )

            return VirtualUserSpace(
                identity
            ).session_file(
                resource.document_id,
                path.name,
            )

        if authorization.access == "write":
            return None

        if decision not in (3, 4, 5, 6):
            return None

        folder = decision in (5, 6)
        writable = decision in (4, 6)

        if (
            folder
            and path.parent == Path(home).resolve(strict=True)
        ):
            raise ResourcePermissionError(
                "Connecting the entire home is not allowed."
            )

        grant = ResourceGrant(
            identity.application,
            ResourceKind.DIRECTORY if folder else ResourceKind.FILE,
            AccessMode.READ_WRITE if writable else AccessMode.READ,
            GrantLifetime.PERSISTENT,
        )

        label = path.parent.name if folder else path.name

        identifier = execution.registry.connect(
            parent_fd if folder else descriptor,
            grant,
            label,
            execution.adapter,
        )

        record = next(
            row
            for row in execution.registry.list_connections(
                grant.application
            )
            if row["id"] == identifier
        )

        resource_scope = str(
            (path.parent if folder else path).absolute()
        )

        try:
            self._registry().grant(
                identity.application,
                "resources.share",
                grant.kind.value,
                resource_scope,
                grant.access.value.replace("-", "_"),
                connection_id=identifier,
            )
        except Exception as error:
            try:
                execution.registry.revoke(
                    identifier,
                    execution.adapter,
                )
            except Exception as cleanup_error:
                raise ResourcePermissionError(
                    "Permission recording failed and resource rollback failed."
                ) from cleanup_error

            raise ResourcePermissionError(
                "Could not record persistent resource permission."
            ) from error

        target = (
            VirtualUserSpace(identity).CONNECTIONS
            / record["document_id"]
            / label
        )

        if folder:
            target /= path.name

        return target
