## 输出与保存

### 目录布局

```text
<video>.analysis/
├── state.json             # 阶段进度、原文件和格式版本
├── video.mkv              # 无重编码的视频流副本，可清理
├── subs/                  # 提取的文字字幕轨
├── transcript.json        # 转录、时间戳、来源
├── chapters.json          # 可选独立章节，视频内嵌章节优先
├── translations/          # 可选独立译文，供 HTML 展示
├── detect_signals.npz     # 各单元共享的信号缓存
├── detect_adaptive.json   # 各单元共享的检测缓存
├── context.md             # 所有分析单元的索引
├── reviews/
│   └── <run>.md           # Agent 提交的分析，独立保存
└── runs/
    ├── index.json         # 单元列表
    └── <run>/             # full 或时间范围名称
        ├── context.md    # Agent 阅读入口：画面、时间、对白
        ├── report.html   # 用户浏览页，图片内嵌
        ├── read/         # 缩小阅读副本
        ├── frames/       # 原图，rejected/ 保存被淘汰的候选
        ├── requested/    # 手动补帧与 requests.json
        ├── frames.json   # 候选的保留/拒绝结果与检测参数
        └── metadata.json # 画面、对白、来源、补帧、成本等审计记录
```

`report.html` 是用户视觉查看入口。Agent 理解视频时读 Markdown、JSON 和图片，只提供 HTML 链接；调试 HTML 时除外。网页默认引用原视频，移动原文件会影响播放；独立分享可用 `report --embed-video`。

标题下以纯文字显示视频内嵌创建时间，并以图标显示分辨率和平均帧率；缺失字段不显示。创建时间只读取容器或视频流的 creation_time，不使用可能因复制而改变的文件系统时间。导出时读取原视频参数，不重新解码；原文件不可读时仅展示已保存的信息。report 返回的 media 字段还包含时长及可用的文件、编码与音轨参数。

向下滚动使播放器完全离开视口后，同一个播放器自动固定在右下角，播放进度、播放／暂停状态和字幕轨保持不变。「返回」收起小窗并滚回播放器位置；「关闭」暂停视频并收起小窗。回到原播放器后再次下滑仍可触发。窄屏使用接近视口宽度的小窗。

「曲线分析」首先根据候选帧时间戳显示平滑的取帧密度。主曲线表示保留帧，辅助曲线表示全部候选；曲线越高，说明附近取帧更集中。它反映视觉取帧分布，不代表内容的重要程度。

检测缓存可用时，同页继续显示 frames 阶段使用的全部时间信号：相对锚帧差异、相邻帧变化率和显著变化面积。虚线是该单元实际使用的检测阈值，阴影是最终识别出的转场区间，底部短线是候选帧位置，相对锚帧图中的三角是参考锚点更新位置。信号保持各自原始尺度，不合并成一个含义模糊的总分；显著变化面积以画面占比显示。长视频最多保留 1600 个代表点，并优先保留各段峰值。

悬停任一图会在全部曲线上同步时间游标并显示当前值，点击或用键盘定位原视频。曲线复用 report 记录和 detect_signals.npz，不重新解码或分析视频；旧结果没有兼容缓存时仍显示取帧密度，读取问题只写入 signal_curve_warnings，不阻塞 HTML。

播放器支持视频内嵌的 SRT、ASS、mov_text 等文字字幕，点击播放器下方「字幕」选轨或关闭，默认关闭；没有字幕轨道时隐藏入口。优先复用 subs/ 中的提取结果，缺失时仅读取原视频字幕流；不重跑画面分析或转录。轨道转换为 WebVTT 并内嵌到 HTML，无需另带字幕文件。ASS 仅保留文字和时间，图片字幕跳过；forced 文字字幕可供播放，不改变转录的筛选规则。字幕保留整段原视频时间轴，容器非零起点会归零对齐播放器。

report 返回 subtitle_tracks（轨道编号、标签和语言）及 subtitle_warnings。字幕读取失败不阻塞 HTML。此处只展示内嵌字幕，不自动把语音转录或独立译文当作字幕。

### 章节与画面导航

HTML 优先从原视频读取内嵌章节，无需重新取帧或调用 LLM。有章节时，右侧默认显示章节标题、时间范围和对应截图，可切换到紧凑的画面列表；没有章节时只显示画面列表。点击条目定位视频，保留播放／暂停状态，不把页面滚离播放器，播放中同步高亮。

原视频没有可用章节时，读取分析根目录的 `chapters.json`，格式兼容 video-chapters：

```json
{"version": 1, "duration": 120, "chapters": [
  {"start": 0, "end": 42.5, "title": "问题与目标"},
  {"start": 42.5, "end": 120, "title": "操作演示"}
]}
```

时间是原视频起点后的秒数，duration 须与视频时长相符（容许 50 毫秒舍入差异）。章节必须有有效范围且互不重叠。仅分析片段时，报告只保留相交章节并裁剪跳转范围，不改变原视频时间轴。章节代表图只从该范围内的保留帧选择，没有合适截图时显示序号。

章节错误不会阻塞 HTML、解析或 review，页面可展开查看读取提示。report 返回 chapters 数量、chapter_source（embedded / sidecar / null）和 chapter_warnings。更新独立章节后重新运行 report 即可；无需把章节写回视频。较旧 PyAV 若不支持内嵌章节读取，会给出提示，仍可使用独立章节文件。

### 命令返回约定

标准输出为一个 JSON 对象：成功含 `ok: true`，失败含 `ok: false` 和 `error.kind`、`message`、可选 `hint` / `details`。标准错误为进度日志。例外是 `agent-guide` 输出 Markdown，`--help` / `--version` 输出文本。

返回的文件与目录路径通常为绝对路径，截图条目相对所属单元，例如 `frame` 的 `image: requested/req_0042.10.jpg`；打开时与单元路径拼接。

`next` 在视频命令中使用同一结构：`do` 为 `run`、`read`、`done`，`why` 解释原因。`read` 还给出材料路径、提交命令、待处理单元 `remaining` 和阅读成本 `cost`。`next.artifacts` 中的 `context` 供 Agent 阅读，`report` 供用户浏览。具体循环见 `workflow`。

### review 的保存与有效性

`reviews/<run>.md` 位于 runs 之外，重建画面材料不会删除它。正文由 Agent 编写，工具只负责路径、来源头部和有效性判定。

| 状态 | 含义 |
| --- | --- |
| `missing` | 尚未保存 |
| `unreadable` | 来源头部缺失或损坏 |
| `stale` | 与当前材料的指纹不一致 |
| `current` | 与当前 `context.md` 的 SHA-256 一致 |

所有单元均有 `current` review 时，`next.do` 才是 `done`。HTML 生成不依赖 review 正文。

写入动作 `action` 分为 `created`、`unchanged`（正文与指纹都相同）、`refreshed`（正文相同，重新确认新材料后更新指纹）、`updated`。仍为 current 的报告若要替换成不同正文，需明确 `--force`；stale 报告可直接更新。

`--write -` 读取 UTF-8 标准输入。交互终端无输入重定向时返回 `stdin-is-tty`，空正文为 `empty-review`，非法编码为 `review-not-text`，超限为 `review-too-large`，含工具保留标记为 `review-contains-marker`。这些均为输入错误。

`--export-dir` 生成可自由移动的副本，规范记录仍在 `reviews/`；后续状态不会追踪导出副本。

### 清理与恢复

分析目录可能超过原视频大小，程序不自动清理。`clean` 无级别时仅预览；各清理级别累加：

| 级别 | 删除 | 影响 |
| --- | --- | --- |
| `cache` | `video.mkv` | 后续需要解码时读取原视频 |
| `images` | 上述内容及 `runs/*/frames/` | 丢失原图细节与部分 GUI 查看能力，阅读副本仍在 |

任何级别均保留 reviews、转录、`read/`、`requested/`、context、HTML、frames/metadata JSON 及两个检测缓存。清理可重复执行，已删文件不再次计入回收空间。原视频不删除。

已有 HTML 内嵌截图仍可浏览；重建网页时可用阅读副本代替缺失原图，被删除的淘汰原图仅显示记录。重新运行 frames 可恢复从原视频重建的内容。

### 格式兼容与中断

state 与 metadata 的格式版本在读取时检查。只有格式标识不匹配才返回 `schema-mismatch`，并非每次升级软件都会失效；不会自动迁移。可保留旧目录并用新的 `--out` 重建，先保存不可自动重建的 Agent 分析。

阶段标记支持中断后继续，但实际写入新转录会使 frames 失效，显式运行 frames 会重建目标单元。state、transcript、frames 和 metadata JSON 使用临时文件替换；缓存、索引和 context 不能视为一次整体事务。中断后按 `status` / `next` 继续，不要仅根据某个文件存在就判断完成。
