"""Scoped Linux runtime service connectivity."""

import os
import select
import socket
import socketserver
import tempfile
import threading

from contextlib import contextmanager
from pathlib import Path

from ..api import KernelAPIError


SERVICE_ENDPOINTS = {
    "nordcloud": ("127.0.0.1", 8787),
}


class ServiceRelayHandler(
    socketserver.BaseRequestHandler
):

    def handle(self):
        try:
            with socket.create_connection(
                self.server.endpoint,
                timeout=2.0
            ) as upstream:

                self.request.settimeout(2.0)
                upstream.settimeout(2.0)

                peers = {
                    self.request: upstream,
                    upstream: self.request,
                }

                readers = list(peers)

                while (
                    readers
                    and not self.server.stopping.is_set()
                ):
                    readable, _, _ = select.select(
                        readers, [], [], 0.25
                    )

                    for source in readable:
                        destination = peers[source]

                        data = source.recv(65536)

                        if not data:
                            readers.remove(source)

                            try:
                                destination.shutdown(
                                    socket.SHUT_WR
                                )
                            except OSError:
                                pass

                            continue

                        destination.sendall(data)

        except OSError:
            # An unavailable service or a closed client
            # ends this connection, not the application.
            return


class ServiceRelayServer(
    socketserver.ThreadingUnixStreamServer
):
    daemon_threads = False
    block_on_close = True
    request_queue_size = 8

    def __init__(self, path, endpoint):
        self.endpoint = endpoint
        self.stopping = threading.Event()
        self.slots = threading.BoundedSemaphore(8)

        super().__init__(
            str(path),
            ServiceRelayHandler
        )

    def process_request(self, request, address):
        if not self.slots.acquire(blocking=False):
            self.shutdown_request(request)
            return

        try:
            super().process_request(
                request, address
            )
        except BaseException:
            self.slots.release()
            raise

    def process_request_thread(
        self, request, address
    ):
        try:
            super().process_request_thread(
                request, address
            )
        finally:
            self.slots.release()


@contextmanager
def service_sockets(services):
    """Create a launch-scoped service socket."""

    if not services:
        yield {}
        return

    if tuple(services) != ("nordcloud",):
        raise KernelAPIError(
            "Unsupported Linux service capability."
        )

    with tempfile.TemporaryDirectory(
        prefix="nord-services-"
    ) as temporary:

        path = Path(temporary) / "nordcloud.sock"

        with ServiceRelayServer(
            path,
            SERVICE_ENDPOINTS["nordcloud"]
        ) as server:

            os.chmod(path, 0o600)

            worker = threading.Thread(
                target=server.serve_forever,
                kwargs={"poll_interval": 0.1}
            )

            worker.start()

            try:
                yield {"nordcloud": path}
            finally:
                server.stopping.set()
                server.shutdown()
                worker.join()


def service_arguments(endpoints):
    """Expose granted sockets, not host network access."""

    if not endpoints:
        return []

    arguments = [
        "--dir", "/run",
        "--dir", "/run/nord-services",
    ]

    for name, path in endpoints.items():
        if name != "nordcloud":
            raise KernelAPIError(
                "Unsupported service endpoint."
            )

        destination = (
            "/run/nord-services/nordcloud.sock"
        )

        arguments += [
            "--ro-bind",
            str(path),
            destination,
            "--setenv",
            "NORD_SERVICE_NORDCLOUD_SOCKET",
            destination,
        ]

    return arguments
