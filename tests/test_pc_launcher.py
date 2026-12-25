from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

import numpy as np
import win32con
import win32gui

from pc_launcher import launcher_path, open_game, start_position


class LauncherTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        self.path = root / "HeavenBurnsRed.exe"
        self.path.touch()
        self.game = root / "HeavenBurnsRed Game" / self.path.name
        self.game.parent.mkdir()
        self.game.touch()
        self.task = Mock()
        manager = self.task.executor.device_manager
        manager.get_preferred_device.return_value = {"full_path": str(self.game)}
        for name in ("win32gui", "subprocess.Popen", "_native.load_native", "sleep"):
            mocked = patch("pc_launcher." + name)
            setattr(self, name.split(".")[-1], mocked.start())
            self.addCleanup(mocked.stop)
        self.win32gui.error = win32gui.error
        self.win32gui.FindWindow.return_value = 0
        self.win32gui.IsIconic.return_value = False
        self.win32gui.GetClientRect.return_value = (0, 0, 800, 400)
        session = self.load_native.return_value.WGCSession.return_value
        session.wait.return_value = np.zeros((800, 1600, 4), dtype=np.uint8)
        self.engine = self.task.executor.ocr_lib.return_value
        self.points = [(100, 100), (300, 100), (300, 200), (100, 200)]
        self.button = (self.points, ("开始 游戏", 0.95))
        self.engine.ocr.return_value = [[self.button]]

    def test_launch_and_click_once(self):
        with patch("pc_launcher.find_launcher", side_effect=[None, 7, 7]):
            open_game(self.task)
        self.Popen.assert_called_once_with([str(self.path)], cwd=self.path.parent)
        self.assertEqual(self.win32gui.PostMessage.call_count, 3)
        self.win32gui.PostMessage.assert_called_with(7, win32con.WM_LBUTTONUP, 0, (275 << 16) | 500)

    def test_reuse_existing_launcher(self):
        self.engine.ocr.return_value = [[(self.points, ("打开游戏", 0.9999))]]
        with patch("pc_launcher.find_launcher", return_value=7):
            open_game(self.task)
        self.Popen.assert_not_called()
        self.assertEqual(self.win32gui.PostMessage.call_count, 3)

    def test_click_access_denied(self):
        self.win32gui.PostMessage.side_effect = win32gui.error(5, "PostMessage", "拒绝访问")
        with patch("pc_launcher.find_launcher", return_value=7):
            with self.assertRaisesRegex(RuntimeError, "已识别.*管理员权限"):
                open_game(self.task)
        self.Popen.assert_not_called()

    def test_no_direct_launch_if_missing(self):
        self.path.unlink()
        with self.assertRaisesRegex(RuntimeError, "启动器"):
            open_game(self.task)
        self.Popen.assert_not_called()
        with self.assertRaises(RuntimeError):
            launcher_path(self.path)

    def test_update_stops_before_click(self):
        self.engine.ocr.return_value = [[(self.points, ("开始更新", 0.97))]]
        with patch("pc_launcher.find_launcher", return_value=7):
            with self.assertRaisesRegex(RuntimeError, "开始更新"):
                open_game(self.task)
        self.win32gui.PostMessage.assert_not_called()

    def test_ambiguous_or_weak_button(self):
        alternate = (self.points, ("打开游戏", 0.99))
        for boxes in ([self.button, self.button], [self.button, alternate],
                      [(self.points, ("开始游戏", 0.6))], [(self.points, ("打开游戏", 0.6))], []):
            self.engine.ocr.return_value = [boxes]
            self.assertIsNone(start_position(7, self.engine))

    def test_running_game_skips_launcher(self):
        self.win32gui.FindWindow.return_value = 17
        open_game(self.task)
        self.Popen.assert_not_called()
        self.win32gui.PostMessage.assert_not_called()
