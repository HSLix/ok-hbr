"""通过国服 PC 启动器进入游戏，避免直接运行同名的 Unity 程序。"""

from pathlib import Path
import subprocess
from time import monotonic, sleep

import psutil
import win32con
import win32gui
import win32process
from ok import _native


def launcher_path(game_path):
    if not game_path:
        raise RuntimeError("缺少游戏路径，请先通过 PC 启动器手动进入游戏并连接一次")
    game = Path(game_path)
    if game.name.lower() != "heavenburnsred.exe" or game.parent.name.lower() != "heavenburnsred game":
        raise RuntimeError(f"无法从游戏路径定位 PC 启动器：{game}")
    launcher = game.parent.parent / game.name
    if not launcher.is_file() or launcher.resolve() == game.resolve():
        raise RuntimeError(f"未找到独立的 PC 启动器：{launcher}")
    return launcher


def find_launcher(path):
    windows = []

    def collect(hwnd, _):
        if not win32gui.IsWindowVisible(hwnd):
            return
        try:
            _, _, w, h = win32gui.GetClientRect(hwnd)
            if w < 600 or h < 350:
                return
            pid = win32process.GetWindowThreadProcessId(hwnd)[1]
            if Path(psutil.Process(pid).exe()) == path:
                windows.append((w * h, hwnd))
        except (psutil.Error, win32gui.error):
            return

    win32gui.EnumWindows(collect, None)
    return max(windows)[1] if windows else None


def launcher_button(hwnd, engine):
    session = _native.load_native().WGCSession()
    try:
        session.start(hwnd, False, True, False)
        session.request()
        frame = session.wait(2)
    except RuntimeError as exc:
        if "GPU readback timed out" not in str(exc):
            raise
        return None
    finally:
        session.close()
    if frame is None:
        return None
    height, width = frame.shape[:2]
    x, y = width // 2, height // 2
    matches = []
    for points, (text, score) in engine.ocr(frame[y:, x:, :3])[0] or []:
        label = "".join(text.split())
        if score < 0.8:
            continue
        if label in ("立即更新", "开始下载", "立即安装"):
            raise RuntimeError(f"PC 启动器显示「{label}」，请完成更新或安装后重试")
        if label in ("打开游戏", "开始游戏", "开始更新"):
            cx = x + (points[0][0] + points[2][0]) / 2
            cy = y + (points[0][1] + points[2][1]) / 2
            _, _, w, h = win32gui.GetClientRect(hwnd)
            matches.append((label, (round(cx * w / width), round(cy * h / height))))
    return matches[0] if len(matches) == 1 else None


def open_game(task):
    if win32gui.FindWindow("UnityWndClass", "HeavenBurnsRed"):
        return
    manager = task.executor.device_manager
    device = manager.get_preferred_device() or {}
    game = device.get("full_path") or manager.config.get("pc_full_path")
    path = launcher_path(game)
    deadline = monotonic() + 60
    launched = False
    updating = False
    retry_at = None
    while not win32gui.FindWindow("UnityWndClass", "HeavenBurnsRed"):
        if retry_at is not None:
            # 退出游戏后的自动检查和更新解压期间都可能提前显示「打开游戏」。
            if any(p.info["exe"] and Path(p.info["exe"]) == Path(game)
                   for p in psutil.process_iter(["exe"])):
                return
            if monotonic() < retry_at:
                task.sleep(1)
                continue
        if monotonic() >= deadline:
            if updating:
                raise TimeoutError("等待更新完成超时，请检查 PC 启动器的更新进度")
            raise TimeoutError("未识别到 PC 启动器的「打开游戏」「开始游戏」或「开始更新」，请检查启动器状态")
        hwnd = find_launcher(path)
        if not hwnd:
            if not launched:
                task.log_info(f"打开 PC 启动器：{path}")
                try:
                    subprocess.Popen([str(path)], cwd=path.parent)
                except OSError as exc:
                    if getattr(exc, "winerror", None) == 740:
                        raise RuntimeError("PC 启动器需要管理员权限，请用 start-gui.bat 启动脚本") from exc
                    raise
                launched = True
        elif win32gui.IsIconic(hwnd):
            win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
        elif button := launcher_button(hwnd, task.executor.ocr_lib()):
            label, position = button
            if updating and label == "开始更新":
                task.sleep(2)
                continue
            if win32gui.FindWindow("UnityWndClass", "HeavenBurnsRed"):
                return
            if find_launcher(path) != hwnd:
                continue
            task.log_info(f"点击 PC 启动器的「{label}」，位置 {position}")
            x, y = position
            point = (y << 16) | x
            try:
                win32gui.PostMessage(hwnd, win32con.WM_MOUSEMOVE, 0, point)
                win32gui.PostMessage(hwnd, win32con.WM_LBUTTONDOWN, win32con.MK_LBUTTON, point)
                sleep(0.1)
                win32gui.PostMessage(hwnd, win32con.WM_LBUTTONUP, 0, point)
            except win32gui.error as exc:
                if exc.winerror == 5:
                    raise RuntimeError(f"已识别「{label}」，但 Windows 拒绝点击，请以管理员权限运行脚本") from exc
                raise
            if label != "开始更新":
                if retry_at is not None:
                    return
                retry_at = monotonic() + 10
                deadline = max(deadline, retry_at + 30)
                continue
            updating = True
            deadline = monotonic() + 30 * 60
            task.log_info("等待 PC 启动器更新完成，最多等待 30 分钟")
        task.sleep(2 if updating else 0.5)
