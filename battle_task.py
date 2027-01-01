"""只接管本次战斗，执行快照由战斗方案页传入。"""
from dataclasses import dataclass
from time import monotonic
from queue import SimpleQueue

from ok.task.exceptions import TaskDisabledException

from battle_player import BattleError, BattlePlayer
from daily_stamina import BattleTask, normalize

END_WORDS = ("积分结果", "最终分数", "合计分数", "恒星战成果")


@dataclass(frozen=True)
class Request:
    name: str
    rounds: tuple
    start: int
    partners: dict
    background: bool
    events: SimpleQueue


class CurrentBattleTask(BattleTask):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "当前战斗排轴"
        self.visible = False
        self.request = None

    def finished(self):
        now = monotonic()
        if now < self.next_scan:
            return False
        self.next_scan = now + 1
        text = normalize("".join(b.name for b in self.read(0, 0, 1280, 720)))
        for word in END_WORDS:
            if word in text:
                self.reason = f"OCR 命中结算关键词「{word}」，已停止排轴"
                self.log_info(self.reason)
                return True
        return False

    def run(self):
        req, self.request = self.request, None
        if req is None:
            raise BattleError("请从战斗方案页面启动")
        self.next_scan = 0
        self.reason = ""
        row = req.start

        def progress(index, message, slot=0, waiting=False):
            nonlocal row
            row = req.start + index
            req.events.put(("running", row, message, slot, waiting))
            self.log_info(f"第 {row+1} 行 · {message}")

        try:
            self.log_info(f"执行「{req.name}」，从第 {row+1} 行开始")
            player = BattlePlayer(self, self.finished, req.partners, background=req.background)
            if req.background:
                player.background_window()
            if self.text_at(185, 15, 315, 69).replace("0", "O") != "AUTOOFF" or not player.ready():
                if self.finished():
                    req.events.put(("ended", row, self.reason, 0, False))
                    return
                raise BattleError("请关闭 AUTO，停在「开始行动」界面")
            if player.play(req.rounds[row:], progress):
                req.events.put(("done", row, "排轴执行完毕，已交还控制", 0, False))
            else:
                req.events.put(("ended", row, self.reason, 0, False))
        except TaskDisabledException:
            req.events.put(("stop", row, "已停止，请核对站位和已选择的技能", 0, False))
            raise
        except Exception as exc:
            req.events.put(("error", row, str(exc), 0, False))
            raise
