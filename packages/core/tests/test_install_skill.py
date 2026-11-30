"""测试 install-skill 幂等、安全标记处理与原子写入。所有安装仅指向 tmp_path，不写真实用户目录；残缺标记不得导致用户文档被覆盖。"""
import json
import re
from pathlib import Path

import pytest
import yaml

from analysis_video import frames, manifest, skill
from analysis_video.agent_guide import GUIDE
from analysis_video.cli import main
from analysis_video.errors import EXIT_INPUT, CliError

VERSION = "9.9.9"


def test_legacy_marker_is_replaced_without_losing_user_content(tmp_path):
    path = tmp_path / "AGENTS.md"
    path.write_text(f"前言\n{skill._LEGACY_BEGIN}\n旧指南\n{skill._END}\n后记\n",
                    encoding="utf-8")
    assert skill.install_agents_file(path, VERSION, "新指南")["action"] == "updated"
    text = path.read_text(encoding="utf-8")
    assert text.startswith("前言\n") and text.endswith("后记\n")
    assert skill._LEGACY_BEGIN not in text and text.count(skill._BEGIN) == 1
    assert skill.install_agents_file(path, VERSION, "新指南")["action"] == "unchanged"


def test_mixed_legacy_and_current_markers_are_rejected(tmp_path):
    path = tmp_path / "AGENTS.md"
    text = f"{skill._LEGACY_BEGIN}\n用户内容\n{skill._BEGIN}\n{skill._END}\n"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(CliError):
        skill.install_agents_file(path, VERSION, "新指南")
    assert path.read_text(encoding="utf-8") == text


# Claude Code 个人 Skill。

def test_creates_skill_then_reports_unchanged(tmp_path):
    root = tmp_path / "skills"
    first = skill.install_claude_skill(VERSION, root)
    assert first["action"] == "created"

    path = tmp_path / "skills" / "analysis-video" / "SKILL.md"
    assert path.exists()
    assert first["path"] == str(path.resolve())

    again = skill.install_claude_skill(VERSION, root)
    assert again["action"] == "unchanged"


def test_skill_has_frontmatter_with_the_name_the_loader_keys_on(tmp_path):
    """使用 YAML 解析器验证 frontmatter，不仅检查子串，避免语法损坏但测试通过。"""
    path = skill.install_claude_skill(VERSION, tmp_path)["path"]
    text = open(path, encoding="utf-8").read()
    assert text.startswith("---\n"), "加载器要求以 YAML frontmatter 开头"

    front = yaml.safe_load(text.split("---", 2)[1])
    assert isinstance(front, dict), "frontmatter 必须为一个映射"
    assert front["name"] == skill.SKILL_NAME
    # description 是加载器判断何时使用 Skill 的依据。
    assert front["description"].strip(), "空 description 无法触发 Skill"
    assert set(front) == {"name", "description"}, \
        "不增加加载器未知键"


def test_skill_points_at_agent_guide_instead_of_copying_it(tmp_path):
    """Skill 不复制完整指南，以免程序升级后两份文档漂移。"""
    path = skill.install_claude_skill(VERSION, tmp_path)["path"]
    text = open(path, encoding="utf-8").read()
    assert "agent-guide" in text
    # Skill 不应包含指南的完整正文片段。
    assert "## Shared options" not in text
    # 选项目录由指南管理，Skill 不重复维护。
    for flag in ("--out", "--range", "--run", "--model", "--force"):
        assert flag not in text, f"{flag} 只应在 agent-guide 中维护"
    assert len(text) < len(GUIDE) / 2, "Skill 应为简短引导"


def test_no_number_reaches_the_skill_the_version_line_excepted(tmp_path):
    """Skill 是安装快照，不包含易过期的数值；实际值由运行时 agent-guide 提供。版本号仅记录快照来源，可保留。"""
    text = open(skill.install_claude_skill(VERSION, tmp_path)["path"],
                encoding="utf-8").read()
    assert VERSION in text, "须保留版本，以识别旧快照"
    body = "\n".join(ln for ln in text.splitlines() if VERSION not in ln)

    assert str(frames.DEFAULT_CUT_AREA_THRESHOLD) not in body
    assert str(frames.RECOMMENDED_CUT_AREA_THRESHOLD) not in body
    for pattern, what in ((r"\d\.\d", "如 0.002 的阈值"),
                          (r"\d\s*%", "如 95% 的实测比例"),
                          (r"\d+\s*[-–]\s*\d+", "如 17-43 的实测范围")):
        found = re.search(pattern, body)
        assert found is None, \
            f"仍含 {what}（{found.group(0)!r}），数值应由 agent-guide 提供"
    assert re.search(r"@[A-Z_]+@", text) is None, "仍有未替换占位符"


def test_the_budget_advice_delegates_values_but_keeps_the_trap_warning(tmp_path):
    """删除数值仍需保留方向性建议，特别是提高 rate 阈值可能增加图片，不能误导预算调整。"""
    text = open(skill.install_claude_skill(VERSION, tmp_path)["path"],
                encoding="utf-8").read()

    assert "--cut-area-threshold" in text, "应说明调整哪个参数"
    assert "--rate-threshold" in text and "更多图片" in text
    # 明确从何处获取参数值，避免智能体猜测。
    budget = text.split("## 图片预算", 1)[1]
    assert "agent-guide" in budget


def test_version_is_recorded_so_a_stale_copy_is_identifiable(tmp_path):
    path = skill.install_claude_skill(VERSION, tmp_path)["path"]
    assert VERSION in open(path, encoding="utf-8").read()


def test_claude_config_dir_is_honoured(tmp_path, monkeypatch):
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "cfg"))
    result = skill.install_claude_skill(VERSION)
    assert result["path"].startswith(str((tmp_path / "cfg" / "skills").resolve()))


def test_default_root_is_the_home_skill_dir(tmp_path, monkeypatch):
    """测试默认个人路径，仅替换 Path.home 后计算路径，不实际安装到用户主目录。"""
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
    monkeypatch.setattr(skill.Path, "home", classmethod(lambda cls: tmp_path))

    assert skill._skills_root() == tmp_path / ".claude" / "skills"
    assert not (tmp_path / ".claude").exists(), "只计算路径，不创建目录"


def test_installs_license_and_does_not_rewrite_identical_files(tmp_path):
    result = skill.install_claude_skill(VERSION, tmp_path)
    path = Path(result["path"])
    license_path = Path(result["license_path"])
    expected = Path(__file__).resolve().parents[1] / "LICENSE"
    assert license_path.parent == path.parent
    assert license_path.read_text(encoding="utf-8") == expected.read_text(encoding="utf-8")
    maintenance_path = Path(result["maintenance_path"])
    assert maintenance_path.read_text(encoding="utf-8") == skill.render_maintenance()
    files = (path, license_path, maintenance_path)
    timestamps = tuple(p.stat().st_mtime_ns for p in files)
    assert skill.install_claude_skill(VERSION, tmp_path)["action"] == "unchanged"
    assert timestamps == tuple(p.stat().st_mtime_ns for p in files)


def test_installed_skill_reference_links_resolve(tmp_path):
    result = skill.install_claude_skill(VERSION, tmp_path)
    path = Path(result["path"])
    links = re.findall(r"\]\((references/[^)]+)\)", path.read_text(encoding="utf-8"))
    targets = [(path.parent / link).resolve() for link in links]
    assert Path(result["maintenance_path"]) in targets
    for target in targets:
        assert target.is_relative_to(path.parent)
        assert target.is_file()
        assert not re.search(r"@[A-Z_]+@", target.read_text(encoding="utf-8"))


@pytest.mark.parametrize("result_key", ["license_path", "maintenance_path"])
@pytest.mark.parametrize("old_content", [None, "outdated content"])
def test_repairs_support_file_without_rewriting_skill(tmp_path, result_key, old_content):
    result = skill.install_claude_skill(VERSION, tmp_path)
    path = Path(result["path"])
    support_path = Path(result[result_key])
    original = support_path.read_text(encoding="utf-8")
    timestamp = path.stat().st_mtime_ns
    if old_content is None:
        support_path.unlink()
    else:
        support_path.write_text(old_content, encoding="utf-8")
    assert skill.install_claude_skill(VERSION, tmp_path)["action"] == "updated"
    assert path.stat().st_mtime_ns == timestamp
    assert support_path.read_text(encoding="utf-8") == original
    assert skill.install_claude_skill(VERSION, tmp_path)["action"] == "unchanged"


def test_missing_source_license_does_not_create_installation(tmp_path, monkeypatch):
    def missing():
        raise FileNotFoundError("missing license")
    monkeypatch.setattr(skill, "_license_text", missing)
    with pytest.raises(FileNotFoundError):
        skill.install_claude_skill(VERSION, tmp_path)
    assert not (tmp_path / skill.SKILL_NAME).exists()


@pytest.mark.parametrize("failed_file", ["SKILL.md", "LICENSE", "maintenance.md"])
def test_failed_write_can_be_completed_by_rerunning(tmp_path, monkeypatch, failed_file):
    write = skill.write_text_atomic

    def fail_target(path, text):
        if path.name == failed_file:
            raise OSError("写入失败")
        write(path, text)

    monkeypatch.setattr(skill, "write_text_atomic", fail_target)
    with pytest.raises(OSError):
        skill.install_claude_skill(VERSION, tmp_path)
    monkeypatch.setattr(skill, "write_text_atomic", write)
    result = skill.install_claude_skill(VERSION, tmp_path)
    assert Path(result["path"]).read_text(encoding="utf-8") == skill.render_skill(VERSION)
    assert Path(result["license_path"]).read_text(encoding="utf-8") == skill._license_text()
    assert Path(result["maintenance_path"]).read_text(encoding="utf-8") == skill.render_maintenance()
    assert skill.install_claude_skill(VERSION, tmp_path)["action"] == "unchanged"


# 规则文件，如 AGENTS.md。

def test_agents_file_created_when_absent(tmp_path):
    target = tmp_path / "AGENTS.md"
    result = skill.install_agents_file(target, VERSION, GUIDE)
    assert result["action"] == "created"
    text = target.read_text(encoding="utf-8")
    assert "## Shared options" in text, "规则文件包含完整指南"


def test_existing_content_is_preserved_and_block_appended(tmp_path):
    target = tmp_path / "AGENTS.md"
    target.write_text("# \ub0b4 \uaddc\uce59\n\n\uac74\ub4dc\ub9ac\uc9c0 \ub9d0 \uac83.\n", encoding="utf-8")

    result = skill.install_agents_file(target, VERSION, GUIDE)
    assert result["action"] == "appended"
    text = target.read_text(encoding="utf-8")
    assert "# \ub0b4 \uaddc\uce59" in text and "\uac74\ub4dc\ub9ac\uc9c0 \ub9d0 \uac83." in text


def test_rerunning_replaces_the_block_and_never_accumulates(tmp_path):
    target = tmp_path / "AGENTS.md"
    target.write_text("\uc11c\ub450\n", encoding="utf-8")
    skill.install_agents_file(target, VERSION, GUIDE)
    once = target.read_text(encoding="utf-8")

    # 新版本重装只替换已有区块，不追加重复内容。
    result = skill.install_agents_file(target, "9.9.10", GUIDE)
    assert result["action"] == "updated"
    twice = target.read_text(encoding="utf-8")

    assert twice.count(skill._BEGIN) == 1
    assert twice.count(skill._END) == 1
    assert "9.9.10" in twice and VERSION not in twice
    assert twice.count("## Shared options") == once.count("## Shared options") == 1
    assert twice.startswith("\uc11c\ub450\n")


def test_unchanged_when_nothing_differs(tmp_path):
    target = tmp_path / "AGENTS.md"
    skill.install_agents_file(target, VERSION, GUIDE)
    assert skill.install_agents_file(target, VERSION, GUIDE)["action"] == "unchanged"


def _orphaned(tmp_path, keep: str) -> tuple:
    """构造仅剩一侧标记的规则文件，keep 指定保留哪侧。"""
    target = tmp_path / "AGENTS.md"
    target.write_text(f"# \ub0b4 \uaddc\uce59\n\n\uac74\ub4dc\ub9ac\uc9c0 \ub9d0 \uac83.\n\n{keep}\n\n\ub9c8\uc9c0\ub9c9 \uc904.\n",
                      encoding="utf-8")
    return target, target.read_text(encoding="utf-8")


@pytest.mark.parametrize("keep, counts", [
    (skill._BEGIN, (1, 0)),   # 模拟用户删掉 END 或编辑中断。
    (skill._END, (0, 1)),     # 模拟 BEGIN 被截断。
])
def test_orphan_marker_aborts_instead_of_eating_the_users_document(tmp_path, keep, counts):
    """残缺标记必须不写并返回退出码 2。旧行为先追加，再次运行会从孤立 BEGIN 匹配到新 END，吞掉中间用户文档；测试锁定拒绝行为及定位信息。"""
    target, before = _orphaned(tmp_path, keep)

    with pytest.raises(CliError) as caught:
        skill.install_agents_file(target, VERSION, GUIDE)

    err = caught.value
    assert err.code == EXIT_INPUT
    assert target.read_text(encoding="utf-8") == before, "不得写入任何字符"
    assert [p.name for p in tmp_path.iterdir()] == ["AGENTS.md"], \
        "不得留下临时文件"

    # 错误需说明数量和位置，帮助用户自行修复。
    payload = err.as_json()["error"]
    assert payload["details"]["begin"]["count"] == counts[0]
    assert payload["details"]["end"]["count"] == counts[1]
    lines = payload["details"]["begin"]["lines"] + payload["details"]["end"]["lines"]
    assert lines == [5], "应指出剩余标记的行号"
    assert payload["hint"]


def test_the_run2_that_destroyed_the_file_can_no_longer_happen(tmp_path):
    """完整复现连续两次安装；第一次即拒绝，第二次也不能破坏文档。"""
    target, before = _orphaned(tmp_path, skill._BEGIN)

    for _ in range(2):   # 两次执行都在同处拒绝。
        with pytest.raises(CliError):
            skill.install_agents_file(target, VERSION, GUIDE)

    after = target.read_text(encoding="utf-8")
    assert after == before
    assert "\uac74\ub4dc\ub9ac\uc9c0 \ub9d0 \uac83." in after and "\ub9c8\uc9c0\ub9c9 \uc904." in after


def test_markers_in_the_wrong_order_are_refused(tmp_path):
    """即使一对标记数量正确，END 在前也必须报错，不能虚报 unchanged。"""
    target = tmp_path / "AGENTS.md"
    broken = f"{skill._END}\n\n\ub0b4 \uaddc\uce59\n\n{skill._BEGIN}\n"
    target.write_text(broken, encoding="utf-8")

    with pytest.raises(CliError) as caught:
        skill.install_agents_file(target, VERSION, GUIDE)
    assert caught.value.code == EXIT_INPUT
    assert target.read_text(encoding="utf-8") == broken


def test_two_complete_blocks_are_also_refused(tmp_path):
    """多对标记也不安全，不能只替换第一对后留下不同版本副本。"""
    target = tmp_path / "AGENTS.md"
    skill.install_agents_file(target, VERSION, GUIDE)
    doubled = target.read_text(encoding="utf-8") * 2
    target.write_text(doubled, encoding="utf-8")

    with pytest.raises(CliError) as caught:
        skill.install_agents_file(target, "9.9.10", GUIDE)
    assert caught.value.code == EXIT_INPUT
    assert target.read_text(encoding="utf-8") == doubled


def test_a_failed_write_leaves_the_previous_file_whole(tmp_path, monkeypatch):
    """验证原子写性质：替换失败后原文件必须完整，不留下截断的用户规则或 Skill。"""
    target = tmp_path / "AGENTS.md"
    target.write_text("# \ub0b4 \uaddc\uce59\n\n\uac74\ub4dc\ub9ac\uc9c0 \ub9d0 \uac83.\n", encoding="utf-8")
    before = target.read_text(encoding="utf-8")

    def boom(src, dst):
        raise OSError("替换失败")

    monkeypatch.setattr(manifest.os, "replace", boom)
    with pytest.raises(OSError):
        skill.install_agents_file(target, VERSION, GUIDE)

    assert target.read_text(encoding="utf-8") == before


def test_damage_inside_the_block_is_repaired_not_duplicated(tmp_path):
    target = tmp_path / "AGENTS.md"
    skill.install_agents_file(target, VERSION, GUIDE)
    target.write_text(
        target.read_text(encoding="utf-8").replace("## Shared options", "[损坏]", 1),
        encoding="utf-8")

    assert skill.install_agents_file(target, VERSION, GUIDE)["action"] == "updated"
    text = target.read_text(encoding="utf-8")
    assert "[损坏]" not in text
    assert text.count(skill._BEGIN) == 1


# CLI 集成。

@pytest.mark.parametrize("argv_tail, expect_key", [
    (["--dir", "SKILLS"], "claude-skill"),
    (["--agents-file", "AGENTS.md"], "agents-file"),
])
def test_cli_connects_both_modes_and_reports_json(tmp_path, capsys, argv_tail, expect_key):
    tail = [str(tmp_path / a) if a in ("SKILLS", "AGENTS.md") else a for a in argv_tail]
    assert main(["install-skill", *tail]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is True
    assert payload["target"] == expect_key
    assert payload["action"] == "created"
    assert payload["path"].startswith(str(tmp_path.resolve()))
    if expect_key == "claude-skill":
        assert Path(payload["license_path"]).is_file()
        assert Path(payload["maintenance_path"]).is_file()
    else:
        assert "license_path" not in payload
        assert "maintenance_path" not in payload


def test_cli_reports_broken_markers_as_an_input_error(tmp_path, capsys):
    """标记不匹配属于输入文件状态，返回退出码 2，遵循调用方按退出码分支的契约。"""
    target, before = _orphaned(tmp_path, skill._BEGIN)

    assert main(["install-skill", "--agents-file", str(target)]) == EXIT_INPUT
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is False
    assert payload["error"]["kind"] == "agents-file-markers"
    assert payload["error"]["details"]["begin"]["count"] == 1
    assert target.read_text(encoding="utf-8") == before
