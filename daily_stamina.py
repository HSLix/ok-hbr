"""日常体力消耗和光球 Boss 重复刷取。"""

import re

import cv2
import numpy as np

from viewport import Viewport
from reward import highlighted

from home import HomeTask


GROUPS = (
    ("暴击光球", "复活光球", "驱动光球", "防护光球", "强攻光球"),
    ("集中光球", "填充光球", "治愈光球", "软化光球", "衰灭光球"),
    tuple(f"加重光球（{element}）" for element in "冰雷火暗光"),
    ("硬身光球", "奋勇光球", "高昂光球"),
)
ORB_GROUP = {name: i for i, group in enumerate(GROUPS) for name in group}
LEVELS = [f"等级{i}" for i in range(1, 5)]
RETRY_SOURCES = ("入场券", "体力石", "备用体力")
ITEM_X = {"入场券": 301, "体力石": 527, "备用体力": 753, "体力": 979}
RETRY_LIMIT = 5
EVENT_PRISM = "当期活动棱镜战（跳过）"
PRISM = "棱镜战（跳过）"
GEM_PRISM = "宝石棱镜战（跳过）"
PRISM_BOSSES = ("深渊重锤", "钻石眼魔", "针嘴鸟")
GEMS = {
    "群山重锤": "红宝石", "冰雹马": "蓝宝石", "石柱像T": "黄玉",
    "坚甲皓珠": "珍珠", "掩面死神O": "缟玛瑙", "阿拉克尼巨蛛A": "亚历山大石",
}
GEM_CHOICES = {f"{boss}（{gem}）": boss for boss, gem in GEMS.items()}
PRISM_LEVELS = [f"等级{i}" for i in range(1, 11)]
GEM_LEVELS = [f"等级{i}" for i in range(8, 14)]
SPIDER_LEVELS = [f"等级{i}" for i in range(13, 17)]
DUNGEON = "废域（跳过）"
HALLS = ("炎之回廊", "冰之回廊", "雷之回廊", "光之回廊", "暗之回廊", "黄金跳虫巢穴")
SKIP_TIMEOUT = 5


def normalize(text):
    return re.sub(r"[\s()（）]", "", text).upper()


def prism_label(text):
    text = re.sub(r"^.?幻影.?", "", normalize(text)).replace("：", "").replace(":", "")
    return re.sub(r"掩面死神[〇Ο0]", "掩面死神O", text)


def prism_rows_by_name(boxes, viewport, levels=False):
    rows = {}
    for box in boxes:
        name = prism_label(box.name)
        if levels:
            match = re.fullmatch(r"LV[.．]?(\d+)", name)
            if not match:
                continue
            name = "等级" + match[1]
        y = round(viewport.logical_y(box.y + box.height / 2))
        if 95 <= y <= 660:
            rows[name] = y
    return rows


def visible_cards(boxes):
    # 加重光球的属性可能单独成框，按横坐标拼接，同时保留名称的位置。
    boxes = sorted(boxes, key=lambda box: box.x)
    cards = {}
    for i, box in enumerate(boxes):
        text = normalize(box.name)
        if text == "加重光球" and i + 1 < len(boxes):
            text += normalize(boxes[i + 1].name)
        for name in ORB_GROUP:
            if normalize(name) == text:
                cards[name] = box.x + box.width // 2
    return cards


RETRY_INTERVAL = 3
MAX_RECLICKS = 5


class BattleTask(HomeTask):
    # 只有启用界面重试的任务才会补点。
    retry_transition = None
    REQUIRE_MAXIMUM = False
    TICKET_LABEL = "光球BOSS入场券"

    def text_at(self, *region):
        return normalize("".join(b.name for b in sorted(self.read(*region), key=lambda b: b.x)))

    def require(self, condition, message, timeout=10):
        result = self.wait_for_screen(condition, time_out=timeout, settle_time=0.3)
        if not result:
            raise RuntimeError(message)
        return result


    def open_dungeon(self, kind):
        self.tap(911, 640)
        if self.retry_transition:
            self.require(self.retry_transition(lambda: self.text_at(867, 303, 985, 348) == "废域",
                         self.on_home, lambda _: self.tap(911, 640)), "未找到废域入口")
        self.open_dungeon_from_battle_menu(kind)

    def open_dungeon_from_battle_menu(self, kind):
        self.require(lambda: self.text_at(867, 303, 985, 348) == "废域", "未找到废域入口")
        def entered():
            return self.text_at(90, 12, 188, 54) == "废域"

        self.tap(915, 327)
        check = entered
        if self.retry_transition:
            check = self.retry_transition(entered, lambda: self.text_at(867, 303, 985, 348) == "废域",
                                          lambda _: self.tap(915, 327))
        self.require(check, "未进入废域")

        def categories():
            return {normalize(b.name).replace("強", "强"): b for b in self.read(0, 180, 1280, 290)}

        def choose(item):
            self.precise_click(item.x + item.width // 2, self.viewport.point(0, 330)[1])

        # 上次停留在更右侧的废域时，先向左翻回目标分类。
        for _ in range(5):
            cards = self.require(categories, "未识别到废域分类")
            if kind in cards:
                choose(cards[kind])
                if self.retry_transition:
                    self.require(self.retry_transition(lambda: self.text_at(95, 10, 250, 55) == kind,
                                 lambda: entered() and categories().get(kind), choose), f"未进入{kind}")
                return
            if "强化回廊" in cards:
                break
            def changed():
                current = categories()
                return current and current.keys() != cards.keys()

            self.tap(395, 325)
            if self.retry_transition:
                self.require(self.retry_transition(changed, lambda: entered() and categories().keys() == cards.keys(),
                             lambda _: self.tap(395, 325)), "废域分类未切换")
            else:
                self.require(changed, "废域分类未切换", 5)
        raise RuntimeError(f"未找到{kind}")

    def confirm_stamina(self, source="体力"):
        x = ITEM_X[source]
        label = self.TICKET_LABEL if source == "入场券" else source

        def item_visible():
            return self.text_at(x - 95, 382, x + 95, 423) == label

        def selected():
            return self.text_at(x - 60, 262, x + 63, 309) == "已选择"

        self.require(item_visible, f"未找到{source}")
        amount = self.text_at(x - 9, 418, x + 61, 457)
        if not amount.isdecimal():
            raise RuntimeError(f"无法识别{source}数量，停止挑战")
        amount = int(amount)
        self.normal_stamina = amount if source == "体力" else None
        if amount == 0:
            if source != "体力":
                raise RuntimeError(f"{source}不足，停止挑战")
            self.log_info("普通体力为零，跳过本次任务")
            self.require(lambda: self.text_at(349, 548, 554, 618) == "取消", "未找到道具窗口取消按钮")
            self.tap(452, 582)
            return False
        def ready():
            return selected() and item_visible() and self.text_at(720, 548, 921, 618) == "OK"

        check = ready
        if not selected():
            self.tap(x, 350)
            if self.retry_transition:
                check = self.retry_transition(ready, lambda: item_visible() and not selected(),
                                              lambda _: self.tap(x, 350))
        self.require(check, f"未确认已选择{source}")
        self.tap(824, 584)
        return True

    def at_maximum(self, dy=0):
        # 达到上限时右侧双箭头由紫色变灰。取按钮内部，避开边框。
        frame = self.frame
        button = Viewport.from_frame(frame).crop(frame, 959, 494 + dy, 995, 531 + dy)
        return 75 < button.mean() < 165 and (np.ptp(button, axis=2) < 15).mean() > 0.85

    def multiplier_dialog(self, source):
        # 兼容废域与光球的纵向偏移，避开上方掉落道具的数量。
        label = self.TICKET_LABEL if source == "入场券" else source
        return (self.text_at(455, 451, 628, 552) == "奖励倍率"
                and self.text_at(298, 376, 600, 454) == label
                and self.text_at(708, 578, 898, 659) == "OK")

    def matched_cost(self, source, dy=0):
        if not self.multiplier_dialog(source) or (self.REQUIRE_MAXIMUM and not self.at_maximum(dy)):
            return None
        cost = re.fullmatch(r"消耗数([1-9]\d*)", self.text_at(611, 376, 738, 454))
        multiplier = self.text_at(660, 450, 773, 552)
        if cost and multiplier in ("×" + cost[1], "X" + cost[1]):
            return int(cost[1])

    def team_visible(self):
        return (self.text_at(545, 626, 737, 695) == "出击"
                and "自动编队" in self.text_at(560, 116, 734, 164))


CURRENT_TEAM = "当前队伍"
TEAM_OPTIONS = (CURRENT_TEAM, *(str(i) for i in range(1, 21)))


def selected_team(frame):
    if frame is None:
        return None
    vp = Viewport.from_frame(frame)
    # 只缩放顶部圆点栏，坐标转回逻辑像素后可直接用于 tap。
    strip = cv2.resize(vp.crop(frame, 180, 36, 1120, 69), (940, 33),
                       interpolation=cv2.INTER_AREA)
    gray = cv2.cvtColor(strip, cv2.COLOR_BGR2GRAY)
    circles = cv2.HoughCircles(gray, cv2.HOUGH_GRADIENT, 1, 30, param1=70,
                               param2=8, minRadius=5, maxRadius=10)
    if circles is None:
        return None
    dots = sorted((int(x + 0.5), int(y + 0.5)) for x, y, _ in circles[0]
                  if abs(y - 16) <= 4)
    # 四组各五队，右侧可能另有蓝色圆点。缺点或错位时不能按序号点击。
    if len(dots) not in (20, 21):
        return None
    for i in range(1, len(dots)):
        gap = 54 if i % 5 == 0 else 41
        if abs(dots[i][0] - dots[i - 1][0] - gap) > 5:
            return None
    bright = [i for i, (x, y) in enumerate(dots[:20], 1)
              if gray[y-3:y+3, x-3:x+3].mean() > 225]
    if len(bright) != 1:
        return None
    return bright[0], [(x + 180, y + 36) for x, y in dots[:20]]


class TeamBattleTask(BattleTask):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.default_config["队伍选择"] = CURRENT_TEAM
        self.config_type["队伍选择"] = {"options": list(TEAM_OPTIONS)}
        self.config_description["队伍选择"] = "对应队伍页顶部从左到右的第 1 至 20 个圆点。"

    def select_team(self, page_visible, choice=None):
        if choice is None:
            choice = (self.config or {}).get("队伍选择", CURRENT_TEAM)
        if choice == CURRENT_TEAM:
            return
        if choice not in TEAM_OPTIONS:
            raise ValueError("请检查队伍选择设置")
        number = int(choice)
        current, dots = self.require(lambda: selected_team(self.frame), "未识别到当前队伍")
        if current == number:
            return
        def target_selected():
            team = selected_team(self.frame)
            return team and team[0] == number

        # 点击偶尔未生效，仅在仍处于原队伍页时重试同一圆点。
        attempts = 1 + MAX_RECLICKS if self.retry_transition else 3
        for attempt in range(attempts):
            self.tap(*dots[number - 1])
            if self.wait_for_screen(target_selected, time_out=RETRY_INTERVAL if self.retry_transition else 2,
                                    settle_time=0.3):
                break
            team = selected_team(self.frame)
            if attempt == attempts - 1 or not page_visible() or not team or team[0] != current:
                raise RuntimeError(f"未确认切换到第 {number} 队，停止操作")
            dots = team[1]
        self.require(lambda: page_visible() and target_selected(),
                     f"未确认第 {number} 队的队伍页，停止操作")


class OrbTask(TeamBattleTask):

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.normal_stamina = None
        self.default_config.update({"光球种类": "暴击光球", "难度": "等级4"})
        self.config_type.update({
            "光球种类": {"options": list(ORB_GROUP)},
            "难度": {"options": LEVELS},
        })

    def open_list(self):
        self.tap(911, 640)
        self.require(lambda: "光球BOSS" in self.text_at(866, 590, 1045, 631),
                     "强化 / 养成菜单中未找到光球 Boss")
        self.tap(944, 610)
        self.require(lambda: "光球技能" in self.text_at(1010, 20, 1265, 83),
                     "未进入光球 Boss 列表", timeout=20)

    def select_orb(self, orb):
        index = ORB_GROUP[orb]
        group = GROUPS[index]
        self.tap(208 + index * 288, 128)
        seen = set()

        def read_group():
            cards = visible_cards(self.read(74, 526, 1205, 582))
            if cards and cards.keys() <= set(group) and tuple(cards) not in seen:
                return cards

        # 分类标签切换大类，左右三角只翻动当前分类。
        for _ in range(len(group)):
            cards = self.require(read_group, f"无法在光球 Boss 第 {index + 1} 类找到{orb}", 5)
            if orb in cards:
                self.precise_click(cards[orb], self.viewport.point(0, 400)[1])
                return
            seen.add(tuple(cards))
            positions = [group.index(name) for name in cards]
            if group.index(orb) < min(positions):
                self.tap(40, 360)
            elif group.index(orb) > max(positions):
                self.tap(1240, 360)
            else:
                break
        raise RuntimeError(f"未能定位{orb}")

    def read_level(self, orb):
        match = re.fullmatch(r"等级(\d+)", self.text_at(775, 115, 940, 173))
        if match and self.text_at(146, 492, 389, 552) == normalize(orb):
            return int(match[1])

    def select_level(self, orb, target):
        current = self.require(lambda: self.read_level(orb), f"未能确认{orb}和当前难度")
        if target > current:
            raise RuntimeError(f"设定等级{target}高于{orb}当前最高等级{current}")
        self.require(lambda: self.text_at(1035, 188, 1196, 254) == "CLEAR",
                     f"{orb}首次打开的等级{current}未检测到 CLEAR，停止任务", 3)
        while current > target:
            self.tap(737, 145)  # 单左箭头，双左箭头会直接跳到最低级。
            expected = current - 1
            self.require(lambda: self.read_level(orb) == expected,
                         f"未确认{orb}降至等级{expected}，停止操作", 5)
            current = expected

    def challenge(self, orb, target, source="体力"):
        self.require(lambda: self.read_level(orb) == target
                     and self.text_at(740, 565, 980, 655) == "挑战", "未确认目标关卡的挑战按钮")
        self.tap(856, 610)

        def dialog():
            if "选择要使用的道具" in self.text_at(470, 189, 805, 243):
                return "items"
            if "熟练度" in self.text_at(400, 285, 890, 340) and self.text_at(699, 513, 901, 589) == "OK":
                return "notice"

        if self.require(dialog, "挑战后未识别到熟练度提示或道具选择窗口") == "notice":
            self.tap(803, 549)
            self.require(lambda: dialog() == "items", "未进入道具选择窗口")
        return self.confirm_stamina(source)

    def return_home(self, orb, target):
        def orb_page():
            if self.read_level(orb) == target:
                return "detail"
            if "光球技能" in self.text_at(1010, 20, 1265, 83):
                return "list"
            if "光球BOSS" in self.text_at(866, 590, 1045, 631):
                return "menu"
            if self.on_home():
                return "home"

        page = self.require(orb_page, "未识别到光球关卡、列表、养成菜单或主页", 30)
        if page == "home":
            return
        if page == "detail":
            self.tap(1164, 130)
            self.require(lambda: "光球技能" in self.text_at(1010, 20, 1265, 83), "未返回光球列表")
        if page != "menu":
            self.tap(52, 50)
            self.require(lambda: "光球BOSS" in self.text_at(866, 590, 1045, 631), "未返回养成菜单")
        self.tap(52, 50)
        self.require(self.on_home, "未返回主页")

    def confirm_multiplier(self, source="体力", dy=0):
        self.require(lambda: self.multiplier_dialog(source), f"未识别到{source}奖励倍率窗口")
        single = source == "体力" and self.normal_stamina == 1
        if not single:
            self.tap(977, 512 + dy)
        cost = self.require(lambda: self.matched_cost(source, dy), "未确认奖励倍率与资源消耗数一致，停止操作", 5)
        if single and cost != 1:
            raise RuntimeError("普通体力仅剩 1 点，奖励倍率不是 1 倍，未确认")
        if source in RETRY_SOURCES and cost > RETRY_LIMIT:
            raise RuntimeError(f"{source}消耗数 {cost} 超过单次上限 {RETRY_LIMIT}，未确认")
        self.tap(802, 618)
        self.log_info(f"已确认奖励倍率 ×{cost}，本次选择消耗 {source} ×{cost}")

    def deploy(self):
        self.require(self.team_visible, "未进入队伍页或未识别到出击按钮", 20)
        self.select_team(self.team_visible)
        self.tap(640, 660)
        self.require(lambda: self.text_at(545, 626, 737, 695) != "出击"
                     and "自动编队" not in self.text_at(560, 116, 734, 164),
                     "点击出击后仍在队伍页，请检查游戏状态")

    def auto_state(self):
        # 只读左上角按钮，避开右下角常驻的 AUTO ON/OFF 快捷键说明。
        text = self.text_at(185, 15, 315, 69).replace("0", "O")
        if text in ("AUTOON", "AUTOOFF"):
            return text

    def ensure_auto(self):
        state = self.require(self.auto_state, "出击后未识别到 AUTO 状态", 60)
        if state == "AUTOON":
            return

        def full_visible():
            return self.text_at(456, 17, 542, 66) == "FULL"

        if not full_visible():
            self.tap(250, 42)
            self.require(full_visible, "点击 AUTO OFF 后未找到 FULL 选项")
        self.tap(494, 42)
        self.require(lambda: self.auto_state() == "AUTOON", "选择 FULL 后未确认 AUTO ON")

    def advance_battle_result(self):
        def result_visible():
            return ("战斗奖励" in self.text_at(40, 10, 220, 72)
                    and self.text_at(65, 222, 218, 288) == "获取道具")

        self.require(result_visible, "等待战斗奖励页面超时，未点击", 900)
        self.tap(640, 360)

    def retry_prompt(self):
        return ("再次挑战吗" in self.text_at(505, 308, 775, 385)
                and self.text_at(680, 512, 928, 589) == "再次挑战")

    def decline_retry(self):
        self.require(lambda: self.retry_prompt() and self.text_at(359, 512, 600, 589) == "放弃",
                     "未找到再次挑战弹窗的放弃按钮，停止操作", 20)
        self.tap(478, 550)
        self.require(lambda: "再次挑战吗" not in self.text_at(505, 308, 775, 385)
                     and self.text_at(359, 512, 600, 589) != "放弃",
                     "点击放弃后再次挑战弹窗未关闭")
        self.log_info("已放弃再次挑战")

        # 额外奖励可能延迟出现，通用弹窗处理关闭后会返回新画面。
        self.wait_until(lambda: self.check_dialogs() is not None, time_out=5, settle_time=0.4)

    def retry_battle(self, source):
        self.require(self.retry_prompt, "未找到再次挑战弹窗，停止操作", 20)
        self.tap(802, 550)
        self.require(lambda: "选择要使用的道具" in self.text_at(470, 189, 805, 243),
                     "再次挑战未进入道具选择窗口")
        self.confirm_stamina(source)
        self.confirm_multiplier(source)
        # 再次挑战可能沿用当前队伍，直接进入战斗。
        if self.require(lambda: "team" if self.team_visible() else self.auto_state(),
                        "再次挑战后未识别到队伍页或战斗画面", 60) == "team":
            self.deploy()
        self.ensure_auto()
        self.advance_battle_result()

    def run_battles(self, first_source, retries, source, *, finish_at_home=False):
        orb, level = self.config["光球种类"], self.config["难度"]
        if orb not in ORB_GROUP or level not in LEVELS:
            raise ValueError("请检查光球种类和难度设置")
        self.open_list()
        self.select_orb(orb)
        target = int(level[-1])
        self.select_level(orb, target)
        if not self.challenge(orb, target, first_source):
            self.return_home(orb, target)
            return
        self.confirm_multiplier(first_source)
        self.deploy()
        self.ensure_auto()
        self.advance_battle_result()
        for number in range(1, retries + 1):
            self.log_info(f"再次挑战 {number}/{retries}，消耗源为{source}")
            self.retry_battle(source)
        self.decline_retry()
        if finish_at_home:
            self.return_home(orb, target)


class DailyStaminaTask(OrbTask):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "日常体力消耗"
        self.description = "首次必须使用普通体力，体力为零时跳过整个任务。优先使用最高倍率，倍率与消耗数一致即可确认，无法跳过时结束任务。"
        self.default_config = {"消耗类型": "光球", **self.default_config}
        self.default_config.update({
            "棱镜战种类": PRISM_BOSSES[0], "棱镜战等级": PRISM_LEVELS[-1],
            "宝石棱镜战种类": next(iter(GEM_CHOICES)), "宝石棱镜战等级": GEM_LEVELS[-1],
            "巨蛛等级": SPIDER_LEVELS[0],
        })
        self.default_config.update({"废域类型": "强化回廊", "回廊种类": HALLS[0]})
        self.config_description["废域类型"] = "宝珠迷宫自动选择可见的最深楼层段。"
        self.default_config.update({"再次挑战": False, "再次挑战次数": 1, "消耗源": "体力石"})
        self.config_description["再次挑战次数"] = "额外挑战的场数，不含首次挑战。每场最多消耗 5 份所选资源。"
        self.config_description["消耗源"] = "仅用于再次挑战，首次挑战必须使用普通体力。"
        self.config_type.update({
            "消耗类型": {"options": ["光球", EVENT_PRISM, DUNGEON, PRISM, GEM_PRISM],
                         "sub_configs": {"光球": ["光球种类", "难度", "再次挑战"], DUNGEON: ["废域类型"],
                                         PRISM: ["棱镜战种类", "棱镜战等级"], GEM_PRISM: ["宝石棱镜战种类"]}},
            "棱镜战种类": {"options": list(PRISM_BOSSES)},
            "棱镜战等级": {"options": PRISM_LEVELS},
            "宝石棱镜战种类": {"options": list(GEM_CHOICES), "sub_configs": {
                label: ["巨蛛等级" if boss == "阿拉克尼巨蛛A" else "宝石棱镜战等级"]
                for label, boss in GEM_CHOICES.items()}},
            "宝石棱镜战等级": {"options": GEM_LEVELS},
            "巨蛛等级": {"options": SPIDER_LEVELS},
            "废域类型": {"options": ["强化回廊", "宝珠迷宫"], "sub_configs": {"强化回廊": ["回廊种类"]}},
            "回廊种类": {"options": list(HALLS)},
            "再次挑战": {"sub_configs": {True: ["再次挑战次数", "消耗源"]}},
            "再次挑战次数": {"min": 1},
            "消耗源": {"options": list(RETRY_SOURCES)},
        })

    def select_hall(self, target):
        self.require(lambda: self.text_at(90, 12, 235, 54) == "选择废域", "未进入强化回廊")
        seen = set()

        def visible():
            cards = {}
            for box in self.read(87, 251, 1196, 308):
                name = normalize(box.name).replace("黃", "黄")
                if name in HALLS:
                    cards[name] = box
            if cards and frozenset(cards) not in seen:
                return cards

        for _ in HALLS:
            cards = self.require(visible, f"未找到{target}或回廊列表未切换", 5)
            if target in cards:
                box = cards[target]
                self.precise_click(box.x + box.width // 2, self.viewport.point(0, 400)[1])
                return
            seen.add(frozenset(cards))
            self.tap(52 if HALLS.index(target) < min(map(HALLS.index, cards)) else 1225, 360)
        raise RuntimeError(f"未找到{target}")

    def select_maze(self):
        self.require(lambda: self.text_at(97, 10, 250, 55) == "宝珠迷宫", "未进入宝珠迷宫")

        def floors():
            choices = {}
            for box in self.read(0, 84, 1280, 710):
                match = re.fullmatch(r"B(\d+)-B(\d+)", normalize(box.name))
                if match and int(match[2]) - int(match[1]) == 4:
                    choices[int(match[2])] = box
            return choices

        choices = self.require(floors, "未识别到宝珠迷宫楼层")
        box = choices[max(choices)]
        self.precise_click(box.x + box.width // 2, box.y + box.height // 2)
        return normalize(box.name)

    def dungeon_detail(self, target):
        return (self.text_at(680, 93, 970, 151).replace("黃", "黄") == target
                and self.text_at(887, 546, 1094, 612) == "跳过")

    def leave_dungeon(self, target):
        def location():
            if self.dungeon_detail(target):
                return "detail"
            if self.text_at(90, 12, 235, 54) == "选择废域" or self.text_at(97, 10, 250, 55) == "宝珠迷宫":
                return "list"
            if self.text_at(90, 12, 188, 54) == "废域":
                return "category"
            if self.text_at(867, 303, 985, 348) == "废域":
                return "menu"
            if self.on_home():
                return "home"

        pages = ["detail", "list", "category", "menu", "home"]
        page = self.require(location, "未识别到废域返回路径", 20)
        while page != "home":
            if page == "detail":
                self.tap(1129, 124)
            else:
                self.tap(52, 50)
            following = pages[pages.index(page) + 1:]
            page = self.require(lambda: found if (found := location()) in following else None,
                                "废域返回后未识别到上一级页面")

    def skip_dungeon(self):
        kind = self.config["废域类型"]
        if kind not in ("强化回廊", "宝珠迷宫") or (kind == "强化回廊" and self.config["回廊种类"] not in HALLS):
            raise ValueError("请检查废域类型和回廊种类")
        self.open_dungeon(kind)
        if kind == "强化回廊":
            target = self.config["回廊种类"]
            self.select_hall(target)
        else:
            target = self.select_maze()
        self.require(lambda: self.dungeon_detail(target), f"未确认{target}跳过按钮")
        if self.start_skip(990, 580):
            self.confirm_multiplier("体力", dy=-21)
            if not self.finish_skip():
                return
        self.leave_dungeon(target)

    def start_skip(self, x, y):
        self.tap(x, y)
        if not self.wait_for_screen(lambda: "选择要使用的道具" in self.text_at(470, 189, 805, 243),
                                    time_out=SKIP_TIMEOUT, settle_time=0.3):
            self.log_info("点击跳过后 5 秒未进入道具选择，判定不可跳过，结束日常体力消耗")
            return False
        return self.confirm_stamina("体力")

    def select_prism_row(self, title, choices, target, levels=False):
        region = (35, 85, 272, 688) if levels else (515, 92, 950, 678)
        x = 160 if levels else 640

        def visible():
            if self.text_at(90, 10, 310, 54) == title:
                rows = prism_rows_by_name(self.read(*region), self.viewport, levels)
                return {key: rows[key] for key in choices if key in rows}

        seen = set()
        for _ in choices:
            rows = self.require(visible, f"未找到{title}的关卡列表")
            if target in rows:
                self.tap(x, rows[target])
                return True
            page = tuple(rows)
            if page in seen:
                break
            seen.add(page)
            later = choices.index(target) > choices.index(page[-1])
            if not self.drag_vertical(x, 520 if later else 250, 245 if later else 525):
                return False
            self.sleep(0.6)
        raise RuntimeError(f"未找到{target}")

    def prism_ready(self):
        return (self.text_at(648, 68, 820, 111) == "CLEAR"
                and self.text_at(980, 590, 1245, 683) == "跳过"
                and highlighted(self.frame, 1020, 630))

    def skip_selected_prism(self, target):
        def selected():
            return (self.text_at(1104, 389, 1244, 431) == "体力"
                    and self.text_at(1100, 301, 1240, 352) == "已选择")

        if not selected():
            self.require(lambda: self.text_at(1104, 389, 1244, 431) == "体力", "未识别普通体力")
            self.tap(1173, 377)
            self.require(selected, "未选中普通体力")
        amount = self.text_at(1166, 423, 1237, 460)
        if not amount.isdecimal():
            raise RuntimeError("无法识别普通体力")
        if int(amount) == 0:
            self.log_info("普通体力为零，跳过棱镜战")
            return True
        cost = min(int(amount), 5)
        if cost > 1:
            self.tap(1210, 519)
        self.require(lambda: self.text_at(970, 492, 1040, 550) in (f"×{cost}", f"X{cost}")
                     and selected() and target() and self.prism_ready(), "未确认目标关卡、普通体力和奖励倍率")
        self.tap(1109, 630)
        return self.finish_skip()

    def skip_prism(self, mode):
        title = mode.removesuffix("（跳过）")
        if mode == GEM_PRISM:
            bosses = tuple(GEMS)
            boss = GEM_CHOICES.get(self.config["宝石棱镜战种类"])
            spider = boss == "阿拉克尼巨蛛A"
            levels = SPIDER_LEVELS if spider else GEM_LEVELS
            level = self.config["巨蛛等级" if spider else "宝石棱镜战等级"]
            region, entry = (864, 430, 1075, 476), (948, 455)
        else:
            bosses, levels = PRISM_BOSSES, PRISM_LEVELS
            boss, level = self.config["棱镜战种类"], self.config["棱镜战等级"]
            region, entry = (864, 172, 1010, 219), (927, 197)
        if boss not in bosses or level not in levels:
            raise ValueError(f"请检查{title}种类和等级")

        self.tap(911, 640)
        self.require(lambda: self.text_at(*region) == title, f"未找到{title}入口")
        self.tap(*entry)
        target = prism_label(boss + level)
        if (self.select_prism_row(title, bosses, boss)
                and self.select_prism_row("棱镜战", levels, level, levels=True)):
            def detail():
                return prism_label(self.text_at(650, 99, 1230, 153)) == target

            self.require(lambda: detail() and self.prism_ready(), f"未确认{target}的跳过按钮")
            if not self.skip_selected_prism(detail):
                return
        else:
            self.log_info("鼠标已移动，跳过本次棱镜战")
        self.leave_training_prism(title, region)

    def leave_training_prism(self, title, region):
        def location():
            if self.on_home():
                return "home"
            if self.text_at(*region) == title:
                return "menu"
            if self.text_at(90, 10, 310, 54) in (title, "棱镜战"):
                if "等级" in self.text_at(650, 99, 1230, 153):
                    return "levels"
                return "bosses"

        pages = ["levels", "bosses", "menu", "home"]
        page = self.require(location, "未识别到棱镜战返回路径", 20)
        while page != "home":
            self.tap(52, 50)
            following = pages[pages.index(page) + 1:]
            page = self.require(lambda: found if (found := location()) in following else None,
                                "棱镜战返回后未识别到上一级页面")

    def prism_rows(self):
        return [b for b in self.read(30, 92, 270, 687) if "难度" in b.name]

    def select_event_prism(self, rows):
        for y in sorted({round(self.viewport.logical_y(b.y + b.height / 2)) for b in rows}, reverse=True):
            if not 100 <= y <= 650:
                continue
            self.tap(155, y)
            self.sleep(0.5)
            if self.executor.next_frame(time_out=2) is None:
                continue
            if "难度" in self.text_at(650, 99, 1230, 153) and self.prism_ready():
                return self.text_at(650, 99, 1230, 153)

    def leave_prism(self):
        self.require(lambda: self.text_at(90, 12, 222, 58) == "棱镜战"
                     and "挑战棱镜战" not in self.text_at(480, 78, 794, 136)
                     and self.prism_rows(), "未返回棱镜战列表")
        self.tap(52, 50)
        self.require(lambda: "活动任务" in self.text_at(125, 610, 247, 666), "未返回活动页")
        self.tap(52, 50)
        page = self.require(lambda: "home" if self.on_home() else "讨伐列表" in self.text_at(1030, 12, 1277, 82),
                            "未返回活动列表或主页")
        if page != "home":
            self.tap(52, 50)
            self.require(self.on_home, "未返回主页")

    def skip_event_prism(self):
        self.require(lambda: self.on_home() and self.text_at(644, 572, 727, 606) == "活动",
                     "未找到主页活动入口")
        self.tap(681, 584)
        self.require(lambda: "讨伐列表" in self.text_at(1030, 12, 1277, 82)
                     and "开放中" in self.text_at(185, 81, 312, 146), "未找到开放中的当期活动")
        self.tap(250, 345)

        def prism_button():
            for box in self.read(530, 586, 1250, 685):
                if normalize(box.name) == "活动棱镜战":
                    return box

        button = self.require(prism_button, "未找到活动棱镜战入口")
        self.precise_click(button.x + button.width // 2, button.y + button.height // 2)
        rows = self.require(lambda: self.text_at(90, 12, 222, 58) == "棱镜战"
                            and self.prism_rows(), "未识别到棱镜战列表", 20)
        target = self.select_event_prism(rows)
        if not target:
            self.log_info("当前可见难度中没有已通关且可跳过的活动棱镜战，返回主页")
        elif not self.skip_selected_prism(lambda: self.text_at(650, 99, 1230, 153) == target):
            return
        self.leave_prism()

    def finish_skip(self):
        def skip_team():
            return (self.text_at(545, 626, 737, 695) == "跳过"
                    and "自动编队" in self.text_at(560, 116, 734, 164))

        self.require(skip_team, "未确认队伍页的跳过按钮", 20)
        self.select_team(skip_team)
        self.tap(640, 660)
        if not self.wait_for_screen(lambda: not skip_team(), time_out=SKIP_TIMEOUT, settle_time=0.3):
            self.log_info("点击跳过后 5 秒仍停留在队伍页，判定不可跳过，结束任务")
            return False

        def reward_visible():
            return "获得了以下奖励" in self.text_at(498, 47, 785, 103)

        self.require(lambda: reward_visible() and self.text_at(540, 573, 742, 649) == "OK",
                     "跳过后未识别到奖励确认窗口，请检查游戏状态", 60)
        if "持有上限" in self.text_at(382, 520, 915, 567):
            self.log_info("部分奖励达到持有上限，超出部分已被游戏舍弃")
        self.tap(640, 612)
        self.require(lambda: not reward_visible(), "奖励确认后弹窗未关闭", 20)
        self.log_info("已跳过，奖励已确认")
        return True

    def run_task(self):
        self.require(self.on_home, "未识别到主页，未操作")
        # 只读体力菱形与加号之间的数字，识别不确定时仍由道具窗口核对。
        stamina = self.ui_ocr(x=851 / 1280, y=34 / 720, to_x=873 / 1280, to_y=58 / 720,
                           det=False, threshold=0.95)
        if len(stamina) == 1 and stamina[0].name.strip() == "0":
            self.log_info("主页普通体力为零，跳过本次任务")
            return
        mode = self.config.get("消耗类型", "光球")
        if mode == DUNGEON:
            return self.skip_dungeon()
        if mode == EVENT_PRISM:
            return self.skip_event_prism()
        if mode in (PRISM, GEM_PRISM):
            return self.skip_prism(mode)
        if mode != "光球":
            raise ValueError("请检查消耗类型设置")
        retries = 0
        source = None
        if self.config.get("再次挑战") is True:
            retries = self.config["再次挑战次数"]
            source = self.config["消耗源"]
            if type(retries) is not int or retries < 1 or source not in RETRY_SOURCES:
                raise ValueError("请检查再次挑战次数和消耗源设置")
        self.run_battles("体力", retries, source, finish_at_home=True)


class RepeatOrbTask(OrbTask):
    REQUIRE_MAXIMUM = True

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "重复刷取光球"
        self.description = "从首场开始只用所选资源，每场最多消耗 5 份，不使用普通体力。"
        self.default_config.update({"刷取次数": 1, "消耗源": "体力石"})
        self.config_description["刷取次数"] = "包含首场的总场数，每场使用最高可用奖励倍率。"
        self.config_type.update({
            "刷取次数": {"min": 1},
            "消耗源": {"options": list(RETRY_SOURCES)},
        })

    def run_task(self):
        count = self.config["刷取次数"]
        source = self.config["消耗源"]
        if type(count) is not int or count < 1 or source not in RETRY_SOURCES:
            raise ValueError("请检查刷取次数和消耗源设置")
        self.require(self.on_home, "未识别到主页，未操作")
        self.run_battles(source, count - 1, source)
