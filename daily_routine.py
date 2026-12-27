"""按顺序执行已开启的日常任务。"""

from daily_stamina import DailyStaminaTask
from event_deadline import EventDeadlineTask
from gift_reward import GIFT_EXPIRY, GiftRewardTask
from home import HomeTask
from idle_reward import IdleRewardTask
from mission_reward import MissionRewardTask
from title_entry import CloseGameTask, TitleEntryTask


class DailyRoutineTask(HomeTask):
    STEPS = (
        ("初始化", TitleEntryTask),
        ("领取时之修炼场(挂机)奖励", IdleRewardTask),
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
        self.info.pop(GIFT_EXPIRY, None)
        steps = [(name, cls) for name, cls in self.STEPS if self.config[name]]
        if not steps:
            self.log_info("未开启任何日常任务，跳过执行")
            return
        for index, (name, cls) in enumerate(steps, 1):
            self.log_info(f"一键日常 {index}/{len(steps)}：{name}")
            task = self.get_task_by_class(cls)
            if task is None:
                raise RuntimeError(f"未找到已注册的任务：{name}")
            # 使用手动任务的配置，由外层 HomeTask.run 统一处理断线并结束流程。
            old_info = task.info
            task.info = self.info
            try:
                task.run_task()
            finally:
                task.info = old_info
        self.log_info("一键日常已完成")
