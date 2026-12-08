import json
import unittest

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from nord_user_api.native_authorizer import NativeAuthorizer


class NativeAuthorizerTest(unittest.TestCase):

    def setUp(self):
        self.authorizer = NativeAuthorizer("/test/permission")
        self.permission = SimpleNamespace(
            application="test.application",
            operation="capabilities.request",
            location="",
            folder="",
            filename="",
        )

    def run_response(self, response, returncode=0):
        return patch(
            "nord_user_api.native_authorizer.subprocess.run",
            return_value=SimpleNamespace(
                returncode=returncode,
                stdout=response,
            ),
        )

    def test_valid_selection(self):
        selected = "/run/user/1000/doc/1234/report.txt"

        with self.run_response(json.dumps({
            "version": 1,
            "approved": True,
            "path": selected,
        })):
            result = self.authorizer.select_file(
                self.permission
            )

        self.assertEqual(result, Path(selected))

    def test_valid_directory_selection(self):
        selected = "/run/user/1000/doc/1234/project"

        with self.run_response(json.dumps({
            "version": 1,
            "approved": True,
            "path": selected,
        })):
            result = self.authorizer.select_directory(
                self.permission
            )

        self.assertEqual(result, Path(selected))

    def test_denied_selection(self):
        with self.run_response("", returncode=1):
            self.assertIsNone(
                self.authorizer.select_file(self.permission)
            )

    def test_invalid_json(self):
        with self.run_response("not-json"):
            self.assertIsNone(
                self.authorizer.select_file(self.permission)
            )

    def test_unsupported_version(self):
        with self.run_response(json.dumps({
            "version": 2,
            "approved": True,
            "path": "/tmp/file",
        })):
            self.assertIsNone(
                self.authorizer.select_file(self.permission)
            )

    def test_unapproved_response(self):
        with self.run_response(json.dumps({
            "version": 1,
            "approved": False,
            "path": "/tmp/file",
        })):
            self.assertIsNone(
                self.authorizer.select_file(self.permission)
            )

    def test_extra_response_fields_rejected(self):
        with self.run_response(json.dumps({
            "version": 1,
            "approved": True,
            "path": "/tmp/file",
            "application": "forged.application",
        })):
            self.assertIsNone(
                self.authorizer.select_file(self.permission)
            )

    def test_relative_path_rejected(self):
        with self.run_response(json.dumps({
            "version": 1,
            "approved": True,
            "path": "documents/file.txt",
        })):
            self.assertIsNone(
                self.authorizer.select_file(self.permission)
            )

    def test_null_path_rejected(self):
        with self.run_response(json.dumps({
            "version": 1,
            "approved": True,
            "path": "/tmp/invalid\x00file",
        })):
            self.assertIsNone(
                self.authorizer.select_file(self.permission)
            )


if __name__ == "__main__":
    unittest.main()
