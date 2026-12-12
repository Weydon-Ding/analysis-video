"""测试字幕格式解析、编码与标记清理保留原文，以及来源文件的选择。"""
from pathlib import Path

import pytest
from analysis_video.subtitles import base
from analysis_video import subtitles as sub


def _srt(n=6, step=5.0, length=4.0, body="\ub300\uc0ac {i}"):
    """正常 SRT 在 60 秒视频中覆盖率为 0.4，应通过。"""
    out = []
    for i in range(n):
        start, end = i * step, i * step + length
        out.append(f"{i + 1}\n{_ts(start, ',')} --> {_ts(end, ',')}\n{body.format(i=i)}\n")
    return "\n".join(out)


def _ts(t: float, sep=","):
    h, rem = divmod(t, 3600)
    m, s = divmod(rem, 60)
    return f"{int(h):02d}:{int(m):02d}:{int(s):02d}{sep}{round(t % 1 * 1000):03d}"


# 三种格式。
def test_srt_parses_times_and_strips_markup():
    """字幕样式不能残留到直接交给 AI 的 text。"""
    text = ("1\n00:00:01,000 --> 00:00:04,500\n<i>\uc548\ub155\ud558\uc138\uc694</i> \uc5ec\ub7ec\ubd84\n\n"
            "2\n00:01:05,250 --> 00:01:09,000\n"
            "{\\an8}\uc624\ub298\uc740 <font color=\"#ffffff\">\uc815\ub82c</font>\uc744 \ubd05\ub2c8\ub2e4\n")
    cues, notes = sub.parse(text, "srt")
    assert notes == []
    assert [(c.start, c.end) for c in cues] == [(1.0, 4.5), (65.25, 69.0)]
    assert cues[0].text == "\uc548\ub155\ud558\uc138\uc694 \uc5ec\ub7ec\ubd84"
    assert cues[1].text == "\uc624\ub298\uc740 \uc815\ub82c\uc744 \ubd05\ub2c8\ub2e4"


def test_srt_keeps_braces_that_are_not_ass_overrides():
    """保留教程代码中的普通花括号。"""
    text = "1\n00:00:01,000 --> 00:00:04,000\n{\\an8}\ud568\uc218\ub294 {return x;} \ub85c \ub05d\ub0a9\ub2c8\ub2e4\n"
    cues, _ = sub.parse(text, "srt")
    assert cues[0].text == "\ud568\uc218\ub294 {return x;} \ub85c \ub05d\ub0a9\ub2c8\ub2e4"


def test_vtt_skips_headers_and_settings_and_keeps_speaker():
    """VTT 标头、注释、样式和设置不是对白；说话人应写入 text 供 context 展示。"""
    text = ("WEBVTT - \uac15\uc758\n\n"
            "NOTE \uc774 \uc904\uc740 \ud050\uac00 \uc544\ub2c8\ub2e4\n\n"
            "STYLE\n::cue { color: white }\n\n"
            "intro\n00:00:01.000 --> 00:00:03.000 line:0 position:50% align:start\n"
            "<v \uac15\uc0ac>\uc624\ub298\uc740 <c.highlight>\uc815\ub82c</c>\uc744 \ubd05\ub2c8\ub2e4\n\n"
            "01:05.500 --> 01:09.000\n\ub450 \ubc88\uc9f8 \uc904\n\uacc4\uc18d\ub418\ub294 \uc904\n")
    cues, _ = sub.parse(text, "vtt")
    assert len(cues) == 2, [c.text for c in cues]
    assert cues[0].text == "\uac15\uc0ac: \uc624\ub298\uc740 \uc815\ub82c\uc744 \ubd05\ub2c8\ub2e4"
    # 支持仅分钟与秒的 VTT 时间戳。
    assert (cues[1].start, cues[1].end) == (65.5, 69.0)
    assert cues[1].text == "\ub450 \ubc88\uc9f8 \uc904 \uacc4\uc18d\ub418\ub294 \uc904"


def test_windows_line_endings_and_bom(tmp_path):
    """支持 Windows 常见 CRLF 和 BOM，先规范换行以正确分块。"""
    path = tmp_path / "lecture.srt"
    path.write_bytes(_srt().replace("\n", "\r\n").encode("utf-8-sig"))
    result, notes = sub.result_from_file(path, kind="explicit")
    assert result is not None, notes
    assert result["source"]["n_cues"] == 6
    assert result["segments"][0]["text"] == "\ub300\uc0ac 0"


def test_entities_are_unescaped_after_tags_are_removed():
    """先删标签再解实体，保留作者以实体表示的字面标签。"""
    text = ("1\n00:00:01,000 --> 00:00:04,000\n"
            "&lt;i&gt;\uae30\uc6b8\uc784&lt;/i&gt; \ud0dc\uadf8\uc640 A&amp;B, &quot;\uc778\uc6a9&quot;\n")
    cues, _ = sub.parse(text, "srt")
    assert cues[0].text == '<i>\uae30\uc6b8\uc784</i> \ud0dc\uadf8\uc640 A&B, "\uc778\uc6a9"'


def test_entity_unescape_happens_exactly_once_across_stages():
    """重复 html.unescape 会逐层剥离实体；内置字幕写后再读，只能在读取端解码一次。"""
    payload = "&amp;lt;i&amp;gt; \ub294 \uc774\ud0e4\ub9ad \ud0dc\uadf8\ub2e4"

    # 写入端不解实体，原样保存到 SRT。
    written = sub.clean_text(payload, unescape=False)
    assert written == payload
    # 读取端解码一次，还原作者预期的显示文本。
    assert sub.clean_text(written) == "&lt;i&gt; \ub294 \uc774\ud0e4\ub9ad \ud0dc\uadf8\ub2e4"

    # 测试双重解码的破坏结果，说明 unescape 开关必要性。
    twice = sub.clean_text(sub.clean_text(payload))
    assert twice == "<i> \ub294 \uc774\ud0e4\ub9ad \ud0dc\uadf8\ub2e4"          # 字面文字变成真正标签。
    assert sub.clean_text(twice) == "\ub294 \uc774\ud0e4\ub9ad \ud0dc\uadf8\ub2e4"  # 再清理一次就会丢失正文。


# SMI 结束时间推导。
SMI_DOC = """<SAMI>
<HEAD>
<STYLE TYPE="text/css">
<!--
P { margin-left: 8pt; }
.KRCC { Name: \ud55c\uad6d\uc5b4; lang: ko-KR; }
-->
</STYLE>
</HEAD>
<BODY>
<SYNC Start=1000><P Class=KRCC>\uccab \ubc88\uc9f8 \ub300\uc0ac\uc785\ub2c8\ub2e4
<SYNC Start=3000><P Class=KRCC>&nbsp;
<SYNC Start=20000><P Class=KRCC>\ud55c\ucc38 \ub4a4\uc758<br>\ub450 \ubc88\uc9f8 \ub300\uc0ac
<SYNC Start=23000><P Class=KRCC>&nbsp;
</BODY>
</SAMI>
"""


def test_smi_end_comes_from_the_blank_cue():
    """空 SMI 句须结束上一句，不能延长到下一对白并分配到错误画面。"""
    cues, _ = sub.parse(SMI_DOC, "smi")
    assert len(cues) == 2
    assert (cues[0].start, cues[0].end) == (1.0, 3.0)
    assert cues[0].text == "\uccab \ubc88\uc9f8 \ub300\uc0ac\uc785\ub2c8\ub2e4"
    assert (cues[1].start, cues[1].end) == (20.0, 23.0)
    assert cues[1].text == "\ud55c\ucc38 \ub4a4\uc758 \ub450 \ubc88\uc9f8 \ub300\uc0ac"   # br 替换为空格，不直接删除。


def test_smi_without_blank_cues_is_capped_not_stretched():
    """缺少空句时也不能无限延长至下一 SYNC。"""
    doc = ("<SAMI><BODY>\n"
           "<SYNC Start=1000><P Class=KRCC>\uc9e7\uac8c \ub9d0\ud558\uace0 \uc624\ub798 \uce68\ubb35\n"
           "<SYNC Start=60000><P Class=KRCC>\ub2e4\uc74c \ub300\uc0ac\n"
           "</BODY></SAMI>")
    cues, notes = sub.parse(doc, "smi")
    assert cues[0].end == 1.0 + sub.SMI_MAX_CUE
    assert any("截断" in n for n in notes), notes
    # 末句同样受长度上限约束，结束标签不能混入正文。
    assert cues[1].text == "\ub2e4\uc74c \ub300\uc0ac"


def test_smi_picks_one_language_class_deterministically():
    """多语言 SMI 须选择一个类别，不能把两种语言拼在一起。"""
    doc = ["<SAMI><BODY>"]
    for i in range(4):
        doc.append(f"<SYNC Start={1000 + i * 4000}><P Class=KRCC>\ud55c\uad6d\uc5b4 {i}"
                   f"<P Class=ENCC>&nbsp;")
    doc.append("<SYNC Start=17000><P Class=KRCC>&nbsp;<P Class=ENCC>English only")
    doc.append("</BODY></SAMI>")
    cues, notes = sub.parse("\n".join(doc), "smi")
    assert [c.text for c in cues] == [f"\ud55c\uad6d\uc5b4 {i}" for i in range(4)]
    assert any("KRCC" in n for n in notes), notes


def test_smi_is_usually_cp949():
    """保留韩语 SMI 的 CP949 兼容，不能只按 UTF-8 读取。"""
    raw = SMI_DOC.encode("cp949")
    text, encoding = sub.decode_bytes(raw)
    assert encoding == "cp949"
    cues, _ = sub.parse(text, "smi")
    assert cues[0].text == "\uccab \ubc88\uc9f8 \ub300\uc0ac\uc785\ub2c8\ub2e4"


def test_utf8_is_tried_before_cp949():
    """UTF-8 必须优先，避免 CP949 把它静默解成乱码。"""
    text, encoding = sub.decode_bytes(SMI_DOC.encode("utf-8"))
    assert encoding == "utf-8"
    assert "\uccab \ubc88\uc9f8 \ub300\uc0ac\uc785\ub2c8\ub2e4" in text
    text, encoding = sub.decode_bytes("\ud55c\uae00\n".encode("utf-8-sig"))
    assert (text, encoding) == ("\ud55c\uae00\n", "utf-8-sig")


# ASS/SSA。
_ASS = """[Script Info]
ScriptType: v4.00+

[V4+ Styles]
Format: Name, Fontname
Style: Default,Arial

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
Dialogue: 0,0:00:01.00,0:00:03.50,Default,,0,0,0,,{\\an8}<i>첫 문장</i>
Dialogue: 0,0:01:05.25,0:01:09.00,Default,,0,0,0,,두 번째, 쉼표 포함
Comment: 0,0:00:10.00,0:00:11.00,Default,,0,0,0,,주석은 무시
"""


def test_ass_dialogue_lines_are_parsed_and_styled():
    """读取 Dialogue 的起止和文本，丢弃样式与 Comment 行。"""
    cues, notes = sub.parse(_ASS, "ass")
    assert notes == []
    assert [(c.start, c.end) for c in cues] == [(1.0, 3.5), (65.25, 69.0)]
    assert cues[0].text == "첫 문장"
    # Text 是最后一个字段，内部逗号不能被当作分隔符。
    assert cues[1].text == "두 번째, 쉼표 포함"


def test_ssa_extension_is_recognised():
    assert sub.format_of(Path("lecture.1.ssa")) == "ssa"
    assert sub.format_of(Path("lecture.zh.ass")) == "ass"


@pytest.mark.parametrize("fmt", ["ass", "ssa"])
def test_sidecar_ass_drawing_is_not_dialogue_and_mixed_text_is_retained(fmt):
    events = ("[Events]\n"
              r"Dialogue: 0,0:00:01.00,0:00:02.00,Default,,0,0,0,,{\p1}m 0 0 l 10 10{\p0}" + "\n"
              r"Dialogue: 0,0:00:02.00,0:00:03.00,Default,,0,0,0,,前文{\p1}m 0 0{\p0}后文" + "\n"
              "Dialogue: 0,0:00:03.00,0:00:04.00,Default,,0,0,0,,教程代码{return x;}\n")
    cues, notes = sub.parse(events, fmt)
    assert notes == []
    assert [(cue.start, cue.end, cue.text) for cue in cues] == [
        (2., 3., "前文后文"), (3., 4., "教程代码{return x;}")]


def test_ass_without_dialogue_reports_a_note():
    cues, notes = sub.parse("[Events]\nFormat: Layer, Start, End, Style, Name\n", "ass")
    assert cues == [] and notes


# 来源选择。
def test_sidecar_uses_alphabetically_first_matching_file(tmp_path):
    video = tmp_path / "lecture.mp4"
    video.write_bytes(b"x")
    (tmp_path / "lecture.2.ass").write_text(_ASS, encoding="utf-8")
    (tmp_path / "lecture.1.srt").write_text(_srt(), encoding="utf-8")
    (tmp_path / "other.srt").write_text(_srt(), encoding="utf-8")
    assert sub.find_sidecar(video).name == "lecture.1.srt"


def test_no_sidecar_returns_none(tmp_path):
    video = tmp_path / "lecture.mp4"
    video.write_bytes(b"x")
    assert sub.find_sidecar(video) is None


def test_explicit_file_is_read_even_with_a_single_cue(tmp_path):
    """条数少不再是拒绝理由：是否完整由使用者判断。"""
    path = tmp_path / "lecture.srt"
    path.write_text(_srt(n=1), encoding="utf-8")
    result, notes = sub.result_from_file(path, kind="explicit")
    assert result is not None, notes
    assert result["source"]["n_cues"] == 1


def test_empty_subtitle_file_is_still_refused(tmp_path):
    path = tmp_path / "lecture.srt"
    path.write_text("", encoding="utf-8")
    result, notes = sub.result_from_file(path, kind="explicit")
    assert result is None and notes


def test_language_tag_is_taken_from_the_last_dotted_segment():
    assert sub.language_of(Path("lecture.zh.srt")) == "zh"
    assert sub.language_of(Path("lecture.1.ass")) is None
    assert sub.language_of(Path("lecture.srt")) is None
