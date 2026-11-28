#!/usr/bin/python3
import os
import sys

sys.path.insert(0, "/usr/local/lib/typewriter")

from library.applications import DEFAULT_APP, STARTUP_APP
from platform_linux.boot import preview_app

selection = (
    STARTUP_APP.read_text().strip()
    if STARTUP_APP.is_file()
    else preview_app() or DEFAULT_APP
)

client = "/usr/local/bin/nord-user-api"

os.execv(
    client,
    [client, "launch", selection, *sys.argv[1:]]
)
