"""User Space document operations."""

import fcntl
import os
import stat
import uuid
from contextlib import contextmanager
from pathlib import Path


def component(value):
    if (
        not isinstance(value, str)
        or not value
        or value.startswith(".")
        or "/" in value
        or any(ord(c) < 32 for c in value)
    ):
        raise ValueError("Invalid document path component.")

    return value


class Documents:

    def __init__(self, home):
        self.root = Path(home) / "Documents"

    @contextmanager
    def directory(self, folder=""):
        if not isinstance(folder, str):
            raise ValueError("Invalid directory.")

        parts = (
            [component(part) for part in folder.split("/")]
            if folder else []
        )

        flags = (
            os.O_RDONLY
            | os.O_DIRECTORY
            | os.O_NOFOLLOW
            | os.O_CLOEXEC
        )

        fd = os.open(self.root, flags)

        try:
            for part in parts:
                child = os.open(part, flags, dir_fd=fd)
                os.close(fd)
                fd = child

            yield fd
        finally:
            os.close(fd)

    def folders(self, folder=""):
        result = []

        with self.directory(folder) as fd:
            for name in os.listdir(fd):
                try:
                    component(name)

                    info = os.stat(
                        name,
                        dir_fd=fd,
                        follow_symlinks=False
                    )

                    if stat.S_ISDIR(info.st_mode):
                        result.append(name)

                except (ValueError, OSError):
                    continue

        return {
            "location": "Documents",
            "folder": folder,
            "directories": sorted(result)
        }

    def files(self, folder=""):
        result = []

        with self.directory(folder) as fd:
            for name in os.listdir(fd):
                try:
                    component(name)

                    information = os.stat(
                        name,
                        dir_fd=fd,
                        follow_symlinks=False
                    )

                    if stat.S_ISREG(information.st_mode):
                        result.append(name)

                except (ValueError, OSError):
                    continue

        return {
            "location": "Documents",
            "folder": folder,
            "files": sorted(result)
        }

    def import_text(self, folder, filename):
        component(filename)

        limit = 16 * 1024 * 1024

        with self.directory(folder) as directory:

            # Identify the file without opening it
            # for reading or following a symlink.
            identity = os.open(
                filename,
                os.O_PATH
                | os.O_NOFOLLOW
                | os.O_CLOEXEC,
                dir_fd=directory
            )

            try:
                information = os.fstat(identity)

                if not stat.S_ISREG(information.st_mode):
                    raise ValueError(
                        "Document is not a regular file."
                    )

                if information.st_size > limit:
                    raise ValueError(
                        "Document exceeds 16 MiB."
                    )

                # Reopen precisely the validated file,
                # rather than resolving its name again.
                source = os.open(
                    f"/proc/self/fd/{identity}",
                    os.O_RDONLY
                    | os.O_NONBLOCK
                    | os.O_CLOEXEC
                )

                with os.fdopen(source, "rb") as stream:
                    data = stream.read(limit + 1)

            finally:
                os.close(identity)

        if len(data) > limit:
            raise ValueError(
                "Document exceeds 16 MiB."
            )

        text = data.decode("utf-8", errors="strict")

        return {
            "location": "Documents",
            "folder": folder,
            "filename": filename,
            "bytes_read": len(data),
            "text": text
        }

    def export_text(self, folder, filename, text):
        component(filename)

        if not isinstance(text, str):
            raise ValueError("Document content must be text.")

        data = text.encode("utf-8")

        if len(data) > 16 * 1024 * 1024:
            raise ValueError("Document exceeds 16 MiB.")

        with self.directory(folder) as fd:
            temporary = ".nord-export-" + uuid.uuid4().hex

            output = os.open(
                temporary,
                os.O_WRONLY
                | os.O_CREAT
                | os.O_EXCL
                | os.O_NOFOLLOW
                | os.O_CLOEXEC,
                0o600,
                dir_fd=fd
            )

            try:
                with os.fdopen(output, "wb") as stream:
                    stream.write(data)
                    stream.flush()
                    os.fsync(stream.fileno())

                os.link(
                    temporary,
                    filename,
                    src_dir_fd=fd,
                    dst_dir_fd=fd,
                    follow_symlinks=False
                )

            finally:
                os.unlink(temporary, dir_fd=fd)

            os.fsync(fd)

        return {
            "location": "Documents",
            "folder": folder,
            "filename": filename,
            "bytes_written": len(data)
        }

    def delete_file(
        self, folder, filename, authorize, *, before_unlink=None
    ):
        """Delete one explicitly authorized regular document."""

        component(filename)

        def version(info):
            return (
                info.st_dev,
                info.st_ino,
                info.st_mode,
                info.st_uid,
                info.st_gid,
                info.st_nlink,
                info.st_size,
                info.st_mtime_ns,
                info.st_ctime_ns,
            )

        with self.directory(folder) as directory:
            parent = os.fstat(directory)

            identity = os.open(
                filename,
                os.O_PATH | os.O_NOFOLLOW | os.O_CLOEXEC,
                dir_fd=directory,
            )

            try:
                initial = os.fstat(identity)

                if not stat.S_ISREG(initial.st_mode):
                    raise ValueError(
                        "Only regular documents can be deleted."
                    )

                if authorize() is not True:
                    return None

                # Reopen the authorized directory after the prompt
                # to detect replacement or relocation.
                with self.directory(folder) as current_directory:
                    try:
                        fcntl.flock(
                            current_directory,
                            fcntl.LOCK_EX | fcntl.LOCK_NB,
                        )
                    except BlockingIOError as error:
                        raise ValueError(
                            "Another document operation is in progress. Try again."
                        ) from error

                    current_parent = os.fstat(current_directory)

                    if (
                        current_parent.st_dev,
                        current_parent.st_ino,
                    ) != (parent.st_dev, parent.st_ino):
                        raise ValueError(
                            "The document directory changed."
                        )

                    current = os.stat(
                        filename,
                        dir_fd=current_directory,
                        follow_symlinks=False,
                    )

                    if version(current) != version(initial):
                        raise ValueError(
                            "The document changed during authorization."
                        )

                    if before_unlink is not None:
                        before_unlink()

                        # Registry updates may take time. Verify the
                        # document again before performing deletion.
                        current = os.stat(
                            filename,
                            dir_fd=current_directory,
                            follow_symlinks=False,
                        )

                        if version(current) != version(initial):
                            raise ValueError(
                                "The document changed before deletion."
                            )

                    os.unlink(
                        filename,
                        dir_fd=current_directory,
                    )

                    os.fsync(current_directory)

            finally:
                os.close(identity)

        return {
            "location": "Documents",
            "folder": folder,
            "filename": filename,
            "deleted": True,
        }
