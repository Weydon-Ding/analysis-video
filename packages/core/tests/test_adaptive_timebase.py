"""验证 adaptive 时间使用实际 PTS，而非容器声明帧率；错误帧率会累积偏差，超时候选不能静默截断后截错画面。"""
import json
import os
import sys

import pytest

from analysis_video import frames as frames_mod
from analysis_video.detect import adaptive


def test_frame_times_override_declared_fps(monkeypatch, tmp_path):
    """提供 PTS 数组后不得使用声明帧率。"""
    monkeypatch.setattr(adaptive, "adaptive_detector_frames", lambda p, t=2.0: [0, 5, 10])
    monkeypatch.setattr(adaptive.media, "get_duration", lambda p: 100.0)
    monkeypatch.setattr(adaptive.media, "get_fps", lambda p: 24.0)  # 错误的声明帧率。

    pts = [i / 30.0 for i in range(11)]  # 实际为 30fps。
    got = adaptive.adaptive_detector_candidates(tmp_path / "x.mkv", frame_times=pts)
    assert got == pytest.approx([0.0, 5 / 30, 10 / 30])
    assert got != pytest.approx([0.0, 5 / 24, 10 / 24]), "不能按声明帧率计算"


def test_index_beyond_series_is_clamped(monkeypatch, tmp_path):
    """帧编号超出 PTS 数组时取最后时间，不抛 IndexError。"""
    monkeypatch.setattr(adaptive, "adaptive_detector_frames", lambda p, t=2.0: [2, 99])
    monkeypatch.setattr(adaptive.media, "get_duration", lambda p: 1.0)
    pts = [0.0, 0.1, 0.2, 0.3]
    assert adaptive.adaptive_detector_candidates(
        tmp_path / "x.mkv", frame_times=pts) == pytest.approx([0.2, 0.3])


def test_fps_fallback_raises_when_times_exceed_duration(monkeypatch, tmp_path):
    """无 PTS、退回帧率近似时，必须暴露时间轴错误。"""
    monkeypatch.setattr(adaptive, "adaptive_detector_frames", lambda p, t=2.0: [100, 4000])
    monkeypatch.setattr(adaptive.media, "get_duration", lambda p: 100.0)
    monkeypatch.setattr(adaptive.media, "get_fps", lambda p: 24.0)
    with pytest.raises(adaptive.AdaptiveTimebaseError, match="超出"):
        adaptive.adaptive_detector_candidates(tmp_path / "x.mkv")


def test_v1_adaptive_cache_is_rejected(monkeypatch, tmp_path):
    """旧列表缓存包含错误时间，必须重新检测，不能复用。"""
    out = tmp_path / "a.analysis"
    out.mkdir()
    (out / "detect_adaptive.json").write_text(
        json.dumps([{"detected_at": 1989.67, "time": 1600.58}]), encoding="utf-8")

    monkeypatch.setattr(adaptive, "adaptive_detector_candidates",
                        lambda p, threshold=2.0, frame_times=None: [12.5])
    monkeypatch.setattr(adaptive, "pick_stable_time",
                        lambda p, t, d, **kw: t + 1.5)

    entries = frames_mod._cached_adaptive(tmp_path / "v.mkv", out, 100.0, [0.0, 1.0])
    assert entries == [{"detected_at": 12.5, "time": 14.0}], "应丢弃旧缓存并重新检测"

    stored = json.loads((out / "cache" / "detect_adaptive.json").read_text())
    assert stored["schema"] == frames_mod.ADAPTIVE_SCHEMA
    assert frames_mod._cached_adaptive(tmp_path / "v.mkv", out, 100.0, [0.0, 1.0]) == entries


# cv2 加载警告。
DUP_CLASS = (
    "objc[123]: Class AVFAudioReceiver is implemented in both "
    "/x/av/.dylibs/libavdevice.62.3.102.dylib (0x1) and "
    "/x/cv2/.dylibs/libavdevice.61.3.100.dylib (0x2). This may cause spurious "
    "casting failures and mysterious crashes. One of the duplicates must be "
    "removed or renamed.")


@pytest.mark.skipif(sys.platform != "darwin", reason="仅在具有 ObjC 运行时的平台有意义")
def test_only_the_known_avdevice_warning_is_filtered(capfd):
    """只过滤两个上游 FFmpeg wheel 造成的已知重复类警告，其他加载错误必须保留。"""
    with adaptive._without_avdevice_noise():
        # 模拟 ObjC 直接写 fd 2，替换 sys.stderr 无法捕获。
        os.write(2, (DUP_CLASS + "\n").encode())
        os.write(2, b"objc[123]: Class Foo is implemented in both /a and /b.\n")
        os.write(2, "dlopen 失败: libssl.dylib\n".encode())

    err = capfd.readouterr().err
    assert "libavdevice" not in err, "已知警告不应显示给用户"
    assert "Class Foo" in err, "不能吞掉其他重复类警告"
    assert "dlopen 失败" in err, "加载失败必须原样显示"
