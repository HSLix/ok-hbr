import unittest
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

import numpy as np

from home import HomeTask


def label(name, x=530, width=220, height=50):
    return SimpleNamespace(name=name, x=x, y=415, width=width, height=height)


class MouseTests(unittest.TestCase):
    def setUp(self):
        executor = Mock(method=SimpleNamespace(width=1280, height=720))
        self.task = HomeTask(executor=executor, app=None)
        self.task.sleep = Mock()
        self.task.click = Mock()
        self.task.mouse_down = Mock()
        self.task.mouse_up = Mock()
        self.enterContext(patch("home.time.sleep"))
        gui = self.enterContext(patch("home.win32gui"))
        gui.ClientToScreen.side_effect = lambda hwnd, point: point
        self.position = gui.GetCursorPos
        self.move = self.enterContext(patch("home.win32api.SetCursorPos"))
        self.pressed = self.enterContext(patch("home.mouse_pressed", return_value=False))

    def test_click_waits_for_motion_and_release(self):
        target, user = (30, 40), (80, 90)
        self.position.side_effect = [(0, 0), (1, 1), (2, 2)] + [user] * 6 + [target] * 2
        self.pressed.side_effect = [False, True, False, False]
        self.task.precise_click(*target)
        self.assertEqual(self.task.sleep.call_count, 5)
        self.assertEqual(self.move.call_args_list, [call(target), call(target), call(user)])
        self.task.click.assert_called_once_with(*target, down_time=0.12)

    def test_drag_retries_before_mouse_down(self):
        start, end = (10, 20), (10, 30)
        self.position.side_effect = [(0, 0)] * 7 + [start, start, end, end]
        self.assertTrue(self.task.drag_vertical(10, 20, 30))
        self.task.mouse_down.assert_called_once_with(*start)
        self.task.mouse_up.assert_called_once()
        self.assertEqual(self.move.call_args_list, [call(start), call(start), call(end), call((0, 0))])

    def test_interrupted_drag_releases_without_retry(self):
        start, user = (10, 20), (80, 90)
        self.position.side_effect = [(0, 0), start, start, user, user]
        self.assertFalse(self.task.drag_vertical(10, 20, 50))
        self.task.mouse_up.assert_called_once()
        self.assertEqual(self.move.call_args_list, [call(start), call((10, 30))])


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

    def test_tutorial_clicks_ocr_center_once(self):
        self.task.executor.method.width = 3840
        self.task.executor.method.height = 2160
        button = label("教程 结束", 3348, 256, 88)
        button.y = 1975
        self.task.ocr.side_effect = [[], [], [button], [], [], [label("教程结束后")]]
        self.assertTrue(self.task.wait_for_screen(lambda: True))
        self.assertEqual(self.task.ocr.call_args.kwargs["x"], 0.8)
        self.assertEqual(self.task.ocr.call_args.kwargs["y"], 0.87)
        self.task.precise_click.assert_called_once_with(3476, 2019)

    def test_stuck_tutorial_is_not_clicked_twice(self):
        self.task.ocr.return_value = [label("教程结束", 1120, 80)]
        with self.assertRaisesRegex(RuntimeError, "未关闭"):
            self.task.check_dialogs()
        self.task.precise_click.assert_called_once()

    def test_multiple_dialogs_before_page_check(self):
        self.task.ocr.side_effect = [
            [label("限时商店")],
            [label("活 动", 640, 110), label("限 时", 530, 110)],
            [], [], [],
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
        self.task.ocr.side_effect = [[label("限时礼包")], [], [], []]
        fresh = self.frame.copy()
        self.task.executor.next_frame.return_value = fresh
        self.assertIs(self.task.check_dialogs(self.frame), fresh)

    def test_reward_notices_before_page_check(self):
        self.task.ocr.side_effect = [
            [], [label("高昂感质", 620, 130), label("已 获 取", 530, 90)],
            [], [label("已获取高昂感质")],
            [], [], [],
            [], [label("已获取玩家Rank经验")],
            [], [label("已获得体力石")],
        ] + [[], [], []] * 4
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
        self.task.ocr.side_effect = [[], [label("已领取奖励"), prompt]] + [[], [], []] * 4
        self.task.check_dialogs()
        self.task.precise_click.assert_called_once_with(640, 360)
