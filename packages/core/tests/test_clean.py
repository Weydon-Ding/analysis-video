"""clean 只删除可重建产物，保护 AI 报告；未明确指定清理级别时仅报告，不删除。"""
import pytest

from analysis_video import cache, clean
from analysis_video.errors import CliError


def _analysis(tmp_path):
    """同时包含可清理与受保护产物的分析目录。"""
    cache.write_path(tmp_path, cache.VIDEO).write_bytes(b"v" * 4000)
    (tmp_path / "transcript.json").write_text('{"segments": []}', encoding="utf-8")
    cache.write_path(tmp_path, cache.SIGNALS).write_bytes(b"n" * 100)
    cache.write_path(tmp_path, cache.ADAPTIVE).write_text("{}", encoding="utf-8")
    unit = tmp_path
    for sub, name, blob in (("frames", "scene_000.jpg", b"f" * 2000),
                            ("cache/read", "scene_000.jpg", b"r" * 500),
                            ("read", "scene_000.jpg", b"r" * 500),
                            ("requested", "req_0042.10.jpg", b"q" * 300)):
        (unit / sub).mkdir(parents=True, exist_ok=True)
        (unit / sub / name).write_bytes(blob)
    (unit / "metadata.json").write_text("{}", encoding="utf-8")
    (unit / "report.html").write_text("<html></html>", encoding="utf-8")
    (unit / "context.md").write_text("# c\n", encoding="utf-8")
    (unit / "detection-mask.png").write_bytes(b"mask")
    (unit / "detection-mask-input.png").write_bytes(b"input mask")
    rev = tmp_path / "review.md"
    rev.parent.mkdir(parents=True, exist_ok=True)
    rev.write_text("\ubd84\uc11d\ubb38\n", encoding="utf-8")
    return tmp_path


PROTECTED = [
    "review.md",                  # 不可重建的报告，是清理必须保护的对象。
    "transcript.json",                  # Whisper 转录重建需要再次推理。
    "read/scene_000.jpg",
    "frames/scene_000.jpg",
    "requested/req_0042.10.jpg",  # 附带理由的用户截图请求。
    "metadata.json",
    "context.md",
    "report.html",
    "detection-mask.png",
    "detection-mask-input.png",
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


def test_survey_includes_thumbnails_but_not_originals(tmp_path):
    _analysis(tmp_path)
    level, = clean.survey(tmp_path)["levels"]
    assert level["paths"] == [str(tmp_path / "cache")]
    assert level["frees_bytes"] == 4602


def test_cache_removes_only_the_cache_directory(tmp_path):
    _analysis(tmp_path)
    result = clean.clean(tmp_path, "cache")
    assert result["removed"] == [str(tmp_path / "cache")]
    assert not (tmp_path / "cache").exists()
    assert (tmp_path / "frames/scene_000.jpg").exists()


def test_cache_removes_legacy_files(tmp_path):
    for name in cache.FILES:
        (tmp_path / name).write_bytes(b"legacy")
    result = clean.clean(tmp_path, "cache")
    assert set(result["removed"]) == {str(tmp_path / name) for name in cache.FILES}
    assert not any((tmp_path / name).exists() for name in cache.FILES)


def test_cache_rejects_directory_containing_source(tmp_path):
    source = tmp_path / "cache" / "original.mp4"
    source.parent.mkdir()
    source.write_bytes(b"original")
    with pytest.raises(CliError, match="不能安全清理"):
        clean.clean(tmp_path, "cache", source=source)
    assert source.read_bytes() == b"original"


def test_images_level_no_longer_deletes_frames(tmp_path):
    _analysis(tmp_path)
    with pytest.raises(ValueError, match="不支持的清理级别"):
        clean.clean(tmp_path, "images")
    assert (tmp_path / "frames/scene_000.jpg").exists()


def test_cleaning_twice_is_idempotent(tmp_path):
    _analysis(tmp_path)
    first = clean.clean(tmp_path, "cache")
    second = clean.clean(tmp_path, "cache")
    assert first["freed_bytes"] > 0
    assert second["freed_bytes"] == 0 and second["removed"] == []


@pytest.mark.parametrize("ref", ["frames/scene_000.jpg", "read/scene_000.jpg"])
def test_context_md_still_resolves_after_clean(tmp_path, ref):
    """清理必须保留可读取结果，而不仅仅减少体积。"""
    _analysis(tmp_path)
    unit = tmp_path
    unit.joinpath("context.md").write_text(f"![]({ref})\n", encoding="utf-8")
    clean.clean(tmp_path, "cache")
    assert (unit / ref).exists(), f"context.md 引用的 {ref} 已消失"
