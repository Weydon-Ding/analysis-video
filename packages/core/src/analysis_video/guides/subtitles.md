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

### 选择规则

不做语言、覆盖率或滚动检测排序，也不看 forced 标记：

- 显式指定 `--transcript` 时直接读取该文件，失败即报错，不切换到其他来源。
- 未指定时取视频旁文件名排序第一的字幕；读取失败则回退到容器文本轨。
- 字幕条数少、覆盖时间短都不影响采纳，是否完整由使用者判断。

转录来源在 `source.kind` 中记录为 `explicit`、`sidecar`、`embedded` 或 `none`。`source.language` 取自文件名或容器声明，仅作记录，不做匹配。字幕只有句级时间，`words` 为空。

### 缓存与重新读取

已有对白会复用；字幕输入变化或切换 `--no-subtitles` 会重新读取。修改字幕内容但文件大小不变时，执行：

~~~sh
analysis-video subtitles <video> --force
analysis-video analyze <video>
~~~

两条命令使用同一输出目录，第一条附带所需的字幕参数。更新对白后 frames 标记失效，旧文件保留；再次运行 frames / analyze 更新画面与对白的对应关系。

旧分析目录的 transcript.json 仍可读取。AV 不生成语音转录，需要识别语音时请在外部工具中生成字幕，再交给 AV。
