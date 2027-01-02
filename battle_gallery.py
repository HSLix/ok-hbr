"""HBR Axle Tool 风格图库。只读取上游数据文件，不执行仓库代码。"""
import json
import re
from functools import lru_cache
from io import BytesIO
from pathlib import Path
from urllib.request import urlopen
from zipfile import ZipFile

import cv2
import numpy as np

from battle_plan import atomic_write

BUNDLED = Path(__file__).with_name("battle_portraits.zip")
UPDATED = Path("cache/axle-portraits.zip")
URL = "https://codeload.github.com/FuseFairy/HBR-AxleTool-vue/zip/refs/heads/main"


def build_gallery(source):
    root = next(n[:-len("src/main.js")] for n in source.namelist() if n.endswith("/src/main.js"))
    assets = root + "src/assets/"
    out = BytesIO()
    with ZipFile(out, "w") as dest:
        dest.writestr("LICENSE", source.read(root + "LICENSE"))
        for path in source.namelist():
            if not path.startswith(assets + "char-data/") or not path.endswith(".json"):
                continue
            squad = json.loads(source.read(path))
            for char in squad.get("characters", []):
                folder = f"{assets}char-images/{squad['squad']}/{char['folder']}"
                for style in char["styles"]:
                    if not re.fullmatch(r"[\w-]+:[\w-]+:\d+", style["id"]):
                        raise ValueError("无法解析上游风格编号")
                    for index, image in enumerate(style.get("forms") or [style["imgId"]]):
                        dest.writestr(f"{style['id']}/{index}.webp", source.read(f"{folder}/{image}.webp"))
    return out.getvalue()


def update_gallery():
    with urlopen(URL, timeout=25) as response:
        data = response.read(64 << 20)
    with ZipFile(BytesIO(data)) as source:
        if sum(f.file_size for f in source.infolist()) > 256 << 20:
            raise ValueError("上游资源包过大")
        raw = build_gallery(source)
    with ZipFile(BytesIO(raw)) as archive, ZipFile(BUNDLED) as original:
        if not set(original.namelist()).issubset(archive.namelist()):
            raise ValueError("上游缺少已有风格，保留原图库")
        for name in archive.namelist():
            if name.endswith(".webp"):
                decode(archive.read(name))
        count = len({n.split("/")[0] for n in archive.namelist() if n.endswith(".webp")})
    atomic_write(UPDATED, raw)
    gallery.cache_clear()
    return count


def decode(raw):
    image = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_GRAYSCALE)
    if image is None:
        raise ValueError("头像文件损坏")
    return cv2.resize(image, (160, 160))


@lru_cache(maxsize=1)
def gallery():
    sift = cv2.SIFT_create(contrastThreshold=.02)
    matcher = cv2.FlannBasedMatcher(dict(algorithm=1, trees=5), dict(checks=96))
    entries = []
    with ZipFile(UPDATED if UPDATED.exists() else BUNDLED) as archive:
        for name in archive.namelist():
            if name.endswith(".webp"):
                points, desc = sift.detectAndCompute(decode(archive.read(name)), None)
                if desc is not None:
                    entries.append((name.split("/")[0], np.float32([p.pt for p in points])))
                    matcher.add([desc])
    matcher.train()
    return entries, matcher


def closest(crop):
    entries, matcher = gallery()
    points, desc = cv2.SIFT_create(contrastThreshold=.02).detectAndCompute(crop, None)
    if desc is None:
        raise ValueError("无法读取头像，请检查游戏画面")
    groups = {}
    for match in matcher.match(desc):
        groups.setdefault(match.imgIdx, []).append(match)
    # 用几何一致的特征点投票，始终选最佳候选。
    def score(index):
        matches = groups[index]
        hits = len(matches)
        if hits >= 3:
            source = np.float32([entries[index][1][m.trainIdx] for m in matches])
            target = np.float32([points[m.queryIdx].pt for m in matches])
            _, mask = cv2.estimateAffinePartial2D(source, target, ransacReprojThreshold=4)
            hits = int(mask.sum()) if mask is not None else 0
        return hits, len(matches), -min(m.distance for m in matches)

    return entries[max(groups, key=score)][0]
