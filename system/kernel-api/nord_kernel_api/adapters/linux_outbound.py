"""Unprivileged outbound network connectivity."""

import os
import select
import subprocess
import sys
import tempfile

from contextlib import contextmanager
from pathlib import Path

from ..api import KernelAPIError


ENVIRONMENT = {
    "PATH": "/usr/bin:/bin",
    "LC_ALL": "C",
}


def stop(process):
    """Reap a launch-scoped helper."""

    if process is None:
        return

    if process.poll() is None:
        try:
            process.terminate()
        except ProcessLookupError:
            pass

        try:
            process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
    else:
        process.wait()


@contextmanager
def outbound_network():
    """Prepare an isolated, configured network namespace."""

    if os.getuid() == 0 or os.geteuid() == 0:
        raise KernelAPIError(
            "Network runtimes must not execute as root."
        )

    anchor = None
    network = None
    descriptors = set()

    def pipe():
        pair = os.pipe()
        descriptors.update(pair)
        return pair

    def close(fd):
        if fd in descriptors:
            os.close(fd)
            descriptors.remove(fd)

    host_namespace = os.readlink(
        "/proc/self/ns/net"
    )

    with tempfile.TemporaryDirectory(
        prefix="nord-outbound-"
    ) as temporary:

        resolver = (
            Path(temporary) / "resolv.conf"
        )

        resolver.write_text(
            "nameserver 10.0.2.3\n"
            "options timeout:2 attempts:2\n",
            encoding="utf-8"
        )

        try:
            # Root exists only inside this private
            # user namespace. The anchor's stdin pipe
            # keeps its lifetime tied to the launcher.

            anchor = subprocess.Popen(
                [
                    "/usr/bin/unshare",
                    "--user",
                    "--map-root-user",
                    "--net",
                    "--",
                    "/bin/sh",
                    "-c",
                    "echo READY; exec /usr/bin/cat",
                ],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=sys.stderr,
                env=ENVIRONMENT,
                close_fds=True,
                cwd="/"
            )

            readable, _, _ = select.select(
                [anchor.stdout], [], [], 10
            )

            if (
                not readable
                or anchor.stdout.readline().strip()
                    != b"READY"
                or anchor.poll() is not None
            ):
                raise KernelAPIError(
                    "Network namespace initialization failed."
                )

            namespace = Path(
                f"/proc/{anchor.pid}/ns"
            )

            private_namespace = os.readlink(
                namespace / "net"
            )

            if private_namespace == host_namespace:
                raise KernelAPIError(
                    "Network namespace was not isolated."
                )

            ready_read, ready_write = pipe()
            exit_read, exit_write = pipe()

            network = subprocess.Popen(
                [
                    "/usr/bin/slirp4netns",
                    "--configure",
                    "--disable-host-loopback",
                    "--enable-sandbox",
                    "--enable-seccomp",
                    "--ready-fd", str(ready_write),
                    "--exit-fd", str(exit_read),
                    str(anchor.pid),
                    "tap0",
                ],
                stdin=subprocess.DEVNULL,
                stdout=sys.stderr,
                stderr=sys.stderr,
                pass_fds=(ready_write, exit_read),
                close_fds=True,
                env=ENVIRONMENT,
                cwd="/"
            )

            close(ready_write)
            close(exit_read)

            readable, _, _ = select.select(
                [ready_read], [], [], 15
            )

            if (
                not readable
                or os.read(ready_read, 1) != b"1"
                or network.poll() is not None
                or anchor.poll() is not None
            ):
                raise KernelAPIError(
                    "Outbound network initialization failed."
                )

            close(ready_read)

            enter = [
                "/usr/bin/nsenter",
                "--user=" + str(namespace / "user"),
                "--net=" + str(namespace / "net"),
                "--preserve-credentials",
                "--",
            ]

            # Verify the TAP device before allowing
            # application execution.

            subprocess.run(
                enter + [
                    "/usr/sbin/ip",
                    "link", "show", "tap0"
                ],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=sys.stderr,
                env=ENVIRONMENT,
                check=True,
                timeout=5
            )

            if network.poll() is not None:
                raise KernelAPIError(
                    "Network helper exited before launch."
                )

            yield enter, resolver

        except (
            OSError,
            subprocess.SubprocessError
        ) as error:
            raise KernelAPIError(
                "Outbound network runtime unavailable."
            ) from error

        finally:
            # Closing the exit pipe also signals the
            # networking helper that the launch ended.

            for fd in list(descriptors):
                close(fd)

            stop(network)

            if anchor is not None:
                if anchor.stdin is not None:
                    anchor.stdin.close()

                stop(anchor)

                if anchor.stdout is not None:
                    anchor.stdout.close()


def outbound_command(command, network):
    """Enter the prepared network before confinement."""

    enter, resolver = network

    command = list(command)

    if command.count("--unshare-net") != 1:
        raise KernelAPIError(
            "Unexpected network isolation configuration."
        )

    # Replace creation of an empty network namespace
    # with entry into the verified private namespace.
    # Never enter the host network namespace.

    command.remove("--unshare-net")

    position = command.index("--unshare-user") + 1

    command[position:position] = [
        "--uid", str(os.getuid()),
        "--gid", str(os.getgid()),
    ]

    position = command.index(
        "--remount-ro",
        command.index("--bind")
    )

    command[position:position] = [
        "--dir", "/etc",

        "--ro-bind",
        str(resolver),
        "/etc/resolv.conf",

        "--ro-bind",
        "/etc/ssl/certs",
        "/etc/ssl/certs",
    ]

    return enter + command
