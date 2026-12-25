"""供 ok-script 的 Windows 计划任务调用，保留框架的 -t 和 -e 参数。"""

import os


def main():
    os.environ["OK_DISABLE_PYAPPIFY"] = "1"
    from ok import OK
    from config import config

    OK({**config, "gui": {"type": "qt"}}).start()


if __name__ == "__main__":
    main()
