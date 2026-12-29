import unittest
from pathlib import Path
from types import SimpleNamespace
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

import numpy as np
from PIL import Image

from app_notifications import LOTTERY_RESULT, reminder_image, reminder_toast_xml
from daily_draw import DailyDrawTask


class DailyDrawTests(unittest.TestCase):
    def setUp(self):
        self.task = DailyDrawTask(executor=Mock(), app=None)
        self.task.tap = Mock()

    def test_only_available_single_in_same_column(self):
        for count, remaining, expected in [
            ("抽取1次", "还有1次免费", 808),
            ("抽取10次", "还有1次免费", None),
            ("抽取1次", "还有0次免费", None),
        ]:
            labels = {(700, 399): "每日1次免费", (708, 441): count,
                      (708, 365): remaining, (844, 441): "抽取1次"}
            self.task.text_at = lambda x, y, *_: labels.get((x, y), "")
            self.assertEqual(self.task.free_single(), expected)

    def test_paid_confirmation_cancelled(self):
        self.task.read = Mock(side_effect=[[SimpleNamespace(name=label)] for label in (
            "是否使用300个晶石购买300GP，并进行1次扭蛋？", "取消", "1连抽")])
        self.assertEqual(self.task.handle_login_lottery(1), "cancelled")
        self.task.tap.assert_called_once_with(480, 548)

    def test_both_results_in_final_preview(self):
        with TemporaryDirectory() as folder, patch("app_notifications.LOTTERY_DIR", Path(folder)):
            self.task.read = Mock(side_effect=lambda x, *_: [
                SimpleNamespace(name="扭蛋结果" if x == 50 else "OK")])
            for value in (0, 255):
                self.task.executor.frame = np.full((720, 1280, 3), value, np.uint8)
                self.assertEqual(self.task.handle_login_lottery(skip=True), "result")
            message = f"扭蛋结果：{self.task.info[LOTTERY_RESULT]}"
            self.assertEqual(len(list(Path(folder).glob("*.png"))), 2)
            path = reminder_image(message)
            self.assertIn(path.as_uri(), reminder_toast_xml(message))
            with Image.open(path) as image:
                self.assertEqual(image.size, (960, 1080))
                self.assertEqual(image.getpixel((10, 10))[0], 0)
                self.assertEqual(image.getpixel((10, 600))[0], 255)

