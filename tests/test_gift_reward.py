import unittest
from types import SimpleNamespace
from unittest.mock import Mock, call

import numpy as np

from gift_reward import GiftRewardTask, bottom_time, scrollbar


def label(text, y, x=510):
    return SimpleNamespace(name=text, x=x, y=y, height=16, width=40)


class GiftTests(unittest.TestCase):
    def setUp(self):
        self.frame = np.zeros((720, 1280, 3), np.uint8)
        self.task = GiftRewardTask(executor=Mock(frame=self.frame), app=None)
        for name in ("tap", "precise_click", "sleep", "log_info", "info_set",
                     "check_dialogs", "drag_vertical", "on_home", "gift_page"):
            setattr(self.task, name, Mock())
        self.task.wait_until = Mock(side_effect=lambda condition, **kw: condition())
        self.task.read = Mock(return_value=[label("还剩7天", 530)])

    def test_bottom_row_only(self):
        rows = [label("2小时", 530, 560), label("还剩29天", 215), label("还剩", 531)]
        self.assertEqual(bottom_time(rows), "还剩2小时")
        self.assertIsNone(bottom_time([label("还剩7天", 215), label("还剩", 340)]))

    def test_claim_once_then_scroll(self):
        self.frame[620:645, 1000:1040] = (129, 85, 176)
        self.frame[140:190, 1212:1220] = (152, 164, 168)
        self.task.text_at = Mock(side_effect=["确定要统一领取以下的礼物吗？", "领取"])
        self.task.reward_ok = Mock(return_value=label("OK", 600, 620))

        def drag(*args):
            self.task.precise_click.assert_called_once_with(640, 608)
            self.frame[140:190] = 0
            self.frame[530:580, 1212:1220] = (152, 164, 168)
            return True

        self.task.drag_vertical.side_effect = drag
        self.task.run()
        self.assertEqual(self.task.tap.call_args_list, [
            call(290, 645), call(1100, 633), call(800, 605), call(52, 50)])
        self.task.drag_vertical.assert_called_once_with(1216, 164.5, 590)
        self.task.info_set.assert_called_once_with("礼物最早过期", "还剩7天")

    def test_no_scrollbar_or_disabled_button(self):
        self.task.run()
        self.task.drag_vertical.assert_not_called()
        self.assertEqual(self.task.tap.call_args_list, [call(290, 645), call(52, 50)])
        self.task.info_set.assert_called_once_with("礼物最早过期", "还剩7天")

    def test_interrupted_scroll_skips_expiry(self):
        self.frame[140:190, 1212:1220] = 160
        self.task.drag_vertical.return_value = False
        self.task.check_expiry()
        self.task.drag_vertical.assert_called_once()
        self.task.read.assert_not_called()

    def test_scroll_failed(self):
        self.frame[140:190, 1212:1220] = 160
        with self.assertRaisesRegex(RuntimeError, "未滚动到底部"):
            self.task.check_expiry()
        self.assertEqual(self.task.drag_vertical.call_count, 2)
        self.task.read.assert_not_called()

    def test_already_at_bottom(self):
        self.frame[530:580, 1212:1220] = 160
        self.assertGreaterEqual(scrollbar(self.frame)[1], 575)
        self.task.check_expiry()
        self.task.drag_vertical.assert_not_called()

    def test_unrelated_confirmation(self):
        self.task.text_at = Mock(return_value="确定要领取任务奖励吗")
        self.assertFalse(self.task.confirm_dialog())

    def test_empty(self):
        self.task.read = Mock(side_effect=[[], [label("暂无礼物", 350)]])
        self.task.check_expiry()
        self.task.info_set.assert_called_once_with("礼物最早过期", "无剩余礼物")
