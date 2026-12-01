"""事件判定：从三条时间序列决定画面变化时间和截图位置，无需解码。

将事件识别和截图位置选择分开，调整阈值只需毫秒级计算。旧实现先锁定过渡再等待稳定，截图最多滞后 2.54 秒，还会吞掉等待期间的其他峰值。现在以峰值本身定义事件，仅在附近选图。

一次转场可能在多个信号和相邻帧上产生峰值；将邻近峰值合并，以最早峰值代表变化开始。"""
import numpy as np

# 瞬时变化率经常小幅波动，事件峰值应使用明显高于稳定阈值的尖峰标准。
RATE_PEAK_MULTIPLE = 8.0
# 此距离内的峰值归为同一转场：切换及不同信号的响应可能相差数帧。
MERGE_WINDOW = 0.5
# 寻找截图位置的最大时间范围，避免持续动画使搜索越过当前画面。
SETTLE_LIMIT = 1.0
EVENT_SOURCES = ("adaptive", "anchor", "cut", "rate")


def _peaks(series: np.ndarray, height: float) -> np.ndarray:
    """返回超过 height 的局部最大值索引。无需 scipy；平台峰取最早位置。"""
    if len(series) < 3:
        return np.zeros(0, dtype=int)
    s = np.asarray(series, dtype=float)
    hit = s > height
    rise = s[1:-1] >= s[:-2]
    fall = s[1:-1] > s[2:]
    idx = np.flatnonzero(hit[1:-1] & rise & fall) + 1
    return idx


def find(measured: dict, *, anchor_threshold: float, rate_threshold: float,
         cut_area_threshold: float, extra_times=None,
         event_sources=None,
         merge_window: float = MERGE_WINDOW,
         settle_limit: float = SETTLE_LIMIT) -> list[dict]:
    """返回事件列表，每项含时间、触发信号及事件前后两个截图位置。"""
    enabled = set(EVENT_SOURCES if event_sources is None else event_sources)
    unknown = enabled.difference(EVENT_SOURCES)
    if unknown:
        raise ValueError(f"未知事件源：{', '.join(sorted(unknown))}")
    if not enabled:
        raise ValueError("event_sources 不能为空")

    ts = np.asarray(measured["time_series"], dtype=float)
    if len(ts) == 0:
        return []
    rate = np.asarray(measured["rate_series"], dtype=float)

    tagged: list[tuple[int, str]] = []
    if "cut" in enabled:
        tagged += [(int(i), "cut") for i in _peaks(measured["area_series"],
                                                   cut_area_threshold)]
    if "anchor" in enabled:
        tagged += [(int(i), "anchor") for i in _peaks(measured["anchor_series"],
                                                      anchor_threshold)]
    if "rate" in enabled:
        tagged += [(int(i), "rate") for i in _peaks(
            rate, rate_threshold * RATE_PEAK_MULTIPLE)]
    if "adaptive" in enabled:
        for t in (extra_times or []):
            tagged.append((int(np.searchsorted(ts, float(t))), "adaptive"))
    tagged = [(i, s) for i, s in tagged if 0 <= i < len(ts)]
    if not tagged:
        return []
    tagged.sort()

    # 合并邻近峰值，以最早峰值（变化开始）为代表。
    clusters: list[dict] = []
    for i, sig in tagged:
        if clusters and ts[i] - ts[clusters[-1]["index"]] <= merge_window:
            clusters[-1]["signals"].add(sig)
            clusters[-1]["last"] = max(clusters[-1]["last"], i)
            continue
        clusters.append({"index": i, "last": i, "signals": {sig}})

    events = []
    for k, c in enumerate(clusters):
        prev_bound = clusters[k - 1]["last"] if k else 0
        next_bound = clusters[k + 1]["index"] if k + 1 < len(clusters) else len(ts) - 1
        before = _settled(rate, ts, c["index"], -1, prev_bound, rate_threshold,
                          settle_limit)
        after = _settled(rate, ts, c["last"], +1, next_bound, rate_threshold,
                         settle_limit)
        events.append({
            "index": c["index"], "time": float(ts[c["index"]]),
            "signals": sorted(c["signals"]),
            "before_idx": before, "before_time": float(ts[before]),
            "after_idx": after, "after_time": float(ts[after]),
        })
    return events


def _settled(rate: np.ndarray, ts: np.ndarray, start: int, step: int,
             bound: int, rate_threshold: float, settle_limit: float) -> int:
    """从 start 沿 step 方向寻找平静帧。

若没有满足阈值的帧，使用搜索范围内变化最小的一帧，避免丢失整幅画面。绝不能越过邻近事件 bound，否则会截取其他画面。"""
    i = start
    best = start
    while True:
        nxt = i + step
        if not (0 <= nxt < len(rate)) or (nxt - bound) * step > 0:
            break
        if abs(ts[nxt] - ts[start]) > settle_limit:
            break
        i = nxt
        if rate[i] < rate[best]:
            best = i
        if rate[i] <= rate_threshold:
            return i
    return best
