"""转录重写后须使 frames 失效，强制重建 metadata/context 中复制的对白；仅复用转录不能使 frames 失效，否则无法幂等续跑。"""
import json
from pathlib import Path

import pytest
from analysis_video import cli, manifest
from analysis_video.errors import EXIT_ORDER, CliError


def _analysis_with_frames(tmp_path: Path, monkeypatch) -> tuple[Path, Path]:
    """构造三个阶段均完成且无音轨的目录，只验证转录是否重写，不触发真实 STT 或字幕解析。"""
    video = tmp_path / "lecture.mkv"
    video.write_bytes(b"video")
    out_dir = tmp_path / "lecture.mkv.analysis"

    state = manifest.load_state(out_dir)
    manifest.check_source(state, video)
    state["source"]["subtitle"] = None   # 记录此前没有字幕。
    manifest.mark_done(state, "split", {"has_audio": False,
                                        "video": str(out_dir / "video.mkv"),
                                        "subtitles": []})
    manifest.mark_done(state, "transcribe", {
        "transcript": str(out_dir / "transcript.json"),
        "backend": "none", "device": "none", "model": "none", "model_size": None,
        "n_segments": 0, "n_words": 0, "source_kind": "none", "source_path": None,
        "language": None, "target_language": None, "language_mismatch": False})
    manifest.mark_done(state, "frames", {"runs": ["full"],
                                         "index": str(out_dir / "context.md")})
    manifest.save_state(out_dir, state)
    monkeypatch.setattr(cli.media, "get_duration", lambda _v: 60.0)
    return video, out_dir


def _transcribe(video: Path, out_dir: Path, **kwargs) -> dict:
    return cli.run_transcribe(video, out_dir, None, None, None, **kwargs)


def test_rewriting_the_transcript_reopens_frames(tmp_path, monkeypatch):
    video, out_dir = _analysis_with_frames(tmp_path, monkeypatch)

    result = _transcribe(video, out_dir, force=True)

    assert result["skipped"] is False
    assert not manifest.is_done(manifest.load_state(out_dir), "frames"), \
        "旧对白产物不能仍标记完成，否则无法发现不一致"


def test_the_reopened_frames_stage_tells_the_caller_to_rerun_it(tmp_path, monkeypatch):
    """失效后 frame --at 应提示阶段顺序，不能读取旧 metadata。"""
    video, out_dir = _analysis_with_frames(tmp_path, monkeypatch)
    _transcribe(video, out_dir, force=True)

    with pytest.raises(CliError) as e:
        cli.run_frame_at(video, out_dir, 10.0, "检查")

    assert e.value.code == EXIT_ORDER and e.value.kind == "stage-order"
    assert "frames" in e.value.hint


def test_reusing_the_transcript_leaves_frames_alone(tmp_path, monkeypatch):
    """无 force 重跑是续接，不能清除已完成 frames。"""
    video, out_dir = _analysis_with_frames(tmp_path, monkeypatch)

    result = _transcribe(video, out_dir)

    assert result["skipped"] is True
    assert manifest.is_done(manifest.load_state(out_dir), "frames")


def test_a_changed_subtitle_also_reopens_frames(tmp_path, monkeypatch):
    """字幕变化自动重转录也须使 frames 失效，不只处理 force。"""
    video, out_dir = _analysis_with_frames(tmp_path, monkeypatch)
    # 六句覆盖 60 秒，满足字幕采纳下限。
    srt = tmp_path / "lecture.srt"
    srt.write_text("\n".join(
        f"{i + 1}\n00:00:{i * 10:02d},000 --> 00:00:{i * 10 + 9:02d},000\n{i + 1}\ubc88\uc9f8 \ubb38\uc7a5\n"
        for i in range(6)), encoding="utf-8")

    result = _transcribe(video, out_dir)

    assert result["skipped"] is False and result["source_kind"] == "sidecar"
    assert not manifest.is_done(manifest.load_state(out_dir), "frames")
    notes = json.loads((out_dir / "transcript.json").read_text(encoding="utf-8"))
    assert any("字幕发生变化" in n for n in notes["source"]["notes"])
