"""analysis-video-gui 入口，接受视频或 .analysis 目录。"""
import argparse
import sys
from pathlib import Path

from analysis_video import manifest
from analysis_video.errors import CliError
from PySide6.QtWidgets import QApplication

from . import i18n
from .i18n import tr


# 将核心 CliError.kind 映射到 GUI 文案及参数。核心消息为中文，GUI 按用户语言从 details 重建，不解析消息字符串。state.json 的父目录即 out_dir。
_ERRORS = {
    "video-not-found": lambda d: tr("app.err.no_file", path=d["path"]),
    "not-analyzed": lambda d: tr("app.err.no_state", out_dir=d["path"]),
    "source-missing": lambda d: tr("app.err.source_missing", src=d["source"]),
    "schema-mismatch": lambda d: tr("app.err.schema", out_dir=Path(d["path"]).parent,
                                    expected=d["expected"], found=d["found"]),
}


def _die(e: CliError) -> SystemExit:
    """将核心拒绝转为 GUI 启动错误；未知 kind 保留核心消息，不能因无翻译而吞掉错误。"""
    render = _ERRORS.get(e.kind)
    return SystemExit(render(e.details) if render else str(e))


def _state(out_dir: Path) -> dict:
    """状态读取与格式验证统一交给核心 manifest，避免 GUI 接受 CLI 拒绝的旧数据，直到窗口访问缺字段才崩溃。"""
    try:
        return manifest.load_state(out_dir)
    except CliError as e:
        raise _die(e) from e


def _resolve(path: Path) -> tuple[Path, Path]:
    """视频或分析目录统一经 manifest.resolve_target 解析，避免 CLI/GUI 对相同路径作出不同判断。"""
    try:
        video, out_dir = manifest.resolve_target(path)
    except CliError as e:
        raise _die(e) from e
    # 视频入口也验证已有 state 格式，堵住绕过目录入口验证的路径；首次分析无状态文件则通过。
    _state(out_dir)
    return video, out_dir


def main(argv: list[str] | None = None) -> int:
    # 在 argparse 前初始化语言，使帮助与启动错误也本地化；此时尚无 QApplication。
    i18n.init()

    parser = argparse.ArgumentParser(
        prog="analysis-video-gui", description=tr("app.description"))
    parser.add_argument("path", type=Path, help=tr("app.arg.path"))
    args = parser.parse_args(argv)

    video, out_dir = _resolve(args.path)

    app = QApplication(sys.argv if argv is None else [sys.argv[0], *argv])
    app.setApplicationName("analysis-video-gui")

    from .session import Session
    from .windows.hub import HubWindow

    session = Session(video, out_dir)
    # 产物是否存在由 Store 选定分析单位后判断，不在入口重复拼装目录。
    if not session.store.metadata:
        print(tr("app.warn.no_outputs", out_dir=out_dir), file=sys.stderr)

    hub = HubWindow(session)
    hub.show()
    session.restore_layout()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
