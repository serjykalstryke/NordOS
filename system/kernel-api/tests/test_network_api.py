import runpy
import sys
import types
import unittest

from unittest.mock import Mock, patch

from nord_kernel_api import KernelAPI
from nord_kernel_api.adapters.linux import LinuxKernelAdapter


class NetworkAPITest(unittest.TestCase):

    def test_kernel_independent_network_service(self):
        adapter = Mock()
        service = Mock()

        adapter.network_service.return_value = service

        api = KernelAPI(adapter)

        self.assertIs(api.network_service(), service)

        adapter.network_service.assert_called_once_with()

    def test_linux_network_adapter(self):
        module_name = (
            "nord_kernel_api.adapters.linux_network"
        )

        module = types.ModuleType(module_name)
        service = Mock()

        module.NetworkService = Mock(
            return_value=service
        )

        with patch.dict(
            sys.modules,
            {module_name: module}
        ):
            api = KernelAPI(LinuxKernelAdapter())

            self.assertIs(
                api.network_service(), service
            )

        module.NetworkService.assert_called_once_with()

    def test_typewriter_network_library(self):
        service = Mock()

        with patch.object(
            KernelAPI,
            "network_service",
            return_value=service
        ) as request, patch.object(
            sys, "path", sys.path.copy()
        ):
            library = runpy.run_path(
                "implementations/typewriteros/"
                "system/library/network.py"
            )

            self.assertIs(
                library["NetworkService"](),
                service
            )

        request.assert_called_once_with()

    def test_legacy_network_import(self):
        module = types.ModuleType("library.network")
        module.NetworkService = Mock()

        with patch.dict(
            sys.modules,
            {"library.network": module}
        ):
            legacy = runpy.run_path(
                "implementations/typewriteros/"
                "system/platform/linux/network.py"
            )

        self.assertIs(
            legacy["NetworkService"],
            module.NetworkService
        )


if __name__ == "__main__":
    unittest.main()
