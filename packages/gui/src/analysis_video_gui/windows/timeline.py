"""多轨时间线展示采纳帧、淘汰帧、按需截图、画面边界、STT 和人工标记。图例包含含义、颜色及数量，区分零数据与隐藏；悬停显示原始读数。

三种信号各用独立轨道及阈值，避免不同判读方向混淆；转场区间用阴影。默认拖动即实时预览；按住 Space 临时平移，轻按则播放或暂停。"""
import math

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import QEvent, Qt
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QHBoxLayout, QLabel,
                               QScrollArea, QSlider, QToolButton, QVBoxLayout,
                               QWidget)

from ..i18n import tr
from ..keys import physical_key
from ..session import MARK_KINDS, Session, mark_label, source_label
from . import ChildWindow, fmt_time

# 图例颜色和符号须与轨道一致。
KIND_STYLE = {
    "frame": ((60, 160, 90), "■"),
    "rejected": ((187, 85, 85), "✗"),
    "requested": ((200, 140, 255), "◆"),
    "screen": ((150, 200, 255), "│"),
    "segment": ((150, 150, 150), "▬"),
    "flag": ((255, 140, 0), "▲"),
    "transition": ((120, 120, 170), "▬"),
}

# 轨道几何：y=0 为底部，向上增加。
Y_RANGE = (0.0, 9.0)
LANE_FRAMES = (7.95, 8.85)
LANE_REJECTED = 7.5
LANE_REQUESTED = 7.05
LANE_SCREENS = 6.6
LANE_STT = (5.95, 6.3)
LANE_FLAGS = 5.5
LANE_ANCHOR = (3.4, 4.6)   # 锚点差异超过阈值表示累积变化。
LANE_RATE = (1.85, 3.05)   # 瞬时变化率低于阈值表示稳定触发。
LANE_AREA = (0.3, 1.5)     # 切换面积超过阈值表示切换。
DIFF_BAND = (LANE_AREA[0], LANE_ANCHOR[1])   # 转场阴影覆盖范围。

# 刻度保存位置与名称键，动态随语言切换。
LANE_TICK_KEYS = [
    (sum(LANE_FRAMES) / 2, "lane.frames"), (LANE_REJECTED, "lane.rejected"),
    (LANE_REQUESTED, "lane.requested"), (LANE_SCREENS, "lane.screens"),
    (sum(LANE_STT) / 2, "lane.stt"), (LANE_FLAGS, "lane.flags"),
    (sum(LANE_ANCHOR) / 2, "lane.anchor"), (sum(LANE_RATE) / 2, "lane.rate"),
    (sum(LANE_AREA) / 2, "lane.area"),
]


def _lane_ticks() -> list[tuple[float, str]]:
    return [(y, tr(key)) for y, key in LANE_TICK_KEYS]

# 归一化比例使阈值位于各轨道指定高度。
ANCHOR_FULL = 4.0   # 锚点差异轨顶部为阈值的四倍。
RATE_FULL = 6.0     # 变化率轨顶部为阈值的六倍。
AREA_FULL = 4.0     # 切换面积轨顶部为阈值的四倍。

SOURCE_COLORS = {
    "screen-start": (60, 160, 90),
    "screen-end": (40, 200, 190),
    "initial": (150, 150, 150),
}
SOURCE_ORDER = ["screen-end", "screen-start", "initial"]

MIN_SPAN = 2.0        # 最大放大时可见时间宽度（秒）。
ZOOM_STEPS = 1000     # 对数缩放滑块的分辨率。
SNAP_PIXELS = 12      # 吸附容差按屏幕像素而非时间设置。

# 工具键与快捷键配对，名称及说明来自 tool.<键> 和对应 hint。
TOOLS = [("scrub", "V"), ("pan", "H"), ("zoom", "Z")]
TOOL_CURSOR = {
    "scrub": Qt.CursorShape.SizeHorCursor,
    "pan": Qt.CursorShape.OpenHandCursor,
    "zoom": Qt.CursorShape.CrossCursor,
}


def _swatch(color: tuple, glyph: str = "■") -> str:
    return f"<span style='color:rgb{color[:3]}'>{glyph}</span>"


class _TimelineViewBox(pg.ViewBox):
    """按当前工具分派拖动行为的 ViewBox。"""

    def __init__(self, owner: "TimelineWindow"):
        super().__init__()
        self._owner = owner

    def mouseDragEvent(self, ev, axis=None) -> None:
        tool = self._owner.effective_tool()
        if tool == "scrub" and ev.button() == Qt.MouseButton.LeftButton:
            ev.accept()
            self._owner.scrub_drag(ev, float(self.mapSceneToView(ev.scenePos()).x()))
            return
        if tool == "pan" and ev.button() == Qt.MouseButton.LeftButton:
            self._owner.note_pan()
        super().mouseDragEvent(ev, axis=axis)

    def wheelEvent(self, ev, axis=None) -> None:
        # 滚轮缩放始终可用；默认实现会忽略禁用轴，故自行处理。
        ev.accept()
        center = float(self.mapSceneToView(ev.scenePos()).x())
        # 可见宽度与放大倍数互为反比，指数符号相反。
        self._owner.zoom_by(1.02 ** (-ev.delta() * self.state["wheelScaleFactor"]), center)


class TimelineWindow(ChildWindow):
    def __init__(self, session: Session):
        super().__init__(session)
        self.resize(1500, 520)

        self._tool = "scrub"
        self._space_held = False
        self._space_panned = False   # 记录 Space 按住期间是否真正拖动，区别轻按。
        self._dragging = False       # 是否直接拖动播放光标。
        self._syncing_zoom = False

        outer = QVBoxLayout(self)
        outer.addLayout(self._build_toolbar())

        body = QHBoxLayout()
        body.addWidget(self._build_legend())

        plot_col = QVBoxLayout()
        vb = _TimelineViewBox(self)
        self._pw = pg.PlotWidget(background="#181818", viewBox=vb)
        plot_col.addWidget(self._pw, stretch=1)
        self._readout = QLabel()
        self._readout.setStyleSheet("color:#aaa; padding:2px 4px;")
        self._readout.setTextFormat(Qt.TextFormat.RichText)
        plot_col.addWidget(self._readout)
        body.addLayout(plot_col, stretch=1)
        outer.addLayout(body, stretch=1)

        vb.setLimits(yMin=Y_RANGE[0] - 0.4, yMax=Y_RANGE[1] + 0.4)
        self._pw.setYRange(*Y_RANGE, padding=0)

        self._playhead = pg.InfiniteLine(
            pos=0, angle=90, movable=True, pen=pg.mkPen("#ff5555", width=2),
            label="{value:0.2f}s", labelOpts={"position": 0.02, "color": "#ff8888",
                                              "movable": False, "fill": (24, 24, 24, 200)})
        self._playhead.setHoverPen(pg.mkPen("#ffaaaa", width=4))
        self._playhead.sigDragged.connect(self._on_playhead_drag)
        self._playhead.sigPositionChangeFinished.connect(self._on_playhead_drop)

        self._flags_item = pg.ScatterPlotItem(symbol="t", size=13, brush="#ff8c00",
                                              pen=None, hoverable=True,
                                              tip=lambda x, y, data: data)
        self._rejected_item = pg.ScatterPlotItem(symbol="x", size=9, brush="#bb5555",
                                                 pen=None, hoverable=True,
                                                 tip=lambda x, y, data: data)

        self._retranslate_chrome()  # 轴标签、刻度和工具名；_build 负责图表主体。
        self._build()
        self.bind(session.store.reloaded, self._build)
        self.bind(session.flags.changed, self._on_flags_changed)
        self.bind(session.showRejectedChanged, self._on_show_rejected)
        self.bind(session.traverseChanged, self._update_legend)
        self.bind(session.markJumped, self._on_mark_jumped)
        self.bind(session.engine.positionChanged, self._on_pos)
        self._pw.scene().sigMouseClicked.connect(self._on_click)
        self._pw.scene().sigMouseMoved.connect(self._on_hover)
        vb.sigXRangeChanged.connect(self._sync_zoom_ui)

    # 工具栏。

    def _build_toolbar(self) -> QHBoxLayout:
        bar = QHBoxLayout()
        self._tool_group = QButtonGroup(self)
        self._tool_group.setExclusive(True)
        self._tool_buttons: dict[str, QToolButton] = {}
        for key, _accel in TOOLS:
            b = QToolButton()
            b.setCheckable(True)
            b.setChecked(key == self._tool)
            # 工具栏不获取焦点，避免吞掉全局快捷键。
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.clicked.connect(lambda _c, k=key: self.set_tool(k))
            self._tool_group.addButton(b)
            self._tool_buttons[key] = b
            bar.addWidget(b)

        bar.addSpacing(16)
        self._zoom_title = QLabel()
        bar.addWidget(self._zoom_title)
        self._zoom_buttons: dict[str, QToolButton] = {}
        bar.addWidget(self._zoom_button("out", "－", lambda: self.zoom_by(1 / 1.6)))

        self._zoom_slider = QSlider(Qt.Orientation.Horizontal)
        self._zoom_slider.setRange(0, ZOOM_STEPS)
        self._zoom_slider.setFixedWidth(200)
        self._zoom_slider.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._zoom_slider.valueChanged.connect(self._on_zoom_slider)
        bar.addWidget(self._zoom_slider)

        bar.addWidget(self._zoom_button("in", "＋", lambda: self.zoom_by(1.6)))
        bar.addWidget(self._zoom_button("fit", "⤢", self.fit_all))
        self._zoom_label = QLabel("1.0×")
        self._zoom_label.setFixedWidth(52)
        bar.addWidget(self._zoom_label)

        bar.addSpacing(12)
        self._hint = QLabel()
        self._hint.setStyleSheet("color:#999;")
        bar.addWidget(self._hint, stretch=1)
        return bar

    def _zoom_button(self, key: str, text: str, cb) -> QToolButton:
        b = QToolButton()
        b.setText(text)   # 符号按钮仅翻译提示。
        b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        b.clicked.connect(lambda: cb())
        self._zoom_buttons[key] = b
        return b

    # 图例。

    def _build_legend(self) -> QWidget:
        """图例同时作为遍历与吸附过滤器，复用各类名称、颜色和数量，无需另建过滤面板。"""
        box = QWidget()
        # 说明面板与图表背景一致，减少视觉切换。
        box.setStyleSheet("background:#181818; color:#ddd;")
        lay = QVBoxLayout(box)
        lay.setContentsMargins(8, 4, 6, 4)
        lay.setSpacing(1)

        self._legend_head = QLabel()
        self._legend_head.setTextFormat(Qt.TextFormat.RichText)
        self._legend_head.setWordWrap(True)
        lay.addWidget(self._legend_head)

        self._legend_check = self._note("")
        lay.addWidget(self._legend_check)
        self._kind_boxes: dict[str, QCheckBox] = {}
        for kind, _key, _default in MARK_KINDS:
            color, glyph = KIND_STYLE[kind]
            cb = QCheckBox()          # 文字和数量由 _update_legend 填入。
            cb.setChecked(kind in self.session.traverse)
            cb.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # 避免抢占全局快捷键。
            cb.setStyleSheet(f"color: rgb{color};")
            cb.toggled.connect(lambda on, k=kind: self.session.set_traverse(k, on))
            self._kind_boxes[kind] = cb
            lay.addWidget(cb)

        self._legend_tail = QLabel()
        self._legend_tail.setTextFormat(Qt.TextFormat.RichText)
        self._legend_tail.setWordWrap(True)
        lay.addWidget(self._legend_tail)
        lay.addStretch(1)

        # 不同语言与阈值显示使图例高度变化，需可滚动，不能静默裁掉项目导致误读。
        scroll = QScrollArea()
        scroll.setWidget(box)
        scroll.setWidgetResizable(True)
        scroll.setFixedWidth(254)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # 避免抢占全局快捷键。
        scroll.setStyleSheet("background:#181818;")
        return scroll

    @staticmethod
    def _note(html: str) -> QLabel:
        lb = QLabel(html)
        lb.setTextFormat(Qt.TextFormat.RichText)
        lb.setWordWrap(True)
        return lb

    def _update_legend(self) -> None:
        st = self.session.store
        counts = st.source_counts()
        head = [tr("timeline.legend_frames", count=len(st.frames))]
        head += [tr("timeline.legend_source", swatch=_swatch(SOURCE_COLORS[s]),
                    label=source_label(s), count=counts.get(s, 0))
                 for s in SOURCE_ORDER]
        head.append(tr("timeline.legend_multi"))
        self._legend_head.setText("<br>".join(head))

        counts_by_kind = {k: len(self.session.mark_times(k)) for k, _, _ in MARK_KINDS}
        for kind, _key, _d in MARK_KINDS:
            glyph = KIND_STYLE[kind][1]
            extra = ""
            if kind == "rejected" and not self.session.show_rejected:
                extra = tr("timeline.kind_hidden")
            elif kind == "requested" and not counts_by_kind[kind]:
                extra = tr("timeline.kind_need_at")
            elif kind == "flag" and not counts_by_kind[kind]:
                extra = tr("timeline.kind_need_flag")
            self._kind_boxes[kind].setText(tr(
                "timeline.kind_item", glyph=glyph, label=mark_label(kind),
                count=counts_by_kind[kind], extra=extra))

        tail = [tr("timeline.legend_gt"), ""]
        if st.series is not None:
            tail += [
                tr("timeline.legend_transition"), "",
                tr("timeline.legend_anchor", swatch=_swatch((90, 160, 255), "━")),
                tr("timeline.legend_anchor_thr", value=st.series["anchor_threshold"]),
                tr("timeline.legend_rate", swatch=_swatch((255, 160, 60), "━")),
                tr("timeline.legend_rate_thr", value=st.series["rate_threshold"]),
                tr("timeline.legend_area", swatch=_swatch((190, 130, 255), "━")),
                tr("timeline.legend_area_thr", value=st.series["cut_area_threshold"]),
            ]
        else:
            tail.append(tr("timeline.no_series"))
        self._legend_tail.setText("<br>".join(tail))

    # 本地化。

    def retranslate(self) -> None:
        self._retranslate_chrome()
        # 阈值标签在图元创建时固定，需重绘；保留已缩放区间，避免打断审阅。
        (x0, x1), _ = self._pw.getViewBox().viewRange()
        self._build()
        self._pw.setXRange(x0, x1, padding=0)

    def _retranslate_chrome(self) -> None:
        """更新图表外的轴、工具栏、图例标题与读数文本。"""
        self._pw.setLabel("bottom", tr("timeline.axis_time"))
        self._pw.getAxis("left").setTicks([_lane_ticks()])
        for key, accel in TOOLS:
            b = self._tool_buttons[key]
            b.setText(tr("tool.button", label=tr(f"tool.{key}"), accel=accel))
            b.setToolTip(tr(f"tool.{key}.hint"))
        self._zoom_title.setText(tr("timeline.zoom"))
        self._zoom_slider.setToolTip(tr("timeline.zoom_slider_tip"))
        for key, tip in (("out", "timeline.zoom_out"), ("in", "timeline.zoom_in"),
                         ("fit", "timeline.fit_all")):
            self._zoom_buttons[key].setToolTip(tr(tip))
        self._legend_check.setText(tr("timeline.legend_check"))
        self._readout.setText(tr("timeline.readout_idle"))

    # 工具。

    def set_tool(self, key: str) -> None:
        self._tool = key
        self._tool_buttons[key].setChecked(True)  # 互斥组自动取消其他工具。
        self._apply_tool()

    def effective_tool(self) -> str:
        """按住 Space 临时覆盖任意工具为平移。"""
        return "pan" if self._space_held else self._tool

    def _apply_tool(self) -> None:
        tool = self.effective_tool()
        vb = self._pw.getViewBox()
        vb.setMouseMode(pg.ViewBox.RectMode if tool == "zoom" else pg.ViewBox.PanMode)
        vb.setMouseEnabled(x=tool != "scrub", y=tool != "scrub")
        self._playhead.setMovable(tool == "scrub")
        self._pw.setCursor(TOOL_CURSOR[tool])
        held = tr("tool.space_held") if self._space_held else ""
        self._hint.setText(
            f"{tr(f'tool.{tool}.hint')}{held}    |    {tr('tool.common_hint')}")

    def note_pan(self) -> None:
        if self._space_held:
            self._space_panned = True

    def handle_shortcut(self, ev) -> bool:
        """活动窗口优先处理：Space 按住平移，轻按播放/暂停。"""
        key = physical_key(ev)   # 按位置解释，兼容非拉丁输入法。
        tool_key = {Qt.Key.Key_V: "scrub", Qt.Key.Key_H: "pan",
                    Qt.Key.Key_Z: "zoom"}.get(key)
        if tool_key is not None:
            if ev.type() == QEvent.Type.KeyPress and not ev.isAutoRepeat():
                self.set_tool(tool_key)
            return True
        if key != Qt.Key.Key_Space:
            return False
        if ev.isAutoRepeat():
            return True   # 自动重复只维持按住状态，不能触发播放切换。
        if ev.type() == QEvent.Type.KeyPress:
            self._space_held = True
            self._space_panned = False
            self._apply_tool()
            return True
        self._space_held = False
        self._apply_tool()
        if not self._space_panned:
            self.session.engine.toggle()  # 未拖动则按普通 Space 处理。
        return True

    # 缩放。

    def _zoom_max(self) -> float:
        return max(1.0, self.session.store.duration / MIN_SPAN)

    def _zoom_now(self) -> float:
        (x0, x1), _ = self._pw.getViewBox().viewRange()
        return max(1.0, self.session.store.duration / max(x1 - x0, 1e-6))

    def zoom_by(self, factor: float, center: float | None = None) -> None:
        self.set_zoom(self._zoom_now() * factor, center)

    def fit_all(self) -> None:
        self.set_zoom(1.0)
        self._pw.setYRange(*Y_RANGE, padding=0)

    def set_zoom(self, z: float, center: float | None = None) -> None:
        dur = max(self.session.store.duration, 1.0)
        span = dur / min(max(1.0, z), self._zoom_max())
        if center is None:
            # 播放光标可见时以它为缩放中心，保留当前观察点。
            (x0, x1), _ = self._pw.getViewBox().viewRange()
            t = self.session.engine.position()
            center = t if x0 <= t <= x1 else (x0 + x1) / 2
        left = min(max(center - span / 2, 0.0), max(dur - span, 0.0))
        self._pw.setXRange(left, left + span, padding=0)

    def _on_zoom_slider(self, v: int) -> None:
        if self._syncing_zoom:
            return
        self.set_zoom(self._zoom_max() ** (v / ZOOM_STEPS))

    def _sync_zoom_ui(self, *_args) -> None:
        z = self._zoom_now()
        zmax = self._zoom_max()
        v = 0 if zmax <= 1.0 else round(ZOOM_STEPS * math.log(z) / math.log(zmax))
        self._syncing_zoom = True
        self._zoom_slider.setValue(int(min(max(v, 0), ZOOM_STEPS)))
        self._syncing_zoom = False
        self._zoom_label.setText(f"{z:.1f}×")

    # 图表构建。

    @staticmethod
    def _frame_style(sources: list[str]) -> tuple:
        """多依据帧用白色边框区分，填色取最高优先级依据。"""
        primary = next((s for s in SOURCE_ORDER if s in sources),
                       sources[0] if sources else "initial")
        color = SOURCE_COLORS.get(primary, (120, 120, 120))
        pen = pg.mkPen("#ffffff", width=2) if len(sources) > 1 else pg.mkPen(color)
        return pg.mkBrush(*color, 190), pen

    def _build(self) -> None:
        st = self.session.store
        self._pw.clear()
        duration = max(st.duration, 1.0)
        self._pw.setLimits(xMin=-duration * 0.02, xMax=duration * 1.02)
        self._pw.setXRange(0, duration, padding=0.01)

        # 明确分隔离散标记区与三条信号轨，避免尖峰被误读为上一轨标记。
        for y in ((LANE_FLAGS + LANE_ANCHOR[1]) / 2,
                  (LANE_ANCHOR[0] + LANE_RATE[1]) / 2,
                  (LANE_RATE[0] + LANE_AREA[1]) / 2):
            self._pw.addItem(pg.InfiniteLine(pos=y, angle=0, movable=False,
                                             pen=pg.mkPen((70, 70, 70), width=1)))

        if st.transitions:
            # 转场阴影覆盖全部信号轨，展示变化到稳定触发的过程。
            self._pw.addItem(pg.BarGraphItem(
                x0=[a for a, _ in st.transitions],
                x1=[max(b, a + duration * 0.0004) for a, b in st.transitions],
                y0=DIFF_BAND[0], y1=DIFF_BAND[1],
                brush=(110, 110, 160, 55), pen=None))

        if st.frames:
            # 同画面的首尾图片共享 interval，显示时等分并排以免互相覆盖；不改变原数据。
            share: dict[tuple, list[int]] = {}
            for i, f in enumerate(st.frames):
                share.setdefault(tuple(f["interval"]), []).append(i)
            x0 = [0.0] * len(st.frames)
            x1 = [0.0] * len(st.frames)
            for (a, b), idxs in share.items():
                w = (b - a) / len(idxs)
                for k, i in enumerate(idxs):
                    x0[i], x1[i] = a + w * k, a + w * (k + 1)
            styles = [self._frame_style(f["sources"]) for f in st.frames]
            x0 = np.array(x0)
            self._pw.addItem(pg.BarGraphItem(
                x0=x0, x1=np.maximum(np.array(x1), x0 + duration * 0.001),
                y0=LANE_FRAMES[0], y1=LANE_FRAMES[1],
                brushes=[b for b, _ in styles], pens=[p for _, p in styles]))

        self._rejected_item.setData(
            [r["time"] for r in st.rejected], [LANE_REJECTED] * len(st.rejected),
            data=[tr("timeline.rejected_tip", time=r["time"],
                     reason=r["reject_reason"]) for r in st.rejected])
        self._rejected_item.setVisible(self.session.show_rejected)
        self._pw.addItem(self._rejected_item)

        if st.requested:
            self._pw.addItem(pg.ScatterPlotItem(
                x=[r["time"] for r in st.requested],
                y=[LANE_REQUESTED] * len(st.requested),
                symbol="d", size=13, brush="#c88cff", pen=None))

        if st.screens:
            self._pw.addItem(pg.ScatterPlotItem(
                x=[a for a, _ in st.screens], y=[LANE_SCREENS] * len(st.screens),
                symbol="|", size=12, brush="#96c8ff", pen=None))

        if st.segments:
            self._pw.addItem(pg.BarGraphItem(
                x0=[s["start"] for s in st.segments], x1=[s["end"] for s in st.segments],
                y0=LANE_STT[0], y1=LANE_STT[1], brush=(130, 130, 130, 110), pen=None))

        if st.series is not None:
            self._plot_diff(st)

        self._shade_unanalyzed(st, duration)

        self._update_flags()
        self._pw.addItem(self._flags_item)
        self._pw.addItem(self._playhead)
        self._apply_tool()
        self._sync_zoom_ui()
        self._update_legend()

    def _shade_unanalyzed(self, st, duration: float) -> None:
        """阴影覆盖未分析区间，区别于已分析但无检测。放在全视频信号/STT 之上，播放头与人工标记之下，保留全局操作能力。"""
        lo, hi = (st.window if st.window else [0.0, duration])
        gaps = [(a, b) for a, b in ((0.0, lo), (hi, duration))
                if b - a > duration * 1e-4]
        if not gaps:
            return
        self._pw.addItem(pg.BarGraphItem(
            x0=[a for a, _ in gaps], x1=[b for _, b in gaps],
            y0=Y_RANGE[0], y1=Y_RANGE[1], brush=(20, 20, 20, 190), pen=None))

    def _plot_diff(self, st) -> None:
        """三种信号分轨显示及各自阈值：锚点差异或切换面积超过阈值表示变化，瞬时变化率下降表示稳定，不能重叠绘制混淆方向。"""
        s = st.series
        times = s["times"]
        ath, rth, cth = (s["anchor_threshold"], s["rate_threshold"],
                         s["cut_area_threshold"])
        for series, thr, lane, full, color, label in (
                (s["anchor"], ath, LANE_ANCHOR, ANCHOR_FULL, (90, 160, 255),
                 tr("timeline.thr_anchor", value=ath)),
                (s["rate"], rth, LANE_RATE, RATE_FULL, (255, 160, 60),
                 tr("timeline.thr_rate", value=rth)),
                (s["area"], cth, LANE_AREA, AREA_FULL, (190, 130, 255),
                 tr("timeline.thr_area", value=cth))):
            lo, hi = lane
            self._pw.addItem(pg.PlotDataItem(
                times, lo + (hi - lo) * np.clip(series / (full * thr), 0, 1),
                pen=pg.mkPen(color, width=1), autoDownsample=True))
            self._pw.addItem(pg.InfiniteLine(
                pos=lo + (hi - lo) / full, angle=0,
                pen=pg.mkPen("#f55", style=Qt.PenStyle.DashLine),
                label=label,
                # 默认居中锚点会在左边界裁掉一半标签，需调整。
                labelOpts={"position": 0.004, "color": "#f88", "movable": False,
                           "fill": (24, 24, 24, 200), "anchors": [(0, 1), (0, 1)]}))

    def _update_flags(self) -> None:
        flags = self.session.flags.flags
        self._flags_item.setData(
            [f["time"] for f in flags], [LANE_FLAGS] * len(flags),
            data=[tr("timeline.flag_tip", clock=fmt_time(f["time"]),
                     note=f" — {f['note']}" if f.get("note") else "")
                  for f in flags])

    def _on_flags_changed(self) -> None:
        self._update_flags()
        self._update_legend()

    def _on_show_rejected(self, show: bool) -> None:
        self._rejected_item.setVisible(show)
        self._update_legend()

    # 读数。

    def _on_hover(self, scene_pos) -> None:
        vb = self._pw.getViewBox()
        if not self._pw.sceneBoundingRect().contains(scene_pos):
            return
        t = float(vb.mapSceneToView(scene_pos).x())
        st = self.session.store
        if not 0 <= t <= st.duration:
            self._readout.setText(
                f"<span style='color:#777'>{tr('timeline.out_of_range')}</span>")
            return

        parts = [f"<b>t={t:.2f}</b> ({fmt_time(t)})"]
        i = st.frame_index_at(t)
        if i is not None and st.frames:
            f = st.frames[i]
            marks = "".join(_swatch(SOURCE_COLORS.get(s, (150, 150, 150))) for s in f["sources"])
            parts.append(marks + " " + tr(
                "timeline.hover_frame", index=i, time=f["time"],
                sources="+".join(source_label(s) for s in f["sources"])))
        j = st.segment_index_at(t)
        if j is not None:
            text = st.segments[j]["text"].strip()
            parts.append(f"<span style='color:#ccc'>“{text[:70]}”</span>")
        sv = st.series_at(t)
        if sv is not None:
            anchor_d, rate, area = sv
            parts.append(tr(
                "timeline.hover_signals",
                anchor=anchor_d,
                anchor_mark="↑" if anchor_d > st.series["anchor_threshold"] else "",
                rate=rate,
                rate_mark="" if rate > st.series["rate_threshold"] else "↓",
                area=area,
                area_mark="↑" if area > st.series["cut_area_threshold"] else ""))
        self._readout.setText(" &nbsp;|&nbsp; ".join(parts))

    # 同步。

    def _on_pos(self, t: float) -> None:
        if not self._dragging:
            # 不能阻止 setPos 的位置变化信号，否则时间标签冻结。监听的拖动信号不会由 setPos 发出，因此不存在反馈环。
            self._playhead.setPos(t)
            self._follow(t)

    def _follow(self, t: float) -> None:
        """播放光标离开可见范围时才重新居中，避免持续平移疲劳，也避免放大后跳转丢失光标。"""
        vb = self._pw.getViewBox()
        (x0, x1), _ = vb.viewRange()
        span = x1 - x0
        if span >= self.session.store.duration * 0.999:
            return  # 全视频视图无需跟随。
        margin = span * 0.05
        if x0 + margin <= t <= x1 - margin:
            return
        self.set_zoom(self._zoom_now(), center=t)

    def _snap(self, t: float) -> float:
        """按屏幕像素容差吸附最近启用标记，与遍历过滤器一致，缩放后视觉距离保持。"""
        try:
            tol = float(self._pw.getViewBox().viewPixelSize()[0]) * SNAP_PIXELS
        except Exception:
            tol = 0.05
        best, best_d = t, tol
        for kind in self.session.traverse:
            for m in self.session.mark_times(kind):
                d = abs(m - t)
                if d < best_d:
                    best, best_d = m, d
        return best

    def _on_mark_jumped(self, _kind: str, description: str) -> None:
        self._readout.setText(tr("timeline.jumped", description=description))

    def scrub_drag(self, ev, t: float) -> None:
        """视图上左键拖动实时改变播放位置。"""
        e = self.session.engine
        if ev.isStart():
            e.begin_scrub()
        e.scrub_to(t)
        if ev.isFinish():
            e.end_scrub()

    def _on_playhead_drag(self, line) -> None:
        self._dragging = True
        self.session.engine.scrub_to(float(line.value()))

    def _on_playhead_drop(self, line) -> None:
        if self._dragging:
            self._dragging = False
            self.session.engine.scrub_to(float(line.value()))
            self.session.engine.end_scrub()

    def _on_click(self, ev) -> None:
        if ev.button() != Qt.MouseButton.LeftButton or self.effective_tool() != "scrub":
            return
        p = self._pw.getViewBox().mapSceneToView(ev.scenePos())
        t = float(p.x())
        if not 0 <= t <= self.session.store.duration:
            return
        if ev.modifiers() & Qt.KeyboardModifier.ShiftModifier:
            # 在原位置可删除标记，容差按屏幕宽度换算，保证不同缩放下都能点中可见标记。
            (x0, x1), _ = self._pw.getViewBox().viewRange()
            i = self.session.flags.index_at(t, within=max((x1 - x0) * 0.01, 0.2))
            if i is not None:
                self.session.flags.remove(i)
            return
        # 吸附最近标记，避免手动估计时间坐标。
        self.session.engine.seek(self._snap(t))
