import os
import unittest
from unittest.mock import patch

from main import configure_windows_capture


@unittest.skipUnless(os.name == "nt", "Windows capture")
class WindowsCaptureTests(unittest.TestCase):
    def test_disappearing_process_stops_window_lookup(self):
        import psutil
        from ok.util import win32_window as probe

        with (
            patch.object(probe, "get_exe_by_hwnd"),
            patch("win32gui.IsWindow", return_value=True),
            patch("win32process.GetWindowThreadProcessId", return_value=(1, 30944)),
            patch("psutil.Process") as process,
            patch.object(probe.logger, "error") as error,
        ):
            configure_windows_capture()
            proc = process.return_value
            proc.name.side_effect = psutil.NoSuchProcess(30944)
            self.assertEqual(probe.get_exe_by_hwnd(1), ("", "", ""))
            proc.exe.assert_not_called()
            proc.cmdline.assert_not_called()
            error.assert_not_called()
            proc.name.side_effect = None
            proc.name.return_value = "game.exe"
            proc.exe.return_value = "C:/game.exe"
            proc.cmdline.return_value = ["game.exe"]
            self.assertEqual(probe.get_exe_by_hwnd(1), ("game.exe", "C:/game.exe", ["game.exe"]))

    def test_build_thresholds(self):
        from ok import _filter_windows_capture_methods
        from ok.rotypes.Windows.Graphics.Capture import GraphicsCaptureSession as Session
        from ok.util import win32_window as probe, window

        cursor = Session.IsCursorCaptureEnabled
        for build in (18361, 18362, 18363, 19041, 19045, 20347, 20348, 26100):
            with (
                self.subTest(build=build),
                patch.object(probe, "get_exe_by_hwnd"),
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
