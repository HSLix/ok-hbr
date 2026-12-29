"""从战斗菜单汇总活动截止时间和奖章进度。"""

import re
from datetime import datetime

from app_notifications import LOTTERY_RESULT, REMINDER_TITLE
from daily_stamina import BattleTask, normalize
from gift_reward import GIFT_EXPIRY
from reward import region


# 1280 × 720 下各卡片右侧信息区的上边界，按通知顺序排列。
EVENTS = (("炽天使遭遇战演习", 210), ("恒星扫荡战", 488), ("高分挑战", 349))


def event_status(text):
    text = normalize(text).replace("：", ":").replace("／", "/").replace("，", ",")
    match = re.search(r"(\d{4}/\d{2}/\d{2})(\d{2}:\d{2})", text)
    if "统计中" in text:
        status = "统计中"
        progress = text.split("统计中", 1)[1]
    elif not match:
        if "截止" in text or re.search(r"\d{4}/\d{1,2}/|\d{2}:\d{2}", text):
            return "截止时间识别失败"
        return "当前未开启"
    else:
        deadline = " ".join(match.groups())
        try:
            datetime.strptime(deadline, "%Y/%m/%d %H:%M")
        except ValueError:
            return "截止时间识别失败"
        status = f"{deadline} 截止"
        progress = text[match.end():]
    medals = re.search(r"(\d+)/(\d+)", progress.replace(",", ""))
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
            "打开战斗菜单，有粉点时领取异时层入场券，检查三项活动的截止时间和奖章进度后返回主页。"
            "开启系统通知后，检查结果会保留在本机的 Windows 通知中心。查看后，点击「已查看」即可关闭提醒。"
        )

    def battle_menu(self):
        return "奖章兑换所" in self.text_at(820, 82, 1140, 125)

    def ticket_available(self):
        # 只取普通异时层入口右上角的粉点中心，避开白边和紫色背景。
        b, g, r = region(self.frame, 491, 522, 501, 532).mean(axis=(0, 1))
        return r > 200 and r - g > 120 and b - g > 65

    def ticket_popup(self):
        return "入场券" in self.text_at(490, 393, 790, 440)

    def collect_ticket(self):
        self.tap(225, 578)
        self.require(self.ticket_popup, "未识别到异时层入场券领取提示", timeout=20)
        self.tap(640, 500)
        self.require(lambda: not self.ticket_popup() and
                     "高级奖章兑换所" in self.text_at(920, 20, 1150, 66),
                     "异时层领取提示未关闭")
        self.tap(52, 50)
        self.require(self.battle_menu, "领取异时层入场券后未返回战斗菜单")

    def run_task(self):
        self.require(self.on_home, "未识别到主页，未操作")
        self.tap(1046, 640)
        self.require(self.battle_menu, "未识别到战斗菜单")
        if self.ticket_available():
            self.collect_ticket()
        lines = []
        for name, top in EVENTS:
            boxes = self.read(945, top, 1155, top + 86)
            status = event_status("".join(box.name for box in boxes))
            self.info_set(name, status)
            lines.append(f"{name}：{status}")
        if remaining := self.info.get(GIFT_EXPIRY):
            lines.append(f"{GIFT_EXPIRY}：{remaining}")
        if image := self.info.get(LOTTERY_RESULT):
            lines.append(f"{LOTTERY_RESULT}：{image}")
        summary = "\n".join(lines)
        self.log_info(summary)
        self.notification(summary, title=REMINDER_TITLE, tray=True)
        self.tap(52, 50)
        self.require(self.on_home, "检查活动截止后未返回主页")
