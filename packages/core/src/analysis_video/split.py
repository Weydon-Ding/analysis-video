"""拆分源视频为分析资源：video.mkv 为无声视频流复制；subs/track{n}.srt 为容器内文本字幕候选。视频仅重封装，不重新编码。

只分离视频流和文字字幕，不提取或识别音频。

在 split 枚举所有字幕资源并记录原因，转录阶段统一决定采纳或拒绝，便于事后解释回退。字幕时间只用于对白，不作为视觉检测事件，避免文字选点干扰画面变化标准。"""
from pathlib import Path
from typing import NamedTuple

import av
from av.codec.codec import UnknownCodecError

# 字幕标记与实体清理由 stt.subtitles 统一负责，保证内置和旁挂字幕规则一致。依赖单向 split → subtitles，不产生循环。
from . import cache
from .subtitles import clean_text, strip_ass_drawing

# 字幕路径为 out_dir/subs/track{流索引}.srt，使用容器流索引而非枚举序号，与 source.track 一致，便于追溯。
SUBS_DIRNAME = "subs"
SUBS_FORMAT = "srt"

# 使用 libavformat AV_DISPOSITION_* 位掩码，兼容 PyAV 的整数和 IntFlag 表示。
DISP_DEFAULT = 0x0001
DISP_FORCED = 0x0040
DISP_HEARING_IMPAIRED = 0x0080

# 无法获知结束时间的字幕使用有限默认长度，不延伸到下一句，以免长静音被计入覆盖率、误采纳不完整字幕。
FALLBACK_CUE_SECONDS = 2.0


class SplitResult(NamedTuple):
    """split 的资源清单。has_audio 是原视频是否有音轨的布尔事实，不再用提取文件路径表达存在性。改名可使依赖旧 audio 字段的调用明确失败，而非静默改变语义。"""
    has_audio: bool
    video: Path
    subtitles: list[dict]


def split_media(video_path: Path, out_dir: Path) -> SplitResult:
    """无音轨的视频是正常情况，返回 has_audio=False，由转录继续处理字幕或空结果。subtitles 始终为列表，无字幕时为空，不用 None 混淆未检查与不存在。"""
    out_dir.mkdir(parents=True, exist_ok=True)
    video_only_path = cache.write_path(out_dir, cache.VIDEO)
    if video_only_path.exists() and video_only_path.samefile(video_path):
        raise ValueError("源视频不能与分离视频缓存是同一文件")
    with av.open(str(video_path)) as probe:
        has_audio = len(probe.streams.audio) > 0
    _copy_video(video_path, video_only_path)
    subtitles = extract_subtitles(video_path, out_dir)
    return SplitResult(has_audio, video_only_path, subtitles)


def _matching_stream(out, in_stream):
    """创建与源视频相同编码及分辨率的输出流。

优先模板 API，避免编码器重写 SPS/PPS 损坏 H.264。AV1 等解码器名不同导致模板失败时使用回退，但必须传 rate；否则 PyAV 默认 24fps 会把 30fps 视频时间轴误放大 1.25 倍。"""
    try:
        return out.add_stream_from_template(in_stream)
    except UnknownCodecError:
        cc_in = in_stream.codec_context
        enc_name = av.Codec(cc_in.codec.canonical_name, "w").name
        out_stream = out.add_stream(enc_name, rate=in_stream.average_rate)
        out_stream.time_base = in_stream.time_base
        cc_out = out_stream.codec_context
        cc_out.width = cc_in.width
        cc_out.height = cc_in.height
        if cc_in.format is not None:
            cc_out.format = cc_in.format
        if cc_in.extradata:
            cc_out.extradata = cc_in.extradata
        return out_stream


def _copy_video(src: Path, dst: Path) -> None:
    with av.open(str(src)) as inp, av.open(str(dst), "w") as out:
        in_stream = inp.streams.video[0]
        out_stream = _matching_stream(out, in_stream)
        for pkt in inp.demux(in_stream):
            # 仅过滤末尾空 flush 包，不能仅因 dts=None 丢包，否则可能丢失 B 帧视频的首个关键帧及开头内容。
            if pkt.size == 0:
                continue
            pkt.stream = out_stream
            out.mux(pkt)


# 内置字幕轨。

def extract_subtitles(video_path: Path, out_dir: Path) -> list[dict]:
    """枚举所有字幕轨，仅提取可用轨道。

每项含 track 容器流索引、codec、language（und 归一为 None）、title、default、forced、hearing_impaired、path（SRT 绝对路径或 None）、format、n_cues、skipped（中文原因或 None）、notes（中文提取备注）及 timeline_start（容器起点秒数，供播放器对齐）。

布尔标记表示容器声明的事实，notes 记录提取事件；不能用重复文字代替事实字段。未提取轨道也必须保留原因，便于解释为何跳过字幕。所有值须可 JSON 序列化。"""
    with av.open(str(video_path)) as probe:
        entries = [_describe_track(s) for s in probe.streams.subtitles]
        for entry in entries:
            entry["timeline_start"] = (probe.start_time or 0) / av.time_base
    for entry in entries:
        if entry["skipped"] is None:
            _extract_track(video_path, out_dir, entry)
    return entries


def _describe_track(stream, *, allow_forced: bool = False) -> dict:
    """解码前按元数据描述轨道并筛选。

按 FFmpeg 的 text_sub 属性识别文本字幕，不硬编码编解码器列表；位图字幕需要 OCR，不在本工具范围。forced 默认拒绝作为完整转录，播放器可用 allow_forced 保留；SDH 只标记，不丢弃。"""
    disposition = int(stream.disposition or 0)
    meta = dict(stream.metadata or {})
    language = meta.get("language") or None
    if language in ("und", "unknown"):
        # und 表示语言未知，转为 None，不能当作一种语言。
        language = None

    entry = {
        "track": stream.index,
        "codec": _codec_name(stream),
        "language": language,
        "title": meta.get("title") or None,
        "default": bool(disposition & DISP_DEFAULT),
        "forced": bool(disposition & DISP_FORCED),
        "hearing_impaired": bool(disposition & DISP_HEARING_IMPAIRED),
        "path": None,
        "format": None,
        "n_cues": 0,
        "skipped": None,
        "notes": [],
    }

    is_text = _is_text_subtitle(stream)
    if is_text is None:
        entry["skipped"] = (f"无法判断编解码器 '{entry['codec']}'"
                            "（当前环境的 FFmpeg 不包含对应解码器）")
    elif not is_text:
        entry["skipped"] = f"位图字幕（{entry['codec']}）— 属于图片，无法直接作为转录"
    elif entry["forced"] and not allow_forced:
        entry["skipped"] = "强制字幕（forced）— 仅包含部分时间段的对白"
    return entry


def _codec_name(stream) -> str:
    try:
        return stream.codec_context.name
    except Exception:
        return "unknown"


def _is_text_subtitle(stream) -> bool | None:
    """判断是否文本字幕；无法判断返回 None，与明确为位图的 False 区分。"""
    try:
        return bool(stream.codec_context.codec.text_sub)
    except Exception:
        # 解码器缺失或 PyAV 版本差异时，保留未知状态。
        return None


def _extract_track(video_path: Path, out_dir: Path, entry: dict) -> None:
    """将一个文本字幕轨解码并统一写入 out_dir/subs/track{n}.srt，原地更新 entry。

不直接复制原字幕流，因为 mov_text、ASS 等不能统一写入 SRT。FFmpeg 文本字幕解码统一得到 ASS rect，转换成纯对白后可与旁挂文件共用解析器。样式会丢弃，保留所需文本。"""
    cues, notes = _decode_cues(video_path, entry["track"])
    entry["notes"].extend(notes)
    if not cues:
        entry["skipped"] = "未能读取任何字幕条目"
        return
    subs_dir = out_dir / SUBS_DIRNAME
    subs_dir.mkdir(parents=True, exist_ok=True)
    path = subs_dir / f"track{entry['track']}.{SUBS_FORMAT}"
    path.write_text(_to_srt(cues), encoding="utf-8")
    entry["path"] = str(path)
    entry["format"] = SUBS_FORMAT
    entry["n_cues"] = len(cues)


def _decode_cues(video_path: Path, track: int) -> tuple[list[dict], list[str]]:
    """解码一条轨道，返回字幕句与备注。每条轨道重新打开容器，避免上一轨 demux 后停在 EOF。必须读取包的时间戳；container.decode 返回的字幕 rect 不含时间。"""
    cues: list[dict] = []
    notes: list[str] = []
    n_undecodable = 0
    with av.open(str(video_path)) as container:
        # 按容器流索引而非列表位置查找，避免读取错误轨道。
        stream = next(s for s in container.streams.subtitles if s.index == track)
        for pkt in container.demux(stream):
            # 空 flush 包和无时间戳包不能构成字幕句。
            if pkt.size == 0 or pkt.pts is None or pkt.time_base is None:
                continue
            try:
                rects = pkt.decode()
            except Exception:
                # 单个包损坏不丢弃整条轨道；继续读取并记录丢失数量。
                n_undecodable += 1
                continue
            text = "\n".join(t for t in (_rect_text(r) for r in rects) if t)
            if not text:
                # 空白清屏包或纯绘图 rect 不属于对白。
                continue
            start = float(pkt.pts * pkt.time_base)
            span = float(pkt.duration * pkt.time_base) if pkt.duration else 0.0
            cues.append({"start": max(start, 0.0),
                         "end": start + span if span > 0 else None,
                         "text": text})
    if n_undecodable:
        notes.append(f"已跳过 {n_undecodable} 个无法解码的数据包")
    return _close_open_cues(cues), notes


def _close_open_cues(cues: list[dict]) -> list[dict]:
    """按开始时间排序并补齐缺失结束时间，不信任解复用顺序。"""
    cues.sort(key=lambda c: c["start"])
    for i, cue in enumerate(cues):
        if cue["end"] is not None:
            continue
        limit = cue["start"] + FALLBACK_CUE_SECONDS
        nxt = cues[i + 1]["start"] if i + 1 < len(cues) else None
        cue["end"] = min(limit, nxt) if nxt is not None else limit
    return cues


def _rect_text(rect) -> str:
    """从字幕 rect 获取对白，无对白则返回空字符串。

优先读取 ass 的 Text 字段，绘图模式过滤必须在 PyAV 删除覆盖标记前进行。
仅有 dialogue 时沿用其文本。保留普通代码花括号，写 SRT 时不解码实体。"""
    dialogue = getattr(rect, "dialogue", None)
    if dialogue is None:
        return ""  # 防御性处理意外的位图 rect。
    s = dialogue.decode("utf-8", "replace") if isinstance(dialogue, bytes) else str(dialogue)
    ass = getattr(rect, "ass", None)
    if ass is not None:
        raw = ass.decode("utf-8", "replace") if isinstance(ass, bytes) else str(ass)
        # FFmpeg's rect format: ReadOrder,Layer,Style,Name,MarginL,MarginR,MarginV,Effect,Text.
        fields = raw.split(",", 8)
        if len(fields) == 9:
            s = fields[-1]
    s = strip_ass_drawing(s)
    # 原始 ASS 中的硬换行、软换行与固定宽度空格统一转换。
    s = s.replace("\\N", "\n").replace("\\n", "\n").replace("\\h", " ")
    # 此处不解码 HTML 实体：生成的 SRT 之后会再次经 clean_text 读取，重复 unescape 可能把字面标签变成真正标签并删除。实体只在读取端解码一次。
    return "\n".join(t for t in (clean_text(line, unescape=False)
                                 for line in s.splitlines()) if t)


def _to_srt(cues: list[dict]) -> str:
    blocks = [f"{i}\n{_srt_time(c['start'])} --> {_srt_time(c['end'])}\n{c['text']}\n"
              for i, c in enumerate(cues, start=1)]
    return "\n".join(blocks)


def _srt_time(t: float) -> str:
    ms = max(int(round(t * 1000)), 0)
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"
