"""让 Windows 通知和主窗口使用同一名称与图标。"""

import ctypes
import logging
import re
from datetime import datetime
from pathlib import Path
import winreg
from xml.sax.saxutils import escape

from PIL import Image
from ok import og
from ok.notification import TraySystemNotifier
from game_window import game_windows


APP_ID = "ok-hbr.Desktop"
REMINDER_TITLE = "日常提醒"
LOTTERY_RESULT = "扭蛋结果"
LOTTERY_DIR = Path(__file__).resolve().parent / "screenshots" / "lottery"


def save_lottery_result(frame):
    import cv2

    LOTTERY_DIR.mkdir(parents=True, exist_ok=True)
    path = LOTTERY_DIR / (datetime.now().strftime("%Y%m%d-%H%M%S-%f") + ".png")
    image = Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
    image.save(path)
    image.thumbnail((960, 540))
    image.save(path.with_suffix(".jpg"), quality=92)
    return path.name


def reminder_image(message):
    # ok-script 的通知队列只传递字符串，用本轮唯一文件名关联截图。
    names = re.findall(r"^扭蛋结果：(\d{8}-\d{6}-\d{6}\.png)$", message, re.M)
    previews = [(LOTTERY_DIR / name).with_suffix(".jpg") for name in names]
    previews = [path for path in previews if path.is_file()]
    if len(previews) <= 1:
        return previews[0] if previews else None

    sheet = Image.new("RGB", (960, 540 * len(previews)))
    for index, path in enumerate(previews):
        with Image.open(path) as image:
            sheet.paste(image.resize((960, 540)), (0, index * 540))
    target = previews[-1].with_suffix(".summary.jpg")
    sheet.save(target, quality=92)
    return target


def reminder_toast_xml(message):
    # 普通正文共享行数限制。每项使用独立的自适应文本区，长行可换行。
    rows = "".join(
        f'<group><subgroup><text hint-wrap="true">{escape(line)}</text></subgroup></group>'
        for line in message.splitlines()
    )
    if image := reminder_image(message):
        rows += f'<image src="{escape(image.as_uri())}" alt="扭蛋结果"/>'
    return (
        '<toast scenario="reminder"><visual><binding template="ToastGeneric">'
        f'<text>{REMINDER_TITLE}</text>{rows}</binding></visual>'
        '<actions><action activationType="system" arguments="dismiss" content="已查看"/></actions>'
        '</toast>'
    )


def show_daily_reminder(message):
    from winrt.windows.data.xml.dom import XmlDocument
    from winrt.windows.ui.notifications import NotificationSetting, ToastNotification, ToastNotificationManager

    notifier = ToastNotificationManager.create_toast_notifier(APP_ID)
    setting = notifier.setting
    if setting != NotificationSetting.ENABLED:
        raise RuntimeError(setting.name)
    document = XmlDocument()
    document.load_xml(reminder_toast_xml(message))
    notifier.show(ToastNotification(document))


def register_identity(name, icon):
    # Windows 通知来源使用单独的应用标识和 PNG 图标。
    png = icon.parent / "cache" / "notification.png"
    png.parent.mkdir(exist_ok=True)
    if not png.exists() or png.stat().st_mtime_ns < icon.stat().st_mtime_ns:
        with Image.open(icon) as image:
            image.save(png, "PNG")
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, rf"Software\Classes\AppUserModelId\{APP_ID}") as key:
        winreg.SetValueEx(key, "DisplayName", 0, winreg.REG_SZ, name)
        winreg.SetValueEx(key, "IconUri", 0, winreg.REG_SZ, str(png))
    ctypes.oledll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)


class HbrTrayNotifier(TraySystemNotifier):
    def show(self, title, message, error=False):
        if title != REMINDER_TITLE:
            return super().show(title or self.tray.toolTip(), message, error)
        try:
            show_daily_reminder(message)
        except (ImportError, OSError, RuntimeError, ValueError) as exc:
            logging.getLogger(__name__).warning("Windows 日常提醒不可用，改用窗口提醒：%s", exc)
            from PySide6.QtCore import Qt
            from PySide6.QtWidgets import QMessageBox

            # 非模态窗口，不阻塞后续日常任务。
            box = QMessageBox(parent=self.tray.parent())
            box.setModal(False)
            box.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
            box.setWindowTitle(title)
            box.setText(message)
            if image := reminder_image(message):
                from PySide6.QtGui import QPixmap
                box.setIconPixmap(QPixmap(str(image)).scaledToWidth(480))
            box.setStandardButtons(QMessageBox.StandardButton.Ok)
            box.button(QMessageBox.StandardButton.Ok).setText("已查看")
            box.show()
        return True


class HbrApp:
    def __init__(self, exit_event):
        if exit_event is not None:
            exit_event.bind_stop(game_windows)
        self.name = og.config["gui_title"]
        try:
            register_identity(self.name, Path(og.config["gui_icon"]))
        except OSError as exc:
            logging.getLogger(__name__).warning("无法设置 Windows 通知标识：%s", exc)

    def on_show_main_window(self, window):
        icon = window.windowIcon()
        window.tray.setIcon(icon)
        window.tray.setToolTip(self.name)
        window.notification_manager.system_notifier = HbrTrayNotifier(window.tray, icon, icon)
