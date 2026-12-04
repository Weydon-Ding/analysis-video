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
    assert stage["source_kind"] == ("sidecar" if has_subtitles else "none")
    root = Path(result["out_dir"])
    transcript = json.loads((root / "transcript.json").read_text(encoding="utf-8"))
    assert bool(transcript["segments"]) is has_subtitles
    unit = root / "runs/full"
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
    assert json.loads(capsys.readouterr().out)["runs"]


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
    root = Path(f"{video}.analysis")
    for subtitle_state in ("absent", "added", "ignored", "restored"):
        if subtitle_state == "added":
            video.with_suffix(".srt").write_text(SRT, encoding="utf-8")
        args = ["analyze", str(video)]
        if subtitle_state == "ignored":
            args.append("--no-subtitles")
        assert cli.main(args) == 0
        json.loads(capsys.readouterr().out)
        transcript = json.loads((root / "transcript.json").read_text(encoding="utf-8"))
        expected = subtitle_state in ("added", "restored")
        assert bool(transcript["segments"]) is expected
        assert ("讲解 1" in (root / "runs/full/context.md").read_text(encoding="utf-8")) is expected
        assert (root / "runs/full/report.html").is_file()
