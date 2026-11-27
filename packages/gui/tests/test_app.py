"""GUI 启动与核心共用输入及格式验证，无论视频或目录入口，都须明确拒绝不兼容产物。"""
import json

import pytest
from analysis_video import STATE_SCHEMA
from analysis_video_gui import app

OLD_STATE_SCHEMA = "analysis-video/state@1"


def _analysis_dir(tmp_path, schema):
    video = tmp_path / "lecture.mkv"
    video.write_bytes(b"video")
    out_dir = tmp_path / "lecture.mkv.analysis"
    out_dir.mkdir()
    state = {"stages": {}, "source": {"path": str(video), "size": video.stat().st_size}}
    if schema is not None:
        state["schema"] = schema
    (out_dir / "state.json").write_text(json.dumps(state), encoding="utf-8")
    return video, out_dir


@pytest.mark.parametrize("schema", [OLD_STATE_SCHEMA, None])
def test_an_old_analysis_directory_is_refused(tmp_path, schema):
    _video, out_dir = _analysis_dir(tmp_path, schema)

    with pytest.raises(SystemExit) as e:
        app._resolve(out_dir)

    assert out_dir.name in str(e.value)
    assert STATE_SCHEMA in str(e.value), "应说明缺少什么，才能采取措施"


def test_the_video_path_is_not_a_way_around_the_check(tmp_path):
    """视频入口最终也读取旁边分析目录，须执行相同验证。"""
    video, _out_dir = _analysis_dir(tmp_path, OLD_STATE_SCHEMA)

    with pytest.raises(SystemExit) as e:
        app._resolve(video)

    assert STATE_SCHEMA in str(e.value)


def test_a_video_without_any_analysis_still_opens(tmp_path):
    """未分析视频仍可用播放器打开，并显示无产物提示。"""
    video = tmp_path / "lecture.mkv"
    video.write_bytes(b"video")

    resolved, out_dir = app._resolve(video)

    assert resolved == video
    assert out_dir == tmp_path / "lecture.mkv.analysis"


def test_a_current_analysis_directory_resolves_to_its_source(tmp_path):
    video, out_dir = _analysis_dir(tmp_path, STATE_SCHEMA)

    assert app._resolve(out_dir) == (video, out_dir)
