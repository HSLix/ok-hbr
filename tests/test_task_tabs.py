import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from PySide6.QtWidgets import QApplication, QBoxLayout, QStackedWidget, QWidget
from daily_routine import DailyRoutineTask
from task_tabs import DailyTab, FarmingTab


def stub(name, **config):
    task = type(name, (), {})()
    task.enabled = task.paused = False
    task.default_config = task.config = config
    task.description = name
    return task


class TaskTabsTest(unittest.TestCase):
    def test_shared_tasks(self):
        app = QApplication.instance() or QApplication([])
        daily = stub("DailyRoutineTask", **dict.fromkeys(dict(DailyRoutineTask.STEPS), True))
        daily.STEPS = DailyRoutineTask.STEPS
        spiral = stub("DreamSpiralTask", 层数="51F~", 消耗源="体力石", 刷取次数=2, **{"Boss 战斗": "手动接管"})
        executor = SimpleNamespace(onetime_tasks=[
            daily, spiral, stub("DailyStaminaTask", 消耗类型="光球"),
            stub("RepeatOrbTask", 光球种类="暴击光球", 难度="等级4", 消耗源="体力石", 刷取次数=3),
            stub("EncounterTask"),
            stub("ArtsBattleTask"),
        ])
        window = QStackedWidget()
        window.stack = window
        window.switch_to = window.setCurrentWidget
        window.tasks_page = page = QWidget()
        page.selected_task = daily
        page.detail = Mock()
        page.select_task = Mock()
        page.set_filter = Mock()
        window.addWidget(page)
        home, farm = DailyTab(), FarmingTab()
        for tab in (home, farm):
            tab.executor = executor
            window.addWidget(tab)
        window.resize(720, 580)
        window.show()
        self.addCleanup(window.close)
        app.processEvents()
        self.assertIs(window.currentWidget(), home)
        self.assertEqual(set(home.switches), set(daily.config))
        self.assertTrue(all(row.direction() == QBoxLayout.TopToBottom for row in home.pairs))
        window.resize(1200, 740)
        app.processEvents()
        self.assertTrue(all(row.direction() == QBoxLayout.LeftToRight for row in home.pairs))
        home.switches["初始化"].click()
        self.assertFalse(daily.config["初始化"])
        page.detail.form.update_config.assert_called_once()
        window.switch_to(farm)
        self.assertEqual(len(farm.actions), 4)
        self.assertEqual([label.text() for label in farm.actions[0][3]], ["51F~", "2 次", "体力石", "手动接管"])
        with patch("task_tabs.start_task") as start:
            farm.actions[0][1].click()
            start.assert_called_once_with(spiral, farm)
        farm.configure(spiral)
        page.select_task.assert_called_once_with(spiral)
        spiral.config["刷取次数"] = 7
        window.switch_to(home)
        self.assertIn("7 次", home.actions[1][3][0].text())
