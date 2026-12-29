import unittest
from types import SimpleNamespace
from unittest.mock import Mock, call

from dream_spiral import DreamSpiralTask, FLOORS, SOURCES


class DreamSpiralTests(unittest.TestCase):
    def setUp(self):
        t = self.task = DreamSpiralTask(executor=Mock(), app=None)
        t.config = t.default_config.copy()
        t.wait_for_screen = lambda condition, **kwargs: condition()
        t.tap = Mock()
        t.on_home = Mock(return_value=True)
        t.open_dungeon = Mock()
        t.text_at = Mock()
        t.log_info = Mock()

    def test_default_stops_at_team(self):
        t = self.task
        self.assertEqual(len(FLOORS), 11)
        self.assertEqual(FLOORS[:2], ("51F~", "46F-50F"))
        self.assertEqual(len(SOURCES), 4)
        t.select_floor = Mock()
        t.text_at.side_effect = ["51F～", "挑战", "请选择要使用的道具", "体力石", "99",
                                 "", "已选择", "体力石", "OK", "奖励倍率", "体力石", "OK",
                                 "消耗数1", "×1", "出击", "一键自动编队"]
        t.run_task()
        t.open_dungeon.assert_called_once_with("梦幻螺旋")
        t.select_floor.assert_called_once_with("51F~")
        self.assertEqual(t.tap.call_args_list, [call(834, 580), call(527, 350), call(824, 584), call(802, 618)])

    def test_empty_daily(self):
        t = self.task
        t.config["消耗源"] = "日常体力"
        t.select_floor = Mock()
        t.text_at.side_effect = ["51F", "挑战", "请选择要使用的道具", "体力", "0", "取消"]
        t.run_task()
        self.assertEqual(t.tap.call_args_list, [call(834, 580), call(452, 582)])

    def test_scroll_and_reject_wrong_detail(self):
        t = self.task
        t.sleep = Mock()
        t.drag_line = Mock(return_value=True)
        t.precise_click = Mock()
        t.text_at.side_effect = ["梦幻螺旋", "6F-10F"]
        box = SimpleNamespace(name="1F - 5F", x=80, y=300, width=100, height=30)
        t.read = Mock(side_effect=[[SimpleNamespace(name="11F-15F")], [box]])
        with self.assertRaises(RuntimeError):
            t.prepare_team("1F-5F", "入场券")
        t.drag_line.assert_called_once_with(300, 520, 930, 520)
        t.precise_click.assert_called_once_with(130, 315)
        t.tap.assert_not_called()
