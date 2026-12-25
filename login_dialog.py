"""B 站登录框和协议框会禁用 Unity 主窗口，需单独检测。"""

from time import monotonic, sleep

import psutil
import win32con
import win32gui
import win32process
from ok import _native


def find_login_dialog():
    return _find_dialog("bilibili游戏 登录_弹框", "CNativeLoginDlg_")


def find_agreement_dialog():
    return _find_dialog("bilibili游戏 协议_弹框", "CAgreementDlg_")


def check_agreement():
    if find_agreement_dialog():
        raise RuntimeError("检测到用户协议与隐私政策，必须手动点击“同意”后才能继续")


def _find_dialog(title, class_prefix):
    dialog = win32gui.FindWindow(None, title)
    if not dialog or not win32gui.IsWindowVisible(dialog):
        return None
    game = win32gui.FindWindow("UnityWndClass", "HeavenBurnsRed")
    if not game:
        return None
    if (win32gui.GetWindow(dialog, win32con.GW_OWNER) != game
            or not win32gui.GetClassName(dialog).startswith(class_prefix)):
        return None
    game_pid = win32process.GetWindowThreadProcessId(game)[1]
    dialog_pid = win32process.GetWindowThreadProcessId(dialog)[1]
    platform = psutil.Process(dialog_pid)
    if (platform.ppid() == game_pid and platform.name().lower() == "pcgameplatform.exe"
            and psutil.Process(game_pid).name().lower() == "heavenburnsred.exe"):
        return dialog


def login_position(dialog, engine):
    session = _native.load_native().WGCSession()
    try:
        session.start(dialog, False, True, False)
        session.request()
        frame = session.wait(2)
    finally:
        session.close()
    if frame is None:
        return None
    height, width = frame.shape[:2]
    x, y = int(width * 0.2), int(height * 0.61)
    region = frame[y:int(height * 0.86), x:int(width * 0.8), :3]
    for points, (text, score) in engine.ocr(region)[0] or []:
        if "".join(text.split()) == "登录" and score >= 0.85:
            cx = x + (points[0][0] + points[2][0]) / 2
            cy = y + (points[0][1] + points[2][1]) / 2
            _, _, w, h = win32gui.GetClientRect(dialog)
            return round(cx * w / width), round(cy * h / height)


def click_login(dialog, engine, pause=sleep):
    deadline = monotonic() + 15
    while find_login_dialog() == dialog:
        check_agreement()
        position = login_position(dialog, engine)
        if position:
            break
        if monotonic() >= deadline:
            raise TimeoutError("未识别到 B 站登录按钮")
        pause(0.5)
    else:
        return
    check_agreement()
    if find_login_dialog() != dialog:
        return
    x, y = position
    point = (y << 16) | x
    win32gui.PostMessage(dialog, win32con.WM_MOUSEMOVE, 0, point)
    win32gui.PostMessage(dialog, win32con.WM_LBUTTONDOWN, win32con.MK_LBUTTON, point)
    sleep(0.1)
    if win32gui.IsWindow(dialog):
        win32gui.PostMessage(dialog, win32con.WM_LBUTTONUP, 0, point)
    deadline = monotonic() + 30
    while win32gui.IsWindowVisible(dialog):
        check_agreement()
        if monotonic() >= deadline:
            raise TimeoutError("点击登录后窗口未关闭，请检查登录状态")
        pause(0.5)


if __name__ == "__main__":
    import ctypes

    ctypes.windll.user32.SetProcessDPIAware()
    check_agreement()
    if hwnd := find_login_dialog():
        from onnxocr.onnx_paddleocr import ONNXPaddleOcr

        click_login(hwnd, ONNXPaddleOcr(use_angle_cls=False, use_npu=False))
    else:
        raise SystemExit("未找到炽焰天穹的 B 站登录窗口")
