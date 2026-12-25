import time

import numpy as np
import win32api
import win32gui
from ok import BaseTask
from network_dialog import UnknownGameError, dismiss_network_dialog


def on_home(ocr):
    labels = {b.name for b in ocr(x=0, y=0.86, to_x=0.35, to_y=0.98, target_height=1080)}
    return "菜单" in labels and len(labels & {"扭蛋", "礼物", "任务"}) >= 2


class NetworkDisconnected(RuntimeError):
    pass


class HomeTask(BaseTask):
    def run(self):
        try:
            return self.run_task()
        except (NetworkDisconnected, UnknownGameError) as error:
            from title_entry import TitleEntryTask

            entry = self if isinstance(self, TitleEntryTask) else TitleEntryTask(
                executor=self.executor, app=self._app)
            # 重启只执行一次，不重放中断的任务。
            if isinstance(error, NetworkDisconnected):
                try:
                    return entry.recover_home()
                except UnknownGameError:
                    pass
            entry.restart_game()

    def check_network(self):
        if message := dismiss_network_dialog(self):
            raise NetworkDisconnected(message)

    def limited_dialog(self):
        # 只识别居中的大标题，排除主页限时入口、任务页签和正文中的限时说明。
        boxes = self.ocr(x=0.25, y=0.09, to_x=0.75, to_y=0.26,
                         target_height=1080, threshold=0.75)
        if not any("限" in box.name for box in boxes):
            return
        frame = self.frame
        h, w = frame.shape[:2]
        boxes = sorted((b for b in boxes if b.height >= h * 0.04), key=lambda b: b.x)
        title = "".join("".join(b.name for b in boxes).split())
        if not title.startswith("限时") or len(title) <= 2:
            return
        if abs((boxes[0].x + boxes[-1].x + boxes[-1].width) / 2 - w / 2) > w * 0.05:
            return
        # 弹窗两侧应有暗色遮罩，避免在普通页面上点到控件。
        for x in (0.1, 0.9):
            strip = frame[h // 4:3 * h // 4:4, round(w * x) - 8:round(w * x) + 8, :3]
            if np.percentile(strip, 95) > 175:
                return
        return title

    def reward_notice(self):
        # 奖励名称会变，“点击画面继续”也会闪烁。只匹配画面中下方居中的大字。
        boxes = self.ocr(x=0.12, y=0.55, to_x=0.88, to_y=0.735,
                         target_height=1080, threshold=0.75)
        if not any("已" in b.name for b in boxes):
            return
        h, w = self.frame.shape[:2]
        prompt = "点击画面继续" in "".join("".join(b.name for b in boxes).split())
        boxes = sorted((b for b in boxes if b.height >= h * 0.028 and b.y < h * 0.66),
                       key=lambda b: b.x)
        text = "".join("".join(b.name for b in boxes).split())
        if not text.startswith(("已获取", "已获得", "已领取")):
            return
        if abs((boxes[0].x + boxes[-1].x + boxes[-1].width) / 2 - w / 2) > w * 0.05:
            return
        if prompt or not text.startswith("已领取"):
            return text

    def check_dialogs(self, frame=None):
        dismissed = set()
        last_reward = None
        rechecks = 0
        while True:
            self.check_network()
            limited = self.limited_dialog()
            title = limited or self.reward_notice()
            # 奖励切换时可能短暂黑屏，也可能仍显示上一张。等新画面再判断，避免连点。
            if last_reward and not limited and (not title or title == last_reward) and rechecks < 3:
                rechecks += 1
                self.sleep(0.35)
            elif not title:
                return frame
            elif title in dismissed or len(dismissed) >= 3:
                raise RuntimeError(f"弹窗未关闭或连续出现过多：{title}，停止操作")
            else:
                dismissed.add(title)
                last_reward = None if limited else title
                rechecks = 0
                self.log_info(f"检测到「{title}」，点击关闭")
                x = 180 / 1280 if limited else 0.5
                self.precise_click(round(self.width * x), round(self.height / 2))
                self.sleep(0.8)
            frame = self.executor.next_frame(time_out=2)
            if frame is None:
                raise RuntimeError("关闭弹窗后未取得新画面")

    def wait_for_screen(self, condition, **kwargs):
        def checked():
            self.check_dialogs()
            return condition()

        return self.wait_until(checked, **kwargs)

    def on_home(self):
        return on_home(self.ocr)

    def precise_click(self, x, y):
        # Unity 会读取系统光标位置，仅发送 PostMessage 时可能点不到按钮。
        hwnd = self.executor.interaction.hwnd
        target = win32gui.ClientToScreen(hwnd, (int(x), int(y)))
        original = win32gui.GetCursorPos()
        try:
            win32api.SetCursorPos(target)
            time.sleep(0.15)
            if win32gui.GetCursorPos() != target:
                raise RuntimeError("鼠标已移动，取消点击")
            self.click(int(x), int(y), down_time=0.12)
            time.sleep(0.15)
        finally:
            if win32gui.GetCursorPos() == target:
                win32api.SetCursorPos(original)

    def drag_vertical(self, x, y, end_y):
        hwnd = self.executor.interaction.hwnd
        original = win32gui.GetCursorPos()
        x = round(x * self.width / 1280)
        steps = max(1, round(abs(end_y - y) / 10))
        step = (end_y - y) / steps
        start = round(y * self.height / 720)
        cursor = win32gui.ClientToScreen(hwnd, (x, start))
        win32api.SetCursorPos(cursor)
        try:
            time.sleep(0.15)
            if win32gui.GetCursorPos() != cursor:
                raise RuntimeError("鼠标已移动，取消拖动")
            self.mouse_down(x, start)
            try:
                time.sleep(0.1)
                for _ in range(steps):
                    if win32gui.GetCursorPos() != cursor:
                        raise RuntimeError("鼠标已移动，停止拖动")
                    y += step
                    cursor = win32gui.ClientToScreen(hwnd, (x, round(y * self.height / 720)))
                    win32api.SetCursorPos(cursor)
                    time.sleep(0.015)
                time.sleep(0.15)
            finally:
                self.mouse_up()
                time.sleep(0.1)
        finally:
            if win32gui.GetCursorPos() == cursor:
                win32api.SetCursorPos(original)
