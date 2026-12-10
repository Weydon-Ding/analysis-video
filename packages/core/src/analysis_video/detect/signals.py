"""信号测量：流式扫描视频生成三条时间序列，不作事件判定。

缓存测量结果后，调整阈值只需重新运行 events，无需重复解码。anchor_diff 是相对锚点的平均绝对差，捕捉渐进板书；cut_area 是相邻帧显著变化的像素面积比例，捕捉切换；inst_diff 是相邻帧平均绝对差，衡量运动与稳定程度。三者互补，video3 中仅用切换信号会漏掉 5 个事件。

全部测量排除固定字幕带，避免字幕变化被当作画面切换。先扫描获取行频率和字幕带，再扫描正文测量信号；两遍流式解码保证内存不随视频长度增长。"""
from pathlib import Path

import numpy as np

from .. import media
from . import overlay
from .view import DetectionView, gray_options

# 切换面积的灰度差阈值为 25/255，高于编码噪声，低于笔迹与背景差（约 43），以完整捕捉页面切换。
CUT_DELTA = 25.0


def scan_rows(video_path: Path) -> np.ndarray:
    """第一遍扫描：统计逐行变化频率，用于检测字幕带。"""
    prev = None
    hits: np.ndarray | None = None
    n = 0
    for _t, f in media.decode_gray_frames(video_path):
        if prev is not None:
            changed = (np.abs(f - prev) > CUT_DELTA).mean(axis=1) > overlay.ROW_HIT_RATIO
            hits = changed.astype(np.float64) if hits is None else hits + changed
            n += 1
        prev = f
    return (hits / n) if n else np.zeros(0)


def measure(video_path: Path, band: tuple[float, float], *,
            anchor_threshold: float, rate_threshold: float,
            cut_area_threshold: float, view: DetectionView | None = None) -> dict:
    """第二遍扫描：在正文区域测量三条时间序列。

切换后须在线更新锚点，防止 anchor_diff 持续饱和。更新点是超过阈值后首次趋于稳定的帧，避免以转场混合帧为基准。更新只属于信号内部状态，不决定事件。"""
    fps = media.get_fps(video_path)
    it = (media.decode_gray_frames(video_path, **gray_options())
          if view is not None else media.decode_gray_frames(video_path))

    times: list[float] = []
    anchor_series: list[float] = [0.0]
    rate_series: list[float] = [0.0]
    area_series: list[float] = [0.0]
    anchor_resets: list[int] = []

    def empty() -> dict:
        return {"fps": fps, "band": band, "time_series": np.zeros(0),
                "anchor_series": np.zeros(0), "rate_series": np.zeros(0),
                "area_series": np.zeros(0), "anchor_resets": []}

    try:
        t0, first = next(it)
    except StopIteration:
        return empty()

    times.append(t0 if t0 is not None else 0.0)
    mask = view.mask(first.shape) if view is not None else None
    weights = view.weights(first.shape)[mask] if view is not None and view.raster is not None else None
    anchor = first[mask] if mask is not None else overlay.crop(first, band)
    prev = anchor
    unsettled = False  # 超过阈值后尚未稳定。
    i = 0
    for t, raw in it:
        i += 1
        times.append(t if t is not None else i / fps)
        f = raw[mask] if mask is not None else overlay.crop(raw, band)
        delta = np.abs(f - prev)
        anchor_diff = float(np.average(np.abs(f - anchor), weights=weights)) / 255.0
        inst_diff = float(np.average(delta, weights=weights)) / 255.0
        cut_area = float(np.average(delta > CUT_DELTA, weights=weights))
        anchor_series.append(anchor_diff)
        rate_series.append(inst_diff)
        area_series.append(cut_area)
        prev = f

        if not unsettled:
            unsettled = (anchor_diff > anchor_threshold
                         or cut_area > cut_area_threshold)
        elif inst_diff <= rate_threshold:
            anchor = f
            anchor_resets.append(i)
            unsettled = False

    return {
        "fps": fps, "band": band,
        "time_series": np.array(times),
        "anchor_series": np.array(anchor_series),
        "rate_series": np.array(rate_series),
        "area_series": np.array(area_series),
        "anchor_resets": anchor_resets,
    }
