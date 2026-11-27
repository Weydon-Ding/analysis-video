"""测试来源 URL 读取与验证。只接受真正的 http/https 地址，任何损坏输入均不抛异常。容器由 PyAV 构造，不依赖外部 ffmpeg；兼顾不同容器对元数据键大小写及保留行为的差异。"""
import json
from pathlib import Path

import av
import numpy as np
import pytest

from analysis_video import origin

WEBPAGE = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
ORIGINAL = "https://youtu.be/dQw4w9WgXcQ"
DIRECT = "https://rr3---sn-abc.googlevideo.com/videoplayback?expire=1"


def _make_video(path: Path, metadata: dict[str, str] | None = None) -> None:
    """构造带元数据的三帧 MKV，只测试头部标签。"""
    with av.open(str(path), "w") as out:
        out.metadata.update(metadata or {})
        stream = out.add_stream("libx264", rate=10)
        stream.width, stream.height, stream.pix_fmt = 64, 36, "yuv420p"
        for i in range(3):
            frame = av.VideoFrame.from_ndarray(
                np.zeros((36, 64, 3), dtype=np.uint8), format="rgb24")
            frame.pts = i
            for packet in stream.encode(frame):
                out.mux(packet)
        for packet in stream.encode(None):
            out.mux(packet)


def _write_info(path: Path, payload: dict) -> None:
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")


@pytest.fixture
def video(tmp_path) -> Path:
    """构造无来源 URL 的视频，各测试自行加入目标信息。"""
    path = tmp_path / "\uac15\uc758.mkv"
    _make_video(path)
    return path


# ─── info.json ───────────────────────────────────────────────────────────
@pytest.mark.parametrize("key", origin.INFO_JSON_KEYS)
def test_info_json_url_keys(video, key):
    """三个 URL 字段都应支持，适配不同 yt-dlp 版本与提取器。"""
    _write_info(video.with_suffix(".info.json"), {key: WEBPAGE})

    assert origin.resolve(video) == {
        "path": str(video.resolve()), "url": WEBPAGE,
        "url_from": origin.FROM_INFO_JSON}


def test_info_json_key_priority(video):
    """webpage_url 优先于 original_url，再优先于可能过期的媒体直链 url。"""
    _write_info(video.with_suffix(".info.json"),
                {"url": DIRECT, "original_url": ORIGINAL, "webpage_url": WEBPAGE})

    assert origin.resolve(video)["url"] == WEBPAGE

    _write_info(video.with_suffix(".info.json"), {"url": DIRECT, "original_url": ORIGINAL})

    assert origin.resolve(video)["url"] == ORIGINAL


def test_info_json_beside_full_filename(video):
    """支持完整视频文件名后的 info.json，与字幕旁挂规则一致。"""
    _write_info(video.parent / (video.name + ".info.json"), {"webpage_url": WEBPAGE})

    assert origin.resolve(video)["url"] == WEBPAGE


def test_full_filename_form_wins_over_stem_form(video):
    """完整文件名候选优先于主干候选，避免误用同名其他格式视频的来源。"""
    _write_info(video.with_suffix(".info.json"), {"webpage_url": ORIGINAL})
    _write_info(video.parent / (video.name + ".info.json"), {"webpage_url": WEBPAGE})

    assert origin.resolve(video)["url"] == WEBPAGE


def test_broken_info_json_falls_back_to_no_url(video):
    """损坏 JSON 视为无 URL，不抛异常阻止 GUI。"""
    video.with_suffix(".info.json").write_text("{ \uc774\uac74 JSON\uc774 \uc544\ub2c8\ub2e4", encoding="utf-8")

    assert origin.resolve(video) == {
        "path": str(video.resolve()), "url": None, "url_from": None}


def test_info_json_that_is_not_an_object(video):
    """顶层数组不是预期对象，不能直接调用 get。"""
    video.with_suffix(".info.json").write_text("[1, 2, 3]", encoding="utf-8")

    assert origin.resolve(video)["url"] is None


def test_info_json_with_non_string_url(video):
    """数字或 null 不能强转成 URL 字符串。"""
    _write_info(video.with_suffix(".info.json"), {"webpage_url": None, "url": 42})

    assert origin.resolve(video)["url"] is None


def test_unreadable_info_json_is_skipped(video):
    """候选路径是目录导致读取失败时，不向外抛 OSError。"""
    (video.parent / (video.stem + ".info.json")).mkdir()
    _write_info(video.parent / (video.name + ".info.json"), {"webpage_url": WEBPAGE})

    assert origin.resolve(video)["url"] == WEBPAGE


# 容器元数据。
@pytest.mark.parametrize("key", origin.CONTAINER_KEYS)
def test_container_metadata_keys(tmp_path, key):
    """读取 PURL、comment、WWW，比较键名时忽略大小写。"""
    path = tmp_path / "\uac15\uc758.mkv"
    _make_video(path, {key: WEBPAGE})

    assert origin.resolve(path) == {
        "path": str(path.resolve()), "url": WEBPAGE,
        "url_from": origin.FROM_CONTAINER}


def test_container_key_priority(tmp_path):
    """专用来源字段 PURL 优于自由文本 comment。"""
    path = tmp_path / "\uac15\uc758.mkv"
    _make_video(path, {"PURL": WEBPAGE, "comment": ORIGINAL})

    assert origin.resolve(path)["url"] == WEBPAGE


def test_comment_that_is_not_a_url(tmp_path):
    """comment 的制作备注不能被当作 URL。"""
    path = tmp_path / "\uac15\uc758.mkv"
    _make_video(path, {"comment": "2026 \ubd04\ud559\uae30 3\uc8fc\ucc28 \ub179\ud654\ubcf8"})

    assert origin.resolve(path)["url"] is None


def test_comment_with_url_inside_a_sentence(tmp_path):
    """包含 URL 的整句话不等于 URL，不能将尾部文字传给浏览器。"""
    path = tmp_path / "\uac15\uc758.mkv"
    _make_video(path, {"comment": f"\ubc1b\uc740 \uacf3: {WEBPAGE} \ucc38\uace0"})

    assert origin.resolve(path)["url"] is None


def test_no_url_anywhere(video):
    """无来源时仅返回路径，不猜测。"""
    assert origin.resolve(video) == {
        "path": str(video.resolve()), "url": None, "url_from": None}


def test_info_json_wins_and_container_is_never_opened(video, monkeypatch):
    """旁挂来源命中后不打开容器，避免多余解复用开销。"""
    _make_video(video, {"PURL": ORIGINAL})     # 容器内也有 URL。
    _write_info(video.with_suffix(".info.json"), {"webpage_url": WEBPAGE})

    def boom(*args, **kwargs):
        raise AssertionError("info.json 已命中，仍打开了容器")

    monkeypatch.setattr(av, "open", boom)

    assert origin.resolve(video)["url"] == WEBPAGE


# 不安全或无效的值。
DANGEROUS = [
    "file:///etc/passwd",                       # 本地文件协议可能打开本机文件。
    "javascript:alert(document.cookie)",         # 脚本协议可能执行代码。
    "data:text/html,<script>alert(1)</script>",  # 内联文档注入。
    "vbscript:msgbox(1)",
    "ftp://example.com/x",                      # 不在协议白名单。
    "www.example.com/watch",                    # 缺少协议，不自动补全。
    "http://",                                  # 缺少主机名。
    "https:///path",
    "\uadf8\ub0e5 \uae00\uc790",
    "",
    "   ",
]


@pytest.mark.parametrize("value", DANGEROUS)
def test_dangerous_or_malformed_values_are_rejected(tmp_path, value):
    """info.json 与容器必须使用相同验证标准，不能留下旁路。"""
    path = tmp_path / "\uac15\uc758.mkv"
    _make_video(path, {"comment": value})
    _write_info(path.with_suffix(".info.json"), {"webpage_url": value})

    assert origin.resolve(path) == {
        "path": str(path.resolve()), "url": None, "url_from": None}


def test_scheme_case_does_not_matter(tmp_path):
    """协议大小写不应绕过检查，也不应误拒合法 URL。"""
    path = tmp_path / "\uac15\uc758.mkv"
    _write_info(path.with_suffix(".info.json"), {"webpage_url": "HTTPS://EXAMPLE.COM/a"})
    _make_video(path)

    assert origin.resolve(path)["url"] == "HTTPS://EXAMPLE.COM/a"

    _write_info(path.with_suffix(".info.json"), {"webpage_url": "JavaScript:alert(1)"})

    assert origin.resolve(path)["url"] is None


def test_surrounding_whitespace_is_trimmed(tmp_path):
    """首尾空白与换行不属于 URL 内容。"""
    path = tmp_path / "\uac15\uc758.mkv"
    _make_video(path)
    _write_info(path.with_suffix(".info.json"), {"webpage_url": f"  {WEBPAGE}\n"})

    assert origin.resolve(path)["url"] == WEBPAGE


# 异常输入不得导致崩溃。
def test_non_media_file_does_not_raise(tmp_path):
    """非视频文件也应返回来源未知，媒体有效性不在此判断。"""
    path = tmp_path / "\uae68\uc9c4.mkv"
    path.write_bytes(b"not a container")

    assert origin.resolve(path) == {
        "path": str(path.resolve()), "url": None, "url_from": None}


def test_missing_file_still_reports_a_path(tmp_path):
    """文件不存在仍填路径，供 GUI 显示及定位。"""
    path = tmp_path / "\uc5c6\ub294\uc601\uc0c1.mkv"

    result = origin.resolve(path)

    assert Path(result["path"]).is_absolute()
    assert Path(result["path"]).name == path.name
    assert (result["url"], result["url_from"]) == (None, None)


def test_relative_path_becomes_absolute(video, monkeypatch):
    """相对输入也返回绝对路径，与 manifest 的 resolve 规则一致。"""
    monkeypatch.chdir(video.parent)

    result = origin.resolve(Path(video.name))

    assert Path(result["path"]).is_absolute()
    assert result["path"] == str(video.resolve())
