"""User Space document operations."""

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
