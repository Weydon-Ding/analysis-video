"""清理分析目录中可重新生成的资源。默认只报告，显式指定 --level 才删除。

分析目录曾为原视频的 1.9~2.8 倍；移除 audio.wav 后，样例每分钟仍约占 3.93MB。直接删除整个目录会丢失 Agent 花费上下文撰写的报告，因此必须提供明确的清理边界。

任何级别都保留：已有用户文档（包括 reviews/）；report.html；需要重新推理才能生成的 transcript.json；context.md 引用的 runs/*/read/；用户明确请求的 runs/*/requested/；metadata.json、context.md、frames.json 等小型记录；仅约 40KB 但需全片解码才能重建的 detect_signals.npz 和 detect_adaptive.json。"""
import shutil
from pathlib import Path

# 清理级别累加：images 包含 cache 清理的内容，避免用户记忆不同组合及剩余状态。
LEVELS = ("cache", "images")

_WHAT = {
    "cache": "分离的视频资源（video.mkv）",
    "images": "原始分辨率的帧（runs/*/frames/）",
}
_COST = {
    # 分离资源缺失时，_video_resource 会警告并回退到源视频；已验证同一视频流的帧保持一致。
    "cache": "无影响 — 再次需要时直接读取源视频",
    "images": "GUI 和精细检查将不可用。context.md 引用阅读副本，仍可正常阅读",
}


def _size(path: Path) -> int:
    if path.is_file():
        return path.stat().st_size
    if path.is_dir():
        return sum(f.stat().st_size for f in path.rglob("*") if f.is_file())
    return 0


def targets(out_dir: Path, level: str) -> list[Path]:
    """列出本级别要删除的路径，不检查存在性，由调用方过滤。"""
    paths = [out_dir / "video.mkv"]
    if level == "images":
        paths += sorted((out_dir / "runs").glob("*/frames"))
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


def clean(out_dir: Path, level: str) -> dict:
    """执行删除并返回删除项目及释放空间；不存在的路径直接跳过，重复执行时报告零字节，保持幂等。"""
    removed, freed = [], 0
    for lv in LEVELS[:LEVELS.index(level) + 1]:
        for p in targets(out_dir, lv):
            if not p.exists():
                continue
            freed += _size(p)
            if p.is_dir():
                shutil.rmtree(p)
            else:
                p.unlink()
            removed.append(str(p))
    return {"level": level, "removed": removed, "freed_bytes": freed,
            "freed_mb": round(freed / 1e6, 1)}
