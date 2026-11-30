import os
import socketserver
import tempfile
import threading
import unittest

from pathlib import Path
from unittest.mock import Mock, patch

from nord_kernel_api import (
    KernelAPI,
    KernelAPIError,
)


class EchoService(
    socketserver.StreamRequestHandler
):

    def handle(self):
        self.request.settimeout(3)

        if self.rfile.read(5) == b"probe":
            self.wfile.write(b"NordCloud")
            self.wfile.flush()


class ServiceAccessTest(unittest.TestCase):

    def test_service_capability_contract(self):
        adapter = Mock()

        api = KernelAPI(adapter)

        api.execute_confined(
            "/application",
            "launch",
            "/data",
            services=("nordcloud",)
        )

        adapter.execute_confined.assert_called_once_with(
            Path("/application"),
            Path("launch"),
            Path("/data"),
            (),
            services=("nordcloud",)
        )

    def test_default_service_access_denied(self):
        adapter = Mock()

        KernelAPI(adapter).execute_confined(
            "/application",
            "launch",
            "/data"
        )

        adapter.execute_confined.assert_called_once_with(
            Path("/application"),
            Path("launch"),
            Path("/data"),
            ()
        )

    def test_invalid_service_capabilities(self):
        adapter = Mock()
        api = KernelAPI(adapter)

        for services in (
            "nordcloud",
            True,
            None,
            ("unknown",),
            ("127.0.0.1:8787",),
            ("nordcloud", "nordcloud"),
            ({},),
        ):
            with self.subTest(services=services):
                with self.assertRaises(KernelAPIError):
                    api.execute_confined(
                        "/application",
                        "launch",
                        "/data",
                        services=services
                    )

        adapter.execute_confined.assert_not_called()

    @unittest.skipUnless(
        os.environ.get("NORD_TEST_CONFINEMENT") == "1",
        "Live namespace validation not requested"
    )
    def test_live_scoped_service_access(self):
        from nord_kernel_api.adapters import linux_services

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)

            application = root / "application"
            data = root / "data"

            application.mkdir(mode=0o700)
            data.mkdir(mode=0o700)

            program = application / "launch"

            program.write_text("""#!/usr/bin/python3
import os
import socket
import sys

from pathlib import Path

granted = sys.argv[1] == "granted"
port = int(sys.argv[2])
host_namespace = sys.argv[3]

assert os.readlink("/proc/self/ns/net") != host_namespace

for directory in (
    "/UserSpace",
    "/ApplicationSpace",
    "/KernelSpace",
    "/run/dbus",
):
    assert not Path(directory).exists()

# Direct access to the host service is denied,
# regardless of whether the socket grant exists.
try:
    connection = socket.create_connection(
        ("127.0.0.1", port), timeout=0.5
    )
except OSError:
    pass
else:
    connection.close()
    raise RuntimeError("Host network accessible")

endpoint = os.environ.get(
    "NORD_SERVICE_NORDCLOUD_SOCKET"
)

if not granted:
    assert endpoint is None
    assert not Path("/run/nord-services").exists()

    print("Default network denial validated.")
    sys.exit(0)

assert endpoint == "/run/nord-services/nordcloud.sock"

assert sorted(
    path.name
    for path in Path("/run/nord-services").iterdir()
) == ["nordcloud.sock"]

with socket.socket(
    socket.AF_UNIX, socket.SOCK_STREAM
) as connection:

    connection.settimeout(5)
    connection.connect(endpoint)
    connection.sendall(b"probe")
    connection.shutdown(socket.SHUT_WR)

    response = bytearray()

    while True:
        chunk = connection.recv(4096)

        if not chunk:
            break

        response.extend(chunk)

    assert response == b"NordCloud"

print("Scoped service connectivity validated.")
""")

            program.chmod(0o755)

            namespace = os.readlink(
                "/proc/self/ns/net"
            )

            with socketserver.TCPServer(
                ("127.0.0.1", 0),
                EchoService
            ) as server:

                worker = threading.Thread(
                    target=server.serve_forever,
                    kwargs={"poll_interval": 0.1}
                )

                worker.start()

                try:
                    endpoint = server.server_address

                    with patch.dict(
                        linux_services.SERVICE_ENDPOINTS,
                        {"nordcloud": endpoint}
                    ):
                        for granted in (False, True):
                            result = (
                                KernelAPI().execute_confined(
                                    application,
                                    "launch",
                                    data,
                                    (
                                        "granted"
                                        if granted
                                        else "denied",
                                        str(endpoint[1]),
                                        namespace
                                    ),
                                    services=(
                                        ("nordcloud",)
                                        if granted
                                        else ()
                                    )
                                )
                            )

                            self.assertEqual(result, 0)

                finally:
                    server.shutdown()
                    worker.join()


if __name__ == "__main__":
    unittest.main()
