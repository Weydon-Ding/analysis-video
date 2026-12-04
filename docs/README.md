# 文档导航

| 需要做什么 | 阅读位置 |
| --- | --- |
| 了解项目和快速试用 | [项目 README](../README.md) |
| 安装、选择环境、注册或更新 Skill | [安装文档](INSTALLATION.md) |
| 按步骤解析视频 | [工作流程](../packages/core/src/analysis_video/guides/workflow.md) |
| 查命令和参数 | [命令参考](../packages/core/src/analysis_video/guides/commands.md) |
| 读取已有字幕 | [字幕参考](../packages/core/src/analysis_video/guides/subtitles.md) |
| 在 HTML 中显示独立译文 | [翻译参考](../packages/core/src/analysis_video/guides/translations.md) |
| 调整取帧、预设、清晰度或图片预算 | [画面参考](../packages/core/src/analysis_video/guides/frames.md) |
| 查产物布局、review、返回值和清理 | [输出参考](../packages/core/src/analysis_video/guides/outputs.md) |
| 排查环境与运行故障 | [诊断参考](../packages/core/src/analysis_video/guides/troubleshooting.md) |
| 人工检查检测效果 | [Web 评估](../packages/core/src/analysis_video/guides/outputs.md#人工评估) |
| 修改代码、运行测试或维护文档 | [开发指南](DEVELOPMENT.md) |
| 构建和发布发行包 | [发布流程](RELEASING.md) |
| 重建演示视频和配图 | [示例说明](../examples/README.md) |

运行参考只维护在核心包的 `guides/` 中，随发行包分发；`analysis-video agent-guide --topic <主题>` 输出同一份内容，并将 `@…@` 替换为当前代码中的参数值。源码页面中的占位符不是用户配置项。

README 负责介绍和入口，安装文档负责环境，运行参考负责行为与参数，开发及发布文档负责维护。网站提供项目展示与文档链接，不另存一套参数手册。
