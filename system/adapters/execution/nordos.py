"""Temporary native application execution boundary."""

import os
from pathlib import Path

APPLICATIONS = Path("/ApplicationSpace/NordOS/Applications")


def launch(app, arguments):
    if app.environment != "nordos":
        raise RuntimeError("Not a native NordOS application.")

    if (app.architecture, os.uname().machine) != ("amd64", "x86_64"):
        raise RuntimeError("Unsupported application architecture.")

    backend = APPLICATIONS / app.bundle.name
    launcher = backend / "Contents/MacOS/launch"

    if not os.access(launcher, os.X_OK):
        raise RuntimeError("Native application payload unavailable.")

    print(f"Launching NordOS application: {backend}", flush=True)
    os.execv(app.launcher, [str(app.launcher), *arguments])
