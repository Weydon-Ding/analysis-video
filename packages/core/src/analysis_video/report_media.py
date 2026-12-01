"""读取 HTML 展示用的文件参数，不解码视频或改写解析数据。"""
from __future__ import annotations

import math
from pathlib import Path

import av


def positive(value) -> bool:
    return type(value) in (int, float) and math.isfinite(value) and value > 0


def creation_time(metadata) -> str | None:
    if not isinstance(metadata, dict):
        return None
    return next((value.strip() for key, value in metadata.items()
                 if str(key).casefold() == "creation_time"
                 and isinstance(value, str) and value.strip()), None)


def load(source: dict) -> dict:
    result = {key: source[key] for key in ("duration", "fps", "width", "height")
              if positive(source.get(key))}
    created = creation_time({"creation_time": source.get("creation_time")})
    if created:
        result["createdAt"] = created
    filename = source.get("file")
    if not isinstance(filename, str) or not filename.strip():
        return result
    video = Path(filename)
    result["filename"] = video.name
    try:
        if not video.is_file():
            return result
        size = video.stat().st_size
        if size > 0:
            result["size"] = size
        with av.open(str(video), metadata_errors="replace") as container:
            created = creation_time(dict(getattr(container, "metadata", {}) or {}))
            if container.format.name:
                result["format"] = container.format.name
            if container.duration is not None and container.duration > 0:
                result["duration"] = container.duration / av.time_base
            if container.streams.video:
                stream = container.streams.video[0]
                created = created or creation_time(dict(getattr(stream, "metadata", {}) or {}))
                codec = stream.codec_context
                for key in ("width", "height"):
                    value = getattr(codec, key, None)
                    if positive(value):
                        result[key] = value
                if stream.average_rate is not None and stream.average_rate > 0:
                    result["fps"] = float(stream.average_rate)
                if codec.name:
                    result["videoCodec"] = codec.name
            if created:
                result["createdAt"] = created
            audio = []
            for stream in container.streams.audio:
                codec = stream.codec_context
                track = {}
                if codec.name:
                    track["codec"] = codec.name
                if positive(codec.sample_rate):
                    track["sampleRate"] = codec.sample_rate
                if positive(codec.channels):
                    track["channels"] = codec.channels
                if track:
                    audio.append(track)
            if audio:
                result["audio"] = audio
    except (OSError, ValueError, av.FFmpegError):
        pass  # 原文件不可读时仍可展示已保存的参数。
    return result
