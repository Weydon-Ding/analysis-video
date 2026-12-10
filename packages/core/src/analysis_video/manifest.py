"""state.json 保存阶段状态与幂等恢复信息，metadata.json 保存最终结果。

状态文件支持超时后重跑续接，字幕缺失时仍可完成画面分析。所有 JSON 使用临时文件加 os.replace 原子替换，避免中断留下半写文件使流水线无法恢复。"""
import json
import os
from datetime import datetime
from pathlib import Path

from . import METADATA_SCHEMA, STATE_SCHEMA, align, subtitles
from .errors import EXIT_INPUT, EXIT_ORDER, CliError


def write_text_atomic(path: Path, text: str) -> None:
    """以临时文件加 os.replace 原子写入文本，避免中断留下半写文件。"""
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def write_json_atomic(path: Path, obj: dict | list) -> None:
    write_text_atomic(path, json.dumps(obj, ensure_ascii=False, indent=2))


def state_path(out_dir: Path) -> Path:
    return out_dir / "state.json"


def _require_schema(path: Path, data: dict, expected: str) -> dict:
    """验证 JSON 是否符合当前格式，否则明确拒绝。

不能只写版本不读版本；旧数据缺字段会导致 KeyError，被误报为内部错误并诱发无效重试。格式不兼容属于输入错误，返回退出码 2 并说明恢复方法。"""
    found = data.get("schema") if isinstance(data, dict) else None
    if found != expected:
        raise CliError(EXIT_INPUT, "schema-mismatch",
                       f"{path.name} 的格式不受此版本支持"
                       f"（需要：{expected} / 实际：{found or '无'}）",
                       hint="请通过 --out 指定新目录，或删除此目录后"
                            "从头重新分析",
                       details={"path": str(path), "expected": expected, "found": found})
    return data


def load_state(out_dir: Path) -> dict:
    """文件不存在时创建空状态；存在时先验证格式再返回。"""
    p = state_path(out_dir)
    if not p.exists():
        return {"schema": STATE_SCHEMA, "stages": {}}
    state = _require_schema(p, json.loads(p.read_text(encoding="utf-8")), STATE_SCHEMA)
    # 旧阶段改名；只读取已有结果，不恢复语音识别能力。
    if "transcribe" in state["stages"]:
        state["stages"].setdefault("subtitles", state["stages"].pop("transcribe"))
    return state


def save_state(out_dir: Path, state: dict) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    write_json_atomic(state_path(out_dir), state)


# 集中解析视频与分析目录路径，避免重复追加 .analysis。
ANALYSIS_SUFFIX = ".analysis"


def absolute(path: Path) -> Path:
    """转成不依赖 cwd 的绝对路径，但不解析符号链接。

Path.resolve() 会改变用户指定链接对应的分析目录名称，使既有状态无法找到并重复转录和检测。输出目录跟随用户给出的路径；源文件同一性由 check_source 的实际路径指纹判断。"""
    return Path(os.path.abspath(path))


def analysis_dir(video: Path) -> Path:
    """优先复用同源目录，否则使用未被占用的最短名称。"""
    candidates = dict.fromkeys(video.with_name(f"{name}{ANALYSIS_SUFFIX}")
                               for name in (video.stem, video.name))
    source = video.resolve()
    available = None
    for directory in candidates:
        if not directory.exists() and not directory.is_symlink():
            if available is None:
                available = directory
            continue
        try:
            state = json.loads(state_path(directory).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        recorded = state.get("source") if isinstance(state, dict) else None
        if isinstance(recorded, dict) and isinstance(recorded.get("path"), str):
            if Path(recorded["path"]) == source:
                return directory
    if available is not None:
        return available
    raise CliError(EXIT_INPUT, "analysis-dir-conflict", "默认分析目录已被占用",
                   hint="请通过 --out 指定其他输出目录",
                   details={"paths": [str(directory) for directory in candidates]})


def resolve_out(video: Path, out: Path | None) -> Path:
    """将输出路径固定为绝对路径。

相对派生路径写入状态后会暗含首次运行的 cwd，换目录续跑就失效；已完成阶段仍返回旧路径，无法自行恢复。因此在入口统一消除 cwd 依赖。"""
    return absolute(out if out is not None else analysis_dir(video))


def check_video(path: Path) -> Path:
    if not path.exists():
        # 填充结构化 details，避免调用方依赖错误消息的措辞。
        raise CliError(EXIT_INPUT, "video-not-found", f"视频文件不存在：{path}",
                       details={"path": str(path)})
    # 输出 JSON、提示和状态统一使用绝对路径；源文件指纹仍由 check_source 解析实际路径。
    return absolute(path)


def resolve_target(path: Path, out: Path | None = None, *, require_source: bool = True) -> tuple[Path, Path]:
    """将目标解析为（源视频，分析目录）。

接受视频或已有 .analysis 目录；分析后的 status/report/frame/clean 操作可直接使用产物目录，原视频路径已在 state.json 中。目录目标不能同时指定 --out，以免两个输出位置产生歧义或被静默忽略。"""
    if not path.is_dir():
        video = check_video(path)
        return video, resolve_out(video, out)

    out_dir = absolute(path)
    if out is not None and absolute(out) != out_dir:
        raise CliError(EXIT_INPUT, "target-conflict",
                       "指定分析目录时，不能同时使用 --out",
                       hint="请二选一：仅指定分析目录，或"
                            "指定源视频并使用 --out",
                       details={"target": str(out_dir), "out": str(absolute(out))})
    if not state_path(out_dir).exists():
        raise CliError(EXIT_INPUT, "not-analyzed",
                       f"不是分析目录 — 缺少 state.json：{out_dir}",
                       hint="请指定源视频并先运行 `analysis-video analyze <视频>`"
                            " 完成分析",
                       details={"path": str(out_dir)})
    src = (load_state(out_dir).get("source") or {}).get("path")
    if not src:
        raise CliError(EXIT_INPUT, "not-analyzed",
                       f"分析目录中没有记录源视频：{out_dir}",
                       hint="请指定源视频并先运行 `analysis-video analyze <视频>`"
                            " 完成分析",
                       details={"path": str(out_dir)})
    video = Path(src)
    if require_source and not video.exists():
        # 若只移动了产物或删除了原视频，在此明确报错，避免后续以不明原因失败。
        raise CliError(EXIT_INPUT, "source-missing",
                       f"state.json 指向的源视频不存在：{src}",
                       hint="请将源文件放回原位置，或指定源文件并"
                            "使用新的 --out 重新分析",
                       details={"path": str(out_dir), "source": src})
    return absolute(video), out_dir


def check_source(state: dict, video_path: Path) -> None:
    """通过路径与大小指纹防止在同一分析目录中混用其他视频。

只比较视频的 path、size，不比较整个 source 字典。外部字幕另由 check_subtitle_input 处理：视频改变必须停止，字幕改变只需重做转录，不能错误地要求新建输出目录。"""
    st = video_path.stat()
    fp = {"path": str(video_path.resolve()), "size": st.st_size}
    prev = state.get("source")
    if prev is None:
        state["source"] = fp
    elif prev["path"] != fp["path"] or prev["size"] != fp["size"]:
        raise CliError(EXIT_INPUT, "source-mismatch",
                       "此文件与 state.json 记录的源文件不同",
                       hint="请通过 --out 指定新的输出目录",
                       details={"state": prev, "given": fp})


def _subtitle_label(fp: dict | None) -> str:
    """将指纹格式化为可读信息，同时显示大小，便于识别同名文件内容已变化。"""
    return f"{Path(fp['path']).name}（{fp['size']} 字节）" if fp else "无"


def check_subtitle_input(state: dict, subtitle: Path | None) -> str | None:
    """比较并记录外部字幕文件指纹；若已完成转录的字幕输入改变，返回原因，否则返回 None，不抛异常。

只看视频指纹无法发现旁挂字幕变化；若没有字幕也须记录 None，以便以后新增字幕时触发重新读取。内置字幕已包含在视频指纹内。仅与已完成的转录比较，首次运行不能误报输入发生变化。"""
    fp = ({"path": str(subtitle.resolve()), "size": subtitle.stat().st_size}
          if subtitle is not None else None)
    # 防御性填充 source，不依赖 check_source 的调用顺序。
    source = state.setdefault("source", {})
    prev = source.get("subtitle")
    source["subtitle"] = fp
    if not is_done(state, "subtitles") or prev == fp:
        return None
    return (f"转录所用字幕发生变化，已重新读取"
            f"（之前：{_subtitle_label(prev)} → 现在：{_subtitle_label(fp)}）")


def is_done(state: dict, stage: str) -> bool:
    return bool(state["stages"].get(stage, {}).get("done"))


def require_done(state: dict, stage: str, command_hint: str) -> dict:
    if not is_done(state, stage):
        raise CliError(EXIT_ORDER, "stage-order",
                       f"必须先完成 '{stage}' 阶段（流程按顺序执行）",
                       hint=command_hint)
    return state["stages"][stage]


def mark_done(state: dict, stage: str, outputs: dict) -> None:
    state["stages"][stage] = {
        "done": True,
        "outputs": outputs,
        "at": datetime.now().astimezone().isoformat(timespec="seconds"),
    }


def invalidate_stage(state: dict, stage: str) -> None:
    """输入变化时清除阶段完成标记，不删除产物。"""
    state["stages"].pop(stage, None)


def build_metadata(video_path: Path, transcript: dict, build: dict,
                   screens: list[tuple[float, float]]) -> dict:
    """screens 为必填项，不允许用空列表默认值掩盖缺失。align.screen_periods 保证至少一个画面，context.render 依赖这一约束。"""
    accepted = [r for r in build["records"] if r["status"] == "accepted"]

    frames = []
    for r in accepted:
        f: dict = {
            "time": round(r["time"], 2),
            "image": r["image"],
            "screen": r["screen"],
            "interval": r["interval"],
            "dialogue": r["dialogue"],
        }
        frames.append(f)

    return {
        "schema": METADATA_SCHEMA,
        "source": {
            "file": str(video_path.resolve()),
            "duration": round(build["duration"], 2),
            "fps": build["fps"],
        },
        # 画面区间列表保留无图片的画面，否则其对白也会丢失，实测损失曾达 64%。
        "screens": [[round(a, 2), round(b, 2)] for a, b in screens],
        # 读取副本的目录、数量和成本来自 budget.summary，供 context 图片引用和 next.artifacts[].cost 使用。无默认值；缺失的旧格式应由模式检查拒绝。
        "images": build["images"],
        "frames": frames,
        # 按需提取记录由 _merge_requested 更新；键必须始终存在，无请求时为空列表。
        "requested": [],
        "transcript": {
            "backend": transcript["backend"],
            "model": transcript["model"],
            "text": transcript["text"],
            "segments": transcript["segments"],
        },
        "subtitle_source": {key: value for key, value in transcript.get("source", {"kind": "none"}).items()
                            if key in ("kind", "path", "track", "format", "language", "sha256")
                            and value is not None},
    }


def load_metadata(out_dir: Path, command_hint: str | None = None) -> dict:
    """command_hint 由调用方提供，与 require_done 一致。

调用方才知道真实路径和 --out；把命令硬编码在此会留下已删除的参数，曾出现提示使用无效 --points 的问题。"""
    p = out_dir / "metadata.json"
    if not p.exists():
        raise CliError(EXIT_ORDER, "metadata-missing",
                       "metadata.json 不存在 — 请先运行 frames 阶段",
                       hint=command_hint)
    data = json.loads(p.read_text(encoding="utf-8"))
    if data.get("schema") == "analysis-video/metadata@3":
        return data
    metadata = _require_schema(p, data, METADATA_SCHEMA)
    transcript = subtitles.read_selected(metadata["subtitle_source"])
    metadata["transcript"] = transcript
    periods = metadata["screens"]
    if periods:
        scoped = align.segments_in(transcript["segments"], periods[0][0], periods[-1][1])
        by_screen = align.assign_segments(scoped, periods)
        for frame in metadata["frames"]:
            frame["interval"] = periods[frame["screen"]]
            frame["dialogue"] = by_screen.get(frame["screen"], [])
    return metadata


def without_dialogue(records: list[dict]) -> list[dict]:
    return [{key: value for key, value in record.items() if key not in ("dialogue", "said_at")}
            for record in records]


def save_metadata(out_dir: Path, metadata: dict) -> None:
    if metadata["schema"] == "analysis-video/metadata@3":
        write_json_atomic(out_dir / "metadata.json", metadata)
        return
    data = {**metadata, "frames": [{key: frame[key] for key in ("time", "image", "screen")}
                                   for frame in metadata["frames"]],
            "requested": without_dialogue(metadata["requested"])}
    data.pop("transcript")
    write_json_atomic(out_dir / "metadata.json", data)
