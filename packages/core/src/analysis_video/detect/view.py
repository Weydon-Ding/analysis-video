"""显式检测区域：矩形组合或灰度权重图。"""
import json
from dataclasses import dataclass
from functools import lru_cache
from hashlib import sha256
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps
from skimage.metrics import structural_similarity


MASK_NAME = "detection-mask.png"
MASK_INPUT_NAME = "detection-mask-input.png"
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
class RasterMask:
    size: tuple[int, int]
    pixels: bytes

    @classmethod
    def read(cls, path: Path) -> "RasterMask":
        with Image.open(path) as image:
            if getattr(image, "n_frames", 1) != 1:
                raise ValueError("检测蒙版必须为单帧图片")
            oriented = ImageOps.exif_transpose(image)
            if ("A" in oriented.getbands() or "a" in oriented.getbands()
                    or "transparency" in oriented.info):
                if oriented.convert("RGBA").getchannel("A").getextrema() != (255, 255):
                    raise ValueError("检测蒙版不使用透明度；请先导出为不透明的灰度图")
            if oriented.mode.startswith("I") or oriented.mode == "F":
                raise ValueError("检测蒙版请导出为 8 位灰度图")
            grayscale = oriented.convert("L")
            return cls(grayscale.size, grayscale.tobytes())

    def image(self) -> Image.Image:
        return Image.frombytes("L", self.size, self.pixels)

    @property
    def digest(self) -> str:
        return sha256(self.pixels).hexdigest()


@dataclass(frozen=True)
class DetectionView:
    roi: Rect = FULL
    exclude: tuple[Rect, ...] = ()
    raster: RasterMask | None = None

    def __post_init__(self):
        object.__setattr__(self, "exclude", tuple(sorted(set(self.exclude))))
        if self.raster is not None and (self.roi != FULL or self.exclude):
            raise ValueError("--mask 不能和 --roi 或 --exclude 一起使用")

    @property
    def config(self) -> dict:
        if self.raster is not None:
            return {"raster": {"size": list(self.raster.size), "sha256": self.raster.digest}}
        return {"roi": list(self.roi), "exclude": [list(rect) for rect in self.exclude]}

    @classmethod
    def from_config(cls, config: dict, out_dir: Path | None = None) -> "DetectionView":
        if "raster" in config:
            if out_dir is None:
                raise ValueError("读取图片蒙版需要分析目录")
            view = cls(raster=RasterMask.read(out_dir / MASK_INPUT_NAME))
            if view.config != config:
                raise ValueError("分析目录中的蒙版副本与取帧记录不一致；请重新运行 frames --mask")
            return view
        return cls(tuple(config["roi"]), tuple(map(tuple, config["exclude"])))

    def validate(self) -> None:
        if not self.mask(SIGNAL_SHAPE).any():
            if self.raster is not None:
                raise ValueError("灰度蒙版在 64×36 信号采样网格上没有有效像素；请扩大非黑色区域")
            raise ValueError("检测区域在信号采样网格上没有有效像素；请扩大关注框或缩小排除框")

    def validate_size(self, video_size: tuple[int, int]) -> None:
        if self.raster is None:
            return
        width, height = self.raster.size
        video_width, video_height = video_size
        if width * video_height != height * video_width:
            raise ValueError(f"蒙版尺寸 {width}×{height} 与视频 {video_width}×{video_height} 的宽高比不一致")

    @lru_cache(maxsize=8)
    def weights(self, shape: tuple[int, int]) -> np.ndarray:
        if self.raster is None:
            weights = self.mask(shape).astype(np.float32)
        else:
            image = self.raster.image().resize(shape[::-1], Image.Resampling.NEAREST)
            weights = np.asarray(image, dtype=np.float32) / 255
        weights.setflags(write=False)
        return weights

    @lru_cache(maxsize=8)
    def mask(self, shape: tuple[int, int]) -> np.ndarray:
        if self.raster is not None:
            mask = self.weights(shape) > 0
            mask.setflags(write=False)
            return mask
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
        if self.raster is not None:
            return float(np.average(scores, weights=self.weights(first.shape)))
        return float(scores[valid].mean())

    def render(self, path: Path) -> None:
        image = Image.fromarray(np.rint(self.weights(SIGNAL_SHAPE) * 255).astype(np.uint8))
        save_png(image.resize((image.width * 8, image.height * 8), Image.Resampling.NEAREST), path)


def save_png(image: Image.Image, path: Path) -> None:
    temporary = path.with_suffix(".png.tmp")
    try:
        image.save(temporary, format="PNG")
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def cache_key(config: dict | None) -> str:
    return json.dumps(config, sort_keys=True, separators=(",", ":")) if config is not None else ""


def gray_options() -> dict:
    height, width = SIGNAL_SHAPE
    return {"w": width, "h": height, "interpolation": "POINT"}
