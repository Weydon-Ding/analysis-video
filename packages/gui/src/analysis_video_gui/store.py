"""只读取核心生成的 .analysis 产物，不重新实现分析；监听 metadata、frames、transcript 和信号缓存变化，CLI 重算后通知刷新。"""
import bisect
import json
from collections import Counter
from pathlib import Path

import numpy as np
from PySide6.QtCore import QFileSystemWatcher, QObject, QTimer, Signal

from analysis_video import media


class Store(QObject):
    reloaded = Signal()

    def __init__(self, video_path: Path, out_dir: Path, unit: str | None = None,
                 parent=None):
        super().__init__(parent)
        self.video_path = video_path
        self.root = out_dir            # 视频根目录存转录及检测缓存。
        self.unit = unit or self._first_unit()
        self.out_dir = self.root / "runs" / self.unit if self.unit else self.root
        self.window: list[float] = [0.0, 0.0]

        self.metadata: dict = {}
        self.frames: list[dict] = []       # 按时间排序的采纳帧。
        self.rejected: list[dict] = []
        self.requested: list[dict] = []
        self.segments: list[dict] = []
        # times/anchor/rate/area + anchor_threshold/rate_threshold/cut_area_threshold
        self.series: dict | None = None
        self.transitions: list[tuple[float, float]] = []  # 转场开始至触发点的区间。
        self.duration: float = 0.0
        self.screens: list[list[float]] = []

        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(500)
        self._debounce.timeout.connect(self.reload)

        self._watcher = QFileSystemWatcher(self)
        self._watcher.directoryChanged.connect(self._on_fs_event)
        self._watcher.fileChanged.connect(self._on_fs_event)
        self._rearm_watcher()

        self.reload()

    def _on_fs_event(self, _path: str) -> None:
        self._rearm_watcher()
        self._debounce.start()

    def _rearm_watcher(self) -> None:
        """重新挂载文件监听，兼容首次尚无目录及重算删除重建目录造成的监听断开。"""
        watched = set(self._watcher.directories()) | set(self._watcher.files())
        targets = [self.root, self.out_dir.parent, self.out_dir,
                   self.out_dir / "metadata.json", self.root / "transcript.json"]
        for p in targets:
            if p.exists() and str(p) not in watched:
                self._watcher.addPath(str(p))

    # 加载。

    def reload(self) -> None:
        self.metadata = self._read_json("metadata.json") or {}
        self.frames = self.metadata.get("frames", [])
        self.rejected = self.metadata.get("rejected", [])
        self.requested = self.metadata.get("requested", [])
        transcript = self._read_json("transcript.json", root=True) or {}
        self.segments = transcript.get("segments",
                                       self.metadata.get("transcript", {}).get("segments", []))
        self.duration = float(self.metadata.get("source", {}).get("duration", 0.0))
        if not self.duration:
            try:
                self.duration = media.get_duration(self.video_path)
            except Exception:
                self.duration = 0.0

        self.window = self.metadata.get("window", [0.0, self.duration])
        self.screens = self.metadata.get("screens", [])
        # 全视频时间序列来自共享测量缓存，事件与阈值来自当前单位 frames.json，分别读取。
        build = self._read_json("frames.json") or {}
        params = build.get("params", {})
        npz = self.root / "detect_signals.npz"
        self.series = None
        self.transitions = []
        if npz.exists():
            try:
                d = np.load(npz)
                fps = float(d["fps"])
                n = len(d["anchor_series"])
                times = d["time_series"] if "time_series" in d else np.arange(n) / fps
                self.series = {
                    "times": times, "anchor": d["anchor_series"],
                    "rate": d["rate_series"], "area": d["area_series"],
                    "anchor_threshold": float(params.get("anchor_threshold", 0.02)),
                    "rate_threshold": float(params.get("rate_threshold", 0.0015)),
                    "cut_area_threshold": float(params.get("cut_area_threshold", 0.02)),
                }
            except Exception:
                self.series = None
        # 从事件到新画面截图的变化区间，用于解释为何在此切分。
        lo, hi = self.window
        self.transitions = [(float(e["time"]), float(e["after_time"]))
                            for e in build.get("events", [])
                            if lo <= float(e["time"]) <= hi]

        self._frame_starts = [f["time"] for f in self.frames]
        self._seg_starts = [s["start"] for s in self.segments]
        self.reloaded.emit()

    # 分析单位。

    def available_units(self) -> list[dict]:
        idx = self.root / "runs" / "index.json"
        if not idx.exists():
            return []
        try:
            return json.loads(idx.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return []

    def _first_unit(self) -> str | None:
        entries = self.available_units()
        return entries[0]["name"] if entries else None

    def set_unit(self, name: str) -> None:
        """切换单位并发 reloaded，由窗口自行刷新。"""
        if name == self.unit:
            return
        self.unit = name
        self.out_dir = self.root / "runs" / name
        self._rearm_watcher()
        self.reload()

    def _read_json(self, name: str, root: bool = False):
        p = (self.root if root else self.out_dir) / name
        if not p.exists():
            return None
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None  # CLI 可能正在写入，读取失败时等待下一次监听事件。

    # 同步面板共用的时间查询。

    def frame_index_at(self, t: float) -> int | None:
        """返回 t 所在采纳帧索引，区间为 [time_i, time_{i+1})；考虑 metadata 两位小数与真实 PTS 的误差，边界加容差。"""
        i = bisect.bisect_right(self._frame_starts, t + 0.05) - 1
        return i if i >= 0 else None

    def segment_index_at(self, t: float) -> int | None:
        i = bisect.bisect_right(self._seg_starts, t) - 1
        if i >= 0 and self.segments[i]["end"] >= t:
            return i
        return None

    def rejected_in(self, start: float, end: float) -> list[dict]:
        return [r for r in self.rejected if start <= r["time"] < end]

    def source_counts(self) -> Counter:
        """按检测依据统计采纳帧，多依据帧分别计入各类。"""
        return Counter(s for f in self.frames for s in f["sources"])

    def series_at(self, t: float) -> tuple[float, float, float] | None:
        """返回 t 的原始 anchor diff、瞬时变化率、切换面积，不归一化。"""
        if self.series is None:
            return None
        i = int(np.searchsorted(self.series["times"], t))
        i = min(max(i, 0), len(self.series["times"]) - 1)
        return (float(self.series["anchor"][i]), float(self.series["rate"][i]),
                float(self.series["area"][i]))

    @staticmethod
    def _jump(sorted_times: list[float], t: float, forward: bool) -> float | None:
        eps = 0.05
        if forward:
            i = bisect.bisect_right(sorted_times, t + eps)
            return sorted_times[i] if i < len(sorted_times) else None
        i = bisect.bisect_left(sorted_times, t - eps) - 1
        return sorted_times[i] if i >= 0 else None

    def next_frame_time(self, t: float, forward: bool = True) -> float | None:
        return self._jump(self._frame_starts, t, forward)

    def mark_times(self, kind: str) -> list[float]:
        """按类型返回升序标记时间，作为遍历的唯一来源。"""
        return {
            "frame": self._frame_starts,
            "rejected": sorted(r["time"] for r in self.rejected),
            "requested": sorted(r["time"] for r in self.requested),
            "screen": [a for a, _ in self.screens],
            "transition": sorted(a for a, _ in self.transitions),
            "segment": self._seg_starts,
        }.get(kind, [])
