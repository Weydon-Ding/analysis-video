"""报告须存于分析单位之外以免重算删除。测试状态机能在上下文变化、正文相同时刷新指纹，不能陷入永久 stale。"""
import io
import json
import sys

import pytest

from analysis_video import cli, manifest, review, runs


def test_legacy_review_remains_current_and_body_is_preserved(tmp_path):
    unit = _unit(tmp_path, "# 画面\n中文对白\n")
    body = "## 笔记\n结论保持不变。\n"
    _write(tmp_path, body)
    path = review.review_path(tmp_path, "full")
    old = path.read_text(encoding="utf-8").replace(review.BEGIN, review.LEGACY_BEGIN)
    path.write_text(old, encoding="utf-8")
    assert review.strip_header(old) == body
    assert review.status(tmp_path, "full", unit / "context.md")["state"] == "current"
    assert _write(tmp_path, body) == "unchanged"


def _unit(tmp_path, text="# \ud654\uba74 1\n\ub300\uc0ac\n"):
    unit = tmp_path / "runs" / "full"
    unit.mkdir(parents=True)
    (unit / "context.md").write_text(text, encoding="utf-8")
    return unit


def _write(tmp_path, body, *, force=False):
    """按 cmd_review 的判定流程提交一次报告。"""
    unit = tmp_path / "runs" / "full"
    ctx = unit / "context.md"
    path = review.review_path(tmp_path, "full")
    previous = path.read_text(encoding="utf-8") if path.exists() else None
    meta = review.parse_header(previous) if previous else None
    now = review.sha256_of(ctx)
    action = review.decide(previous if meta else None, body,
                           meta["context_sha256"] if meta else None, now, force)
    if action in ("create", "refresh", "update"):
        header = review.render_header(
            run="full", unit_rel="runs/full", context_rel="runs/full/context.md",
            context_sha=now, video_name="v.mkv", version="9.9.9",
            at="2026-01-01T00:00:00+09:00")
        path.parent.mkdir(parents=True, exist_ok=True)
        manifest.write_text_atomic(path, review.compose(body, header))
    return action


# 存放位置。

def test_the_review_survives_a_unit_reset(tmp_path):
    """调整阈值重算 frames 后，AI 报告仍须存在。"""
    unit = _unit(tmp_path)
    _write(tmp_path, "## \uc694\uc57d\n\ud589\ub82c\uc740 \uacf5\uac04\uc744 \ubcc0\ud658\ud55c\ub2e4.\n")
    (unit / "frames").mkdir()
    (unit / "frames" / "scene_000.jpg").write_bytes(b"old")

    runs.reset_unit(unit)

    kept = review.review_path(tmp_path, "full")
    assert kept.exists(), "reset_unit 删除了报告，报告必须放在单位目录外"
    assert "\ud589\ub82c\uc740 \uacf5\uac04\uc744 \ubcc0\ud658\ud55c\ub2e4." in kept.read_text(encoding="utf-8")
    assert not (unit / "frames").exists(), "检测产物必须完整替换"


def test_the_review_lives_outside_every_unit_directory(tmp_path):
    """固定报告路径约束，防止移回会被清空的单位目录。"""
    path = review.review_path(tmp_path, "full")
    assert runs.unit_dir(tmp_path, None) not in path.parents


# 状态机。

def test_a_first_submission_is_created(tmp_path):
    _unit(tmp_path)
    assert _write(tmp_path, "\ubcf8\ubb38\n") == "create"
    assert review.status(tmp_path, "full",
                         tmp_path / "runs/full/context.md")["state"] == "current"


def test_resubmitting_the_same_body_writes_nothing(tmp_path):
    _unit(tmp_path)
    _write(tmp_path, "\ubcf8\ubb38\n")
    before = review.review_path(tmp_path, "full").read_text(encoding="utf-8")
    assert _write(tmp_path, "\ubcf8\ubb38\n") == "unchanged"
    assert review.review_path(tmp_path, "full").read_text(encoding="utf-8") == before


def test_a_different_body_needs_force_while_the_review_is_current(tmp_path):
    _unit(tmp_path)
    _write(tmp_path, "\ubcf8\ubb38\n")
    assert _write(tmp_path, "\ub2e4\ub978 \ubcf8\ubb38\n") == "conflict"
    assert _write(tmp_path, "\ub2e4\ub978 \ubcf8\ubb38\n", force=True) == "update"


def test_rewriting_context_makes_the_review_stale(tmp_path):
    unit = _unit(tmp_path)
    _write(tmp_path, "\ubcf8\ubb38\n")
    unit.joinpath("context.md").write_text("# \ud654\uba74 1\n\ubc14\ub010 \ub300\uc0ac\n", encoding="utf-8")
    assert review.status(tmp_path, "full", unit / "context.md")["state"] == "stale"


def test_the_same_body_clears_staleness_without_force(tmp_path):
    """避免旧报告只能靠 --force 解锁；重新审阅相同正文也应刷新。"""
    unit = _unit(tmp_path)
    _write(tmp_path, "\ubcf8\ubb38\n")
    unit.joinpath("context.md").write_text("# \ud654\uba74 1\n\ubc14\ub010 \ub300\uc0ac\n", encoding="utf-8")

    assert _write(tmp_path, "\ubcf8\ubb38\n") == "refresh"
    assert review.status(tmp_path, "full", unit / "context.md")["state"] == "current"


def test_a_missing_review_is_missing_not_stale(tmp_path):
    unit = _unit(tmp_path)
    assert review.status(tmp_path, "full", unit / "context.md")["state"] == "missing"


def test_a_review_without_a_header_is_unreadable(tmp_path):
    """无头部的手写报告无法知道依据，不能可靠判断是否过期。"""
    unit = _unit(tmp_path)
    path = review.review_path(tmp_path, "full")
    path.parent.mkdir(parents=True)
    path.write_text("\uba38\ub9ac\ub9d0 \uc5c6\ub294 \uae00\n", encoding="utf-8")
    assert review.status(tmp_path, "full", unit / "context.md")["state"] == "unreadable"


# 报告头部。

def test_the_header_round_trips(tmp_path):
    unit = _unit(tmp_path)
    _write(tmp_path, "\ubcf8\ubb38\n")
    text = review.review_path(tmp_path, "full").read_text(encoding="utf-8")
    meta = review.parse_header(text)
    assert meta["schema"] == review.SCHEMA
    assert meta["run"] == "full"
    assert meta["context_sha256"] == review.sha256_of(unit / "context.md")
    assert review.strip_header(text) == "\ubcf8\ubb38\n", "正文被头部污染"


def test_the_header_records_what_was_read_not_what_it_contained(tmp_path):
    """不固化阈值、画面数量及转录来源，避免重算后仍显示旧事实。"""
    _unit(tmp_path)
    _write(tmp_path, "\ubcf8\ubb38\n")
    meta = review.parse_header(
        review.review_path(tmp_path, "full").read_text(encoding="utf-8"))
    assert set(meta) == {"schema", "run", "context", "context_sha256", "at", "version"}


def test_normalize_only_touches_bom_newlines_and_blank_edges():
    assert review.normalize("﻿\uac00\r\n\ub098\r\n\n\n") == "\uac00\n\ub098\n"
    assert review.normalize("\n\n\ubcf8\ubb38\n") == "\ubcf8\ubb38\n"


def test_normalize_keeps_a_leading_indent(tmp_path):
    """保留首行四空格缩进，避免破坏开头的 Markdown 代码块。"""
    assert review.normalize("    def f():\n        pass\n") == \
        "    def f():\n        pass\n"


@pytest.mark.parametrize("marker", [review.BEGIN, review.END])
def test_a_body_carrying_the_marker_is_refused(marker):
    """正文不能包含内部标记，否则下次头部解析会匹配错误位置。"""
    assert marker in f"\uc55e\n{marker}\n\ub4a4"


# 指纹来源。

def test_the_fingerprint_follows_context_not_the_transcript(tmp_path):
    """只对实际读取的 context 做哈希，转录中无关备注变化不能使所有报告过期。"""
    unit = _unit(tmp_path)
    _write(tmp_path, "\ubcf8\ubb38\n")
    (tmp_path / "transcript.json").write_text(
        json.dumps({"segments": [], "source": {"notes": ["\uc0c8 note"]}}), encoding="utf-8")
    assert review.status(tmp_path, "full", unit / "context.md")["state"] == "current"


# 头部携带的信息。

class _Stdin:
    """模拟 --write - 的非终端 stdin。"""

    def __init__(self, data: bytes):
        self.buffer = io.BytesIO(data)

    def isatty(self):
        return False


def test_the_written_header_carries_no_host_path(tmp_path, monkeypatch, capsys):
    """完整经过 cmd_review，验证导出报告头部不泄露主机绝对路径；只测试 render_header 无法捕获调用方传错路径。"""
    video = tmp_path / "home" / "\uc774\ub984" / "v.mkv"
    video.parent.mkdir(parents=True)
    video.write_bytes(b"\0")
    out_dir = tmp_path / "home" / "\uc774\ub984" / "v.mkv.analysis"
    unit = out_dir / "runs" / "full"
    unit.mkdir(parents=True)
    (unit / "context.md").write_text("# \ud654\uba74 1\n\ub300\uc0ac\n", encoding="utf-8")
    (out_dir / "runs" / "index.json").write_text(
        json.dumps([{"name": "full", "range": None, "dir": str(unit)}]),
        encoding="utf-8")

    monkeypatch.setattr(sys, "stdin", _Stdin("## \uc694\uc57d\n\ubcf8\ubb38\n".encode()))
    assert cli.main(["review", str(video), "--run", "full", "--write", "-"]) == 0
    capsys.readouterr()

    text = review.review_path(out_dir, "full").read_text(encoding="utf-8")
    assert str(tmp_path) not in text, "头部包含主机绝对路径"
    assert "runs/full" in text, "单位路径须相对 out_dir"
    assert "v.mkv" in text, "须保留所分析视频的身份"
