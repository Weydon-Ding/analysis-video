import json
import shutil
import subprocess
from pathlib import Path

import pytest

from analysis_video import cli, manifest, report_chapters, subtitles, writeback
from analysis_video.errors import CliError


@pytest.fixture
def media(tmp_path):
    ffmpeg, ffprobe = shutil.which("ffmpeg"), shutil.which("ffprobe")
    if not ffmpeg or not ffprobe:
        pytest.skip("ffmpeg and ffprobe are required")
    video = tmp_path / "lecture.mp4"
    chapter = tmp_path / "chapter.txt"
    chapter.write_text(";FFMETADATA1\n[CHAPTER]\nTIMEBASE=1/1000\nSTART=0\nEND=41000\ntitle=Author\n",
                       encoding="utf-8")
    old = tmp_path / "french.srt"
    old.write_text("1\n00:00:00,200 --> 00:00:01,000\nBonjour\n", encoding="utf-8")
    transcript = tmp_path / "asr.srt"
    transcript.write_text("1\n00:00:00,300 --> 00:00:01,100\n你好\n", encoding="utf-8")
    demo = Path(__file__).resolve().parents[3] / "docs/media/demo-pipeline.mp4"
    subprocess.run([ffmpeg, "-v", "error", "-i", str(demo), "-i", str(old),
                    "-f", "ffmetadata", "-i", str(chapter), "-map", "0:v", "-map", "0:a",
                    "-map", "1:s", "-map_chapters", "2", "-c", "copy",
                    "-c:s", "mov_text", "-metadata:s:s:0", "language=fra", "-metadata", "title=Original",
                    str(video)], check=True, capture_output=True)
    return video, transcript, (ffmpeg, ffprobe)


def test_analyze_embeds_transcript_and_segments_without_replacing_existing_tracks(media, capsys):
    video, transcript, (_, ffprobe) = media
    command = ["analyze", str(video), "--write-back", "--subtitle-language", "zho"]
    assert cli.main([*command, "--transcript", str(transcript)]) == 0
    output = json.loads(capsys.readouterr().out)
    assert output["stages"][-1]["status"] == "written"
    assert transcript.is_file()
    out = Path(output["out_dir"])
    metadata = manifest.load_metadata(out)
    assert metadata["subtitle_source"]["kind"] == "embedded"
    assert metadata["transcript"]["segments"][0]["text"] == "你好"
    probe = writeback._probe(ffprobe, video)
    assert [s["tags"]["language"] for s in probe["streams"] if s["codec_type"] == "subtitle"] == ["fra", "zho"]
    assert probe["format"]["tags"]["title"] == "Original"
    assert report_chapters.load(out, video, 41.0, [0.0, 41.0])[0][0]["title"] == "Author"
    moved = video.parent / "moved.mp4"
    shutil.copyfile(video, moved)
    assert report_chapters.analysis_segments(moved, 41.0)

    before = video.read_bytes()
    assert cli.main([*command, "--transcript", str(transcript)]) == 0
    repeated = json.loads(capsys.readouterr().out)["stages"][-1]
    assert repeated["status"] == "unchanged" and repeated["reused_subtitle_track"] is not None
    assert video.read_bytes() == before


def test_analyze_writes_segments_by_default_without_creating_subtitle_track(media, capsys):
    video, _, (_, ffprobe) = media
    assert cli.main(["analyze", str(video)]) == 0
    output = json.loads(capsys.readouterr().out)
    assert output["stages"][-1]["status"] == "written"
    probe = writeback._probe(ffprobe, video)
    assert [s["tags"]["language"] for s in probe["streams"] if s["codec_type"] == "subtitle"] == ["fra"]
    assert writeback.read_segments(video)["segments"]


def test_failed_verification_keeps_source_byte_identical(media, monkeypatch):
    video, transcript, tools = media
    before = video.read_bytes()
    read, _ = subtitles.result_from_file(transcript, kind="explicit")

    def reject(*_args):
        raise ValueError("verification rejected")

    monkeypatch.setattr(writeback, "_verify", reject)
    with pytest.raises(CliError, match="verification rejected"):
        writeback.rewrite(video, tools, [[0, 3]], read, "zho")
    assert video.read_bytes() == before
    assert not list(video.parent.glob(".analysis-video-*"))


def test_unknown_language_blocks_insertion_but_forced_subtitle_does_not():
    original = {"language": None, "forced": False, "path": "track2.srt", "skipped": None, "track": 2}
    with pytest.raises(CliError, match="未标语言"):
        writeback.choose_track([original], "zho", adding=True)
    assert writeback.choose_track([{**original, "forced": True}], "zho", adding=True) is None


def test_mkv_writeback_preserves_media_and_reads_segments(tmp_path, monkeypatch):
    tools = [shutil.which(name) for name in ("mkvmerge", "ffprobe", "mkvextract", "mkvpropedit")]
    if not all(tools):
        pytest.skip("MKVToolNix and ffprobe are required")
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        pytest.skip("ffmpeg is required")
    source = Path(__file__).resolve().parents[3] / "docs/media/demo-pipeline.mp4"
    video = tmp_path / "lecture.mkv"
    subprocess.run([ffmpeg, "-v", "error", "-i", str(source), "-map", "0", "-c", "copy", str(video)],
                   check=True, capture_output=True)
    transcript = tmp_path / "transcript.srt"
    transcript.write_text("1\n00:00:00,000 --> 00:00:00,500\n你好\n", encoding="utf-8")
    read, _ = subtitles.result_from_file(transcript, kind="explicit")

    result = writeback.rewrite(video, tuple(tools), [[0, 1]], read, "zho")

    assert result["status"] == "written"
    assert writeback.read_segments(video)["segments"][0]["title"] == "分段 1"
    probe = writeback._mkv_json(tools[0], video)
    assert any(track["type"] == "subtitles"
               and writeback._language(track["properties"].get("language")) == "zho"
               for track in probe["tracks"])
    assert writeback.rewrite(video, tuple(tools), [[0, 1]], read, "zho")["status"] == "unchanged"
