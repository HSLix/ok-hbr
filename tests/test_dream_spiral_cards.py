import unittest
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

from dream_spiral_cards import Card, CardScreen, OPTIONS, Strategy, parse_card


class EnergyTests(unittest.TestCase):
    def test_unconfirmed_zero_preempts_inventory_and_auto(self):
        s = self.screen
        self.strategy.config.update({"能量耗尽后再战5次": True, "自动选卡": True})
        s.exploring = Mock(return_value=True)
        s.text.side_effect = lambda *r: "0/100能量" if r == (42, 13, 330, 75) else ""
        s.exploration_auto = Mock(side_effect=["AUTOON", "AUTOOFF"])
        self.task.wait_for_screen.side_effect = lambda fn, **kw: fn()
        self.assertTrue(s.run(self.strategy, True))
        self.task.tap.assert_called_once_with(462, 57)
        s.retreat_to_floors.assert_called_once()
        self.task.start_normal.assert_not_called()

    def test_defeat_ends_round_and_clears_progress(self):
        s = self.screen
        self.task.energy_progress = 4
        s.text.side_effect = lambda *r: {(875, 362, 1025, 425): "战败惩罚",
                                         (750, 100, 1130, 180): "讨伐分数明细"}.get(r, "")
        self.task.wait_for_screen.side_effect = lambda fn, **kw: fn()
        s.retreat_destination = Mock(return_value="战斗菜单")
        self.assertFalse(s.run(self.strategy, True))
        self.assertTrue(s.defeat_settled)
        self.task.tap.assert_called_once_with(640, 600)
        self.assertIsNone(self.task.energy_progress)

    def setUp(self):
        self.task = Mock()
        self.task.require.side_effect = lambda fn, msg, *args: fn() or self.fail(msg)
        self.screen = CardScreen(self.task)
        self.screen.text = Mock(return_value="")
        self.screen.on_home_or_finished = Mock(return_value=False)
        self.screen.retreat_to_floors = Mock(return_value=True)
        self.strategy = Strategy({**OPTIONS, "自动选卡": False})

    def test_five_battles_stop_exploration_without_counting_duplicate_frames(self):
        self.strategy.config["能量耗尽后再战5次"] = True
        s = self.screen
        s.energy_notice = Mock(side_effect=[True, True] + [False] * 10)
        s.exploration_auto = Mock(side_effect=["AUTOON"] * 6 + ["AUTOOFF"])
        s.battle_auto_state = Mock(side_effect=[None] + ["AUTOON", "AUTOON", None] * 5)
        s.battle_visible = Mock(return_value=False)

        def wait(fn, **kw):
            for _ in range(16):
                if s.energy_battles is not None:
                    self.assertTrue(self.task.manual_rewards)
                if event := fn():
                    return event
            self.fail("第五战后仍在探索")

        self.task.wait_for_screen.side_effect = wait
        self.assertTrue(s.run(self.strategy, True))
        self.assertFalse(self.task.manual_rewards)
        self.assertEqual(s.energy_battles, 5)

        self.task.start_normal.assert_not_called()
        self.assertEqual(self.task.tap.call_args_list, [call(640, 552), call(462, 57)])
        s.retreat_to_floors.assert_called_once_with()

    def test_extra_battle_reward_upper_row_counts_once(self):
        s = self.screen
        s.energy_battles = 1
        s.text.side_effect = ["战斗奖励", "", "获取道具"] * 2
        for _ in range(2):
            self.assertEqual(s.continue_prompt(), "战斗奖励")
            s.count_energy_battle()
        self.assertEqual(s.energy_battles, 2)

    def test_road_plan_runs_once_per_extra_battle(self):
        self.strategy.config["能量耗尽后再战5次"] = True
        s = self.screen
        s.road_rounds = ["道中"]
        s.run_road_battle = Mock()
        s.energy_notice = Mock(side_effect=[True, True] + [False] * 10)
        s.exploration_auto = Mock(side_effect=["AUTOON"] * 6 + ["AUTOOFF"])
        s.battle_auto_state = Mock(side_effect=[None] + ["AUTOON", None] * 5)
        s.battle_visible = Mock(return_value=False)
        self.task.wait_for_screen.side_effect = lambda fn, **kw: fn() or fn()
        self.assertTrue(s.run(self.strategy, True))
        self.assertEqual(s.run_road_battle.call_count, 5)
        self.assertEqual(s.energy_battles, 5)
        s.retreat_to_floors.assert_called_once()

    def test_disabled_confirms_notice_then_stops_and_retreats(self):
        self.strategy.config["能量耗尽后再战5次"] = False
        s = self.screen
        s.energy_notice = Mock(side_effect=[True, True, False, False])
        s.battle_auto_state = Mock(return_value=None)
        s.exploration_auto = Mock(side_effect=["AUTOOFF", "AUTOOFF"])
        s.battle_visible = Mock(return_value=False)
        self.task.wait_for_screen.side_effect = lambda fn, **kw: fn()
        self.assertTrue(s.run(self.strategy, True))
        self.assertEqual(self.task.tap.call_args_list, [call(640, 552)])
        self.task.start_normal.assert_not_called()
        s.retreat_to_floors.assert_called_once_with()

    def test_resume_at_one_stops_after_four_more_battles(self):
        self.strategy.config["能量耗尽后再战5次"] = True
        s = self.screen
        s.exploring = Mock(return_value=True)
        s.energy_notice = Mock(return_value=False)
        s.text.side_effect = lambda *region: "0/100能量" if region == (42, 13, 330, 75) else ""
        s.battle_auto_state = Mock(side_effect=["AUTOON", None] * 4)
        s.exploration_auto = Mock(side_effect=["AUTOON"] * 5 + ["AUTOOFF"])
        s.battle_visible = Mock(return_value=False)
        def wait(fn, **kw):
            for _ in range(8):
                if event := fn():
                    return event
            self.fail("从 1/5 接管后未在四战后停止")
        self.task.wait_for_screen.side_effect = wait
        self.assertTrue(s.run(self.strategy, True, completed_energy_battles=1))
        self.assertEqual(s.energy_battles, 5)
        self.task.tap.assert_called_once_with(462, 57)
        s.retreat_to_floors.assert_called_once_with()

    def test_reject_resume_with_energy_remaining(self):
        self.screen.exploring = Mock(return_value=True)
        self.screen.text.return_value = "10/100能量"
        with self.assertRaisesRegex(RuntimeError, "零能量"):
            self.screen.run(self.strategy, True, completed_energy_battles=1)
        self.task.tap.assert_not_called()

    def test_normal_exploration_resumes_only_after_two_consecutive_off_frames(self):
        s = self.screen
        s.exploring = Mock(return_value=True)
        s.battle_visible = Mock(return_value=False)
        s.exploration_auto = Mock(side_effect=["AUTOOFF", "AUTOON", "AUTOOFF", "AUTOOFF"])
        s.text.side_effect = lambda *region: "16/100能量" if region == (42, 13, 330, 75) else ""

        def wait(fn, **kwargs):
            if self.task.start_normal.called:
                return "结束"
            for _ in range(3):
                self.assertIsNone(fn())
            return fn()

        self.task.wait_for_screen.side_effect = wait
        self.assertTrue(s.run(self.strategy, True))
        self.task.start_normal.assert_called_once()

    def test_fork_preempts_pending_auto_recovery(self):
        s = self.screen
        s.exploring = Mock(return_value=True)
        s.exploration_auto = Mock(return_value="AUTOOFF")
        s.fork = Mock(side_effect=[False, True])
        s.choose_road = Mock()
        self.task.wait_for_screen.side_effect = lambda fn, **kw: "结束" if s.choose_road.called else fn() or fn()
        self.assertTrue(s.run(self.strategy, True))
        s.choose_road.assert_called_once()
        self.task.start_normal.assert_not_called()

    def test_auto_off_after_battle_resumes_only_before_fifth(self):
        self.strategy.config["能量耗尽后再战5次"] = True
        s = self.screen
        s.energy_notice = Mock(side_effect=[True, True] + [False] * 7)
        s.exploration_auto = Mock(side_effect=["AUTOOFF"] * 6)
        s.battle_visible = Mock(return_value=False)
        s.battle_auto_state = Mock(side_effect=[None] + ["AUTOON", None] * 5)
        s.exploring = Mock(return_value=True)
        self.task.wait_for_screen.side_effect = lambda fn, **kw: fn() or fn()
        self.assertTrue(s.run(self.strategy, True))
        self.assertEqual(s.energy_battles, 5)
        self.assertEqual(self.task.start_normal.call_count, 4)
        self.task.tap.assert_called_once_with(640, 552)
        s.retreat_to_floors.assert_called_once_with()

    def test_interrupted_run_resumes_at_repeated_notice_without_new_budget(self):
        config = self.strategy.config
        config['能量耗尽后再战5次'] = True
        original = config.copy()
        self.task.energy_progress = 4
        s = self.screen
        s.dismiss_energy_notice = Mock(return_value="AUTOOFF")
        s.exploration_auto = Mock(return_value="AUTOOFF")

        def wait(fn, **kwargs):
            if not s.dismiss_energy_notice.called:
                self.assertEqual(s.energy_battles, 4)
                return "能量耗尽"
            s.count_energy_battle()
            self.assertEqual(self.task.energy_progress, 5)
            return "能量耗尽"

        self.task.wait_for_screen.side_effect = wait
        self.assertTrue(s.run(self.strategy, True))
        self.task.start_normal.assert_not_called()
        s.retreat_to_floors.assert_called_once()
        self.assertIsNone(self.task.energy_progress)
        self.assertEqual(config, original)

    def test_rest_boss_and_repeated_depletion_share_five_battles(self):
        s = self.screen
        self.strategy.config["能量耗尽后再战5次"] = True
        s.recover_energy = Mock()
        s.stop_battle_auto = Mock()
        s.finish_manual_battle = Mock(return_value=True)
        s.dismiss_energy_notice = Mock(return_value="AUTOOFF")
        s.exploration_auto = Mock(return_value="AUTOOFF")
        states = iter(["能量耗尽", "休息", "Boss 战斗"] + ["能量耗尽"] * 5)

        def wait(fn, **kwargs):
            state = next(states)
            if state == "Boss 战斗" or (s.energy_battles and not s.in_energy_battle):
                s.count_energy_battle()
                s.count_energy_battle()
            return state

        self.task.wait_for_screen.side_effect = wait
        self.task.wait_until.side_effect = wait
        self.assertTrue(s.run(self.strategy, True))
        self.assertEqual(s.energy_battles, 5)
        self.assertEqual(s.dismiss_energy_notice.call_count, 6)
        self.task.start_normal.assert_not_called()
        s.retreat_to_floors.assert_called_once()

    def test_retreat_handles_interrupted_stop_and_rechecks_auto(self):
        s = self.screen
        self.strategy.config.update({"自动选卡": True, "岔路选择": "随机"})
        s.exploration_auto = Mock(side_effect=["AUTOON", None, "AUTOOFF", "AUTOON", "AUTOOFF"])
        s.choice = Mock(side_effect=[True, False])
        s.fork = Mock(side_effect=[False, True, False])
        s.pick = self.task.pick
        s.choose_road = self.task.choose_road
        self.assertTrue(s.finish_exploration(self.strategy))
        self.assertEqual([c for c in self.task.method_calls if c[0] != "require"], [
            call.tap(462, 57), call.pick(self.strategy), call.sleep(.6),
            call.choose_road("随机"), call.tap(462, 57)])
        s.retreat_to_floors.assert_called_once()

    def test_held_card_list_titles(self):
        for title in ("附加效果卡列表", "卡牌列表"):
            self.screen.text.return_value = title
            self.assertTrue(self.screen.listing())
        self.screen.text.return_value = "持有卡片"
        self.assertFalse(self.screen.listing())

    def test_boss_reward_then_choice_does_not_trigger_energy_handling(self):
        s = self.screen
        self.strategy.config["自动选卡"] = True
        s.stop_battle_auto = Mock()
        s.pick = Mock()
        s.begin_extra_battles = Mock()
        self.task.close_spiral_dialog.return_value = False
        self.task.reward_notice.return_value = None
        self.task.wait_until.side_effect = lambda fn, **kw: fn()
        s.continue_prompt = Mock(return_value="战斗奖励")
        s.choice = Mock(return_value=True)
        events = iter(["Boss 战斗", None, "结束"])
        self.task.wait_for_screen.side_effect = lambda fn, **kw: next(events) or fn()
        self.assertTrue(s.run(self.strategy, False))
        self.assertTrue(self.strategy.initialized)
        self.assertEqual((self.strategy.active, self.strategy.reserve), ([], []))
        self.task.tap.assert_called_once_with(640, 360)
        s.pick.assert_called_once_with(self.strategy)
        s.begin_extra_battles.assert_not_called()
        self.assertIsNone(s.energy_battles)

    def test_energy_popup_can_be_followed_by_fork_before_auto_resumes(self):
        s = self.screen
        self.strategy.config["能量耗尽后再战5次"] = True
        s.energy_notice = Mock(side_effect=[True, True, False, False])
        s.fork = Mock(return_value=True)
        s.choose_road = Mock()
        self.task.wait_for_screen.side_effect = lambda fn, **kw: "结束" if s.choose_road.called else fn()
        self.assertTrue(s.run(self.strategy, True))
        self.task.tap.assert_called_once_with(640, 552)
        s.choose_road.assert_called_once()
        self.task.start_normal.assert_not_called()
        self.assertEqual(s.energy_battles, 0)

    def test_zero_energy_without_notice_does_not_grant_another_five(self):
        self.screen.text.side_effect = lambda *region: "0/100能量" if region == (42, 13, 330, 75) else ""
        self.screen.exploration_auto = Mock(return_value="AUTOOFF")
        self.screen.fork = Mock(return_value=True)
        self.screen.choose_road = Mock()
        self.task.wait_for_screen.side_effect = lambda fn, **kw: "结束" if self.screen.choose_road.called else fn()
        self.assertTrue(self.screen.run(self.strategy, True))
        self.screen.choose_road.assert_called_once()
        self.assertIsNone(self.screen.energy_battles)
        self.screen.retreat_to_floors.assert_not_called()


class RetreatTests(unittest.TestCase):
    @patch("dream_spiral_cards.monotonic")
    def test_retry_limit_still_accepts_late_success(self, clock):
        clock.return_value = 0
        click = Mock()
        target = Mock(return_value=None)
        check = self.screen.retry_while_waiting(target, lambda: "菜单", click)
        for second in range(1, 50):
            clock.return_value = second
            self.assertIsNone(check())
            self.assertEqual(click.call_count, min(second // 3, 5))
        self.assertEqual(click.call_args_list, [call("菜单")] * 5)
        target.return_value = "撤退"
        self.assertEqual(check(), "撤退")

    def setUp(self):
        self.task = Mock()
        def require(fn, msg, *args):
            for _ in range(4):
                if result := fn():
                    return result
            raise RuntimeError(msg)

        self.task.require.side_effect = require
        self.screen = CardScreen(self.task)

    @patch("dream_spiral_cards.monotonic")
    def test_retry_only_on_confirmed_source_and_stop_on_target(self, clock):
        clock.return_value = 0
        click = Mock()
        source = Mock(side_effect=[None, "菜单"])
        target = Mock(return_value=None)
        check = self.screen.retry_while_waiting(target, source, click)
        for second in (1, 3, 5):
            clock.return_value = second
            self.assertIsNone(check())
        click.assert_not_called()
        clock.return_value = 6
        self.assertIsNone(check())
        clock.return_value = 15
        target.return_value = "撤退"
        self.assertEqual(check(), "撤退")
        click.assert_called_once_with("菜单")

    def test_retreat_reward_is_distinct_from_battle_reward(self):
        screen = self.screen
        screen.text = Mock(side_effect=["讨伐分数明细", "点击画面继续"])
        self.assertTrue(screen.retreat_reward_visible())
        screen.text = Mock(side_effect=["", "点击画面继续"])
        self.assertFalse(screen.retreat_reward_visible())
        screen.text = Mock(side_effect=["讨伐分数明细", ""])
        self.assertFalse(screen.retreat_reward_visible())

    def test_floor_page_requires_title_and_visible_floors(self):
        screen = self.screen
        self.task.text_at.return_value = "梦幻螺旋"
        self.task.visible_floors.return_value = {"51F~": object()}
        self.assertTrue(screen.floor_selection_visible())
        self.task.visible_floors.return_value = {}
        self.assertFalse(screen.floor_selection_visible())
        self.task.visible_floors.return_value = {"51F~": object()}
        self.task.text_at.return_value = "废域"
        self.assertFalse(screen.floor_selection_visible())

    def test_retreat_path_from_auto_off_map_to_floor_selection(self):
        screen, task = self.screen, self.task
        screen.exploration_auto = Mock(return_value="AUTOOFF")
        screen.exploring = Mock(return_value=True)
        screen.text = Mock(side_effect=["", "", "菜单", "要返回吗？"])
        retreat_box = SimpleNamespace(name="撤退", x=600, y=300, width=100, height=40)
        ok_box = SimpleNamespace(name="OK", x=2000, y=1500, width=100, height=40)
        screen.button = Mock(side_effect=lambda label, region: {"撤退": retreat_box, "OK": ok_box}[label])
        screen.retreat_reward_visible = Mock(return_value=True)
        screen.floor_selection_visible = Mock(return_value=True)

        self.assertTrue(screen.retreat_to_floors())

        self.assertEqual(task.tap.call_args_list, [call(109, 635), call(640, 600)])
        self.assertEqual(task.precise_click.call_args_list, [call(650, 320), call(2050, 1520)])
        self.assertEqual([item.args[0] for item in task.log_info.call_args_list],
                         ["探索结束：主动撤退", "确认主动撤退", "确认撤退奖励并继续",
                          "已返回梦幻螺旋关卡页面，本次探索完成"])

    def test_retreat_never_opens_menu_unless_auto_is_off_inside_map(self):
        screen, task = self.screen, self.task
        screen.exploration_auto = Mock(return_value="AUTOON")
        with self.assertRaisesRegex(RuntimeError, "AUTO OFF"):
            screen.retreat_to_floors()
        screen.exploration_auto = Mock(return_value="AUTOOFF")
        screen.exploring = Mock(return_value=True)
        screen.text = Mock(return_value="")
        with self.assertRaisesRegex(RuntimeError, "菜单"):
            screen.retreat_to_floors()
        task.tap.assert_not_called()


class RestStopTests(unittest.TestCase):
    def test_road_normal_selects_left_option(self):
        task = Mock()
        screen = CardScreen(task)
        strategy = Strategy({**OPTIONS, "道中战斗": "AUTO NORMAL"})
        task.wait_for_screen.side_effect = ["开启战斗自动", "NORMAL", True, "结束"]
        screen.battle_auto_state = Mock(return_value="AUTOOFF")
        screen.text = Mock(return_value="")
        self.assertTrue(screen.run(strategy, True))
        screen.text.assert_called_once_with(330, 17, 430, 66)
        self.assertEqual(task.tap.call_args_list, [call(250, 42), call(380, 42)])

    def test_auto_retries_ignored_click_then_selects_full(self):
        task = Mock()
        task.wait_for_screen.side_effect = lambda fn, **kw: fn()
        screen = CardScreen(task)
        screen.text = Mock(side_effect=["", "", "", "FULL"])
        screen.battle_auto_state = Mock(side_effect=["AUTOOFF"] * 6 + ["AUTOON"])
        screen.start_battle_auto()
        self.assertEqual(task.tap.call_args_list, [call(250, 42), call(250, 42), call(494, 42)])

    def test_auto_does_not_toggle_on_late_success(self):
        task = Mock()
        task.wait_for_screen.side_effect = lambda fn, **kw: fn()
        screen = CardScreen(task)
        screen.text = Mock(return_value="")
        screen.battle_auto_state = Mock(side_effect=["AUTOOFF"] * 3 + ["AUTOON"])
        screen.start_battle_auto()
        task.tap.assert_called_once_with(250, 42)

    def test_manual_battle_waits_then_advances_talent_and_rewards(self):
        task = Mock()
        task.reward_notice.return_value = None
        task.wait_until.side_effect = lambda fn, **kw: fn() or fn()
        screen = CardScreen(task)
        screen.energy_notice = Mock(return_value=False)
        screen.defeat_visible = Mock(return_value=False)
        screen.text = Mock(side_effect=["", "", "", "点击画面继续", "战斗奖励BATTLERESULT", "获取道具"])
        self.assertTrue(screen.finish_manual_battle())
        task.wait_for_screen.assert_not_called()
        self.assertEqual(task.tap.call_args_list, [call(640, 597), call(640, 360)])

    def test_manual_battle_without_prompt_never_clicks(self):
        task = Mock()
        task.reward_notice.return_value = None
        task.wait_until.side_effect = lambda fn, **kw: fn()
        screen = CardScreen(task)
        screen.energy_notice = Mock(return_value=False)
        screen.text = Mock(side_effect=["战斗奖励", "获取GP", "", ""])
        screen.finish_manual_battle()
        task.tap.assert_not_called()

    def test_regular_battles_with_or_without_auto_pick(self):
        for auto_pick in (True, False):
            for mode in ("direct", "menu", "already_on"):
                with self.subTest(auto_pick=auto_pick, mode=mode):
                    task = Mock()
                    task.require.side_effect = lambda fn, msg: fn() or self.fail(msg)
                    task.wait_for_screen.side_effect = lambda fn, **kw: fn()
                    screen = CardScreen(task)
                    screen.text = Mock(return_value="")
                    screen.on_home_or_finished = Mock(return_value=True)
                    states = ["AUTOON"]
                    expected = []
                    if mode != "already_on":
                        states = ["AUTOOFF"] * 3 + ["AUTOON", "AUTOON"]
                        expected = [call(250, 42)]
                    if mode == "menu":
                        states.insert(3, "AUTOOFF")
                        screen.text.side_effect = ["", "FULL", "", "", ""]
                        expected.append(call(494, 42))
                    screen.battle_auto_state = Mock(side_effect=states)
                    strategy = Strategy({**OPTIONS, "自动选卡": auto_pick})
                    self.assertTrue(screen.run(strategy, False))
                    self.assertEqual(task.tap.call_args_list, expected)

    def test_rest_then_battle_without_pending_buffs(self):
        for state in ("AUTOON", "AUTOOFF"):
            with self.subTest(state=state):
                task = Mock()
                task.require.side_effect = lambda fn, msg, *args: fn() or self.fail(msg)
                task.wait_for_screen.side_effect = lambda fn, **kw: fn()
                task.wait_until.side_effect = lambda fn, **kw: fn() or fn() or fn()
                screen = CardScreen(task)
                screen.road_rounds = ["道中"]
                screen.defeat_visible = Mock(return_value=False)
                screen.run_road_battle = Mock()
                screen.finish_manual_battle = Mock(return_value=False)
                title = "休息点" if state == "AUTOON" else "休息目标地点"
                screen.text = Mock(side_effect=["", "", title, title, "能量回复+5",
                                                "", "", "", state, "AUTOOFF"])
                self.assertFalse(screen.run(Strategy(OPTIONS.copy()), True))
                self.assertEqual(task.sleep.call_args_list.count(call(.1)), 2)
                task.check_dialogs.assert_not_called()
                self.assertEqual(screen.text.call_count, 9 + (state == "AUTOON"))
                screen.finish_manual_battle.assert_called_once()
                screen.run_road_battle.assert_not_called()
                expected = [call(633, 257)]
                if state == "AUTOON":
                    expected.append(call(250, 42))
                self.assertEqual(task.tap.call_args_list, expected)

    def test_boss_auto_full_keeps_road_plan_separate_and_waits_for_rewards(self):
        for auto in ("AUTOON", "AUTOOFF"):
            with self.subTest(auto=auto):
                task = Mock()
                task.wait_for_screen.side_effect = lambda fn, **kw: fn()
                screen = CardScreen(task)
                screen.road_rounds = ["道中"]
                screen.run_road_battle = Mock()
                screen.recover_energy = Mock()
                screen.finish_manual_battle = Mock(return_value=False)
                screen.rest_stop = Mock(return_value=True)
                screen.text = Mock(return_value="FULL")
                screen.battle_auto_state = Mock(side_effect=[None, auto, auto, auto, "AUTOON"])
                self.assertFalse(screen.run(Strategy({**OPTIONS, "Boss 战斗": "AUTO FULL"}), True))
                screen.finish_manual_battle.assert_called_once()
                screen.run_road_battle.assert_not_called()
                self.assertEqual(task.tap.call_args_list, [] if auto == "AUTOON" else [call(494, 42)])

    def test_rest_waits_for_title_and_option_together(self):
        task = Mock()
        task.wait_for_screen.side_effect = lambda fn, **kw: fn() or fn()
        screen = CardScreen(task)
        screen.rest_stop = Mock(side_effect=[False, True, True, False])
        screen.text = Mock(side_effect=["", "能量回复+5"])
        screen.recover_energy()
        task.tap.assert_called_once_with(633, 257)
        self.assertEqual(screen.text.call_count, 2)

    def test_rest_missing_title_times_out_without_click(self):
        task = Mock()
        task.wait_for_screen.side_effect = lambda fn, **kw: fn()
        screen = CardScreen(task)
        screen.rest_stop = Mock(return_value=False)
        with self.assertRaisesRegex(RuntimeError, "未确认休息目标地点"):
            screen.recover_energy()
        self.assertEqual(screen.rest_stop.call_count, 2)
        task.tap.assert_not_called()

    def test_rest_retries_until_screen_changes(self):
        task = Mock()
        task.wait_for_screen.side_effect = lambda fn, **kw: fn()
        screen = CardScreen(task)
        screen.rest_stop = Mock(side_effect=[True, True, True, False])
        screen.text = Mock(side_effect=["能量回复+5", "能量恢复+5"])
        screen.recover_energy()
        self.assertEqual(task.tap.call_args_list, [call(633, 257)] * 2)
        self.assertEqual(screen.text.call_count, 2)

    def test_rest_stops_after_five_retries(self):
        task = Mock()
        task.wait_for_screen.return_value = False
        screen = CardScreen(task)
        screen.rest_stop = Mock(return_value=True)
        screen.text = Mock(return_value="能量恢复")
        with self.assertRaisesRegex(RuntimeError, "仍停留"):
            screen.recover_energy()
        self.assertEqual(task.tap.call_args_list, [call(633, 257)] * 6)
        self.assertEqual([c.kwargs["time_out"] for c in task.wait_for_screen.call_args_list], [3] * 6)

    def test_rest_retry_checks_page_and_option_again(self):
        for still_resting in (True, False):
            with self.subTest(still_resting=still_resting):
                task = Mock()
                task.wait_for_screen.return_value = False
                screen = CardScreen(task)
                screen.rest_stop = Mock(side_effect=[True, still_resting])
                screen.text = Mock(side_effect=["能量恢复", "DP全回复"])
                if still_resting:
                    with self.assertRaisesRegex(RuntimeError, "能量恢复"):
                        screen.recover_energy()
                else:
                    screen.recover_energy()
                task.tap.assert_called_once_with(633, 257)

    def test_wrong_rest_option_is_not_clicked(self):
        screen = CardScreen(Mock())
        screen.t.wait_for_screen.side_effect = lambda fn, **kw: fn()
        screen.text = Mock(side_effect=["休息目标地点", "DP全回复"] * 2)
        with self.assertRaisesRegex(RuntimeError, "能量恢复"):
            screen.recover_energy()
        screen.t.tap.assert_not_called()


class ForkTests(unittest.TestCase):
    @patch("dream_spiral_cards.monotonic")
    def test_random_road_retries_same_option(self, clock):
        task = Mock()
        screen = CardScreen(task)
        screen.fork = lambda: task.precise_click.call_count < 3
        task.read.return_value = [
            SimpleNamespace(name=name, x=500, y=y, width=300, height=40)
            for name, y in [("闪耀着光芒的道路", 255), ("普通道路", 440)]]
        clock.return_value = 0

        def poll(check, message):
            for _ in range(4):
                clock.return_value += 6
                if check():
                    return True
            self.fail(message)

        task.require.side_effect = poll
        with patch("dream_spiral_cards.random.choice", side_effect=lambda roads: roads[-1]) as choose:
            screen.choose_road("随机")
        choose.assert_called_once()
        self.assertEqual(task.precise_click.call_args_list, [call(650, 460)] * 3)

    def test_random_can_skip_glowing_road(self):
        task = Mock()
        task.read.return_value = [
            SimpleNamespace(name=name, x=500, y=y, width=300, height=40)
            for name, y in [("闪耀着光芒的道路", 255), ("普通道路", 440)]]
        with patch("dream_spiral_cards.random.choice", side_effect=lambda roads: roads[-1]):
            CardScreen(task).choose_road("随机")
        task.precise_click.assert_called_once_with(650, 460)

    def test_road_priority_and_fallback(self):
        for label, expected in [("选择闪耀着光芒的道路", 460), ("选择传来某种声响的道路", 275)]:
            task = Mock()
            task.read.return_value = [
                SimpleNamespace(name=name, x=500, y=y, width=300, height=40)
                for name, y in [(label, 440), ("选择似乎有稀有物品的道路", 255)]]
            CardScreen(task).choose_road()
            task.precise_click.assert_called_once_with(650, expected)

    def test_wait_for_road_options(self):
        task = Mock()
        top = SimpleNamespace(name="走上似乎能变强的道路", x=500, y=255, width=300, height=40)
        bottom = SimpleNamespace(name="沿着闪耀着光芒的道路前进", x=500, y=440, width=300, height=40)
        task.read.side_effect = [[top], [top, bottom]]
        CardScreen(task).choose_road()
        self.assertEqual(task.sleep.call_args_list, [((1,), {}), ((1,), {})])
        self.assertEqual(task.executor.next_frame.call_count, 2)
        task.precise_click.assert_called_once_with(650, 460)

    def test_incomplete_roads_do_not_click(self):
        task = Mock()
        task.read.return_value = [
            SimpleNamespace(name="沿着笔直的道路前进", y=255, height=40),
            SimpleNamespace(name="沿着平凡的道路前进", y=256, height=40)]
        with self.assertRaises(RuntimeError):
            CardScreen(task).choose_road()
        self.assertEqual(task.read.call_count, 3)
        task.precise_click.assert_not_called()


class StrategyTests(unittest.TestCase):
    def setUp(self):
        self.s = Strategy(OPTIONS.copy())
        self.base = [Card("有色结晶", 3), Card("技能攻击力", 200), Card("属性抗性", 200)]
        self.crt = Card("暴击伤害", 150)
        self.faith = Card("信念")
        self.morale = Card("士气")
        self.attack = Card("信念攻击", 500)

    def test_descriptions(self):
        cases = [
            ("敌方雷属性抗性下降", "敌方雷属性抗性降低200%", self.base[2]),
            ("全部有色结晶掉落率提升", "", self.base[0]),
            ("暴击率＆暴击伤害提升", "暴击率+100%和暴击伤害+150%", self.crt),
            ("技能攻击力提升【雷】", "技能攻击力+200%", self.base[1]),
            ("根据信念数量提升技能攻击力", "最大500%", self.attack),
            ("OD+300% & 信念+10（仅限1次）", "", self.faith),
            ("士气等级最高", "士气等级+10", self.morale),
            ("士气等级最大", "下次战斗开始时赋予全体友方士气等级+10", self.morale),
            ("技能使用次数回复", "立即发动", Card("回复")),
            ("技能攻击力提升", "无法识别", None),
        ]
        for title, body, expected in cases:
            with self.subTest(title=title):
                self.assertEqual(parse_card(title, body, 3), expected)

    def test_ignored(self):
        for title in ["技能攻击力因子", "每回合SP+4", "OD+300%", "敌方突属性抗性下降",
                      "打属性抗性下降", "斩属性抗性下降"]:
            self.assertEqual(parse_card(title, "200%", 2), Card("忽略"))

    def test_fourth_slot_and_buff_dedup(self):
        s = self.s
        s.sync(self.base, [])
        self.assertIsNone(s.action(self.crt))
        self.assertIsNone(s.action(Card("技能攻击力", 300)))
        self.assertEqual(s.action(self.faith), ("发动", None))
        s.acquired(self.faith)
        self.assertIsNone(s.action(self.faith))
        s.sync(self.base, [])
        self.assertIsNone(s.action(self.faith))
        self.assertIsNone(s.action(self.attack))
        s.acquired(self.morale)
        s.sync(self.base, [])
        self.assertEqual(s.action(self.attack), ("发动", None))
        self.assertIsNone(Strategy(OPTIONS, ["信念"]).action(self.faith))

    def test_faith_attack_requires_consumed_buff(self):
        self.s.sync([], [self.faith])
        self.assertIsNone(self.s.action(self.faith))
        self.assertIsNone(self.s.action(self.attack))
        self.s.sync([self.faith], [self.attack])
        self.assertIsNone(self.s.action(self.attack))
        self.s.sync([], [self.attack])
        self.assertEqual(self.s.action(self.attack), ("发动", None))

    def test_locked_attack_does_not_block_normal(self):
        self.s.sync([], [self.attack])
        self.assertEqual(self.s.action(self.base[1]), ("发动", None))

    def test_disabled_buffs(self):
        s = self.s
        s.config.update({"获取士气": False, "获取信念": False})
        s.sync(self.base, [])
        self.assertEqual(s.action(self.crt), ("发动", None))
        for c in [self.morale, self.faith, self.attack]:
            self.assertIsNone(s.action(c))

    def test_upgrade_uses_empty_slot_then_replaces_weaker_duplicate(self):
        s = self.s
        s.done.update(["士气", "信念"])
        weak = Card("技能攻击力", 100)
        s.sync([self.base[0], weak, self.base[2]], [Card("忽略")]*4)
        self.assertEqual(s.action(self.base[1]), ("发动", None))
        s.acquired(self.base[1])
        self.assertEqual(s.action(self.crt), ("发动", weak))
        self.assertIsNone(s.action(weak))

    def test_default_permanent_card_priorities(self):
        self.assertEqual([self.s.priority(c) for c in self.base + [self.crt]], [60, 80, 90, 70])
        self.assertEqual(self.s.best(self.base)[0], 2)

    def test_custom_priority_and_instant(self):
        s = self.s
        s.config.update({"暴击伤害优先级": 94, "技能攻击力优先级": 0})
        self.assertIsNone(s.action(self.base[1]))
        self.assertEqual(s.best([self.base[0], self.crt])[0], 1)
        self.assertIsNone(s.action(Card("回复")))
        s.config["发动回复技能使用次数"] = True
        s.sync(self.base + [self.morale], [])
        self.assertEqual(s.action(Card("回复")), ("发动", None))

    def test_refresh_only_bad_slots_once(self):
        t = Mock(config=OPTIONS)
        t.require.side_effect = lambda fn, msg: fn()
        t.wait_for_screen.side_effect = lambda fn, **kw: fn()
        screen = CardScreen(t)
        screen.choice = Mock(return_value=True)
        screen.card = Mock(return_value=Card("忽略"))
        screen.offers = Mock(return_value=[Card("忽略"), self.crt, Card("有色结晶", 1)])
        screen.can_refresh = Mock(side_effect=[True, False, True, False])
        self.s.done.update(["士气", "信念"])
        self.s.sync(self.base, [])
        screen.refresh(self.s)
        self.assertEqual(t.tap.call_args_list, [call(382, 153), call(1150, 153)])

    def test_refresh_never_repeats_when_card_changed_or_unreadable(self):
        for observed in (self.crt, None):
            t = Mock(config=OPTIONS)
            t.require.side_effect = lambda fn, msg: fn() or self.fail(msg)
            t.wait_for_screen.side_effect = lambda fn, **kw: fn()
            screen = CardScreen(t)
            screen.offers = Mock(return_value=[self.morale, self.faith, Card("忽略")])
            screen.choice = screen.choice_buttons_visible = Mock(return_value=True)
            screen.can_refresh = Mock(return_value=True)
            screen.card = Mock(side_effect=[observed, self.crt])
            self.assertEqual(screen.refresh(self.s)[2], self.crt)
            t.tap.assert_called_once_with(1150, 153)

    def test_refresh_missed_click_and_unreadable_result_keep_other_cards(self):
        for spent, result in [(True, self.crt), (False, Card("忽略")), (True, None)]:
            with self.subTest(spent=spent, result=result):
                t = Mock(config=OPTIONS)
                t.require.side_effect = lambda fn, msg: fn() or self.fail(msg)
                t.wait_for_screen.side_effect = lambda fn, **kw: fn()
                screen = CardScreen(t)
                screen.offers = Mock(return_value=[self.morale, self.faith, Card("忽略")])
                screen.choice = Mock(return_value=True)
                screen.choice_buttons_visible = Mock(return_value=True)
                screen.can_refresh = Mock(side_effect=[True, True, True] + [not spent] * 10)
                screen.card = Mock(side_effect=[Card("忽略")] * (1 if spent else 6) + [result])
                cards = screen.refresh(self.s)
                self.assertEqual(cards, [self.morale, self.faith, result or Card("忽略")])
                self.assertEqual(t.tap.call_args_list, [call(1150, 153)] * (2 if spent else 6))

    def test_full_permanent_slots_skip_refresh_and_discard(self):
        self.s.done.update(["士气", "信念"])
        t = Mock()
        t.require.side_effect = lambda fn, msg: fn() or self.fail(msg)
        screen = CardScreen(t)
        screen.refresh = Mock()
        screen.offers = Mock(return_value=[self.crt, Card("暴击伤害", 100), Card("忽略")])
        screen.choice = Mock(side_effect=[True, False])
        screen.choice_buttons_visible = Mock(return_value=True)
        screen.text = Mock(return_value="")
        self.s.sync(self.base + [self.crt], [])
        screen.pick(self.s)
        screen.refresh.assert_not_called()
        t.tap.assert_called_once_with(1173, 65)
        self.s.config["常驻卡满后直接弃置"] = False
        self.assertFalse(self.s.upgrades_only())

    def test_full_slots_direct_upgrade_without_refresh(self):
        self.s.done.update(["士气", "信念"])
        t = Mock()
        t.require.side_effect = lambda fn, msg: fn() or self.fail(msg)
        screen = CardScreen(t)
        old = Card("暴击伤害", 100)
        self.s.sync(self.base + [old], [])
        screen.offers = Mock(return_value=[old, self.crt, old])
        screen.refresh = Mock()
        screen.card = Mock(return_value=self.crt)
        screen.choice_buttons_visible = Mock(return_value=False)
        screen.choice = Mock(return_value=False)
        screen.activate = Mock()
        screen.pick(self.s)
        screen.refresh.assert_not_called()
        t.tap.assert_called_once_with(640, 344)
        screen.activate.assert_called_once_with(self.crt, old)
        self.assertEqual(self.s.active, self.base + [self.crt])
        self.assertEqual(self.s.reserve, [])

    def test_temporary_buffs_do_not_count_as_permanent_slots(self):
        for buff in (self.morale, self.faith):
            self.s.sync(self.base + [buff], [self.crt])
            self.assertFalse(self.s.upgrades_only())

    @patch("dream_spiral_cards.monotonic")
    def test_activate_icon_and_retry_on_same_detail(self, clock):
        clock.return_value = 0
        screen = CardScreen(Mock())
        screen.text = Mock(side_effect=["", "中发动"])
        self.assertTrue(screen.activate_visible())
        def poll(fn, msg):
            for _ in range(8):
                clock.return_value += 6
                if fn():
                    return True
            raise RuntimeError(msg)

        screen.t.require.side_effect = poll
        screen.choice = Mock(side_effect=lambda: screen.t.tap.call_count < 2)
        screen.choice_buttons_visible = Mock(return_value=False)
        screen.card = Mock(return_value=self.faith)
        screen.activate_visible = Mock(return_value=True)
        screen.activate(self.faith, None)
        self.assertEqual(screen.t.tap.call_args_list, [call(909, 452)]*2)
        screen.t.tap.reset_mock()
        screen.choice = Mock(return_value=True)
        screen.card = Mock(side_effect=[self.faith] + [self.morale] * 8)
        with self.assertRaisesRegex(RuntimeError, "未退出"):
            screen.activate(self.faith, None)
        screen.t.tap.assert_called_once_with(909, 452)

    def test_replacing_reads_full_prompt(self):
        screen = CardScreen(Mock())
        def title(left, top, right, bottom):
            if left <= 338 and top <= 132 and right >= 942 and bottom >= 160:
                return "已有4张附加效果卡正在发动。请选择要弃置的卡片"
            return "请选择要弃置的"

        screen.text = title
        self.assertTrue(screen.replacing())
        screen.text = Mock(return_value="获取的卡片")
        self.assertFalse(screen.replacing())

    def test_replace_only_verified_target(self):
        screen = CardScreen(Mock())
        screen.t.require.side_effect = lambda fn, msg: fn() or self.fail(msg)
        screen.card = Mock(side_effect=lambda x, y: self.crt if x == 790 else None)
        screen.replacing = Mock(side_effect=[True, False])
        screen.text = Mock(return_value="舍弃")
        screen.replace_card(self.crt)
        self.assertEqual(screen.t.tap.call_args_list, [call(790, 410), call(790, 240)])

    def test_only_first_pick_opens_inventory(self):
        t = Mock()
        screen = CardScreen(t)
        screen.open_list = Mock()
        screen.close_list = Mock()
        screen.inventory = Mock(side_effect=lambda s: s.sync([], []))
        screen.refresh = Mock(return_value=[self.base[0], self.base[1], self.crt])
        screen.activate = Mock()
        screen.pick(self.s)
        screen.pick(self.s)
        screen.open_list.assert_called_once_with(True)
        screen.inventory.assert_called_once()
        self.assertEqual(self.s.active, [self.base[1], self.crt])

    def test_store_second_buff_then_activate_after_consumption(self):
        for first, second in ((self.morale, self.faith), (self.faith, self.morale)):
            s = Strategy(OPTIONS.copy())
            s.sync(self.base + [first], [self.crt])
            screen = CardScreen(Mock())
            screen.t.require.side_effect = lambda fn, msg: fn() or self.fail(msg)
            screen.open_list = screen.close_list = Mock()
            screen.read_row = Mock(side_effect=[
                (self.base, 197),
                ([self.crt, second], 300), (self.base + [second], 197)])
            screen.refresh = Mock(return_value=[second, first, self.crt])
            screen.choice = Mock(side_effect=[True, True, False])
            screen.choice_buttons_visible = Mock(return_value=False)
            screen.card = Mock(return_value=second)
            screen.activate_visible = Mock(return_value=True)
            screen.text = Mock(return_value="储备")
            screen.pick(s)
            self.assertEqual(s.reserve, [self.crt, second])
            self.assertIsNone(s.reserve_candidate())
            self.assertIsNone(s.action(second))
            screen.reserve_detail = screen.listing = Mock(return_value=True)
            screen.text.return_value = "AUTOON"
            screen.open_list.assert_not_called()
            s.consume_buffs()
            screen.manage(s)
            self.assertEqual(s.done, {first.kind})
            self.assertEqual(s.pending, {second.kind})
            self.assertEqual(s.reserve, [self.crt])
            self.assertEqual(screen.t.tap.call_args_list,
                             [call(256, 344), call(370, 452), call(527, 455), call(912, 500)])

    def test_no_buff_storage_if_full_or_discard_button(self):
        self.s.sync(self.base + [self.morale], [self.crt] * 4)
        self.assertIsNone(self.s.action(self.faith))
        screen = CardScreen(Mock())
        screen.choice = screen.activate_visible = Mock(return_value=True)
        screen.choice_buttons_visible = Mock(return_value=False)
        screen.card = Mock(return_value=self.faith)
        screen.text = Mock(return_value="弃置")
        screen.t.require.side_effect = lambda fn, msg: self.assertTrue(fn(), msg)
        with self.assertRaisesRegex(AssertionError, "储备按钮"):
            screen.store_buff(self.faith)
        screen.t.tap.assert_not_called()

    def test_reserve_requires_both_buffs_and_a_free_slot(self):
        for completed in ([], ["信念"], ["士气"]):
            s = Strategy(dict(OPTIONS, 获取士气=False, 获取信念=False), completed)
            s.sync(self.base, [self.crt])
            self.assertIsNone(s.reserve_candidate())
        s = Strategy(OPTIONS, ["信念", "士气"])
        for active, reserve in [(self.base, []), (self.base + [self.crt], [self.attack]),
                                (self.base, [self.faith, self.morale, Card("回复"), self.base[0]]),
                                (self.base[:2] + [self.faith], [self.crt])]:
            s.sync(active, reserve)
            self.assertIsNone(s.reserve_candidate())
        s.sync(self.base, [self.crt, self.attack])
        self.assertEqual(s.reserve_candidate(), self.attack)

    def test_no_click_if_reserve_disappears_before_return_to_map(self):
        s = Strategy(OPTIONS, ["士气", "信念"])
        s.sync(self.base, [self.crt])
        screen = CardScreen(Mock())
        screen.open_list = screen.close_list = Mock()
        screen.read_row = Mock(side_effect=[(self.base, 197), ([], 197)])
        screen.t.require.return_value = "AUTOON"
        screen.manage(s)
        screen.t.tap.assert_not_called()
        self.assertIsNone(s.reserve_candidate())

    def test_takeover_or_consumption_fills_from_verified_reserve(self):
        for event in ("初始化", "战斗", "战斗后遇到岔路"):
            with self.subTest(event=event):
                strategy = Strategy(OPTIONS.copy(), ["士气", "信念"] if event == "初始化" else ["士气"])
                screen = CardScreen(Mock())
                screen.open_list = Mock()
                screen.close_list = Mock()
                screen.reserve_detail = Mock(return_value=True)
                screen.listing = Mock(return_value=True)
                screen.choose_road = Mock()
                screen.text = Mock(return_value="AUTOON")
                screen.exploring = Mock(return_value=True)
                screen.choice = Mock(return_value=False)
                screen.fork = Mock(side_effect=[False, event == "战斗后遇到岔路", False])
                screen.battle_auto_state = Mock(return_value=None)
                screen.battle_visible = Mock(return_value=event != "初始化")
                rows = [(self.base, 197), ([self.crt], 197), (self.base + [self.crt], 197)]
                if event != "初始化":
                    strategy.sync(self.base + [self.faith], [self.crt])
                screen.read_row = Mock(side_effect=rows)
                screen.t.require.side_effect = lambda fn, msg: fn()
                screen.t.wait_for_screen.side_effect = lambda fn, **kw: "结束" if screen.close_list.called else fn()
                screen.run(strategy, True)
                screen.reserve_detail.assert_called_once_with(self.crt)
                self.assertEqual(screen.t.tap.call_args_list, [call(302, 352), call(912, 500)])
                self.assertEqual(strategy.active, self.base + [self.crt])
                self.assertEqual(strategy.reserve, [])

    def test_fork_alone_does_not_recheck_pending_buff(self):
        self.s.sync(self.base + [self.faith], [self.crt])
        screen = CardScreen(Mock())
        screen.rest_stop = Mock(return_value=False)
        screen.text = Mock(return_value="")
        screen.continue_prompt = Mock(return_value=None)
        screen.battle_auto_state = Mock(return_value=None)
        screen.fork = Mock(side_effect=[True, False])
        screen.choose_road = Mock()
        screen.choice = Mock(return_value=False)
        screen.exploring = Mock(return_value=True)
        screen.battle_visible = Mock(return_value=False)
        screen.on_home_or_finished = Mock(return_value=True)
        screen.manage = Mock()
        screen.t.wait_for_screen.side_effect = lambda fn, **kw: fn()
        self.assertTrue(screen.run(self.s, True))
        screen.choose_road.assert_called_once()
        screen.manage.assert_not_called()

    def test_battle_marks_buff_without_opening_list(self):
        for event in ("战斗", "战斗奖励", "道中排轴", "开启战斗自动"):
            with self.subTest(event=event):
                strategy = Strategy(OPTIONS.copy())
                strategy.sync(self.base + [self.faith], [])
                screen = CardScreen(Mock())
                screen.open_list = Mock()
                screen.run_road_battle = Mock()
                screen.start_battle_auto = Mock()
                screen.t.wait_for_screen.side_effect = [event, "结束"]
                self.assertTrue(screen.run(strategy, True))
                self.assertEqual(strategy.done, {"信念"})
                self.assertEqual(strategy.active, self.base)
                self.assertFalse(strategy.pending)
                screen.open_list.assert_not_called()

    def test_choice_with_pending_buff_does_not_open_list(self):
        screen = CardScreen(Mock())
        self.s.sync(self.base + [self.morale], [self.crt])
        screen.open_list = Mock()
        screen.refresh = Mock(return_value=[self.faith])
        screen.store_buff = Mock()
        screen.pick(self.s)
        screen.open_list.assert_not_called()
        screen.store_buff.assert_called_once_with(self.faith)
        self.assertEqual(self.s.pending, {"士气"})

    def test_partial_scroll_retries_before_reading_reserve(self):
        screen = CardScreen(Mock())
        screen.listing = Mock(return_value=True)
        screen.image = Mock()
        screen.image.return_value.mean.return_value = 47
        screen.row = Mock(side_effect=[None, None, None, None, ([self.crt], 303)])
        screen.t.drag_vertical.side_effect = [False, True, True, True]
        screen.t.require.side_effect = lambda fn, msg: fn()
        self.assertEqual(screen.read_row("储备"), ([self.crt], 303))
        self.assertEqual(screen.t.drag_vertical.call_args_list,
                         [call(864, 585, 178), call(415, 585, 178)] * 2)
        self.assertEqual(screen.t.executor.next_frame.call_count, 4)

    def test_scroll_at_bottom_waits_for_ocr(self):
        screen = CardScreen(Mock())
        screen.listing = Mock(return_value=True)
        screen.image = Mock()
        screen.image.return_value.mean.return_value = 161
        screen.row = Mock(side_effect=[None, ([self.crt], 303)])
        screen.t.require.side_effect = lambda fn, msg: fn()
        self.assertEqual(screen.read_row("储备"), ([self.crt], 303))
        screen.t.drag_vertical.assert_not_called()

    def test_stuck_scroll_stops_without_discarding(self):
        screen = CardScreen(Mock())
        screen.row = Mock(return_value=None)
        screen.listing = Mock(return_value=True)
        screen.image = Mock()
        screen.image.return_value.mean.return_value = 47
        screen.t.require.side_effect = RuntimeError("无法确认储备")
        screen.open_list = Mock()
        screen.change_held = Mock()
        with self.assertRaisesRegex(RuntimeError, "无法确认储备"):
            screen.manage(self.s)
        self.assertEqual(screen.t.drag_vertical.call_count, 6)
        screen.change_held.assert_not_called()

    def test_discard_with_ocr_icon_prefix(self):
        t = Mock()
        t.require.side_effect = lambda fn, msg: fn() or self.fail(msg)
        screen = CardScreen(t)
        self.s.sync(self.base, [])
        screen.refresh = Mock(return_value=[Card("有色结晶", 1), Card("忽略"), Card("忽略")])
        screen.choice = Mock(side_effect=[True, False])
        screen.text = Mock(side_effect=["", "血弃置", ""])
        screen.pick(self.s)
        t.tap.assert_called_once_with(1173, 65)
