"""梦幻螺旋，停在队伍确认页。"""
from daily_stamina import BattleTask, RETRY_SOURCES, normalize


FLOORS = ("51F~", *(f"{n-4}F-{n}F" for n in range(50, 0, -5)))
SOURCES = (*RETRY_SOURCES, "日常体力")


def floor_label(text):
    label = normalize(text).replace("～", "~").replace("–", "-")
    return "51F~" if label == "51F" else label


class DreamSpiralTask(BattleTask):
    TICKET_LABEL = "废域入场券"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "梦幻螺旋"
        self.description = "选择层数和消耗源，确认 1 倍奖励后停在队伍页，不出击。"
        self.default_config.update({"层数": FLOORS[0], "消耗源": "体力石"})
        self.config_type.update({"层数": {"options": list(FLOORS)}, "消耗源": {"options": list(SOURCES)}})

    def visible_floors(self):
        return {label: b for b in self.read(0, 100, 1280, 590)
                if (label := floor_label(b.name)) in FLOORS}

    def select_floor(self, target):
        self.require(lambda: self.text_at(95, 10, 250, 55) == "梦幻螺旋", "未进入梦幻螺旋")
        for _ in FLOORS:
            cards = self.require(self.visible_floors, "未识别到梦幻螺旋楼层")
            if target in cards:
                box = cards[target]
                self.precise_click(box.x + box.width // 2, box.y + box.height // 2)
                return
            indices = list(map(FLOORS.index, cards))
            if min(indices) < FLOORS.index(target) < max(indices):
                break
            lower = FLOORS.index(target) > max(indices)
            self.drag_line(300 if lower else 930, 520, 930 if lower else 300, 520)
            # 鼠标移动可能提前结束拖动，待地图稳定后重新定位。
            self.sleep(0.5)
        raise RuntimeError(f"未找到梦幻螺旋 {target}")

    def prepare_team(self, target, source):
        self.select_floor(target)
        self.require(lambda: floor_label(self.text_at(720, 96, 950, 150)) == target
                     and self.text_at(740, 545, 925, 615) == "挑战", f"未确认 {target} 挑战详情")
        self.tap(834, 580)
        self.require(lambda: "选择要使用的道具" in self.text_at(470, 189, 805, 243), "未进入道具选择窗口")
        if not self.confirm_stamina(source):
            return
        self.require(lambda: self.matched_cost(source) == 1, "未确认所选资源及 1 倍奖励")
        self.tap(802, 618)
        self.require(self.team_visible, "未进入队伍确认页", 20)

    def run_task(self):
        target, source = self.config["层数"], self.config["消耗源"]
        if target not in FLOORS or source not in SOURCES:
            raise ValueError("请检查层数和消耗源设置")
        self.require(self.on_home, "未识别到主页，未操作")
        self.open_dungeon("梦幻螺旋")
        self.prepare_team(target, "体力" if source == "日常体力" else source)
