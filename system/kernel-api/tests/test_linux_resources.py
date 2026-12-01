import unittest

from nord_kernel_api.api import KernelAPIError

from nord_kernel_api.adapters.linux_resources import (
    validate_identities,
    resource_arguments,
)

from nord_user_api.resource_grants import (
    ExecutionIdentity,
    ResourceGrant,
    ResourceKind,
    AccessMode,
    GrantLifetime,
)


class LinuxResourceMountTest(unittest.TestCase):

    def identities(self, application):
        execution = ExecutionIdentity.create(
            application
        )

        persistent = ResourceGrant(
            application,
            ResourceKind.FILE,
            AccessMode.READ,
            GrantLifetime.PERSISTENT
        )

        return (
            persistent.isolation_identity,
            execution.temporary_file_grant().isolation_identity
        )

    def test_valid_resource_identities(self):
        identities = self.identities("chatgpt")

        self.assertEqual(
            validate_identities(identities),
            identities
        )

    def test_cross_application_identity_rejected(self):
        first = self.identities("chatgpt")
        second = self.identities("nord-write")

        with self.assertRaises(KernelAPIError):
            validate_identities(
                (first[0], second[1])
            )

    def test_arbitrary_host_path_rejected(self):
        with self.assertRaises(KernelAPIError):
            resource_arguments(
                ("/UserSpace", "/KernelSpace")
            )

    def test_portal_root_rejected(self):
        with self.assertRaises(KernelAPIError):
            resource_arguments((
                "/run/user/1000/doc",
                "/run/user/1000/doc/by-app"
            ))

    def test_persistent_identity_as_session_rejected(self):
        persistent, _ = self.identities("chatgpt")

        with self.assertRaises(KernelAPIError):
            validate_identities(
                (persistent, persistent)
            )

    def test_path_traversal_rejected(self):
        persistent, session = self.identities("chatgpt")

        with self.assertRaises(KernelAPIError):
            validate_identities(
                (persistent, session + "/../")
            )

    def test_malformed_request_rejected(self):
        for value in (
            None, "", (), ("one",), (1, 2)
        ):
            with self.assertRaises(KernelAPIError):
                validate_identities(value)


if __name__ == "__main__":
    unittest.main()
