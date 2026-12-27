"""从战斗菜单汇总活动截止时间和奖章进度。"""

import re
from datetime import datetime

from app_notifications import REMINDER_TITLE
from daily_stamina import BattleTask, normalize
from gift_reward import GIFT_EXPIRY


# 1280 × 720 下各卡片右侧信息区的上边界，按通知顺序排列。
EVENTS = (("炽天使遭遇战演习", 210), ("恒星扫荡战", 488), ("高分挑战", 349))


def event_status(text):
    text = normalize(text).replace("：", ":").replace("／", "/").replace("，", ",")
    match = re.search(r"(\d{4}/\d{2}/\d{2})(\d{2}:\d{2})", text)
    if not match:
        if "截止" in text or re.search(r"\d{4}/\d{1,2}/|\d{2}:\d{2}", text):
            return "截止时间识别失败"
        return "当前未开启"
    deadline = " ".join(match.groups())
    try:
        datetime.strptime(deadline, "%Y/%m/%d %H:%M")
    except ValueError:
        return "截止时间识别失败"

    status = f"{deadline} 截止"
    # 仅在日期之后查找进度，避免把年月日当成奖章数量。
    medals = re.search(r"(\d+)/(\d+)", text[match.end():].replace(",", ""))
    if medals:
        earned, total = map(int, medals.groups())
        if earned <= total and total > 0:
            status += f"，奖章 {earned:,}/{total:,}"
    return status


class EventDeadlineTask(BattleTask):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "检查活动截止"
        self.description = (
            "从主页打开战斗菜单，检查三项活动的截止时间和奖章进度后返回主页。"
            "开启系统通知后，检查结果会保留在本机的 Windows 通知中心。查看后，点击「已查看」即可关闭提醒。"
        )

    def battle_menu(self):
        return "奖章兑换所" in self.text_at(820, 82, 1140, 125)

    def run_task(self):
        self.require(self.on_home, "未识别到主页，未操作")
        self.tap(995, 640)
        self.require(self.battle_menu, "未识别到战斗菜单")
        lines = []
        for name, top in EVENTS:
            boxes = self.read(945, top, 1155, top + 86)
            status = event_status("".join(box.name for box in boxes))
            self.info_set(name, status)
            lines.append(f"{name}：{status}")
        if remaining := self.info.get(GIFT_EXPIRY):
            lines.append(f"{GIFT_EXPIRY}：{remaining}")
        summary = "\n".join(lines)
        self.log_info(summary)
        self.notification(summary, title=REMINDER_TITLE, tray=True)
        self.tap(52, 50)
        self.require(self.on_home, "检查活动截止后未返回主页")
