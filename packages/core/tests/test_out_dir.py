"""分析目录跟随用户路径：消除 cwd 依赖，但不解析符号链接。源文件同一性另由实际路径指纹判断，确保同一命令能找到已有状态继续执行。"""
import json
import os
from pathlib import Path

import pytest
from PIL import Image
from analysis_video import STATE_SCHEMA, cli, manifest
from analysis_video.errors import EXIT_INPUT, CliError


def test_relative_paths_are_pinned_to_absolute(tmp_path, monkeypatch):
    (tmp_path / "lecture.mkv").write_bytes(b"x")
    monkeypatch.chdir(tmp_path)

    out = manifest.resolve_out(manifest.check_video(Path("lecture.mkv")), None)

    assert out.is_absolute(), "cwd 不能成为隐藏基准，否则无法续跑"
    assert out.name == "lecture.analysis"


def test_symlinked_source_keeps_its_analysis_beside_the_link(tmp_path):
    """通过链接指定视频时，分析目录留在链接旁，不能移到实际文件旁导致重算。"""
    real, link = tmp_path / "real", tmp_path / "link"
    real.mkdir(), link.mkdir()
    (real / "L01.mkv").write_bytes(b"x")
    os.symlink(real / "L01.mkv", link / "lecture.mkv")

    video = manifest.check_video(link / "lecture.mkv")
    out = manifest.resolve_out(video, None)

    assert out == link / "lecture.analysis"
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


def test_same_stem_falls_back_only_when_the_short_directory_is_taken(tmp_path):
    first = tmp_path / "lesson.v2.mp4"
    second = tmp_path / "lesson.v2.mkv"
    first.touch()
    second.touch()
    short = tmp_path / "lesson.v2.analysis"
    fallback = tmp_path / "lesson.v2.mkv.analysis"
    assert manifest.resolve_out(first, None) == short
    manifest.save_state(short, {"source": {"path": str(first.resolve())}})
    assert manifest.resolve_out(first, None) == short
    assert manifest.resolve_out(second, None) == fallback
    manifest.save_state(fallback, {"source": {"path": str(second.resolve())}})
    short.rename(tmp_path / "previous.analysis")
    assert manifest.resolve_out(second, None) == fallback


def test_both_default_names_taken_requires_explicit_out(tmp_path, capsys):
    video = tmp_path / "unused.mkv"
    video.touch()
    (tmp_path / "unused.analysis").mkdir()
    (tmp_path / "unused.mkv.analysis").touch()

    assert cli.main(["status", str(video)]) == EXIT_INPUT
    assert json.loads(capsys.readouterr().out)["error"]["kind"] == "analysis-dir-conflict"
    custom = tmp_path / "custom"
    assert cli.main(["status", str(video), "--out", str(custom)]) == 0
    assert "--out" in json.loads(capsys.readouterr().out)["next"]["command"]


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


def test_thumbnail_rebuilds_only_the_selected_image_even_without_the_video(tmp_path, capsys):
    video, out_dir = _analyzed(tmp_path)
    video.unlink()
    context = out_dir / "context.md"
    context.write_text("![截图](frames/a.jpg)", encoding="utf-8")
    metadata = out_dir / "metadata.json"
    metadata.write_text(json.dumps({"images": {"long_edge": 128}}), encoding="utf-8")
    source = out_dir / "frames/a.jpg"
    source.parent.mkdir()
    Image.new("RGB", (320, 180)).save(source)
    Image.new("RGB", (320, 180)).save(source.with_name("b.jpg"))
    before = {path: path.read_bytes() for path in (context, metadata, source, out_dir / "state.json")}
    command = ["thumbnail", str(out_dir), "frames/a.jpg"]
    assert cli.main(command) == 0
    result = json.loads(capsys.readouterr().out)
    target = Path(result["image"])
    assert target == out_dir / "cache/read/a.jpg" and not result["reused"]
    with Image.open(target) as image:
        assert image.size == (128, 72)
    assert sorted(target.parent.iterdir()) == [target]
    assert cli.main(command) == 0
    assert json.loads(capsys.readouterr().out)["reused"]
    assert all(path.read_bytes() == original for path, original in before.items())
    assert cli.main([*command[:-1], "frames/../a.jpg"]) == EXIT_INPUT
    assert json.loads(capsys.readouterr().out)["error"]["kind"] == "invalid-frame-image"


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
