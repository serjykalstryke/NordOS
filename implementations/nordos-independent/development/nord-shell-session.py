#!/usr/bin/env python3

import os
import socket
import subprocess
import tempfile
import time

SHELL = (
    "/ApplicationSpace/NordOS/System/Services/"
    "NordShell/nord-shell"
)

GALLERY = (
    "/ApplicationSpace/NordOS/Applications/"
    "NordToolkitGallery/nord-toolkit-gallery"
)

processes = []

try:
    with tempfile.TemporaryFile() as ready:
        server, client = socket.socketpair(
            socket.AF_UNIX, socket.SOCK_STREAM
        )

        compositor = subprocess.Popen(
            [
                "/usr/bin/nord-wayland",
                "--socket", "wayland-0",
                "--drm-device", "/dev/dri/card0",
                "--ready-fd", str(ready.fileno()),
                "--shell-client-fd", str(server.fileno()),
            ],
            pass_fds=(ready.fileno(), server.fileno()),
        )

        processes.append(compositor)
        server.close()

        try:
            deadline = time.monotonic() + 30

            while os.fstat(ready.fileno()).st_size == 0:
                if compositor.poll() is not None:
                    raise RuntimeError("Compositor exited")

                if time.monotonic() >= deadline:
                    raise RuntimeError("Compositor startup timeout")

                time.sleep(0.1)

            subprocess.run(
                [SHELL, "--probe-untrusted"],
                check=True,
                timeout=20,
            )

            shell = subprocess.Popen(
                [SHELL, str(client.fileno())],
                pass_fds=(client.fileno(),),
            )

            processes.append(shell)
        finally:
            client.close()

        gallery = subprocess.Popen([GALLERY])
        processes.append(gallery)

        raise SystemExit(compositor.wait())

finally:
    for process in reversed(processes):
        if process.poll() is None:
            process.terminate()

    for process in reversed(processes):
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
