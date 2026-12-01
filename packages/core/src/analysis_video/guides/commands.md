## 命令参考

下列调用形式覆盖所有子命令与参数。通用参数见本节末尾；转录参数详细语义见 `transcription`，检测参数见 `frames`。未知参数返回输入错误，不会被忽略。

### analyze — 执行解析流水线

```text
analysis-video analyze <video> [--out DIR]
    [--transcript PATH] [--sub-lang CODE] [--no-subtitles]
    [--model SIZE] [--stt-backend NAME] [--language CODE]
    [--asr-url URL] [--asr-timeout SECONDS]
    [--range A-B ...] [--anchor-threshold F] [--rate-threshold F]
    [--cut-area-threshold F] [--read-long-edge PIXELS]
    [--sharpness-threshold F] [--dedup-threshold PERCENT]
    [--dedup-window FRAMES] [--video-type TYPE]
    [--until split|transcribe|frames]
```

`--until` 决定停止阶段：`split` 生成视频资源与字幕轨；`transcribe` 生成转录；默认 `frames` 生成画面材料和 HTML。随后按 `next` 读取材料、保存 review。

已完成的转录会复用，改变 `--model`、后端或服务地址不会强制重识别。此命令没有 `--force`；需重新转录时，先执行 `transcribe --force`，再运行 `analyze`。字幕输入变化触发的自动重转录规则见 `transcription`。

### split — 分离视频资源与字幕

```text
analysis-video split <video> [--out DIR]
```

将视频流无重编码复制到 `video.mkv`，可用文字字幕轨提取到 `subs/track<n>.srt`。不产生常驻 `audio.wav`；语音后端在需要时解码原视频，远程后端使用临时 WAV。

返回 `has_audio` 表示原视频是否有音轨，不代表是否写了音频文件。`subtitles` 列出发现的字幕轨；跳过的图像字幕、强制字幕轨保留 `skipped` 原因。

### transcribe — 生成转录

```text
analysis-video transcribe <video> [--out DIR] [--transcript PATH]
    [--sub-lang CODE] [--no-subtitles] [--model SIZE] [--stt-backend NAME]
    [--asr-url URL] [--asr-timeout SECONDS] [--language CODE] [--force]
```

必要时先执行 split。优先使用字幕，再使用语音后端，结果写入 `transcript.json`。`--force` 强制重做；实际写入新转录后会取消 frames 的完成标记，但保留旧产物，需继续运行 `frames` 或 `analyze`。

### frames — 检测、取帧和材料导出

```text
analysis-video frames <video> [--out DIR] [--range A-B ...]
    [--anchor-threshold F] [--rate-threshold F] [--cut-area-threshold F]
    [--read-long-edge PIXELS] [--sharpness-threshold F]
    [--dedup-threshold PERCENT] [--dedup-window FRAMES] [--video-type TYPE]
```

要求 transcribe 已完成。重建目标单元，复用检测信号缓存；`requested/` 中的手动补帧保留，重新计算它们与对白的对应关系。自动生成 HTML。review 文件位于单元目录之外，不会被删除，是否过期由材料指纹决定。

### frame — 按需补帧

```text
analysis-video frame <video> [--out DIR] --at SECONDS --reason TEXT [--run NAME]
```

要求 frames 已完成。`--at` 为秒数，须在视频及所选单元范围内；`--reason` 必填，用于记录补帧依据。多个单元时必须指定 `--run`。

为避开过渡，实际截图一般取请求时间后 0.3 秒，仍在运动时取后 1.3 秒，靠近结尾时裁到有效范围。返回的 `time` 可与 `at` 不同；`said_at` 对应请求时刻的对白。

相同 `at` 与 `reason` 重复调用会复用已有截图，返回 `skipped: true`。图片为原分辨率，保存在 `requested/`，同步写入 metadata 并刷新 HTML。返回亮度 `yavg`，低于 5 时附警告，黑暗或空白截图本身不算错误。

### report — 生成用户 HTML 查看页

```text
analysis-video report <video> [--out DIR] [--run NAME]
    [-o PATH | --output PATH] [--embed-video] [--title TEXT] [--force]
```

从现有材料重新导出，不重新解析。默认刷新单元内的 `report.html`；`-o` / `--output` 另存文件，覆盖已有另存文件需 `--force`。`--embed-video` 将原视频内嵌，`--title` 自定义标题。

右侧支持章节／画面切换，优先读取原视频内嵌章节，其次读取分析目录的 chapters.json；无章节时只显示画面。章节格式与返回字段见 outputs。

点击播放器下方「字幕」切换或关闭内嵌文字字幕，默认关闭；图片字幕跳过。字幕随 HTML 内嵌，轨道与读取提示分别返回 subtitle_tracks、subtitle_warnings。

「曲线分析」显示保留帧与全部候选的取帧密度，并在缓存可用时显示相对锚帧差异、相邻帧变化率和显著变化面积。阈值、转场和取帧位置随图展示，点击曲线可定位视频，不重新分析。

播放器滚出视口后自动固定在右下角；返回按钮滚回原位置，关闭按钮暂停并收起小窗。

截图默认内嵌，视频默认引用原文件；分享独立文件时可内嵌视频，但文件会显著增大。原图清理后优先使用 `read/` 副本，缺失的淘汰原图只保留记录与原因。自动生成失败会保留解析材料并返回 `report_error`，按 `next` 重试即可。

### review — 保存 Agent 分析

```text
analysis-video review <video> [--out DIR] [--run NAME] [--write -]
    [--force] [--export-dir DIR]
```

无 `--write` 时只查询 review 状态。`--write -` 只接受 UTF-8 标准输入，不接受文件路径；正文应由 Agent 阅读材料后编写。Shell 可将已写好的正文通过管道或重定向传入，注意保持 UTF-8。

`--run` 指定分析单元，仅有一个时可省略。`--force` 允许用不同正文覆盖仍为 `current` 的报告；过期报告无需此标志。`--export-dir` 额外复制为 `<视频文件名>.<run>.review.md`，不移动规范位置，也不追踪导出副本。

规范文件保存在 `<out>/reviews/<run>.md`，工具生成来源头部与材料指纹。不要自行插入工具的 review 标记。正文不能为空，最大 @REVIEW_MAX@。报告状态、幂等写入和完成判定见 `outputs`。

### clean — 清理可重建内容

```text
analysis-video clean <video> [--out DIR] [--level cache|images]
```

不传 `--level` 只预览空间占用，不删除。`cache` 删除 `video.mkv`；`images` 在此基础上删除各单元的 `frames/` 原图。转录、review、阅读副本、补帧、HTML 和小型记录保留。先查看预览，按用户意图选择清理级别。详细保留范围见 `outputs`。

### status — 查询进度

```text
analysis-video status <video> [--out DIR]
```

不运行解析，返回原文件、阶段完成状态、各单元的材料路径与 review 状态，以及当前的 `next`。未开始的视频也可以查询。

### doctor — 检查运行环境

```text
analysis-video doctor
```

不接受视频路径或其他参数。报告必需库、可选能力、本地后端和默认模型缓存情况。远程 ASR 仅检查配置，不连接服务。没有语音后端不一定是错误：有字幕的视频无需后端。字段与异常处理见 `troubleshooting`。

### agent-guide — 阅读本指南

```text
analysis-video agent-guide [--topic TOPIC]
```

输出 Markdown，默认 `all`。`--topic` 可选 `workflow`、`commands`、`transcription`、`translations`、`frames`、`outputs`、`troubleshooting`、`all`。参数默认值随程序常量生成，优先以安装版本的输出为准。

### install-skill — 生成 Agent 入口

```text
analysis-video install-skill [--dir DIR] [--agents-file PATH]
```

默认生成 Claude Code 个人 Skill：`~/.claude/skills/analysis-video/`，设置 `CLAUDE_CONFIG_DIR` 时使用其下的 `skills/`。`--dir` 是 Skills 父目录，例如 `./.claude/skills`。生成 `SKILL.md`、`references/maintenance.md` 与 `LICENSE`。

Skill 只保留入口和工作约定，运行参数按需从 `agent-guide` 读取，维护参考只在安装、更新或修复时读取。环境遵循项目约定；自动发现取决于 Agent 的加载目录。

`--agents-file` 适用于不支持 Skill 的环境：将完整指南写入规则文件的成对标记内，重装替换该区块。标记缺失、重复或顺序错误时返回 `agents-file-markers`，不写文件；修复标记或选择新文件后重试。

结果含 `path` 和 `action`（`created`、`updated`、`appended`、`unchanged`）；Skill 安装另含 `license_path`、`maintenance_path`。缺失参考文件会补齐；相同内容不重写。单个文件原子写入，多文件不是整体事务，失败后可重试补齐。

### debug-report — 导出检测信号图

```text
analysis-video debug-report <video> [--out DIR] [--run NAME] [--label TEXT]
```

要求 frames 已完成和 `[viz]` 可选依赖。导出 PNG；`--label` 为图表标题，默认 `<video> — <run>`。多个单元时指定 `--run`。

### 全局选项

```text
analysis-video --version
analysis-video <command> --help
```

两者输出文本。缺失或未知子命令、未知参数为退出码 2。

## 通用参数

### `<video>` 与 `--out DIR`

所有接收 `<video>` 的命令均接受源视频或已有分析目录。分析目录须有 `state.json`，原视频仍须存在；否则分别返回 `not-analyzed` 或 `source-missing`。

`--out` 默认是原视频旁的 `<video>.analysis/`。使用自定义目录后，每次调用沿用该目录。直接传分析目录时不能再传 `--out`，否则返回 `target-conflict`。结果中的目录路径为绝对路径，图像条目通常相对所属单元。

### `--range A-B`

仅用于 analyze / frames，单位为秒，可包含小数，要求起点非负且小于终点。重复参数创建多个单元；相同范围去重并按起点排序，重叠范围不合并。终点超过视频不多于 0.5 秒时裁剪到结尾，再多则为 `range-out-of-range`。
