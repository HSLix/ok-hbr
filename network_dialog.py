import re


OK = re.compile(r"^\s*O\s*K\s*$", re.I)


class UnknownGameError(RuntimeError):
    pass


class RepeatedDisconnect(RuntimeError):
    pass


def dismiss_network_dialog(task, *, repeated=False):
    lines = task.ui_ocr(x=0.22, y=0.37, to_x=0.78, to_y=0.58, target_height=1080)
    text = "".join("".join(line.name for line in lines).split())
    if "未知错误" in text:
        raise UnknownGameError("检测到未知错误")
    if "连接不到网络" not in text:
        return None
    if repeated:
        raise RepeatedDisconnect("连接不到网络已达到重启次数阈值")

    buttons = task.ui_ocr(x=0.37, y=0.69, to_x=0.63, to_y=0.84,
                       match=OK, target_height=1080)
    if len(buttons) != 1:
        raise RuntimeError("连接不到网络，未识别到唯一的 OK 按钮，停止操作")
    button = buttons[0]
    task.log_info("连接不到网络，点击 OK")
    task.precise_click(button.x + button.width // 2, button.y + button.height // 2)
    task.sleep(1)
    return "连接不到网络，已点击 OK"
