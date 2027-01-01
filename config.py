import sys
import tomllib
from pathlib import Path


def _ensure_gui_admin():
    # 只处理 python -m ok gui，导入配置、独立 MCP 和命令行任务保持原行为。
    if sys.platform != "win32" or sys.argv[1:2] != ["gui"]:
        return
    if getattr(sys.modules["__main__"].__spec__, "name", None) != "ok.__main__":
        return

    import os
    import subprocess
    import win32api
    from ctypes import windll

    if windll.shell32.IsUserAnAdmin():
        return
    args = subprocess.list2cmdline(["-m", "ok", *sys.argv[1:]])
    try:
        win32api.ShellExecute(0, "runas", sys.executable, args, os.getcwd(), 1)
    except win32api.error as exc:
        raise SystemExit(f"管理员启动已取消或失败（Windows 错误 {exc.winerror}）") from exc
    raise SystemExit(0)


_ensure_gui_admin()

with Path(__file__).resolve().with_name("pyproject.toml").open("rb") as project_file:
    PROJECT_VERSION = tomllib.load(project_file)["project"]["version"]

config = {
    "version": PROJECT_VERSION,
    "mirrorchyan_rid": "ok-hbr",
    "gui_title": "ok-hbr",
    "links": {
        "default": {
            "github": "https://github.com/HSLix/ok-hbr",
            "download": "https://github.com/HSLix/ok-hbr/releases/latest",
        },
    },
    "about": (
        "ok-hbr 是基于 ok-script 开发的《炽焰天穹》国服 PC 端日常助手，免费提供，与游戏官方无关。"
        "<br>画面识别可能出错。游戏更新后，使用体力石或入场券前请先留意执行情况。"
        '<br><a href="https://github.com/HSLix/ok-hbr#readme">使用说明</a> · '
        '<a href="https://github.com/HSLix/ok-hbr/issues">问题反馈</a>'
    ),
    "gui_icon": str(Path(__file__).resolve().with_name("oitama.ico")),
    "my_app": ["app_notifications", "HbrApp"],
    "custom_tabs": [
        ["task_tabs", "DailyTab"],
        ["task_tabs", "FarmingTab"],
        ["battle_plan_tab", "BattlePlanTab"],
    ],
    "game_name": "炽焰天穹",
    "ocr": {"default": {"lib": "onnxocr", "params": {"use_npu": False}}},
    "onetime_tasks": [
        ["title_entry", "TitleEntryTask"],
        ["idle_reward", "IdleRewardTask"],
        ["weekly_pack", "WeeklyPackTask"],
        ["daily_draw", "DailyDrawTask"],
        ["daily_stamina", "DailyStaminaTask"],
        ["daily_stamina", "RepeatOrbTask"],
        ["dream_spiral", "DreamSpiralTask"],
        ["encounter", "EncounterTask"],
        ["arts_battle", "ArtsBattleTask"],
        ["mission_reward", "MissionRewardTask"],
        ["gift_reward", "GiftRewardTask"],
        ["event_deadline", "EventDeadlineTask"],
        ["title_entry", "CloseGameTask"],
        ["daily_routine", "DailyRoutineTask"],
        ["battle_task", "CurrentBattleTask"],
    ],
    "windows": {
        # B 站启动器与游戏本体同名，额外限定实测的 Unity 主窗口。
        "exe": ["HeavenBurnsRed.exe"],
        "title": "HeavenBurnsRed",
        "hwnd_class": "UnityWndClass",
        "start_exe": False,  # 仅在「初始化」中按需启动游戏。
        "capture_method": ["WGC", "BitBlt"],
        "interaction": "PostMessage",
    },
}
