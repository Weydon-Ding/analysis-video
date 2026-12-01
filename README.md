# analysis-video

把本地教学视频、录屏和图解教程解析为 **时间对齐的文字与截图**，供 Agent 理解，并自动生成供人浏览的 HTML 报告。

![按画面状态组织截图、显示时间与讲解的 context.md 示例](docs/media/context-example.png)

## 能做什么

- 优先读取外置或内嵌字幕，无可用字幕时使用本地 Whisper 或远程 Whisper ASR。
- 按画面变化提取候选帧，保留初始画面与逐步完成的板书，支持动态人物等类型预设、可选清晰度过滤、滑动窗口去重和指定时间补帧。
- 自动导出 `context.md`、JSON、截图和 `report.html`，支持分段处理、恢复与清理。
- HTML 可读取独立译文并以双语展示；译文由后续 Agent 生成，见[翻译参考](packages/core/src/analysis_video/guides/translations.md)。
- HTML 右侧支持章节／画面导航，优先读取视频自带章节，也可使用独立 chapters.json。
- HTML 的曲线分析显示取帧分布及三种画面变化信号，可查看阈值并点击定位视频。
- 播放器滚出页面后自动缩成右下角悬浮小窗，可关闭或返回原位置。
- 播放器支持切换视频内嵌文字字幕，字幕随 HTML 内嵌；ASS 样式简化，图片字幕跳过。
- Agent 阅读材料后通过 `review` 保存分析，工具追踪它是否仍对应当前材料。

程序负责解析，不调用 LLM 解释视频。内容理解、转录校对和笔记编写由后续 Agent 完成。默认策略主要适合画面相对稳定的视频；动态人物预设依赖自适应场景检测，不分析同一镜头内的动作阶段。

## 快速开始

Python 3.11+。在已有 uv 项目根目录加入核心包并生成项目级 Skill：

```sh
uv add "analysis-video @ git+https://github.com/Weydon-Ding/analysis-video.git@main#subdirectory=packages/core"
uv run --locked analysis-video install-skill --dir ./.claude/skills
uv run --locked analysis-video analyze lecture.mp4
```

恢复已有项目环境用 `uv sync --locked`。全局安装、临时运行、本地源码、GUI 和可选依赖见[安装文档](docs/INSTALLATION.md)。基础安装可处理有字幕的视频；语音识别配置见[转录参考](packages/core/src/analysis_video/guides/transcription.md)。

仓库内附有 [41 秒演示视频](docs/media/demo-pipeline.mp4)，无音频、附字幕。在源码开发环境中可以运行：

```sh
uv run analysis-video analyze docs/media/demo-pipeline.mp4
```

默认检测结果为 5 个画面、6 张图片、0 个候选被拒绝，演示资源说明见 [examples](examples/README.md)。

## 结果在哪里

默认写入原视频旁的 `<视频文件名>.analysis/`：

| 产物 | 用途 |
| --- | --- |
| `context.md` | 分析单元索引 |
| `runs/<run>/context.md` 与 `read/` | Agent 阅读的画面、时间和对白 |
| `transcript.json`、`frames.json`、`metadata.json` | 转录来源、候选判定和审计记录 |
| `runs/<run>/report.html` | 用户浏览的图文报告，解析后自动生成 |
| `reviews/<run>.md` | Agent 阅读后提交的分析 |

HTML 在解析完成后即可查看，不依赖 review 正文。Agent 依照命令返回的 `next` 阅读、写入 review；所有单元的 review 有效时，工作循环才返回 `done`。完整布局见[输出参考](packages/core/src/analysis_video/guides/outputs.md)。

默认解码和画面处理在本地执行。本地语音识别首次使用可能下载模型；显式启用远程 ASR 时会将音频上传到指定服务。后续 Agent 如何发送材料取决于模型配置。

## 文档入口

| 文档 | 职责 |
| --- | --- |
| [安装](docs/INSTALLATION.md) | 环境、安装方式、可选依赖和 Skill 注册 |
| [使用指南](packages/core/src/analysis_video/guides/workflow.md) | 工作循环及按主题阅读入口 |
| [核心包](packages/core/README.md) | CLI 包的职责与入口 |
| [GUI](packages/gui/README.md) | 人工检查画面、对白和检测效果 |
| [开发](docs/DEVELOPMENT.md) | 源码导航、测试和文档维护 |
| [发布](docs/RELEASING.md) | 构建、发行检查和发布流程 |
| [更新记录](CHANGELOG.md) | 已发布版本的变更 |

安装版本的参数以 `analysis-video agent-guide` 为准，可用 `--topic` 只读相关章节。全部文档导航见 [docs](docs/README.md)。

## 许可证

MIT，见 [LICENSE](LICENSE)。可选 GUI 依赖 PySide6-Essentials（LGPL）；核心 CLI 不依赖 Qt。
