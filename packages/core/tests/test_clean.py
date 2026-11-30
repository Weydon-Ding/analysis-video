"""clean 只删除可重建产物，保护 AI 报告；未明确指定清理级别时仅报告，不删除。"""
import json

import pytest

from analysis_video import clean


def _analysis(tmp_path):
    """同时包含可清理与受保护产物的分析目录。"""
    (tmp_path / "video.mkv").write_bytes(b"v" * 4000)
    (tmp_path / "transcript.json").write_text('{"segments": []}', encoding="utf-8")
    (tmp_path / "detect_signals.npz").write_bytes(b"n" * 100)
    (tmp_path / "detect_adaptive.json").write_text("{}", encoding="utf-8")
    unit = tmp_path / "runs" / "full"
    for sub, name, blob in (("frames", "scene_000.jpg", b"f" * 2000),
                            ("read", "scene_000.jpg", b"r" * 500),
                            ("requested", "req_0042.10.jpg", b"q" * 300)):
        (unit / sub).mkdir(parents=True, exist_ok=True)
        (unit / sub / name).write_bytes(blob)
    (unit / "metadata.json").write_text("{}", encoding="utf-8")
    (unit / "report.html").write_text("<html></html>", encoding="utf-8")
    (unit / "context.md").write_text("# c\n", encoding="utf-8")
    rev = tmp_path / "reviews/full.md"
    rev.parent.mkdir(parents=True, exist_ok=True)
    rev.write_text("\ubd84\uc11d\ubb38\n", encoding="utf-8")
    return tmp_path


PROTECTED = [
    "reviews/full.md",                  # 不可重建的报告，是清理必须保护的对象。
    "transcript.json",                  # Whisper 转录重建需要再次推理。
    "runs/full/read/scene_000.jpg",     # context.md 引用此产物。
    "runs/full/requested/req_0042.10.jpg",  # 附带理由的用户截图请求。
    "runs/full/metadata.json",
    "runs/full/context.md",
    "runs/full/report.html",
    "detect_signals.npz",               # 重建需要全视频解码。
    "detect_adaptive.json",
]


@pytest.mark.parametrize("level", clean.LEVELS)
@pytest.mark.parametrize("kept", PROTECTED)
def test_no_level_touches_a_protected_artifact(tmp_path, level, kept):
    _analysis(tmp_path)
    clean.clean(tmp_path, level)
    assert (tmp_path / kept).exists(), f"--level {level} 删除了受保护的 {kept}"


def test_survey_reports_without_deleting_anything(tmp_path):
    _analysis(tmp_path)
    before = sorted(p.name for p in tmp_path.rglob("*") if p.is_file())
    got = clean.survey(tmp_path)
    assert sorted(p.name for p in tmp_path.rglob("*") if p.is_file()) == before
    assert [lv["level"] for lv in got["levels"]] == list(clean.LEVELS)
    assert all(lv["cost"] for lv in got["levels"]), "存在未说明重建成本的清理级别"


def test_levels_are_cumulative(tmp_path):
    _analysis(tmp_path)
    levels = {lv["level"]: lv for lv in clean.survey(tmp_path)["levels"]}
    assert levels["images"]["frees_bytes"] > levels["cache"]["frees_bytes"]
    assert set(levels["cache"]["paths"]) < set(levels["images"]["paths"])


def test_cache_removes_only_the_split_video(tmp_path):
    _analysis(tmp_path)
    clean.clean(tmp_path, "cache")
    assert not (tmp_path / "video.mkv").exists()
    assert (tmp_path / "runs/full/frames/scene_000.jpg").exists()


def test_images_removes_the_full_resolution_frames(tmp_path):
    _analysis(tmp_path)
    clean.clean(tmp_path, "images")
    assert not (tmp_path / "runs/full/frames").exists()
    assert (tmp_path / "runs/full/read/scene_000.jpg").exists(), \
        "删除读取副本会破坏 context.md"


def test_cleaning_twice_is_idempotent(tmp_path):
    _analysis(tmp_path)
    first = clean.clean(tmp_path, "images")
    second = clean.clean(tmp_path, "images")
    assert first["freed_bytes"] > 0
    assert second["freed_bytes"] == 0 and second["removed"] == []


def test_context_md_still_resolves_after_the_deepest_clean(tmp_path):
    """清理必须保留可读取结果，而不仅仅减少体积。"""
    _analysis(tmp_path)
    unit = tmp_path / "runs" / "full"
    unit.joinpath("context.md").write_text("![](read/scene_000.jpg)\n", encoding="utf-8")
    clean.clean(tmp_path, clean.LEVELS[-1])
    for ref in ["read/scene_000.jpg"]:
        assert (unit / ref).exists(), f"context.md 引用的 {ref} 已消失"
