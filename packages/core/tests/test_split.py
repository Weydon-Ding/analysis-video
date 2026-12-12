"""测试重封装后视频帧一一对应，尤其不能因 dts=None 丢掉 B 帧视频首包。按命名字段访问 SplitResult，避免字段扩展破坏位置解包。"""
from pathlib import Path

import av
import numpy as np
import pytest

from analysis_video import media, split
from analysis_video import subtitles as sub


def _make_video(path: Path, fps: int = 10, seconds: float = 4.0) -> None:
    """默认 x264 的 H.264 含 B 帧，首包 dts 可为 None。"""
    with av.open(str(path), "w") as out:
        vs = out.add_stream("libx264", rate=fps)
        vs.width, vs.height, vs.pix_fmt = 320, 180, "yuv420p"
        for i in range(int(seconds * fps)):
            arr = np.full((180, 320, 3), 200, dtype=np.uint8)
            arr[40:120, (i * 7) % 240:(i * 7) % 240 + 60] = 30
            frame = av.VideoFrame.from_ndarray(arr, format="rgb24")
            frame.pts = i
            for p in vs.encode(frame):
                out.mux(p)
        for p in vs.encode(None):
            out.mux(p)


SRT_FIXTURE = """1
00:00:00,500 --> 00:00:01,500
\uccab \ub300\uc0ac\uc785\ub2c8\ub2e4

2
00:00:02,000 --> 00:00:03,000
\ub450 \ubc88\uc9f8 \ub300\uc0ac

3
00:00:03,200 --> 00:00:03,900
\uc138 \ubc88\uc9f8
"""

# ASS 样本涵盖覆盖标签、转义、矢量绘图和标记，验证 split 自身的载荷清理。
ASS_FIXTURE = '[Script Info]\nScriptType: v4.00+\n\n[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\nStyle: Default,Arial,20,&H00FFFFFF,&H000000FF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,2,0,2,10,10,10,1\n\n[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\nDialogue: 0,0:00:00.50,0:00:01.50,Default,,0,0,0,,{\\an8}\uccab \ub300\uc0ac\uc785\ub2c8\ub2e4\nDialogue: 0,0:00:02.00,0:00:03.00,Default,,0,0,0,,{\\i1}\ub458\uc9f8{\\i0}\\N\uc904\ubc14\uafc8\\h\ub05d\nDialogue: 0,0:00:03.20,0:00:03.90,Default,,0,0,0,,{\\p1}m 0 0 l 100 0 100 100{\\p0}\nDialogue: 0,0:00:04.00,0:00:04.50,Default,,0,0,0,,a &lt; b \uadf8\ub9ac\uace0 List<T>\n'


def _make_video_with_subtitles(path: Path, source: str, *, disposition: int,
                               language: str | None = None,
                               suffix: str = ".srt") -> None:
    """仅用 PyAV 构造含字幕 MKV，保证跨平台测试不依赖 ffmpeg CLI。通过字幕文件解复用及流模板复制包，避免字幕编码器不可用。"""
    # 中间字幕放在子目录，使用后删除，避免被后续测试误认旁挂字幕而掩盖内置轨路径。
    staging = path.parent / "_sub_source"
    staging.mkdir(exist_ok=True)
    srt_path = staging / f"{path.stem}{suffix}"
    srt_path.write_text(source, encoding="utf-8")
    with av.open(str(srt_path)) as sub_in:
        sub_stream = sub_in.streams.subtitles[0]
        with av.open(str(path), "w") as out:
            vs = out.add_stream("libx264", rate=10)
            vs.width, vs.height, vs.pix_fmt = 320, 180, "yuv420p"
            sub_out = out.add_stream_from_template(sub_stream)
            sub_out.disposition = disposition
            if language:
                sub_out.metadata["language"] = language
            for i in range(40):
                arr = np.full((180, 320, 3), 200, dtype=np.uint8)
                frame = av.VideoFrame.from_ndarray(arr, format="rgb24")
                frame.pts = i
                for p in vs.encode(frame):
                    out.mux(p)
            for p in vs.encode(None):
                out.mux(p)
            for pkt in sub_in.demux(sub_stream):
                if pkt.size == 0:
                    continue
                pkt.stream = sub_out
                out.mux(pkt)
    srt_path.unlink()
    staging.rmdir()


@pytest.fixture
def source(tmp_path) -> Path:
    p = tmp_path / "src.mkv"
    _make_video(p)
    return p


def test_remux_preserves_every_frame(source, tmp_path):
    res = split.split_media(source, tmp_path / "out")

    original = [t for t, _ in media.decode_gray_frames(source)]
    remuxed = [t for t, _ in media.decode_gray_frames(res.video)]

    assert len(remuxed) == len(original), "重封装不能丢帧"
    assert remuxed[0] == pytest.approx(original[0], abs=0.01), "保留首帧"
    assert remuxed[-1] == pytest.approx(original[-1], abs=0.01), "保留末帧"


def test_remux_has_no_audio(source, tmp_path):
    res = split.split_media(source, tmp_path / "out")
    with av.open(str(res.video)) as c:
        assert not c.streams.audio, "video.mkv 应无音轨"


def test_silent_video_returns_no_audio(source, tmp_path):
    out = tmp_path / "out"
    res = split.split_media(source, out)
    assert res.has_audio is False, "无音轨输入应返回 has_audio=False"
    assert res.video.exists()


def test_split_never_writes_an_audio_file(source, tmp_path):
    """验证不生成任何中间音频文件，而非只检查 audio.wav 名称。Whisper 直接读原容器，中间音频无必要且占空间。"""
    out = tmp_path / "out"
    split.split_media(source, out)

    assert not (out / "audio.wav").exists()
    assert sorted(p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file()) == [
        "cache/video.mkv",
    ]


def test_video_without_subtitles_reports_empty_list(source, tmp_path):
    """无字幕时返回 []，不是 None；区分已检查但不存在与尚未检查。"""
    out = tmp_path / "out"
    res = split.split_media(source, out)
    assert res.subtitles == []
    assert not (out / split.SUBS_DIRNAME).exists(), \
        "无字幕时不创建 subs/ 目录"


def test_text_track_is_rewritten_as_srt(tmp_path):
    """所有文本轨统一生成 SRT，按容器流索引命名以便追溯。"""
    src = tmp_path / "with_subs.mkv"
    _make_video_with_subtitles(src, SRT_FIXTURE, disposition=split.DISP_DEFAULT,
                               language="kor")
    out = tmp_path / "out"
    res = split.split_media(src, out)

    assert len(res.subtitles) == 1
    entry = res.subtitles[0]
    assert entry["skipped"] is None
    assert entry["default"] is True and entry["forced"] is False
    assert entry["language"] == "kor"
    assert entry["format"] == split.SUBS_FORMAT
    assert entry["n_cues"] == 3
    assert Path(entry["path"]) == out / split.SUBS_DIRNAME / f"track{entry['track']}.srt"

    text = Path(entry["path"]).read_text(encoding="utf-8")
    assert "\uccab \ub300\uc0ac\uc785\ub2c8\ub2e4" in text and "\uc138 \ubc88\uc9f8" in text
    assert "00:00:00,500 --> 00:00:01,500" in text, "须保留原始字幕时间"


def test_forced_track_is_listed_but_not_extracted(tmp_path):
    """forced 轨不提取，但保留清单和原因，便于解释回退 Whisper。"""
    src = tmp_path / "forced.mkv"
    _make_video_with_subtitles(src, SRT_FIXTURE, disposition=split.DISP_FORCED)
    out = tmp_path / "out"
    res = split.split_media(src, out)

    assert len(res.subtitles) == 1, "未提取轨道也须保留在清单"
    entry = res.subtitles[0]
    assert entry["forced"] is True
    assert entry["skipped"] and "强制字幕" in entry["skipped"]
    assert entry["path"] is None and entry["n_cues"] == 0
    assert not (out / split.SUBS_DIRNAME).exists(), \
        "无可提取轨道时不创建 subs/"


class _FakeRect:
    """split 只读取字幕 rect 的 dialogue。"""

    def __init__(self, dialogue: str | bytes) -> None:
        self.dialogue = dialogue


@pytest.mark.parametrize("payload, expected", [
    # 普通花括号可能是教程代码，必须保留。
    ("if (n > 0) {return x;}", "if (n > 0) {return x;}"),
    ('\uc124\uc815\uc740 { "key": 1 } \ud615\ud0dc\uc785\ub2c8\ub2e4', '\uc124\uc815\uc740 { "key": 1 } \ud615\ud0dc\uc785\ub2c8\ub2e4'),
    # 只删除左花括号后紧跟反斜杠的 ASS 覆盖块。
    ('{\\an8}\uc704\uce58 \uc9c0\uc815 \ub300\uc0ac', "\uc704\uce58 \uc9c0\uc815 \ub300\uc0ac"),
    ('{\\i1}\uae30\uc6b8\uc784{\\i0} \ub4a4', "\uae30\uc6b8\uc784 \ub4a4"),
    (r"{\an8}", ""),                        # 只有覆盖标签时不算对白。
    (r"{\p1}m 0 0 l 100 0{\p0}", ""),       # 矢量绘图坐标不是对白。
    (r"前文{\p1}m 0 0 l 100 0{\p0}后文", "前文后文"),
    (r"前文{\p2}m 0 0", "前文"),
    (r"{\p1}m 0 0{\rDefault}真实对白", "真实对白"),
    (r"{\pos(10,20)\pbo12}位置设置", "位置设置"),
    ("坐标示例 m 0 0 l 100 0", "坐标示例 m 0 0 l 100 0"),
    ('\uccab \uc904\\N\ub458\uc9f8 \uc904', "\uccab \uc904\n\ub458\uc9f8 \uc904"),   # 保留句内硬换行。
    (r"a\hb", "a b"),                       # 固定宽度空格。
    # 与旁挂共用标签清理规则，保留不等式和泛型；此处不解码实体，留给转录读取端一次处理。
    ("<i>\uae30\uc6b8\uc784</i>\uacfc List<T>, a &lt; b", "\uae30\uc6b8\uc784\uacfc List<T>, a &lt; b"),
])
def test_rect_text_strips_only_ass_overrides(payload, expected):
    """直接测试 split 保留非覆盖花括号，避免 PyAV 先删掉内容而掩盖规则；str 和 bytes 两种载荷都覆盖。"""
    assert split._rect_text(_FakeRect(payload)) == expected
    assert split._rect_text(_FakeRect(payload.encode("utf-8"))) == expected


@pytest.mark.parametrize("as_bytes", [False, True])
@pytest.mark.parametrize("text, expected", [
    (r"{\p1}m 0 0 l 100 0{\p0}", ""),
    (r"前文{\p1}m 0 0 l 100 0{\p0}后文,保留逗号", "前文后文,保留逗号"),
])
def test_rect_text_uses_original_ass_before_pyav_discards_drawing_tags(as_bytes, text, expected):
    rect = _FakeRect("m 0 0 l 100 0")  # PyAV's already-stripped dialogue is lossy.
    rect.ass = "0,0,Default,,0,0,0,," + text
    if as_bytes:
        rect.ass = rect.ass.encode("utf-8")
    assert split._rect_text(rect) == expected


def test_ass_track_drops_markup_but_keeps_dialogue(tmp_path):
    """真实 ASS 轨路径应去样式、保留对白；纯绘图不算字幕句，避免污染文本和虚增覆盖率。"""
    src = tmp_path / "styled.mkv"
    _make_video_with_subtitles(src, ASS_FIXTURE, disposition=split.DISP_DEFAULT,
                               suffix=".ass")
    out = tmp_path / "out"
    res = split.split_media(src, out)

    assert len(res.subtitles) == 1
    entry = res.subtitles[0]
    assert entry["skipped"] is None
    assert entry["n_cues"] == 3, "纯绘图 rect 不是字幕句"

    text = Path(entry["path"]).read_text(encoding="utf-8")
    assert "{" not in text and "m 0 0 l" not in text, "样式和坐标不能留在产物"
    assert "\uccab \ub300\uc0ac\uc785\ub2c8\ub2e4" in text
    assert "\ub458\uc9f8\n\uc904\ubc14\uafc8 \ub05d" in text, r"ASS 换行与空格转义应正确展开"
    assert "a &lt; b \uadf8\ub9ac\uace0 List<T>" in text, \
        "此处不解实体，由读取端处理一次"

    # 真实经过 split 写入、subtitles 读取的两次清理，验证实体只解码一次，不把字面标签变成真正标签而删除。
    cues, _ = sub.parse(text, "srt")
    assert any("a < b \uadf8\ub9ac\uace0 List<T>" in c.text for c in cues), \
        "重新读取后实体恰好解码一次"
