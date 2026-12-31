"""日常与刷取入口，共用原任务页的任务实例和配置。"""
import sys

from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import QBoxLayout, QHBoxLayout, QScrollArea, QVBoxLayout, QWidget

from ok.ui.qt.kit.buttons import Button
from ok.ui.qt.kit.cards import Card
from ok.ui.qt.kit.icons import icon
from ok.ui.qt.kit.labels import Label
from ok.ui.qt.kit.theme import theme
from ok.ui.qt.kit.switch import Switch
from ok.ui.qt.tasks.tasks_page import KIND_ALL, start_task, stop_task, task_active


def heading(title, symbol, color, small=False):
    row = QHBoxLayout()
    row.setSpacing(10)
    badge = Label()
    size = 28 if small else 38
    badge.setFixedSize(size, size)
    badge.setAlignment(Qt.AlignCenter)
    badge.setStyleSheet(f"background: {color[0]}; border-radius: {size // 4}px;")
    pixels = 17 if small else 23
    badge.setPixmap(icon(symbol, color[1]).pixmap(pixels, pixels))
    row.addWidget(badge)
    row.addWidget(Label(title, "subtitle" if small else "title"), 1)
    return row


BLUE = ("#dceeff", "#0961ad")
PURPLE = ("#ece5ff", "#6336be")
GOLD = ("#fff0d3", "#995400")
GREEN = ("#d8f5ed", "#08735a")
ROSE = ("#ffe3e9", "#b03155")


class TaskTab(QScrollArea):
    add_after_default_tabs = False

    def __init__(self):
        super().__init__()
        self.setObjectName(type(self).__name__)
        self.setWidgetResizable(True)
        self.setFrameShape(QScrollArea.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        body = QWidget()
        self.setWidget(body)
        body.setObjectName("scrollContents")
        outer = QHBoxLayout(body)
        outer.setContentsMargins(0, 0, 0, 0)
        panel = QWidget()
        panel.setMaximumWidth(1240)
        outer.addStretch()
        outer.addWidget(panel, 100)
        outer.addStretch()
        self.pairs = []
        self.content = QVBoxLayout(panel)
        self.content.setContentsMargins(20, 16, 20, 16)
        self.content.setSpacing(12)
        self.content.addWidget(Label(self.name, "display"))
        self.actions = []
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        theme.install(self)

    def pair(self, left, right):
        layout = QBoxLayout(self.direction())
        layout.setSpacing(16)
        layout.addWidget(left, 1)
        layout.addWidget(right, 1)
        self.content.addLayout(layout)
        self.pairs.append(layout)

    def direction(self):
        return QBoxLayout.LeftToRight if self.viewport().width() >= 740 else QBoxLayout.TopToBottom

    def resizeEvent(self, event):
        super().resizeEvent(event)
        for layout in self.pairs:
            layout.setDirection(self.direction())

    def showEvent(self, event):
        super().showEvent(event)
        if not self.actions:
            self.tasks = {type(t).__name__: t for t in self.executor.onetime_tasks}
            self.build()
            self.content.addStretch()
        self.refresh()
        self.timer.start(500)

    def hideEvent(self, event):
        self.timer.stop()
        super().hideEvent(event)

    def configure(self, task):
        window = self.window()
        page = window.tasks_page
        page.set_filter(KIND_ALL)
        page.select_task(task)
        window.switch_to(page)

    def launch_card(self, task, title, action, summary, symbol, color, settings=True, metrics=()):
        card = Card()
        layout = QVBoxLayout(card)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(10)
        layout.addLayout(heading(title, symbol, color))
        if metrics:
            values = []
            columns = QBoxLayout(self.direction())
            self.pairs.append(columns)
            for index, name in enumerate(metrics):
                if index % 2 == 0:
                    pair = QHBoxLayout()
                    columns.addLayout(pair, 1)
                field = QVBoxLayout()
                field.setSpacing(3)
                field.addWidget(Label(name, "secondary"))
                value = Label("", "title", word_wrap=True)
                field.addWidget(value)
                values.append(value)
                pair.addLayout(field, 1)
            layout.addSpacing(4)
            layout.addLayout(columns)
            layout.addSpacing(4)
        else:
            values = [Label("", "body", word_wrap=True)]
            layout.addWidget(values[0], 1)
        buttons = QHBoxLayout()
        run = Button(action, "play", "primary")
        if symbol == "layers":
            run.setStyleSheet("""
                Button[variant="primary"] { background: #6945c5; border-color: #6945c5; }
                Button[variant="primary"]:hover { background: #7b56d8; }
                Button[variant="primary"]:pressed { background: #5834ad; }
            """)
        run.clicked.connect(lambda: self.toggle_task(task))
        buttons.addWidget(run)
        if settings:
            edit = Button("配置", "gear")
            edit.clicked.connect(lambda: self.configure(task))
            buttons.addWidget(edit)
        buttons.addStretch()
        layout.addLayout(buttons)
        self.actions.append((task, run, action, values, summary))
        return card

    def toggle_task(self, task):
        if task_active(task):
            stop_task(task)
        else:
            start_task(task, self)
        self.refresh()

    def refresh(self):
        for task, run, action, values, summary in self.actions:
            active = task_active(task)
            text = "停止" if active else "继续" if task.enabled and task.paused else action
            if run.text() != text:
                run.setText(text)
                run.set_variant("danger" if active else "primary")
                run.set_icon("stop" if active else "play")
            result = summary(task.config)
            for label, value in zip(values, [result] if isinstance(result, str) else result, strict=True):
                if label.text() != value:
                    label.setText(value)

    def spiral_card(self):
        return self.launch_card(
            self.tasks["DreamSpiralTask"], "梦幻螺旋", "开始探索",
            lambda c: f"{c['层数']}    ·    {c['消耗源']}    ·    {c['刷取次数']} 次\nBoss 战斗    {c['Boss 战斗']}",
            "layers", PURPLE,
        )


class DailyTab(TaskTab):
    name = "日常首页"
    icon = "grid"

    def __init__(self):
        super().__init__()
        # 主窗口构造结束时会选中原任务页，命令行指定任务时保留原行为。
        if not any(arg in ("-t", "--task") or arg.startswith("--task=") for arg in sys.argv):
            QTimer.singleShot(0, self, self.open_home)

    def open_home(self):
        window = self.window()
        if getattr(window, "tasks_page", None) is not None and window.stack.currentWidget() is window.tasks_page:
            window.switch_to(self)

    def build(self):
        self.daily = self.tasks["DailyRoutineTask"]
        self.stamina = self.tasks["DailyStaminaTask"]
        self.switches = {}
        daily = self.launch_card(self.daily, "一键日常", "开始日常", self.summary, "calendar", BLUE, False)
        self.pair(daily, self.spiral_card())
        self.content.addSpacing(4)
        self.content.addWidget(Label("日常任务配置", "subtitle"))
        self.pair(
            self.group("游戏启动与结束", "power", BLUE, [
                ("初始化", "自动进入游戏"), ("关闭游戏", "完成后关闭游戏")]),
            self.group("每日福利", "heart", ROSE, [
                ("领取时之修炼场(挂机)奖励", "时之修炼场挂机奖励"),
                ("自动领取每周免费礼包", "每周免费礼包"), ("每日免费抽卡", "每日免费抽卡")]),
        )
        self.pair(
            self.group("体力消耗", "bolt", GOLD, [("日常体力消耗", "自动消耗体力")]),
            self.group("奖励与提醒", "bell", GREEN, [
                ("领取任务奖励", "领取任务奖励"), ("领取礼物", "领取礼物"),
                ("检查活动截止", "检查活动截止")]),
        )

    def group(self, title, symbol, color, steps):
        card = Card()
        rows = QVBoxLayout(card)
        rows.setContentsMargins(20, 16, 20, 16)
        rows.setSpacing(10)
        rows.addLayout(heading(title, symbol, color, small=True))
        for key, text in steps:
            row = QHBoxLayout()
            rows.addLayout(row)
            label = Label(text)
            label.setMinimumHeight(28)
            row.addWidget(label, 1)
            switch = Switch()
            switch.setAccessibleName(text)
            switch.clicked.connect(lambda checked, k=key: self.change_step(k, checked))
            self.switches[key] = switch
            row.addWidget(switch)
            if key == "日常体力消耗":
                self.stamina_text = Label("", "secondary", word_wrap=True)
                rows.addWidget(self.stamina_text)
                edit = Button("修改体力方案", "gear", "secondary", "small")
                edit.clicked.connect(lambda: self.configure(self.stamina))
                rows.addWidget(edit, 0, Qt.AlignLeft)
        rows.addStretch()
        return card

    def change_step(self, key, checked):
        self.daily.config[key] = checked
        page = self.window().tasks_page
        if page.selected_task is self.daily:
            page.detail.form.update_config()
        self.refresh()

    def summary(self, config):
        count = sum(bool(config[k]) for k in self.switches)
        stamina = self.stamina.config["消耗类型"] if config["日常体力消耗"] else "跳过"
        start = "自动进入游戏" if config["初始化"] else "请从游戏主页开始"
        return f"已启用 {count} / {len(self.switches)} 项 · 体力消耗 {stamina}\n{start}"

    def refresh(self):
        super().refresh()
        config = self.stamina.config
        mode = config["消耗类型"]
        if mode == "光球":
            retry = f"再战 {config['再次挑战次数']} 次 · {config['消耗源']}" if config.get("再次挑战") else "不再挑战"
            mode = f"{config.get('光球种类', mode)} · {config.get('难度', '')} · {retry}"
        self.stamina_text.setText(mode)
        for key, switch in self.switches.items():
            switch.setChecked(self.daily.config[key])
            switch.setEnabled(not self.daily.enabled)
        self.actions[0][1].setEnabled(task_active(self.daily) or any(s.isChecked() for s in self.switches.values()))


class FarmingTab(TaskTab):
    name = "刷取专题"
    icon = "layers"

    def build(self):
        self.content.addWidget(self.launch_card(
            self.tasks["DreamSpiralTask"], "梦幻螺旋", "开始探索",
            lambda c: (c["层数"], f"{c['刷取次数']} 次", c["消耗源"], c["Boss 战斗"]),
            "layers", PURPLE, metrics=("起始楼层", "刷取次数", "消耗资源", "Boss 战斗"),
        ))
        self.content.addSpacing(4)
        self.content.addWidget(Label("其他刷取", "subtitle"))
        encounter = self.tasks["EncounterTask"]
        self.pair(
            self.launch_card(
                self.tasks["RepeatOrbTask"], "重复刷取光球", "开始刷取",
                lambda c: f"{c['光球种类']}    ·    {c['难度']}\n{c['消耗源']}    ·    {c['刷取次数']} 次",
                "bolt", GOLD,
            ),
            self.launch_card(
                encounter, "遭遇战（跳过）", "开始跳过",
                lambda _: "使用当前难度，每轮最多消耗 10 张入场券。\n用完后返回主页。",
                "gamepad", ROSE, bool(encounter.default_config),
            ),
        )
        self.content.addWidget(self.launch_card(
            self.tasks["ArtsBattleTask"], "技术模拟战", "开始刷取",
            lambda c: f"{c.get('刷取模式', '31A 普通')} · {c.get('刷取次数', 1)} 次\n队伍选择：{c.get('队伍选择', '当前队伍')}",
            "gamepad", PURPLE,
        ))
