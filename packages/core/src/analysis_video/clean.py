"""清理分析目录中可重新生成的资源。默认只报告，显式指定 --level 才删除。

分析目录曾为原视频的 1.9~2.8 倍；移除 audio.wav 后，样例每分钟仍约占 3.93MB。直接删除整个目录会丢失 Agent 花费上下文撰写的报告，因此必须提供明确的清理边界。

保留原图、已有用户文档、报告、字幕、旧版阅读副本、补帧和蒙版。"""
import shutil
from pathlib import Path

from . import cache
from .errors import CliError, EXIT_INPUT

LEVELS = ("cache",)

_WHAT = {
    "cache": "视频流副本、检测缓存和缩略图（cache/）",
}
_COST = {
    "cache": "补帧直接读取源视频；重跑 frames 可恢复变化曲线；缩略图可按需重建",
}


def _size(path: Path) -> int:
    if path.is_file():
        return path.stat().st_size
    if path.is_dir():
        return sum(f.stat().st_size for f in path.rglob("*") if f.is_file())
    return 0


def targets(out_dir: Path, level: str) -> list[Path]:
    """列出本级别要删除的路径，不检查存在性，由调用方过滤。"""
    if level not in LEVELS:
        raise ValueError(f"不支持的清理级别：{level}")
    paths = [cache.directory(out_dir)]
    paths.extend(path for name in cache.FILES if (path := out_dir / name).is_file())
    return paths


def survey(out_dir: Path) -> dict:
    """只报告各级别可释放的空间及代价，不删除；供未带 --level 的 clean 调用直接输出。"""
    total = _size(out_dir)
    levels = []
    seen: set[Path] = set()
    cumulative = 0
    for level in LEVELS:
        fresh = [p for p in targets(out_dir, level) if p not in seen and p.exists()]
        seen.update(fresh)
        cumulative += sum(_size(p) for p in fresh)
        levels.append({
            "level": level, "removes": _WHAT[level], "cost": _COST[level],
            "frees_bytes": cumulative,
            "frees_mb": round(cumulative / 1e6, 1),
            "paths": [str(p) for p in sorted(seen)],
        })
    return {"total_bytes": total, "total_mb": round(total / 1e6, 1), "levels": levels}


def clean(out_dir: Path, level: str, *, source: Path | None = None) -> dict:
    """执行删除并返回删除项目及释放空间；不存在的路径直接跳过，重复执行时报告零字节，保持幂等。"""
    removed, freed = [], 0
    paths = targets(out_dir, level)
    for path in paths:
        if not path.exists() and not path.is_symlink():
            continue
        inside = source is not None and (source.is_relative_to(path)
                                         or source.resolve().is_relative_to(path.resolve()))
        if path.is_symlink() or path.resolve() != out_dir.resolve() / path.name or inside:
            raise CliError(EXIT_INPUT, "unsafe-output-directory", f"不能安全清理该路径：{path}")
    for path in paths:
        if not path.exists():
            continue
        freed += _size(path)
        if path.is_dir():
            shutil.rmtree(path)
        else:
            path.unlink()
        removed.append(str(path))
    return {"level": level, "removed": removed, "freed_bytes": freed,
            "freed_mb": round(freed / 1e6, 1)}
