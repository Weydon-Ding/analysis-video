"""面向 Agent 的 CLI 协议。流程为 split→subtitles→frames→context.md + report.html。

帧提取仅依据画面变化。旧版 points.json 允许 Agent 仅凭转录挑选时间点，与视觉检测竞争；现有 context.md 已覆盖全部画面和对白，无需预先挑选。读完图文后如需精查，可用 frame --at。

全片分析的产物直接保存在分析目录。对白只读取已有字幕，没有可用字幕时继续画面分析。字幕时间边界不参与画面检测，避免再次引入基于文字的第二套提取标准。

除 agent-guide 外，stdout 仅输出一个 JSON；日志写入 stderr。state.json 支持重试与断点继续。"""
import argparse
import json
import math
import os
import shlex
import shutil
import sys
from importlib.util import find_spec
from pathlib import Path

from PIL import Image

from . import (__version__, align, budget, cache, context, errors, manifest, media)
from . import clean as clean_mod
from . import frames as frames_mod
from . import split as split_mod
from . import presets, report, review, writeback
from .agent_guide import GUIDE, TOPICS, render as render_guide
from .detect.view import DetectionView, MASK_NAME, RasterMask, parse_rect
from .installation import requirement
from .errors import EXIT_DEPS, EXIT_INPUT, EXIT_OK, CliError, emit, log
from . import subtitles
from .subtitles.base import add_notes, empty_result

def resolve_target(args) -> tuple[Path, Path]:
    """各个 <video> 子命令共用的入口，将指定路径和 --out 交给 manifest 解析。"""
    return manifest.resolve_target(args.video, args.out)


def shell_arg(value: str | Path) -> str:
    text = str(value)
    if os.name == "nt":
        return "'" + text.replace("'", "''") + "'"
    return shlex.quote(text)


def stage_command(command: str, video: Path, out_dir: Path) -> str:
    """生成可直接执行的阶段命令，作为 hint 和 next 的共同来源。必须带上源视频路径和自定义 --out，避免缺参或在错误位置创建新分析。"""
    cmd = f"analysis-video {command} {shell_arg(video)}"
    try:
        default = manifest.resolve_out(video, None)
    except CliError as exc:
        if exc.kind != "analysis-dir-conflict":
            raise
        default = None
    if out_dir != default:
        cmd += f" --out {shell_arg(out_dir)}"
    return cmd


def stage_hint(command: str, video: Path, out_dir: Path) -> str:
    """前置阶段尚未完成时，返回可执行命令及中文提示。"""
    return f"请先运行 {stage_command(command, video, out_dir)}"


def next_step(video: Path, out_dir: Path) -> dict:
    """每次只推进一个 AV 阶段，留出调用方准备外部字幕的位置。"""
    state = manifest.load_state(out_dir)
    for stage in ("split", "subtitles", "frames"):
        if not manifest.is_done(state, stage):
            return {"do": "run", "command": stage_command(stage, video, out_dir),
                    "why": f"'{stage}' 阶段尚未完成"}

    ctx = out_dir / "context.md"
    meta = out_dir / "metadata.json"
    if not ctx.is_file() or not meta.is_file() or not (out_dir / "frames.json").is_file():
        return {"do": "run", "command": stage_command("frames", video, out_dir),
                "why": "缺少图文材料，请重新生成"}
    html = out_dir / "report.html"
    if not html.is_file() or any(path.stat().st_mtime_ns > html.stat().st_mtime_ns
                                 for path in (meta, out_dir / "frames.json")):
        return {"do": "run", "command": stage_command("report", video, out_dir),
                "why": "report.html 缺失或过期，无需重新解析"}
    artifacts = {"context": str(ctx), "report": str(html)}
    try:
        artifacts["cost"] = budget.cost(json.loads(meta.read_text(encoding="utf-8"))["images"])
    except (json.JSONDecodeError, KeyError):
        pass
    status = review.status(out_dir, ctx)
    if status["state"] == "current":
        return {"do": "done", "why": "分析和记录均已完成 — 请回复用户", "artifacts": artifacts}
    step = {"do": "read", "read": [str(ctx)], "artifacts": artifacts,
            "command": f"{stage_command('review', video, out_dir)} --write -",
            "why": {"missing": "尚无分析报告", "unreadable": "无法读取分析报告的头部",
                    "stale": "分析报告所依据的 context.md 已发生变化"}[status["state"]]}
    if "cost" in artifacts:
        step["cost"] = artifacts["cost"]
    return step


# 阶段执行逻辑，由 cmd_* 和 analyze 调度流程共用。

def run_split(video: Path, out_dir: Path) -> dict:
    state = manifest.load_state(out_dir)
    manifest.check_source(state, video)
    if manifest.is_done(state, "split"):
        return {"stage": "split", "skipped": True,
                **state["stages"]["split"]["outputs"]}
    log("[split] 正在分离视频和字幕资源...")
    res = split_mod.split_media(video, out_dir)
    if not res.has_audio:
        log("[split] 警告：视频没有音频流")
    outputs = {"has_audio": res.has_audio,
               "video": str(res.video), "subtitles": res.subtitles}
    manifest.mark_done(state, "split", outputs)
    manifest.save_state(out_dir, state)
    return {"stage": "split", "skipped": False, **outputs}


def run_subtitles(video: Path, out_dir: Path, *,
                  force: bool = False, transcript: Path | None = None,
                  no_subtitles: bool = False, embedded_track: int | None = None) -> dict:
    """读取显式指定的字幕，否则取视频旁第一条字幕；都没有时写入空对白，继续画面分析。"""
    state = manifest.load_state(out_dir)
    manifest.check_source(state, video)
    # 先确定字幕来源，再计算指纹，避免两次扫描得到不同结果。
    explicit, sidecar, notes = (_subtitle_source(video, transcript, no_subtitles)
                                if embedded_track is None else (None, None, []))
    # 复用完成的转录前，先验证字幕输入及显式请求是否匹配。
    changed = manifest.check_subtitle_input(state, explicit or sidecar)
    split_info = manifest.require_done(
        state, "split", stage_hint("split", video, out_dir))
    duration = round(media.get_duration(video), 2)

    if manifest.is_done(state, "subtitles") and not force:
        prev = state["stages"]["subtitles"]["outputs"]
        if (changed is None and _demand_met(prev, explicit)
                and (embedded_track is None or prev["subtitle_source"]["track"] == embedded_track)
                and state.get("subtitles_disabled", False) == no_subtitles):
            try:
                subtitles.read_selected(prev["subtitle_source"])
            except CliError as exc:
                notes.append(str(exc))
            else:
                return _reuse_transcript(prev, duration)
    if changed is not None:
        log(f"[subtitles] {changed}")
        notes.append(changed)
    # 读取字幕；显式文件与外挂字幕失败后回退到容器内文本字幕轨。没有可用内容也正常完成。
    result = None
    if not no_subtitles:
        result = _read_transcript(
            explicit or sidecar, "explicit" if explicit else "sidecar", notes)
        if result is None:
            tracks = split_info["outputs"]["subtitles"]
            if embedded_track is not None:
                tracks = [track for track in tracks if track["track"] == embedded_track]
            result = _read_embedded(tracks, duration, notes)
    if result is None:
        log("[subtitles] 没有可用字幕 — 继续画面分析")
        result = empty_result([*notes, "没有可用字幕，已跳过对白对齐"])

    source = result["source"]
    outputs = {"subtitle_source": source}
    state["subtitles_disabled"] = no_subtitles
    manifest.mark_done(state, "subtitles", outputs)
    # 新转录会使各单元已对齐的 metadata.json 和 context.md 过期，因此将 frames 标为未完成。文件保留；复用及跳过分支已提前返回，不触发失效。
    manifest.invalidate_stage(state, "frames")
    manifest.save_state(out_dir, state)
    return {"stage": "subtitles", "skipped": False, "duration": duration, **outputs}


def _demand_met(prev: dict, explicit: Path | None) -> bool:
    """检查 --transcript 指定文件是否为已完成转录的实际来源；未指定则通过。"""
    source = prev["subtitle_source"]
    return explicit is None or (source["kind"] == "explicit"
                                and source["path"] == str(explicit))


def _reuse_transcript(prev: dict, duration: float) -> dict:
    """复用既有转录，不改写历史来源。"""
    return {"stage": "subtitles", "skipped": True, "duration": duration, **prev}


def _subtitle_source(video: Path, transcript: Path | None, no_subtitles: bool
                     ) -> tuple[Path | None, Path | None, list[str]]:
    """确定字幕来源：显式文件优先，其次视频旁第一条字幕。此处不读取文件内容。"""
    if no_subtitles:
        if transcript is not None:
            raise CliError(EXIT_INPUT, "conflicting-options",
                           "--transcript 与 --no-subtitles 不能同时使用",
                           hint="如需使用指定字幕，请移除 --no-subtitles")
        return None, None, ["已指定 --no-subtitles，未读取字幕"]
    if transcript is not None:
        path = transcript.resolve()
        if not path.is_file():
            raise CliError(EXIT_INPUT, "transcript-not-found",
                           f"--transcript 指定的字幕文件不存在：{path}",
                           hint="请检查路径，或不带 --transcript 运行以使用视频旁的"
                                "同名字幕")
        return path, None, []
    sidecar = subtitles.find_sidecar(video)
    if sidecar is None:
        return None, None, ["未在视频旁找到字幕文件"]
    return None, sidecar, []


def _read_transcript(path: Path | None, kind: str, notes: list[str]) -> dict | None:
    """读取字幕文件。读取失败时记录原因并返回 None，由调用方继续画面分析。"""
    if path is None:
        return None
    result, why = subtitles.result_from_file(path, kind=kind)
    if result is None:
        notes.extend(why)
        log(f"[subtitles] 已跳过 '{path.name}'：{' / '.join(why)}")
        return None
    _log_adopted(f"字幕 '{path.name}'", result)
    return add_notes(result, notes)


def _read_embedded(tracks: list[dict], duration: float,
                   notes: list[str]) -> dict | None:
    """按轨道顺序读取 split 已提取的文本字幕轨，取第一条有对白的轨道。

位图与 forced 轨已在 split 阶段标记 skipped，这里只跳过不可用项并保留原因。"""
    for entry in tracks:
        label = f"内嵌字幕轨 {entry['track']}（{entry['codec']}）"
        if entry["skipped"] or not entry["path"]:
            notes.append(f"{label}：{entry['skipped'] or '没有提取出的文件'}")
            continue
        result, why = subtitles.result_from_file(
            Path(entry["path"]), kind="embedded")
        if result is None:
            notes.extend(f"{label}：{note}" for note in why)
            continue
        result["source"]["track"] = entry["track"]
        result["source"]["language"] = subtitles.language_of(
            Path(entry["path"])) or entry["language"]
        notes.extend(entry["notes"])
        _log_adopted(label, result)
        return add_notes(result, notes)
    return None


def _log_adopted(label: str, result: dict) -> None:
    """记录采用的来源与对白条数。"""
    log(f"[subtitles] 已采用 {label} 作为转录 "
        f"（{result['source']['n_cues']} 条字幕）")


def _video_resource(out_dir: Path, original: Path) -> Path:
    """视频缓存缺失时直接读取源视频。"""
    v = cache.read_path(out_dir, cache.VIDEO)
    if v.is_file():
        return v
    log(f"[frames] 警告：分离的视频资源（{v}）不存在，直接使用源视频")
    return original


def run_frames(video: Path, out_dir: Path, thresholds: dict | None = None) -> dict:
    state = manifest.load_state(out_dir)
    manifest.check_source(state, video)
    manifest.require_done(state, "split", stage_hint("split", video, out_dir))
    frame_params = dict(thresholds or {})
    video_type = frame_params.pop("video_type", None)
    view = frame_params.get("view")
    if view is not None:
        try:
            frames_mod.view_event_sources(view, frame_params.get("event_sources", frames_mod.DEFAULT_EVENT_SOURCES))
            if view.raster is not None:
                view.validate_size(media.get_frame_size(video))
        except ValueError as exc:
            raise CliError(EXIT_INPUT, "invalid-detection-view", str(exc)) from exc
    if not manifest.is_done(state, "subtitles"):
        run_subtitles(video, out_dir)
        state = manifest.load_state(out_dir)
    source = state["stages"]["subtitles"]["outputs"]["subtitle_source"]
    transcript = subtitles.read_selected(source)
    transcript["source"] = source
    video_src = _video_resource(out_dir, video)
    manifest.invalidate_stage(state, "frames")
    manifest.save_state(out_dir, state)
    for directory in (out_dir / "frames", budget.read_directory(out_dir)):
        if directory.is_dir():
            if directory.resolve() != out_dir.resolve() / directory.relative_to(out_dir) or directory.is_symlink():
                raise CliError(EXIT_INPUT, "unsafe-output-directory", f"不是分析目录内的普通目录：{directory}")
            shutil.rmtree(directory)
    build = frames_mod.build_frames(video_src, out_dir, **frame_params)
    if video_type is not None:
        build["params"]["video_type"] = video_type
    screens = align.attach_dialogue(build["records"], transcript["segments"],
                                    build["duration"], build["events"])
    manifest.write_json_atomic(out_dir / "frames.json", {
        "records": manifest.without_dialogue(build["records"]), "events": build["events"],
        "params": build["params"]})
    metadata = manifest.build_metadata(video, transcript, build, screens)
    _merge_requested(out_dir, metadata)
    manifest.save_metadata(out_dir, metadata)
    ctx = context.write(out_dir, metadata, video.name)
    result = {"context": str(ctx), "n_screens": len(screens), "n_frames": len(metadata["frames"]),
              "n_rejected": sum(record["status"] == "rejected" for record in build["records"]), **_refresh_report(out_dir)}
    if view is not None:
        result["detection_mask"] = str(out_dir / MASK_NAME)
    manifest.mark_done(state, "frames", {})
    manifest.save_state(out_dir, state)
    return {"stage": "frames", "skipped": False, **result}


def _refresh_report(unit: Path) -> dict:
    try:
        result = report.export_report(unit, unit / "report.html", force=True)
        return {"report": result["path"]}
    except (OSError, ValueError, KeyError, TypeError, CliError) as exc:
        log(f"[report] HTML 生成失败，解析材料已保留：{exc}")
        return {"report_error": str(exc)}


def _requests_path(out_dir: Path) -> Path:
    return out_dir / "requested" / "requests.json"


def _recompute_request(entry: dict, metadata: dict) -> None:
    """根据当前帧集重新计算 requested 的区间和对白，避免 frames 重跑后记录过期。必须复用画面区间定义，不能另按相邻帧时间计算。"""
    segments = metadata["transcript"]["segments"]
    duration = metadata["source"]["duration"]
    t = entry["time"]
    frames = metadata["frames"]
    holder = next((f for f in frames if f["interval"][0] <= t < f["interval"][1]), None)
    if holder is None and frames:
        # 落在切换间隙时，附到最近画面。
        holder = min(frames, key=lambda f: min(abs(f["interval"][0] - t),
                                               abs(f["interval"][1] - t)))
    if holder is not None:
        entry["interval"] = list(holder["interval"])
        entry["dialogue"] = holder["dialogue"]
    else:
        entry["interval"] = [0.0, round(duration, 2)]
        entry["dialogue"] = align.segments_in(segments, 0.0, duration)
    # 保留请求时间点实际说出的对白，作为提取依据。
    seg = align.find_segment_at(segments, entry["at"])
    entry["said_at"] = seg["text"].strip() if seg else ""


def _merge_requested(out_dir: Path, metadata: dict) -> None:
    """元数据重新生成后，重新合并 frame --at 的 requests.json 记录。"""
    p = _requests_path(out_dir)
    if not p.exists():
        return
    requests = json.loads(p.read_text(encoding="utf-8"))
    for entry in requests:
        _recompute_request(entry, metadata)
    manifest.write_json_atomic(p, manifest.without_dialogue(requests))
    metadata["requested"] = requests


def run_frame_at(video: Path, out_dir: Path, at: float, reason: str) -> dict:
    from .detect import adaptive

    state = manifest.load_state(out_dir)
    manifest.check_source(state, video)
    frames_hint = stage_hint("frames", video, out_dir)
    manifest.require_done(state, "frames", frames_hint)
    metadata = manifest.load_metadata(out_dir, frames_hint)
    duration = metadata["source"]["duration"]
    if not (0.0 <= at <= duration):
        raise CliError(EXIT_INPUT, "time-out-of-range",
                       f"--at {at}：超出视频范围（0~{duration} 秒）")
    req_dir = out_dir / "requested"
    req_dir.mkdir(parents=True, exist_ok=True)
    requests = json.loads(_requests_path(out_dir).read_text(encoding="utf-8")) \
        if _requests_path(out_dir).exists() else []

    # 相同（at、reason）请求直接返回已有记录，不重复提取，保证超时重试幂等。
    existing = next((e for e in requests if e["at"] == at and e["reason"] == reason), None)
    if existing is not None and (out_dir / existing["image"]).exists():
        _recompute_request(existing, metadata)
        return {**existing, "skipped": True, **_refresh_report(out_dir)}

    # 按需提取也应用稳定性和质量检查，但明确请求只警告、不拒绝。
    video_src = _video_resource(out_dir, video)
    details_path = out_dir / "frames.json"
    details = json.loads(details_path.read_text(encoding="utf-8")) if details_path.is_file() else {}
    config = details.get("params", {}).get("detection_view")
    try:
        options = {"view": DetectionView.from_config(config, out_dir)} if config is not None else {}
    except (OSError, ValueError, Image.DecompressionBombError) as exc:
        raise CliError(EXIT_INPUT, "invalid-detection-view", str(exc)) from exc
    stable = adaptive.pick_stable_time(video_src, at, duration, offset=0.3, **options)
    img = req_dir / f"req_{stable:07.2f}.jpg"
    # 按需提取保持原始分辨率，因为用户通常为了精查而指定单帧。阅读副本解决的是批量图片成本问题；该单帧不计入 images，需另在结果中报告其成本。
    size = media.extract_frame(video_src, stable, img)
    if size is None:
        raise CliError(EXIT_INPUT, "extract-failed", f"无法提取 {stable:.2f} 秒处的帧")
    y = media.yavg(img)

    entry = {
        "at": at, "time": round(stable, 2), "reason": reason,
        "image": img.relative_to(out_dir).as_posix(), "yavg": round(y, 2),
        "cost": {"images": 1, "image_tokens": budget.image_tokens(*size),
                 "rule": budget.TOKEN_RULE},
    }
    if y < 5.0:
        entry["warning"] = f"yavg={y:.1f} — 可能是暗场或空白画面"
    _recompute_request(entry, metadata)

    requests = [e for e in requests if not (e["at"] == at and e["reason"] == reason)]
    requests.append(entry)
    manifest.write_json_atomic(_requests_path(out_dir), manifest.without_dialogue(requests))

    metadata["requested"] = requests
    manifest.save_metadata(out_dir, metadata)
    return {**entry, **_refresh_report(out_dir)}


# 子命令

def cmd_split(args) -> int:
    video, out_dir = resolve_target(args)
    r = run_split(video, out_dir)
    emit({"ok": True, "out_dir": str(out_dir), **r,
          "next": next_step(video, out_dir)})
    return EXIT_OK


def cmd_subtitles(args) -> int:
    video, out_dir = resolve_target(args)
    if args.segments:
        if args.force or args.transcript or args.no_subtitles:
            raise CliError(EXIT_INPUT, "conflicting-options", "--segments 仅查看已选字幕，不能与字幕选择选项同时使用")
        state = manifest.load_state(out_dir)
        outputs = manifest.require_done(state, "subtitles", stage_hint("subtitles", video, out_dir))["outputs"]
        source = outputs["subtitle_source"]
        emit({"ok": True, "subtitle_source": source, "segments": subtitles.read_selected(source)["segments"]})
        return EXIT_OK
    run_split(video, out_dir)  # 幂等执行：阶段未完成时才运行。
    r = run_subtitles(video, out_dir,
                       force=args.force, transcript=args.transcript,
                       no_subtitles=args.no_subtitles)
    emit({"ok": True, "out_dir": str(out_dir), **r,
          "next": next_step(video, out_dir)})
    return EXIT_OK


def cmd_frames(args) -> int:
    video, out_dir = resolve_target(args)
    r = run_frames(video, out_dir, _thresholds(args))
    emit({"ok": True, "out_dir": str(out_dir), **r,
          "next": next_step(video, out_dir)})
    return EXIT_OK


def cmd_frame(args) -> int:
    video, out_dir = resolve_target(args)
    entry = run_frame_at(video, out_dir, args.at, args.reason)
    summary = {k: entry[k]
               for k in ("at", "time", "reason", "image", "yavg", "interval", "cost")}
    summary["n_dialogue"] = len(entry["dialogue"])
    for key in ("said_at", "warning", "skipped", "report", "report_error"):
        if entry.get(key):
            summary[key] = entry[key]
    emit({"ok": True, "out_dir": str(out_dir), "stage": "frame", **summary,
          "detail": "完整对白可用 subtitles --segments 读取",
          "next": next_step(video, out_dir)})
    return EXIT_OK


def cmd_contact_sheet(args) -> int:
    from . import contact_sheet

    target = args.video
    if target.is_dir() and target.name == "read" and not manifest.state_path(target).exists():
        target = target.parent.parent if target.parent.name == "cache" else target.parent
    if target.is_dir() and args.out is None and not manifest.state_path(target).exists():
        out_dir = manifest.absolute(target)
    else:
        _, out_dir = manifest.resolve_target(target, args.out, require_source=False)
    try:
        result = contact_sheet.generate(out_dir, output=args.output, cols=args.cols, cell_w=args.cell_w,
                                        max_edge=args.max_edge, min_cell_w=args.min_cell_w,
                                        quality=args.quality, per_scene=args.per_scene)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise CliError(EXIT_INPUT, "contact-sheet-failed", str(exc)) from exc
    emit({"ok": True, "stage": "contact-sheet", "out_dir": str(out_dir), **result})
    return EXIT_OK


def cmd_thumbnail(args) -> int:
    _, out_dir = manifest.resolve_target(args.video, args.out, require_source=False)
    try:
        images = json.loads((out_dir / "metadata.json").read_text(encoding="utf-8"))["images"]
        path, size, reused = budget.thumbnail(out_dir, args.image, images["long_edge"])
    except (OSError, ValueError, KeyError, TypeError, Image.DecompressionBombError) as exc:
        raise CliError(EXIT_INPUT, "thumbnail-failed", str(exc)) from exc
    emit({"ok": True, "image": str(path), "width": size[0], "height": size[1],
          "image_tokens": budget.image_tokens(*size), "reused": reused})
    return EXIT_OK


def cmd_analyze(args) -> int:
    video, out_dir = resolve_target(args)
    params = _thresholds(args) if args.until == "frames" else None
    language = args.subtitle_language
    tools = None
    if args.write_back:
        if args.until != "frames" or (args.transcript and (not language or args.no_subtitles)):
            raise CliError(EXIT_INPUT, "write-back-options",
                           "写回需要分析到 frames；传入 --transcript 时须指定 --subtitle-language，且不能忽略字幕")
        tools = writeback.tools_for(video)
    if language and (not tools or args.no_subtitles or len(language) != 3
                     or not language.isascii() or not language.isalpha() or language == "und"):
        raise CliError(EXIT_INPUT, "write-back-language",
                       "--subtitle-language 仅用于写回，请指定三字母语言码，如 zho 或 eng")
    stages = [run_split(video, out_dir)]
    if args.until == "split":
        emit({"ok": True, "out_dir": str(out_dir), "stages": stages,
              "next": next_step(video, out_dir)})
        return EXIT_OK

    track = (writeback.choose_track(stages[0]["subtitles"], language, adding=args.transcript is not None)
             if language else None)
    stages.append(run_subtitles(video, out_dir, transcript=args.transcript,
                                 no_subtitles=args.no_subtitles, embedded_track=track))
    if args.until == "subtitles":
        emit({"ok": True, "out_dir": str(out_dir), "stages": stages,
              "next": next_step(video, out_dir)})
        return EXIT_OK

    transcript = None
    if tools and args.transcript and track is None:
        source = stages[-1]["subtitle_source"]
        if source["kind"] != "explicit":
            raise CliError(EXIT_INPUT, "write-back-transcript", "指定字幕无法读取；没有修改视频")
        transcript = subtitles.read_selected(source)
    stages.append(run_frames(video, out_dir, params))
    if tools:
        stages.append(_write_analysis(video, out_dir, tools, transcript, language, track))
    emit({"ok": True, "out_dir": str(out_dir), "stages": stages,
          "context": str(out_dir / "context.md"), "next": next_step(video, out_dir)})
    return EXIT_OK


def _write_analysis(video: Path, out_dir: Path, tools: tuple[str, str], transcript: dict | None,
                    language: str | None, reused_track: int | None) -> dict:
    state = manifest.load_state(out_dir)
    manifest.check_source(state, video)
    metadata = manifest.load_metadata(out_dir)
    result = writeback.rewrite(video, tools, metadata["screens"], transcript, language)
    track_map = result.pop("track_map", {})
    result = {"stage": "write-back", **result}
    if result["status"] == "written":
        state["source"]["size"] = video.stat().st_size
        tracks = split_mod.extract_subtitles(video, out_dir)
        state["stages"]["split"]["outputs"]["subtitles"] = tracks
        selected = result["subtitle_track"]
        if selected is None:
            source = state["stages"]["subtitles"]["outputs"]["subtitle_source"]
            selected = track_map[source["track"]] if source["kind"] == "embedded" else None
        if selected is not None:
            embedded = _read_embedded([track for track in tracks if track["track"] == selected],
                                      metadata["source"]["duration"], [])
            if embedded is None:
                raise CliError(EXIT_INPUT, "write-back-state", "字幕已写回，但刷新分析目录失败；请在新分析目录重新读取")
            new_source = embedded["source"]
            state["source"]["subtitle"] = None
            manifest.mark_done(state, "subtitles", {"subtitle_source": new_source})
            metadata["subtitle_source"] = new_source
            manifest.save_metadata(out_dir, metadata)
        manifest.save_state(out_dir, state)
        result.update(_refresh_report(out_dir))
    result["reused_subtitle_track"] = track_map.get(reused_track, reused_track)
    return result


def cmd_report(args) -> int:
    video, out_dir = resolve_target(args)
    manifest.check_source(manifest.load_state(out_dir), video)
    try:
        result = report.export_report(
            out_dir, args.output or out_dir / "report.html", video=video,
            embed_video=args.embed_video, title=args.title, full_signals=args.full_signals,
            force=args.force or args.output is None)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise CliError(EXIT_INPUT, "report-failed", str(exc)) from exc
    emit({**result, "stage": "report", "next": next_step(video, out_dir)})
    return EXIT_OK


def cmd_status(args) -> int:
    video, out_dir = resolve_target(args)
    state = manifest.load_state(out_dir)
    ctx = out_dir / "context.md"
    emit({"ok": True, "out_dir": str(out_dir), "source": state.get("source"),
          "stages": state["stages"], "review": review.status(out_dir, ctx),
          "next": next_step(video, out_dir)})
    return EXIT_OK


def _read_stdin_body() -> str:
    """--write - 以字节读取并显式按 UTF-8 解码，避免平台对已打开管道编码处理不同。先拒绝 TTY，防止无管道时无限等待，最终仅表现为超时。"""
    if sys.stdin is None or sys.stdin.isatty():
        raise CliError(EXIT_INPUT, "stdin-is-tty",
                       "--write - 从标准输入接收正文（当前未连接管道）",
                       hint="analysis-video review <video> --write - <<'EOF'\n"
                            "...分析正文...\nEOF")
    raw = sys.stdin.buffer.read(review.MAX_BYTES + 1)
    if len(raw) > review.MAX_BYTES:
        raise CliError(EXIT_INPUT, "review-too-large",
                       f"正文超过 {review.MAX_BYTES} 字节")
    try:
        body = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise CliError(EXIT_INPUT, "review-not-text",
                       "无法以 UTF-8 解码正文") from None
    if not body.strip():
        raise CliError(EXIT_INPUT, "empty-review",
                       "正文为空",
                       hint="请确认管道已实际连接")
    if any(marker in body for marker in (*review.BEGIN_MARKERS, review.END)):
        raise CliError(EXIT_INPUT, "review-contains-marker",
                       "正文包含头部标记 — 该区块由核心程序生成")
    return body


def cmd_review(args) -> int:
    video, out_dir = resolve_target(args)
    ctx = out_dir / "context.md"
    # 按文件是否存在判断，而非阶段完成标志。subtitles --force 会让 frames 失效但保留旧 context.md；此时仍应能查询并报告过期状态。
    if not ctx.exists():
        raise CliError(errors.EXIT_ORDER, "context-missing",
                       "分析目录中没有 context.md",
                       hint=stage_hint("frames", video, out_dir))

    if args.write is None:
        st = review.status(out_dir, ctx)
        emit({"ok": True, "out_dir": str(out_dir), "stage": "review", **st,
              "next": next_step(video, out_dir)})
        return EXIT_OK

    body = _read_stdin_body()
    path = review.review_path(out_dir)
    previous = path.read_text(encoding="utf-8") if path.exists() else None
    prev_meta = review.parse_header(previous) if previous else None
    now_sha = review.sha256_of(ctx)
    action = review.decide(previous if prev_meta else None, body,
                           prev_meta["context_sha256"] if prev_meta else None,
                           now_sha, args.force)
    if action == "conflict":
        raise CliError(EXIT_INPUT, "review-exists",
                       "已有有效报告",
                       hint="如需覆盖，请添加 --force",
                       details={"path": str(path), "at": prev_meta["at"]})
    if action == "unchanged":
        result = {"action": "unchanged", "path": str(path)}
    else:
        header = review.render_header(
            context_rel=ctx.relative_to(out_dir).as_posix(), context_sha=now_sha,
            video_name=video.name, version=__version__, at=review.now_iso())
        path.parent.mkdir(parents=True, exist_ok=True)
        manifest.write_text_atomic(path, review.compose(body, header))
        result = {"action": {"create": "created", "refresh": "refreshed",
                             "update": "updated"}[action], "path": str(path)}
    if args.export_dir is not None:
        result["export"] = _export_review(path, manifest.absolute(args.export_dir),
                                          video)
    emit({"ok": True, "out_dir": str(out_dir), "stage": "review",
          **result, "next": next_step(video, out_dir)})
    return EXIT_OK


def _export_review(src: Path, dest_dir: Path, video: Path) -> dict:
    """先保存正式报告，再向指定目录导出副本。正式位置保持稳定，避免续接时找不到已完成工作。副本文件名包含视频名，防止冲突。副本不登记进状态，以免用户移动或删除后留下失效引用。"""
    if dest_dir.exists() and not dest_dir.is_dir():
        raise CliError(EXIT_INPUT, "export-not-a-directory",
                       f"{dest_dir} 不是目录")
    dest_dir.mkdir(parents=True, exist_ok=True)
    dst = dest_dir / f"{video.name}.review.md"
    manifest.write_text_atomic(dst, src.read_text(encoding="utf-8"))
    return {"path": str(dst)}


def cmd_clean(args) -> int:
    video, out_dir = resolve_target(args)
    manifest.load_state(out_dir)  # 先验证格式，避免清理不属于本工具的目录。
    if args.level is None:
        # 仅报告时也返回统一的 next 结构。清理不是分析阶段，next 仍描述该视频接下来需要完成的分析操作。
        emit({"ok": True, "out_dir": str(out_dir), "stage": "clean",
              **clean_mod.survey(out_dir),
              "hint": "如需删除，请指定 --level cache。原图、已有用户文档、report.html 和字幕均保留。",
              "next": next_step(video, out_dir)})
        return EXIT_OK
    r = clean_mod.clean(out_dir, args.level, source=video)
    log(f"[clean] 已释放 {r['freed_mb']}MB（{len(r['removed'])} 个路径）")
    emit({"ok": True, "out_dir": str(out_dir), "stage": "clean", **r,
          "next": next_step(video, out_dir)})
    return EXIT_OK


# doctor 检查运行依赖，缺失时返回 4。
REQUIRED_MODULES = {"pyav": "av", "scenedetect": "scenedetect", "opencv": "cv2",
                    "scikit-image": "skimage", "pillow": "PIL", "numpy": "numpy"}


def cmd_doctor(args) -> int:
    """检查视频分析所需模块。"""
    import platform as plat

    required = {name: find_spec(mod) is not None
                for name, mod in REQUIRED_MODULES.items()}
    missing = [name for name, ok in required.items() if not ok]

    result = {"ok": not missing,
              "version": __version__,
              "python": sys.version.split()[0],
              "platform": {"os": sys.platform, "machine": plat.machine()},
              "modules": {"required": required}}
    if missing:
        result["error"] = {
            "kind": "core-deps-missing",
            "message": f"缺少必要模块：{', '.join(missing)}",
            "hint": f"安装不完整 — 请运行 pip install --force-reinstall "
                    f"'{requirement()}' 重新安装",
        }
    emit(result)
    return EXIT_OK if not missing else EXIT_DEPS


def cmd_agent_guide(args) -> int:
    sys.stdout.write(render_guide(args.topic))
    return EXIT_OK


def cmd_install_skill(args) -> int:
    from . import skill

    if args.agents_file is not None:
        result = skill.install_agents_file(args.agents_file, __version__, GUIDE)
    else:
        result = skill.install_claude_skill(__version__, args.dir)
    emit({"ok": True, "stage": "install-skill", **result,
          "next": "请读取生成文件；自动发现取决于 Agent 的加载目录与会话设置"})
    return EXIT_OK


# 参数解析器

class _Parser(argparse.ArgumentParser):
    """参数错误也输出单个 JSON 并返回退出码 2，使 Agent 无需解析 stderr。"""

    def error(self, message):
        raise CliError(EXIT_INPUT, "usage", message, hint=self.format_usage().strip())


def _add_video(sp: argparse.ArgumentParser) -> None:
    # 参数仍名为 video；分析目录只是引用源视频的另一种方式，resolve_target 将两者解析为相同的路径对。
    sp.add_argument("video", type=Path,
                    help="源视频文件，或已分析的 <video>.analysis 目录")
    sp.add_argument("--out", type=Path, default=None,
                    help="输出目录（默认：<视频名>.analysis/，冲突时保留视频扩展名）。"
                         "指定分析目录时不能同时使用此参数")


def _add_subtitle_options(sp: argparse.ArgumentParser) -> None:
    """配置已有字幕的读取方式。"""
    sp.add_argument("--transcript", type=Path, default=None, metavar="PATH",
                    help="使用此字幕文件作为转录（.srt/.vtt/.smi）。不指定时读取视频旁"
                         "第一条字幕文件；都没有则只分析画面。")
    sp.add_argument("--no-subtitles", action="store_true",
                    help="忽略已有字幕，仅分析画面")


# 三种信号阈值名称与报告曲线保持一致，便于看图后在 CLI 中调整。
THRESHOLDS = [
    ("anchor-threshold", "anchor_threshold", frames_mod.DEFAULT_ANCHOR_THRESHOLD,
     "anchor diff（与锚帧的差异）— 超过阈值即判定为事件，用于捕捉板书逐步累积等渐变"),
    ("rate-threshold", "rate_threshold", frames_mod.DEFAULT_RATE_THRESHOLD,
     "瞬时变化率（相对上一帧）— 用于判定稳定；超过此值 8 倍的突变也判定为事件"),
    ("cut-area-threshold", "cut_area_threshold", frames_mod.DEFAULT_CUT_AREA_THRESHOLD,
     "切换面积（显著变化像素的比例）— 超过阈值即判定为事件，按面积计算，不被全图均值稀释"),
]


def _nonnegative_finite(value: str) -> float:
    number = float(value)
    if not math.isfinite(number) or number < 0:
        raise argparse.ArgumentTypeError("必须是非负有限数值")
    return number


def _positive_int(value: str) -> int:
    number = int(value)
    if number <= 0:
        raise argparse.ArgumentTypeError("必须是正整数")
    return number


def _rectangle(value: str):
    try:
        return parse_rect(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from exc


def _add_thresholds(sp: argparse.ArgumentParser) -> None:
    sp.add_argument("--mask", type=Path, metavar="图片",
                    help="全帧灰度权重图：黑色忽略，白色全权参与；与矩形选项互斥")
    sp.add_argument("--roi", type=_rectangle, action="append", default=[], metavar="x1,y1,x2,y2",
                    help="一个归一化关注矩形；未指定时从全画面开始")
    sp.add_argument("--exclude", type=_rectangle, action="append", default=[], metavar="x1,y1,x2,y2",
                    help="归一化排除矩形；可重复指定")
    sp.add_argument("--video-type", choices=tuple(presets.PRESETS), default=None,
                    help="视频类型预设；未指定时沿用默认参数，不自动分类。"
                         "显式参数优先于预设。" + "；".join(
                             f"{key}：{value['description']}"
                             for key, value in presets.PRESETS.items()))
    for flag, dest, default, help_text in THRESHOLDS:
        sp.add_argument(f"--{flag}", dest=dest, type=float, default=None,
                        metavar="数值", help=f"{help_text}（无预设时默认 {default}）")
    # 阅读副本尺寸是整数，不是信号判定阈值；不能放入 THRESHOLDS 以免按浮点数解析或混淆语义。
    sp.add_argument("--read-long-edge", dest="read_long_edge", type=int,
                    default=None, metavar="像素",
                    help=f"供 Agent 阅读的缩略图长边"
                         f"（无预设时默认 {budget.READ_LONG_EDGE}）。原始分辨率保留在 frames/"
                         f" 中")
    sp.add_argument("--sharpness-threshold", type=_nonnegative_finite, default=None,
                    metavar="数值", help="可选拉普拉斯方差检查：默认关闭；0 仅记录分数，"
                    "正数淘汰低于阈值的帧并保留到 rejected。可能误删简洁图解")
    sp.add_argument("--dedup-threshold", type=_nonnegative_finite, default=None,
                    metavar="百分比", help="可选滑动窗口去重：与最近保留帧相比，明显变化网格"
                    "不超过此百分比时淘汰。默认关闭，可从 8 开始试")
    sp.add_argument("--dedup-window", type=_positive_int, default=None,
                    metavar="帧数", help=f"滑动窗口比较最近多少张保留帧"
                    f"（默认 {frames_mod.DEFAULT_DEDUP_WINDOW}）")


def _thresholds(args) -> dict:
    """展开预设，显式传入的单项参数始终优先。"""
    out = {dest: getattr(args, dest) for _f, dest, _d, _h in THRESHOLDS}
    out["read_long_edge"] = args.read_long_edge
    out["sharpness_threshold"] = args.sharpness_threshold
    out["dedup_threshold"] = args.dedup_threshold
    out["dedup_window"] = args.dedup_window
    params = presets.resolve(args.video_type, out)
    if args.mask is not None or args.roi or args.exclude:
        try:
            if len(args.roi) > 1:
                raise ValueError("--roi 只能指定一次")
            if args.mask is not None and (args.roi or args.exclude):
                raise ValueError("--mask 不能和 --roi 或 --exclude 一起使用")
            view = (DetectionView(raster=RasterMask.read(args.mask)) if args.mask is not None
                    else DetectionView(*args.roi, exclude=tuple(args.exclude)))
            frames_mod.view_event_sources(view, params.get("event_sources", frames_mod.DEFAULT_EVENT_SOURCES))
        except (OSError, ValueError, Image.DecompressionBombError) as exc:
            raise CliError(EXIT_INPUT, "invalid-detection-view", str(exc)) from exc
        params["view"] = view
    return params


def build_parser() -> argparse.ArgumentParser:
    p = _Parser(
        prog="analysis-video",
        description="幻灯片类教学视频 → AI 可读上下文（帧+对白+元数据）")
    p.add_argument("--version", action="version", version=__version__)
    sub = p.add_subparsers(dest="command", required=True)

    sp = sub.add_parser("analyze", help="完整流程：split→subtitles→frames")
    _add_video(sp)
    _add_subtitle_options(sp)
    _add_thresholds(sp)
    sp.add_argument("--write-back", dest="write_back", action="store_true", default=True,
                    help="默认开启：验证后将分析分段写回源 MP4/MKV")
    sp.add_argument("--no-write-back", dest="write_back", action="store_false",
                    help="只生成分析材料，不修改源视频")
    sp.add_argument("--subtitle-language", type=str.lower, metavar="LANG",
                    help="写回字幕的三字母语言码，如 zho、eng；优先复用同语言内嵌字幕")
    sp.add_argument("--until", choices=["split", "subtitles", "frames"], default="frames",
                    help="执行到此阶段为止（默认：frames，生成 context.md 和 report.html）")
    sp.set_defaults(func=cmd_analyze)

    sp = sub.add_parser("split", help="分离音视频资源")
    _add_video(sp)
    sp.set_defaults(func=cmd_split)

    sp = sub.add_parser("subtitles", help="读取已有字幕；没有可用字幕时生成空对白")
    _add_video(sp)
    _add_subtitle_options(sp)
    sp.add_argument("--segments", action="store_true", help="只读：将已选字幕的完整段落输出到 stdout")
    sp.add_argument("--force", action="store_true",
                    help="重新读取字幕并更新对白")
    sp.set_defaults(func=cmd_subtitles)

    sp = sub.add_parser("frames", help="检测并提取帧（需先完成 split，字幕可缺省）")
    _add_video(sp)
    _add_thresholds(sp)
    sp.set_defaults(func=cmd_frames)

    sp = sub.add_parser("frame", help="按需提取单帧（在 frames 之后）")
    _add_video(sp)
    sp.add_argument("--at", type=float, required=True, help="提取时间（秒）")
    sp.add_argument("--reason", required=True, help="提取原因（必须记录来源依据）")
    sp.set_defaults(func=cmd_frame)

    sp = sub.add_parser("contact-sheet", help="从已有截图生成带时间戳的分页拼图", allow_abbrev=False)
    _add_video(sp)
    sp.add_argument("-o", "--output", type=Path, help="另存 JPEG 或 PNG，多页自动编号")
    sp.add_argument("--cols", type=int, help="指定列数，默认自动布局")
    sp.add_argument("--cell-w", type=int, default=380, help="单格宽度，默认 380")
    sp.add_argument("--max-edge", type=int, default=1568, help="估算缩放的长边预算，默认 1568")
    sp.add_argument("--min-cell-w", type=int, help="缩放后最小格宽，默认 min(280, 格宽)")
    sp.add_argument("--per-scene", action="store_true", help="按 frames.json 中的 screen 分组")
    sp.add_argument("--quality", type=int, default=88, help="JPEG 质量，默认 88")
    sp.set_defaults(func=cmd_contact_sheet)

    sp = sub.add_parser("thumbnail", help="从已有原图读取或重建单张缩略图")
    _add_video(sp)
    sp.add_argument("image", type=Path, help="context.md 引用的 frames/<文件名>.jpg")
    sp.set_defaults(func=cmd_thumbnail)

    sp = sub.add_parser("report", help="从已有解析材料生成 HTML，无需重新解析")
    _add_video(sp)
    sp.add_argument("-o", "--output", type=Path, help="另存为 HTML，默认刷新 run 内的 report.html")
    sp.add_argument("--full-signals", action="store_true", help="保留当前分析区间全部检测信号点，便于放大诊断；HTML 会增大")
    sp.add_argument("--embed-video", action="store_true", help="将原视频一并内嵌")
    sp.add_argument("--title", help="页面标题")
    sp.add_argument("--force", action="store_true", help="覆盖 --output 指定的已有文件")
    sp.set_defaults(func=cmd_report)

    sp = sub.add_parser("review", help="保存或查询分析报告（在 frames 之后）")
    _add_video(sp)
    # --write 仅接受 '-'，防止错误参数被悄悄解释为文件名或读取任意路径。
    sp.add_argument("--write", choices=["-"], default=None,
                    help="从标准输入读取并保存分析正文"
                         "（省略时仅查询当前状态）")
    sp.add_argument("--force", action="store_true",
                    help="在 context.md 未改变时，用新正文覆盖现有报告")
    sp.add_argument("--export-dir", type=Path, default=None, metavar="DIR",
                    help="保存正式报告后，在此目录额外生成一份副本"
                         "（正式报告位置不变）")
    sp.set_defaults(func=cmd_review)

    sp = sub.add_parser("clean", help="清理可重新生成的产物（默认仅报告）")
    _add_video(sp)
    sp.add_argument("--level", choices=list(clean_mod.LEVELS), default=None,
                    help="指定 cache 才删除缓存；省略时仅报告内容和大小")
    sp.set_defaults(func=cmd_clean)

    sp = sub.add_parser("status", help="各阶段状态及下一步操作")
    _add_video(sp)
    sp.set_defaults(func=cmd_status)

    sp = sub.add_parser("doctor",
                        help="环境诊断 — 报告可用能力"
                             "（仅缺少必要模块时返回退出码 4）")
    sp.set_defaults(func=cmd_doctor)

    sp = sub.add_parser("agent-guide", help="输出 Agent 使用指南（Markdown）")
    sp.add_argument("--topic", choices=("all", *TOPICS), default="all",
                    help="按主题读取，默认输出完整指南")
    sp.set_defaults(func=cmd_agent_guide)

    sp = sub.add_parser("install-skill",
                        help="安装使用说明，使 Agent 能发现此工具（幂等）")
    sp.add_argument("--dir", type=Path, default=None,
                    help="Claude Code Skill 目录（默认：~/.claude/skills）")
    sp.add_argument("--agents-file", type=Path, default=None,
                    help="安装到规则文件而非 Claude Code（例如 AGENTS.md）— "
                         "替换标记区块，重复执行不会产生重复内容。"
                         "标记不配对时不写入，返回退出码 2")
    sp.set_defaults(func=cmd_install_skill)

    return p


def main(argv: list[str] | None = None) -> int:
    # 为输出配置 UTF-8，避免 Windows 区域编码控制台中的中文 JSON 触发 UnicodeEncodeError。
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8")
            except Exception:
                pass
    try:
        args = build_parser().parse_args(argv)
        return args.func(args)
    except CliError as e:
        emit(e.as_json())
        return e.code
    except Exception as e:  # 内部错误也包装为结果 JSON，避免 Agent 无法解析。
        emit({"ok": False, "error": {"kind": "internal",
                                     "message": f"{type(e).__name__}: {e}"}})
        return errors.EXIT_INTERNAL


if __name__ == "__main__":
    sys.exit(main())
