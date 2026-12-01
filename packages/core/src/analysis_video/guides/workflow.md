# analysis-video 使用指南

将本地视频解析为画面、时间和对白对齐的材料。程序负责拆分、转录、取帧和 HTML 导出；Agent 阅读材料、理解内容并通过 `review` 保存分析。

本指南随程序分发，默认值从代码常量填入。使用 `analysis-video agent-guide --topic TOPIC` 按需读取：

| 主题 | 内容 |
| --- | --- |
| `workflow` | 本节：输入要求、工作循环和阅读方法 |
| `commands` | 命令、调用形式和通用参数 |
| `transcription` | 字幕选择、本地识别、远程 ASR 与转录缓存 |
| `translations` | 独立译文格式、HTML 双语展示与过期检查 |
| `frames` | 画面检测、预设、清晰度和图片预算 |
| `outputs` | 文件布局、JSON 约定、review 和清理 |
| `troubleshooting` | 环境诊断、退出码和恢复方法 |
| `all` | 完整指南，也是省略 `--topic` 时的输出 |

## 输入与环境

`<video>` 接受本地视频文件，或已有的 `.analysis` 目录。工具不下载 URL。使用用户指定的文件；路径缺失时请用户提供，不搜索其他视频代替。

支持 PyAV/FFmpeg 能解封装的视频容器，如 MP4、MKV、WebM、MOV，通常无需预先转码。无音轨的视频仍可分析：有字幕时读取字幕，否则保留画面、生成空转录。

首次处理记录原文件的绝对路径和字节大小；处理中移动、改名或替换文件会触发 `source-mismatch`。默认输出到视频旁的 `<video>.analysis/`，只读位置可通过 `--out` 改到可写目录，后续调用沿用它。

优先遵循项目的环境约定。uv 项目中的调用可写成 `uv run --locked analysis-video ...`；返回的 `next.command` 也使用同一前缀，保留原参数与标准输入。

字幕转录不需要 Whisper 或模型下载。本地语音识别首次运行可能下载模型；远程语音识别会上传音频到指定服务。选择与配置见 `transcription`。

## 工作循环

```sh
analysis-video status <video>
analysis-video analyze <video>
```

`analyze` 顺序运行 split → transcribe → frames，自动生成 `context.md`、JSON、截图和 `report.html`。机械处理过程无需 Agent 介入。

每个视频命令返回 `next`，按其指示继续：

| `next.do` | 操作 |
| --- | --- |
| `run` | 执行 `next.command`，再查看新的 `next` |
| `read` | 读取 `next.read`，撰写分析，将 UTF-8 正文通过标准输入交给 `next.command` |
| `done` | 所有分析单元已有有效 review，向用户交付结果 |

解析材料就绪后，Agent 仍需保存分析。每个单元各有一份 `reviews/<run>.md`；所有单元的 review 均为 `current` 才完成循环。`review` 的正文不参与画面检测，也不用于生成 HTML。

HTML 是自动生成的用户查看页，解析完成即可浏览；缺失或过期时 `next.command` 会提示运行 `report` 重建。Agent 理解视频应读取 `context.md`、必要的 JSON 和截图，只向用户提供 HTML 链接；明确调试网页时除外。

## 阅读材料

先看 `next.cost` 或 `context.md` 开头的图片数量和估算成本，再决定读图范围。估算规则随结果提供，不是通用计费承诺。

- 顶层 `context.md` 是单元索引；实际内容在 `runs/<run>/context.md`。
- 每节对应一个画面状态，或同一句讲解期间经过的多个状态，附出现时间和对白。
- 同节多张图可表示初始与最终状态，例如逐步写满的板书。
- 优先读 `read/` 中的缩小副本；文字看不清时打开 `frames/` 下同名原图。
- 对白按最大时间重叠分配到画面，在对应分析范围内不重复分配。无有效截图的画面仍保留对白；无对白则标注静音。
- `metadata.json` 是审计记录，按需查具体字段，无需逐行通读。

缺少特定时刻的证据时，再用 `frame --at` 补帧并说明原因。补帧存于 `requested/`，记录到 JSON 和 HTML，不加入 `context.md`，也没有缩小阅读副本。

## 分段分析

```sh
analysis-video analyze <video> --range 120-300 --range 900-1200
```

不传范围时生成 `full` 单元。每个 `--range` 生成独立单元，允许重叠但不合并，同一时刻在不同单元中的画面分组可能不同。选定一个单元连贯阅读，并分别提交 review；合写一份不会完成其他单元。

阈值调整可能改变图片数量和材料内容。尽量在阅读前确定参数；材料变化后，原 review 保留，但会被标记为 `stale`，需要重新阅读并提交。图片预算与调参见 `frames`。
