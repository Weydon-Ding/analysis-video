import io
import json
import os
import sys

import pytest

from analysis_video import budget, cli, manifest, review


def completed(tmp_path):
    state = manifest.load_state(tmp_path)
    for stage in ("split", "subtitles", "frames"):
        manifest.mark_done(state, stage, {})
    manifest.save_state(tmp_path, state)
    (tmp_path / "context.md").write_text("# 材料", encoding="utf-8")
    (tmp_path / "metadata.json").write_text(json.dumps({
        "images": budget.summary([(768, 432)])}), encoding="utf-8")
    (tmp_path / "frames.json").write_text("{}", encoding="utf-8")
    (tmp_path / "report.html").write_text("<html></html>", encoding="utf-8")
    header = review.render_header(context_rel="context.md",
                                  context_sha=review.sha256_of(tmp_path / "context.md"),
                                  video_name="v.mp4", version="test", at="2026-12-01")
    review.review_path(tmp_path).write_text(review.compose("稿件", header), encoding="utf-8")
    return tmp_path / "v.mp4"


@pytest.mark.parametrize("state", ["missing", "unreadable", "stale", "current"])
def test_next_preserves_original_review_states(tmp_path, state):
    video = completed(tmp_path)
    path = tmp_path / "review.md"
    if state == "missing":
        path.unlink()
    elif state == "unreadable":
        path.write_text("损坏的头部", encoding="utf-8")
    elif state == "stale":
        (tmp_path / "context.md").write_text("新材料", encoding="utf-8")
    result = cli.next_step(video, tmp_path)
    if state == "current":
        assert result["do"] == "done"
        assert result["artifacts"]["report"] == str(tmp_path / "report.html")
    else:
        assert result["do"] == "read"
        assert result["read"] == [str(tmp_path / "context.md")]
        assert "review" in result["command"] and "--write -" in result["command"]
        assert result["cost"]["images"] == 1


def test_missing_context_requests_frames(tmp_path):
    video = completed(tmp_path)
    (tmp_path / "context.md").unlink()
    result = cli.next_step(video, tmp_path)
    assert result["do"] == "run"
    assert "frames" in result["command"]


def test_missing_frames_requests_frames(tmp_path):
    video = completed(tmp_path)
    (tmp_path / "frames.json").unlink()
    result = cli.next_step(video, tmp_path)
    assert result["do"] == "run" and "frames" in result["command"]


def test_stale_html_requests_export_without_reparsing(tmp_path):
    video = completed(tmp_path)
    report = tmp_path / "report.html"
    os.utime(report, (1, 1))
    result = cli.next_step(video, tmp_path)
    assert "analysis-video report " in result["command"]


def test_invalidated_stage_requires_parsing_even_if_materials_remain(tmp_path):
    video = completed(tmp_path)
    state = manifest.load_state(tmp_path)
    manifest.invalidate_stage(state, "subtitles")
    manifest.save_state(tmp_path, state)
    result = cli.next_step(video, tmp_path)
    assert result["do"] == "run"
    assert result["command"] == cli.stage_command("subtitles", video, tmp_path)


@pytest.mark.parametrize("completed_stages, pending", [
    ((), "split"),
    (("split",), "subtitles"),
    (("split", "subtitles"), "frames"),
])
def test_next_advances_only_one_stage_and_preserves_output(tmp_path, capsys, completed_stages, pending):
    video = tmp_path / "lecture.mp4"
    video.write_bytes(b"video")
    out_dir = tmp_path / "task" / "analysis"
    state = manifest.load_state(out_dir)
    for stage in completed_stages:
        manifest.mark_done(state, stage, {})
    manifest.save_state(out_dir, state)
    before = (out_dir / "state.json").read_bytes()

    assert cli.main(["status", str(video), "--out", str(out_dir)]) == 0
    result = json.loads(capsys.readouterr().out)["next"]
    assert result["do"] == "run"
    assert result["command"] == cli.stage_command(pending, video, out_dir)
    assert "--out" in result["command"]
    assert (out_dir / "state.json").read_bytes() == before
    assert not (out_dir / "context.md").exists()
    assert not (out_dir / "report.html").exists()


def test_review_workflow_preserves_html_and_stage_state(tmp_path, capsys, monkeypatch):
    video = completed(tmp_path)
    video.write_bytes(b"video")
    (tmp_path / "review.md").unlink()
    html = tmp_path / "report.html"
    before_html = (html.read_bytes(), html.stat().st_mtime_ns)
    before_state = (tmp_path / "state.json").read_bytes()

    def unexpected_export(*args, **kwargs):
        pytest.fail("review 不应生成 HTML")
    monkeypatch.setattr(cli.report, "export_report", unexpected_export)

    def invoke(command, *extra, body=None):
        if body is not None:
            monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(
                io.BytesIO(body.encode("utf-8")), encoding="utf-8"))
        assert cli.main([command, str(video), "--out", str(tmp_path), *extra]) == 0
        result = json.loads(capsys.readouterr().out)
        assert (html.read_bytes(), html.stat().st_mtime_ns) == before_html
        assert (tmp_path / "state.json").read_bytes() == before_state
        return result

    result = invoke("status")
    assert result["next"]["do"] == "read"
    assert result["review"]["state"] == "missing"
    body = "作者的讲解。"
    result = invoke("review", "--write", "-", body=body)
    assert result["action"] == "created"
    assert result["next"]["do"] == "done"
    assert invoke("review")["state"] == "current"
    assert invoke("review", "--write", "-", body=body)["action"] == "unchanged"
    (tmp_path / "context.md").write_text("更新的材料", encoding="utf-8")
    result = invoke("status")
    assert result["review"]["state"] == "stale"
    assert result["next"]["do"] == "read"
    export_dir = tmp_path / "导出"
    result = invoke("review", "--write", "-",
                    "--export-dir", str(export_dir), body=body)
    assert result["action"] == "refreshed"
    assert result["next"]["do"] == "done"
    assert (export_dir / "v.mp4.review.md").read_bytes() == (
        tmp_path / "review.md").read_bytes()


def test_review_does_not_replace_pending_html_export(tmp_path, capsys, monkeypatch):
    video = completed(tmp_path)
    video.write_bytes(b"video")
    html = tmp_path / "report.html"
    html.unlink()
    expected_next = cli.next_step(video, tmp_path)
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(
        io.BytesIO("稿件".encode("utf-8")), encoding="utf-8"))
    assert cli.main(["review", str(video), "--out", str(tmp_path),
                     "--write", "-", "--force"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["next"] == expected_next
    assert "analysis-video report " in result["next"]["command"]
    assert not html.exists()
