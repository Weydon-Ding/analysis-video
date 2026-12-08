"""显式检测区域：一个关注矩形减去排除矩形的并集。"""
import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image
from skimage.metrics import structural_similarity


MASK_NAME = "detection-mask.png"
SIGNAL_SHAPE = (36, 64)
Rect = tuple[float, float, float, float]
FULL: Rect = (0.0, 0.0, 1.0, 1.0)


def parse_rect(value: str) -> Rect:
    try:
        left, top, right, bottom = (float(part) for part in value.split(","))
        if 0 <= left < right <= 1 and 0 <= top < bottom <= 1:
            return (left or 0.0, top or 0.0, right, bottom)
    except ValueError:
        pass
    raise ValueError("矩形须为归一化坐标 x1,y1,x2,y2，且 0 ≤ x1 < x2 ≤ 1、0 ≤ y1 < y2 ≤ 1")


@dataclass(frozen=True)
class DetectionView:
    roi: Rect = FULL
    exclude: tuple[Rect, ...] = ()

    def __post_init__(self):
        object.__setattr__(self, "exclude", tuple(sorted(set(self.exclude))))

    @property
    def config(self) -> dict:
        return {"roi": list(self.roi), "exclude": [list(rect) for rect in self.exclude]}

    @classmethod
    def from_config(cls, config: dict) -> "DetectionView":
        return cls(tuple(config["roi"]), tuple(map(tuple, config["exclude"])))

    def validate(self) -> None:
        if not self.mask(SIGNAL_SHAPE).any():
            raise ValueError("检测区域在信号采样网格上没有有效像素；请扩大关注框或缩小排除框")

    @lru_cache(maxsize=8)
    def mask(self, shape: tuple[int, int]) -> np.ndarray:
        height, width = shape
        columns = (np.arange(width) + 0.5) / width
        rows = (np.arange(height) + 0.5) / height

        def inside(rect: Rect) -> np.ndarray:
            left, top, right, bottom = rect
            return ((rows >= top) & (rows < bottom))[:, None] & ((columns >= left) & (columns < right))

        mask = inside(self.roi)
        for rect in self.exclude:
            mask &= ~inside(rect)
        mask.setflags(write=False)
        return mask

    def similarity(self, first: np.ndarray, second: np.ndarray) -> float:
        valid = self.mask(first.shape)
        _, scores = structural_similarity(np.where(valid, first, 0),
                                          np.where(valid, second, 0), data_range=255, full=True)
        return float(scores[valid].mean())

    def render(self, path: Path) -> None:
        mask = self.mask(SIGNAL_SHAPE)
        image = Image.fromarray(mask.astype(np.uint8) * 255)
        image.resize((image.width * 8, image.height * 8), Image.Resampling.NEAREST).save(path)


def cache_key(config: dict | None) -> str:
    return json.dumps(config, sort_keys=True, separators=(",", ":")) if config is not None else ""


def gray_options() -> dict:
    height, width = SIGNAL_SHAPE
    return {"w": width, "h": height, "interpolation": "POINT"}
