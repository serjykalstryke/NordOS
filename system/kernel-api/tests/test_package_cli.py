import contextlib
import io
import json
import unittest

from unittest.mock import patch

from nord_user_api.package_cli import (
    argument_parser,
    main,
)


class NativePackageCommandTest(unittest.TestCase):

    def test_prepare_arguments(self):
        arguments = argument_parser().parse_args(
            ["prepare", "Editor.app"]
        )

        self.assertEqual(
            arguments.operation, "prepare"
        )

        self.assertEqual(
            arguments.bundle, "Editor.app"
        )

    def test_publish_arguments(self):
        arguments = argument_parser().parse_args([
            "publish",
            "transaction-example",
            "a" * 64
        ])

        self.assertEqual(
            arguments.transaction,
            "transaction-example"
        )

        self.assertEqual(arguments.sha256, "a" * 64)

    @patch(
        "nord_user_api.package_cli.os.geteuid",
        return_value=1000
    )
    def test_unauthorized_request_rejected(self, uid):
        output = io.StringIO()

        with contextlib.redirect_stdout(output):
            result = main(["pending"])

        self.assertEqual(result, 1)
        self.assertFalse(
            json.loads(output.getvalue())["ok"]
        )


if __name__ == "__main__":
    unittest.main()
