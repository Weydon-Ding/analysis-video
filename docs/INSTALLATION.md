# 安装与环境

需要 Python 3.11+。当前从 Git 仓库安装已推送的 `main` 分支；核心包位于 `packages/core`。已有项目优先遵循它的环境约定。

## uv 项目

在已有 Python 项目根目录执行：

```sh
uv add "analysis-video @ git+https://github.com/Weydon-Ding/analysis-video.git@main#subdirectory=packages/core"
uv run --locked analysis-video doctor
uv run --locked analysis-video analyze lecture.mp4
```

新建项目可先 `uv init`。已有 `pyproject.toml` 的项目无需重新初始化；拿到配置及锁文件后用 `uv sync --locked` 恢复环境。日常调用使用 `uv run --locked`，让运行版本与锁文件一致。

## 全局工具或临时运行

全局安装：

```sh
uv tool install "analysis-video @ git+https://github.com/Weydon-Ding/analysis-video.git@main#subdirectory=packages/core"
analysis-video doctor
```

临时运行：

```sh
uvx --from "analysis-video @ git+https://github.com/Weydon-Ding/analysis-video.git@main#subdirectory=packages/core" analysis-video analyze lecture.mp4
```

uvx 使用 uv 管理的工具环境。后续命令（包括返回的 `next.command`）都应沿用同一 `uvx --from …` 前缀。

已有 pip 环境也可使用该环境的 Python：

```sh
python -m pip install "analysis-video @ git+https://github.com/Weydon-Ding/analysis-video.git@main#subdirectory=packages/core"
```

## 转录与可选依赖

基础安装处理视频、已有字幕、JSON 和 HTML，无需语音模型。字幕读取规则见[字幕参考](../packages/core/src/analysis_video/guides/subtitles.md)。

仅 debug-report 的 PNG 图表需要可选依赖 viz；按已有环境方式添加 analysis-video[viz]，保持原 Git 来源。普通解析与 HTML 不依赖 matplotlib。

## 注册 Skill

在项目根目录、使用该项目环境执行：

```sh
uv run --locked analysis-video install-skill --dir ./.claude/skills
```

生成 `.claude/skills/analysis-video/SKILL.md`、`references/maintenance.md` 和 `LICENSE`。`--dir` 指 Skills 父目录。安装到个人目录时运行 `analysis-video install-skill`，默认使用 `~/.claude/skills`，也支持 `CLAUDE_CONFIG_DIR`。

程序环境与 Skill 目录独立；全局工具也能生成项目 Skill。自动发现取决于 Agent 的加载目录。Skill 按需读取程序指南，维护说明仅在安装、更新或修复时加载。项目 AGENTS.md 的环境约定优先。

不支持 Skill 的环境可运行 `analysis-video install-skill --agents-file AGENTS.md`，将完整指南写入成对标记区块；重装替换该区块，标记异常时不写入。此方式会增加规则文件长度。

## 更新

仅在准备更新时执行，继续使用原安装方式与来源：

| 方式 | 更新命令 |
| --- | --- |
| uv 项目 | `uv lock --upgrade-package analysis-video`，再 `uv sync --locked` |
| uv tool | `uv tool upgrade analysis-video` |
| uvx | 在原调用的 `--from` 前加 `--refresh` |
| pip | 原环境执行 `python -m pip install --upgrade "<原依赖声明>"` |

同步时保留原有依赖组及可选依赖；明确固定的版本或提交不会自动改成跟踪 main。更新程序后，使用原环境向原 Skills 父目录重新运行 `install-skill --dir`，再检查 `--version` 与 `doctor`。内容相同的文件不会重写，缺少的参考文件会补齐。

## 本地源码

修改仓库时使用 uv 工作区，具体同步与测试命令见[开发指南](DEVELOPMENT.md)。也可在选定的 pip 环境中从仓库根目录安装可编辑核心包：

```sh
python -m pip install -e ./packages/core
```

Git 安装不会包含尚未推送的本地修改。

## Web 查看与评估

解析后直接用浏览器打开 `runs/<run>/report.html`，无需额外安装或启动服务。标记、评估与曲线交互见[输出参考](../packages/core/src/analysis_video/guides/outputs.md#人工评估)。

## 平台限制

项目声明 Python 3.11+，已有依赖解析检查覆盖 3.11–3.14。以下是已有验证和当前依赖声明的限制，不代表所有硬件均经过完整运行测试；依赖升级后应重新检查。

- Windows x64、Linux x86_64 / ARM64、macOS Apple Silicon / Intel 均有基础安装路径。Windows ARM64 曾因缺少 OpenCV headless wheel 无法基础安装。
- PyAV wheel 提供所需解码组件，通常无需另装 FFmpeg 命令行程序。

安装失败时保留具体 Python、系统、依赖版本和错误信息。
