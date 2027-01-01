"""当前战斗的起始行、预期站位和进度显示。"""
from queue import SimpleQueue
from time import monotonic

from PySide6.QtCore import Qt, QTimer, QSettings, QSignalBlocker
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QHeaderView, QWidget, QComboBox, QLabel, QVBoxLayout, QHBoxLayout,
                               QPushButton, QMenu, QMessageBox, QCheckBox, QProgressBar)

from battle_player import compile_axis, ACTION_TIMEOUT


def before_row(rounds, row):
    order = list(range(6))
    for turn in rounds[:row]:
        for src, dst in turn.swaps:
            order[src-1], order[dst-1] = order[dst-1], order[src-1]
    return order


class ActionRowHeader(QHeaderView):
    """在行号上方标明起点，失败时仍保留错误标记。"""
    start_row = -1

    def paintSection(self, painter, rect, index):
        if index != self.start_row:
            return super().paintSection(painter, rect, index)
        painter.save()
        painter.fillRect(rect, QColor("#914500"))
        painter.setPen(Qt.white)
        font = self.font()
        font.setBold(True)
        font.setPixelSize(12)
        painter.setFont(font)
        painter.drawText(rect.adjusted(0, 2, 0, -rect.height() // 2), Qt.AlignCenter, "起点")
        font.setPixelSize(15)
        painter.setFont(font)
        number = self.model().headerData(index, Qt.Vertical, Qt.DisplayRole)
        painter.drawText(rect.adjusted(0, rect.height() // 2 - 2, 0, -1), Qt.AlignCenter, number)
        painter.restore()


class BattleControls(QWidget):
    task = None

    def __init__(self, tab):
        super().__init__()
        self.tab = tab
        self.settings = QSettings(str(tab.library.directory / "execution.ini"), QSettings.IniFormat)
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 2, 0, 0)
        box.setSpacing(4)
        self.progress = QProgressBar()
        self.progress.setFixedHeight(4)
        self.progress.setTextVisible(False)
        self.progress.setStyleSheet("QProgressBar{background:rgba(128,144,160,45);border:none} "
                                    "QProgressBar::chunk{background:#218cdf}")
        box.addWidget(self.progress)
        line = QHBoxLayout()
        box.addLayout(line)
        self.status = QLabel()
        self.status.setTextFormat(Qt.PlainText)
        self.status.setWordWrap(True)
        line.addWidget(self.status, 1)
        self.details = QPushButton("查看详情")
        self.details.clicked.connect(self.show_details)
        line.addWidget(self.details)
        notice = QPushButton("使用须知")
        notice.clicked.connect(lambda: self.notice(False))
        line.addWidget(notice)
        line = QHBoxLayout()
        box.addLayout(line)
        self.mode = QComboBox()
        self.mode.addItems(["后台执行", "前台执行"])
        self.mode.setCurrentIndex(self.settings.value("mode", 0, int))
        self.mode.currentIndexChanged.connect(lambda i: self.settings.setValue("mode", i))
        line.addWidget(self.mode)
        self.hint = QLabel()
        self.hint.setWordWrap(True)
        line.addWidget(self.hint, 1)
        line.addWidget(QLabel("从"))
        self.start = QComboBox()
        self.start.setSizeAdjustPolicy(QComboBox.AdjustToContents)
        self.start.setMinimumWidth(162)
        self.start.setMaximumWidth(230)
        self.start.currentIndexChanged.connect(self.position)
        line.addWidget(self.start)
        self.action = QPushButton()
        self.action.clicked.connect(self.toggle)
        line.addWidget(self.action)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.poll)
        tab.steps.setContextMenuPolicy(Qt.CustomContextMenu)
        tab.steps.customContextMenuRequested.connect(self.menu)
        header = ActionRowHeader(Qt.Vertical, tab.steps)
        header.setDefaultSectionSize(tab.steps.verticalHeader().defaultSectionSize())
        header.setFixedWidth(46)
        tab.steps.setVerticalHeader(header)
        header.show()

    def notice(self, confirm):
        box = QMessageBox(self)
        box.setWindowTitle("战斗方案 · 使用须知")
        box.setText("请关闭 AUTO，停在「开始行动」界面。\n\n"
                    "• 仅接管当前战斗，不会切换队伍。核对站位、战斗服和技能。\n"
                    "• 指定行会从该行开头执行，已完成的换位不会自动撤销。请确认 OD 和追加回合状态。\n"
                    "• 后台执行需要 WGC，窗口不可最小化。前台执行会切回游戏。请勿同时操作键鼠。\n"
                    "• 排轴完成或出错后交还控制，不切换 AUTO，不点击结算。")
        check = QCheckBox("已了解，下次执行前不再提示")
        check.setChecked(self.settings.value("skip", False, bool))
        box.setCheckBox(check)
        accept = box.addButton("确认并执行" if confirm else "关闭", QMessageBox.AcceptRole)
        if confirm:
            box.addButton("取消", QMessageBox.RejectRole)
        box.exec()
        if box.clickedButton() == accept:
            self.settings.setValue("skip", check.isChecked())
            return True
        return False

    def reset(self):
        axis = self.tab.axis
        self.setVisible(bool(axis))
        if not axis:
            return
        self.history = []
        self.details.hide()
        self.progress.setRange(0, len(axis.steps))
        self.progress.setValue(0)
        self.status.setText("待执行 · 请关闭 AUTO，停在「开始行动」界面")
        with QSignalBlocker(self.start):
            self.start.clear()
            for i, s in enumerate(axis.steps, 1):
                turn = " ".join(filter(None, (s.turn, s.od_label))) or "特殊行动"
                self.start.addItem(f"第 {i} 行 · {turn}")
        self.tab.steps.active = None
        self.tab.steps.completed = set()
        self.tab.steps.failed = None
        self.lock(False)
        self.position()

    def position(self):
        row = self.start.currentIndex()
        if row < 0:
            return
        try:
            turns = compile_axis(self.tab.axis, self.tab.library.overrides)
        except ValueError as e:
            self.tab.show_roster(range(6))
            self.status.setText(str(e))
            self.action.setEnabled(False)
            return
        self.tab.show_roster(before_row(turns, row))
        self.hint.setText(f"上方为第 {row+1} 行开始前的预期站位，请核对战斗状态" if row else "按上方初始站位执行")
        self.mark()
        self.tab.steps.scrollToItem(self.tab.steps.item(row, 0))

    def mark(self):
        table = self.tab.steps
        header = table.verticalHeader()
        header.start_row = self.start.currentIndex() if not self.task else -1
        labels = []
        for i in range(table.rowCount()):
            mark = "✓" if i in table.completed else ""
            if table.active and table.active[0] == i:
                mark = "▶"
            if table.failed == i:
                mark = "×"
            labels.append(f"{mark} {i+1}".strip())
        table.setVerticalHeaderLabels(labels)
        header.viewport().update()
        table.viewport().update()

    def menu(self, point):
        row = self.tab.steps.rowAt(point.y())
        if row < 0 or self.task:
            return
        menu = QMenu(self)
        execute = menu.addAction("从此行开始执行")
        select = menu.addAction("设为起始行")
        reset = menu.addAction("重置起始行")
        chosen = menu.exec(self.tab.steps.viewport().mapToGlobal(point))
        if chosen in (execute, select):
            self.start.setCurrentIndex(row)
            if chosen == execute:
                self.toggle()
        elif chosen == reset:
            self.start.setCurrentIndex(0)

    def lock(self, busy):
        for widget in (*self.tab.edit_widgets, self.start, self.mode):
            widget.setEnabled(not busy)
        self.tab.setAcceptDrops(not busy)
        draft = self.tab.current in self.tab.drafts.plans
        for widget in (self.tab.title, self.tab.team, self.tab.replace, self.tab.remove):
            widget.setEnabled(not busy and not draft)
        self.action.setEnabled(busy or not any(m.form for s in self.tab.axis.steps for m in s.moves))
        self.action.setText("■ 停止执行" if busy else ("▶ 试跑" if draft else "▶ 执行"))
        color = "#b44c3e" if busy else "#126ca2"
        self.action.setStyleSheet(f"QPushButton:enabled{{background:{color};color:white;font-weight:600}}")

    def toggle(self):
        from ok.ui.qt.tasks.tasks_page import start_task, stop_task, task_active
        from battle_task import CurrentBattleTask, Request
        if self.task:
            self.action.setEnabled(False)
            self.status.setText("正在停止…")
            stop_task(self.task)
            return
        tasks = getattr(getattr(self.tab, "executor", None), "onetime_tasks", [])
        task = next((t for t in tasks if isinstance(t, CurrentBattleTask)), None)
        if task is None or any(t.enabled or t.running or task_active(t) for t in tasks):
            self.status.setText("任务未就绪或其他任务正在运行，请先停止其他任务")
            return
        try:
            turns = tuple(compile_axis(self.tab.axis, self.tab.library.overrides))
        except ValueError as e:
            self.status.setText(str(e))
            return
        if not self.settings.value("skip", False, bool) and not self.notice(True):
            return
        self.row = self.first = self.start.currentIndex()
        if any(m.target for r in turns[self.first:] for m in r.step.moves):
            if QMessageBox.question(self, "指定目标", "将忽略指定目标，仍要执行吗？") != QMessageBox.Yes:
                return
        self.task = task
        self.events = SimpleQueue()
        task.request = Request(self.tab.current, turns, self.first, self.tab.library.partners.copy(),
                               self.mode.currentIndex() == 0, self.events)
        self.lock(True)
        self.started = monotonic()
        self.waiting = None
        self.message = "正在检查战斗环境"
        self.history = [f"{self.tab.current} · {self.mode.currentText()} · {self.start.currentText()}"]
        self.details.show()
        self.progress.setRange(0, len(turns) - self.first)
        self.progress.setValue(0)
        self.tab.tabs.setCurrentIndex(0)
        self.tab.steps.failed = None
        self.tab.steps.completed.clear()
        self.mark()
        try:
            start_task(task, self)
        except Exception as exc:
            self.finish("error", str(exc))
            return
        self.timer.start(150)
        self.poll()

    def poll(self):
        from ok.ui.qt.tasks.tasks_page import task_active
        table = self.tab.steps
        while not self.events.empty():
            state, self.row, self.message, slot, waiting = self.events.get_nowait()
            if state != "running":
                self.finish(state, self.message)
                return
            self.history.append(f"第 {self.row+1} 行 · {self.message}")
            self.waiting = monotonic() if waiting else None
            table.completed = set(range(self.first, self.row))
            table.active = (self.row, slot)
            self.mark()
            table.scrollToItem(table.item(self.row, 0))
            self.progress.setValue(self.row-self.first)
        elapsed = int(monotonic() - self.started)
        if elapsed >= 1 and not self.task.running and not task_active(self.task) and not self.task.paused:
            self.finish("stop", "任务已停止或未能启动，请检查日志")
            return
        msg = self.message
        if self.waiting:
            msg += f" {int(monotonic()-self.waiting)} / {ACTION_TIMEOUT} 秒"
        self.status.setText(f"第 {self.row+1}/{table.rowCount()} 行 · {elapsed//60:02}:{elapsed%60:02} · {msg}")

    def finish(self, state, message):
        self.timer.stop()
        self.task.request = None
        self.task = None
        table = self.tab.steps
        table.active = None
        if state == "done":
            table.completed = set(range(self.first, table.rowCount()))
            self.progress.setValue(self.progress.maximum())
        if state == "error":
            table.failed = self.row
        self.lock(False)
        self.start.setCurrentIndex(0 if state in ("done", "ended") else self.row)
        self.mark()
        result = {"done": "完成", "ended": "战斗结束", "stop": "停止", "error": "执行中止"}[state]
        text = f"{result} · 第 {self.row+1} 行 · {int(monotonic()-self.started)} 秒 · {message}"
        self.status.setText(text)
        self.history.append(text)

    def show_details(self):
        box = QMessageBox(self)
        box.setWindowTitle("执行详情")
        box.setTextFormat(Qt.PlainText)
        box.setText(self.history[0] + "\n" + self.status.text())
        box.setDetailedText("\n".join(self.history))
        box.exec()
