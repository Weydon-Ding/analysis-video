"""用户真值标记：人工指出必须提取的画面，保存于 user_flags.json。与检测帧在容差内匹配，计算 precision/recall，供阈值调优使用。"""
import json
from pathlib import Path

from PySide6.QtCore import QObject, Signal

from analysis_video.manifest import write_json_atomic


class FlagStore(QObject):
    changed = Signal()

    def __init__(self, out_dir: Path, parent=None):
        super().__init__(parent)
        self.path = out_dir / "user_flags.json"
        self.flags: list[dict] = []  # [{"time": float, "note": str}]
        if self.path.exists():
            try:
                self.flags = json.loads(self.path.read_text(encoding="utf-8"))["flags"]
            except Exception:
                self.flags = []

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)  # 未分析的会话也可标记。
        write_json_atomic(self.path, {"flags": self.flags})
        self.changed.emit()

    def add(self, time: float, note: str = "", dedupe_within: float = 0.25) -> None:
        t = round(time, 2)
        # 防止暂停时连续按 F 在同一位置重复添加。
        if any(abs(f["time"] - t) <= dedupe_within for f in self.flags):
            return
        self.flags.append({"time": t, "note": note})
        self.flags.sort(key=lambda f: f["time"])
        self._save()

    def remove(self, index: int) -> None:
        if 0 <= index < len(self.flags):
            del self.flags[index]
            self._save()

    def index_at(self, time: float, within: float = 0.6) -> int | None:
        """返回 time 附近 within 范围内最近标记，无则 None。"""
        if not self.flags:
            return None
        i = min(range(len(self.flags)), key=lambda i: abs(self.flags[i]["time"] - time))
        return i if abs(self.flags[i]["time"] - time) <= within else None

    def toggle(self, time: float, note: str = "", within: float = 0.6) -> bool:
        """附近有标记则删除，否则新增；返回是否新增，使同一操作位置可立即撤销。"""
        i = self.index_at(time, within)
        if i is not None:
            self.remove(i)
            return False
        self.add(time, note)
        return True

    def times(self) -> list[float]:
        return [f["time"] for f in self.flags]


def compare_metrics(flag_times: list[float], detected_times: list[float],
                    tolerance: float) -> dict:
    """真值与检测帧匹配指标，每个标记匹配容差内最近检测。"""
    matched_flags = []
    unmatched_flags = []
    for ft in flag_times:
        best = min(detected_times, key=lambda d: abs(d - ft), default=None)
        if best is not None and abs(best - ft) <= tolerance:
            matched_flags.append({"flag": ft, "detected": best, "gap": round(best - ft, 2)})
        else:
            unmatched_flags.append(ft)

    false_positives = [d for d in detected_times
                       if not any(abs(d - ft) <= tolerance for ft in flag_times)]

    n_f, n_d = len(flag_times), len(detected_times)
    recall = len(matched_flags) / n_f if n_f else None
    # 没有真值时缺少评价依据，不能显示 0% 暗示所有检测均错误。
    precision = (n_d - len(false_positives)) / n_d if (n_d and n_f) else None
    return {
        "tolerance": tolerance,
        "n_flags": n_f, "n_detected": n_d,
        "matched": matched_flags,
        "missed_flags": unmatched_flags,          # FN：用户需要但未检测到。
        "extra_detected": false_positives,        # FP：检测到但不在人工标准中。
        "precision": None if precision is None else round(precision, 3),
        "recall": None if recall is None else round(recall, 3),
    }
