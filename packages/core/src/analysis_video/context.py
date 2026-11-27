"""context.md：交给调用方 AI 的专用产物。

metadata.json 保留完整诊断、判定和转录记录，供 GUI 使用；直接交给 AI 会浪费大量上下文。本文件只提供图片、画面持续时间与同期对白。实测 Markdown 为 14,129 token，手工压缩 YAML 为 14,854，标准 YAML 为 15,006，最小 JSON 为 16,443。Markdown 无需重复字段名，图片引用也便于人工核对。

以画面而非单帧为单位。跨越多个画面的句子只分配一次；没有独立对白的画面并入该句所属段落，避免把正在讲话的区间误标为静音，同时减少标题和 token（video1 实测减少 21%）。"""
from pathlib import Path

from . import align, budget


def render(metadata: dict, video_name: str) -> str:
    duration = metadata["source"]["duration"]
    frames = sorted(metadata["frames"], key=lambda f: f["time"])
    # 转录也是必填项。不能以空列表代替缺失数据，否则会正常输出遗漏全部对白的 context.md。
    segments = metadata["transcript"]["segments"]

    # screens[] 和 frames[].screen 必须存在，缺失即报错。不得用时间区间等替代键推断，否则会悄悄破坏画面分组。attach_dialogue 会为所有记录（包括淘汰项）编号，build_metadata 始终填充这些字段；旧格式由 load_metadata 拒绝。
    periods = [tuple(p) for p in metadata["screens"]]

    images: dict[int, list[str]] = {}
    for f in frames:
        images.setdefault(f["screen"], []).append(f["image"])
    # 与 align 共用对白分配函数，确保没有图片的画面也保留对白。空 screens[] 同样应失败，不能静默吞掉画面。
    scoped = align.segments_in(segments, periods[0][0], periods[-1][1])
    said = align.assign_segments(scoped, periods)
    owner_of = {id(s): k for k, ss in said.items() for s in ss}

    # 无独立对白的画面并入跨越它的句子所属画面，避免将跨画面讲话误标为静音。
    host_of: dict[int, int] = {}
    for s in scoped:
        hit = [k for k, (a, b) in enumerate(periods) if s["end"] > a and s["start"] < b]
        if len(hit) <= 1:
            continue
        owner = owner_of[id(s)]
        for k in hit:
            if k != owner and k not in said:
                host_of[k] = owner

    # 读取预算必须同时列出图片数量和成本；一小时视频的原图可能超过上下文上限。成本规则名称见 budget.TOKEN_RULE。
    budget_info = metadata["images"]
    lines = [f"# {video_name}", ""]
    n_img = sum(len(v) for v in images.values())
    lines.append(f"画面 {len(periods)} 个 · 图片 {n_img} 张 · {duration:.0f} 秒")
    lines += ["",
              f"图片是长边 {budget_info['long_edge']}px 的阅读副本 — "
              f"打开全部 {budget_info['count']} 张约需 {budget_info['tokens']:,} token"
              f"（{budget_info['rule']}）。预算不足时可选择性打开："
              "每个条目的时间段表示画面停留时长，停留较久的画面通常"
              "承载更多信息。如需原始分辨率，`frames/` 中有同名文件。",
              "",
              "每个条目对应一个画面（或一句话讲述期间经过的多个画面）"
              " — 包含时间段、图片（按出现后→消失前排序）及期间的对白。", ""]

    for k, (a, b) in enumerate(periods):
        if k in host_of:
            continue  # 已并入其他段落。
        members = [k] + sorted(j for j, h in host_of.items() if h == k)
        start = min(periods[j][0] for j in members)
        end = max(periods[j][1] for j in members)
        pics = [p for j in sorted(members) for p in images.get(j, [])]
        text = " ".join(seg["text"].strip() for seg in said.get(k, [])).strip()
        if not pics and not text:
            continue  # 既无图片也无对白的画面没有可输出内容。
        lines.append(f"## {round(start, 2)}-{round(end, 2)}s")
        # 引用读取用副本；路径按同名文件、不同目录的规则生成，见 budget.read_path。
        lines += [f"![]({budget.read_path(p, budget_info['read_dir'])})" for p in pics]
        if not pics:
            lines.append("（无图片 — 画面为空，未能提取）")
        lines.append(text or "（静音）")
        lines.append("")
    return "\n".join(lines)


def write(out_dir: Path, metadata: dict, video_name: str) -> Path:
    path = out_dir / "context.md"
    path.write_text(render(metadata, video_name), encoding="utf-8")
    return path


def render_index(video_name: str, duration: float, entries: list[dict]) -> str:
    """顶层索引：列出此视频的所有分析。

不同分析单位可覆盖重叠区间，需明确说明，避免 AI 将各自的结果误判为矛盾。"""
    lines = [f"# {video_name}", "",
             f"时长 {duration:.0f} 秒。此视频共有 {len(entries)} 个分析结果。", ""]
    if len(entries) > 1:
        lines += ["分析单元相互**独立**。时间段重叠时，同一时刻在不同单元中可能"
                  "对应不同的画面划分或图片 — 这不表示矛盾，而是不同的"
                  "分析。请选择一个单元并在其内部一致地阅读。", ""]
    lines += ["| 分析 | 时间段 | 画面 | 图片 | 阅读文件 |", "|---|---|---|---|---|"]
    for e in entries:
        rng = e["range"]
        span = "完整视频" if rng is None else f"{rng[0]:.1f}-{rng[1]:.1f} 秒"
        # 不要用问号掩盖缺失计数：这些值由 runs.merge_index 写入，缺失表示分析记录损坏。
        lines.append(f"| {e['name']} | {span} | {e['n_screens']} | "
                     f"{e['n_frames']} | `runs/{e['name']}/context.md` |")
    lines.append("")
    return "\n".join(lines)


def write_index(out_dir: Path, video_name: str, duration: float,
                entries: list[dict]) -> Path:
    path = out_dir / "context.md"
    path.write_text(render_index(video_name, duration, entries), encoding="utf-8")
    return path
