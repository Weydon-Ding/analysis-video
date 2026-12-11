# analysis-video 使用指南

将本地视频解析为画面、时间和对白对齐的材料。程序负责拆分、读取字幕、取帧和 HTML 导出；Agent 阅读材料、理解内容并通过 `review` 保存分析。

本指南随程序分发，默认值从代码常量填入。使用 `analysis-video agent-guide --topic TOPIC` 按需读取：

| 主题 | 内容 |
| --- | --- |
| `workflow` | 本节：输入要求、工作循环和阅读方法 |
| `commands` | 命令、调用形式和通用参数 |
| `subtitles` | 字幕选择与读取缓存 |
| `translations` | 独立译文格式、HTML 双语展示与过期检查 |
| `frames` | 画面检测、预设、清晰度和图片预算 |
| `outputs` | 文件布局、JSON 约定、review 和清理 |
| `troubleshooting` | 环境诊断、退出码和恢复方法 |
| `all` | 完整指南，也是省略 `--topic` 时的输出 |

## 输入与环境

`<video>` 接受本地视频文件，或已有的 `.analysis` 目录。工具不下载 URL。使用用户指定的文件；路径缺失时请用户提供，不搜索其他视频代替。

支持 PyAV/FFmpeg 能解封装的视频容器，如 MP4、MKV、WebM、MOV，通常无需预先转码。无音轨的视频仍可分析：有字幕时读取字幕，否则保留画面、生成空转录。

首次处理记录原文件的绝对路径和字节大小。默认输出到视频旁的 `<视频名>.analysis/`（不含视频扩展名），命名冲突时保留扩展名，已有同源目录则原地复用。只读位置可通过 `--out` 改到可写目录，后续调用沿用它。

优先遵循项目的自动调度入口和环境约定；已有入口负责预检、转录和续作时，由该入口调用 AV。手动使用 AV 时，uv 项目中的调用可写成 `uv run --locked analysis-video ...`；返回的 `next.command` 也使用同一前缀，保留原参数与标准输入。

AV 只读取已有字幕，不启动语音识别。原生命令没有可用字幕时仍能分析画面；需要对白的项目应先按下节准备字幕。读取规则见 `subtitles`。

要让 MP4 在迁移时带上分段与已校对的新字幕，在同一次分析中使用 `analyze --write-back --transcript PATH --subtitle-language LANG`。已有对应语言字幕就复用，不重复写轨；没有新字幕时可以只传 `--write-back` 写回分段。该选项经验证后会替换源 MP4。

## 转录与取帧顺序

先检查已有字幕。可读取的外挂或内嵌文本字幕直接采用，无需探测转录环境或重新识别语音。

缺少字幕、有音轨且任务需要对白时，优先运行项目的自动调度入口。手动调度时，使用同一输入和同一输出目录：

1. 执行 `split`，分离视频资源与内嵌字幕；此步骤不生成完整截图或报告。
2. 用项目约定的外部工具完成转录。可以在等待转录时完成 split，但字幕就绪前不执行完整 `analyze` 或 `frames`。转录失败或环境不可用时保留 split 结果，停止并报告原因；重试复用原目录。
3. 执行 `subtitles --transcript PATH` 采用已就绪字幕，再执行一次 `frames`，同时生成对齐对白的图文材料和 HTML。

不要为了等待转录而传 `--no-subtitles`；该选项会记录忽略字幕的选择。无音轨或明确只看画面时可以直接运行 AV。已生成材料后才修正字幕，仍需重新读取字幕并执行 frames，见 `subtitles` 的缓存说明。

## 工作循环

```sh
analysis-video status <video>
analysis-video analyze <video>
```

字幕已准备好或任务只需画面时，`analyze` 顺序运行 split → subtitles → frames，自动生成 `context.md`、JSON、截图和 `report.html`。指定字幕需附带 `--transcript PATH`。

每个视频命令返回 `next`。它只描述 AV 内部阶段，不能代替项目调度，也不代表外部转录已完成。缺少前置阶段时依次推荐 split → subtitles → frames，每条命令只推进一个阶段；执行前先满足项目的字幕要求：

| `next.do` | 操作 |
| --- | --- |
| `run` | 执行 `next.command`，再查看新的 `next` |
| `read` | 读取 `next.read`，撰写分析，将 UTF-8 正文通过标准输入交给 `next.command` |
| `done` | 已有有效 review，向用户交付结果 |

解析材料就绪后，Agent 仍需保存分析。正文保存为 `review.md`，状态为 `current` 时完成循环。`review` 的正文不参与画面检测，也不用于生成 HTML。

HTML 是自动生成的用户查看页，解析完成即可浏览；缺失或过期时 `next.command` 会提示运行 `report` 重建。Agent 理解视频应读取 `context.md`、必要的 JSON 和截图，只向用户提供 HTML 链接；明确调试网页时除外。

## 阅读材料

先看 `next.cost` 或 `context.md` 开头的图片数量和估算成本，再决定读图范围。估算规则随结果提供，不是通用计费承诺。

- `context.md` 直接包含全片图文。
- 每节对应一个画面状态，或同一句讲解期间经过的多个状态，附出现时间和对白。
- 同节多张图可表示初始与最终状态，例如逐步写满的板书。
- `context.md` 链接指向 `frames/` 原图。Agent 优先读 `cache/read/` 下的同名缩略图；缺失时运行 `analysis-video thumbnail <分析目录> frames/<文件名>.jpg`，需要细节时再打开原图。旧版 `context.md` 若直接链接 `read/`，沿用其链接。
- 对白按最大时间重叠分配到画面，在对应分析范围内不重复分配。无有效截图的画面仍保留对白；无对白则标注静音。
- `metadata.json` 是审计记录，按需查具体字段，无需逐行通读。

缺少特定时刻的证据时，再用 `frame --at` 补帧并说明原因。补帧存于 `requested/`，记录到 JSON 和 HTML，不加入 `context.md`，也没有缩小阅读副本。

阈值调整可能改变图片数量和材料内容。尽量在阅读前确定参数；材料变化后，原 review 保留，但会被标记为 `stale`，需要重新阅读并提交。图片预算与调参见 `frames`。
