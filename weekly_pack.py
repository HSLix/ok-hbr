"""仅在主页出现免费礼包提示时领取每周免费礼包。"""

from daily_stamina import BattleTask


class WeeklyPackTask(BattleTask):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "自动领取每周免费礼包"
        self.description = "检测主页右上角的免费礼包提示，只领取标价免费的每周免费礼包。"

    def shop(self):
        return (self.text_at(578, 60, 700, 105) == "购买"
                and self.text_at(425, 107, 550, 150) == "礼包")

    def free_card(self):
        # 只检查同一张卡片，避免将顶部免费晶石余额误认为价格。
        for dx in (0, 267, 534, 801):
            if (self.text_at(125 + dx, 406, 345 + dx, 450) == "每周免费礼包"
                    and self.text_at(132 + dx, 455, 332 + dx, 484) == "免费"
                    and "剩余1次" in self.text_at(127 + dx, 485, 342 + dx, 511)
                    and self.text_at(144 + dx, 521, 320 + dx, 563) == "进行购买"):
                return 234 + dx

    def confirmation(self):
        return (self.text_at(560, 31, 719, 75) == "确认购买"
                and self.text_at(452, 76, 830, 124).rstrip("？?") == "要购买每周免费礼包吗"
                and self.text_at(690, 576, 918, 638) == "进行购买")

    def purchased(self):
        return ("感谢购买" in self.text_at(540, 283, 740, 346)
                and self.text_at(560, 515, 720, 584) == "OK")

    def run_task(self):
        self.require(self.on_home, "未识别到主页")
        if "免费礼包" not in self.text_at(1025, 70, 1155, 110):
            self.log_info("无免费礼包提示，跳过")
            return
        self.tap(1134, 46)
        self.require(self.shop, "未进入礼包商店", 30)
        x = self.wait_for_screen(self.free_card, time_out=5, settle_time=0.3)
        if x:
            self.tap(x, 542)
            self.require(self.confirmation, "未确认每周免费礼包，停止购买")
            self.tap(802, 606)
            self.require(self.purchased, "未确认购买结果，不重复购买", 30)
            self.log_info("已领取每周免费礼包，部分道具需从礼物箱领取")
            self.tap(640, 550)
        else:
            self.log_info("未找到可领取的每周免费礼包，跳过")
        self.require(self.shop, "未返回礼包商店", 30)
        self.tap(1156, 72)
        self.require(self.on_home, "未返回主页", 30)
