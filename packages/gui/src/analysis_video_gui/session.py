"""Session 是非可视协调中心。窗口彼此独立，时间由 engine、数据由 store、窗口创建跟踪由此统一管理；新窗口注册到 REGISTRY 后自动出现在控制中心。"""
from pathlib import Path

from PySide6.QtCore import QByteArray, QObject, Signal
from PySide6.QtWidgets import QApplication, QMessageBox

from . import i18n
from .flags import FlagStore
from .i18n import tr
from .playback import PlayerEngine
from .settings import app_settings
from .shortcuts import ShortcutRouter
from .store import Store


def _factories():
    from .windows.compare import CompareWindow
    from .windows.dialogue_sync import DialogueSyncWindow
    from .windows.frame_sync import FrameSyncWindow
    from .windows.gallery import GalleryWindow
    from .windows.player import PlayerWindow
    from .windows.timeline import TimelineWindow
    return {
        "player": PlayerWindow,
        "frame_sync": FrameSyncWindow,
        "dialogue": DialogueSyncWindow,
        "timeline": TimelineWindow,
        "gallery": GalleryWindow,
        "compare": CompareWindow,
    }


# 窗口 ID 与文案键配对，显示名动态按当前语言获取，避免切换后标题仍用旧语言。
REGISTRY = [
    ("player", "win.player"),
    ("frame_sync", "win.frame_sync"),
    ("dialogue", "win.dialogue"),
    ("timeline", "win.timeline"),
    ("gallery", "win.gallery"),
    ("compare", "win.compare"),
]
WINDOW_KEY = dict(REGISTRY)

DEFAULT_OPEN = ["player", "frame_sync", "dialogue", "timeline"]

# 时间标记类型包含键、名称键和默认遍历状态。STT 分段过多，默认不加入统一跳转，但仍显示轨道与图例，可由用户开启。
MARK_KINDS = [
    ("frame", "mark.frame", True),
    ("rejected", "mark.rejected", True),
    ("screen", "mark.screen", False),
    ("flag", "mark.flag", True),
    ("requested", "mark.requested", True),
    ("transition", "mark.transition", False),
    ("segment", "mark.segment", False),
]
_MARK_KEY = {kind: key for kind, key, _ in MARK_KINDS}


def mark_label(kind: str) -> str:
    """动态获取标记类型名称，不固化为模块常量。"""
    return tr(_MARK_KEY.get(kind, kind))


def window_label(wid: str) -> str:
    return tr(WINDOW_KEY.get(wid, wid))


def source_label(source: str) -> str:
    """检测依据为开放集合，未知值原样显示，不虚构目录键或留空。"""
    key = f"source.{source}"
    return tr(key) if i18n.has(key) else source


class Session(QObject):
    showRejectedChanged = Signal(bool)
    windowsChanged = Signal()
    traverseChanged = Signal()           # 遍历的标记类型改变。
    markJumped = Signal(str, str)        # 类型键与可读说明。

    unitChanged = Signal(str)            # 切换分析单位。
    languageChanged = Signal(str)        # UI 语言改变，窗口调用 retranslate 跟随。

    def __init__(self, video_path: Path, out_dir: Path, unit: str | None = None):
        super().__init__()
        self.video_path = video_path
        self.root = out_dir            # 视频根目录存转录、检测缓存与人工标记。
        self.store = Store(video_path, out_dir, unit)
        self.engine = PlayerEngine(video_path, self.store.duration)
        self.flags = FlagStore(self.root)
        self.settings = app_settings()
        # 默认显示淘汰候选，方便审查为何未提取；按 R 可关闭。
        self.show_rejected = True
        self.traverse = {k for k, _, on in MARK_KINDS if on}
        self.windows: dict[str, object] = {}
        self.router = ShortcutRouter(self)

    @property
    def out_dir(self) -> Path:
        """当前分析单位目录随 Store 动态变化，不能缓存快照；视频级转录及标记使用 root。"""
        return self.store.out_dir

    # 标记遍历。

    def mark_times(self, kind: str) -> list[float]:
        """按类型提供跳转时间；人工标记来自 FlagStore，其余来自产物。"""
        return self.flags.times() if kind == "flag" else self.store.mark_times(kind)

    def set_traverse(self, kind: str, on: bool) -> None:
        self.traverse.add(kind) if on else self.traverse.discard(kind)
        self.traverseChanged.emit()

    def jump_mark(self, forward: bool = True, kinds=None) -> float | None:
        """准确跳转前后最近标记，不按类型设优先级；未指定 kinds 时混合当前启用类型。"""
        kinds = self.traverse if kinds is None else set(kinds)
        now = self.engine.position()
        best: tuple[float, str] | None = None
        for kind in kinds:
            t = Store._jump(self.mark_times(kind), now, forward)
            if t is None:
                continue
            if best is None or (t < best[0] if forward else t > best[0]):
                best = (t, kind)
        if best is None:
            return None
        target, kind = best
        self.engine.seek(target)
        self.markJumped.emit(kind, self._describe_mark(kind, target))
        return target

    def _describe_mark(self, kind: str, t: float) -> str:
        times = self.mark_times(kind)
        idx = times.index(t) + 1 if t in times else 0
        return tr("mark.described", label=mark_label(kind), index=idx,
                  total=len(times), time=t)

    # 窗口管理。

    def open_window(self, wid: str):
        if wid in self.windows:
            w = self.windows[wid]
            w.raise_()
            w.activateWindow()
            return w
        w = _factories()[wid](self)
        w.setWindowTitle(self.window_title(wid))
        self.windows[wid] = w
        w.destroyed.connect(lambda _=None, wid=wid: self._on_closed(wid))
        geo = self.settings.value(f"geo/{wid}")
        if isinstance(geo, QByteArray):
            w.restoreGeometry(geo)
        w.show()
        self.windowsChanged.emit()
        return w

    def window_title(self, wid: str) -> str:
        """Session 统一组装窗口标题，保持视频名与窗口类型格式一致。"""
        return f"{window_label(wid)} — {self.video_path.name}"

    def close_window(self, wid: str) -> None:
        w = self.windows.get(wid)
        if w is not None:
            w.close()

    def _on_closed(self, wid: str) -> None:
        self.windows.pop(wid, None)
        try:
            self.windowsChanged.emit()
        except RuntimeError:
            pass  # 退出期间控制中心已销毁，忽略迟到的 destroyed 回调。

    def save_layout(self) -> None:
        self.settings.setValue("open_windows", list(self.windows.keys()))
        for wid, w in self.windows.items():
            self.settings.setValue(f"geo/{wid}", w.saveGeometry())
        self.settings.sync()

    def restore_layout(self) -> None:
        saved = self.settings.value("open_windows")
        # 从未保存时用默认布局；已保存空列表代表用户选择，须尊重。
        wids = DEFAULT_OPEN if saved is None else (saved if isinstance(saved, list) else [saved])
        for wid in wids:
            if wid in WINDOW_KEY:
                self.open_window(wid)

    # 状态。

    def set_language(self, code: str) -> None:
        """切换语言只替换文字，不重建窗口，保留缩放、滚动和选择。Session 更新标题，窗口监听 languageChanged 重译内部内容。"""
        if not i18n.set_language(code):
            return
        code = i18n.current()
        self.settings.setValue(i18n.SETTINGS_KEY, code)
        self.settings.sync()
        for wid, w in self.windows.items():
            w.setWindowTitle(self.window_title(wid))
        self.languageChanged.emit(code)

    def set_unit(self, name: str) -> None:
        """切换分析单位只换数据，窗口响应 store.reloaded；视频、时钟和人工标记保持。"""
        self.store.set_unit(name)
        self.unitChanged.emit(name)

    def toggle_rejected(self) -> None:
        self.show_rejected = not self.show_rejected
        self.showRejectedChanged.emit(self.show_rejected)

    def show_shortcut_help(self) -> None:
        if getattr(self, "_help_open", False):
            return  # 防止嵌套模态框。
        self._help_open = True
        try:
            box = QMessageBox()
            box.setWindowTitle(tr("help.title"))
            box.setText(f"<pre>{tr('help.body')}</pre>")
            box.exec()
        finally:
            self._help_open = False

    def shutdown(self) -> None:
        self.engine.shutdown()
        QApplication.quit()
