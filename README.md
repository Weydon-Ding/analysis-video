# analysis-video — 将视频转成 AI 可读的上下文

**将课程、录屏和幻灯片视频转换为 LLM 可以阅读的 Markdown 文件：关键帧、时间戳和转录文字，按画面逐段对齐。**

[![CI](https://github.com/Weydon-Ding/analysis-video/actions/workflows/ci.yml/badge.svg)](https://github.com/Weydon-Ding/analysis-video/actions/workflows/ci.yml)
[![Python 3.11–3.14](https://img.shields.io/badge/python-3.11%E2%80%933.14-blue)](#平台支持)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

**[上游网站](https://blog.hwanyong.com/analysis-video/?utm_source=github&utm_medium=readme)**

![context.md 中的一个段落及其引用的两张画面](docs/media/context-example.png)

*上图来自下方的演示视频。左侧 Markdown 是实际输出，右侧是其中 `![]()` 引用的图片。板书逐行写出，工具同时保留初始画面与最终完成画面；只检测切镜头可能只留下前者。*

如果 Agent 分析视频时只能取得字幕，它就只能知道说了什么，而看不到画面中写下、画出、编码或展示的内容。字幕可以记录讲解，却不足以完整记录视频。本工具复用字幕作为转录，同时补上画面信息。

`analysis-video` 根据**画面变化程度**采样，而不是固定间隔截帧。它将**不同画面的图片、显示时间段以及期间的讲解**写进同一份 Markdown，方便搜索、建立索引、版本管理，或交给模型阅读。

工具主要面向 **AI Agent**：每次调用在 stdout 输出一个 JSON 对象，以退出码表达状态，使用绝对路径，并支持分阶段恢复执行。

```bash
uvx --from "analysis-video @ git+https://github.com/Weydon-Ding/analysis-video.git@main#subdirectory=packages/core" analysis-video analyze lecture.mp4
# → lecture.mp4.analysis/runs/full/context.md
```

默认本地解析不需要 API Key，也不上传视频；显式选择远程 whisper-asr 后端时，将音频上传到配置的服务。后续 Agent 阅读文字和图片时，是否发送给云端模型取决于你使用的 Agent 和模型配置。

---

## 自动生成解析报告

`analyze` 或 `frames` 完成后，各 `runs/<run>/` 同时生成供 Agent 使用的 `context.md`、JSON、截图，以及供用户浏览的 `report.html`。按需补帧后自动刷新 HTML。Agent 阅读材料后仍通过 review 保存分析。

报告内嵌截图，默认引用原视频，支持图文时间线、筛选、放大、转录搜索和明暗模式。只重建报告可运行 `analysis-video report <视频> --run full`。

默认刷新 run 内的报告；`--out` 指定解析目录，`--output` 另存为 HTML（覆盖需 `--force`），`--embed-video` 将原视频一并内嵌。报告生成失败会保留解析材料，按返回的 `next.command` 重试即可。

## 输出是什么样的

```markdown
## 63.13-87.73s
![](read/scene_020_t0063.13.jpg)
![](read/scene_021_t0087.70.jpg)
当 n 不断增大时，b_n 也会无限增大……
```

一个条目对应一个画面，也可能对应同一句话跨越的多个画面：没有独立分配到讲解的画面，会合并进当时那句话所属的段落。因此，一个条目可能包含超过两张图。

同一画面有两张图时，通常分别代表首次出现和即将结束时的状态。对于手写板书或逐步展开的幻灯片，后者就是完成状态。转录按画面分配，每句话只分配一次，避免重复和遗漏。

文档链接到 `read/` 下**缩小的阅读副本**，全分辨率原图以相同文件名保存在 `frames/` 中。`--read-long-edge` 设置副本尺寸，主要影响模型上下文成本。上游样本中，阅读副本所需图像 token 约为原图的 **1/4.17**，足以影响一小时课程能否放入 100 万 token 的上下文窗口。

`context.md` 开头列出副本尺寸、图片数量和打开全部图片的估算成本，让模型在读图前决定读取多少。这里的 token 数按规则估算，并非所有模型通用的计费结果。

上面用中文示意课程转录内容，并非逐字原文。工具实际保留字幕或语音的原语言，不会自动翻译；有可用字幕时从字幕读取讲解，否则使用支持多种语言的 Whisper。

### 试用仓库自带的演示视频

![GUI 时间线：三种检测信号及其基线](docs/media/gui-timeline.png)

*可选 GUI（`analysis-video-gui`）绘制三种信号及其基线。四次尖峰对应幻灯片切换；10–29 秒间蓝线缓慢上升，表示板书逐步填满，这种累计变化可能被单纯的切镜头检测漏掉。*

```bash
uv run python examples/make_demo_video.py      # 生成完全由脚本绘制的合成课程视频
uv run analysis-video analyze docs/media/demo-pipeline.mp4
uv run python examples/make_context_figure.py  # 重新生成本页开头的示意图
uv run python examples/make_gui_screenshot.py  # 重新生成上方 GUI 截图
```

演示视频已包含在仓库中：[docs/media/demo-pipeline.mp4](docs/media/demo-pipeline.mp4)，时长 41 秒、大小 489 KB、无音频，旁边附有字幕。克隆并准备依赖后即可运行第二条命令。

所有画面均由 `examples/make_demo_video.py` 绘制，没有使用第三方视频素材。脚本也记录预期结果：**5 个画面、6 张图片、0 张被拒绝**。详见 [examples/README.md](examples/README.md)。

## AI Agent 的工作循环

通常不需要手动输入所有命令。你向 Agent 提出关于视频的问题，它调用工具、阅读产物，再结合**画面内容**和讲解作答。

![用户、Agent 与工具的交互：analyze 生成材料，Agent 阅读并写作，review 保存分析](docs/media/loop-zh.svg)

课件讲解常出现“这个”“这里”“这一项”。字幕保留了词语，却丢失了它们指向的对象：

| 对比 | 只有字幕 | 使用 `analysis-video` |
|---|---|---|
| Agent 收到什么 | “……你可以看到，**这里**得到的是归一化的值……” | `## 63.13-87.73s`、初始板书、完整板书，以及同一句讲解 |
| Agent 能回答什么 | 说了什么，但不知道“这里”是什么 | “这里”所指的公式，以及写出它所经历的约 24 秒 |

**Agent 不必自行推断下一步。** 每条视频命令都返回相同结构的 `next`，并在读图前提供成本：

```json
{"do": "read",
 "read": ["/abs/lecture.mp4.analysis/runs/full/context.md"],
 "command": "analysis-video review /abs/lecture.mp4 --run full --write -",
 "why": "no review for this analysis unit yet",
 "remaining": ["full"],
 "cost": {"images": 6, "image_tokens": 2652,
          "rule": "if the long edge exceeds 1568px shrink it to 1568px, then (w*h)/750"}}
```

上下文有限时，模型可根据时间段优先查看停留较久的画面，而不是读完全部图片才发现超出预算。停留时间只是筛选线索，不等同于知识重要性。

### 可以向 Agent 提什么要求

| 你的要求 | Agent 的操作 | 结果 |
|---|---|---|
| “总结 `lecture.mp4`，包含幻灯片内容” | 执行 `analyze`，阅读 `context.md` 并写作 | 能引用第 63 秒板书内容的总结 |
| “提取 `tutorial.mp4` 中展示的代码” | 阅读相关代码画面，必要时补帧 | 代码片段及其出现时间 |
| “`standup.mp4` 里作出了哪些决定？” | 执行同一工作循环 | 决策及对应时间和画面 |
| “整理课程文件夹，方便搜索” | 逐文件执行 `analyze` | 每段视频一份保留图片链接的 Markdown |
| “只分析第 2–5 分钟和第 15–20 分钟” | `--range 120-300 --range 900-1200` | 两个独立分析单元，不合并 |

### 生成 context.md 不等于完成分析

Agent 写出的分析保存在 `reviews/<run>.md`，头部记录所读 `context.md` 的 SHA-256。以后可复用报告；改变阈值重新检测后，报告会被标记为 **stale（过期）**，要求重新阅读材料。

| review 状态 | 含义 |
|---|---|
| `missing` | 尚未写入报告 |
| `unreadable` | 报告头部缺失或损坏 |
| `stale` | 报告对应的 `context.md` 已改变 |
| `current` | 报告仍与当前材料匹配 |

当**所有分析单元均为 `current`** 时，`next.do` 才变成 `"done"`。参见[从 AI Agent 使用](#从-ai-agent-使用)。

仓库包含实际报告：[docs/media/demo-pipeline.mp4.full.review.md](docs/media/demo-pipeline.mp4.full.review.md)。这是 Agent 分析 41 秒演示视频后的结果，头部由工具生成，正文由 Agent 编写。讲解提到两种检测信号，幻灯片却列出三种，报告指出了差异，展示只读转录可能遗漏的信息。可用 `analysis-video analyze docs/media/demo-pipeline.mp4` 复现解析流程。

## 为什么同时需要画面和转录

课件往往把结论放在画面上，把推导放在讲解里。人工字幕可以记录后者，但不一定记录每句话对应哪张幻灯片；只有图片又会丢失解释，因此需要将两者对齐。

下表保留上游的比较思路。外部产品能力、默认参数和限制属于上游撰写时的描述，可能随产品更新而改变。

| 方式 | 得到的材料或限制 |
|---|---|
| 只获取字幕 | 只有讲解，缺少幻灯片、代码、图解和板书 |
| Claude Messages API | 上游描述为接收图片而非视频，动画格式只读首帧 |
| Claude Cowork 的“Record a skill” | 上游描述为将录制内容转成截图、输入事件和讲解，不保留原录像 |
| Gemini 原生视频输入 | 上游以默认 1 fps 为例：一小时约 3,600 帧，各次请求需提供相应视频上下文 |
| 用 `ffmpeg` 每隔 N 秒抽帧 | 可能产生大量近似图片，且未与讲解对齐 |
| 人工选择时间点 | 需要先观看视频 |
| **analysis-video** | **按画面变化组织图片、显示时间和讲解，写入 Markdown** |

工具不要求事先指定哪些时刻重要，但也不保证自动识别所有语义上重要的步骤。

## 适用场景

- 将课程、网络研讨会或会议演讲作为上下文交给 Claude、GPT、Gemini 等模型。
- 为下游知识库或向量库提供文本与图片引用；解析本身不负责建立知识库。
- 将教程和录屏整理成摘要或笔记。
- 在录制课程中搜索内容，Markdown 可直接用文本搜索工具查询。
- 将会议或演示录像整理成文字记录。
- 构建“画面状态 → 对应讲解”的配对数据集。

## 安装

以下命令从 GitHub 仓库的 `main` 分支安装或运行：

```bash
uvx --from "analysis-video @ git+https://github.com/Weydon-Ding/analysis-video.git@main#subdirectory=packages/core" analysis-video analyze lecture.mp4   # 临时环境运行，类似 npx
uv tool install "analysis-video @ git+https://github.com/Weydon-Ding/analysis-video.git@main#subdirectory=packages/core"                # 安装为全局命令
pip install "analysis-video @ git+https://github.com/Weydon-Ding/analysis-video.git@main#subdirectory=packages/core"                    # 安装到现有环境
```

更新已安装版本使用 `uv tool upgrade analysis-video`；临时运行时，可给 `uvx` 添加 `--refresh` 以重新检查分支。将 URL 中的 `main` 换成提交 SHA 可以固定版本。Git 安装只包含已推送的代码。

**无需单独安装 FFmpeg。** 解码使用 PyAV，其发行包自带所需二进制组件。

### 是否需要语音识别

**基础安装不包含 Whisper 后端。** 视频旁有可用字幕或容器内有可用文本字幕轨时，工具直接读取字幕，不加载语音模型、不下载权重。语音识别通过可选依赖 `stt` 安装：

| 视频情况 | 所需安装 |
|---|---|
| 旁边有字幕，如 `lecture.ko.srt`，或容器内有文本字幕轨 | 基础安装 |
| 使用 `--transcript FILE` 指定字幕 | 基础安装 |
| 没有任何可用字幕 | `analysis-video[stt]` |

```bash
uvx --from "analysis-video[stt] @ git+https://github.com/Weydon-Ding/analysis-video.git@main#subdirectory=packages/core" analysis-video analyze lecture.mp4
uv tool install "analysis-video[stt] @ git+https://github.com/Weydon-Ding/analysis-video.git@main#subdirectory=packages/core"
pip install "analysis-video[stt] @ git+https://github.com/Weydon-Ding/analysis-video.git@main#subdirectory=packages/core"
```

语音后端占据大部分安装体积。上游 macOS Apple Silicon 样本：基础安装下载 **108 MB**、占盘 **308 MB**；加入 `[stt]` 后为 **326 MB / 1,180 MB**。其中 476 MB 来自上游依赖无条件声明的 `torch`，本工具自身不导入它。Linux 不涉及 torch 和 MLX，可选依赖增加约 70 MB，而非 218 MB。

`analysis-video doctor` 会报告缺少的能力。没有语音后端不一定算环境错误，仍可退出为 **0**；只有真正需要 Whisper 的转录任务才以 **4** 退出，并在 `error.hint` 给出安装命令。

### 从 Git 仓库安装

仓库包含两个包，直接从 Git 安装需指定子目录。GUI 命令同时指定核心包来源，确保两个包来自同一仓库：

```bash
uvx --from 'git+https://github.com/Weydon-Ding/analysis-video.git@main#subdirectory=packages/core' \
    analysis-video analyze lecture.mp4

# 加入语音识别：可选依赖写在包名后，而不是 URL 后
uvx --from 'analysis-video[stt] @ git+https://github.com/Weydon-Ding/analysis-video.git@main#subdirectory=packages/core' \
    analysis-video analyze lecture.mp4

# 全局安装，或安装到现有环境
uv tool install 'git+https://github.com/Weydon-Ding/analysis-video.git@main#subdirectory=packages/core'
pip install 'git+https://github.com/Weydon-Ding/analysis-video.git@main#subdirectory=packages/core'
```

可选 GUI 是独立包，版本号也独立：

```bash
uvx --with "analysis-video @ git+https://github.com/Weydon-Ding/analysis-video.git@main#subdirectory=packages/core" --from "analysis-video-gui @ git+https://github.com/Weydon-Ding/analysis-video.git@main#subdirectory=packages/gui" analysis-video-gui <video or .analysis path>
```

上述多行命令使用 Bash 续行语法。在 PowerShell 中运行时，请合并为一行。

### 从本地源码安装

在本仓库根目录，将核心包以可编辑模式安装到你选定的 Python 环境：

```bash
python -m pip install -e ./packages/core

# 如果需要语音识别，改用这一条
python -m pip install -e './packages/core[stt]'

analysis-video --version
analysis-video install-skill
```

也可从 GitHub 仓库安装已推送的版本：

```bash
uv tool install 'git+https://github.com/Weydon-Ding/analysis-video.git@main#subdirectory=packages/core'
```

确认 `analysis-video` 命令来自所选环境。从 GitHub 安装只包含已推送的修改。

## 从 AI Agent 使用

安装已选定版本后，将工具入口注册给 Agent：

```bash
analysis-video install-skill
```

也可以直接从 GitHub 运行安装命令：

```bash
uvx --from "analysis-video @ git+https://github.com/Weydon-Ding/analysis-video.git@main#subdirectory=packages/core" analysis-video install-skill
```

默认在 `~/.claude/skills/analysis-video/` 生成 `SKILL.md`、`LICENSE` 和 `references/maintenance.md`，无需额外启动 MCP 服务。

已有 uv 项目可将 core 加入项目依赖，在项目根目录安装 Skill：

```sh
uv add "analysis-video @ git+https://github.com/Weydon-Ding/analysis-video.git@main#subdirectory=packages/core"
uv run --locked analysis-video install-skill --dir ./.claude/skills
```

已有锁文件的项目使用 `uv sync --locked` 恢复环境。更新时执行 `uv lock --upgrade-package analysis-video`、`uv sync --locked`，再运行上述 Skill 生成命令。全局工具或 uvx 用户按前文对应方式更新后，也应在原安装位置重新生成 Skill。

Skill 主文件保留分析流程，安装、更新或修复环境时才读取 `references/maintenance.md`。优先遵循项目 AGENTS.md；没有项目约定时沿用现有安装方式和来源，只在用户要求时更新。程序环境与 Skill 目录独立，更新后用原环境向原目录重新生成 Skill。工具入口和 `next.command` 使用同一调用前缀。自动发现取决于 Agent 的加载目录，`--dir` 指定 Skills 父目录。重复安装会补齐维护参考和 LICENSE，内容相同时不重写文件。修改 Skill 应更新源仓库 `packages/core/src/analysis_video/skill.py` 的模板后重新生成。

对于读取 `AGENTS.md` 的 Agent 环境，也可将完整指南写入规则文件：

```bash
analysis-video install-skill --agents-file AGENTS.md
```

命令在成对标记之间插入指南，再次运行会**替换该区块**，不会重复追加。标记不成对时以退出码 2 结束且不写入文件，避免覆盖周围内容。

使用说明的权威来源是 `analysis-video agent-guide`：根据实际代码常量生成，阈值改变时说明随之更新。

`analyze` 和 `frames` 支持 `--video-type` 参数预设：

| 类型 | 适用内容 | 参数变化 |
|---|---|---|
| `lecture_slides` | 图解、幻灯片、板书 | 沿用默认值 |
| `screen_recording` | 录屏、代码演示 | 阅读副本长边 1280，便于看小字 |
| `talking_head` | 口播为主 | 变化面积阈值 0.01，尝试减少截图 |

```sh
analysis-video analyze lecture.mp4 --video-type lecture_slides
analysis-video frames demo.mp4 --video-type screen_recording --read-long-edge 1024
```

显式参数优先于预设，与选项顺序无关；不指定类型则保持原有默认行为。预设不自动开启清晰度过滤，名称和实际参数记录在各 run 的 `frames.json`、`metadata.json`。这些是起始配置，尚未完成分类型效果验证；口播预设可能漏掉小图解，重要图解优先使用 `lecture_slides`。Agent 可以先看代表性画面再选预设，程序不自动分类；暂不提供影视、舞蹈专用参数。

可选清晰度检查适用于 `analyze` 和 `frames`，默认关闭：

```sh
analysis-video frames lecture.mp4 --sharpness-threshold 0
analysis-video frames lecture.mp4 --sharpness-threshold 100
```

`0` 仅在 `frames.json` 中记录每张候选的 `sharpness`；正数会筛掉低于阈值的帧，原图保留在 `frames/rejected/` 并记录原因。分数是原分辨率正文区域的灰度拉普拉斯方差，排除检测到的固定叠加条带，不受阅读副本尺寸影响。`100` 仅为用法示例，并非通用推荐值；分数受分辨率、纹理和噪声影响，简洁图解也可能低分。此选项不搜索替代帧，建议先仅记录分数再决定是否筛选。

## 工作原理

![处理流程：split、transcribe、frames、context.md、review](docs/media/pipeline-zh.svg)

- **split**：保存视频资源并提取容器中的字幕轨，使用 PyAV，无需外部 FFmpeg 命令。**不生成中间音频文件**，Whisper 直接解码原视频音频，避免先导出 WAV 占用额外空间。
- **transcribe**：优先读取可用字幕，否则使用 `[stt]` 中的 Whisper 后端。参见[转录从哪里来](#转录从哪里来)。
- **frames**：用图像处理检测画面变化。一次解码同时写出 `frames/` 原图和 `read/` 阅读副本。
- **report.html**：用户浏览入口，解析后自动生成，内嵌截图。
- **context.md**：Agent 阅读材料的入口；完整审计记录保存在 `metadata.json`。
- **review**：Agent 阅读材料后编写并提交分析，工具保存报告并追踪其是否仍对应当前材料。

**工具本身不解释视频含义，也不调用 LLM。** 字幕按原文读取，Whisper 负责语音识别，画面检测使用像素运算。工具生成可读材料，理解由读取 `context.md` 的 Agent 完成。`review` 将理解结果保存下来，避免只留在一次聊天中。

各阶段按顺序执行并支持恢复。超时中断后，再次调用相同命令会跳过已完成阶段。各视频命令均通过 `next` 返回后续动作。

## 如何判断关键画面是否保留正确

**检测器不能自行评判自己的结果。** 可选 GUI 用于人工检查，并将检查结果转为指标。

![GUI 工作台：播放器、画廊、画面对齐、讲解对齐、对比报告、主面板和时间线](docs/media/gui-workbench.png)

*七个窗口均为独立系统窗口，可放在不同显示器上。右侧主面板列出来源、分析单元和已打开窗口。可用 `uv run python examples/make_gui_screenshot.py --window workbench` 重新生成截图。*

**先标注必须保留的时刻，再评估检测器。** 播放时在应当抽帧的位置按 `F`，人工标记会写入 `user_flags.json`。Compare 报告在指定时间容差内，将标记与实际保留帧匹配：

| 指标 | 含义 |
|---|---|
| **recall（召回率）** | 人工标记中被检测器命中的比例，用来检查遗漏 |
| **precision（精确率）** | 检测结果中落在人工标记附近的比例，用来检查多余抽帧 |

未添加人工标记时，指标保持空白。默认容差为 **2 秒**，点击报告行可跳转到相应人工标记。`Export compare.json` 可导出结果，方便比较不同阈值。指标是否有意义，也取决于人工标记是否完整。

**GUI 跟随 CLI 输出更新。** 它监视分析目录、`metadata.json` 和 `transcript.json`。换阈值重新运行 `analysis-video analyze` 后，时间线、画廊和报告自动刷新。由于 `frames` 会清空并重建单元目录，重跑期间窗口暂时清空，完成后恢复。例外是：启动 GUI 时若尚无分析单元，第一次 `frames` 的结果需要重启 GUI 才能识别。

`state.json`、`transcript.json`、`metadata.json` 和 `frames.json` 通过临时文件加单次重命名写入，减少超时中断留下半截文件的风险。**这是核心工具的行为，不依赖 GUI。** 检测缓存、分析索引和 `context.md` 仍原地写入，重跑会重建它们。GUI 若读到写入中的文件，会暂时清空相应面板，在下一次文件变化事件中重试。

使用 CLI 不需要 GUI，也不需要安装 Qt。参见[从 Git 仓库安装](#从-git-仓库安装)。

## 保存分析与释放磁盘空间

```bash
analysis-video report lecture.mp4            # 从已有材料重建 HTML
analysis-video review lecture.mp4 --write -   # 从 stdin 读取 Agent 的分析正文
analysis-video review lecture.mp4             # 不加 --write 时只查看状态
analysis-video clean  lecture.mp4             # 不加 --level 时只报告，不删除
analysis-video clean  lecture.mp4 --level images
```

**`review`** 将报告保存在 `<video>.analysis/reviews/<run>.md`，刻意放在分析单元目录外，因为重新抽帧会清空单元目录。工具只管理头部，记录所读 `context.md` 及其 SHA-256，用于判断 `current` 或 `stale`。正文由 Agent 编写，工具不会自动改写。`--export-dir DIR` 可另存副本，原报告保留。

**`clean`** 清理可重建内容。不加 `--level` 时只报告。清理级别累加：`cache` 删除拆分后的视频资源，后续抽帧回退到原视频；`images` 还删除全分辨率 `frames/`。原图清理后重建 HTML 使用阅读副本；没有副本的淘汰图仅显示记录和原因。任何级别均不删除 `report.html`、`reviews/`、`transcript.json`、文档引用的 `read/` 副本、通过 `frame --at` 请求的图片以及 JSON 记录。

## 转录从哪里来

工具优先复用已有字幕，以保留专有名词、术语和已有时间对齐。按以下顺序选择**第一个可用来源**：

| 顺序 | 来源 | 不可用时 |
|---|---|---|
| 1 | `--transcript FILE` 显式指定的 `.srt`、`.vtt` 或 `.smi` | 不存在、不可读或无字幕条目时，以退出码 **2** 停止，不擅自替换来源 |
| 2 | 外挂字幕，如 `lecture.ko.srt`、`lecture.srt`、`lecture.mp4.srt`，以及容器内文本轨；后者由 `split` 提取到 `subs/track<n>.srt` | 合并为一个列表排序，记录拒绝原因后继续尝试，全部失败才进入下一步 |
| 3 | Whisper 直接解码原视频音频 | 视频无音频时写入空转录，不报错 |

第二步先按**语言**排序，再考虑来源。因此，符合目标语言的内嵌字幕可优先于其它语言的外挂字幕。

自动发现的候选字幕出现以下任一情况，会被拒绝：

- 覆盖视频时长不足 **30%**，可能只是翻译少量外语对白的强制字幕。
- 少于 **5 条**字幕。
- 时间超出视频末尾，可能对应另一段视频。
- 超过 **30%** 属于滚动累加字幕（roll-up），即后一句重复并扩展前一句。

上游用滚动重复作为自动字幕的识别线索，倾向于重新运行可指定模型、可记录来源的 Whisper。这是当前实现的取舍，并不表示所有自动字幕都会被识别出来，或一定比 Whisper 差。PGS、VobSub 等内嵌位图字幕没有可直接读取的文本；容器标记为 `forced` 的字幕轨也不会提取。

上述检查用于自动选择来源。**通过 `--transcript` 指定文件时，来源已由你选定**：即使未通过质量检查，工具也会使用，并把问题写入 `source.notes`、输出 stderr 警告。不存在、不可读或完全无条目的文件仍会使任务停止。

来源记录保存在 `transcript.json` 的 `source`，包括 `kind`（`explicit`、`sidecar`、`embedded`、`whisper`、`none`）、路径或轨道编号、字幕数量、覆盖率和跳过其它候选的原因。

`--no-subtitles` 跳过字幕选择，直接识别音频。替换字幕后重跑，可能无需 `--force` 即会重建转录：工具将**排名最高的外挂字幕**的路径和大小作为阶段输入记录。这里只跟踪该候选，不是所有字幕的内容哈希；需要确保重新选择来源时使用 `--force`。即使上次选中了内嵌轨道，所记录的外挂候选仍参与此判断。

真正写入新转录后，包括执行 `transcribe --force`，`frames` 会重新标记为未完成。因为 `context.md` 将讲解分配给画面，转录更新后需再运行 `frames` 或 `analyze`，使它们恢复一致。

### 语言选择，以及为什么不自动翻译

**`--sub-lang CODE` 指定字幕语言偏好。** 优先级为：目标语言、未声明语言的字幕、其它语言。语言相同时，外挂文件优先于容器内轨道。语言不匹配只降低优先级，不直接淘汰；没有匹配项时仍会使用剩下最合适的字幕。工具将 `ko` 和 `kor` 视为同一种语言，并忽略地区子标签，如 `ko` 与 `ko-KR`。

**未指定参数时按系统语言环境选择**，优先级为 `LC_ALL` > `LC_MESSAGES` > `LANG` > `LANGUAGE`，只取主要语言标签，例如 `ko_KR.UTF-8` → `ko`。同一命令在不同系统语言下可能选中不同字幕，实际目标和候选情况会写入 `source.notes`。`C`、`POSIX` 或未设置语言环境，表示无语言偏好。

**`--language` 是另一个参数**：告诉 Whisper 音频中的讲话语言，不参与字幕选择。两者分开，是因为音频语言和希望阅读的字幕语言可能不同。

```bash
# 优先选取中文字幕
analysis-video analyze lecture.mp4 --sub-lang zh

# 没有可用字幕、需识别中文语音时，提供语音语言提示
analysis-video analyze lecture.mp4 --language zh
```

**工具不自动翻译。** 最终字幕或 Whisper 输出可能与请求语言不同，此时保留原文并报告不匹配：

- `source.language`：实际转录语言，来自文件名、容器声明或模型检测。
- `source.target_language`：通过参数或系统环境确定的目标语言。
- 命令 JSON 的 `language_mismatch`：是否不匹配；`source.notes` 也会说明。

应读取 `language_mismatch`，而非直接比较字符串，因为判定逻辑会处理 `ko` 与 `kor` 等形式。翻译交给后续 Agent；Whisper 自带翻译模式只输出英语，也无法直接满足任意目标语言要求。

### 如果视频来自下载

下载不在本工具范围内，它只读取本地文件。`yt-dlp` 的常见命名方式可以被识别：

```bash
yt-dlp --write-subs --sub-langs ko --convert-subs srt <url>
# → lecture.mp4 + lecture.ko.srt，可自动发现
```

这里保留上游韩语示例，使用时根据来源提供的字幕语言调整 `--sub-langs`。

- 上游建议用 **`--write-subs`** 而非 `--write-auto-subs`，因为两者可能生成相同文件名，仅凭名称无法判断来源，滚动重复检查也不是可靠认证。
- `--convert-subs srt` 可省略，工具也读取 `.vtt` 和 `.smi`；不支持直接读取 `.ass` 外挂字幕。
- 语言标签取自**视频基名后的第一段**：`lecture.ko.srt` 被视为 `ko`，但 `lecture.720p.ko.srt` 会被视为 `720p`。后者仍是候选，但语言难以正确匹配。
- 多种字幕可用时，用 **`--sub-lang ko`** 明确偏好，或交由系统语言环境决定。`--language` 只影响 Whisper。

### 语音识别后端

通过 `[stt]` 安装，仅在无可用字幕时调用。按平台自动选择，音频在本机处理。

| 环境 | 后端 | 上游验证说明 |
|---|---|---|
| macOS Apple Silicon | `mlx-whisper`（Metal） | `tiny` 测得约实时速度的 37.6 倍 |
| NVIDIA GPU | `faster-whisper`（float16） | 使用 `[cuda]`；上游尚未在实际硬件上验证 |
| Intel Mac、Linux、Windows | `faster-whisper`（CPU int8） | 具体速度取决于设备和模型 |

可通过 `--stt-backend` 或 `ANALYSIS_VIDEO_STT` 覆盖自动选择。请求未安装的后端时退出码为 4，不会悄悄切换后端；真正需要语音识别却缺少依赖时也如此。错误会给出安装命令，并列出字幕候选被跳过的原因。

模型权重在首次实际运行 Whisper 时从 Hugging Face **另外下载**并缓存：`tiny` 约 74 MB、默认 `small` 约 460 MB、`large` 约 3.1 GB。`analysis-video doctor` 不联网即可报告缓存状态。

### 远程 Whisper ASR 服务

支持 [ahmetoner/whisper-asr-webservice](https://github.com/ahmetoner/whisper-asr-webservice) 的 `POST /asr` 接口。只需 AV 基本安装，不需要本地 Whisper 后端或模型。

```powershell
$env:ANALYSIS_VIDEO_ASR_URL = "http://your-server:9000"
uv run --locked analysis-video analyze video.mp4 --stt-backend whisper-asr
```

也可通过 `--asr-url` 传地址，支持服务根地址、反向代理路径或完整的 `/asr` 地址。`--asr-timeout` 设置请求超时秒数（默认 1800），对应环境变量 `ANALYSIS_VIDEO_ASR_TIMEOUT`。启用服务端鉴权时，通过 `ANALYSIS_VIDEO_ASR_API_KEY` 提供 `X-API-Key`，不要把密钥写进项目文件。

`auto` 仍只选择本地后端；可设置 `ANALYSIS_VIDEO_STT=whisper-asr` 持续使用远程服务。字幕仍优先，有字幕时不上传；`--no-subtitles` 可强制走语音识别。已有转录继续复用，切换服务或后端后需要重新识别时，执行 `transcribe --force`，再执行 `analyze` 更新画面材料。

上传内容是临时的 16 kHz、单声道 WAV，不上传画面；请求 `task=transcribe&output=json&encode=true&word_timestamps=true`。支持旧版段内词级时间戳和新版顶层 `words`，缺少词级时间时保留段落时间，不虚构精度。临时音频在请求结束或失败后删除。

模型由服务端 `ASR_MODEL` 管理，`--model` 不会切换服务端模型。结果记为 `backend=whisper-asr`、`device=remote`、`model=server-configured`，记录服务接口地址但不记录 API Key。HTTP 错误或超时不自动重试、不回退到本地；文件超过服务端上传限制时会明确报错，暂不自动分块。`doctor` 只检查配置，不探测服务可达性。

## 面向 Agent 的输出约定

- **stdout**：每次调用一个 JSON 对象，形如 `{"ok": true, ...}`，或包含 `kind`、`message`、可选 `hint` 的错误对象。例外：`agent-guide` 输出 Markdown，`--help` 和 `--version` 输出纯文本。
- **stderr**：供人阅读的进度日志，不应作为程序解析接口。
- **退出码**：`0` 成功、`1` 内部错误、`2` 输入错误、`3` 阶段顺序错误、`4` 缺少本次运行实际需要的能力。`doctor` 不会仅因缺少可选语音后端而失败。
- **路径**：输出使用绝对路径。`<video>` 可为视频文件或已有 `.analysis` 目录。
- **恢复**：重跑会跳过已完成阶段。
- **`next`**：视频命令使用同一结构说明下一步：

```json
{"do": "run",  "command": "analysis-video analyze …", "why": "…"}
{"do": "read", "read": ["/abs/runs/full/context.md"],
               "command": "analysis-video review … --run full --write -",
               "why": "…", "remaining": ["full"],
               "cost": {"images": 78, "image_tokens": 34476, "rule": "…"}}
{"do": "done", "why": "…"}
```

`run` 提供命令，`read` 提供需阅读的文件、写回命令和成本，`done` 表示可以交付。`status` 另有 `runs[]`，包含各单元的 `context.md` 路径及报告状态。

**分析目录不进行跨格式版本迁移。** 当前 `state.json` 和 `metadata.json` 分别记录 `analysis-video/state@4`、`analysis-video/metadata@3`。格式不匹配时返回 `schema-mismatch` 和退出码 2，提示使用新 `--out`，或自行删除旧分析目录后重跑。工具不会替你删除原目录，也不会修改原视频。

完整约定见 [packages/core/README.md](packages/core/README.md)。

## 平台支持

支持 Python 3.11–3.14。以下为上游的安装依赖解析验证结果，不等同于所有硬件组合都经过完整运行测试。

| Python | macOS Apple Silicon | macOS Intel | Linux x86_64 / ARM64 | Windows x64 | Windows ARM64 |
|---|---|---|---|---|---|
| 3.11–3.13 | ✅ | ✅ | ✅ | ✅ | ❌ |
| 3.14 | ✅，macOS 14+ | ⚠️ 无可用 `[stt]` 后端 | ✅ | ✅ | ❌ |

⚠️ 表示可安装并完整处理有字幕的视频，但该组合缺少上游语音后端 wheel。❌ 表示基础安装受限：`opencv-python-headless` 没有 Windows ARM64 wheel。

Apple Silicon 的 Python 3.14 曾受限，直到 MLX 0.32 提供 cp314 wheel；其要求 macOS 14 或更新版本，因此 macOS 13＋Python 3.14 仍属于 ⚠️。

依赖、安装体积和转录验证状态的限制见 [packages/core/README.md](packages/core/README.md)。

## 常见问题

**Agent 已能根据 YouTube 字幕总结，还缺什么？**

缺少画面。口播字幕可能足够，依赖幻灯片、代码、图解和板书的教学则会丢失信息。本工具补充图片，并将讲解与画面对齐。

**视频已有字幕，还会运行 Whisper 吗？**

字幕可用就优先复用，也可用 `--transcript FILE` 指定，此时无需 Whisper、`[stt]` 或模型下载。自动选择时，不符合覆盖率、数量、时间或滚动重复要求的字幕会跳过。见[转录从哪里来](#转录从哪里来)。

**能分析录屏的 Agent 产品已经够用了吗？**

本工具侧重把任意本地教程转成可携带、可检查、可重复使用的文件。上游以 Claude Cowork 的工作流录制为对照；外部产品能力可能更新，但文件化处理可以独立使用。

**模型能直接接收视频，为什么还要用它？**

稳定课件的固定采样可能反复读取相似画面。这里按变化选择候选帧，生成可搜索、可建索引、可版本管理的文件，也适用于只支持读图的模型。复用文件避免重新解析视频，但再次交给付费模型阅读仍可能收费。

**会上传视频吗？**

默认的解码、画面检测和语音识别都在本地运行。首次本地识别可能下载模型权重；有字幕和已安装依赖时可离线解析。显式选择 whisper-asr 后端时，仅将音频上传到配置的服务，画面仍在本地处理。后续 Agent 是否发送产物到云端，取决于模型配置。

**分析目录占多少磁盘？**

上游样本约为原视频的 **1.9–2.8 倍**，或约 **4.48 MB/分钟**，一小时约 0.27 GB，十小时约 2.7 GB。这不是固定比例，会随视频和帧数变化。去掉中间音频曾减少约 1.92 MB/分钟，阅读副本又增加约 0.55 MB/分钟。

`analysis-video clean <video>` 先报告可回收空间。上游样本中 `--level images` 将目录从 9.8 MB 缩到 1.4 MB，报告、转录、阅读副本和按需图片均保留。

**上下文仍太大，先减少什么？**

先少读图片，再考虑少抽帧。`context.md` 提供图片成本和时间范围。确需少抽帧时可提高 cut-area 阈值，具体参数以 `analysis-video agent-guide` 为准。

**需要安装 FFmpeg 吗？**

不必单独安装命令行程序，PyAV 发行包自带所需解码组件。

**安装体积多大？**

上游 macOS Apple Silicon 样本：基础安装下载 108 MB、占盘 308 MB；加入 `[stt]` 后为 326 MB / 1,180 MB，其中约 476 MB 为依赖引入的 torch。Linux 语音依赖增加约 70 MB。模型权重另计。

**必须安装 `[stt]` 吗？**

无可用字幕、需要识别语音时才需要。字幕文件和文本轨均可使用基础安装。`doctor` 报告能力，实际缺少所需后端的任务才以退出码 4 结束。

**可以不预先安装工具就运行吗？**

用 `uvx --from "analysis-video @ git+https://github.com/Weydon-Ding/analysis-video.git@main#subdirectory=packages/core" analysis-video …`，由 uv 管理临时环境，仍会按需下载依赖。若要运行本地修改，请参见[从本地源码安装](#从本地源码安装)。

**有 MCP 服务吗？**

没有。CLI 已提供结构化 JSON 和退出码，`install-skill` 提供 Agent 入口，无需额外常驻进程。

**支持哪些视频格式？**

PyAV/FFmpeg 能解码的格式，例如 MP4、MOV、MKV、WebM。上游因所用 Qt 内置 FFmpeg 的 AV1 解码限制，GUI 播放也使用 PyAV。

**适合非课件视频吗？**

主要面向画面稳定的课程、录屏、幻灯片、代码教程和白板教学。持续运动的视频会产生大量变化事件，并非当前检测方案的主要目标。

**可以只分析部分视频吗？**

```bash
analysis-video analyze lecture.mp4 --range 120-300 --range 900-1200
```

每个范围形成独立分析单元，不会自动合并。

**需要的画面没被自动选中怎么办？**

可按时间补取单帧并记录原因：

```bash
analysis-video frame lecture.mp4 --at 421.8 --reason "检查这一时刻的完整代码"
```

## 仓库结构

| 目录 / 包 | 用途 |
|---|---|
| [packages/core](packages/core) — `analysis-video` | 核心 CLI，可独立使用 |
| [packages/gui](packages/gui) — `analysis-video-gui` | 检查结果、调试参数的 PySide6 GUI |
| [examples](examples) | 生成演示视频与 README 配图的脚本 |

CLI 是核心产品，GUI 是验证工具。两者独立发布并分别管理版本，修复 GUI 不需重新发布核心，CLI 用户也不必下载 Qt。

## 开发

```bash
uv sync          # 同步 uv 工作区依赖；所需可选依赖请按环境显式启用
uv run pytest    # 核心与 GUI 测试
```

发布流程：[docs/RELEASING.md](docs/RELEASING.md)。
更新记录：[CHANGELOG.md](CHANGELOG.md)。

## 许可证

MIT，见 [LICENSE](LICENSE)。GUI 依赖 PySide6-Essentials（LGPL），再分发时需遵守其相关声明义务；核心 CLI 不依赖该 GUI 组件。

---

关键词：视频转 Markdown · 视频转文字 · 课程视频分析 · 录屏解析 · 幻灯片提取 · 关键帧提取 · 场景检测 · Whisper 转录 · SRT / VTT / SMI 字幕 · 本地语音识别 · AI Agent 工具 · 视频知识提取 · 多模态上下文 · Claude Code Skill · 离线视频解析
