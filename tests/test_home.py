import unittest
from types import SimpleNamespace
from unittest.mock import Mock, call

import numpy as np

from home import HomeTask


def label(name, x=530, width=220, height=50):
    return SimpleNamespace(name=name, x=x, y=415, width=width, height=height)


class LimitedDialogTests(unittest.TestCase):
    def setUp(self):
        self.frame = np.full((720, 1280, 3), 100, dtype=np.uint8)
        executor = Mock(frame=self.frame, method=SimpleNamespace(width=1280, height=720))
        self.task = HomeTask(executor=executor, app=None)
        self.task.wait_until = lambda condition, **kwargs: condition()
        self.task.ocr = Mock()
        self.task.precise_click = Mock()
        self.task.sleep = Mock()
        self.task.log_info = Mock()
        self.task.check_network = Mock()

    def test_multiple_dialogs_before_page_check(self):
        self.task.ocr.side_effect = [
            [label("限时商店")],
            [label("活 动", 640, 110), label("限 时", 530, 110)],
            [], [],
        ]
        condition = Mock(return_value="home")
        self.assertEqual(self.task.wait_for_screen(condition), "home")
        condition.assert_called_once()
        self.assertEqual(self.task.precise_click.call_args_list, [call(180, 360)] * 2)
        self.assertEqual(self.task.executor.next_frame.call_count, 2)
        self.assertEqual(self.task.check_network.call_count, 3)

    def test_ignore_tabs_small_text_and_unmasked_page(self):
        for box in (label("限时"), label("限时商店", 50), label("限时礼包", height=20),
                    label("获得了以下奖励"), label("活动限时开放")):
            self.task.ocr.return_value = [box]
            self.task.check_dialogs()
        self.frame[:] = 230
        self.task.ocr.return_value = [label("限时活动")]
        self.task.check_dialogs()
        self.task.precise_click.assert_not_called()

    def test_stuck_dialog_is_not_clicked_twice(self):
        self.task.ocr.return_value = [label("限时优惠")]
        condition = Mock()
        with self.assertRaisesRegex(RuntimeError, "未关闭"):
            self.task.wait_for_screen(condition)
        self.task.precise_click.assert_called_once_with(180, 360)
        condition.assert_not_called()

    def test_never_continue_on_stale_frame(self):
        self.task.ocr.return_value = [label("限时活动")]
        self.task.executor.next_frame.return_value = None
        with self.assertRaisesRegex(RuntimeError, "新画面"):
            self.task.check_dialogs(self.frame)

    def test_returns_fresh_frame_for_hourglass_sampling(self):
        self.task.ocr.side_effect = [[label("限时礼包")], [], []]
        fresh = self.frame.copy()
        self.task.executor.next_frame.return_value = fresh
        self.assertIs(self.task.check_dialogs(self.frame), fresh)

    def test_reward_notices_before_page_check(self):
        self.task.ocr.side_effect = [
            [], [label("高昂感质", 620, 130), label("已 获 取", 530, 90)],
            [], [label("已获取高昂感质")],
            [], [],
            [], [label("已获取玩家Rank经验")],
            [], [label("已获得体力石")],
        ] + [[], []] * 4
        self.assertTrue(self.task.wait_for_screen(lambda: True))
        self.assertEqual(self.task.precise_click.call_args_list, [call(640, 360)] * 3)

    def test_ignore_item_status_and_other_dialogs(self):
        for box in (label("已领取"), label("已获取道具", height=15), label("已获得称号", x=100),
                    label("成功领取"), label("点击画面继续")):
            self.task.ocr.return_value = [box]
            self.task.check_dialogs()
        self.task.precise_click.assert_not_called()

    def test_stuck_reward_is_only_clicked_once(self):
        self.task.ocr.return_value = [label("已获取")]
        with self.assertRaisesRegex(RuntimeError, "未关闭"):
            self.task.check_dialogs()
        self.task.precise_click.assert_called_once_with(640, 360)

    def test_claimed_with_continue_prompt(self):
        prompt = label("点击画面继续")
        prompt.y = 490
        self.task.ocr.side_effect = [[], [label("已领取奖励"), prompt]] + [[], []] * 4
        self.task.check_dialogs()
        self.task.precise_click.assert_called_once_with(640, 360)
