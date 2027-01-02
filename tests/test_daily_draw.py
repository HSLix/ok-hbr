import unittest
from pathlib import Path
from types import SimpleNamespace
from tempfile import TemporaryDirectory
from unittest.mock import Mock, call, patch

import numpy as np
from PIL import Image

from app_notifications import LOTTERY_RESULT, reminder_image, reminder_toast_xml
from daily_draw import DailyDrawTask


class DailyDrawTests(unittest.TestCase):
    def setUp(self):
        self.task = DailyDrawTask(executor=Mock(), app=None)
        self.task.executor.method.width = 1280
        self.task.executor.method.height = 720
        self.task.tap = Mock()

    def test_only_available_draw_in_same_column(self):
        for count, remaining, expected in [
            ("抽取1次", "还有1次免费", (808, 1)),
            ("抽取10次", "还有1次免费", (808, 10)),
            ("抽取1次", "还有0次免费", None),
        ]:
            labels = {(700, 399): "每日1次免费", (708, 441): count,
                      (708, 365): remaining, (844, 441): "抽取1次"}
            self.task.text_at = lambda x, y, *_: labels.get((x, y), "")
            self.assertEqual(self.task.free_draw(set()), expected)
            self.assertIsNone(self.task.free_draw({(808, 1), (808, 10)}))

    def test_retry_then_repeat_draw_types_across_pools(self):
        t = self.task
        t.on_home = Mock(return_value=True)
        t.entrance = Mock(return_value=Mock(x=1, y=1, width=2, height=2))
        t.precise_click = Mock()
        t.wait_for_screen = Mock(side_effect=lambda check, **kw: check())
        t.result = Mock(return_value=True)
        t.sleep = Mock()
        pools = [{808: 1}, {944: 10}, {808: 1, 1080: 10}]
        index = 0
        t.card = lambda: np.array([index * 100])
        t.executor.frame = np.zeros((720, 1280, 3), np.uint8)

        def tap(x, y):
            nonlocal index
            if y == 440:
                pools[index].pop(x)
            elif x == 800:
                index = len(pools) - 1  # 模拟抽完自动跳到末池
            elif x == 866 and t.tap.call_args_list.count(call(866, 601)) > 1:
                index = min(index + 1, len(pools) - 1)
            elif y == 686:
                selected = 355 if x == 294 else 50
                t.executor.frame[:] = 0
                t.executor.frame[682:691, selected-5:selected+5] = (119, 79, 168)
                if x == 108:
                    index = 0

        t.tap.side_effect = tap

        def text(x, y, *_):
            if y == 665:
                return "普通扭蛋"
            count = pools[index].get(x + (108 if y == 399 else 100))
            if count:
                return {365: "还有1次免费", 399: "每日1次免费", 441: f"抽取{count}次"}[y]
        t.text_at = text
        t.read = Mock(side_effect=[[SimpleNamespace(name=label)] for n in [1, 10] * 2
                                   for label in (f"是否使用0个晶石购买0GP，并进行{n}次扭蛋？", "取消")])
        t.run_task()
        reset = [(800, 548), (294, 686), (108, 686)]
        right = [(866, 601)]
        self.assertEqual([c.args for c in t.tap.call_args_list],
                         [(808, 440)] + reset + right * 2 +
                         [(944, 440)] + reset + right * 2 +
                         [(808, 440)] + reset + right * 2 +
                         [(1080, 440)] + reset + right * 4 + [(52, 52)])
        self.assertEqual(t.result.call_count, 4)
        self.assertEqual(pools, [{}, {}, {}])

    def test_reset_requires_selected_tab(self):
        t = self.task
        t.executor.frame = np.zeros((720, 1280, 3), np.uint8)
        t.wait_for_screen = Mock(side_effect=lambda check, **kw: check())
        with self.assertRaisesRegex(RuntimeError, "探索券扭蛋"):
            t.reset_lottery()
        t.tap.assert_called_once_with(294, 686)

    def test_single_draw_ignores_button_border_noise(self):
        self.task.lottery_labels = Mock(side_effect=[
            ["是否使用0个晶石购买0GP，并进行1次扭蛋？"], ["取消"], ["C", "1连抽"]])
        self.assertEqual(self.task.confirm_draw(1), "confirmed")
        self.assertEqual(self.task.lottery_labels.call_count, 2)
        self.task.tap.assert_called_once_with(800, 548)

    def test_nonzero_or_missing_crystal_cost_cancelled(self):
        for cost in ("10", "100", "300", ""):
            with self.subTest(cost=cost):
                self.task.tap.reset_mock()
                self.task.lottery_labels = Mock(side_effect=[
                    [f"是否使用{cost}个晶石购买0GP，并进行1次扭蛋？"], ["取消"]])
                self.assertEqual(self.task.confirm_draw(1), "cancelled")
                self.task.tap.assert_called_once_with(480, 548)

    def test_zero_crystals_ignores_gp_and_count(self):
        for prompt in ("是否使用0个晶石购买3000GP，并进行1次扭蛋？", "使用0个晶石进行扭蛋"):
            with self.subTest(prompt=prompt):
                self.task.tap.reset_mock()
                self.task.lottery_labels = Mock(side_effect=[[prompt], ["取消"]])
                self.assertEqual(self.task.confirm_draw(10), "confirmed")
                self.task.tap.assert_called_once_with(800, 548)

    def test_animation_skip_is_not_a_result(self):
        self.task.sleep = Mock()
        self.task.text_at = Mock(return_value="SKIP")
        for _ in range(2):
            self.assertFalse(self.task.result())
        self.assertEqual(self.task.tap.call_count, 2)

    def test_advance_without_skip_only_during_animation(self):
        t = self.task
        t.sleep = Mock()
        t.text_at = Mock(return_value="")
        t.lottery_labels = Mock(return_value=[])
        self.assertFalse(t.result())
        t.tap.assert_called_once_with(640, 360)
        t.sleep.assert_called_once_with(1)

        t.tap.reset_mock()
        t.text_at.return_value = "普通扭蛋"
        self.assertFalse(t.result())
        t.text_at.return_value = ""
        t.lottery_labels.side_effect = [["扭蛋结果"], []]
        self.assertFalse(t.result())
        t.tap.assert_not_called()

    def test_both_results_in_final_preview(self):
        with TemporaryDirectory() as folder, patch("app_notifications.LOTTERY_DIR", Path(folder)):
            self.task.read = Mock(side_effect=lambda x, *_: [
                SimpleNamespace(name="扭蛋结果" if x == 50 else "OK")])
            for value in (0, 255):
                self.task.executor.frame = np.full((720, 1280, 3), value, np.uint8)
                self.assertTrue(self.task.dismiss_lottery_result(self.task.lottery_labels(50, 5, 250, 86)))
            message = f"扭蛋结果：{self.task.info[LOTTERY_RESULT]}"
            self.assertEqual(len(list(Path(folder).glob("*.png"))), 2)
            path = reminder_image(message)
            self.assertIn(path.as_uri(), reminder_toast_xml(message))
            with Image.open(path) as image:
                self.assertEqual(image.size, (960, 1080))
                self.assertEqual(image.getpixel((10, 10))[0], 0)
                self.assertEqual(image.getpixel((10, 600))[0], 255)

