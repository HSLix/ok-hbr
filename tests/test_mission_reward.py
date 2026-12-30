import unittest
from types import SimpleNamespace
from unittest.mock import Mock, call

import cv2
import numpy as np

from mission_reward import INCENTIVE_DOT, TABS, MissionRewardTask, has_dot, highlighted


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
        self.task.read = Mock(return_value=[])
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

    def test_no_dots_still_checks_menu(self):
        self.task.run()
        self.task.claim.assert_not_called()
        self.assertEqual(self.task.tap.call_args_list, [
            call(74, 640), call(640, 286), call(52, 50), call(100, 510)])

    def test_menu_ocr(self):
        self.task.read.return_value = [SimpleNamespace(name="任务", x=100, y=200, width=40, height=20)]
        self.task.precise_click = Mock()
        self.task.open_missions()
        self.task.precise_click.assert_called_once_with(120, 210)
        self.task.tap.assert_not_called()

    def test_incentive_only_once(self):
        dot(self.frame, *INCENTIVE_DOT)
        self.task.run()
        self.task.claim.assert_called_once_with("激励任务")
        self.assertEqual(self.task.tap.call_args_list[-3:], [
            call(275, 230), call(52, 50), call(100, 510)])

    def test_all_tabs_and_monthly_return(self):
        dot(self.frame, *INCENTIVE_DOT)
        for _, marker in TABS.values():
            dot(self.frame, *marker)
        self.task.run()
        self.assertEqual(self.task.claim.call_args_list, [
            call("日常任务"), call("每周任务"), call("累计"), call("挑战"),
            call("活动"), call("限时"), call("每月任务"), call("激励任务")])
        self.assertEqual(self.task.tap.call_args_list, [
            call(74, 640), call(640, 286), call(336, 143), call(538, 143),
            call(740, 143), call(942, 143), call(1144, 143), call(1176, 51),
            call(52, 50), call(52, 50), call(275, 230), call(52, 50), call(100, 510)])

    def test_delayed_entry_only_clicks_once(self):
        dot(self.frame, 427, 129, 5)
        self.task.menu_page = Mock(return_value=True)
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
        self.assertEqual(self.task.tap.call_args_list, [
            call(74, 640), call(640, 286), call(336, 143), call(52, 50), call(100, 510)])

    def test_entry_timeout_stops(self):
        self.task.wait_until.side_effect = [True, True, None]
        with self.assertRaisesRegex(RuntimeError, "超时"):
            self.task.run()
        self.assertEqual(self.task.wait_until.call_args.kwargs["time_out"], 60)
        self.assertEqual(self.task.tap.call_args_list, [call(74, 640), call(640, 286)])
        self.task.claim.assert_not_called()

    def test_only_confirm_success_dialog(self):
        ok = SimpleNamespace(name="OK")
        self.task.read = Mock(return_value=[ok])
        self.assertIsNone(self.task.reward_ok())
        self.task.text_at = Mock(return_value="成功领取以下奖励")
        self.assertIs(self.task.reward_ok(), ok)
        self.task.read.return_value = [ok, ok]
        self.assertIsNone(self.task.reward_ok())
