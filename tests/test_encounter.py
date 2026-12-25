import unittest
from unittest.mock import Mock, call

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
        self.task.text_at = Mock(side_effect=["炽天使遭遇战演习#5", "开始演习", "0"])
        self.task.run()
        self.assertEqual(self.task.tap.call_args_list,
                         [call(995, 640), call(850, 245), call(52, 50)])
        self.task.send_key.assert_not_called()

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
        for balance, selected in [(80, 10), (7, 7), (1, 1)]:
            dialog = ["遭遇战入场券", str(balance), "OK"]
            self.task.text_at = Mock(side_effect=dialog * 2 + [str(selected)])
            self.assertEqual(self.task.start_exercise(balance), selected)
            self.task.send_key.assert_called_once_with("enter", down_time=0.12)
            self.task.send_key.reset_mock()
