import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from analysis_video import report_subtitles as report
from analysis_video import split
from packages.core.tests.test_split import _make_video_with_subtitles, SRT_FIXTURE, ASS_FIXTURE


def save_state(root, entries):
    root.mkdir(exist_ok=True)
    (root / "state.json").write_text(json.dumps({"stages": {"split": {"outputs": {
        "subtitles": entries}}}}), encoding="utf-8")


@pytest.mark.parametrize("suffix,source", [(".srt", SRT_FIXTURE), (".ass", ASS_FIXTURE)])
def test_real_embedded_text_tracks_use_cache_and_preserve_source(tmp_path, monkeypatch, suffix, source):
    video = tmp_path / "video.mkv"
    _make_video_with_subtitles(video, source, disposition=split.DISP_DEFAULT, language="kor", suffix=suffix)
    root = tmp_path / "analysis"
    entries = split.extract_subtitles(video, root)
    save_state(root, entries)
    before = {p: p.read_bytes() for p in [video, root / "state.json", Path(entries[0]["path"])]}

    def no_decode(*args):
        pytest.fail("已有字幕副本，不应再次解码")

    monkeypatch.setattr(split, "_decode_cues", no_decode)
    tracks, warnings = report.load(root, video)
    assert warnings == [] and len(tracks) == 1
    assert tracks[0]["language"] == "kor"
    assert tracks[0]["vtt"].startswith("WEBVTT\n")
    assert "00:00:00.500 --> 00:00:01.500" in tracks[0]["vtt"]
    assert tracks[0]["vtt"].count(" --> ") == 3
    if suffix == ".ass":
        assert "{\\" not in tracks[0]["vtt"] and "m 0 0 l" not in tracks[0]["vtt"]
        assert "List&lt;T&gt;" in tracks[0]["vtt"]
    assert all(p.read_bytes() == data for p, data in before.items())


def test_report_can_decode_forced_text_without_changing_transcription_policy(tmp_path):
    video = tmp_path / "video.mkv"
    _make_video_with_subtitles(video, SRT_FIXTURE, disposition=split.DISP_FORCED)
    root = tmp_path / "analysis"
    root.mkdir()
    entries = split.extract_subtitles(video, root)
    assert entries[0]["skipped"].startswith("强制字幕")
    save_state(root, entries)
    before = (root / "state.json").read_bytes()
    tracks, warnings = report.load(root, video)
    assert warnings == [] and len(tracks) == 1
    assert "强制字幕" in tracks[0]["label"]
    assert not (root / "subs").exists()
    assert (root / "state.json").read_bytes() == before


def test_fallback_decodes_ass_without_creating_analysis_files(tmp_path):
    video = tmp_path / "video.mkv"
    _make_video_with_subtitles(video, ASS_FIXTURE, disposition=0, suffix=".ass")
    root = tmp_path / "analysis"
    tracks, warnings = report.load(root, video)
    assert len(tracks) == 1 and not warnings
    assert tracks[0]["vtt"].count(" --> ") == 3
    assert "m 0 0 l" not in tracks[0]["vtt"]
    assert not root.exists()


@pytest.mark.parametrize("use_cache", [False, True])
def test_ass_mixed_drawing_keeps_real_dialogue_in_report_and_transcript(tmp_path, use_cache):
    video = tmp_path / "mixed.mkv"
    source = ASS_FIXTURE.replace(r"{\p1}m 0 0 l 100 0 100 100{\p0}",
                                 r"前文{\p1}m 0 0 l 100 0 100 100{\p0}后文,代码{return x;}")
    assert source != ASS_FIXTURE
    _make_video_with_subtitles(video, source, disposition=split.DISP_DEFAULT, suffix=".ass")
    root = tmp_path / "analysis"
    if use_cache:
        entries = split.extract_subtitles(video, root)
        save_state(root, entries)
        text = Path(entries[0]["path"]).read_text(encoding="utf-8")
        assert "前文后文,代码{return x;}" in text and "m 0 0 l" not in text
    before = {path: path.read_bytes() for path in tmp_path.rglob("*") if path.is_file()}
    tracks, warnings = report.load(root, video)
    assert not warnings and len(tracks) == 1
    assert tracks[0]["vtt"].count(" --> ") == 4
    assert "前文后文,代码{return x;}" in tracks[0]["vtt"]
    assert "m 0 0 l" not in tracks[0]["vtt"]
    assert all(path.read_bytes() == content for path, content in before.items())
    assert {path for path in tmp_path.rglob("*") if path.is_file()} == set(before)


def test_missing_source_multiple_tracks_and_bad_cache_do_not_block_report(tmp_path):
    entries = [{"track": 2, "language": "eng"}, {"track": 3, "language": "zho", "title": "中文"},
               {"track": 4, "skipped": "位图字幕（hdmv_pgs_subtitle）"}, {"track": 5}]
    save_state(tmp_path, entries)
    (tmp_path / "subs").mkdir()
    for index in (2, 3):
        (tmp_path / f"subs/track{index}.srt").write_text(SRT_FIXTURE, encoding="utf-8")
    (tmp_path / "subs/track5.srt").write_text("broken", encoding="utf-8")
    tracks, warnings = report.load(tmp_path, tmp_path / "missing.mp4")
    assert [t["id"] for t in tracks] == [2, 3]
    assert "中文" in tracks[1]["label"]
    assert warnings == []


def test_bitmap_tracks_are_never_decoded(tmp_path, monkeypatch):
    video = tmp_path / "video.mkv"
    video.touch()
    stream = SimpleNamespace(index=1, disposition=0, metadata={},
                             codec_context=SimpleNamespace(name="hdmv_pgs_subtitle",
                                 codec=SimpleNamespace(text_sub=False)))
    from contextlib import nullcontext
    monkeypatch.setattr(report.av, "open", lambda *a, **kw: nullcontext(
        SimpleNamespace(streams=SimpleNamespace(subtitles=[stream]), start_time=0)))
    monkeypatch.setattr(split, "_decode_cues", lambda *a: pytest.fail("不能解码图片字幕"))
    assert report.load(tmp_path, video) == ([], [])


def test_vtt_offsets_milliseconds_and_literal_text():
    result = report.to_vtt([
        {"start": 10.1234, "end": 11.4567, "text": 'a < b & List<T> --> </script>'},
        {"start": 9, "end": 10.1, "text": "开头"},
        {"start": 1, "end": 2, "text": "已经过去"},
        {"start": 20, "end": 20, "text": "空时长"},
    ], offset=10)
    assert "00:00:00.123 --> 00:00:01.457" in result
    assert "00:00:00.000 --> 00:00:00.100" in result
    assert "a &lt; b &amp; List&lt;T&gt; --&gt; &lt;/script&gt;" in result
    assert "已经过去" not in result and "空时长" not in result


def test_no_source_or_subtitles(tmp_path):
    assert report.load(tmp_path, tmp_path / "missing.mp4") == ([], [])


def test_cached_track_uses_saved_container_origin(tmp_path):
    save_state(tmp_path, [{"track": 1, "timeline_start": 10}])
    (tmp_path / "subs").mkdir()
    (tmp_path / "subs/track1.srt").write_text(
        "1\n00:00:10,125 --> 00:00:12,250\n开始\n", encoding="utf-8")
    tracks, warnings = report.load(tmp_path, tmp_path / "missing.mp4")
    assert "00:00:00.125 --> 00:00:02.250" in tracks[0]["vtt"]
    assert warnings == []


def test_track_decode_failure_is_nonfatal(tmp_path, monkeypatch):
    video = tmp_path / "video.mkv"
    _make_video_with_subtitles(video, SRT_FIXTURE, disposition=0)

    def fail(*args):
        raise ValueError("损坏字幕")

    monkeypatch.setattr(split, "_decode_cues", fail)
    tracks, warnings = report.load(tmp_path, video)
    assert tracks == [] and "损坏字幕" in warnings[0]


def test_ignored_subtitles_are_not_loaded_for_the_player(tmp_path, monkeypatch):
    root = tmp_path / "analysis"
    root.mkdir()
    (root / "state.json").write_text('{"subtitles_disabled": true}', encoding="utf-8")
    video = tmp_path / "video.mkv"
    video.touch()
    def forbidden(*args, **kwargs):
        raise AssertionError("忽略字幕时不应读取视频字幕轨")
    monkeypatch.setattr(report.av, "open", forbidden)
    assert report.load(root, video) == ([], [])
