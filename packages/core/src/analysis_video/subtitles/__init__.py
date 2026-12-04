"""读取 SRT/VTT/SMI 并验证其是否可作为转录。没有可用字幕时由调用方跳过对白。

文件存在不代表可用：滚动累积文本可能是自动字幕，覆盖率过低可能是 forced，时间超出视频可能来自其他文件。字幕只提供对白，不生成画面检测事件。ASS/SSA 旁挂文件需独立解析器，未在此支持。

Candidate、收集及 rank 统一排列旁挂和内置候选；result_from_file 共用于显式文件、旁挂文件和 split 提取轨道。这里只返回采纳判定，是否回退由调用方决定。轨道选择策略集中在字幕层，split 只枚举资源；结果模式由 subtitles.base 统一组装。"""
import codecs
import html
import re
from dataclasses import dataclass
from pathlib import Path

from . import lang
from .base import build_result, build_source

# 字幕质量阈值：低于此内容量时可能只是广告说明或标题。
MIN_CUES = 5
# 字幕时间覆盖率下限。正常讲解通常超过 0.5，forced 往往只有几个百分点；阈值留有余量，避免误拒长静音的实操视频。
MIN_COVERAGE = 0.30
# 滚动累积字幕的相邻句比例上限。自动字幕往往接近 1，人工字幕只偶尔出现重复或副歌。
MAX_ROLLUP = 0.30

# 用户显式选定低质量字幕时的备注前缀：检查仍执行，只将拒绝降为报告，原因保留在 source.notes。
WAIVED = "使用明确指定的字幕 — 自动查找时会被拒绝的原因："
# 字幕末尾超出视频时长倍数及绝对余量时，视为可能不匹配。两种余量兼顾长短视频与轻微剪辑差异。
SPAN_OVERHANG = 1.10
SPAN_SLACK = 5.0
# SMI 无显式结束时间，使用下一 SYNC 推导并限制最长 7 秒。缺少空白句时不能延长几十秒，否则对白会被分配到错误画面。
SMI_MAX_CUE = 7.0

# 扩展名到格式名的映射，格式名写入转录 model 字段。
FORMATS: dict[str, str] = {
    ".srt": "srt",
    ".vtt": "vtt", ".webvtt": "vtt",
    ".smi": "smi", ".sami": "smi",
}
# 按结束时间可靠性排序：SRT、VTT、SMI；SRT 优于 VTT，因为自动字幕通常以 VTT 发布。
FORMAT_ORDER = ("srt", "vtt", "smi")


@dataclass(frozen=True)
class Cue:
    """一个已清理的字幕句，text 不含标记。"""
    start: float
    end: float
    text: str


@dataclass(frozen=True)
class Report:
    """验证结果：reason 为拒绝原因；无论采纳或拒绝都保留指标，便于用户核查。"""
    ok: bool
    reason: str | None
    n_cues: int
    coverage: float
    span: tuple[float, float] | None
    rollup: float


# 编码：韩语 SMI 常用 CP949（EUC-KR 的超集），需保留兼容。
_ENCODINGS = ("utf-8", "cp949")
# latin-1 可解码任意字节，作为最后回退避免读取失败；可能出现乱码，再交后续内容验证。
_FALLBACK_ENCODING = "latin-1"


def decode_bytes(data: bytes) -> tuple[str, str]:
    """字幕字节转为（文本，实际编码）。BOM 优先，其次 UTF-8、CP949；不能交换后两者，否则 CP949 可能把 UTF-8 静默解成乱码。"""
    for bom, enc in ((codecs.BOM_UTF8, "utf-8-sig"),
                     (codecs.BOM_UTF16_LE, "utf-16"),
                     (codecs.BOM_UTF16_BE, "utf-16")):
        if data.startswith(bom):
            try:
                return data.decode(enc), enc
            except UnicodeDecodeError:
                break
    for enc in _ENCODINGS:
        try:
            return data.decode(enc), enc
        except UnicodeDecodeError:
            continue
    return data.decode(_FALLBACK_ENCODING), _FALLBACK_ENCODING


# 标记清理采用标签白名单，避免通用正则删除教程中的不等式与泛型。SMI 结构标签不会是对白正文。
_TAGS = re.compile(
    r"</?(?:i|b|u|s|em|strong|font|c|v|lang|ruby|rt|rp"
    r"|p|body|sami|head|title|style|sync)\b[^>]*>", re.IGNORECASE)
# 换行标签替换为空格而非直接删除，防止相邻单词粘连。
_BR = re.compile(r"<br\s*/?>", re.IGNORECASE)
# VTT 行内时间戳，自动字幕可能为每个词插入。
_INLINE_TS = re.compile(r"<\d{1,2}:\d{2}(?::\d{2})?[.,]\d{1,3}>")
# 只删除左花括号后紧跟反斜杠的 ASS 覆盖块，保留教程代码的普通花括号。
_ASS = re.compile(r"\{\\[^}]*\}")
# VTT 说话人标签。
_VOICE = re.compile(r"<v(?:\.[^\s>]+)*\s+([^>]+)>", re.IGNORECASE)


def clean_text(s: str, *, unescape: bool = True) -> str:
    """将字幕句清理为可直接写入 Markdown 的单行文本。

必须先删标签、后解码实体，否则字面标签会被误删。实体解码不是幂等操作，split 写 SRT 时使用 unescape=False，转录读取时只解码一次。空白字符统一折叠，供 SMI 识别结束上一句的空字幕。"""
    s = _ASS.sub("", s)
    s = _INLINE_TS.sub("", s)
    s = _BR.sub(" ", s)
    s = _TAGS.sub("", s)
    if unescape:
        s = html.unescape(s)
    # 将实体解码得到的 U+00A0 也视为空白，使 SMI 空句能表示上一字幕结束。
    return re.sub(r"[\s\u00a0]+", " ", s).strip()


# 统一解析 SRT 和 VTT 的小时或分钟时间格式，兼容逗号、小数点毫秒分隔。
_TS = re.compile(r"(?:(\d+):)?(\d{1,2}):(\d{2})[.,](\d{1,3})")
# 排除 VTT 非字幕块，即使损坏文件中混有箭头也不能把注释当对白。
_NON_CUE_BLOCKS = ("NOTE", "STYLE", "REGION")


def _seconds(m: re.Match) -> float:
    h, mm, ss, frac = m.groups()
    return int(h or 0) * 3600 + int(mm) * 60 + int(ss) + int(frac) / 10 ** len(frac)


def _parse_timed_blocks(text: str) -> list[Cue]:
    """SRT/VTT 共用解析：按空行分块，找到含箭头的时间行，前两时间戳为起止，后续为正文。自然跳过序号、标头、标识符及位置设置。"""
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    cues: list[Cue] = []
    for block in re.split(r"\n[ \t]*\n+", normalized):
        lines = [ln for ln in block.split("\n") if ln.strip()]
        if not lines or lines[0].split(maxsplit=1)[0].upper() in _NON_CUE_BLOCKS:
            continue
        idx = next((i for i, ln in enumerate(lines) if "-->" in ln), None)
        if idx is None:
            continue
        stamps = list(_TS.finditer(lines[idx]))
        if len(stamps) < 2:
            continue
        start, end = _seconds(stamps[0]), _seconds(stamps[1])
        body = "\n".join(lines[idx + 1:])
        speaker = _VOICE.search(body)
        text_out = clean_text(body)
        if speaker:
            # 把说话人写入每句 text，确保 context 能展示；跨画面分配后，每句仍能独立知道说话人。
            text_out = f"{clean_text(speaker.group(1))}: {text_out}".strip()
        if end > start and text_out:
            cues.append(Cue(start, end, text_out))
    return cues


_SYNC = re.compile(r"<sync\b([^>]*)>", re.IGNORECASE)
_START_ATTR = re.compile(r"\bstart\s*=\s*\"?(-?\d+)", re.IGNORECASE)
_P = re.compile(r"<p\b([^>]*)>", re.IGNORECASE)
_CLASS_ATTR = re.compile(r"\bclass\s*=\s*\"?([\w.-]+)", re.IGNORECASE)
_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)
_BODY_END = re.compile(r"</body>", re.IGNORECASE)


def _smi_paragraphs(body: str) -> dict[str | None, str]:
    """将一个 SYNC 中的各 P Class 解析为类别到清理文本的映射，避免多语言 SMI 将不同语言拼成同一句。"""
    marks = list(_P.finditer(body))
    if not marks:
        return {None: clean_text(body)}
    out: dict[str | None, str] = {}
    for i, m in enumerate(marks):
        cm = _CLASS_ATTR.search(m.group(1))
        cls = cm.group(1).upper() if cm else None
        stop = marks[i + 1].start() if i + 1 < len(marks) else len(body)
        chunk = clean_text(body[m.end():stop])
        if not out.get(cls):     # 同一类别重复时保留有内容的一项。
            out[cls] = chunk
    return out


def _parse_smi(text: str) -> tuple[list[Cue], list[str]]:
    """SAMI 仅提供开始时间，以下一 SYNC 推导结束。空句表示上一句结束，不能作为对白延长到后续画面；没有空句的文件仍按 SMI_MAX_CUE 截断。"""
    notes: list[str] = []
    doc = _COMMENT.sub(" ", text)
    end_tag = _BODY_END.search(doc)
    if end_tag:
        doc = doc[:end_tag.start()]   # 去掉 BODY/SAMI 尾标签，避免混入最后一句。

    marks = list(_SYNC.finditer(doc))
    entries: list[tuple[float, dict[str | None, str]]] = []
    for i, m in enumerate(marks):
        sm = _START_ATTR.search(m.group(1))
        if sm is None or int(sm.group(1)) < 0:
            continue
        stop = marks[i + 1].start() if i + 1 < len(marks) else len(doc)
        entries.append((int(sm.group(1)) / 1000.0, _smi_paragraphs(doc[m.end():stop])))
    entries.sort(key=lambda e: e[0])
    if not entries:
        return [], notes

    order = list(dict.fromkeys(cls for _, ps in entries for cls in ps))
    pick = order[0]
    if len(order) > 1:
        # 选择非空句最多的类别；数量相同时取先出现的类别，保证确定性。
        counts = {c: sum(1 for _, ps in entries if ps.get(c)) for c in order}
        pick = max(order, key=lambda c: (counts[c], -order.index(c)))
        shown = ", ".join(str(c) for c in order)
        notes.append(f"SMI 包含 {len(order)} 种字幕类别（{shown}），已选择"
                     f"非空条目最多的 '{pick}'（{counts[pick]} 条）")

    cues, capped = [], 0
    for i, (start, ps) in enumerate(entries):
        body = ps.get(pick) or ""
        if not body:
            continue          # 空句表示上一字幕在此结束。
        nxt = entries[i + 1][0] if i + 1 < len(entries) else start + SMI_MAX_CUE
        end = min(nxt, start + SMI_MAX_CUE)
        if nxt > end:
            capped += 1
        if end > start:
            cues.append(Cue(start, end, body))
    if capped:
        notes.append(f"SMI 没有结束时间，已使用下一条字幕的开始时间；其中 {capped} 条"
                     f"在 {SMI_MAX_CUE:.0f} 秒处截断（文件中没有空条目）")
    return cues, notes


def parse(text: str, fmt: str) -> tuple[list[Cue], list[str]]:
    """按 srt/vtt/smi 解析，返回字幕句与备注。记录类别选择等决定，并按开始时间排序，供覆盖率、滚动检测与区间判断使用。"""
    if fmt == "smi":
        cues, notes = _parse_smi(text)
    elif fmt in ("srt", "vtt"):
        cues, notes = _parse_timed_blocks(text), []
    else:
        raise ValueError(f"不支持的字幕格式：{fmt}")
    return sorted(cues, key=lambda c: (c.start, c.end)), notes


# 质量验证。
def _covered_seconds(cues: list[Cue], duration: float) -> float:
    """计算字幕时间区间的并集，不能直接相加；重叠说话人的字幕可能重复计时，虚增覆盖率。"""
    total, lo, hi = 0.0, None, None
    for c in sorted(cues, key=lambda x: x.start):
        a, b = max(c.start, 0.0), min(c.end, duration)
        if b <= a:
            continue
        if hi is None or a > hi:
            if hi is not None:
                total += hi - lo
            lo, hi = a, b
        else:
            hi = max(hi, b)
    return total + (hi - lo if hi is not None else 0.0)


def _rollup_ratio(cues: list[Cue]) -> float:
    """滚动字幕特征：后句以前句全文开头的相邻对比例，例如从“你好”逐步增长为“你好大家”。人工字幕中这种连续增长较少。"""
    if len(cues) < 2:
        return 0.0
    hits, prev = 0, " ".join(cues[0].text.split()).casefold()
    for c in cues[1:]:
        cur = " ".join(c.text.split()).casefold()
        if prev and cur.startswith(prev):
            hits += 1
        prev = cur
    return hits / (len(cues) - 1)


def evaluate(cues: list[Cue], duration: float) -> Report:
    """判断字幕能否采纳，返回可读拒绝原因。检查顺序决定原因优先级；时长未知时跳过依赖时长的检查，不能因缺少依据误拒。"""
    n = len(cues)
    span = (min(c.start for c in cues), max(c.end for c in cues)) if cues else None
    coverage = _covered_seconds(cues, duration) / duration if duration > 0 else 0.0
    rollup = _rollup_ratio(cues)

    reason = None
    if n < MIN_CUES:
        reason = (f"仅有 {n} 条字幕，不足以视为对白轨"
                  f"（至少需要 {MIN_CUES} 条）")
    elif rollup > MAX_ROLLUP:
        reason = (f"有 {rollup:.0%} 的字幕条目以前一条为前缀持续扩展 — "
                  f"判定为自动生成字幕（ASR）并拒绝（上限 {MAX_ROLLUP:.0%}）")
    elif duration > 0 and span is not None and (
            span[1] > duration * SPAN_OVERHANG + SPAN_SLACK or span[0] < -SPAN_SLACK):
        reason = (f"字幕区间 {span[0]:.0f}~{span[1]:.0f} 秒大幅超出视频时长"
                  f"（{duration:.0f} 秒）— 可能属于其他视频，或"
                  "时间码已损坏")
    elif duration > 0 and coverage < MIN_COVERAGE:
        reason = (f"字幕仅覆盖视频的 {coverage:.0%} — 疑似仅翻译外语片段的"
                  f"强制字幕（最低覆盖率 {MIN_COVERAGE:.0%}）")

    return Report(ok=reason is None, reason=reason, n_cues=n,
                  coverage=coverage, span=span, rollup=rollup)


# 候选收集与排序；识别文件名末尾的 ko、en、ko-KR、kor、zh-Hans 等语言标签。
_LANG_TAG = re.compile(r"^[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,4})?$")
# 识别下载和压制工具在文件名中标注 forced 的惯例。
_FORCED = re.compile(r"(?:^|[.\-_])forced(?:[.\-_]|$)", re.IGNORECASE)


def format_of(path: Path) -> str | None:
    """扩展名转格式名，未知则 None。"""
    return FORMATS.get(path.suffix.lower())


def language_of(path: Path, prefix: str | None = None) -> str | None:
    """读取文件名声明的语言，只规范格式，不擅自转换两字母与三字母标准。

已知视频前缀时，仅从去前缀后的首段读取标签，避免把 mkv、avi、ts 当语言。显式文件未提供前缀时，用旁边存在的视频确认完整文件名；无其他依据才检查末段标签。"""
    stem = path.name[:-len(path.suffix)] if path.suffix else path.name
    if prefix is None:
        video = path.with_suffix("")
        prefix = video.name + "." if video.is_file() else ""
    # 主干末尾加点再比较，完整视频文件名后直接加字幕后缀时，应正确得到空语言标签。
    if prefix and (stem + ".").startswith(prefix):
        tag = (stem + ".")[len(prefix):].split(".", 1)[0]
    else:
        tag = stem.rsplit(".", 1)[1] if "." in stem else ""
    return lang.normalize(tag) if _LANG_TAG.match(tag) else None


# 语言等级相同后才比较来源。旁挂文件更明确体现用户本次意图，因此优于容器预置轨道。
SOURCE_ORDER = ("sidecar", "embedded")


@dataclass(frozen=True)
class Candidate:
    """统一表示旁挂和内置候选，跨来源比较语言优先级，避免先试旁挂导致其他语言胜过内置目标语言。kind 使用统一来源枚举；label 必须说明来源；notes 保留提取事件。"""
    kind: str
    path: Path
    format: str
    language: str | None
    label: str
    forced: bool = False
    default: bool = False
    track: int | None = None
    notes: tuple[str, ...] = ()


def _language_rank(declared: str | None, target: str | None) -> int:
    """语言等级：目标匹配、未知、其他。不匹配只降级不淘汰，因为等价判断存在近似。未知语言通常仍可能是用户需要的唯一字幕。"""
    if lang.matches(declared, target):
        return 0
    return 1 if declared is None else 2


def _rank_key(c: Candidate, target: str | None) -> tuple:
    """统一排序键：语言优先，来源其次，再沿用 forced、格式、名称或默认轨、流索引等规则。

各来源不适用的字段为常量，不改变其内部顺序。文件名 forced 只是提示，不能优先于语言直接淘汰；真正覆盖不足由验证拒绝后继续下一候选。来源等级先分开，后续不同类型字段不会跨来源比较。"""
    return (
        _language_rank(c.language, target),
        SOURCE_ORDER.index(c.kind),
        c.forced,
        not c.default,
        FORMAT_ORDER.index(c.format),
        -1 if c.track is None else c.track,
        c.path.name,
    )


def rank(candidates: list[Candidate], target: str | None) -> list[Candidate]:
    """返回完整有序候选列表，不能只返回第一名；第一名验证失败时必须继续尝试后续字幕。"""
    return sorted(candidates, key=lambda c: _rank_key(c, target))


def rank_rule(target: str | None) -> str:
    """以与 _rank_key 相同的顺序生成可读排序说明，确保记录与实际行为一致。"""
    want = f"匹配目标语言 '{target}' > " if target else ""
    return (f"{want}语言未知 > 其他，外置字幕 > 内嵌轨，"
            f"forced 最后，默认轨 > 格式 {'>'.join(FORMAT_ORDER)} > 流编号或名称顺序")


def choice_notes(chosen: Candidate, ranked: list[Candidate],
                 target: str | None) -> list[str]:
    """多候选时记录选中原因。forced 文件名警告不受候选数影响，单候选也要记录；文件名仅为惯例，不直接拒绝，实际覆盖率检查负责拦截不完整字幕。"""
    notes = []
    if len(ranked) > 1:
        others = ", ".join(c.label for c in ranked if c is not chosen)
        notes.append(f"从 {len(ranked)} 个候选字幕中选中：{chosen.label} "
                     f"（{rank_rule(target)} / 其他候选：{others}）")
    if chosen.forced:
        notes.append(f"{chosen.label}：文件名含 forced 标记 — "
                     "可能仅包含外语对白或标牌等部分片段")
    return notes


def sidecar_candidates(video: Path) -> list[Candidate]:
    """收集视频旁的字幕，不在此排序。支持主干加语言标签，以及完整文件名加字幕后缀。不能从文件名区分人工与自动字幕，交由内容滚动检查。"""
    directory = video.parent
    if not directory.is_dir():
        return []
    # 优先匹配较长的完整视频文件名前缀，避免将剩余视频扩展名误认为语言标签。
    prefixes = (video.name + ".", video.stem + ".")
    candidates = []
    for entry in sorted(directory.iterdir(), key=lambda p: p.name):
        fmt = format_of(entry)
        prefix = next((p for p in prefixes if entry.name.startswith(p)), None)
        if fmt is None or prefix is None or not entry.is_file():
            continue
        candidates.append(Candidate(
            kind="sidecar", path=entry, format=fmt,
            language=language_of(entry, prefix),
            label=f"外置字幕 '{entry.name}'",
            forced=bool(_FORCED.search(entry.stem))))
    return candidates


def embedded_candidates(tracks: list[dict]) -> tuple[list[Candidate], list[str]]:
    """将 split 的轨道清单转成候选及不可用原因。所有字段为必填，不能用 get 默认值掩盖上游缺失。不可打开的轨道不进入候选，但必须保留原因以解释回退。"""
    if not tracks:
        return [], ["容器中没有可用的字幕轨"]
    candidates, notes = [], []
    for entry in tracks:
        label = f"内嵌字幕轨 {entry['track']}（{entry['codec']}）"
        if entry["skipped"] or not entry["path"]:
            notes.append(f"{label}：{entry['skipped'] or '没有提取出的文件'}")
            continue
        # 语言使用容器声明并规范格式；forced 也忠实复制声明值，不按来源猜测，尽管 split 已过滤 forced 轨。
        candidates.append(Candidate(
            kind="embedded", path=Path(entry["path"]), format=entry["format"],
            language=lang.normalize(entry["language"]), label=label,
            forced=entry["forced"], default=entry["default"],
            track=entry["track"], notes=tuple(entry["notes"])))
    return candidates, notes


# 结果组装。
def result_from_cues(cues: list[Cue], duration: float, *, kind: str, fmt: str,
                     path: Path | None = None, track: int | None = None,
                     language: str | None = None, notes: list[str] | None = None,
                     enforce_quality: bool = True
                     ) -> tuple[dict | None, list[str]]:
    """通过验证返回转录结果，否则返回 None 与原因。是否回退由调用方决定。

用户显式选定字幕时 enforce_quality=False 将质量拒绝降为备注，保留其明确选择；但无任何字幕句仍须拒绝。words 始终为空，不虚构词级时间。"""
    notes = list(notes or [])
    report = evaluate(cues, duration)
    if not report.ok:
        if enforce_quality:
            notes.append(report.reason)
            return None, notes
        if not cues:
            notes.append(f"{report.reason} — 没有任何对白，无法用此文件"
                         "生成转录")
            return None, notes
        notes.append(WAIVED + report.reason)

    segments = [{"start": round(c.start, 3), "end": round(c.end, 3), "text": c.text}
                for c in cues]
    # 记录绝对路径，方便后续读取产物时追溯，不依赖当时的工作目录。
    source = build_source(kind, path=str(path.resolve()) if path is not None else None,
                          track=track, format=fmt, language=language,
                          n_cues=report.n_cues, coverage=report.coverage,
                          span=report.span, notes=notes)
    result = build_result(" ".join(c.text for c in cues), segments, [],
                          backend="subtitle", device="none", model=fmt, source=source)
    return result, notes


def result_from_file(path: Path, duration: float, *, kind: str,
                     enforce_quality: bool = True) -> tuple[dict | None, list[str]]:
    """显式、旁挂和内置提取字幕共用文件读取入口。读写及解码失败返回备注，由调用方决定回退或报错。语言先读文件名，内置字幕再由调用方用容器声明覆盖。"""
    fmt = format_of(path)
    if fmt is None:
        return None, [(f"不支持的字幕扩展名：{path.suffix or '（无）'} "
                       f"（支持：{', '.join(sorted(FORMATS))}）")]
    try:
        data = path.read_bytes()
    except OSError as e:
        return None, [f"无法读取字幕文件：{e}"]

    text, encoding = decode_bytes(data)
    notes = [] if encoding.startswith("utf-8") else [f"已使用 {encoding} 编码读取"]
    cues, parse_notes = parse(text, fmt)
    return result_from_cues(cues, duration, kind=kind, fmt=fmt, path=path,
                            language=language_of(path), notes=notes + parse_notes,
                            enforce_quality=enforce_quality)
