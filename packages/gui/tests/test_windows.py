"""窗口生命周期、同步及快捷键回归。"""
import gc
import weakref

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QInputMethodQueryEvent, QKeyEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget

from analysis_video_gui.flags import compare_metrics
from analysis_video_gui.i18n import tr
from analysis_video_gui.session import REGISTRY, Session, mark_label
from analysis_video_gui.shortcuts import _EDIT_WIDGETS
from analysis_video_gui.windows.hub import HubWindow

ALL_WINDOWS = [wid for wid, _ in REGISTRY]


class _ClickEvent:
    """模拟 pyqtgraph 场景点击，QTest 无法直接指定 ViewBox 坐标。"""

    def __init__(self, timeline, t, modifiers):
        from PySide6.QtCore import QPointF
        self._mods = modifiers
        self._pos = timeline._pw.getViewBox().mapViewToScene(QPointF(t, 5.5))

    def button(self):
        return Qt.MouseButton.LeftButton

    def modifiers(self):
        return self._mods

    def scenePos(self):
        return self._pos


class _FakeWheel:
    """模拟 pyqtgraph 滚轮，QTest 无直接滚轮模拟器。"""

    def __init__(self, delta, viewbox, t):
        import pyqtgraph as pg
        self._delta = delta
        self._pos = viewbox.mapViewToScene(pg.Point(t, 3.0))

    def delta(self):
        return self._delta

    def scenePos(self):
        return self._pos

    def accept(self):
        pass


def _send(app, target, key, mods=Qt.KeyboardModifier.NoModifier):
    app.sendEvent(target, QKeyEvent(QKeyEvent.Type.KeyPress, key, mods, ""))
    app.processEvents()


def _hangul(key, mods=Qt.KeyboardModifier.NoModifier, type_=QKeyEvent.Type.KeyPress):
    """合成韩语输入法下按指定物理键、返回韩文字母的事件。"""
    from analysis_video_gui.keys import NATIVE_FIELD, NATIVE_KEYCODES

    code = next(c for c, k in NATIVE_KEYCODES.items() if k == key)
    scan = code if NATIVE_FIELD == "nativeScanCode" else 0
    virt = code if NATIVE_FIELD == "nativeVirtualKey" else 0
    return QKeyEvent(type_, 0x314F, mods, scan, virt, 0, "\u314f", False, 1)


def test_all_windows_open_and_sync(analyzed, qapp, pump):
    video, out_dir = analyzed
    session = Session(video, out_dir)
    try:
        for wid in ALL_WINDOWS:
            session.open_window(wid)
        pump(1.0)
        assert set(session.windows) == set(ALL_WINDOWS)

        target = session.store.frames[-1]["time"]
        session.engine.seek(target)
        pump(1.0)
        assert session.windows["frame_sync"]._idx == session.store.frame_index_at(target)
    finally:
        session.engine.shutdown()


def test_hub_is_neither_globally_topmost_nor_a_tool_window(analyzed, qapp):
    """控制中心仅在本应用内置前，不能退回全局置顶或 Tool 窗口；直接验证窗口标志。"""
    video, out_dir = analyzed
    session = Session(video, out_dir)
    try:
        flags = HubWindow(session).windowFlags()
        assert not (flags & Qt.WindowType.WindowStaysOnTopHint), \
            "全局置顶会遮挡其他应用"
        assert int(flags & Qt.WindowType.WindowType_Mask) == int(Qt.WindowType.Window), \
            "控制中心应为普通顶层窗口，不是 Tool 或 Dialog"
    finally:
        session.engine.shutdown()


def test_hub_rides_above_siblings_without_taking_focus(analyzed, qapp, pump):
    """拦截 raise_ 与 activateWindow，验证何时抬升且不抢焦点；离屏测试不能验证实际桌面堆叠。"""
    video, out_dir = analyzed
    session = Session(video, out_dir)
    hub = HubWindow(session)
    hub.show()
    pump(0.3)
    raised, activated = [], []
    hub.raise_ = lambda: raised.append("raise")
    hub.activateWindow = lambda: activated.append("activate")
    try:
        player = session.open_window("player")
        pump(0.5)
        assert raised, "新兄弟窗口打开后控制中心应置于其上"

        raised.clear()
        qapp.focusWindowChanged.emit(player.windowHandle())
        assert raised == ["raise"], "兄弟窗口获得焦点时抬升控制中心"
        assert not activated, "不能抢焦点打断拖动或输入"

        # 焦点转到其他应用时为 None，不得抬升控制中心。
        raised.clear()
        qapp.focusWindowChanged.emit(None)
        assert not raised, "切到其他应用时不得抬升"

        # 控制中心自身不触发再次抬升，避免递归。
        qapp.focusWindowChanged.emit(hub.windowHandle())
        assert not raised

        # 未登记的模态和弹出窗口不能被遮挡。
        stranger = QWidget()
        stranger.show()
        pump(0.2)
        qapp.focusWindowChanged.emit(stranger.windowHandle())
        assert not raised, "不能遮挡应用模态框"
        stranger.close()

        # 关闭后断开应用级信号；模拟 shutdown，避免退出共享 QApplication。
        session.shutdown = lambda: None
        hub.close()
        raised.clear()
        qapp.focusWindowChanged.emit(player.windowHandle())
        assert not raised, "关闭后不应继续接收焦点变化"
    finally:
        session.engine.shutdown()


def test_images_resolve_against_the_analysis_unit(analyzed, qapp, pump):
    """图片路径相对当前分析单位，不是视频根目录；验证真实文件可解析，避免所有窗口静默显示缺图。"""
    video, out_dir = analyzed
    session = Session(video, out_dir)
    try:
        assert session.out_dir == session.store.out_dir, "图片路径基准为分析单位目录"
        frames = session.store.frames
        assert frames, "测试未产生任何帧，无法验证"
        for f in frames:
            assert (session.out_dir / f["image"]).exists(), \
                f"无法从 {session.out_dir} 解析图片 {f['image']}"

        fs = session.open_window("frame_sync")
        gal = session.open_window("gallery")
        session.engine.seek(frames[-1]["time"])
        pump(1.0)
        assert fs._image.pixmap() and not fs._image.pixmap().isNull(), \
            "帧同步显示提示而非实际图片"
        assert gal._list.count() >= len(frames)
        assert not gal._list.item(0).icon().isNull(), "图库缩略图为空"
    finally:
        session.engine.shutdown()


def test_out_dir_follows_unit_switch(analyzed, qapp):
    """切换单位后动态更新图片目录，不能继续使用旧路径快照。"""
    from analysis_video import cli

    video, out_dir = analyzed
    assert cli.main(["frames", str(video), "--out", str(out_dir), "--range", "2-6"]) == 0
    session = Session(video, out_dir)
    try:
        names = [e["name"] for e in session.store.available_units()]
        assert len(names) == 2, f"应有两个单位：{names}"
        other = next(n for n in names if n != session.store.unit)
        session.set_unit(other)
        assert session.out_dir == out_dir / "runs" / other
        for f in session.store.frames:
            assert (session.out_dir / f["image"]).exists()
    finally:
        session.engine.shutdown()


def test_closed_window_signals_are_disconnected(analyzed, qapp, pump):
    """已关闭窗口不得继续接收 Session 信号，避免异常与泄漏。"""
    video, out_dir = analyzed
    session = Session(video, out_dir)
    try:
        for wid in ("player", "gallery", "timeline"):
            session.open_window(wid)
        pump(0.5)
        refs = [weakref.ref(session.windows[w]) for w in ("player", "gallery")]

        session.close_window("player")
        session.close_window("gallery")
        pump(0.4)

        session.engine.play()
        pump(1.0)
        session.toggle_rejected()
        pump(0.3)
        session.engine.pause()

        gc.collect()
        assert all(r() is None for r in refs), "关闭窗口后不能泄漏对象"
    finally:
        session.engine.shutdown()


def test_global_shortcuts(analyzed, qapp, pump):
    video, out_dir = analyzed
    session = Session(video, out_dir)
    try:
        for wid in ALL_WINDOWS:
            session.open_window(wid)
        pump(0.8)
        target = session.windows["timeline"]

        # 非活动比较窗输入控件不能阻断其他窗口快捷键。
        _send(qapp, target, Qt.Key.Key_Space)
        assert session.engine.playing
        _send(qapp, target, Qt.Key.Key_Space)
        assert not session.engine.playing

        # Shift 标点事件须归一到基本键。
        base = session.engine.rate
        _send(qapp, target, Qt.Key.Key_Greater, Qt.KeyboardModifier.ShiftModifier)
        assert session.engine.rate > base
        _send(qapp, target, Qt.Key.Key_Less, Qt.KeyboardModifier.ShiftModifier)
        assert session.engine.rate == base

        # Ctrl/Command 组合留给应用和系统。
        pos = session.engine.position()
        _send(qapp, target, Qt.Key.Key_L, Qt.KeyboardModifier.ControlModifier)
        pump(0.2)
        assert abs(session.engine.position() - pos) < 1.0

        # N 跳到下一采纳帧。
        session.engine.seek(0.0)
        pump(0.4)
        _send(qapp, target, Qt.Key.Key_N)
        pump(0.3)
        assert session.engine.position() > 0.0
    finally:
        session.engine.shutdown()


def test_shortcuts_survive_a_hangul_input_source(analyzed, qapp, pump):
    """非拉丁输入下同一物理位置仍执行同一快捷键，避免从文字编辑返回后快捷键失效。"""
    video, out_dir = analyzed
    session = Session(video, out_dir)
    try:
        session.open_window("timeline")
        pump(0.8)
        tl = session.windows["timeline"]

        qapp.sendEvent(tl, _hangul(Qt.Key.Key_K))
        qapp.processEvents()
        assert session.engine.playing, "韩语输入时 K 仍须播放或暂停"
        qapp.sendEvent(tl, _hangul(Qt.Key.Key_K))
        qapp.processEvents()
        assert not session.engine.playing

        base = session.engine.rate
        qapp.sendEvent(tl, _hangul(Qt.Key.Key_Period,
                                   Qt.KeyboardModifier.ShiftModifier))
        qapp.processEvents()
        assert session.engine.rate > base, "韩语输入时 Shift+. 调速失效"

        session.engine.seek(0.0)
        pump(0.4)
        qapp.sendEvent(tl, _hangul(Qt.Key.Key_N))
        pump(0.3)
        assert session.engine.position() > 0.0, "韩语输入时 N 跳转失效"

        # 窗口上下文工具快捷键遵循相同规则。
        assert tl.handle_shortcut(_hangul(Qt.Key.Key_Z))
        assert tl.effective_tool() == "zoom"
        assert tl.handle_shortcut(_hangul(Qt.Key.Key_V))
        assert tl.effective_tool() == "scrub"
    finally:
        session.engine.shutdown()


def test_help_needs_shift_because_it_is_documented_as_question_mark(analyzed, qapp, pump):
    """帮助仅由 Shift+/ 打开，普通斜杠不拦截；只验证调用，不实际打开阻塞模态框。"""
    video, out_dir = analyzed
    session = Session(video, out_dir)
    try:
        session.open_window("timeline")
        pump(0.6)
        target = session.windows["timeline"]

        calls = []
        session.show_shortcut_help = lambda: calls.append(1)

        _send(qapp, target, Qt.Key.Key_Slash)
        assert not calls, "普通斜杠不能打开帮助"

        _send(qapp, target, Qt.Key.Key_Question, Qt.KeyboardModifier.ShiftModifier)
        assert len(calls) == 1, "Shift+/ 应打开帮助"

        # 韩语输入同样按斜杠物理键及 Shift 修饰状态判断。
        qapp.sendEvent(target, _hangul(Qt.Key.Key_Slash,
                                       Qt.KeyboardModifier.ShiftModifier))
        qapp.processEvents()
        assert len(calls) == 2
    finally:
        session.engine.shutdown()


def test_only_text_inputs_keep_the_input_method_on(analyzed, qapp, pump):
    """非文本输入控件不能启用 IME，否则 macOS 会先吞掉事件，物理键回退也无效。测试固定此控件属性约束。"""
    video, out_dir = analyzed
    session = Session(video, out_dir)
    try:
        for wid in ALL_WINDOWS:
            session.open_window(wid)
        pump(1.0)

        # 仅检查当前会话窗口，忽略其他测试残留的弹出控件。
        mine = {w.window() for w in session.windows.values()}
        q = Qt.InputMethodQuery.ImEnabled | Qt.InputMethodQuery.ImHints
        offenders = set()
        for w in qapp.allWidgets():
            if w.window() not in mine or isinstance(w, _EDIT_WIDGETS):
                continue
            if not w.testAttribute(Qt.WidgetAttribute.WA_InputMethodEnabled):
                continue
            if w.focusPolicy() == Qt.FocusPolicy.NoFocus:
                continue          # 无法获得焦点的控件不会触发 IME。
            ev = QInputMethodQueryEvent(q)   # 使用与 qnsview 决定 IME 委派相同的查询。
            qapp.sendEvent(w, ev)
            if ev.value(Qt.InputMethodQuery.ImEnabled):
                offenders.add(f"{type(w).__name__} in {type(w.window()).__name__}")
        assert not offenders, \
            f"非输入控件启用了 IME：{sorted(offenders)}，会吞掉非拉丁快捷键"
    finally:
        session.engine.shutdown()


def test_player_slider_scrubs_from_click_point(analyzed, qapp, pump):
    """点击即定位而非分页，拖动时画面跟随。"""
    video, out_dir = analyzed
    session = Session(video, out_dir)
    try:
        session.open_window("player")
        pump(0.8)
        player = session.windows["player"]
        e = session.engine
        sl = player._slider
        y = sl.height() // 2
        w = sl.width()

        frames = []
        e.frameReady.connect(lambda img, pts: frames.append(pts))

        QTest.mousePress(sl, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                         QPoint(int(w * 0.3), y))
        pump(0.2)
        assert e.scrubbing, "按下时立即开始预览"
        assert abs(e.position() - e.duration * 0.3) < e.duration * 0.06, \
            "应定位点击处，不能仅分页移动"

        for f in (0.4, 0.5, 0.6, 0.7, 0.8):
            QTest.mouseMove(sl, QPoint(int(w * f), y))
            pump(0.12)
        assert len(frames) >= 3, "拖动中须更新画面"

        QTest.mouseRelease(sl, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                           QPoint(int(w * 0.8), y))
        pump(0.6)
        assert not e.scrubbing
        assert abs(e.position() - e.duration * 0.8) < e.duration * 0.06
    finally:
        session.engine.shutdown()


def test_timeline_tools_and_zoom(analyzed, qapp, pump):
    """工具决定拖动含义，缩放控制实际可见范围。"""
    video, out_dir = analyzed
    session = Session(video, out_dir)
    try:
        session.open_window("timeline")
        pump(0.6)
        tl = session.windows["timeline"]
        vb = tl._pw.getViewBox()

        # 默认预览需关闭 ViewBox 自带平移，使拖动改变播放位置。
        assert tl.effective_tool() == "scrub"
        assert vb.state["mouseEnabled"] == [False, False]

        tl.set_tool("pan")
        assert vb.state["mouseEnabled"] == [True, True], "平移支持上下左右"
        assert vb.state["mouseMode"] == vb.PanMode
        tl.set_tool("zoom")
        assert vb.state["mouseMode"] == vb.RectMode
        tl.set_tool("scrub")

        # 放大缩小可见时间宽度，全览恢复全视频。
        tl.set_zoom(4.0, center=session.store.duration / 2)
        pump(0.2)
        (x0, x1), _ = vb.viewRange()
        assert abs((x1 - x0) - session.store.duration / 4) < session.store.duration * 0.05
        assert tl._zoom_slider.value() > 0, "滑块须反映当前缩放"

        tl.fit_all()
        pump(0.2)
        (x0, x1), _ = vb.viewRange()
        assert abs((x1 - x0) - session.store.duration) < session.store.duration * 0.05
        assert tl._zoom_slider.value() == 0

        # 滑块改变视图范围且无反馈循环。
        tl._zoom_slider.setValue(tl._zoom_slider.maximum())
        pump(0.2)
        (x0, x1), _ = vb.viewRange()
        assert x1 - x0 < session.store.duration / 2

        # 预览工具中滚轮缩放仍可用，向上滚动增加放大倍数。
        tl.fit_all()
        pump(0.2)
        before = tl._zoom_now()
        vb.wheelEvent(_FakeWheel(120, vb, session.store.duration / 2))
        pump(0.2)
        assert tl._zoom_now() > before, "滚轮向上应放大"
        vb.wheelEvent(_FakeWheel(-240, vb, session.store.duration / 2))
        pump(0.2)
        assert tl._zoom_now() <= before + 1e-6, "滚轮向下应缩小"
    finally:
        session.engine.shutdown()


def test_timeline_space_hold_pans_but_tap_toggles(analyzed, qapp, pump):
    """Space 按住临时平移，未拖动的轻按则切换播放。"""
    video, out_dir = analyzed
    session = Session(video, out_dir)
    try:
        session.open_window("timeline")
        pump(0.6)
        tl = session.windows["timeline"]
        press = QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_Space,
                          Qt.KeyboardModifier.NoModifier, "")
        release = QKeyEvent(QKeyEvent.Type.KeyRelease, Qt.Key.Key_Space,
                            Qt.KeyboardModifier.NoModifier, "")

        was = session.engine.playing
        tl.handle_shortcut(press)
        assert tl.effective_tool() == "pan", "按住 Space 时任何工具都临时平移"
        tl.note_pan()                        # 实际发生拖动。
        tl.handle_shortcut(release)
        assert tl.effective_tool() == "scrub"
        assert session.engine.playing == was, "拖动后释放不切换播放"

        tl.handle_shortcut(press)            # 未拖动的轻按。
        tl.handle_shortcut(release)
        pump(0.2)
        assert session.engine.playing != was
        session.engine.pause()
    finally:
        session.engine.shutdown()


def test_flag_dedupe_and_metrics(analyzed, qapp, pump):
    video, out_dir = analyzed
    session = Session(video, out_dir)
    try:
        session.engine.seek(3.0)
        pump(0.4)
        for _ in range(5):
            session.flags.add(session.engine.position())  # 连续按 F。
        assert len(session.flags.flags) == 1
    finally:
        session.engine.shutdown()


def test_flag_toggle_and_timeline_delete(analyzed, qapp, pump):
    """标记可在原位置撤销，无需切换其他窗口。"""
    video, out_dir = analyzed
    session = Session(video, out_dir)
    try:
        session.open_window("timeline")
        pump(0.6)
        tl = session.windows["timeline"]

        assert session.flags.toggle(3.0) is True
        assert session.flags.times() == [3.0]
        assert session.flags.toggle(3.05) is False, "同位置再次标记应取消"
        assert session.flags.times() == []

        session.flags.toggle(2.0, "a")
        session.flags.toggle(5.0, "b")
        pump(0.3)

        # 时间线 Shift 点击删除标记，普通点击 seek。
        tl._on_click(_ClickEvent(tl, 5.02, Qt.KeyboardModifier.ShiftModifier))
        pump(0.3)
        assert session.flags.times() == [2.0]

        tl._on_click(_ClickEvent(tl, 6.0, Qt.KeyboardModifier.NoModifier))
        pump(0.5)
        assert abs(session.engine.position() - 6.0) < 0.5
        assert session.flags.times() == [2.0], "普通点击不删除标记"
    finally:
        session.engine.shutdown()


def test_mark_traversal_and_viewport_follow(analyzed, qapp, pump):
    """上下键准确跳转启用类型的最近标记，放大时视图跟随光标。"""
    video, out_dir = analyzed
    session = Session(video, out_dir)
    try:
        session.open_window("timeline")
        pump(0.6)
        tl = session.windows["timeline"]
        frames = session.store.mark_times("frame")
        assert len(frames) >= 3, "合成视频须产生多个帧才能有效验证"

        session.engine.seek(0.0)
        pump(0.4)
        jumped = []
        session.markJumped.connect(lambda k, d: jumped.append((k, d)))

        t1 = session.jump_mark(forward=True)
        assert t1 in frames, "准确跳到标记"
        t2 = session.jump_mark(forward=True)
        assert t2 is not None and t2 > t1, "前进到下一标记"
        assert session.jump_mark(forward=False) == t1, "后退到上一标记"
        assert len(jumped) == 3 and all("/" in d for _k, d in jumped), \
            "应说明跳转到哪种标记"

        # 全部过滤关闭后无跳转目标。
        for kind in list(session.traverse):
            session.set_traverse(kind, False)
        assert session.jump_mark(forward=True) is None

        # 放大状态跳转时视图跟随光标。
        session.set_traverse("frame", True)
        session.engine.seek(0.0)
        pump(0.4)
        tl.set_zoom(tl._zoom_max())
        pump(0.3)
        target = session.jump_mark(forward=True)
        pump(0.5)
        (x0, x1), _ = tl._pw.getViewBox().viewRange()
        assert x0 <= target <= x1, "跳转后的光标须在视图内"
    finally:
        session.engine.shutdown()


def test_timeline_click_snaps_to_nearest_mark(analyzed, qapp, pump):
    """点击须吸附附近标记，减少拖动估计误差。"""
    video, out_dir = analyzed
    session = Session(video, out_dir)
    try:
        session.open_window("timeline")
        pump(0.6)
        tl = session.windows["timeline"]
        mark = session.store.mark_times("frame")[1]

        tl._on_click(_ClickEvent(tl, mark + 0.02, Qt.KeyboardModifier.NoModifier))
        pump(0.5)
        assert abs(session.engine.position() - mark) < 0.02, "应吸附标记"

        # 不吸附未启用类型。
        session.set_traverse("frame", False)
        far = mark + 0.02
        tl._on_click(_ClickEvent(tl, far, Qt.KeyboardModifier.NoModifier))
        pump(0.5)
        assert abs(session.engine.position() - far) < 0.05
    finally:
        session.engine.shutdown()


def test_playhead_label_follows_programmatic_seek(analyzed, qapp, pump):
    """setPos 信号必须更新时间标签，不能冻结在零。"""
    video, out_dir = analyzed
    session = Session(video, out_dir)
    try:
        session.open_window("timeline")
        pump(0.6)
        tl = session.windows["timeline"]
        session.engine.seek(5.0)
        pump(0.6)
        assert "5." in tl._playhead.label.textItem.toPlainText()
    finally:
        session.engine.shutdown()


def _flag_box_text(count: int, extra_key: str | None) -> str:
    return tr("timeline.kind_item", glyph="▲", label=mark_label("flag"), count=count,
              extra=tr(extra_key) if extra_key else "")


def test_timeline_legend_reports_counts(analyzed, qapp, pump):
    """图例区分数量为零与隐藏。断言使用目录文本组合，测试状态表达而非固定某种语言措辞。"""
    video, out_dir = analyzed
    session = Session(video, out_dir)
    try:
        session.open_window("timeline")
        pump(0.6)
        tl = session.windows["timeline"]
        assert tr("timeline.legend_frames", count=len(session.store.frames)) \
            in tl._legend_head.text()
        assert tl._kind_boxes["rejected"].text().endswith(
            str(len(session.store.rejected))), "默认显示，不标记隐藏"
        assert tl._kind_boxes["flag"].text() == \
            _flag_box_text(0, "timeline.kind_need_flag")

        session.toggle_rejected()
        pump(0.2)
        assert tr("timeline.kind_hidden") in tl._kind_boxes["rejected"].text(), \
            "应明确显示隐藏状态"

        session.flags.toggle(2.0)
        pump(0.2)
        assert tl._kind_boxes["flag"].text() == _flag_box_text(1, None)

        # 图例复选框即遍历过滤器。
        assert not tl._kind_boxes["segment"].isChecked(), "STT 数量多，默认不参与遍历"
        tl._kind_boxes["segment"].setChecked(True)
        pump(0.2)
        assert "segment" in session.traverse
    finally:
        session.engine.shutdown()


def test_compare_metrics():
    m = compare_metrics([10.0, 50.0, 90.0], [10.5, 51.0, 200.0], tolerance=2.0)
    assert m["recall"] == round(2 / 3, 3)
    assert m["precision"] == round(2 / 3, 3)
    assert m["missed_flags"] == [90.0]
    assert m["extra_detected"] == [200.0]


def test_metrics_are_undefined_without_ground_truth():
    """无真值时 precision 未定义，不能显示 0% 误导为全部检测错误。"""
    m = compare_metrics([], [10.0, 20.0, 30.0], tolerance=2.0)
    assert m["precision"] is None and m["recall"] is None
    assert m["n_detected"] == 3
    # 没有检测时同理，任一集合为空都无法作完整比较。
    assert compare_metrics([10.0], [], tolerance=2.0)["precision"] is None
