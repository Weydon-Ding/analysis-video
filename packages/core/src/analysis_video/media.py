"""基于 PyAV 的媒体操作，无需外部 ffmpeg 程序。

缩放使用 BICUBIC，与原型 ffmpeg scale 默认插值一致，保留已有检测阈值的调优效果。"""
from collections.abc import Iterator
from pathlib import Path

import av
import numpy as np
from PIL import Image


def get_duration(path: Path) -> float:
    with av.open(str(path)) as c:
        if c.duration is not None:
            return c.duration / av.time_base
        s = c.streams.video[0]
        if s.duration is not None and s.time_base is not None:
            return float(s.duration * s.time_base)
    raise ValueError(f"无法确定容器时长：{path}")


def get_fps(path: Path) -> float:
    with av.open(str(path)) as c:
        rate = c.streams.video[0].average_rate
        if rate is None:
            raise ValueError(f"无法确定流的帧率：{path}")
        return float(rate)


def decode_gray_frames(path: Path, w: int = 64, h: int = 36) -> Iterator[tuple[float | None, np.ndarray]]:
    """流式产出（PTS 秒，float32 灰度数组），不全量载入。

检测只保留锚点和上一帧，内存不随时长增长。必须使用真实 PTS；编号除以平均帧率会在 VFR 或非零 start_time 视频中截错画面。"""
    with av.open(str(path)) as c:
        stream = c.streams.video[0]
        stream.thread_type = "AUTO"
        for frame in c.decode(stream):
            g = frame.reformat(width=w, height=h, format="gray", interpolation="BICUBIC")
            yield frame.time, g.to_ndarray().astype(np.float32)


def _frame_at(container: av.container.InputContainer, time_s: float) -> av.VideoFrame | None:
    stream = container.streams.video[0]
    stream.thread_type = "AUTO"
    offset = max(int(time_s / stream.time_base), 0)
    try:
        container.seek(offset, stream=stream)
    except av.FFmpegError:
        # 无索引等不可 seek 的流，在刚打开容器时从头顺序解码至目标位置，避免整个流水线因 seek 失败退出。
        pass
    last = None
    for frame in container.decode(stream):
        if frame.time is None:
            continue
        if frame.time >= time_s - 1e-3:
            return frame
        last = frame
    return last  # 目标时间略超视频结尾时使用最后一帧。


def extract_frame(path: Path, time_s: float, out_path: Path, quality: int = 90,
                  reduced: tuple[Path, int] | None = None) -> tuple[int, int] | None:
    """保存原分辨率图片，并可在同次解码中生成 reduced=(路径, 长边) 的读取副本。

避免重新读取 JPEG 带来的二次损失及额外 seek/解码。返回副本宽高；未要求副本则返回原图宽高，失败返回 None。"""
    from . import budget
    with av.open(str(path)) as c:
        frame = _frame_at(c, time_s)
        if frame is None:
            return None
        img = frame.to_image()
        img.save(str(out_path), quality=quality)
        if reduced is None:
            return img.size
        dst, long_edge = reduced
        size = budget.reduced_size(img.width, img.height, long_edge)
        dst.parent.mkdir(parents=True, exist_ok=True)
        # 缩小时使用 LANCZOS，尽量保留文字笔画和可读性。
        img.resize(size, Image.LANCZOS).save(str(dst), quality=quality)
    return size if out_path.exists() else None


def extract_gray_array(path: Path, time_s: float, w: int = 200, h: int = 112) -> np.ndarray | None:
    with av.open(str(path)) as c:
        frame = _frame_at(c, time_s)
        if frame is None:
            return None
        return frame.reformat(width=w, height=h, format="gray", interpolation="BICUBIC").to_ndarray()


def load_audio_mono16k(path: Path) -> np.ndarray:
    """STT 共用输入为 float32、单声道、16kHz ndarray。传数组而非路径，避免后端暗中调用外部 ffmpeg（例如 mlx-whisper 的 load_audio）。"""
    resampler = av.AudioResampler(format="s16", layout="mono", rate=16000)
    chunks: list[np.ndarray] = []
    with av.open(str(path)) as c:
        for frame in c.decode(audio=0):
            for out in resampler.resample(frame):
                chunks.append(out.to_ndarray())
        for out in resampler.resample(None):
            chunks.append(out.to_ndarray())
    if not chunks:
        return np.zeros(0, dtype=np.float32)
    pcm = np.concatenate(chunks, axis=1).reshape(-1)
    return pcm.astype(np.float32) / 32768.0


def yavg(img_path: Path) -> float:
    img = Image.open(img_path).convert("L")
    return float(np.mean(np.asarray(img)))
