"""对白同步窗口：高亮并居中滚动当前句，点击跳到对应时间。"""
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import QListWidget, QListWidgetItem, QVBoxLayout, QWidget

from ..session import Session
from . import ChildWindow, fmt_time

DIM = QColor(140, 140, 140)


class DialogueSyncWindow(ChildWindow):
    def __init__(self, session: Session):
        super().__init__(session)
        self.resize(460, 720)
        self._idx: int | None = None

        layout = QVBoxLayout(self)
        self._list = QListWidget()
        self._list.setWordWrap(True)
        self._list.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # 全局快捷键优先。
        self._list.itemClicked.connect(self._on_item_clicked)
        layout.addWidget(self._list)

        self.bind(session.engine.positionChanged, self._on_pos)
        self.bind(session.store.reloaded, self._populate)
        self._populate()

    def retranslate(self) -> None:
        """此窗仅显示原对白和时间，无需翻译；标题由 Session 更新。显式空实现区别于遗漏。"""

    def _on_item_clicked(self, item) -> None:
        self.session.engine.seek(item.data(Qt.ItemDataRole.UserRole))

    def _populate(self) -> None:
        st = self.session.store
        triggers = {(td["start"], td["text"])
                    for f in st.frames for td in f.get("trigger_dialogue", [])}
        self._list.clear()
        for seg in st.segments:
            star = "★ " if (seg["start"], seg["text"]) in triggers else ""
            item = QListWidgetItem(f"{star}[{fmt_time(seg['start'])}] {seg['text']}")
            item.setData(Qt.ItemDataRole.UserRole, seg["start"])
            item.setForeground(DIM)
            self._list.addItem(item)
        self._idx = None
        self._on_pos(self.session.engine.position())

    def _on_pos(self, t: float) -> None:
        idx = self.session.store.segment_index_at(t)
        if idx == self._idx:
            return
        if self._idx is not None and self._idx < self._list.count():
            prev = self._list.item(self._idx)
            prev.setForeground(DIM)
            font = prev.font()
            font.setBold(False)
            prev.setFont(font)
        self._idx = idx
        if idx is None:
            return
        item = self._list.item(idx)
        item.setForeground(self.palette().text())
        item.setFont(self._bold_font(item))
        self._list.scrollToItem(item, QListWidget.ScrollHint.PositionAtCenter)

    def _bold_font(self, item) -> QFont:
        font = item.font()
        font.setBold(True)
        return font
