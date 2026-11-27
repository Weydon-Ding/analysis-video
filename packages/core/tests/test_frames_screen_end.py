"""验证画面结束状态候选与缓存模式。只截开始会遗漏完成的板书，只截结束会丢失转变关系；仅在首尾有变化时保留结束帧。"""
import json
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from analysis_video import budget
from analysis_video import frames as frames_mod

FPS = 30.0


def _measured(**over):
    base = {
        "fps": FPS, "band": (0.0, 1.0),
        # 模拟数据必须保留锚点重置索引，防止遗漏导致 debug-report 再次 KeyError。
        "anchor_resets": [0, 12, 40],
        "anchor_series": np.zeros(60), "rate_series": np.zeros(60),
        "area_series": np.zeros(60), "time_series": np.arange(60) / FPS,
        "row_change_freq": np.zeros(36),
    }
    base.update(over)
    return base


def _event(before_idx=30, after_idx=45, index=40):
    """结束时间必须晚于首屏种子时间（0.5 秒）。"""
    return {"index": index, "time": index / FPS, "signals": ["cut"],
            "before_idx": before_idx, "before_time": before_idx / FPS,
            "after_idx": after_idx, "after_time": after_idx / FPS}


@pytest.fixture
def stub_pipeline(monkeypatch, tmp_path):
    """模拟检测、提取及比较，只测试候选生成。"""
    monkeypatch.setattr(frames_mod, "_cached_signals", lambda vp, cd: _measured())
    monkeypatch.setattr(frames_mod.events_mod, "find", lambda m, **kw: [_event()])
    monkeypatch.setattr(frames_mod, "_cached_adaptive", lambda vp, od, dur, ft: [])
    monkeypatch.setattr(frames_mod.media, "get_duration", lambda p: 10.0)
    monkeypatch.setattr(frames_mod.adaptive, "pick_stable_time",
                        lambda p, t, d, **kw: t + 0.5)

    # 使用真实像素图片供内容量判定，同时生成缩小副本并返回尺寸；不能仅返回成功标志，否则缺失文件也可能通过测试。
    def fake_extract(video_path, t, out_path, quality=90, reduced=None):
        a = np.zeros((540, 960), dtype=np.uint8)   # 原分辨率图片位置。
        a[120:360, 180:720] = 255  # 与背景明显不同的区域表示有内容。
        img = Image.fromarray(a)
        img.save(out_path)
        if reduced is None:
            return img.size
        dst, long_edge = reduced
        size = budget.reduced_size(img.width, img.height, long_edge)
        dst.parent.mkdir(parents=True, exist_ok=True)
        img.resize(size).save(dst)
        return size
    monkeypatch.setattr(frames_mod.media, "extract_frame", fake_extract)

    # 首尾比较默认返回有变化的不同数组。
    grays = iter(range(1, 10000))
    monkeypatch.setattr(frames_mod.media, "extract_gray_array",
                        lambda p, t, w=200, h=112: np.full((h, w), next(grays) % 250,
                                                           dtype=np.uint8))


def test_screen_end_candidate_is_emitted(stub_pipeline, tmp_path):
    result = frames_mod.build_frames(tmp_path / "v.mkv", tmp_path / "x.analysis")
    by_source = {tuple(r["sources"]): r for r in result["records"]}

    assert ("screen-end",) in by_source, "缺少画面结束状态候选"
    assert ("screen-start",) in by_source, "缺少新画面候选"
    end, trig = by_source[("screen-end",)], by_source[("screen-start",)]
    assert end["time"] == pytest.approx(30 / FPS), "须使用 events 提供的 before 位置"
    assert end["time"] < trig["time"], "结束状态应早于新画面"


def test_screen_end_uses_the_events_capture_point(monkeypatch, stub_pipeline,
                                                  tmp_path):
    """截图位置由 events 决定，frames 不得自行重选，保证只在事件附近截图。"""
    monkeypatch.setattr(frames_mod.events_mod, "find",
                        lambda m, **kw: [_event(before_idx=25)])
    result = frames_mod.build_frames(tmp_path / "v.mkv", tmp_path / "s.analysis")
    end = [r for r in result["records"] if r["sources"] == ["screen-end"]][0]
    assert end["time"] == pytest.approx(25 / FPS), "未使用 events 指定的位置"


def test_screen_end_dropped_when_screen_never_changed(monkeypatch, stub_pipeline,
                                                      tmp_path):
    """静态幻灯片无需两张；仅在实际变化时保存结束状态。"""
    same = np.full((225, 400), 128, dtype=np.uint8)
    monkeypatch.setattr(frames_mod.media, "extract_gray_array",
                        lambda p, t, w=200, h=112: same)
    result = frames_mod.build_frames(tmp_path / "v.mkv", tmp_path / "n.analysis")
    sources = [tuple(r["sources"]) for r in result["records"]]
    assert ("screen-end",) not in sources, "无变化画面应省略结束状态"
    assert ("screen-start",) in sources, "新画面候选应保留"


def test_screen_end_skipped_when_it_would_precede_the_screen(monkeypatch,
                                                             stub_pipeline, tmp_path):
    """截图时间早于画面开始时，不属于该画面的结束状态。"""
    monkeypatch.setattr(frames_mod.events_mod, "find",
                        lambda m, **kw: [_event(before_idx=3, after_idx=6, index=4)])
    result = frames_mod.build_frames(tmp_path / "v.mkv", tmp_path / "e.analysis")
    assert ("screen-end",) not in [tuple(r["sources"]) for r in result["records"]]


def test_gate_params_are_recorded(stub_pipeline, tmp_path):
    r = frames_mod.build_frames(tmp_path / "v.mkv", tmp_path / "p.analysis")
    p = r["params"]
    assert p["pair_dup_threshold"] == 0.93
    assert p["blank_area_threshold"] == 0.001
    assert p["body_band"] == [0.0, 1.0], "无字幕带时整图都是正文"
    # 记录读取副本长边参数，改尺寸需要重建并可追溯。
    assert p["read_long_edge"] == 768


def test_read_copies_are_made_and_counted(stub_pipeline, tmp_path):
    """每个采纳帧恰有一张同名读取副本，images.count 必须与实际文件一致。"""
    out = tmp_path / "r.analysis"
    r = frames_mod.build_frames(tmp_path / "v.mkv", out)
    accepted = [c for c in r["records"] if c["status"] == "accepted"]

    assert sorted(p.name for p in (out / "read").iterdir()) == \
        sorted(Path(c["image"]).name for c in accepted)
    # 副本确实缩小：960×540 经长边 768 缩为 768×432。
    assert Image.open(next((out / "read").iterdir())).size == (768, 432)
    assert Image.open(out / accepted[0]["image"]).size == (960, 540), \
        "frames/ 中应保留原分辨率图片"

    images = r["images"]
    assert images["count"] == len(accepted) == 3
    assert images["long_edge"] == 768 and images["read_dir"] == "read"
    assert images["tokens"] == 442 * len(accepted), "一张 768×432 图片为 442 token"
    assert images["rule"], "须同时提供规则名，便于使用其他模型的调用方忽略此估算"


def test_signals_cache_is_schema_guarded(monkeypatch, tmp_path):
    """旧缓存键不兼容时先按 schema 作废再测量，不能 KeyError。"""
    out = tmp_path / "c.analysis"
    out.mkdir()
    np.savez_compressed(out / "detect_signals.npz", cum_series=np.zeros(3), fps=FPS)

    calls = []
    monkeypatch.setattr(frames_mod.signals, "scan_rows",
                        lambda vp: (calls.append("scan"), np.zeros(36))[1])
    monkeypatch.setattr(frames_mod.signals, "measure",
                        lambda vp, band, **kw: (calls.append("measure"), _measured())[1])

    r = frames_mod._cached_signals(tmp_path / "v.mkv", out)
    assert calls == ["scan", "measure"], "须丢弃旧缓存并重新测量"
    assert "area_series" in r and "band" in r

    calls.clear()
    again = frames_mod._cached_signals(tmp_path / "v.mkv", out)
    assert not calls, "新缓存应复用"
    assert again["band"] == (0.0, 1.0)
    # 缓存读写必须保留锚点更新位置，供调试图使用。
    assert list(again["anchor_resets"]) == [0, 12, 40]


def test_thresholds_do_not_invalidate_the_measurement_cache(monkeypatch, tmp_path):
    """改判定阈值不应重新解码全视频。"""
    out = tmp_path / "d.analysis"
    out.mkdir()
    calls = []
    monkeypatch.setattr(frames_mod.signals, "scan_rows",
                        lambda vp: (calls.append("scan"), np.zeros(36))[1])
    monkeypatch.setattr(frames_mod.signals, "measure",
                        lambda vp, band, **kw: (calls.append("measure"), _measured())[1])

    frames_mod._cached_signals(tmp_path / "v.mkv", out)
    assert len(calls) == 2
    calls.clear()
    frames_mod._cached_signals(tmp_path / "v.mkv", out)
    assert calls == [], "测量缓存不因判定阈值变化而失效"


def test_cli_thresholds_reach_build_frames(monkeypatch, tmp_path):
    """CLI 阈值必须传到实际判定，不能只被解析却忽略。"""
    from analysis_video import cli

    seen = {}
    monkeypatch.setattr(cli.frames_mod, "build_frames",
                        lambda vp, unit, **kw: seen.update(kw) or {
                            "records": [], "duration": 1.0, "fps": 30.0,
                            "window": [0.0, 1.0], "events": [], "params": {}})
    p = cli.build_parser()
    args = p.parse_args(["frames", "v.mkv", "--anchor-threshold", "0.017",
                         "--cut-area-threshold", "0.01", "--rate-threshold", "0.003",
                         "--read-long-edge", "512"])
    passed = cli._thresholds(args)
    assert passed == {"anchor_threshold": 0.017, "rate_threshold": 0.003,
                      "cut_area_threshold": 0.01, "read_long_edge": 512}
    # read-long-edge 为整数像素，不是浮点阈值。
    assert isinstance(passed["read_long_edge"], int)


def test_cli_defaults_come_from_the_library():
    """CLI 默认值引用库常量，防止两处漂移。"""
    import inspect

    from analysis_video import cli

    sig = inspect.signature(frames_mod.build_frames).parameters
    for _flag, dest, default, _help in cli.THRESHOLDS:
        assert sig[dest].default == default, f"{dest} 的两处默认值不一致"
    assert cli.frames_mod.DEFAULT_CUT_AREA_THRESHOLD == 0.002
    # read-long-edge 虽不在 THRESHOLDS 中，也必须共用默认常量。
    assert sig["read_long_edge"].default == budget.READ_LONG_EDGE == 768

    # 建议阈值只在预算不足时选择，不改变无选项运行的默认行为。
    assert frames_mod.RECOMMENDED_CUT_AREA_THRESHOLD == 0.010
    assert sig["cut_area_threshold"].default == frames_mod.DEFAULT_CUT_AREA_THRESHOLD
    assert frames_mod.RECOMMENDED_CUT_AREA_THRESHOLD != \
        frames_mod.DEFAULT_CUT_AREA_THRESHOLD
