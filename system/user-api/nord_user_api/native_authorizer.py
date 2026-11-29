"""Native User Space authorization provider."""

import subprocess
from pathlib import Path


class NativeAuthorizer:

    def __init__(self, executable=None):
        self.executable = Path(executable) if executable else (
            Path(__file__).resolve().parent.parent
            / "bin"
            / "nord-user-permission"
        )

    def __call__(self, permission):
        location = permission.location

        if permission.folder:
            location += "/" + permission.folder

        try:
            result = subprocess.run(
                [
                    str(self.executable),
                    permission.application,
                    permission.operation,
                    location,
                    permission.filename
                ],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=120,
                check=False
            )

            return result.returncode == 0

        except (OSError, subprocess.TimeoutExpired):
            return False
