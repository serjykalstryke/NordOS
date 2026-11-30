"""Transfer large User API messages through sealed memory files."""

import array
import fcntl
import os
import socket
import stat


MAX_MESSAGE_BYTES = 65536
MAX_REQUEST_BYTES = 32 * 1024 * 1024
MAX_RESPONSE_BYTES = 32 * 1024 * 1024

LARGE_RESPONSE_MARKER = b"NORD-USER-API-RESPONSE-FD/1"

LARGE_REQUEST_MARKER = b"NORD-USER-API-FD/1"

REQUIRED_SEALS = (
    fcntl.F_SEAL_WRITE
    | fcntl.F_SEAL_SHRINK
    | fcntl.F_SEAL_GROW
    | fcntl.F_SEAL_SEAL
)


def read_sealed_request(fd):
    """Read an immutable, size-bounded regular file."""

    try:
        seals = fcntl.fcntl(
            fd, fcntl.F_GET_SEALS
        )

        if seals & REQUIRED_SEALS != REQUIRED_SEALS:
            raise ValueError(
                "Large request is not fully sealed."
            )

        information = os.fstat(fd)

        if not stat.S_ISREG(information.st_mode):
            raise ValueError(
                "Invalid large request descriptor."
            )

        size = information.st_size

        if not MAX_MESSAGE_BYTES < size <= MAX_REQUEST_BYTES:
            raise ValueError(
                "Invalid large request size."
            )

        content = bytearray()

        while len(content) < size:
            chunk = os.pread(
                fd,
                min(1048576, size - len(content)),
                len(content)
            )

            if not chunk:
                raise ValueError(
                    "Incomplete large request."
                )

            content.extend(chunk)

        return bytes(content)

    except OSError as error:
        raise ValueError(
            "Invalid large request descriptor."
        ) from error


def receive_request(channel):
    """Receive an ordinary packet or one sealed request file."""

    descriptors = array.array("i")

    message, ancillary, flags, _ = channel.recvmsg(
        MAX_MESSAGE_BYTES + 1,
        socket.CMSG_SPACE(
            4 * descriptors.itemsize
        ),
        socket.MSG_CMSG_CLOEXEC
    )

    try:
        unexpected = False

        for level, kind, data in ancillary:
            if (
                level == socket.SOL_SOCKET
                and kind == socket.SCM_RIGHTS
            ):
                usable = (
                    len(data)
                    - len(data) % descriptors.itemsize
                )

                descriptors.frombytes(data[:usable])

                if usable != len(data):
                    unexpected = True
            else:
                unexpected = True

        if (
            unexpected
            or flags & (
                socket.MSG_TRUNC
                | socket.MSG_CTRUNC
            )
        ):
            raise ValueError(
                "Invalid request packet."
            )

        if message == LARGE_REQUEST_MARKER:
            if len(descriptors) != 1:
                raise ValueError(
                    "Exactly one request descriptor is required."
                )

            return (
                read_sealed_request(descriptors[0]),
                MAX_REQUEST_BYTES
            )

        if descriptors:
            raise ValueError(
                "Unexpected request descriptor."
            )

        if len(message) > MAX_MESSAGE_BYTES:
            raise ValueError("Request too large.")

        return message, MAX_MESSAGE_BYTES

    finally:
        for fd in descriptors:
            os.close(fd)



def send_large_response(channel, content):
    """Send one immutable, size-bounded response."""

    if not MAX_MESSAGE_BYTES < len(content) <= MAX_RESPONSE_BYTES:
        raise ValueError("Invalid large response size.")

    fd = os.memfd_create(
        "nord-user-api-response",
        os.MFD_CLOEXEC | os.MFD_ALLOW_SEALING
    )

    try:
        offset = 0

        while offset < len(content):
            count = os.write(
                fd,
                memoryview(content)[offset:]
            )

            if count <= 0:
                raise OSError(
                    "Incomplete large response."
                )

            offset += count

        fcntl.fcntl(
            fd,
            fcntl.F_ADD_SEALS,
            REQUIRED_SEALS
        )

        os.lseek(fd, 0, os.SEEK_SET)

        count = channel.sendmsg(
            [LARGE_RESPONSE_MARKER],
            [(
                socket.SOL_SOCKET,
                socket.SCM_RIGHTS,
                array.array("i", [fd])
            )]
        )

        return count == len(LARGE_RESPONSE_MARKER)

    finally:
        os.close(fd)
