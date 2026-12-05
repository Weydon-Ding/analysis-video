# analysis-video 核心包

命令行视频解析工具：从本地视频生成按时间对齐的转录、关键帧、Markdown、JSON 和用户 HTML 查看页。解析过程不调用 LLM，Agent 读取材料后通过 `review` 保存内容分析。

核心包提供 CLI 和单文件 HTML 查看器。读取本地视频和已有字幕，没有字幕时继续分析画面。检测信号曲线随报告一同生成，无需额外依赖。

## 安装与使用

在已有 uv 项目中：

```sh
uv add "analysis-video @ git+https://github.com/Weydon-Ding/analysis-video.git@main#subdirectory=packages/core"
uv run --locked analysis-video analyze lecture.mp4
uv run --locked analysis-video status lecture.mp4
```

更多安装方式见[安装文档](https://github.com/Weydon-Ding/analysis-video/blob/main/docs/INSTALLATION.md)。

## 运行参考

使用当前版本随包分发的中文指南：

```sh
analysis-video agent-guide --topic workflow
analysis-video agent-guide --topic subtitles
analysis-video agent-guide --topic commands
```

省略 `--topic` 输出完整指南。其余主题为 `translations`、`frames`、`outputs`、`troubleshooting`。字幕读取规则统一放在 `subtitles`，参数默认值由代码常量填入。

- [项目介绍](https://github.com/Weydon-Ding/analysis-video/blob/main/README.md)
- [在线阅读指南源码](https://github.com/Weydon-Ding/analysis-video/blob/main/packages/core/src/analysis_video/guides/workflow.md)
- [开发与测试](https://github.com/Weydon-Ding/analysis-video/blob/main/docs/DEVELOPMENT.md)
- [发布流程](https://github.com/Weydon-Ding/analysis-video/blob/main/docs/RELEASING.md)

## 许可证

MIT，见随包附带的 LICENSE。
