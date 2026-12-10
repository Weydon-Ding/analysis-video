"""有无字幕均可完成视频分析，AV 不启动语音识别工具。"""
import json
from pathlib import Path

import av
import numpy as np
import pytest

from analysis_video import cli, manifest
from analysis_video.errors import CliError

SRT = "\n".join(f"{i + 1}\n00:00:0{i},200 --> 00:00:0{i + 1},200\n讲解 {i + 1}\n"
                for i in range(5))


def _write_video(path: Path, seconds: float = 6.0, fps: int = 10) -> None:
    """短视频包含静音音轨，验证有音轨也不触发语音识别；不用有声素材，避免测试播放噪音。"""
    with av.open(str(path), "w") as out:
        vs = out.add_stream("libx264", rate=fps)
        vs.width, vs.height, vs.pix_fmt = 320, 180, "yuv420p"
        audio = out.add_stream("aac", rate=48000)
        audio.layout = "mono"

        for i in range(int(seconds * fps)):
            arr = np.full((180, 320, 3), 235, dtype=np.uint8)
            slide = i // (fps * 2)          # 每两秒切换画面。
            arr[30:120, 20 + slide * 70:100 + slide * 70] = 40
            frame = av.VideoFrame.from_ndarray(arr, format="rgb24")
            frame.pts = i
            for packet in vs.encode(frame):
                out.mux(packet)

        pcm = np.zeros(int(seconds * 48000), dtype=np.float32)
        resampler = av.AudioResampler(format="fltp", layout="mono", rate=48000)
        af = av.AudioFrame.from_ndarray(pcm.reshape(1, -1), format="flt", layout="mono")
        af.sample_rate = 48000
        for resampled in resampler.resample(af):
            for packet in audio.encode(resampled):
                out.mux(packet)
        for packet in audio.encode(None):
            out.mux(packet)
        for packet in vs.encode(None):
            out.mux(packet)



def test_doctor_only_reports_video_analysis_capabilities(capsys):
    assert cli.main(["doctor"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert "capabilities" not in result
    assert set(result["modules"]) == {"required"}
    assert result["ok"]


def test_doctor_still_reports_required_library_missing(monkeypatch, capsys):
    real = cli.find_spec
    monkeypatch.setattr(cli, "find_spec", lambda mod: None if mod == "av" else real(mod))
    assert cli.main(["doctor"]) == 4
    assert json.loads(capsys.readouterr().out)["error"]["kind"] == "core-deps-missing"


@pytest.mark.parametrize("has_subtitles", [False, True])
def test_analysis_with_or_without_subtitles(tmp_path, capsys, has_subtitles):
    video = tmp_path / "lecture.mp4"
    _write_video(video)
    if has_subtitles:
        video.with_suffix(".srt").write_text(SRT, encoding="utf-8")
    assert cli.main(["analyze", str(video)]) == 0
    result = json.loads(capsys.readouterr().out)
    stage = result["stages"][1]
    assert stage["stage"] == "subtitles"
    assert stage["subtitle_source"]["kind"] == ("sidecar" if has_subtitles else "none")
    root = Path(result["out_dir"])
    assert not (root / "transcript.json").exists()
    assert cli.main(["subtitles", str(root), "--segments"]) == 0
    transcript = json.loads(capsys.readouterr().out)
    assert bool(transcript["segments"]) is has_subtitles
    assert not (root / "runs").exists()
    unit = root
    assert ("讲解 1" in (unit / "context.md").read_text(encoding="utf-8")) is has_subtitles
    assert (unit / "report.html").is_file()
    assert json.loads((unit / "frames.json").read_text(encoding="utf-8"))
    assert result["next"]["do"] == "read"
    assert manifest.is_done(manifest.load_state(root), "frames")


def test_frames_can_follow_split_without_subtitles_command(tmp_path, capsys):
    video = tmp_path / "lecture.mp4"
    _write_video(video)
    assert cli.main(["split", str(video)]) == 0
    capsys.readouterr()
    assert cli.main(["frames", str(video)]) == 0
    assert json.loads(capsys.readouterr().out)["context"]


@pytest.mark.parametrize("command", ["analyze", "subtitles"])
@pytest.mark.parametrize("flag,value", [("--model", "tiny"), ("--language", "en"),
    ("--stt-backend", "mlx"), ("--asr-url", "http://localhost"), ("--asr-timeout", "30")])
def test_speech_options_are_removed(command, flag, value):
    with pytest.raises(CliError):
        cli.build_parser().parse_args([command, "video.mp4", flag, value])


def test_transcribe_command_is_removed():
    with pytest.raises(CliError):
        cli.build_parser().parse_args(["transcribe", "video.mp4"])


def test_adding_then_ignoring_then_restoring_subtitles(tmp_path, capsys, monkeypatch):
    # 旧语音配置即使无效也不影响视频分析。
    monkeypatch.setenv("ANALYSIS_VIDEO_VC_COMMAND", "invalid")
    monkeypatch.setenv("ANALYSIS_VIDEO_STT", "invalid")
    video = tmp_path / "lecture.mp4"
    _write_video(video)
    root = video.with_suffix(".analysis")
    for subtitle_state in ("absent", "added", "ignored", "restored"):
        if subtitle_state == "added":
            video.with_suffix(".srt").write_text(SRT, encoding="utf-8")
        args = ["analyze", str(video)]
        if subtitle_state == "ignored":
            args.append("--no-subtitles")
        assert cli.main(args) == 0
        json.loads(capsys.readouterr().out)
        assert cli.main(["subtitles", str(root), "--segments"]) == 0
        transcript = json.loads(capsys.readouterr().out)
        expected = subtitle_state in ("added", "restored")
        assert bool(transcript["segments"]) is expected
        assert ("讲解 1" in (root / "context.md").read_text(encoding="utf-8")) is expected
        assert (root / "report.html").is_file()


def test_report_rejects_changed_or_missing_subtitle(tmp_path, capsys):
    video = tmp_path / "lecture.mp4"
    _write_video(video)
    subtitle = video.with_suffix(".srt")
    subtitle.write_text(SRT, encoding="utf-8")
    assert cli.main(["analyze", str(video)]) == 0
    root = Path(json.loads(capsys.readouterr().out)["out_dir"])
    unit = root
    metadata = json.loads((unit / "metadata.json").read_text(encoding="utf-8"))
    assert {"transcript", "params", "rejected"}.isdisjoint(metadata)
    assert all(set(frame) == {"time", "image", "screen"} for frame in metadata["frames"])
    state = manifest.load_state(root)
    assert set(state["stages"]["subtitles"]["outputs"]) == {"subtitle_source"}
    assert not state["stages"]["frames"]["outputs"]
    assert all("dialogue" not in frame for frame in metadata["frames"])
    records = json.loads((unit / "frames.json").read_text(encoding="utf-8"))["records"]
    assert all("dialogue" not in frame for frame in records)
    html = unit / "report.html"
    before = html.read_bytes()
    updated = SRT.replace("讲解", "旁白")
    subtitle.write_text(updated, encoding="utf-8")
    assert len(updated.encode()) == len(SRT.encode())
    assert cli.main(["report", str(root)]) == 2
    assert json.loads(capsys.readouterr().out)["error"]["kind"] == "subtitle-source-changed"
    assert html.read_bytes() == before
    assert cli.main(["analyze", str(video)]) == 0
    capsys.readouterr()
    assert "旁白 1" in (unit / "context.md").read_text(encoding="utf-8")
    subtitle.unlink()
    assert cli.main(["report", str(root)]) == 2
    assert json.loads(capsys.readouterr().out)["error"]["kind"] == "subtitle-source-changed"


@pytest.mark.parametrize("command,flag,value", [
    ("analyze", "--range", "0-1"), ("frames", "--range", "0-1"),
    ("frame", "--run", "full"), ("report", "--run", "full"), ("review", "--run", "full"),
])
def test_removed_interval_options_are_rejected(command, flag, value):
    extra = ["--at", "1", "--reason", "检查"] if command == "frame" else []
    with pytest.raises(CliError, match="unrecognized arguments"):
        cli.build_parser().parse_args([command, "video.mp4", *extra, flag, value])


def test_rebuilding_full_frames_preserves_review_and_requested(tmp_path, capsys):
    video = tmp_path / "lecture.mp4"
    _write_video(video)
    root = tmp_path / "analysis"
    assert cli.main(["analyze", str(video), "--out", str(root)]) == 0
    capsys.readouterr()
    assert cli.main(["frame", str(root), "--at", "1", "--reason", "检查"]) == 0
    request = json.loads(capsys.readouterr().out)
    image = root / request["image"]
    image_bytes = image.read_bytes()
    review = root / "review.md"
    review.write_text("保留已有分析", encoding="utf-8")
    stale_frame = root / "frames" / "old.jpg"
    stale_frame.write_bytes(b"old")
    assert cli.main(["frames", str(root)]) == 0
    assert not stale_frame.exists()
    assert review.read_text(encoding="utf-8") == "保留已有分析"
    assert image.read_bytes() == image_bytes
    metadata = json.loads((root / "metadata.json").read_text(encoding="utf-8"))
    assert metadata["requested"][0]["image"] == request["image"]
    assert (root / "report.html").is_file()
