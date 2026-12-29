"""炽天使遭遇战演习。"""

from time import monotonic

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
        self.tap(1046, 640)
        self.require(self.battle_menu, "战斗菜单中未找到炽天使遭遇战")
        if "统计中" in self.text_at(945, 225, 1155, 267):
            self.log_info("遭遇战统计中，跳过演习")
            self.tap(52, 50)
            self.require(self.on_home, "未返回主页")
            return False
        self.tap(850, 245)
        return True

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

    def selected_tickets(self, count, amount=None):
        if amount is None:
            amount = min(count, 10)
        return (self.ticket_dialog(count)
                and self.text_at(714, 326, 811, 373) == str(amount))

    def start_exercise(self, count):
        self.tap(1175, 618)
        self.require(lambda: self.ticket_dialog(count), "未确认遭遇战入场券余额")
        cost = min(count, 10)
        if cost == 10:
            self.tap(915, 350)
        else:
            # 最大值固定为 10，余票不足时从 1 逐张增加。
            self.tap(614, 350)
            for amount in range(1, cost):
                self.require(lambda: self.selected_tickets(count, amount),
                             f"未确认当前消耗量为 {amount} 张")
                self.tap(843, 350)
        self.require(lambda: self.selected_tickets(count),
                     "未确认最大消耗票数，停止操作")
        self.log_info(f"剩余 {count} 张遭遇战入场券，本轮使用 {cost} 张")
        self.tap(823, 595)
        return cost

    def result_screen(self, expected):
        if ("跳过战斗" in self.text_at(480, 150, 800, 207)
                and self.text_at(760, 535, 890, 600) == "OK"):
            return "确认跳过"
        if self.tickets() == str(expected):
            return "演习页"
        if (self.text_at(545, 626, 737, 695) == "跳过"
                and "自动编队" in self.text_at(560, 116, 734, 164)):
            return "跳过"
        if ("获得了以下奖励" in self.text_at(498, 47, 785, 103)
                and self.text_at(540, 573, 742, 649) == "OK"):
            return "奖励"

    def finish_exercise(self, count, expected):
        buttons = {"入场确认": (823, 595), "跳过": (640, 660),
                   "确认跳过": (823, 568), "奖励": (640, 612)}
        attempts = dict.fromkeys(buttons, 0)
        attempts["入场确认"] = 1
        retry_after = monotonic() + 5
        while True:
            def next_screen():
                screen = self.result_screen(expected)
                if screen == "演习页":
                    return screen
                if (not screen and not attempts["跳过"] and not attempts["确认跳过"] and not attempts["奖励"]
                        and attempts["入场确认"] < 3 and monotonic() >= retry_after
                        and self.selected_tickets(count)):
                    return "入场确认"
                if not screen or (screen != "奖励" and attempts["奖励"]):
                    return None
                # 首次出现立即处理，重试前留出加载时间并重新核对页面。
                if attempts[screen] < 3 and (not attempts[screen] or monotonic() >= retry_after):
                    return screen

            screen = self.require(next_screen, f"未识别到跳过、奖励或余额为 {expected} 的演习页", 60)
            if screen == "演习页":
                self.log_info(f"演习结束，已核实剩余 {expected} 张入场券")
                return
            attempts[screen] += 1
            self.log_info(f"遭遇战点击{screen}（第 {attempts[screen]} 次），预计余票 {expected}")
            self.tap(*buttons[screen])
            retry_after = monotonic() + 5

    def run_task(self):
        if not self.open_encounter():
            return
        count = int(self.require(self.tickets, "未识别到演习页和剩余入场券", 60))
        while count:
            expected = count - self.start_exercise(count)
            self.finish_exercise(count, expected)
            count = expected
        self.log_info("遭遇战入场券已用完，返回主页")
        self.tap(52, 50)
        self.require(self.on_home, "未返回主页", 60)
