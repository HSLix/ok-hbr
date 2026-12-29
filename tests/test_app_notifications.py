import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, call, patch

from PIL import Image
import numpy as np
from app_notifications import save_lottery_result, reminder_toast_xml

from app_notifications import APP_ID, HbrApp, register_identity
from config import config


class NotificationTests(unittest.TestCase):
    def test_only_current_result_in_reminder(self):
        with TemporaryDirectory() as folder, patch("app_notifications.LOTTERY_DIR", Path(folder)):
            name = save_lottery_result(np.zeros((720, 1280, 3), dtype=np.uint8))
            self.assertTrue((Path(folder) / name).is_file())
            preview = (Path(folder) / name).with_suffix(".jpg")
            self.assertIn(preview.as_uri(), reminder_toast_xml(f"活动信息\n扭蛋结果：{name}"))
            self.assertNotIn("<image", reminder_toast_xml("活动信息"))
    @patch("app_notifications.ctypes.oledll.shell32.SetCurrentProcessExplicitAppUserModelID")
    @patch("app_notifications.winreg")
    def test_windows_identity(self, registry, set_id):
        with TemporaryDirectory() as folder:
            icon = Path(folder) / "oitama.ico"
            icon.write_bytes(Path(config["gui_icon"]).read_bytes())
            register_identity(config["gui_title"], icon)
            set_id.assert_called_once_with(APP_ID)
            values = {c.args[1]: c.args[-1] for c in registry.SetValueEx.call_args_list}
            self.assertEqual(values["DisplayName"], "ok-hbr")
            with Image.open(values["IconUri"]) as png, Image.open(icon) as source:
                self.assertEqual(png.format, "PNG")
                self.assertEqual(png.tobytes(), source.tobytes())

    @patch("app_notifications.og.config", config)
    @patch("app_notifications.register_identity")
    def test_tray_uses_window_icon_and_preserves_titles(self, register):
        app = HbrApp(None)
        register.assert_called_once_with("ok-hbr", Path(config["gui_icon"]))
        window = Mock()
        app.on_show_main_window(window)
        icon = window.windowIcon()
        window.tray.setIcon.assert_called_once_with(icon)
        window.tray.setToolTip.assert_called_once_with("ok-hbr")
        window.tray.toolTip.return_value = "ok-hbr"
        notifier = window.notification_manager.system_notifier
        notifier.show("", "活动截止")
        notifier.show("任务失败", "未返回主页", True)
        self.assertEqual(window.tray.showMessage.call_args_list, [
            call("ok-hbr", "活动截止", icon, 5000),
            call("任务失败", "未返回主页", icon, 5000),
        ])
