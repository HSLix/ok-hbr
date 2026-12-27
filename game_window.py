"""在 ok-hbr 退出或主动关闭游戏前恢复 Unity 窗口。"""

import atexit
import logging
from threading import Lock

import win32con
import win32gui
import win32process

from viewport import BASE_SIZE


class GameWindows:
    def __init__(self):
        self._original = {}
        self._lock = Lock()
        self._stopping = False

    def resize(self, window):
        with self._lock:
            if self._stopping:
                raise RuntimeError("程序正在退出，取消调整游戏窗口")
            hwnd = window.hwnd
            owner = win32process.GetWindowThreadProcessId(hwnd)
            if hwnd not in self._original or self._original[hwnd][0] != owner:
                # try_resize_to 可能先改变标题栏再报失败，必须提前保存。
                self._original[hwnd] = (
                    owner, win32gui.GetWindowPlacement(hwnd),
                    win32gui.GetWindowLong(hwnd, win32con.GWL_STYLE),
                    win32gui.GetWindowLong(hwnd, win32con.GWL_EXSTYLE),
                )
            window.try_resize_to([BASE_SIZE], force=True)

    def restore(self, hwnd):
        with self._lock:
            if hwnd not in self._original:
                return
            owner, placement, style, ex_style = self._original[hwnd]
            try:
                if (win32gui.IsWindow(hwnd)
                        and win32process.GetWindowThreadProcessId(hwnd) == owner
                        and win32gui.GetClassName(hwnd) == "UnityWndClass"):
                    win32gui.SetWindowLong(hwnd, win32con.GWL_STYLE, style)
                    win32gui.SetWindowLong(hwnd, win32con.GWL_EXSTYLE, ex_style)
                    win32gui.SetWindowPos(hwnd, 0, 0, 0, 0, 0,
                                          win32con.SWP_FRAMECHANGED | win32con.SWP_NOMOVE
                                          | win32con.SWP_NOSIZE | win32con.SWP_NOZORDER
                                          | win32con.SWP_NOACTIVATE)
                    # GetWindowPlacement 对隐藏窗口也可能返回 SW_SHOWNORMAL。
                    if not style & win32con.WS_VISIBLE:
                        placement = (placement[0], win32con.SW_HIDE, *placement[2:])
                    win32gui.SetWindowPlacement(hwnd, placement)
                del self._original[hwnd]
            except win32gui.error:
                logging.getLogger(__name__).exception("恢复游戏窗口失败")

    def stop(self):
        with self._lock:
            self._stopping = True
            handles = list(self._original)
        for hwnd in handles:
            self.restore(hwnd)


game_windows = GameWindows()
atexit.register(game_windows.stop)
