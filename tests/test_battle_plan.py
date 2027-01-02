import json
import os
import unittest
from io import BytesIO
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch

from lzstring import LZString
from PIL import Image

from battle_plan import Library, NO_PLAN, default_skill, read_jpg, skill_name


def jpg(other=False, reverse=False, no_exif=False, **changes):
    team = {str(i): dict(character=name, style=f"风格{i}", style_id=str(i))
            for i, name in enumerate(["手塚", "黑澤 真希", "甲", "乙", "丙", "庚" if other else "丁"], 1)}
    if reverse:
        team["1"], team["6"] = team["6"], team["1"]
    attack = dict(style="风格2", selectedTab=1, skill="一發入魂", cancerTarget="cancer-right")
    special = dict(style="风格1", selectedTab=1, skill="鬼神化")
    extra = dict(style="风格1", selectedTab=1, skill="凌霄的鐵鎚")
    data = dict(version="1.0.1", char={"1": team}, axleName="测试",
                turns=[dict(turn="T1", od="OD3"), dict(turn="T1", od="OD3/Bonus1"),
                       dict(turn=None, od=None), dict(turn="追加回合", od="OD3/Bonus1")],
                skills=[[{}, {}, {}], [attack, {}, {}], [{}, {}, special], [{}, {}, extra]])
    data.update(changes)
    exif = Image.Exif()
    if not no_exif:
        exif[34665] = {37510: LZString.compressToBase64(json.dumps(data, ensure_ascii=False)).encode("ascii")}
    out = BytesIO()
    Image.new("RGB", (4, 4)).save(out, "JPEG", exif=exif)
    return out.getvalue()


class ImportTests(unittest.TestCase):
    def test_turn_badges(self):
        from dataclasses import replace
        from battle_plan_tab import turn_badge
        start, bonus, special, extra = read_jpg(jpg()).steps
        self.assertEqual(turn_badge(start), ("OD3", "T1 · 前置"))
        self.assertEqual(turn_badge(bonus), ("OD3", "T1 · B1"))
        self.assertEqual(turn_badge(special), ("特殊行动", ""))
        self.assertEqual(turn_badge(extra), ("OD3", "追加回合 · B1"))
        self.assertEqual(turn_badge(replace(start, od="OD1", enter=True, start_od=1)), ("OD1", "T1 · 后置"))
        self.assertEqual(turn_badge(replace(bonus, turn="第 2 块 T5", od="OD2/Bonus2")), ("OD2", "T5 · B2"))
        self.assertEqual(turn_badge(replace(bonus, od="", od_boundary=True)), ("普通回合", "T1 · 分界"))

    def test_compile_enemy_target(self):
        from dataclasses import replace
        from battle_player import compile_axis
        axis = read_jpg(jpg())
        step = axis.steps[1]
        move = step.moves[0]
        def modified(**changes):
            row = replace(step, moves=(replace(move, **changes), *step.moves[1:]))
            return replace(axis, steps=(axis.steps[0], row, *axis.steps[2:]))

        rounds = compile_axis(axis, {})
        expected = compile_axis(modified(target=""), {})
        self.assertTrue(rounds[1].skills)
        self.assertEqual(rounds[1].skills[0][-1], "右敌")
        self.assertEqual(expected[1].skills[0][-1], "")
        self.assertEqual(rounds[1].swaps, expected[1].swaps)
        self.assertEqual(rounds[2:], expected[2:])
        with_form = compile_axis(modified(form="009-2"), {})
        self.assertEqual(with_form[1].skills, rounds[1].skills)
        self.assertEqual(with_form[1].swaps, rounds[1].swaps)

    def test_preview_warning_interactions(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtCore import QEvent, Qt
        from PySide6.QtGui import QMouseEvent
        from PySide6.QtWidgets import QApplication
        from battle_plan_tab import BattlePlanTab, TARGET_HINT

        app = QApplication.instance() or QApplication([])
        with TemporaryDirectory() as tmp, patch("battle_plan_tab.QMessageBox.information") as info:
            w = BattlePlanTab(tmp)
            w.assign(jpg())
            w.resize(1200, 850)
            w.show()
            app.processEvents()
            view = w.steps.viewport()

            def mouse(pos, click=False):
                events = (QEvent.MouseButtonPress, QEvent.MouseButtonRelease) if click else (QEvent.MouseMove,)
                for event in events:
                    button = Qt.LeftButton if click else Qt.NoButton
                    buttons = Qt.LeftButton if event == QEvent.MouseButtonPress else Qt.NoButton
                    app.sendEvent(view, QMouseEvent(event, pos, view.mapToGlobal(pos), button, buttons, Qt.NoModifier))

            normal = w.steps.visualItemRect(w.steps.item(1, 2)).center()
            warning = w.steps.visualItemRect(w.steps.item(1, 1)).center()
            mouse(normal)
            before = view.grab().toImage().pixelColor(warning.x(), warning.y() - 15)
            mouse(warning)
            self.assertEqual(view.cursor().shape(), Qt.PointingHandCursor)
            self.assertNotEqual(before, view.grab().toImage().pixelColor(warning.x(), warning.y() - 15))
            mouse(warning, click=True)
            info.assert_called_once()
            self.assertIn("一击入魂", info.call_args.args[2])
            self.assertIn(TARGET_HINT, info.call_args.args[2])
            info.reset_mock()
            mouse(normal)
            self.assertEqual(view.cursor().shape(), Qt.ArrowCursor)
            mouse(normal, click=True)
            info.assert_not_called()
            w.summary.click()
            info.assert_called_once_with(w, "方案警告", w.summary.toolTip())
            skill = dict(style="风格1", selectedTab=1, skill="鬼神化")
            w.assign(jpg(turns=[dict(turn="T1", od=None)], skills=[[skill, {}, {}]]))
            self.assertFalse(w.summary.isEnabled())
            w.close()

    def test_confirm_import_and_update(self):
        from pathlib import Path
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication, QComboBox, QDialog, QLabel
        from battle_plan_tab import BattlePlanTab, TEAM_ORDER
        app = QApplication.instance() or QApplication([])
        with TemporaryDirectory() as tmp:
            w = BattlePlanTab(tmp)
            path = Path(tmp) / "axis.jpg"
            path.write_bytes(jpg())

            def confirm(dialog):
                self.assertTrue(any(TEAM_ORDER in x.text() for x in dialog.findChildren(QLabel)))
                team = dialog.findChild(QComboBox)
                if team.isEnabled():
                    team.setCurrentIndex(3)
                else:
                    self.assertEqual(team.currentIndex(), 3)
                return QDialog.Accepted

            with patch.object(QDialog, "exec", confirm):
                w.import_file(path, False)
                self.assertIn("指定目标", w.steps.item(1, 1).text())
                self.assertIn("三敌", w.summary.toolTip())
                self.assertFalse(w.help_text.isHidden())
                self.assertIn("双敌", w.help_text.text())
                self.assertIn("索敌可能不稳定", w.help_text.text())
                self.assertIn(TEAM_ORDER, w.team.toolTip())
                self.assertIn("第 3 队", w.team.toolTip())
                self.assertIn("第 3 队", w.picker.currentItem().text())
                path.write_bytes(jpg(other=True))
                w.import_file(path, True)
            self.assertEqual(Library(tmp).plans["测试"]["team"], 3)
            self.assertEqual(w.axis.team[-1][0], "庚")
            w.duplicate()
            w.picker.setCurrentRow(0)
            self.assertEqual(w.current, "测试")
            w.close()
            app.processEvents()

    def test_shared_skill_editor(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        from battle_plan_tab import PairDialog
        app = QApplication.instance() or QApplication([])
        with TemporaryDirectory() as tmp:
            library = Library(tmp)
            keys, _, _ = library.mapping_keys()
            dialog = PairDialog(library, keys)
            dialog.show()
            app.processEvents()
            self.assertEqual(dialog.grid.rowCount(), 8)
            self.assertEqual(dialog.grid.cellWidget(3, 1).currentText(), "红尖晶石")
            dialog.grid.cellWidget(3, 3).click()
            dialog.add_pair("朝倉 可憐", "紅色尖晶石", "新形态")
            dialog.save()
            library = Library(tmp)
            self.assertEqual(len(library.pairs), 8)
            library.set_translation("朝倉 可憐", "紅色尖晶石", "红宝石")
            self.assertEqual(Library(tmp).partners["朝仓可怜", "新形态"], "红宝石")
            with self.assertRaises(ValueError):
                library.set_pairs([*library.pairs, ("朝倉 可憐", "新形态", "另一技能")])
            self.assertEqual(Library(tmp).pairs, library.pairs)
            library.set_pairs([])
            self.assertEqual(Library(tmp).partners, {})

    def test_od_special_and_partial_extra_turn(self):
        axis = read_jpg(jpg())
        self.assertEqual([s.enter for s in axis.steps], [False, True, False, True])
        self.assertEqual([s.start_od for s in axis.steps], [3, None, None, None])
        self.assertEqual(axis.steps[1].moves[0].target, "右敌")
        self.assertEqual(axis.steps[2].moves[2].skill, "鬼神化")
        self.assertEqual([m.skill for m in axis.steps[3].moves], ["", "", "凌霄的鐵鎚"])

    def test_bad_jpg(self):
        for data in (b"bad", jpg(no_exif=True), jpg(turns=[]), jpg(char={"1": {}, "2": {}}),
                     jpg(skills=[[{}, {}, {}]]*4), jpg(version="2")):
            with self.subTest(size=len(data)), self.assertRaises(ValueError):
                read_jpg(data)

    def test_mapping(self):
        self.assertEqual(default_skill("黑澤 真希", "一發入魂"), "一击入魂")
        self.assertEqual(default_skill("黑澤 真希", "優勢開局"), "一手好牌")
        self.assertEqual(default_skill("七瀨 七海", "祈禱之花,託付風中"), "祈祷之花，托付于风")
        self.assertEqual(skill_name("甲", "A", {"乙": {"A": "B"}}), "A")

    def test_shared_copy_and_migration(self):
        with TemporaryDirectory() as tmp:
            lib = Library(tmp)
            raw = jpg()
            lib.save(None, "一", 20, raw, {})
            lib.save(None, "二", 0, raw, {"手塚": {"鬼神化": "改名"}})
            key = lib.plans["一"]["jpg"]
            lib.plans["一"] = {"team": 20, "bosses": [None, key, key]}
            lib.index.write_text(json.dumps({"plans":lib.plans, "overrides":lib.overrides}), "utf8")
            lib = Library(tmp)
            self.assertEqual(lib.load("一"), raw)
            lib.delete("一")
            reopened = Library(tmp)
            self.assertEqual(reopened.load("二"), raw)
            self.assertEqual(skill_name("手塚", "鬼神化", reopened.overrides), "改名")
            reopened.delete("二")
            self.assertFalse(list(reopened.directory.glob("*.jpg")))

    def test_battle_takeover_does_not_deploy(self):
        from dream_spiral import DreamSpiralTask
        task = DreamSpiralTask(executor=Mock(), app=None)
        task.config = task.default_config.copy()
        self.assertEqual(task.config["Boss 战斗"], "手动接管")
        self.assertEqual(task.config["排轴异常处理"], "切换至 AUTO FULL")
        task.config.update({"Boss 战斗": "战斗方案", "战斗方案": "测试"})
        task.open_dungeon = Mock()
        with patch("dream_spiral.Library") as lib, patch("dream_spiral.CardScreen") as screen:
            lib.return_value.plans = {"测试": {"team": 8}}
            lib.return_value.overrides = {}
            lib.return_value.load.return_value = jpg(
                turns=[dict(turn="T1", od="OD3"), dict(turn="T1", od="OD3/Bonus1")],
                skills=[[{}, {}, {}], [dict(style="风格1", selectedTab=1, skill="普攻"), {}, {}]])
            screen.return_value.battle_auto_state.return_value = "AUTOOFF"
            task.text_at = Mock(return_value="开始行动")
            task.run_task()
            self.assertEqual(task.plan_team, "8")
            self.assertEqual(screen.return_value.rounds[0].step.od_label, "前置OD3")
            screen.return_value.play_plan.assert_called_once()
        task.open_dungeon.assert_not_called()

    def test_website_without_plan(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        from battle_plan_tab import BattlePlanTab
        app = QApplication.instance() or QApplication([])
        with TemporaryDirectory() as tmp, patch("battle_plan_tab.QDesktopServices") as desktop:
            w = BattlePlanTab(tmp)
            w.website.trigger()
            desktop.openUrl.assert_called_once()
            self.assertEqual(desktop.openUrl.call_args.args[0].toString(), "https://hbr-axletool.pages.dev/")
            desktop.openUrl.return_value = False
            with patch("battle_plan_tab.QMessageBox.warning") as warning:
                w.website.trigger()
                warning.assert_called_once()
            w.close()
            app.processEvents()

    def test_global_mapping(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        from battle_plan_tab import MappingDialog, BattlePlanTab
        app = QApplication.instance() or QApplication([])
        with TemporaryDirectory() as tmp:
            w = BattlePlanTab(tmp)
            d = MappingDialog(w.library, w)
            key = ("黑澤 真希", "一發入魂")
            row = d.keys.index(key)
            d.role.setCurrentIndex(d.role.findData(key[0]))
            for term in ("黑泽真希", "一發入魂", "一击入魂"):
                d.search.setText(term)
                self.assertFalse(d.grid.isRowHidden(row))
            d.search.clear()
            d.grid.item(row, 3).setText("新译名")
            d.status.setCurrentText("已手动纠正")
            d.search.setText("新译名")
            self.assertFalse(d.grid.isRowHidden(row))
            d.status.setCurrentText("已导入方案使用")
            self.assertTrue(d.grid.isRowHidden(row))
            w.assign(jpg())
            self.assertIn("新译名", w.steps.item(1, 1).text())

            def edit(dialog):
                dialog.status.setCurrentText("已导入方案使用")
                i = dialog.keys.index(key)
                self.assertFalse(dialog.grid.isRowHidden(i))
                dialog.grid.item(i, 3).setText("")
                dialog.status.setCurrentText("待核对")
                self.assertTrue(dialog.grid.isRowHidden(i))

            with patch.object(MappingDialog, "exec", edit):
                w.manage_skills()
            self.assertIn("一击入魂", w.steps.item(1, 1).text())
            self.assertEqual(w.skills.item(0, 3).text(), "")
            self.assertEqual(Library(tmp).overrides, {})
            w.close()
            app.processEvents()

    def test_spiral_summary_tracks_both_modes(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        from ok.ui.qt.tasks.config_form import ConfigForm
        from battle_plan_tab import BattlePlanTab, SpiralTeamSummary
        from dream_spiral import DreamSpiralTask
        app = QApplication.instance() or QApplication([])
        with TemporaryDirectory() as tmp:
            tab = BattlePlanTab(tmp)
            tab.assign(jpg())
            tab.team.setCurrentIndex(8)
            tab.team.activated.emit(8)
            with patch("dream_spiral.Library", return_value=tab.library):
                t = DreamSpiralTask(executor=Mock(), app=None)
            self.assertNotIn("队伍选择", t.default_config)
            class Settings(dict):
                get_default = dict.get

                def has_user_config(self):
                    return True

            config = Settings(t.default_config)
            form = ConfigForm(t, config, t.default_config, t.config_description, t.config_type)
            form.show()
            app.processEvents()
            summary = form.findChild(SpiralTeamSummary)
            self.assertTrue(summary.team.isVisible())
            self.assertEqual(summary.team.currentText(), "当前队伍")
            summary.team.setCurrentIndex(13)
            self.assertEqual(config["_无方案队伍"], "13")
            fields = form.config_widget_by_key
            fields["道中战斗"].update_config("战斗方案")
            self.assertTrue(summary.team.isHidden())
            self.assertIn("需要检查", summary.heading.text())
            fields["道中战斗方案"].update_config("测试")
            self.assertIn("第 8 队", summary.heading.text())
            self.assertIn("测试", summary.stages["道中战斗"].text())
            self.assertIn("手动接管", summary.stages["Boss 战斗"].text())
            fields["道中战斗"].update_config("AUTO FULL")
            self.assertTrue(summary.team.isVisible())
            self.assertEqual(summary.team.currentData(), "13")
            fields["Boss 战斗"].update_config("战斗方案")
            self.assertTrue(summary.team.isHidden())
            form.close()
            app.removeEventFilter(tab.form_filter)
            tab.close()

    def test_editor_save_rename_and_delete(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication, QMessageBox
        from battle_plan_tab import BattlePlanTab
        app = QApplication.instance() or QApplication([])
        with TemporaryDirectory() as tmp:
            w = BattlePlanTab(tmp)
            task = SimpleNamespace(config_type={"战斗方案": {}, "道中战斗方案": {}},
                                   config={"战斗方案": NO_PLAN, "道中战斗方案": NO_PLAN})
            w.executor = SimpleNamespace(onetime_tasks=[task])
            w.assign(jpg())
            w.team.setCurrentIndex(8)
            w.team.activated.emit(8)
            self.assertEqual(task.config_type["战斗方案"]["options"], [NO_PLAN, "测试"])
            self.assertEqual(task.config_type["道中战斗方案"]["options"], [NO_PLAN, "测试"])
            task.config["道中战斗方案"] = "测试"
            task.config["战斗方案"] = "测试"
            w.duplicate()
            w.skills.item(0, 3).setText("自定义")
            self.assertEqual(Library(tmp).overrides["黑澤 真希"]["一發入魂"], "自定义")
            w.open_plan("测试")
            self.assertIn("自定义", w.steps.item(1, 1).text())
            self.assertEqual(w.team.currentIndex(), 8)
            w.title.setText("重命名")
            w.title.editingFinished.emit()
            self.assertEqual(task.config["战斗方案"], "重命名")
            self.assertEqual(task.config["道中战斗方案"], "重命名")
            with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
                w.delete()
            self.assertEqual(task.config["战斗方案"], NO_PLAN)
            self.assertEqual(task.config["道中战斗方案"], NO_PLAN)
            self.assertEqual(w.current, "测试 副本")
            w.close()
            app.processEvents()
