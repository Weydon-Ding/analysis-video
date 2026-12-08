import json

import numpy as np

from analysis_video import report_curves as curves


def write_signals(root, *, count=101):
    times = np.linspace(0, 10, count)
    anchor = np.sin(times) ** 2
    rate = np.zeros(count)
    area = np.zeros(count)
    rate[count // 2] = 20
    area[count // 3] = 30
    np.savez_compressed(root / "detect_signals.npz", schema="signals/2", fps=10,
        time_series=times, anchor_series=anchor, rate_series=rate, area_series=area,
        anchor_resets=np.asarray([10, 50, 90]), row_change_freq=np.zeros(36), band=[0, 1])


def test_loads_window_thresholds_events_and_resets(tmp_path):
    unit = tmp_path
    unit.mkdir(parents=True, exist_ok=True)
    write_signals(tmp_path)
    (unit / "frames.json").write_text(json.dumps({"params": {
        "anchor_threshold": .02, "rate_threshold": .0015, "cut_area_threshold": .002},
        "events": [{"time": 4.9, "after_time": 5.2, "signals": ["anchor", "cut"]},
                   {"time": 9, "after_time": 9.2, "signals": ["rate"]}]}), encoding="utf-8")
    data, warnings = curves.load(unit, [2, 8])
    assert warnings == []
    assert data["times"][0] == 2 and data["times"][-1] == 8
    assert data["sourcePoints"] == 61
    assert data["thresholds"] == {"anchor": .02, "rate": .0015, "area": .002}
    assert data["events"] == [{"start": 4.9, "end": 5.2, "signals": ["anchor", "cut"]}]
    assert data["anchorResets"] == [5]


def test_downsampling_preserves_signal_peaks(tmp_path):
    unit = tmp_path
    unit.mkdir(parents=True, exist_ok=True)
    write_signals(tmp_path, count=10001)
    data, warnings = curves.load(unit, [0, 10])
    assert warnings == [] and len(data["times"]) <= curves.MAX_POINTS
    assert max(data["rate"]) == 20 and max(data["area"]) == 30
    assert data["sourcePoints"] == 10001


def test_missing_or_nonoverlapping_cache_is_normal(tmp_path):
    assert curves.load(tmp_path, [0, 1]) == (None, [])
    write_signals(tmp_path)
    assert curves.load(tmp_path, [20, 21]) == (None, [])


def test_full_signals_preserve_every_point_in_selected_window(tmp_path):
    write_signals(tmp_path, count=10001)
    data, warnings = curves.load(tmp_path, [2, 8], full_signals=True)
    assert not warnings
    assert len(data["times"]) == data["sourcePoints"] == 6001
    with np.load(tmp_path / "detect_signals.npz") as cache:
        for key, name in [("times", "time_series"), ("anchor", "anchor_series"),
                          ("rate", "rate_series"), ("area", "area_series")]:
            np.testing.assert_allclose(data[key], cache[name][2000:8001], rtol=1e-7)


def test_invalid_cache_does_not_block_report(tmp_path):
    np.savez_compressed(tmp_path / "detect_signals.npz", schema="signals/1",
                        time_series=[0], anchor_series=[0], rate_series=[0], area_series=[0])
    data, warnings = curves.load(tmp_path, [0, 1])
    assert data is None and "版本" in warnings[0]


def test_nan_and_mismatched_arrays_are_rejected(tmp_path):
    np.savez_compressed(tmp_path / "detect_signals.npz", schema="signals/2",
                        time_series=[0, 1], anchor_series=[0, float("nan")],
                        rate_series=[0], area_series=[0, 1])
    data, warnings = curves.load(tmp_path, [0, 1])
    assert data is None and "无效" in warnings[0]
