import unittest
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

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
        with patch.object(self.task, "require", wraps=self.task.require) as require:
            self.task.run()
        require.assert_any_call(self.task.reward_ok, "未确认礼物领取成功", timeout=120)
        self.assertEqual(self.task.tap.call_args_list, [
            call(290, 645), call(1100, 633), call(800, 605), call(52, 50)])
        self.task.drag_vertical.assert_called_once_with(1216, 164.5, 590)
        self.task.info_set.assert_called_once_with("礼物最早过期", "还剩7天")

    def test_missed_claim_retries_only_on_active_gift_page(self):
        self.frame[620:645, 1000:1040] = (129, 85, 176)
        self.task.confirm_dialog = Mock(side_effect=[False] * 4 + [True])

        def poll(condition, **kwargs):
            clock.return_value = 1
            self.assertFalse(condition())
            clock.return_value = 3
            self.task.gift_page.return_value = False
            self.assertFalse(condition())
            self.task.gift_page.return_value = True
            self.frame[:] = 0
            self.assertFalse(condition())
            self.task.tap.assert_called_once_with(1100, 633)
            self.frame[620:645, 1000:1040] = (129, 85, 176)
            self.assertFalse(condition())
            clock.return_value = 6
            return condition()

        self.task.wait_until.side_effect = poll
        with patch("gift_reward.monotonic", return_value=0) as clock:
            self.task.open_claim_dialog()
        self.assertEqual(self.task.tap.call_args_list, [call(1100, 633)] * 2)

    def test_claim_retries_are_bounded(self):
        self.frame[620:645, 1000:1040] = (129, 85, 176)
        self.task.confirm_dialog = Mock(return_value=False)
        self.task.wait_until.side_effect = lambda condition, **kw: any(
            condition() for _ in range(8))
        with patch("gift_reward.monotonic", side_effect=range(0, 60, 3)):
            with self.assertRaisesRegex(RuntimeError, "统一领取礼物确认框"):
                self.task.open_claim_dialog()
        self.assertEqual(self.task.tap.call_args_list, [call(1100, 633)] * 4)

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
