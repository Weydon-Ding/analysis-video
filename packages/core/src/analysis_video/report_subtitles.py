"""将视频文字字幕转换为播放器轨道；复用提取结果，不改变转录选择。"""
from __future__ import annotations

import html
import json
import math
from pathlib import Path

import av

from . import split
from . import subtitles


def to_vtt(cues: list[dict], *, offset: float = 0) -> str:
    blocks = ["WEBVTT\n"]
    for cue in sorted(cues, key=lambda c: c["start"]):
        start, end = cue["start"] - offset, cue["end"] - offset
        if not math.isfinite(start) or not math.isfinite(end) or end <= max(start, 0):
            continue
        a, b = round(max(start, 0) * 1000), round(end * 1000)
        if b <= a:
            continue
        text = cue["text"].strip()
        if not text:
            continue
        # 转义字幕标记，避免教程中的泛型、实体和箭头被 WebVTT 当作语法。
        text = html.escape(text, quote=False).replace("\r", "").replace("\n\n", "\n")
        blocks.append(f"{timestamp(a)} --> {timestamp(b)}\n{text}\n")
    return "\n".join(blocks)


def timestamp(ms: int) -> str:
    h, ms = divmod(ms, 3600000)
    m, ms = divmod(ms, 60000)
    s, ms = divmod(ms, 1000)
    return f"{h:02}:{m:02}:{s:02}.{ms:03}"


def load(unit: Path, video: Path) -> tuple[list[dict], list[str]]:
    root = unit.parent.parent if unit.parent.name == "runs" else unit
    entries, warnings = [], []
    state = root / "state.json"
    if state.is_file():
        try:
            data = json.loads(state.read_text(encoding="utf-8-sig"))
            if data.get("subtitles_disabled"):
                return [], []
            entries = data.get("stages", {}).get("split", {}).get("outputs", {}).get("subtitles", [])
        except (OSError, ValueError, AttributeError):
            warnings.append("无法读取已提取字幕清单，尝试从原视频读取")
    if not isinstance(entries, list):
        entries = []
    if video.is_file():
        try:
            with av.open(str(video), metadata_errors="replace") as container:
                entries = [{**split._describe_track(s, allow_forced=True),
                            "timeline_start": (container.start_time or 0) / av.time_base}
                           for s in container.streams.subtitles]
        except (OSError, ValueError, av.FFmpegError) as exc:
            warnings.append(f"无法读取视频字幕轨道：{exc}")
    tracks = []
    for entry in entries:
        if not isinstance(entry, dict) or type(entry.get("track")) is not int:
            continue
        index = entry["track"]
        # forced 可用于播放，但仍不作为完整转录候选；位图及未知解码器跳过。
        skipped = entry.get("skipped")
        if skipped and not (entry.get("forced") and skipped.startswith("强制字幕")):
            continue
        cache = root / "subs" / f"track{index}.srt"
        cues = []
        if cache.is_file():
            try:
                text, _ = subtitles.decode_bytes(cache.read_bytes())
                parsed, _ = subtitles.parse(text, "srt")
                cues = [dict(start=c.start, end=c.end, text=c.text) for c in parsed]
            except (OSError, ValueError) as exc:
                warnings.append(f"字幕轨 {index} 的提取副本不可读：{exc}")
        if not cues and video.is_file():
            try:
                decoded, notes = split._decode_cues(video, index)
                warnings.extend(f"字幕轨 {index}：{note}" for note in notes)
                cues = [{**c, "text": subtitles.clean_text(c["text"])} for c in decoded]
            except (OSError, ValueError, av.FFmpegError, StopIteration) as exc:
                warnings.append(f"无法读取字幕轨 {index}：{exc}")
        vtt = to_vtt(cues, offset=entry.get("timeline_start", 0))
        if " --> " not in vtt:
            continue
        label = entry.get("title") or entry.get("language") or "字幕"
        if entry.get("forced"):
            label += " · 强制字幕"
        tracks.append({"id": index, "label": f"{label} · 轨道 {index}",
                       "language": entry.get("language") or "und", "vtt": vtt})
    return tracks, warnings
