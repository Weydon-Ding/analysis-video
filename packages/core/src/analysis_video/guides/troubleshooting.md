## 诊断与故障处理

### 环境检查

运行 `analysis-video doctor`，不带视频或路径参数。

- `modules.required`：核心必需库；缺失时返回 `core-deps-missing`、退出码 4。
- `modules.optional`：可选库的安装情况。

安装提示供参考；修改环境前遵循项目约定，维护现有 Git 来源、可选依赖与锁文件。Skill 用户按需读取安装目录的 `references/maintenance.md`。

### 退出码

| 退出码 | 含义 | 处理方式 |
| --- | --- | --- |
| `0` | 命令成功 | 查看结果及 `next`，不等于整个分析循环已完成 |
| `1` | 内部错误 | 保留错误信息并检查实现 |
| `2` | 输入、配置或数据格式错误 | 按 `error.kind`、`details` 和 `hint` 修正 |
| `3` | 前置阶段未完成 | 执行提示中的前置命令 |
| `4` | 本次运行需要的依赖不可用 | 检查运行环境 |

### 常见情况

| 错误或现象 | 原因与处理 |
| --- | --- |
| `video-not-found` | 检查用户提供的本地路径，工具不接受下载 URL |
| `source-mismatch` / `source-missing` | 原视频路径、大小改变或文件丢失；恢复原文件或另选输出目录重建 |
| `target-conflict` | 直接传分析目录时不要同时传 `--out` |
| `schema-mismatch` | 目录格式不受当前版本支持；保留旧结果，使用新的 `--out` |
| `stage-order` / `context-missing` | 按提示完成 split 或 frames，不能用旧文件绕过阶段检查 |
| `run-ambiguous` | 有多个分析单元，需要指定 `--run` |
| `viz-missing` | 检测信号图需要 `[viz]`，普通解析与 HTML 不依赖它 |
| `report_error` | 解析材料仍保留，按 `next.command` 重新导出 HTML |
| 修改字幕后仍是旧对白 | 字幕缓存被复用；按 `subtitles` 的重做步骤操作 |
| `review-exists` | 不同正文要覆盖 current 报告，需明确 `--force` |
| review 为 stale | 材料指纹改变，重新阅读后保存分析 |
| `agents-file-markers` | 规则文件中的指南标记不成对；修复或换文件，命令未写入 |

字幕文本不理想时先看 `source.kind`、`source.path` 与 `source.notes`，确认实际采用的字幕及选择依据。
