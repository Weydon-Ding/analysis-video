"""review.md 保存调用方 AI 撰写的分析报告。核心只管理存放位置、状态判定与来源，不调用 LLM。

context.md 是分析材料，报告才是用户需要的结果；报告为流程末端，不参与下游检测决策。状态不另存 state.json，避免阶段重跑覆盖记录及两个文件写入不同步。把指纹放在报告头部，一次原子写入即可。

指纹取本分析单位 context.md 的 SHA-256，反映阈值、对白与抽帧变化；不用整个 transcript 的哈希，避免无关备注使全部报告过期，也不用图片文件名列表，因为它无法反映对白变化。"""
import hashlib
import json
import re
from datetime import datetime
from pathlib import Path

SCHEMA = "analysis-video/review@1"
REVIEWS_DIRNAME = "reviews"

# 限制正文大小，防止错误连接 stdin 时将视频等巨量数据读入内存；应明确报输入错误。
MAX_BYTES = 1024 * 1024

# 标记不含版本，避免升级后找不到旧区块；版本放在区块内部。
BEGIN = "<!-- analysis-video:review BEGIN (自动生成 — 请勿直接修改) -->"
END = "<!-- analysis-video:review END -->"

# 兼容旧报告的标记，正文及指纹无需迁移。
LEGACY_BEGIN = '<!-- analysis-video:review BEGIN (\uc0dd\uc131\ub428 \u2014 \uc9c1\uc811 \uc218\uc815\ud558\uc9c0 \ub9c8\uc138\uc694) -->'
BEGIN_MARKERS = (BEGIN, LEGACY_BEGIN)
_BEGIN_PATTERN = "(?:" + "|".join(map(re.escape, BEGIN_MARKERS)) + ")"

_META = re.compile(_BEGIN_PATTERN + r"\s*\n<!--\s*(\{.*?\})\s*-->", re.DOTALL)
_BLOCK = re.compile(_BEGIN_PATTERN + r".*?" + re.escape(END) + r"\n*", re.DOTALL)


def reviews_dir(out_dir: Path) -> Path:
    return out_dir / REVIEWS_DIRNAME


def review_path(out_dir: Path, run: str) -> Path:
    """报告放在分析单位目录之外，避免 runs.reset_unit 清空目录时删掉 AI 报告。requested 的保留机制只处理目录，不适合插入单个报告文件。"""
    return reviews_dir(out_dir) / f"{run}.md"


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def normalize(text: str) -> str:
    """只规范化 BOM、换行和首尾空行，保留正文内容用于比较。

不能用 strip 删除首行缩进，否则以四空格代码块开头的 Markdown 会损坏。"""
    body = text.lstrip("﻿").replace("\r\n", "\n").replace("\r", "\n")
    return body.lstrip("\n").rstrip() + "\n"


def render_header(*, run: str, unit_rel: str, context_rel: str, context_sha: str,
                  video_name: str, version: str, at: str) -> str:
    """核心管理的报告头部，机器信息保存为 HTML 注释中的 JSON，具有独立 schema。

只写引用路径，不固化阈值、画面数量或转录来源，避免重跑后留下过期事实。路径以 out_dir 为基准，不写主机绝对路径；报告可分享、导出和移动，原视频位置由 state.json 单独管理。"""
    meta = json.dumps({"schema": SCHEMA, "run": run, "context": context_rel,
                       "context_sha256": context_sha, "at": at, "version": version},
                      ensure_ascii=False, sort_keys=True)
    return "\n".join([
        BEGIN,
        f"<!-- {meta} -->",
        f"# {video_name} — {run}",
        "",
        "| 项目 | 值 |",
        "|---|---|",
        f"| 分析单元 | `{run}` — `{unit_rel}` |",
        f"| 阅读材料 | `{context_rel}` · sha256 `{context_sha[:16]}…` |",
        f"| 源视频 | `{video_name}` |",
        f"| 撰写时间 | {at} · analysis-video {version} |",
        END,
        "",
    ])


def parse_header(text: str) -> dict | None:
    """读取头部机器 JSON；缺失或损坏返回 None，无法可靠判定其依据，调用方按不可用状态处理。"""
    m = _META.search(text)
    if m is None:
        return None
    try:
        meta = json.loads(m.group(1))
    except json.JSONDecodeError:
        return None
    return meta if isinstance(meta, dict) and meta.get("schema") == SCHEMA else None


def strip_header(text: str) -> str:
    """删除核心头部后返回正文，用于幂等比较，避免头部时间戳使同一正文每次都被判为不同。"""
    return _BLOCK.sub("", text, count=1).lstrip("\n")


def compose(body: str, header: str) -> str:
    return header + normalize(body)


def status(out_dir: Path, run: str, context_path: Path) -> dict:
    """报告状态：missing 文件缺失；unreadable 头部损坏；stale 上下文已变化；current 与当前上下文一致。"""
    path = review_path(out_dir, run)
    if not path.exists():
        return {"run": run, "state": "missing", "path": str(path)}
    text = path.read_text(encoding="utf-8")
    meta = parse_header(text)
    if meta is None:
        return {"run": run, "state": "unreadable", "path": str(path)}
    now = sha256_of(context_path) if context_path.exists() else None
    state = "current" if now is not None and meta["context_sha256"] == now else "stale"
    return {"run": run, "state": state, "path": str(path),
            "at": meta.get("at"), "context_sha256": meta["context_sha256"],
            "context_sha256_now": now}


def decide(previous: str | None, body: str, prev_sha: str | None, now_sha: str,
           force: bool) -> str:
    """决定 create、unchanged、refresh、update 或 conflict。

先检查过期，再判断正文相同；否则相同正文重新提交也无法解除过期。refresh 表示重新审阅后确认正文仍有效，更新指纹与时间。"""
    if previous is None:
        return "create"
    same_body = strip_header(previous) == normalize(body)
    if same_body and prev_sha == now_sha:
        return "unchanged"
    if same_body:
        return "refresh"
    if prev_sha != now_sha or force:
        return "update"
    return "conflict"


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")
