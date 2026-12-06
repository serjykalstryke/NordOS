"""Opt-in live NordOS resource portal integration test."""

import errno
import os
import select
import subprocess
import tempfile
import uuid

from pathlib import Path

from nord_user_api.resource_grants import (
    AccessMode,
    GrantLifetime,
    ResourceKind,
    ResourceGrant,
)

from nord_user_api.document_portal import (
    DocumentPortalAdapter,
)

from nord_kernel_api.adapters.linux_resources import (
    resource_arguments,
)


def expect_denied(path, mode=os.O_RDONLY):
    try:
        descriptor = os.open(path, mode)
    except OSError as error:
        assert error.errno in (
            errno.EACCES, errno.EPERM,
            errno.ENOENT, errno.EROFS
        ), error
        return

    os.close(descriptor)
    raise RuntimeError(f"Unauthorized access: {path}")


def main():
    assert os.geteuid() != 0

    adapter = DocumentPortalAdapter()

    nonce = uuid.uuid4().hex

    application = f"nord.resource-test.{nonce}"
    other = f"nord.resource-other.{nonce}"

    session_a = uuid.uuid4()
    session_b = uuid.uuid4()

    exports = []

    def export(path, grant):
        flags = (
            os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK
        )

        if grant.kind == ResourceKind.DIRECTORY:
            flags |= os.O_RDONLY | os.O_DIRECTORY
        elif grant.access == AccessMode.READ_WRITE:
            flags |= os.O_RDWR
        else:
            flags |= os.O_RDONLY

        descriptor = os.open(path, flags)

        try:
            resource = adapter.export(descriptor, grant)
        finally:
            os.close(descriptor)

        exports.append(resource)

        return (
            resource,
            adapter.view(grant)
            / resource.document_id
            / path.name
        )

    def revoke(resource):
        adapter.revoke(resource)
        exports.remove(resource)

    with tempfile.TemporaryDirectory(
        prefix=".nord-resource-test-",
        dir=Path.home()
    ) as temporary:

        root = Path(temporary)

        readonly = root / "ReadOnly.txt"
        writable = root / "Writable.txt"
        private = root / "Private.txt"

        readonly.write_text("Read-only document.")
        writable.write_text("Original content.")
        private.write_text("Private content.")

        folder = root / "SharedFolder"
        folder.mkdir()

        (folder / "Existing.txt").write_text(
            "Connected folder content."
        )

        persistent_read = ResourceGrant(
            application,
            ResourceKind.FILE,
            AccessMode.READ,
            GrantLifetime.PERSISTENT
        )

        persistent_write = ResourceGrant(
            application,
            ResourceKind.FILE,
            AccessMode.READ_WRITE,
            GrantLifetime.PERSISTENT
        )

        persistent_folder = ResourceGrant(
            application,
            ResourceKind.DIRECTORY,
            AccessMode.READ_WRITE,
            GrantLifetime.PERSISTENT
        )

        temporary_a = ResourceGrant(
            application,
            ResourceKind.FILE,
            AccessMode.READ,
            GrantLifetime.SESSION,
            session_a
        )

        temporary_b = ResourceGrant(
            application,
            ResourceKind.FILE,
            AccessMode.READ,
            GrantLifetime.SESSION,
            session_b
        )

        other_application = ResourceGrant(
            other,
            ResourceKind.FILE,
            AccessMode.READ,
            GrantLifetime.PERSISTENT
        )

        try:
            print("=== PERSISTENT READ-ONLY CONNECTION ===")

            read_resource, read_path = export(
                readonly, persistent_read
            )

            assert read_path.read_text() == (
                "Read-only document."
            )

            expect_denied(read_path, os.O_WRONLY)

            print("Persistent read-only access passed.")

            print("=== PERSISTENT READ/WRITE CONNECTION ===")

            write_resource, write_path = export(
                writable, persistent_write
            )

            write_path.write_text("Updated through connection.")

            assert writable.read_text() == (
                "Updated through connection."
            )

            print("Persistent write access passed.")

            print("=== PERSISTENT FOLDER CONNECTION ===")

            folder_resource, folder_path = export(
                folder, persistent_folder
            )

            assert (
                folder_path / "Existing.txt"
            ).read_text() == "Connected folder content."

            (folder_path / "Created.txt").write_text(
                "Created through connection."
            )

            assert (
                folder / "Created.txt"
            ).read_text() == "Created through connection."

            expect_denied(folder_path / "../Private.txt")
            expect_denied(read_path.parent / "Private.txt")

            print("Folder access and creation passed.")

            print("=== APPLICATION AND SESSION SEPARATION ===")

            session_resource, session_path = export(
                readonly, temporary_a
            )

            second_resource, second_path = export(
                writable, temporary_b
            )

            other_resource, other_path = export(
                private, other_application
            )

            assert session_path.read_text() == (
                "Read-only document."
            )

            assert other_path.read_text() == "Private content."

            expect_denied(
                adapter.view(temporary_b)
                / session_resource.document_id
                / readonly.name
            )

            expect_denied(
                adapter.view(temporary_a)
                / second_resource.document_id
                / writable.name
            )

            expect_denied(
                adapter.view(other_application)
                / read_resource.document_id
                / readonly.name
            )

            print("Cross-application and cross-session isolation passed.")

            print("=== LIVE SANDBOX REVOCATION ===", flush=True)

            probe = r'''
import errno
import os
import sys

from pathlib import Path

path = (
    Path("/run/nord/user-space/Session")
    / sys.argv[1]
    / sys.argv[2]
)

assert not Path(sys.argv[3]).exists(), (
    "Original host document is unexpectedly visible."
)

assert path.read_text() == "Read-only document."

print("READY", flush=True)

# Wait until the host revokes this grant.
assert sys.stdin.readline().strip() == "revoked"

try:
    descriptor = os.open(path, os.O_RDONLY)
except OSError as error:
    assert error.errno in (
        errno.EACCES, errno.EPERM, errno.ENOENT
    ), error
else:
    os.close(descriptor)
    raise RuntimeError("Revoked document remains accessible.")

print("Running sandbox correctly rejected revoked access.")
'''

            process = subprocess.Popen([
                "/usr/bin/bwrap",
                "--unshare-user",
                "--disable-userns",
                "--unshare-pid",
                "--unshare-net",
                "--unshare-ipc",
                "--unshare-uts",
                "--die-with-parent",
                "--new-session",
                "--cap-drop", "ALL",
                "--clearenv",
                "--ro-bind", "/usr", "/usr",
                "--symlink", "usr/bin", "/bin",
                "--symlink", "usr/lib", "/lib",
                "--symlink", "usr/lib64", "/lib64",
                "--proc", "/proc",
                "--dev", "/dev",
                "--tmpfs", "/tmp",
                *resource_arguments((
                    persistent_read.isolation_identity,
                    temporary_a.isolation_identity,
                )),
                "--remount-ro", "/",
                "--chdir", "/",
                "--",
                "/usr/bin/python3", "-I", "-c", probe,
                session_resource.document_id,
                readonly.name,
                str(readonly),
            ],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                text=True
            )

            try:
                ready, _, _ = select.select(
                    [process.stdout], [], [], 20
                )

                assert ready, "Sandbox readiness timed out."

                assert process.stdout.readline().strip() == "READY"

                revoke(session_resource)

                output, _ = process.communicate(
                    "revoked\n", timeout=20
                )

                print(output, end="")

                assert process.returncode == 0

            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait()

            print("=== VERIFY UNRELATED GRANTS PRESERVED ===")

            assert read_path.read_text() == (
                "Read-only document."
            )

            assert second_path.read_text() == (
                "Updated through connection."
            )

            assert other_path.read_text() == "Private content."

            print("Unrelated grants preserved.")

            print("=== REVOKE PERSISTENT FOLDER CONNECTION ===")

            revoke(folder_resource)

            expect_denied(folder_path / "Existing.txt")

            assert (folder / "Created.txt").exists()

            print("Folder connection revoked.")
            print("Original resources preserved.")

        finally:
            failures = []

            for resource in reversed(exports):
                try:
                    adapter.revoke(resource)
                except Exception as error:
                    failures.append(str(error))

            if failures:
                raise RuntimeError(
                    "Portal cleanup failed: "
                    + "; ".join(failures)
                )

            print("Temporary test grants removed.")

    print("=== LIVE RESOURCE ADAPTER VERIFIED ===")


if __name__ == "__main__":
    main()
