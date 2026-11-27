"""调试图表仅可视化 frames 阶段已经保存的产物，不重新分析。

读取 detect_signals.npz、frames.json 和 transcript.json，保证图表与实际流水线一致；横轴使用保存的 PTS。matplotlib 属于可选 viz 依赖，延迟导入，缺失时返回 EXIT_DEPS。"""
import json
import sys
from pathlib import Path

import numpy as np

from .errors import EXIT_DEPS, CliError, log
from .installation import requirement

STATUS_COLOR = {"accepted": "green", "rejected": "gray"}

# 按平台选择已安装的中文字体，避免文字显示成方框。
_FONT_CANDIDATES = {
    "darwin": ["PingFang SC", "Hiragino Sans GB"],
    "win32": ["Microsoft YaHei", "SimHei", "DengXian"],
}
_FONT_FALLBACK = ["Noto Sans CJK SC", "Source Han Sans SC", "WenQuanYi Zen Hei"]


def _load_matplotlib():
    try:
        import matplotlib
    except ImportError:
        raise CliError(EXIT_DEPS, "viz-missing",
                       "未安装 matplotlib（debug-report 需要 [viz] 可选依赖）",
                       hint=f"uv tool install '{requirement('viz')}' 或 "
                            f"pip install '{requirement('viz')}'")
    matplotlib.use("Agg")
    from matplotlib import font_manager
    installed = {f.name for f in font_manager.fontManager.ttflist}
    for name in _FONT_CANDIDATES.get(sys.platform, []) + _FONT_FALLBACK:
        if name in installed:
            matplotlib.rcParams["font.family"] = name
            break
    else:
        log("[debug-report] 警告：未找到中文字体，标签可能无法正常显示")
    matplotlib.rcParams["axes.unicode_minus"] = False
    return matplotlib


def render(out_dir: Path, title: str, unit_dir: Path | None = None) -> Path:
    """out_dir 为视频目录（检测缓存、转录）；unit_dir 为分析单位目录。"""
    _load_matplotlib()
    import matplotlib.pyplot as plt

    unit = unit_dir if unit_dir is not None else out_dir
    data = np.load(out_dir / "detect_signals.npz")
    anchor_s, rate, area = data["anchor_series"], data["rate_series"], data["area_series"]
    fps = float(data["fps"])
    params = json.loads((unit / "frames.json").read_text(encoding="utf-8"))["params"]
    anchor_threshold = float(params["anchor_threshold"])
    rate_threshold = float(params["rate_threshold"])
    cut_area_threshold = float(params["cut_area_threshold"])

    frames_info = json.loads((unit / "frames.json").read_text(encoding="utf-8"))
    transcript = json.loads((out_dir / "transcript.json").read_text(encoding="utf-8"))
    records = frames_info["records"]
    events = frames_info["events"]

    n = len(anchor_s)
    times = data["time_series"] if "time_series" in data else np.arange(n) / fps
    duration = float(times[-1]) if n else 0.0

    width = max(12, duration / 20)
    fig, (ax_v, ax_r, ax_c, ax_a) = plt.subplots(
        4, 1, figsize=(width, 13), sharex=True,
        gridspec_kw={"height_ratios": [3, 1, 1, 2]},
    )
    fig.suptitle(title, fontsize=14)

    # 上部：相对锚点的差异与判定记录。
    ax_v.plot(times, anchor_s, color="#1f77b4", lw=0.6, label="anchor diff（相对锚帧）")
    ax_v.axhline(anchor_threshold, color="red", ls="--", lw=1,
                 label=f"anchor_threshold={anchor_threshold}")

    for e in events:
        ax_v.axvspan(e["time"], e["after_time"], color="orange", alpha=0.15)

    # 标出锚点更新位置。锚点更新属于信号测量，事件属于三种信号的联合判定，二者不同。必须画出更新点，才能区分锯齿来自画面回归还是参照变化；不要读取不存在的 events["anchor_idx"]。
    resets = data["anchor_resets"] if "anchor_resets" in data else np.zeros(0, dtype=int)
    for idx in resets:
        i = min(int(idx), n - 1)
        ax_v.plot(times[i], 0, marker="v", color="blue", ms=7, zorder=5)

    for i, r in enumerate(records):
        idx = min(int(np.searchsorted(times, r["time"])), n - 1)
        color = STATUS_COLOR[r["status"]]
        marker = "s" if "screen-end" in r["sources"] else "^"
        ax_v.plot(r["time"], anchor_s[idx], marker=marker, color=color, ms=8, zorder=5)
        ax_v.text(r["time"], anchor_s[idx], f" {i}", fontsize=6, va="bottom", color=color)

    ax_v.plot([], [], marker="v", color="blue", ms=7, lw=0, label="锚点（参考游标）")
    ax_v.plot([], [], marker="^", color="green", ms=8, lw=0, label="保留帧")
    ax_v.plot([], [], marker="^", color="gray", ms=8, lw=0, label="淘汰帧（原因见 frames.json）")
    ax_v.plot([], [], marker="s", color="green", ms=8, lw=0, label="切换前（完整画面）")
    ax_v.axvspan(0, 0, color="orange", alpha=0.15, label="切换区间")
    n_acc = sum(1 for r in records if r["status"] == "accepted")
    ax_v.set_ylabel("anchor diff（相对锚帧）")
    ax_v.legend(loc="upper right", fontsize=8, ncol=3)
    ax_v.set_title(f"视频：候选 {len(records)} 帧（保留 {n_acc} / 淘汰 {len(records) - n_acc}）",
                   fontsize=10)

    # 中部：瞬时变化率。
    ax_r.plot(times, rate, color="#ff7f0e", lw=0.5)
    ax_r.axhline(rate_threshold, color="green", ls="--", lw=1,
                 label=f"rate_threshold={rate_threshold}（判定切换进行中）")
    ax_r.set_ylabel("瞬时变化率\n（相邻帧）")
    ax_r.legend(loc="upper right", fontsize=8)

    # 切换面积：一帧内显著变化的像素比例。
    ax_c.plot(times, area, color="#9467bd", lw=0.5)
    ax_c.axhline(cut_area_threshold, color="red", ls="--", lw=1,
                 label=f"cut_area_threshold={cut_area_threshold}（超过即切换）")
    ax_c.set_ylabel("切换面积\n（变化像素比例）")
    ax_c.legend(loc="upper right", fontsize=8)

    # 下部：转录词密度与采纳时间。
    words = transcript.get("words", [])
    if words:
        ax_a.eventplot([w["start"] for w in words], lineoffsets=0.5, linelengths=0.8,
                       color="#888888", lw=0.4, label=f"STT 词语（{len(words)} 个）")
    for r in records:
        if r["status"] == "accepted":
            ax_a.axvline(r["time"], color="crimson", lw=0.8, alpha=0.5)
    ax_a.plot([], [], color="crimson", lw=0.8, label="保留帧的时间点")
    ax_a.set_ylim(0, 1)
    ax_a.set_yticks([])
    ax_a.set_ylabel("语音")
    ax_a.set_xlabel("时间（秒）")
    ax_a.legend(loc="upper left", fontsize=8)

    plt.tight_layout()
    out_path = unit / "debug_graph.png"
    fig.savefig(out_path, dpi=110)
    plt.close(fig)
    return out_path
