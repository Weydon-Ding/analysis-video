## 诊断与故障处理

### 环境检查

运行 `analysis-video doctor`，不带视频或路径参数。

- `modules.required`：核心必需库；缺失时返回 `core-deps-missing`、退出码 4。
- `modules.optional`：可选库的安装情况。
- `capabilities`：能力是否可用、用途及安装提示。语音识别还列出已安装后端、auto 选择、CUDA 和默认模型缓存情况。

缺少可选本地后端时可能返回 `available: false`，doctor 仍为退出码 0；有字幕的视频无需该能力。远程后端的配置有效也不等于服务可达。

模型 `cached: true/false/null` 分别表示已找到、未找到、无法判断。doctor 离线查看缓存，不下载模型，不预热识别。首次本地转录可能联网下载，网络或缓存问题在真正识别时返回。

安装提示供参考；修改环境前遵循项目约定，维护现有 Git 来源、可选依赖与锁文件。Skill 用户按需读取安装目录的 `references/maintenance.md`。

### 退出码

| 退出码 | 含义 | 处理方式 |
| --- | --- | --- |
| `0` | 命令成功 | 查看结果及 `next`，不等于整个分析循环已完成 |
| `1` | 内部错误 | 保留错误信息并检查实现 |
| `2` | 输入、配置或数据格式错误 | 按 `error.kind`、`details` 和 `hint` 修正 |
| `3` | 前置阶段未完成 | 执行提示中的前置命令 |
| `4` | 本次运行需要的依赖、模型或外部服务不可用 | 检查环境、网络或服务 |

### 常见情况

| 错误或现象 | 原因与处理 |
| --- | --- |
| `video-not-found` | 检查用户提供的本地路径，工具不接受下载 URL |
| `source-mismatch` / `source-missing` | 原视频路径、大小改变或文件丢失；恢复原文件或另选输出目录重建 |
| `target-conflict` | 直接传分析目录时不要同时传 `--out` |
| `schema-mismatch` | 目录格式不受当前版本支持；保留旧结果，使用新的 `--out` |
| `stage-order` / `context-missing` | 按提示完成转录或 frames，不能用旧文件绕过阶段检查 |
| `run-ambiguous` | 有多个分析单元，需要指定 `--run` |
| `stt-backend-missing` | 当前任务需要语音识别但无后端；查看字幕拒绝原因及安装提示 |
| `stt-model-unavailable` | 本地模型权重不可用，检查下载网络与缓存 |
| `asr-url-invalid` / `asr-timeout-invalid` / `asr-key-invalid` | 远程配置不符合要求，见 `transcription` |
| `asr-http-error` / `asr-unavailable` | 服务拒绝、连接失败或超时；检查状态码、服务日志和上传限制，工具不自动重试 |
| `asr-response-invalid` | 服务响应不是支持的 JSON 格式，或超过响应大小限制 |
| `viz-missing` | 检测信号图需要 `[viz]`，普通解析与 HTML 不依赖它 |
| `report_error` | 解析材料仍保留，按 `next.command` 重新导出 HTML |
| 改了模型或服务仍是旧对白 | 完成的转录被复用；按 `transcription` 的重做步骤操作 |
| `review-exists` | 不同正文要覆盖 current 报告，需明确 `--force` |
| review 为 stale | 材料指纹改变，重新阅读后保存分析 |
| `agents-file-markers` | 规则文件中的指南标记不成对；修复或换文件，命令未写入 |

字幕文本不理想时先看 `source.kind` 与 `source.notes`，确定实际使用的是字幕还是语音识别，再决定改配置。不要仅凭转录内容猜测所用模型。
