"""Per-execution view of authorized User Space resources."""

from pathlib import Path

from .resource_grants import (
    ExecutionIdentity,
    ResourcePermissionError,
)


class VirtualUserSpace:
    """Unified filesystem projection of authorized resources."""

    ROOT = Path("/run/nord/user-space")
    SESSION = ROOT / "Session"
    CONNECTIONS = ROOT / "Connections"

    def __init__(self, identity):
        if not isinstance(identity, ExecutionIdentity):
            raise ResourcePermissionError(
                "Trusted execution identity required."
            )

        self.identity = identity

    @staticmethod
    def _component(value):
        if (
            not isinstance(value, str)
            or not value
            or value in (".", "..")
            or "/" in value
            or "\x00" in value
        ):
            raise ResourcePermissionError(
                "Invalid resource path component."
            )

        return value

    def session_file(self, document_id, filename):
        return (
            self.SESSION
            / self._component(document_id)
            / self._component(filename)
        )
