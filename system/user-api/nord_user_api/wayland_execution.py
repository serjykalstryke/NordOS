"""Register an isolated graphical execution with Nord Compositor."""

import array
import os
import socket
import stat
import struct
import tempfile

from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from .resource_grants import (
    ExecutionIdentity,
    ResourcePermissionError,
)


@dataclass(frozen=True)
class RegisteredExecution:
    endpoint: Path
    control: socket.socket


@contextmanager
def register_execution(identity):
    if not isinstance(identity, ExecutionIdentity):
        raise ResourcePermissionError(
            "Trusted execution identity required."
        )

    runtime = Path("/run/user") / str(os.getuid())

    info = runtime.lstat()

    if (
        not stat.S_ISDIR(info.st_mode)
        or info.st_uid != os.getuid()
        or info.st_mode & 0o077
    ):
        raise ResourcePermissionError(
            "Invalid host runtime directory."
        )

    display = os.environ.get("WAYLAND_DISPLAY", "")

    if (
        not display
        or display in (".", "..")
        or "/" in display
        or any(ord(c) < 32 for c in display)
    ):
        raise ResourcePermissionError(
            "Invalid Wayland display."
        )

    address = runtime / (display + "-execution.control")

    info = address.lstat()

    if (
        not stat.S_ISSOCK(info.st_mode)
        or info.st_uid != os.getuid()
        or info.st_mode & 0o077
    ):
        raise ResourcePermissionError(
            "Invalid compositor registration endpoint."
        )

    with tempfile.TemporaryDirectory(
        prefix="nord-exec-",
        dir=runtime
    ) as directory:

        endpoint = Path(directory) / "wayland"

        (Path(directory) / "drops").mkdir(mode=0o700)

        with socket.socket(
            socket.AF_UNIX,
            socket.SOCK_SEQPACKET
        ) as control:

            control.settimeout(5)
            control.connect(str(address))

            credentials = control.getsockopt(
                socket.SOL_SOCKET,
                socket.SO_PEERCRED,
                struct.calcsize("3i")
            )

            _, uid, _ = struct.unpack(
                "3i", credentials
            )

            if uid != os.getuid():
                raise ResourcePermissionError(
                    "Unexpected compositor credentials."
                )

            with socket.socket(
                socket.AF_UNIX,
                socket.SOCK_STREAM
            ) as listener:

                listener.bind(str(endpoint))
                endpoint.chmod(0o600)
                listener.listen(32)

                payload = (
                    "NORD-EXECUTION-1\n"
                    + identity.application
                    + "\n"
                    + identity.session.hex
                ).encode("ascii")

                descriptors = array.array(
                    "i", [listener.fileno()]
                )

                sent = control.sendmsg(
                    [payload],
                    [(
                        socket.SOL_SOCKET,
                        socket.SCM_RIGHTS,
                        descriptors
                    )]
                )

                if (
                    sent != len(payload)
                    or control.recv(16) != b"1"
                ):
                    raise ResourcePermissionError(
                        "Execution registration rejected."
                    )

            control.settimeout(None)

            yield RegisteredExecution(
                endpoint, control
            )
