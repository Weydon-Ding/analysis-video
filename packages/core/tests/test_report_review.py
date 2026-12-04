import json

import pytest

from analysis_video import report_review
from packages.core.tests.test_html_report import analysis, payload
from analysis_video.report import export_report


def test_legacy_gui_flags_seed_the_report_without_changing_files(analysis):
    root, unit = analysis
    flags = {"flags": [{"time": 2, "note": "图解"}, {"time": 1}]}
    path = root / "user_flags.json"
    path.write_text(json.dumps(flags), encoding="utf-8")
    before = path.read_bytes()
    result = export_report(root, root / "report.html")
    data = payload(root / "report.html")
    assert data["reviewFlags"] == [{"time": 1, "note": ""}, {"time": 2, "note": "图解"}]
    assert not data["reviewWarnings"]
    document = (root / "report.html").read_text(encoding="utf-8")
    assert "__REVIEW_SCRIPT__" not in document
    assert "function compareReviewFlags" in document
    assert "<script src=" not in document
    assert path.read_bytes() == before and result["ok"]


@pytest.mark.parametrize("data", [{}, {"flags": "invalid"}, {"flags": [{"time": -1}]},
    {"flags": [{"time": True}]}, {"flags": [{"time": 100}]},
    {"flags": [{"time": 1, "note": None}]}, {"source_key": "another", "flags": []}])
def test_bad_flags_do_not_block_report(analysis, data):
    root, unit = analysis
    (root / "user_flags.json").write_text(json.dumps(data), encoding="utf-8")
    export_report(root, root / "report.html")
    result = payload(root / "report.html")
    assert result["reviewFlags"] == [] and result["reviewWarnings"]


def test_storage_key_is_shared_between_runs_but_not_videos(tmp_path):
    source = {"file": str(tmp_path / "a.mp4"), "duration": 10}
    key, flags, warnings = report_review.load(tmp_path / "runs/full", source)
    assert not flags and not warnings
    assert report_review.load(tmp_path / "runs/range", source)[0] == key
    assert report_review.load(tmp_path / "runs/full", {**source, "file": str(tmp_path / "b.mp4")})[0] != key
