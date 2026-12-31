import os
import unittest
from unittest.mock import patch

from main import configure_windows_capture


@unittest.skipUnless(os.name == "nt", "Windows capture")
class WindowsCaptureTests(unittest.TestCase):
    def test_build_thresholds(self):
        from ok import _filter_windows_capture_methods
        from ok.rotypes.Windows.Graphics.Capture import GraphicsCaptureSession as Session
        from ok.util import win32_window as probe, window

        cursor = Session.IsCursorCaptureEnabled
        for build in (18361, 18362, 18363, 19041, 19045, 20347, 20348, 26100):
            with (
                self.subTest(build=build),
                patch.object(probe, "WINDOWS_BUILD_NUMBER", build),
                patch.object(probe, "WGC_NO_BORDER_MIN_BUILD", 20348),
                patch.object(Session, "IsCursorCaptureEnabled", cursor),
                patch("ok.rotypes.roapi.GetActivationFactory") as factory,
            ):
                configure_windows_capture()
                config = {"capture_method": ["WGC", "BitBlt"]}
                methods = _filter_windows_capture_methods(config, window.windows_graphics_available)
                self.assertEqual(methods, ["WGC", "BitBlt"] if build >= 18362 else ["BitBlt"])
                self.assertEqual(window.WGC_NO_BORDER_MIN_BUILD, 20348)
                self.assertEqual(Session.IsCursorCaptureEnabled is not cursor, 18362 <= build < 19041)
                factory.side_effect = OSError("WGC unavailable")
                self.assertEqual(_filter_windows_capture_methods(
                    config, window.windows_graphics_available), ["BitBlt"])
