# examples — 演示资源生成脚本

`docs/media/` 中用于公开展示的演示视频、分析示意图和 GUI 截图由这里的脚本生成。图示应能追溯数据来源，流水线变化后也能用同样的命令重新生成。流程 SVG 由 `site/make_diagrams.py` 生成。

## 为什么使用合成视频

本地 `testdata/` 中的素材来自他人的 YouTube 课程，不作为本仓库公开资源分发。这里自行绘制介绍工具流水线的幻灯片并编码成视频，方便公开展示和复现。

## 生成顺序

后面的脚本依赖前面生成的视频及分析产物，按以下顺序运行：

```bash
uv run python examples/make_demo_video.py            # 生成 docs/media/demo-pipeline.mp4 和 .en.srt
uv run analysis-video analyze docs/media/demo-pipeline.mp4
uv run python examples/make_context_figure.py        # 生成 docs/media/context-example.png
uv run python examples/make_gui_screenshot.py        # 生成 GUI 截图
```

| 文件 | 产物 | 输入 |
|---|---|---|
| `make_demo_video.py` | 41 秒合成课程视频，含无声音轨及配套字幕 | 无 |
| `make_context_figure.py` | 将 context.md 的一个条目与其引用的画面并排展示 | 上述视频的分析结果 |
| `make_gui_screenshot.py` | 使用真实分析结果打开 GUI，通过离屏渲染截图 | 上述视频的分析结果 |
| `demo_style.py` | 绘图脚本共用的配色和字体 | 无 |

没有引入新的依赖：Pillow 绘图、PyAV 编码、PySide6 截图，均属于现有工作区依赖。以上本地命令使用工作区源码；通过 Git 安装的调用方式见根目录 README。

## 预期结果

演示视频特意展示检测器的行为，预期统计如下：

```text
[frames] 事件 4 个 — 各信号 anchor 4、cut 4、rate 4
[frames] 4 个待判断的画面中有 3 个始终未变 — 跳过结束状态候选
[frames] 完成：保留 6 个 / 拒绝 0 个
          "n_screens": 5, "n_frames": 6, "n_rejected": 0
```

上方为便于理解的中文日志示意，精确文案以当前 CLI 输出为准。

关键是 **5 个画面、6 张图片**。四张静态幻灯片各保留一张；10～29 秒逐步书写的板书同时保留首次出现和最终完成两个状态。若统计不同，先检查演示所要验证的行为是否发生变化；`make_demo_video.py` 的文档字符串记录了各阈值下的实测依据。

## 哪些产物提交到仓库

`docs/media/` 的演示 MP4、SRT 和 PNG 是公开、可复现的示例资源，可以提交。分析目录 `docs/media/demo-pipeline.mp4.analysis/` 已由 .gitignore 中的 `*.analysis/` 排除，无需提交可重新生成的中间产物。

这仅适用于仓库自带的合成演示素材，不表示应提交用户视频、私人字幕或批量分析输出。
