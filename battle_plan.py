"""单队 HBR Axle Tool JPG 导入、国服译名及本地方案。"""
import hashlib
import json
import re
from dataclasses import dataclass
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

    @property
    def od_label(self):
        if self.start_od:
            return ("后置" if self.enter else "前置") + self.od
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
            return {plan["jpg"] for plan in items.values()}

        unused = used(self.plans) - used(plans)
        self.original, self.plans, self.overrides = data, plans, overrides
        self.partners = partners
        self.pairs = tuple(map(tuple, pairs))
        for key in unused:
            try:
                self.source(key).unlink(missing_ok=True)
            except OSError:
                pass  # 文件被占用时保留副本，不回滚已保存的方案。
