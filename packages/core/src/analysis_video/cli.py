"""面向 Agent 的 CLI 协议。流程为 split→transcribe→frames→context.md + report.html。

帧提取仅依据画面变化。旧版 points.json 允许 Agent 仅凭转录挑选时间点，与视觉检测竞争；现有 context.md 已覆盖全部画面和对白，无需预先挑选。读完图文后如需精查，可用 frame --at。

多次 --range 会在 runs/ 下生成相互独立、可重叠的分析单元；split、transcribe 和检测缓存为整段视频共用。对白优先来自字幕，最后才回退到 Whisper。字幕时间边界不参与画面检测，避免再次引入基于文字的第二套提取标准。

除 agent-guide 外，stdout 仅输出一个 JSON；日志写入 stderr。state.json 支持重试与断点继续。"""
import argparse
import json
import math
import os
import shlex
import sys
from importlib.util import find_spec
from pathlib import Path

from . import (__version__, align, budget, context, errors, manifest, media,
               runs, stt)
from . import clean as clean_mod
from . import frames as frames_mod
from . import split as split_mod
from . import presets, report, review
from .agent_guide import GUIDE, TOPICS, render as render_guide
from .installation import requirement
from .errors import EXIT_DEPS, EXIT_INPUT, EXIT_OK, CliError, emit, log
from .stt import lang, subtitles
from .stt.base import (DEFAULT_MODEL, MODEL_SIZES, add_notes, empty_result,
                       mark_target_language)

def resolve_target(args) -> tuple[Path, Path]:
    """各个 <video> 子命令共用的入口，将指定路径和 --out 交给 manifest 解析。GUI 也使用同一套绝对路径及分析目录规则。"""
    return manifest.resolve_target(args.video, args.out)


def shell_arg(value: str | Path) -> str:
    text = str(value)
    if os.name == "nt":
        return "'" + text.replace("'", "''") + "'"
    return shlex.quote(text)


def stage_command(command: str, video: Path, out_dir: Path) -> str:
    """生成可直接执行的阶段命令，作为 hint 和 next 的共同来源。必须带上源视频路径和自定义 --out，避免缺参或在错误位置创建新分析。"""
    cmd = f"analysis-video {command} {shell_arg(video)}"
    if out_dir != manifest.resolve_out(video, None):
        cmd += f" --out {shell_arg(out_dir)}"
    return cmd


def stage_hint(command: str, video: Path, out_dir: Path) -> str:
    """前置阶段尚未完成时，返回可执行命令及中文提示。"""
    return f"请先运行 {stage_command(command, video, out_dir)}"


def next_step(video: Path, out_dir: Path) -> dict:
    """材料和 HTML 就绪后，沿用读取材料、提交 review、完成的流程。"""
    state = manifest.load_state(out_dir)
    for stage in ("split", "transcribe", "frames"):
        if not manifest.is_done(state, stage):
            return {"do": "run", "command": stage_command("analyze", video, out_dir),
                    "why": f"'{stage}' 阶段尚未完成"}

    entries = runs.load_index(out_dir)
    if not entries:
        return {"do": "run", "command": stage_command("frames", video, out_dir),
                "why": "缺少图文材料索引，请重新生成"}
    artifacts = []
    for entry in entries:
        unit = out_dir / "runs" / entry["name"]
        ctx = unit / "context.md"
        if not ctx.is_file():
            command = stage_command("frames", video, out_dir)
            if entry.get("range") is not None:
                start, end = entry["range"]
                command += f" --range {start}-{end}"
            return {"do": "run", "command": command,
                    "why": f"分析单元 '{entry['name']}' 缺少 context.md"}
        artifact = {"run": entry["name"], "context": str(ctx)}
        html = unit / "report.html"
        sources = [unit / name for name in ("metadata.json", "frames.json")]
        if not html.is_file() or any(p.is_file() and p.stat().st_mtime_ns > html.stat().st_mtime_ns
                                     for p in sources):
            return {"do": "run", "command": stage_command("report", video, out_dir)
                    + f" --run {entry['name']}",
                    "why": f"分析单元 '{entry['name']}' 的 report.html 缺失或过期，无需重新解析"}
        artifact["report"] = str(html)
        meta = unit / "metadata.json"
        if meta.exists():
            try:
                artifact["cost"] = budget.cost(
                    json.loads(meta.read_text(encoding="utf-8"))["images"])
            except (json.JSONDecodeError, KeyError):
                pass
        artifacts.append(artifact)
    pending = []
    for entry in runs.load_index(out_dir):
        unit = out_dir / "runs" / entry["name"]
        st = review.status(out_dir, entry["name"], unit / "context.md")
        if st["state"] != "current":
            pending.append((entry, unit, st))
    if not pending:
        return {"do": "done",
                "why": "分析和记录均已完成 — 请回复用户", "artifacts": artifacts}

    entry, unit, st = pending[0]
    cmd = f"{stage_command('review', video, out_dir)} --run {entry['name']} --write -"
    step = {"do": "read", "read": [str(unit / "context.md")], "command": cmd,
            "why": {"missing": "此分析单元尚无分析报告",
                    "unreadable": "无法读取分析报告的头部 — 请重新撰写",
                    "stale": "分析报告所依据的 context.md 已发生变化"}[st["state"]],
            "remaining": [e["name"] for e, _u, _s in pending]}
    meta = unit / "metadata.json"
    if meta.exists():
        # 无需打开 metadata 即可查看成本；成本正是用来决定是否打开图片的。
        try:
            step["cost"] = budget.cost(
                json.loads(meta.read_text(encoding="utf-8"))["images"])
        except (json.JSONDecodeError, KeyError):
            pass  # 旧产物在实际读取时由格式检查拒绝。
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


# 字幕转录来源为 SOURCE_KINDS 去掉 whisper、none；供缓存复用说明及 model_size 输出共同使用。
SUBTITLE_KINDS = ("explicit", "sidecar", "embedded")


def run_transcribe(video: Path, out_dir: Path, model: str | None,
                   backend: str | None, language: str | None,
                   force: bool = False, transcript: Path | None = None,
                   no_subtitles: bool = False, sub_lang: str | None = None,
                   asr_url: str | None = None, asr_timeout: float | None = None) -> dict:
    """转录来源依次处理：--no-subtitles、--transcript、字幕候选、无音轨、Whisper；前一分支满足后不再继续。

外置字幕与内嵌轨必须合并排序，语言是第一排序键，否则外置的其他语言会压过内嵌的目标语言。model=None 表示未明确请求模型，必须在缓存复用判断后才应用默认值。

sub_lang 只控制字幕选择，language 只提示 Whisper 的语音语言，两者不能混用，例如英文音轨可能配有韩语字幕。未指定 sub_lang 时读取系统区域设置。

每次回退的原因都记录到 source.notes，区分没有字幕、字幕被拒绝以及主动忽略字幕。明确指定的 --transcript 无法使用时返回退出码 2；自动查找的候选不可用时则记录原因并继续，不能静默替换用户指定的文件。"""
    state = manifest.load_state(out_dir)
    manifest.check_source(state, video)
    # 是否明确指定字幕语言，以规范化后的值为准；--sub-lang 的空字符串或纯空白不算请求，避免错误遗漏区域设置说明或记录空目标语言。
    requested = lang.normalize(sub_lang)
    # 字幕选择与语言不匹配提示共用同一目标语言：优先用户请求，否则使用系统区域设置。
    target = requested or lang.from_locale()
    # 先确定字幕候选，再计算指纹和选择来源，避免两次扫描得到不同结果。
    explicit, sidecars, notes = _subtitle_sources(
        video, transcript, no_subtitles, target)
    if requested is None and target is not None:
        # 记录由系统区域设置推导目标语言的原因。
        notes.insert(0, f"未通过 --sub-lang 指定字幕语言，已使用系统区域设置中的 "
                        f"'{target}' 作为目标语言")
    # 复用完成的转录前，先验证字幕输入及显式请求是否匹配。
    changed = manifest.check_subtitle_input(state, _fingerprint(explicit, sidecars))
    split_info = manifest.require_done(
        state, "split", stage_hint("split", video, out_dir))
    duration = round(media.get_duration(video), 2)

    if manifest.is_done(state, "transcribe") and not force:
        prev = state["stages"]["transcribe"]["outputs"]
        if changed is None and _demand_met(prev, explicit):
            return _reuse_transcript(prev, duration, model, requested, target)
    if changed is not None:
        log(f"[transcribe] {changed}")
        notes.append(changed)
    # 明确请求必须与实际转录来源一致，不能仅凭旧输入指纹跳过。
    explicit_model = model
    if model is None:
        model = DEFAULT_MODEL

    # 只在复用判定之后应用默认模型，保留“用户未指定”的语义。
    tracks = split_info["outputs"]["subtitles"]
    # 按字幕优先的来源顺序执行；没有可用字幕时才进入音频转录。
    result = None if no_subtitles else _subtitle_transcript(
        explicit, sidecars, tracks, duration, notes, target)
    if result is None:
        remote_options = {}
        if asr_url is not None or asr_timeout is not None:
            remote_options = {"asr_url": asr_url, "asr_timeout": asr_timeout}
        result = _audio_transcript(video, split_info, model, backend, language, notes,
                                   **remote_options)
        if result["backend"] == "whisper-asr" and explicit_model is not None:
            note = "--model 仅适用于本地后端；远程服务使用其 ASR_MODEL 配置"
            log(f"[transcribe] {note}")
            result["source"]["notes"].append(note)

    # 将语言匹配结果和来源信息一并写入产物。
    mismatch = mark_target_language(result, target, requested=requested is not None)
    source = result["source"]
    if mismatch:
        origin = "请求的" if requested is not None else "系统区域设置指定的"
        log(f"[transcribe] 提示：转录语言（{source['language']}）与{origin}字幕语言"
            f"（{source['target_language']}）不同 — 本工具不执行翻译")

    manifest.write_json_atomic(out_dir / "transcript.json", result)
    outputs = {
        "transcript": str(out_dir / "transcript.json"),
        "backend": result["backend"], "device": result["device"],
        "model": result["model"],
        # 字幕来源不使用 Whisper 模型，model_size 应为 None；记录默认模型会误导用户无意义地重新转录。
        "model_size": model if source["kind"] == "whisper" and result["device"] != "remote" else None,
        "n_segments": len(result["segments"]), "n_words": len(result["words"]),
        # 详细原因存入 transcript.json；结果 JSON 只给结论，使调用方立即知道是否采用了字幕。
        "source_kind": source["kind"], "source_path": source["path"],
        # 输出实际语言、目标语言及是否不匹配；调用方无需自行实现 ko/kor 等语言代码等价规则。
        "language": source["language"],
        "target_language": source["target_language"],
        # 同时记录目标语言来自 --sub-lang 还是系统区域设置，避免将默认偏好误解为用户明确要求。
        "target_language_source": source["target_language_source"],
        "language_mismatch": mismatch,
    }
    manifest.mark_done(state, "transcribe", outputs)
    # 新转录会使各单元已对齐的 metadata.json 和 context.md 过期，因此将 frames 标为未完成。文件保留；复用及跳过分支已提前返回，不触发失效。
    manifest.invalidate_stage(state, "frames")
    manifest.save_state(out_dir, state)
    return {"stage": "transcribe", "skipped": False, "duration": duration, **outputs}


def _demand_met(prev: dict, explicit: Path | None) -> bool:
    """检查 --transcript 指定文件是否为已完成转录的实际来源；未指定则通过。只检查路径和大小指纹不足以覆盖“同一文件此前作为候选被拒绝，如今被明确要求采用”的情况。"""
    return explicit is None or (prev["source_kind"] == "explicit"
                                and prev["source_path"] == str(explicit))


def _reuse_transcript(prev: dict, duration: float, model: str | None,
                      requested: str | None, target: str | None) -> dict:
    """复用已有转录，仅在结果与明确请求不同时添加提示。model=None、requested=None 不应因默认模型或系统区域设置变化而要求重新转录。目标语言及不匹配状态仍按本次调用重新计算。

模型大小仅对 Whisper 转录有意义；字幕转录的 model_size 为 None。若用户对字幕来源指定 --model，应解释参数为何不生效，而非建议无效的 --force。"""
    result = {"stage": "transcribe", "skipped": True, "duration": duration, **prev}
    # 目标语言和不匹配状态按本次调用重算，不能输出 state.json 中旧请求的比较结果。transcript.json 保留生成当时的来源记录，不改写历史。
    result["target_language"] = target
    result["language_mismatch"] = bool(
        target and prev["language"] and not lang.matches(prev["language"], target))
    notes = []
    if model is not None:
        if prev["model_size"] not in (None, model):
            notes.append(f"已复用现有转录（模型={prev['model_size']}）— "
                         "如需使用其他模型重新转录，请指定 --force")
        elif prev["source_kind"] in SUBTITLE_KINDS:
            notes.append(f"本次分析的转录来自字幕（{prev['source_kind']}）— "
                         f"指定的 --model（{model}）仅在使用 Whisper 转录时生效")
        elif prev["backend"] == "whisper-asr":
            notes.append("远程转录使用服务端 ASR_MODEL，--model 不修改服务端模型")
    # 仅语言偏好变化不会强制重新转录；若候选文件变化，输入指纹已触发失效。走到此处说明仍选中同一文件，只需说明不匹配；未知语言不判为不匹配。
    if requested is not None and result["language_mismatch"]:
        notes.append(f"复用的转录语言为 '{prev['language']}'，而请求的字幕"
                     f"语言为 '{requested}' — 本工具不执行翻译。"
                     "如需重新选择字幕，请指定 --force")
    if notes:
        result["note"] = " / ".join(notes)
    return result


def _subtitle_sources(video: Path, transcript: Path | None, no_subtitles: bool,
                      target: str | None
                      ) -> tuple[Path | None, list[subtitles.Candidate], list[str]]:
    """确定是否查看显式字幕、外置候选及相关说明，此时不读取文件。即使阶段可能跳过，也需先计算输入指纹。

显式指定是不可回退的要求，候选列表是允许逐个回退的搜索，必须分别表示。内嵌轨由视频指纹覆盖，此阶段只需外置字幕；取得内嵌列表后再统一排序，复用这里的候选避免重复扫描。"""
    if no_subtitles:
        if transcript is not None:
            raise CliError(EXIT_INPUT, "conflicting-options",
                           "--transcript 与 --no-subtitles 不能同时使用",
                           hint="如需使用指定字幕，请移除 --no-subtitles")
        return None, [], ["已指定 --no-subtitles，未读取字幕"]
    if transcript is not None:
        path = transcript.resolve()
        if not path.is_file():
            raise CliError(EXIT_INPUT, "transcript-not-found",
                           f"--transcript 指定的字幕文件不存在：{path}",
                           hint="如需自动查找，请不带 --transcript 运行")
        return path, [], []
    sidecars = subtitles.rank(subtitles.sidecar_candidates(video), target)
    if not sidecars:
        return None, [], ["未在视频旁找到可用字幕文件"]
    return None, sidecars, []


def _fingerprint(explicit: Path | None,
                 sidecars: list[subtitles.Candidate]) -> Path | None:
    """字幕输入指纹针对显式文件，否则针对排名第一的外置字幕。内嵌轨已由视频指纹覆盖。即便首选被拒绝而采用次选，首选内容变化也可能改变选择结果，因此应触发重新转录。"""
    if explicit is not None:
        return explicit
    return sidecars[0].path if sidecars else None


def _subtitle_transcript(explicit: Path | None,
                         sidecars: list[subtitles.Candidate], tracks: list[dict],
                         duration: float, notes: list[str],
                         target: str | None) -> dict | None:
    """依次尝试显式字幕或统一排序的外置/内嵌候选；全部不可用时返回 None。原地追加 notes，让拒绝原因保留到最终 Whisper 或空转录结果中。"""
    if explicit is not None:
        # 明确指定文件时，不以自动候选的质量门槛拒绝，但仍记录质量说明。
        result, why = subtitles.result_from_file(explicit, duration, kind="explicit",
                                                 enforce_quality=False)
        if result is None:
            # 此处仅处理无法读取或没有对白的显式文件；必须停止，不能悄悄换用其他来源。
            raise CliError(EXIT_INPUT, "transcript-rejected",
                           f"无法使用 --transcript 指定的字幕：{' / '.join(why)}",
                           hint="请指定其他字幕文件；如需自动查找，"
                                "请不带 --transcript 运行；如需完全忽略字幕，"
                                "请使用 --no-subtitles",
                           details={"path": str(explicit), "notes": why})
        for note in why:
            if note.startswith(subtitles.WAIVED):
                log(f"[transcribe] 警告：{note}")
        _log_adopted(f"指定的字幕 '{explicit.name}'", result)
        return add_notes(result, notes)

    embedded, unusable = subtitles.embedded_candidates(tracks)
    notes.extend(unusable)
    ranked = subtitles.rank([*sidecars, *embedded], target)
    for cand in ranked:
        result, why = subtitles.result_from_file(cand.path, duration, kind=cand.kind)
        if result is None:
            # 拒绝后继续尝试下一候选，保留所有原因，以解释为何采用次优字幕或回退到 Whisper。
            notes.append(f"{cand.label}: {' / '.join(why)}")
            log(f"[transcribe] 已拒绝 {cand.label}：{' / '.join(why)}")
            continue
        if cand.kind == "embedded":
            # 轨编号及声明语言来自容器，只存在于 split 的记录中；补充到结果，才能追溯原始字幕轨。
            result["source"]["track"] = cand.track
            result["source"]["language"] = cand.language
        notes.extend(subtitles.choice_notes(cand, ranked, target))
        _log_adopted(cand.label, result)
        return add_notes(result, [*cand.notes, *notes])
    return None


def _log_adopted(label: str, result: dict) -> None:
    """记录采用的候选名称，明确混合来源中的实际选择。"""
    source = result["source"]
    log(f"[transcribe] 已采用 {label} 作为转录 "
        f"（{source['n_cues']} 条字幕，覆盖率 {source['coverage']:.0%}）")


def _audio_transcript(video: Path, split_info: dict, model: str, backend: str | None,
                      language: str | None, notes: list[str], *,
                      asr_url: str | None = None, asr_timeout: float | None = None) -> dict:
    """没有音轨时生成空转录，否则执行 Whisper。源视频由 STT 层解码，本地后端读取数组，远程后端上传临时 WAV。

这是流程唯一解码音频的位置，字幕可用时不会触发。不能传分离后的 video.mkv，因为它只含视频流。空结果也通过 stt.base 创建，保持统一格式。"""
    # split 即使没有音轨也必须写入 has_audio=False；通过格式检查后该字段必定存在，不用 .get 掩盖缺失。
    if not split_info["outputs"]["has_audio"]:
        log("[transcribe] 没有音频流 — 写入空转录")
        return empty_result([*notes, "没有音频流，无内容可转录"])
    # 只有确实需要语音识别时，缺少可选后端才返回退出码 4。此前积累的字幕拒绝原因尚未写入转录文件，必须随错误传回。
    resolved = stt.resolve_backend(backend, notes=notes)
    if (asr_url is not None or asr_timeout is not None) and resolved != "whisper-asr":
        raise CliError(EXIT_INPUT, "conflicting-options",
                       "--asr-url/--asr-timeout 需要 --stt-backend whisper-asr")
    remote_options = {}
    if resolved == "whisper-asr":
        remote_options = {"asr_url": asr_url, "asr_timeout": asr_timeout}
        log("[transcribe] 正在上传音频到配置的 Whisper ASR 服务，模型由服务端管理...")
    else:
        log(f"[transcribe] 正在使用 STT 后端={resolved}、模型={model} 转录...")
    result = stt.transcribe_audio(video, model_size=model,
                                  backend=backend, language=language, **remote_options)
    return add_notes(result, notes)


def _video_resource(state: dict, original: Path) -> Path:
    """优先读取分离的 video.mkv；文件已清理时警告并回退到同一视频流的源文件。前置阶段与格式检查已保证 outputs.video 字段存在，只需处理实际文件缺失。"""
    v = Path(state["stages"]["split"]["outputs"]["video"])
    if v.exists():
        return v
    log(f"[frames] 警告：分离的视频资源（{v}）不存在，直接使用源视频")
    return original


def run_frames(video: Path, out_dir: Path, ranges: list[str] | None = None,
               thresholds: dict | None = None) -> dict:
    """每个时间段创建独立分析单元，未指定则创建 full。阈值只参与判定，不进入信号缓存，因此修改阈值无需重新解码全片。"""
    state = manifest.load_state(out_dir)
    manifest.check_source(state, video)
    manifest.require_done(
        state, "transcribe",
        "需要先取得对白才能与画面对齐 — "
        + stage_hint("transcribe", video, out_dir))

    transcript = json.loads((out_dir / "transcript.json").read_text(encoding="utf-8"))
    video_src = _video_resource(state, video)
    duration = media.get_duration(video_src)
    units = runs.resolve(ranges, duration)

    made = []
    for rng in units:
        made.append(_run_unit(video, video_src, out_dir, rng, transcript,
                              duration, thresholds or {}))
    entries = runs.merge_index(out_dir, made)
    index = context.write_index(out_dir, video.name, duration, entries)

    manifest.mark_done(state, "frames", {"runs": [e["name"] for e in entries],
                                         "index": str(index)})
    manifest.save_state(out_dir, state)
    return {"stage": "frames", "skipped": False, "index": str(index),
            "runs": made}


def _run_unit(video: Path, video_src: Path, out_dir: Path, rng, transcript: dict,
              duration: float, thresholds: dict) -> dict:
    unit = runs.reset_unit(runs.unit_dir(out_dir, rng))  # 确定性重算，保留按需提取记录。
    win = runs.window(rng, duration)
    log(f"[frames] 开始分析单元 '{runs.name(rng)}'（{runs.label(rng)}）")

    frame_params = dict(thresholds)
    video_type = frame_params.pop("video_type", None)
    build = frames_mod.build_frames(video_src, unit, cache_dir=out_dir, window=win,
                                    **frame_params)
    if video_type is not None:
        build["params"]["video_type"] = video_type
    screens = align.attach_dialogue(build["records"], transcript["segments"],
                                    build["duration"], build["events"], win)
    manifest.write_json_atomic(unit / "frames.json", {
        "records": build["records"], "events": build["events"],
        "params": build["params"]})
    metadata = manifest.build_metadata(video, transcript, build, screens)
    _merge_requested(unit, metadata)
    manifest.save_metadata(unit, metadata)
    context.write(unit, metadata, f"{video.name} — {runs.label(rng)}")
    html = _refresh_report(unit)

    n_acc = len(metadata["frames"])
    return {"name": runs.name(rng), "range": list(rng) if rng else None,
            "dir": str(unit), "n_screens": len(screens), "n_frames": n_acc,
            "n_rejected": len(metadata["rejected"]), **html}


def _refresh_report(unit: Path) -> dict:
    try:
        result = report.export_report(unit, unit / "report.html", force=True)
        return {"report": result["path"]}
    except (OSError, ValueError, KeyError, TypeError) as exc:
        log(f"[report] HTML 生成失败，解析材料已保留：{exc}")
        return {"report_error": str(exc)}


def _requests_path(out_dir: Path) -> Path:
    return out_dir / runs.REQUESTED / "requests.json"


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
    manifest.write_json_atomic(p, requests)
    metadata["requested"] = requests


def resolve_run(out_dir: Path, name: str | None) -> Path:
    """解析目标分析单元；只有一个时自动选择。"""
    entries = runs.load_index(out_dir)
    if not entries:
        raise CliError(EXIT_INPUT, "no-runs",
                       "没有分析单元 — 请先运行 frames",
                       hint="analysis-video frames <video>")
    names = [e["name"] for e in entries]
    if name is None:
        if len(names) > 1:
            raise CliError(EXIT_INPUT, "run-ambiguous",
                           f"存在多个分析单元 — 请通过 --run 选择：{names}")
        name = names[0]
    if name not in names:
        raise CliError(EXIT_INPUT, "run-not-found",
                       f"分析单元 '{name}' 不存在 — 可用单元：{names}")
    return out_dir / "runs" / name


def run_frame_at(video: Path, out_dir: Path, at: float, reason: str,
                 run_name: str | None = None) -> dict:
    from .detect import adaptive

    state = manifest.load_state(out_dir)
    manifest.check_source(state, video)
    frames_hint = stage_hint("frames", video, out_dir)
    manifest.require_done(state, "frames", frames_hint)
    unit = resolve_run(out_dir, run_name)
    metadata = manifest.load_metadata(unit, frames_hint)
    duration = metadata["source"]["duration"]
    if not (0.0 <= at <= duration):
        raise CliError(EXIT_INPUT, "time-out-of-range",
                       f"--at {at}：超出视频范围（0~{duration} 秒）")
    # build_metadata 始终写入 window，以区分空区间和未分析区间；格式检查后可直接读取。
    lo, hi = metadata["window"]
    if not (lo <= at <= hi):
        raise CliError(EXIT_INPUT, "time-out-of-window",
                       f"--at {at}：超出此分析单元的范围（{lo}~{hi} 秒）",
                       hint="请通过 --run 选择其他单元，或先分析该时间段")

    out_dir = unit          # 后续所有产物均写入当前分析单元。
    req_dir = out_dir / runs.REQUESTED
    req_dir.mkdir(parents=True, exist_ok=True)
    requests = json.loads(_requests_path(out_dir).read_text(encoding="utf-8")) \
        if _requests_path(out_dir).exists() else []

    # 相同（at、reason）请求直接返回已有记录，不重复提取，保证超时重试幂等。
    existing = next((e for e in requests if e["at"] == at and e["reason"] == reason), None)
    if existing is not None and (out_dir / existing["image"]).exists():
        return {**existing, "skipped": True, **_refresh_report(out_dir)}

    # 按需提取也应用稳定性和质量检查，但明确请求只警告、不拒绝。
    video_src = _video_resource(state, video)
    stable = adaptive.pick_stable_time(video_src, at, duration, offset=0.3)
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
    manifest.write_json_atomic(_requests_path(out_dir), requests)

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


def cmd_transcribe(args) -> int:
    video, out_dir = resolve_target(args)
    run_split(video, out_dir)  # 幂等执行：阶段未完成时才运行。
    r = run_transcribe(video, out_dir, args.model, args.stt_backend, args.language,
                       force=args.force, transcript=args.transcript,
                       no_subtitles=args.no_subtitles, sub_lang=args.sub_lang,
                       asr_url=args.asr_url, asr_timeout=args.asr_timeout)
    emit({"ok": True, "out_dir": str(out_dir), **r,
          "next": next_step(video, out_dir)})
    return EXIT_OK


def cmd_frames(args) -> int:
    video, out_dir = resolve_target(args)
    r = run_frames(video, out_dir, args.range, _thresholds(args))
    emit({"ok": True, "out_dir": str(out_dir), **r,
          "next": next_step(video, out_dir)})
    return EXIT_OK


def cmd_frame(args) -> int:
    video, out_dir = resolve_target(args)
    entry = run_frame_at(video, out_dir, args.at, args.reason, args.run)
    # 结果 JSON 仅含摘要，完整对白位于 metadata.json 的 requested[]，避免 stdout 膨胀。
    summary = {k: entry[k]
               for k in ("at", "time", "reason", "image", "yavg", "interval", "cost")}
    summary["n_dialogue"] = len(entry["dialogue"])
    for key in ("said_at", "warning", "skipped", "report", "report_error"):
        if entry.get(key):
            summary[key] = entry[key]
    emit({"ok": True, "out_dir": str(out_dir), "stage": "frame", **summary,
          "detail": "完整对白请读取 metadata.json 中的 requested[]",
          "next": next_step(video, out_dir)})
    return EXIT_OK


def cmd_analyze(args) -> int:
    video, out_dir = resolve_target(args)
    stages = [run_split(video, out_dir)]
    if args.until == "split":
        emit({"ok": True, "out_dir": str(out_dir), "stages": stages,
              "next": next_step(video, out_dir)})
        return EXIT_OK

    stages.append(run_transcribe(video, out_dir, args.model, args.stt_backend,
                                 args.language, transcript=args.transcript,
                                 no_subtitles=args.no_subtitles,
                                 sub_lang=args.sub_lang, asr_url=args.asr_url,
                                 asr_timeout=args.asr_timeout))
    if args.until == "transcribe":
        emit({"ok": True, "out_dir": str(out_dir), "stages": stages,
              "next": next_step(video, out_dir)})
        return EXIT_OK

    stages.append(run_frames(video, out_dir, args.range, _thresholds(args)))
    emit({"ok": True, "out_dir": str(out_dir), "stages": stages,
          "index": str(out_dir / "context.md"), "next": next_step(video, out_dir)})
    return EXIT_OK


def cmd_report(args) -> int:
    video, out_dir = resolve_target(args)
    manifest.check_source(manifest.load_state(out_dir), video)
    unit = resolve_run(out_dir, args.run)
    try:
        result = report.export_report(
            unit, args.output or unit / "report.html", video=video,
            embed_video=args.embed_video, title=args.title,
            force=args.force or args.output is None)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise CliError(EXIT_INPUT, "report-failed", str(exc)) from exc
    emit({**result, "stage": "report", "next": next_step(video, out_dir)})
    return EXIT_OK


def cmd_status(args) -> int:
    video, out_dir = resolve_target(args)
    state = manifest.load_state(out_dir)
    units = []
    for entry in runs.load_index(out_dir):
        unit = out_dir / "runs" / entry["name"]
        units.append({**entry, "context": str(unit / "context.md"),
                      "report": str(unit / "report.html"),
                      "review": review.status(out_dir, entry["name"], unit / "context.md")})
    emit({"ok": True, "out_dir": str(out_dir), "source": state.get("source"),
          "stages": state["stages"], "runs": units,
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
    unit = resolve_run(out_dir, args.run)
    run_name = unit.name
    ctx = unit / "context.md"
    # 按文件是否存在判断，而非阶段完成标志。transcribe --force 会让 frames 失效但保留旧 context.md；此时仍应能查询并报告过期状态。
    if not ctx.exists():
        raise CliError(errors.EXIT_ORDER, "context-missing",
                       f"分析单元 '{run_name}' 中没有 context.md",
                       hint=stage_hint("frames", video, out_dir))

    if args.write is None:
        st = review.status(out_dir, run_name, ctx)
        emit({"ok": True, "out_dir": str(out_dir), "stage": "review", **st,
              "next": next_step(video, out_dir)})
        return EXIT_OK

    body = _read_stdin_body()
    path = review.review_path(out_dir, run_name)
    previous = path.read_text(encoding="utf-8") if path.exists() else None
    prev_meta = review.parse_header(previous) if previous else None
    now_sha = review.sha256_of(ctx)
    action = review.decide(previous if prev_meta else None, body,
                           prev_meta["context_sha256"] if prev_meta else None,
                           now_sha, args.force)
    if action == "conflict":
        raise CliError(EXIT_INPUT, "review-exists",
                       f"分析单元 '{run_name}' 已有有效报告",
                       hint="如需覆盖，请添加 --force",
                       details={"path": str(path), "at": prev_meta["at"]})
    if action == "unchanged":
        result = {"action": "unchanged", "path": str(path)}
    else:
        header = review.render_header(
            run=run_name, unit_rel=unit.relative_to(out_dir).as_posix(),
            context_rel=ctx.relative_to(out_dir).as_posix(), context_sha=now_sha,
            video_name=video.name, version=__version__, at=review.now_iso())
        path.parent.mkdir(parents=True, exist_ok=True)
        manifest.write_text_atomic(path, review.compose(body, header))
        result = {"action": {"create": "created", "refresh": "refreshed",
                             "update": "updated"}[action], "path": str(path)}
    if args.export_dir is not None:
        result["export"] = _export_review(path, manifest.absolute(args.export_dir),
                                          video, run_name)
    emit({"ok": True, "out_dir": str(out_dir), "stage": "review", "run": run_name,
          **result, "next": next_step(video, out_dir)})
    return EXIT_OK


def _export_review(src: Path, dest_dir: Path, video: Path, run: str) -> dict:
    """先保存正式报告，再向指定目录导出副本。正式位置保持稳定，避免续接时找不到已完成工作。副本文件名包含视频名和分析单元名，防止冲突。副本不登记进状态，以免用户移动或删除后留下失效引用。"""
    if dest_dir.exists() and not dest_dir.is_dir():
        raise CliError(EXIT_INPUT, "export-not-a-directory",
                       f"{dest_dir} 不是目录")
    dest_dir.mkdir(parents=True, exist_ok=True)
    dst = dest_dir / f"{video.name}.{run}.review.md"
    manifest.write_text_atomic(dst, src.read_text(encoding="utf-8"))
    return {"path": str(dst)}


def cmd_clean(args) -> int:
    video, out_dir = resolve_target(args)
    manifest.load_state(out_dir)  # 先验证格式，避免清理不属于本工具的目录。
    if args.level is None:
        # 仅报告时也返回统一的 next 结构。清理不是分析阶段，next 仍描述该视频接下来需要完成的分析操作。
        emit({"ok": True, "out_dir": str(out_dir), "stage": "clean",
              **clean_mod.survey(out_dir),
              "hint": "如需删除，请通过 --level 选择范围（各级累加）。"
                      "任何级别都不会删除已有用户文档、report.html、transcript.json 或 read/",
              "next": next_step(video, out_dir)})
        return EXIT_OK
    r = clean_mod.clean(out_dir, args.level)
    log(f"[clean] 已释放 {r['freed_mb']}MB（{len(r['removed'])} 个路径）")
    emit({"ok": True, "out_dir": str(out_dir), "stage": "clean", **r,
          "next": next_step(video, out_dir)})
    return EXIT_OK


# doctor 区分必要模块和可选能力；必要模块缺失意味着无法运行，返回 4。可选依赖缺失只表示相应能力未启用。
REQUIRED_MODULES = {"pyav": "av", "scenedetect": "scenedetect", "opencv": "cv2",
                    "scikit-image": "skimage", "pillow": "PIL", "numpy": "numpy"}
OPTIONAL_MODULES = {"mlx-whisper": "mlx_whisper", "faster-whisper": "faster_whisper",
                    "matplotlib": "matplotlib"}


def _stt_capability() -> dict:
    """报告语音识别能力：是否安装、所用后端及模型权重缓存状态。"""
    # 已安装后端及自动选择均交给 stt，不能自行取 installed[0] 复制选择规则。
    installed = list(stt.installed_backends())
    resolved = stt.preferred_backend()
    cap = {
        "available": resolved is not None,
        "installed_backends": installed,
        "resolved_backend": resolved,
        "cuda_available": stt.cuda_available(),
        # 同时说明缺少能力会影响哪些任务，避免调用方因没有语音后端而放弃可用字幕的分析。
        "needed_for": "没有任何字幕的视频对白 — 存在字幕时不使用此功能",
        "install": stt.INSTALL_COMMAND,
    }
    if resolved is not None:
        # 检查模型缓存以判断当前能否直接转录；无缓存时首次运行需下载 tiny 约 74MB 至 large 约 3.1GB。doctor 不接收参数，因此检查与默认 analyze 相同的默认模型。
        cap.update(stt.model_status(resolved, DEFAULT_MODEL))
    from .stt import backend_asr
    remote = {"configured": False, "reachable": None,
              "note": "仅检查配置，不联网；需显式选择 whisper-asr，auto 只选择本地后端"}
    try:
        endpoint, timeout = backend_asr.configuration()
        remote.update(configured=True, endpoint=endpoint, timeout=timeout)
    except CliError as exc:
        remote["error"] = exc.kind
    cap["remote"] = remote
    if os.environ.get("ANALYSIS_VIDEO_STT") == "whisper-asr":
        cap.update(available=remote["configured"], resolved_backend="whisper-asr",
                   model="server-configured", repo=None, cached=None, cache_dir=None)
    return cap


def cmd_doctor(args) -> int:
    """环境诊断报告能力列表。仅缺少必要模块时在此返回退出码 4；缺少可选语音后端时不报环境故障，直到无可用字幕、实际进入语音识别才由 resolve_backend 报错。"""
    import platform as plat

    required = {name: find_spec(mod) is not None
                for name, mod in REQUIRED_MODULES.items()}
    optional = {name: find_spec(mod) is not None
                for name, mod in OPTIONAL_MODULES.items()}
    missing = [name for name, ok in required.items() if not ok]

    result = {"ok": not missing,
              "version": __version__,
              "python": sys.version.split()[0],
              "platform": {"os": sys.platform, "machine": plat.machine()},
              "modules": {"required": required, "optional": optional},
              "capabilities": {
                  "speech-recognition": _stt_capability(),
                  # matplotlib 仅供 debug-report，延迟导入；缺失时同样返回退出码 4，并按可选能力结构报告。
                  "debug-report": {"available": optional["matplotlib"],
                                   "needed_for": "debug-report 图表 PNG",
                                   "install": f"pip install '{requirement('viz')}'"},
              }}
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


def cmd_debug_report(args) -> int:
    video, out_dir = resolve_target(args)
    state = manifest.load_state(out_dir)
    manifest.require_done(state, "frames", stage_hint("frames", video, out_dir))
    unit = resolve_run(out_dir, args.run)
    from . import debug_viz
    png = debug_viz.render(out_dir, args.label or f"{video.name} — {unit.name}", unit)
    emit({"ok": True, "out_dir": str(out_dir), "run": unit.name, "png": str(png)})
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
                    help="输出目录（默认：<video>.analysis/）。"
                         "指定分析目录时不能同时使用此参数")


def _add_stt_options(sp: argparse.ArgumentParser) -> None:
    # 解析器不填充 --model 默认值，None 表示未明确请求；在复用判定后才应用默认模型。帮助文本中的默认值从常量注入。
    sp.add_argument("--model", choices=MODEL_SIZES, default=None,
                    help=f"Whisper 模型大小（默认：{DEFAULT_MODEL}）")
    sp.add_argument("--stt-backend", choices=["auto", *stt.BACKENDS],
                    default=None, help="STT 后端（默认：按平台自动选择）")
    sp.add_argument("--asr-url", default=None,
                    help="whisper-asr-webservice 地址（或 ANALYSIS_VIDEO_ASR_URL），自动补 /asr")
    sp.add_argument("--asr-timeout", type=_positive_finite, default=None,
                    help="远程请求超时秒数（或 ANALYSIS_VIDEO_ASR_TIMEOUT，默认 1800）")
    sp.add_argument("--language", metavar="CODE", default=None,
                    help="Whisper 识别音频时的语言提示（默认：自动检测）。"
                         "字幕选择使用 --sub-lang，不使用此值")


def _add_subtitle_options(sp: argparse.ArgumentParser) -> None:
    """三个字幕来源选项决定是否运行 Whisper 以及改读什么来源，应与语音后端设置分开；忽略字幕后，--model 和 --stt-backend 才直接决定音频转录行为。"""
    sp.add_argument("--transcript", type=Path, default=None, metavar="PATH",
                    help="使用此字幕文件作为转录（.srt/.vtt/.smi）。由于是明确指定，"
                         "即使是强制字幕或自动生成字幕也会采用，仅记录相关原因。"
                         "若文件无法读取，则报错停止，不会切换到其他来源")
    sp.add_argument("--sub-lang", metavar="CODE", default=None,
                    help="字幕语言代码（默认：系统区域设置；未设置时不限语言）。"
                         "仅用于对外置字幕和内嵌字幕轨排序 — "
                         "Whisper 的语音语言提示使用 --language")
    sp.add_argument("--no-subtitles", action="store_true",
                    help="完全忽略字幕，直接转录音频"
                         "（例如视频附带自动生成的字幕）")


# 三种信号阈值名称与 GUI 时间线保持一致，便于看图后在 CLI 中调整。
THRESHOLDS = [
    ("anchor-threshold", "anchor_threshold", frames_mod.DEFAULT_ANCHOR_THRESHOLD,
     "anchor diff（与锚帧的差异）— 超过阈值即判定为事件，用于捕捉板书逐步累积等渐变"),
    ("rate-threshold", "rate_threshold", frames_mod.DEFAULT_RATE_THRESHOLD,
     "瞬时变化率（相对上一帧）— 用于判定稳定；超过此值 8 倍的突变也判定为事件"),
    ("cut-area-threshold", "cut_area_threshold", frames_mod.DEFAULT_CUT_AREA_THRESHOLD,
     "切换面积（显著变化像素的比例）— 超过阈值即判定为事件，按面积计算，不被全图均值稀释"),
]


def _positive_finite(value: str) -> float:
    number = float(value)
    if not math.isfinite(number) or number <= 0:
        raise argparse.ArgumentTypeError("必须是正的有限数值")
    return number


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


def _add_thresholds(sp: argparse.ArgumentParser) -> None:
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
                    help=f"context.md 引用的阅读副本长边"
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
    return presets.resolve(args.video_type, out)


def _add_range(sp: argparse.ArgumentParser) -> None:
    sp.add_argument("--range", action="append", metavar="开始-结束", default=None,
                    help="要分析的时间段（秒）。多次指定会生成多个独立分析单元。"
                         "允许重叠。例如：--range 120-300 --range 900-1200")


def build_parser() -> argparse.ArgumentParser:
    p = _Parser(
        prog="analysis-video",
        description="幻灯片类教学视频 → AI 可读上下文（帧+对白+元数据）")
    p.add_argument("--version", action="version", version=__version__)
    sub = p.add_subparsers(dest="command", required=True)

    sp = sub.add_parser("analyze", help="完整流程：split→transcribe→frames")
    _add_video(sp)
    _add_subtitle_options(sp)
    _add_stt_options(sp)
    _add_range(sp)
    _add_thresholds(sp)
    sp.add_argument("--until", choices=["split", "transcribe", "frames"], default="frames",
                    help="执行到此阶段为止（默认：frames，生成 context.md 和 report.html）")
    sp.set_defaults(func=cmd_analyze)

    sp = sub.add_parser("split", help="分离音视频资源")
    _add_video(sp)
    sp.set_defaults(func=cmd_split)

    sp = sub.add_parser("transcribe", help="转录（优先字幕，回退到 Whisper；需先完成 split）")
    _add_video(sp)
    _add_subtitle_options(sp)
    _add_stt_options(sp)
    sp.add_argument("--force", action="store_true",
                    help="忽略已有转录并重新转录（用于更换模型）。"
                         "字幕文件发生变化时，无需此参数也会自动重新转录")
    sp.set_defaults(func=cmd_transcribe)

    sp = sub.add_parser("frames", help="检测并提取帧（需先完成 transcribe）")
    _add_video(sp)
    _add_range(sp)
    _add_thresholds(sp)
    sp.set_defaults(func=cmd_frames)

    sp = sub.add_parser("frame", help="按需提取单帧（在 frames 之后）")
    _add_video(sp)
    sp.add_argument("--at", type=float, required=True, help="提取时间（秒）")
    sp.add_argument("--reason", required=True, help="提取原因（必须记录来源依据）")
    sp.add_argument("--run", default=None,
                    help="分析单元名称（存在多个单元时必填）")
    sp.set_defaults(func=cmd_frame)

    sp = sub.add_parser("report", help="从已有解析材料生成 HTML，无需重新解析")
    _add_video(sp)
    sp.add_argument("--run", default=None, help="分析单元名称（多个单元时必填）")
    sp.add_argument("-o", "--output", type=Path, help="另存为 HTML，默认刷新 run 内的 report.html")
    sp.add_argument("--embed-video", action="store_true", help="将原视频一并内嵌")
    sp.add_argument("--title", help="页面标题")
    sp.add_argument("--force", action="store_true", help="覆盖 --output 指定的已有文件")
    sp.set_defaults(func=cmd_report)

    sp = sub.add_parser("review", help="保存或查询分析报告（在 frames 之后）")
    _add_video(sp)
    sp.add_argument("--run", default=None,
                    help="分析单元名称（存在多个单元时必填）")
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
                    help="删除范围（各级累加）；省略时仅报告内容和大小")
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

    sp = sub.add_parser("debug-report", help="生成调试图表（需要 [viz] 可选依赖）")
    _add_video(sp)
    sp.add_argument("--label", default=None,
                    help="图表标题（默认：<video> — <分析单元>）")
    sp.add_argument("--run", default=None, help="分析单元名称（存在多个单元时必填）")
    sp.set_defaults(func=cmd_debug_report)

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
