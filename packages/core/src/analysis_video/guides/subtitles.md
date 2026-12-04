## 字幕

本节集中说明已有字幕的读取与缓存行为。参数用于 `analyze` 和 `subtitles`，调用形式见 `commands`。

### 来源优先级

1. `--transcript PATH` 明确指定的字幕文件。
2. 视频旁的字幕文件与容器内文字字幕轨，合并排序后逐个尝试。
3. 没有可用字幕时生成空对白，继续画面检测、截图与报告。

`--no-subtitles` 跳过字幕，仅分析画面，与 `--transcript` 冲突。AV 不调用语音识别或翻译服务。

### 字幕选择

外置字幕支持 `.srt`、`.vtt` / `.webvtt`、`.smi` / `.sami`，位于视频同目录，例如 `lecture.srt`、`lecture.zh.srt`、`lecture.mp4.srt`。其他位置需用 `--transcript` 指定。外置 `.ass` / `.ssa` 不支持；容器内可提取的文字轨会由 split 转为 SRT。

自动排序首先看语言：`--sub-lang` 指定语言优先，其次未标语言，最后其他语言。语言相同时优先外置字幕，再看强制标记、默认轨、格式（SRT > VTT > SMI）、轨道序号或文件名。语言不匹配只降序，不直接拒绝。

`--sub-lang CODE` 未指定时参考系统 locale：`LC_ALL` > `LC_MESSAGES` > `LANG` > `LANGUAGE`。`C`、`POSIX` 或未设置表示无偏好。支持地区子标签和常见二/三字母代码对应；不转换 `ger`、`fre`、`chi` 等旧 ISO 639-2/B 别名，这类输入可用 `--transcript` 明确选择。

自动候选出现以下情况会被跳过，原因保留后继续尝试下一项：

- 少于 @MIN_CUES@ 条字幕；
- 覆盖不足视频时长的 @MIN_COVERAGE@；
- 时间跨度明显超出视频；
- 超过 @MAX_ROLLUP@ 的字幕以前一条文本开头，表现为滚动重复。

这些是结构检查，不保证字幕准确。不能仅因字幕自动生成就断言质量更差；滚动重复检查针对的是文本结构。

明确指定的 `--transcript` 可绕过上述质量门限，问题写入 `source.notes`；文件不存在、不可读或无可用字幕时仍返回错误，不静默改用其他来源。要明确选择某个内嵌轨，可先 split，再将对应 `subs/track<n>.srt` 传入。

转录来源在 `source.kind` 中记录为 `explicit`、`sidecar`、`embedded` 或 `none`。`source.notes` 记录选择、拒绝和回退依据。字幕只有句级时间，`words` 为空，不应假设每次都有词级时间戳。

`source.language` 表示实际语言，`source.target_language` 表示字幕目标语言，`target_language_source` 是 `requested`、`locale` 或空值。语言不匹配时返回 `language_mismatch`，应先分清是用户要求还是系统默认。重用转录时，本次命令结果反映本次偏好，文件仍保留生成时的偏好。

### 缓存与重新读取

已有对白会复用；字幕输入变化或切换 `--no-subtitles` 会重新读取。修改字幕内容但文件大小不变，或需要重新选择内嵌轨时，执行：

~~~sh
analysis-video subtitles <video> --force
analysis-video analyze <video>
~~~

两条命令使用同一输出目录，第一条附带所需的字幕参数。更新对白后 frames 标记失效，旧文件保留；再次运行 frames / analyze 更新画面与对白的对应关系。

旧分析目录的 transcript.json 仍可读取。AV 不生成语音转录，需要识别语音时请在外部工具中生成字幕，再交给 AV。
