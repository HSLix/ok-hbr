import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from config import config
from daily_routine import DailyRoutineTask
from daily_draw import DailyDrawTask
from daily_stamina import DailyStaminaTask
from event_deadline import EventDeadlineTask
from gift_reward import GiftRewardTask
from home import NetworkDisconnected
from idle_reward import IdleRewardTask
from mission_reward import MissionRewardTask
from title_entry import CloseGameTask, TitleEntryTask
from weekly_pack import WeeklyPackTask


class DailyRoutineTests(unittest.TestCase):
    def setUp(self):
        executor = Mock(method=Mock(width=1280, height=720))
        self.routine = DailyRoutineTask(executor=executor, app=None)
        self.routine.config = self.routine.default_config.copy()
        self.routine.log_info = Mock()
        self.routine.read = Mock(return_value=[])
        self.routine.notification = Mock()
        self.order = [TitleEntryTask, IdleRewardTask, WeeklyPackTask, DailyDrawTask, DailyStaminaTask,
                      MissionRewardTask, GiftRewardTask, EventDeadlineTask, CloseGameTask]
        self.calls = []
        self.tasks = {}
        for cls in self.order:
            task = cls(executor=executor, app=None)
            task.config = task.default_config.copy()
            task.run_task = Mock(side_effect=lambda cls=cls: self.calls.append(cls))
            self.tasks[cls] = task
        executor.get_task_by_class.side_effect = self.tasks.get

    def test_routine_supports_scheduling_as_a_one_time_task(self):
        self.assertTrue(self.routine.support_schedule_task)
        self.assertIn(["daily_routine", "DailyRoutineTask"], config["onetime_tasks"])

    def test_defaults_match_manual_tasks_in_order(self):
        for cls in [DailyRoutineTask, *self.order]:
            self.assertIn([cls.__module__, cls.__name__], config["onetime_tasks"])
        self.assertEqual(list(self.routine.config), [t.name for t in self.tasks.values()])
        self.routine.run()
        self.assertEqual(self.calls, self.order)

    def test_reminder_only_includes_current_gift_check(self):
        gift = self.tasks[GiftRewardTask]
        gift.run_task.side_effect = lambda: gift.info_set("礼物最早过期", "还剩7天")
        events = self.tasks[EventDeadlineTask]
        events.run_task = EventDeadlineTask.run_task.__get__(events)
        events.require = Mock()
        events.ticket_available = Mock(return_value=False)
        events.tap = Mock()
        events.read = Mock(return_value=[])
        events.notification = Mock()
        self.routine.run()
        message = events.notification.call_args.args[0]
        self.assertEqual(message.splitlines()[-1], "礼物最早过期：还剩7天")

        self.routine.config["领取礼物"] = False
        events.notification.reset_mock()
        self.routine.run()
        self.assertEqual(events.notification.call_args.args[0], message.rsplit("\n", 1)[0])

    def test_resume_exploration_skips_every_step_after_login(self):
        entry = self.tasks[TitleEntryTask]
        entry.run_task = entry.collect_login_rewards
        entry.check_dialogs = Mock()
        entry.reached_home = Mock(return_value=False)
        entry.read = Mock(side_effect=self.exploration_labels)
        with patch("title_entry.check_agreement"):
            self.routine.run()
        self.assertEqual(self.calls, [])
        self.routine.notification.assert_called_once()
        self.assertIn("废域", self.routine.notification.call_args.args[0])
        self.assertTrue(self.routine.notification.call_args.kwargs["tray"])

    @staticmethod
    def exploration_labels(*region):
        labels = {(400, 34, 525, 80): "AUTO OFF", (45, 18, 330, 86): "能量"}
        return [SimpleNamespace(name=labels[region])]

    def test_skip_even_when_only_close_enabled(self):
        self.routine.config = dict.fromkeys(self.routine.config, False)
        self.routine.config["关闭游戏"] = True
        self.routine.read.side_effect = self.exploration_labels
        self.routine.run()
        self.assertEqual(self.calls, [])
        self.routine.notification.assert_called_once()

    def test_already_exploring_at_start(self):
        entry = self.tasks[TitleEntryTask]
        entry.run_task = TitleEntryTask.run_task.__get__(entry)
        entry.read = Mock(side_effect=self.exploration_labels)
        entry.check_dialogs = Mock()
        entry.reached_home = Mock(return_value=False)
        entry.click = Mock()
        with patch("title_entry.check_agreement"), patch("title_entry.find_login_dialog", return_value=None):
            self.routine.run()
        entry.click.assert_not_called()
        self.assertEqual(self.calls, [])
        self.routine.notification.assert_called_once()

    def test_auto_alone_does_not_skip_daily(self):
        self.routine.config["初始化"] = False
        self.routine.read.side_effect = [[SimpleNamespace(name="AUTO ON")], [], []]
        self.routine.run()
        self.assertEqual(self.calls, self.order[1:])
        self.routine.notification.assert_not_called()

    def test_keep_game_open(self):
        self.routine.config["关闭游戏"] = False
        self.routine.run()
        self.assertEqual(self.calls, self.order[:-1])

    def test_switches_and_manual_stamina_settings(self):
        for key in self.routine.config:
            self.routine.config[key] = key == "日常体力消耗"
        stamina = self.tasks[DailyStaminaTask]
        stamina.config.update({"再次挑战": True, "再次挑战次数": 3, "消耗源": "体力石"})
        stamina.run_task = DailyStaminaTask.run_task.__get__(stamina)
        stamina.require = Mock()
        stamina.ocr = Mock(return_value=[])
        stamina.run_battles = Mock()
        self.routine.run()
        stamina.run_battles.assert_called_once_with("体力", 3, "体力石", finish_at_home=True)
        self.assertEqual(self.calls, [])

    def test_all_disabled(self):
        self.routine.config = dict.fromkeys(self.routine.config, False)
        self.routine.run()
        self.routine.executor.get_task_by_class.assert_not_called()

    def test_error_stops_and_restores_task_info(self):
        idle = self.tasks[IdleRewardTask]
        old_info = idle.info
        idle.run_task.side_effect = TimeoutError
        with self.assertRaises(TimeoutError):
            self.routine.run()
        self.assertIs(idle.info, old_info)
        self.assertEqual(self.calls, [TitleEntryTask])

    @patch.object(TitleEntryTask, "recover_home")
    def test_disconnect_recovers_once_and_ends_routine(self, recover):
        self.tasks[DailyStaminaTask].run_task.side_effect = NetworkDisconnected
        self.routine.run()
        recover.assert_called_once()
        self.assertEqual(self.calls, self.order[:4])
