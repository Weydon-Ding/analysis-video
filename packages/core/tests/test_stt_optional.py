"""无可选 STT 后端是正常基本安装：doctor 返回 0 并报告能力；有字幕可完成分析；仅实际需要语音识别时退出 4。"""
import json
from pathlib import Path

import av
import numpy as np
import pytest

from analysis_video import cli, manifest, stt
from analysis_video.errors import EXIT_DEPS, EXIT_OK, CliError

# 五句覆盖六秒中的五秒，满足字幕句数与覆盖率下限，确保测试实际走字幕路径。
SRT = "\n".join(f"{i + 1}\n00:00:0{i},200 --> 00:00:0{i + 1},200\n{i + 1}\ubc88\uc9f8 \ub300\uc0ac\n"
                for i in range(5))


@pytest.fixture(autouse=True)
def _no_ambient_backend_choice(monkeypatch):
    """清除 ANALYSIS_VIDEO_STT，避免机器环境覆盖测试后端选择。"""
    monkeypatch.delenv("ANALYSIS_VIDEO_STT", raising=False)


@pytest.fixture
def no_stt(monkeypatch):
    """通过 find_spec 模拟未安装后端，保留真实 resolve_backend 判定路径。"""
    monkeypatch.setattr(stt, "find_spec", lambda _module: None)


def _write_video(path: Path, seconds: float = 6.0, fps: int = 10) -> None:
    """短视频包含静音音轨，确保无字幕时实际调用 STT；不用有声素材，避免测试播放噪音。"""
    with av.open(str(path), "w") as out:
        vs = out.add_stream("libx264", rate=fps)
        vs.width, vs.height, vs.pix_fmt = 320, 180, "yuv420p"
        audio = out.add_stream("aac", rate=48000)
        audio.layout = "mono"

        for i in range(int(seconds * fps)):
            arr = np.full((180, 320, 3), 235, dtype=np.uint8)
            slide = i // (fps * 2)          # 每两秒切换画面。
            arr[30:120, 20 + slide * 70:100 + slide * 70] = 40
            frame = av.VideoFrame.from_ndarray(arr, format="rgb24")
            frame.pts = i
            for packet in vs.encode(frame):
                out.mux(packet)

        pcm = np.zeros(int(seconds * 48000), dtype=np.float32)
        resampler = av.AudioResampler(format="fltp", layout="mono", rate=48000)
        af = av.AudioFrame.from_ndarray(pcm.reshape(1, -1), format="flt", layout="mono")
        af.sample_rate = 48000
        for resampled in resampler.resample(af):
            for packet in audio.encode(resampled):
                out.mux(packet)
        for packet in audio.encode(None):
            out.mux(packet)
        for packet in vs.encode(None):
            out.mux(packet)


def _result(capsys) -> dict:
    """读取 stdout 唯一结果 JSON，与调用方一致。"""
    return json.loads(capsys.readouterr().out)


# 诊断报告可用能力。
def test_doctor_calls_a_missing_backend_a_capability_not_a_fault(no_stt, capsys):
    code = cli.main(["doctor"])

    result = _result(capsys)
    assert code == EXIT_OK, "可选后端缺失不表示环境损坏"
    assert result["ok"] is True and "error" not in result
    cap = result["capabilities"]["speech-recognition"]
    assert cap["available"] is False
    assert cap["installed_backends"] == [] and cap["resolved_backend"] is None
    # 缺失能力需附解决方法。
    assert "analysis-video[stt]" in cap["install"]
    assert cap["needed_for"]


def test_doctor_still_fails_when_a_required_library_is_gone(monkeypatch, capsys):
    """必需依赖缺失仍属于环境错误，退出码 4 未被取消。"""
    real = cli.find_spec
    monkeypatch.setattr(cli, "find_spec",
                        lambda module: None if module == "av" else real(module))

    code = cli.main(["doctor"])

    result = _result(capsys)
    assert code == EXIT_DEPS and result["ok"] is False
    assert result["error"]["kind"] == "core-deps-missing"
    assert "pyav" in result["error"]["message"]


# 有字幕时完整执行。
def test_a_subtitled_video_is_analysed_end_to_end_without_any_backend(
        tmp_path, no_stt, capsys):
    """无 STT 后端也可完成 split、transcribe、frames，并在 context 中保留对白。"""
    video = tmp_path / "lecture.mkv"
    _write_video(video)
    (tmp_path / "lecture.ko.srt").write_text(SRT, encoding="utf-8")

    code = cli.main(["analyze", str(video)])

    assert code == EXIT_OK
    result = _result(capsys)
    transcribe = next(s for s in result["stages"] if s["stage"] == "transcribe")
    assert transcribe["source_kind"] == "sidecar"
    assert transcribe["backend"] == "subtitle"
    context = Path(result["out_dir"]) / "runs" / "full" / "context.md"
    assert "1\ubc88\uc9f8 \ub300\uc0ac" in context.read_text(encoding="utf-8")


# 仅在真正需要后端时失败。
def test_a_video_without_subtitles_fails_at_the_moment_whisper_is_needed(
        tmp_path, no_stt, capsys):
    video = tmp_path / "lecture.mkv"
    _write_video(video)                      # 不提供字幕。

    code = cli.main(["analyze", str(video)])

    assert code == EXIT_DEPS
    error = _result(capsys)["error"]
    assert error["kind"] == "stt-backend-missing"
    # 提示中应包含可执行安装命令。
    assert "analysis-video[stt]" in error["hint"]
    # 同时提示提供字幕这一成本更低的解决方式。
    assert "字幕" in error["hint"]
    # 错误必须携带字幕不可用的回退原因，因为失败时尚未写入 transcript。
    assert any("视频旁" in note for note in error["details"]["notes"])
    # 验证 split 已完成，实际在 transcribe 阶段失败。
    state = manifest.load_state(Path(f"{video}.analysis"))
    assert manifest.is_done(state, "split")
    assert not manifest.is_done(state, "transcribe")


def test_naming_a_backend_that_is_not_installed_is_still_exit_4(no_stt):
    """显式指定未安装后端时停止，不静默换后端。"""
    with pytest.raises(CliError) as excinfo:
        stt.resolve_backend("mlx")

    assert excinfo.value.code == EXIT_DEPS
    assert excinfo.value.kind == "stt-backend-missing"
    assert "analysis-video[stt]" in excinfo.value.hint


def test_asking_which_backends_exist_never_raises(no_stt):
    """查询能力时即使不存在也不抛异常。"""
    assert stt.installed_backends() == ()
    assert stt.preferred_backend() is None
