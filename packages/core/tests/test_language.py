"""测试字幕与音频语言参数分离、系统语言确定性、ko/kor 等价及语言不匹配报告；核心不翻译原文。"""
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from analysis_video import cli, manifest
from analysis_video.stt import lang
from analysis_video.stt import subtitles as sub
from analysis_video.stt.base import build_result, build_source, mark_target_language

LOCALE_VARS = ("LC_ALL", "LC_MESSAGES", "LANG", "LANGUAGE")


@pytest.fixture(autouse=True)
def _no_ambient_locale(monkeypatch):
    """默认清除系统语言，避免测试结果依赖运行机器。"""
    for var in LOCALE_VARS:
        monkeypatch.delenv(var, raising=False)


# 系统语言解析。
@pytest.mark.parametrize("env, expected", [
    ({"LANG": "ko_KR.UTF-8"}, "ko"),
    ({"LANG": "en_US.UTF-8"}, "en"),
    ({"LANG": "ko_KR"}, "ko"),
    ({"LANG": "ko"}, "ko"),
    # C/POSIX 表示不假定语言。
    ({"LANG": "C"}, None),
    ({"LANG": "C.UTF-8"}, None),
    ({"LANG": "POSIX"}, None),
    ({"LANG": ""}, None),
    ({}, None),
    # LANGUAGE 为优先语言列表，取第一项。
    ({"LANGUAGE": "ko:en"}, "ko"),
    ({"LANG": "de_DE@euro"}, "de"),
])
def test_locale_is_parsed_down_to_the_language(env, expected):
    assert lang.from_locale(env) == expected


def test_the_first_set_variable_decides():
    """遵循 POSIX 优先级，LC_ALL=C 时不再读取低优先级 LANG。"""
    assert lang.from_locale({"LC_ALL": "en_US.UTF-8", "LANG": "ko_KR.UTF-8"}) == "en"
    assert lang.from_locale({"LC_ALL": "C", "LANG": "ko_KR.UTF-8"}) is None
    assert lang.from_locale({"LC_MESSAGES": "ja_JP.UTF-8", "LANG": "ko_KR"}) == "ja"


def test_the_environment_is_the_source_and_it_is_injectable(monkeypatch):
    """无显式环境参数时读取 os.environ，支持 monkeypatch 且不依赖 setlocale 状态。"""
    monkeypatch.setenv("LANG", "ko_KR.UTF-8")
    assert lang.from_locale() == lang.from_locale() == "ko"


# ─── ko ↔ kor ────────────────────────────────────────────────────────────
@pytest.mark.parametrize("a, b", [
    ("ko", "ko"), ("KO", "ko"), ("ko", "ko-KR"), ("ko_KR", "ko"),
    ("kor", "ko"), ("ko", "kor"), ("kor", "ko-KR"), ("deu", "de"),
    ("zh-Hans", "zh-Hant"),
])
def test_the_same_language_matches_across_standards(a, b):
    assert lang.matches(a, b)


@pytest.mark.parametrize("a, b", [
    ("ko", "en"), ("kor", "eng"), ("ko", None), (None, "ko"), (None, None),
    # 前缀规则不覆盖所有三字母别名；局限只影响排序，不淘汰候选。
    ("de", "ger"), ("zh", "chi"),
])
def test_what_the_prefix_rule_cannot_do(a, b):
    assert not lang.matches(a, b)


def test_normalize_only_touches_the_form():
    """只规范大小写与分隔符，保留来源声明的代码标准。"""
    assert lang.normalize("KO_kr") == "ko-kr"
    assert lang.normalize("kor") == "kor"      # 不改写为 ko。
    assert lang.normalize("") is None and lang.normalize(None) is None


def test_a_three_letter_sidecar_wins_for_a_two_letter_request(tmp_path):
    """旁挂 ko 与容器 kor 应识别为相同语言，避免误选其他语言。"""
    video = tmp_path / "lecture.mp4"
    video.write_text("v", encoding="utf-8")
    for name in ("lecture.en.srt", "lecture.kor.srt"):
        (tmp_path / name).write_text("x", encoding="utf-8")

    ranked = sub.rank(sub.sidecar_candidates(video), "ko")

    assert ranked[0].path.name == "lecture.kor.srt"
    assert "lecture.kor.srt" in sub.choice_notes(ranked[0], ranked, "ko")[0]


def test_a_mismatch_only_costs_a_rank(tmp_path):
    """没有目标语言匹配时仍保留其他语言字幕，并单独报告不匹配。"""
    video = tmp_path / "lecture.mp4"
    video.write_text("v", encoding="utf-8")
    (tmp_path / "lecture.ko.srt").write_text("x", encoding="utf-8")

    ranked = sub.rank(sub.sidecar_candidates(video), "ja")

    assert [c.path.name for c in ranked] == ["lecture.ko.srt"]


# Whisper 检测语言。
def test_the_mlx_backend_records_the_detected_language(monkeypatch):
    mlx_whisper = pytest.importorskip("mlx_whisper")
    from analysis_video.stt import backend_mlx

    monkeypatch.setattr(mlx_whisper, "transcribe", lambda *a, **k: {
        "text": "hello", "language": "en",
        "segments": [{"start": 0.0, "end": 1.0, "text": "hello", "words": []}]})

    result = backend_mlx.transcribe(audio=None, model_size="tiny")

    assert result["source"]["language"] == "en"


def test_the_faster_whisper_backend_records_the_detected_language(monkeypatch):
    pytest.importorskip("faster_whisper")
    from analysis_video.stt import backend_fwhisper

    class _Model:
        def __init__(self, *a, **k):
            pass

        def transcribe(self, audio, **kw):
            segment = SimpleNamespace(start=0.0, end=1.0, text=" hello", words=[])
            # 语言检测在生成分段前完成，结果保存在 info。
            return iter([segment]), SimpleNamespace(language="en")

    monkeypatch.setattr("faster_whisper.WhisperModel", _Model)

    result = backend_fwhisper.transcribe(audio=None, model_size="tiny", device="cpu")

    assert result["source"]["language"] == "en"


# 目标语言及不匹配报告。
def _whisper_result(language: str | None) -> dict:
    return build_result("hello", [], [], backend="mlx", device="metal", model="tiny",
                        source=build_source("whisper", language=language))


def test_a_different_language_is_stated_not_translated():
    result = _whisper_result("en")

    assert mark_target_language(result, "ko") is True
    source = result["source"]
    assert (source["language"], source["target_language"]) == ("en", "ko")
    assert any("不执行翻译" in n for n in source["notes"]), source["notes"]


@pytest.mark.parametrize("found, target", [
    ("kor", "ko"),        # 同语言不同代码不算不匹配。
    ("ko", None),         # 未请求语言则没有比较目标。
    (None, "ko"),         # 未知字幕语言不能被认定为不匹配。
])
def test_silence_when_there_is_nothing_to_report(found, target):
    result = _whisper_result(found)

    assert mark_target_language(result, target) is False
    assert result["source"]["notes"] == []
    assert result["source"]["target_language"] == lang.normalize(target)


# CLI 参数传递。
def _srt(n: int = 6) -> str:
    return "\n".join(f"{i + 1}\n00:00:{i * 10:02d},000 --> 00:00:{i * 10 + 9:02d},000\n"
                     f"\ub300\uc0ac {i}\n" for i in range(n))


def _ready(tmp_path: Path, monkeypatch, *, audio: bool = True,
           tracks: list[dict] | None = None) -> tuple[Path, Path]:
    """构造已完成 split 的目录，只执行转录选择阶梯。"""
    video = tmp_path / "lecture.mkv"
    video.write_bytes(b"video")
    out_dir = tmp_path / "lecture.mkv.analysis"
    state = manifest.load_state(out_dir)
    manifest.check_source(state, video)
    manifest.mark_done(state, "split", {
        "has_audio": audio,
        "video": str(out_dir / "video.mkv"), "subtitles": tracks or []})
    manifest.save_state(out_dir, state)
    monkeypatch.setattr(cli.media, "get_duration", lambda _v: 60.0)
    return video, out_dir


def _track(out_dir: Path, index: int, language: str | None, *, default: bool) -> dict:
    """完整模拟 split 的轨道字段，不能省略契约中的必填项。"""
    path = out_dir / "subs" / f"track{index}.srt"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(_srt(), encoding="utf-8")
    return {"track": index, "codec": "subrip", "language": language, "title": None,
            "default": default, "forced": False, "hearing_impaired": False,
            "path": str(path), "format": "srt", "n_cues": 6,
            "skipped": None, "notes": []}


def test_sub_lang_picks_the_subtitle_and_language_does_not(tmp_path, monkeypatch):
    """--language 是语音提示，--sub-lang 控制字幕选择，二者不能混用。"""
    video, out_dir = _ready(tmp_path, monkeypatch)
    for name in ("lecture.ko.srt", "lecture.en.srt"):
        (tmp_path / name).write_text(_srt(), encoding="utf-8")

    result = cli.run_transcribe(video, out_dir, None, None, "en", sub_lang="ko")

    assert result["source_path"] == str(tmp_path / "lecture.ko.srt")
    assert result["language"] == "ko"


def test_the_locale_decides_when_the_flag_is_absent_and_it_is_recorded(
        tmp_path, monkeypatch):
    """产物须记录系统默认语言，便于解释选择。"""
    monkeypatch.setenv("LANG", "en_US.UTF-8")
    video, out_dir = _ready(tmp_path, monkeypatch)
    for name in ("lecture.ko.srt", "lecture.en.srt"):
        (tmp_path / name).write_text(_srt(), encoding="utf-8")

    result = cli.run_transcribe(video, out_dir, None, None, None)

    assert result["source_path"] == str(tmp_path / "lecture.en.srt")
    assert result["target_language"] == "en"
    notes = json.loads((out_dir / "transcript.json").read_text(
        encoding="utf-8"))["source"]["notes"]
    assert any("系统区域设置" in n and "'en'" in n for n in notes), notes


def test_an_embedded_track_is_chosen_by_the_same_language_rule(tmp_path, monkeypatch):
    """内置轨与旁挂使用相同语言规则；--sub-lang ko 可选择 kor，优先于 default 标记。"""
    video, out_dir = _ready(tmp_path, monkeypatch, tracks=[])
    tracks = [_track(out_dir, 0, "eng", default=True),
              _track(out_dir, 1, "kor", default=False)]
    state = manifest.load_state(out_dir)
    state["stages"]["split"]["outputs"]["subtitles"] = tracks
    manifest.save_state(out_dir, state)

    result = cli.run_transcribe(video, out_dir, None, None, None, sub_lang="ko")

    transcript = json.loads((out_dir / "transcript.json").read_text(encoding="utf-8"))
    assert transcript["source"]["track"] == 1
    assert transcript["source"]["language"] == "kor"   # 不改写声明的代码。
    assert result["language_mismatch"] is False        # kor 与 ko 等价。


def test_the_whisper_language_reaches_the_result_and_the_mismatch_is_flagged(
        tmp_path, monkeypatch):
    """语音识别必须记录实际检测语言，不能留空。"""
    video, out_dir = _ready(tmp_path, monkeypatch)
    monkeypatch.setattr(cli.stt, "resolve_backend",
                        lambda _b, notes=None: "mlx")
    monkeypatch.setattr(cli.stt, "transcribe_audio",
                        lambda *a, **k: _whisper_result("en"))

    result = cli.run_transcribe(video, out_dir, None, None, None, sub_lang="ko")

    assert (result["language"], result["target_language"]) == ("en", "ko")
    assert result["language_mismatch"] is True
    transcript = json.loads((out_dir / "transcript.json").read_text(encoding="utf-8"))
    assert any("不执行翻译" in n for n in transcript["source"]["notes"])


def test_reopening_with_another_sub_lang_says_what_you_got(tmp_path, monkeypatch):
    """复用时仅对显式不同语言请求提示；没有请求时不因系统默认变化反复警告。"""
    video, out_dir = _ready(tmp_path, monkeypatch)
    (tmp_path / "lecture.ko.srt").write_text(_srt(), encoding="utf-8")
    cli.run_transcribe(video, out_dir, None, None, None, sub_lang="ko")

    assert "note" not in cli.run_transcribe(video, out_dir, None, None, None)

    again = cli.run_transcribe(video, out_dir, None, None, None, sub_lang="ja")
    assert again["skipped"] is True
    assert "ko" in again["note"] and "ja" in again["note"]
    assert (again["target_language"], again["language_mismatch"]) == ("ja", True)


@pytest.mark.parametrize("blank", ["", "   "])
def test_a_blank_flag_is_not_a_request(tmp_path, monkeypatch, blank):
    """空 --sub-lang 不算显式语言请求，统一使用规范化值判定，避免记录空字符串为请求。"""
    monkeypatch.setenv("LANG", "en_US.UTF-8")
    video, out_dir = _ready(tmp_path, monkeypatch)
    (tmp_path / "lecture.ko.srt").write_text(_srt(), encoding="utf-8")

    result = cli.run_transcribe(video, out_dir, None, None, None, sub_lang=blank)

    assert result["target_language"] == "en"
    notes = json.loads((out_dir / "transcript.json").read_text(
        encoding="utf-8"))["source"]["notes"]
    assert any("系统区域设置" in n and "'en'" in n for n in notes), notes

    again = cli.run_transcribe(video, out_dir, None, None, None, sub_lang=blank)
    assert again["skipped"] is True and again["language_mismatch"] is True
    assert "note" not in again, "不对未指定的语言发出警告"


def test_a_reused_transcript_answers_this_call_not_the_last_one(tmp_path, monkeypatch):
    """状态中保存的是当时请求，不能把旧不匹配结论当作当前运行结果。"""
    video, out_dir = _ready(tmp_path, monkeypatch)
    (tmp_path / "lecture.ko.srt").write_text(_srt(), encoding="utf-8")
    stale = cli.run_transcribe(video, out_dir, None, None, None, sub_lang="ja")
    assert stale["language_mismatch"] is True   # 保存转录时的状态。

    result = cli.run_transcribe(video, out_dir, None, None, None, sub_lang="ko")

    assert result["skipped"] is True
    assert (result["target_language"], result["language_mismatch"]) == ("ko", False)
    assert "note" not in result


@pytest.mark.parametrize("command", ["analyze", "transcribe"])
def test_both_commands_take_the_flag_and_keep_the_two_roles_apart(command):
    args = cli.build_parser().parse_args(
        [command, "v.mkv", "--sub-lang", "ko", "--language", "en"])

    assert (args.sub_lang, args.language) == ("ko", "en")
    assert cli.build_parser().parse_args([command, "v.mkv"]).sub_lang is None
