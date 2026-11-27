"""离屏测试来源行文字、按钮、参数和剪贴板。不真正启动文件管理器，只验证无 shell 且路径作为完整参数；实际窗口定位需交互核查。"""
import json
import sys
import types
from pathlib import Path

import pytest
from analysis_video import STATE_SCHEMA
from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtTest import QTest

from analysis_video_gui import origin
from analysis_video_gui.i18n import tr
from analysis_video_gui.session import Session
from analysis_video_gui.windows.hub import (ROW_ORIGIN, ROW_SUBTITLE, ROW_VIDEO,
                                           HubWindow)

URL = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"


def _write_state(out_dir: Path, video: Path, subtitle: Path | None) -> None:
    """构造核心格式 state，包括源文件已移动但路径仍保存的场景。"""
    source = {"path": str(video),
              "size": video.stat().st_size if video.exists() else 0}
    if subtitle is not None:
        source["subtitle"] = {"path": str(subtitle), "size": subtitle.stat().st_size}
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "state.json").write_text(
        json.dumps({"schema": STATE_SCHEMA, "stages": {}, "source": source}),
        encoding="utf-8")


def _resolver(monkeypatch, result) -> list[Path]:
    """模拟 origin.resolve 契约并记录输入路径，只测试 GUI 展示；实际来源读取由核心测试覆盖。通过 sys.modules 注入以隔离核心版本。"""
    asked: list[Path] = []
    module = types.ModuleType("analysis_video.origin")

    def resolve(path):
        asked.append(Path(path))
        return result

    module.resolve = resolve
    monkeypatch.setitem(sys.modules, "analysis_video.origin", module)
    return asked


def _shown(row) -> bool:
    """判断行是否被展示；不能仅用依赖父窗口显示状态的 isVisible。"""
    return not row._value.isHidden()


@pytest.fixture
def hub_of(video_av, tmp_path, qapp, pump):
    """先安装来源模拟，再创建并显示控制中心，使布局尺寸和点击坐标有效。"""
    sessions = []

    def build(source: Path | None = None, subtitle: Path | None = None) -> HubWindow:
        out_dir = tmp_path / f"out{len(sessions)}.analysis"
        _write_state(out_dir, source or video_av, subtitle)
        session = Session(video_av, out_dir)
        sessions.append(session)
        hub = HubWindow(session)
        hub.show()
        pump(0.2)
        return hub

    yield build
    for s in sessions:
        s.engine.shutdown()


def test_without_a_url_the_origin_row_is_the_local_file(monkeypatch, hub_of, video_av):
    _resolver(monkeypatch, None)
    hub = hub_of()

    row = hub._rows[ROW_ORIGIN]
    assert row._value.full_text() == str(video_av)
    assert row._button.isEnabled()
    assert row._button.text() == tr(origin.REVEAL_LABEL_KEY)
    assert str(video_av) in row._value.toolTip()
    assert tr("hub.loc.copy_hint") in row._value.toolTip()
    # 当场说明为何显示路径而非 URL。
    assert tr("hub.loc.no_url") in row._value.toolTip()
    assert not _shown(hub._rows[ROW_VIDEO]), "无需重复两行显示同一文件"


def test_a_resolved_url_takes_the_origin_row_and_the_file_gets_its_own(
        monkeypatch, hub_of, video_av):
    """网页来源也须保留本地文件入口。"""
    _resolver(monkeypatch, {"url": URL})
    hub = hub_of()

    assert hub._rows[ROW_ORIGIN]._value.full_text() == URL
    assert hub._rows[ROW_ORIGIN]._button.text() == tr("hub.loc.open_url")
    assert hub._rows[ROW_VIDEO]._value.full_text() == str(video_av)
    assert hub._rows[ROW_VIDEO]._button.text() == tr(origin.REVEAL_LABEL_KEY)


def test_the_url_button_opens_a_browser(monkeypatch, hub_of):
    _resolver(monkeypatch, {"url": URL})
    hub = hub_of()
    opened = []
    monkeypatch.setattr(origin.QDesktopServices, "openUrl",
                        lambda url: opened.append(url.toString()))

    hub._rows[ROW_ORIGIN]._button.click()

    assert opened == [URL]


def test_the_file_button_reveals_instead_of_opening(monkeypatch, hub_of, video_av):
    """不能通过 file URL 启动播放器，需求是定位文件。"""
    _resolver(monkeypatch, None)
    hub = hub_of()
    calls, opened = [], []
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(origin.subprocess, "run",
                        lambda argv, **kw: calls.append((argv, kw)))
    monkeypatch.setattr(origin.QDesktopServices, "openUrl", opened.append)

    hub._rows[ROW_ORIGIN]._button.click()

    assert calls == [(["open", "-R", str(video_av)], {"check": False})]
    assert not opened, "不能误用打开文件路径启动播放器"


@pytest.mark.parametrize("platform,argv", [
    ("darwin", ["open", "-R", "{p}"]),
    # Explorer 的逗号后不能加空格或拆分参数。
    ("win32", ["explorer", "/select,{p}"]),
])
def test_reveal_hands_the_path_over_as_one_argument(monkeypatch, tmp_path, platform, argv):
    """路径含空格和引号仍以参数列表传递，不解释为 shell 语法。"""
    path = tmp_path / "a b'c $d" / "lec ture.mkv"
    path.parent.mkdir()
    path.write_bytes(b"x")
    calls = []
    monkeypatch.setattr(sys, "platform", platform)
    monkeypatch.setattr(origin.subprocess, "run",
                        lambda a, **kw: calls.append((a, kw)))

    origin.reveal(path)

    (sent, kwargs), = calls
    assert sent == [a.format(p=path) for a in argv]
    assert kwargs.get("shell") is not True


def test_linux_has_no_reveal_so_it_opens_the_parent_folder(monkeypatch, tmp_path):
    """Linux 无统一选中文件接口，打开父目录。"""
    path = tmp_path / "lecture.mkv"
    path.write_bytes(b"x")
    calls, opened = [], []
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(origin.subprocess, "run",
                        lambda a, **kw: calls.append(a))
    monkeypatch.setattr(origin.QDesktopServices, "openUrl",
                        lambda url: opened.append(url.toLocalFile()))

    origin.reveal(path)

    assert [Path(value) for value in opened] == [tmp_path]
    assert not calls, "Linux 无统一 reveal 命令"


def test_clicking_the_path_copies_it_and_the_status_line_says_so(
        monkeypatch, hub_of, video_av, pump):
    _resolver(monkeypatch, None)
    hub = hub_of()
    QGuiApplication.clipboard().setText("")
    copied = tr("hub.loc.copied", name=tr("hub.loc.origin"))

    QTest.mouseClick(hub._rows[ROW_ORIGIN]._value, Qt.MouseButton.LeftButton)

    assert QGuiApplication.clipboard().text() == str(video_av)
    assert hub._status.text() == copied, "复制后应反馈，否则无法知道是否生效"
    # 复制反馈结束后恢复摘要，不能永久覆盖。
    pump(2.4)
    assert hub._status.text() != copied


def test_a_core_without_the_resolver_says_so_rather_than_pretending(monkeypatch, hub_of):
    """区分没有 URL 与解析器不可用；模拟 ImportError 验证不同提示。"""
    monkeypatch.setitem(sys.modules, "analysis_video.origin", None)
    hub = hub_of()

    row = hub._rows[ROW_ORIGIN]
    assert row._value.full_text() == tr("hub.loc.no_resolver")
    assert not row._button.isEnabled()
    assert row._button.toolTip() == tr("hub.loc.no_resolver")
    assert _shown(hub._rows[ROW_VIDEO]), "仍须保留视频文件入口"

    QGuiApplication.clipboard().setText("keep")
    QTest.mouseClick(row._value, Qt.MouseButton.LeftButton)
    assert QGuiApplication.clipboard().text() == "keep", \
        "说明文字不是路径，不应提供复制动作"


def test_a_file_that_is_gone_disables_the_button_and_says_why(
        monkeypatch, hub_of, tmp_path):
    """源文件移动后保留路径，但禁用无效定位按钮。"""
    asked = _resolver(monkeypatch, {"url": URL})
    gone = tmp_path / "moved-away" / "lecture.mkv"
    hub = hub_of(source=gone)

    row = hub._rows[ROW_ORIGIN]
    assert row._value.full_text() == str(gone), "保留原路径帮助找回文件"
    assert not row._button.isEnabled()
    assert row._button.toolTip() == tr("hub.loc.gone")
    # 无源文件时不请求旁挂来源解析。
    assert asked == [], "不存在的文件不应调用来源解析"


def test_the_subtitle_row_shows_which_file_was_transcribed(monkeypatch, hub_of, tmp_path):
    """显示实际使用的字幕，帮助解释结果。"""
    _resolver(monkeypatch, None)
    srt = tmp_path / "lecture.ko.srt"
    srt.write_text("1\n00:00:00,000 --> 00:00:01,000\n\uc548\ub155\n", encoding="utf-8")
    hub = hub_of(subtitle=srt)

    row = hub._rows[ROW_SUBTITLE]
    assert _shown(row)
    assert row._value.full_text() == str(srt)
    assert row._button.isEnabled()
    assert row._button.text() == tr(origin.REVEAL_LABEL_KEY)


def test_without_a_subtitle_there_is_no_empty_row(monkeypatch, hub_of):
    _resolver(monkeypatch, None)
    hub = hub_of()

    assert not _shown(hub._rows[ROW_SUBTITLE])


@pytest.mark.parametrize("url", ["file:///etc/passwd", "javascript:alert(1)",
                                 "ftp://host/x.mkv", ""])
def test_only_web_urls_are_offered(monkeypatch, tmp_path, url):
    """openUrl 可调用协议处理器，因此必须验证 URL 协议。"""
    _resolver(monkeypatch, {"url": url})

    assert origin.source_url(tmp_path / "lecture.mkv") is None


def test_a_web_url_passes_through(monkeypatch, tmp_path):
    _resolver(monkeypatch, {"url": URL})

    assert origin.source_url(tmp_path / "lecture.mkv") == URL


def test_a_long_path_is_shortened_in_the_middle_but_kept_whole_in_the_tooltip(
        monkeypatch, hub_of):
    """长路径不能撑大窗口，完整内容仍可获取。"""
    _resolver(monkeypatch, None)
    long_path = Path("/Users/uhd/" + "some-long-directory/" * 12 + "lecture.mkv")
    hub = hub_of(source=long_path)

    label = hub._rows[ROW_ORIGIN]._value
    assert label.full_text() == str(long_path)
    assert label.text() != label.full_text()
    assert "…" in label.text()
    assert label.text().endswith(".mkv"), "中间省略须保留文件名"
    assert str(long_path) in label.toolTip()


def test_a_long_path_does_not_widen_the_hub(monkeypatch, hub_of):
    """标签 sizeHint 不能成为窗口不可缩小的最小宽度。"""
    _resolver(monkeypatch, None)
    short = hub_of(source=Path("/tmp/a.mkv"))
    long_ = hub_of(source=Path("/tmp/" + "long-directory/" * 30 + "a.mkv"))

    assert long_.minimumSizeHint().width() == short.minimumSizeHint().width()
