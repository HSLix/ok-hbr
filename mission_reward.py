"""主页任务奖励，坐标以 1280×720 为基准。"""

import cv2

from reward import RewardTask, highlighted, region


# 标签中心、提示点中心、提示点半径。每月任务是右上角的独立入口。
DAILY = "日常任务"
MONTHLY = "每月任务"
TABS = {
    DAILY: ((136, 143), (226, 129, 5)),
    "每周任务": ((336, 143), (427, 129, 5)),
    "限时": ((1144, 143), (1233, 129, 5)),
    MONTHLY: ((1176, 51), (1254, 34, 10)),
}
HOME_DOT = (424, 614, 10)
ENTRY_TIMEOUT = 60


def has_dot(frame, x, y, radius):
    # 高饱和粉色圆心，排除选中标签的浅粉色高亮和周围背景。
    patch = region(frame, x-radius, y-radius, x+radius, y+radius)
    return cv2.inRange(patch, (125, 0, 215), (210, 85, 255)).mean() > 255 * 0.55


class MissionRewardTask(RewardTask):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "领取任务奖励"
        self.description = "从主页进入任务，按提示点领取日常、每周、限时和每月奖励。"

    def mission_page(self):
        return (self.text_at(90, 10, 180, 53) == "任务"
                and DAILY in self.text_at(40, 118, 236, 167))

    def selected(self, name):
        if name == MONTHLY:
            return MONTHLY in self.text_at(88, 10, 245, 55)
        x, y = TABS[name][0]
        return highlighted(self.frame, x-66, y) and self.mission_page()

    def claim_ready(self, name):
        return (self.selected(name) and highlighted(self.frame, 1020, 630)
                and "一键领取" in self.text_at(950, 592, 1260, 680))

    def claim(self, name):
        self.require(lambda: self.claim_ready(name), f"{name}未找到可用的一键领取按钮")
        self.tap(1100, 633)
        ok = self.require(self.reward_ok, f"{name}未确认领取成功", timeout=45)
        self.precise_click(ok.x + ok.width//2, ok.y + ok.height//2)
        self.sleep(0.8)
        self.require(lambda: self.selected(name) and not self.reward_ok(), f"未返回{name}")
        self.log_info(f"已领取{name}奖励")

    def run_task(self):
        self.require(self.on_home, "未识别到主页，未操作")
        if not (has_dot(self.frame, *HOME_DOT) or has_dot(self.frame, 430, 606, 5)):
            self.log_info("主页任务无提示点，跳过领取")
            return
        self.tap(393, 645)
        self.require(self.mission_page, "等待进入任务页超时", timeout=ENTRY_TIMEOUT)
        for name, (center, dot) in TABS.items():
            if not has_dot(self.frame, *dot):
                continue
            if name != DAILY or not self.selected(DAILY):
                self.tap(*center)
            self.claim(name)
            if name == MONTHLY:
                self.tap(52, 50)
                self.require(self.mission_page, "未从每月任务返回任务列表")
        self.tap(52, 50)
        self.require(self.on_home, "领取任务奖励后未返回主页")
