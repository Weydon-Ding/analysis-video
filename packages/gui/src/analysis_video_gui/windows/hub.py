"""控制中心为会话根窗口，管理语言、窗口开关、布局及状态，关闭时退出应用。只在本应用兄弟窗口间置前，不置于其他应用之上。"""
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QFontMetrics, QGuiApplication
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QGridLayout,
                               QGroupBox, QHBoxLayout, QLabel, QPushButton,
                               QSizePolicy, QVBoxLayout, QWidget)

from .. import i18n, origin
from ..i18n import tr
from ..session import REGISTRY, Session, window_label

# 来源行：原始网页或文件、视频文件、字幕。
ROW_ORIGIN, ROW_VIDEO, ROW_SUBTITLE = range(3)


class _CopyLabel(QLabel):
    """单行标签按可用宽度中间省略，保留路径或 URL 两端信息；点击复制完整值。横向尺寸策略为 Ignored，避免长路径迫使窗口最小宽度增大。"""

    clicked = Signal()

    def __init__(self):
        super().__init__()
        self._full = ""
        self._copyable = False
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)

    def full_text(self) -> str:
        return self._full

    def set_content(self, full: str, tip: str, copyable: bool) -> None:
        self._full = full
        self._copyable = copyable
        self.setToolTip(tip)
        # 用鼠标指针提示标签可点击。
        self.setCursor(Qt.CursorShape.PointingHandCursor if copyable
                       else Qt.CursorShape.ArrowCursor)
        self._elide()

    def resizeEvent(self, ev) -> None:
        super().resizeEvent(ev)
        self._elide()

    def _elide(self) -> None:
        fm = QFontMetrics(self.font())
        self.setText(fm.elidedText(self._full, Qt.TextElideMode.ElideMiddle,
                                   max(self.contentsRect().width(), 0)))

    def mouseReleaseEvent(self, ev) -> None:
        # 按下后在控件外释放则取消，遵循按钮惯例。
        if (self._copyable and ev.button() == Qt.MouseButton.LeftButton
                and self.rect().contains(ev.position().toPoint())):
            self.clicked.emit()
        super().mouseReleaseEvent(ev)


class _SourceRow:
    """来源行统一管理名称、值、定位按钮，以及省略、提示、复制和禁用原因。直接加入公共网格，使各行列对齐。"""

    def __init__(self, grid: QGridLayout, row: int, on_copy):
        self._name = QLabel()
        self._value = _CopyLabel()
        self._button = QPushButton()
        self._title = ""
        self._target: tuple[str, object] | None = None
        self._value.clicked.connect(
            lambda: on_copy(self._title, self._value.full_text()))
        self._button.clicked.connect(self._go)
        grid.addWidget(self._name, row, 0)
        grid.addWidget(self._value, row, 1)
        grid.addWidget(self._button, row, 2)
        self.hide()

    def hide(self) -> None:
        for w in (self._name, self._value, self._button):
            w.setVisible(False)

    def set_url(self, title: str, url: str) -> None:
        """网页来源按钮打开浏览器。"""
        self._fill(title, url, ("url", url), tr("hub.loc.open_url"),
                   blocked=None, note=None)

    def set_file(self, title: str, path: Path, note: str | None = None) -> None:
        """本地文件按钮在文件管理器定位；文件缺失则禁用并说明原因，但保留路径和复制能力帮助查找。"""
        exists = path.exists()
        self._fill(title, str(path), ("file", path) if exists else None,
                   tr(origin.REVEAL_LABEL_KEY),
                   blocked=None if exists else tr("hub.loc.gone"), note=note)

    def set_blocked(self, title: str, text: str, reason: str) -> None:
        """无目标时显示说明并禁用定位及复制，说明文字不是可用路径。"""
        self._fill(title, text, None, tr("hub.loc.open_url"),
                   blocked=reason, note=None, copyable=False)

    def _fill(self, title: str, value: str, target, button_text: str, *,
              blocked: str | None, note: str | None, copyable: bool = True) -> None:
        self._title = title
        self._target = target
        self._name.setText(tr("hub.loc.name", name=title))
        tip = [value, note, tr("hub.loc.copy_hint") if copyable else None]
        self._value.set_content(value, "\n".join(t for t in tip if t), copyable)
        self._button.setText(button_text)
        self._button.setEnabled(target is not None)
        # 可用时说明目标，不可用时说明禁用原因。
        self._button.setToolTip(blocked or value)
        for w in (self._name, self._value, self._button):
            w.setVisible(True)

    def _go(self) -> None:
        kind, target = self._target   # 没有目标时按钮已禁用，不会到此。
        if kind == "url":
            origin.open_url(target)
        else:
            origin.reveal(target)


class HubWindow(QWidget):
    def __init__(self, session: Session):
        super().__init__()
        self.session = session
        self.setMinimumWidth(340)

        layout = QVBoxLayout(self)
        source = QGridLayout()
        source.setColumnStretch(1, 1)   # 剩余宽度全部分配给路径。
        self._rows = [_SourceRow(source, i, self._on_copy) for i in range(3)]
        layout.addLayout(source)
        self._url, self._resolver_missing = self._resolve_url()
        layout.addLayout(self._build_language())
        layout.addWidget(self._build_units())

        self._windows_box = QGroupBox()
        grid = QGridLayout(self._windows_box)
        self._checks: dict[str, QCheckBox] = {}
        for i, (wid, _key) in enumerate(REGISTRY):
            cb = QCheckBox()
            cb.toggled.connect(lambda on, wid=wid: self._on_toggle(wid, on))
            grid.addWidget(cb, i // 2, i % 2)
            self._checks[wid] = cb
        layout.addWidget(self._windows_box)

        row = QHBoxLayout()
        self._save_btn = QPushButton()
        self._save_btn.clicked.connect(session.save_layout)
        self._restore_btn = QPushButton()
        self._restore_btn.clicked.connect(session.restore_layout)
        self._help_btn = QPushButton()
        self._help_btn.clicked.connect(session.show_shortcut_help)
        for b in (self._save_btn, self._restore_btn, self._help_btn):
            row.addWidget(b)
        layout.addLayout(row)

        self._status = QLabel()
        self._status.setTextFormat(Qt.TextFormat.RichText)
        self._status.setWordWrap(True)
        layout.addWidget(self._status)

        session.windowsChanged.connect(self._sync_checks)
        session.languageChanged.connect(self.retranslate)
        session.store.reloaded.connect(self._update_status)
        session.store.reloaded.connect(self._sync_units)
        # 字幕更换重转录会改变 state，来源行随之更新。
        session.store.reloaded.connect(self._sync_source)

        # 用 windowsChanged 与 focusWindowChanged 互补维持本应用内置前：前者处理新窗口显示，后者处理迟到的激活事件及日常窗口切换。
        session.windowsChanged.connect(self._raise_above_siblings)
        QApplication.instance().focusWindowChanged.connect(self._on_focus_window_changed)

        self.retranslate()
        self._sync_checks()

    # 窗口堆叠顺序。

    def _on_focus_window_changed(self, win) -> None:
        """仅兄弟窗口获得焦点时抬升控制中心。None 表示转到其他应用，必须忽略；不在 Session 登记的模态框、弹出窗和控制中心自身均不触发，避免遮挡或递归。"""
        if win is None:
            return
        if any(w.windowHandle() is win for w in self.session.windows.values()):
            self._raise_above_siblings()

    def _raise_above_siblings(self) -> None:
        """只调用 raise_ 改堆叠，不调用 activateWindow 抢焦点。不能用系统全局置顶、Tool 面板或给兄弟窗设置父窗口，它们会跨应用置顶、隐藏、抢焦点或颠倒层级。"""
        self.raise_()

    # 来源。

    def _resolve_url(self) -> tuple[str | None, bool]:
        """每个会话只解析一次 URL，避免监听事件反复读磁盘。分别保存 URL 缺失与核心解析器缺失，界面明确区分。"""
        video, _subtitle = origin.source_files(self.session.root,
                                               self.session.video_path)
        if not video.exists():
            # URL 从视频旁挂信息或容器读取；原视频不存在时无需调用解析器。
            return None, False
        try:
            return origin.source_url(video), False
        except ImportError:
            return None, True

    def _sync_source(self) -> None:
        """有网页 URL 时另列本地视频路径；无 URL 时原始来源即本地文件，不重复显示。仅有字幕记录时展示字幕行。"""
        video, subtitle = origin.source_files(self.session.root,
                                              self.session.video_path)
        if self._url is not None:
            self._rows[ROW_ORIGIN].set_url(tr("hub.loc.origin"), self._url)
            self._rows[ROW_VIDEO].set_file(tr("hub.loc.video_file"), video)
        elif self._resolver_missing:
            self._rows[ROW_ORIGIN].set_blocked(tr("hub.loc.origin"),
                                               tr("hub.loc.no_resolver"),
                                               tr("hub.loc.no_resolver"))
            self._rows[ROW_VIDEO].set_file(tr("hub.loc.video_file"), video)
        else:
            self._rows[ROW_ORIGIN].set_file(tr("hub.loc.origin"), video,
                                            note=tr("hub.loc.no_url"))
            self._rows[ROW_VIDEO].hide()
        if subtitle is None:
            self._rows[ROW_SUBTITLE].hide()
        else:
            self._rows[ROW_SUBTITLE].set_file(tr("hub.loc.subtitle"), subtitle)

    def _on_copy(self, title: str, text: str) -> None:
        QGuiApplication.clipboard().setText(text)
        self._flash(tr("hub.loc.copied", name=title))

    def _flash(self, message: str) -> None:
        """复用状态行短暂反馈复制结果，不弹模态确认或新增占位控件。定时恢复原状态，以窗口为上下文避免关闭后回调。"""
        self._status.setText(message)
        QTimer.singleShot(2000, self, self._update_status)

    # 语言。

    def _build_language(self) -> QHBoxLayout:
        """语言列表始终使用各语言自身名称，方便不理解当前界面的用户切换。"""
        row = QHBoxLayout()
        self._lang_label = QLabel()
        row.addWidget(self._lang_label)
        self._lang_combo = QComboBox()
        for code, native in i18n.LANGUAGES:
            self._lang_combo.addItem(native, code)
        self._lang_combo.setCurrentIndex(self._lang_combo.findData(i18n.current()))
        self._lang_combo.currentIndexChanged.connect(self._on_language_pick)
        row.addWidget(self._lang_combo)
        row.addStretch(1)
        return row

    def _on_language_pick(self, _index: int) -> None:
        self.session.set_language(self._lang_combo.currentData())

    # 分析单位。

    def _build_units(self) -> QGroupBox:
        """多个 --range 产生多个独立结果，始终显示当前单位；切换只换数据，所有窗口同步跟随。"""
        self._units_box = QGroupBox()
        col = QVBoxLayout(self._units_box)
        self._unit_combo = QComboBox()
        self._unit_combo.currentTextChanged.connect(self._on_unit_pick)
        col.addWidget(self._unit_combo)
        self._unit_note = QLabel()
        self._unit_note.setStyleSheet("color:gray;")
        self._unit_note.setWordWrap(True)
        col.addWidget(self._unit_note)
        return self._units_box

    def _sync_units(self) -> None:
        st = self.session.store
        entries = st.available_units()
        self._unit_combo.blockSignals(True)
        self._unit_combo.clear()
        for e in entries:
            rng = e.get("range")
            span = (tr("hub.unit_span_full") if rng is None
                    else tr("hub.unit_span_range", start=rng[0], end=rng[1]))
            self._unit_combo.addItem(tr("hub.unit_item", name=e["name"], span=span),
                                     e["name"])
        if st.unit is not None:
            i = self._unit_combo.findData(st.unit)
            if i >= 0:
                self._unit_combo.setCurrentIndex(i)
        self._unit_combo.blockSignals(False)
        self._unit_combo.setEnabled(len(entries) > 1)
        if len(entries) > 1:
            self._unit_note.setText(tr("hub.unit_note_many"))
        elif entries:
            self._unit_note.setText(tr("hub.unit_note_one"))
        else:
            self._unit_note.setText(tr("hub.unit_note_none"))

    def _on_unit_pick(self, _text: str) -> None:
        name = self._unit_combo.currentData()
        if name:
            self.session.set_unit(name)

    # 窗口。

    def _on_toggle(self, wid: str, on: bool) -> None:
        if on:
            self.session.open_window(wid)
        else:
            self.session.close_window(wid)

    def _sync_checks(self) -> None:
        for wid, cb in self._checks.items():
            cb.blockSignals(True)
            cb.setChecked(wid in self.session.windows)
            cb.blockSignals(False)

    # 显示。

    def retranslate(self) -> None:
        self.setWindowTitle(tr("hub.title", name=self.session.video_path.name))
        self._sync_source()
        self._lang_label.setText(tr("hub.language"))
        # 语言可能由配置或其他窗口改变，更新当前选中项；本语言名称无需重建。
        self._lang_combo.blockSignals(True)
        self._lang_combo.setCurrentIndex(self._lang_combo.findData(i18n.current()))
        self._lang_combo.blockSignals(False)
        self._units_box.setTitle(tr("hub.units_group"))
        self._windows_box.setTitle(tr("hub.windows_group"))
        self._save_btn.setText(tr("hub.save_layout"))
        self._restore_btn.setText(tr("hub.restore_layout"))
        self._help_btn.setText(tr("hub.shortcuts"))
        for wid, cb in self._checks.items():
            cb.setText(window_label(wid))
        self._sync_units()
        self._update_status()

    def _update_status(self) -> None:
        st = self.session.store
        if st.metadata:
            self._status.setText(tr(
                "hub.status", unit=st.unit, start=st.window[0], end=st.window[1],
                screens=len(st.screens), frames=len(st.frames),
                rejected=len(st.rejected), segments=len(st.segments)))
        else:
            self._status.setText(tr("hub.status_none"))

    def closeEvent(self, ev) -> None:
        # QApplication 比控制中心寿命长，退出前断开焦点信号，避免访问销毁控件；断开失败不能阻止后续关闭。
        try:
            QApplication.instance().focusWindowChanged.disconnect(
                self._on_focus_window_changed)
        except (RuntimeError, TypeError):
            pass
        self.session.save_layout()
        self.session.shutdown()
        super().closeEvent(ev)
