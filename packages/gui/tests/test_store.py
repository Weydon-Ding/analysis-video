"""Store 从真实产物生成的摘要与派生数据回归测试。"""
import json

from analysis_video_gui.store import Store


def _write(out_dir, frames, rejected, duration=100.0):
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "metadata.json").write_text(json.dumps({
        "schema": "test", "source": {"duration": duration},
        "frames": frames, "rejected": rejected, "requested": [],
        "transcript": {"segments": []},
    }), encoding="utf-8")


def test_units_are_listed_and_switchable(qapp, analyzed):
    """切换分析单位只改变 out_dir 并 reload，不改变视频与播放时钟。"""
    video, root = analyzed
    st = Store(video, root)
    names = [e["name"] for e in st.available_units()]
    assert names == ["full"], "未指定区间时只有 full 单位"
    assert st.unit == "full"
    assert st.out_dir == root / "runs" / "full"
    assert st.metadata, "须从分析单位目录读取 metadata"

    seen = []
    st.reloaded.connect(lambda: seen.append(st.unit))
    st.set_unit("full")
    assert seen == [], "相同单位不重复加载"


def test_window_and_screens_are_exposed(qapp, analyzed):
    """区间及画面列表必须存在，才能区分未分析与空白。"""
    video, root = analyzed
    st = Store(video, root)
    assert st.window[0] == 0.0 and st.window[1] > 0
    assert st.screens, "screens 为空时无法绘制画面轨"
    assert st.mark_times("screen") == [a for a, _ in st.screens]


def test_series_is_loaded_from_real_npz(qapp, analyzed):
    """明确验证 npz 信号成功加载，不能因异常被吞而让空图表测试通过。"""
    video, out_dir = analyzed
    st = Store(video, out_dir)
    assert st.series is not None, "未读取到 detect_signals.npz，检查键名是否一致"
    for key in ("times", "anchor", "rate", "area",
                "anchor_threshold", "rate_threshold", "cut_area_threshold"):
        assert key in st.series, f"series 缺少 {key}"
    n = len(st.series["times"])
    assert len(st.series["anchor"]) == n and len(st.series["rate"]) == n
    assert len(st.series["area"]) == n, "切换面积序列长度不一致"

    sv = st.series_at(st.duration / 2)
    assert sv is not None and len(sv) == 3, "读数应返回 anchor、rate、area 三项"
    assert all(isinstance(v, float) for v in sv)


def test_transitions_are_scoped_to_the_unit(qapp, analyzed):
    """共享检测缓存属于全视频，部分分析须按区间过滤事件及遍历目标，避免显示未分析区事件。"""
    from analysis_video import cli

    video, root = analyzed
    # 合成视频在 2、4、6 秒切换，3~5 秒窗口只包含一个事件。
    assert cli.main(["frames", str(video), "--out", str(root), "--range", "3-5"]) == 0

    st_full = Store(video, root, unit="full")
    st_part = Store(video, root, unit="00003_0-00005_0")
    assert st_part.window == [3.0, 5.0]
    assert st_full.transitions, "完整单位无事件时测试无意义"

    lo, hi = st_part.window
    # 按事件时间过滤，不按可能略超窗口末端的截图时间过滤，以免丢掉边界事件。
    assert all(lo <= t <= hi for t, _ in st_part.transitions), \
        f"仍有区间外事件：{st_part.transitions}"
    assert len(st_part.transitions) < len(st_full.transitions)
    assert st_part.mark_times("transition") == sorted(
        a for a, _ in st_part.transitions), "遍历目标应使用同一事件列表"


def test_source_counts_span_composites(qapp, tmp_path):
    out = tmp_path / "y.analysis"
    _write(out,
           frames=[{"time": 1.0, "interval": [1.0, 2.0], "sources": ["screen-start"]},
                   {"time": 2.0, "interval": [2.0, 3.0],
                    "sources": ["screen-start", "screen-end"]}],
           rejected=[])
    st = Store(tmp_path / "nonexistent.mkv", out)
    counts = st.source_counts()
    assert counts["screen-start"] == 2 and counts["screen-end"] == 1
