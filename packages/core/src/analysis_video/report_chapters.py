"""读取报告章节：视频内嵌优先，独立 chapters.json 次之，不改写媒体或解析状态。"""
from __future__ import annotations

import json
import math
from pathlib import Path

import av

from .writeback import read_segments


def normalize(rows: list[dict], duration: float) -> list[dict]:
    if not isinstance(rows, list):
        raise ValueError("章节须为列表")
    chapters = []
    for index, row in enumerate(rows):
        if not isinstance(row, dict):
            raise ValueError("章节格式错误")
        start, end = row.get("start"), row.get("end")
        if (type(start) not in (int, float) or type(end) not in (int, float)
                or not math.isfinite(start) or not math.isfinite(end)
                or not 0 <= start < end or end > duration + 0.05):
            raise ValueError("章节时间范围无效或超出视频")
        title = row.get("title", "")
        if not isinstance(title, str):
            raise ValueError("章节标题须为文字")
        chapters.append({"start": float(start), "end": min(float(end), duration),
                         "title": title.strip() or f"章节 {index + 1}"})
    chapters.sort(key=lambda c: c["start"])
    for previous, current in zip(chapters, chapters[1:]):
        if current["start"] < previous["end"]:
            raise ValueError("章节时间重叠")
    if any(c["start"] >= c["end"] for c in chapters):
        raise ValueError("章节没有有效时长")
    return chapters


def embedded(video: Path, duration: float) -> list[dict]:
    with av.open(str(video), metadata_errors="replace") as container:
        read = getattr(container, "chapters", None)
        if not callable(read):
            raise ValueError("当前 PyAV 不支持读取章节，可更新 PyAV 或提供 chapters.json")
        rows = []
        for chapter in read():
            base = chapter["time_base"]
            if base is None or base <= 0:
                raise ValueError("内嵌章节缺少有效时间基准")
            metadata = chapter.get("metadata", {})
            title = next((v for k, v in metadata.items() if k.lower() == "title"), "")
            rows.append({"start": float(chapter["start"] * base),
                         "end": float(chapter["end"] * base), "title": title})
        return normalize(rows, duration)


def analysis_segments(video: Path, duration: float) -> list[dict]:
    data = read_segments(video)
    if data is None:
        return []
    return normalize(data["segments"], duration)


def load(unit: Path, video: Path, duration: float, window: list[float]) -> tuple[list[dict], str | None, list[str]]:
    chapters, source, warnings = [], None, []
    if video.is_file():
        try:
            chapters = embedded(video, duration)
            if chapters:
                source = "embedded"
        except (OSError, ValueError, TypeError, KeyError, OverflowError) as exc:
            warnings.append(f"无法读取视频内嵌章节：{exc}")
    if not chapters:
        root = unit
        path = root / "chapters.json"
        if path.is_file():
            try:
                data = json.loads(path.read_text(encoding="utf-8-sig"))
                if not isinstance(data, dict) or type(data.get("version")) is not int or data["version"] != 1:
                    raise ValueError("章节文件须包含 version: 1")
                declared = data.get("duration")
                if (type(declared) not in (int, float) or not math.isfinite(declared)
                        or abs(declared - duration) > 0.05):
                    raise ValueError("章节文件时长与原视频不符")
                chapters = normalize(data.get("chapters"), duration)
                if chapters:
                    source = "sidecar"
            except (OSError, ValueError, TypeError, KeyError) as exc:
                warnings.append(f"无法读取 chapters.json：{exc}")
    if not chapters and video.is_file():
        try:
            chapters = analysis_segments(video, duration)
            if chapters:
                source = "videolab.segments"
        except (OSError, ValueError, TypeError, KeyError, OverflowError) as exc:
            warnings.append(f"无法读取内嵌分析分段：{exc}")
    start, end = window
    visible = []
    for chapter in chapters:
        if chapter["end"] <= start or chapter["start"] >= end:
            continue
        visible.append({**chapter, "index": len(visible),
                        "start": max(start, chapter["start"]), "end": min(end, chapter["end"])})
    return visible, source, warnings
