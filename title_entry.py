import re
from time import monotonic

import psutil
import win32con
import win32gui
import win32process
from ok import HeadlessApp
from ok.core.events import communicate

from app_notifications import LOTTERY_RESULT, REMINDER_TITLE, save_lottery_result
from home import HomeTask, NetworkDisconnected
from game_window import game_windows
from pc_launcher import open_game
from login_dialog import check_agreement, click_login, find_login_dialog
from network_dialog import RepeatedDisconnect, dismiss_network_dialog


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


class LotteryMixin:
    def run(self):
        self.info.pop(LOTTERY_RESULT, None)
        result = super().run()
        if image := self.info.get(LOTTERY_RESULT):
            self.notification(f"{LOTTERY_RESULT}：{image}", title=REMINDER_TITLE, tray=True)
        return result

    def handle_login_lottery(self, pending=None, skip=False):
        def labels(*region):
            return ["".join(box.name.split()) for box in self.read(*region)]

        if pending:
            prompt = "".join(labels(325, 165, 955, 225))
            cancel = labels(315, 490, 630, 600)
            if cancel != ["取消"] or "扭蛋" not in prompt:
                return None
            confirm = labels(650, 490, 955, 600)
            choices = [f"{pending}连抽", f"抽取{pending}次"]
            if pending == 1:
                choices.append("单抽")
            if (re.fullmatch(rf"是否使用0个晶石购买0GP[，,]并进行{pending}次扭蛋[？?]?", prompt)
                    and len(confirm) == 1 and confirm[0] in choices):
                self.log_info(f"确认 0 晶石、0 GP，免费抽取 {pending} 次")
                self.tap(800, 548)
                return "confirmed"
            self.tap(480, 548)
            return "cancelled"
        title = labels(50, 5, 250, 86)
        if "扭蛋结果" in title and labels(480, 571, 800, 675) == ["OK"]:
            name = save_lottery_result(self.frame)
            previous = self.info.get(LOTTERY_RESULT)
            self.info_set(LOTTERY_RESULT, f"{previous}\n{LOTTERY_RESULT}：{name}" if previous else name)
            self.tap(640, 624)
            return "result"
        if "扭蛋" not in title or "SKIP" not in labels(1110, 15, 1250, 80):
            return None
        remaining = labels(815, 361, 1055, 405)
        button = labels(818, 396, 1065, 495)
        # 只认按钮和紧邻的剩余次数，活动宣传中的免费次数不代表本次免费。
        if (not skip and len(remaining) == 1 and re.fullmatch(r"还有[1-9]\d*次免费", remaining[0])
                and len(button) == 2 and re.fullmatch(r"(?:每日[1-9]\d*次)?免费", button[0])
                and re.fullmatch(r"抽取[1-9]\d*次", button[1])):
            self.log_info(f"登录扭蛋：{remaining[0]}，{button[1]}")
            self.tap(944, 462)
            return int(button[1][2:-1])
        else:
            self.log_info("未确认本次扭蛋免费，点击 SKIP")
            self.tap(1184, 46)
        return "skipped"


class TitleEntryTask(LotteryMixin, HomeTask):
    TITLE_RETRY_INTERVAL = 3
    TITLE_TIMEOUT = 120
    APPEAR_TIMEOUT = 300
    FINISH_TIMEOUT = 900
    DOWNLOAD_STALL_TIMEOUT = 60 * 60
    DISCONNECT_LIMIT = 6
    CLEAR_SECONDS = 3
    REWARD_GAP = 10
    REWARD_TIMEOUT = 120

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "初始化"
        self.disconnect_count = 0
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

    def download_progress(self):
        boxes = self.ui_ocr(x=0.03, y=0.86, to_x=0.27, to_y=0.94,
                            target_height=1440, threshold=0.6)
        text = "".join("".join(box.name for box in boxes).split())
        match = re.search(r"(\d+(?:\.\d+)?)[/／](\d+(?:\.\d+)?)MB", text, re.I)
        if match:
            done, total = map(float, match.groups())
            if 0 <= done <= total and total > 0:
                return done, total
        return None

    def confirm_resource_update(self, pending=False):
        boxes = self.ui_ocr(x=0.22, y=0.37, to_x=0.78, to_y=0.58, target_height=1080)
        text = "".join("".join(box.name for box in boxes).split())
        if not all(part in text for part in ("需要更新", "数据资源", "确定要开始下载")):
            return False
        if pending:
            raise RuntimeError("确认下载后资源更新弹窗仍未关闭")
        buttons = self.ui_ocr(x=0.51, y=0.69, to_x=0.75, to_y=0.84,
                              match=CONFIRM, target_height=1080)
        if len(buttons) != 1:
            raise RuntimeError("资源更新弹窗未识别到唯一的确认按钮")
        self.log_info(f"确认游戏资源下载：{text.split('确定要开始下载')[0]}")
        button = buttons[0]
        self.precise_click(button.x + button.width // 2, button.y + button.height // 2)
        self.sleep(2)
        return True

    def has_login_error(self):
        return bool(self.ui_ocr(x=0.22, y=0.37, to_x=0.78, to_y=0.58,
                             match=LOGIN_ERROR, target_height=1080))

    def confirm_login_error(self):
        buttons = self.ui_ocr(x=0.37, y=0.69, to_x=0.63, to_y=0.84,
                           match=CONFIRM, target_height=1080)
        if not buttons:
            raise RuntimeError("请求 ID 异常弹窗缺少确认按钮，停止操作")
        self.click_box(buttons[0], down_time=0.1, after_sleep=1)

    def login_lottery(self):
        state = self.handle_login_lottery()
        if not state:
            return False
        deadline = monotonic() + 90
        while state not in ("skipped", "result"):
            if monotonic() >= deadline:
                raise TimeoutError("未确认扭蛋页面状态，停止操作")
            self.sleep(1)
            if self.executor.next_frame(time_out=1) is None:
                continue
            self.check_network()
            if isinstance(state, int):
                state = self.handle_login_lottery(state) or state
            elif state == "cancelled":
                state = self.handle_login_lottery(skip=True) or state
            elif state == "confirmed" and any(
                    b.name == "SKIP" for b in self.read(1080, 30, 1250, 100)):
                self.tap(1166, 65)
                state = "animation"
            else:
                state = self.handle_login_lottery(skip=True) or state
        self.sleep(2)
        return True

    def login_fortune(self):
        button = [b.name for b in self.read(475, 551, 805, 655)]
        if button == ["抽签"]:
            region = (383, 67, 845, 223)
        elif button == ["OK"] and any(b.name == "今日运势" for b in self.read(647, 274, 1115, 337)):
            region = (135, 65, 345, 137)
        else:
            return False
        title = "".join("".join(b.name for b in self.read(*region)).split())
        if "新年抽签" not in title or "LOGINBONUS" not in title.upper():
            return False
        self.log_info(f"新年抽签登录奖励：点击{button[0]}")
        self.tap(640, 602)
        self.sleep(2)
        return True

    def mark_login_notices(self):
        def visible():
            return any("".join(b.name.split()) == "全部设为已读" for b in self.read(93, 621, 325, 704))

        def checked():
            x, y = self.viewport.point(132, 654)
            right, bottom = self.viewport.point(150, 668)
            # 空圆心为深灰，勾选后中心出现白色对勾。
            center = self.frame[y:bottom, x:right, :3]
            return (center.min(axis=2) > 170).mean() > 0.12

        if not visible():
            return False
        if not checked():
            self.tap(141, 661)
            self.sleep(0.6)
            if self.executor.next_frame(time_out=2) is None or not visible() or not checked():
                raise RuntimeError("未确认勾选「全部设为已读」，停止关闭通知")
        self.log_info("已勾选全部设为已读，关闭登录通知")
        self.tap(1184, 78)
        self.sleep(1)
        return True

    def handle_login_bonus(self):
        return self.mark_login_notices() or self.login_fortune() or self.login_lottery()

    def reward_state(self):
        # “点击画面继续”会闪烁。只在奖励获取文字出现后点击。
        boxes = self.ui_ocr(x=0.12, y=0.55, to_x=0.88, to_y=0.655,
                         target_height=1080, threshold=0.75)
        text = "".join("".join(box.name for box in boxes).split())
        if ("登录" in text or "版本更新赠礼" in text) and "奖励获取" in text:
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
            if self.handle_login_bonus():
                last_seen = monotonic()
                continue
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

    def check_network(self):
        if message := dismiss_network_dialog(self, repeated=self.disconnect_count >= self.DISCONNECT_LIMIT - 1):
            self.disconnect_count += 1
            self.log_info(f"连接不到网络累计 {self.disconnect_count}/{self.DISCONNECT_LIMIT}，已点击 OK")
            raise NetworkDisconnected(message)

    def run_task(self, force_start=False):
        while True:
            try:
                return self.enter_game(force_start)
            except RepeatedDisconnect:
                self.log_info(f"累计 {self.DISCONNECT_LIMIT} 次连接不到网络，关闭游戏本体并通过 PC 启动器重新启动")
                close_game(self, "重启")
                force_start = True
            finally:
                self.disconnect_count = 0

    def enter_game(self, force_start):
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
        download_pending = False
        updated = False
        progress = None
        next_progress_log = 0
        last_progress_seen = None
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
            try:
                self.check_dialogs()
            except NetworkDisconnected:
                # 下载页的 OK 会重试传输，不会退回标题页。
                if phase != "downloading":
                    if self.download_progress() is None:
                        raise
                    phase = "downloading"
                    deadline = monotonic() + self.DOWNLOAD_STALL_TIMEOUT
                self.sleep(2)
                continue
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
            if self.confirm_resource_update(download_pending):
                updated = True
                download_pending = True
                clear_since = None
                phase = "downloading"
                progress = last_progress_seen = None
                deadline = monotonic() + self.DOWNLOAD_STALL_TIMEOUT
                continue
            download_pending = False
            # 下载时右下角也显示 Now Loading，先看左下角的实际传输量。
            current = self.download_progress()
            now = monotonic()
            if current:
                updated = True
                done, total = current
                if progress is None or (total == progress[1] and done > progress[0]):
                    deadline = now + self.DOWNLOAD_STALL_TIMEOUT
                    progress = current
                if now >= next_progress_log:
                    self.log_info(f"资源下载进度 {done:g} / {total:g} MB（{done / total:.1%}）")
                    next_progress_log = now + 60
                last_progress_seen = now
                clear_since = None
                phase = "downloading"
                self.sleep(5)
                continue
            if last_progress_seen is not None:
                if now - last_progress_seen < 30:
                    self.sleep(1)
                    continue
                last_progress_seen = None
                phase = "loading"
                deadline = now + self.FINISH_TIMEOUT
            if self.has_now_loading():
                if phase != "loading":
                    self.log_info("已检测到 Now Loading，等待加载结束")
                    deadline = monotonic() + self.FINISH_TIMEOUT
                    phase = "loading"
                clear_since = None
            elif phase == "loading" and not updated:
                if clear_since is None:
                    clear_since = monotonic()
                elif monotonic() - clear_since >= self.CLEAR_SECONDS:
                    self.log_info("Now Loading 已消失")
                    return self.collect_login_rewards()
            elif self.handle_login_bonus():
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
        if phase == "downloading":
            raise TimeoutError("资源下载长时间未检测到进展，请检查网络和磁盘空间")
        if phase in ("retry_title", "preparing"):
            raise TimeoutError(f"{self.APPEAR_TIMEOUT} 秒内未出现 Now Loading，请检查游戏状态和点击权限")
        if updated:
            raise TimeoutError("资源更新后未识别到登录奖励或主页")
        raise TimeoutError(f"Now Loading 在 {self.FINISH_TIMEOUT} 秒内未结束")
