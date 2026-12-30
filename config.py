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
    "gui_icon": str(Path(__file__).resolve().with_name("oitama.ico")),
    "my_app": ["app_notifications", "HbrApp"],
    "custom_tabs": [["battle_plan_tab", "BattlePlanTab"]],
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
        ["mission_reward", "MissionRewardTask"],
        ["gift_reward", "GiftRewardTask"],
        ["event_deadline", "EventDeadlineTask"],
        ["title_entry", "CloseGameTask"],
        ["daily_routine", "DailyRoutineTask"],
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
