import io
import json
import os
import sys

import pytest

from analysis_video import budget, cli, manifest, review


def completed(tmp_path):
    state = manifest.load_state(tmp_path)
    for stage in ("split", "transcribe", "frames"):
        manifest.mark_done(state, stage, {})
    manifest.save_state(tmp_path, state)
    entries = [{"name": "full", "range": None}, {"name": "clip", "range": [10, 20]}]
    for entry in entries:
        unit = tmp_path / "runs" / entry["name"]
        unit.mkdir(parents=True)
        (unit / "context.md").write_text("# 材料", encoding="utf-8")
        (unit / "metadata.json").write_text(json.dumps({
            "images": budget.summary([(768, 432)])}), encoding="utf-8")
        (unit / "report.html").write_text("<html></html>", encoding="utf-8")
        path = review.review_path(tmp_path, entry["name"])
        path.parent.mkdir(exist_ok=True)
        header = review.render_header(
            run=entry["name"], unit_rel=f"runs/{entry['name']}",
            context_rel=f"runs/{entry['name']}/context.md",
            context_sha=review.sha256_of(unit / "context.md"),
            video_name="v.mp4", version="test", at="2026-12-01")
        path.write_text(review.compose("稿件", header), encoding="utf-8")
    (tmp_path / "runs/index.json").write_text(json.dumps(entries), encoding="utf-8")
    return tmp_path / "v.mp4"


@pytest.mark.parametrize("state", ["missing", "unreadable", "stale", "current"])
def test_next_preserves_original_review_states(tmp_path, state):
    video = completed(tmp_path)
    path = tmp_path / "reviews/full.md"
    if state == "missing":
        path.unlink()
    elif state == "unreadable":
        path.write_text("损坏的头部", encoding="utf-8")
    elif state == "stale":
        (tmp_path / "runs/full/context.md").write_text("新材料", encoding="utf-8")
    result = cli.next_step(video, tmp_path)
    if state == "current":
        assert result["do"] == "done"
        assert [x["run"] for x in result["artifacts"]] == ["full", "clip"]
    else:
        assert result["do"] == "read"
        assert result["remaining"] == ["full"]
        assert result["read"] == [str(tmp_path / "runs/full/context.md")]
        assert "review" in result["command"] and "--write -" in result["command"]
        assert result["cost"]["images"] == 1


def test_missing_material_preserves_requested_range(tmp_path):
    video = completed(tmp_path)
    (tmp_path / "runs/clip/context.md").unlink()
    result = cli.next_step(video, tmp_path)
    assert result["do"] == "run"
    assert "frames" in result["command"]
    assert "--range 10-20" in result["command"]


def test_missing_index_requests_frames(tmp_path):
    video = completed(tmp_path)
    (tmp_path / "runs/index.json").unlink()
    result = cli.next_step(video, tmp_path)
    assert result["do"] == "run" and "frames" in result["command"]


def test_stale_html_requests_export_without_reparsing(tmp_path):
    video = completed(tmp_path)
    report = tmp_path / "runs/full/report.html"
    os.utime(report, (1, 1))
    result = cli.next_step(video, tmp_path)
    assert "analysis-video report " in result["command"]
    assert "--run full" in result["command"]


def test_invalidated_stage_requires_parsing_even_if_materials_remain(tmp_path):
    video = completed(tmp_path)
    state = manifest.load_state(tmp_path)
    manifest.invalidate_stage(state, "transcribe")
    manifest.save_state(tmp_path, state)
    result = cli.next_step(video, tmp_path)
    assert result["do"] == "run" and "analyze" in result["command"]


def test_review_workflow_preserves_html_and_stage_state(tmp_path, capsys, monkeypatch):
    video = completed(tmp_path)
    video.write_bytes(b"video")
    for name in ("full", "clip"):
        (tmp_path / f"reviews/{name}.md").unlink()
    html = tmp_path / "runs/full/report.html"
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
    assert result["next"]["remaining"] == ["full", "clip"]
    assert all(entry["review"]["state"] == "missing" for entry in result["runs"])
    body = "作者的讲解。"
    result = invoke("review", "--run", "full", "--write", "-", body=body)
    assert result["action"] == "created"
    assert result["next"]["remaining"] == ["clip"]
    result = invoke("review", "--run", "clip", "--write", "-", body=body)
    assert result["next"]["do"] == "done"
    assert invoke("review", "--run", "full")["state"] == "current"
    assert invoke("review", "--run", "full", "--write", "-", body=body)["action"] == "unchanged"
    (tmp_path / "runs/full/context.md").write_text("更新的材料", encoding="utf-8")
    result = invoke("status")
    assert result["runs"][0]["review"]["state"] == "stale"
    assert result["next"]["do"] == "read"
    export_dir = tmp_path / "导出"
    result = invoke("review", "--run", "full", "--write", "-",
                    "--export-dir", str(export_dir), body=body)
    assert result["action"] == "refreshed"
    assert result["next"]["do"] == "done"
    assert (export_dir / "v.mp4.full.review.md").read_bytes() == (
        tmp_path / "reviews/full.md").read_bytes()


def test_review_does_not_replace_pending_html_export(tmp_path, capsys, monkeypatch):
    video = completed(tmp_path)
    video.write_bytes(b"video")
    html = tmp_path / "runs/full/report.html"
    html.unlink()
    expected_next = cli.next_step(video, tmp_path)
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(
        io.BytesIO("稿件".encode("utf-8")), encoding="utf-8"))
    assert cli.main(["review", str(video), "--out", str(tmp_path),
                     "--run", "full", "--write", "-", "--force"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["next"] == expected_next
    assert "analysis-video report " in result["next"]["command"]
    assert not html.exists()
