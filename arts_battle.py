"""技术模拟战。"""

from daily_stamina import CURRENT_TEAM, TeamBattleTask, selected_team

NORMAL = "31A 普通"
ENDLESS = "无尽模式"
SKIP = "自动战斗时跳过战斗"
LIMIT = "跳过战斗回合上限"
BY_ENEMY = "按敌人类别选择自动模式"
LIMITS = ("1", "2", "3", "5", "8", "12", "20")
MODES = ("OFF", "NORMAL", "FULL")
ENEMIES = ("普通", "稀有", "精英", "BOSS")
SWITCHES = {SKIP: 190, "稀有敌人卡出现时解除自动": 390,
            "精英敌人卡出现时解除自动": 445, "BOSS敌人卡出现时解除自动": 499,
            BY_ENEMY: 614}
MODE_ROWS = {enemy + "敌人卡自动模式": 467 + i * 55 for i, enemy in enumerate(ENEMIES)}
DEFAULTS = {SKIP: True, LIMIT: "3", **{k: k in (SKIP, BY_ENEMY) for k in SWITCHES},
            **dict.fromkeys(MODE_ROWS, "FULL")}


class ArtsBattleTask(TeamBattleTask):
    mode = NORMAL

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "技术模拟战"
        self.default_config = {"刷取模式": NORMAL, **self.default_config}
        self.config_type["刷取模式"] = {"options": [NORMAL, ENDLESS]}
        self.default_config["刷取次数"] = 1
        self.config_type["刷取次数"] = {"min": 1}
        self.config_description["刷取次数"] = "包含当前场的总场数，全部结算后返回技术模拟战主页。"
        self.default_config.update(DEFAULTS)
        self.config_type[LIMIT] = {"options": list(LIMITS)}
        for key in MODE_ROWS:
            self.config_type[key] = {"options": list(MODES)}
        self.config_description[LIMIT] = "开启自动跳过后，消耗回合数不超过此值时跳过。"
        self.description = "刷取 31A 普通或当季无尽模式，首次开启 AUTO 前同步设置，完成后返回技术模拟战主页。"

    def menu_open(self):
        return "技术模拟战" in self.text_at(1038, 400, 1166, 444)

    def start_screen(self):
        # 四格菜单展开时，左下角的主页按钮仍然可见。
        if self.menu_open():
            return "四格菜单"
        if self.on_home():
            return "主页"
        return self.screen()

    def season_results(self):
        return ("赛季点数" in self.text_at(362, 282, 536, 345)
                and "最高纪录" in self.text_at(518, 435, 638, 478))

    def screen(self):
        if "技术模拟战" not in self.text_at(103, 14, 278, 56):
            return None
        # 结算遮罩下仍可识别模式按钮，须优先判断结算。
        if self.season_results():
            return "结算"
        if "无尽模式" in self.text_at(1030, 459, 1204, 519):
            return "模式选择"

    def open_modes(self):
        state = self.require(self.start_screen, "未识别到主页、四格菜单或技术模拟战")
        if state == "主页":
            self.tap(1210, 294)
            self.require(self.menu_open, "四格菜单中未找到技术模拟战")
            state = "四格菜单"
        if state == "四格菜单":
            self.tap(1100, 375)
            state = self.require(self.screen, "未进入技术模拟战", 30)
        if state == "结算":
            self.tap(640, 360)
            self.require(lambda: self.screen() == "模式选择", "赛季结算后未识别到技术模拟战页面")

    def battle_list(self):
        return self.list_mode() == self.mode

    def list_mode(self):
        if "技术卡列表" in self.text_at(990, 25, 1185, 77):
            return {"战斗": NORMAL, ENDLESS: ENDLESS}.get(self.text_at(105, 12, 245, 56))

    def open_normal_31a(self):
        # 游戏会记住上次浏览的位置。列表顶端第一行是教程，第二行才是 31A 普通。
        for attempt in range(9):
            self.require(self.battle_list, "未识别到技术模拟战战斗列表")
            if self.text_at(250, 103, 515, 200) == "教程":
                self.require(lambda: self.text_at(250, 280, 500, 342) == "战斗[31A]普通",
                             "未确认教程下方为 31A 普通")
                self.tap(640, 338)
                return
            if attempt == 8:
                raise RuntimeError("未找到战斗列表顶部的教程和 31A 普通")
            self.drag_vertical(760, 152, 625)
            self.sleep(0.5)
            self.next_frame()

    def stage_details(self):
        if self.mode == ENDLESS:
            title = self.text_at(683, 77, 971, 133)
            matches = title.startswith(ENDLESS) and "赛季" in title
        else:
            matches = self.text_at(710, 77, 950, 133) == "战斗[31A]普通"
        return matches and "选择队伍" in self.text_at(998, 303, 1142, 355)

    def team_visible(self):
        return ("自动编队" in self.text_at(560, 116, 734, 164)
                and selected_team(self.frame))

    def run_task(self):
        target = (self.config or {}).get("刷取模式", NORMAL)
        if target not in (NORMAL, ENDLESS):
            raise ValueError("请检查技术模拟战刷取模式")
        count = (self.config or {}).get("刷取次数", 1)
        if type(count) is not int or count < 1:
            raise ValueError("刷取次数必须是正整数")
        self.auto_checked = False
        self.mode = target

        def startup():
            # 加载和演出期间可能没有任何标识，每帧重新判断全部入口。
            result = self.stage_result()
            active = result or self.current_stage()
            if active:
                return result, active, active
            listed = self.list_mode()
            if listed:
                return None, None, listed
            if self.stage_details() or self.start_screen():
                return None, None, target

        result, active, self.mode = self.require(
            startup, "未识别到技术模拟战关卡、结算、列表、详情、模式选择、四格菜单或主页", 60)
        completed = 0
        if active:
            self.log_info(f"接手当前场次，识别为{active}，目标为{target}，以结算为准")
            if not result:
                self.start_auto()
            self.finish_stage()
            if self.mode == target:
                completed = 1
                self.log_info(f"技术模拟战已完成 1/{count} 场")
            else:
                self.log_info(f"{self.mode}不计入{target}次数，返回主页重选")
        if self.mode != target:
            self.return_to_modes()
            self.mode = target
        for number in range(completed + 1, count + 1):
            self.open_stage()
            self.start_auto()
            self.finish_stage()
            self.log_info(f"技术模拟战已完成 {number}/{count} 场")
        self.return_to_modes()

    def return_to_modes(self):
        self.require(self.battle_list, "未确认战斗列表，停止回退")
        self.tap(52, 50)
        self.require(lambda: self.screen() == "模式选择", "未返回技术模拟战主页", 30)
        self.log_info("刷取完成，已返回技术模拟战主页")

    def stage_result(self):
        labels = {b.name.replace(" ", "").upper() for b in
                  self.ui_ocr(x=.62, y=.04, to_x=.96, to_y=.9, threshold=.55)}
        if (any(ENDLESS in name for name in labels)
                and {"敌人讨伐数", "技术卡发动次数", "到达区域"} & labels):
            return ENDLESS
        if {"战斗[31A]普通", "敌人讨伐数", "技术卡发动次数"} <= labels:
            return NORMAL

    def result_page(self):
        if self.battle_list():
            return "战斗列表"
        for box in self.ui_ocr(x=.35, y=.55, to_x=.65, to_y=.74, threshold=.55):
            if box.name.startswith("已获取"):
                return box.name
        if self.stage_result():
            return "关卡结算"

    def finish_stage(self):
        # 不使用通用奖励处理，结算背景在连续奖励弹窗下仍然可见。
        timeout = 7200 if self.mode == ENDLESS else 1200
        result = self.wait_until(self.stage_result, time_out=timeout, settle_time=1)
        if not result:
            raise RuntimeError(f"未等到{self.mode}结算")
        self.mode = result
        max_clicks = 100
        for clicks in range(max_clicks + 1):
            page = self.wait_until(self.result_page, time_out=30, settle_time=0.3)
            if page == "战斗列表":
                self.log_info(f"{self.mode}结算完成，已返回战斗列表")
                return
            if not page:
                raise RuntimeError("未识别到结算奖励或战斗列表")
            if clicks == max_clicks:
                raise RuntimeError("结算画面未退出，停止点击")
            self.log_info(f"点击中央继续（{clicks + 1}/{max_clicks}）：{page}")
            self.tap(640, 360)
            self.sleep(1.2)

    def open_stage(self):
        if not self.stage_details():
            endless = self.mode == ENDLESS
            if not self.battle_list():
                self.open_modes()
                entry = (960, 410) if endless else (1000, 190)
                self.tap(*entry)
                self.require(self.battle_list, "未进入技术模拟战战斗列表", 30)
            if endless:
                self.require(lambda: ENDLESS in self.text_at(248, 120, 540, 180),
                             "未识别到当季无尽模式")
                self.tap(640, 183)
            else:
                self.open_normal_31a()
            self.require(self.stage_details, f"未确认{self.mode}的选择队伍按钮")
        self.enter_stage((self.config or {}).get("队伍选择", CURRENT_TEAM))

    def enter_stage(self, choice):
        if choice != CURRENT_TEAM:
            self.tap(1068, 329)
            self.require(self.team_visible, "未识别到队伍选择页", 20)
            self.select_team(self.team_visible, choice)
            self.tap(52, 50)
        self.require(lambda: self.stage_details() and self.text_at(755, 561, 910, 630) == "挑战",
                     f"未确认{self.mode}挑战按钮", 20)
        self.tap(835, 596)
        self.require(self.in_stage, "挑战后未识别到关卡回合界面，停止操作", 60)
        self.log_info(f"已进入{self.mode}")

    def in_stage(self):
        return self.current_stage() == self.mode

    def current_stage(self):
        labels = self.stage_labels()
        if "分数" in labels and {"AREA", "TURN", "距离BOSS出现还有"} & labels:
            return ENDLESS if "AREA" in labels else NORMAL

    def stage_labels(self):
        return {b.name.upper().replace(" ", "") for b in self.ui_ocr(to_y=0.27, threshold=0.6)}

    def auto_state(self):
        labels = self.stage_labels()
        for state in ("OFF", "ON"):
            if "AUTO" + state in labels:
                return state

    def pause_auto(self):
        # 出牌动画可能吞掉点击。每次补点前重新确认是关卡选卡页且仍为 ON。
        for _ in range(30):
            state = self.wait_until(self.auto_state, time_out=90, settle_time=.1)
            if state == "OFF":
                return
            if state != "ON":
                break
            self.tap(144, 43)
            if self.wait_until(lambda: self.auto_state() == "OFF", time_out=.6, settle_time=.1):
                return
        raise RuntimeError("未确认 AUTO 暂停，无法检查设置")

    def start_auto(self):
        state = self.require(self.auto_state, "未识别到关卡 AUTO 状态", 30)
        if not self.auto_checked:
            if state == "ON":
                self.pause_auto()
            self.open_auto_settings()
            self.sync_auto_settings()
            self.tap(1151, 57)
            state = self.require(self.auto_state, "关闭设置后未确认 AUTO 状态")
            self.auto_checked = True
        if state == "OFF":
            self.tap(144, 43)
            self.require(lambda: self.auto_state() == "ON", "未确认 AUTO 已开启，停止操作")

    def settings_entry(self):
        if self.settings_labels():
            return "已打开"
        if self.auto_state() == "OFF" and any(
                "自动设置" in b.name for b in self.ui_ocr(y=.91, threshold=.55)):
            return "可点击"

    def open_auto_settings(self):
        # 开场动画期间已显示回合数，底部操作提示出现后才能点击。
        for attempt in range(1, 4):
            state = self.require(self.settings_entry, "未等到选卡页 AUTO OFF 和自动设置提示", 30)
            if state == "已打开":
                return
            self.log_info(f"点击自动设置齿轮（第 {attempt}/3 次）")
            self.tap(237, 43)
            if self.wait_for_screen(self.settings_labels, time_out=4, settle_time=.3):
                return
        raise RuntimeError("点击自动设置 3 次后仍未识别到设置窗口")

    def settings_labels(self):
        vp = self.viewport
        boxes = self.ui_ocr(x=.12, y=.02, to_x=.85, to_y=.92, threshold=.55)
        rows = [(b.name.strip("· "), *vp.inverse(b.x + b.width/2, b.y + b.height/2))
                for b in boxes]
        if any(name == "自动战斗设置" and y < 85 for name, x, y in rows):
            return rows

    def settings_top(self):
        rows = self.settings_labels() or []
        if not any(name == SKIP and abs(y-190) < 10 for name, x, y in rows):
            return
        values = {}
        for key, target in SWITCHES.items():
            states = [name for name, x, y in rows if x > 950 and abs(y-target) < 13
                      and name in ("ON", "OFF")]
            if len(states) != 1:
                return
            values[key] = states[0] == "ON"
        if values[SKIP]:
            for name, x, y in rows:
                if abs(x-964) < 30 and abs(y-260) < 14 and name in LIMITS:
                    values[LIMIT] = name
                    break
            else:
                return
        return values

    def settings_bottom(self):
        rows = self.settings_labels() or []
        if not any(name == "BOSS敌人卡" and abs(y-632) < 10 for name, x, y in rows):
            return
        values = {}
        for key, y in MODE_ROWS.items():
            # 选中项为粉色底，采样文字左边的空白区域。
            active = []
            for i, mode in enumerate(MODES):
                x = 750 + 127*i
                crop = self.viewport.crop(self.frame, x-50, y-5, x-41, y+5)
                blue, green, red = crop.mean(axis=(0, 1))
                if red > 155 and red-green > 65 and blue > green:
                    active.append(mode)
            if len(active) != 1:
                return
            values[key] = active[0]
        return values

    def sync_auto_settings(self):
        desired = {**DEFAULTS, **(self.config or {})}
        if not self.settings_top():
            self.drag_vertical(600, 180, 600)
        values = self.require(self.settings_top, "无法读取自动战斗设置")
        for key, y in SWITCHES.items():
            if values[key] != desired[key]:
                self.tap(1014, y)
                def updated():
                    current = self.settings_top()
                    if current and current[key] == desired[key]:
                        return current
                values = self.require(updated, f"未确认设置：{key}")
        if desired[SKIP]:
            target = LIMITS.index(str(desired[LIMIT]))
            current = LIMITS.index(values[LIMIT])
            step = 1 if target > current else -1
            for index in range(current + step, target + step, step):
                self.tap(1040 if step > 0 else 886, 260)
                self.require(lambda: (self.settings_top() or {}).get(LIMIT) == LIMITS[index],
                             "未确认跳过战斗回合上限")
        if desired[BY_ENEMY]:
            self.drag_vertical(600, 595, 220)
            modes = self.require(self.settings_bottom, "无法读取敌人卡自动模式")
            for key, y in MODE_ROWS.items():
                if modes[key] != desired[key]:
                    self.tap(750 + 127 * MODES.index(desired[key]), y)
                    self.require(lambda: (self.settings_bottom() or {}).get(key) == desired[key],
                                 f"未确认{key}")
        self.log_info("本次运行的自动战斗设置已核对")
