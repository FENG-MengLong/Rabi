import unittest
from unittest.mock import patch

from Instruments.ThorCam import sdk


class PlatformTests(unittest.TestCase):
    @patch.object(sdk.platform, "system", return_value="Windows")
    @patch.object(sdk.subprocess, "run")
    def test_windows_diagnostics_does_not_probe_linux_usb(self, run, _system):
        info = sdk.diagnostics()
        self.assertNotIn("LD_LIBRARY_PATH", info)
        self.assertIn("Windows", info["setup"])
        run.assert_not_called()

    @patch.object(sdk.platform, "system", return_value="Linux")
    @patch.object(sdk.subprocess, "run")
    def test_linux_diagnostics_probes_usb(self, run, _system):
        run.return_value.stdout = "Bus 002 Device 004: ID 1313:4002 ThorLabs TSI\n"
        info = sdk.diagnostics()
        self.assertIn("LD_LIBRARY_PATH", info)
        self.assertIn("1313:4002", info["thorlabs_usb"])
        self.assertEqual(len(info["usb_permissions"]), 1)
        run.assert_called_once()

    @patch.object(sdk.platform, "system", return_value="Darwin")
    def test_unsupported_platform(self, _system):
        with self.assertRaisesRegex(sdk.SDKUnavailable, "Unsupported camera platform"):
            sdk.load_sdk()
