import unittest
import numpy as np
from types import SimpleNamespace
from unittest.mock import Mock, call, patch
from xml.etree import ElementTree

from app_notifications import REMINDER_TITLE, HbrTrayNotifier, reminder_toast_xml
from event_deadline import EventDeadlineTask, event_status


class EventDeadlineTests(unittest.TestCase):
    def setUp(self):
        self.task = EventDeadlineTask(executor=Mock(), app=None)
        self.task.wait_for_screen = lambda condition, **kwargs: condition()
        self.task.tap = Mock()
        self.task.on_home = Mock(return_value=True)
        self.task.notification = Mock()
        self.task.ticket_available = Mock(return_value=False)

    def test_ticket_dot(self):
        frame = np.zeros((720, 1280, 3), dtype=np.uint8)
        screen = SimpleNamespace(frame=frame)
        frame[522:532, 491:501] = (109, 69, 92)
        self.assertFalse(EventDeadlineTask.ticket_available(screen))
        frame[522:532, 491:501] = (166, 41, 246)
        self.assertTrue(EventDeadlineTask.ticket_available(screen))

    def test_ticket_before_summary(self):
        self.task.ticket_available.return_value = True
        self.task.text_at = Mock(side_effect=[
            "赛季奖章兑换所", "已获取异时层入场券", "", "高级奖章兑换所", "赛季奖章兑换所"])
        self.task.read = Mock(return_value=[])
        self.task.run()
        self.assertEqual(self.task.tap.call_args_list, [
            call(1046, 640), call(225, 578), call(640, 500), call(52, 50), call(52, 50)])
        self.task.notification.assert_called_once()

    def test_battle_menu_summary(self):
        rows = {
            82: ["赛季奖章兑换所"],
            210: ["推荐属性", "2026/12/29 06:59 截止", "3,400 / 3,400"],
            349: [],
            488: ["2027/01/27", "12：59 截止"],
        }
        self.task.read = lambda x, y, r, b: [
            SimpleNamespace(name=text, x=i) for i, text in enumerate(rows[y])]
        self.task.run()
        self.assertEqual(self.task.tap.call_args_list, [call(1046, 640), call(52, 50)])
        self.assertEqual(self.task.on_home.call_count, 2)
        self.task.notification.assert_called_once()
        self.assertEqual(self.task.notification.call_args.args[0],
                         "炽天使遭遇战演习：2026/12/29 06:59 截止，奖章 3,400/3,400\n"
                         "恒星扫荡战：2027/01/27 12:59 截止\n"
                         "高分挑战：当前未开启")

    def test_all_closed_still_sends_three_rows(self):
        self.task.read = lambda x, y, r, b: (
            [SimpleNamespace(name="奖章兑换所", x=0)] if y == 82 else [])
        self.task.run()
        message = "炽天使遭遇战演习：当前未开启\n恒星扫荡战：当前未开启\n高分挑战：当前未开启"
        self.task.notification.assert_called_once_with(message, title=REMINDER_TITLE, tray=True)
        toast = ElementTree.fromstring(reminder_toast_xml(message))
        self.assertEqual(toast.findtext('./visual/binding/text'), '日常提醒')
        self.assertEqual(toast.get("scenario"), "reminder")
        self.assertEqual(toast.find("actions/action").get("arguments"), "dismiss")
        self.assertEqual([row.text for row in toast.findall(".//subgroup/text")], message.splitlines())

    @patch("app_notifications.show_daily_reminder")
    def test_only_daily_reminders_use_custom_toast(self, reminder):
        tray = Mock()
        notifier = HbrTrayNotifier(tray, None, None)
        notifier.show(REMINDER_TITLE, "活动信息")
        reminder.assert_called_once_with("活动信息")
        tray.showMessage.assert_not_called()
        notifier.show("其他", "普通通知")
        tray.showMessage.assert_called_once()
        reminder.assert_called_once()

    @patch("PySide6.QtWidgets.QMessageBox")
    @patch("app_notifications.show_daily_reminder", side_effect=OSError("不可用"))
    def test_nonblocking_fallback(self, reminder, dialog):
        with self.assertLogs("app_notifications", level="WARNING"):
            HbrTrayNotifier(Mock(), None, None).show(REMINDER_TITLE, "完整信息")
        dialog.return_value.setWindowTitle.assert_called_once_with('日常提醒')
        dialog.return_value.setText.assert_called_once_with("完整信息")
        dialog.return_value.setModal.assert_called_once_with(False)
        dialog.return_value.show.assert_called_once()
        dialog.return_value.exec.assert_not_called()

    def test_zero_medals(self):
        self.assertEqual(event_status("2027/01/27 12:59 截止 0／5，400"),
                         "2027/01/27 12:59 截止，奖章 0/5,400")

    def test_partial_or_invalid_date(self):
        for text in ["12:59 截止", "2027/02/30 12:59"]:
            self.assertEqual(event_status(text), "截止时间识别失败")

    def test_wrong_screen_does_not_report_closed_events(self):
        self.task.read = Mock(return_value=[])
        with self.assertRaisesRegex(RuntimeError, "战斗菜单"):
            self.task.run()
        self.task.notification.assert_not_called()
