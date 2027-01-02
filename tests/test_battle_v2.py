"""V2 导入只依赖原图的数据结构，不依赖本机下载目录。"""
import json
import os
import shutil
import subprocess
import unittest

from battle_plan import AxisImportError, parse_axis
from battle_player import compile_axis


STYLES = ["Command:STezuka:001", "31D:Aina_Mizuhara:007", "31X:Charlotta_Skopovskaya:004",
          "Command:NNanase:002", "31F:Kanata_Maruyama:007", "31F:Maki_Kurosawa:006"]


def phase(kind="normal", od=None, ghost=False):
    cell = dict(teamId=1, styleId=STYLES[0], skillId=STYLES[0] + ":s0")
    state = dict(teamId=1, styleId=STYLES[0], stateId=STYLES[0] + ":st0")
    return dict(type=kind, od=od, front=[{}, {}, cell], states=[state] if ghost else [])


def axis(*blocks, styles=STYLES):
    return parse_axis(dict(v=2, teams={"1": dict(slots=[dict(styleId=s) for s in styles])},
                           items=[dict(kind="turn", turnOverride=9, phases=b) for b in blocks]))


class V2Tests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "需要 Node.js 执行网页同步脚本")
    def test_sync_clears_only_unassigned_slots(self):
        from battle_editor import CLEAR_UNASSIGNED
        action = phase()
        action["front"] = [
            dict(teamId=1, styleId=STYLES[5], skillId=None, activeFormId="form",
                 target="cancer-left", is1Damage=True),
            dict(teamId=1, styleId=STYLES[1], skillId="common:cmd:normal_attack"),
            dict(teamId=1, styleId=STYLES[3], skillId=STYLES[3] + ":cmd0")]
        action["back"] = [{}, dict(teamId=1, styleId=STYLES[4], skillId="  "), {}]
        script = """
            const phase = %s
            const axle = {items: [{kind: 'turn', phases: [phase]}]}
            const $pinia = {_s: new Map([['hbr-v2-axle', axle]])}
            const document = {querySelector: () => ({__vue_app__: {config: {globalProperties: {$pinia}}}})}
            const clean = () => %s
            console.log(JSON.stringify([clean(), clean(), phase]))
        """ % (json.dumps(action), CLEAR_UNASSIGNED)
        removed, again, result = json.loads(subprocess.check_output(["node", "-e", script]))
        self.assertEqual(removed, [[1, 1, "front", 1, STYLES[5]], [1, 1, "back", 2, STYLES[4]]])
        self.assertEqual(again, [])
        self.assertFalse(any(result["front"][0].values()))
        self.assertEqual(result["front"][1:], action["front"][1:])
        row, = compile_axis(axis([result]), {})
        self.assertEqual(row.swaps, ((4, 3),))
        self.assertEqual([s[2] for s in row.skills], ["普通攻击", "指挥行动"])

    def test_karen_forms_follow_skills(self):
        style = "31A:Karen_Asakura:009"
        actions = [phase(), phase()]
        for i, action in enumerate(actions):
            action["front"][2].update(styleId=style, skillId=f"{style}:s{i}", activeFormId=f"009-{i+1}")
        plan = axis([actions[0]], [actions[1]], styles=[*STYLES[:2], style, *STYLES[3:]])
        self.assertEqual([s.moves[2].form for s in plan.steps], ["009-1", "009-2"])
        rows = compile_axis(plan, {})
        self.assertEqual(rows[0].skills, ((3, "朝仓可怜", "对称·启示", ""),))
        self.assertEqual(rows[1].skills, ((3, "朝仓可怜", "暗夜的杀戮之刃", ""),))
        self.assertFalse(any(r.swaps for r in rows))

    def test_cavalry_before_bonus_skills_without_moving_caster(self):
        style = "31C:Ivar_Bon_Yamawaki:008"
        state = dict(teamId=1, styleId=style, stateId=style + ":st0")
        action = phase("od", "OD2/Bonus1")
        action["states"] = [state]
        action["front"] = [dict(teamId=1, styleId=s, skillId="common:cmd:normal_attack")
                           for s in STYLES[:3]]
        styles = [*STYLES[:5], style]
        od, cavalry, skills = compile_axis(axis([action], styles=styles), {})
        self.assertEqual(od.step.start_od, 2)
        self.assertTrue(cavalry.step.cavalry)
        self.assertFalse(cavalry.step.enter)
        self.assertEqual((cavalry.swaps, cavalry.skills), ((), ()))
        self.assertEqual(cavalry.step.source, skills.step.source)
        self.assertTrue(skills.step.enter)
        self.assertEqual(len(skills.skills), 3)
        self.assertFalse(skills.swaps)

        both = phase(ghost=True)
        both["states"].append(state)
        ghost, cavalry, skills = axis([both], styles=styles).steps
        self.assertEqual(ghost.moves[2].skill, "鬼神化")
        self.assertTrue(cavalry.cavalry)
        self.assertEqual([ghost.enter, cavalry.enter, skills.enter], [False, False, True])
        with self.assertRaisesRegex(AxisImportError, "所属角色"):
            axis([action])
        action["states"].append(state)
        with self.assertRaisesRegex(AxisImportError, "重复"):
            axis([action], styles=styles)

    def test_web_targets_resolve_after_switching_slots(self):
        action = phase()
        cell = action["front"][2]
        for target, expected in ((STYLES[2].rsplit(":", 1)[0], 1),
                                 ("cancer-left", "左敌"), ("cancer-middle", "中敌"),
                                 ("cancer-right", "右敌")):
            with self.subTest(target=target):
                cell["target"] = target
                row, = compile_axis(axis([action]), {})
                self.assertEqual(row.skills[0][-1], expected)

    def test_ghost_in_bonus_and_extra(self):
        extra = phase("extra")
        plan = axis([phase("od", "OD3/Bonus1"), extra, phase("od", "OD3/Bonus2"), extra,
                     phase("od", "OD3/Bonus3", True), extra, extra,
                     phase("od", "OD1/Bonus1"), extra, phase(), phase("extra", ghost=True), extra, extra])
        rows = compile_axis(plan, {})
        self.assertEqual(sum(r.step.enter for r in rows), 13)
        self.assertEqual([r.step.od_label for r in rows if r.step.start_od], ["前置OD3", "前置OD1"])
        self.assertEqual(len(rows), 17)
        self.assertEqual([r.step.source for r in rows if r.step.od_boundary], ["第 1 块 T9 第 10 步"])
        for i in (5, 13):
            self.assertFalse(rows[i].step.enter)
            self.assertEqual(rows[i].skills, ((3, "手冢", "鬼神化", ""),))
            self.assertTrue(rows[i+1].step.enter)
            self.assertEqual(rows[i+1].skills, ((3, "手冢", "凌空铁锤", ""),))
        self.assertEqual(rows[14].step.turn, "追加回合")

    def test_od_resets_by_block_and_attaches_to_last_enter(self):
        od = phase("od", "OD1/Bonus1")
        steps = axis([phase(), od], [od, phase(), phase("extra"), od, od]).steps
        self.assertEqual([(i, s.enter, s.start_od) for i, s in enumerate(steps) if s.start_od],
                         [(0, True, 1), (2, False, 1), (5, True, 1), (6, True, 1)])
        self.assertEqual(steps[6].od_label, "OD1/Bonus1 · 后置OD1")
        self.assertEqual([i for i, s in enumerate(steps) if s.od_boundary], [0, 4])

    def test_migrated_rows_are_reported_together(self):
        empty = [{}, {}, {}]
        with self.assertRaises(ValueError) as error:
            axis([dict(phase("od", "OD3/Bonus1"), front=empty)],
                 [dict(phase(ghost=True), front=empty)], [phase("od", "OD3/Bonus3")])
        self.assertIn("第 1 块 T9 第 1 步：OD3/Bonus1 没有行动", str(error.exception))
        self.assertIn("第 2 块 T9 第 1 步：鬼神化", str(error.exception))
        self.assertIn("第 3 块 T9 第 1 步：OD 顺序", str(error.exception))

    def test_bad_actions(self):
        wrong = phase(ghost=True)
        wrong["front"][2].update(styleId=STYLES[1], skillId="common:cmd:normal_attack")
        unknown = phase()
        unknown["front"][2]["skillId"] = "new"
        for block, reason in [([wrong], "手冢"), ([unknown], "技能 ID"),
                              ([phase(), phase()], "最多一个普通回合"),
                              ([phase("od", "OD3/Bonus1"), phase("od", "OD3/Bonus3")], "应为 OD3/Bonus2"),
                              ([dict(phase(), synchro=True)], "同步后卫")]:
            with self.subTest(reason=reason), self.assertRaisesRegex(ValueError, reason):
                axis(block)

    def test_error_dialog_uses_original_rows(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        from battle_plan_tab import ImportErrorDialog
        app = QApplication.instance() or QApplication([])
        empty = [{}, {}, {}]
        with self.assertRaises(AxisImportError) as caught:
            axis([dict(phase("od", "OD1/Bonus1"), front=empty), phase()],
                 [dict(phase(ghost=True), front=empty)])
        dialog = ImportErrorDialog(None, "错误轴.jpg", caught.exception)
        dialog.show()
        app.processEvents()
        self.assertEqual(dialog.locations, [0, 2])
        self.assertEqual(dialog.rows.rowCount(), 3)
        self.assertIn("鬼神化", dialog.rows.item(2, 1).text())
        self.assertEqual(dialog.rows.item(2, 0).background().color(), dialog.error_fill)
        dialog.issues.selectRow(1)
        self.assertEqual(dialog.rows.currentRow(), 2)
        self.assertEqual(dialog.rows.item(2, 4).background().color(), dialog.focus_fill)
        dialog.rows.cellClicked.emit(0, 1)
        self.assertEqual(dialog.issues.currentRow(), 0)
        dialog.close()
