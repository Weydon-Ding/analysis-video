"""测试语言代码规范化与等价判断；本工具只用它记录来源语言，不做排序。"""
import json
from pathlib import Path

import pytest
from analysis_video import cli, manifest
from analysis_video.subtitles import lang
from analysis_video import subtitles as sub
from analysis_video.subtitles.base import build_result, build_source

LOCALE_VARS = ("LC_ALL", "LC_MESSAGES", "LANG", "LANGUAGE")


@pytest.fixture(autouse=True)
def _no_ambient_locale(monkeypatch):
    """默认清除系统语言，避免测试结果依赖运行机器。"""
    for var in LOCALE_VARS:
        monkeypatch.delenv(var, raising=False)


# 系统语言解析。
@pytest.mark.parametrize("env, expected", [
    ({"LANG": "ko_KR.UTF-8"}, "ko"),
    ({"LANG": "en_US.UTF-8"}, "en"),
    ({"LANG": "ko_KR"}, "ko"),
    ({"LANG": "ko"}, "ko"),
    # C/POSIX 表示不假定语言。
    ({"LANG": "C"}, None),
    ({"LANG": "C.UTF-8"}, None),
    ({"LANG": "POSIX"}, None),
    ({"LANG": ""}, None),
    ({}, None),
    # LANGUAGE 为优先语言列表，取第一项。
    ({"LANGUAGE": "ko:en"}, "ko"),
    ({"LANG": "de_DE@euro"}, "de"),
])
def test_locale_is_parsed_down_to_the_language(env, expected):
    assert lang.from_locale(env) == expected


def test_the_first_set_variable_decides():
    """遵循 POSIX 优先级，LC_ALL=C 时不再读取低优先级 LANG。"""
    assert lang.from_locale({"LC_ALL": "en_US.UTF-8", "LANG": "ko_KR.UTF-8"}) == "en"
    assert lang.from_locale({"LC_ALL": "C", "LANG": "ko_KR.UTF-8"}) is None
    assert lang.from_locale({"LC_MESSAGES": "ja_JP.UTF-8", "LANG": "ko_KR"}) == "ja"


def test_the_environment_is_the_source_and_it_is_injectable(monkeypatch):
    """无显式环境参数时读取 os.environ，支持 monkeypatch 且不依赖 setlocale 状态。"""
    monkeypatch.setenv("LANG", "ko_KR.UTF-8")
    assert lang.from_locale() == lang.from_locale() == "ko"


# ─── ko ↔ kor ────────────────────────────────────────────────────────────
@pytest.mark.parametrize("a, b", [
    ("ko", "ko"), ("KO", "ko"), ("ko", "ko-KR"), ("ko_KR", "ko"),
    ("kor", "ko"), ("ko", "kor"), ("kor", "ko-KR"), ("deu", "de"),
    ("zh-Hans", "zh-Hant"),
])
def test_the_same_language_matches_across_standards(a, b):
    assert lang.matches(a, b)


@pytest.mark.parametrize("a, b", [
    ("ko", "en"), ("kor", "eng"), ("ko", None), (None, "ko"), (None, None),
    # 前缀规则不覆盖所有三字母别名；局限只影响排序，不淘汰候选。
    ("de", "ger"), ("zh", "chi"),
])
def test_what_the_prefix_rule_cannot_do(a, b):
    assert not lang.matches(a, b)


def test_normalize_only_touches_the_form():
    """只规范大小写与分隔符，保留来源声明的代码标准。"""
    assert lang.normalize("KO_kr") == "ko-kr"
    assert lang.normalize("kor") == "kor"      # 不改写为 ko。
    assert lang.normalize("") is None and lang.normalize(None) is None
