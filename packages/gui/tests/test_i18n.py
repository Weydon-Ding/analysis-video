"""本地化回归检查目录完整性与所有窗口切换，防止原始键显示或某窗口漏掉 retranslate。"""
import re
from string import Formatter
from pathlib import Path

from analysis_video_gui import i18n, origin
from analysis_video_gui.i18n.catalog import CATALOG
from analysis_video_gui.session import (MARK_KINDS, REGISTRY, Session, mark_label,
                                        source_label)
from analysis_video_gui.windows import ChildWindow
from analysis_video_gui.windows.hub import HubWindow
from analysis_video_gui.windows.timeline import LANE_TICK_KEYS, TOOLS, _lane_ticks

SRC = Path(__file__).resolve().parents[1] / "src" / "analysis_video_gui"
ALL_WINDOWS = [wid for wid, _ in REGISTRY]


def test_chinese_placeholders_match_english():
    def fields(text):
        return sorted((name, spec, conv) for _, name, spec, conv in Formatter().parse(text)
                      if name is not None)
    for key, entry in CATALOG.items():
        assert fields(entry["zh"]) == fields(entry["en"]), key


def test_legacy_language_setting_migrates_to_chinese(monkeypatch):
    from analysis_video_gui.settings import app_settings
    settings = app_settings()
    before = settings.value(i18n.SETTINGS_KEY)
    try:
        settings.setValue(i18n.SETTINGS_KEY, "ko")
        settings.sync()
        monkeypatch.setattr(i18n, "_system_language", lambda: "ja")
        assert i18n.init() == "zh"
        assert app_settings().value(i18n.SETTINGS_KEY) == "zh"
        assert i18n.tr("hub.language") == "语言"
        i18n.set_language("en")
        assert i18n.set_language("ko")
        assert i18n.current() == "zh"
    finally:
        if before is None:
            settings.remove(i18n.SETTINGS_KEY)
        else:
            settings.setValue(i18n.SETTINGS_KEY, before)
        settings.sync()

# 匹配 tr 的字面键；f-string 动态键需另行完整枚举。
_TR_CALL = re.compile(r"""\btr\(\s*(['"])([A-Za-z0-9_.\-]+)\1""")


def test_every_key_has_every_language():
    holes = {key: [c for c in i18n.CODES if not entry.get(c)]
             for key, entry in CATALOG.items()}
    assert not {k: v for k, v in holes.items() if v}, "有目录键缺少翻译"


def test_source_files_only_use_keys_that_exist():
    unknown = []
    for path in sorted(SRC.rglob("*.py")):
        if path.is_relative_to(SRC / "i18n"):
            continue
        for _quote, key in _TR_CALL.findall(path.read_text(encoding="utf-8")):
            if key not in CATALOG:
                unknown.append(f"{path.relative_to(SRC)}: {key}")
    assert not unknown, f"使用了目录中不存在的键：{unknown}"


def test_dynamic_key_families_are_complete():
    """显式枚举正则无法识别的动态键集合。"""
    for wid, key in REGISTRY:
        assert key in CATALOG, wid
    for kind, key, _default in MARK_KINDS:
        assert key in CATALOG, kind
    for _y, key in LANE_TICK_KEYS:
        assert key in CATALOG, key
    for tool, _accel in TOOLS:
        assert f"tool.{tool}" in CATALOG and f"tool.{tool}.hint" in CATALOG, tool
    for source in ("screen-start", "screen-end", "initial"):
        assert f"source.{source}" in CATALOG, source
    # 所有平台的文件管理器文案都须存在，即使当前平台不使用。
    reveal_keys = ("hub.loc.reveal_macos", "hub.loc.reveal_windows",
                   "hub.loc.reveal_other")
    for key in reveal_keys:
        assert key in CATALOG, key
    assert origin.REVEAL_LABEL_KEY in reveal_keys


def test_unknown_source_falls_back_to_the_raw_value():
    """新检测来源值属于开放集合，不能使显示为空。"""
    i18n.set_language("en")
    assert source_label("screen-end") == "screen end"
    assert source_label("brand-new-source") == "brand-new-source"


def test_tr_switches_formats_and_falls_back():
    i18n.set_language("ja")
    assert i18n.tr("hub.language") == "言語"
    assert "読み込み中 3/9" in i18n.tr("gallery.loading", done=3, total=9)
    assert i18n.tr("no.such.key") == "no.such.key"
    i18n.set_language("en")
    assert i18n.tr("hub.language") == "Language"


def test_mark_label_follows_language():
    i18n.set_language("en")
    assert mark_label("flag") == "GT flags"
    i18n.set_language("ja")
    assert mark_label("flag") == "GT フラグ"


def test_saved_choice_beats_the_system_language(analyzed, qapp, monkeypatch):
    """验证已存选择、系统 UI 语言、英语默认的优先级；用模拟系统检测保证跨机器确定性。"""
    assert i18n._system_language() in (*i18n.CODES, None)

    video, out_dir = analyzed
    session = Session(video, out_dir)
    before = session.settings.value(i18n.SETTINGS_KEY)   # 恢复原设置。
    try:
        monkeypatch.setattr(i18n, "_system_language", lambda: "ja")
        session.settings.remove(i18n.SETTINGS_KEY)
        session.settings.sync()
        assert i18n.init() == "ja", "未选择时使用系统 UI 语言"

        session.set_language("zh")
        assert i18n.init() == "zh", "已保存选择优先于系统"

        session.settings.remove(i18n.SETTINGS_KEY)
        session.settings.sync()
        monkeypatch.setattr(i18n, "_system_language", lambda: None)
        assert i18n.init() == i18n.DEFAULT == "en", "未知系统语言回退英语"
    finally:
        if before is None:
            session.settings.remove(i18n.SETTINGS_KEY)
        else:
            session.settings.setValue(i18n.SETTINGS_KEY, before)
        session.settings.sync()
        session.engine.shutdown()


def test_language_switch_reaches_every_open_window(analyzed, qapp, pump):
    """切换语言须更新全部已打开窗口的标题和内部文字。"""
    video, out_dir = analyzed
    i18n.set_language("zh")     # 中文、英语、日语依次切换。
    session = Session(video, out_dir)
    try:
        hub = HubWindow(session)
        for wid in ALL_WINDOWS:
            session.open_window(wid)
        pump(0.8)
        assert "控制中心" in hub.windowTitle()
        assert session.windows["gallery"]._status.text().startswith("帧")

        session.set_language("en")
        pump(0.5)
        assert "hub" in hub.windowTitle()
        assert hub._save_btn.text() == "Save layout"
        assert hub._checks["compare"].text() == "⑥ Compare report"
        assert "Gallery" in session.windows["gallery"].windowTitle()
        assert "frames" in session.windows["gallery"]._status.text()
        assert "Frames kept" in session.windows["timeline"]._legend_head.text()
        assert "Scrub" in session.windows["timeline"]._tool_buttons["scrub"].text()
        assert session.windows["compare"]._add_btn.text().startswith("Add/remove")
        assert _lane_ticks()[-1][1] == "cut area"

        session.set_language("ja")
        pump(0.5)
        assert "ハブ" in hub.windowTitle()
        assert hub._save_btn.text() == "レイアウト保存"
        assert "ギャラリー" in session.windows["gallery"].windowTitle()
        assert "採用フレーム" in session.windows["timeline"]._legend_head.text()
        assert session.windows["compare"]._add_btn.text().startswith("現在位置")
    finally:
        session.engine.shutdown()


def test_every_window_declares_retranslate(analyzed, qapp, pump):
    """每个窗口须显式实现 retranslate，遗漏则由基类抛错，固定新增窗口契约。"""
    video, out_dir = analyzed
    session = Session(video, out_dir)
    try:
        for wid in ALL_WINDOWS:
            session.open_window(wid)
        pump(0.6)
        for wid, w in session.windows.items():
            assert type(w).retranslate is not ChildWindow.retranslate, \
                f"窗口 {wid} 未声明 retranslate()"
            w.retranslate()   # 实际调用，不能仅有声明而运行失败。
    finally:
        session.engine.shutdown()


def test_language_switch_keeps_the_timeline_zoom(analyzed, qapp, pump):
    """语言切换保留时间线已缩放范围。"""
    video, out_dir = analyzed
    session = Session(video, out_dir)
    try:
        tl = session.open_window("timeline")
        pump(0.6)
        tl.set_zoom(4.0, center=session.store.duration / 2)
        pump(0.3)
        (x0, x1), _ = tl._pw.getViewBox().viewRange()

        session.set_language("ja")
        pump(0.5)
        (nx0, nx1), _ = tl._pw.getViewBox().viewRange()
        assert abs(nx0 - x0) < 0.05 and abs(nx1 - x1) < 0.05, "应保留当前可见时间区间"
        assert "カット面積" in tl._legend_tail.text() or tl.session.store.series is None
    finally:
        session.engine.shutdown()


def test_language_is_remembered_for_the_next_run(analyzed, qapp):
    """验证语言保存与重启读取，避免每次重新选择。"""
    video, out_dir = analyzed
    session = Session(video, out_dir)
    before = session.settings.value(i18n.SETTINGS_KEY)   # 恢复原设置。
    try:
        session.set_language("ja")
        assert session.settings.value(i18n.SETTINGS_KEY) == "ja"
        i18n.set_language("zh")                          # 模拟重启。
        assert i18n.init() == "ja"
    finally:
        if before is None:
            session.settings.remove(i18n.SETTINGS_KEY)
        else:
            session.settings.setValue(i18n.SETTINGS_KEY, before)
        session.settings.sync()
        session.engine.shutdown()
