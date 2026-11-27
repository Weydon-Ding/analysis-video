"""检测层将测量与判定分开。

signals 解码视频并生成三条时间序列；events 根据序列决定事件和截图位置，不解码；overlay 确定应排除的固定字幕带；adaptive 用 PySceneDetect 补充候选事件。"""
from . import adaptive, events, overlay, signals

__all__ = ["signals", "events", "overlay", "adaptive"]
