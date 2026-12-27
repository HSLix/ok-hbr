import unittest
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np

from idle_reward import IdleRewardTask, hourglass_fill


def home_frame(fill):
    frame = np.zeros((1080, 1920, 3), dtype=np.uint8)
    icon = frame[273:365, 101:193]
    icon[:] = (108, 76, 89)
    icon[round((1 - fill) * 92):] = (156, 110, 181)
    for y in (17, 74):
        icon[y-2:y+3, 30:62] = (228, 240, 250)
    return frame


class IdleRewardTests(unittest.TestCase):
    def setUp(self):
        self.task = IdleRewardTask(executor=Mock(method=Mock(width=1280, height=720)), app=None)
        self.task.ocr = Mock(return_value=[])
        self.task.sleep = Mock()
        self.task.log_info = Mock()
        self.task.click = Mock()
        self.task.precise_click = Mock()

    def test_half_inclusive(self):
        for fill in (0, 0.49, 0.50, 0.51, 1):
            with self.subTest(fill=fill):
                self.assertEqual(hourglass_fill(home_frame(fill)) >= self.task.MIN_FILL, fill >= 0.5)

    def test_missing_icon(self):
        self.assertIsNone(hourglass_fill(np.zeros((720, 1280, 3), dtype=np.uint8)))

    def test_centered_hourglass_on_16_10(self):
        for fill in (0.35, 0.65):
            frame = home_frame(fill)
            taller = np.pad(frame, ((60, 60), (0, 0), (0, 0)))
            self.assertEqual(hourglass_fill(taller), hourglass_fill(frame))

    def test_wave_and_missing_frame(self):
        self.task.executor.next_frame.side_effect = [
            home_frame(0.48), home_frame(0.52), home_frame(0.50), None, home_frame(0.54)
        ]
        self.assertGreaterEqual(self.task.read_fill(), 0.5)

    def test_low_fill_keeps_training(self):
        self.task.wait_until = Mock(return_value=True)
        self.task.read_fill = Mock(return_value=0.49)
        self.task.run()
        self.task.precise_click.assert_not_called()
        self.task.click.assert_not_called()

    def test_multiple_results_then_restart(self):
        button = SimpleNamespace(x=100, y=200, width=60, height=30)
        self.task.restart_button = Mock(side_effect=[[], [], [button]])
        self.task.ocr = Mock(return_value=[SimpleNamespace(name="战斗奖励")])
        self.task.finish_results()
        self.assertEqual(self.task.click.call_count, 2)
        self.task.precise_click.assert_called_once_with(130, 215)

    def test_unrelated_ok_is_ignored(self):
        self.task.ocr = Mock(return_value=[])
        self.assertFalse(self.task.restart_button())
        self.task.ocr.assert_called_once()
