"""install-skill 为智能体安装工具发现入口。支持 Claude Code 的个人 SKILL.md，以及通过 --agents-file 将 agent-guide 放入其他规则文件的标记区块。

Skill 只保留简短引导，不复制完整使用说明或数值默认值；运行时 agent-guide 才是唯一来源，避免安装快照与程序漂移。

仅显式调用此命令才写用户目录，其他命令不代为安装。所有写入通过 manifest.write_text_atomic 完成，避免损坏用户规则文件。"""
import os
import re
from pathlib import Path

from .errors import EXIT_INPUT, CliError
from .manifest import write_text_atomic
from .installation import REPOSITORY_URL

SKILL_NAME = "analysis-video"

# 标记不包含版本，避免升级重复插入；生成版本记录在区块内。
_BEGIN = f"<!-- {SKILL_NAME}:agent-guide BEGIN (自动生成 — 请勿直接修改) -->"
_END = f"<!-- {SKILL_NAME}:agent-guide END -->"
# 旧版安装区块仍可安全原地更新，不重复追加。
_LEGACY_BEGIN = '<!-- analysis-video:agent-guide BEGIN (\uc0dd\uc131\ub428 \u2014 \uc9c1\uc811 \uc218\uc815\ud558\uc9c0 \ub9c8\uc138\uc694) -->'

_SKILL_TEMPLATE = """\
---
name: analysis-video
description: >
  将教学视频、讲座或屏幕录制整理为 Agent 可读取的图文材料，
  按画面状态对应图片、显示时间和对白。
  用户提供本地视频路径，或要求视频分析、总结、幻灯片提取、
  教程笔记、字幕与对白整理时使用。
---

# analysis-video

读取工具生成的 `context.md`，其中包含画面、配图、时间范围和对应对白。

生成版本：analysis-video @VERSION@。

## 运行环境

优先遵循项目 AGENTS.md 等约定，使用项目指定的自动调度入口、环境和调用方式；没有约定时沿用现有安装。

下文和 `next.command` 中的 `analysis-video` 是工具入口。执行时套用项目的调用前缀，保留全部参数和标准输入，全程使用同一环境。例如 uv 项目可使用 `uv run --locked analysis-video ...`。

安装、更新或修复环境时，读取[维护说明](references/maintenance.md)，项目约定优先。

## 每次开始

1. 运行 `analysis-video agent-guide --topic workflow`，读取当前程序的工作流程；按任务需要用 `--topic` 读取 commands（命令）、subtitles（字幕）、frames（取帧）、outputs（产物）或 troubleshooting（诊断）。参数和默认值以当前指南为准。
2. 项目提供自动调度入口时优先使用它；否则运行 `analysis-video status <video>`，查看视频的处理状态和下一步。尚未分析的视频也可查询。

## 按 next 循环，直到完成

`context.md` 是分析素材，生成它后还需撰写并保存分析报告。每次返回的 `next` 指示下一步：

- `next.do == "run"`：先满足项目的转录等前置要求，再按项目的调用方式执行 `next.command`，读取新的 `next`。它只推进一个 AV 阶段，不取代项目调度。
- `next.do == "read"`：读取 `next.read` 中的文件，撰写让未看过视频的人也能理解的分析，再通过标准输入传给 `next.command`（末尾为 `review --write -`）。
- `next.do == "done"`：向用户汇报结果。

必须通过 `review` 保存报告。停在 `read` 会导致下次会话找不到分析结果，需要重新读取图片。

选择字幕时，读取 `analysis-video agent-guide --topic subtitles`。需要外部转录时，按 workflow 指南先完成 split，等字幕就绪后再完成一次图文对齐；转录仍在进行或失败时不提前运行完整 frames。无音轨或仅看画面的任务可直接使用 AV。

若任务已提供校对后的转录且要求随视频迁移，对 MP4 在同一次 `analyze` 加上 `--write-back --transcript PATH --subtitle-language LANG`。它会复用同语言内嵌字幕，只补缺失的轨道，并把分段写入源文件。原生章节保留，用户提供的字幕文件不会被工具删除。

## 图片预算

需要通览画面变化时，运行 `analysis-video contact-sheet <分析目录>`。按返回的 sheets 时间范围选页，必要时用 `--per-scene` 分组。拼图适合导航，录屏参数、字幕等细节按时间回看原图。拼图预算单列在 tokens_est 中。

`next.cost` 按缩略图估算阅读开销。`context.md` 链接指向原图；优先读 `cache/read/` 下的同名缩略图，缺失时运行 `analysis-video thumbnail <分析目录> frames/<文件名>.jpg`。需要细节时再读原图。旧版 Markdown 若直接链接 `read/`，沿用其链接。超出上下文预算时：

- **先少读图片。** `context.md` 标注了各画面的持续时间，可优先读取停留较久的画面。
- **再调整检测粒度。** 在 `analyze` 中提高 `--cut-area-threshold`，以减少图片、牺牲部分细节。默认值、建议值和取舍从 `agent-guide` 获取，本文件不保存这些数值。
- **不要为减少图片而提高 `--rate-threshold`，这会产生更多图片。** 该参数也影响画面稳定判断，提高后会截取更早、更繁杂的画面。提高 `--anchor-threshold` 节省有限，还可能漏掉重要画面。

重新检测会重写 `context.md`，旧报告将被标为过期，`next` 会要求重新分析。因此应在阅读前确定阈值。

分析目录可能比原视频更大，工具不会自动清理。`analysis-video clean <video>` 仅预览；指定 `--level cache` 才清理缓存，原图、报告和字幕保留。

## 使用约定

- 理解视频内容时读取 context.md，按需读取 JSON 和截图；不要读取 report.html，它是含内嵌媒体的用户查看页，仅向用户提供链接。明确调试 HTML 时除外。
- 工具在解析和补帧后自动生成或刷新 report.html；next.command 指向 report 时，执行它重建网页，无需重新解析。

- **只处理用户指定的视频。** `<video>` 是本地文件路径，工具不下载视频、不打开 URL。文件不存在时请用户提供，停止处理，不搜索相似文件代替。
- **按退出码判断结果。** 标准输出为一个 JSON 对象；标准错误为进度日志，不用作结构化结果解析。
- **使用 JSON 返回的绝对路径。** 可以从任意目录执行，读取返回的 `context.md`；`metadata.json` 是审计记录，无需通读。
- **退出码 4 表示缺少本次运行所需的环境能力。** 运行不带参数的 `analysis-video doctor` 排查，报告 `error.hint` 并按项目约定处理。`doctor` 能正常运行时会列出能力并返回 0。
"""


_MAINTENANCE_TEMPLATE = """\
# 维护说明

优先遵循项目 AGENTS.md 等约定。

工具或依赖不可用时，说明缺少的能力，按项目流程处理。诊断结果中的安装命令仅供参考，不代表应直接修改项目环境。

仅在用户要求时更新。从项目配置、工具元数据或 Python 环境确认安装方式和来源，不能仅凭 PATH 判断。程序环境与 Skill 目录独立，全局工具也可以生成项目级 Skill。

| 现有安装方式 | 运行方式 | 更新方式 |
| --- | --- | --- |
| uv tool | 使用该工具安装的 `analysis-video` 命令 | `uv tool upgrade analysis-video` |
| uv 项目依赖 | 在项目根目录使用 `uv run --locked analysis-video` | 先 `uv lock --upgrade-package analysis-video`，再 `uv sync --locked` |
| pip 环境 | 使用该环境的 `analysis-video` 命令 | 使用该环境的 Python 执行 `python -m pip install --upgrade "<原依赖声明>"` |
| uvx | 沿用 `uvx --from "<原依赖声明>" analysis-video` 调用 | 在 `--from` 前加 `--refresh`，刷新该次调用 |

保留原来源（包括 Git URL 和子目录）、可选依赖、版本约束、解释器及环境选项。同步 uv 项目时保留原先选用的可选依赖和依赖组。明确指定的版本或 Git 提交保持不变，除非用户要求修改；跟踪分支时，锁文件中的提交可在更新过程中推进。可编辑源码安装遵循其开发约定。无法确定安装方式、来源或目标目录时，先询问再修改。

更新后，用原环境的调用方式执行：

`analysis-video install-skill --dir "<原 Skills 父目录>"`

从已安装的 SKILL.md 确定父目录。例如 `.claude/skills/analysis-video/SKILL.md` 对应 `.claude/skills`；执行前解析为绝对路径，不依赖安装命令的默认目录。

重新生成会更新 `SKILL.md`、`references/maintenance.md` 和 `LICENSE`。随后用同一环境运行 `analysis-video --version` 和 `analysis-video doctor` 验证。

首次安装方式见[安装文档](@REPOSITORY_URL@/blob/main/docs/INSTALLATION.md)。
"""


def _skills_root() -> Path:
    """Claude Code 个人 Skill 目录，遵循 CLAUDE_CONFIG_DIR。"""
    configured = os.environ.get("CLAUDE_CONFIG_DIR")
    base = Path(configured).expanduser() if configured else Path.home() / ".claude"
    return base / "skills"


def render_skill(version: str) -> str:
    """将版本与 Git 安装源渲染到 Skill 模板。

安装后的 Skill 是无自动更新提醒的快照，因此不保存检测阈值等数值。实际参数由每次运行的 agent-guide 提供，保持与程序一致；版本号仅说明该快照由哪个版本生成。"""
    return (_SKILL_TEMPLATE.replace("@VERSION@", version)
            .replace("@REPOSITORY_URL@", REPOSITORY_URL))


def _license_text() -> str:
    """wheel 从包资源读取许可证；源码检出使用 core 包根目录的许可证。"""
    bundled = Path(__file__).with_name("LICENSE")
    source = Path(__file__).resolve().parents[2] / "LICENSE"
    return (bundled if bundled.is_file() else source).read_text(encoding="utf-8")


def render_maintenance() -> str:
    """生成按需读取的维护参考，随 Skill 一同安装。"""
    return _MAINTENANCE_TEMPLATE.replace("@REPOSITORY_URL@", REPOSITORY_URL)


def install_claude_skill(version: str, root: Path | None = None) -> dict:
    """写入 Skill、维护参考和许可证；补齐缺失文件，内容相同则不写。"""
    target_root = (root.expanduser() if root is not None else _skills_root()).resolve()
    path = target_root / SKILL_NAME / "SKILL.md"
    license_path = path.with_name("LICENSE")
    maintenance_path = path.parent / "references" / "maintenance.md"
    # 在任何写入前取得全部内容，许可证缺失时不留下新的半成品安装。
    documents = {path: render_skill(version), license_path: _license_text(),
                 maintenance_path: render_maintenance()}
    existed = path.exists()
    changed = False
    for target, body in documents.items():
        previous = target.read_text(encoding="utf-8") if target.exists() else None
        if previous != body:
            target.parent.mkdir(parents=True, exist_ok=True)
            write_text_atomic(target, body)
            changed = True
    return {"target": "claude-skill", "path": str(path),
            "license_path": str(license_path),
            "maintenance_path": str(maintenance_path),
            "action": ("updated" if existed else "created") if changed else "unchanged"}


def _marker_offsets(text: str, marker: str) -> list[int]:
    """返回所有标记的字符偏移；必须统计数量，不能只判断是否存在，理由见 install_agents_file。"""
    return [m.start() for m in re.finditer(re.escape(marker), text)]


def _line_of(text: str, offset: int) -> int:
    """将偏移转成从 1 开始的行号，便于用户在编辑器中定位。"""
    return text.count("\n", 0, offset) + 1


def install_agents_file(path: Path, version: str, guide: str) -> dict:
    """替换 AGENTS.md 等规则文件中的标记区块，不存在则追加。

避免重装不断重复追加说明。标记必须恰好一对且顺序正确，否则不写文件并返回输入错误、数量和行号。不能猜测修复残缺标记，否则下次替换可能吞掉用户正文。有效区块按字符偏移切片替换，不用正则替换字符串，避免反斜杠被重新解释。"""
    target = path.expanduser().resolve()
    block = f"{_BEGIN}\n<!-- analysis-video {version} -->\n\n{guide.strip()}\n\n{_END}\n"

    previous = target.read_text(encoding="utf-8") if target.exists() else None
    if previous is None:
        new, action = block, "created"
    else:
        begins = sorted(_marker_offsets(previous, _BEGIN) +
                        _marker_offsets(previous, _LEGACY_BEGIN))
        ends = _marker_offsets(previous, _END)
        if not begins and not ends:            # 尚无本工具区块，追加到末尾。
            separator = "" if previous.endswith("\n\n") else \
                ("\n" if previous.endswith("\n") else "\n\n")
            new, action = previous + separator + block, "appended"
        elif len(begins) == len(ends) == 1 and begins[0] < ends[0]:   # 恰有一对标记，替换对应区块。
            stop = ends[0] + len(_END)
            if previous[stop:stop + 1] == "\n":
                stop += 1
            new, action = previous[:begins[0]] + block + previous[stop:], "updated"
        else:                                  # 其余情况全部拒绝，避免破坏用户文档。
            raise CliError(
                EXIT_INPUT, "agents-file-markers",
                f"{target} 的生成区块标记不配对"
                f"（BEGIN {len(begins)} 个 / END {len(ends)} 个）。"
                "覆盖会丢失其间的内容，因此未写入任何数据。",
                hint="请修正为一对 BEGIN 和 END，且 BEGIN 在前，再"
                     "重新运行。也可删除整个生成区块后重试，程序会在文件末尾"
                     "重新追加。",
                details={
                    "begin": {"marker": _BEGIN, "count": len(begins),
                              "lines": [_line_of(previous, o) for o in begins]},
                    "end": {"marker": _END, "count": len(ends),
                            "lines": [_line_of(previous, o) for o in ends]},
                })

    if new == previous:
        return {"target": "agents-file", "path": str(target), "action": "unchanged"}

    target.parent.mkdir(parents=True, exist_ok=True)
    write_text_atomic(target, new)
    return {"target": "agents-file", "path": str(target), "action": action}
