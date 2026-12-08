"""PySceneDetect AdaptiveDetector 辅助检测器，与三种信号取并集。

检测器不跟踪转场的完成状态。pick_stable_time 在触发后 1.5 秒检查 SSIM，仍不稳定则再后移 1 秒。

只获取帧编号，再由调用方已有的 time_series 映射到实际 PTS。get_seconds() 使用容器声明帧率，在错误帧率或 VFR 视频中会累积偏移；30fps 被错误声明为 24fps 时实测偏移达 127 秒。该规则与 media.py 禁止用编号除以平均帧率近似时间一致。"""
import contextlib
import os
import re
import sys
import tempfile
from collections.abc import Sequence
from pathlib import Path

from .. import media

# macOS 加载 cv2 时，ObjC 运行时会向 fd 2 写重复类警告。av 与 OpenCV 的 wheel 各自携带 FFmpeg，重复注册 AVFoundation 捕获类；本项目不使用该捕获功能。仅过滤这一条已知警告，其余 stderr 必须保留，以免隐藏真正的动态库加载错误。
_OBJC_DUP_AVDEVICE = re.compile(
    r"^objc\[\d+\]: Class AVF\w+ is implemented in both .*libavdevice")


@contextlib.contextmanager
def _without_avdevice_noise():
    """暂存 cv2 加载期间的 fd 2，仅删除已知警告后回放。

ObjC 直接写文件描述符，替换 sys.stderr 无效。使用临时文件而非管道，避免缓冲区写满造成死锁。"""
    if sys.platform != "darwin":
        yield
        return
    sys.stderr.flush()
    saved = os.dup(2)
    try:
        with tempfile.TemporaryFile() as sink:
            os.dup2(sink.fileno(), 2)
            try:
                yield
            finally:
                os.dup2(saved, 2)
                sink.seek(0)
                text = sink.read().decode("utf-8", errors="replace")
        for line in text.splitlines():
            if not _OBJC_DUP_AVDEVICE.match(line):
                print(line, file=sys.stderr)
    finally:
        os.close(saved)


def adaptive_detector_frames(video_path: Path, threshold: float = 2.0) -> list[int]:
    """返回场景切换候选的帧编号，不含强制边界 0。"""
    # 延迟导入：scenedetect/cv2 损坏时，doctor 等其他命令仍须可用。
    with _without_avdevice_noise():
        from scenedetect import SceneManager, open_video
        from scenedetect.detectors import AdaptiveDetector

    video = open_video(str(video_path))
    sm = SceneManager()
    sm.add_detector(AdaptiveDetector(adaptive_threshold=threshold))
    sm.detect_scenes(video, show_progress=False)
    return [s[0].get_frames() for s in sm.get_scene_list()[1:]]


def adaptive_detector_candidates(video_path: Path, threshold: float = 2.0,
                                 frame_times: Sequence[float] | None = None) -> list[float]:
    """返回场景切换候选时间（秒）。

提供 frame_times 时用实际 PTS；否则退回声明帧率近似。一旦候选超出视频时长，就明确报时间轴错误，不能静默截断。"""
    indices = adaptive_detector_frames(video_path, threshold)
    duration = media.get_duration(video_path)

    if frame_times is not None and len(frame_times):
        last = len(frame_times) - 1
        return [float(frame_times[min(i, last)]) for i in indices]

    fps = media.get_fps(video_path)
    times = [i / fps for i in indices]
    over = [t for t in times if t > duration + 0.5]
    if over:
        raise AdaptiveTimebaseError(
            f"有 {len(over)} 个检测时间点超出视频时长（{duration:.2f} 秒）"
            f"（最大 {max(over):.2f} 秒）— 声明的 {fps:.3f}fps 与实际不符")
    return times


class AdaptiveTimebaseError(RuntimeError):
    """scenedetect 时间轴与视频不一致，整组检测结果不可相信。"""


def pick_stable_time(video_path: Path, t0: float, duration: float,
                     offset: float = 1.5, retry_offset: float = 1.0,
                     ssim_threshold: float = 0.97, *, view=None) -> float:
    from skimage.metrics import structural_similarity as ssim
    from .view import gray_options

    t = min(t0 + offset, duration - 0.05)
    options = gray_options() if view is not None else {}
    a = media.extract_gray_array(video_path, t, **options)
    t_next = min(t + 0.5, duration - 0.02)
    b = media.extract_gray_array(video_path, t_next, **options)
    if a is not None and b is not None and a.shape == b.shape:
        similarity = view.similarity(a, b) if view is not None else ssim(a, b)
        if similarity < ssim_threshold:
            return min(t0 + offset + retry_offset, duration - 0.05)
    return t
