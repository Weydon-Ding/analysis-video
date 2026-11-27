"""帧同步窗口自动显示当前位置所属画面的抽帧、依据和对白，供与播放器当前帧并排核对。"""
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QLabel, QScrollArea, QVBoxLayout, QWidget

from ..i18n import tr
from ..session import Session, source_label
from . import ChildWindow, fmt_time


class FrameSyncWindow(ChildWindow):
    def __init__(self, session: Session):
        super().__init__(session)
        self.resize(560, 640)
        self._idx: int | None = -1  # -1 表示尚未初始化，区别于 None。
        self._pixmaps: dict[str, QPixmap] = {}
        self._current_pm: QPixmap | None = None

        layout = QVBoxLayout(self)
        self._image = QLabel("--")
        self._image.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._image.setMinimumSize(320, 180)
        self._image.setStyleSheet("background:#111; color:#888;")
        layout.addWidget(self._image, stretch=1)

        self._meta = QLabel()
        self._meta.setTextFormat(Qt.TextFormat.RichText)
        self._meta.setWordWrap(True)
        self._meta.setAlignment(Qt.AlignmentFlag.AlignTop)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(self._meta)
        scroll.setFixedHeight(240)
        layout.addWidget(scroll)

        self.bind(session.engine.positionChanged, self._on_pos)
        self.bind(session.store.reloaded, self._refresh)
        self.bind(session.showRejectedChanged, self._on_show_rejected)
        self._on_pos(session.engine.position())

    def _on_show_rejected(self, _show: bool) -> None:
        self._refresh()

    def retranslate(self) -> None:
        """显示内容由 _render 组装，重新渲染即可翻译。"""
        self._refresh()

    # 更新。

    def _on_pos(self, t: float) -> None:
        idx = self.session.store.frame_index_at(t)
        if idx != self._idx:
            self._idx = idx
            self._render()

    def _refresh(self) -> None:
        self._idx = -1
        self._pixmaps.clear()
        self._on_pos(self.session.engine.position())

    def _pixmap(self, rel: str) -> QPixmap | None:
        if rel not in self._pixmaps:
            p = self.session.out_dir / rel
            if not p.exists():
                return None
            if len(self._pixmaps) > 32:
                self._pixmaps.clear()
            self._pixmaps[rel] = QPixmap(str(p))
        return self._pixmaps[rel]

    def _render(self) -> None:
        st = self.session.store
        if self._idx is None or not st.frames:
            self._current_pm = None
            self._image.clear()  # setPixmap 会清除 setText 的文字，注意调用顺序。
            self._image.setText(tr("fsync.no_frame"))
            self._meta.setText("")
            return
        f = st.frames[self._idx]
        pm = self._pixmap(f["image"])
        self._current_pm = pm
        self._apply_scaled()

        parts = [
            tr("fsync.head", time=f["time"], clock=fmt_time(f["time"]),
               start=f["interval"][0], end=f["interval"][1], yavg=f.get("yavg")),
            tr("fsync.detected",
               sources=" + ".join(source_label(s) for s in f["sources"])),
            f"<span style='color:gray'>{f['image']}</span>",
        ]
        for r in f.get("reasons", []):
            parts.append(tr("fsync.reason", reason=r))
        for td in f.get("trigger_dialogue", []):
            parts.append(tr("fsync.trigger_dialogue", clock=fmt_time(td["start"]),
                            text=td["text"]))
        parts.append(tr("fsync.dialogue_count", count=len(f.get("dialogue", []))))

        if self.session.show_rejected:
            rej = st.rejected_in(f["interval"][0], f["interval"][1])
            if rej:
                parts.append(tr("fsync.rejected_head"))
                for r in rej:
                    # reject_reason 是核心动态诊断代码，原样显示，避免 GUI 解析耦合。
                    parts.append(tr(
                        "fsync.rejected_item", time=r["time"],
                        reason=r["reject_reason"],
                        extra="".join(f" ★{x}" for x in r.get("reasons", []))))
        self._meta.setText("<br>".join(parts))

    def _apply_scaled(self) -> None:
        pm = self._current_pm
        if pm is None:
            self._image.clear()
            self._image.setText(tr("fsync.no_image"))
            return
        self._image.setPixmap(pm.scaled(
            self._image.size(), Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation))

    def resizeEvent(self, ev) -> None:
        self._apply_scaled()
        super().resizeEvent(ev)
