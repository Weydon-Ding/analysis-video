"""测试测量与判定分离：信号只来自排除字幕带后的正文；事件定义为峰值，截图仅在附近选择，避免等待稳定导致远离事件。"""
import numpy as np
import pytest

from analysis_video.detect import events, signals


def _frames(seq):
    return iter([(i / 30.0, f.astype(np.float32)) for i, f in enumerate(seq)])


@pytest.fixture
def stub(monkeypatch):
    def _set(seq):
        monkeypatch.setattr(signals.media, "get_fps", lambda p: 30.0)
        monkeypatch.setattr(signals.media, "decode_gray_frames", lambda p, **kw: _frames(seq))
    return _set


def _blank(h=36, w=64):
    return np.zeros((h, w), dtype=np.float32)


def _with(base, rows, value=90.0, cols=None):
    f = base.copy()
    f[rows[0]:rows[1], :cols if cols is not None else base.shape[1]] = value
    return f


# 测量：排除字幕带。

def test_overlay_band_is_excluded_from_measurement(stub, tmp_path):
    """仅底部三行字幕逐帧变化，排除后信号应为零。"""
    a = _blank()
    seq = [a if i % 2 else _with(a, (33, 36)) for i in range(12)]
    stub(seq)

    full = signals.measure(tmp_path / "v.mkv", (0.0, 1.0), anchor_threshold=0.02,
                           rate_threshold=0.0015, cut_area_threshold=0.02)
    assert full["area_series"].max() > 0.02, "包括字幕带时字幕变化被误判为切换"

    body = signals.measure(tmp_path / "v.mkv", (0.0, 33 / 36), anchor_threshold=0.02,
                           rate_threshold=0.0015, cut_area_threshold=0.02)
    assert body["area_series"].max() == 0.0, "只测正文时字幕不产生信号"
    assert events.find(body, anchor_threshold=0.02, rate_threshold=0.0015,
                       cut_area_threshold=0.02) == []


def test_scan_rows_finds_the_busy_band(stub, tmp_path):
    a = _blank()
    stub([a if i % 2 else _with(a, (33, 36)) for i in range(12)])
    freq = signals.scan_rows(tmp_path / "v.mkv")
    assert len(freq) == 36
    assert freq[:33].max() == 0.0 and freq[33:].min() > 0.0


# 判定：峰值定义事件，附近选择截图。

def _measured(rate, area=None, anchor=None, fps=30.0):
    n = len(rate)
    return {"fps": fps, "band": (0.0, 1.0),
            "time_series": np.arange(n) / fps,
            "rate_series": np.array(rate, dtype=float),
            "area_series": np.array(area if area is not None else [0.0] * n, dtype=float),
            "anchor_series": np.array(anchor if anchor is not None else [0.0] * n, dtype=float)}


def test_capture_points_bracket_the_event():
    area = [0.0] * 6 + [0.10] + [0.0] * 6
    rate = [0.0] * 5 + [0.02, 0.05, 0.02] + [0.0] * 5
    ev = events.find(_measured(rate, area), anchor_threshold=0.02,
                     rate_threshold=0.0015, cut_area_threshold=0.02)
    assert len(ev) == 1
    e = ev[0]
    assert e["index"] == 6 and e["signals"] == ["cut", "rate"]
    assert e["before_idx"] == 4, "变化开始前最后一张平静帧"
    assert e["after_idx"] == 8, "变化结束后第一张平静帧"


def test_three_signals_are_complementary():
    """三种信号应各自补充独有事件。"""
    n = 70                                    # 峰间距大于 0.5 秒合并窗口（15 帧）。
    area = [0.0] * n; area[5] = 0.10                     # 仅切换面积峰值。
    anchor = [0.0] * n; anchor[30] = 0.05                # 仅渐进累积峰值。
    rate = [0.0] * n; rate[55] = 0.05                    # 仅瞬时尖峰。
    ev = events.find(_measured(rate, area, anchor), anchor_threshold=0.02,
                     rate_threshold=0.0015, cut_area_threshold=0.02)
    assert [e["signals"] for e in ev] == [["cut"], ["anchor"], ["rate"]]
    assert [e["index"] for e in ev] == [5, 30, 55]


def test_event_sources_can_rely_only_on_adaptive_cuts():
    n = 70
    area = [0.0] * n; area[5] = 0.10
    anchor = [0.0] * n; anchor[30] = 0.05
    rate = [0.0] * n; rate[55] = 0.05
    ev = events.find(_measured(rate, area, anchor), anchor_threshold=0.02,
                     rate_threshold=0.0015, cut_area_threshold=0.02,
                     extra_times=[1.0], event_sources=("adaptive",))
    assert len(ev) == 1
    assert ev[0]["signals"] == ["adaptive"]
    assert ev[0]["index"] == 30


def test_nearby_peaks_merge_into_one_event():
    """一次转场在三种信号上错开数帧的峰值应合并。"""
    n = 30
    area = [0.0] * n; area[10] = 0.10
    anchor = [0.0] * n; anchor[12] = 0.05
    rate = [0.0] * n; rate[11] = 0.05
    ev = events.find(_measured(rate, area, anchor), anchor_threshold=0.02,
                     rate_threshold=0.0015, cut_area_threshold=0.02)
    assert len(ev) == 1
    assert ev[0]["signals"] == ["anchor", "cut", "rate"]
    assert ev[0]["index"] == 10, "代表时间取最早峰值"


def test_capture_never_crosses_a_neighbouring_event():
    """即使没有平静帧，也不能跨过相邻事件截到其他画面。"""
    n = 50
    area = [0.0] * n; area[10] = 0.10; area[35] = 0.10
    rate = [0.01] * n                                     # 整个区间始终运动。
    ev = events.find(_measured(rate, area), anchor_threshold=0.02,
                     rate_threshold=0.0015, cut_area_threshold=0.02)
    assert len(ev) == 2
    assert 10 <= ev[0]["after_idx"] <= 35
    assert 10 <= ev[1]["before_idx"] <= 35


def test_settle_search_is_time_bounded():
    """持续动画中搜索不能无限延伸到其他画面。"""
    n = 200
    area = [0.0] * n; area[100] = 0.10
    rate = [0.01] * n; rate[0] = rate[-1] = 0.0          # 仅两端平静。
    ev = events.find(_measured(rate, area), anchor_threshold=0.02,
                     rate_threshold=0.0015, cut_area_threshold=0.02,
                     settle_limit=0.5)
    e = ev[0]
    assert abs(e["before_time"] - e["time"]) <= 0.5
    assert abs(e["after_time"] - e["time"]) <= 0.5


def test_empty_input_is_safe():
    assert events.find(_measured([]), anchor_threshold=0.02, rate_threshold=0.0015,
                       cut_area_threshold=0.02) == []
