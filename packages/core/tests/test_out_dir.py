"""分析目录跟随用户路径：消除 cwd 依赖，但不解析符号链接。源文件同一性另由实际路径指纹判断，确保同一命令能找到已有状态继续执行。"""
import json
import os
from pathlib import Path

import pytest
from analysis_video import STATE_SCHEMA, cli, manifest
from analysis_video.errors import EXIT_INPUT, CliError


def test_relative_paths_are_pinned_to_absolute(tmp_path, monkeypatch):
    (tmp_path / "lecture.mkv").write_bytes(b"x")
    monkeypatch.chdir(tmp_path)

    out = manifest.resolve_out(manifest.check_video(Path("lecture.mkv")), None)

    assert out.is_absolute(), "cwd 不能成为隐藏基准，否则无法续跑"
    assert out.name == "lecture.mkv.analysis"


def test_symlinked_source_keeps_its_analysis_beside_the_link(tmp_path):
    """通过链接指定视频时，分析目录留在链接旁，不能移到实际文件旁导致重算。"""
    real, link = tmp_path / "real", tmp_path / "link"
    real.mkdir(), link.mkdir()
    (real / "L01.mkv").write_bytes(b"x")
    os.symlink(real / "L01.mkv", link / "lecture.mkv")

    video = manifest.check_video(link / "lecture.mkv")
    out = manifest.resolve_out(video, None)

    assert out == link / "lecture.mkv.analysis"
    assert not str(out).startswith(str(real)), "不能将链接替换成实际文件路径"


def test_explicit_out_follows_the_same_rule(tmp_path):
    real, link = tmp_path / "real", tmp_path / "link"
    real.mkdir(), link.mkdir()
    (real / "here").mkdir()
    os.symlink(real / "here", link / "there")

    out = manifest.resolve_out(tmp_path / "lecture.mkv", link / "there")

    assert out == link / "there"


def test_hint_omits_out_when_it_is_the_default(tmp_path):
    """提示是否需要 --out 使用与 resolve_out 相同的规范化规则。"""
    real, link = tmp_path / "real", tmp_path / "link"
    real.mkdir(), link.mkdir()
    (real / "L01.mkv").write_bytes(b"x")
    os.symlink(real / "L01.mkv", link / "lecture.mkv")
    video = manifest.check_video(link / "lecture.mkv")

    assert "--out" not in cli.stage_command("split", video, manifest.resolve_out(video, None))
    assert "--out" in cli.stage_command("split", video, tmp_path / "elsewhere")


# 支持以分析目录指定目标。
def _analyzed(tmp_path: Path) -> tuple[Path, Path]:
    video = tmp_path / "lecture.mkv"
    video.write_bytes(b"video")
    out_dir = tmp_path / "lecture.mkv.analysis"
    out_dir.mkdir()
    (out_dir / "state.json").write_text(json.dumps({
        "schema": STATE_SCHEMA, "stages": {},
        "source": {"path": str(video), "size": video.stat().st_size},
    }), encoding="utf-8")
    return video, out_dir


def test_an_analysis_directory_resolves_to_the_same_pair_as_its_video(tmp_path):
    """完成后的 status/report/frame/clean 接受产物目录，不能再次追加 .analysis。"""
    video, out_dir = _analyzed(tmp_path)

    assert manifest.resolve_target(out_dir) == (video, out_dir)
    assert manifest.resolve_target(video) == (video, out_dir)


def test_a_directory_without_state_is_not_an_analysis(tmp_path):
    plain = tmp_path / "videos"
    plain.mkdir()

    with pytest.raises(CliError) as e:
        manifest.resolve_target(plain)

    assert e.value.kind == "not-analyzed" and e.value.code == EXIT_INPUT


def test_a_directory_whose_source_is_gone_says_so(tmp_path):
    """只移动产物、源视频缺失时应在入口明确报错。"""
    video, out_dir = _analyzed(tmp_path)
    video.unlink()

    with pytest.raises(CliError) as e:
        manifest.resolve_target(out_dir)

    assert e.value.kind == "source-missing"
    assert str(video) in str(e.value)


def test_a_directory_and_out_together_is_refused(tmp_path):
    """目录目标与 --out 不能指向不同输出位置，避免静默忽略一方。"""
    _video, out_dir = _analyzed(tmp_path)

    with pytest.raises(CliError) as e:
        manifest.resolve_target(out_dir, tmp_path / "elsewhere")

    assert e.value.kind == "target-conflict"
    # 重复指定同一位置不构成矛盾。
    assert manifest.resolve_target(out_dir, out_dir)[1] == out_dir


def test_status_answers_about_the_directory_it_was_given(tmp_path, capsys):
    """验证所有视频命令共用目标解析，以真实 status 调用代表测试。"""
    _video, out_dir = _analyzed(tmp_path)

    assert cli.main(["status", str(out_dir)]) == 0
    assert json.loads(capsys.readouterr().out)["out_dir"] == str(out_dir)
