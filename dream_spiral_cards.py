"""梦幻螺旋的卡片识别与选择规则。所有比较同时考虑发动区和储备区。"""
import random
import re
from time import monotonic
from collections import Counter
from dataclasses import dataclass

import cv2

from app_notifications import REMINDER_TITLE
from daily_stamina import MAX_RECLICKS, RETRY_INTERVAL, normalize
from battle_player import BattleError, BattlePlayer

ROAD_PRIORITY = "优先光芒道路（黄金跳虫）"


PRIORITIES = {"属性抗性": 90, "技能攻击力": 80, "暴击伤害": 70, "有色结晶": 60}
BUFFS = ("士气", "信念")
OPTIONS = {
    "常驻卡满后直接弃置": True, "自动刷新": True, "获取士气": True, "获取信念": True,
    "使用信念技能攻击力": True, "发动回复技能使用次数": False,
    **{k + "优先级": v for k, v in PRIORITIES.items()},
}


@dataclass(frozen=True)
class Card:
    kind: str
    value: int = 0

    @property
    def group(self):
        return "技能攻击力" if self.kind == "信念攻击" else self.kind


def parse_card(title, body, stars):
    title, body = normalize(title), normalize(body)
    text = title + body
    if "因子" in title or "每回合SP" in title:
        return Card("忽略")
    if "有色结晶" in title:
        return Card("有色结晶", stars) if stars in (1, 2, 3) else None
    if re.search(r"士气等级(?:达到)?最[高大]", title):
        return Card("士气")
    if re.search(r"信念[+＋]10(?!\d)", text):
        return Card("信念")
    if "OD+" in title or "OD＋" in title:
        return Card("忽略")
    if "技能使用次数" in title and ("回复" in title or "恢复" in title):
        return Card("回复")
    if "属性抗性" in title:
        if any(k in text for k in "斩突打"):
            return Card("忽略")
        kind = "属性抗性"
    elif "技能攻击力" in title:
        if "最大" in body and "信念" not in text:
            return None
        kind = "信念攻击" if "信念" in text else "技能攻击力"
    elif "暴击伤害" in text or "CRT" in title:
        kind = "暴击伤害"
    else:
        return Card("忽略") if title else None
    values = re.findall(r"(\d+)[%％]", body)
    if not values:
        return None
    return Card(kind, int(values[-1]))


def count_stars(image):
    """只统计底边独立的金色星形，按卡宽归一化。"""
    hsv = cv2.cvtColor(cv2.resize(image, (256, 396)), cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(hsv[363:395, 62:194], (12, 110, 170), (37, 255, 255))
    stats = cv2.connectedComponentsWithStats(mask)[2][1:]
    count = sum(1 for x, y, w, h, area in stats if 12 <= w <= 32 and 12 <= h <= 31 and area >= 110)
    # 蓝、粉、彩色卡面用作交叉检查，避免把残缺的三星读成一星。
    hue = hsv[80:345, 14:29, 0]
    if count == 1 and (hue > 120).mean() > .6:
        return 0
    if count == 2 and (hue < 115).mean() > .6:
        return 0
    return count


def refresh_available(image):
    # 可刷新时为紫色圆钮，次数耗尽后变灰。
    return cv2.cvtColor(image, cv2.COLOR_BGR2HSV)[:, :, 1].mean() > 38


class Strategy:
    def __init__(self, config, completed=()):
        self.config = config
        self.done = set(completed).intersection(BUFFS)
        self.pending = set()
        self.active = []
        self.reserve = []
        self.initialized = False

    def sync(self, active, reserve):
        held = {c.kind for c in active + reserve}
        self.done.update(self.pending - held)
        self.pending = {c.kind for c in active if c.kind in BUFFS}
        self.active, self.reserve = list(active), list(reserve)
        self.initialized = True

    def acquired(self, card, old=None):
        if card.kind == "回复":
            return
        if old is not None:
            self.active[self.active.index(old)] = card
        else:
            self.active.append(card)
        if card.kind in BUFFS:
            self.pending.add(card.kind)

    def consume_buffs(self):
        if self.pending:
            self.done.update(self.pending)
            self.active = [card for card in self.active if card.kind not in self.pending]
            self.pending.clear()

    def reserve_candidate(self):
        if not self.reserve or self.pending or len(self.active) >= 4:
            return None
        if self.waiting:
            return max((c for c in self.reserve if c.kind in self.waiting),
                       key=self.priority, default=None)
        # 禁用获取不等于已经生效，常驻储备仍需两项增益都完成。
        if not set(BUFFS).issubset(self.done):
            return None
        cards = [c for c in self.reserve if c.kind not in BUFFS and c.kind != "回复"]
        best = self.best(cards)
        return cards[best[0]] if best else None

    def upgrades_only(self):
        return (self.config.get("常驻卡满后直接弃置", True)
                and len(self.active) == 4 and not self.pending and not self.waiting)

    @property
    def waiting(self):
        return {k for k in BUFFS if self.config["获取" + k]} - self.done

    def locked(self, card):
        return card.kind == "信念攻击" and "信念" not in self.done

    def priority(self, card):
        if card.kind in BUFFS:
            return (100 if card.kind == "士气" else 95) if card.kind in self.waiting else 0
        if card.kind == "回复":
            return int(self.config["发动回复技能使用次数"])
        if card.group not in PRIORITIES:
            return 0
        score = self.config[card.group + "优先级"]
        if card.kind == "信念攻击":
            if not self.config["使用信念技能攻击力"] or self.locked(card):
                return 0
        return score

    def action(self, card):
        """返回操作和需要替换的旧卡，储备操作不占用发动位。"""
        if not self.priority(card):
            return None
        if card.kind == "回复":
            return "发动", None
        if card.kind in BUFFS:
            if card.kind in self.pending or card in self.reserve:
                return None
            if self.pending and len(self.active) == 4:
                return ("储备", None) if len(self.reserve) < len(HELD_X) else None
        elif self.waiting and len(self.active) == 3 and not self.pending:
            # 未满四格时游戏只能追加，连同类升级也会占掉预留位。
            return None
        same = [c for c in self.active if c.group == card.group]
        if any(c.value >= card.value for c in same):
            return None
        if len(self.active) < 4:
            return "发动", None
        if same:
            return "发动", min(same, key=lambda c: c.value)
        # 空位时升级可能留下同类低级卡，优先让它腾位。
        weaker = [c for c in self.active if any(
            other.group == c.group and other.value > c.value for other in self.active)]
        if weaker:
            return "发动", min(weaker, key=self.priority)
        permanent = [c for c in self.active if c.kind not in BUFFS]
        if permanent and (card.kind in BUFFS or not self.upgrades_only()):
            old = min(permanent, key=self.priority)
            if self.priority(card) > self.priority(old):
                return "发动", old
        return None

    def best(self, cards):
        candidates = ((i, self.action(c)) for i, c in enumerate(cards))
        return max(((i, a) for i, a in candidates if a),
                   key=lambda item: (self.priority(cards[item[0]]), cards[item[0]].value),
                   default=None)


SLOTS = (256, 640, 1024)
HELD_X = (302, 527, 752, 977)


class RepeatGuard:
    """同一提示在外层事件循环中反复出现时，沿用上次点击的计数。"""

    def __init__(self):
        self.reset()

    def reset(self):
        self.page = None
        self.count = 0
        self.next_click = 0

    def allow(self, task, page):
        if page != self.page:
            self.reset()
            self.page = page
        delay = self.next_click - monotonic()
        if delay > 0:
            task.sleep(delay)
            # 等待后由外层重新取帧，不能直接点旧坐标。
            return False
        if self.count > MAX_RECLICKS:
            raise RuntimeError(f"{page} 补点 {MAX_RECLICKS} 次后仍未关闭")
        self.count += 1
        self.next_click = monotonic() + RETRY_INTERVAL
        return True


class CardScreen:
    def __init__(self, task):
        self.t = task
        self.defeat_settled = False
        self.continue_guard = RepeatGuard()
        self.rounds = None
        self.road_rounds = None
        self.partners = None
        self.energy_battles = None
        self.in_energy_battle = False

    def energy_notice(self):
        return (self.text(525, 300, 756, 377) == "已将能量用尽"
                and self.text(510, 500, 769, 610) == "OK")

    def exploration_auto(self):
        state = self.text(400, 34, 525, 80).replace("0", "O")
        if state in ("AUTOON", "AUTOOFF"):
            return state

    def begin_extra_battles(self, strategy):
        if self.energy_battles is None:
            self.energy_battles = 0
            self.t.energy_progress = 0
            self.t.log_info("已将能量用尽，后续战斗 0/5")
        else:
            self.t.log_info(f"再次耗尽能量，保留战斗计数 {self.energy_battles}/5")
        self.dismiss_energy_notice()
        self.in_energy_battle = False
        if not strategy.config.get("能量耗尽后再战5次", False) or self.energy_battles >= 5:
            return False
        self.t.manual_rewards = True
        return True

    def count_energy_battle(self):
        if self.energy_battles is not None and self.energy_battles < 5 and not self.in_energy_battle:
            self.in_energy_battle = True
            self.energy_battles += 1
            self.t.energy_progress = self.energy_battles
            self.t.log_info(f"能量耗尽后战斗 {self.energy_battles}/5")

    def retreat_reward_visible(self):
        # 主动撤退后的奖励结算页右下角也提示点击继续，但位置不同于战斗奖励页。
        return ("讨伐分数明细" in self.text(750, 100, 1130, 180)
                and "点击画面继续" in self.text(1000, 640, 1280, 720))

    def defeat_visible(self):
        return ("战败惩罚" in self.text(875, 362, 1025, 425)
                and "讨伐分数明细" in self.text(750, 100, 1130, 180))

    def finish_defeat(self):
        self.t.energy_progress = None
        self.finish_reward("战败")
        self.defeat_settled = True
        self.t.log_info("梦幻螺旋战败，已确认奖励")
        return False

    def floor_selection_visible(self):
        return (self.t.text_at(95, 10, 250, 55) == "梦幻螺旋"
                and bool(self.t.visible_floors()))

    def battle_menu_visible(self):
        return (self.text(867, 303, 985, 348) == "废域"
                and self.text(870, 165, 1010, 222) == "棱镜战")

    def retreat_destination(self):
        if self.floor_selection_visible():
            return "梦幻螺旋关卡页面"
        if self.battle_menu_visible():
            return "战斗菜单"

    def finish_exploration(self, strategy):
        # 关 AUTO 时可能已触发下一事件。处理后重新读状态，不走恢复探索逻辑。
        stopping = False

        def event():
            if self.defeat_visible():
                return "战败"
            if self.energy_notice():
                return "能量耗尽"
            auto = self.exploration_auto()
            if auto == "AUTOON" and not stopping:
                return "关闭探索"
            if self.rest_stop():
                return "休息"
            if self.fork():
                return "岔路"
            if strategy.config.get("自动选卡", True) and self.choice():
                return "选卡"
            return self.continue_prompt() or ("撤退" if auto == "AUTOOFF" else None)

        while True:
            check = event
            if stopping:
                check = self.retry_while_waiting(event,
                    lambda: self.exploration_auto() == "AUTOON" and self.exploring(),
                    lambda _: self.t.tap(462, 57))
            state = self.t.require(check, "撤退前未确认探索 AUTO OFF 或可处理的事件")
            if state not in ("战斗奖励", "点击画面继续"):
                self.continue_guard.reset()
            if state == "战败":
                return self.finish_defeat()
            if state == "撤退":
                return self.retreat_to_floors()
            stopping = state == "关闭探索"
            if state == "能量耗尽":
                self.dismiss_energy_notice()
            elif stopping:
                self.t.tap(462, 57)
            elif state == "选卡":
                self.pick(strategy)
                self.t.sleep(.6)
            elif state == "岔路":
                self.choose_road(strategy.config.get("岔路选择", ROAD_PRIORITY))
            elif state == "休息":
                self.recover_energy()
            else:
                self.click_continue(state)

    @staticmethod
    def retry_while_waiting(target, source, click):
        # 共用外层 require 的截止时间。只在原界面仍可确认时补点。
        next_check = monotonic() + RETRY_INTERVAL
        remaining = MAX_RECLICKS

        def check():
            nonlocal next_check, remaining
            result = target()
            if not result and remaining and monotonic() >= next_check:
                control = source()
                if control:
                    click(control)
                    remaining -= 1
                next_check = monotonic() + RETRY_INTERVAL
            return result

        return check

    def wait_after_tap(self, target, source, position, message):
        return self.t.require(self.retry_while_waiting(target, source,
                              lambda _: self.t.tap(*position)), message)

    def dismiss_energy_notice(self):
        self.t.require(self.energy_notice, "未确认能量耗尽提示")
        self.t.tap(640, 552)
        self.t.require(self.retry_while_waiting(lambda: not self.energy_notice(), self.energy_notice,
                                                lambda _: self.t.tap(640, 552)), "能量耗尽提示未关闭")

    def retreat_to_floors(self):
        def menu_visible():
            return (self.exploration_auto() == "AUTOOFF" and self.exploring()
                    and "菜单" in self.text(36, 636, 176, 706))

        def retreat_button():
            return self.button("撤退", (244, 100, 342, 166))

        def confirmation():
            return ("要返回吗" in self.text(512, 298, 773, 383)
                    and self.button("OK", (687, 502, 935, 603)))

        self.t.require(menu_visible, "未确认探索 AUTO OFF 或未找到探索页面左下角菜单")
        self.t.log_info("探索结束：主动撤退")
        self.t.tap(109, 635)
        self.t.require(self.retry_while_waiting(retreat_button, menu_visible, lambda _: self.t.tap(109, 635)),
                       "打开菜单后未找到撤退选项")
        self.click_button("撤退", (244, 100, 342, 166))
        self.t.require(self.retry_while_waiting(confirmation,
                       lambda: "要返回吗" not in self.text(512, 298, 773, 383) and retreat_button(),
                       self.click_box),
                       "点击撤退后未出现确认窗口")
        self.t.log_info("确认主动撤退")
        self.click_button("OK", (687, 502, 935, 603))
        self.t.require(self.retry_while_waiting(self.retreat_reward_visible, confirmation, self.click_box),
                       "确认主动撤退后未进入奖励结算页", 60)
        return self.finish_reward("撤退")

    def finish_reward(self, reason):
        self.t.log_info(f"确认{reason}奖励并继续")
        self.t.tap(640, 600)
        destination = self.t.require(self.retry_while_waiting(
                                     self.retreat_destination, self.retreat_reward_visible,
                                     lambda _: self.t.tap(640, 600)),
                                     f"确认{reason}奖励后未返回梦幻螺旋关卡页面或战斗菜单", 120)
        self.t.log_info(f"已返回{destination}，本次探索完成")
        return True

    def text(self, *region):
        boxes = self.t.read(*region)
        return normalize("".join(b.name for b in sorted(boxes, key=lambda b: (b.y, b.x))))

    def choice(self):
        return "获取的卡片" in self.text(465, 51, 820, 116)

    def exploring(self):
        return "持有卡片" in self.text(40, 80, 235, 130)

    def fork(self):
        return self.text(534, 31, 659, 88) == "岔路"

    def rest_stop(self):
        title = self.text(541, 31, 759, 89)
        return "休息点" in title or "休息目标地点" in title

    def continue_prompt(self):
        if "战斗奖励" in self.text(40, 10, 220, 72) and (
                self.text(65, 320, 240, 390) == "获取道具"
                or self.text(65, 222, 218, 288) == "获取道具"):
            return "战斗奖励"
        if "点击画面继续" in self.text(440, 545, 840, 712):
            return "点击画面继续"

    def click_continue(self, page):
        if not self.continue_guard.allow(self.t, page):
            return
        self.t.log_info(f"梦幻螺旋：{page}")
        self.t.tap(640, 360 if page == "战斗奖励" else 597)
        self.t.sleep(1)

    def finish_manual_battle(self):
        # 手动操作期间只观察战后提示，不执行普通战斗的 AUTO 或通用弹窗逻辑。
        def prompt():
            if self.t.close_spiral_dialog() is True:
                return "已关闭弹窗"
            if self.t.reward_notice():
                self.t.check_dialogs()
                return "已关闭弹窗"
            if self.energy_notice():
                return "能量耗尽"
            if self.defeat_visible():
                return "战败"
            page = self.continue_prompt()
            if not page:
                if self.t.handle_rollover_dialog() is True:
                    return "已关闭弹窗"
                self.t.sleep(.5)
            return page

        for _ in range(50):
            page = self.t.wait_until(prompt, time_out=1800, settle_time=0)
            if page not in ("战斗奖励", "点击画面继续"):
                self.continue_guard.reset()
            if page == "已关闭弹窗":
                continue
            if page == "战败":
                return self.finish_defeat()
            if page == "能量耗尽":
                return True
            if not page:
                self.t.log_info("等待 Boss 战结算超时，停止任务")
                return
            self.click_continue(page)
            if page == "战斗奖励":
                return True
        raise RuntimeError("战后继续提示持续出现，停止点击")

    def recover_energy(self):
        def ready():
            nonlocal at_rest
            at_rest = self.rest_stop()
            return at_rest and self.text(535, 219, 885, 295).startswith(("能量回复", "能量恢复"))

        at_rest = False
        for attempt in range(1, MAX_RECLICKS + 2):
            if not ready() and not self.t.wait_for_screen(ready, time_out=RETRY_INTERVAL, settle_time=0):
                if not at_rest:
                    if attempt > 1:
                        return
                    raise RuntimeError("未确认休息目标地点")
                raise RuntimeError("未确认休息目标地点的能量恢复选项")
            self.t.log_info(f"休息目标地点：能量恢复，第 {attempt} 次尝试")
            self.t.tap(633, 257)
            if self.t.wait_for_screen(lambda: not self.rest_stop(), time_out=RETRY_INTERVAL, settle_time=0):
                return
        raise RuntimeError(f"选择能量恢复并补点 {MAX_RECLICKS} 次后仍停留在休息目标地点")

    def battle_auto_state(self):
        state = self.text(185, 15, 315, 69).replace("0", "O")
        if state in ("AUTOON", "AUTOOFF"):
            return state

    def stop_battle_auto(self, state=None):
        # 战斗按钮位于左上角，不能用探索 AUTO 或右下角快捷键说明判定。
        if state is None:
            state = self.t.require(self.battle_auto_state, "未确认战斗 AUTO 状态")
        if state == "AUTOON":
            self.t.tap(250, 42)
            self.wait_after_tap(lambda: self.battle_auto_state() == "AUTOOFF",
                                lambda: self.battle_auto_state() == "AUTOON",
                                (250, 42), "未确认战斗 AUTO 已关闭")
        self.t.log_info("战斗 AUTO 已关闭")

    def battle_finished(self):
        # 排轴只观察，退出后由结算流程按弹窗类型点击。
        return (self.t.spiral_reward_banner() or self.continue_prompt()
                or self.t.talent_dialog_visible() or self.t.crystal_dialog_visible()
                or self.t.player_rank_visible() or self.t.reward_notice()
                or self.energy_notice() or self.defeat_visible())

    def road_finished(self):
        # 普通战斗可能直接回到探索或选卡，不一定显示 Boss 的结算提示。
        if self.battle_auto_state():
            return False
        return (self.battle_finished() or self.exploration_auto() or self.choice()
                or self.fork()
                or self.rest_stop() or self.on_home_or_finished())

    def play_plan(self, *, expect_victory=False, road=False):
        """战斗已结束或单独试跑完成时返回 True，异常交接后返回 False。"""
        finished = self.road_finished if road else self.battle_finished
        background = expect_victory and self.t.config.get("探索中后台排轴", True) is True
        player = BattlePlayer(self.t, finished, self.partners, background=background)
        battle = "道中战斗" if road else "Boss 战"
        self.t.log_info(f"{battle}执行{'后台' if background else '前台'}排轴")
        try:
            if player.play(self.road_rounds if road else self.rounds) is False:
                return True
            if expect_victory and player.await_action(player.ready, f"未确认{battle}结算"):
                raise BattleError(f"排轴已用完，{battle}仍在继续")
            return True
        except BattleError as exc:
            if finished():
                return True
            reason = str(exc)
            key = "道中排轴异常处理" if road else "排轴异常处理"
            action = self.t.config[key]
            if action == "切换至 AUTO FULL" or (road and action == "切换至 AUTO NORMAL"):
                mode = action.removeprefix("切换至 ")
                self.t.log_info(f"排轴中断，尝试切换至 {mode}：{reason}")
                try:
                    self.fallback_auto(player, mode)
                    return False
                except BattleError as error:
                    reason += f"。未能切换 {mode}，{error}"
            prefix = "梦幻螺旋道中" if road else "梦幻螺旋"
            message = f"{prefix}排轴中断，请手动接管\n{reason}"
            self.t.log_info(message)
            self.t.notification(message, title=REMINDER_TITLE, tray=True)
            return False

    def run_road_battle(self):
        self.t.log_info("道中战斗，执行战斗方案")
        self.stop_battle_auto()
        if self.play_plan(road=True, expect_victory=True):
            return

        # 接管或回退 AUTO 后仍在同一场战斗，不能再次从首行开始。
        def ended():
            if self.road_finished():
                return True
            if self.t.handle_rollover_dialog() is True:
                return False
            self.t.sleep(.5)

        if not self.t.wait_until(ended, time_out=1800, settle_time=0):
            raise RuntimeError("等待道中战斗结算超时，停止任务")

    def fallback_auto(self, player, mode="AUTO FULL"):
        # 先退出技能栏或超频弹窗，避免把 AUTO 坐标点在其他界面上。
        if player.background:
            player.background_window()
        player.close_overlays()
        player.wait(player.ready, "未返回战斗指令界面")
        if player.od_panel() is True or player.menu() is True:
            raise BattleError("战斗面板尚未关闭")
        if self.battle_auto_state() != "AUTOOFF":
            raise BattleError("未确认 AUTO OFF")
        self.start_battle_auto(mode)
        if self.battle_auto_state() != "AUTOON":
            raise BattleError("未确认 AUTO ON")

    def start_battle_auto(self, mode="AUTO FULL"):
        if mode == "AUTO NORMAL":
            option, region, x = "NORMAL", (330, 17, 430, 66), 380
        elif mode == "AUTO FULL":
            option, region, x = "FULL", (456, 17, 542, 66), 494
        else:
            raise BattleError(f"未知自动战斗模式：{mode}")

        def state():
            auto = self.battle_auto_state()
            if auto == "AUTOON":
                return "AUTOON"
            if auto == "AUTOOFF" and self.text(*region) == option:
                return option

        # 入场动画期间按钮已可见，但点击可能尚未生效。每次重试前重新确认开关。
        for attempt in range(1, MAX_RECLICKS + 2):
            if self.battle_auto_state() != "AUTOOFF":
                return
            visible = state()
            if visible is None:
                self.t.log_info(f"战斗 AUTO OFF，第 {attempt} 次尝试开启")
                self.t.tap(250, 42)
                visible = self.t.wait_for_screen(state, time_out=RETRY_INTERVAL, settle_time=0)
            if visible == option:
                self.t.tap(x, 42)
                if not self.t.wait_for_screen(lambda: self.battle_auto_state() == "AUTOON",
                                              time_out=RETRY_INTERVAL, settle_time=0):
                    continue
            elif visible != "AUTOON":
                continue
            self.t.log_info(f"已开启战斗 AUTO，目标模式 {option}")
            return
        raise BattleError(f"补点 {MAX_RECLICKS} 次后仍未确认战斗 AUTO 已开启")

    def choose_road(self, mode=ROAD_PRIORITY):
        for attempt in range(1, 4):
            self.t.sleep(1)
            self.t.executor.next_frame(time_out=2)
            roads = [(normalize(box.name), box) for box in self.t.read(450, 145, 1250, 600)]
            roads = [(name, box) for name, box in roads if "道路" in name]
            # 同一选项可能被 OCR 拆成两个都包含“道路”的文本框。
            roads.sort(key=lambda item: item[1].y)
            if len(roads) >= 2 and roads[-1][1].y >= roads[0][1].y + roads[0][1].height:
                break
            self.t.log_info(f"岔路选项不完整（{attempt}/3），识别到 {len(roads)} 条道路")
        else:
            raise RuntimeError("未能识别完整的岔路选项")
        if mode == "随机":
            name, box = random.choice(roads)
        else:
            name, box = next((road for road in roads if "光芒" in road[0]), roads[0])
        self.t.log_info(f"岔路：{name}")
        self.t.precise_click(box.x + box.width // 2, box.y + box.height // 2)
        def same_road():
            if self.fork():
                return next((b for b in self.t.read(450, 145, 1250, 600)
                             if normalize(b.name) == name and abs(b.y - box.y) < box.height), None)

        self.t.require(self.retry_while_waiting(lambda: not self.fork(), same_road, self.click_box),
                       "选择道路后仍停留在岔路界面")

    def listing(self):
        title = self.text(500, 50, 780, 115)
        return "附加效果卡列表" in title or "卡牌列表" in title

    def image(self, *region):
        return self.t.viewport.crop(self.t.frame, *region)

    def card(self, x, y, held=False):
        half, h = (102, 317) if held else (128, 396)
        left, right = x - half, x + half
        stars = count_stars(self.image(left, y, right, y+h))
        if not stars:
            return None
        title = self.text(left+3, y+10, right-3, y+int(h*.28))
        body = self.text(left+3, y+int(h*.59), right-3, y+int(h*.92))
        return parse_card(title, body, stars)

    def offers(self):
        if self.choice():
            cards = [self.card(x, 140) for x in SLOTS]
            if all(cards):
                return cards

    def can_refresh(self, i):
        x = SLOTS[i]
        return refresh_available(self.image(x+112, 140, x+140, 167))

    def row(self, name):
        # 列表上下滑动，卡片顶边跟随分区标题。
        bars = self.t.read(180, 141, 410, 596)
        bar = next((b for b in bars if normalize(b.name).endswith(name)), None)
        if not bar:
            return None
        y = round(self.t.viewport.logical_y(bar.y + bar.height/2)) + 27
        empty = "没有储备中的卡片" if name == "储备" else "没有发动中的卡片"
        if y >= 627:
            return None
        if empty in self.text(450, y, 830, min(627, y+88)):
            return [], y
        # 列表下边缘会裁掉卡片。必须看全底部星级才能识别整行。
        if y + 317 > 627:
            return None
        cards = []
        for x in HELD_X:
            c = self.card(x, y, True)
            if not c:
                # 卡面色彩鲜艳。读不到星级或文字时不可把有卡位置当作空位。
                if cv2.cvtColor(self.image(x-90, y+25, x+90, y+280), cv2.COLOR_BGR2HSV)[:,:,1].mean() > 65:
                    return None
                break
            cards.append(c)
        return (cards, y) if cards else None

    def read_row(self, name):
        reserve = name == "储备"
        start, end = (585, 178) if reserve else (178, 585)
        for attempt in range(1, MAX_RECLICKS + 2):
            result = self.row(name)
            if result:
                return result
            if not self.listing():
                raise RuntimeError("持有卡片列表已关闭")
            # 滑块已到下端时仅等待 OCR，避免在卡面上反复拖动。
            if reserve and self.image(1118, 607, 1124, 620).mean() > 110:
                break
            self.t.log_info(f"{name}区未完整显示，第 {attempt} 次滚动")
            # 优先从列表空隙拖动；鼠标移动打断拖动时也要根据新画面重试。
            self.t.drag_vertical(864 if attempt % 2 else 415, start, end)
            self.t.sleep(RETRY_INTERVAL)
            self.t.executor.next_frame(time_out=2)
        return self.t.require(lambda: self.row(name), "无法确认卡片列表中的" + name)

    def inventory(self, strategy):
        active, _ = self.read_row("发动中")
        reserve, y = self.read_row("储备")
        strategy.sync(active, reserve)
        self.t.log_info(f"发动中 {active}，储备 {reserve}，已生效 {strategy.done}")
        return y

    def open_list(self, picking):
        def entry():
            if picking:
                return self.choice() and "持有卡片" in self.text(30, 34, 216, 94)
            return self.exploring()

        self.t.require(entry, "未确认持有卡片入口")
        position = (116, 64) if picking else (139, 105)
        self.t.tap(*position)
        self.t.require(self.retry_while_waiting(self.listing, entry, lambda _: self.t.tap(*position)),
                       "未进入持有卡片列表")
        self.t.sleep(.4)

    def close_list(self, picking):
        self.t.require(self.listing, "卡片列表已变化")
        self.t.tap(1150, 80)
        self.t.require(self.retry_while_waiting(self.choice if picking else self.exploring,
                       self.listing, lambda _: self.t.tap(1150, 80)), "关闭卡片列表后画面异常")

    def refresh(self, strategy):
        cards = self.t.require(self.offers, "未能完整识别三张卡片")
        if self.t.config["自动刷新"]:
            for i, x in enumerate(SLOTS):
                if strategy.action(cards[i]) or not self.can_refresh(i):
                    continue
                for attempt in range(1, MAX_RECLICKS + 2):
                    self.t.log_info(f"刷新第 {i+1} 张卡片 {cards[i]}，第 {attempt} 次尝试")
                    self.t.tap(x+126, 153)
                    if self.t.wait_for_screen(lambda: self.choice() and not self.can_refresh(i),
                                              time_out=RETRY_INTERVAL, settle_time=.3):
                        break
                    self.t.require(lambda: self.choice() and self.choice_buttons_visible(),
                                   "刷新后未确认三选一页面")
                    if not self.can_refresh(i) or self.card(x, 140) != cards[i]:
                        break
                else:
                    self.t.log_info(f"第 {i+1} 张仍有刷新次数，按当前卡面继续")
                # 只重读刷新的位置，保留其他候选，避免沿用刷新前的卡面。
                current = self.t.wait_for_screen(lambda: self.card(x, 140) if self.choice() else None,
                                                 time_out=4, settle_time=.3)
                if not current:
                    self.t.require(lambda: self.choice() and self.choice_buttons_visible(),
                                   "刷新后未确认三选一页面")
                    self.t.log_info(f"未识别第 {i+1} 张刷新结果，本轮跳过该位置")
                cards[i] = current or Card("忽略")
        return cards

    def button(self, label, region):
        for b in self.t.read(*region):
            if normalize(b.name) == label:
                return b
        return None

    def click_button(self, label, region):
        box = self.t.require(lambda: self.button(label, region), "未识别到按钮 " + label)
        self.click_box(box)

    def click_box(self, box):
        self.t.precise_click(box.x + box.width//2, box.y + box.height//2)

    def pick(self, strategy):
        if not strategy.initialized:
            self.open_list(True)
            self.inventory(strategy)
            self.close_list(True)
        if strategy.upgrades_only():
            cards = self.t.require(self.offers, "满卡后未能识别三张候选卡")
        else:
            cards = self.refresh(strategy)
        best = strategy.best(cards)
        card = action = None
        if not best:
            self.t.log_info(f"无可用卡片，弃置本轮 {cards}")
            self.t.require(lambda: self.choice() and self.choice_buttons_visible(), "未确认三选一页面的弃置按钮")
            self.discard_choice()
        else:
            i, (action, old) = best
            card = cards[i]
            self.t.log_info(f"第 {i+1} 张 {card}，{action}")
            position = (SLOTS[i], 344)
            self.t.tap(*position)

            def same_offer():
                return (self.choice() and self.choice_buttons_visible()
                        and self.card(SLOTS[i], 140) == card)

            self.wait_after_tap(lambda: not self.choice() or not self.choice_buttons_visible(),
                                same_offer, position, f"选择 {card} 后未离开三选一页面")
            if card.kind == "回复":
                self.t.sleep(.7)
            if action == "储备":
                self.store_buff(card)
            elif card.kind != "回复" or (self.choice() and not self.choice_buttons_visible()):
                self.activate(card, old)
            if action != "储备":
                self.t.require(lambda: not self.choice(), "未退出选卡页面")
        if action == "储备":
            strategy.reserve.append(card)
        elif card:
            strategy.acquired(card, old)

    def discard_choice(self):
        region = (650, 360, 1040, 630)

        def confirmation():
            return "弃置" in self.text(300, 210, 980, 410) and self.button("OK", region)

        def result():
            if confirmation():
                return "确认"
            if not self.choice():
                return "结束"

        self.t.tap(1173, 65)
        state = self.wait_after_tap(result, lambda: self.choice() and self.choice_buttons_visible(),
                                    (1173, 65), "未确认弃置结果")
        if state == "确认":
            self.click_button("OK", region)
            self.t.require(self.retry_while_waiting(lambda: not confirmation() and not self.choice(),
                           confirmation, self.click_box), "未退出弃置确认")

    def store_buff(self, card):
        def detail():
            if (not self.choice() or self.choice_buttons_visible()
                    or self.card(640, 140) != card or not self.activate_visible()):
                return False
            # 左侧按钮在其他详情页也可能是“弃置”，必须核对文字。
            return (self.text(335, 425, 420, 480) == "储备"
                    or self.text(260, 400, 470, 510).endswith("储备"))

        self.t.require(detail, f"未确认 {card} 的储备按钮")
        self.t.tap(370, 452)
        self.wait_after_tap(lambda: not self.choice(), detail, (370, 452), "储备后未退出选卡页面")

    def activate_visible(self):
        # 宽框内的图标有时会被识别为“中发动”。
        return (self.text(873, 425, 945, 480) == "发动"
                or self.text(810, 404, 1020, 505).endswith("发动"))

    def replacing(self):
        # 满位提示是单行长句，右端的“卡片”在 x=940 附近。
        title = self.text(280, 106, 1000, 183)
        return any(word in title for word in ("舍弃", "捨棄", "弃置", "丢弃", "替换")) and "卡片" in title

    def activate(self, card, old):
        def detail():
            return (self.choice() and not self.choice_buttons_visible()
                    and self.card(640, 140) == card and self.activate_visible())

        self.t.require(detail, f"未确认选中的 {card} 或发动按钮")
        self.t.tap(909, 452)
        if old is not None:
            self.wait_after_tap(self.replacing, detail, (909, 452), "满位发动后未确认替换页面")
            self.replace_card(old)
        else:
            self.wait_after_tap(lambda: not self.choice(), detail, (909, 452),
                                f"发动 {card} 后未退出选卡页面")

    def replace_card(self, old):
        # 在替换页核实旧卡，不能假定持有列表的顺序与这里一致。
        def locate():
            for x in (210, 510, 790, 1070):
                for y in (220, 210, 230, 200, 240):
                    if self.card(x, y) == old:
                        return x

        x = self.t.require(locate, f"替换页未找到 {old}")
        self.t.log_info(f"满位替换 {old}")
        self.t.tap(x, 410)
        region = (x-100, 187, x+100, 292)
        def discard_visible():
            return self.replacing() and any(
                word in self.text(*region) for word in ("舍弃", "捨棄", "弃置", "丢弃"))

        self.wait_after_tap(discard_visible, lambda: self.replacing() and locate() == x,
                            (x, 410), "未确认目标卡的弃置按钮")
        self.t.tap(x, 240)
        self.wait_after_tap(lambda: not self.replacing(), discard_visible,
                            (x, 240), "未退出替换页面")

    def choice_buttons_visible(self):
        # 垃圾桶图标可能与文字一起被读作“血弃置”，优先只读文字。
        return (self.text(1143, 39, 1212, 91) == "弃置"
                or self.text(1060, 15, 1278, 113).endswith("弃置"))

    def reserve_detail(self, card):
        if self.text(480, 105, 800, 159) not in ("库存中", "储备"):
            return False
        stars = count_stars(self.image(503, 166, 777, 589))
        if not stars:
            return False
        shown = parse_card(self.text(512, 180, 768, 278), self.text(512, 417, 768, 553), stars)
        return shown == card and (self.text(878, 474, 950, 526) == "发动"
                                  or self.text(805, 450, 1025, 553).endswith("发动"))

    def fill_reserve(self, strategy, y):
        while card := strategy.reserve_candidate():
            if y is None:
                cards, y = self.read_row("储备")
                if cards != strategy.reserve:
                    raise RuntimeError("储备列表已变化，停止补位")
            self.t.log_info(f"从储备发动 {card}")
            position = (HELD_X[strategy.reserve.index(card)], y + 155)
            self.t.tap(*position)
            self.wait_after_tap(lambda: self.reserve_detail(card),
                                lambda: self.listing() and self.row("储备") == (strategy.reserve, y),
                                position, f"未确认储备卡 {card} 或发动按钮")
            self.t.tap(912, 500)
            self.wait_after_tap(self.listing, lambda: self.reserve_detail(card),
                                (912, 500), "储备发动后未返回列表")
            self.t.sleep(.4)
            active, _ = self.read_row("发动中")
            if Counter(active) != Counter(strategy.active + [card]):
                raise RuntimeError(f"未确认储备卡 {card} 已补入空位")
            remaining = strategy.reserve.copy()
            remaining.remove(card)
            strategy.sync(active, remaining)
            y = None

    def manage(self, strategy):
        self.open_list(False)
        y = self.inventory(strategy)
        if strategy.reserve_candidate():
            self.fill_reserve(strategy, y)
        self.close_list(False)
        # 打开探索中的列表会关闭自动探索。
        state = self.t.require(lambda: self.text(400, 34, 525, 80).replace("0", "O")
                               or None, "未确认探索自动状态")
        if state == "AUTOOFF":
            self.t.start_normal()
        elif state != "AUTOON":
            raise RuntimeError("未确认探索自动状态")

    def run(self, strategy, takeover, *, completed_energy_battles=None):
        try:
            finished = self._run(strategy, takeover, completed_energy_battles)
            if finished:
                self.t.energy_progress = None
            return finished
        finally:
            self.t.manual_rewards = False

    def _run(self, strategy, takeover, completed_energy_battles):
        # 获取页面的列表只能查看，实际更换需返回探索画面。
        if completed_energy_battles is not None:
            if (not takeover or type(completed_energy_battles) is not int
                    or not 0 <= completed_energy_battles <= 5
                    or not strategy.config.get("能量耗尽后再战5次", False)
                    or not self.exploring() or self.energy_notice()
                    or not re.search(r"(?<!\d)0/100", self.text(42, 13, 330, 75))):
                raise RuntimeError("不能按指定战斗次数接管，请核实零能量探索状态")
            self.t.log_info(f"接管零能量探索，已完成 {completed_energy_battles}/5 战")
        # 仅在同一任务实例中保留未完成探索的计数。
        if not takeover:
            strategy.sync([], [])
        saved = self.t.energy_progress if takeover else None
        if type(saved) is int:
            completed_energy_battles = max(saved, completed_energy_battles or 0)
            self.t.log_info(f"恢复本轮能量耗尽后战斗计数 {completed_energy_battles}/5")
        self.energy_battles = completed_energy_battles
        self.t.manual_rewards = self.energy_battles is not None
        if self.t.manual_rewards:
            self.t.energy_progress = self.energy_battles
        self.in_energy_battle = False
        after_rest = False
        auto_pick = strategy.config.get("自动选卡", True)
        while True:
            manage = auto_pick and not after_rest and ((takeover and not strategy.initialized)
                                                       or strategy.reserve_candidate() is not None)
            off_seen = False
            boss_auto = None
            fast_poll = after_rest and strategy.config.get("Boss 战斗") != "AUTO FULL"
            if fast_poll:
                started = monotonic()
                next_check = started + 2

            def event():
                nonlocal off_seen, boss_auto, next_check
                previous_off, off_seen = off_seen, False
                exploration = None
                returned = False
                auto = self.battle_auto_state()
                if fast_poll and not auto:
                    # 每次刷新先只读战斗 AUTO，定期检查弹窗与其他探索事件。
                    if monotonic() < next_check:
                        self.t.sleep(.1)
                        return
                    self.t.check_dialogs()
                    auto = self.battle_auto_state()
                    next_check = monotonic() + 2
                if auto:
                    self.count_energy_battle()
                elif self.defeat_visible():
                    return "战败"
                elif self.energy_notice():
                    return "能量耗尽"
                elif self.energy_battles is not None and (exploration := self.exploration_auto()):
                    returned = self.in_energy_battle
                    self.in_energy_battle = False
                    if self.energy_battles >= 5 or not strategy.config.get("能量耗尽后再战5次", False):
                        return "停止探索"
                if after_rest and auto:
                    boss_auto = auto
                    if fast_poll:
                        self.t.log_info(f"休息后 {monotonic() - started:.2f} 秒首次识别战斗 {auto}")
                    return "Boss 战斗"
                if auto and self.road_rounds:
                    return "道中排轴"
                if auto == "AUTOOFF":
                    return "开启战斗自动"
                if self.energy_battles is not None and not auto and self.battle_visible():
                    self.count_energy_battle()
                if self.rest_stop():
                    return "休息"
                if self.fork():
                    return "岔路"
                if auto_pick and self.choice():
                    return "选卡"
                if not auto and self.energy_battles is None and self.exploring():
                    if re.search(r"(?<!\d)0/100(?!\d)", self.text(42, 13, 330, 75)):
                        self.t.log_info("能量为零且未确认耗尽弹窗，停止探索并撤退")
                        return "停止探索"
                if manage and not auto and self.exploring():
                    return "管理"
                if strategy.pending and (auto or self.battle_visible()):
                    return "战斗"
                if not auto:
                    page = self.continue_prompt()
                    if page:
                        return page
                if self.on_home_or_finished():
                    return "结束"
                # 战后可直接恢复。普通探索连续两帧确认，避免在转场时误点。
                if not auto and not after_rest:
                    if self.energy_battles is None:
                        exploration = self.exploration_auto()
                    if exploration == "AUTOOFF" and self.exploring() and not self.battle_visible():
                        if returned or previous_off:
                            return "恢复探索"
                        off_seen = True
                self.t.sleep(.1 if fast_poll else .6)

            wait = self.t.wait_until if fast_poll else self.t.wait_for_screen
            state = wait(event, time_out=180, settle_time=0)
            if state not in ("战斗奖励", "点击画面继续"):
                self.continue_guard.reset()
            if not state:
                self.t.log_info("180 秒内未确认选卡或探索结束，停止刷取")
                return False
            if state == "结束":
                return True
            if state == "战败":
                return self.finish_defeat()
            if state == "停止探索":
                return self.finish_exploration(strategy)
            if state == "恢复探索":
                self.t.log_info("探索界面 AUTO OFF，恢复 NORMAL 自动探索")
                self.t.start_normal()
                continue
            if state == "休息":
                self.recover_energy()
                after_rest = True
                continue
            if state == "Boss 战斗":
                strategy.consume_buffs()
                if strategy.config.get("Boss 战斗") == "AUTO FULL":
                    self.start_battle_auto()
                else:
                    self.stop_battle_auto(boss_auto)
                    if self.rounds:
                        self.play_plan(expect_victory=True)
                if not self.finish_manual_battle():
                    return False
                after_rest = False
                continue
            if state == "能量耗尽":
                if not self.begin_extra_battles(strategy):
                    return self.finish_exploration(strategy)
                continue
            if state in ("点击画面继续", "战斗奖励"):
                if state == "战斗奖励":
                    strategy.consume_buffs()
                    self.count_energy_battle()
                self.click_continue(state)
                continue
            if state in ("开启战斗自动", "道中排轴"):
                if state == "道中排轴":
                    self.run_road_battle()
                else:
                    self.start_battle_auto(strategy.config.get("道中战斗", "AUTO FULL"))
                strategy.consume_buffs()
                continue
            if state == "岔路":
                self.choose_road(strategy.config.get("岔路选择", ROAD_PRIORITY))
                continue
            if state == "战斗":
                strategy.consume_buffs()
                continue
            if state == "选卡":
                self.pick(strategy)
            elif state == "管理":
                self.manage(strategy)
            self.t.sleep(.6)

    def battle_visible(self):
        return (self.battle_auto_state() is not None
                or "TURN" in self.text(10, 390, 200, 505)
                or "AUTOON/OFF" in self.text(1040, 640, 1280, 720).replace("0", "O"))

    def on_home_or_finished(self):
        return (self.t.on_home() or self.result_visible() or self.retry_prompt()
                or self.text(95, 10, 250, 55) in ("梦幻螺旋", "废域"))

    def result_visible(self):
        return self.text(475, 40, 805, 125) in ("探索结果", "探索结束", "探索奖励", "探索完成")

    def retry_prompt(self):
        return ("再次挑战吗" in self.text(450, 275, 830, 410)
                and self.button("再次挑战", (640, 450, 1050, 660)))

    def advance_result(self, *, allow_retry=True):
        region = (300, 445, 1250, 715)

        def control():
            if not self.result_visible():
                return "已离开"
            for label in ("下一步", "确定", "OK", "返回主页", "再次挑战"):
                if self.button(label, region):
                    return label
            if "点击" in self.text(350, 420, 930, 715):
                return "点击"

        label = self.t.require(control, "未找到探索结算页的继续按钮")
        if label == "已离开":
            return
        if label == "再次挑战" and not allow_retry:
            raise RuntimeError("已提交再次挑战，拒绝重复点击")
        if label == "点击":
            self.t.tap(640, 600)
        else:
            self.click_button(label, region)
        return label
