## 命令参考

下列调用形式覆盖所有子命令与参数。通用参数见本节末尾；字幕参数详细语义见 `subtitles`，检测参数见 `frames`。未知参数返回输入错误，不会被忽略。

### analyze — 执行解析流水线

```text
analysis-video analyze <video> [--out DIR]
    [--mask IMAGE]
    [--transcript PATH] [--no-subtitles] [--write-back|--no-write-back] [--subtitle-language LANG]
    [--roi x1,y1,x2,y2] [--exclude x1,y1,x2,y2 ...]
    [--anchor-threshold F] [--rate-threshold F]
    [--cut-area-threshold F] [--read-long-edge PIXELS]
    [--sharpness-threshold F] [--dedup-threshold PERCENT]
    [--dedup-window FRAMES] [--video-type TYPE]
    [--until split|subtitles|frames]
```

`--until` 决定停止阶段：`split` 生成视频资源与字幕轨；`subtitles` 读取字幕；默认 `frames` 生成画面材料和 HTML。需要外部转录时先停在 split，字幕就绪后才生成完整画面材料，调度顺序见 `workflow`。随后按 `next` 读取材料、保存 review。

已有对白会复用。此命令没有 `--force`；需重新读取字幕时，先执行 `subtitles --force`，再运行 `analyze`。字幕缓存规则见 `subtitles`。

默认在本次全片分析结束时把分段写入源 MP4/MKV 的 `videolab.segments` 元数据，不改已有章节。`--no-write-back` 可明确关闭写回。传入已校对的 `--transcript PATH --subtitle-language LANG` 时，只在缺对应语言时新增可切换字幕；没有 `--transcript` 时不新增字幕轨。语言使用三字母代码，如 `zho` 或 `eng`。已有对应语言的非强制字幕会复用，不重复添加；未标记语言的非强制字幕会阻止可能重复的写入。工具不自行转录、不删除调用方提供的字幕文件；新转录可放在工作区缓存，验证后由调用方清理。

写回 MP4 需要 `ffmpeg` 和 `ffprobe`；写回 MKV 需要 MKVToolNix 的 `mkvmerge`、`mkvextract`、`mkvpropedit` 以及 `ffprobe`。两者都以同目录临时文件写入，核对原有轨道、章节和写回内容后替换源文件。使用 `--no-write-back` 时不修改视频。

### split — 分离视频资源与字幕

```text
analysis-video split <video> [--out DIR]
```

将视频流无重编码复制到 `cache/video.mkv`，可用文字字幕轨提取到 `subs/track<n>.srt`。不提取音频文件，不执行语音识别。

返回 `has_audio` 表示原视频是否有音轨，不代表是否写了音频文件。`subtitles` 列出发现的字幕轨；跳过的图像字幕、强制字幕轨保留 `skipped` 原因。

### subtitles — 读取已有字幕

```text
analysis-video subtitles <video> [--out DIR] [--transcript PATH]
    [--no-subtitles] [--force] [--segments]
```

必要时先执行 split。仅保存所选字幕来源及指纹，不保存对白副本。没有可用字幕时记录空来源。`--force` 重新选择并读取字幕，取消 frames 的完成标记；随后运行 `frames` 更新已有材料。`--segments` 为只读模式：从已选字幕读取全片段落并输出到 stdout，不写文件，不能与字幕选择选项同时使用。

### frames — 检测、取帧和材料导出

```text
analysis-video frames <video> [--out DIR]
    [--mask IMAGE]
    [--roi x1,y1,x2,y2] [--exclude x1,y1,x2,y2 ...]
    [--anchor-threshold F] [--rate-threshold F] [--cut-area-threshold F]
    [--read-long-edge PIXELS] [--sharpness-threshold F]
    [--dedup-threshold PERCENT] [--dedup-window FRAMES] [--video-type TYPE]
```

要求 split 已完成；未读取字幕时自动读取，无可用字幕也继续处理。重建全片，复用检测信号缓存；`requested/` 中的手动补帧保留，重新计算它们与对白的对应关系。自动生成 HTML。`review.md` 不会被删除，是否过期由材料指纹决定。

### frame — 按需补帧

```text
analysis-video frame <video> [--out DIR] --at SECONDS --reason TEXT
```

要求 frames 已完成。`--at` 为秒数，须在视频范围内；`--reason` 必填，用于记录补帧依据。

为避开过渡，实际截图一般取请求时间后 0.3 秒，仍在运动时取后 1.3 秒，靠近结尾时裁到有效范围。返回的 `time` 可与 `at` 不同；`said_at` 对应请求时刻的对白。

相同 `at` 与 `reason` 重复调用会复用已有截图，返回 `skipped: true`。图片为原分辨率，保存在 `requested/`，同步写入 metadata 并刷新 HTML。返回亮度 `yavg`，低于 5 时附警告，黑暗或空白截图本身不算错误。

### contact-sheet — 按时间拼接关键帧

~~~sh
analysis-video contact-sheet <video> [--out DIR] [--per-scene] [--cols N] [--cell-w 380] [--max-edge 1568] [--min-cell-w 280] [--quality 88] [-o FILE | --output FILE]
~~~

也可直接传分析目录或其 cache/read 目录。只读取已有截图，不重新解码视频；默认按时间自动选列和分页。--per-scene 按 frames.json 中的 screen 分组。优先读最新缩略图，缺失或过期时读原图。--max-edge 用于估算缩放，不裁剪实际输出；最小格宽默认取 280 与格宽中的较小值。固定列数无法满足预算时也会分页。

默认复用 cache/sheets/ 中匹配输入与布局的 JPEG；清理 cache 后可重建。--output 另存 JPEG 或 PNG，多页自动加 _001 等后缀，不覆盖已有文件。JSON 的 sheets 列出各页路径、时间范围、帧数、网格、估算格宽和缓存命中情况；tokens_est 按统一读图规则估算，不计入原有 next.cost。小字请按时间回看原图。

### thumbnail — 读取或重建缩略图

```text
analysis-video thumbnail <video> frames/<文件名>.jpg [--out DIR]
```

传入 `context.md` 中的相对原图路径。返回缩略图的绝对路径 `image`、尺寸、估算 token 及是否复用。缺失时按本次分析的阅读尺寸从原图生成，不解码视频，不修改报告或分析状态。

### report — 生成用户 HTML 查看页

```text
analysis-video report <video> [--out DIR]
    [-o PATH | --output PATH] [--embed-video] [--full-signals] [--title TEXT] [--force]
```

从现有材料重新导出，不重新解析。默认刷新分析目录下的 `report.html`；`-o` / `--output` 另存文件，覆盖已有另存文件需 `--force`。`--embed-video` 将原视频内嵌，`--title` 自定义标题。

右侧支持章节／画面切换，优先读取原视频内嵌章节，其次读取分析目录的 chapters.json；无章节时只显示画面。章节格式与返回字段见 outputs。

点击播放器下方「字幕」切换或关闭内嵌文字字幕，默认关闭；图片字幕跳过。字幕随 HTML 内嵌，轨道与读取提示分别返回 subtitle_tracks、subtitle_warnings。

「曲线分析」显示保留帧与全部候选的取帧密度，并在缓存可用时显示相对锚帧差异、相邻帧变化率和显著变化面积。阈值、转场、锚点更新和取帧位置随图展示，点击曲线可定位视频，不重新分析。默认长序列抽样；加 --full-signals 保留当前分析区间的全部检测信号点，放大时可检查细节，HTML 体积与浏览器开销相应增加。

播放器滚出视口后自动固定在右下角；返回按钮滚回原位置，关闭按钮暂停并收起小窗。

截图默认内嵌，视频默认引用原文件；分享独立文件时可内嵌视频，但文件会显著增大。旧版已清理原图的目录仍可使用根目录的 `read/` 副本。自动生成失败会保留解析材料并返回 `report_error`，按 `next` 重试即可。

### review — 保存 Agent 分析

```text
analysis-video review <video> [--out DIR] [--write -]
    [--force] [--export-dir DIR]
```

无 `--write` 时只查询 review 状态。`--write -` 只接受 UTF-8 标准输入，不接受文件路径；正文应由 Agent 阅读材料后编写。Shell 可将已写好的正文通过管道或重定向传入，注意保持 UTF-8。

`--force` 允许用不同正文覆盖仍为 `current` 的报告；过期报告无需此标志。`--export-dir` 额外复制为 `<视频文件名>.review.md`，不移动规范位置，也不追踪导出副本。

规范文件保存在 `<out>/review.md`，工具生成来源头部与材料指纹。不要自行插入工具的 review 标记。正文不能为空，最大 @REVIEW_MAX@。报告状态、幂等写入和完成判定见 `outputs`。

### clean — 清理可重建内容

```text
analysis-video clean <video> [--out DIR] [--level cache]
```

不传 `--level` 只预览空间占用，不删除。`cache` 删除 `cache/` 和旧版留在根目录的视频流与检测缓存；不再支持 `--level images`。原图、旧版根目录的 `read/`、字幕、review、补帧、HTML、蒙版和小型记录保留。

### status — 查询进度

```text
analysis-video status <video> [--out DIR]
```

不运行解析，返回原文件、阶段完成状态、review 状态，以及当前的 `next`。未开始的视频也可以查询。缺少阶段时，`next.command` 只推荐最早未完成的 split、subtitles 或 frames，不直接启动整套 analyze；调用方仍需先满足项目的外部转录要求。

### doctor — 检查运行环境

```text
analysis-video doctor
```

不接受视频路径或其他参数。报告视频分析所需库的安装情况。字段与异常处理见 `troubleshooting`。

### agent-guide — 阅读本指南

```text
analysis-video agent-guide [--topic TOPIC]
```

输出 Markdown，默认 `all`。`--topic` 可选 `workflow`、`commands`、`subtitles`、`translations`、`frames`、`outputs`、`troubleshooting`、`all`。参数默认值随程序常量生成，优先以安装版本的输出为准。

### install-skill — 生成 Agent 入口

```text
analysis-video install-skill [--dir DIR] [--agents-file PATH]
```

默认生成 Claude Code 个人 Skill：`~/.claude/skills/analysis-video/`，设置 `CLAUDE_CONFIG_DIR` 时使用其下的 `skills/`。`--dir` 是 Skills 父目录，例如 `./.claude/skills`。生成 `SKILL.md`、`references/maintenance.md` 与 `LICENSE`。

Skill 只保留入口和工作约定，运行参数按需从 `agent-guide` 读取，维护参考只在安装、更新或修复时读取。环境遵循项目约定；自动发现取决于 Agent 的加载目录。

`--agents-file` 适用于不支持 Skill 的环境：将完整指南写入规则文件的成对标记内，重装替换该区块。标记缺失、重复或顺序错误时返回 `agents-file-markers`，不写文件；修复标记或选择新文件后重试。

结果含 `path` 和 `action`（`created`、`updated`、`appended`、`unchanged`）；Skill 安装另含 `license_path`、`maintenance_path`。缺失参考文件会补齐；相同内容不重写。单个文件原子写入，多文件不是整体事务，失败后可重试补齐。

### 全局选项

```text
analysis-video --version
analysis-video <command> --help
```

两者输出文本。缺失或未知子命令、未知参数为退出码 2。

## 通用参数

### `<video>` 与 `--out DIR`

所有接收 `<video>` 的命令均接受源视频或已有分析目录。分析目录须有 `state.json`，原视频仍须存在；否则分别返回 `not-analyzed` 或 `source-missing`。

默认使用原视频旁的 `<视频名>.analysis/`，不含视频扩展名；短目录名已被占用时使用 `<视频名>.<扩展名>.analysis/`。已有同源的分析目录会继续复用。两个名称都被占用时请指定 `--out`。使用自定义目录后，每次调用沿用该目录；直接传分析目录时不必再传 `--out`。结果中的目录路径为绝对路径，图像条目通常相对分析目录。
