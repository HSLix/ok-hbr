import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

from dream_spiral import CardScreen, DreamSpiralTask, FLOORS, SOURCES, member_matches


class DreamSpiralTests(unittest.TestCase):
    def test_member_ocr(self):
        for expected, seen in (("朝仓可怜", "朝仓一可怜"), ("茅森月歌", "一茅森月歌"),
                               ("大岛一千子", "大岛一千子丨"), ("逢川惠", "逢惠"),
                               ("和泉由希", "和泉由稀"), ("夏洛塔・斯科波夫斯卡娅", "夏洛一塔斯科…")):
            with self.subTest(seen=seen):
                self.assertTrue(member_matches(expected, seen))
        for expected, seen in (("水濑莓", "水濑李"), ("水濑李", "水濑"), ("白虎", "白"),
                               ("朝仓可怜", "一茅森月歌"), ("茅森月歌", ""), ("手冢", "道具")):
            with self.subTest(seen=seen):
                self.assertFalse(member_matches(expected, seen))

    @patch("dream_spiral_cards.monotonic")
    def test_maximum_retries_but_resource_confirmation_is_sent_once(self, clock):
        t = self.task
        clock.return_value = 0
        t.text_at.return_value = "请选择要使用的道具"
        t.confirm_stamina = Mock(return_value=True)
        t.multiplier_dialog = Mock(return_value=True)
        t.at_maximum = Mock(return_value=False)
        t.matched_cost = Mock(side_effect=[None, None, 5])
        t.team_visible = Mock(return_value=False)

        def poll(fn, **kwargs):
            for _ in range(12):
                clock.return_value += 6
                if result := fn():
                    return result

        t.wait_for_screen = poll
        with self.assertRaisesRegex(RuntimeError, "队伍确认"):
            t.deploy_spiral("体力石")
        self.assertEqual(t.tap.call_args_list, [call(977, 512)] * 3 + [call(802, 618)])

    @patch("dream_spiral_cards.monotonic")
    def test_normal_retried_only_while_option_visible(self, clock):
        t = self.task
        clock.return_value = 0
        def read(*region):
            if region == (544, 34, 642, 80):
                return "NORMAL"
            return "AUTOON" if t.tap.call_count >= 4 else "AUTOOFF"

        def poll(fn, **kwargs):
            for _ in range(6):
                clock.return_value += 6
                if result := fn():
                    return result

        t.text_at.side_effect = read
        t.wait_for_screen = poll
        t.start_normal()
        self.assertEqual(t.tap.call_args_list, [call(462, 57)] + [call(595, 57)] * 3)

    def test_again_prompt_never_resubmitted_on_timeout(self):
        screen = Mock()
        t = self.task
        t.on_home.return_value = False
        screen.retry_prompt.return_value = True
        t.wait_for_screen = lambda fn, **kw: next((r for _ in range(8) if (r := fn())), None)
        with self.assertRaisesRegex(RuntimeError, "重复提交"):
            t.next_round(screen, "51F~", "体力石")
        screen.click_button.assert_called_once()

    def test_result_accepts_transition_after_last_retry(self):
        t = self.task
        screen = Mock()
        t.sleep = Mock()
        t.on_home.side_effect = lambda: screen.advance_result.call_count == 6
        t.prepare_team = Mock(return_value=True)
        screen.battle_menu_visible.return_value = False
        screen.retry_prompt.return_value = False
        screen.result_visible.return_value = True
        screen.advance_result.return_value = "下一步"
        self.assertTrue(t.next_round(screen, "51F~", "体力石"))
        self.assertEqual(screen.advance_result.call_count, 6)
        self.assertEqual(t.sleep.call_args_list, [call(3)] * 6)
        t.prepare_team.assert_called_once()

    def test_login_lottery_skips_then_checks_next_frame(self):
        t = self.task
        t.check_dialogs = Mock()
        t.sleep = Mock()
        t.read = Mock(side_effect=[[], [], [SimpleNamespace(name="扭蛋")], [SimpleNamespace(name="SKIP")]])
        t.wait_until = lambda check, **kwargs: check() or check()
        condition = Mock(side_effect=[None, "探索"])
        self.assertEqual(DreamSpiralTask.wait_for_screen(t, condition), "探索")
        self.assertEqual(condition.call_count, 2)
        t.tap.assert_called_once_with(1184, 46)

    def test_rollover_reward_waits_for_animation_and_yields_to_exploration(self):
        t = self.task
        t.check_dialogs = Mock()
        t.handle_login_bonus = Mock(return_value=False)
        t.reward_state = Mock(side_effect=["animation", "ready"])
        t.sleep = Mock()
        t.click = Mock()
        t.wait_until = lambda check, **kwargs: check() or check() or check()
        condition = Mock(side_effect=[None, None, "探索"])
        self.assertEqual(DreamSpiralTask.wait_for_screen(t, condition), "探索")
        t.click.assert_called_once_with(.5, .5, name="登录奖励", down_time=.1)
        self.assertEqual(t.sleep.call_args_list, [call(.5), call(2)])
        self.assertEqual(t.handle_login_bonus.call_count, 2)

    def setUp(self):
        t = self.task = DreamSpiralTask(executor=Mock(), app=None)
        t.config = t.default_config.copy()
        t.wait_for_screen = lambda condition, **kwargs: condition()
        t.tap = Mock()
        t.on_home = Mock(return_value=True)
        t.open_dungeon = Mock()
        t.text_at = Mock(return_value="")
        t.log_info = Mock()

    def test_ui_timeout_allows_slow_loading_and_preserves_longer_waits(self):
        t = self.task
        t.wait_for_screen = Mock(return_value=True)
        ready = Mock()
        t.require(ready, "menu")
        t.require(ready, "return", 120)
        self.assertEqual(t.wait_for_screen.call_args_list, [
            call(ready, time_out=60, settle_time=0.3),
            call(ready, time_out=120, settle_time=0.3),
        ])

    def test_setting_confirmation_survives_reload_only_after_accept(self):
        t = self.task
        t.run_task = Mock()
        with TemporaryDirectory() as tmp, patch("dream_spiral.Config.config_folder", tmp), \
                patch("spiral_reminder.confirm_setting", side_effect=[False, True]) as prompt:
            (Path(tmp) / "DreamSpiralTask.json").write_text("{}", "utf-8")
            t.load_config()
            t.run()
            t.run_task.assert_not_called()
            t.load_config()
            t.run()
            t.run_task.assert_called_once()
            t.load_config()
            t.run()
            self.assertEqual(t.run_task.call_count, 2)
            self.assertEqual(prompt.call_count, 2)

    def prepare_rewards(self, titles):
        t = self.task
        t.sleep = Mock()
        t.check_network = Mock()
        t.limited_dialog = Mock(return_value=None)
        t.tutorial_button = Mock(return_value=None)
        t.reward_notice = Mock(side_effect=titles)

    def test_no_plan_uses_selected_team(self):
        t = self.task
        t.config.update({"_无方案队伍": "13", "Boss 战斗": "AUTO FULL"})
        t.prepare_team = Mock(return_value=False)
        t.run_task()
        self.assertEqual(t.plan_team, "13")
        self.assertEqual(t.plan_members, ())

    def test_road_default_and_missing_plan_before_deploy(self):
        t = self.task
        self.assertEqual(t.config["道中战斗"], "AUTO FULL")
        self.assertIn("AUTO NORMAL", t.config_type["道中战斗"]["options"])
        self.assertIn("切换至 AUTO NORMAL", t.config_type["道中排轴异常处理"]["options"])
        self.assertNotIn("AUTO NORMAL", t.config_type["Boss 战斗"]["options"])
        self.assertEqual(t.config["道中排轴异常处理"], "切换至 AUTO FULL")
        t.config["道中战斗"] = "战斗方案"
        with self.assertRaisesRegex(ValueError, "道中战斗方案"):
            t.run_task()
        t.open_dungeon.assert_not_called()

    def test_boss_modes_and_legacy_config(self):
        t = self.task
        self.assertEqual(t.config_type["Boss 战斗"]["options"], ["手动接管", "战斗方案", "AUTO FULL"])
        with TemporaryDirectory() as tmp, patch("dream_spiral.Config.config_folder", tmp):
            path = Path(tmp) / "DreamSpiralTask.json"
            for old, mode in [(False, "手动接管"), (True, "战斗方案")]:
                path.write_text(json.dumps({"Boss 自动排轴": old, "战斗方案": "旧方案"}), "utf-8")
                t.load_config()
                self.assertEqual(t.config["Boss 战斗"], mode)
                self.assertEqual(t.config["战斗方案"], "旧方案")
                t.config["Boss 战斗"] = "AUTO FULL"
                t.load_config()
                self.assertEqual(t.config["Boss 战斗"], "AUTO FULL")

    @patch("dream_spiral.BattlePlayer")
    @patch("dream_spiral.CardScreen")
    def test_background_only_runs_current_battle(self, cls, player):
        t = self.task
        t.config.update({"后台排轴（实验）": True, "道中战斗": "战斗方案", "Boss 战斗": "手动接管"})
        screen = cls.return_value
        with patch("dream_spiral.Library"), patch("dream_spiral.resolve_plans",
                return_value=(1, [], {"道中战斗方案": "axis"})), patch("dream_spiral.compile_axis"):
            screen.battle_auto_state.return_value = "AUTOON"
            with self.assertRaisesRegex(RuntimeError, "关闭 AUTO"):
                t.run_task()
            player.return_value.play.assert_not_called()
            screen.battle_auto_state.return_value = "AUTOOFF"
            t.run_task()
            player.assert_called_with(t, screen.road_finished, screen.partners, background=True)
            player.return_value.play.assert_called_once_with(screen.road_rounds)
            screen.play_plan.assert_not_called()

    @patch("dream_spiral.CardScreen")
    def test_independent_road_and_boss_plans(self, cls):
        t = self.task
        t.config.update({"道中战斗": "战斗方案", "道中战斗方案": "一", "战斗方案": "二"})
        def axis(name):
            return SimpleNamespace(title=name, team=[(c, "", "") for c in "甲乙丙丁戊己"])
        t.config["队伍选择"] = "13"
        cls.return_value.battle_auto_state.return_value = "AUTOOFF"
        t.text_at.return_value = "开始行动"
        with patch("dream_spiral.Library") as lib, patch("dream_spiral.read_jpg", side_effect=axis), \
                patch("dream_spiral.compile_axis", side_effect=lambda a, _: [a.title]):
            lib.return_value.plans = {"二": {"team": 8}, "一": {"team": 0}}
            lib.return_value.load.side_effect = lambda name: name
            t.run_task()
            cls.return_value.play_plan.assert_called_once_with(road=True)
            t.config["Boss 战斗"] = "战斗方案"
            cls.return_value.battle_auto_state.return_value = None
            t.prepare_team = Mock(return_value=True)
            t.run_task()
        self.assertEqual(cls.return_value.rounds, ["二"])
        self.assertEqual(cls.return_value.road_rounds, ["一"])
        self.assertEqual(t.plan_team, "8")

    @patch("dream_spiral.CardScreen")
    @patch("dream_spiral.compile_axis", return_value=[])
    @patch("dream_spiral.read_jpg")
    @patch("dream_spiral.Library")
    def test_resolve_plans_before_deployment(self, lib, read, compile_axis, screen):
        t = self.task
        t.config.update({"Boss 战斗": "战斗方案", "战斗方案": "甲", "_无方案队伍": "13",
                         "道中战斗": "战斗方案", "道中战斗方案": "乙"})
        t.prepare_team = Mock(return_value=False)
        team = [(n, "", "") for n in "甲乙丙丁戊己"]
        read.return_value.team = team
        for boss, road, expected in [(0, 0, "当前队伍"), (0, 5, "5"), (6, 0, "6"), (6, 6, "6")]:
            lib.return_value.plans = {"甲": {"team": boss}, "乙": {"team": road}}
            t.run_task()
            self.assertEqual(t.plan_team, expected)
        t.open_dungeon.reset_mock()
        lib.return_value.plans["乙"]["team"] = 7
        with self.assertRaisesRegex(ValueError, "统一队伍"):
            t.run_task()
        read.side_effect = [SimpleNamespace(team=team), SimpleNamespace(team=team[::-1])]
        with self.assertRaisesRegex(ValueError, "第 1 位"):
            t.run_task()
        t.open_dungeon.assert_not_called()

    @patch("dream_spiral.selected_team", return_value=(13, []))
    def test_verify_deployment_names_and_number(self, selected):
        t = self.task
        t.plan_team = "当前队伍"
        t.plan_members = ("手冢", "瑞原蓝娜", "夏洛塔・斯科波夫斯卡娅", "七濑七海", "丸山奏多", "黑泽真希")
        t.team_visible = Mock(return_value=True)
        actual = ["手冢-咲", "瑞原-蓝娜", "夏洛塔·斯科…", "七濑-七海", "丸山奏多", "黑泽真希"]
        t.text_at.side_effect = actual
        t.verify_plan_team()
        t.plan_team = "12"
        with self.assertRaisesRegex(RuntimeError, "预期队伍 12"):
            t.verify_plan_team()
        t.plan_team = "13"
        t.text_at.side_effect = ["选择要使用的道具", *actual[:-1], "逢川惠"]
        t.confirm_stamina = t.multiplier_dialog = t.matched_cost = Mock(return_value=True)
        t.select_team = Mock()
        with self.assertRaisesRegex(RuntimeError, "第 6 位"):
            t.deploy_spiral("入场券")
        t.select_team.assert_called_once_with(t.team_visible, "13")
        self.assertNotIn(call(640, 660), t.tap.call_args_list)

    def test_fight_ends_on_known_dialog_without_clicking(self):
        t = self.task
        s = CardScreen(t)
        s.text = Mock(return_value="")
        t.reward_notice = Mock(return_value=None)
        for region, title in [((440, 328, 970, 386), "获得灵巧因子Lv.2！"),
                              ((320, 45, 960, 480), "玩家 Rank 提升"),
                              ((510, 65, 770, 112), "有色结晶持有情况"),
                              ((850, 129, 1095, 185), "获取潜在天赋")]:
            t.text_at.side_effect = lambda *r: title if r == region else ""
            self.assertTrue(s.battle_finished())
        t.text_at.side_effect = lambda *r: ""
        self.assertFalse(s.battle_finished())
        t.reward_notice.return_value = "已获取光辉戒指"
        self.assertTrue(s.battle_finished())
        t.tap.assert_not_called()

    def test_retreat_to_battle_menu_then_start_next_round(self):
        t = self.task
        t.on_home.return_value = False
        t.text_at.return_value = ""
        t.prepare_team = Mock(return_value=True)
        t.open_dungeon_from_battle_menu = Mock()
        screen = CardScreen(t)
        labels = {(867, 303, 985, 348): "废域"}
        screen.text = lambda *region: labels.get(region, "")
        self.assertIsNone(screen.retreat_destination())
        labels[870, 165, 1010, 222] = "棱镜战"
        self.assertEqual(screen.retreat_destination(), "战斗菜单")
        self.assertTrue(t.next_round(screen, "51F~", "体力石"))
        t.open_dungeon.assert_not_called()
        t.open_dungeon_from_battle_menu.assert_called_once_with("梦幻螺旋")
        t.prepare_team.assert_called_once_with("51F~", "体力石")

    def test_center_reward_when_continue_blinks(self):
        t = self.task
        t.sleep = Mock()
        for title in ("获得精神因子LV.2！", "获得新物品", "获得"):
            t.text_at.side_effect = lambda *r: title if r == (440, 328, 970, 386) else ""
            self.assertTrue(t.close_spiral_dialog())
        self.assertEqual(t.tap.call_args_list, [call(640, 452)] * 3)
        t.text_at.return_value = "可获得的卡片"
        t.text_at.side_effect = None
        self.assertFalse(t.close_spiral_dialog())

    def test_auto_rewards_can_repeat_and_close_without_clicks(self):
        self.prepare_rewards(["已获取冰霜戒指", "已获取光辉戒指"] * 25 + [None] * 4)
        self.task.check_dialogs()
        self.task.tap.assert_not_called()

    @patch("dream_spiral_cards.monotonic", side_effect=[0, 0, 3, 3, 4, 4])
    def test_extra_battle_claims_identical_drops(self, clock):
        self.prepare_rewards(["已获取冰霜戒指"] * 2 + ["已获取光辉戒指"] + [None] * 4)
        self.task.manual_rewards = True
        self.task.check_dialogs()
        self.assertEqual(self.task.tap.call_args_list, [call(640, 360)] * 3)

    def test_crystal_dialog_closes_before_and_after_energy_depletion(self):
        for manual in (False, True):
            t = self.task
            self.prepare_rewards([None, None])
            t.manual_rewards = manual
            t.tap.reset_mock()
            t.text_at.side_effect = ["有色结晶持有情况", "", "", "", "", ""]
            t.wait_until = lambda fn, **kw: fn()
            t.check_dialogs()
            t.tap.assert_called_once_with(1078, 90)
            self.assertEqual(t.reward_notice.call_count, 2)

    @patch("dream_spiral_cards.monotonic", side_effect=[0, 0, 3, 3])
    def test_talent_pages_use_only_right_panel_heading(self, clock):
        t = self.task
        self.prepare_rewards([None] * 3)
        titles = iter(["获取潜在天赋", "获取潜在天赋", "潜在天赋"])
        t.text_at.side_effect = lambda *r: next(titles) if r == (850, 129, 1095, 185) else ""
        t.check_dialogs()
        self.assertEqual(t.tap.call_args_list, [call(1065, 663)] * 2)

    def test_player_rank_dialogs(self):
        t = self.task
        t.sleep = Mock()
        t.text_at.return_value = "已获取经验"
        self.assertFalse(t.close_spiral_dialog())
        t.text_at.return_value = "已获取玩家RANK经验"
        self.assertTrue(t.close_spiral_dialog())
        t.tap.assert_called_once_with(640, 600)

    def test_crystal_card_is_not_a_dialog(self):
        self.task.text_at.return_value = "有色结晶"
        self.assertFalse(self.task.close_crystal_dialog())
        self.task.tap.assert_not_called()

    def test_stuck_crystal_dialog_does_not_repeat_clicks(self):
        t = self.task
        t.text_at.return_value = "有色结晶持有情况"
        t.sleep = Mock()
        t.wait_until = lambda fn, **kw: fn()
        with self.assertRaisesRegex(RuntimeError, "弹窗未关闭"):
            t.close_crystal_dialog()
        t.tap.assert_called_once_with(1078, 90)

    def test_auto_reward_limit(self):
        self.prepare_rewards([f"已获取戒指{i}" for i in range(51)])
        with self.assertRaisesRegex(RuntimeError, "超过 50"):
            self.task.check_dialogs()

    @patch("dream_spiral_cards.monotonic")
    def test_stuck_auto_reward_stops_after_five_retries(self, clock):
        self.prepare_rewards(["已获取冰霜戒指"] * 40)
        clock.return_value = 0
        self.task.sleep.side_effect = lambda seconds: setattr(clock, "return_value", clock.return_value + seconds)
        times = []
        self.task.tap.side_effect = lambda *args: times.append(clock.return_value)
        with self.assertRaisesRegex(RuntimeError, "未关闭"):
            self.task.check_dialogs()
        self.assertEqual(len(times), 6)
        self.assertTrue(all(b - a >= 3 for a, b in zip(times, times[1:])))

    @patch("dream_spiral_cards.monotonic")
    def test_skip_rechecks_after_delay_and_resets_on_new_page(self, clock):
        t = self.task
        t.login_lottery_visible = Mock(return_value=True)
        t.sleep = Mock()
        for second in range(18):
            clock.return_value = second
            self.assertTrue(t.skip_login_lottery())
        self.assertEqual(t.tap.call_args_list, [call(1184, 46)] * 6)
        clock.return_value = 18
        with self.assertRaisesRegex(RuntimeError, "补点 5 次"):
            t.skip_login_lottery()
        t.login_lottery_visible.return_value = False
        self.assertFalse(t.skip_login_lottery())
        t.login_lottery_visible.return_value = True
        self.assertTrue(t.skip_login_lottery())
        self.assertEqual(t.tap.call_count, 7)

    @patch("dream_spiral.CardScreen.run")
    def test_default_deploys_and_starts_normal(self, monitor):
        t = self.task
        self.assertEqual(len(FLOORS), 11)
        self.assertEqual(FLOORS[:2], ("51F~", "46F-50F"))
        self.assertEqual(len(SOURCES), 4)
        t.select_floor = Mock()
        t.at_maximum = Mock(return_value=True)
        t.text_at.side_effect = ["51F～", "挑战", "请选择要使用的道具", "体力石", "99",
                                 "", "已选择", "体力石", "OK", "奖励倍率", "体力石", "OK",
                                 "奖励倍率", "体力石", "OK", "消耗数5", "×5", "出击", "一键自动编队",
                                 "AUTOOFF", "NORMAL", "AUTOON"]
        t.run_task()
        monitor.assert_called_once()
        t.open_dungeon.assert_called_once_with("梦幻螺旋")
        t.select_floor.assert_called_once_with("51F~")
        self.assertEqual(t.tap.call_args_list, [call(834, 580), call(527, 350), call(824, 584),
                                                call(977, 512), call(802, 618), call(640, 660),
                                                call(462, 57), call(595, 57)])
        t.text_at.assert_called_with(400, 34, 525, 80)

    def test_auto_timeout_does_not_retry_deployment(self):
        t = self.task
        t.select_floor = t.select_team = Mock()
        t.confirm_stamina = t.team_visible = Mock(return_value=True)
        t.matched_cost = Mock(return_value=1)
        t.multiplier_dialog = Mock(return_value=True)
        t.text_at.side_effect = ["51F", "挑战", "请选择要使用的道具", "LOADING"]
        t.wait_for_screen = Mock(wraps=t.wait_for_screen)
        with self.assertRaisesRegex(RuntimeError, "AUTO"):
            t.run_task()
        self.assertEqual(t.wait_for_screen.call_args.kwargs["time_out"], 60)
        self.assertEqual(t.tap.call_args_list.count(call(640, 660)), 1)

    def test_only_auto_off_opens_menu(self):
        for state in ("AUTOSAVING", "AUTOON", "AUTO"):
            self.task.text_at.return_value = state
            with self.assertRaisesRegex(RuntimeError, "AUTO OFF"):
                self.task.start_normal()
        self.task.tap.assert_not_called()

    @patch("dream_spiral.monotonic", side_effect=[0, 1, 3, 3])
    def test_retry_missed_auto_off_click(self, clock):
        t = self.task
        t.wait_for_screen = lambda condition, **kwargs: any(condition() for _ in range(3))
        t.text_at.side_effect = ["AUTOOFF", "", "", "AUTOOFF", "NORMAL", "AUTOON"]
        t.start_normal()
        self.assertEqual(t.tap.call_args_list, [call(462, 57), call(462, 57), call(595, 57)])

    @patch("dream_spiral.monotonic", side_effect=[0, 3, 6, 6, 9, 9, 12, 12, 15, 15, 18, 18])
    def test_retry_requires_auto_off_and_stops_after_five_retries(self, clock):
        t = self.task
        t.wait_for_screen = lambda condition, **kwargs: any(condition() for _ in range(7))
        t.text_at.side_effect = ["AUTOOFF", "", "AUTOON"] + ["", "AUTOOFF"] * 5 + [""]
        with self.assertRaisesRegex(RuntimeError, "NORMAL"):
            t.start_normal()
        self.assertEqual(t.tap.call_args_list, [call(462, 57)] * 6)

    def test_never_select_full(self):
        self.task.text_at.side_effect = ["AUTOOFF", "FULL"]
        with self.assertRaisesRegex(RuntimeError, "NORMAL"):
            self.task.start_normal()
        self.task.tap.assert_called_once_with(462, 57)

    def test_empty_daily(self):
        t = self.task
        t.config["消耗源"] = "日常体力"
        t.select_floor = Mock()
        t.text_at.side_effect = ["51F", "挑战", "请选择要使用的道具", "体力", "0", "取消"]
        t.run_task()
        self.assertEqual(t.tap.call_args_list, [call(834, 580), call(452, 582)])

    def test_scroll_and_reject_wrong_detail(self):
        t = self.task
        t.sleep = Mock()
        t.drag_line = Mock(return_value=True)
        t.precise_click = Mock()
        t.text_at.side_effect = ["梦幻螺旋", "6F-10F"]
        box = SimpleNamespace(name="1F - 5F", x=80, y=300, width=100, height=30)
        t.read = Mock(side_effect=[[SimpleNamespace(name="11F-15F")], [box]])
        with self.assertRaises(RuntimeError):
            t.prepare_team("1F-5F", "入场券")
        t.drag_line.assert_called_once_with(300, 520, 930, 520)
        t.precise_click.assert_called_once_with(130, 315)
        t.tap.assert_not_called()

    @patch("dream_spiral.CardScreen")
    def test_midrun_does_not_deploy(self, cls):
        t = self.task
        t.on_home.return_value = False
        t.config["接管时已生效增益"] = "信念"
        cls.return_value.energy_notice.return_value = False
        cls.return_value.continue_prompt.return_value = None
        cls.return_value.choice.return_value = True
        t.run_task()
        strategy, takeover = cls.return_value.run.call_args.args
        self.assertTrue(takeover)
        self.assertEqual(strategy.waiting, {"士气"})
        t.open_dungeon.assert_not_called()
        t.tap.assert_not_called()

    @patch("dream_spiral.CardScreen")
    def test_start_from_floor_selection_deploys_new_round(self, cls):
        t = self.task
        t.on_home.return_value = False
        cls.return_value.floor_selection_visible.return_value = True
        t.prepare_team = Mock(return_value=True)
        cls.return_value.run.return_value = True
        t.run_task()
        t.open_dungeon.assert_not_called()
        t.prepare_team.assert_called_once_with("51F~", "体力石")
        cls.return_value.run.assert_called_once()
        self.assertFalse(cls.return_value.run.call_args.args[1])

    @patch("dream_spiral.CardScreen")
    def test_energy_notice_is_direct_takeover_by_default(self, cls):
        t = self.task
        t.on_home.return_value = False
        cls.return_value.energy_notice.return_value = True
        t.run_task()
        strategy, takeover = cls.return_value.run.call_args.args
        self.assertTrue(takeover)
        self.assertFalse(strategy.config["能量耗尽后再战5次"])
        t.open_dungeon.assert_not_called()

    @patch("dream_spiral.CardScreen")
    def test_disabled_still_monitors_battle_after_normal(self, cls):
        t = self.task
        t.config["自动选卡"] = False
        t.prepare_team = Mock(return_value=True)
        t.run_task()
        cls.return_value.run.assert_called_once()
        self.assertFalse(cls.return_value.run.call_args.args[0].config["自动选卡"])

    @patch("dream_spiral.CardScreen")
    def test_repeat_uses_new_strategy_and_max_each_round(self, cls):
        t = self.task
        t.config.update({"刷取次数": 2, "消耗源": "日常体力"})
        t.select_floor = Mock()
        t.confirm_stamina = Mock(return_value=True)
        t.multiplier_dialog = Mock(return_value=True)
        t.matched_cost = Mock(side_effect=[5, 2])
        t.team_visible = Mock(return_value=True)
        t.start_normal = Mock()
        t.text_at.side_effect = ["51F", "挑战", "请选择要使用的道具"] * 2
        cls.return_value.run.return_value = True
        t.run_task()
        self.assertEqual(t.tap.call_args_list.count(call(977, 512)), 2)
        self.assertEqual(t.confirm_stamina.call_args_list, [call("体力"), call("体力")])
        first, second = cls.return_value.run.call_args_list
        self.assertIsNot(first.args[0], second.args[0])

    @patch("dream_spiral.CardScreen")
    def test_defeat_counts_once_and_timeout_still_stops(self, cls):
        t = self.task
        self.assertFalse(t.config["战败一次后立即停止"])
        t.config["刷取次数"] = 3
        t.prepare_team = t.next_round = Mock(return_value=True)
        screen = cls.return_value

        def run(*args):
            if screen.run.call_count == 1:
                screen.defeat_settled = True
            return False

        screen.run.side_effect = run
        t.run_task()
        self.assertEqual(screen.run.call_count, 2)
        screen.run.reset_mock()
        t.config["战败一次后立即停止"] = True
        t.run_task()
        screen.run.assert_called_once()

    @patch("dream_spiral.CardScreen")
    def test_defeat_reward_takeover_counts_as_first(self, cls):
        t = self.task
        t.config["刷取次数"] = 2
        t.on_home.return_value = False
        screen = cls.return_value
        screen.defeat_visible.return_value = True
        screen.finish_defeat.side_effect = lambda: setattr(screen, "defeat_settled", True)
        t.next_round = Mock(return_value=True)
        t.run_task()
        screen.finish_defeat.assert_called_once()
        t.next_round.assert_called_once()
        screen.run.assert_called_once()
        self.assertFalse(screen.run.call_args.args[1])

    @patch("dream_spiral.CardScreen")
    def test_timeout_never_starts_another_round(self, cls):
        t = self.task
        t.config["刷取次数"] = 3
        t.prepare_team = Mock(return_value=True)
        cls.return_value.run.return_value = False
        t.run_task()
        t.prepare_team.assert_called_once()

    @patch("dream_spiral.CardScreen")
    def test_takeover_counts_as_first(self, cls):
        t = self.task
        t.config.update({"刷取次数": 2, "接管时已生效增益": "士气"})
        t.on_home.return_value = False
        t.next_round = Mock(return_value=True)
        cls.return_value.run.return_value = True
        t.run_task()
        t.next_round.assert_called_once()
        first, second = cls.return_value.run.call_args_list
        self.assertEqual(first.args[0].done, {"士气"})
        self.assertFalse(second.args[0].done)
        self.assertFalse(second.args[1])

    def test_reject_unconfirmed_maximum(self):
        t = self.task
        t.confirm_stamina = t.multiplier_dialog = Mock(return_value=True)
        t.at_maximum = Mock(return_value=False)
        t.text_at.return_value = "请选择要使用的道具"
        with self.assertRaisesRegex(RuntimeError, "最高倍率"):
            t.deploy_spiral("入场券")
        t.tap.assert_called_once_with(977, 512)
