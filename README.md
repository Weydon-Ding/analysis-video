# analysis-video

把本地教学视频、录屏和图解教程解析为 **时间对齐的文字与截图**，供 Agent 理解，并自动生成供人浏览的 HTML 报告。

![按画面状态组织截图、显示时间与讲解的 context.md 示例](docs/media/context-example.png)

## 能做什么

- 读取外置或内嵌字幕；没有可用字幕时继续分析画面。
- 按画面变化提取候选帧，保留初始画面与逐步完成的板书，支持动态人物等类型预设、可选清晰度过滤、滑动窗口去重和指定时间补帧。
- HTML 提供人工标记、漏检评估和曲线缩放；无需桌面 GUI 或本地服务。
- 自动导出 `context.md`、JSON、截图和 `report.html`，支持恢复与清理。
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

恢复已有项目环境用 `uv sync --locked`。全局安装、临时运行、本地源码和可选依赖见[安装文档](docs/INSTALLATION.md)。有无字幕均可分析；字幕读取规则见[字幕参考](packages/core/src/analysis_video/guides/subtitles.md)。

项目已有自动调度入口时优先使用它。缺少字幕且需要语音转录时，先执行 split，等外部字幕准备好后再读取字幕并执行一次 frames；完整顺序见[使用指南](packages/core/src/analysis_video/guides/workflow.md#转录与取帧顺序)。

仓库内附有 [41 秒演示视频](docs/media/demo-pipeline.mp4)，无音频、附字幕。在源码开发环境中可以运行：

```sh
uv run analysis-video analyze docs/media/demo-pipeline.mp4
```

默认检测结果为 5 个画面、6 张图片、0 个候选被拒绝，演示资源说明见 [examples](examples/README.md)。

## 结果在哪里

需要快速浏览时运行 `analysis-video contact-sheet <视频或分析目录>`，按时间自动布局、分页并复用 `cache/sheets/`。用 `--per-scene` 分画面拼图，或用 `-o overview.jpg` 另存；逐页路径与阅读预算见返回的 JSON。

默认写入原视频旁的 `<视频文件名>.analysis/`：

| 产物 | 用途 |
| --- | --- |
| `context.md` 与 `read/` | Agent 阅读的画面、时间和对白 |
| `state.json`、`frames.json`、`metadata.json` | 字幕来源与指纹、候选判定和审计记录 |
| `report.html` | 用户浏览的图文报告，解析后自动生成 |
| `review.md` | Agent 阅读后提交的分析 |

HTML 在解析完成后即可查看，不依赖 review 正文。Agent 依照命令返回的 `next` 阅读、写入 review；review 有效时，工作循环才返回 `done`。新版不自动迁移旧的分区间目录，请使用新的 `--out`。完整布局见[输出参考](packages/core/src/analysis_video/guides/outputs.md)。

视频解析在本地执行。下载和语音转录由外部工具完成，AV 只读取本地视频与已有字幕。后续 Agent 如何发送材料取决于模型配置。

## 文档入口

| 文档 | 职责 |
| --- | --- |
| [安装](docs/INSTALLATION.md) | 环境、安装方式、可选依赖和 Skill 注册 |
| [使用指南](packages/core/src/analysis_video/guides/workflow.md) | 工作循环及按主题阅读入口 |
| [核心包](packages/core/README.md) | CLI 包的职责与入口 |
| [Web 评估](packages/core/src/analysis_video/guides/outputs.md#人工评估) | 标记关键时刻、比较检测效果、导入导出 |
| [开发](docs/DEVELOPMENT.md) | 源码导航、测试和文档维护 |
| [发布](docs/RELEASING.md) | 构建、发行检查和发布流程 |
| [更新记录](CHANGELOG.md) | 已发布版本的变更 |

安装版本的参数以 `analysis-video agent-guide` 为准，可用 `--topic` 只读相关章节。全部文档导航见 [docs](docs/README.md)。

## 许可证

MIT，见 [LICENSE](LICENSE)。
