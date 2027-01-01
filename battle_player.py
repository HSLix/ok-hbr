"""把单队排轴转换为前排换位、技能和回合确认。"""
import logging
import re
from dataclasses import dataclass

from battle_plan import DEFAULT_PAIRS, Step, clean_skill as clean, display_name, names, skill_name, skill_partners

ACTION_TIMEOUT = 120
CAVALRY = ("魔界骑兵起动", "魔界骑兵启动")
ELEMENTS = frozenset("火冰雷光暗")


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


def title_names(target, partner, alternatives):
    titles = alternatives | {target}
    if partner:
        titles.add(partner)
        base, sep, element = target.rpartition("-")
        if sep and element in ELEMENTS and partner[:-1] == base + "-" and partner[-1] in ELEMENTS:
            titles.add(base)
    return titles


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
    def __init__(self, task, finished=None, partners=None, *, background=False):
        self.background = background
        self.partners = skill_partners(DEFAULT_PAIRS, {}) if partners is None else partners
        self.t = task
        self.finished = finished

    def wait(self, condition, message, timeout=5):
        if not self.t.wait_until(condition, time_out=timeout, settle_time=0):
            raise BattleError(message)

    def ready(self):
        return ("开始行动" in self.t.text_at(1090, 550, 1260, 630)
                and not self.od_panel())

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

    def background_window(self):
        import win32gui
        from ok import WindowsGraphicsCaptureMethod
        capture = self.t.executor.method
        if not isinstance(capture, WindowsGraphicsCaptureMethod):
            raise BattleError("后台排轴需要 WGC 截图")
        hwnd = capture.hwnd_window.hwnd
        if not hwnd or not win32gui.IsWindowVisible(hwnd) or win32gui.IsIconic(hwnd):
            raise BattleError("后台排轴需要游戏窗口保持显示，请勿最小化")
        return hwnd

    def focus(self):
        if self.background:
            self.background_window()
            return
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
        if self.background:
            if isinstance(key, int) and 1 <= key <= 6:
                self.click((106, 300, 492, 676, 838, 1000)[key - 1], 588)
            elif key == "enter":
                self.click(1174, 590)
            elif key in ("down", "up"):
                self.background_window()
                # 每行约 124 像素，给松手后的惯性留出余量。
                start, end = (405, 325) if key == "down" else (325, 405)
                if not self.t.drag_vertical(830, start, end):
                    self.t.log_info("滚动被打断，等待鼠标空闲后重新识别技能栏")
                    self.t.wait_mouse_idle()
            else:
                raise BattleError(f"后台排轴不支持按键 {key}")
            self.t.sleep(delay)
            return
        # Unity 不响应 PostMessage，数字必须发虚拟键，不能输入 Unicode 文本。
        from pynput.keyboard import Controller, Key, KeyCode
        key = str(key)
        code = KeyCode.from_vk(ord(key.upper())) if len(key) == 1 else Key[key]
        self.check_focus()
        with Controller().pressed(code):
            self.t.sleep(.09)
        self.t.sleep(delay)

    def click(self, x, y, *, pixels=False):
        if self.background:
            self.background_window()
        else:
            self.check_focus()
        if pixels:
            self.t.precise_click(x, y)
        else:
            self.t.tap(x, y)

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

    def skill_titles(self, known=()):
        if self.background:
            # 拖动后可能停在半行。消耗标记允许标题 OCR 有误，完整技能名也能独立定位。
            anchors = [self.t.viewport.inverse(b.x, b.y)[1]
                       for b in self.t.read(993, 113, 1190, 516)
                       if clean(b.name).startswith(("SP", "EP", "CT"))]
            previous_title = None
            for box in sorted(self.t.read(360, 125, 940, 514), key=lambda b: b.y):
                x, y = self.t.viewport.inverse(box.x, box.y)
                if not (390 < x < 530 and 127 <= y <= 480):
                    continue
                anchored = any(abs(y + 4 - top) < 14 for top in anchors)
                # 已定位行下方的两行说明也可能出现完整技能名。
                if not anchored:
                    if clean(box.name) not in known:
                        continue
                    if previous_title is not None and 22 <= y - previous_title <= 90:
                        continue
                    if any(22 <= y - top <= 90 for top in anchors):
                        continue
                previous_title = y
                yield min(2, round((y - 158) / 124)), box
            return
        for box in self.t.read(360, 125, 940, 514):
            x, y = self.t.viewport.inverse(box.x, box.y)
            for row, top in enumerate((158, 282, 406)):
                if 390 < x < 530 and abs(y - top) < 16:
                    yield row, box

    def visible_skill(self, row, box, target, partner):
        title = clean(box.name)
        base, sep, element = target.rpartition("-")
        if not (partner and sep and title == base and element in ELEMENTS
                and partner[:-1] == base + "-" and partner[-1] in ELEMENTS):
            return title

        # 同名共槽的属性只显示在 SP 左侧徽标和本行说明中。
        x, y = 1076 - 21 * row, 158 + 124 * row
        if self.background:
            y = round(self.t.viewport.inverse(box.x, box.y)[1])
            x = round(1076 - 21 * (y - 158) / 124)
        badge = self.t.text_at(x - 48, y - 12, x + 24, y + 32)
        desc = self.t.text_at(420 - 21 * row, y + 29, 1140 - 21 * row, y + 87)
        elements = set(re.findall(r"([火冰雷光暗])属性", desc))
        # OCR 可能把相邻的元素与攻击类型合为「暗斩」「冰突」等。
        if re.fullmatch(r"[火冰雷光暗][斩突打]?", badge):
            elements.add(badge[0])
        if len(elements) == 1:
            return base + "-" + elements.pop()
        return None

    def switch_skill(self, row, name, partner=None, source=None):
        # 技能栏向左倾斜，切换按钮随可见行移动。
        point = ((1228, 198), (1206, 321), (1186, 445))[row]
        if self.background:
            y = round(self.t.viewport.inverse(source.x, source.y)[1])
            if not 140 <= y <= 440:
                raise BattleError("共槽切换按钮未完整显示")
            point = (round(1228 - 21 * (y - 158) / 124), y + 40)
        self.t.log_info(f"第 {row + 1} 行切换为「{name}」")
        self.click(*point)
        self.t.sleep(.35)
        target = clean(name)
        known = title_names(target, partner, set())

        def switched():
            matches = [box for index, box in self.skill_titles(known)
                       if (abs(self.t.viewport.inverse(box.x, box.y)[1] - y) < 14
                           if self.background else index == row)
                       and self.visible_skill(index, box, target, partner) == target]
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
        known = title_names(target, partner, alternatives)
        seen = set()
        previous = None
        direction = "down"
        for _ in range(24 if self.background else 16):
            hits = []
            titles = list(self.skill_titles(known))
            for row, b in titles:
                seen.add(b.name)
                title = self.visible_skill(row, b, target, partner)
                if title is None:
                    raise BattleError(f"第 {row + 1} 行「{b.name}」属性不明确，停止选择")
                if partner:
                    if title in (target, partner):
                        hits.append((0, b, row, title == partner))
                    elif title != clean(b.name):
                        raise BattleError(f"第 {row + 1} 行属性与共槽配置不符：{title}")
                    continue
                distance = skill_distance(target, title, alternatives)
                if distance is not None:
                    hits.append((distance, b, row, False))
            hits.sort(key=lambda hit: hit[0])
            if hits and (len(hits) == 1 or hits[0][0] < hits[1][0]):
                distance, box, row, needs_switch = hits[0]
                if needs_switch:
                    if not self.menu():
                        break
                    return self.switch_skill(row, name, partner, box)
                if distance:
                    self.t.log_info(f"技能模糊匹配「{box.name}」→「{name}」，相差 {distance} 字")
                return box
            if hits or not self.menu():
                break
            if self.background:
                # 小幅滚动后可见标题可能完全相同，位置也不变才视为到达边界。
                current = [(clean(b.name), self.t.viewport.inverse(b.x, b.y)[1]) for _, b in titles]
                if not current:
                    self.wait(lambda: self.menu() and bool(list(self.skill_titles(known))),
                              "未识别到技能名或 SP/EP/CT 对应的标题，停止拖动", 3)
                    continue
                if previous and len(current) == len(previous) and all(
                        a == b and abs(y - old_y) < 10
                        for (a, y), (b, old_y) in zip(current, previous)):
                    self.t.sleep(.5)
                    self.t.executor.next_frame(time_out=2)
                    if not self.menu():
                        break
                    if [clean(b.name) for _, b in self.skill_titles(known)] != [a for a, _ in current]:
                        continue
                    if direction == "up":
                        break
                    self.t.log_info(f"向上复查技能「{name}」")
                    direction = "up"
                previous = current
            self.key(direction, .28)
        raise BattleError(f"技能栏未唯一匹配「{name}」，识别标题：{sorted(seen)}")

    def cavalry_count(self):
        if "ALT" not in self.t.text_at(1120, 380, 1268, 500).upper():
            return None
        count = self.t.text_at(1150, 451, 1197, 495)
        return int(count) if count in ("0", "1", "2", "3") else None

    def cavalry(self):
        # 战斗主界面的独立技能，点击即消耗次数，不能补点或按回车。
        before = self.t.wait_until(lambda: self.ready() and self.cavalry_count(),
                                   time_out=5, settle_time=0)
        if not before:
            raise BattleError("未确认魔界骑兵按钮或可用次数")
        self.click(1172, 444)
        seen = False

        def complete():
            nonlocal seen
            if not seen:
                seen = clean(self.t.text_at(460, 74, 820, 140)) in CAVALRY
            return self.ready() and (seen or self.cavalry_count() == before - 1)

        self.wait(complete, "未确认魔界骑兵释放，已停止以免重复消耗", 22)

    def choose(self, slot, role, name):
        self.t.log_info(f"{slot} 号位 {role} · {name}")
        if name in ("普攻", "通常攻击", "普通攻击", "指挥行动"):
            return
        if clean(name) in CAVALRY:
            return self.cavalry()
        self.select(slot)
        selected = self.ready
        retry = getattr(type(self.t), "retry_transition", None)
        if name == "鬼神化":
            self.wait(lambda: name in self.t.text_at(550, 18, 734, 92), "未找到顶部鬼神化")
            self.click(633, 54)
            if retry:
                def press_special(_):
                    self.click(633, 54)

                selected = retry(self.ready, lambda: self.menu() and name in self.t.text_at(550, 18, 734, 92),
                                 press_special)
        else:
            box = self.find_skill(name, role)
            def click_skill(item):
                self.click(item.x + item.width // 2, item.y + item.height // 2, pixels=True)

            def same_skill():
                if self.menu():
                    target = clean(name)
                    partner = self.partners.get((role, target))
                    if self.background:
                        known = title_names(target, partner, set())
                        matches = [b for row, b in self.skill_titles(known)
                                   if self.visible_skill(row, b, target, partner) == target]
                        return matches[0] if len(matches) == 1 else None
                    candidates = (self.skill_titles() if partner else
                                  enumerate(self.t.read(360, 125, 940, 514)))
                    return next((b for row, b in candidates
                                 if clean(b.name) == clean(box.name)
                                 and abs(b.y - box.y) < box.height and abs(b.x - box.x) < box.width
                                 and (not partner or self.visible_skill(row, b, target, partner) == target)), None)

            click_skill(box)
            if retry:
                selected = retry(self.ready, same_skill, click_skill)
        self.t.sleep(.4)
        self.wait(selected, f"未确认「{name}」选择完成", 22 if retry else 15)

    def od_panel(self):
        if "取消" in self.t.text_at(546, 591, 738, 673):
            return True
        return (self.t.text_at(595, 446, 685, 519) == "2"
                and self.t.text_at(933, 446, 1023, 519) == "3")

    def close_overlays(self):
        # 弹窗下仍能读到“开始行动”，必须独立确认遮罩消失。
        for attempt in range(4):
            od = self.od_panel()
            menu = not od and self.menu()
            if not od and not menu:
                if self.ready():
                    return
            elif menu and self.background:
                raise BattleError("技能栏仍打开，请手动退出，停止切换 AUTO")
            elif attempt < 3:
                self.t.log_info(f"退出{'超频面板' if od else '技能栏'}，第 {attempt+1} 次")
                if self.background:
                    self.click(640, 634)
                else:
                    self.key("backspace")
            self.t.sleep(.5)
            self.t.executor.next_frame(time_out=2)
        raise BattleError("未确认退出超频或技能面板，停止切换 AUTO")

    def overdrive(self, level):
        try:
            return self.perform_overdrive(level)
        except BattleError:
            if self.od_panel():
                self.close_overlays()
            raise

    def perform_overdrive(self, level):
        retry = getattr(type(self.t), "retry_transition", None)

        def open_panel(_=None):
            self.t.log_info("尝试打开超频面板")
            if self.background:
                self.click(1186, 58)
            else:
                self.key("o")

        selections = 0

        def choose_level(_=None):
            nonlocal selections
            if self.background:
                self.t.wait_mouse_idle()
                if retry:
                    self.t.executor.next_frame(time_out=2)
                    if not self.od_panel():
                        return
            if selections >= 4:
                raise BattleError(f"选择 OD{level} 后面板仍未关闭")
            selections += 1
            self.t.log_info(f"选择 OD{level}，第 {selections} 次")
            if self.background:
                self.click((302, 640, 978)[level - 1], 360)
            else:
                self.key(level)

        if level not in (1, 2, 3):
            raise BattleError("超频等级无效")
        if not retry or not self.od_panel():
            open_panel()
        opened = self.od_panel
        if retry:
            opened = retry(opened, lambda: self.ready() and not self.menu(),
                           open_panel)
        if not self.await_action(opened, "未出现超频等级选择"):
            return False
        choose_level()

        def active():
            if retry and self.od_panel():
                return False
            # 背景人物可能遮掉分母，切换裁剪边界重新检测。
            for region in ((65, 371, 251, 449), (60, 373, 250, 440)):
                text = self.t.text_at(*region)
                if "BONUS" in text and text.endswith((f"1/{level}", f"11{level}")):
                    return self.ready()
            return False

        confirmed = retry(active, self.od_panel, choose_level) if retry else active
        return self.await_action(confirmed, f"未确认 OD{level} 首回合")

    def play(self, rounds, progress=None):
        """返回 False 表示已看到结算，无需再等待最后一次行动。"""
        def report(index, message, slot=0, waiting=False):
            if progress:
                progress(index, message, slot, waiting)

        if not self.await_action(self.ready, "未找到开始行动"):
            return False
        self.focus()
        for index, row in enumerate(rounds):
            s = row.step
            self.t.log_info(f"排轴 {s.turn or '特殊行动'} {s.od_label}")
            report(index, "准备行动")
            for src, dest in row.swaps:
                report(index, f"换位 {src} → {dest}", dest)
                self.select(src)
                self.key(dest, .55)
                self.wait(self.ready, f"换位 {src} → {dest} 未完成")
            for skill in row.skills:
                report(index, f"第 {skill[0]} 位 · {skill[1]} · {skill[2]}", skill[0])
                self.choose(*skill)
            if s.enter:
                report(index, "正在开始行动")
                self.wait(self.ready, "无法确认开始行动")
                self.key("enter", .15)
            if s.start_od:
                report(index, f"开启 OD{s.start_od}")
                if not self.overdrive(s.start_od):
                    return False
            elif s.enter:
                self.wait(lambda: not self.ready(), "开始行动未生效")
                if index + 1 < len(rounds):
                    report(index + 1, "等待下一回合", waiting=True)
                self.t.sleep(1)
                if index + 1 < len(rounds):
                    if not self.await_action(self.ready, "等待下一回合超时"):
                        return False
                    self.t.sleep(.4)
        return True
