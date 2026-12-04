"""测试字幕三种格式、编码及标记清理保留原文，并验证自动、forced 和不匹配字幕的拒绝标准。"""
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
    result, notes = sub.result_from_file(path, duration=60.0, kind="explicit")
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


# 拒绝标准。
def test_youtube_auto_captions_are_rejected():
    """自动字幕与人工字幕文件名相同，须通过滚动累积特征识别。"""
    # 模拟 YouTube ASR：保留已确定前缀，新词用 c 标签和行内时间戳追加。
    words = ["\uc548\ub155\ud558\uc138\uc694", "\uc5ec\ub7ec\ubd84", "\uc624\ub298\uc740", "\uc790\ub9c9", "\uc774\uc57c\uae30\ub97c", "\ud569\ub2c8\ub2e4"]
    lines = ["WEBVTT", ""]
    for i, word in enumerate(words):
        lines += [f"{_ts(i * 2, '.')} --> {_ts(i * 2 + 2, '.')} align:start position:0%",
                  " ".join(words[:i]) + f"<00:00:0{i}.500><c> {word}</c>", ""]
    cues, _ = sub.parse("\n".join(lines), "vtt")
    assert cues[2].text == "\uc548\ub155\ud558\uc138\uc694 \uc5ec\ub7ec\ubd84 \uc624\ub298\uc740"

    # 缩短视频时长，确保拒绝原因是滚动而非低覆盖率。
    report = sub.evaluate(cues, duration=30.0)
    assert not report.ok
    assert "自动生成" in report.reason and report.rollup > sub.MAX_ROLLUP


def test_handwritten_repetition_is_not_a_rollup():
    """少量重复对白或副歌不能误判为自动字幕。"""
    text = _srt(n=8, body="{i}\ubc88\uc9f8 \ubb38\uc7a5")
    cues, _ = sub.parse(text.replace("2\ubc88\uc9f8 \ubb38\uc7a5", "1\ubc88\uc9f8 \ubb38\uc7a5"), "srt")
    assert sub.evaluate(cues, duration=60.0).ok


def test_forced_subtitles_are_rejected_by_coverage():
    """不完整 forced 字幕不能使大量真实讲话被误标为静音。"""
    cues, _ = sub.parse(_srt(n=6, step=40.0, length=1.5), "srt")
    report = sub.evaluate(cues, duration=300.0)
    assert not report.ok
    assert "强制字幕" in report.reason
    assert report.coverage == pytest.approx(9.0 / 300.0)


def test_too_few_cues_is_not_a_dialogue_track():
    cues, _ = sub.parse(_srt(n=3), "srt")
    report = sub.evaluate(cues, duration=60.0)
    assert not report.ok and "仅有 3 条" in report.reason


def test_subtitles_of_another_video_are_rejected():
    """同主干但属于其他视频的字幕会超出时长，应拒绝。"""
    cues, _ = sub.parse(_srt(n=6, step=5.0).replace("00:00:", "01:00:"), "srt")
    report = sub.evaluate(cues, duration=60.0)
    assert not report.ok and "超出" in report.reason


def test_coverage_counts_the_union_not_the_sum():
    """重叠对白按时间并集算覆盖率，避免虚增而放过不完整字幕。"""
    cues = [sub.Cue(0.0, 10.0, "\uac00"), sub.Cue(1.0, 9.0, "\ub098"), sub.Cue(5.0, 12.0, "\ub2e4"),
            sub.Cue(50.0, 55.0, "\ub77c"), sub.Cue(56.0, 58.0, "\ub9c8")]
    report = sub.evaluate(cues, duration=100.0)
    assert report.coverage == pytest.approx((12.0 + 5.0 + 2.0) / 100.0)
    assert report.span == (0.0, 58.0)


def test_good_subtitle_is_accepted():
    cues, _ = sub.parse(_srt(), "srt")
    report = sub.evaluate(cues, duration=60.0)
    assert report.ok and report.reason is None
    assert (report.n_cues, report.rollup) == (6, 0.0)


# 旁挂候选与排序。
def _touch(directory: Path, *names: str) -> Path:
    for name in names:
        (directory / name).write_text("x", encoding="utf-8")
    return directory / names[0]


def _ranked(video: Path, sub_lang: str | None = None) -> list:
    """这里只测试旁挂池，跨内置来源比较见 test_subtitle_ladder。"""
    return sub.rank(sub.sidecar_candidates(video), sub_lang)


def test_sidecar_accepts_the_language_code_pattern(tmp_path):
    """支持 yt-dlp 常见的主干加语言标签文件名。"""
    video = tmp_path / "\uac15\uc758 1\uac15.mp4"
    video.write_text("v", encoding="utf-8")
    _touch(tmp_path, "\uac15\uc758 1\uac15.ko.srt")
    ranked = _ranked(video, "ko")
    assert [c.path.name for c in ranked] == ["\uac15\uc758 1\uac15.ko.srt"]
    assert ranked[0].language == "ko"
    # 单候选没有选择比较，无需选择备注。
    assert sub.choice_notes(ranked[0], ranked, "ko") == []


def test_sidecar_accepts_full_name_form_and_ignores_strangers(tmp_path):
    video = tmp_path / "lecture.mp4"
    video.write_text("v", encoding="utf-8")
    _touch(tmp_path, "lecture.mp4.srt", "other.srt", "lecture.txt")
    ranked = _ranked(video)
    assert [c.path.name for c in ranked] == ["lecture.mp4.srt"]
    assert ranked[0].language is None       # mp4 不是语言代码。


def test_sidecar_choice_is_deterministic_and_explained(tmp_path):
    """多个候选按规则选择并记录原因。"""
    video = tmp_path / "lecture.mp4"
    video.write_text("v", encoding="utf-8")
    _touch(tmp_path, "lecture.ko.forced.srt", "lecture.en.srt",
           "lecture.ko.vtt", "lecture.ko.srt", "lecture.smi")

    ranked = _ranked(video, "ko")
    assert ranked[0].path.name == "lecture.ko.srt"   # 语言匹配、非 forced、格式偏好。
    notes = sub.choice_notes(ranked[0], ranked, "ko")
    assert len(notes) == 1 and "lecture.ko.srt" in notes[0]
    # 同语言等级内 forced 排最后。
    assert [c.path.name for c in ranked[:3]] == [
        "lecture.ko.srt", "lecture.ko.vtt", "lecture.ko.forced.srt"]

    # 无匹配请求语言时，无标签字幕优先于其他语言，先于格式偏好。
    assert _ranked(video)[0].path.name == "lecture.smi"

    # 语言优先于文件名 forced；真正 forced 由覆盖率筛掉，不能因名称误丢完整目标语言字幕。
    for name in ("lecture.ko.srt", "lecture.ko.vtt", "lecture.smi"):
        (tmp_path / name).unlink()
    assert [c.path.name for c in _ranked(video, "ko")] == [
        "lecture.ko.forced.srt", "lecture.en.srt"]


@pytest.mark.parametrize("container", ["mkv", "avi", "mov", "ts"])
def test_container_extension_is_not_a_language_tag(tmp_path, container):
    """完整视频文件名加字幕扩展名时，mkv、avi、mov、ts 不应误判语言，避免污染来源和排序。"""
    video = tmp_path / f"lecture.{container}"
    video.write_text("v", encoding="utf-8")
    sidecar = tmp_path / f"lecture.{container}.srt"
    sidecar.write_text(_srt(), encoding="utf-8")

    assert _ranked(video)[0].path == sidecar
    assert sub.language_of(sidecar, f"lecture.{container}.") is None
    # 未提供前缀时，旁边的视频文件可证明名称主干。
    assert sub.language_of(sidecar) is None
    result, _ = sub.result_from_file(sidecar, duration=60.0, kind="sidecar")
    assert result["source"]["language"] is None


def test_language_tag_is_read_after_the_video_name(tmp_path):
    """支持主干或完整文件名后加语言标签，优先剥离较长前缀。"""
    video = tmp_path / "lecture.mkv"
    video.write_text("v", encoding="utf-8")
    _touch(tmp_path, "lecture.ko.srt", "lecture.mkv.en.srt")
    assert sub.language_of(tmp_path / "lecture.ko.srt", "lecture.") == "ko"
    assert sub.language_of(tmp_path / "lecture.mkv.en.srt", "lecture.mkv.") == "en"
    assert _ranked(video, "ko")[0].path.name == "lecture.ko.srt"
    assert _ranked(video, "en")[0].path.name == "lecture.mkv.en.srt"


def test_lone_forced_sidecar_is_recorded_not_taken_silently(tmp_path):
    """即使只有一个候选也记录 forced 警告，不依赖多候选选择备注。"""
    video = tmp_path / "movie.mp4"
    video.write_text("v", encoding="utf-8")
    sidecar = tmp_path / "movie.forced.srt"
    sidecar.write_text(_srt(), encoding="utf-8")

    ranked = _ranked(video)
    notes = sub.choice_notes(ranked[0], ranked, None)
    assert ranked[0].path == sidecar
    assert len(notes) == 1 and "forced" in notes[0] and "movie.forced.srt" in notes[0]
    # 文件名惯例不等于容器 forced 声明，不因此直接拒绝。
    result, _ = sub.result_from_file(sidecar, duration=60.0, kind="sidecar")
    assert result is not None


def test_no_sidecar_is_not_an_error(tmp_path):
    video = tmp_path / "lecture.mp4"
    video.write_text("v", encoding="utf-8")
    assert sub.sidecar_candidates(video) == []


# 结果组装。
def test_result_from_file_matches_the_transcript_schema(tmp_path):
    """字幕与 Whisper 返回同一结果结构，source 是补充字段。"""
    path = tmp_path / "lecture.ko.srt"
    path.write_text(_srt(), encoding="utf-8")
    result, notes = sub.result_from_file(path, duration=60.0, kind="sidecar")

    assert result["backend"] == "subtitle" and result["device"] == "none"
    assert result["model"] == "srt"
    assert result["words"] == []          # 字幕只有句级时间，不虚构词级时间。
    assert result["text"].startswith("\ub300\uc0ac 0 \ub300\uc0ac 1")
    assert result["segments"][0] == {"start": 0.0, "end": 4.0, "text": "\ub300\uc0ac 0"}

    source = result["source"]
    assert source["kind"] == "sidecar" and source["format"] == "srt"
    assert source["path"] == str(path.resolve())
    assert (source["language"], source["track"]) == ("ko", None)
    assert source["n_cues"] == 6 and source["span"] == [0.0, 29.0]
    assert source["coverage"] == pytest.approx(0.4)
    assert notes == source["notes"] == []


def test_result_from_file_reports_why_it_refused(tmp_path):
    """拒绝返回原因而非异常，是否回退由调用方按显式或自动选择决定。"""
    path = tmp_path / "lecture.ko.srt"
    path.write_text(_srt(n=2), encoding="utf-8")
    result, notes = sub.result_from_file(path, duration=60.0, kind="sidecar")
    assert result is None
    assert len(notes) == 1 and "仅有 2 条" in notes[0]

    other = tmp_path / "lecture.ass"
    other.write_text("[Script Info]", encoding="utf-8")
    result, notes = sub.result_from_file(other, duration=60.0, kind="explicit")
    assert result is None and ".ass" in notes[0]


# 显式字幕：质量拒绝降为报告。
def test_named_file_is_used_even_when_the_quality_checks_would_refuse(tmp_path):
    """用户 --transcript 明确选择的可解析文件，即使质量阈值未通过仍使用，并记录问题。"""
    path = tmp_path / "lecture.ko.srt"
    # 60 秒视频只覆盖 6 秒，覆盖率 0.1，模拟疑似 forced。
    path.write_text(_srt(n=6, step=1.0, length=1.0), encoding="utf-8")

    refused, why = sub.result_from_file(path, duration=60.0, kind="sidecar")
    assert refused is None, "自动选择时仍须拒绝"
    assert "覆盖" in why[0]

    used, notes = sub.result_from_file(path, duration=60.0, kind="explicit",
                                       enforce_quality=False)
    assert used is not None
    assert len(used["segments"]) == 6
    # 保留质量原因，便于仅凭产物追溯。
    waived = [n for n in notes if n.startswith(sub.WAIVED)]
    assert len(waived) == 1 and "覆盖" in waived[0]
    assert used["source"]["notes"] == notes


def test_named_file_with_no_cues_is_still_refused(tmp_path):
    """零字幕句是无可用内容，必须拒绝，不是假装有效的空转录。"""
    path = tmp_path / "empty.ko.srt"
    path.write_text("", encoding="utf-8")

    result, notes = sub.result_from_file(path, duration=60.0, kind="explicit",
                                         enforce_quality=False)
    assert result is None
    assert any("没有任何对白" in n for n in notes), notes


def test_result_carries_the_encoding_and_parser_notes(tmp_path):
    path = tmp_path / "lecture.smi"
    doc = ["<SAMI><BODY>"]
    for i in range(6):
        doc.append(f"<SYNC Start={i * 5000}><P Class=KRCC>\ub300\uc0ac {i}")
        doc.append(f"<SYNC Start={i * 5000 + 4000}><P Class=KRCC>&nbsp;")
    doc.append("</BODY></SAMI>")
    path.write_bytes("\n".join(doc).encode("cp949"))

    result, notes = sub.result_from_file(path, duration=60.0, kind="sidecar")
    assert result is not None
    assert result["model"] == "smi"
    assert any("cp949" in n for n in notes), notes
    assert result["source"]["notes"] == notes


def test_source_is_assembled_by_the_shared_builder():
    """source 仅由 subtitles.base 组装，避免不同来源字段漂移。"""
    cues, _ = sub.parse(_srt(), "srt")
    result, _ = sub.result_from_cues(cues, 60.0, kind="sidecar", fmt="srt")
    assert set(result["source"]) == set(base.build_source("none"))
    assert not hasattr(sub, "make_source"), "重复维护了 base.build_source"
    assert not hasattr(sub, "SOURCE_KINDS"), "重复维护了 base.SOURCE_KINDS"
    with pytest.raises(ValueError):
        # 非法来源拼写由 build_source 拒绝，不能静默写入产物。
        sub.result_from_cues(cues, 60.0, kind="subtitle", fmt="srt")


def test_embedded_track_goes_through_the_same_gate():
    """内置字幕与旁挂共用验证和组装标准。"""
    cues, _ = sub.parse(_srt(), "srt")
    result, notes = sub.result_from_cues(cues, 60.0, kind="embedded", fmt="srt",
                                         track=2, language="ko")
    assert result["source"]["track"] == 2 and result["source"]["path"] is None
    assert result["source"]["language"] == "ko"
    assert notes == []

    bad, notes = sub.result_from_cues(cues[:2], 60.0, kind="embedded", fmt="srt", track=2)
    assert bad is None and "仅有 2 条" in notes[0]
