"""在普通扭蛋中查找每日免费单抽。"""

import numpy as np

from daily_stamina import BattleTask
from title_entry import LotteryMixin


class DailyDrawTask(LotteryMixin, BattleTask):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "检查每日免费1抽"
        self.description = "从主页进入普通扭蛋，从左到右检查，只抽一次免费的单抽。"

    def entrance(self):
        return next((b for b in self.read(0, 615, 450, 710) if b.name == "扭蛋"), None)

    def in_lottery(self):
        return self.text_at(40, 665, 185, 710) == "普通扭蛋"

    def free_single(self):
        # 双按钮布局的左侧和单按钮布局的中央，免费标记和次数必须在同一列。
        for x in (808, 944):
            if (self.text_at(x - 108, 399, x + 108, 428) == "每日1次免费"
                    and self.text_at(x - 100, 441, x + 100, 490) == "抽取1次"
                    and self.text_at(x - 100, 365, x + 100, 399) == "还有1次免费"):
                return x

    def card(self):
        return self.viewport.crop(self.frame, 548, 580, 730, 634).astype(float)

    def result(self):
        if self.text_at(1080, 30, 1250, 100) == "SKIP":
            self.tap(1166, 65)
            self.sleep(1)
            return False
        return self.handle_login_lottery(skip=True) == "result"

    def run_task(self):
        self.require(self.on_home, "未识别到主页")
        button = self.require(self.entrance, "未找到扭蛋入口")
        self.precise_click(button.x + button.width // 2, button.y + button.height // 2)
        self.require(self.in_lottery, "未进入普通扭蛋", 30)
        for index in range(1, 41):
            self.log_info(f"检查普通扭蛋第 {index} 个卡池")
            if x := self.free_single():
                self.tap(x, 440)
                state = self.wait_for_screen(lambda: self.handle_login_lottery(1),
                                             time_out=12, settle_time=0)
                if not state:
                    raise RuntimeError("未识别单抽确认框，不重复点击")
                if state == "confirmed":
                    if not self.wait_for_screen(self.result, time_out=90, settle_time=0):
                        raise RuntimeError("未识别扭蛋结果，不重复抽取")
                    self.log_info("每日免费单抽已完成")
                else:
                    self.log_info("无法确认免费单抽，已取消")
                self.require(self.in_lottery, "未返回普通扭蛋", 30)
                break

            # 当前卡片固定在中间。点击右邻卡片后，末尾的选中缩略图不再变化。
            before = self.card()
            self.tap(866, 601)
            self.sleep(0.85)
            self.require(self.in_lottery, "未识别普通扭蛋")
            if np.mean(np.abs(self.card() - before)) < 8:
                self.log_info("未找到可用的每日免费单抽")
                break
        else:
            self.log_info("达到卡池检查上限，结束检查")
        self.tap(52, 52)
        self.require(self.on_home, "未返回主页", 30)

