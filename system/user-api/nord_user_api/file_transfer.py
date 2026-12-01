"""Mediated file drops into isolated graphical executions."""

import array
import re
import shutil
import os
import select
import socket
import stat
import subprocess
import sys
import threading
import time

from contextlib import contextmanager
from pathlib import Path
from urllib.parse import unquote_to_bytes, urlsplit

from .native_authorizer import NativeAuthorizer

from .resource_grants import (
    ResourceGrant,
    ResourceKind,
    AccessMode,
    GrantLifetime,
    ResourcePermissionError,
)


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

    if not relative.parts:
        raise ResourcePermissionError(
            "A file must be selected."
        )

    if any(part.startswith(".") for part in relative.parts):
        raise ResourcePermissionError(
            "Private application storage is not shareable."
        )

    flags = (
        os.O_RDONLY | os.O_DIRECTORY
        | os.O_NOFOLLOW | os.O_CLOEXEC
    )

    directory = os.open(home, flags)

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
        executable = NativeAuthorizer().executable

        with subprocess.Popen(
            [
                str(executable),
                self.execution.identity.application,
                "resources.share",
                str(path.parent),
                path.name,
            ],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            close_fds=True,
        ) as prompt:

            deadline = time.monotonic() + 120

            try:
                while not self.stopped.is_set():
                    decision = prompt.poll()

                    if decision is not None:
                        return decision

                    if time.monotonic() >= deadline:
                        break

                    self.stopped.wait(0.2)

                return 1

            finally:
                if prompt.poll() is None:
                    prompt.kill()
                    prompt.wait()


    def grant(self, path, descriptor, parent_fd, decision):
        if decision == 0:
            resource = (
                self.execution.session.share_authorized_file(
                    descriptor
                )
            )

            target = (
                Path("/run/nord/resources/session")
                / resource.document_id / path.name
            )

        elif decision in (3, 4, 5, 6):
            folder = decision in (5, 6)
            writable = decision in (4, 6)

            if folder and path.parent == self.home:
                raise ResourcePermissionError(
                    "Connecting the entire home is not allowed."
                )

            grant = ResourceGrant(
                self.execution.identity.application,
                ResourceKind.DIRECTORY
                if folder else ResourceKind.FILE,
                AccessMode.READ_WRITE
                if writable else AccessMode.READ,
                GrantLifetime.PERSISTENT
            )

            label = path.parent.name if folder else path.name

            identifier = self.execution.registry.connect(
                parent_fd if folder else descriptor,
                grant,
                label,
                self.execution.adapter
            )

            record = next(
                row for row in
                self.execution.registry.list_connections(
                    grant.application
                )
                if row["id"] == identifier
            )

            target = (
                Path("/run/nord/resources/connections")
                / record["document_id"] / label
            )

            if folder:
                target /= path.name

        else:
            return
        return target

    def prepare(self, token, descriptor):
        if token in self.transfers or len(self.transfers) >= 512:
            raise ResourcePermissionError(
                "Invalid or excessive drop requests."
            )

        path = parse_file_uri(self.read_payload(descriptor))

        if not path.is_relative_to(self.home):
            alias = Path("/home") / self.home.name

            if alias.resolve(strict=True) != self.home:
                raise ResourcePermissionError("Invalid home alias.")

            path = self.home / path.relative_to(alias)

        selection = selected_file(path, self.home)
        selected = selection.__enter__()

        directory = self.drop_directory / token

        try:
            directory.mkdir(mode=0o700)

            placeholder = directory / path.name

            placeholder.touch(mode=0o400, exist_ok=False)

            self.transfers[token] = {
                "path": path,
                "selection": selection,
                "selected": selected,
                "placeholder": placeholder,
                "committed": False,
            }

        except Exception:
            selection.__exit__(None, None, None)
            shutil.rmtree(directory, ignore_errors=True)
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
        target = record["placeholder"].readlink()

        self.write_payload(
            descriptor,
            (target.as_uri() + "\r\n").encode("ascii")
        )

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
            select.POLLERR | select.POLLHUP
        )

        if poller.poll(0):
            self.cancel(token)
            return False

        decision = self.authorize(record["path"])

        if self.stopped.is_set() or poller.poll(0):
            self.cancel(token)
            return False

        if decision not in (0, 3, 4, 5, 6):
            self.cancel(token)
            return False

        descriptor, parent_fd = record["selected"]

        target = self.grant(
            record["path"],
            descriptor,
            parent_fd,
            decision
        )

        if target is None:
            self.cancel(token)
            return False

        placeholder = record["placeholder"]

        temporary = placeholder.parent / ".authorized"

        os.symlink(str(target), temporary)
        os.replace(temporary, placeholder)

        record["committed"] = True

        record["selection"].__exit__(None, None, None)
        record["selection"] = None

        return True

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

        record["selection"].__exit__(None, None, None)

        shutil.rmtree(record["placeholder"].parent)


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
