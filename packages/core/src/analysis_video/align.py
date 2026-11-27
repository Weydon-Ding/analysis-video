"""帧与对白对齐，填充“图片、时间、对白”中的对白部分。

对齐单位是画面 screen：一个画面对应 M 张图片、N 段对白。不能把每帧时间都当作区间起点，因为切换前的完成帧位于旧画面的结束位置。旧算法曾让 video3 的 87.70 秒完成帧附上下一页 87.70~114.44 秒的七段对白，74 帧中有 28 帧错配；若配对触发帧仍在，又可能形成 0.07 秒区间并重复对白。

画面边界来自事件：画面 k 从上一事件后的拍摄时间延续到当前事件时间。变化进行中的事件区间本身不属于稳定画面。"""
from bisect import bisect_right


def screen_periods(events: list[dict], duration: float,
                   window: tuple[float, float] | None = None) -> list[tuple[float, float]]:
    """返回画面显示区间；事件发生至切换后拍摄之间的变化区间归入下一画面。指定 window 时裁切到该窗口，首尾画面分别以窗口起止时间为界。"""
    lo, hi = window if window is not None else (0.0, duration)
    periods = []
    start = lo
    for e in events:
        end = e.get("time")
        resume = e.get("after_time")
        if end is None or resume is None or not lo <= end <= hi:
            continue
        if end > start:
            periods.append((start, min(end, hi)))
        start = resume
    if hi > start:
        periods.append((start, hi))
    return periods or [(lo, hi)]


def assign_segments(segments: list[dict],
                    periods: list[tuple[float, float]]) -> dict[int, list[dict]]:
    """每段对白只分配给重叠时间最长的一个画面。简单地分配给全部重叠画面会造成 106%~142% 的文本重复；最大重叠分配既不重复也不丢失。仅需区间查询时仍使用 segments_in。"""
    out: dict[int, list[dict]] = {}
    for s in segments:
        best, best_ov = None, 0.0
        for k, (a, b) in enumerate(periods):
            ov = min(s["end"], b) - max(s["start"], a)
            if ov > best_ov:
                best, best_ov = k, ov
        if best is None:  # 对白位于切换间隙，与所有画面都不重叠时，分配给最近画面。
            best = min(range(len(periods)),
                       key=lambda k: min(abs(periods[k][0] - s["start"]),
                                         abs(periods[k][1] - s["end"])))
        out.setdefault(best, []).append(s)
    return out


def attach_dialogue(records: list[dict], segments: list[dict], duration: float,
                    events: list[dict] | None = None,
                    window: tuple[float, float] | None = None
                    ) -> list[tuple[float, float]]:
    """为全部记录分配所属画面，包括淘汰候选。某些画面的候选可能因空白全部淘汰；删去该画面会连带丢失对白，样例曾分别丢失 64%、33%、14%。"""
    periods = screen_periods(events or [], duration, window)
    starts = [p[0] for p in periods]
    # 排除当前分析区间以外的对白。
    lo, hi = periods[0][0], periods[-1][1]
    scoped = [s for s in segments if s["end"] > lo and s["start"] < hi]
    said = assign_segments(scoped, periods)

    for r in records:
        # 所属画面为开始时间不晚于帧时间的最后一个画面。
        k = max(bisect_right(starts, r["time"]) - 1, 0)
        start, end = periods[k]
        r["screen"] = k
        r["interval"] = [round(start, 2), round(end, 2)]
        if r["status"] != "accepted":
            continue  # 对白只附在保留帧上，避免淘汰记录使元数据成倍膨胀。
        r["dialogue"] = said.get(k, [])
    return periods


def segments_in(segments: list[dict], start: float, end: float) -> list[dict]:
    return [s for s in segments if s["end"] > start and s["start"] < end]


def find_segment_at(segments: list[dict], t: float) -> dict | None:
    for s in segments:
        if s["start"] <= t <= s["end"]:
            return s
    if not segments:
        return None
    return min(segments, key=lambda s: min(abs(s["start"] - t), abs(s["end"] - t)))
