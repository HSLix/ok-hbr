"""炽天使遭遇战演习。"""

from daily_stamina import BattleTask


class EncounterTask(BattleTask):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "遭遇战（跳过）"
        self.description = "使用当前难度，每轮最多消耗 10 张遭遇战入场券，用完返回主页。"

    def battle_menu(self):
        return "遭遇战" in self.text_at(745, 195, 943, 274)

    def open_encounter(self):
        self.require(self.on_home, "未识别到主页，未操作")
        self.tap(995, 640)
        self.require(self.battle_menu, "战斗菜单中未找到炽天使遭遇战")
        self.tap(850, 245)

    def tickets(self):
        if ("遭遇战演习" in self.text_at(104, 15, 367, 55)
                and self.text_at(1105, 593, 1252, 649) == "开始演习"):
            count = self.text_at(1100, 32, 1182, 72)
            if count.isdecimal():
                return count  # 保留字符串，使零张也能通过等待条件。

    def ticket_dialog(self, count):
        return (self.text_at(570, 284, 711, 319) == "遭遇战入场券"
                and self.text_at(1180, 30, 1255, 75) == str(count)
                and self.text_at(740, 553, 906, 631) == "OK")

    def start_exercise(self, count):
        self.tap(1175, 618)
        self.require(lambda: self.ticket_dialog(count), "未确认遭遇战入场券余额")
        self.tap(915, 350)
        cost = min(count, 10)
        self.require(lambda: self.ticket_dialog(count)
                     and self.text_at(714, 326, 811, 373) == str(cost),
                     "未确认最大消耗票数，停止操作")
        self.log_info(f"剩余 {count} 张遭遇战入场券，本轮使用 {cost} 张")
        self.send_key("enter", down_time=0.12)
        return cost

    def result_screen(self, expected):
        if self.tickets() == str(expected):
            return "演习页"
        if (self.text_at(545, 626, 737, 695) == "跳过"
                and "自动编队" in self.text_at(560, 116, 734, 164)):
            return "跳过"
        if ("获得了以下奖励" in self.text_at(498, 47, 785, 103)
                and self.text_at(540, 573, 742, 649) == "OK"):
            return "奖励"

    def finish_exercise(self, expected):
        handled = set()
        while True:
            def next_screen():
                screen = self.result_screen(expected)
                if screen not in handled:
                    return screen

            screen = self.require(next_screen, f"未识别到跳过、奖励或余额为 {expected} 的演习页", 60)
            if screen == "演习页":
                return
            handled.add(screen)
            self.tap(640, 660 if screen == "跳过" else 612)

    def run_task(self):
        self.open_encounter()
        count = int(self.require(self.tickets, "未识别到演习页和剩余入场券", 60))
        while count:
            count -= self.start_exercise(count)
            self.finish_exercise(count)
        self.log_info("遭遇战入场券已用完，返回主页")
        self.tap(52, 50)
        self.require(self.on_home, "未返回主页", 60)
