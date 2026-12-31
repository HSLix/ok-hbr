import logging
import time

import numpy as np
import win32api
import win32con
import win32gui
from ok import BaseTask
from game_window import game_windows
from network_dialog import UnknownGameError, dismiss_network_dialog
from viewport import BASE_SIZE, Viewport

logger = logging.getLogger(__name__)


def mouse_pressed():
    return any(win32api.GetAsyncKeyState(key) & 0x8000 for key in (
        win32con.VK_LBUTTON, win32con.VK_RBUTTON, win32con.VK_MBUTTON,
        win32con.VK_XBUTTON1, win32con.VK_XBUTTON2))


def on_home(ocr):
    labels = {b.name for b in ocr(x=0, y=0.86, to_x=0.35, to_y=0.98, target_height=1080)}
    return "菜单" in labels and len(labels & {"扭蛋", "礼物", "任务"}) >= 2


class NetworkDisconnected(RuntimeError):
    pass


class HomeTask(BaseTask):
    AUTO_REWARD_LIMIT = 0
    DIALOG_GUARD = None
    manual_rewards = False

    @property
    def viewport(self):
        vp = Viewport(self.width, self.height)
        if vp.width <= 0 or vp.height <= 0:
            raise RuntimeError("游戏画面尺寸无效，请检查窗口状态")
        if not vp.supported:
            self.log_info(f"游戏画面 {vp.width}×{vp.height}，调整客户区为 1280×720")
            window = self.executor.method.hwnd_window
            if window is None:
                raise RuntimeError("找不到可调整的游戏窗口")
            game_windows.resize(window)
            # Unity 和截图库可能晚于窗口更新，不能继续使用调整前的缓存帧。
            for _ in range(5):
                self.sleep(0.2)
                frame = self.executor.next_frame(time_out=1)
                if (frame is not None and frame.shape[:2] == BASE_SIZE[::-1]
                        and (window.width, window.height) == BASE_SIZE
                        and (self.width, self.height) == BASE_SIZE):
                    vp = Viewport(*BASE_SIZE)
                    break
            else:
                raise RuntimeError("游戏窗口未能调整为 1280×720，请切换到窗口模式后重试")
        if getattr(self, "_last_viewport", None) != vp:
            logger.info("游戏画面 %d×%d，缩放 %g，偏移 (%g, %g)",
                        vp.width, vp.height, vp.scale, vp.offset_x, vp.offset_y)
            self._last_viewport = vp
        return vp

    def tap(self, x, y):
        self.precise_click(*self.viewport.point(x, y))

    def ui_ocr(self, x=0, y=0, to_x=1, to_y=1, **kwargs):
        # 缓存失效时先取当前帧，让截图设备更新尺寸，再计算区域。
        if self.frame is None:
            return []
        vp = self.viewport
        return self.ocr(**vp.ocr_region(x, y, to_x, to_y), **kwargs)

    def read(self, left, top, right, bottom):
        return self.ui_ocr(left / 1280, top / 720, right / 1280, bottom / 720,
                           target_height=1080, threshold=0.75)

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
        boxes = self.ui_ocr(x=0.25, y=0.09, to_x=0.75, to_y=0.26,
                         target_height=1080, threshold=0.75)
        if not any("限" in box.name for box in boxes):
            return
        frame = self.frame
        h, w = frame.shape[:2]
        vp = Viewport(w, h)
        boxes = sorted((b for b in boxes if b.height >= vp.scale * 720 * 0.04), key=lambda b: b.x)
        title = "".join("".join(b.name for b in boxes).split())
        if not title.startswith("限时") or len(title) <= 2:
            return
        if abs((boxes[0].x + boxes[-1].x + boxes[-1].width) / 2 - w / 2) > w * 0.05:
            return
        # 弹窗两侧应有暗色遮罩，避免在普通页面上点到控件。
        for x in (0.1, 0.9):
            cx, top = vp.point(1280 * x, 180)
            strip = frame[top:vp.point(0, 540)[1]:4, cx - 8:cx + 8, :3]
            if np.percentile(strip, 95) > 175:
                return
        return title

    def reward_notice(self):
        # 奖励名称会变，“点击画面继续”也会闪烁。只匹配画面中下方居中的大字。
        boxes = self.ui_ocr(x=0.12, y=0.55, to_x=0.88, to_y=0.735,
                         target_height=1080, threshold=0.75)
        if not any("已" in b.name for b in boxes):
            return
        h, w = self.frame.shape[:2]
        prompt = "点击画面继续" in "".join("".join(b.name for b in boxes).split())
        vp = Viewport(w, h)
        boxes = sorted((b for b in boxes if b.height >= vp.scale * 720 * 0.028
                        and vp.logical_y(b.y) < 720 * 0.66),
                       key=lambda b: b.x)
        text = "".join("".join(b.name for b in boxes).split())
        if not text.startswith(("已获取", "已获得", "已领取")):
            return
        if abs((boxes[0].x + boxes[-1].x + boxes[-1].width) / 2 - w / 2) > w * 0.05:
            return
        if prompt or not text.startswith("已领取"):
            return text

    def tutorial_button(self):
        for box in self.ui_ocr(x=0.8, y=0.87, to_x=1, to_y=1,
                               target_height=1080, threshold=0.75):
            if "".join(box.name.split()) == "教程结束":
                return box.x + box.width // 2, box.y + box.height // 2

    def check_dialogs(self, frame=None):
        guard = self.DIALOG_GUARD() if self.DIALOG_GUARD else None
        dismissed = set()
        last_reward = None
        rechecks = 0
        auto_rewards = 0
        reward_frames = 0
        while True:
            self.check_network()
            limited = self.limited_dialog()
            title = limited or self.reward_notice()
            tutorial = None if title else self.tutorial_button()
            if tutorial:
                title = "教程结束"
            # 奖励切换时可能短暂黑屏，也可能仍显示上一张。等新画面再判断，避免连点。
            if self.AUTO_REWARD_LIMIT and title and not limited and not tutorial:
                # 自动探索会自行切换奖励，同名掉落也可能隔几张再次出现。
                if title != last_reward:
                    auto_rewards += 1
                    if auto_rewards > self.AUTO_REWARD_LIMIT:
                        raise RuntimeError(f"连续奖励弹窗超过 {self.AUTO_REWARD_LIMIT} 次：{title}")
                    last_reward = title
                    reward_frames = 0
                    if not self.manual_rewards:
                        self.log_info(f"等待奖励自动关闭（{auto_rewards}）：{title}")
                rechecks = 0
                reward_frames += 1
                if self.manual_rewards or reward_frames >= 6:
                    if not guard or guard.allow(self, title):
                        self.log_info(f"领取奖励（{auto_rewards}）：{title}")
                        self.tap(640, 360)
                self.sleep(.5)
            elif last_reward and not limited and (not title or title == last_reward) and rechecks < 3:
                rechecks += 1
                self.sleep(0.35)
            elif not title:
                return frame
            elif (title in dismissed and not guard) or (title not in dismissed and len(dismissed) >= 3):
                raise RuntimeError(f"弹窗未关闭或连续出现过多：{title}，停止操作")
            elif guard and not guard.allow(self, title):
                pass  # 等到补点间隔结束，下方重新取帧确认弹窗。
            else:
                dismissed.add(title)
                last_reward = None if limited or tutorial else title
                rechecks = 0
                self.log_info(f"检测到「{title}」，点击关闭")
                if tutorial:
                    self.precise_click(*tutorial)
                else:
                    self.tap(180 if limited else 640, 360)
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
        return on_home(self.ui_ocr)

    def wait_mouse_idle(self):
        previous = win32gui.GetCursorPos()
        stable = 0
        # 每 50 毫秒采样一次，静止满 150 毫秒且按键已释放即可接管。
        while True:
            self.sleep(0.05)
            current = win32gui.GetCursorPos()
            stable = stable + 1 if current == previous else 0
            if stable >= 3 and not mouse_pressed():
                return
            previous = current

    def acquire_cursor(self, x, y):
        # Unity 会读取系统光标位置，仅发送 PostMessage 时可能点不到按钮。
        hwnd = self.executor.interaction.hwnd
        if mouse_pressed():
            self.wait_mouse_idle()
        while True:
            target = win32gui.ClientToScreen(hwnd, (x, y))
            original = win32gui.GetCursorPos()
            win32api.SetCursorPos(target)
            time.sleep(0.15)
            if win32gui.GetCursorPos() == target and not mouse_pressed():
                return original, target
            self.wait_mouse_idle()

    def precise_click(self, x, y):
        original, target = self.acquire_cursor(int(x), int(y))
        try:
            self.click(int(x), int(y), down_time=0.12)
            time.sleep(0.15)
        finally:
            if win32gui.GetCursorPos() == target:
                win32api.SetCursorPos(original)

    def drag_vertical(self, x, y, end_y):
        return self.drag_line(x, y, x, end_y)

    def drag_line(self, x, y, end_x, end_y):
        hwnd = self.executor.interaction.hwnd
        vp = self.viewport
        start = vp.point(x, y)
        dx, dy = end_x - x, end_y - y
        steps = max(1, round(max(abs(dx), abs(dy)) / 10))
        original, cursor = self.acquire_cursor(*start)
        try:
            self.mouse_down(*start)
            try:
                time.sleep(0.1)
                for i in range(1, steps + 1):
                    if win32gui.GetCursorPos() != cursor:
                        return False
                    point = vp.point(x + dx * i / steps, y + dy * i / steps)
                    cursor = win32gui.ClientToScreen(hwnd, point)
                    win32api.SetCursorPos(cursor)
                    time.sleep(0.015)
                time.sleep(0.15)
                return win32gui.GetCursorPos() == cursor
            finally:
                self.mouse_up()
                time.sleep(0.1)
        finally:
            if win32gui.GetCursorPos() == cursor:
                win32api.SetCursorPos(original)
