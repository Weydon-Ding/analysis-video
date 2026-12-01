"""验证 agent-guide 完整覆盖解析器选项；文档值引用常量，防止智能体看不到新选项或读到过期默认值。"""
import argparse
import re

import pytest

from analysis_video.agent_guide import GUIDE, TOPICS, render
from analysis_video.cli import build_parser, main
from analysis_video.frames import (DEFAULT_ANCHOR_THRESHOLD,
                                   DEFAULT_CUT_AREA_THRESHOLD,
                                   DEFAULT_RATE_THRESHOLD)
from analysis_video.stt import BACKENDS
from analysis_video.stt.base import DEFAULT_MODEL, MODEL_SIZES


def _subcommands() -> dict[str, argparse.ArgumentParser]:
    for action in build_parser()._actions:
        if isinstance(action, argparse._SubParsersAction):
            return dict(action.choices)
    raise AssertionError("解析器没有子命令")


def _section(name: str) -> str:
    """提取以命令名标题开头的文档章节。"""
    for chunk in GUIDE.split("\n### "):
        if chunk.startswith(f"{name} —"):
            return chunk
    raise AssertionError(f"指南缺少 {name} 命令章节")


SUBCOMMANDS = _subcommands()


@pytest.mark.parametrize("name", sorted(SUBCOMMANDS))
def test_every_subcommand_has_a_section_with_its_synopsis(name):
    section = _section(name)
    takes_video = any(a.dest == "video" for a in SUBCOMMANDS[name]._actions)
    synopsis = f"analysis-video {name} <video>" if takes_video else f"analysis-video {name}"
    assert synopsis in section, f"{name} 章节缺少调用形式 {synopsis}"


@pytest.mark.parametrize("name", sorted(SUBCOMMANDS))
def test_every_option_appears_in_its_command_section(name):
    """选项必须出现在对应命令章节，不仅是文档其他位置。"""
    section = _section(name)
    for action in SUBCOMMANDS[name]._actions:
        for flag in action.option_strings:
            if flag in ("-h", "--help"):
                continue
            assert flag in section, f"{name} 的 {flag} 未在指南说明"


@pytest.mark.parametrize("name", sorted(SUBCOMMANDS))
def test_every_choice_value_is_documented(name):
    for action in SUBCOMMANDS[name]._actions:
        for choice in action.choices or ():
            assert str(choice) in GUIDE, \
                f"{name} {action.option_strings} 的选项 {choice} 未在指南说明"


def test_global_options_are_documented():
    assert "--version" in GUIDE
    assert "--help" in GUIDE


def test_defaults_come_from_the_constants_not_from_prose():
    for value in (DEFAULT_MODEL, *MODEL_SIZES, "auto", *BACKENDS,
                  DEFAULT_ANCHOR_THRESHOLD, DEFAULT_RATE_THRESHOLD,
                  DEFAULT_CUT_AREA_THRESHOLD):
        assert str(value) in GUIDE, f"默认值 {value} 未在指南反映"


def test_no_placeholder_is_left_unrendered():
    leftover = re.findall(r"@[A-Z_]+@", GUIDE)
    assert not leftover, f"未替换的占位符：{leftover}"


@pytest.mark.parametrize("topic", TOPICS)
def test_cli_can_read_each_topic_without_loading_other_chapters(topic, capsys):
    assert main(["agent-guide", "--topic", topic]) == 0
    output = capsys.readouterr().out
    assert output == render(topic)
    assert output.strip() in GUIDE
    assert len(output) < len(GUIDE)
    assert not re.findall(r"@[A-Z_]+@", output)
    if topic == "workflow":
        assert "ANALYSIS_VIDEO_ASR_API_KEY" not in output
        assert "--topic" in output


def test_default_guide_remains_the_full_document(capsys):
    assert main(["agent-guide"]) == 0
    assert capsys.readouterr().out == GUIDE
    assert GUIDE == "\n\n".join(render(topic).strip() for topic in TOPICS) + "\n"


def test_invalid_topic_is_a_usage_error(capsys):
    import json
    assert main(["agent-guide", "--topic", "../README"]) == 2
    assert json.loads(capsys.readouterr().out)["ok"] is False


def test_cache_filenames_match_the_real_ones():
    """布局图中的缓存文件名必须与实际一致。"""
    from analysis_video import frames as frames_mod
    src = frames_mod.__file__
    assert "detect_signals.npz" in GUIDE
    assert "detect_adaptive.json" in GUIDE
    with open(src, encoding="utf-8") as f:
        code = f.read()
    assert 'cache = out_dir / "detect_signals.npz"' in code
    assert 'cache = out_dir / "detect_adaptive.json"' in code
