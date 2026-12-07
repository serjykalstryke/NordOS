import os
import unittest

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from nord_user_api.permission_manager import PermissionManager
from nord_user_api.linux_resource_execution import LinuxResourceExecution
from nord_user_api.resource_grants import ResourcePermissionError


class PermissionReconciliationTest(unittest.TestCase):

    def setUp(self):
        self.permissions = Mock()
        self.permissions.revoke_connection.return_value = 1
        self.permissions.list_permissions.return_value = [
            {"id": 1, "connection_id": "active-connection"},
            {"id": 2, "connection_id": "missing-connection"},
            {"id": 3, "connection_id": "revoked-connection"},
            {"id": 4, "connection_id": None},
        ]

        self.connections = Mock()
        self.connections.list_connections.return_value = [
            {"id": "active-connection", "state": "active"},
            {"id": "revoked-connection", "state": "revoked"},
        ]

        self.execution = SimpleNamespace(
            identity=SimpleNamespace(
                application="test.application"
            ),
            registry=self.connections,
        )

        self.manager = PermissionManager(
            lambda permission: False,
            self.permissions,
        )

    def test_stale_permissions_are_revoked(self):
        result = self.manager.reconcile_execution(
            self.execution
        )

        self.assertEqual(result, 2)

        self.permissions.revoke_connection.assert_any_call(
            "missing-connection"
        )

        self.permissions.revoke_connection.assert_any_call(
            "revoked-connection"
        )

        self.assertEqual(
            self.permissions.revoke_connection.call_count,
            2,
        )

    def test_active_permissions_are_preserved(self):
        self.manager.reconcile_execution(self.execution)

        revoked = [
            call.args[0]
            for call in self.permissions.revoke_connection.call_args_list
        ]

        self.assertNotIn("active-connection", revoked)

    def test_unrecorded_active_connection_is_revoked(self):
        self.connections.list_connections.return_value = [{
            "id": "unrecorded-connection",
            "application": "test.application",
            "state": "active",
        }]

        self.permissions.list_permissions.return_value = []
        self.execution.adapter = Mock()

        self.manager.reconcile_execution(self.execution)

        self.connections.revoke.assert_called_once_with(
            "unrecorded-connection",
            self.execution.adapter,
        )

        self.permissions.revoke_connection.assert_called_once_with(
            "unrecorded-connection"
        )

    def test_unrecorded_connection_revocation_failure_fails_closed(self):
        self.connections.list_connections.return_value = [{
            "id": "unrecorded-connection",
            "application": "test.application",
            "state": "active",
        }]

        self.permissions.list_permissions.return_value = []
        self.execution.adapter = Mock()
        self.connections.revoke.side_effect = RuntimeError(
            "Revocation failed"
        )

        with self.assertRaises(ResourcePermissionError):
            self.manager.reconcile_execution(self.execution)


    def test_missing_execution_is_rejected(self):
        self.assertFalse(
            self.manager.reconcile_execution(None)
        )

    def test_registry_failure_fails_closed(self):
        self.connections.list_connections.side_effect = (
            RuntimeError("Registry unavailable")
        )

        with self.assertRaises(ResourcePermissionError):
            self.manager.reconcile_execution(self.execution)


class ExecutionLifecycleReconciliationTest(unittest.TestCase):

    def test_permissions_reconciled_before_session_starts(self):
        events = []

        registry = Mock()
        registry.reconcile.side_effect = (
            lambda *args: events.append("connections")
        )

        adapter = Mock()
        adapter.transport.mount_point.return_value = (
            Path("/run/user")
            / str(os.getuid())
            / "doc"
        )
        adapter.list_connections.return_value = []

        manager = Mock()
        manager.reconcile_execution.side_effect = (
            lambda execution: events.append("permissions")
        )

        with patch(
            "nord_user_api.linux_resource_execution.ResourceSession"
        ) as session_class:

            session = session_class.return_value
            session.__enter__.side_effect = (
                lambda: events.append("session")
            )

            execution = LinuxResourceExecution(
                "test.application",
                registry=registry,
                adapter=adapter,
                permission_manager=manager,
            )

            execution.__enter__()

            self.assertEqual(
                events,
                ["connections", "permissions", "session"],
            )

            manager.reconcile_execution.assert_called_once_with(
                execution
            )


if __name__ == "__main__":
    unittest.main()
