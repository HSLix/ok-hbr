import unittest
from itertools import chain, repeat
from types import SimpleNamespace
from unittest.mock import Mock, patch

import psutil
import numpy as np
from ok import HeadlessApp

from network_dialog import UnknownGameError

from title_entry import CloseGameTask, TitleEntryTask


class TitleEntryTests(unittest.TestCase):
    def setUp(self):
        self.now = 0
        clock = patch("title_entry.monotonic", lambda: self.now)
        clock.start()
        self.addCleanup(clock.stop)
        self.app = Mock()
        launcher = patch("title_entry.open_game")
        self.launch = launcher.start()
        self.addCleanup(launcher.stop)
        self.task = TitleEntryTask(executor=Mock(method=Mock(width=1280, height=720)), app=self.app)
        self.task.executor.connected.return_value = True
        dialogs = patch("title_entry.find_login_dialog", return_value=None)
        self.dialog = dialogs.start()
        self.addCleanup(dialogs.stop)
        agreements = patch("login_dialog.find_agreement_dialog", return_value=None)
        self.agreement = agreements.start()
        self.addCleanup(agreements.stop)
        self.task.log_info = Mock()
        self.task.click = Mock()
        self.task.sleep = self.advance
        self.task.ocr = Mock(return_value=[])
        self.task.has_notice = lambda: True

    def advance(self, seconds):
        self.now += seconds

    def labels(self, *regions):
        self.task.read = Mock(side_effect=[[SimpleNamespace(name=s) for s in names] for names in regions])
        self.task.tap = Mock()

    def test_lottery_free_single_and_ten(self):
        for n, confirm in [(1, "单抽"), (10, "10连抽")]:
            self.labels(["扭蛋"], ["SKIP"], ["还有1次免费"], ["每日1次免费", f"抽取{n}次"],
                        [f"是否使用0个晶石购买0GP，并进行{n}次扭蛋？"], ["取消"], [confirm])
            count = self.task.handle_login_lottery()
            self.assertEqual(count, n)
            self.assertEqual(self.task.handle_login_lottery(count), "confirmed")
            self.assertEqual(self.task.tap.call_count, 2)

    def test_lottery_never_uses_paid_draw(self):
        self.labels(["扭蛋"], ["SKIP"], ["最多免费100次"], ["抽取10次"])
        self.assertEqual(self.task.handle_login_lottery(), "skipped")
        self.task.tap.assert_called_once_with(1184, 46)
        self.labels(["是否使用3000个晶石购买0GP，并进行10次扭蛋？"], ["取消"], ["10连抽"])
        self.assertEqual(self.task.handle_login_lottery(10), "cancelled")
        self.task.tap.assert_called_once_with(480, 548)

    @patch("title_entry.save_lottery_result", return_value="result.png")
    def test_save_result_before_dismissing(self, save):
        self.labels(["扭蛋结果"], ["OK"])
        self.assertEqual(self.task.handle_login_lottery(), "result")
        save.assert_called_once()
        self.assertEqual(self.task.info["扭蛋结果"], "result.png")
        self.task.tap.assert_called_once_with(640, 624)

    def test_fortune_requires_login_bonus(self):
        self.labels(["抽签"], ["新年抽签", "LOGIN BONUS"])
        self.assertTrue(self.task.login_fortune())
        self.labels(["OK"], ["今日运势"], ["新年抽签", "LOGINBONUS"])
        self.assertTrue(self.task.login_fortune())
        self.labels(["OK"], ["其他信息"])
        self.assertFalse(self.task.login_fortune())
        self.task.tap.assert_not_called()

    def test_notice_checks_before_closing(self):
        frame = np.zeros((720, 1280, 3), dtype=np.uint8)
        self.task.executor.frame = frame
        self.labels(["全部设为已读"], ["全部设为已读"])
        def check(**kwargs):
            frame[654:668, 132:150] = 255
            return frame
        self.task.executor.next_frame.side_effect = check
        self.assertTrue(self.task.mark_login_notices())
        self.assertEqual([c.args for c in self.task.tap.call_args_list], [(141, 661), (1184, 78)])
        self.labels(["全部设为已读"])
        self.assertTrue(self.task.mark_login_notices())
        self.task.tap.assert_called_once_with(1184, 78)

    def test_confirm_resource_update(self):
        lines = [SimpleNamespace(name=s) for s in ("需要更新146MB的数据资源。", "确定要开始下载吗？")]
        button = SimpleNamespace(x=2301, y=1595, width=214, height=128)
        self.task.ui_ocr = Mock(side_effect=[lines, [button]])
        self.task.precise_click = Mock()
        self.assertTrue(self.task.confirm_resource_update())
        self.task.precise_click.assert_called_once_with(2408, 1659)

    def test_unrelated_download_is_ignored(self):
        self.task.ui_ocr = Mock(return_value=[SimpleNamespace(name="确定要开始下载吗？")])
        self.task.precise_click = Mock()
        self.assertFalse(self.task.confirm_resource_update())
        self.task.precise_click.assert_not_called()

    def test_read_download_progress(self):
        self.task.ui_ocr = Mock(return_value=[SimpleNamespace(name=s) for s in ("1236.6／", "35635.4 MB")])
        self.assertEqual(self.task.download_progress(), (1236.6, 35635.4))
        self.task.ui_ocr.return_value = [SimpleNamespace(name="配置中 (185/790)")]
        self.assertIsNone(self.task.download_progress())

    def test_mid_download_extends_wait_despite_loading_and_missing_frames(self):
        self.task.FINISH_TIMEOUT = 3
        self.task.DOWNLOAD_STALL_TIMEOUT = 40
        self.task.has_now_loading = lambda: self.now < 10
        self.task.download_progress = lambda: None if 10 <= self.now < 30 else (self.now, 35635.4)
        self.task.reached_home = lambda: self.now >= 150
        self.assertTrue(self.task.run_task())
        self.task.click.assert_not_called()

    def test_stalled_download_times_out(self):
        self.task.DOWNLOAD_STALL_TIMEOUT = 15
        self.task.download_progress = lambda: (1507.8, 35635.4)
        self.task.has_now_loading = lambda: True
        with self.assertRaisesRegex(TimeoutError, "未检测到进展"):
            self.task.run_task()
        self.assertEqual(self.now, 15)

    def test_next_resource_pack_after_loading_disappears(self):
        prompts = []
        def confirm(pending):
            if self.now in (0, 25) and self.now not in prompts:
                prompts.append(self.now)
                return True
            return False
        self.task.confirm_resource_update = confirm
        self.task.has_now_loading = lambda: self.now < 5
        self.task.reached_home = lambda: self.now >= 30
        self.assertTrue(self.task.run_task())
        self.assertEqual(prompts, [0, 25])

    def test_download_prompt_during_now_loading(self):
        self.task.has_now_loading = lambda: True
        self.task.confirm_resource_update = Mock(side_effect=[False, True, False])
        self.task.download_progress = Mock(side_effect=[None, (10, 35635.4)])
        self.task.reached_home = lambda: self.now >= 5
        self.assertTrue(self.task.run_task())
        self.assertEqual(self.task.download_progress.call_count, 2)

    def test_network_dialog_before_home(self):
        self.task.download_progress = Mock(return_value=None)
        self.task.precise_click = Mock()
        self.task.reached_home = Mock(return_value=True)
        lines = [SimpleNamespace(name=s) for s in ("连接不", "到 网络。")]
        button = SimpleNamespace(x=600, y=530, width=80, height=40)
        for run in (self.task.run_task, self.task.collect_login_rewards):
            self.task.ocr.side_effect = [lines, [button]]
            with self.assertRaisesRegex(RuntimeError, "已点击 OK"):
                run()
            self.task.precise_click.assert_called_once_with(640, 550)
            self.task.precise_click.reset_mock()
        self.task.reached_home.assert_not_called()

    @patch("title_entry.close_game")
    def test_sixth_disconnect_restarts_from_launcher_and_resets_count(self, close):
        self.task.download_progress = Mock(return_value=(7020.1, 35635.4))
        self.task.precise_click = Mock()
        self.task.ocr.side_effect = [
            [SimpleNamespace(name="连接不到网络")],
            [SimpleNamespace(x=600, y=530, width=80, height=40)],
        ] * 5 + [[SimpleNamespace(name="连接不到网络")]] + [
            [SimpleNamespace(name="连接不到网络")],
            [SimpleNamespace(x=600, y=530, width=80, height=40)],
        ] + [[]] * 10
        close.side_effect = lambda *_: self.assertEqual(self.task.precise_click.call_count, 5)
        self.task.reached_home = lambda: close.called and self.task.disconnect_count == 1
        self.assertTrue(self.task.run_task())
        self.assertEqual(self.task.precise_click.call_count, 6)
        self.assertEqual(self.task.disconnect_count, 0)
        close.assert_called_once_with(self.task, "重启")
        self.launch.assert_called_once_with(self.task)
        self.task.click.assert_not_called()

    def test_disconnect_waits_for_title_before_reentering(self):
        self.task.precise_click = Mock()
        self.task.ocr.side_effect = chain([
            [SimpleNamespace(name="连接不到网络")],
            [SimpleNamespace(x=600, y=530, width=80, height=40)],
        ], repeat([]))
        self.task.has_notice = lambda: self.now == 6
        self.task.has_now_loading = lambda: self.now < 3 or 7 <= self.now < 9
        self.task.reached_home = lambda: self.now >= 13
        self.task.run()
        self.task.precise_click.assert_called_once_with(640, 550)
        self.task.click.assert_called_once_with(0.5, 0.5, name="点击标题页", down_time=0.1)
        self.assertEqual(self.now, 13)

    @patch("title_entry.win32gui")
    @patch("title_entry.win32process.GetWindowThreadProcessId", return_value=(1, 42))
    @patch("title_entry.psutil.Process")
    def test_unknown_error_restarts_and_reinitializes(self, process, get_pid, gui):
        gui.GetClassName.return_value = "UnityWndClass"
        self.task.executor.interaction.hwnd = 123
        game = process.return_value
        game.name.return_value = "HeavenBurnsRed.exe"
        self.task.ocr.side_effect = [
            [SimpleNamespace(name=s) for s in ("发生未知", "错 误。")], [], [], [], []
        ]
        self.task.reached_home = Mock(return_value=True)
        self.task.precise_click = Mock()
        self.task.run()
        self.task.precise_click.assert_not_called()
        get_pid.assert_called_once_with(123)
        process.assert_called_once_with(42)
        gui.PostMessage.assert_called_once_with(123, 16, 0, 0)
        game.wait.assert_called_once_with(timeout=10)
        game.terminate.assert_not_called()
        self.launch.assert_called_once_with(self.task)
        self.app.start_controller.start_device.assert_not_called()
        self.app.start_controller._wait_until_device_ready.assert_called_once_with()
        self.task.reached_home.assert_called_once_with()

    @patch("title_entry.win32gui")
    @patch("title_entry.win32process.GetWindowThreadProcessId", return_value=(1, 42))
    @patch("title_entry.psutil.Process")
    def test_stuck_game_restarts_only_once(self, process, get_pid, gui):
        gui.GetClassName.return_value = "UnityWndClass"
        game = process.return_value
        game.name.return_value = "HeavenBurnsRed.exe"
        game.wait.side_effect = [psutil.TimeoutExpired(10), 0]
        self.task.ocr.return_value = [SimpleNamespace(name="未知错误")]
        with self.assertRaises(UnknownGameError):
            self.task.run()
        game.terminate.assert_called_once_with()
        self.launch.assert_called_once_with(self.task)
        self.app.start_controller.start_device.assert_not_called()
        self.app.start_controller._wait_until_device_ready.assert_called_once_with()

    @patch("title_entry.win32gui")
    @patch("title_entry.win32process.GetWindowThreadProcessId", return_value=(1, 42))
    @patch("title_entry.psutil.Process")
    def test_close_game_without_restarting(self, process, get_pid, gui):
        gui.GetClassName.return_value = "UnityWndClass"
        process.return_value.name.return_value = "HeavenBurnsRed.exe"
        self.task.executor.interaction.hwnd = 123
        task = CloseGameTask(executor=self.task.executor, app=self.app)
        task.run()
        gui.PostMessage.assert_called_once_with(123, 16, 0, 0)
        process.return_value.wait.assert_called_once_with(timeout=10)
        self.launch.assert_not_called()

    @patch("title_entry.win32gui")
    def test_restart_rejects_launcher(self, gui):
        gui.GetClassName.return_value = "Launcher"
        with self.assertRaisesRegex(RuntimeError, "取消重启"):
            self.task.restart_game()
        gui.PostMessage.assert_not_called()
        self.app.start_controller.start_device.assert_not_called()

    def test_network_dialog_requires_unique_ok(self):
        self.task.precise_click = Mock()
        for buttons in ([], [object(), object()]):
            self.task.ocr.side_effect = [[SimpleNamespace(name="连接不到网络")], buttons]
            with self.assertRaisesRegex(RuntimeError, "唯一"):
                self.task.check_network()
        self.task.precise_click.assert_not_called()

    def test_home_ends_before_title_click(self):
        self.task.ocr.return_value = [SimpleNamespace(name=s) for s in ("菜单", "任务", "礼物")]
        self.task.run()
        self.app.start_controller.start_device.assert_not_called()
        self.task.click.assert_not_called()
        self.assertEqual(self.now, 0)

    @patch("title_entry.communicate")
    def test_cold_start_does_not_use_title_timeout(self, events):
        self.task.executor.connected.return_value = False

        def start_game():
            self.advance(45)
            return True

        self.app.start_controller._wait_until_started_window_stable.side_effect = start_game
        def reached_home():
            events.starting_emulator.emit.assert_called_once_with(True, None, 0)
            return self.task.click.called

        self.task.reached_home = reached_home
        self.task.run()
        self.launch.assert_called_once_with(self.task)
        self.app.start_controller.start_device.assert_not_called()
        self.app.start_controller._wait_until_device_ready.assert_called_once_with()
        self.task.click.assert_called_once_with(0.5, 0.5, name="点击标题页", down_time=0.1)

    @patch("title_entry.communicate")
    def test_failed_start_stops_before_login(self, events):
        self.app.mock_add_spec(HeadlessApp)
        self.app.start_controller = Mock()
        self.task.executor.connected.return_value = False
        self.app.start_controller._wait_until_device_ready.return_value = False
        with self.assertRaisesRegex(RuntimeError, "游戏启动或连接失败"):
            self.task.run()
        events.starting_emulator.emit.assert_called_once_with(True, None, 0)
        self.assertEqual(self.task.executor.task_exit_code, 1)
        self.dialog.assert_not_called()
        self.task.executor.next_frame.assert_not_called()

    def test_home_during_loading_or_rewards(self):
        self.task.has_now_loading = lambda: True
        for run in (self.task.run, self.task.collect_login_rewards):
            self.now = 0
            self.task.reached_home = lambda: self.now >= 1
            run()
            self.assertEqual(self.now, 1)
        self.task.click.assert_not_called()

    def test_agreement_stops_initialization_and_rewards(self):
        self.assertEqual(self.task.name, "初始化")
        self.agreement.return_value = 42
        for run in (self.task.run, self.task.collect_login_rewards):
            with self.assertRaisesRegex(RuntimeError, "必须手动"):
                run()
        self.task.executor.next_frame.assert_not_called()
        self.task.click.assert_not_called()

    @patch("login_dialog.win32gui.PostMessage")
    @patch("login_dialog.find_login_dialog", return_value=12)
    @patch("login_dialog.login_position", return_value=(10, 20))
    def test_agreement_before_login_click(self, position, dialog, post):
        self.dialog.return_value = 12
        self.agreement.side_effect = [None, None, 42]
        with self.assertRaisesRegex(RuntimeError, "必须手动"):
            self.task.run()
        post.assert_not_called()

    def test_delayed_long_loading_with_flicker(self):
        self.task.has_notice = lambda: self.now == 0
        self.task.has_now_loading = lambda: 280 <= self.now < 400 or 402 <= self.now < 1100
        self.task.run()
        self.assertEqual(self.now, 1103 + self.task.REWARD_GAP)
        self.task.click.assert_called_once_with(0.5, 0.5, name="点击标题页", down_time=0.1)

    def test_initial_recognition_timeout(self):
        self.task.has_notice = lambda: False
        with self.assertRaisesRegex(TimeoutError, "120 秒内未识别到标题页或加载画面"):
            self.task.run()
        self.assertEqual(self.now, 120)

    def test_already_preparing(self):
        self.task.is_loading = lambda: True
        self.task.has_now_loading = lambda: 20 <= self.now < 40
        self.task.run()
        self.assertEqual(self.now, 43 + self.task.REWARD_GAP)
        self.task.click.assert_not_called()

    def test_already_loading_then_timeout(self):
        self.task.FINISH_TIMEOUT = 5
        self.task.has_now_loading = lambda: True
        with self.assertRaisesRegex(TimeoutError, "未结束"):
            self.task.run()
        self.task.click.assert_not_called()

    def test_retries_stop_when_configuration_starts(self):
        clicks = []
        self.task.click.side_effect = lambda *args, **kwargs: clicks.append(self.now)
        self.task.is_loading = lambda: 7 <= self.now < 8
        self.task.has_now_loading = lambda: 14 <= self.now < 15
        self.task.run()
        self.assertEqual(clicks, [0, 3, 6])

    def test_loading_takes_priority_when_retry_due(self):
        self.task.has_now_loading = lambda: 3 <= self.now < 5
        self.task.run()
        self.task.click.assert_called_once()

    def test_retries_do_not_extend_timeout(self):
        self.task.APPEAR_TIMEOUT = 5
        with self.assertRaisesRegex(TimeoutError, "未出现"):
            self.task.run()
        self.assertEqual(self.task.click.call_count, 2)
        self.assertEqual(self.now, 5)

    def test_split_ocr(self):
        self.task.ocr.return_value = [SimpleNamespace(name="NOW"), SimpleNamespace(name="Loading...")]
        self.assertTrue(self.task.has_now_loading())

    @patch("title_entry.click_login")
    def test_error_title_login_loading(self, login):
        self.task.has_login_error = Mock(side_effect=[False, True] + [False] * 20)
        self.task.confirm_login_error = Mock()
        self.dialog.side_effect = [None, None, None, 42] + [None] * 20
        self.task.has_now_loading = lambda: 1 <= self.now < 4
        self.task.run()
        self.task.confirm_login_error.assert_called_once()
        self.assertEqual(self.task.click.call_count, 2)
        login.assert_called_once_with(42, self.task.executor.ocr_lib(), self.task.sleep)
        self.assertEqual(self.now, 7 + self.task.REWARD_GAP)

    def test_stacked_rewards_with_animation(self):
        def reward():
            if self.now < 1 or 3 <= self.now < 11:
                return "animation"
            if 1 <= self.now < 2 or 11 <= self.now < 12:
                return "ready"

        self.task.reward_state = reward
        self.task.run()
        self.assertEqual(self.task.click.call_count, 2)
        for click in self.task.click.call_args_list:
            self.assertEqual(click.args, (0.5, 0.5))
            self.assertEqual(click.kwargs["name"], "登录奖励")

    def test_skip_alone_is_not_a_reward(self):
        self.task.ocr.side_effect = [[], [], [SimpleNamespace(name="SKIP")], []]
        self.assertIsNone(self.task.reward_state())

    def test_skip_and_title_wait_for_animation(self):
        self.task.ocr.side_effect = [[], [], [SimpleNamespace(name="SKIP")],
                                     [SimpleNamespace(name="登录奖励")]]
        self.assertEqual(self.task.reward_state(), "animation")

    def test_reward_without_continue_prompt(self):
        self.task.ocr.return_value = [SimpleNamespace(name="日常登录奖励的"),
                                      SimpleNamespace(name="奖励获取")]
        self.assertEqual(self.task.reward_state(), "ready")

    def test_repeated_error_stops(self):
        self.task.has_login_error = lambda: True
        self.task.confirm_login_error = Mock()
        with self.assertRaisesRegex(RuntimeError, "再次"):
            self.task.run()
        self.task.confirm_login_error.assert_called_once()
        self.task.click.assert_not_called()

    def test_no_confirm_button(self):
        self.task.has_login_error = lambda: True
        with self.assertRaisesRegex(RuntimeError, "确认按钮"):
            self.task.run()
        self.task.click.assert_not_called()
