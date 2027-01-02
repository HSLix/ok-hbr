"""按顺序执行已开启的日常任务。"""

from app_notifications import LOTTERY_RESULT, REMINDER_TITLE
from daily_draw import DailyDrawTask
from daily_stamina import DailyStaminaTask
from event_deadline import EventDeadlineTask
from gift_reward import GIFT_EXPIRY, GiftRewardTask
from home import HomeTask
from idle_reward import IdleRewardTask
from mission_reward import MissionRewardTask
from title_entry import IN_DUNGEON, CloseGameTask, TitleEntryTask, in_dungeon
from weekly_pack import WeeklyPackTask


class DailyRoutineTask(HomeTask):
    STEPS = (
        ("初始化", TitleEntryTask),
        ("领取时之修炼场(挂机)奖励", IdleRewardTask),
        ("自动领取每周免费礼包", WeeklyPackTask),
        ("每日免费抽卡", DailyDrawTask),
        ("日常体力消耗", DailyStaminaTask),
        ("领取任务奖励", MissionRewardTask),
        ("领取礼物", GiftRewardTask),
        ("检查活动截止", EventDeadlineTask),
        ("关闭游戏", CloseGameTask),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "一键日常"
        self.support_schedule_task = True
        self.description = "按顺序执行开启的任务，沿用各手动任务的配置。关闭初始化时请从主页开始。"
        self.default_config = {name: True for name, _ in self.STEPS}

    def run_task(self):
        self.info.pop("跳过原因", None)
        self.info.pop(GIFT_EXPIRY, None)
        self.info.pop(LOTTERY_RESULT, None)
        steps = [(name, cls) for name, cls in self.STEPS if self.config[name]]
        if not steps:
            self.log_info("未开启任何日常任务，跳过执行")
            return
        if not self.config["初始化"] and in_dungeon(self):
            return self.skip_dungeon()
        for index, (name, cls) in enumerate(steps, 1):
            self.log_info(f"一键日常 {index}/{len(steps)}：{name}")
            task = self.get_task_by_class(cls)
            if task is None:
                raise RuntimeError(f"未找到已注册的任务：{name}")
            # 使用手动任务的配置，由外层 HomeTask.run 统一处理断线并结束流程。
            old_info = task.info
            task.info = self.info
            try:
                result = task.run_task()
            finally:
                task.info = old_info
            if cls is TitleEntryTask and result is IN_DUNGEON:
                return self.skip_dungeon()
        if not self.config["检查活动截止"] and (image := self.info.get(LOTTERY_RESULT)):
            self.notification(f"{LOTTERY_RESULT}：{image}", title=REMINDER_TITLE, tray=True)
        self.log_info("一键日常已完成")

    def skip_dungeon(self):
        message = "正在废域探索中，已跳过本次一键日常。请结束探索后重新执行。"
        self.log_info(message)
        self.info_set("跳过原因", "废域探索中")
        if image := self.info.get(LOTTERY_RESULT):
            message += f"\n{LOTTERY_RESULT}：{image}"
        self.notification(message, title=REMINDER_TITLE, tray=True)
