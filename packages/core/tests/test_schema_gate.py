"""旧模式应以输入错误退出 2 并提示恢复方式，不能 KeyError 退出 1。版本字段必须在读取时验证。"""
import json
from pathlib import Path

import pytest
from analysis_video import STATE_SCHEMA, cli
from analysis_video.errors import EXIT_INPUT

OLD_STATE_SCHEMA = "analysis-video/state@1"
OLD_METADATA_SCHEMA = "analysis-video/metadata@1"


def _run(argv: list[str], capsys) -> tuple[int, dict]:
    """验证调用方实际收到的退出码与 stdout JSON。"""
    code = cli.main(argv)
    return code, json.loads(capsys.readouterr().out)


def _analysis_dir(tmp_path: Path) -> tuple[Path, Path]:
    video = tmp_path / "lecture.mkv"
    video.write_bytes(b"video")
    out_dir = tmp_path / "lecture.mkv.analysis"
    out_dir.mkdir()
    return video, out_dir


def _write_state(out_dir: Path, state: dict) -> None:
    (out_dir / "state.json").write_text(json.dumps(state), encoding="utf-8")


def _old_state(video: Path, out_dir: Path, schema: str | None) -> dict:
    """构造旧版 state，split 输出缺少 subtitles，验证入口拒绝而非后续 KeyError。"""
    state = {
        "source": {"path": str(video.resolve()), "size": video.stat().st_size},
        "stages": {"split": {"done": True, "at": "2026-01-01T00:00:00+09:00",
                             "outputs": {"audio": str(out_dir / "audio.wav"),
                                         "video": str(out_dir / "video.mkv")}}},
    }
    if schema is not None:
        state["schema"] = schema
    return state


# ─── state.json ──────────────────────────────────────────────────────────
@pytest.mark.parametrize("command", ["status", "transcribe", "frames"])
def test_an_old_state_is_refused_at_the_door(tmp_path, capsys, command):
    """所有入口都由 load_state 统一拒绝旧格式。"""
    video, out_dir = _analysis_dir(tmp_path)
    _write_state(out_dir, _old_state(video, out_dir, OLD_STATE_SCHEMA))

    code, payload = _run([command, str(video), "--out", str(out_dir)], capsys)

    assert code == EXIT_INPUT, "旧目录属于输入错误，不是内部错误"
    assert payload["error"]["kind"] == "schema-mismatch"
    assert OLD_STATE_SCHEMA in payload["error"]["message"]
    assert STATE_SCHEMA in payload["error"]["message"]


def test_the_refusal_tells_the_caller_what_to_do_next(tmp_path, capsys):
    """拒绝时必须给出恢复建议，避免无意义重试。"""
    video, out_dir = _analysis_dir(tmp_path)
    _write_state(out_dir, _old_state(video, out_dir, OLD_STATE_SCHEMA))

    _code, payload = _run(["transcribe", str(video), "--out", str(out_dir)], capsys)

    hint = payload["error"]["hint"]
    assert "--out" in hint and "删除" in hint


def test_a_state_without_any_schema_is_refused_too(tmp_path, capsys):
    """无版本的历史产物也须拒绝。"""
    video, out_dir = _analysis_dir(tmp_path)
    _write_state(out_dir, _old_state(video, out_dir, None))

    code, payload = _run(["status", str(video), "--out", str(out_dir)], capsys)

    assert code == EXIT_INPUT
    assert payload["error"]["kind"] == "schema-mismatch"
    assert payload["error"]["details"]["found"] is None


def test_a_fresh_directory_still_works(tmp_path, capsys):
    """不存在 state.json 是正常首次运行，不能拒绝。"""
    video = tmp_path / "lecture.mkv"
    video.write_bytes(b"video")

    code, payload = _run(["status", str(video)], capsys)

    assert code == 0 and payload["stages"] == {}


# ─── metadata.json ───────────────────────────────────────────────────────
def test_an_old_metadata_is_refused_before_it_is_read(tmp_path, capsys):
    """frame --at 读取旧 metadata 时，在访问缺失字段前明确拒绝。"""
    video, out_dir = _analysis_dir(tmp_path)
    state = _old_state(video, out_dir, STATE_SCHEMA)
    state["source"]["subtitle"] = None
    # 构造当前 state 搭配旧 metadata；当前状态应使用 has_audio，而非旧 audio 路径。
    outputs = state["stages"]["split"]["outputs"]
    outputs["subtitles"] = []
    outputs["has_audio"] = bool(outputs.pop("audio"))
    state["stages"]["frames"] = {"done": True, "at": "2026-01-01T00:00:00+09:00",
                                 "outputs": {"runs": ["full"],
                                             "index": str(out_dir / "context.md")}}
    _write_state(out_dir, state)

    unit = out_dir / "runs" / "full"
    unit.mkdir(parents=True)
    (out_dir / "runs" / "index.json").write_text(
        json.dumps([{"name": "full", "range": None}]), encoding="utf-8")
    (unit / "metadata.json").write_text(
        json.dumps({"schema": OLD_METADATA_SCHEMA,
                    "source": {"duration": 60.0}, "frames": []}), encoding="utf-8")

    code, payload = _run(["frame", str(video), "--out", str(out_dir),
                          "--at", "10", "--reason", "检查"], capsys)

    assert code == EXIT_INPUT
    assert payload["error"]["kind"] == "schema-mismatch"
    assert payload["error"]["details"]["path"] == str(unit / "metadata.json")
