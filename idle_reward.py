"""主页沙漏及修炼奖励。"""

import re
import time
from statistics import median

import cv2
import numpy as np

from viewport import Viewport

from home import HomeTask


def hourglass_fill(frame):
    """返回粉色液面的相对高度。图标不匹配时返回 None。"""
    vp = Viewport.from_frame(frame)
    # 按游戏画面比例定位，统一到 184×184 的沙漏圆盘。
    icon = vp.crop(frame, 202 / 3, 546 / 3, 386 / 3, 730 / 3)
    if not icon.size:
        return None
    icon = cv2.resize(icon, (184, 184))
    white = np.min(icon, axis=2) > 185
    # 白色沙漏的上下横杠，防止主页按钮还在滑入时取错位置。
    if any(white[y-7:y+7, 68:116].mean() < 0.28 for y in (34, 149)):
        return None

    # 对称取样，避开白色图案和圆周。每条竖带的中点就是 50%。
    samples = np.concatenate([icon[32:152, 34:48], icon[32:152, 136:150]], axis=1)
    b, g, r = samples.astype(np.int16).transpose(2, 0, 1)
    pink = (r > 145) & (r - g > 35) & (b - g > 20)
    dark = (r < 145) & (b > g)
    if (pink | dark).mean() < 0.8:
        return None
    # 上下各留出 32 像素，因此只测量靠近五成的范围。
    if not pink.any():
        return 0.0
    if pink.all():
        return 1.0
    return float((32 + pink.sum(axis=0).mean()) / 184)


class IdleRewardTask(HomeTask):
    MIN_FILL = 0.5

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "领取时之修炼场(挂机)奖励"
        self.description = "在主页检查沙漏，粉色液面达到五成时领取修炼奖励。"

    def read_fill(self):
        levels = []
        for _ in range(5):
            self.sleep(0.2)
            frame = self.executor.next_frame(time_out=1)
            if frame is not None:
                frame = self.check_dialogs(frame)
                # 检查弹窗时可能刚刚调整了窗口，丢弃调整前的采样。
                if not Viewport.from_frame(frame).supported:
                    continue
                level = hourglass_fill(frame)
                if level is not None:
                    levels.append(level)
        if len(levels) < 3:
            raise RuntimeError("未稳定识别到主页沙漏")
        return median(levels)

    def end_button(self):
        if self.ui_ocr(x=0.18, y=0.075, to_x=0.8, to_y=0.212, match="胜利数", target_height=1080):
            return self.ui_ocr(x=0.36, y=0.8, to_x=0.64, to_y=0.94,
                            match="修炼结束", target_height=1080)

    def restart_button(self):
        if self.ui_ocr(x=0.22, y=0.34, to_x=0.78, to_y=0.6,
                    match=re.compile("相同设定.*自动刷图"), target_height=1080):
            return self.ui_ocr(x=0.51, y=0.7, to_x=0.75, to_y=0.84, match="OK", target_height=1080)

    def click_button(self, buttons):
        if not buttons or len(buttons) != 1:
            raise RuntimeError("未识别到唯一的修炼操作按钮")
        button = buttons[0]
        self.precise_click(button.x + button.width // 2, button.y + button.height // 2)

    def finish_results(self):
        # 队员升级信息可能连续出现。每次都先检查是否已到重新挂机的询问框。
        deadline = time.monotonic() + 45
        while time.monotonic() < deadline:
            if self.executor.next_frame(time_out=1) is None:
                continue
            self.check_dialogs()
            buttons = self.restart_button()
            if buttons:
                self.click_button(buttons)
                return
            if self.ui_ocr(x=0.01, y=0.012, to_x=0.25, to_y=0.11,
                        match="战斗奖励", target_height=1080):
                self.click(0.5, 0.5, name="继续战斗奖励", down_time=0.1)
                self.sleep(1.1)
            else:
                self.sleep(0.3)
        raise TimeoutError("未找到按相同设定重新刷图的确认框，请检查挂机状态")

    def run_task(self):
        if not self.wait_for_screen(self.on_home, time_out=15, settle_time=0.5):
            raise TimeoutError("未识别到主页，未操作")
        if self.read_fill() < self.MIN_FILL:
            self.log_info("沙漏未达五成，保持当前挂机")
            return
        self.tap(294 / 3, 638 / 3)
        self.click_button(self.wait_for_screen(self.end_button, time_out=10, settle_time=0.3))
        self.finish_results()
        if not self.wait_for_screen(self.on_home, time_out=15, settle_time=0.5) or self.read_fill() >= self.MIN_FILL:
            raise RuntimeError("未能确认返回主页且沙漏已重置，请检查挂机状态")
        self.log_info(f"已{self.name}，按原设定重新刷图")
