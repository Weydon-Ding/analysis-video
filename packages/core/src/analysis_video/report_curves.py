"""读取画面检测曲线并压缩为 HTML 可交互展示的数据。"""
from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np

from .detect.view import cache_key


MAX_POINTS = 1600
SCHEMA = "signals/2"


def _root(unit: Path) -> Path:
    return unit


def _indices(series: list[np.ndarray], count: int) -> np.ndarray:
    if count <= MAX_POINTS:
        return np.arange(count)
    buckets = max(MAX_POINTS // (len(series) + 2), 1)
    step = math.ceil(count / buckets)
    selected: set[int] = {0, count - 1}
    for start in range(0, count, step):
        end = min(start + step, count)
        selected.update((start, end - 1))
        for values in series:
            selected.add(start + int(np.argmax(values[start:end])))
    return np.asarray(sorted(selected), dtype=np.int64)


def _number(value: float) -> float:
    return float(f"{float(value):.8g}")


def load(unit: Path, window: list[float], *, full_signals: bool = False) -> tuple[dict | None, list[str]]:
    root = _root(unit)
    cache = root / "detect_signals.npz"
    if not cache.is_file():
        return None, []
    try:
        with np.load(cache, allow_pickle=False) as data:
            if str(data.get("schema", "")) != SCHEMA:
                raise ValueError("信号缓存版本不受支持")
            measured_view = str(data.get("view_key", ""))
            arrays = [np.asarray(data[name], dtype=np.float64)
                      for name in ("time_series", "anchor_series", "rate_series", "area_series")]
            times, anchor, rate, area = arrays
            if (any(a.ndim != 1 for a in arrays) or not len(times)
                    or any(len(a) != len(times) for a in arrays)
                    or any(not np.isfinite(a).all() for a in arrays)
                    or np.any(np.diff(times) < 0)):
                raise ValueError("信号缓存包含无效时间序列")
            start, end = window
            lo, hi = int(np.searchsorted(times, start, "left")), int(np.searchsorted(times, end, "right"))
            if hi <= lo:
                return None, []
            times, anchor, rate, area = (a[lo:hi] for a in arrays)
            chosen = np.arange(len(times)) if full_signals else _indices([anchor, rate, area], len(times))
            resets = []
            for index in np.asarray(data.get("anchor_resets", []), dtype=np.int64):
                if 0 <= index < len(arrays[0]) and start <= arrays[0][index] <= end:
                    resets.append(_number(arrays[0][index]))
        params, events = {}, []
        detailed = unit / "frames.json"
        if detailed.is_file():
            detail = json.loads(detailed.read_text(encoding="utf-8-sig"))
            params = detail.get("params", {}) if isinstance(detail, dict) else {}
            for event in detail.get("events", []) if isinstance(detail, dict) else []:
                a, b = event.get("time"), event.get("after_time")
                if (type(a) in (int, float) and type(b) in (int, float)
                        and math.isfinite(a) and math.isfinite(b) and a <= b
                        and b >= start and a <= end):
                    events.append({"start": max(float(a), start), "end": min(float(b), end),
                                   "signals": [s for s in event.get("signals", []) if isinstance(s, str)]})
        if measured_view != cache_key(params.get("detection_view")):
            raise ValueError("信号缓存与当前取帧记录的检测区域不一致")
        thresholds = {}
        for key, source in (("anchor", "anchor_threshold"), ("rate", "rate_threshold"),
                            ("area", "cut_area_threshold")):
            value = params.get(source)
            if type(value) in (int, float) and math.isfinite(value) and value >= 0:
                thresholds[key] = float(value)
        return {
            "times": [_number(v) for v in times[chosen]],
            "anchor": [_number(v) for v in anchor[chosen]],
            "rate": [_number(v) for v in rate[chosen]],
            "area": [_number(v) for v in area[chosen]],
            "thresholds": thresholds, "events": events, "anchorResets": resets,
            "sourcePoints": len(times),
        }, []
    except (OSError, ValueError, TypeError, KeyError, json.JSONDecodeError) as exc:
        return None, [f"无法读取画面变化曲线：{exc}"]
