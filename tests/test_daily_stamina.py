import unittest
import numpy as np
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

from viewport import Viewport

from daily_stamina import DailyStaminaTask, RepeatOrbTask, GROUPS, ORB_GROUP, visible_cards
from daily_stamina import (PRISM, GEM_PRISM, GEM_CHOICES, PRISM_BOSSES, PRISM_LEVELS,
                           GEM_LEVELS, SPIDER_LEVELS, detail_rows)


def labels(*names):
    return [SimpleNamespace(name=name, x=x * 100, width=80) for x, name in enumerate(names)]


class DailyStaminaTests(unittest.TestCase):
    def setUp(self):
        self.task = DailyStaminaTask(executor=Mock(method=Mock(width=1280, height=720)), app=None)
        self.task.ocr = Mock(return_value=[])
        self.task.wait_until = lambda condition, **kwargs: condition()
        self.task.tap = Mock()
        self.task.precise_click = Mock()
        self.task.read_level = Mock(return_value=4)
        self.task.text_at = Mock(return_value="CLEAR")

    @patch("title_entry.TitleEntryTask.recover_home")
    def test_network_recovery_does_not_restart_challenge(self, recover):
        self.task.config = self.task.default_config.copy()
        self.task.sleep = Mock()
        self.task.log_info = Mock()
        self.task.ocr.side_effect = [
            labels("连接不到网络。"), [SimpleNamespace(x=600, y=530, width=80, height=40)]
        ]
        self.task.run()
        recover.assert_called_once()
        self.task.precise_click.assert_called_once_with(640, 550)
        self.task.tap.assert_not_called()

    def test_settings(self):
        self.assertEqual(self.task.default_config["难度"], "等级4")
        self.assertEqual(len(ORB_GROUP), 18)
        self.assertEqual(len(ORB_GROUP), sum(map(len, GROUPS)))
        self.assertEqual(list(ORB_GROUP), self.task.config_type["光球种类"]["options"])

    def test_training_prism_settings(self):
        self.assertEqual(len(PRISM_BOSSES), 3)
        self.assertEqual(PRISM_LEVELS, [f"等级{i}" for i in range(1, 11)])
        self.assertEqual(GEM_LEVELS, [f"等级{i}" for i in range(8, 14)])
        self.assertEqual(SPIDER_LEVELS, [f"等级{i}" for i in range(13, 17)])
        self.assertEqual(GEM_CHOICES["群山重锤（红宝石）"], "群山重锤")
        config = self.task.config_type["宝石棱镜战种类"]["sub_configs"]
        self.assertEqual(config["阿拉克尼巨蛛A（亚历山大石）"], ["巨蛛等级"])

    def test_detail_rows_match_only_same_row_at_4k(self):
        boxes = [SimpleNamespace(name=name, y=y * 3 - 30, height=60) for name, y in [
            ("详情", 209), ("[幻影]掩面死神Ο：等级11", 297), ("推荐战力", 334),
            ("详情", 317), ("[幻影]掩面死神O：等级12", 405), ("详情", 534)]]
        self.assertEqual(detail_rows(boxes, Viewport(3840, 2160)), {"掩面死神O等级11": 317})

    def test_interrupted_prism_scroll_leaves_without_starting(self):
        task = self.task
        task.config = task.default_config.copy()
        task.on_home = Mock(return_value=True)
        task.text_at.return_value = "宝石棱镜战"
        task.drag_vertical = Mock(return_value=False)
        task.sleep = Mock()
        task.log_info = Mock()
        task.start_skip = Mock()
        task.leave_training_prism = Mock()
        task.read = Mock()
        with patch("daily_stamina.detail_rows", return_value={"群山重锤": 300}):
            task.config["宝石棱镜战种类"] = "阿拉克尼巨蛛A（亚历山大石）"
            task.skip_prism(GEM_PRISM)
        task.drag_vertical.assert_called_once()
        task.leave_training_prism.assert_called_once()
        task.start_skip.assert_not_called()

    def test_training_prism_only_skips_verified_target(self):
        task = self.task
        task.config = {**task.default_config, "消耗类型": GEM_PRISM, "再次挑战": True}
        task.on_home = Mock(return_value=True)
        task.select_prism_row = Mock()
        task.start_skip = Mock(return_value=True)
        task.confirm_multiplier = Mock()
        task.finish_skip = Mock(return_value=True)
        task.leave_training_prism = Mock()
        task.text_at.side_effect = ["宝石棱镜战", "宝石棱镜战", "[幻影]群山重锤：等级13", "跳过"]
        task.run_task()
        self.assertEqual([c.args[2] for c in task.select_prism_row.call_args_list],
                         ["群山重锤", "群山重锤等级13"])
        task.start_skip.assert_called_once_with(931, 578)
        task.confirm_multiplier.assert_called_once_with("体力")
        task.finish_skip.assert_called_once_with()
        task.leave_training_prism.assert_called_once()

    def test_prism_wrong_level_or_battle_only_stops(self):
        task = self.task
        task.config = {**task.default_config, "消耗类型": PRISM}
        task.on_home = Mock(return_value=True)
        task.select_prism_row = Mock()
        task.start_skip = Mock()
        for level, button in [(9, "跳过"), (10, "战斗")]:
            task.text_at.side_effect = ["棱镜战", "棱镜战", f"[幻影]深渊重锤：等级{level}", button]
            with self.assertRaisesRegex(RuntimeError, "跳过按钮"):
                task.run_task()
        task.start_skip.assert_not_called()

    def test_split_elements(self):
        cards = visible_cards(labels("加重光球", "(雷)", "3/3", "加重光球（光）"))
        self.assertEqual(cards, {"加重光球（雷）": 40, "加重光球（光）": 340})

    def test_select_every_card_from_either_end(self):
        self.task.executor.method.height = 720
        for index, group in enumerate(GROUPS):
            for name in group:
                for reverse in (False, True):
                    pages = [labels(*group[i:i + 3]) for i in range(len(group) - 2)]
                    if reverse:
                        pages.reverse()
                    self.task.read = Mock(side_effect=pages)
                    self.task.tap.reset_mock()
                    self.task.precise_click.reset_mock()
                    self.task.select_orb(name)
                    self.assertEqual(self.task.tap.call_args_list[0], call(208 + 288 * index, 128))
                    for action in self.task.tap.call_args_list[1:]:
                        self.assertEqual(action, call(40 if reverse else 1240, 360))
                    self.task.precise_click.assert_called_once()

    def test_wrong_category_stops(self):
        self.task.read = Mock(return_value=labels("暴击光球"))
        with self.assertRaises(RuntimeError):
            self.task.select_orb("高昂光球")
        self.task.precise_click.assert_not_called()

    def test_equal_level_only_checks_clear(self):
        self.task.select_level("暴击光球", 4)
        self.task.text_at.assert_called_once()
        self.task.tap.assert_not_called()

    def test_above_maximum_stops(self):
        self.task.read_level.return_value = 3
        with self.assertRaisesRegex(RuntimeError, "高于"):
            self.task.select_level("暴击光球", 4)
        self.task.tap.assert_not_called()

    def test_missing_clear_stops_before_lowering(self):
        self.task.text_at.return_value = "UNCLEARED"
        with self.assertRaisesRegex(RuntimeError, "CLEAR"):
            self.task.select_level("暴击光球", 2)
        self.task.tap.assert_not_called()

    def test_lower_one_at_a_time_only_check_first_clear(self):
        self.task.read_level.side_effect = [4, 3, 2, 1]
        self.task.select_level("暴击光球", 1)
        self.task.text_at.assert_called_once()
        self.assertEqual(self.task.tap.call_args_list, [call(737, 145)] * 3)

    def test_unconfirmed_decrease_stops(self):
        with self.assertRaisesRegex(RuntimeError, "未确认"):
            self.task.select_level("暴击光球", 1)
        self.task.tap.assert_called_once()

    def test_challenge_with_optional_notice(self):
        for notice in (True, False):
            self.task.tap.reset_mock()
            self.task.confirm_stamina = Mock()
            self.task.text_at.side_effect = (["挑战"] + (["", "熟练度", "OK"] if notice else [])
                                             + ["请选择要使用的道具。"])
            self.task.challenge("高昂光球", 4)
            expected = [call(856, 610)] + ([call(803, 549)] if notice else [])
            self.assertEqual(self.task.tap.call_args_list, expected)
            self.task.confirm_stamina.assert_called_once()

    def test_select_normal_stamina(self):
        self.task.text_at.side_effect = ["体力", "5", "", "已选择", "体力", "OK"]
        self.task.confirm_stamina()
        self.assertEqual(self.task.tap.call_args_list, [call(979, 350), call(824, 584)])

    def test_unreadable_amount_or_wrong_resource_stops(self):
        for values in (["体力", ""], ["备用体力"]):
            self.task.text_at.side_effect = values
            with self.assertRaises(RuntimeError):
                self.task.confirm_stamina()
        self.task.tap.assert_not_called()

    def test_single_stamina_skips_maximum(self):
        for amount in (1, 3):
            self.task.tap.reset_mock()
            self.task.text_at.side_effect = (
                ["体力", str(amount), "已选择", "已选择", "体力", "OK"]
                + ["奖励倍率", "体力", "OK"] * 2 + [f"消耗数{amount}", f"×{amount}"])
            self.task.confirm_stamina()
            self.task.confirm_multiplier()
            expected = [call(824, 584)]
            if amount > 1:
                expected.append(call(977, 512))
            self.assertEqual(self.task.tap.call_args_list, expected + [call(802, 618)])

    def test_single_stamina_rejects_higher_cost(self):
        self.task.normal_stamina = 1
        self.task.text_at.side_effect = ["奖励倍率", "体力", "OK"] * 2 + ["消耗数2", "×2"]
        with self.assertRaisesRegex(RuntimeError, "仅剩 1 点"):
            self.task.confirm_multiplier()
        self.task.tap.assert_not_called()

    def test_maximum_then_deploy(self):
        self.task.log_info = Mock()
        self.task.executor.frame = np.full((720, 1280, 3), 115, dtype=np.uint8)
        self.task.text_at.side_effect = ["奖励倍率", "体力", "OK"] * 2 + [
            "消耗数5", "×5", "出击", "一键自动编队", "", ""]
        self.task.confirm_multiplier()
        self.task.deploy()
        self.assertEqual(self.task.tap.call_args_list, [call(977, 512), call(802, 618), call(640, 660)])

    def test_daily_accepts_three_stamina_with_active_arrow(self):
        self.task.executor.frame = np.full((720, 1280, 3), (126, 95, 118), dtype=np.uint8)
        self.assertFalse(self.task.at_maximum())
        self.task.text_at.side_effect = ["奖励倍率", "体力", "OK"] * 2 + ["消耗数3", "×3"]
        self.task.confirm_multiplier()
        self.assertEqual(self.task.tap.call_args_list, [call(977, 512), call(802, 618)])

    def test_repeat_orb_still_requires_maximum(self):
        task = RepeatOrbTask(executor=Mock(method=Mock(width=1280, height=720)), app=None)
        task.multiplier_dialog = Mock(return_value=True)
        task.at_maximum = Mock(return_value=False)
        task.text_at = Mock(side_effect=["消耗数3", "×3"])
        self.assertIsNone(task.matched_cost("体力石"))

    def test_mismatch_never_confirms(self):
        for color in ((126, 95, 118), (115, 115, 115)):
            self.task.executor.frame = np.full((720, 1280, 3), color, dtype=np.uint8)
            self.task.text_at.side_effect = ["奖励倍率", "体力", "OK"] * 2 + ["消耗数1", "×5"]
            self.task.tap.reset_mock()
            with self.assertRaisesRegex(RuntimeError, "奖励倍率与资源消耗数"):
                self.task.confirm_multiplier()
            self.task.tap.assert_called_once_with(977, 512)

    def test_missing_team_page_stops(self):
        self.task.text_at.side_effect = ["出击", ""]
        with self.assertRaisesRegex(RuntimeError, "队伍页"):
            self.task.deploy()
        self.task.tap.assert_not_called()

    def test_auto_on_skips_menu(self):
        self.task.text_at.return_value = "AUTOON"
        self.task.ensure_auto()
        self.task.text_at.assert_called_once_with(185, 15, 315, 69)
        self.task.tap.assert_not_called()

    def test_auto_off_selects_full_and_verifies_on(self):
        self.task.text_at.side_effect = ["AUTOOFF", "", "FULL", "AUTOON"]
        self.task.ensure_auto()
        self.assertEqual(self.task.tap.call_args_list, [call(250, 42), call(494, 42)])

    def test_open_auto_menu_selects_full_directly(self):
        self.task.text_at.side_effect = ["AUTOOFF", "FULL", "AUTOON"]
        self.task.ensure_auto()
        self.task.tap.assert_called_once_with(494, 42)

    def test_unknown_auto_state_never_clicks(self):
        self.task.text_at.return_value = "AUTOON/OFF"
        with self.assertRaisesRegex(RuntimeError, "AUTO 状态"):
            self.task.ensure_auto()
        self.task.tap.assert_not_called()

    def test_missing_full_does_not_select_normal(self):
        self.task.text_at.side_effect = ["AUTOOFF", "", "NORMAL"]
        with self.assertRaisesRegex(RuntimeError, "FULL"):
            self.task.ensure_auto()
        self.task.tap.assert_called_once_with(250, 42)

    def test_full_must_enable_auto(self):
        self.task.text_at.side_effect = ["AUTOOFF", "FULL", "AUTOOFF"]
        with self.assertRaisesRegex(RuntimeError, "未确认 AUTO ON"):
            self.task.ensure_auto()

    def test_battle_result_clicks_center_once(self):
        self.task.text_at.side_effect = ["战斗奖励BATTLERESULT", "获取道具"]
        self.task.advance_battle_result()
        self.task.tap.assert_called_once_with(640, 360)

    def test_incomplete_result_does_not_click(self):
        for texts in ([""], ["战斗奖励", ""]):
            self.task.text_at.side_effect = texts
            with self.assertRaisesRegex(RuntimeError, "战斗奖励"):
                self.task.advance_battle_result()
        self.task.tap.assert_not_called()

    def test_retries_are_extra_and_opt_in(self):
        self.task.on_home = Mock(return_value=True)
        self.task.return_home = Mock()
        self.task.config = self.task.default_config.copy()
        self.assertIs(self.task.config["再次挑战"], False)
        self.assertEqual(self.task.config["再次挑战次数"], 1)
        self.assertEqual(self.task.config["消耗源"], "体力石")
        for name in ("open_list", "select_orb", "select_level", "challenge", "confirm_multiplier",
                     "deploy", "ensure_auto", "advance_battle_result", "retry_battle", "log_info"):
            setattr(self.task, name, Mock())
        self.task.text_at.side_effect = ["再次挑战吗？", "再次挑战", "放弃", "", ""]
        self.task.run()
        self.task.retry_battle.assert_not_called()
        self.task.tap.assert_called_once_with(478, 550)
        self.task.tap.reset_mock()
        self.task.text_at.side_effect = ["再次挑战吗？", "再次挑战", "放弃", "", ""]
        self.task.reward_notice = Mock(side_effect=[None, None, None, "已获取高昂感质", None,
                                                   "已获取玩家Rank经验"] + [None] * 4)
        self.task.executor.method.width = 1280
        self.task.executor.method.height = 720
        self.task.sleep = Mock()
        self.task.config.update({"再次挑战": True, "再次挑战次数": 2})
        self.task.run()
        self.assertEqual(self.task.retry_battle.call_args_list, [call("体力石")] * 2)
        self.assertEqual(self.task.tap.call_args_list,
                         [call(478, 550), call(640, 360), call(640, 360)])
        self.task.precise_click.assert_not_called()
        self.assertEqual(self.task.challenge.call_count, 2)
        self.assertEqual(self.task.return_home.call_args_list, [call("暴击光球", 4)] * 2)

    def test_orb_already_home_no_click(self):
        self.task.read_level.return_value = None
        self.task.text_at.return_value = ""
        self.task.on_home = Mock(return_value=True)
        self.task.return_home("暴击光球", 4)
        self.task.tap.assert_not_called()

    def test_decline_only_on_retry_prompt(self):
        for texts in ([""], ["再次挑战吗？", "再次挑战", "取消"]):
            self.task.text_at.side_effect = texts
            with self.assertRaisesRegex(RuntimeError, "放弃按钮"):
                self.task.decline_retry()
        self.task.tap.assert_not_called()

    def test_decline_failure_does_not_click_twice(self):
        self.task.text_at.side_effect = ["再次挑战吗？", "再次挑战", "放弃", "再次挑战吗？"]
        with self.assertRaisesRegex(RuntimeError, "未关闭"):
            self.task.decline_retry()
        self.task.tap.assert_called_once_with(478, 550)

    def test_retries_only_use_selected_resource(self):
        self.task.confirm_stamina = Mock()
        self.task.confirm_multiplier = Mock()
        self.task.deploy = Mock()
        self.task.ensure_auto = Mock()
        self.task.advance_battle_result = Mock()
        for source in ("入场券", "体力石", "备用体力"):
            self.task.text_at.side_effect = ["再次挑战吗？", "再次挑战", "请选择要使用的道具。"]
            self.task.team_visible = Mock(return_value=source == "体力石")
            self.task.auto_state = Mock(return_value="AUTOON")
            self.task.retry_battle(source)
            self.task.confirm_stamina.assert_called_with(source)
            self.task.confirm_multiplier.assert_called_with(source)
        self.task.deploy.assert_called_once()
        self.assertEqual(self.task.advance_battle_result.call_count, 3)

    def test_retry_rejects_wrong_resource(self):
        self.task.text_at.side_effect = ["奖励倍率", "备用体力"]
        with self.assertRaisesRegex(RuntimeError, "体力石"):
            self.task.confirm_multiplier("体力石")
        self.task.tap.assert_not_called()

    def test_retry_cost_limit_and_partial_balance(self):
        self.task.log_info = Mock()
        for cost in (2, 5, 6):
            self.task.tap.reset_mock()
            self.task.text_at.side_effect = ["奖励倍率", "光球BOSS入场券", "OK"] * 2 + [
                f"消耗数{cost}", f"×{cost}"]
            if cost > 5:
                with self.assertRaisesRegex(RuntimeError, "单次上限"):
                    self.task.confirm_multiplier("入场券")
                self.task.tap.assert_called_once_with(977, 512)
            else:
                self.task.confirm_multiplier("入场券")
                self.assertEqual(self.task.tap.call_args_list, [call(977, 512), call(802, 618)])

    def test_invalid_retry_config_stops_before_first_battle(self):
        self.task.on_home = Mock(return_value=True)
        self.task.open_list = Mock()
        for count, source in ((0, "体力石"), (1, "体力"), (True, "备用体力")):
            self.task.config = {**self.task.default_config, "再次挑战": True,
                                "再次挑战次数": count, "消耗源": source}
            with self.assertRaises(ValueError):
                self.task.run()
        self.task.open_list.assert_not_called()

    def test_home_zero_skips_all_daily_modes_before_navigation(self):
        task = self.task
        task.log_info = Mock()
        task.on_home = Mock(return_value=True)
        task.ocr.side_effect = lambda **kw: labels("0") if kw.get("det") is False else []
        for mode in task.config_type["消耗类型"]["options"]:
            with self.subTest(mode=mode):
                task.config = {**task.default_config, "消耗类型": mode, "再次挑战": True}
                task.run()
                task.tap.assert_not_called()
                task.precise_click.assert_not_called()

    def test_home_nonzero_or_uncertain_continues_to_battle(self):
        task = self.task
        task.config = task.default_config.copy()
        task.on_home = Mock(return_value=True)
        task.run_battles = Mock()
        for result in (labels("5"), labels("10"), labels("O"), []):
            task.ocr.side_effect = lambda **kw: result if kw.get("det") is False else []
            task.run()
            task.run_battles.assert_called_once()
            task.run_battles.reset_mock()

    def test_zero_skips_even_with_retries_and_returns_home(self):
        task = self.task
        task.config = {**task.default_config, "再次挑战": True}
        task.open_list = task.select_orb = task.select_level = Mock()
        task.on_home = Mock(return_value=True)
        task.log_info = Mock()
        task.text_at.side_effect = ["挑战", "请选择要使用的道具", "体力", "0", "取消", "光球技能", "光球BOSS"]
        task.run()
        self.assertEqual(task.tap.call_args_list, [
            call(856, 610), call(452, 582), call(1164, 130), call(52, 50), call(52, 50)])

    def test_repeat_uses_same_resource_including_first_battle(self):
        task = RepeatOrbTask(executor=Mock(method=Mock(width=1280, height=720)), app=None)
        task.require = Mock()
        self.assertEqual(task.default_config["消耗源"], "体力石")
        self.assertEqual(set(task.config_type["消耗源"]["options"]), {"体力石", "备用体力", "入场券"})
        for source, count in (("体力石", 1), ("备用体力", 2), ("入场券", 3)):
            task.config = {**task.default_config, "刷取次数": count, "消耗源": source}
            for name in ("open_list", "select_orb", "select_level", "challenge", "confirm_multiplier",
                         "deploy", "ensure_auto", "advance_battle_result", "retry_battle", "log_info", "decline_retry"):
                setattr(task, name, Mock())
            task.run()
            task.challenge.assert_called_once_with("暴击光球", 4, source)
            task.confirm_multiplier.assert_called_once_with(source)
            self.assertEqual(task.retry_battle.call_args_list, [call(source)] * (count - 1))
            task.decline_retry.assert_called_once()

    def test_repeat_invalid_settings_stop_before_navigation(self):
        task = RepeatOrbTask(executor=Mock(method=Mock(width=1280, height=720)), app=None)
        task.open_list = Mock()
        for count, source in ((0, "体力石"), (True, "备用体力"), (1, "体力")):
            task.config = {**task.default_config, "刷取次数": count, "消耗源": source}
            with self.assertRaises(ValueError):
                task.run()
        task.open_list.assert_not_called()

    def prepare_prism(self, markers):
        task = self.task
        task.config = {**task.default_config, "消耗类型": "当期活动棱镜战（跳过）",
                       "再次挑战": True, "消耗源": "备用体力"}
        task.executor.method.width = 3840
        task.executor.method.height = 2160
        task.on_home = Mock(return_value=True)
        task.log_info = Mock()
        task.leave_prism = Mock()
        button = SimpleNamespace(name="活动棱镜战", x=1950, y=1860, width=360, height=60)
        rows = [SimpleNamespace(name="难度：XV")] + [
            SimpleNamespace(name="clear", y=3*y, height=54) for y in markers]
        task.read = Mock(side_effect=[[button], rows, rows])
        return ["活动", "讨伐列表", "开放中还剩4天", "棱镜战"]

    def test_event_uses_lowest_clear_and_normal_stamina_only(self):
        task = self.task
        task.text_at.side_effect = self.prepare_prism([543, 163, 416]) + [
            "确定要挑战棱镜战吗？", "跳过", "请选择要使用的道具", "体力", "5", "", "已选择",
            "体力", "OK"] + ["奖励倍率", "体力", "OK"] * 2 + [
            "消耗数5", "×5", "跳过", "一键自动编队", "", "获得了以下奖励", "OK", "", "", "棱镜战"]
        task.run()
        task.precise_click.assert_called_once_with(2130, 1890)
        self.assertEqual(task.tap.call_args_list, [
            call(724, 630), call(250, 345), call(1178, 600), call(931, 578),
            call(979, 350), call(824, 584), call(977, 512), call(802, 618),
            call(640, 660), call(640, 612)])
        task.leave_prism.assert_called_once()

    def test_leave_prism_verifies_home_after_event_list(self):
        task = self.task
        task.text_at.side_effect = ["棱镜战", "", "活动任务", "讨伐列表"]
        task.prism_rows = Mock(return_value=labels("难度"))
        task.on_home = Mock(side_effect=[False, True])
        task.leave_prism()
        self.assertEqual(task.tap.call_args_list, [call(52, 50)] * 3)
        self.assertEqual(task.on_home.call_count, 2)

    def test_prism_skip_requires_team_and_skip_button(self):
        for texts in (["出击"], ["跳过", ""]):
            self.task.text_at.side_effect = texts
            with self.assertRaisesRegex(RuntimeError, "队伍页"):
                self.task.finish_skip()
        self.task.tap.assert_not_called()

    def test_prism_missing_reward_never_repeats_skip(self):
        for texts in ([""], ["获得了以下奖励", "取消"]):
            self.task.tap.reset_mock()
            self.task.text_at.side_effect = ["跳过", "一键自动编队", ""] + texts
            with self.assertRaisesRegex(RuntimeError, "奖励确认窗口"):
                self.task.finish_skip()
            self.task.tap.assert_called_once_with(640, 660)

    def test_prism_stuck_reward_does_not_repeat_confirmation(self):
        self.task.log_info = Mock()
        self.task.text_at.side_effect = ["跳过", "一键自动编队", "", "获得了以下奖励", "OK",
                                         "已达到持有上限", "获得了以下奖励"]
        with self.assertRaisesRegex(RuntimeError, "弹窗未关闭"):
            self.task.finish_skip()
        self.task.log_info.assert_called_once()
        self.assertIn("持有上限", self.task.log_info.call_args.args[0])
        self.assertEqual(self.task.tap.call_args_list, [call(640, 660), call(640, 612)])

    def test_event_no_clear_leaves_list(self):
        task = self.task
        task.text_at.side_effect = self.prepare_prism([])
        task.run()
        task.leave_prism.assert_called_once()
        self.assertEqual(task.tap.call_args_list, [call(724, 630), call(250, 345)])

    def test_event_zero_cancels_both_dialogs(self):
        task = self.task
        task.text_at.side_effect = self.prepare_prism([543]) + [
            "挑战棱镜战", "跳过", "选择要使用的道具", "体力", "0", "取消", "挑战棱镜战", "取消"]
        task.run()
        task.leave_prism.assert_called_once()
        self.assertEqual(task.tap.call_args_list[4:], [call(452, 582), call(340, 578)])

    def test_event_never_uses_battle_button(self):
        task = self.task
        task.text_at.side_effect = self.prepare_prism([543]) + ["挑战棱镜战", "战斗"]
        with self.assertRaisesRegex(RuntimeError, "跳过按钮"):
            task.run()
        self.assertEqual(task.tap.call_args_list[-1], call(1178, 600))

    def prepare_dungeon(self):
        task = self.task
        task.on_home = Mock(return_value=True)
        task.config = {**task.default_config, "消耗类型": "废域（跳过）", "再次挑战": True}
        task.log_info = Mock()
        task.open_dungeon = Mock()
        task.leave_dungeon = Mock()
        task.executor.method.height = 720
        return task

    def test_hall_scrolls_both_ways(self):
        task = self.prepare_dungeon()
        task.text_at.return_value = "选择废域"
        first = labels("炎之回廊", "冰之回廊", "雷之回廊")
        last = labels("光之回廊", "暗之回廊", "黃金跳虫巢穴")
        task.read = Mock(side_effect=[first, last, last, first])
        task.select_hall("黄金跳虫巢穴")
        task.select_hall("炎之回廊")
        self.assertEqual(task.tap.call_args_list, [call(1225, 360), call(52, 360)])
        self.assertEqual(task.precise_click.call_args_list, [call(240, 400), call(40, 400)])

    def test_maze_chooses_deepest_visible_floor_and_skips_at_zero(self):
        task = self.prepare_dungeon()
        task.config["废域类型"] = "宝珠迷宫"
        task.read = Mock(return_value=[SimpleNamespace(name=name, x=x, y=290, width=100, height=28)
                                      for x, name in [(80, "B46 - B50"), (350, "B41-B45")]])
        task.text_at.side_effect = ["宝珠迷宫", "B46-B50", "跳过", "选择要使用的道具", "体力", "0", "取消"]
        task.run()
        task.precise_click.assert_called_once_with(130, 304)
        self.assertEqual(task.tap.call_args_list, [call(990, 580), call(452, 582)])
        task.leave_dungeon.assert_called_once_with("B46-B50")

    def test_dungeon_timeout_exits_without_spending(self):
        task = self.prepare_dungeon()
        task.select_hall = Mock()
        task.text_at.side_effect = ["炎之回廊", "跳过", ""]
        task.wait_until = Mock(wraps=task.wait_until)
        task.run()
        self.assertEqual(task.wait_until.call_args.kwargs["time_out"], 5)
        task.tap.assert_called_once_with(990, 580)
        task.leave_dungeon.assert_called_once_with("炎之回廊")

    def test_team_skip_timeout_no_second_click(self):
        task = self.prepare_dungeon()
        task.text_at.side_effect = ["跳过", "一键自动编队"] * 2
        self.assertFalse(task.finish_skip())
        task.tap.assert_called_once_with(640, 660)

    def test_dungeon_full_skip_returns_home(self):
        task = self.prepare_dungeon()
        task.select_hall = Mock()
        task.text_at.side_effect = [
            "炎之回廊", "跳过", "选择要使用的道具", "体力", "5", "已选择", "已选择", "体力", "OK"
        ] + ["奖励倍率", "体力", "OK"] * 2 + [
            "消耗数5", "×5", "跳过", "一键自动编队", "", "获得了以下奖励", "OK", "", ""]
        task.run()
        task.open_dungeon.assert_called_once_with("强化回廊")
        task.leave_dungeon.assert_called_once_with("炎之回廊")
        self.assertEqual(task.tap.call_args_list, [call(990, 580), call(824, 584), call(977, 491),
                                                   call(802, 618), call(640, 660), call(640, 612)])
