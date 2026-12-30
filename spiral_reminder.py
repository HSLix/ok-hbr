from concurrent.futures import Future
from pathlib import Path

from PySide6.QtCore import QThread, QTimer, Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout,
)

SETTING_HINT = "废域设定「保存在废域战斗结束时的队伍排列」必须设为 OFF。"
SETTING_PATH = "主页 → 菜单 → 设定 → 游戏设定 → 废域"


class SpiralReminder(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("首次使用梦幻螺旋")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(14)
        layout.addWidget(QLabel("为确保出击队伍及角色站位正确，请先检查游戏设定。"))
        layout.addWidget(QLabel(SETTING_PATH))
        layout.addWidget(QLabel(f"<b>{SETTING_HINT}</b>"))
        image = QPixmap(str(Path(__file__).with_name("spiral_setting.png")))
        if not image.isNull():
            preview = QLabel()
            width = min(720, self.screen().availableGeometry().width() - 90)
            preview.setPixmap(image.scaledToWidth(width, Qt.SmoothTransformation))
            layout.addWidget(preview)
        self.checked = QCheckBox("我已确认上述设置为 OFF")
        layout.addWidget(self.checked)
        buttons = QHBoxLayout()
        buttons.addStretch()
        cancel = QPushButton("取消启动")
        cancel.clicked.connect(self.reject)
        buttons.addWidget(cancel)
        self.start = QPushButton("确认并启动")
        self.start.setEnabled(False)
        self.checked.toggled.connect(self.start.setEnabled)
        self.start.clicked.connect(self.accept)
        buttons.addWidget(self.start)
        layout.addLayout(buttons)


def confirm_setting():
    app = QApplication.instance()
    if not isinstance(app, QApplication):
        raise RuntimeError(f"{SETTING_PATH}。{SETTING_HINT}请先在 GUI 中启动梦幻螺旋并确认。")

    # 任务在工作线程执行，所有控件都在 Qt 主线程创建和销毁。
    result = Future()

    def show_dialog():
        try:
            dialog = SpiralReminder(app.activeWindow())
            accepted = dialog.exec() == QDialog.Accepted and dialog.checked.isChecked()
            dialog.deleteLater()
            result.set_result(accepted)
        except Exception as exc:
            result.set_exception(exc)

    if QThread.currentThread() == app.thread():
        show_dialog()
    else:
        QTimer.singleShot(0, app, show_dialog)
    return result.result()
