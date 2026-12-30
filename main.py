"""打包版和 Windows 计划任务的入口，保留框架的 -t 和 -e 参数。"""

import os


def main():
    from pyappify import is_package_install

    # 源码运行不接管快捷方式，安装版和便携版沿用框架的更新设置。
    if not is_package_install():
        os.environ["OK_DISABLE_PYAPPIFY"] = "1"
    from ok import OK
    from config import config

    OK({**config, "gui": {"type": "qt"}}).start()


if __name__ == "__main__":
    main()
