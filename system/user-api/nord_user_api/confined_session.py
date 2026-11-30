"""Private User API communication for confined applications."""

import json
import socket
import threading

from .api import API_VERSION
from .permissions import PermissionDenied


from .large_requests import (
    MAX_MESSAGE_BYTES,
    receive_request,
)

ALLOWED_OPERATIONS = {
    "documents.folders": {
        "version", "operation", "folder"
    },
    "documents.export_text": {
        "version", "operation", "folder",
        "filename", "text"
    },
}


def failure(message):
    return {
        "version": API_VERSION,
        "ok": False,
        "error": message,
    }


class SessionBroker:

    def __init__(self, user_api, application_id):
        if (
            not isinstance(application_id, str)
            or not application_id.strip()
            or len(application_id) > 200
            or any(ord(c) < 32 for c in application_id)
        ):
            raise ValueError("Invalid application identity.")

        self._user_api = user_api
        self._application_id = application_id

    def handle(self, message, *, max_bytes=MAX_MESSAGE_BYTES):
        if len(message) > max_bytes:
            return failure("Request too large.")

        try:
            request = json.loads(message)

            if not isinstance(request, dict):
                return failure("Invalid request.")

            if (
                type(request.get("version")) is not int
                or request["version"] != API_VERSION
            ):
                return failure("Unsupported API version.")

            operation = request.get("operation")

            if not isinstance(operation, str):
                return failure("Invalid operation.")

            allowed = ALLOWED_OPERATIONS.get(operation)

            if allowed is None:
                return failure("Operation not permitted.")

            # The application cannot supply an identity
            # or additional runtime privileges.

            if not request.keys() <= allowed:
                return failure("Unexpected request fields.")

            request["application"] = self._application_id

            result = self._user_api.request(request)

            return {
                "version": API_VERSION,
                "ok": True,
                "result": result,
            }

        except PermissionDenied:
            return failure("User authorization denied.")

        except Exception:
            return failure("User API request failed.")

    def serve(self, channel):
        channel.settimeout(1.0)

        while True:
            try:
                message, limit = receive_request(channel)
            except socket.timeout:
                continue
            except OSError:
                return
            except ValueError as error:
                response = failure(str(error))
            else:
                if not message:
                    return

                response = self.handle(
                    message,
                    max_bytes=limit
                )

            encoded = json.dumps(response).encode("utf-8")

            if len(encoded) > MAX_MESSAGE_BYTES:
                encoded = json.dumps(
                    failure("Response too large.")
                ).encode("utf-8")

            try:
                if channel.send(encoded) != len(encoded):
                    return
            except OSError:
                return


def run_confined_session(
    user_api,
    kernel_api,
    application_id,
    application_root,
    executable,
    data_root,
    arguments=(),
    *,
    graphical=False,
    gpu=False
):
    """Run an isolated application with a private API channel.

    The trusted launcher must supply a verified identity.
    This helper is not itself an application registrar.
    """

    broker = SessionBroker(user_api, application_id)

    server, client = socket.socketpair(
        socket.AF_UNIX,
        socket.SOCK_SEQPACKET
    )

    with server, client:
        worker = threading.Thread(
            target=broker.serve,
            args=(server,)
        )

        worker.start()

        try:
            capabilities = {}

            if graphical:
                capabilities["graphical"] = True

            if gpu:
                capabilities["gpu"] = True

            return kernel_api.execute_confined(
                application_root,
                executable,
                data_root,
                arguments,
                request_channel=client,
                **capabilities
            )

        finally:
            client.close()

            try:
                server.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

            worker.join()
