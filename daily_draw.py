"""在普通扭蛋中查找每日免费单抽和十连。"""

import re

import numpy as np

from daily_stamina import BattleTask
from title_entry import LotteryMixin


class DailyDrawTask(LotteryMixin, BattleTask):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "每日免费抽卡"
        self.description = "从主页进入普通扭蛋，从左到右检查，抽取各卡池可用的免费单抽和十连。"

    def entrance(self):
        return next((b for b in self.read(0, 615, 450, 710) if b.name == "扭蛋"), None)

    def in_lottery(self):
        return self.text_at(40, 665, 185, 710) == "普通扭蛋"

    def free_draw(self, attempted):
        # 双按钮的左右列和单按钮的中央列，三行信息必须来自同一列。
        for x in (808, 1080, 944):
            if self.text_at(x - 108, 399, x + 108, 428) not in ("每日1次免费", "免费"):
                continue
            if self.text_at(x - 100, 365, x + 100, 399) != "还有1次免费":
                continue
            button = self.text_at(x - 100, 441, x + 100, 490)
            for count in (1, 10):
                if (x, count) not in attempted and button == f"抽取{count}次":
                    return x, count

    def confirm_draw(self, pending):
        labels = self.lottery_labels
        prompt = "".join(labels(325, 165, 955, 225))
        cancel = labels(315, 490, 630, 600)
        if cancel != ["取消"] or "扭蛋" not in prompt:
            return None
        confirm = labels(650, 490, 955, 600)
        choices = [f"{pending}连抽", f"抽取{pending}次"]
        if pending == 1:
            choices.append("单抽")
        if (re.fullmatch(rf"是否使用0个晶石购买0GP[，,]并进行{pending}次扭蛋[？?]?", prompt)
                and len(confirm) == 1 and confirm[0] in choices):
            self.log_info(f"确认 0 晶石、0 GP，免费抽取 {pending} 次")
            self.tap(800, 548)
            return "confirmed"
        self.tap(480, 548)
        return "cancelled"

    def card(self):
        return self.viewport.crop(self.frame, 548, 580, 730, 634).astype(float)

    def result(self):
        if self.text_at(1080, 30, 1250, 100) == "SKIP":
            self.tap(1166, 65)
            self.sleep(1)
            return False
        title = self.lottery_labels(50, 5, 250, 86)
        if "扭蛋结果" in title:
            return self.dismiss_lottery_result(title)
        # 部分角色演出没有 SKIP，确认免费抽取后才会进入这里。
        if not self.in_lottery():
            self.tap(640, 360)
            self.sleep(1)
        return False

    def run_task(self):
        self.require(self.on_home, "未识别到主页")
        button = self.require(self.entrance, "未找到扭蛋入口")
        self.precise_click(button.x + button.width // 2, button.y + button.height // 2)
        self.require(self.in_lottery, "未进入普通扭蛋", 30)
        index = 1
        while True:
            # 同一池内避免重复点击已取消或尚未刷新的按钮。
            attempted = set()
            self.log_info(f"检查普通扭蛋第 {index} 个卡池")
            while draw := self.free_draw(attempted):
                x, count = draw
                attempted.add((x, count))
                self.tap(x, 440)
                state = self.wait_for_screen(lambda: self.confirm_draw(count),
                                             time_out=12, settle_time=0)
                if not state:
                    raise RuntimeError("未识别抽卡确认框，不重复点击")
                if state == "confirmed":
                    if not self.wait_for_screen(self.result, time_out=90, settle_time=0):
                        raise RuntimeError("未识别扭蛋结果，不重复抽取")
                    self.log_info(f"每日免费抽取 {count} 次已完成")
                else:
                    self.log_info("无法确认免费抽卡，已取消")
                self.require(self.in_lottery, "未返回普通扭蛋", 30)

            before = self.card()
            for attempt in (1, 2):
                self.tap(866, 601)
                self.sleep(0.85)
                self.require(self.in_lottery, "未识别普通扭蛋")
                diff = np.mean(np.abs(self.card() - before))
                self.log_info(f"第 {attempt} 次切换卡池，缩略图差异 {diff:.2f}")
                if diff >= 8:
                    index += 1
                    break
            else:
                self.log_info("连续两次切换无变化，已检查到最后一个卡池")
                break
        self.tap(52, 52)
        self.require(self.on_home, "未返回主页", 30)

