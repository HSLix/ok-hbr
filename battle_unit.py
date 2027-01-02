"""读取 16:9 队伍页。区域坐标以 3840×2160 的说明截图为基准。"""
from functools import cache
from pathlib import Path

import cv2
import numpy as np

from battle_gallery import closest
from viewport import Viewport

EXAMPLE = Path(__file__).with_name("battle_unit.jpg")
CENTERS = (478, 1055, 1632, 2209, 2786, 3363)


def gray(frame):
    return cv2.resize(cv2.cvtColor(frame[:, :, :3], cv2.COLOR_BGR2GRAY), (1920, 1080),
                      interpolation=cv2.INTER_AREA)


def region(img, x, y, w, h):
    return img[(y-h//2)//2:(y-h//2)//2+h//2, (x-w//2)//2:(x-w//2)//2+w//2]


def glyphs(img):
    # 浅色数字，按连通域分开两位数。保留字形比例。
    mask = cv2.threshold(img, max(175, int(img.max())-45), 255, cv2.THRESH_BINARY)[1]
    boxes = cv2.connectedComponentsWithStats(mask)[2][1:]
    for x, y, w, h, area in sorted(boxes.tolist()):
        if h >= img.shape[0] * .42 and area >= 12:
            size = round(32*w/h)
            if size <= 32:
                canvas = np.zeros((32, 32), np.float32)
                left = (32-size)//2
                canvas[:, left:left+size] = cv2.resize(mask[y:y+h, x:x+w], (size, 32))/255
                yield canvas


@cache
def templates():
    ref = cv2.imdecode(np.frombuffer(EXAMPLE.read_bytes(), np.uint8), cv2.IMREAD_GRAYSCALE)
    # 同一字体的 0–9，取自截图战力、突破和转生栏。
    digits = [(2737, 1431), (1578, 1342), (424, 1342), (337, 1431), (1001, 1342),
              (3541, 1342), (465, 1431), (1617, 1431), (2700, 1431), (391, 1431)]
    return ref, np.stack([next(glyphs(region(ref, x, y, 36, 58))) for x, y in digits])


def number(img, limit):
    digits = templates()[1]
    text = "".join(str(np.argmin(np.square(digits-g).sum(axis=(1, 2)))) for g in glyphs(img))
    return int(text) if text and int(text) <= limit else None


def matches(img, x, y, w, h, ref_x=None, ref_y=None):
    template = region(templates()[0], ref_x or x, ref_y or y, w, h)
    area = region(img, x, y, w+24, h+24)
    return cv2.matchTemplate(area, template, cv2.TM_CCOEFF_NORMED).max()


def read_unit(frame):
    if not Viewport.from_frame(frame).supported:
        raise ValueError("请使用 16:9 的游戏窗口")
    img = gray(frame)
    if matches(img, 295, 118, 184, 148) < .65 or matches(img, 1954, 418, 424, 80) < .65:
        raise ValueError("请打开游戏的「队伍」配队页面")
    if any(matches(img, x-205, 1340, 58, 58, 273) < .5 for x in CENTERS):
        raise ValueError("请显示完整的六人队伍")
    slots = []
    for x in CENTERS:
        support = None
        if matches(img, x+61, 1745, 48, 48, 539) > .55:
            support = dict(styleId=closest(region(img, x, 1613, 276, 246)),
                           rank=number(region(img, x+208, 1746, 66, 56), 10))
        slots.append(dict(styleId=closest(region(img, x, 770, 532, 514)),
                          rank=number(region(img, x-54, 1342, 80, 66), 10),
                          reincarnation=number(region(img, x+178, 1342, 84, 66), 20) or None,
                          flower=bool(matches(img, x+190, 716, 100, 98, 1822) > .55),
                          support=support))
    return slots


def capture_unit(executor):
    method = executor.method
    frame = method.get_frame(busy_wait=2) if method else None
    if frame is None:
        raise RuntimeError("无法截图，请连接游戏并保持窗口未最小化")
    return read_unit(frame)
