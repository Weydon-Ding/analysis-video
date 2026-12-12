## 字幕

本节说明已有字幕的读取与缓存行为。参数用于 `analyze` 和 `subtitles`，调用形式见 `commands`。

### 来源顺序

1. `--transcript PATH` 明确指定的字幕文件。
2. 视频旁第一条字幕文件，按文件名排序。
3. 容器内的文本字幕轨，按轨道顺序取第一条有对白的。
4. 都没有时生成空对白，继续画面检测、截图与报告。

`--no-subtitles` 跳过字幕，仅分析画面，与 `--transcript` 冲突。AV 不调用语音识别或翻译服务。

### 支持的格式

外置字幕支持 `.srt`、`.vtt` / `.webvtt`、`.smi` / `.sami`、`.ass` / `.ssa`。文件名只需以视频名开头，例如 `lecture.srt`、`lecture.zh.srt`、`lecture.1.ass`、`lecture.mp4.srt`。其他位置需用 `--transcript` 指定。

容器内的 ASS、mov_text 等文本轨由 split 解码并统一转为 SRT。位图字幕（PGS、VobSub 等）属于图片，需要 OCR，不在本工具范围；forced 轨视为不完整，不作为转录候选。

ASS/SSA 的矢量绘图坐标不作为对白；同一条字幕混排绘图和文字时，只丢弃绘图部分，保留文字及教程代码中的普通花括号。此规则同时用于外挂字幕和容器内字幕。旧版已提取的 SRT 若混入绘图坐标，需要从原容器重新提取；仅重建报告无法恢复已经丢失的绘图标记。

### 选择规则

不做语言、覆盖率或滚动检测排序，也不看 forced 标记：

- 显式指定 `--transcript` 时直接读取该文件，失败即报错，不切换到其他来源。
- 未指定时取视频旁文件名排序第一的字幕；读取失败则回退到容器文本轨。
- 字幕条数少、覆盖时间短都不影响采纳，是否完整由使用者判断。

转录来源在 `source.kind` 中记录为 `explicit`、`sidecar`、`embedded` 或 `none`。`source.language` 取自文件名或容器声明，仅作记录，不做匹配。字幕只有句级时间，`words` 为空。

### 缓存与重新读取

字幕文件是对白的唯一输入。新分析不生成 `transcript.json`，只在状态和分析元数据中记录选中的字幕及其 SHA-256。内嵌字幕使用 split 提取的字幕文件。`report`、`frame` 和 `subtitles --segments` 会验证各自使用的来源；文件缺失或变化时拒绝静默切换。已有 Markdown 和 HTML 不会因字幕改动而被删除。

~~~sh
analysis-video subtitles <video> --force
analysis-video frames <video>
~~~

主动更换字幕时，两条命令使用同一输出目录，第一条附带所需字幕参数。更新后 frames 标记失效，第二条重新对齐全片。

旧分析目录的既有文件不会被自动迁移；如需使用新格式重新分析，指定新的 `--out`。AV 不生成语音转录，需要识别语音时请在外部工具中生成字幕，再交给 AV。
