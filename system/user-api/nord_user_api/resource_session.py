"""Host-side management of temporary execution resource grants."""

import os
import stat
import tempfile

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
        self._working_copies = []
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

    def create_working_copy(self, descriptor, filename=None):
        """Export a private writable copy of an authorized regular file."""

        with self._lock:
            if self._closed:
                raise ResourcePermissionError(
                    "Resource session has ended."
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
                offset = 0

                while offset < before.st_size:
                    chunk = os.pread(
                        descriptor,
                        min(1024 * 1024, before.st_size - offset),
                        offset,
                    )

                    if not chunk:
                        raise ResourcePermissionError(
                            "Selected document changed during copying."
                        )

                    remaining = memoryview(chunk)

                    while remaining:
                        written = working_copy.write(remaining)

                        if not written:
                            raise OSError(
                                "Could not write the working copy."
                            )

                        remaining = remaining[written:]

                    offset += len(chunk)

                after = os.fstat(descriptor)

                before_signature = (
                    before.st_dev,
                    before.st_ino,
                    before.st_size,
                    before.st_mtime_ns,
                    before.st_ctime_ns,
                )
                after_signature = (
                    after.st_dev,
                    after.st_ino,
                    after.st_size,
                    after.st_mtime_ns,
                    after.st_ctime_ns,
                )

                if before_signature != after_signature:
                    raise ResourcePermissionError(
                        "Selected document changed during copying."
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

            # Revoke portal access before closing backing descriptors.
            for working_copy in self._working_copies:
                working_copy.close()

            self._working_copies.clear()

            if self._working_copy_directory is not None:
                self._working_copy_directory.cleanup()
                self._working_copy_directory = None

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
