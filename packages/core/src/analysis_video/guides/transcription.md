## 转录

本节集中说明字幕、本地语音识别和远程 Whisper ASR 的配置与缓存行为。参数用于 `analyze` 和 `transcribe`，调用形式见 `commands`。

### 来源优先级

1. `--transcript PATH` 明确指定的字幕文件。
2. 视频旁的字幕文件与容器内文字字幕轨，合并排序后逐个尝试。
3. 没有可用字幕时使用语音识别；无音轨则生成空转录。

`--no-subtitles` 跳过字幕，直接识别语音，与 `--transcript` 冲突。字幕即使格式正常，也可能是翻译、摘要或错位文本；需要原音内容时可用此选项。工具不会自动翻译。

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

转录来源在 `source.kind` 中记录为 `explicit`、`sidecar`、`embedded`、`whisper` 或 `none`。`source.notes` 记录选择、拒绝和回退依据。字幕只有句级时间，`words` 为空，不应假设每次都有词级时间戳。

`source.language` 表示实际语言，`source.target_language` 表示字幕目标语言，`target_language_source` 是 `requested`、`locale` 或空值。语言不匹配时返回 `language_mismatch`，应先分清是用户要求还是系统默认。重用转录时，本次命令结果反映本次偏好，文件仍保留生成时的偏好。

### 本地语音识别

基础安装不含 Whisper 后端。有字幕或使用远程 ASR 时无需安装本地 `[stt]`。需要本地识别时，按现有环境方式添加 `@STT_EXTRA@`；例如在 uv 项目中：

```sh
uv add "@STT_REQUIREMENT@"
```

安装方式的完整说明见仓库 `docs/INSTALLATION.md`；已有安装应保留原来源、约束及可选依赖，不要用此示例覆盖项目约定。

`--stt-backend NAME` 可选 @BACKENDS@，优先级为命令行 > `ANALYSIS_VIDEO_STT` > `auto`。`auto` 只选择已安装的本地后端：Apple Silicon 优先 MLX，其他平台优先 faster-whisper，再尝试另一个已安装后端。显式选择缺失的后端会报错，不自动切换。

本地 `[stt]` 按平台选择依赖；Apple Silicon 默认 MLX，若需 faster-whisper 可加 `[stt-fwhisper]`。实际支持受 Python 版本与上游 wheel 限制，以安装文档和 `doctor` 为准。

`--model SIZE` 可选 @MODELS@，默认 @MODEL_DEFAULT@。较大模型一般需要更多内存与计算时间，具体准确性取决于音频。首次本地识别可能下载 Hugging Face 模型权重，以后复用缓存；字幕路径不会加载模型。

`--language CODE` 指定语音语言，如 `zh`、`en`，默认自动检测。它与字幕排序使用的 `--sub-lang` 独立：有字幕时不会因为传了 `--language` 就重新识别音频。

### 远程 Whisper ASR

支持 whisper-asr-webservice 的 `POST /asr`，与 OpenAI 的 `/v1/audio/transcriptions` 不是同一个接口。基础安装即可使用，不需要本地语音后端或模型。

```powershell
$env:ANALYSIS_VIDEO_ASR_URL = "http://your-server:9000"
uv run --locked analysis-video analyze video.mp4 --stt-backend whisper-asr
```

| 配置 | 环境变量 | 说明 |
| --- | --- | --- |
| `--stt-backend whisper-asr` | `ANALYSIS_VIDEO_STT=whisper-asr` | 显式启用远程后端，`auto` 不会选择它 |
| `--asr-url URL` | `ANALYSIS_VIDEO_ASR_URL` | 服务根地址、反向代理路径或完整 `/asr` 地址 |
| `--asr-timeout SECONDS` | `ANALYSIS_VIDEO_ASR_TIMEOUT` | 正的有限秒数，默认 @ASR_TIMEOUT@ |
| 无命令行密钥参数 | `ANALYSIS_VIDEO_ASR_API_KEY` | 通过 `X-API-Key` 发送，不写进项目文件 |

显式参数优先于对应环境变量。地址必须为 HTTP(S)，不能带用户名、密码、查询参数或片段。字幕仍优先，有可用字幕时不上传音频；需强制识别音频时使用 `--no-subtitles`，已有缓存另见下一节。

上传为临时 16 kHz 单声道 WAV，表单字段 `audio_file`，不包含视频画面。请求参数为 `task=transcribe&output=json&encode=true&word_timestamps=true`，指定语音语言时另传 `language`。请求结束或失败后删除临时音频。

模型由服务端 `ASR_MODEL` 管理，客户端 `--model` 不会切换它。结果记录 `backend=whisper-asr`、`device=remote`、`model=server-configured`，保留接口地址但不保存 API Key。支持段内词级时间戳与顶层 `words`；无词级时间时保留段落时间，不虚构精度。

HTTP 错误或超时不自动重试、不回退到本地；重定向不会自动跟随。超过服务上传限制时会报错，当前不自动分块。`doctor` 只检查配置，不证明服务可达。

### 转录缓存与重做

已完成转录优先复用。更改模型、语音后端、服务地址或语音语言，不会自动绕过缓存。需要重识别时执行：

```sh
analysis-video transcribe <video> --force
analysis-video analyze <video>
```

第一条应附带本次所需的后端、语言、字幕和输出目录参数，或保留相应环境变量；第二条沿用同一个输出目录。

字幕输入例外：工具监测最高排名外置字幕的路径和大小，新增、移除、更换或大小改变可触发重转录。相同字节数的编辑不能识别，需 `--force`。更改字幕语言只有在最高排名外置文件随之改变时才自动重做；改选内嵌轨等情况也需 `--force`。

实际写入新转录后，frames 标记失效，旧材料保留，需重跑 frames / analyze 更新对白与图像对应关系；此前 `frame --at` 返回 `stage-order`。仅复用转录不会影响此状态。
