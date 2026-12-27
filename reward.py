import re

import numpy as np

from viewport import Viewport

from home import HomeTask


def region(frame, left, top, right, bottom):
    return Viewport.from_frame(frame).crop(frame, left, top, right, bottom)


def highlighted(frame, x, y):
    b, g, r = np.mean(region(frame, x-12, y-7, x+12, y+7), axis=(0, 1))
    return r > 145 and r-g > 55 and b-g > 20


class RewardTask(HomeTask):
    def text_at(self, *area):
        return "".join("".join(b.name for b in self.read(*area)).split())

    def require(self, condition, message, timeout=15):
        result = self.wait_for_screen(condition, time_out=timeout, settle_time=0.4)
        if not result:
            raise RuntimeError(message)
        return result

    def reward_ok(self):
        if "成功领取" not in self.text_at(350, 95, 930, 330):
            return None
        buttons = [b for b in self.read(480, 385, 800, 666)
                   if re.fullmatch(r"\s*O\s*K\s*", b.name, re.I)]
        if len(buttons) == 1:
            return buttons[0]
