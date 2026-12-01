# analysis-video-gui

用于人工检查 analysis-video 解析结果的可选桌面工具。读取已有分析目录，提供播放器、候选帧画廊、时间线和对齐检查；不启动解析流水线。

GUI 与核心 CLI 独立打包、分别管理版本。安装 GUI 会引入核心包及 Qt，核心用户无需安装 GUI。

![GUI 工作台中的播放器、画廊、时间线和对齐检查窗口](https://raw.githubusercontent.com/Weydon-Ding/analysis-video/main/docs/media/gui-workbench.png)

## 使用

先按[安装文档](https://github.com/Weydon-Ding/analysis-video/blob/main/docs/INSTALLATION.md#可选-gui)安装并完成解析，然后打开视频或分析目录：

```sh
analysis-video-gui lecture.mp4.analysis
```

| 窗口 | 作用 |
| --- | --- |
| 主面板 | 切换语言和分析单元，管理窗口、布局与状态 |
| 播放器 | 播放、跳转、人工标记重要时刻 |
| 时间线 | 显示三类检测信号、阈值与事件 |
| 画廊 | 查看保留及拒绝的候选帧 |
| 对比报告 | 将人工标记与检测结果比较，导出 `compare.json` |
| 对白对齐 / 画面对齐 | 检查讲解与截图的对应关系 |

各窗口为独立系统窗口，可分布在不同显示器。播放器通过 PyAV 解码，音频输出使用 PortAudio。

## 人工评估

播放时按 `F` 标记应当保留的时刻，保存到 `user_flags.json`。对比报告在时间容差内匹配标记与保留帧：召回率衡量人工标记被命中的比例，精确率衡量检测帧落在标记附近的比例。默认容差为 2 秒；未标记时指标留空。结果取决于人工标记是否充分。

GUI 监视解析目录变化。CLI 重建单元期间面板可能暂时清空，完成后刷新；启动时尚无单元的情况，首次生成后需重启 GUI。

## 环境与许可证

Python、系统库与平台限制集中在[安装文档](https://github.com/Weydon-Ding/analysis-video/blob/main/docs/INSTALLATION.md)。Linux 播放音频需要系统 PortAudio 库。

本包采用 MIT。PySide6-Essentials 使用 LGPL，再分发需遵守其声明义务。
