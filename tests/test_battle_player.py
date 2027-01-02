import unittest
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

import numpy as np

from battle_plan import DEFAULT_PAIRS, Axis, Move, Step, display_name, parse_axis, skill_name
from app_notifications import REMINDER_TITLE
from battle_player import BattleError, BattlePlayer, compile_axis, skill_distance
from dream_spiral_cards import CardScreen
from viewport import Viewport


TEAM = tuple((name, name, str(i)) for i, name in enumerate("甲乙丙丁戊己", 1))
EMPTY = Move("", "", "", None)


def axis_with_od(after):
    action = dict(style="乙", selectedTab=1, skill="普攻")
    return parse_axis(dict(
        version="1.0", char={"1": {sid: dict(character=r, style=s, style_id=sid)
                                   for r, s, sid in TEAM}},
        turns=[dict(turn="T1", od="OD3"), dict(turn="T1", od="OD3/Bonus1")],
        skills=[[action if after else {}, {}, {}], [action, {}, {}]]))


class PlayerTests(unittest.TestCase):
    def test_background_input(self):
        task = Mock()
        player = BattlePlayer(task, background=True)
        player.background_window = Mock(return_value=123)
        player.focus()
        player.key(1)
        player.key("enter")
        player.click(200, 100, pixels=True)
        self.assertEqual(task.tap.call_args_list, [call(106, 588), call(1174, 590)])
        task.precise_click.assert_called_once_with(200, 100)
        task.executor.method.hwnd_window.bring_to_front.assert_not_called()

    def test_background_od_levels(self):
        player = BattlePlayer(Mock(), background=True)
        player.await_action = Mock(return_value=True)
        player.click = Mock()
        for level, x in enumerate((302, 640, 978), 1):
            player.click.reset_mock()
            self.assertTrue(player.overdrive(level))
            self.assertEqual(player.click.call_args_list, [call(1186, 58), call(x, 360)])
        player.await_action.return_value = False
        player.click.reset_mock()
        self.assertFalse(player.overdrive(1))
        player.click.assert_called_once_with(1186, 58)

    def test_shared_skills_follow_visible_form(self):
        for index, (role, a, b) in enumerate(DEFAULT_PAIRS):
            pair = tuple(skill_name(role, key, {}) for key in (a, b))
            for current, target in (pair, pair[::-1]):
                with self.subTest(current=current, target=target):
                    task = Mock()
                    task.viewport.inverse.side_effect = lambda x, y: (x, y)
                    task.wait_until.side_effect = lambda check, **kwargs: check()
                    row = index % 3
                    y = (158, 282, 406)[row]
                    before = SimpleNamespace(name=current, x=450, y=y)
                    after = SimpleNamespace(name=target, x=450, y=y)
                    task.read.side_effect = [[before], [after], [after]]
                    player = BattlePlayer(task)
                    player.menu = Mock(return_value=True)
                    self.assertIs(player.find_skill(target, display_name(role)), after)
                    self.assertIs(player.find_skill(target, display_name(role)), after)
                    task.tap.assert_called_once_with(*((1228, 198), (1206, 321), (1186, 445))[row])

    def test_shared_element_switch_and_recheck(self):
        for role, a, b in DEFAULT_PAIRS:
            first, second = (skill_name(role, key, {}) for key in (a, b))
            if "-" not in first or first[:-1] != second[:-1]:
                continue
            for row in range(3):
                with self.subTest(skill=first, row=row):
                    task = Mock()
                    task.wait_until.side_effect = lambda check, **kw: check()
                    player = BattlePlayer(task)
                    player.menu = Mock(return_value=True)
                    box = SimpleNamespace(name=first[:-2])
                    player.skill_titles = Mock(return_value=[(row, box)])
                    task.text_at.side_effect = [
                        first[-1], first[-1] + "属性", second[-1], "",
                        "", "展开" + second[-1] + "属性强化领域",
                    ]
                    for _ in range(2):
                        self.assertIs(player.find_skill(second, display_name(role)), box)
                    task.tap.assert_called_once_with(*((1228, 198), (1206, 321), (1186, 445))[row])

    def test_combined_element_and_attack_badges(self):
        task = Mock()
        player = BattlePlayer(task)
        box = SimpleNamespace(name="黑曜君王")
        for badge in ("暗斩", "火斩", "光斩", "冰突", "雷打"):
            task.text_at.side_effect = [badge, ""]
            self.assertEqual(player.visible_skill(0, box, "黑曜君王-暗", "黑曜君王-火"),
                             "黑曜君王-" + badge[0])
        task.text_at.side_effect = ["暗斩", "火属性"]
        self.assertIsNone(player.visible_skill(0, box, "黑曜君王-暗", "黑曜君王-火"))

    def test_shared_element_uncertain_or_unchanged(self):
        for readings, clicks in [(["", ""], 0), (["冰", "雷属性"], 0),
                                 (["雷", "雷属性", "雷", "雷属性"], 1)]:
            with self.subTest(readings=readings):
                task = Mock()
                task.wait_until.side_effect = lambda check, **kw: check()
                player = BattlePlayer(task)
                player.menu = Mock(return_value=True)
                player.skill_titles = Mock(return_value=[(0, SimpleNamespace(name="最高潮！青春登台"))])
                task.text_at.side_effect = readings
                with self.assertRaises(BattleError):
                    player.find_skill("最高潮！青春登台-冰", "逢川惠")
                self.assertEqual(task.tap.call_count, clicks)
                task.precise_click.assert_not_called()

    def test_switch_requires_confirmation_on_same_row(self):
        task = Mock()
        task.wait_until.side_effect = lambda check, **kwargs: check()
        player = BattlePlayer(task)
        player.menu = Mock(return_value=True)
        player.skill_titles = Mock(side_effect=[
            [(2, SimpleNamespace(name="红尖晶石"))],
            [(2, SimpleNamespace(name="红尖晶石")), (0, SimpleNamespace(name="堇青石"))],
        ])
        with self.assertRaisesRegex(BattleError, "未确认"):
            player.find_skill("堇青石", "朝仓可怜")
        task.tap.assert_called_once()
        task.precise_click.assert_not_called()

    def test_restore_focus_before_skill_click(self):
        task = Mock()
        window = task.executor.method.hwnd_window
        window.is_foreground.side_effect = [False, False, True]
        task.wait_until.side_effect = lambda check, **kwargs: check()
        player = BattlePlayer(task)
        player.select = Mock()
        player.ready = Mock(return_value=True)
        player.find_skill = Mock(return_value=SimpleNamespace(x=400, y=158, width=60, height=20))
        player.choose(1, "甲", "技能")
        window.bring_to_front.assert_called_once()
        task.precise_click.assert_called_once_with(430, 168)

    def test_focus_timeout_blocks_skill_click(self):
        task = Mock()
        task.executor.method.hwnd_window.is_foreground.return_value = False
        task.wait_until.return_value = False
        player = BattlePlayer(task)
        player.select = Mock()
        player.find_skill = Mock(return_value=SimpleNamespace(x=400, y=158, width=60, height=20))
        with self.assertRaisesRegex(BattleError, "前台"):
            player.choose(1, "甲", "技能")
        task.precise_click.assert_not_called()

    def test_maki_missing_first_stroke(self):
        task = Mock()
        task.viewport.inverse.side_effect = lambda x, y: (x, y)
        title = SimpleNamespace(name="手好牌", x=468, y=281)
        task.read.return_value = [title, SimpleNamespace(name="一手好牌", x=447, y=314)]
        player = BattlePlayer(task)
        self.assertIs(player.find_skill("一手好牌"), title)
        exact = SimpleNamespace(name="一手好牌", x=468, y=157)
        task.read.return_value.append(exact)
        self.assertIs(player.find_skill("一手好牌"), exact)
        exact.name = "一手好排"
        with self.assertRaises(BattleError):
            player.find_skill("一手好牌")

    def test_skill_ocr_tolerance(self):
        self.assertEqual(skill_distance("油门全开", "油门全升", set()), 1)
        self.assertEqual(skill_distance("霸道妄执我突迈进", "霸道执我突卖进", set()), 2)
        self.assertIsNone(skill_distance("依存", "依在", set()))
        self.assertIsNone(skill_distance("油门全开", "油问全升", set()))
        self.assertIsNone(skill_distance("油门全开+", "油门全开", set()))
        self.assertIsNone(skill_distance("油门全开", "油门全升", {"油门全升"}))
        self.assertIsNone(skill_distance("油门全开", "油门全升", {"油门全关"}))

    def setUp(self):
        self.task = Mock()
        self.task.spiral_reward_banner.return_value = None
        self.task.talent_dialog_visible.return_value = False
        self.task.player_rank_visible.return_value = False
        self.task.crystal_dialog_visible.return_value = False
        self.task.reward_notice.return_value = None
        self.task.read.return_value = []
        self.task.wait_until.side_effect = lambda fn, **kw: fn()
        self.task.viewport = Viewport(2560, 1440)
        self.p = BattlePlayer(self.task)
        self.p.key = Mock()
        self.p.ready = Mock(return_value=True)
        self.p.menu = Mock(return_value=True)

    def test_select_retries_once_after_animation(self):
        self.p.menu.side_effect = [False, False, False, False, False, True]
        self.p.ready.side_effect = [False, True]
        def poll(fn, time_out, **kw):
            return any(fn() for _ in range(1 if time_out == 5 else 4))

        self.task.wait_until.side_effect = poll
        self.p.select(5)
        self.assertEqual(self.p.key.call_args_list, [call(5), call(5)])
        self.assertEqual(self.p.ready.call_count, 2)

    def test_select_late_menu_without_second_key(self):
        self.p.menu.side_effect = [False, False, True]
        self.p.select(5)
        self.p.key.assert_called_once_with(5)

    @patch("dream_spiral_cards.monotonic")
    def test_spiral_retries_only_same_skill_at_verified_position(self, clock):
        class Task:
            retry_transition = staticmethod(CardScreen.retry_while_waiting)

        task = Task()
        task.sleep = task.log_info = Mock()
        task.text_at = Mock(return_value="")
        task.precise_click = Mock()
        player = BattlePlayer(task)
        player.select = player.check_focus = Mock()
        player.menu = Mock(return_value=True)
        player.ready = lambda: task.precise_click.call_count == 2

        def box(name, y):
            return SimpleNamespace(name=name, x=400, y=y, width=80, height=30)

        player.find_skill = Mock(return_value=box("技能甲", 150))
        task.read = Mock(side_effect=[[box("技能乙", 150)], [box("技能甲", 280)], [box("技能甲", 152)]])
        clock.return_value = 0

        def poll(check, **kwargs):
            for _ in range(5):
                clock.return_value += 6
                if check():
                    return True

        task.wait_until = poll
        player.choose(1, "角色", "技能甲")
        self.assertEqual(task.precise_click.call_args_list, [call(440, 165), call(440, 167)])

    @staticmethod
    def poll_frames(fn, **kwargs):
        for _ in range(4):
            if result := fn():
                return result
        return False

    def test_od_timing_and_bonus(self):
        self.task.wait_until.side_effect = self.poll_frames
        self.p.menu.side_effect = [True, False]
        self.p.start_visible = Mock(side_effect=[False, False])
        self.p.od_panel = Mock(side_effect=[False, True, True])
        for after in (True, False):
            axis = axis_with_od(after)
            first, bonus = compile_axis(axis, {})
            self.assertEqual(first.step.od_label, "后置OD3" if after else "前置OD3")
            self.assertIsNone(bonus.step.start_od)
            self.assertEqual(first.swaps, ((2, 1),) if after else ())
            self.task.text_at.side_effect = ["BONUS1/3"]
            self.p.key.reset_mock()
            self.p.play([first])
            expected = [call(2), call(1, .55), call("enter", .15)] if after else []
            self.assertEqual(self.p.key.call_args_list, expected + [call("o"), call(3)])
            self.assertEqual(self.task.wait_until.call_args.kwargs["time_out"], 120)

    def test_post_od_stops_on_ignored_enter_or_single_ocr_miss(self):
        first, _ = compile_axis(axis_with_od(True), {})
        self.task.wait_until.side_effect = self.poll_frames
        self.p.start_visible = Mock(side_effect=[True, False, True, True])
        self.p.overdrive = Mock()
        with self.assertRaisesRegex(BattleError, "停止后置 OD"):
            self.p.play([first])
        self.p.overdrive.assert_not_called()
        self.assertEqual(self.p.key.call_args_list[-1], call("enter", .15))

    @patch("battle_player.monotonic", side_effect=[0, 1.9, 2, 2])
    def test_post_od_retries_enter_during_form_change(self, clock):
        first, _ = compile_axis(axis_with_od(True), {})
        self.task.wait_until.side_effect = self.poll_frames
        self.p.menu.side_effect = [True, False, False]
        self.p.od_panel = Mock(return_value=False)
        self.p.start_visible = Mock(side_effect=[True, True, False, False])
        self.p.overdrive = Mock(return_value=True)
        self.assertTrue(self.p.play([first]))
        self.assertEqual(self.p.key.call_args_list[-2:], [call("enter", .15)] * 2)
        self.assertEqual(self.p.start_visible.call_count, 4)
        self.p.overdrive.assert_called_once_with(3, after_action=True)

    @patch("battle_player.monotonic")
    def test_post_od_limits_retries_to_three_at_two_second_intervals(self, clock):
        self.p.start_visible = Mock(return_value=True)
        self.p.od_panel = self.p.menu = Mock(return_value=False)
        clock.return_value = 0

        def poll(check, time_out, **kwargs):
            self.assertGreater(time_out, 6)
            for second in range(1, time_out):
                clock.return_value = second
                self.assertFalse(check())
                self.assertEqual(self.p.key.call_count, min(second // 2, 3))
            return False

        self.task.wait_until.side_effect = poll
        with self.assertRaisesRegex(BattleError, "停止后置 OD"):
            self.p.confirm_action_for_od()
        self.assertEqual(self.p.key.call_args_list, [call("enter", .15)] * 3)

    def test_post_od_rejects_overlay(self):
        self.task.wait_until.side_effect = self.poll_frames
        self.p.start_visible = Mock(return_value=False)
        self.p.od_panel = Mock(return_value=True)
        with self.assertRaisesRegex(BattleError, "面板遮挡"):
            self.p.confirm_action_for_od()

    def test_swaps_follow_current_order_and_partial_rows(self):
        def row(roles):
            return Step("T1", "", tuple(Move(r, "普攻", "", None) if r != "-" else EMPTY
                                       for r in roles), True)
        rows = compile_axis(Axis("", TEAM, (row("丁己丙"), row("--甲"), row("丁戊甲"))), {})
        self.assertEqual([r.swaps for r in rows], [((4, 1), (6, 2)), ((4, 3),), ((5, 2),)])
        self.assertEqual(rows[1].skills, ((3, "甲", "普通攻击", ""),))

    def test_buff_uses_final_slot_after_later_swap(self):
        buff = Move("甲", "好心情之舞", "乙", None)
        swap = Move("戊", "普攻", "", None)
        steps = (Step("T1", "", (buff, swap, EMPTY), True),
                 Step("T2", "", (buff, EMPTY, EMPTY), True))
        rows = compile_axis(Axis("", TEAM, steps), {})
        self.assertEqual([r.skills[0][-1] for r in rows], [5, 5])

    def test_buff_clicks_portrait_only_during_prompt(self):
        self.p.find_skill = Mock(return_value=SimpleNamespace(x=100, y=200, width=60, height=30))
        self.p.click = Mock()
        self.p.ally_prompt = Mock(side_effect=[True, False])
        self.p.choose(3, "丙", "好心情之舞", 5)
        self.assertEqual(self.p.click.call_args_list, [call(130, 215, pixels=True), call(838, 588)])
        self.p.click.reset_mock()
        self.p.ally_prompt = Mock(return_value=False)
        with self.assertRaises(BattleError):
            self.p.choose(3, "丙", "好心情之舞", 5)
        self.p.click.assert_called_once_with(130, 215, pixels=True)
        self.p.ally_prompt.return_value = True
        with self.assertRaisesRegex(BattleError, "是否可选"):
            self.p.choose(3, "丙", "好心情之舞", 3)
        with self.assertRaisesRegex(BattleError, "指定我方目标"):
            self.p.choose(3, "丙", "好心情之舞")

    def test_enemy_bars_and_target_confirmation(self):
        frame = np.zeros((720, 1280, 3), dtype=np.uint8)
        for x in (570, 780, 1000):
            frame[238:248, x:x+160] = 220
        self.task.frame = frame
        self.p.background = True
        self.p.click = Mock()
        self.task.text_at.side_effect = ["", "", "攻击目标"]
        self.p.choose(1, "甲", "普通攻击", "右敌")
        self.assertEqual(self.p.click.call_args_list, [call(152, 432), call(1080, 242)])
        self.task.text_at.side_effect = ["", ""]
        with self.assertRaisesRegex(BattleError, "未确认攻击目标"):
            self.p.choose_enemy("中敌")
        self.p.click.assert_called_with(860, 242)
        frame[:, :780] = 0
        self.p.click.reset_mock()
        with self.assertRaisesRegex(BattleError, "双敌"):
            self.p.choose_enemy("中敌")
        self.p.click.assert_not_called()
        self.task.text_at.side_effect = ["", "攻击目标"]
        self.p.choose_enemy("左敌")
        self.p.click.assert_called_once_with(860, 242)
        frame[:, 1000:] = 0
        self.p.click.reset_mock()
        with self.assertRaisesRegex(BattleError, "两条或三条"):
            self.p.choose_enemy("左敌")
        self.p.click.assert_not_called()

    @patch("battle_player.enemy_bars")
    def test_foreground_target_checks_each_key(self, bars):
        bars.return_value = [(675, 242), (880, 242), (1115, 242)]
        self.task.text_at.side_effect = ["", "攻击目标", "攻击目标", "攻击目标"]
        self.p.choose_enemy("右敌")
        self.assertEqual(self.p.key.call_args_list, [call("e"), call("e")])
        self.p.key.reset_mock()
        bars.return_value = bars.return_value[1:]
        self.task.text_at.side_effect = ["", "攻击目标", "攻击目标", "攻击目标"]
        self.p.choose_enemy("左敌")
        self.p.choose_enemy("左敌")
        self.p.key.assert_called_once_with("q")
        self.p.key.reset_mock()
        self.task.text_at.side_effect = ["", ""]
        with self.assertRaisesRegex(BattleError, "未识别当前攻击目标"):
            self.p.choose_enemy("右敌")
        self.p.key.assert_not_called()

    def test_skills_ignore_descriptions_and_click_physical_coordinates(self):
        def box(y):
            return SimpleNamespace(x=900, y=y, width=108, height=56, name="依存")
        self.task.read.side_effect = [[box(636)], [box(564)]]
        self.p.choose(3, "甲", "依存")
        self.assertEqual(self.p.key.call_args_list, [call(3), call("down", .28)])
        self.task.precise_click.assert_called_once_with(954, 592)

    def test_special_actions(self):
        self.task.text_at.return_value = "鬼神化"
        self.p.choose(3, "甲", "鬼神化")
        self.task.tap.assert_called_once_with(633, 54)
        self.task.sleep.assert_called_with(3)
        self.p.choose(1, "丙", "指挥行动")
        self.assertEqual(self.p.key.call_args_list, [call(3)])

    def test_cavalry_direct_cast(self):
        self.task.text_at.side_effect = ["Alt", "3", "魔界骑兵启动"]
        self.p.choose(2, "乙", "魔界骑兵起动！")
        self.task.tap.assert_called_once_with(1172, 444)
        self.task.sleep.assert_called_once_with(3)
        self.p.key.assert_not_called()

    def test_background_cavalry_no_retry(self):
        self.p.background = True
        self.p.background_window = Mock()
        self.task.text_at.side_effect = ["Alt", "2", "", "Alt", "1"]
        self.p.choose(2, "乙", "魔界骑兵启动")
        self.task.tap.assert_called_once_with(1172, 444)
        self.task.tap.reset_mock()
        self.task.text_at.side_effect = ["Alt", "1", "", "Alt", "1"]
        with self.assertRaises(BattleError):
            self.p.cavalry()
        self.task.tap.assert_called_once_with(1172, 444)
        self.task.sleep.assert_called_once_with(3)
        self.task.tap.reset_mock()
        self.task.text_at.side_effect = ["Alt", "0"]
        with self.assertRaises(BattleError):
            self.p.cavalry()
        self.task.tap.assert_not_called()
        self.p.key.assert_not_called()

    def test_early_reward_and_missing_skill_stop_inputs(self):
        self.p.finished = lambda: "战斗奖励"
        self.p.ready.return_value = False
        self.p.play(compile_axis(axis_with_od(True), {}))
        self.p.key.assert_not_called()
        self.task.read.return_value = []
        with self.assertRaises(BattleError):
            self.p.choose(1, "甲", "不存在")
        self.task.precise_click.assert_not_called()
        self.assertNotIn(call("enter"), self.p.key.call_args_list)

    @patch("dream_spiral_cards.BattlePlayer")
    def test_exploration_background_mode(self, player):
        screen = CardScreen(self.task)
        player.return_value.play.return_value = False
        self.task.config = {}
        for road in (False, True):
            screen.play_plan(road=road, expect_victory=True)
            self.assertTrue(player.call_args.kwargs["background"])
        screen.play_plan()
        self.assertFalse(player.call_args.kwargs["background"])
        self.task.config["探索中后台排轴"] = False
        screen.play_plan(expect_victory=True)
        self.assertFalse(player.call_args.kwargs["background"])

    @patch("dream_spiral_cards.monotonic")
    def test_od_retries_only_while_panel_remains(self, clock):
        class Task:
            retry_transition = staticmethod(CardScreen.retry_while_waiting)

        for stuck in (True, False):
            task = Task()
            task.sleep = task.wait_mouse_idle = task.log_info = Mock()
            task.executor = Mock()
            task.text_at = Mock(return_value="BONUS1/3")
            clock.return_value = 0
            def poll(check, **kwargs):
                for _ in range(12):
                    clock.return_value += 4
                    if result := check():
                        return result
            task.wait_until = poll
            player = BattlePlayer(task, background=True)
            player.ready = Mock(return_value=True)
            player.menu = Mock(return_value=False)
            clicks = []
            player.click = lambda x, y: clicks.append((x, y))
            player.od_panel = lambda: (len(clicks) >= 2 and clicks[-1] != (640, 634)
                                       and (stuck or clicks.count((978, 360)) < 2))
            if stuck:
                with self.assertRaises(BattleError):
                    player.overdrive(3)
                self.assertEqual(clicks, [(1186, 58)] * 2 + [(978, 360)] * 4 + [(640, 634)])
            else:
                self.assertTrue(player.overdrive(3))
                self.assertEqual(clicks, [(1186, 58)] * 2 + [(978, 360)] * 2)

    def test_od_overlay_blocks_start_action(self):
        player = BattlePlayer(self.task, background=True)
        self.task.text_at.side_effect = ["开始行动", "24取消6362", "开始行动", "", "2", "3"]
        self.assertFalse(player.ready())
        self.assertFalse(player.ready())

    def test_short_drag_keeps_direction_when_same_titles_move(self):
        player = BattlePlayer(self.task, background=True)
        player.background_window = Mock()
        player.menu = Mock(return_value=True)
        self.task.viewport = Viewport(1280, 720)
        target = SimpleNamespace(name="驱动增益", x=433, y=410)
        player.skill_titles = Mock(side_effect=[
            [(1, SimpleNamespace(name="凌空铁锤", x=450, y=y))] for y in (300, 205)
        ] + [[(2, target)]])
        self.assertIs(player.find_skill("驱动增益"), target)
        player.key("up")
        self.assertEqual(self.task.drag_vertical.call_args_list,
                         [call(830, 405, 325)] * 2 + [call(830, 325, 405)])

    def test_scroll_offset_uses_sp_anchor(self):
        self.p.background = True
        self.task.viewport = Viewport(1280, 720)
        title = SimpleNamespace(name="驱动增益", x=433, y=353)
        self.task.read.return_value = [title, SimpleNamespace(name="SP", x=1070, y=358),
                                       SimpleNamespace(name="超频条增长", x=433, y=397)]
        self.assertEqual(list(self.p.skill_titles()), [(2, title)])
        self.assertIs(self.p.find_skill("驱动增益"), title)
        self.p.key.assert_not_called()

    def test_cost_anchor_allows_ocr_typo(self):
        self.p.background = True
        self.task.viewport = Viewport(1280, 720)
        title = SimpleNamespace(name="新星消徐", x=448, y=286)
        for marker in ("SP 3", "EP 7", "CT 2"):
            with self.subTest(marker=marker):
                self.task.read.side_effect = [[SimpleNamespace(name=marker, x=1086, y=290)], [title]]
                self.assertIs(self.p.find_skill("新星消除", "七濑七海"), title)
        self.p.key.assert_not_called()

    def test_title_without_cost_after_scroll(self):
        self.p.background = True
        self.task.viewport = Viewport(1280, 720)
        title = SimpleNamespace(name="新星 消除", x=448, y=234)
        self.task.read.side_effect = [[], [title]]
        self.assertIs(self.p.find_skill("新星消除", "七濑七海"), title)
        self.p.key.assert_not_called()

    def test_missing_ep_does_not_match_description_under_sp(self):
        self.p.background = True
        self.task.viewport = Viewport(1280, 720)
        title = SimpleNamespace(name="新星消除", x=448, y=282)
        self.task.read.side_effect = [[SimpleNamespace(name="SP 3", x=1090, y=162)],
                                      [SimpleNamespace(name="新星消除", x=455, y=203), title]]
        self.assertIs(self.p.find_skill("新星消除", "七濑七海"), title)

    def test_known_title_excludes_description_without_any_cost(self):
        self.p.background = True
        self.task.viewport = Viewport(1280, 720)
        title = SimpleNamespace(name="新星消除", x=448, y=282)
        self.task.read.side_effect = [[], [SimpleNamespace(name="深藏的心意", x=466, y=158),
                                          SimpleNamespace(name="新星消除", x=455, y=192), title]]
        self.assertIs(self.p.find_skill("新星消除", "七濑七海"), title)

    def test_background_fallback_without_keyboard(self):
        screen = CardScreen(self.task)
        screen.start_battle_auto = Mock()
        player = BattlePlayer(self.task, background=True)
        player.click = Mock()
        player.background_window = Mock()
        player.ready = Mock(return_value=True)
        player.menu = Mock(return_value=False)
        player.od_panel = Mock(side_effect=[True, True, False, False])
        screen.battle_auto_state = Mock(side_effect=["AUTOOFF", "AUTOON"])
        screen.fallback_auto(player)
        self.assertEqual(player.click.call_args_list, [call(640, 634)] * 2)
        screen.start_battle_auto.assert_called_once()
        screen.start_battle_auto.reset_mock()
        player.od_panel = Mock(return_value=True)
        with self.assertRaises(BattleError):
            screen.fallback_auto(player)
        screen.start_battle_auto.assert_not_called()
        player.od_panel.return_value = False
        player.menu.return_value = True
        player.click.reset_mock()
        with self.assertRaises(BattleError):
            screen.fallback_auto(player)
        player.click.assert_not_called()

    @patch("dream_spiral_cards.BattlePlayer")
    def test_reward_banner_ends_boss_and_road_plans_without_clicking(self, player):
        screen = CardScreen(self.task)
        screen.battle_auto_state = Mock(return_value=None)
        screen.continue_prompt = Mock(return_value=None)
        self.task.spiral_reward_banner.return_value = "获得灵巧因子LV.2！"
        player.return_value.play.side_effect = lambda rows: not player.call_args.args[1]()
        for road in (False, True):
            self.assertTrue(screen.play_plan(road=road, expect_victory=True))
        player.return_value.await_action.assert_not_called()
        self.task.tap.assert_not_called()
        self.task.notification.assert_not_called()

    @patch("dream_spiral_cards.BattlePlayer")
    def test_auto_fallback_only_when_ready(self, player):
        self.task.config = {"排轴异常处理": "切换至 AUTO FULL"}
        screen = CardScreen(self.task)
        screen.continue_prompt = Mock(return_value=None)
        screen.start_battle_auto = Mock()
        screen.battle_auto_state = Mock(side_effect=["AUTOOFF", "AUTOON"])
        self.task.text_at.return_value = ""
        p = player.return_value
        p.play.side_effect = BattleError("异常")
        p.menu.return_value = False
        p.wait.side_effect = [BattleError("未返回战斗指令界面"), None]
        screen.play_plan()
        screen.start_battle_auto.assert_not_called()
        self.assertEqual(self.task.notification.call_args.kwargs, dict(title=REMINDER_TITLE, tray=True))
        screen.play_plan()
        screen.start_battle_auto.assert_called_once()
        self.task.notification.assert_called_once()

    @patch("dream_spiral_cards.BattlePlayer")
    def test_plan_exhausted_during_exploration_notifies_without_clicking(self, player):
        self.task.config = {"排轴异常处理": "通知并等待接管"}
        screen = CardScreen(self.task)
        screen.continue_prompt = Mock(return_value=None)
        player.return_value.await_action.return_value = True
        screen.play_plan(expect_victory=True)
        self.task.notification.assert_called_once_with(
            "梦幻螺旋排轴中断，请手动接管\n排轴已用完，Boss 战仍在继续",
            title=REMINDER_TITLE, tray=True)
        self.task.tap.assert_not_called()

    @patch("dream_spiral_cards.BattlePlayer")
    def test_road_failure_waits_for_end_without_replaying(self, player):
        for mode in ("通知并等待接管", "切换至 AUTO FULL", "切换至 AUTO NORMAL"):
            with self.subTest(mode=mode):
                task = Mock()
                task.config = {"道中排轴异常处理": mode}
                task.wait_until.side_effect = lambda fn, **kw: fn() or fn()
                task.require.side_effect = lambda fn, *args: fn()
                screen = CardScreen(task)
                screen.rounds, screen.road_rounds = ["Boss"], ["道中"]
                screen.battle_auto_state = Mock(side_effect=["AUTOON", "AUTOOFF"])
                screen.road_finished = Mock(side_effect=[False, False, True])
                screen.fallback_auto = Mock()
                player.reset_mock()
                player.return_value.play.side_effect = BattleError("技能缺失")
                screen.run_road_battle()
                task.tap.assert_called_once_with(250, 42)
                player.return_value.play.assert_called_once_with(["道中"])
                self.assertEqual(screen.road_finished.call_count, 3)
                if mode == "通知并等待接管":
                    screen.fallback_auto.assert_not_called()
                    self.assertIn("道中", task.notification.call_args.args[0])
                else:
                    screen.fallback_auto.assert_called_once_with(player.return_value, mode.removeprefix("切换至 "))
                    task.notification.assert_not_called()

    @patch("dream_spiral_cards.BattlePlayer")
    def test_road_early_victory_resumes_exploration_immediately(self, player):
        screen = CardScreen(self.task)
        screen.road_rounds = ["道中"]
        screen.battle_auto_state = Mock(side_effect=["AUTOOFF", None])
        screen.continue_prompt = Mock(return_value=None)
        screen.exploration_auto = Mock(return_value="AUTOON")
        self.task.require.side_effect = lambda fn, *args: fn()
        player.return_value.play.side_effect = lambda rows: not screen.road_finished()
        screen.run_road_battle()
        player.return_value.await_action.assert_not_called()
        self.task.wait_until.assert_not_called()
        self.task.notification.assert_not_called()

    @patch("dream_spiral_cards.BattlePlayer")
    def test_auto_failure_also_notifies(self, player):
        self.task.config = {"排轴异常处理": "切换至 AUTO FULL"}
        screen = CardScreen(self.task)
        screen.continue_prompt = Mock(return_value=None)
        screen.battle_auto_state = Mock(return_value="AUTOOFF")
        screen.start_battle_auto = Mock(side_effect=BattleError("重试失败"))
        player.return_value.play.side_effect = BattleError("找不到技能")
        screen.play_plan()
        self.assertIn("重试失败", self.task.notification.call_args.args[0])
