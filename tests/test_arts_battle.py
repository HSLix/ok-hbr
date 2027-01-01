import unittest
from unittest.mock import Mock, call

from arts_battle import ArtsBattleTask, ENDLESS, NORMAL
from daily_stamina import CURRENT_TEAM


class ArtsBattleTest(unittest.TestCase):
    def test_sync_once_per_run_before_auto(self):
        task = self.task
        task.require.side_effect = lambda check, *_: check()
        task.auto_state.side_effect = ["OFF", "OFF", "ON", "OFF", "ON", "ON", "OFF", "ON"]
        task.start_auto.side_effect = lambda: ArtsBattleTask.start_auto(task)
        ArtsBattleTask.run_task(task)
        task.start_auto()
        task.sync_auto_settings.assert_called_once()
        task.open_auto_settings.assert_called_once()
        self.assertEqual(task.tap.call_args_list, [call(1151, 57),
                                                   call(144, 43), call(144, 43)])
        ArtsBattleTask.run_task(task)
        self.assertEqual(task.sync_auto_settings.call_count, 2)
        task.pause_auto.assert_called_once()
        self.assertEqual(task.tap.call_args_list[-2:], [call(1151, 57), call(144, 43)])

    def test_pause_rechecks_after_ignored_click(self):
        self.task.wait_until.side_effect = ["ON", False, "OFF"]
        ArtsBattleTask.pause_auto(self.task)
        self.task.tap.assert_called_once_with(144, 43)

    def test_pause_retries_past_six_ignored_clicks(self):
        self.task.wait_until.side_effect = ["ON", False] * 8 + ["ON", True]
        ArtsBattleTask.pause_auto(self.task)
        self.assertEqual(self.task.tap.call_args_list, [call(144, 43)] * 9)

    def test_pause_stops_if_auto_disappears(self):
        self.task.wait_until.side_effect = ["ON", False, None]
        with self.assertRaisesRegex(RuntimeError, "未确认 AUTO 暂停"):
            ArtsBattleTask.pause_auto(self.task)
        self.task.tap.assert_called_once_with(144, 43)

    def test_pause_limits_retries(self):
        self.task.wait_until.side_effect = ["ON", False] * 30
        with self.assertRaisesRegex(RuntimeError, "未确认 AUTO 暂停"):
            ArtsBattleTask.pause_auto(self.task)
        self.assertEqual(self.task.tap.call_count, 30)

    def test_sync_failure_blocks_auto(self):
        self.task.auto_checked = False
        self.task.sync_auto_settings.side_effect = RuntimeError("无法核对")
        with self.assertRaises(RuntimeError):
            ArtsBattleTask.start_auto(self.task)
        self.task.open_auto_settings.assert_called_once()
        self.task.tap.assert_not_called()
        self.assertFalse(self.task.auto_checked)

    def setUp(self):
        self.task = Mock(spec=ArtsBattleTask)
        self.task.config = {}
        self.task.current_stage.return_value = NORMAL
        self.task.list_mode.return_value = None
        self.task.stage_result.return_value = False
        self.task.stage_details.return_value = True
        self.task.text_at.return_value = "挑战"
        def require(check, *_):
            value = check()
            self.assertTrue(value)
            return value
        self.task.require.side_effect = require

    def test_loading_then_resume(self):
        for entry in ("current_stage", "stage_result", "list_mode", "start_screen"):
            with self.subTest(entry=entry):
                task = Mock(spec=ArtsBattleTask, config={"刷取模式": ENDLESS})
                for name in ("current_stage", "stage_result", "list_mode", "start_screen", "stage_details"):
                    getattr(task, name).return_value = None
                getattr(task, entry).side_effect = [None, "主页" if entry == "start_screen" else ENDLESS]

                def poll(check, message, timeout):
                    self.assertEqual(timeout, 60)
                    self.assertIsNone(check())
                    return check()

                task.require.side_effect = poll
                ArtsBattleTask.run_task(task)
                self.assertEqual(task.open_stage.called, entry in ("list_mode", "start_screen"))
                self.assertEqual(task.start_auto.called, entry != "stage_result")
                task.finish_stage.assert_called_once()

    def test_unknown_start_times_out_without_clicking(self):
        task = self.task
        task.current_stage.return_value = None
        task.stage_details.return_value = False
        task.start_screen.return_value = None
        task.require.side_effect = lambda *args: ArtsBattleTask.require(task, *args)
        task.wait_for_screen.side_effect = lambda check, **kwargs: check()
        with self.assertRaisesRegex(RuntimeError, "未识别到技术模拟战关卡"):
            ArtsBattleTask.run_task(task)
        task.tap.assert_not_called()
        task.open_stage.assert_not_called()
        task.start_auto.assert_not_called()

    def test_boss_and_auto_are_independent(self):
        task = self.task
        task.stage_labels.return_value = {"分数", "AREA", "BOSS", "ENCOUNTER"}
        self.assertEqual(ArtsBattleTask.current_stage(task), ENDLESS)
        self.assertIsNone(ArtsBattleTask.auto_state(task))
        for state in ("ON", "OFF"):
            task.stage_labels.return_value = {"AUTO" + state}
            self.assertIsNone(ArtsBattleTask.current_stage(task))
            self.assertEqual(ArtsBattleTask.auto_state(task), state)

    def test_result_rewards_and_list(self):
        self.task.wait_until.side_effect = [True, "关卡结算", "已获取晶石",
                                            "已获取战斗报告Ⅲ", "已获取战斗报告Ⅲ", "战斗列表"]
        ArtsBattleTask.finish_stage(self.task)
        self.assertEqual(self.task.tap.call_args_list, [call(640, 360)] * 4)

    def test_long_reward_chain(self):
        self.task.wait_until.side_effect = [NORMAL] + ["已获取晶石"] * 100 + ["战斗列表"]
        ArtsBattleTask.finish_stage(self.task)
        self.assertEqual(self.task.tap.call_count, 100)

    def test_reward_click_limit(self):
        self.task.wait_until.side_effect = [NORMAL] + ["已获取晶石"] * 101
        with self.assertRaisesRegex(RuntimeError, "停止点击"):
            ArtsBattleTask.finish_stage(self.task)
        self.assertEqual(self.task.tap.call_count, 100)

    def test_resume_result_without_challenge(self):
        self.task.stage_result.return_value = NORMAL
        ArtsBattleTask.run_task(self.task)
        self.task.finish_stage.assert_called_once()
        self.task.open_stage.assert_not_called()
        self.task.start_auto.assert_not_called()
        self.task.return_to_modes.assert_called_once()

    def test_three_rounds_return_only_after_final_result(self):
        task = self.task
        task.config = {"刷取次数": 3}
        task.current_stage.return_value = None
        task.require.side_effect = lambda check, *_: check()
        task.auto_state.side_effect = ["OFF", "OFF", "ON", "ON", "ON"]
        task.start_auto.side_effect = lambda: ArtsBattleTask.start_auto(task)
        ArtsBattleTask.run_task(task)
        task.sync_auto_settings.assert_called_once()
        actions = [c[0] for c in task.method_calls if c[0] in
                   ("open_stage", "start_auto", "finish_stage", "return_to_modes")]
        self.assertEqual(actions, ["open_stage", "start_auto", "finish_stage"] * 3
                         + ["return_to_modes"])

    def test_failure_does_not_start_next_round_or_back_out(self):
        self.task.config = {"刷取次数": 2}
        self.task.finish_stage.side_effect = RuntimeError("未完成结算")
        with self.assertRaises(RuntimeError):
            ArtsBattleTask.run_task(self.task)
        self.task.start_auto.assert_called_once()
        self.task.return_to_modes.assert_not_called()

    def test_invalid_count(self):
        for count in (0, -1, True, "3"):
            self.task.config = {"刷取次数": count}
            with self.assertRaises(ValueError):
                ArtsBattleTask.run_task(self.task)
        self.task.open_stage.assert_not_called()

    def test_endless_entry(self):
        task = self.task
        task.mode = ENDLESS
        task.stage_details.side_effect = [False, True]
        task.battle_list.side_effect = [False, True]
        task.text_at.return_value = "无尽模式第十赛季"
        ArtsBattleTask.open_stage(task)
        self.assertEqual(task.tap.call_args_list, [call(960, 410), call(640, 183)])
        task.open_normal_31a.assert_not_called()
        task.enter_stage.assert_called_once_with(CURRENT_TEAM)

    def test_area_distinguishes_endless(self):
        task = self.task
        task.ui_ocr.return_value = []
        for s in ("分数", "Turn", "Area", "AUTO ON"):
            box = Mock()
            box.name = s
            task.ui_ocr.return_value.append(box)
        task.stage_labels.side_effect = lambda: ArtsBattleTask.stage_labels(task)
        task.mode = NORMAL
        self.assertEqual(ArtsBattleTask.current_stage(task), ENDLESS)
        task.ui_ocr.return_value.pop(2)
        self.assertEqual(ArtsBattleTask.current_stage(task), NORMAL)

    def test_matching_current_round_counts(self):
        self.task.config = {"刷取模式": ENDLESS, "刷取次数": 2}
        self.task.current_stage.return_value = ENDLESS
        ArtsBattleTask.run_task(self.task)
        self.task.open_stage.assert_called_once()
        self.assertEqual(self.task.finish_stage.call_count, 2)
        self.task.return_to_modes.assert_called_once()

    def test_mismatched_round_returns_then_runs_full_count(self):
        for active, target in [(NORMAL, ENDLESS), (ENDLESS, NORMAL)]:
            task = self.task
            task.reset_mock()
            task.config = {"刷取模式": target, "刷取次数": 2}
            task.current_stage.return_value = active
            ArtsBattleTask.run_task(task)
            actions = [c[0] for c in task.method_calls if c[0] in
                       ("open_stage", "start_auto", "finish_stage", "return_to_modes")]
            self.assertEqual(actions, ["start_auto", "finish_stage", "return_to_modes"]
                             + ["open_stage", "start_auto", "finish_stage"] * 2
                             + ["return_to_modes"])
            self.assertEqual(task.mode, target)

    def test_retry_only_on_ready_page(self):
        self.task.require.side_effect = ["可点击", "可点击"]
        self.task.wait_for_screen.side_effect = [False, True]
        ArtsBattleTask.open_auto_settings(self.task)
        self.assertEqual(self.task.tap.call_args_list, [call(237, 43)] * 2)

    def test_slow_settings_dialog_not_clicked_again(self):
        self.task.require.side_effect = ["可点击", "已打开"]
        self.task.wait_for_screen.return_value = False
        ArtsBattleTask.open_auto_settings(self.task)
        self.task.tap.assert_called_once_with(237, 43)

    def test_retry_limit(self):
        self.task.require.side_effect = ["可点击"] * 3
        self.task.wait_for_screen.return_value = False
        with self.assertRaises(RuntimeError):
            ArtsBattleTask.open_auto_settings(self.task)
        self.assertEqual(self.task.tap.call_count, 3)

    def test_current_team_skips_picker(self):
        ArtsBattleTask.enter_stage(self.task, CURRENT_TEAM)
        self.task.select_team.assert_not_called()
        self.task.tap.assert_called_once_with(835, 596)
        self.task.in_stage.assert_called_once()

    def test_numbered_team_returns_before_challenge(self):
        ArtsBattleTask.enter_stage(self.task, "9")
        self.task.select_team.assert_called_once_with(self.task.team_visible, "9")
        self.assertEqual(self.task.tap.call_args_list,
                         [call(1068, 329), call(52, 50), call(835, 596)])

    def test_no_challenge_on_wrong_details(self):
        self.task.stage_details.return_value = False
        with self.assertRaises(AssertionError):
            ArtsBattleTask.enter_stage(self.task, CURRENT_TEAM)
        self.task.tap.assert_not_called()
