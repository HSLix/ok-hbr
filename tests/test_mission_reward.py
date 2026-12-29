import unittest
from types import SimpleNamespace
from unittest.mock import Mock, call

import cv2
import numpy as np

from mission_reward import HOME_DOT, TABS, MissionRewardTask, has_dot, highlighted


def dot(frame, x, y, radius):
    cv2.circle(frame, (x, y), radius, (166, 41, 246), -1)


class MissionRewardTests(unittest.TestCase):
    def setUp(self):
        self.frame = np.zeros((720, 1280, 3), np.uint8)
        self.task = MissionRewardTask(executor=Mock(frame=self.frame), app=None)
        self.task.tap = Mock()
        self.task.log_info = Mock()
        self.task.wait_until = Mock(return_value=True)
        self.task.claim = Mock()
        self.task.mission_page = Mock(return_value=True)
        self.task.selected = Mock(return_value=True)

    def test_dot_sizes_and_highlight(self):
        self.frame[123:163, 37:236] = (118, 79, 168)
        self.assertTrue(highlighted(self.frame, 70, 143))
        self.assertFalse(has_dot(self.frame, 226, 129, 5))
        dot(self.frame, 226, 129, 5)
        dot(self.frame, 1254, 34, 10)
        for scale in (1, 1.5, 3):
            frame = cv2.resize(self.frame, None, fx=scale, fy=scale)
            self.assertTrue(has_dot(frame, 226, 129, 5))
            self.assertTrue(has_dot(frame, 1254, 34, 10))
            self.assertFalse(has_dot(frame, 226, 129, 10))

    def test_no_home_dot(self):
        dot(self.frame, 322, 614, 10)  # 礼物
        self.task.run()
        self.task.tap.assert_not_called()

    def test_all_tabs_and_monthly_return(self):
        dot(self.frame, *HOME_DOT)
        for _, marker in TABS.values():
            dot(self.frame, *marker)
        self.task.run()
        self.assertEqual(self.task.claim.call_args_list, [
            call("日常任务"), call("每周任务"), call("限时"), call("每月任务")])
        self.assertEqual(self.task.tap.call_args_list, [
            call(393, 645), call(336, 143), call(1144, 143), call(1176, 51),
            call(52, 50), call(52, 50)])

    def test_delayed_entry_only_clicks_once(self):
        dot(self.frame, *HOME_DOT)
        dot(self.frame, 427, 129, 5)
        self.task.check_dialogs = Mock()
        self.task.on_home = Mock(return_value=True)
        self.task.mission_page = Mock(side_effect=[False, False, True])

        def wait(condition, time_out, **kwargs):
            for _ in range(0, time_out, 10):
                if condition():
                    return True

        self.task.wait_until.side_effect = wait
        self.task.run()
        self.task.claim.assert_called_once_with("每周任务")
        self.assertEqual(self.task.tap.call_args_list, [call(393, 645), call(336, 143), call(52, 50)])

    def test_entry_timeout_stops(self):
        dot(self.frame, *HOME_DOT)
        self.task.wait_until.side_effect = [True, None]
        with self.assertRaisesRegex(RuntimeError, "超时"):
            self.task.run()
        self.assertEqual(self.task.wait_until.call_args.kwargs["time_out"], 60)
        self.task.tap.assert_called_once_with(393, 645)
        self.task.claim.assert_not_called()

    def test_only_confirm_success_dialog(self):
        ok = SimpleNamespace(name="OK")
        self.task.read = Mock(return_value=[ok])
        self.assertIsNone(self.task.reward_ok())
        self.task.text_at = Mock(return_value="成功领取以下奖励")
        self.assertIs(self.task.reward_ok(), ok)
        self.task.read.return_value = [ok, ok]
        self.assertIsNone(self.task.reward_ok())
