"""独立窗口基类。bind 记录与长寿命 Session 对象的信号连接，关闭时全部断开，防止 lambda 引用已销毁控件及对象泄漏。统一连接语言信号，保证各窗口执行 retranslate。"""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QWidget


def fmt_time(t: float) -> str:
    m, s = divmod(max(0.0, t), 60)
    return f"{int(m):02d}:{s:05.2f}"


class ChildWindow(QWidget):
    def __init__(self, session):
        super().__init__()
        self.session = session
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self._conns: list[tuple] = []
        self.bind(session.languageChanged, self.retranslate)

    def retranslate(self) -> None:
        """重新填充当前语言文本；无默认空实现，避免新窗口漏翻译。有意无需翻译的窗口也须显式实现。"""
        raise NotImplementedError(f"{type(self).__name__}.retranslate() 未实现")

    def bind(self, signal, slot) -> None:
        signal.connect(slot)
        self._conns.append((signal, slot))

    def _unbind_all(self) -> None:
        for signal, slot in self._conns:
            try:
                signal.disconnect(slot)
            except (RuntimeError, TypeError):
                pass  # 连接已解除或发送者已销毁。
        self._conns.clear()

    def closeEvent(self, ev) -> None:
        self._unbind_all()
        super().closeEvent(ev)
