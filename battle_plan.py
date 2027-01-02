"""单队 HBR Axle Tool JPG 导入、国服译名及本地方案。"""
import hashlib
import json
import re
from dataclasses import dataclass, replace
from datetime import datetime
from functools import cache
from io import BytesIO
from pathlib import Path
from tempfile import NamedTemporaryFile


PLAN_DIR = Path("configs/battle_plans")
NO_PLAN = "未选择"
ENEMIES = {"cancer-left": "左敌", "cancer-middle": "中敌", "cancer-right": "右敌"}


@cache
def names():
    return json.loads(Path(__file__).with_name("battle_names.json").read_text("utf-8"))


def display_name(role):
    return names()["characters"].get(role, {}).get("name", role)


def skill_key(skill):
    return skill.replace(",", "，")


def default_skill(role, skill):
    local = names()["characters"].get(role, {}).get("skills", {})
    return local.get(skill) or local.get(skill_key(skill)) or names()["common"].get(skill)


def skill_name(role, skill, overrides):
    return overrides.get(role, {}).get(skill_key(skill)) or default_skill(role, skill) or skill


# 保存排轴原名，运行时与方案共用国服译名和手动纠正。
DEFAULT_PAIRS = (
    ("茅森 月歌", "黑曜君王-闇", "黑曜君王-火"),
    ("和泉 由希", "代碼暗影-闇", "代碼暗影-火"),
    ("逢川 惠", "嗨到最高點！青春舞台-冰", "嗨到最高點！青春舞台-雷"),
    ("朝倉 可憐", "紅色尖晶石", "堇青石"),
    ("朝倉 可憐", "血腥之燃", "芬布爾之舞"),
    ("水瀨 莓", "宇宙射線-冰", "宇宙射線-闇"),
    ("水瀨 莓", "諸神黃昏‧新星-冰", "諸神黃昏‧新星-闇"),
    ("白河 結奈", "蒼焰迷宮", "蒼焰螺旋"),
)


def clean_skill(text):
    return re.sub(r'[\s，,。！!·]', '', text).upper().replace("＋", "+")


def skill_partners(pairs, overrides):
    result = {}
    if not isinstance(pairs, (list, tuple)):
        raise ValueError("共槽技能列表无效")
    for i, pair in enumerate(pairs, 1):
        if (not isinstance(pair, (list, tuple)) or len(pair) != 3
                or not all(isinstance(v, str) and v.strip() for v in pair)):
            raise ValueError(f"第 {i} 组请填写角色和两个技能")
        role, a, b = pair
        left, right = (clean_skill(skill_name(role, s, overrides)) for s in (a, b))
        role = display_name(role)
        if not left or not right or left == right:
            raise ValueError(f"第 {i} 组需要两个不同的有效技能名")
        for source, target in ((left, right), (right, left)):
            if (role, source) in result:
                raise ValueError(f"第 {i} 组的{role}「{source}」已在其他共槽组中")
            result[role, source] = target
    return result


@dataclass(frozen=True)
class Move:
    role: str
    skill: str
    target: str
    form: str | None


@dataclass(frozen=True)
class Step:
    turn: str
    od: str
    moves: tuple[Move, ...]
    enter: bool
    start_od: int | None = None
    source: str = ""
    od_boundary: bool = False
    cavalry: bool = False

    @property
    def od_label(self):
        if self.start_od:
            trigger = ("后置" if self.enter else "前置") + f"OD{self.start_od}"
            return f"{self.od} · {trigger}" if "/Bonus" in self.od else trigger
        return self.od


@dataclass(frozen=True)
class Axis:
    title: str
    team: tuple[tuple[str, str, str], ...]
    steps: tuple[Step, ...]

    @property
    def skills(self):
        return dict.fromkeys((m.role, m.skill) for s in self.steps for m in s.moves if m.skill)


def _text(value):
    if value is None:
        return ""
    if not isinstance(value, str) or len(value) > 256:
        raise ValueError("排轴文本字段格式异常")
    return value.strip()


def parse_axis(data):
    if isinstance(data, dict) and "v" in data:
        if data["v"] != 2:
            raise ValueError("暂不支持此排轴版本")
        return _parse_v2(data)
    if not isinstance(data, dict) or not all(k in data for k in ("char", "skills", "turns", "version")):
        raise ValueError("缺少 HBR Axle Tool 排轴字段")
    if str(data["version"]).split(".")[0] != "1":
        raise ValueError("暂不支持此排轴版本")
    if not isinstance(data["char"], dict) or len(data["char"]) != 1:
        raise ValueError("梦幻螺旋仅支持单队排轴")
    tab, members = next(iter(data["char"].items()))
    if not isinstance(members, dict) or set(members) != set("123456"):
        raise ValueError("需要一支完整的六人队伍")
    team, roles = [], {}
    for i in "123456":
        item = members[i]
        role, style = _text(item.get("character")), _text(item.get("style"))
        sid = item.get("style_id")
        if not role or not style or not sid or role in roles.values() or style in roles:
            raise ValueError(f"第 {i} 位角色或风格重复、缺失")
        roles[style] = role
        team.append((role, style, str(sid)))
    turns, rows = data["turns"], data["skills"]
    if not isinstance(turns, list) or not isinstance(rows, list) or not turns or len(turns) != len(rows):
        raise ValueError("回合与行动行数不一致或为空")
    steps = []
    for i, (info, row) in enumerate(zip(turns, rows), 1):
        turn, od = _text(info.get("turn")), _text(info.get("od"))
        if turn and not re.fullmatch(r"T[0-9]+|追加回合", turn):
            raise ValueError(f"第 {i} 行暂不支持该回合类型（含换队）")
        if od and not re.fullmatch(r"OD[123](/Bonus[123])?", od):
            raise ValueError(f"第 {i} 行 OD 标记无法识别")
        if not isinstance(row, list) or len(row) != 3:
            raise ValueError(f"第 {i} 行需要三个前排位置")
        moves = []
        for cell in row:
            skill, style = _text(cell.get("skill")), _text(cell.get("style"))
            role = roles.get(style, "")
            if (style or skill) and (not role or str(cell.get("selectedTab")) != str(tab)):
                raise ValueError(f"第 {i} 行角色与队伍不符")
            if role and any(m.role == role for m in moves):
                raise ValueError(f"第 {i} 行角色重复")
            enemy = _text(cell.get("cancerTarget"))
            target = _text(cell.get("target"))
            if (enemy and enemy not in ENEMIES) or (target and (enemy or target not in roles.values())):
                raise ValueError(f"第 {i} 行目标不明确")
            moves.append(Move(role, skill, ENEMIES.get(enemy, target), cell.get("activeFormId")))
        has_action = any(m.skill for m in moves)
        # 独立的 OD 行也可能标有 T1。Bonus 标签本身不会再次开启 OD。
        start = int(od[-1]) if re.fullmatch(r"OD[123]", od) else None
        if start and has_action and not turn:
            raise ValueError(f"第 {i} 行后置超频缺少行动回合")
        if not has_action and not start:
            if turn or od:
                raise ValueError(f"第 {i} 行标有回合但没有行动")
            continue
        steps.append(Step(turn, od, tuple(moves), bool(turn and has_action), start))
    if not any(s.enter for s in steps):
        raise ValueError("没有可确认的回合行动")
    return Axis(_text(data.get("axleName")), tuple(team), tuple(steps))


@cache
def _v2_ids():
    # Axle Tool char-data-BPD13_qb.js 的 ID → 原名，沿用 V1 的译名和用户纠正。
    return json.loads(Path(__file__).with_name("battle_v2_ids.json").read_text("utf-8"))


def style_character(style):
    return _v2_ids().get(style.rpartition(":")[0], style or "缺少角色")


_EMPTY = Move("", "", "", None)
_GHOST = "Command:STezuka:001:st0"
_CAVALRY = "31C:Ivar_Bon_Yamawaki:008:st0"


def _v2_actions(phase, tab, roles):
    ids = _v2_ids()
    front, states = phase.get("front"), phase.get("states", [])
    if phase.get("synchro"):
        raise ValueError("暂不支持同步后卫行动")
    if not isinstance(front, list) or len(front) != 3 or not all(isinstance(c, dict) for c in front):
        raise ValueError("需要三个前排位置")
    if not isinstance(states, list) or not all(isinstance(s, dict) for s in states):
        raise ValueError("状态列表格式错误")
    if not any(c.get("skillId") for c in front):
        if any(s.get("stateId") == _GHOST for s in states):
            raise ValueError("鬼神化不能单独占一回合，请在手冢使用技能的同一步勾选鬼神化")
        if phase.get("type") == "od":
            raise ValueError(f"{_text(phase.get('od'))} 没有行动，请将 OD 标在实际行动上，删除空行")
        raise ValueError("没有前排技能，请填写行动或删除空行")
    moves = []
    for pos, cell in enumerate(front, 1):
        style, skill = _text(cell.get("styleId")), _text(cell.get("skillId"))
        target = _text(cell.get("target"))
        if not style and not skill and not target and not cell.get("activeFormId"):
            moves.append(_EMPTY)
            continue
        if style not in roles or str(cell.get("teamId")) != tab:
            raise ValueError(f"{pos} 号位风格 {style} 与队伍不符")
        role = roles[style]
        if any(m.role == role for m in moves):
            raise ValueError(f"{pos} 号位角色 {role} 重复")
        char = style.rsplit(":", 1)[0]
        owner, _, code = skill.rpartition(":")
        if not skill:
            raise ValueError(f"{pos} 号位 {role} 缺少技能，普攻也需明确选择")
        if skill not in ids or not (
            owner in ("common:skill", "common:cmd")
            or (owner == char and re.fullmatch(r"c\d+", code))
            or (owner == style and re.fullmatch(r"(s|cmd)\d+", code))
        ):
            raise ValueError(f"{pos} 号位 {role} 的技能 ID 未知或不匹配：{skill}")
        if target and target not in ENEMIES and target not in {s.rsplit(":", 1)[0] for s in roles}:
            raise ValueError(f"{pos} 号位目标无法识别：{target}")
        moves.append(Move(role, ids[skill], ENEMIES.get(target, ids.get(target, "")), cell.get("activeFormId")))

    specials = []
    seen = set()
    for state in states:
        key = _text(state.get("stateId"))
        if key not in (_GHOST, _CAVALRY):
            raise ValueError(f"暂不支持状态 {ids.get(key, key)}")
        style = _text(state.get("styleId"))
        if key in seen or str(state.get("teamId")) != tab or key != style + ":st0" or style not in roles:
            raise ValueError(f"{ids[key]}重复或所属角色、队伍错误")
        seen.add(key)
        if key == _CAVALRY:
            # 右侧 Alt 独立释放，山胁无需占用本步前排位置。
            specials.append(Step("", "", (_EMPTY,) * 3, False, cavalry=True))
            continue
        slot = next((i for i, c in enumerate(front) if c.get("styleId") == style), None)
        if slot is None:
            raise ValueError("鬼神化需要手冢在本步前排使用技能")
        activation = [_EMPTY] * 3
        activation[slot] = Move(roles[style], "鬼神化", "", None)
        specials.append(Step("", "", tuple(activation), False))
    return tuple(moves), specials


class AxisImportError(ValueError):
    """保留原始阶段，错误预览不能用拆分过的执行步骤定位。"""

    def __init__(self, rows, errors):
        self.rows = rows
        self.errors = errors
        super().__init__("请在排轴网站修正以下问题后重新导出：\n" +
                         "\n".join(f"{where}：{reason}" for where, reason in errors.items()))


def phase_preview(phase):
    """容忍损坏字段，仅供导入失败时只读展示。"""
    if not isinstance(phase, dict):
        return ["格式错误", "—", "—", "—"]
    ids = _v2_ids()
    kind = {"normal": "普通回合", "extra": "追加回合", "od": "超频"}.get(str(phase.get("type")), "未知")
    od = phase.get("od")
    labels = [str(od) if kind == "超频" and od else kind]
    if kind == "追加回合" and od:
        labels.append(str(od))
    states = phase.get("states")
    if isinstance(states, list):
        for state in states:
            if isinstance(state, dict):
                key = str(state.get("stateId") or "")
                labels.append(ids.get(key, key or "未知状态"))
    front = phase.get("front")
    cells = ["—"] * 3
    if isinstance(front, list):
        for i, cell in enumerate(front[:3]):
            if not isinstance(cell, dict):
                cells[i] = "格式错误"
                continue
            style, skill = str(cell.get("styleId") or ""), str(cell.get("skillId") or "")
            if style or skill:
                role = style_character(style)
                skill_text = ids.get(skill, skill or "缺少技能")
                cells[i] = display_name(role) + "\n" + skill_name(role, skill_text, {})
    return ["\n".join(labels), *cells]


def _v2_block(phases, tab, roles, label, errors, *, last):
    # 分组只认 items 的边界。turnOverride 可重复，仅用于展示。
    steps = []
    normal = False
    pending = active = ""
    before = len(errors)
    for index, phase in enumerate(phases, 1):
        where = f"{label} 第 {index} 步"
        try:
            if not isinstance(phase, dict):
                raise ValueError("行动格式错误")
            moves, specials = _v2_actions(phase, tab, roles)
            # 前面的错误会使 OD 顺序失去依据，仍检查每一步自身的技能和状态。
            if len(errors) != before:
                continue
            kind, od = phase.get("type"), _text(phase.get("od"))
            if kind == "normal":
                if od or normal:
                    raise ValueError("每块最多一个普通回合，且普通回合不能带 OD 标记")
                if pending:
                    raise ValueError(f"普通回合前缺少 {pending}")
                normal, active = True, ""
            elif kind == "extra":
                if not steps:
                    raise ValueError("追加回合前缺少本块的行动")
                if od and od != active:
                    raise ValueError(f"追加回合的 {od} 与前面的 OD 阶段不一致")
            elif kind == "od":
                match = re.fullmatch(r"OD([123])/Bonus([123])", od)
                if not match:
                    raise ValueError(f"无法识别 {od}，仅支持 OD1～3 的 Bonus 阶段")
                level, bonus = map(int, match.groups())
                if bonus > level or (pending and pending != od) or (not pending and bonus != 1):
                    expected = f"下一步应为 {pending}" if pending else "同一块内应从 Bonus1 开始"
                    raise ValueError(f"OD 顺序错误，收到 {od}，{expected}")
                if bonus == 1:
                    if normal:
                        # 后置绑定上一行动，确认行动开始后开 OD，包括中间有追加回合的情况。
                        steps[-1] = replace(steps[-1], start_od=level)
                    else:
                        steps.append(Step(label, f"OD{level}", (_EMPTY,) * 3, False, level, source=where))
                active = od
                pending = f"OD{level}/Bonus{bonus+1}" if bonus < level else ""
            else:
                raise ValueError(f"未知行动类型 {kind}")
            steps.extend(replace(special, source=where) for special in specials)
            steps.append(Step("追加回合" if kind == "extra" else label, od, moves, True,
                              source=where, od_boundary=kind == "normal"))
        except ValueError as exc:
            errors[where] = str(exc)
    # 最后一块允许在战斗结束时提前收轴。
    if pending and not last and len(errors) == before:
        errors[where] = f"本块结束前缺少 {pending}，请将同一次 OD 放在同一块内"
    return steps


def _parse_v2(data):
    teams, items = data.get("teams"), data.get("items")
    if not isinstance(teams, dict) or len(teams) != 1:
        raise ValueError("梦幻螺旋仅支持单队排轴")
    tab, team = next(iter(teams.items()))
    slots = team.get("slots") if isinstance(team, dict) else None
    if not isinstance(slots, list) or len(slots) != 6:
        raise ValueError("需要一支完整的六人队伍")
    ids, roles, members = _v2_ids(), {}, []
    for pos, slot in enumerate(slots, 1):
        style = _text(slot.get("styleId")) if isinstance(slot, dict) else ""
        char, _, sid = style.rpartition(":")
        if style not in ids or char not in ids or not sid.isdigit():
            raise ValueError(f"第 {pos} 位风格 ID 缺失或未知：{style}")
        if ids[char] in roles.values():
            raise ValueError(f"第 {pos} 位角色 {ids[char]} 重复")
        roles[style] = ids[char]
        members.append((ids[char], ids[style], sid))
    if not isinstance(items, list) or not items:
        raise ValueError("V2 排轴没有回合块")
    errors, steps, rows = {}, [], {}
    number = 0
    for index, item in enumerate(items, 1):
        if not isinstance(item, dict) or item.get("kind") != "turn":
            raise ValueError(f"第 {index} 块不是行动回合，暂不支持换队")
        override = item.get("turnOverride")
        number = override if type(override) is int else number + 1
        label = f"第 {index} 块 T{number}"
        phases = item.get("phases")
        if not isinstance(phases, list) or not phases:
            errors[label] = "没有行动阶段"
            rows[label] = None
            continue
        rows.update((f"{label} 第 {i} 步", phase) for i, phase in enumerate(phases, 1))
        steps.extend(_v2_block(phases, str(tab), roles, label, errors, last=index == len(items)))
    if errors:
        raise AxisImportError(rows, errors)
    return Axis(_text(data.get("name")), tuple(members), tuple(steps))


def read_jpg(raw):
    from PIL import Image
    from lzstring import LZString

    try:
        with Image.open(BytesIO(raw), formats=["JPEG"]) as image:
            payload = image.getexif().get_ifd(34665).get(37510)
        if not payload:
            raise ValueError("没有排轴数据，请选择网站导出的 JPG 原图，截图或转发压缩图不可用")
        if isinstance(payload, bytes):
            payload = payload.decode("ascii")
        if not re.fullmatch(r"[A-Za-z0-9+/]{1,65535}={0,3}", payload):
            raise ValueError("排轴数据编码错误")
        text = LZString.decompressFromBase64(payload)
        if not text:
            raise ValueError("排轴数据解压失败")
        # JS 的 LZ-String 以 UTF-16 码元为单位，合并轴名中的 emoji 代理对。
        return parse_axis(json.loads(text.encode("utf-16-le", "surrogatepass").decode("utf-16-le")))
    except (OSError, TypeError, AttributeError, IndexError, KeyError, RecursionError,
            Image.DecompressionBombError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError("无法读取排轴，请检查 JPG 原图及内嵌数据") from exc


def atomic_write(path, raw):
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
    try:
        tmp.write_bytes(raw)
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


class Library:
    def __init__(self, directory=PLAN_DIR):
        self.directory = Path(directory)
        self.index = self.directory / "plans.json"
        self.original = self.index.read_bytes() if self.index.exists() else None
        data = json.loads(self.original) if self.original is not None else {"plans": {}, "overrides": {}}
        if not isinstance(data, dict) or not all(isinstance(data.get(k), dict) for k in ("plans", "overrides")):
            raise ValueError("方案索引格式异常")
        self.plans, self.overrides = {}, data["overrides"]
        for name, plan in data["plans"].items():
            if not isinstance(plan, dict) or type(plan.get("team")) is not int or plan["team"] not in range(21):
                raise ValueError("方案中的队伍编号无效")
            # 旧版同一方案内的不同 JPG 分开保留，重复的只保留一份。
            keys = plan.get("bosses", [plan.get("jpg")])
            if not isinstance(keys, list) or not any(keys):
                raise ValueError("缺少排轴图片")
            for i, key in enumerate(keys):
                if key is None or key in keys[:i]:
                    continue
                self.source(key)
                title = name if name not in self.plans else f"{name} ({i+1})"
                while title != name and (title in data["plans"] or title in self.plans):
                    title += " 副本"
                self.plans[title] = {"team": plan["team"], "jpg": key}
                if "undo" in plan:
                    for side in ("undo", "redo"):
                        stack = plan.get(side)
                        if not isinstance(stack, list) or len(stack) > 10:
                            raise ValueError("草稿历史格式异常")
                        for digest in stack:
                            self.source(digest)
                        self.plans[title][side] = stack
                    saved = plan.get("saved", "")
                    if re.fullmatch(r"\d\d:\d\d", str(saved)):
                        self.plans[title]["saved"] = saved
        for values in self.overrides.values():
            if not isinstance(values, dict) or not all(isinstance(v, str) for v in values.values()):
                raise ValueError("技能名纠错数据无效")
        pairs = data.get("shared_skills", DEFAULT_PAIRS)
        self.partners = skill_partners(pairs, self.overrides)
        self.pairs = tuple(map(tuple, pairs))

    def set_pairs(self, pairs):
        self._commit(self.plans, self.overrides, {}, pairs=pairs)

    def source(self, digest):
        if not isinstance(digest, str) or not re.fullmatch("[a-f0-9]{64}", digest):
            raise ValueError("方案中的 JPG 引用无效")
        return self.directory / (digest + ".jpg")

    def load(self, name):
        return self.source(self.plans[name]["jpg"]).read_bytes()

    def save(self, previous, name, team, raw, overrides):
        name = name.strip()
        if not name or name == NO_PLAN or (name != previous and name in self.plans):
            raise ValueError("请填写不重复的方案名称")
        if team not in range(21):
            raise ValueError("请选择游戏队伍")
        key = hashlib.sha256(raw).hexdigest()
        files = {}
        if not self.source(key).exists():
            read_jpg(raw)
            files[key] = raw
        plans = self.plans.copy()
        if previous and previous != name:
            del plans[previous]
        plans[name] = {"team": team, "jpg": key}
        self._commit(plans, overrides, files)

    def save_draft(self, name, team, raw, library):
        """历史和当前版本共用 JPG，随草稿索引一起原子更新。"""
        current = self.plans.get(name)
        key = hashlib.sha256(raw).hexdigest()
        if current and current["jpg"] == key and self.source(key).exists():
            return
        read_jpg(raw)
        files = {key: raw}
        undo = []
        if current and self.source(current["jpg"]).exists():
            undo = [*current.get("undo", []), current["jpg"]][-10:]
        elif name in library.plans and library.source(library.plans[name]["jpg"]).exists():
            base = library.plans[name]["jpg"]
            if base != key:
                files[base] = library.load(name)
                undo.append(base)
        self._write_draft(name, team, key, undo, [], files)

    def move_draft(self, name, redo=False):
        plan = self.plans[name]
        undo, forward = plan["undo"].copy(), plan["redo"].copy()
        source, target = (forward, undo) if redo else (undo, forward)
        key = source.pop()
        read_jpg(self.source(key).read_bytes())
        target.append(plan["jpg"])
        self._write_draft(name, plan["team"], key, undo, forward, {})

    def _write_draft(self, name, team, key, undo, redo, files):
        plan = dict(team=team, jpg=key, undo=undo, redo=redo, saved=datetime.now().strftime("%H:%M"))
        self._commit(self.plans | {name: plan}, self.overrides, files)

    def delete(self, name):
        plans = self.plans.copy()
        del plans[name]
        self._commit(plans, self.overrides, {})

    def set_translation(self, role, skill, text):
        overrides = self.overrides.copy()
        values = overrides.get(role, {}).copy()
        if text.strip():
            values[skill_key(skill)] = text.strip()
        else:
            values.pop(skill_key(skill), None)
        if values:
            overrides[role] = values
        else:
            overrides.pop(role, None)
        if overrides != self.overrides:
            self._commit(self.plans, overrides, {})

    def mapping_keys(self):
        used, failed, seen = set(), [], set()
        for name, plan in self.plans.items():
            if plan["jpg"] in seen:
                continue
            try:
                axis = read_jpg(self.load(name))
            except (OSError, ValueError):
                failed.append(name)
                continue
            seen.add(plan["jpg"])
            used.update((role, skill_key(skill)) for role, skill in axis.skills)
        keys = used | {(role, skill) for role, values in self.overrides.items() for skill in values}
        # 通用技能也按角色纠错，避免把一个角色的改动扩散到所有角色。
        for role, info in names()["characters"].items():
            keys.update((role, skill_key(skill)) for skill in info["skills"] | names()["common"])
        return sorted(keys, key=lambda k: (display_name(k[0]), k[1])), used, failed

    def _commit(self, plans, overrides, files, *, pairs=None):
        if (self.index.read_bytes() if self.index.exists() else None) != self.original:
            raise ValueError("方案已在其他窗口更新，请重新打开后编辑")
        pairs = self.pairs if pairs is None else pairs
        partners = skill_partners(pairs, overrides)
        data = json.dumps({"plans": plans, "overrides": overrides, "shared_skills": pairs},
                          ensure_ascii=False, indent=2).encode()
        for key, raw in files.items():
            if key:
                atomic_write(self.source(key), raw)
        atomic_write(self.index, data)

        def used(items):
            return {key for plan in items.values()
                    for key in (plan["jpg"], *plan.get("undo", []), *plan.get("redo", []))}

        unused = used(self.plans) - used(plans)
        self.original, self.plans, self.overrides = data, plans, overrides
        self.partners = partners
        self.pairs = tuple(map(tuple, pairs))
        for key in unused:
            try:
                self.source(key).unlink(missing_ok=True)
            except OSError:
                pass  # 文件被占用时保留副本，不回滚已保存的方案。
