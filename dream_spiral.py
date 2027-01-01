"""梦幻螺旋，出击后开启 NORMAL 自动探索。"""
import re
from time import monotonic

from ok.util.config import Config
from ok.util.file import get_relative_path, read_json_file

from daily_stamina import (MAX_RECLICKS, RETRY_INTERVAL, TeamBattleTask, RETRY_SOURCES,
                           TEAM_OPTIONS, normalize, selected_team)
from dream_spiral_cards import CardScreen, OPTIONS, PRIORITIES, ROAD_PRIORITY, RepeatGuard, Strategy
from battle_plan import Library, NO_PLAN, read_jpg, display_name, names
from battle_player import BattlePlayer, compile_axis, edit_distance
from title_entry import LoginBonusMixin


def resolve_plans(config, library):
    """表单预览与运行共用同一套队伍和站位检查。"""
    team, members, axes = None, (), {}
    for mode, key in (("Boss 战斗", "战斗方案"), ("道中战斗", "道中战斗方案")):
        if config.get(mode) != "战斗方案":
            continue
        name = config.get(key)
        if name not in library.plans:
            raise ValueError(f"请先在战斗方案页保存方案，并在梦幻螺旋中选择「{key}」")
        axis = read_jpg(library.load(name))
        current = tuple(display_name(role) for role, _, _ in axis.team)
        if members and members != current:
            differences = [f"第 {i} 位 Boss 为 {boss}，道中为 {road}"
                           for i, (boss, road) in enumerate(zip(members, current), 1)
                           if boss != road]
            raise ValueError("Boss 与道中角色或站位不一致：" + "；".join(differences))
        members = current
        number = library.plans[name]["team"]
        if number:
            if team and team != TEAM_OPTIONS[number]:
                raise ValueError(f"Boss 方案指定第 {team} 队，道中方案指定第 {number} 队，请统一队伍")
            team = TEAM_OPTIONS[number]
        axes[key] = axis
    if not axes:
        team = config.get("_无方案队伍", TEAM_OPTIONS[0])
        if team not in TEAM_OPTIONS:
            raise ValueError("请选择当前队伍或第 1 至 20 队")
    return team or TEAM_OPTIONS[0], members, axes


def clean_member(name):
    return re.sub(r"[^A-Z0-9\u3400-\u9fff]", "", name.upper())


def member_forms(name):
    yield name
    if name == "手冢":
        yield "手冢咲"
    # 编队卡片的长姓名会省略尾部，OCR 有时也会漏掉省略号。
    for length in range(5, len(name)):
        yield name[:length]


def member_matches(expected, actual):
    name, seen = clean_member(expected), clean_member(actual)
    if not name or not seen:
        return False
    if name == seen:
        return True
    # 至少保留两个匹配字符，长名字允许更多 OCR 错误。
    distance = min(edit_distance(form, seen) for form in member_forms(name))
    if distance > max(1, len(seen) // 3) or distance > max(len(name), len(seen)) - 2:
        return False
    # 同样近或更近的角色即使不在方案队伍里，也不能放行。
    for info in names()["characters"].values():
        other = clean_member(info["name"])
        if other != name:
            for form in member_forms(other):
                if abs(len(form) - len(seen)) <= distance and edit_distance(form, seen) <= distance:
                    return False
    return True


FLOORS = ("51F~", *(f"{n-4}F-{n}F" for n in range(50, 0, -5)))
SOURCES = (*RETRY_SOURCES, "日常体力")


def floor_label(text):
    label = normalize(text).replace("～", "~").replace("–", "-")
    return "51F~" if label == "51F" else label


class DreamSpiralTask(LoginBonusMixin, TeamBattleTask):
    SETTING_CONFIRMED = "_已确认废域队伍排列关闭"
    AUTO_REWARD_LIMIT = 50
    DIALOG_GUARD = RepeatGuard
    TICKET_LABEL = "废域入场券"
    REQUIRE_MAXIMUM = True
    UI_TIMEOUT = 60
    retry_transition = staticmethod(CardScreen.retry_while_waiting)

    def skip_login_lottery(self, title=None):
        if not self.login_lottery_visible(title):
            self.skip_guard.reset()
            return False
        if self.skip_guard.allow(self, "登录扭蛋"):
            self.tap_login_skip()
        return True

    def handle_rollover_dialog(self):
        # 跨天奖励可连续出现，每次只处理当前帧，保留探索和战斗进度。
        if self.handle_login_bonus():
            return True
        state = self.reward_state()
        if state == "ready":
            self.claim_login_reward()
        elif state == "animation":
            self.sleep(.5)
        return bool(state)

    def wait_for_screen(self, condition, **kwargs):
        def checked():
            result = condition()
            if not result:
                self.handle_rollover_dialog()
            return result

        return super().wait_for_screen(checked, **kwargs)

    def require(self, condition, message, timeout=UI_TIMEOUT):
        return super().require(condition, message, timeout)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.skip_guard = RepeatGuard()
        self.dialog_guard = RepeatGuard()
        self.name = "梦幻螺旋"
        self.description = "出击后开启 NORMAL 并按策略选卡。也可从探索或获取卡片界面接管。"
        self.default_config = {"接管时已生效增益": "无", **self.default_config}
        self.default_config[self.SETTING_CONFIRMED] = False
        self.energy_progress = None
        self.default_config.update({"层数": FLOORS[0], "消耗源": "体力石", "刷取次数": 1})
        self.config_type["刷取次数"] = {"min": 1}
        self.config_description["刷取次数"] = "包含当前场的总场数。每次新出击使用所选资源的最高可用倍率。"
        self.config_type.update({"层数": {"options": list(FLOORS)}, "消耗源": {"options": list(SOURCES)}})
        self.default_config["战败一次后立即停止"] = False
        self.config_description["战败一次后立即停止"] = "战败计入刷取次数。开启后确认战败奖励即停止，关闭时继续剩余场次。"
        self.default_config["能量耗尽后再战5次"] = False
        self.config_description["能量耗尽后再战5次"] = "从「已将能量用尽」提示开始计数，第五战后停止探索并主动撤退。关闭时不再追加战斗，确认提示后停止探索并主动撤退。"
        self.default_config.update({"Boss 战斗": "手动接管", "战斗方案": NO_PLAN, "排轴异常处理": "切换至 AUTO FULL"})
        self.default_config["后台排轴（实验）"] = False
        self.default_config["探索中后台排轴"] = True
        self.config_description["探索中后台排轴"] = "探索中的 Boss 和道中战斗方案使用 WGC 后台点击，不抢前台。请勿最小化或操作鼠标。关闭后使用前台排轴。"
        self.config_description["后台排轴（实验）"] = "仅接管当前 AUTO OFF 战斗，需要 WGC。请勿最小化或操作鼠标。支持超频和魔界骑兵。失败停止，不切换 AUTO。"
        self.config_type["Boss 战斗"] = {
            "options": ["手动接管", "战斗方案", "AUTO FULL"],
            "sub_configs": {"战斗方案": ["战斗方案", "排轴异常处理"]}}
        for settings in (self.default_config, self.config_type, self.config_description):
            settings.pop("队伍选择", None)
        self.default_config["_无方案队伍"] = TEAM_OPTIONS[0]
        self.config_description["Boss 战斗"] = "休息后的第一场战斗。与道中共用出击队伍。"
        self.plan_team = TEAM_OPTIONS[0]
        self.plan_members = ()
        self.config_description["战斗方案"] = "在「战斗方案」页导入 JPG 并绑定队伍。"
        self.config_type["排轴异常处理"] = {"options": ["切换至 AUTO FULL", "通知并等待接管"]}
        self.config_description["排轴异常处理"] = "排轴中断或探索中轴已用完但战斗仍继续时生效。无法确认 AUTO FULL 时通知接管。"
        try:
            plans = list(Library().plans)
        except (OSError, ValueError):
            plans = []
        self.config_type["战斗方案"] = {"options": [NO_PLAN, *plans]}
        self.default_config.update({"道中战斗": "AUTO FULL", "道中战斗方案": NO_PLAN,
                                    "道中排轴异常处理": "切换至 AUTO FULL"})
        self.config_type["道中战斗"] = {
            "options": ["AUTO FULL", "AUTO NORMAL", "战斗方案"],
            "sub_configs": {"战斗方案": ["道中战斗方案", "道中排轴异常处理"]}}
        self.config_type["道中战斗方案"] = {"options": [NO_PLAN, *plans]}
        self.config_type["道中排轴异常处理"] = {
            "options": ["切换至 AUTO FULL", "切换至 AUTO NORMAL", "通知并等待接管"]}
        self.config_description["道中战斗"] = "普通战斗及能量耗尽后的追加战斗。每场从方案首行开始，休息后的 Boss 战单独设置。"
        self.config_description["道中战斗方案"] = "与 Boss 方案共用出击队伍，六名角色和初始站位须一致。"
        self.config_description["道中排轴异常处理"] = "道中排轴中断或用完时生效。无法确认自动战斗开启时通知接管。"
        self.default_config.update({"岔路选择": ROAD_PRIORITY, "自动选卡": True, **OPTIONS})
        self.config_type["岔路选择"] = {"options": [ROAD_PRIORITY, "随机"]}
        self.config_type["自动选卡"] = {"sub_configs": {True: [*OPTIONS]}}
        self.config_description["常驻卡满后直接弃置"] = "所需增益生效且四张常驻卡满后不刷新，仍可升级、替换重复弱卡或获取缺少的增益。"
        self.config_type["接管时已生效增益"] = {"options": ["无", "士气", "信念", "士气和信念"]}
        self.config_description["接管时已生效增益"] = "仅中途接管时使用。已自动消失的增益卡无法从持有列表恢复。"
        for name in ("获取士气", "获取信念"):
            self.config_description[name] = "本场只获取一次。预留一格，另一项增益占满时先储备，腾位后自动发动。"
        for kind in PRIORITIES:
            key = kind + "优先级"
            self.config_type[key] = {"min": 0, "max": 94}
            self.config_description[key] = "0 禁用，数值越高越优先。同类只保留最强一张。"

    def run(self):
        if self.config.get(self.SETTING_CONFIRMED) is not True:
            from spiral_reminder import confirm_setting
            if not confirm_setting():
                self.log_info("已取消启动梦幻螺旋")
                return
            self.config[self.SETTING_CONFIRMED] = True
        return super().run()

    def load_config(self):
        # 框架加载时会移除旧字段，先读取旧开关以保留已启用的排轴。
        path = get_relative_path(Config.config_folder, f"{type(self).__name__}.json")
        saved = read_json_file(path) or {}
        super().load_config()
        if "Boss 战斗" not in saved and saved.get("Boss 自动排轴") is True:
            self.config["Boss 战斗"] = "战斗方案"

    def crystal_dialog_visible(self):
        return self.text_at(510, 65, 770, 112) == "有色结晶持有情况"

    def close_crystal_dialog(self):
        if not self.crystal_dialog_visible():
            return False
        self.log_info("关闭有色结晶持有情况")
        self.tap(1078, 90)
        self.sleep(.5)
        closed = self.retry_transition(lambda: not self.crystal_dialog_visible(),
                                       self.crystal_dialog_visible, lambda _: self.tap(1078, 90))
        if not self.wait_until(closed, time_out=self.UI_TIMEOUT, settle_time=0):
            raise RuntimeError("有色结晶持有情况弹窗未关闭")
        return True

    def spiral_reward_banner(self):
        # 仅取中央横幅文字行，避开图标下方数量和闪烁的继续提示。
        reward = self.text_at(440, 328, 970, 386)
        return reward if reward.startswith("获得") else None

    def talent_dialog_visible(self):
        # 右下角的继续提示会闪烁，以右侧面板的固定标题为准。
        return self.text_at(850, 129, 1095, 185) == "获取潜在天赋"

    def player_rank_visible(self):
        text = self.text_at(320, 45, 960, 480)
        return "玩家rank" in "".join(text.split()).casefold()

    def close_spiral_dialog(self):
        if self.close_crystal_dialog():
            return True
        if reward := self.spiral_reward_banner():
            if not self.dialog_guard.allow(self, reward):
                return True
            self.log_info(f"梦幻螺旋战后奖励：{reward}")
            self.tap(640, 452)
            self.sleep(.8)
            return True
        if self.talent_dialog_visible():
            title, point = "获取潜在天赋", (1065, 663)
        elif self.player_rank_visible():
            title, point = "玩家 Rank", (640, 600)
        else:
            self.dialog_guard.reset()
            return False
        if not self.dialog_guard.allow(self, title):
            return True
        self.log_info(f"{title}，点击继续")
        self.tap(*point)
        self.sleep(.8)
        return True

    def check_dialogs(self, frame=None):
        frame = super().check_dialogs(frame)
        for _ in range(2 * (MAX_RECLICKS + 1)):
            if not self.close_spiral_dialog():
                return frame
            frame = self.executor.next_frame(time_out=2)
            if frame is None:
                raise RuntimeError("关闭梦幻螺旋弹窗后未取得新画面")
            frame = super().check_dialogs(frame)
        raise RuntimeError("梦幻螺旋弹窗连续出现，停止点击")

    def visible_floors(self):
        return {label: b for b in self.read(0, 100, 1280, 590)
                if (label := floor_label(b.name)) in FLOORS}

    def select_floor(self, target):
        self.require(lambda: self.text_at(95, 10, 250, 55) == "梦幻螺旋", "未进入梦幻螺旋")
        scroll = RepeatGuard()
        for _ in range(len(FLOORS) * 2):
            cards = self.require(self.visible_floors, "未识别到梦幻螺旋楼层")
            if target in cards:
                box = cards[target]
                self.precise_click(box.x + box.width // 2, box.y + box.height // 2)
                return
            indices = list(map(FLOORS.index, cards))
            if min(indices) < FLOORS.index(target) < max(indices):
                break
            lower = FLOORS.index(target) > max(indices)
            if not scroll.allow(self, tuple(sorted(cards))):
                continue
            self.drag_line(300 if lower else 930, 520, 930 if lower else 300, 520)
            # 鼠标移动可能提前结束拖动，待地图稳定后重新定位。
            self.sleep(0.5)
        raise RuntimeError(f"未找到梦幻螺旋 {target}")

    def prepare_team(self, target, source):
        def detail():
            return (floor_label(self.text_at(720, 96, 950, 150)) == target
                    and self.text_at(740, 545, 925, 615) == "挑战")

        def floor_button():
            if (self.text_at(95, 10, 250, 55) == "梦幻螺旋"
                    and self.text_at(740, 545, 925, 615) != "挑战"):
                return self.visible_floors().get(target)

        self.select_floor(target)
        self.require(self.retry_transition(detail, floor_button, CardScreen(self).click_box),
                     f"未确认 {target} 挑战详情")
        self.tap(834, 580)
        return self.deploy_spiral(source, detail)

    def deploy_spiral(self, source, detail=None):
        def items():
            return "选择要使用的道具" in self.text_at(470, 189, 805, 243)

        self.require(self.retry_transition(items, detail, lambda _: self.tap(834, 580))
                     if detail else items, "未进入道具选择窗口")
        if not self.confirm_stamina(source):
            return
        self.require(lambda: self.multiplier_dialog(source), "未确认所选资源和奖励倍率窗口")
        self.tap(977, 512)
        cost = self.require(self.retry_transition(lambda: self.matched_cost(source),
                            lambda: self.multiplier_dialog(source) and not self.at_maximum(),
                            lambda _: self.tap(977, 512)), "未确认最高倍率或消耗数与倍率不一致")
        self.log_info(f"梦幻螺旋最高倍率 ×{cost}，消耗{source} ×{cost}")
        # 倍率确认和出击可能扣除资源。提交后只轮询结果，超时不重发。
        self.tap(802, 618)
        page = self.require(lambda: "队伍" if self.team_visible() else
                            self.text_at(400, 34, 525, 80).replace("0", "O") == "AUTOOFF",
                            "未进入队伍确认页或探索画面", 60)
        if page == "队伍":
            self.select_team(self.team_visible, self.plan_team)
            if self.plan_members:
                self.verify_plan_team()
            self.tap(640, 660)
        self.start_normal()
        return True

    def next_round(self, screen, target, source):
        def location():
            if self.on_home():
                return "主页"
            if "选择要使用的道具" in self.text_at(470, 189, 805, 243):
                return "道具"
            if self.text_at(95, 10, 250, 55) == "梦幻螺旋" and self.visible_floors():
                return "楼层"
            if self.text_at(90, 12, 188, 54) == "废域":
                return "废域"
            if screen.battle_menu_visible() is True:
                return "战斗菜单"
            if screen.retry_prompt():
                return "再次挑战"
            if screen.result_visible():
                return "结算"

        submitted = False
        for step in range(MAX_RECLICKS + 2):
            page = self.require(location, "未确认梦幻螺旋结算后的界面，停止刷取")
            if page == "道具":
                return self.deploy_spiral(source)
            if page in ("主页", "楼层", "废域", "战斗菜单"):
                if page == "主页":
                    self.open_dungeon("梦幻螺旋")
                elif page == "战斗菜单":
                    self.open_dungeon_from_battle_menu("梦幻螺旋")
                elif page == "废域":
                    region = (0, 180, 1280, 290)
                    screen.click_button("梦幻螺旋", region)
                    self.require(self.retry_transition(lambda: self.text_at(95, 10, 250, 55) == "梦幻螺旋",
                                 lambda: location() == "废域" and screen.button("梦幻螺旋", region),
                                 screen.click_box), "未进入梦幻螺旋")
                return self.prepare_team(target, source)
            # 最后一次补点后仍要检查落点，不能再提交一次。
            if step == MAX_RECLICKS + 1:
                break
            if page == "再次挑战":
                if submitted:
                    raise RuntimeError("已提交再次挑战，拒绝重复点击")
                screen.click_button("再次挑战", (640, 450, 1050, 660))
                submitted = True
                self.require(lambda: (current := location()) and current != "再次挑战",
                             "再次挑战后未确认页面变化，停止重复提交")
            else:
                if screen.advance_result(allow_retry=not submitted) == "再次挑战":
                    submitted = True
            self.sleep(RETRY_INTERVAL)
        raise RuntimeError("未能离开梦幻螺旋结算页")

    def start_normal(self):
        def auto_state():
            return self.text_at(400, 34, 525, 80).replace("0", "O")

        self.require(lambda: auto_state() == "AUTOOFF", "出击后 60 秒内未识别到 AUTO OFF", 60)
        self.tap(462, 57)
        attempts = 1
        retry_at = monotonic() + RETRY_INTERVAL

        def normal_visible():
            nonlocal attempts, retry_at
            option = self.text_at(544, 34, 642, 80)
            if option == "NORMAL":
                return True
            # 入场动画可能吞掉首次点击，菜单已有文字时避免再次点击将其收起。
            if not option and attempts <= MAX_RECLICKS and monotonic() >= retry_at and auto_state() == "AUTOOFF":
                attempts += 1
                self.log_info(f"未出现 NORMAL，第 {attempts} 次点击 AUTO OFF")
                self.tap(462, 57)
                retry_at = monotonic() + RETRY_INTERVAL
            return False

        self.require(normal_visible, "未找到 NORMAL 选项")
        self.tap(595, 57)

        def normal_option():
            return self.text_at(544, 34, 642, 80) == "NORMAL"

        self.require(self.retry_transition(lambda: auto_state() == "AUTOON" or not normal_option(),
                     lambda: normal_option() and auto_state() == "AUTOOFF",
                     lambda _: self.tap(595, 57)), "选择 NORMAL 后菜单未关闭")

    def verify_plan_team(self):
        mismatches = []

        def check():
            mismatches.clear()
            if not self.team_visible():
                mismatches.append("未确认队伍页")
                return False
            current = selected_team(self.frame)
            if not current or (self.plan_team not in (None, TEAM_OPTIONS[0]) and str(current[0]) != self.plan_team):
                mismatches.append(f"预期队伍 {self.plan_team or '当前'}，识别到 {current[0] if current else '未知'}")
                return False
            for i, expected in enumerate(self.plan_members):
                seen = self.text_at(68 + 192*i, 338, 251 + 192*i, 376)
                if not member_matches(expected, seen):
                    mismatches.append(f"第 {i+1} 位应为 {expected}，识别到 {seen or '空白'}")
            if not mismatches:
                self.info_set("出击核对", f"第 {current[0]} 队 · {'、'.join(self.plan_members)}")
                return True

        if not self.wait_for_screen(check, time_out=self.UI_TIMEOUT, settle_time=.3):
            raise RuntimeError("出击前队伍核对失败：" + "；".join(mismatches))

    def run_task(self):
        self.skip_guard.reset()
        self.dialog_guard.reset()
        screen = CardScreen(self)
        boss = self.config.get("Boss 战斗") == "战斗方案"
        road = self.config.get("道中战斗") == "战斗方案"
        background = self.config.get("后台排轴（实验）") is True
        if background and not (boss or road):
            raise ValueError("后台排轴需要先选择战斗方案")
        library = Library() if boss or road else None
        self.plan_team, self.plan_members, axes = resolve_plans(self.config, library)
        choice = self.plan_team if self.plan_team == TEAM_OPTIONS[0] else f"第 {self.plan_team} 队"
        self.info_set("出击队伍", choice)
        if boss or road:
            screen.partners = library.partners
            if boss:
                screen.rounds = compile_axis(axes["战斗方案"], library.overrides)
            if road:
                screen.road_rounds = compile_axis(axes["道中战斗方案"], library.overrides)
            if background:
                finished = screen.battle_finished if boss else screen.road_finished
                player = BattlePlayer(self, finished, screen.partners, background=True)
                player.background_window()
                if screen.battle_auto_state() != "AUTOOFF" or not player.ready():
                    raise RuntimeError("后台排轴仅接管当前战斗，请关闭 AUTO 并停在开始行动界面")
                player.play(screen.rounds if boss else screen.road_rounds)
                return
            if screen.battle_auto_state() == "AUTOOFF" and BattlePlayer(self).ready():
                if boss:
                    screen.play_plan()
                else:
                    screen.play_plan(road=True)
                return
        target, source = self.config["层数"], self.config["消耗源"]
        count = self.config["刷取次数"]
        if type(count) is not int or count < 1:
            raise ValueError("刷取次数必须是正整数")
        if target not in FLOORS or source not in SOURCES:
            raise ValueError("请检查层数和消耗源设置")

        def entry():
            if self.on_home():
                return "主页"
            if screen.floor_selection_visible() is True:
                return "楼层"
            if screen.battle_menu_visible() is True:
                return "战斗菜单"
            if screen.defeat_visible() is True:
                return "战败"
            if screen.energy_notice():
                return "接管"
            if screen.continue_prompt():
                return "战后继续"
            if screen.choice() or screen.exploring() or screen.fork() or screen.rest_stop():
                return "接管"

        mode = self.require(entry, "请从主页、战斗菜单、梦幻螺旋关卡选择、探索、岔路、休息目标地点、获取卡片、能量耗尽、战败奖励或战后提示界面启动")
        source = "体力" if source == "日常体力" else source
        def continue_after_defeat():
            if not screen.defeat_settled:
                return False
            if self.config.get("战败一次后立即停止", False):
                self.log_info("已开启战败一次后立即停止，结束本批刷取")
                return False
            return True

        for index in range(count):
            self.log_info(f"梦幻螺旋第 {index+1}/{count} 场")
            screen.defeat_settled = False
            if index == 0 and mode in ("战败", "战后继续"):
                if mode == "战败":
                    screen.finish_defeat()
                elif screen.finish_manual_battle():
                    mode = "接管"
                if mode != "接管":
                    if continue_after_defeat():
                        continue
                    return
            takeover = index == 0 and mode == "接管"
            if not takeover:
                self.energy_progress = None
            if index:
                if not self.next_round(screen, target, source):
                    return
            elif not takeover:
                if mode == "战斗菜单":
                    self.open_dungeon_from_battle_menu("梦幻螺旋")
                elif mode != "楼层":
                    self.open_dungeon("梦幻螺旋")
                if not self.prepare_team(target, source):
                    return
            completed = self.config["接管时已生效增益"].split("和") if takeover else []
            if not screen.run(Strategy(self.config, completed), takeover):
                if not continue_after_defeat():
                    return
