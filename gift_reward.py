"""领取一批礼物，检查礼物箱底部的剩余时间。"""

import re
from time import monotonic

import numpy as np

from viewport import Viewport

from reward import RewardTask, highlighted, region

GIFT_EXPIRY = "礼物最早过期"


def scrollbar(frame):
    # 1280×720 下滑块宽约 8 像素，轨道从 y=140 到 580。
    scale = Viewport.from_frame(frame).scale
    strip = region(frame, 1214, 137, 1218, 584)
    rows = np.flatnonzero(strip.mean(axis=(1, 2)) > 115)
    if len(rows) >= 4 * scale:
        return 137 + rows[0] / scale, 137 + rows[-1] / scale


def bottom_time(boxes):
    # OCR 有时把“还剩”和数字分开，按最下行的纵坐标合并。
    if not boxes:
        return
    last = max(boxes, key=lambda b: b.y + b.height/2)
    row = [b for b in boxes if abs(b.y + b.height/2 - last.y - last.height/2) < last.height]
    text = "".join("".join(b.name for b in sorted(row, key=lambda b: b.x)).split())
    match = re.search(r"还剩(?:\d+(?:天|小时|分钟?|秒))+", text)
    if match:
        return match.group()


class GiftRewardTask(RewardTask):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "领取礼物"
        self.description = "一键领取一批礼物，查看礼物箱最下方的剩余时间。"

    def gift_page(self):
        return ("礼物箱" in self.text_at(92, 12, 212, 56)
                and "一键领取" in self.text_at(969, 590, 1256, 680))

    def confirm_dialog(self):
        title = self.text_at(400, 98, 880, 165)
        return ("统一领取" in title and "礼物" in title
                and self.text_at(655, 554, 954, 658) == "领取")

    def open_claim_dialog(self):
        self.tap(1100, 633)
        retry_at = monotonic() + 2
        retries = 0

        def confirmed():
            nonlocal retry_at, retries
            if self.confirm_dialog():
                return True
            if (retries < 3 and monotonic() >= retry_at
                    and self.gift_page() and highlighted(self.frame, 1020, 633)):
                retries += 1
                self.log_info(f"仍在礼物箱，重试一键领取（{retries}/3）")
                self.tap(1100, 633)
                retry_at = monotonic() + 2
            return False

        self.require(confirmed, "未识别到统一领取礼物确认框")

    def check_expiry(self):
        thumb = scrollbar(self.frame)
        for _ in range(2):
            if not thumb or thumb[1] >= 575:
                break
            if not self.drag_vertical(1216, sum(thumb)/2, 590):
                self.log_info("鼠标已移动，跳过礼物过期时间检查")
                return
            self.sleep(0.6)
            self.require(self.gift_page, "滚动后未识别到礼物箱", timeout=6)
            thumb = self.require(lambda: scrollbar(self.frame), "滚动后未找到礼物箱滑块", timeout=4)
        if thumb and thumb[1] < 575:
            raise RuntimeError("礼物箱未滚动到底部，无法确认过期时间")
        remaining = bottom_time(self.read(504, 137, 730, 583))
        if not remaining:
            message = self.text_at(260, 245, 1020, 465)
            remaining = "无剩余礼物" if re.search(r"(没有|暂无|无可).*礼物|礼物箱为空", message) else "未识别到剩余时间"
        self.info_set(GIFT_EXPIRY, remaining)
        self.log_info(f"{GIFT_EXPIRY}：{remaining}")

    def run_task(self):
        self.require(self.on_home, "未识别到主页，未操作")
        self.tap(290, 645)
        self.require(self.gift_page, "等待进入礼物箱超时", timeout=60)
        if highlighted(self.frame, 1020, 633):
            self.open_claim_dialog()
            self.tap(800, 605)
            ok = self.require(self.reward_ok, "未确认礼物领取成功", timeout=120)
            self.precise_click(ok.x + ok.width//2, ok.y + ok.height//2)
            self.sleep(0.8)
            self.require(self.gift_page, "领取后未返回礼物箱")
            self.log_info("已一键领取一批礼物")
        else:
            self.log_info("一键领取未亮起，直接检查剩余时间")
        self.check_expiry()
        self.tap(52, 50)
        self.require(self.on_home, "领取礼物后未返回主页")
