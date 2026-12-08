"""User Space permission contract."""

from dataclasses import dataclass
from .documents import component


class PermissionDenied(Exception):
    pass


@dataclass(frozen=True)
class PermissionRequest:
    application: str
    operation: str
    location: str
    folder: str
    filename: str = ""

    @classmethod
    def from_request(cls, request):
        application = request.get("application")

        if (
            not isinstance(application, str)
            or not application.strip()
            or len(application) > 200
            or any(ord(c) < 32 for c in application)
        ):
            raise ValueError("Application identity is required.")

        operation = request["operation"]
        folder = request.get("folder", "")

        if not isinstance(folder, str):
            raise ValueError("Invalid directory.")

        if folder:
            for part in folder.split("/"):
                component(part)

        filename = ""

        if operation in (
            "documents.export_text",
            "documents.import_text",
            "documents.delete"
        ):
            filename = component(request["filename"])

        return cls(
            application=application,
            operation=operation,
            location="Documents",
            folder=folder,
            filename=filename
        )


def deny(permission):
    """No authorization provider means no access."""
    return False
