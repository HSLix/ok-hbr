"""游戏 UI 使用居中的 1280×720 逻辑坐标，截图和 OCR 框保留客户区像素。"""

from dataclasses import dataclass


BASE_SIZE = (1280, 720)


@dataclass(frozen=True)
class Viewport:
    width: int
    height: int

    @classmethod
    def from_frame(cls, frame):
        return cls(frame.shape[1], frame.shape[0])

    @property
    def supported(self):
        # 容许窗口尺寸取整造成的 1 像素高度误差。
        return self.width > 0 and self.height > 0 and abs(self.height - self.width * 9 / 16) <= 1

    @property
    def scale(self):
        return min(self.width / 1280, self.height / 720)

    @property
    def offset_x(self):
        return (self.width - 1280 * self.scale) / 2

    @property
    def offset_y(self):
        return (self.height - 720 * self.scale) / 2

    def point(self, x, y):
        return (round(x * self.scale + self.offset_x),
                round(y * self.scale + self.offset_y))

    def logical_y(self, y):
        return (y - self.offset_y) / self.scale

    def inverse(self, x, y):
        return (x - self.offset_x) / self.scale, self.logical_y(y)

    def crop(self, frame, left, top, right, bottom):
        x1, y1 = self.point(left, top)
        x2, y2 = self.point(right, bottom)
        return frame[y1:y2, x1:x2, :3]

    def ocr_region(self, x, y, to_x, to_y):
        # 保留亚像素精度，由 ok-script 在截取区域时取整。
        dx, dy = self.offset_x / self.width, self.offset_y / self.height
        return dict(x=dx + x * (1 - 2 * dx), y=dy + y * (1 - 2 * dy),
                    to_x=dx + to_x * (1 - 2 * dx), to_y=dy + to_y * (1 - 2 * dy))
