"""Host-side management of temporary execution resource grants."""

import os
import stat
import tempfile

from pathlib import Path
from threading import RLock

from .document_writeback import copy_document, file_version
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
        self._working_copies = []
        self._document_targets = {}
        self._working_copy_directory = None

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

    @staticmethod
    def _portal_visible_temp_directory():
        """Find a shared, user-private-session-compatible temp location."""

        runtime_dir = os.environ.get("XDG_RUNTIME_DIR")

        if runtime_dir:
            try:
                info = os.stat(runtime_dir)

                if (
                    stat.S_ISDIR(info.st_mode)
                    and info.st_uid == os.geteuid()
                    and (stat.S_IMODE(info.st_mode) & 0o077) == 0
                    and os.access(
                        runtime_dir,
                        os.W_OK | os.X_OK,
                    )
                ):
                    return runtime_dir

            except OSError:
                pass

        # /var/tmp is outside the isolated /tmp mount.
        shared_tmp = "/var/tmp"

        try:
            info = os.stat(shared_tmp)
        except OSError as error:
            raise ResourcePermissionError(
                "No portal-visible temporary directory is available."
            ) from error

        if (
            not stat.S_ISDIR(info.st_mode)
            or not (info.st_mode & stat.S_ISVTX)
            or not os.access(shared_tmp, os.W_OK | os.X_OK)
        ):
            raise ResourcePermissionError(
                "No secure shared temporary directory is available."
            )

        return shared_tmp

    def create_working_copy(self, descriptor, filename=None, *, target=None, sync_on_close=False):
        """Export a private writable copy of an authorized regular file."""

        with self._lock:
            if self._closed:
                raise ResourcePermissionError(
                    "Resource session has ended."
                )

            if (
                type(sync_on_close) is not bool
                or (sync_on_close and target is None)
            ):
                raise ResourcePermissionError(
                    "Document synchronization requires an authorized User Space target."
                )

            grant = self.identity.temporary_working_copy_grant()
            grant.validate_descriptor(descriptor)

            if filename is None:
                filename = "working-copy"

            if (
                not isinstance(filename, str)
                or not filename
                or filename in (".", "..")
                or os.path.basename(filename) != filename
                or chr(0) in filename
            ):
                raise ResourcePermissionError(
                    "Invalid working-copy filename."
                )

            before = os.fstat(descriptor)
            if target is not None and file_version(before) != target.version:
                raise ResourcePermissionError("Selected document changed before copying.")

            if self._working_copy_directory is None:
                self._working_copy_directory = (
                    tempfile.TemporaryDirectory(
                        prefix="nord-working-copy-",
                        dir=self._portal_visible_temp_directory(),
                    )
                )

            # Give every working copy a unique private directory while
            # preserving the original document's basename.
            copy_directory = tempfile.mkdtemp(
                prefix="document-",
                dir=self._working_copy_directory.name,
            )
            copy_path = os.path.join(copy_directory, filename)
            working_copy = None

            try:
                working_copy = open(copy_path, "x+b")
                os.chmod(copy_path, 0o600)
                copy_document(
                    descriptor, working_copy, before,
                    "Selected document changed during copying.",
                )

                working_copy.flush()
                working_copy.seek(0)

                # Retain ownership before export so incomplete portal
                # operations can still be cleaned up with this session.
                self._working_copies.append(working_copy)

                resource = self.adapter.export(
                    working_copy.fileno(),
                    grant,
                )

                if resource.grant != grant:
                    raise ResourcePermissionError(
                        "Unexpected working-copy grant identity."
                    )

                if target is not None:
                    self._document_targets[resource.document_id] = {
                        "target": target,
                        "path": copy_path,
                        "working_copy": working_copy,
                        "sync_on_close": sync_on_close,
                        "synced_version": file_version(
                            os.fstat(working_copy.fileno())
                        ),
                    }
                return resource

            except Exception:
                if working_copy not in self._working_copies:
                    if working_copy is not None:
                        working_copy.close()

                    try:
                        os.unlink(copy_path)
                    except OSError:
                        pass

                    try:
                        os.rmdir(copy_directory)
                    except OSError:
                        pass

                raise

    @staticmethod
    def _working_copy_version(record):
        working_copy = record["working_copy"]

        try:
            working_copy.flush()
            os.fsync(working_copy.fileno())

            descriptor_info = os.fstat(working_copy.fileno())
            path_info = os.stat(
                record["path"], follow_symlinks=False
            )
        except OSError as error:
            raise ResourcePermissionError(
                "The session working copy is unavailable."
            ) from error

        if (
            not stat.S_ISREG(path_info.st_mode)
            or (
                path_info.st_dev,
                path_info.st_ino,
            ) != (
                descriptor_info.st_dev,
                descriptor_info.st_ino,
            )
        ):
            raise ResourcePermissionError(
                "The session working copy was replaced or removed."
            )

        return file_version(path_info)

    @staticmethod
    def _preserve_recovery_copy(record):
        target = record["target"]
        recovery_directory = (
            Path(target.home)
            / ".local" / "share" / "nordos" / "recovery"
        )

        try:
            recovery_directory.mkdir(
                parents=True, exist_ok=True, mode=0o700
            )

            directory_info = os.lstat(recovery_directory)

            if (
                not stat.S_ISDIR(directory_info.st_mode)
                or directory_info.st_uid != os.geteuid()
            ):
                raise ResourcePermissionError(
                    "The document recovery directory is not secure."
                )

            os.chmod(recovery_directory, 0o700)

            descriptor, recovery_path = tempfile.mkstemp(
                prefix=f"{Path(target.path).name}.conflict-",
                suffix=".recovery",
                dir=recovery_directory,
            )

            try:
                source = record["working_copy"].fileno()
                initial = os.fstat(source)

                with os.fdopen(descriptor, "wb") as output:
                    descriptor = -1

                    if not stat.S_ISREG(initial.st_mode):
                        raise ResourcePermissionError(
                            "The recovery source is not a regular file."
                        )

                    copy_document(
                        source,
                        output,
                        initial,
                        "The working copy changed during recovery.",
                    )

                    output.flush()
                    os.fchmod(output.fileno(), 0o600)
                    os.fsync(output.fileno())

                directory_fd = os.open(
                    recovery_directory,
                    os.O_RDONLY | os.O_DIRECTORY
                    | os.O_NOFOLLOW | os.O_CLOEXEC,
                )
                try:
                    os.fsync(directory_fd)
                finally:
                    os.close(directory_fd)

                return Path(recovery_path)

            except Exception:
                if descriptor >= 0:
                    os.close(descriptor)
                try:
                    os.unlink(recovery_path)
                except OSError:
                    pass
                raise

        except (OSError, ResourcePermissionError) as error:
            raise ResourcePermissionError(
                "Could not preserve the conflicting working copy for recovery."
            ) from error

    def discard_document(self, document_id):
        """Revoke an uncommitted working copy without writeback."""
        with self._lock:
            if self._closed or document_id not in self._document_targets:
                raise ResourcePermissionError(
                    "No writable document in this session."
                )

            record = self._document_targets[document_id]
            self.adapter.revoke_connection(self.grant, document_id)

            del self._document_targets[document_id]

            working_copy = record["working_copy"]
            working_copy.close()
            self._working_copies.remove(working_copy)

            path = Path(record["path"])
            path.unlink(missing_ok=True)
            path.parent.rmdir()

    def commit_document(self, document_id):
        """Save a working copy belonging to this execution."""
        with self._lock:
            if self._closed or document_id not in self._document_targets:
                raise ResourcePermissionError("No writable document in this session.")

            record = self._document_targets[document_id]
            record["target"].commit(record["path"])
            record["synced_version"] = self._working_copy_version(record)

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

            sync_failures = []
            recovery_failures = []

            # The application has exited and its portal grants are revoked.
            # Synchronize only documents explicitly authorized for documents.sync.
            for document_id, record in tuple(self._document_targets.items()):
                if not record["sync_on_close"]:
                    continue

                try:
                    current_version = self._working_copy_version(record)

                    if current_version == record["synced_version"]:
                        continue

                    record["target"].commit(record["path"])
                    record["synced_version"] = (
                        self._working_copy_version(record)
                    )

                except (OSError, ResourcePermissionError) as error:
                    try:
                        recovery = self._preserve_recovery_copy(record)
                    except ResourcePermissionError as recovery_error:
                        recovery_failures.append(
                            f"{record['target'].path.name}: {error}; "
                            f"recovery failed: {recovery_error}; "
                            f"working copy remains at {record['path']}"
                        )
                    else:
                        sync_failures.append(
                            f"{record['target'].path.name}: {error}; "
                            f"recovery copy preserved at {recovery}"
                        )

            # Do not destroy working copies if recovery itself failed.
            if recovery_failures:
                raise ResourcePermissionError(
                    "Document recovery incomplete; "
                    + "; ".join(recovery_failures)
                )

            # Revoke portal access before closing backing descriptors.
            for working_copy in self._working_copies:
                working_copy.close()

            self._working_copies.clear()
            self._document_targets.clear()

            if self._working_copy_directory is not None:
                self._working_copy_directory.cleanup()
                self._working_copy_directory = None

            if sync_failures:
                raise ResourcePermissionError(
                    "Document synchronization failed; "
                    + "; ".join(sync_failures)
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
