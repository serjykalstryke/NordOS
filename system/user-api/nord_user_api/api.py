"""NordOS User API, version 1 prototype."""

import os
import plistlib
from pathlib import Path

from .backends import (
    BackendError,
    ISOLATED_PROFILES,
    create_backends,
)
from .documents import Documents
from .permissions import PermissionRequest, PermissionDenied, deny


API_VERSION = 1


class APIError(Exception):
    pass


class UserAPI:

    def __init__(self, home=None,
                 application_space="/ApplicationSpace",
                 authorizer=None):

        self.home = Path(home) if home else Path.home()
        self.backends = create_backends(application_space)
        self.documents = Documents(self.home)
        self.authorizer = authorizer if authorizer is not None else deny

    def applications(self):
        registered = {}

        for category in ("Applications", "Games"):
            directory = self.home / category

            for bundle in sorted(directory.glob("*.app")):
                manifest = bundle / "Contents/Info.plist"

                if not manifest.is_file():
                    continue

                with manifest.open("rb") as source:
                    data = plistlib.load(source)

                execution = data["TypewriterExecution"]
                environment = execution["environment"].lower()

                app = {
                    "id": data["TypewriterID"],
                    "name": data["CFBundleDisplayName"],
                    "version": data.get(
                        "CFBundleShortVersionString", ""
                    ),
                    "environment": environment,
                    "architecture": execution["architecture"],
                    "category": category,
                    "reference": str(bundle),
                    "payload": data.get("NordOSPayload", "")
                }

                backend = self.backends.get(environment)

                if environment == "nordos":
                    try:
                        app = backend.verify_registration(app)
                    except BackendError:
                        # Invalid references cannot register native apps.
                        continue

                app["runtime_available"] = bool(
                    backend and backend.available
                )

                if app["id"] in registered:
                    raise APIError(
                        f"Duplicate application ID: {app['id']}"
                    )

                registered[app["id"]] = app

        return registered

    def information(self, application_id):
        app = self.applications().get(application_id)

        if app is None:
            raise APIError(
                f"Application not registered: {application_id}"
            )

        return app

    def launch(self, application_id, document=None,
               appliance=False):

        app = self.information(application_id)
        backend = self.backends.get(app["environment"])

        if backend is None or not backend.available:
            raise APIError(
                f"Runtime unavailable: {app['environment']}"
            )

        if app.get("runtime_profile") in ISOLATED_PROFILES:
            from .runtime import launch_isolated

            return launch_isolated(
                self,
                backend,
                app,
                document=document,
                appliance=appliance
            )

        if document is not None:
            document = Path(document).resolve(strict=True)

            if not document.is_file():
                raise APIError("Document is not a regular file.")

            if not os.access(document, os.R_OK):
                raise APIError("Document is not readable.")

        return backend.launch(
            app,
            document=document,
            appliance=appliance
        )

    def request(self, request):

        if request.get("version") != API_VERSION:
            raise APIError("Unsupported User API version.")

        operation = request.get("operation")

        if operation in (
            "documents.folders",
            "documents.files",
            "documents.import_text",
            "documents.export_text"
        ):
            permission = PermissionRequest.from_request(request)

            if self.authorizer(permission) is not True:
                raise PermissionDenied(
                    "User Space access was not authorized."
                )

            if operation == "documents.folders":
                return self.documents.folders(
                    permission.folder
                )

            if operation == "documents.files":
                return self.documents.files(
                    permission.folder
                )

            if operation == "documents.import_text":
                return self.documents.import_text(
                    permission.folder,
                    permission.filename
                )

            return self.documents.export_text(
                permission.folder,
                permission.filename,
                request["text"]
            )

        if operation == "applications.list":
            return list(self.applications().values())

        if operation == "applications.info":
            return self.information(request["application"])

        if operation in (
            "applications.launch",
            "applications.open"
        ):
            document = request.get("document")

            if operation == "applications.open" and not document:
                raise APIError("A document is required.")

            return self.launch(
                request["application"],
                document=document,
                appliance=request.get("appliance", False)
            )

        if operation == "environments.list":
            return {
                name: {"available": backend.available}
                for name, backend in self.backends.items()
            }

        raise APIError(f"Unsupported operation: {operation}")
