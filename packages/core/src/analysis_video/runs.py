"""run 是同一视频的一个独立分析结果。多个 --range 分别生成独立目录，可重叠但不合并，保持各自 screens 时间分区及 metadata 格式不变。

视频根目录共享原视频、转录与全视频检测缓存；context.md 为索引；runs/<名称>/ 内保存各单位的 metadata、context、frames、requested。全视频只检测一次，各单位按窗口筛选，避免重复解码并保持检测器共用帧编号空间。"""
import json
import shutil
from pathlib import Path

from .errors import EXIT_INPUT, CliError

FULL = "full"
# 按需截图 frame --at 的产物目录名集中定义，确保重算保留逻辑与读写账本指向同一位置。
REQUESTED = "requested"


def parse_range(text: str) -> tuple[float, float]:
    """将 120-300 解析为 (120.0, 300.0)，单位为秒，与 frame --at 一致。"""
    part = text.strip()
    if part.count("-") != 1:
        raise CliError(EXIT_INPUT, "bad-range",
                       f"--range {text}：必须为“开始-结束”格式（单位：秒）",
                       hint="例如：--range 120-300 --range 900-1200")
    a, b = part.split("-")
    try:
        start, end = float(a), float(b)
    except ValueError:
        raise CliError(EXIT_INPUT, "bad-range",
                       f"--range {text}：无法解析为数字（单位：秒）") from None
    if start >= end:
        raise CliError(EXIT_INPUT, "bad-range",
                       f"--range {text}：开始时间（{start}）大于或等于结束时间（{end}）")
    return start, end


def resolve(texts: list[str] | None, duration: float) -> list[tuple[float, float] | None]:
    """CLI 参数转分析单位列表；无区间时为 [None]，代表全视频。排序但不合并重叠区间；仅去除完全相同的区间，避免重复目录冲突。"""
    if not texts:
        return [None]
    seen: list[tuple[float, float]] = []
    for t in texts:
        rng = parse_range(t)
        if rng[0] < 0 or rng[1] > duration + 0.5:
            raise CliError(EXIT_INPUT, "range-out-of-range",
                           f"--range {t}：超出视频范围（0~{duration:.2f} 秒）")
        clipped = (max(rng[0], 0.0), min(rng[1], duration))
        if clipped not in seen:
            seen.append(clipped)
    return sorted(seen)


def name(rng: tuple[float, float] | None) -> str:
    return FULL if rng is None else f"{rng[0]:07.1f}-{rng[1]:07.1f}".replace(".", "_")


def label(rng: tuple[float, float] | None) -> str:
    return "完整视频" if rng is None else f"{rng[0]:.1f}-{rng[1]:.1f} 秒"


def unit_dir(out_dir: Path, rng: tuple[float, float] | None) -> Path:
    return out_dir / "runs" / name(rng)


def reset_unit(unit: Path) -> Path:
    """清空并重建分析单位目录，但保留按需产物 requested。

检测结果须完整替换以保证确定性；用户请求及理由不能随阈值调整丢失。删除前暂存到旁边，重建后恢复；中途退出时，下次继续恢复暂存，账本再按新帧集合重新计算。"""
    stash = unit.parent / f".{unit.name}.{REQUESTED}"
    live = unit / REQUESTED
    if live.exists():
        if stash.exists():
            shutil.rmtree(stash)     # 当前副本优先，删除之前中断留下的旧暂存。
        live.rename(stash)
    if unit.exists():
        shutil.rmtree(unit)
    unit.mkdir(parents=True, exist_ok=True)
    if stash.exists():
        stash.rename(unit / REQUESTED)
    return unit


def window(rng: tuple[float, float] | None, duration: float) -> tuple[float, float]:
    return (0.0, duration) if rng is None else rng


def index_path(out_dir: Path) -> Path:
    return out_dir / "runs" / "index.json"


def write_index(out_dir: Path, entries: list[dict]) -> Path:
    p = index_path(out_dir)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(entries, ensure_ascii=False, indent=2), encoding="utf-8")
    return p


def load_index(out_dir: Path) -> list[dict]:
    p = index_path(out_dir)
    if not p.exists():
        return []
    return json.loads(p.read_text(encoding="utf-8"))


def merge_index(out_dir: Path, entries: list[dict]) -> list[dict]:
    """将新分析单位并入已有列表，同名替换，其他单位保留，避免目录存在却从索引中消失。"""
    by_name = {e["name"]: e for e in load_index(out_dir)}
    for e in entries:
        by_name[e["name"]] = e
    # 移除目录已不存在的索引项。
    alive = [e for e in by_name.values() if (out_dir / "runs" / e["name"]).is_dir()]
    alive.sort(key=lambda e: (e["range"] is not None, e["range"] or [0, 0]))
    write_index(out_dir, alive)
    return alive
