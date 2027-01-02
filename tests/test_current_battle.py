import base64
import os
from queue import SimpleQueue
from PySide6.QtWidgets import QMessageBox
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from battle_player import BattleError, BattlePlayer, compile_axis
from battle_plan import Library, read_jpg
from battle_task import CurrentBattleTask, END_WORDS, Request
from battle_controls import before_row
from test_battle_plan import jpg


class CurrentBattleTests(unittest.TestCase):
    def setUp(self):
        self.task = CurrentBattleTask(executor=Mock(), app=None)
        self.task.log_info = Mock()
        self.task.text_at = Mock(return_value="AUTOOFF")
        self.task.read = Mock(return_value=[])
        self.turns = tuple(compile_axis(read_jpg(jpg()), {}))
        self.events = SimpleQueue()
        self.task.request = Request("试跑", self.turns, 1, {}, False, self.events)

    def test_keywords_stop_and_log(self):
        for keyword in END_WORDS:
            self.task.next_scan = 0
            self.task.read.return_value = [SimpleNamespace(name=" ".join(keyword))]
            self.assertTrue(self.task.finished())
            self.assertIn(keyword, self.task.log_info.call_args.args[0])

    @patch("battle_task.BattlePlayer")
    def test_hidden_and_start_row(self, player):
        self.assertFalse(self.task.visible)
        self.task.run()
        self.assertEqual(player.return_value.play.call_args.args[0], self.turns[1:])
        self.assertEqual(self.events.get_nowait()[0], "done")
        self.assertIsNone(self.task.request)
        self.assertEqual(before_row(self.turns, 2), [1, 0, 2, 3, 4, 5])

    @patch("battle_task.BattlePlayer")
    def test_wrong_screen(self, player):
        self.task.text_at.return_value = "AUTOON"
        with self.assertRaises(BattleError):
            self.task.run()
        player.return_value.play.assert_not_called()
        self.assertEqual(self.events.get_nowait()[:2], ("error", 1))

    def test_waiting_advances_cursor(self):
        player = BattlePlayer(self.task)
        player.await_action = Mock(side_effect=[True, False])
        player.focus = player.wait = player.key = player.choose = player.select = Mock()
        progress = Mock()
        self.assertFalse(player.play(self.turns[1:], progress))
        progress.assert_called_with(1, "等待下一回合", 0, True)

    def test_timeout(self):
        self.task.wait_until = Mock(return_value=False)
        with self.assertRaises(BattleError):
            BattlePlayer(self.task).await_action(lambda: False, "等待下一回合超时")
        self.assertEqual(self.task.wait_until.call_args.kwargs["time_out"], 120)


class EditorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from battle_plan_tab import BattlePlanTab
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.tab = BattlePlanTab(folder.name)
        self.addCleanup(self.tab.close)
        self.tab.assign(jpg())

    def test_draft_isolation_and_restore(self):
        tab = self.tab
        original = tab.raw
        editor = SimpleNamespace(name=tab.current)
        self.assertTrue(tab.sync_draft(editor, jpg(other=True)))
        self.assertEqual(tab.library.load(tab.current), original)
        self.assertEqual(Library(tab.drafts.directory).load(tab.current), tab.raw)
        self.assertFalse(tab.title.isEnabled())
        with patch("battle_plan_tab.QMessageBox.question", return_value=QMessageBox.Yes):
            tab.save_draft(False)
        self.assertEqual(tab.library.load(tab.current), jpg(other=True))
        self.assertFalse(tab.drafts.plans)

    def test_draft_history_shortcuts_and_restart(self):
        from PySide6.QtCore import QEvent, Qt
        from PySide6.QtGui import QKeyEvent
        tab = self.tab
        editor = SimpleNamespace(name=tab.current)
        original = tab.raw
        changed = jpg(other=True)
        self.assertFalse(tab.save.isEnabled())
        tab.sync_draft(editor, changed)
        tab.sync_draft(editor, changed)
        tab.show()
        tab.activateWindow()
        self.app.processEvents()
        self.assertTrue(tab.undo.isEnabled())
        self.assertFalse(tab.redo.isEnabled())
        self.app.sendEvent(tab, QKeyEvent(QEvent.KeyPress, Qt.Key_Z, Qt.ControlModifier))
        self.assertEqual(tab.raw, original)
        self.assertFalse(tab.undo.isEnabled())
        tab.drafts = Library(tab.drafts.directory)
        tab.open_plan(editor.name)
        self.assertTrue(tab.redo.isEnabled())
        self.app.sendEvent(tab, QKeyEvent(QEvent.KeyPress, Qt.Key_Y, Qt.ControlModifier))
        self.assertEqual(tab.raw, changed)
        tab.undo.click()
        tab.sync_draft(editor, jpg(reverse=True))
        self.assertFalse(tab.redo.isEnabled())
        self.assertEqual(tab.library.load(editor.name), original)
        self.assertEqual(len(list(tab.drafts.directory.glob("*.jpg"))), 2)

    def test_history_limit_and_shared_files(self):
        tab = self.tab
        drafts = tab.drafts
        for i in range(13):
            drafts.save_draft("A", 0, jpg(axleName=str(i)), tab.library)
        drafts.save_draft("B", 0, jpg(axleName="2"), tab.library)
        self.assertEqual(len(list(drafts.directory.glob("*.jpg"))), 11)
        for _ in range(10):
            drafts.move_draft("A")
        self.assertEqual(drafts.load("A"), drafts.load("B"))
        drafts.delete("A")
        self.assertEqual(drafts.load("B"), jpg(axleName="2"))
        self.assertEqual(len(list(drafts.directory.glob("*.jpg"))), 1)

    def test_new_draft_and_discard(self):
        tab = self.tab
        editor = SimpleNamespace(name=None)
        self.assertTrue(tab.sync_draft(editor, jpg()))
        self.assertNotIn(tab.current, tab.library.plans)
        self.assertEqual(tab.current, editor.name)
        with patch("battle_plan_tab.QMessageBox.question", return_value=QMessageBox.Yes):
            tab.discard()
        self.assertEqual(tab.current, "测试")
        self.assertFalse(tab.drafts.plans)

    def test_manual_stop_and_failure_position(self):
        tab = self.tab
        ctl = tab.controls
        header = tab.steps.verticalHeader()
        self.assertEqual(header.start_row, 0)
        ctl.start.setCurrentIndex(1)
        self.assertEqual(header.start_row, 1)
        task = CurrentBattleTask(executor=Mock(), app=None)
        tab.executor = SimpleNamespace(onetime_tasks=[task])
        ctl.settings.setValue("skip", True)
        with patch("ok.ui.qt.tasks.tasks_page.start_task"), patch(
                "battle_controls.QMessageBox.question", return_value=QMessageBox.Yes):
            for state, expected in (("stop", 2), ("error", 2), ("done", 0)):
                ctl.toggle()
                self.assertFalse(tab.picker.isEnabled())
                self.assertEqual(header.start_row, -1)
                ctl.events.put(("running", 2, "等待下一回合", 0, True))
                ctl.events.put((state, 2, "测试", 0, False))
                ctl.poll()
                self.assertEqual(ctl.start.currentIndex(), expected)
                self.assertEqual(header.start_row, expected)
                self.assertTrue(tab.picker.isEnabled())

    def test_compact_editor_and_language_preference(self):
        from battle_editor import BattleEditor
        from PySide6.QtWidgets import QToolButton
        tab = self.tab
        new = tab.findChild(QToolButton, "importAxis")
        with patch.object(tab, "web_edit") as edit, patch.object(tab, "browse") as browse:
            new.click()
            edit.assert_called_once_with(None)
            new.menu().actions()[0].trigger()
            browse.assert_called_once_with(False)
        editor = BattleEditor(tab, None, None, None)
        try:
            self.assertEqual(editor.language.currentData(), "zh-CN-CN")
            self.assertEqual(editor.language.count(), 4)
            popup = editor.language.view()
            popup.ensurePolished()
            self.assertEqual(popup.palette().text().color().name(), "#ffffff")
            self.assertEqual(popup.palette().highlightedText().color().name(), "#ffffff")
            self.assertEqual(editor.refresh.text(), "刷新")
            self.assertEqual(editor.sync.text(), "同步至方案")
            editor.settings.setValue("language", "jp")
            editor.restore_language()
            self.assertEqual(editor.language.currentText(), "日本語")
        finally:
            editor.close()

    def test_sync_notifies_before_generating_draft(self):
        from battle_editor import BattleEditor, CLEAR_UNASSIGNED
        editor = Mock()
        editor.name = "同步测试"
        editor.tab.controls.task = None
        removed = [[2, 3, "front", 1, "31A:Karen_Asakura:009"]]
        results = iter([removed, False, False, None, None])

        def js(script):
            if script == CLEAR_UNASSIGNED:
                yield "cleanup"
            return next(results)

        def capture():
            yield "capture"
            return b"clean"

        editor.js = js
        editor.poll_js.side_effect = lambda *args: iter(())
        editor.capture_jpg = capture
        with patch.object(QMessageBox, "information") as notice:
            operation = BattleEditor.export(editor, True)
            self.assertEqual(next(operation), "cleanup")
            self.assertEqual(next(operation), "capture")
            text = notice.call_args.args[2]
            for value in ("第 2 块第 3 步", "前排 1 号位", "朝仓可怜", "没有指派技能", "自动去除人物安排"):
                self.assertIn(value, text)
            self.assertEqual(list(operation), [])
        editor.tab.sync_draft.assert_called_once_with(editor, b"clean")

    def test_export_preserves_exif_and_checks_truncated_data(self):
        from battle_editor import AXLE_URL, BattleEditor

        def capture(raw):
            editor = Mock()
            editor.view.source = AXLE_URL
            encoded = base64.b64encode(raw).decode("ascii")
            results = iter([True, None, len(encoded), encoded[:524288], encoded[524288:]])

            def js(script):
                yield
                return next(results)

            editor.js = js
            operation = BattleEditor.capture_jpg(editor)
            with self.assertRaises(StopIteration) as stop:
                while True:
                    next(operation)
            editor.view.execute_script_async.assert_called_once()
            return stop.exception.value

        raw = jpg()
        self.assertEqual(read_jpg(capture(raw)), read_jpg(raw))
        large = raw[:-2] + bytes(420000) + raw[-2:]
        self.assertEqual(capture(large), large)
        with self.assertRaisesRegex(RuntimeError, "JPG 不完整"):
            capture(raw[:-2])

    def test_missing_runtime_choices(self):
        from battle_editor import runtime, INSTALL_URL
        with patch.dict("sys.modules", {"winrt.microsoft.web.webview2.core": None}), patch(
                "battle_editor.QMessageBox") as dialog, patch(
                "battle_editor.QDesktopServices.openUrl") as url, patch.object(self.tab, "open_website") as external:
            for choice in range(3):
                box = dialog.return_value
                buttons = [object() for _ in range(3)]
                box.addButton.side_effect = buttons
                box.clickedButton.return_value = buttons[choice]
                self.assertIsNone(runtime(self.tab))
                self.assertEqual([call.args[0] for call in box.addButton.call_args_list[-3:]],
                                 ["前往安装", "使用外部浏览器", "取消"])
                self.assertEqual(url.call_count, 1)
                self.assertEqual(url.call_args.args[0].toString(), INSTALL_URL)
                self.assertEqual(external.call_count, int(choice >= 1))
