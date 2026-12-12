"""读取 SRT/VTT/SMI 字幕作为转录对白。

只解析字面内容，不评估“字幕够不够好”。来源由调用方决定：`--transcript` 指定的文件，或视频同目录第一条字幕文件。字幕只提供对白，不生成画面检测事件。ASS/SSA 旁挂文件需独立解析器，未在此支持。结果模式由 subtitles.base 统一组装。"""
import codecs
import html
import re
from dataclasses import dataclass
from pathlib import Path

from .base import build_result, build_source

# SMI 无显式结束时间，使用下一 SYNC 推导并限制最长 7 秒。缺少空白句时不能延长几十秒，否则对白会被分配到错误画面。
SMI_MAX_CUE = 7.0

# 扩展名到格式名的映射，格式名写入转录 model 字段。
FORMATS: dict[str, str] = {
    ".srt": "srt",
    ".vtt": "vtt", ".webvtt": "vtt",
    ".smi": "smi", ".sami": "smi",
    ".ass": "ass", ".ssa": "ssa",
}


@dataclass(frozen=True)
class Cue:
    """一个已清理的字幕句，text 不含标记。"""
    start: float
    end: float
    text: str


# 编码：韩语 SMI 常用 CP949（EUC-KR 的超集），需保留兼容。
_ENCODINGS = ("utf-8", "cp949")
# latin-1 可解码任意字节，作为最后回退避免读取失败；可能出现乱码。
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
# Drawing mode is stateful within an ASS event. Style reset also ends it.
_ASS_MODE = re.compile(r"\\p\s*(\d+)|\\r[^\\}]*")
# VTT 说话人标签。
_VOICE = re.compile(r"<v(?:\.[^\s>]+)*\s+([^>]+)>", re.IGNORECASE)


def strip_ass_drawing(s: str) -> str:
    """Remove only drawing-mode spans, retaining text and overrides for cleanup.

    Call before discarding overrides: without the p tags, coordinates are
    indistinguishable from a tutorial quoting an ordinary coordinate string.
    """
    pieces, drawing, start = [], False, 0
    for override in _ASS.finditer(s):
        if not drawing:
            pieces.append(s[start:override.start()])
        for mode in _ASS_MODE.finditer(override.group()):
            drawing = bool(int(mode[1])) if mode[1] is not None else False
        pieces.append(override.group())
        start = override.end()
    if not drawing:
        pieces.append(s[start:])
    return "".join(pieces)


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


def _parse_ass(text: str) -> tuple[list[Cue], list[str]]:
    """解析 ASS/SSA 的 Dialogue 行。读取 [Events] 段的 Start、End、Text；样式与特效丢弃，只保留对白。"""
    notes: list[str] = []
    cues: list[Cue] = []
    in_events = False
    fields: list[str] | None = None
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith("[") and line.endswith("]"):
            in_events = line[1:-1].strip().lower() == "events"
            continue
        if not in_events:
            continue
        if line.lower().startswith("format:"):
            fields = [f.strip().lower() for f in line.split(":", 1)[1].split(",")]
            continue
        if not line.lower().startswith("dialogue:"):
            continue
        # 前 9 个逗号分隔固定字段，Text 是最后一个，可能含逗号，必须用 maxsplit。
        payload = line.split(":", 1)[1]
        if fields is None:
            fields = ["layer", "start", "end", "style", "name",
                      "marginl", "marginr", "marginv", "effect", "text"]
        parts = payload.split(",", len(fields) - 1)
        if len(parts) < len(fields):
            continue
        row = dict(zip(fields, parts))
        start, end = _ass_time(row.get("start", "")), _ass_time(row.get("end", ""))
        if start is None or end is None or end <= start:
            continue
        body = clean_text(strip_ass_drawing(row.get("text", "")))
        if body:
            cues.append(Cue(start, end, body))
    if not cues:
        notes.append("ASS/SSA 中没有可用的 Dialogue 行")
    return cues, notes


_ASS_TIME = re.compile(r"^\s*(\d+):(\d{1,2}):(\d{1,2})(?:[.,](\d{1,3}))?\s*$")


def _ass_time(value: str) -> float | None:
    """ASS 时间 `H:MM:SS.cc` 转秒；支持两位或三位小数。"""
    m = _ASS_TIME.match(value)
    if m is None:
        return None
    h, mi, s, frac = m.groups()
    frac_s = float(f"0.{frac}") if frac else 0.0
    return int(h) * 3600 + int(mi) * 60 + int(s) + frac_s


def parse(text: str, fmt: str) -> tuple[list[Cue], list[str]]:
    """按 srt/vtt/smi/ass 解析，返回字幕句与备注，并按开始时间排序。"""
    if fmt == "smi":
        cues, notes = _parse_smi(text)
    elif fmt in ("srt", "vtt"):
        cues, notes = _parse_timed_blocks(text), []
    elif fmt in ("ass", "ssa"):
        cues, notes = _parse_ass(text)
    else:
        raise ValueError(f"不支持的字幕格式：{fmt}")
    return sorted(cues, key=lambda c: (c.start, c.end)), notes


def format_of(path: Path) -> str | None:
    """扩展名转格式名，未知则 None。"""
    return FORMATS.get(path.suffix.lower())


def find_sidecar(video: Path) -> Path | None:
    """返回视频旁按文件名排序的第一条字幕文件。只认 `<视频>.srt` 与 `<视频>.<语言>.srt` 两种命名，不做语言或质量判断。"""
    directory = video.parent
    if not directory.is_dir():
        return None
    prefixes = (video.name + ".", video.stem + ".")
    for entry in sorted(directory.iterdir(), key=lambda p: p.name):
        if (format_of(entry) is not None and entry.is_file()
                and entry.name.startswith(prefixes)):
            return entry
    return None


_LANG_TAG = re.compile(r"^[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,4})?$")


def language_of(path: Path) -> str | None:
    """读取文件名中的语言标签（如 `lecture.zh.srt`），仅规范格式，无标签返回 None。"""
    stem = path.name[:-len(path.suffix)] if path.suffix else path.name
    tag = stem.rsplit(".", 1)[1] if "." in stem else ""
    return tag.strip().lower() if _LANG_TAG.match(tag) else None


# 结果组装。
def result_from_cues(cues: list[Cue], *, kind: str, fmt: str,
                     path: Path | None = None, language: str | None = None,
                     notes: list[str] | None = None,
                     ) -> tuple[dict | None, list[str]]:
    """组装转录结果。没有任何字幕句时返回 None 与原因，其余情况一律采纳。

字幕是否够多、够密由使用者判断，不在此设门禁。words 始终为空，不虚构词级时间。"""
    notes = list(notes or [])
    if not cues:
        notes.append("字幕文件没有任何可用句子")
        return None, notes

    segments = [{"start": round(c.start, 3), "end": round(c.end, 3), "text": c.text}
                for c in cues]
    # 记录绝对路径，方便后续读取产物时追溯，不依赖当时的工作目录。
    source = build_source(kind, path=str(path.resolve()) if path is not None else None,
                          format=fmt, language=language, n_cues=len(cues),
                          notes=notes)
    result = build_result(" ".join(c.text for c in cues), segments, [],
                          backend="subtitle", device="none", model=fmt, source=source)
    return result, notes


def result_from_file(path: Path, *, kind: str) -> tuple[dict | None, list[str]]:
    """读取字幕文件并返回结果。读写及解码失败返回备注，由调用方决定如何报告。"""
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
    result, notes = result_from_cues(cues, kind=kind, fmt=fmt, path=path,
                                    language=language_of(path), notes=notes + parse_notes)
    if result is not None:
        from hashlib import sha256

        result["source"]["sha256"] = sha256(data).hexdigest()
    return result, notes


def read_selected(source: dict) -> dict:
    """读取本次分析选中的字幕，不回退到其他文件。"""
    from ..errors import EXIT_INPUT, CliError
    from .base import empty_result

    if source["kind"] == "none":
        return empty_result()
    path = Path(source["path"])
    result, _ = result_from_file(path, kind=source["kind"])
    if result is None or result["source"]["sha256"] != source["sha256"]:
        raise CliError(EXIT_INPUT, "subtitle-source-changed",
                       f"本次分析使用的字幕已变更或不可读：{path}",
                       hint="恢复原字幕，或重新运行 analyze 以采用当前字幕")
    return result
