"""字幕排序语言优先于来源；拒绝后继续下一候选，并把选择和拒绝理由完整写入 transcript。"""
import json
from pathlib import Path

import pytest
from analysis_video import cli, manifest
from analysis_video import subtitles as sub

LOCALE_VARS = ("LC_ALL", "LC_MESSAGES", "LANG", "LANGUAGE")


@pytest.fixture(autouse=True)
def _no_ambient_locale(monkeypatch):
    """清除系统语言，保证测试不随机器变化。"""
    for var in LOCALE_VARS:
        monkeypatch.delenv(var, raising=False)


def _srt(n: int = 6) -> str:
    """生成适用于 60 秒视频的有效 SRT，减小句数用于测试拒绝及回退。"""
    return "\n".join(f"{i + 1}\n00:00:{i * 10:02d},000 --> 00:00:{i * 10 + 9:02d},000\n"
                     f"\ub300\uc0ac {i}\n" for i in range(n))


def _ready(tmp_path: Path, monkeypatch) -> tuple[Path, Path]:
    """构造完成 split 的分析目录，只测试转录阶梯。"""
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
    return video, out_dir


def _track(out_dir: Path, index: int, language: str | None, *,
           default: bool = False, cues: int = 6) -> dict:
    """按 split 的完整字段模拟轨道清单，不省略必填项。"""
    path = out_dir / "subs" / f"track{index}.srt"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(_srt(cues), encoding="utf-8")
    return {"track": index, "codec": "subrip", "language": language, "title": None,
            "default": default, "forced": False, "hearing_impaired": False,
            "path": str(path), "format": "srt", "n_cues": cues,
            "skipped": None, "notes": []}


def _tracks(out_dir: Path, *entries: dict) -> None:
    state = manifest.load_state(out_dir)
    state["stages"]["split"]["outputs"]["subtitles"] = list(entries)
    manifest.save_state(out_dir, state)


def _sidecar(tmp_path: Path, name: str, cues: int = 6) -> Path:
    path = tmp_path / name
    path.write_text(_srt(cues), encoding="utf-8")
    return path


def _notes(out_dir: Path) -> list[str]:
    return json.loads((out_dir / "transcript.json").read_text(
        encoding="utf-8"))["source"]["notes"]


# 跨来源候选比较。
def test_an_embedded_track_in_the_target_language_beats_a_foreign_sidecar(
        tmp_path, monkeypatch):
    """目标语言内置轨优于其他语言旁挂，验证语言优先策略。"""
    video, out_dir = _ready(tmp_path, monkeypatch)
    _sidecar(tmp_path, "lecture.en.srt")
    _tracks(out_dir, _track(out_dir, 3, "kor", default=True))

    result = cli.run_subtitles(video, out_dir, sub_lang="ko")

    assert result["source_kind"] == "embedded"
    assert result["language"] == "kor"          # kor 与 ko 等价。
    assert result["language_mismatch"] is False
    notes = _notes(out_dir)
    assert any("内嵌字幕轨 3" in n and "外置字幕 'lecture.en.srt'" in n
               for n in notes), notes


def test_the_sidecar_wins_when_the_language_ties(tmp_path, monkeypatch):
    """语言同级时，用户放置的旁挂文件优于容器内置轨。"""
    video, out_dir = _ready(tmp_path, monkeypatch)
    sidecar = _sidecar(tmp_path, "lecture.ko.srt")
    _tracks(out_dir, _track(out_dir, 3, "kor", default=True))

    result = cli.run_subtitles(video, out_dir, sub_lang="ko")

    assert result["source_kind"] == "sidecar"
    assert result["source_path"] == str(sidecar)


def test_without_the_target_language_the_undeclared_candidate_wins(
        tmp_path, monkeypatch):
    """无目标匹配时，未知语言优于明确其他语言，且跨来源比较。"""
    video, out_dir = _ready(tmp_path, monkeypatch)
    _sidecar(tmp_path, "lecture.ja.srt")
    _tracks(out_dir, _track(out_dir, 2, None))

    result = cli.run_subtitles(video, out_dir, sub_lang="ko")

    assert result["source_kind"] == "embedded"
    assert result["language"] is None
    # 未知语言不能报告为不匹配。
    assert result["language_mismatch"] is False


def test_nothing_usable_anywhere_leaves_empty_dialogue(tmp_path, monkeypatch):
    """无可用字幕时跳过对白，记录两个来源池为何为空。"""
    video, out_dir = _ready(tmp_path, monkeypatch)

    result = cli.run_subtitles(video, out_dir, sub_lang="ko")

    assert result["source_kind"] == "none"
    notes = _notes(out_dir)
    assert any("视频旁" in n for n in notes), notes
    assert any("容器中" in n for n in notes), notes


# 拒绝后尝试下一候选。
def test_a_rejected_first_choice_falls_to_the_next_candidate(tmp_path, monkeypatch):
    """首选被拒后仍尝试次选旁挂，不能直接跳过剩余候选跳过对白。"""
    video, out_dir = _ready(tmp_path, monkeypatch)
    _sidecar(tmp_path, "lecture.ko.srt", cues=3)       # 句数不足，拒绝。
    second = _sidecar(tmp_path, "lecture.ko.vtt")      # 同语言第二候选。
    _tracks(out_dir, _track(out_dir, 1, "kor"))

    result = cli.run_subtitles(video, out_dir, sub_lang="ko")

    assert result["source_path"] == str(second)
    notes = _notes(out_dir)
    assert any("lecture.ko.srt" in n and "仅有 3 条" in n for n in notes), notes


def test_every_rejection_is_recorded_before_skipping_dialogue(tmp_path, monkeypatch):
    """全部拒绝后跳过对白，但每个拒绝原因都须进入产物，不能只写日志。"""
    video, out_dir = _ready(tmp_path, monkeypatch)
    _sidecar(tmp_path, "lecture.ko.srt", cues=3)
    _tracks(out_dir, _track(out_dir, 1, "kor", cues=2))

    result = cli.run_subtitles(video, out_dir, sub_lang="ko")

    assert result["source_kind"] == "none"
    notes = _notes(out_dir)
    assert any("外置字幕 'lecture.ko.srt'" in n for n in notes), notes
    assert any("内嵌字幕轨 1（subrip）" in n for n in notes), notes


# 独立于 CLI 的排序。
def _cand(kind: str, name: str, language: str | None, **kw) -> sub.Candidate:
    return sub.Candidate(kind=kind, path=Path(name), format=Path(name).suffix[1:],
                         language=language, label=name, **kw)


def test_the_ranking_is_decidable_without_running_the_cli():
    """排序为纯函数，无需视频或状态文件即可验证。"""
    sidecar = _cand("sidecar", "lecture.en.srt", "en")
    embedded = _cand("embedded", "track1.srt", "kor", track=1)

    assert sub.rank([sidecar, embedded], "ko") == [embedded, sidecar]
    assert sub.rank([sidecar, embedded], "en") == [sidecar, embedded]
    # 无目标语言时同级，由来源决定。
    assert sub.rank([embedded, sidecar], None) == [sidecar, embedded]


def test_the_tail_keys_keep_each_pool_s_own_order():
    """后续规则保留各池顺序：内置按 default、流索引，旁挂按 forced、格式、名称。"""
    late_default = _cand("embedded", "track5.srt", None, track=5, default=True)
    early = _cand("embedded", "track0.srt", None, track=0)
    assert sub.rank([early, late_default], None) == [late_default, early]

    forced = _cand("sidecar", "lecture.forced.srt", None, forced=True)
    vtt = _cand("sidecar", "lecture.vtt", None)
    srt = _cand("sidecar", "lecture.srt", None)
    assert sub.rank([forced, vtt, srt], None) == [srt, vtt, forced]


def test_disabling_embedded_subtitles_does_not_reuse_cached_dialogue(tmp_path, monkeypatch):
    video, root = _ready(tmp_path, monkeypatch)
    _tracks(root, _track(root, 1, "eng"))
    assert cli.run_subtitles(video, root)["source_kind"] == "embedded"
    assert cli.run_subtitles(video, root, no_subtitles=True)["source_kind"] == "none"
    assert cli.run_subtitles(video, root)["source_kind"] == "embedded"


def test_legacy_transcribe_state_is_read_without_rewriting_files(tmp_path, monkeypatch):
    video, root = _ready(tmp_path, monkeypatch)
    _tracks(root, _track(root, 1, "eng"))
    cli.run_subtitles(video, root)
    state = manifest.load_state(root)
    state["stages"]["transcribe"] = state["stages"].pop("subtitles")
    manifest.save_state(root, state)
    before = (root / "state.json").read_bytes()
    result = cli.run_subtitles(video, root)
    assert result["skipped"] and result["source_kind"] == "embedded"
    assert result["stage"] == "subtitles"
    assert (root / "state.json").read_bytes() == before
