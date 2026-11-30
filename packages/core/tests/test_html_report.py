import json
from pathlib import Path
import re

from PIL import Image
import pytest


from analysis_video import report as module
from analysis_video import cli, manifest, runs, clean, review


@pytest.fixture
def analysis(tmp_path):
    root = tmp_path / "分析"
    unit = root / "runs/full"
    (unit / "frames/rejected").mkdir(parents=True)
    records = [
        {"time": 0.5, "image": "frames/a.jpg", "screen": 0, "status": "accepted", "sources": ["initial"]},
        {"time": 1.5, "image": "frames/b.jpg", "screen": 0, "status": "accepted", "sources": ["screen-end"]},
        {"time": 2.5, "image": "frames/rejected/c.jpg", "screen": 1, "status": "rejected", "reject_reason": "sharpness(<100)", "sharpness": 5},
    ]
    for record in records:
        Image.new("RGB", (16, 9), "white").save(unit / record["image"])
    data = {"schema": "analysis-video/metadata@3", "source": {"file": str(tmp_path / "missing.mp4"), "duration": 4},
            "window": [0, 4], "screens": [[0, 2], [2, 4]], "frames": records[:2], "rejected": records[2:],
            "params": {"sharpness_threshold": 100}, "transcript": {"backend": "subtitle", "segments": [
                {"start": 0.1, "end": 1.9, "text": "开始讲解"},
                {"start": 2.1, "end": 3.9, "text": "没有截图也要保留对白"}]}}
    (unit / "metadata.json").write_text(json.dumps(data), encoding="utf-8")
    (unit / "frames.json").write_text(json.dumps({"records": records}), encoding="utf-8")
    return root, unit


def payload(path):
    document = path.read_text(encoding="utf-8")
    match = re.search(r'<script type="application/json" id="report-data">(.*?)</script>', document, re.S)
    return json.loads(match[1])


@pytest.mark.parametrize("body", [None, "无有效头部的稿件"])
def test_html_export_never_reads_review(analysis, monkeypatch, body):
    root, unit = analysis
    if body is not None:
        path = root / "reviews/full.md"
        path.parent.mkdir()
        path.write_text(body, encoding="utf-8")

    def unexpected_read(*args):
        pytest.fail("HTML 报告不应读取 review 稿件")
    monkeypatch.setattr(review, "status", unexpected_read)
    result = cli._refresh_report(unit)
    assert result == {"report": str(unit / "report.html")}
    assert payload(unit / "report.html")["segments"][0]["text"] == "开始讲解"


def test_report_preserves_all_evidence_without_duplicate_speech(analysis, tmp_path):
    root, unit = analysis
    target = tmp_path / "report.html"
    result = module.export_report(root, target)
    data = payload(target)
    assert result["frames"] == 3
    assert data["sections"][0]["segments"] == [0]
    assert data["sections"][1]["segments"] == [1]
    assert data["records"][2]["sharpness"] == 5
    assert data["video"] == ""
    assert len(data["images"]) == 3
    assert all(value.startswith("data:image/jpeg;base64,") for value in data["images"].values())
    with pytest.raises(ValueError, match="已存在"):
        module.export_report(root, target)


def test_script_like_text_is_inert_and_roundtrips(analysis, tmp_path):
    root, unit = analysis
    meta = json.loads((unit / "metadata.json").read_text(encoding="utf-8"))
    text = '</script><script>alert("x")</script> __REPORT_TITLE__'
    meta["transcript"]["segments"][0]["text"] = text
    (unit / "metadata.json").write_text(json.dumps(meta), encoding="utf-8")
    target = tmp_path / "report.html"
    module.export_report(root, target, title="__REPORT_DATA__ <测试>")
    assert payload(target)["segments"][0]["text"] == text
    assert payload(target)["title"] == "__REPORT_DATA__ <测试>"
    assert '<script>alert("x")' not in target.read_text(encoding="utf-8")


def test_embedding_video_and_missing_video_error(analysis, tmp_path):
    root, _ = analysis
    video = tmp_path / "missing.mp4"
    video.write_bytes(b"test-video")
    target = tmp_path / "report.html"
    module.export_report(root, target, video=video, embed_video=True)
    assert payload(target)["video"].startswith("data:video/mp4;base64,")
    before = target.read_bytes()
    video.unlink()
    with pytest.raises(ValueError, match="找不到原视频"):
        module.export_report(root, target, video=tmp_path / "missing.mp4", embed_video=True, force=True)
    assert target.read_bytes() == before


def test_missing_image_cannot_replace_existing_output(analysis, tmp_path):
    root, unit = analysis
    target = tmp_path / "report.html"
    target.write_text("old report", encoding="utf-8")
    (unit / "frames/a.jpg").unlink()
    with pytest.raises(OSError):
        module.export_report(root, target, force=True)
    assert target.read_text(encoding="utf-8") == "old report"


def test_no_decision_file_still_shows_saved_results(analysis):
    root, unit = analysis
    (unit / "frames.json").unlink()
    data = module.build_data(unit)
    assert data["hasDecisions"] is False
    assert len(data["records"]) == 3


def test_outside_images_are_rejected(analysis, tmp_path):
    _, unit = analysis
    outside = tmp_path / "outside.jpg"
    Image.new("RGB", (4, 4)).save(outside)
    record = {"time": 0, "image": str(outside), "status": "accepted"}
    (unit / "frames.json").write_text(json.dumps({"records": [record]}), encoding="utf-8")
    with pytest.raises(ValueError, match="超出分析目录"):
        module.build_data(unit)


def test_requested_frames_appear_without_duplicate_speech(analysis):
    _, unit = analysis
    meta = json.loads((unit / "metadata.json").read_text(encoding="utf-8"))
    meta["requested"] = [{"at": 1.1, "time": 1.2, "image": "frames/a.jpg",
                          "reason": "检查小字", "dialogue": []}]
    manifest.save_metadata(unit, meta)
    result = cli._refresh_report(unit)
    data = payload(Path(result["report"]))
    assert len(data["records"]) == 4
    assert data["records"][1]["sources"] == ["requested"]
    assert data["records"][1]["reason"] == "检查小字"
    assert len(data["segments"]) == 2
    assert data["sections"][0]["frames"] == [0, 1, 2]


def test_report_failure_keeps_materials_and_requests_only_export(analysis, monkeypatch):
    root, unit = analysis
    state = manifest.load_state(root)
    for stage in ("split", "transcribe", "frames"):
        manifest.mark_done(state, stage, {})
    manifest.save_state(root, state)
    runs.write_index(root, [{"name": "full", "range": None}])
    (unit / "context.md").write_text("材料", encoding="utf-8")
    before = (unit / "metadata.json").read_bytes()
    monkeypatch.setattr(module, "TEMPLATE", root / "missing.html")
    result = cli._refresh_report(unit)
    assert "report_error" in result
    assert (unit / "metadata.json").read_bytes() == before
    next_step = cli.next_step(root / "v.mp4", root)
    assert "analysis-video report " in next_step["command"]
    assert "--run full" in next_step["command"]


def test_report_command_does_not_run_parser(analysis, tmp_path, monkeypatch, capsys):
    root, unit = analysis
    video = tmp_path / "missing.mp4"
    video.write_bytes(b"video")
    runs.write_index(root, [{"name": "full", "range": None}])
    def forbidden(*args, **kwargs):
        raise AssertionError("报告重建不应重新解析")
    monkeypatch.setattr(cli, "run_frames", forbidden)
    monkeypatch.setattr(cli, "run_transcribe", forbidden)
    assert cli.main(["report", str(video), "--out", str(root), "--run", "full"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["path"] == str(unit / "report.html")
    assert len(payload(unit / "report.html")["records"]) == 3


def test_cleaned_frames_fall_back_and_requested_frames_still_refresh(analysis):
    root, unit = analysis
    (unit / "read").mkdir()
    for name in ("a.jpg", "b.jpg"):
        Image.new("RGB", (8, 5)).save(unit / "read" / name)
    for path in clean.targets(root, "images"):
        assert path.resolve().is_relative_to(root.resolve())
    clean.clean(root, "images")
    (unit / "requested").mkdir()
    Image.new("RGB", (16, 9)).save(unit / "requested/extra.jpg")
    meta = module.read_json(unit / "metadata.json")
    meta["requested"] = [{"time": 1.2, "at": 1, "image": "requested/extra.jpg",
                          "reason": "查看细节"}]
    manifest.save_metadata(unit, meta)
    result = cli._refresh_report(unit)
    assert "report_error" not in result
    data = payload(Path(result["report"]))
    assert len(data["records"]) == 4
    assert data["records"][0]["image_note"] == "阅读副本"
    assert data["records"][-1]["image_note"] == "原图已清理"
    assert data["records"][-1]["reject_reason"] == "sharpness(<100)"
    assert set(data["images"]) == {"frames/a.jpg", "frames/b.jpg", "requested/extra.jpg"}


def test_report_rejects_other_video_before_replacing_output(analysis, tmp_path, capsys):
    root, unit = analysis
    original = tmp_path / "missing.mp4"
    original.write_bytes(b"original")
    state = manifest.load_state(root)
    manifest.check_source(state, original)
    manifest.save_state(root, state)
    runs.write_index(root, [{"name": "full", "range": None}])
    target = unit / "report.html"
    target.write_bytes(b"previous report")
    other = tmp_path / "other.mp4"
    other.write_bytes(b"other")
    assert cli.main(["report", str(other), "--out", str(root)]) == 2
    assert json.loads(capsys.readouterr().out)["error"]["kind"] == "source-mismatch"
    with pytest.raises(ValueError, match="源视频不同"):
        module.export_report(unit, target, video=other, force=True)
    assert target.read_bytes() == b"previous report"


def test_report_rejects_source_replaced_in_place(analysis, tmp_path, capsys):
    root, _ = analysis
    original = tmp_path / "missing.mp4"
    original.write_bytes(b"original")
    state = manifest.load_state(root)
    manifest.check_source(state, original)
    manifest.save_state(root, state)
    original.write_bytes(b"replacement video")
    assert cli.main(["report", str(original), "--out", str(root)]) == 2
    assert json.loads(capsys.readouterr().out)["error"]["kind"] == "source-mismatch"
