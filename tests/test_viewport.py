import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np
import win32con

from daily_stamina import OrbTask, detail_rows
from home import HomeTask
from game_window import GameWindows
from viewport import Viewport


class ViewportTests(unittest.TestCase):
    def setUp(self):
        self.gui = self.enterContext(patch("game_window.win32gui"))
        self.gui.IsWindow.return_value = True
        self.gui.GetClassName.return_value = "UnityWndClass"
        self.owner = self.enterContext(patch("game_window.win32process.GetWindowThreadProcessId"))
        self.owner.return_value = (23, 42)
        self.windows = GameWindows()
        self.enterContext(patch("home.game_windows", self.windows))
        self.window = Mock(hwnd=123, width=2560, height=1440)
        self.method = SimpleNamespace(width=2560, height=1440, hwnd_window=self.window)
        self.task = HomeTask(executor=Mock(method=self.method), app=None)
        self.task.sleep = Mock()
        self.task.log_info = Mock()
        self.task.precise_click = Mock()
        self.task.ocr = Mock(return_value=[])

    def test_switch_monitors(self):
        for w, h, expected in [(3840, 2160, (294, 638)),
                               (2560, 1440, (196, 425)), (1920, 1080, (147, 319)),
                               (1366, 768, (105, 227))]:
            with self.subTest(size=(w, h)):
                self.method.width, self.method.height = w, h
                self.task.tap(98, 638 / 3)
                self.task.precise_click.assert_called_with(*expected)
        self.window.try_resize_to.assert_not_called()

    def test_ocr_crop_and_rows_share_layout(self):
        vp = self.task.viewport
        self.task.read(100, 200, 400, 500)
        args = self.task.ocr.call_args.kwargs
        self.assertAlmostEqual(args["y"], 400 / 1440)
        self.assertAlmostEqual(args["to_y"], 1000 / 1440)
        frame = np.zeros((1440, 2560, 3), np.uint8)
        frame[400:1000, 200:800] = 123
        crop = vp.crop(frame, 100, 200, 400, 500)
        self.assertEqual(crop.shape, (600, 600, 3))
        self.assertTrue((crop == 123).all())
        self.assertEqual(vp.inverse(200, 400), (100, 200))
        boxes = [SimpleNamespace(name="群山重锤", y=540, height=40),
                 SimpleNamespace(name="详情", y=580, height=40)]
        self.assertEqual(detail_rows(boxes, vp), {"群山重锤": 300})

    def test_resize_waits_for_fresh_capture(self):
        self.method.width, self.method.height = 2560, 1600
        self.window.width, self.window.height = 1280, 720

        def frames():
            yield SimpleNamespace(shape=(1600, 2560, 3))
            self.method.width, self.method.height = 1280, 720
            yield SimpleNamespace(shape=(720, 1280, 3))

        self.task.executor.next_frame.side_effect = frames()
        self.task.tap(100, 200)
        self.window.try_resize_to.assert_called_once_with([(1280, 720)], force=True)
        self.task.precise_click.assert_called_once_with(100, 200)
        self.assertEqual(self.task.executor.next_frame.call_count, 2)

    def test_failed_resize_blocks_input(self):
        self.method.width, self.method.height = 1024, 768
        self.window.try_resize_to.return_value = False
        self.task.executor.next_frame.return_value = None
        with self.assertRaisesRegex(RuntimeError, "1280×720"):
            self.task.tap(640, 360)
        self.task.precise_click.assert_not_called()

    def test_exit_restores_first_placement_once(self):
        self.gui.GetWindowPlacement.side_effect = ["original", "resized"]
        self.gui.GetWindowLong.side_effect = [win32con.WS_VISIBLE, 20]
        self.windows.resize(self.window)
        self.windows.resize(self.window)
        self.windows.stop()
        self.windows.stop()
        self.gui.SetWindowPlacement.assert_called_once_with(123, "original")
        self.assertEqual([c.args[-1] for c in self.gui.SetWindowLong.call_args_list], [win32con.WS_VISIBLE, 20])

    def test_auto_reads_16_9_frame_after_resize(self):
        self.method.width, self.method.height = 2560, 1600
        task = OrbTask(executor=self.task.executor, app=None)
        task.sleep = task.log_info = Mock()
        task.ocr = Mock(return_value=[SimpleNamespace(x=200, name="AUTO ON")])

        def capture(time_out):
            self.method.width, self.method.height = 1280, 720
            self.window.width, self.window.height = 1280, 720
            return SimpleNamespace(shape=(720, 1280, 3))

        task.executor.next_frame.side_effect = capture
        self.assertEqual(task.auto_state(), "AUTOON")
        self.window.try_resize_to.assert_called_once_with([(1280, 720)], force=True)
        self.assertAlmostEqual(task.ocr.call_args.kwargs["y"], 15 / 720)

    def test_reused_handle_is_ignored(self):
        self.windows.resize(self.window)
        self.owner.return_value = (24, 43)
        self.windows.stop()
        self.gui.SetWindowPlacement.assert_not_called()
        self.gui.SetWindowLong.assert_not_called()
