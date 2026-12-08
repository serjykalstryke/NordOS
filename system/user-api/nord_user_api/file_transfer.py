"""Mediated file drops into isolated graphical executions."""

import array
import re
import shutil
import os
import select
import socket
import stat
import sys
import threading
import time

from contextlib import ExitStack, contextmanager
from pathlib import Path
from urllib.parse import unquote_to_bytes, urlsplit

from .resource_grants import ResourcePermissionError


LIMIT = 16384


def parse_file_uri(payload):
    lines = [
        line.strip()
        for line in payload.decode("utf-8").splitlines()
        if line.strip() and not line.startswith("#")
    ]

    if len(lines) != 1:
        raise ResourcePermissionError(
            "Exactly one file must be selected."
        )

    uri = urlsplit(lines[0])

    if (
        uri.scheme != "file"
        or uri.netloc not in ("", "localhost")
        or uri.query
        or uri.fragment
    ):
        raise ResourcePermissionError(
            "Only local files may be shared."
        )

    decoded = os.fsdecode(
        unquote_to_bytes(uri.path)
    )

    if any(ord(char) < 32 or ord(char) == 127
           for char in decoded):
        raise ResourcePermissionError(
            "Invalid resource name."
        )

    path = Path(decoded)

    if not path.is_absolute() or ".." in path.parts:
        raise ResourcePermissionError(
            "Invalid resource location."
        )

    return path


def parse_file_uris(payload):
    """Validate a bounded collection of local resource URIs."""

    lines = [
        line.strip()
        for line in payload.decode("utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]

    if not 1 <= len(lines) <= 16:
        raise ResourcePermissionError(
            "Select between one and sixteen files."
        )

    paths = [
        parse_file_uri(line.encode("utf-8"))
        for line in lines
    ]

    if len(set(paths)) != len(paths):
        raise ResourcePermissionError(
            "Duplicate file selection."
        )

    return paths


@contextmanager
def selected_file(path, home):
    """Open a regular personal file without following symlinks."""

    home = Path(home).resolve(strict=True)

    try:
        relative = path.relative_to(home)
    except ValueError as error:
        alias = Path("/home") / home.name

        try:
            if alias.resolve(strict=True) != home:
                raise ValueError("Invalid home alias")

            relative = path.relative_to(alias)

        except (OSError, ValueError):
            raise ResourcePermissionError(
                "File is outside User Space."
            ) from error

    if any(part.startswith(".") for part in relative.parts):
        raise ResourcePermissionError(
            "Private application storage is not shareable."
        )

    with open_relative_file(home, relative) as opened:
        yield opened


@contextmanager
def open_relative_file(root, relative):
    """Open a regular file beneath a trusted root without following symlinks."""

    if not relative.parts or relative.is_absolute() or ".." in relative.parts:
        raise ResourcePermissionError(
            "A file must be selected."
        )

    flags = (
        os.O_RDONLY | os.O_DIRECTORY
        | os.O_NOFOLLOW | os.O_CLOEXEC
    )

    directory = os.open(root, flags)

    try:
        for component in relative.parts[:-1]:
            next_fd = os.open(
                component, flags, dir_fd=directory
            )

            os.close(directory)
            directory = next_fd

        descriptor = os.open(
            relative.name,
            os.O_RDONLY | os.O_NOFOLLOW
            | os.O_CLOEXEC | os.O_NONBLOCK,
            dir_fd=directory
        )

        try:
            if not stat.S_ISREG(
                os.fstat(descriptor).st_mode
            ):
                raise ResourcePermissionError(
                    "Only regular files may be shared."
                )

            yield descriptor, directory

        finally:
            os.close(descriptor)

    finally:
        os.close(directory)


@contextmanager
def open_relative_directory(root, relative):
    """Open a directory beneath a trusted root without following symlinks."""

    relative = Path(relative)

    if (
        not relative.parts
        or relative.is_absolute()
        or ".." in relative.parts
    ):
        raise ResourcePermissionError(
            "A directory must be selected."
        )

    flags = (
        os.O_RDONLY | os.O_DIRECTORY
        | os.O_NOFOLLOW | os.O_CLOEXEC
    )

    directory = os.open(root, flags)

    try:
        for component in relative.parts:
            next_fd = os.open(
                component, flags, dir_fd=directory
            )
            os.close(directory)
            directory = next_fd

        yield directory

    finally:
        os.close(directory)


@contextmanager
def selected_drop_resource(path, home):
    """Open a personal resource without traversing symbolic links."""

    home = Path(home).resolve(strict=True)
    path = Path(path)

    if (
        not path.is_absolute()
        or not path.is_relative_to(home)
        or path == home
        or ".." in path.parts
    ):
        raise ResourcePermissionError(
            "Invalid User Space drop location."
        )

    relative = path.relative_to(home)

    if any(part.startswith(".") for part in relative.parts):
        raise ResourcePermissionError(
            "Private application storage is not shareable."
        )

    flags = (
        os.O_RDONLY | os.O_DIRECTORY
        | os.O_NOFOLLOW | os.O_CLOEXEC
    )

    parent = os.open(home, flags)

    try:
        for component in relative.parts[:-1]:
            child = os.open(component, flags, dir_fd=parent)
            os.close(parent)
            parent = child

        descriptor = os.open(
            relative.name,
            os.O_RDONLY | os.O_NOFOLLOW
            | os.O_CLOEXEC | os.O_NONBLOCK,
            dir_fd=parent,
        )

        try:
            mode = os.fstat(descriptor).st_mode

            if not (
                stat.S_ISREG(mode) or stat.S_ISDIR(mode)
            ):
                raise ResourcePermissionError(
                    "Only files and directories may be dropped."
                )

            yield descriptor, parent

        finally:
            os.close(descriptor)

    finally:
        os.close(parent)


class FileTransferWorker:

    def __init__(self, execution, connection, home):
        self.execution = execution
        self.connection = connection.control
        self.home = Path(home).resolve(strict=True)
        self.stopped = threading.Event()
        self.drop_directory = connection.endpoint.parent / "drops"
        self.transfers = {}
        self.pending_recipients = {}

    def read_payload(self, descriptor):
        deadline = time.monotonic() + 10
        result = bytearray()

        os.set_blocking(descriptor, False)

        while not self.stopped.is_set():

            if time.monotonic() >= deadline:
                raise TimeoutError("File transfer timed out.")

            ready, _, _ = select.select(
                [descriptor], [], [], 0.2
            )

            if not ready:
                continue

            try:
                chunk = os.read(descriptor, 4096)
            except BlockingIOError:
                continue

            if not chunk:
                return bytes(result)

            result.extend(chunk)

            if len(result) > LIMIT:
                raise ResourcePermissionError(
                    "File transfer is too large."
                )

        raise ResourcePermissionError(
            "Execution has ended."
        )

    def authorize(self, path):
        manager = self.execution.permission_manager

        if manager is None:
            return None

        return manager.authorize_file_share(
            self.execution.identity,
            path,
        )


    def grant(self, path, descriptor, parent_fd, authorization):
        manager = self.execution.permission_manager

        if manager is None:
            return None

        return manager.grant_file_share(
            self.execution,
            self.home,
            path,
            descriptor,
            parent_fd,
            authorization,
        )

    def prepare(self, token, descriptor):
        if (
            not re.fullmatch(r"[0-9]{1,20}", token)
            or token in self.transfers
            or len(self.transfers) >= 512
        ):
            raise ResourcePermissionError(
                "Invalid or excessive drop requests."
            )

        paths = parse_file_uris(self.read_payload(descriptor))
        normalized = []

        for path in paths:
            if not path.is_relative_to(self.home):
                alias = Path("/home") / self.home.name

                if alias.resolve(strict=True) != self.home:
                    raise ResourcePermissionError("Invalid home alias.")

                path = self.home / path.relative_to(alias)

            normalized.append(path)

        if len(set(normalized)) != len(normalized):
            raise ResourcePermissionError(
                "Duplicate resource selection."
            )

        selection = ExitStack()
        directory = self.drop_directory / token
        created = False

        try:
            directory.mkdir(mode=0o700)
            created = True
            items = []

            for index, path in enumerate(normalized):
                selected = selection.enter_context(
                    selected_drop_resource(path, self.home)
                )

                parent = directory

                if len(normalized) > 1:
                    parent = directory / str(index)
                    parent.mkdir(mode=0o700)

                placeholder = parent / path.name
                placeholder.touch(mode=0o400, exist_ok=False)

                items.append({
                    "path": path,
                    "selected": selected,
                    "directory": stat.S_ISDIR(
                        os.fstat(selected[0]).st_mode
                    ),
                    "placeholder": placeholder,
                })

            self.transfers[token] = {
                "items": items,
                "directory": directory,
                "selection": selection,
                "committed": False,

                # Preserve the single-resource transfer contract.
                "path": items[0]["path"],
                "selected": items[0]["selected"],
                "placeholder": items[0]["placeholder"],
            }

        except Exception:
            selection.close()

            if created:
                shutil.rmtree(directory)

            raise

    def write_payload(self, descriptor, payload):
        os.set_blocking(descriptor, False)

        deadline = time.monotonic() + 5

        while payload and not self.stopped.is_set():
            if time.monotonic() >= deadline:
                raise TimeoutError("File recipient timed out.")

            _, ready, _ = select.select(
                [], [descriptor], [], 0.2
            )

            if ready:
                try:
                    written = os.write(descriptor, payload)
                except BlockingIOError:
                    continue

                payload = payload[written:]


    def deliver_authorized_uri(self, token, descriptor):
        record = self.transfers[token]

        if not record["committed"]:
            raise ResourcePermissionError(
                "Drop has not been authorized."
            )

        payload = "".join(
            target.as_uri() + "\r\n"
            for target in record["targets"]
        ).encode("ascii")

        self.write_payload(descriptor, payload)

    def send_uri(self, token, descriptor):
        record = self.transfers[token]

        if record["committed"]:
            self.deliver_authorized_uri(token, descriptor)
            return

        recipients = self.pending_recipients.setdefault(
            token, []
        )

        if len(recipients) >= 8:
            raise ResourcePermissionError(
                "Too many pending URI requests."
            )

        recipients.append(os.dup(descriptor))

    def close_pending_recipients(self, token):
        for descriptor in self.pending_recipients.pop(token, []):
            os.close(descriptor)

    def authorize_and_publish(self, token, acknowledgement):
        record = self.transfers[token]

        if record["committed"]:
            return False

        poller = select.poll()
        poller.register(
            acknowledgement,
            select.POLLERR | select.POLLHUP,
        )

        def cancelled():
            return self.stopped.is_set() or bool(poller.poll(0))

        targets = []
        authorizations = []

        try:
            if cancelled():
                return False

            # Complete authorization before exporting resources.
            for item in record["items"]:
                if item["directory"]:
                    manager = self.execution.permission_manager

                    authorization = (
                        manager.authorize_file_share(
                            self.execution.identity,
                            item["path"],
                            directory=True,
                        )
                        if manager is not None else None
                    )
                else:
                    authorization = self.authorize(item["path"])

                if authorization is None or cancelled():
                    return False

                authorizations.append(authorization)

            for item, authorization in zip(
                record["items"], authorizations
            ):
                descriptor, parent_fd = item["selected"]

                if item["directory"]:
                    target = (
                        self.execution.permission_manager
                        .grant_directory_drop(
                            self.execution,
                            item["path"],
                            descriptor,
                            authorization,
                        )
                    )
                else:
                    target = self.grant(
                        item["path"],
                        descriptor,
                        parent_fd,
                        authorization,
                    )

                if target is None:
                    return False

                target = Path(target)

                if (
                    target.parent.parent !=
                        Path("/run/nord/user-space/Session")
                    or ".." in target.parts
                    or target.name != item["path"].name
                ):
                    raise ResourcePermissionError(
                        "Drop target is outside Virtual User Space."
                    )

                targets.append(target)

                if cancelled():
                    return False

            # Publish only after all copies have been provisioned.
            for index, (item, target) in enumerate(
                zip(record["items"], targets)
            ):
                placeholder = item["placeholder"]

                temporary = record["directory"] / (
                    ".authorized-" + str(index)
                )

                os.symlink(str(target), temporary)
                os.replace(temporary, placeholder)

            if cancelled():
                return False

            record["selection"].close()
            record["selection"] = None
            record["targets"] = tuple(targets)
            record["committed"] = True

            return True

        finally:
            if not record["committed"]:
                try:
                    for target in targets:
                        self.execution.session.withdraw_unpublished_drop(
                            target.parent.name
                        )
                finally:
                    self.cancel(token)

    def commit(self, token, acknowledgement):
        try:
            allowed = self.authorize_and_publish(
                token, acknowledgement
            )

            if not allowed:
                return False

            for descriptor in self.pending_recipients.get(
                token, []
            ):
                self.deliver_authorized_uri(
                    token, descriptor
                )

        finally:
            self.close_pending_recipients(token)

        # Developer Preview compatibility interval.
        # Allow asynchronous Wayland clients to process
        # the authorized URI before delivering the drop.
        if self.stopped.wait(0.75):
            return False

        return True

    def cancel(self, token):
        self.close_pending_recipients(token)

        record = self.transfers.get(token)

        if record is None or record["committed"]:
            return

        self.transfers.pop(token)

        if record["selection"] is not None:
            record["selection"].close()

        shutil.rmtree(record["directory"])


    def serve(self):
        self.connection.settimeout(0.25)

        try:
            while not self.stopped.is_set():
                try:
                    packet, ancillary, flags, _ = (
                        self.connection.recvmsg(
                            128,
                            socket.CMSG_SPACE(
                                4 * array.array("i").itemsize
                            ),
                            socket.MSG_CMSG_CLOEXEC
                        )
                    )
                except socket.timeout:
                    continue
                except OSError:
                    return

                descriptors = []

                try:
                    for level, kind, data in ancillary:
                        if (
                            level == socket.SOL_SOCKET
                            and kind == socket.SCM_RIGHTS
                        ):
                            received = array.array("i")

                            received.frombytes(
                                data[:len(data)
                                     - len(data) % received.itemsize]
                            )

                            descriptors.extend(received)

                    if not packet:
                        return

                    if flags & (
                        socket.MSG_TRUNC | socket.MSG_CTRUNC
                    ):
                        return

                    command, token = packet.decode("ascii").split(" ")

                    if not re.fullmatch(r"[0-9]{1,20}", token):
                        return

                    if command == "NORD-FILE-CANCEL-1":
                        if descriptors:
                            return

                        self.cancel(token)
                        continue

                    if (
                        len(descriptors) != 1
                        or not stat.S_ISFIFO(
                            os.fstat(descriptors[0]).st_mode
                        )
                    ):
                        return

                    descriptor = descriptors[0]

                    if command == "NORD-FILE-PREPARE-1":
                        self.prepare(token, descriptor)

                    elif command == "NORD-FILE-URI-1":
                        self.send_uri(token, descriptor)

                    elif command == "NORD-FILE-COMMIT-1":
                        try:
                            allowed = self.commit(token, descriptor)
                        except Exception:
                            self.cancel(token)
                            raise

                        self.write_payload(
                            descriptor,
                            b"1" if allowed else b"0"
                        )

                    else:
                        return

                except Exception as error:
                    print(
                        "Nord resource transfer rejected:",
                        type(error).__name__, str(error),
                        file=sys.stderr
                    )

                finally:
                    for descriptor in descriptors:
                        os.close(descriptor)

        finally:
            for token in list(self.transfers):
                self.cancel(token)


@contextmanager
def file_transfer_worker(execution, connection, home):
    worker = FileTransferWorker(
        execution, connection, home
    )

    thread = threading.Thread(
        target=worker.serve,
        name="nord-resource-transfer"
    )

    thread.start()

    try:
        yield worker

    finally:
        worker.stopped.set()
        thread.join()
