"""应用级快捷键路由，所有独立窗口共用。文本输入、模态与弹出界面优先；活动窗口 handle_shortcut 先处理上下文键及释放事件。

非拉丁输入法下既需 physical_key 解析，也需事件能到达过滤器；不该启用输入法的浏览控件必须关闭输入法，防止 IME 吞键。由 test_only_text_inputs_keep_the_input_method_on 固定该约束。"""
from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtWidgets import QAbstractSpinBox, QApplication, QLineEdit, QPlainTextEdit, QTextEdit

from .keys import physical_key
from .playback import RATES

_EDIT_WIDGETS = (QLineEdit, QTextEdit, QPlainTextEdit, QAbstractSpinBox)


class ShortcutRouter(QObject):
    def __init__(self, session):
        super().__init__(session)
        self.session = session
        QApplication.instance().installEventFilter(self)

    def eventFilter(self, obj, ev):
        press = ev.type() == QEvent.Type.KeyPress
        if not press and ev.type() != QEvent.Type.KeyRelease:
            return False
        app = QApplication.instance()
        # 模态对话框或下拉弹出窗口优先。
        if app.activeModalWidget() is not None or app.activePopupWidget() is not None:
            return False
        # 仅在输入控件所属窗口处于活动状态时让出快捷键，避免其他非活动窗口的焦点使全局快捷键失效。
        active = QApplication.activeWindow()
        fw = QApplication.focusWidget()
        if isinstance(fw, _EDIT_WIDGETS):
            if active is None or fw.window() is active:
                if press and physical_key(ev) == Qt.Key.Key_Escape:
                    fw.clearFocus()  # 结束编辑后恢复快捷键。
                    return True
                return False
        # Ctrl、Command、Alt 组合留给应用和系统，不拦截。
        blocking = (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier
                    | Qt.KeyboardModifier.MetaModifier)
        if ev.modifiers() & blocking:
            return False
        # 活动窗口上下文操作优先。
        handler = getattr(active, "handle_shortcut", None)
        if handler is not None and handler(ev):
            return True
        return self._dispatch(ev) if press else False

    def _dispatch(self, ev) -> bool:
        s = self.session
        e = s.engine
        key = physical_key(ev)   # 按物理位置解析，并归一 Shift 标点。
        shift = bool(ev.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        repeat = ev.isAutoRepeat()

        if key in (Qt.Key.Key_Space, Qt.Key.Key_K):
            if not repeat:
                e.toggle()
            return True
        if key == Qt.Key.Key_Left:
            e.seek_relative(-5.0)
            return True
        if key == Qt.Key.Key_Right:
            e.seek_relative(5.0)
            return True
        if key == Qt.Key.Key_J:
            e.seek_relative(-10.0)
            return True
        if key == Qt.Key.Key_L:
            e.seek_relative(10.0)
            return True
        if key == Qt.Key.Key_Comma:
            self._rate_step(-1) if shift else e.step_frame(-1)
            return True
        if key == Qt.Key.Key_Period:
            self._rate_step(+1) if shift else e.step_frame(+1)
            return True
        if key == Qt.Key.Key_M:
            if not repeat:
                e.set_muted(not e.muted)
            return True
        if key == Qt.Key.Key_Home:
            e.seek(0.0)
            return True
        if key == Qt.Key.Key_End:
            e.seek(e.duration - 0.1)
            return True
        if Qt.Key.Key_0 <= key <= Qt.Key.Key_9:
            e.seek(e.duration * (key - Qt.Key.Key_0) / 10.0)
            return True
        # 上下键遍历启用类型的最近标记，常用三类另有专用键。
        if key == Qt.Key.Key_Down:
            s.jump_mark(forward=True)
            return True
        if key == Qt.Key.Key_Up:
            s.jump_mark(forward=False)
            return True
        if key == Qt.Key.Key_N:
            s.jump_mark(forward=not shift, kinds=["frame"])
            return True
        if key == Qt.Key.Key_G:
            s.jump_mark(forward=not shift, kinds=["flag"])
            return True
        if key == Qt.Key.Key_R:
            if not repeat:
                s.toggle_rejected()
            return True
        if key == Qt.Key.Key_F:
            if not repeat:
                s.flags.toggle(e.position())  # 同位置再次操作即可取消标记。
            return True
        if key == Qt.Key.Key_Slash and shift:   # Shift+/ 对应问号帮助。
            if not repeat:
                s.show_shortcut_help()
            return True
        return False

    def _rate_step(self, direction: int) -> None:
        e = self.session.engine
        i = min(range(len(RATES)), key=lambda i: abs(RATES[i] - e.rate))
        e.set_rate(RATES[max(0, min(len(RATES) - 1, i + direction))])
