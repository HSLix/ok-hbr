"""打包版和 Windows 计划任务的入口，保留框架的 -t 和 -e 参数。"""

import os


def configure_windows_capture():
    from ok.util import win32_window

    build = win32_window.WINDOWS_BUILD_NUMBER
    if not 18362 <= build < 20348:
        return

    # ok-script 3.0.34 的可用性检查使用单独导入的常量。
    # 仅改探测门槛，保留 ok.util.window 中关闭边框的 20348 门槛。
    win32_window.WGC_NO_BORDER_MIN_BUILD = 18362
    if build < 19041:
        from ok.rotypes.Windows.Graphics.Capture import GraphicsCaptureSession

        # 1903/1909 没有 Session2，Python 后端仍会写入鼠标捕获设置。
        GraphicsCaptureSession.IsCursorCaptureEnabled = property(lambda self: True,
                                                                 lambda self, enabled: None)


def main():
    from pyappify import is_package_install

    # 源码运行不接管快捷方式，安装版和便携版沿用框架的更新设置。
    if not is_package_install():
        os.environ["OK_DISABLE_PYAPPIFY"] = "1"
    from ok import OK
    if os.name == "nt":
        configure_windows_capture()
    from config import config

    OK({**config, "gui": {"type": "qt"}}).start()


if __name__ == "__main__":
    main()
