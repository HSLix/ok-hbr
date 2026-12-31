"""把单队排轴转换为前排换位、技能和回合确认。"""
import logging
import re
from dataclasses import dataclass

from battle_plan import DEFAULT_PAIRS, Step, clean_skill as clean, display_name, names, skill_name, skill_partners

ACTION_TIMEOUT = 120


class BattleError(RuntimeError):
    pass


@dataclass(frozen=True)
class Round:
    step: Step
    swaps: tuple[tuple[int, int], ...]
    skills: tuple[tuple[int, str, str], ...]


def compile_axis(axis, overrides):
    order = [r for r, _, _ in axis.team]
    rounds = []
    for i, step in enumerate(axis.steps, 1):
        swaps, skills = [], []
        for dest, move in enumerate(step.moves):
            if not move.role:
                continue
            if move.form:
                raise ValueError(f"第 {i} 行尚不支持切换形态")
            if move.target:
                logging.getLogger(__name__).warning("第 %s 行 %s 忽略指定目标 %s", i, move.role, move.target)
            src = order.index(move.role)
            if src != dest:
                swaps.append((src + 1, dest + 1))
                order[src], order[dest] = order[dest], order[src]
            if move.skill:
                name = skill_name(move.role, move.skill, overrides)
                skills.append((dest + 1, display_name(move.role), name))
        rounds.append(Round(step, tuple(swaps), tuple(skills)))
    return rounds


def edit_distance(left, right):
    """每个漏字、多字或错字各计一次。"""
    row = list(range(len(right) + 1))
    for i, a in enumerate(left, 1):
        prev, row = row, [i]
        for j, b in enumerate(right, 1):
            row.append(min(prev[j] + 1, row[-1] + 1, prev[j - 1] + (a != b)))
    return row[-1]


def skill_candidates(role):
    data = names()
    candidates = {clean(s) for s in data["common"].values()}
    for info in data["characters"].values():
        if info["name"] == role:
            candidates.update(clean(s) for s in info["skills"].values())
    return candidates


def skill_distance(target, title, alternatives):
    if title == target:
        return 0
    limit = 2 if len(target) >= 7 else 1 if len(target) >= 4 else 0
    if not limit or abs(len(target) - len(title)) > limit:
        return None
    # 技能强化标记和数字必须一致。
    if re.findall(r'[+\d]', target) != re.findall(r'[+\d]', title):
        return None
    distance = edit_distance(target, title)
    if distance > limit:
        return None
    for other in alternatives:
        if other != target and abs(len(other) - len(title)) <= distance:
            if edit_distance(other, title) <= distance:
                return None
    return distance


class BattlePlayer:
    def __init__(self, task, finished=None, partners=None):
        self.partners = skill_partners(DEFAULT_PAIRS, {}) if partners is None else partners
        self.t = task
        self.finished = finished

    def wait(self, condition, message, timeout=5):
        if not self.t.wait_until(condition, time_out=timeout, settle_time=0):
            raise BattleError(message)

    def ready(self):
        return "开始行动" in self.t.text_at(1090, 550, 1260, 630)

    def await_action(self, condition, message):
        def state():
            if condition():
                return "就绪"
            if self.finished and self.finished():
                return "结算"
            self.t.sleep(.25)

        result = self.t.wait_until(state, time_out=ACTION_TIMEOUT, settle_time=0)
        if not result:
            raise BattleError(message)
        return result == "就绪"

    def menu(self):
        return "自动配置" in self.t.text_at(286, 26, 463, 87)

    def focus(self):
        window = self.t.executor.method.hwnd_window
        if not window.is_foreground():
            window.bring_to_front()
            self.t.sleep(.4)
        self.wait(window.is_foreground, "请将游戏切到前台")

    def check_focus(self):
        if not self.t.executor.method.hwnd_window.is_foreground():
            self.t.log_info("游戏失去焦点，尝试切回前台")
            self.focus()
            self.t.log_info("游戏已回到前台，继续排轴")

    def key(self, key, delay=.36):
        # Unity 不响应 PostMessage，数字必须发虚拟键，不能输入 Unicode 文本。
        from pynput.keyboard import Controller, Key, KeyCode
        key = str(key)
        code = KeyCode.from_vk(ord(key.upper())) if len(key) == 1 else Key[key]
        self.check_focus()
        with Controller().pressed(code):
            self.t.sleep(.09)
        self.t.sleep(delay)

    def select(self, slot):
        self.key(slot)
        retry = getattr(type(self.t), "retry_transition", None)
        if retry:
            opened = retry(self.menu, lambda: self.ready() and not self.menu(),
                           lambda _: self.key(slot))
            self.wait(opened, f"未打开 {slot} 号位技能栏", 22)
            return
        # 鬼神化动画可能吞掉按键。只有回到指令界面且技能栏仍未打开才补按一次。
        retried = False

        def opened():
            nonlocal retried
            if self.menu():
                return True
            if not retried and self.ready():
                if self.menu():
                    return True
                retried = True
                self.t.log_info(f"重试打开 {slot} 号位技能栏")
                self.key(slot)
            return False

        if not self.t.wait_until(self.menu, time_out=5, settle_time=0):
            self.wait(opened, f"未打开 {slot} 号位技能栏", 10)

    def skill_titles(self):
        for box in self.t.read(360, 125, 940, 514):
            x, y = self.t.viewport.inverse(box.x, box.y)
            for row, top in enumerate((158, 282, 406)):
                if 390 < x < 530 and abs(y - top) < 16:
                    yield row, box

    def switch_skill(self, row, name):
        # 技能栏向左倾斜，切换按钮随可见行移动。
        point = ((1228, 198), (1206, 321), (1186, 445))[row]
        self.check_focus()
        self.t.log_info(f"第 {row + 1} 行切换为「{name}」")
        self.t.tap(*point)
        self.t.sleep(.35)
        target = clean(name)

        def switched():
            matches = [box for index, box in self.skill_titles()
                       if index == row and clean(box.name) == target]
            return matches[0] if len(matches) == 1 else None

        box = self.t.wait_until(switched, time_out=4, settle_time=0)
        if not box:
            raise BattleError(f"未确认第 {row + 1} 行已切换为「{name}」")
        return box

    def find_skill(self, name, role=""):
        # 三行标题随列表滚动，限制标题高度，避免点到描述里的技能名。
        target = clean(name)
        partner = self.partners.get((role, target))
        alternatives = skill_candidates(role)
        seen = set()
        for _ in range(16):
            hits = []
            for row, b in self.skill_titles():
                seen.add(b.name)
                title = clean(b.name)
                if partner:
                    if title in (target, partner):
                        hits.append((0, b, row))
                    continue
                distance = skill_distance(target, title, alternatives)
                if distance is not None:
                    hits.append((distance, b, row))
            hits.sort(key=lambda hit: hit[0])
            if hits and (len(hits) == 1 or hits[0][0] < hits[1][0]):
                distance, box, row = hits[0]
                if partner and clean(box.name) == partner:
                    if not self.menu():
                        break
                    return self.switch_skill(row, name)
                if distance:
                    self.t.log_info(f"技能模糊匹配「{box.name}」→「{name}」，相差 {distance} 字")
                return box
            if hits or not self.menu():
                break
            self.key("down", .28)
        raise BattleError(f"技能栏未唯一匹配「{name}」，识别标题：{sorted(seen)}")

    def choose(self, slot, role, name):
        self.t.log_info(f"{slot} 号位 {role} · {name}")
        if name in ("普攻", "通常攻击", "普通攻击", "指挥行动"):
            return
        self.select(slot)
        selected = self.ready
        retry = getattr(type(self.t), "retry_transition", None)
        if name == "鬼神化":
            self.wait(lambda: name in self.t.text_at(550, 18, 734, 92), "未找到顶部鬼神化")
            self.check_focus()
            self.t.tap(633, 54)
            if retry:
                def press_special(_):
                    self.check_focus()
                    self.t.tap(633, 54)

                selected = retry(self.ready, lambda: self.menu() and name in self.t.text_at(550, 18, 734, 92),
                                 press_special)
        elif clean(name) in ("魔界骑兵起动", "魔界骑兵启动"):
            self.key("alt")
            self.wait(self.menu, "特殊技能未进入确认状态")
            self.key("enter")
        else:
            box = self.find_skill(name, role)
            def click_skill(item):
                self.check_focus()
                self.t.precise_click(item.x + item.width // 2, item.y + item.height // 2)

            def same_skill():
                if self.menu():
                    return next((b for b in self.t.read(360, 125, 940, 514)
                                 if clean(b.name) == clean(box.name)
                                 and abs(b.y - box.y) < box.height and abs(b.x - box.x) < box.width), None)

            click_skill(box)
            if retry:
                selected = retry(self.ready, same_skill, click_skill)
        self.t.sleep(.4)
        self.wait(selected, f"未确认「{name}」选择完成", 22 if retry else 15)

    def overdrive(self, level):
        self.key("o")
        if not self.await_action(lambda: "取消" in self.t.text_at(546, 591, 738, 673),
                                 "未出现超频等级选择"):
            return False
        self.key(level)

        def active():
            # 背景人物可能遮掉分母，切换裁剪边界重新检测。
            for region in ((65, 371, 251, 449), (60, 373, 250, 440)):
                text = self.t.text_at(*region)
                if "BONUS" in text and text.endswith((f"1/{level}", f"11{level}")):
                    return self.ready()
            return False

        return self.await_action(active, f"未确认 OD{level} 首回合")

    def play(self, rounds):
        """返回 False 表示已看到结算，无需再等待最后一次行动。"""
        if not self.await_action(self.ready, "未找到开始行动"):
            return False
        self.focus()
        for index, row in enumerate(rounds):
            s = row.step
            self.t.log_info(f"排轴 {s.turn or '特殊行动'} {s.od_label}")
            for src, dest in row.swaps:
                self.select(src)
                self.key(dest, .55)
                self.wait(self.ready, f"换位 {src} → {dest} 未完成")
            for skill in row.skills:
                self.choose(*skill)
            if s.enter:
                self.wait(self.ready, "无法确认开始行动")
                self.key("enter", .15)
            if s.start_od:
                if not self.overdrive(s.start_od):
                    return False
            elif s.enter:
                self.wait(lambda: not self.ready(), "开始行动未生效")
                self.t.sleep(1)
                if index + 1 < len(rounds):
                    if not self.await_action(self.ready, "等待下一回合超时"):
                        return False
                    self.t.sleep(.4)
        return True
