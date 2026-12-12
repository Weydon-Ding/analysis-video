"""Derive subtitle-cue gaps and descriptive thresholds for the HTML report only."""
from __future__ import annotations

from bisect import bisect_right
import math
import statistics


def build(segments: list[dict]) -> dict | None:
    """Keep all signed gaps; statistics do not depend on the displayed zoom window.

    These are subtitle timings, not measured audio silence or semantic boundaries.
    No dialogue text or derived files are persisted outside the report.
    """
    if len(segments) < 2:
        return None
    # Subtitle parsers use millisecond timestamps. Remove subtraction noise without
    # suppressing overlaps (negative gaps) or quantizing values to whole seconds.
    gaps = [round(float(b["start"]) - float(a["end"]), 6)
            for a, b in zip(segments, segments[1:])]
    ordered = sorted(gaps)
    mean = statistics.mean(gaps)
    std = statistics.pstdev(gaps)
    median = statistics.median(gaps)
    mad = statistics.median(abs(value - median) for value in gaps)

    def quantile(fraction: float) -> float:
        # Linear/inclusive quartiles, including the one-gap case.
        position = (len(ordered) - 1) * fraction
        lo, hi = math.floor(position), math.ceil(position)
        return ordered[lo] + (ordered[hi] - ordered[lo]) * (position - lo)

    q1, q3 = quantile(.25), quantile(.75)
    definitions = [
        ("mean", "平均值", "μ", mean, False),
        ("mean_std", "平均值 + 1σ", "μ + σ", mean + std, std == 0),
        ("mean_1_5std", "平均值 + 1.5σ", "μ + 1.5σ", mean + 1.5 * std, std == 0),
        ("mean_2std", "平均值 + 2σ", "μ + 2σ", mean + 2 * std, std == 0),
        ("iqr", "四分位异常值", "Q3 + 1.5 × (Q3 − Q1)", q3 + 1.5 * (q3 - q1), q3 == q1),
        ("mad_2", "中位数 + 2σ稳健", "中位数 + 2 × 1.4826 × MAD", median + 2 * 1.4826 * mad, mad == 0),
        ("mad_3", "中位数 + 3σ稳健", "中位数 + 3 × 1.4826 × MAD", median + 3 * 1.4826 * mad, mad == 0),
    ]
    return {
        "times": [segment["start"] for segment in segments[1:]], "gaps": gaps,
        "statistics": {"count": len(gaps), "mean": mean, "std": std,
                       "median": median, "mad": mad, "q1": q1, "q3": q3,
                       "zeroCount": gaps.count(0), "overlapCount": sum(value < 0 for value in gaps)},
        "thresholds": [{"key": key, "label": label, "formula": formula, "value": value,
                        "count": len(gaps) - bisect_right(ordered, value), "degenerate": degenerate}
                       for key, label, formula, value, degenerate in definitions],
    }
