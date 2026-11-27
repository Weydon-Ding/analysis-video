"""只有用户显式 --model 时才报告模型复用差异；默认模型升级不能触发无意义重转录建议。"""
from pathlib import Path

import pytest
from analysis_video import cli, manifest
from analysis_video.stt.base import DEFAULT_MODEL, build_result, build_source


def _done_analysis(tmp_path: Path, monkeypatch, *, model_size: str | None,
                   source_kind: str, language: str | None = None) -> tuple[Path, Path]:
    """构造已转录目录，重开仅走复用路径。"""
    video = tmp_path / "lecture.mkv"
    video.write_bytes(b"video")
    out_dir = tmp_path / "lecture.mkv.analysis"

    state = manifest.load_state(out_dir)
    manifest.check_source(state, video)
    # 记录旧转录没有字幕，与当前搜索结果一致，避免字幕变化干扰模型提示测试。
    state["source"]["subtitle"] = None
    manifest.mark_done(state, "split", {"has_audio": True,
                                        "video": str(out_dir / "video.mkv"),
                                        "subtitles": []})
    manifest.mark_done(state, "transcribe", {
        "transcript": str(out_dir / "transcript.json"),
        "backend": "mlx", "device": "metal", "model": model_size or "srt",
        "model_size": model_size, "n_segments": 1, "n_words": 3,
        "source_kind": source_kind,
        "source_path": None if source_kind == "whisper" else str(tmp_path / "a.srt"),
        "language": language, "target_language": None, "language_mismatch": False,
    })
    manifest.save_state(out_dir, state)
    monkeypatch.setattr(cli.media, "get_duration", lambda _v: 60.0)
    return video, out_dir


def _transcribe(video: Path, out_dir: Path, *flags: str) -> dict:
    """必须经过参数解析器运行，才能捕获默认值引起的回归。"""
    args = cli.build_parser().parse_args(["transcribe", str(video), *flags])
    return cli.run_transcribe(video, out_dir, args.model, args.stt_backend,
                              args.language, force=args.force,
                              transcript=args.transcript,
                              no_subtitles=args.no_subtitles,
                              sub_lang=args.sub_lang)


# 复用提示的触发条件。
def test_reopening_without_the_flag_says_nothing_about_the_model(tmp_path, monkeypatch):
    """旧 tiny 转录无选项重开应保持安静。"""
    video, out_dir = _done_analysis(tmp_path, monkeypatch,
                                    model_size="tiny", source_kind="whisper")

    result = _transcribe(video, out_dir)

    assert result["skipped"] is True
    assert "note" not in result, \
        "不能将默认模型变化误认为用户请求，诱发无意义重转录"


def test_asking_for_another_model_still_says_so(tmp_path, monkeypatch):
    """显式请求模型与已存模型不同仍须提示。"""
    video, out_dir = _done_analysis(tmp_path, monkeypatch,
                                    model_size="tiny", source_kind="whisper")

    result = _transcribe(video, out_dir, "--model", "medium")

    assert "tiny" in result["note"] and "--force" in result["note"]


def test_asking_for_the_model_on_disk_says_nothing(tmp_path, monkeypatch):
    video, out_dir = _done_analysis(tmp_path, monkeypatch,
                                    model_size="tiny", source_kind="whisper")

    assert "note" not in _transcribe(video, out_dir, "--model", "tiny")


def test_subtitle_source_explains_the_flag_only_when_it_was_given(tmp_path, monkeypatch):
    """字幕转录无模型大小，仅向显式指定模型的用户说明。"""
    video, out_dir = _done_analysis(tmp_path, monkeypatch,
                                    model_size=None, source_kind="sidecar")

    assert "note" not in _transcribe(video, out_dir)

    note = _transcribe(video, out_dir, "--model", DEFAULT_MODEL)["note"]
    assert "sidecar" in note and DEFAULT_MODEL in note


# 无请求时实际选用的模型。
def test_a_fresh_run_transcribes_with_the_default_model(tmp_path, monkeypatch):
    """None 只用于复用判定；调用 Whisper 前必须确定为默认模型。"""
    video = tmp_path / "lecture.mkv"
    video.write_bytes(b"video")
    out_dir = tmp_path / "lecture.mkv.analysis"
    state = manifest.load_state(out_dir)
    manifest.check_source(state, video)
    manifest.mark_done(state, "split", {"has_audio": True,
                                        "video": str(out_dir / "video.mkv"),
                                        "subtitles": []})
    manifest.save_state(out_dir, state)
    monkeypatch.setattr(cli.media, "get_duration", lambda _v: 60.0)
    monkeypatch.setattr(cli.stt, "resolve_backend",
                        lambda _b, notes=None: "mlx")

    asked = {}

    def fake_transcribe(media_path, model_size=None, backend=None, language=None):
        asked["model_size"] = model_size
        asked["media_path"] = media_path
        return build_result("\ub300\uc0ac", [], [], backend="mlx", device="metal",
                            model=model_size, source=build_source("whisper"))

    monkeypatch.setattr(cli.stt, "transcribe_audio", fake_transcribe)

    result = _transcribe(video, out_dir)

    assert asked["model_size"] == DEFAULT_MODEL
    assert result["model_size"] == DEFAULT_MODEL
    # 后端接收带音轨的原视频，不是无声 video.mkv，也不再生成中间 WAV。
    assert asked["media_path"] == video
    assert asked["media_path"] != out_dir / "video.mkv"


# 参数解析器。
@pytest.mark.parametrize("command", ["analyze", "transcribe"])
def test_the_model_is_unrequested_until_the_flag_is_given(command):
    """analyze 与 transcribe 都须保留 --model 未指定状态，避免任一路径出现虚假提示。"""
    parser = cli.build_parser()

    assert parser.parse_args([command, "v.mkv"]).model is None
    assert parser.parse_args([command, "v.mkv", "--model", "tiny"]).model == "tiny"
