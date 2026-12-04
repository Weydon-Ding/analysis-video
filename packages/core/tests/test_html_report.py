import json
from pathlib import Path
import re

import numpy as np
from PIL import Image
import pytest


from analysis_video import report as module
from analysis_video import cli, manifest, runs, clean, review
from analysis_video import report_translations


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


def write_translation(root, unit, texts=None):
    source = module.read_json(unit / "metadata.json")["transcript"]["segments"]
    data = {"schema": "video-translation@1", "language": "en",
            "source_sha256": report_translations.source_digest(source), "segments": [
                {"id": i, "start": s["start"], "end": s["end"], "source": s["text"],
                 "text": (texts or ["The explanation begins.", "Keep the speech without images."])[i]}
                for i, s in enumerate(source)]}
    path = root / "translations/en.json"
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")
    return path, data


def test_translations_are_loaded_without_changing_source_or_review(analysis):
    root, unit = analysis
    path, _ = write_translation(root, unit)
    before = (unit / "metadata.json").read_bytes()
    result = cli._refresh_report(unit)
    data = payload(Path(result["report"]))
    assert data["segments"][0]["text"] == "开始讲解"
    assert data["translations"]["en"]["texts"]["0"] == "The explanation begins."
    assert not data["translationWarnings"]
    assert (unit / "metadata.json").read_bytes() == before
    assert not (root / "reviews").exists()
    clean.clean(root, "images")
    assert path.exists()


def test_translation_indices_survive_range_filtering_and_partial_translation(analysis):
    root, unit = analysis
    write_translation(root, unit, ["", "Keep the speech."])
    meta = module.read_json(unit / "metadata.json")
    meta["window"] = [2, 4]
    manifest.save_metadata(unit, meta)
    data = module.build_data(unit)
    assert len(data["segments"]) == 1
    assert data["segments"][0]["sourceIndex"] == 1
    assert data["translations"]["en"]["texts"] == {"1": "Keep the speech."}


@pytest.mark.parametrize("bad", ["stale", "id", "duplicate", "source", "time", "text", "schema", "json"])
def test_invalid_translations_do_not_block_html(analysis, bad):
    root, unit = analysis
    path, data = write_translation(root, unit)
    if bad == "stale":
        meta = module.read_json(unit / "metadata.json")
        meta["transcript"]["segments"][0]["text"] = "新的讲解"
        manifest.save_metadata(unit, meta)
    elif bad == "duplicate":
        data["segments"].append(data["segments"][0])
    elif bad == "schema":
        data["schema"] = "unknown"
    elif bad != "json":
        data["segments"][0][{"time": "start"}.get(bad, bad)] = {
            "id": True, "source": "改动原文", "time": 999, "text": None}[bad]
    path.write_text("{" if bad == "json" else json.dumps(data), encoding="utf-8")
    result = cli._refresh_report(unit)
    loaded = payload(Path(result["report"]))
    assert loaded["translations"] == {}
    assert loaded["translationWarnings"]


def test_translated_html_is_text_and_roundtrips(analysis, tmp_path):
    root, unit = analysis
    text = '</script><script>alert("translation")</script>'
    write_translation(root, unit, [text, ""])
    target = tmp_path / "translated.html"
    module.export_report(root, target)
    assert payload(target)["translations"]["en"]["texts"] == {"0": text}
    assert '<script>alert("translation")' not in target.read_text(encoding="utf-8")


def test_report_receipt_exposes_translation_coverage(analysis, tmp_path):
    root, unit = analysis
    write_translation(root, unit, ["First.", ""])
    result = module.export_report(root, tmp_path / "report.html")
    assert result["translations"] == {"en": {"translated": 1, "total": 2}}
    assert result["translation_warnings"] == []


def test_report_media_preserves_saved_data_when_source_is_missing(analysis, tmp_path):
    root, unit = analysis
    before = (unit / "metadata.json").read_bytes()
    target = tmp_path / "report.html"
    result = module.export_report(root, target)
    assert result["media"] == {"filename": "missing.mp4", "duration": 4}
    assert payload(target)["media"] == result["media"]
    assert (unit / "metadata.json").read_bytes() == before


def test_report_embeds_existing_signal_curves_without_reanalysis(analysis, tmp_path):
    root, unit = analysis
    times = np.linspace(0, 4, 9)
    np.savez_compressed(root / "detect_signals.npz", schema="signals/2", fps=2,
        time_series=times, anchor_series=times / 10, rate_series=times / 20,
        area_series=times / 40, anchor_resets=np.asarray([2, 6]),
        row_change_freq=np.zeros(36), band=[0, 1])
    details = module.read_json(unit / "frames.json")
    details.update(params={"anchor_threshold": .02, "rate_threshold": .0015,
                           "cut_area_threshold": .002}, events=[])
    (unit / "frames.json").write_text(json.dumps(details), encoding="utf-8")
    before = (root / "detect_signals.npz").read_bytes()
    target = tmp_path / "report.html"
    result = module.export_report(root, target)
    data = payload(target)
    assert result["signal_curves"] is True and result["signal_curve_warnings"] == []
    assert data["signalCurves"]["times"] == list(times)
    assert data["signalCurves"]["thresholds"]["anchor"] == .02
    assert (root / "detect_signals.npz").read_bytes() == before


def test_file_metadata_is_rendered_as_text(analysis, tmp_path, monkeypatch):
    root, _ = analysis
    name = '</script><script>alert("file")</script>'
    monkeypatch.setattr(module.report_media, "load", lambda source: {"filename": name})
    target = tmp_path / "report.html"
    module.export_report(root, target)
    assert payload(target)["media"]["filename"] == name
    assert '<script>alert("file")' not in target.read_text(encoding="utf-8")


def test_player_adapts_to_portrait_video(analysis, tmp_path, monkeypatch):
    root, _ = analysis
    monkeypatch.setattr(module.report_media, "load",
                        lambda source: {"width": 720, "height": 1280})
    target = tmp_path / "portrait.html"
    module.export_report(root, target)
    document = target.read_text(encoding="utf-8")
    assert payload(target)["media"] == {"width": 720, "height": 1280}
    assert ".video-shell{position:relative;aspect-ratio:16/9" in document
    assert ".video-area.mini-player{" in document
    assert "syncVideoShape(D.media?.width,D.media?.height)" in document
    assert "syncVideoShape(player.videoWidth,player.videoHeight)" in document
    assert "new ResizeObserver(fitVideo).observe($('video-area'))" in document


def test_player_subtitles_are_embedded_without_touching_transcript(analysis, tmp_path):
    root, unit = analysis
    (root / "subs").mkdir()
    (root / "subs/track2.srt").write_text(
        '1\n00:00:02,125 --> 00:00:03,500\n</script><script>alert("sub")</script>\n', encoding="utf-8")
    (root / "state.json").write_text(json.dumps({"stages": {"split": {"outputs": {
        "subtitles": [{"track": 2, "language": "eng", "title": "English"}]}}}}), encoding="utf-8")
    before = (unit / "metadata.json").read_bytes()
    target = tmp_path / "report.html"
    result = module.export_report(root, target)
    assert result["subtitle_tracks"] == [{"id": 2, "label": "English · 轨道 2", "language": "eng"}]
    assert result["subtitle_warnings"] == []
    track = payload(target)["subtitleTracks"][0]
    assert "00:00:02.125 --> 00:00:03.500" in track["vtt"]
    assert '<script>alert("sub")' not in target.read_text(encoding="utf-8")
    assert (unit / "metadata.json").read_bytes() == before
    assert not (root / "reviews").exists()


def test_report_chapters_choose_only_images_inside_chapter(analysis, tmp_path):
    root, unit = analysis
    title = '</script><script>alert("chapter")</script>'
    (root / "chapters.json").write_text(json.dumps({"version": 1, "duration": 4, "chapters": [
        {"start": 0, "end": 2, "title": title}, {"start": 2, "end": 4, "title": "无保留截图"}]}), encoding="utf-8")
    data = module.build_data(unit)
    assert data["chapterSource"] == "sidecar"
    assert data["chapters"][0]["image"] == "frames/a.jpg"
    assert data["chapters"][1]["image"] is None
    output = tmp_path / "chapter.html"
    result = module.export_report(root, output)
    assert result["chapters"] == 2 and result["chapter_source"] == "sidecar"
    assert payload(output)["chapters"][0]["title"] == title
    assert '<script>alert("chapter")' not in output.read_text(encoding="utf-8")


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


def test_speech_between_visual_ranges_uses_nearest_screen(analysis):
    _, unit = analysis
    meta = module.read_json(unit / "metadata.json")
    meta["screens"] = [[0, .2], [2, 3], [3.8, 4]]
    meta["transcript"]["segments"] = [{"start": 1.1, "end": 1.4, "text": "靠近第二个画面"},
                                         {"start": 3.2, "end": 3.4, "text": "仍靠近第二个画面"}]
    (unit / "metadata.json").write_text(json.dumps(meta), encoding="utf-8")
    data = module.build_data(unit)
    assert [s["segments"] for s in data["sections"]] == [[], [0, 1], []]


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
    for stage in ("split", "subtitles", "frames"):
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


@pytest.mark.parametrize("full_signals", [False, True])
def test_report_command_does_not_run_parser(analysis, tmp_path, monkeypatch, capsys, full_signals):
    root, unit = analysis
    video = tmp_path / "missing.mp4"
    video.write_bytes(b"video")
    runs.write_index(root, [{"name": "full", "range": None}])
    def forbidden(*args, **kwargs):
        raise AssertionError("报告重建不应重新解析")
    monkeypatch.setattr(cli, "run_frames", forbidden)
    monkeypatch.setattr(cli, "run_subtitles", forbidden)
    times = np.linspace(0, 4, 10001)
    np.savez_compressed(root / "detect_signals.npz", schema="signals/2",
        time_series=times, anchor_series=times, rate_series=times, area_series=times)
    before = (root / "detect_signals.npz").read_bytes()
    args = ["report", str(video), "--out", str(root), "--run", "full"]
    assert cli.main(args + (["--full-signals"] if full_signals else [])) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["path"] == str(unit / "report.html")
    assert len(payload(unit / "report.html")["records"]) == 3
    signal = payload(unit / "report.html")["signalCurves"]
    assert signal["sourcePoints"] == 10001
    assert len(signal["times"]) == 10001 if full_signals else len(signal["times"]) <= 1600
    assert (root / "detect_signals.npz").read_bytes() == before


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
