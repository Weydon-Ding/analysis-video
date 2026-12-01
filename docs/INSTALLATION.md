# 安装与环境

需要 Python 3.11+。当前从 Git 仓库安装已推送的 `main` 分支；两个包分别位于 `packages/core` 和 `packages/gui`。已有项目优先遵循它的环境约定。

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

## 可选依赖

| 可选项 | 用途 |
| --- | --- |
| 基础安装 | 视频解码、字幕、画面处理、HTML，以及远程 ASR |
| `stt` | 按平台安装本地 Whisper 后端 |
| `stt-fwhisper` | 显式使用 faster-whisper，包括 Apple Silicon 上的交叉验证 |
| `cuda` | 安装本地语音识别及 NVIDIA 运行库，仍需系统驱动 |
| `viz` | `debug-report` 的 PNG 检测信号图 |

可选依赖写在包名后，保持同一 Git 来源。例如 uv 项目添加本地语音识别：

```sh
uv add "analysis-video[stt] @ git+https://github.com/Weydon-Ding/analysis-video.git@main#subdirectory=packages/core"
```

可组合为 `[stt,viz]`，全局工具和 pip 采用相同依赖声明。已有安装更新时保留原有可选项。字幕、本地模型、远程服务配置统一见[转录参考](../packages/core/src/analysis_video/guides/transcription.md)，或运行 `analysis-video agent-guide --topic transcription`。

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

需要本地语音识别时使用 `python -m pip install -e "./packages/core[stt]"`。Git 安装不会包含尚未推送的本地修改。

## 可选 GUI

GUI 读取已生成的分析目录，不运行解析。安装时同时指定核心来源：

```sh
uv tool install --with "analysis-video @ git+https://github.com/Weydon-Ding/analysis-video.git@main#subdirectory=packages/core" "analysis-video-gui @ git+https://github.com/Weydon-Ding/analysis-video.git@main#subdirectory=packages/gui"
analysis-video-gui lecture.mp4.analysis
```

更新用 `uv tool upgrade analysis-video-gui`。GUI 不主动安装核心的 `stt` 可选依赖。Linux 音频播放还需系统 PortAudio 库，Debian / Ubuntu 可安装 `libportaudio2`。窗口与人工评估方法见 [GUI README](../packages/gui/README.md)。

## 平台限制

项目声明 Python 3.11+，已有依赖解析检查覆盖 3.11–3.14。以下是已有验证和当前依赖声明的限制，不代表所有硬件均经过完整运行测试；依赖升级后应重新检查。

- Windows x64、Linux x86_64 / ARM64、macOS Apple Silicon / Intel 均有基础安装路径。Windows ARM64 曾因缺少 OpenCV headless wheel 无法基础安装。
- 本地 `stt` 在 Apple Silicon 优先 MLX；Python 3.14 需要 macOS 14+。macOS Intel + Python 3.14 的依赖标记不安装本地后端，仍可使用字幕或远程识别。
- GUI 的已验证 Linux 解析下限为 x86_64 glibc 2.28、ARM64 glibc 2.31。较旧系统可能解析到较旧 Qt，不代表已获得当前 Qt；macOS 同样受所选 Qt 版本的系统要求影响。
- PyAV wheel 提供所需解码组件，通常无需另装 FFmpeg 命令行程序。本地模型另占下载与磁盘空间，`doctor` 只检查状态，不下载模型。

安装失败时保留具体 Python、系统、依赖版本和错误信息。
