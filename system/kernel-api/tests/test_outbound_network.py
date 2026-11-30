import os
import socket
import tempfile
import unittest

from pathlib import Path
from unittest.mock import Mock, patch

from nord_kernel_api import (
    KernelAPI,
    KernelAPIError,
)


class OutboundNetworkTest(unittest.TestCase):

    def test_outbound_capability_contract(self):
        adapter = Mock()

        KernelAPI(adapter).execute_confined(
            "/application",
            "launch",
            "/data",
            outbound=True
        )

        adapter.execute_confined.assert_called_once_with(
            Path("/application"),
            Path("launch"),
            Path("/data"),
            (),
            outbound=True
        )

    def test_outbound_denied_by_default(self):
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

    def test_invalid_outbound_capability(self):
        adapter = Mock()

        for value in (1, 0, None, "true", [], {}):
            with self.subTest(value=value):
                with self.assertRaises(KernelAPIError):
                    KernelAPI(adapter).execute_confined(
                        "/application",
                        "launch",
                        "/data",
                        outbound=value
                    )

        adapter.execute_confined.assert_not_called()

    def test_outbound_failure_never_falls_back(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)

            application = root / "application"
            data = root / "data"

            application.mkdir(mode=0o700)
            data.mkdir(mode=0o700)

            launcher = application / "launch"

            launcher.write_text(
                "#!/bin/sh\nexit 0\n"
            )

            launcher.chmod(0o755)

            with patch(
                "nord_kernel_api.adapters."
                "linux_outbound.outbound_network",
                side_effect=KernelAPIError(
                    "Network initialization failed."
                )
            ) as network, patch(
                "nord_kernel_api.adapters."
                "linux_confinement.subprocess.run"
            ) as execute:

                with self.assertRaises(KernelAPIError):
                    KernelAPI().execute_confined(
                        application,
                        "launch",
                        data,
                        outbound=True
                    )

                network.assert_called_once()
                execute.assert_not_called()

    @unittest.skipUnless(
        os.environ.get("NORD_TEST_OUTBOUND") == "1",
        "Live external connectivity not requested"
    )
    def test_live_confined_outbound_network(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)

            application = root / "application"
            data = root / "data"

            application.mkdir(mode=0o700)
            data.mkdir(mode=0o700)

            launcher = application / "launch"

            launcher.write_text("""#!/usr/bin/python3
import http.client
import os
import socket
import ssl
import sys

from pathlib import Path

assert os.getuid() == int(sys.argv[1])
assert os.getgid() == int(sys.argv[2])

assert os.readlink("/proc/self/ns/net") != sys.argv[3]

status = dict(
    line.split(":", 1)
    for line in Path(
        "/proc/self/status"
    ).read_text().splitlines()
)

assert status["NoNewPrivs"].strip() == "1"
assert int(status["CapEff"].strip(), 16) == 0

for path in (
    "/UserSpace",
    "/ApplicationSpace",
    "/KernelSpace",
    "/run/dbus",
    "/dev/net/tun",
    "/dev/input",
):
    assert not Path(path).exists(), path

assert "nameserver 10.0.2.3" in Path(
    "/etc/resolv.conf"
).read_text()

for address in ("127.0.0.1", "10.0.2.2"):
    try:
        connection = socket.create_connection(
            (address, int(sys.argv[4])),
            timeout=2
        )
    except OSError:
        pass
    else:
        connection.close()
        raise RuntimeError("Host loopback accessible.")

addresses = socket.getaddrinfo(
    "example.com",
    443,
    family=socket.AF_INET,
    type=socket.SOCK_STREAM
)

assert addresses

connection = http.client.HTTPSConnection(
    "example.com",
    timeout=10,
    context=ssl.create_default_context()
)

try:
    connection.request("GET", "/")

    response = connection.getresponse()

    assert 200 <= response.status < 400
    assert response.read(4096)

    print("Verified HTTPS status:", response.status)

finally:
    connection.close()

Path("/data/network-result").write_text("authorized")

print("Live isolated outbound networking validated.")
""")

            launcher.chmod(0o755)

            with socket.socket(
                socket.AF_INET,
                socket.SOCK_STREAM
            ) as host_service:

                host_service.bind(("127.0.0.1", 0))
                host_service.listen(4)

                result = KernelAPI().execute_confined(
                    application,
                    "launch",
                    data,
                    (
                        str(os.getuid()),
                        str(os.getgid()),
                        os.readlink("/proc/self/ns/net"),
                        str(host_service.getsockname()[1])
                    ),
                    outbound=True
                )

                self.assertEqual(result, 0)

            self.assertEqual(
                (data / "network-result").read_text(),
                "authorized"
            )


if __name__ == "__main__":
    unittest.main()
