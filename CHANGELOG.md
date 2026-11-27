# 更新日志

采用 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/) 格式。

仓库包含两个包，**版本彼此独立**，以下按包分别记录。

| 包 | 标签 |
|---|---|
| `analysis-video`（核心 CLI） | `core-v<版本>` |
| `analysis-video-gui`（调试 GUI） | `gui-v<版本>` |

> 以下描述各历史版本发布时的行为。当前安装来源和用法以 README 与 `agent-guide` 为准；历史条目中的韩语界面现已改为中文。

---

# analysis-video（核心 CLI）

## [0.1.1] — 2026-08-14

将 0.1.0 上传 PyPI 后，用**实际发行包**运行了 7 段课程视频，修复以下三项问题。测试覆盖字幕选择的全部层级：外挂字幕、内嵌轨道、多语言选择、强制字幕，以及两种语言的 Whisper 转录。产物结构未变，0.1.0 创建的分析目录可以继续使用。

### 变更

- **通过 `--transcript` 指定的字幕，即使未通过质量检查也会使用。** 条目数量、覆盖率、滚动重复和时间范围四项检查，本用于在工具自动发现的多个候选中做选择，之前却也用于否决用户明确指定的文件。例如，覆盖率为 11% 的强制字幕会被以退出码 2、`transcript-rejected` 拒绝；`hint` 给出的自动查找和 `--no-subtitles` 两种替代方式都不会使用该文件，用户无法坚持使用它。现在将拒绝改为警告：仍采用文件，在 `transcript.json` 的 `source.notes` 中说明“这是指定的字幕，因此仍然使用 — …”，并向 stderr 输出警告。自动查找外挂和内嵌字幕时仍执行四项拒绝检查。只有不存在的文件（`transcript-not-found`）、无法读取的文件以及没有任何条目的文件（`transcript-rejected`）仍会中止处理。

- **`<video>` 位置可以传入 `.analysis` 目录。** `analyze`、`split`、`transcribe`、`frames`、`frame`、`review`、`clean`、`status`、`debug-report` 九个命令均支持。分析完成后用户通常持有产物目录路径，之前 CLI 会再次添加 `.analysis`，得到 `lecture.mkv.analysis.analysis`，从而将已完成的分析报告为未完成。GUI 原本支持两种路径，因此同一路径在 GUI 与 CLI 中结果不一致。现在统一由核心的 `manifest.resolve_target` 解析。目录缺少 `state.json` 时返回 `not-analyzed`；记录的原视频已消失时返回 `source-missing`；目录参数与 `--out` 同时使用时返回 `target-conflict`，均为退出码 2。

- **Apple Silicon + Python 3.14 上的 `[stt]` 现在提供 MLX。** 0.1.0 排除该组合的原因是 mlx 只提供到 cp313 的 wheel，但 mlx 0.32 已提供 cp314 wheel。实测 macOS 26、Python 3.14.5、arm64 可解析到 `mlx 0.32.0` 和 `numba 0.67.0`，使用 Metal 上的 `whisper-small` 将 505 秒韩语课程在 37 秒内转录完成；同一视频的完整流水线结果与 Python 3.12 相同：81 个画面、82 张图片、1 个候选被拒绝。由于 wheel 的平台标签要求 `macosx_14_0` 或更高，**只在 macOS 14 及以上启用**，对应 `platform_release >= '23'`（Darwin 23 = macOS 14）。macOS 13 没有可回退的旧版 mlx 的 Python 3.14 wheel，无条件启用会导致整个安装失败；该 extra 应保持“可以安装，只缺后端”的行为。**macOS Intel + Python 3.14 仍无后端**：faster-whisper 依赖的 onnxruntime 在 macOS cp314 上只有 arm64 wheel，已实际检查。

### 修复

- **移除 macOS 每次运行时向 stderr 输出的两行 ObjC 重复类警告。** `av` 与 scenedetect 引入的 `opencv-python-headless` 各自携带 FFmpeg，重复注册 `libavdevice` 的 AVFoundation 采集类，属于上游打包冲突。无法移除任一副本，而工具也不使用该功能，因此没有实际影响，但警告中的“mysterious crashes”容易让正常运行看起来像故障。现在只在加载 cv2 期间暂存文件描述符 2 的输出，过滤特定警告行后原样恢复其余内容；不整体隐藏，以免掩盖同一加载过程中的真实 dylib 错误。其他平台不受影响。

## [0.1.0] — 2026-08-14

首次发布。以下记录 **0.1.0 的组成和行为**，并非与前一个已发布版本的差异。“破坏性变更、添加、变更、移除、修复”等标题记录开发过程中的调整；从 0.1.0 开始使用的用户得到的就是这些行为。

### 破坏性变更

- **产物格式升级：`state.json` 从 `@1` 升至 `@4`，`metadata.json` 从 `@1` 升至 `@3`。旧分析目录不可复用，未提供迁移。**

  每次读取都核对格式版本，不匹配时立即以退出码 2、`schema-mismatch` 拒绝，并提示通过 `--out` 指定新目录，或删除该分析目录后重新分析。`details` 包含 `path`、`expected`、`found`。仅写入版本号而不校验没有作用；现在保证不读取非当前版本。检查集中在读取函数中，`status`、`transcribe`、`frames`、`frame` 都经过同一检查。

  `state.json @1 → @2`：采用字幕作为转录来源后新增字段，旧目录会在读取字段时发生 `KeyError`。退出码 1（`internal`）会误导 Agent 将其视为程序错误并反复重试；格式不匹配属于输入问题，应在入口拒绝并告知下一步。

  `state.json @2 → @3`：`stages.transcribe.outputs` 新增 `language`、`target_language`、`language_mismatch` 三项。带 `--sub-lang` 复用旧转录时需要读取 `language`，旧目录会产生 `KeyError`；不传参数虽然可能继续运行，却会缺少这三个结果字段，使输出契约取决于目录创建时间。因此同样在入口拒绝旧版本。

  `state.json @3 → @4`：`stages.split.outputs.audio`（提取的 WAV 路径或 `null`）改为 `has_audio`（布尔值）。如果只改类型不改名称，`if outputs["audio"]:` 会静默通过，本应暴露的问题反而被隐藏；因此同时改名。旧目录会缺字段，仍统一在入口以退出码 2 拒绝。

  `metadata.json @2 → @3`：新增缩小阅读副本的数量、token 和尺寸信息，即 `images` 块。`context.render` 无回退地读取它来生成图片路径和成本说明，因此该字段不可缺少。此前 metadata 停留在 `@2`，是因为语言字段只改变 state；两者仅在各自结构实际改变时升级，以明确哪个文件过时。任何一个格式不匹配，都返回相同的 `schema-mismatch`。

  这是当时不保留旧格式兼容代码的明确决定。此前的本地分析目录需重新分析；只清理分析目录，不改动视频和字幕原件。删除前仍可直接阅读旧 `context.md`，工具不会替用户删除。

- **内部 API：`split.split_media()` 返回值首项由 `audio: Path | None` 改为 `has_audio: bool`。** 原先一个字段同时表示“是否有音频”和“音频位置”，调用方实际只需要前者：有音频就调用 Whisper，无音频则生成空转录。同步改名使旧的 `res.audio`、`outputs["audio"]` 访问立即产生 `AttributeError` 或 `KeyError`，而非静默接受不同类型。这也是 state 升至 `@4` 的直接原因。

- **Whisper 默认模型从 `tiny` 改为 `small`。** 未指定 `--model` 时，权重下载约从 74MB 增至 460MB，推理也更慢。优先采用字幕后，Whisper 仅处理没有可用字幕的视频；此时转录质量直接影响全部产物，因此提高默认模型能力。原先选择 tiny 是在所有视频都运行 Whisper 的前提下优先保证速度。要恢复原行为，使用 `--model tiny`。该默认值在当时尚未通过实测确定；已有 STT 实测仅为 Apple Silicon、MLX、tiny 下的 37.6 倍实时速度，未测 small 的速度与准确率。

- **重写转录会将 `frames` 标记为未完成。** `transcribe --force` 和字幕变化触发的自动重转录均如此。旧 `context.md`、`metadata.json` 仍关联旧对白，且没有记录来源版本；若不失效，用户会误读旧内容。此处只移除完成标记、保留文件；重新运行 frames 时由 `runs.reset_unit` 统一替换产物，避免重复承担删除责任。重转录后必须再运行 `frames` 或 `analyze`；之前调用 `frame --at` 会以退出码 3（`stage-order`）停止并提示命令。正常复用和跳过不会触发失效。

### 添加

- **字幕成为转录来源，Whisper 是最后的回退。** 来源优先级为：① `--transcript` 明确指定的文件；② 视频已有的外挂字幕和内嵌轨道，合并为同一候选列表并先按语言排序；③ Whisper。语音识别是从音频推断文字，而人工字幕提供原文，在专有名词、术语和数字上更可靠，时间通常也已与画面校准。使用字幕无需下载 Whisper 权重，转录过程可完全离线。支持 SRT、VTT、SMI，不支持直接读取 ASS/SSA。
- **按内容拒绝不适用的字幕。** 阈值包括：少于 5 个条目、覆盖率低于 30%（如强制字幕）、条目超出视频时长（可能属于其他视频）、滚动重复比例超过 30%（自动字幕）。不能仅凭文件名判断自动字幕，yt-dlp 的 `--write-subs` 与 `--write-auto-subs` 会写入同样的 `video.ko.vtt` 文件名，必须检查内容。若需要重新进行 ASR，Whisper 可选择模型并明确记录实际引擎。
- `--transcript PATH`（`analyze`、`transcribe`）：使用指定字幕。该版本中若指定文件被拒绝，返回退出码 2，不回退到其他来源，以免同名产物实际不是用户请求的结果；0.1.1 放宽了质量检查，见上文。
- `--sub-lang CODE`（`analyze`、`transcribe`）：选择字幕语言。外挂和内嵌字幕统一排序，首要顺序为语言匹配、无语言标签、其他语言；同语言候选才按来源排序，外挂优先于内嵌。因此匹配语言的内嵌轨道优于其他语言的外挂字幕。不匹配只降低排名，不直接拒绝；没有匹配候选时仍使用剩余最佳字幕。`ko` 与 `kor` 按 ISO 639-1/639-2 映射为同一语言，忽略地区子标签。

  未传参数时使用系统区域设置作为目标语言，优先级为 `LC_ALL > LC_MESSAGES > LANG > LANGUAGE`，仅取首个语言子标签。因此韩语环境不传参数也会优先选择 ko 字幕，同一命令在不同机器上可能选择不同字幕，记录中会注明语言来自区域设置。该参数与 `--language` 不同，后者仅为 Whisper 提供音频语言提示，不参与字幕选择。
- **不自动翻译，这是设计决定。** 实际字幕或 Whisper 转录可能不同于目标语言，此时仅通过 `source.language`、`source.target_language`、结果 JSON 的 `language_mismatch` 及 stderr 警告说明，保留原文。对白要与画面和时间核对，翻译后可能与帧中文字不符；Whisper 自带翻译目标固定为英语，也无法满足任意目标语言要求。
- `--no-subtitles`（`analyze`、`transcribe`）：跳过所有字幕，直接识别音频。
- `split` 枚举全部内嵌字幕轨道，将可用文本轨道写入 `<分析目录>/subs/track{流索引}.srt`。subrip、mov_text、ass 等统一转为 SRT，无需下游准备各格式解析器。位图字幕（PGS、DVD、DVB）和强制字幕只列出拒绝原因，不提取；保留这些记录才能事后解释为何回退到 Whisper。
- `transcript.json` 新增 `source`，包含采用的来源 `kind`、`path`、`track`、`format`、`language`、`target_language`，以及条目数量、覆盖率、范围和被拒绝候选的原因 `notes`（当时为韩语）。目标语言来自 `--sub-lang` 或系统区域设置，各来源均提供。Whisper 与空转录也填充相同结构；`text`、`segments`、`backend`、`model` 含义不变。
- 新增退出码 2 的原因：`transcript-not-found`（文件不存在）、`transcript-rejected`（指定字幕未通过检查）、`conflicting-options`（同时指定 `--transcript` 与 `--no-subtitles`）。
- `state.json` 新增 `source.subtitle`（输入字幕指纹）、`stages.split.outputs.subtitles`（内嵌轨道列表）及 `stages.transcribe.outputs.{source_kind, source_path, language, target_language, language_mismatch}`。三个语言字段推动 state 升至 `@3`；`stages.split.outputs.audio` 替换为布尔型 `has_audio` 推动其升至 `@4`。

- **`review`：保存调用 AI 撰写的分析报告。** 流水线之前止于 `context.md`，但它只是分析材料；报告只留在聊天中，随会话丢失，status 却已报告全部完成。现在 `analysis-video review <video> [--run 名称] --write -` 从标准输入接收正文，保存到 `<分析目录>/reviews/<单元>.md`；不传 `--write` 时只查询状态。
  - 正本位于分析单元目录之外，避免调整阈值时 `runs.reset_unit` 的 `shutil.rmtree(unit)` 删除 AI 撰写的文字。
  - 核心只管理文件头（HTML 注释中的 JSON 和 Markdown 表格），指纹仅为 `runs/<run>/context.md` 的 SHA-256，不记入 `state.json`。否则 `mark_done` 整体覆盖阶段字段、`invalidate_stage` 删除字段，会使记录在重跑 frames 时丢失。头部与正文通过一次 `os.replace` 写入，避免文件与记录不一致。
  - 状态为 `missing`、`unreadable`、`stale`（读取后的 context 已变化）、`current`；操作结果为 `created`、`unchanged`、`refreshed`（仅更新指纹）、`updated`。以不同正文覆盖有效报告时返回退出码 2、`review-exists`，必须加 `--force` 才可覆盖。
  - `--export-dir DIR`：先写正本，再导出 `<视频文件名>.<单元>.review.md`。正本位置不变，不记录导出副本，避免用户移动或删除后留下失效引用。
  - 新增退出码 2 的原因：`stdin-is-tty`、`empty-review`、`review-not-text`、`review-too-large`、`review-contains-marker`、`review-exists`、`export-not-a-directory`；退出码 3 的原因：`context-missing`。
  - 这不同于已放弃的 points.json“夹层”方案：旧方案把 AI 输出作为下游确定性阶段的输入，与视觉检测竞争同一产物；review 位于流程末端，没有后续阶段消费它。

- **`clean`：清理可重建产物，新增 `clean.py`。** 命令为 `analysis-video clean <video> [--level cache|images]`。不传 `--level` 只报告占用、各级可回收空间及代价，不删除。级别累加：`cache` 删除 `video.mkv`，随后直接读原视频，实测提取帧字节一致；`images` 额外删除 `runs/*/frames/`，影响 GUI 和精细检查，但 context 指向的 read 副本仍可阅读。

  所有级别均保留 `reviews/`、`transcript.json`、`runs/*/read/`、`runs/*/requested/`、`metadata.json`、`context.md`、`frames.json`、`detect_signals.npz`、`detect_adaptive.json`。实测占用从 9.8MB 降至 1.4MB。默认仅报告是因为 review 无法单凭原视频重建，不能让一次目录清理连带丢失报告。

- **缩小阅读副本与成本说明，新增 `budget.py`。** 副本放入 `runs/<单元>/read/`，`context.md` 的图片引用由 frames 改指向 read；原分辨率图片仍以相同文件名保留在 frames。主要目的在于节省上下文而非磁盘：1920×1080 原图每张约 1,843 token，六段一小时课程各需 1.08M～3.95M；副本每张约 442 token，即原来的 1/4.17，降至 0.26M～0.95M。板书、公式、幻灯片的正文可读性经过实测，主要损失在系统界面和缩略图等边缘内容。
  - context 顶部增加副本尺寸、图片数量、全量读图 token 估算及规则，让“只打开需要的图片”有判断依据。
  - metadata 新增 `images` 块，含 `read_dir`、`long_edge`、`count`、`tokens`、`rule`，render 无回退读取，这是 metadata 升至 `@3` 的原因。估算公式面向 Anthropic 系列模型，必须输出规则，供其他模型的使用方判断是否适用。
  - 新增 `--read-long-edge 像素`（analyze、frames），默认值取 `budget.READ_LONG_EDGE`，由 agent-guide 显示。它表示整数尺寸，而非三种检测阈值，因此单独设参。`build_frames` 同样新增参数，返回值包含 `images`，`params` 中包含 `read_long_edge`。
  - `media.extract_frame` 从返回 bool 改为 `tuple[int,int] | None`（副本尺寸，失败时 None），新增 `reduced=(路径, 长边)`。同一次解码同时写原图和副本，避免重读 JPEG 再缩放造成二次有损压缩，以及重复 seek、解码。
  - 不给图片分优先等级。核心若决定先读哪些图，会形成与变化检测竞争的另一套抽取标准，重现 points.json 的问题。阅读方根据已有的画面持续时间等信息决定。

- **`next` 从字符串改为统一对象。** 过去 split/transcribe 返回命令、analyze --until 返回阶段名、frames/analyze 返回文字说明，调用方必须分别判断。现在所有接收 video 的命令成功后统一返回三类：
  - `{"do":"run","command":…,"why":…}`；
  - `{"do":"read","read":[…],"command":…,"why":…,"remaining":[…],"cost":{"images","image_tokens","rule"}}`；
  - `{"do":"done","why":…}`。

  cost 随结果返回，避免为了决定是否读图还需先打开额外文件。核心无法判断是否已经阅读，因此不单设 `do="review"`；阅读和提交属于同一步。删除 `cli.NEXT_READ_CONTEXT`。
- `status` 新增 `runs[]`，包含各单元 context 的绝对路径与 review 状态。
- `frames.RECOMMENDED_CUT_AREA_THRESHOLD`：图片过多时首先提高的推荐阈值，**默认值未变**。依据为 6 段视频 × 13 组参数，共 78 次测试；召回率定义为默认抽出的帧中，提高阈值后仍存在 SSIM≥0.9 对应帧的比例。提高切换面积阈值使图片减少 17%～43%，召回率为 95.2%～100%；提高锚点阈值仅减少 1%～15%，召回率却可降至 83%；提高变化率阈值可能反而增加图片（减少幅度为 −8%～+2%），因其同时用于判断画面是否稳定，值越高越早拍摄。组合预设的召回率更低、减量相近，劣于只调切换面积。提高阈值不丢对白：画面从 74 降至 34 时，62 句仍各出现一次，`align.assign_segments` 的最大重叠分配保证完整划分。
- `analysis-video install-skill` 安装全局 Agent 使用说明。Claude Code 使用 `~/.claude/skills/`；其他环境可通过 `--agents-file` 幂等替换规则文件中的标记区块。
- `doctor` 无需联网即可报告 STT 权重仓库和缓存状态：`repo`、`cached`、`cache_dir`，可在首次转录前检查。
- 新增退出码 4 的原因 `stt-model-unavailable`：无法取得模型权重。
- 新增退出码 2 的原因 `schema-mismatch`：分析目录格式不受当前版本支持，读取 state 或 metadata 时行为一致。

### 变更

- **`doctor` 报告能力清单，缺少可选 STT 后端仍返回退出码 0。** 之前把后端缺失认定为环境损坏并返回 4，使可以完整分析带字幕视频的机器也被判为异常。现在输出分为 `modules.{required,optional}` 与 `capabilities.{speech-recognition,debug-report}`；只有必需模块缺失（`core-deps-missing`）才返回 `ok: false` 和退出码 4。STT 后端缺失的错误改在真正需要语音识别的转录阶段触发。
- **`install-skill --agents-file` 在标记损坏时不写文件，返回退出码 2、`agents-file-markers`。** 旧的 `BEGIN.*?END` 匹配在只剩 END 时失败，曾导致整个用户 AGENTS.md 被生成区块覆盖。现在先检查数量和顺序：无标记则追加；一对 BEGIN→END 则按偏移替换；孤立、重复或逆序标记全部拒绝，在 details 中给出数量与行号。通过 `manifest.write_text_atomic` 原子写入，避免中途退出只剩半个文件。
- **SKILL.md 移除硬编码的默认值和推荐阈值。** 它只指引从 agent-guide 获取实际常量，防止安装时的快照与实现不同步；保留“提高 rate-threshold 可能增加图片”这样的定性提示。
- **转录输入字幕变化时，无需 `--force` 也会重转录。** 输入变化应产生新结果；这不同于原视频变化，后者意味着目录对应另一份分析，因此直接报错。
- 字幕转录不使用 `--model`，`outputs.model_size` 记为 null，避免错误声称字幕由某个模型生成，也避免基于错误记录建议无意义的重转录。
- **输出路径全部改为绝对路径。** 相对视频路径或切换工作目录后仍可继续分析。此前 state 隐含依赖首次执行目录，换目录后会无法复用产物。
- next 和前置阶段 hint 提供可直接执行的命令，包含原视频路径和 `--out`。
- Intel Mac 新增 faster-whisper STT 支持。onnxruntime 恢复提供 macOS x86_64 wheel，依赖可完全由 wheel 解析；已验证依赖解析，未验证实际转录。
- README 按当前契约重写，移除已废弃的 `frames --points points.json` 流程；强调复用字幕并补充画面，新增转录优先级、字幕拒绝规则和 yt-dlp 输入规范。
- 内部 API 的 `split.split_media()` 从二元组 `(audio, video)` 改为三项 SplitResult。旧的按位置解包会立即 ValueError，避免用字典时字幕被静默忽略。首项随后改为 has_audio，最终为 `SplitResult(has_audio, video, subtitles)`。

### 移除

- **不再生成 `audio.wav`。** split 仅生成 video.mkv 与 subs/track{n}.srt，删除 `split._extract_audio`；Whisper 直接解码原视频。实测 `media.load_audio_mono16k` 从三段原视频与对应 WAV 解码的音频逐位一致，最大差为 0.0。WAV 无下游最终用途，却占分析目录约 33%（每分钟 1.92MB）；取消后每分钟占用从 5.85MB 降至 3.93MB。对应改动为 SplitResult 首项、state 的 audio→has_audio，以及 `stt.transcribe_audio` 首参由 `audio_path` 改名 `media_path`。

### 修复

- **符号链接视频的产物错误生成在真实文件旁。** 用 Path.resolve 绝对化时会跟随链接；分析 `~/videos/lecture.mkv -> /mnt/big/L01.mkv`，产物误落到 `/mnt/big/L01.mkv.analysis`，而不是 `~/videos/lecture.mkv.analysis`，导致找不到既有 state 并重跑全部分析。新增 `cli.absolute()`（os.path.abspath），只解除 cwd 依赖、不跟随链接，使目录名称按用户输入确定。原文件身份仍由使用 resolve 的 `manifest.check_source` 指纹判断，因此链接与真实文件仍可识别为同一来源。
- **最终用户安装失败。** mlx-whisper 没有约束 numba 版本，依赖解析可能回退到 2021 年的 numba 0.53.1，该版没有 cp312 及以上 wheel，触发源码编译失败；仓库内 uv.lock 曾掩盖该问题。新增 `numba>=0.63` 下限。
- 修复 macOS + Python 3.14 的依赖解析失败，给后端增加 Python 版本上限，使安装本身可完成。当时该组合即使安装 [stt] 也无后端，doctor 将 speech-recognition 报告为 available: false，退出码为 0；0.1.1 已更新 Apple Silicon 的条件。
- 模型下载失败（离线、代理阻断、HF 故障）由退出码 1、internal 改为退出码 4、stt-model-unavailable。
- 修复 hint 提示不存在的 `--points` 参数、按提示执行却得到退出码 2 的问题。
- 修正 agent-guide 中“工具不会自行建立网络连接”的错误描述：首次语音转录需要从 HuggingFace 下载权重。

### 发布

- **STT 改为 `[stt]` 可选依赖。** 在 macOS Apple Silicon、Python 3.13 实测，基础安装占用由 1,180MB 降至 308MB，下载由 326MB 降至 108MB。主要减量是工具从未 import 的 torch（476MB）；mlx-whisper 无条件引入它，工作区的 override-dependencies 曾隐藏这一点，但该声明不传递给最终用户。带字幕视频无需 Whisper，这 872MB 对此类安装没有用途。
  - 需要时才安装 STT；当前 Git 安装命令见 README，历史发行版也提供同名 extra。
  - `[cuda]` 已包含 `analysis-video[stt]`，无需重复指定。
  - 缺少 STT 不妨碍字幕流程，doctor 按能力报告。
- 通过 LICENSE 和包元数据明确 MIT 许可证。
- 补充 PyPI 元数据：readme、license、authors、classifiers、keywords、urls；此前构建缺少 README 正文和许可证，页面可能为空。
- 新增 [发布指南](docs/RELEASING.md) 及 CI：测试矩阵、工作区外安装冒烟检查、基于标签的 Trusted Publishing。
- 根目录 SKILL.md 是 skill.py 模板的生成物，由 CI 对照，不手动修改。

### 已知限制

- **六项字幕拒绝阈值尚未经过实测校准。** 它们源于格式规范和工具惯例，不像切换面积 0.002 等阈值由实际视频确定；需收集样本后测量覆盖率和滚动重复比例再校准。
- **不直接读取 ASS/SSA。** 样式和正文混合，需要专门解析器，外挂形式也不常见；通过 --transcript 指定 .ass 会被拒绝。但内嵌 ASS 经 split 重写为 SRT 后可以使用。
- 位图字幕（PGS、DVD、DVB）的拒绝只验证了代码路径，未用真实文件测试；FFmpeg 拒绝文本转位图字幕，未能生成样本。
- 内嵌与外挂字幕共用候选列表，语言为第一排序项，来源仅用于同分决策。内嵌轨道依次按请求语言（--sub-lang，否则系统区域设置）匹配、default 标记、流索引排序。不匹配只降低优先级。若要强制选择轨道，使用 `--transcript subs/track{n}.srt`。

---

# analysis-video-gui（调试 GUI）

## [0.1.1] — 2026-08-14

### 变更

- **路径解析委托给核心的 `manifest.resolve_target`。** GUI 原本同时支持视频文件与 .analysis 目录，CLI 仅支持视频，两处规则各自维护。核心统一后，GUI 仅将 kind 和 details 转为本地化错误提示，不解析错误文案，因此核心改文案不会使 GUI 静默失效。可见行为不变。
- **核心依赖下限提高到 `>=0.1.1`。** 0.1.0 没有上述函数，保留 >=0.1 会允许安装一个启动即失败的组合。

## [0.1.0] — 2026-08-14

首次发布。与核心版本独立，初始版本同为 0.1.0 只是巧合。

### 发布

- **发布到 PyPI。** 放弃最初仅通过 git+ 安装的方案，采用独立包、独立版本，修改 GUI 无需重发核心，CLI 用户也不会被引入 Qt。历史版本可通过 uvx 按需运行，实测 62 个包、缓存命中时约 6 秒。
- 通过 LICENSE 和包元数据明确 MIT 许可证。

### 添加

- **三种 UI 语言及运行中切换。** 当时为 ko、en、ja；从主窗口语言下拉框切换后所有已打开窗口立即重绘。默认取系统区域设置，用户选择保存在设置中。当前版本已将韩语 UI 替换为中文。
- **QSettings 持久化。** 下次启动恢复语言与窗口布局；组织和应用标识统一定义于 settings.py，避免写入不同设置位置。
- **与输入法无关的快捷键。** QKeyEvent.key() 反映生成的字符，而非按下的物理键；韩语输入法按 K 会得到 U+314F 对应的韩文字母，而不是 Key_K，旧逻辑仅在英文输入状态下工作。keys.py 解析物理键位置，使相同按键在不同输入法状态下触发同一快捷键。

### 变更

- **依赖由 PySide6 改为 PySide6-Essentials。** 安装占用从 1.23GB 降至 333MB，下载从 443MB 降至 111MB。PySide6 是同时引入 essentials 和 addons 的包装包，但 GUI 只用 QtCore、QtGui、QtWidgets，全部属于 essentials。addons 安装后占 884MB，项目未使用；其中 QtMultimedia 已因 AV1 解码失败而弃用，见 playback.py。在未安装 addons 的环境下，当时全部 121 项 GUI 测试通过。

  原开发环境就地替换依赖时，移除 addons 会连带删除 essentials 共用的 PySide6/__init__.py；执行一次 `uv sync --reinstall-package pyside6-essentials` 即可恢复。

### 修复

- 将 `[tool.uv.sources]` 移到工作区根目录。在 packages/gui 内声明会使该目录在工作区外安装时查找失败，错误为 `references a workspace ... but is not a workspace member`，正好阻断安装冒烟 CI。通过 PyPI 安装的用户原本不受影响，因为 uv 不读取依赖包中的 sources 声明。

### 已知限制

- **state.json 使用核心的格式校验，但其他产物宽容读取。** 启动经过 manifest.load_state，旧格式会显示本地化提示并中止，与核心退出码 2 的判断一致。runs/index.json、metadata.json 等由 store.py 使用 json.loads 并忽略读取异常；这是为兼容 CLI 正在写文件的情况，因此 GUI 无法检测这些文件的所有格式变化。
- Linux 音频播放需要系统包 libportaudio2。sounddevice 仅在 macOS、Windows 的 wheel 中捆绑 PortAudio；缺少它时安装可能成功，但播放失败。
- Linux aarch64 的 glibc 低于 2.31 时缺少可用 Qt wheel，无法安装。较旧 glibc 会回退到旧 Qt，例如 x86_64 glibc 2.28 使用 PySide6 6.9.3，aarch64 glibc 2.31 使用 6.8.0.2。Windows ARM64 与核心因相同原因不受支持。
