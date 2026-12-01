import json
import unittest

from nord_user_api.api import API_VERSION
from nord_user_api.confined_session import SessionBroker

from nord_user_api.resource_grants import (
    ExecutionIdentity,
    AccessMode,
    GrantLifetime,
    ResourcePermissionError,
)


class MockUserAPI:

    def __init__(self):
        self.requests = []

    def request(self, request):
        self.requests.append(request)
        return []


class ExecutionIdentityTest(unittest.TestCase):

    def setUp(self):
        self.api = MockUserAPI()

        self.broker = SessionBroker(
            self.api, "nord.editor"
        )

    def request(self, **extra):
        request = {
            "version": API_VERSION,
            "operation": "documents.files",
            "folder": "",
        }

        request.update(extra)

        return self.broker.handle(
            json.dumps(request).encode()
        )

    def test_unique_execution_identity(self):
        second = SessionBroker(
            self.api, "nord.editor"
        )

        self.assertNotEqual(
            self.broker.execution_identity,
            second.execution_identity
        )

    def test_stable_execution_identity(self):
        identity = self.broker.execution_identity

        self.request()
        self.request()

        self.assertEqual(
            identity,
            self.broker.execution_identity
        )

    def test_application_identity_assigned_by_broker(self):
        self.assertTrue(self.request()["ok"])

        self.assertEqual(
            self.api.requests[0]["application"],
            "nord.editor"
        )

    def test_application_identity_spoofing_rejected(self):
        result = self.request(application="chatgpt")

        self.assertFalse(result["ok"])
        self.assertFalse(self.api.requests)

    def test_execution_identity_spoofing_rejected(self):
        result = self.request(session="forged")

        self.assertFalse(result["ok"])
        self.assertFalse(self.api.requests)

    def test_resource_export_not_publicly_available(self):
        result = self.request(
            operation="resources.export"
        )

        self.assertFalse(result["ok"])
        self.assertFalse(self.api.requests)

    def test_session_grant_bound_to_execution(self):
        identity = self.broker.execution_identity

        grant = identity.temporary_file_grant()

        self.assertEqual(grant.application, "nord.editor")
        self.assertEqual(grant.session, identity.session)
        self.assertEqual(grant.access, AccessMode.READ)
        self.assertEqual(
            grant.lifetime,
            GrantLifetime.SESSION
        )

    def test_invalid_identity_rejected(self):
        with self.assertRaises(ResourcePermissionError):
            ExecutionIdentity.create("../untrusted")


if __name__ == "__main__":
    unittest.main()
