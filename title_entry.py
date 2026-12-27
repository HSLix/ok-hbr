import re
from time import monotonic

import psutil
import win32con
import win32gui
import win32process
from ok import HeadlessApp
from ok.core.events import communicate

from home import HomeTask
from game_window import game_windows
from pc_launcher import open_game
from login_dialog import check_agreement, click_login, find_login_dialog


HEALTH_NOTICE = re.compile(r"抵制不良游戏|拒绝盗版游戏|适度游戏益脑|沉迷游戏伤身")
LOADING = re.compile(r"配置中|加载中|下载中|\d+\s*/\s*\d+")
NOW_LOADING = re.compile(r"n[o0]wl[o0]ad[i1l]ng", re.IGNORECASE)
LOGIN_ERROR = re.compile(r"请求\s*ID\s*异常", re.IGNORECASE)
CONFIRM = re.compile(r"^\s*(?:O\s*K|确\s*[认定])\s*$", re.I)
REWARD_RESET = re.compile(r"登录奖励.*重置")
SKIP = re.compile(r"^S\s*K\s*I\s*P$", re.IGNORECASE)
REWARD_TITLE = re.compile(r"登\s*录\s*奖\s*励|LOGIN\s*BONUS", re.IGNORECASE)


def close_game(task, action):
    hwnd = task.executor.interaction.hwnd
    if not hwnd or win32gui.GetClassName(hwnd) != "UnityWndClass":
        raise RuntimeError(f"未找到游戏主窗口，取消{action}")
    _, pid = win32process.GetWindowThreadProcessId(hwnd)
    game = psutil.Process(pid)
    if game.name().lower() != "heavenburnsred.exe":
        raise RuntimeError(f"当前窗口不属于炽焰天穹，取消{action}")
    game_windows.restore(hwnd)
    win32gui.PostMessage(hwnd, win32con.WM_CLOSE, 0, 0)
    try:
        game.wait(timeout=10)
    except psutil.TimeoutExpired:
        task.log_info("游戏未正常退出，结束当前游戏进程")
        game.terminate()
        game.wait(timeout=10)


class CloseGameTask(HomeTask):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "关闭游戏"
        self.description = "关闭当前连接的游戏，保留 PC 启动器。10 秒内未退出时结束游戏进程。"

    def run_task(self):
        close_game(self, "关闭")
        self.log_info("游戏已关闭")


class TitleEntryTask(HomeTask):
    TITLE_RETRY_INTERVAL = 3
    TITLE_TIMEOUT = 120
    APPEAR_TIMEOUT = 300
    FINISH_TIMEOUT = 900
    CLEAR_SECONDS = 3
    REWARD_GAP = 10
    REWARD_TIMEOUT = 120

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "初始化"
        self.description = "游戏未运行时自动启动，处理标题页和 B 站登录，领取登录奖励，识别到主页后结束。"

    def reached_home(self):
        if self.on_home():
            self.log_info("已识别到游戏主页，结束进入游戏任务")
            return True
        return False

    def has_notice(self):
        # 当前客户端的提示在左下角，横向覆盖两侧以兼容右侧布局。
        return bool(self.ui_ocr(
            y=0.83, to_y=0.92, match=HEALTH_NOTICE,
            target_height=1080, threshold=0.8,
        ))

    def is_loading(self):
        return bool(self.ui_ocr(y=0.71, to_y=0.81, match=LOADING, target_height=1080))

    def has_now_loading(self):
        boxes = self.ui_ocr(x=0.65, y=0.8, target_height=1080, threshold=0.55)
        # 英文字样可能被拆成多个 OCR 框，动画中的省略号不参与匹配。
        text = re.sub(r"[^a-zA-Z0-9]", "", "".join(box.name for box in boxes))
        return bool(NOW_LOADING.search(text))

    def has_login_error(self):
        return bool(self.ui_ocr(x=0.22, y=0.37, to_x=0.78, to_y=0.58,
                             match=LOGIN_ERROR, target_height=1080))

    def confirm_login_error(self):
        buttons = self.ui_ocr(x=0.37, y=0.69, to_x=0.63, to_y=0.84,
                           match=CONFIRM, target_height=1080)
        if not buttons:
            raise RuntimeError("请求 ID 异常弹窗缺少确认按钮，停止操作")
        self.click_box(buttons[0], down_time=0.1, after_sleep=1)

    def reward_state(self):
        # “点击画面继续”会闪烁。只在奖励获取文字出现后点击。
        boxes = self.ui_ocr(x=0.12, y=0.55, to_x=0.88, to_y=0.655,
                         target_height=1080, threshold=0.75)
        text = "".join("".join(box.name for box in boxes).split())
        if "登录" in text and "奖励获取" in text:
            return "ready"
        if self.ui_ocr(x=0.28, y=0.895, to_x=0.72, to_y=0.98,
                    match=REWARD_RESET, target_height=1080):
            return "ready" if "奖励获取" in text else "animation"
        # 剧情也有 SKIP，只有同时识别到奖励标题才作为备用依据。
        if self.ui_ocr(x=0.86, y=0.022, to_x=0.99, to_y=0.11, match=SKIP, target_height=1080):
            if self.ui_ocr(x=0.3, y=0.04, to_x=0.7, to_y=0.4, match=REWARD_TITLE, target_height=1080):
                return "ready" if "奖励获取" in text else "animation"
        return None

    def collect_login_rewards(self):
        deadline = monotonic() + self.REWARD_TIMEOUT
        last_seen = monotonic()
        while monotonic() < deadline:
            check_agreement()
            if self.executor.next_frame(time_out=1) is None:
                continue
            self.check_dialogs()
            if self.reached_home():
                return True
            state = self.reward_state()
            if state == "ready":
                self.click(0.5, 0.5, name="登录奖励", down_time=0.1)
                self.sleep(2)
                last_seen = monotonic()
                continue
            if state == "animation":
                last_seen = monotonic()
            elif monotonic() - last_seen >= self.REWARD_GAP:
                return
            self.sleep(0.5)
        raise TimeoutError("登录奖励页面未结束，停止点击")

    def recover_home(self):
        self.log_info("已确认错误弹窗，等待返回标题页后重新初始化")
        # 返回标题页也会出现 Now Loading，不能当作进入游戏的加载。
        deadline = monotonic() + self.APPEAR_TIMEOUT
        while monotonic() < deadline:
            check_agreement()
            if find_login_dialog():
                break
            if self.executor.next_frame(time_out=1) is None:
                continue
            self.check_dialogs()
            if self.reached_home():
                return
            if self.has_notice():
                break
            self.sleep(0.5)
        else:
            raise TimeoutError("确认错误后未返回标题页")
        if not self.run_task():
            raise TimeoutError("确认错误后重新初始化未识别到主页")

    def restart_game(self):
        self.log_info("检测到未知错误，准备重启游戏")
        close_game(self, "重启")
        if not self.run_task(force_start=True):
            raise TimeoutError("游戏重启后未识别到主页")

    def run_task(self, force_start=False):
        if force_start or not self.executor.connected():
            self.log_info("通过 PC 启动器进入游戏，等待游戏窗口就绪")
            try:
                open_game(self)
                # start_device 在设备断开时会直接启动本体，只复用框架的等待与连接步骤。
                controller = self._app.start_controller
                try:
                    if not (controller._wait_until_started_window_stable()
                            and controller._wait_until_device_ready()):
                        raise RuntimeError("游戏启动或连接失败，请检查 PC 启动器和游戏窗口")
                    controller.resize_to_requested_size()
                finally:
                    # 连接重试会开启倒计时。这里绕过了框架的 do_start，需要自行结束提示。
                    communicate.starting_emulator.emit(True, None, 0)
            except Exception:
                # ok-script 捕获任务异常后仍默认返回 0，命令行需要显式标记失败。
                if isinstance(self._app, HeadlessApp):
                    self.executor.task_exit_code = 1
                raise

        phase = "title"
        next_title_click = 0
        deadline = monotonic() + self.TITLE_TIMEOUT
        recovered = logged_in = False
        clear_since = None
        while monotonic() < deadline:
            # B 站弹窗会禁用 Unity 窗口，必须先检查独立窗口。
            check_agreement()
            if dialog := find_login_dialog():
                if logged_in:
                    raise RuntimeError("登录窗口再次出现，请检查账号状态")
                click_login(dialog, self.executor.ocr_lib(), self.sleep)
                logged_in = True
                phase = "preparing"
                deadline = monotonic() + self.APPEAR_TIMEOUT
                continue
            if self.executor.next_frame(time_out=1) is None:
                clear_since = None
                continue
            self.check_dialogs()
            if self.reached_home():
                return True
            if self.has_login_error():
                if recovered:
                    raise RuntimeError("请求 ID 异常再次出现，停止重复登录")
                self.confirm_login_error()
                recovered = True
                phase = "title"
                next_title_click = 0
                deadline = monotonic() + self.TITLE_TIMEOUT
                continue
            if self.has_now_loading():
                if phase != "loading":
                    self.log_info("已检测到 Now Loading，等待加载结束")
                    phase = "loading"
                    deadline = monotonic() + self.FINISH_TIMEOUT
                clear_since = None
            elif phase == "loading":
                if clear_since is None:
                    clear_since = monotonic()
                elif monotonic() - clear_since >= self.CLEAR_SECONDS:
                    self.log_info("Now Loading 已消失")
                    return self.collect_login_rewards()
            elif self.reward_state():
                # 支持从奖励页启动，以及加载提示短到没被采样的情况。
                return self.collect_login_rewards()
            elif phase in ("title", "retry_title"):
                if self.is_loading():
                    if phase == "title":
                        deadline = monotonic() + self.APPEAR_TIMEOUT
                    phase = "preparing"
                elif monotonic() >= next_title_click and self.has_notice():
                    self.click(0.5, 0.5, name="点击标题页", down_time=0.1)
                    next_title_click = monotonic() + self.TITLE_RETRY_INTERVAL
                    # 只有首次点击开始计时，重试不延长加载等待。
                    if phase == "title":
                        deadline = monotonic() + self.APPEAR_TIMEOUT
                        phase = "retry_title"
            self.sleep(0.5)
        if phase == "title":
            raise TimeoutError(f"{self.TITLE_TIMEOUT} 秒内未识别到标题页或加载画面")
        if phase in ("retry_title", "preparing"):
            raise TimeoutError(f"{self.APPEAR_TIMEOUT} 秒内未出现 Now Loading，请检查游戏状态和点击权限")
        raise TimeoutError(f"Now Loading 在 {self.FINISH_TIMEOUT} 秒内未结束")
