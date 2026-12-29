import unittest
from unittest.mock import Mock, call, patch

from config import config
from encounter import EncounterTask


class EncounterTests(unittest.TestCase):
    def setUp(self):
        self.task = EncounterTask(executor=Mock(), app=None)
        self.task.wait_for_screen = lambda condition, **kwargs: condition()
        self.task.tap = Mock()
        self.task.send_key = Mock()
        self.task.log_info = Mock()
        self.task.on_home = Mock(return_value=True)

    def test_manual(self):
        self.assertIn(["encounter", "EncounterTask"], config["onetime_tasks"])
        self.assertEqual(self.task.name, "遭遇战（跳过）")
        self.assertNotIn("光球种类", self.task.default_config)

    def test_zero(self):
        self.task.battle_menu = Mock(return_value=True)
        self.task.text_at = Mock(side_effect=["", "炽天使遭遇战演习#5", "开始演习", "0"])
        self.task.run()
        self.assertEqual(self.task.tap.call_args_list,
                         [call(1046, 640), call(850, 245), call(52, 50)])
        self.task.send_key.assert_not_called()

    def test_settlement_skips_exercise(self):
        self.task.text_at = Mock(side_effect=["遭遇战演习", "统计中"])
        self.task.run()
        self.assertEqual(self.task.tap.call_args_list, [call(1046, 640), call(52, 50)])

    def test_repeat_until_empty(self):
        self.task.open_encounter = Mock()
        self.task.tickets = Mock(return_value="23")
        self.task.start_exercise = Mock(side_effect=[10, 10, 3])
        self.task.result_screen = Mock(side_effect=["跳过", "奖励", "演习页"] * 3)
        self.task.run()
        self.assertEqual(self.task.start_exercise.call_args_list, [call(23), call(13), call(3)])
        self.assertEqual(self.task.tap.call_args_list,
                         [call(640, 660), call(640, 612)] * 3 + [call(52, 50)])
        self.task.on_home.assert_called_once()

    def test_no_progress(self):
        self.task.open_encounter = Mock()
        self.task.tickets = Mock(return_value="20")
        self.task.start_exercise = Mock(return_value=10)
        self.task.text_at = Mock(return_value="")
        with self.assertRaises(RuntimeError):
            self.task.run()
        self.task.start_exercise.assert_called_once_with(20)
        self.task.tap.assert_not_called()

    def test_invalid_confirmation(self):
        for item, balance, selected in [("体力", "80", "10"), ("遭遇战入场券", "8", "10"),
                                        ("遭遇战入场券", "80", "1")]:
            dialog = [item, balance, "OK"]
            self.task.text_at = Mock(side_effect=dialog * 2 + [selected])
            with self.assertRaises(RuntimeError):
                self.task.start_exercise(80)
            self.task.send_key.assert_not_called()

    def test_maximum_and_partial_batch(self):
        for balance, selected in [(80, 10), (10, 10), (9, 9), (3, 3), (1, 1)]:
            self.task.tap.reset_mock()
            dialog = ["遭遇战入场券", str(balance), "OK"]
            values = dialog.copy()
            for n in ([10] if balance >= 10 else range(1, selected + 1)):
                values.extend([*dialog, str(n)])
            self.task.text_at = Mock(side_effect=values)
            self.assertEqual(self.task.start_exercise(balance), selected)
            selection = ([call(915, 350)] if balance >= 10 else
                         [call(614, 350)] + [call(843, 350)] * (selected - 1))
            self.assertEqual(self.task.tap.call_args_list,
                             [call(1175, 618), *selection, call(823, 595)])
            self.task.send_key.assert_not_called()

    def test_partial_batch_stops_on_wrong_amount(self):
        self.task.text_at = Mock(side_effect=["遭遇战入场券", "3", "OK"] * 2 + ["10"])
        with self.assertRaises(RuntimeError):
            self.task.start_exercise(3)
        self.assertEqual(self.task.tap.call_args_list, [call(1175, 618), call(614, 350)])

    def test_skip_confirmation(self):
        self.task.text_at = Mock(side_effect=["要跳过战斗吗？", "OK"])
        self.assertEqual(self.task.result_screen(0), "确认跳过")
        self.task.result_screen = Mock(side_effect=["确认跳过", "奖励", "演习页"])
        self.task.finish_exercise(3, 0)
        self.assertEqual(self.task.tap.call_args_list, [call(823, 568), call(640, 612)])

    @patch("encounter.monotonic", side_effect=[0, 6, 6, 7, 13, 13, 14])
    def test_missed_confirmation_and_skip(self, clock):
        self.task.result_screen = Mock(side_effect=[None, "跳过", "跳过", "奖励", "演习页"])
        self.task.text_at = Mock(side_effect=["遭遇战入场券", "103", "OK", "10"])
        self.task.finish_exercise(103, 93)
        self.assertEqual(self.task.tap.call_args_list, [
            call(823, 595), call(640, 660), call(640, 660), call(640, 612)])

    @patch("encounter.monotonic", side_effect=[0, 6])
    def test_changed_selection_prevents_retry(self, clock):
        self.task.result_screen = Mock(return_value=None)
        self.task.text_at = Mock(side_effect=["遭遇战入场券", "103", "OK", "1"])
        with self.assertRaises(RuntimeError):
            self.task.finish_exercise(103, 93)
        self.task.tap.assert_not_called()
