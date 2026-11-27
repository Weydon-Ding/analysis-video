"""统一管理原视频来源展示与打开方式。URL 按需调用核心解析，不复制解析规则，也不写入 metadata 触发数据格式升级。"""
import subprocess
import sys
from pathlib import Path

from analysis_video import manifest
from analysis_video.errors import CliError
from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices

# 平台不同，文件管理器名称和定位能力不同；文案键与 reveal 实现放在一起维护。
REVEAL_LABEL_KEY = ("hub.loc.reveal_macos" if sys.platform == "darwin"
                    else "hub.loc.reveal_windows" if sys.platform == "win32"
                    else "hub.loc.reveal_other")


def source_files(root: Path, video_path: Path) -> tuple[Path, Path | None]:
    """从 state 获取视频及可选字幕输入，统一用 manifest.load_state。未分析时采用打开 GUI 的视频路径。会话中状态格式变化导致读取失败时隐藏该行等待后续事件，不使控制中心崩溃。"""
    try:
        source = manifest.load_state(root).get("source", {})
    except (CliError, OSError):
        source = {}
    video = Path(source["path"]) if source.get("path") else video_path
    subtitle = source.get("subtitle") or {}
    return video, (Path(subtitle["path"]) if subtitle.get("path") else None)


def source_url(video_path: Path) -> str | None:
    """原始网页地址由核心 origin.resolve 提供，缺失返回 None。延迟导入但不吞 ImportError，调用方区分没有 URL 与核心能力缺失；只允许 http/https 交给浏览器。"""
    from analysis_video.origin import resolve

    info = resolve(video_path)
    url = info.get("url") if info else None
    return url if url and QUrl(url).scheme().lower() in ("http", "https") else None


def open_url(url: str) -> None:
    """在默认浏览器打开原始网页。"""
    QDesktopServices.openUrl(QUrl(url))


def reveal(path: Path) -> None:
    """在文件管理器中定位文件，而非用关联程序播放。按平台调用定位命令，参数用列表、不经过 shell，安全处理空格和特殊字符。失败不阻断审阅，用户仍可复制路径。"""
    if sys.platform == "darwin":
        subprocess.run(["open", "-R", str(path)], check=False)
    elif sys.platform == "win32":
        # Explorer 的 /select,路径 必须作为单个参数；成功定位也可能返回 1，不据此判断失败。
        subprocess.run(["explorer", f"/select,{path}"], check=False)
    else:
        # X/Wayland 无统一选中文件接口，退回打开父目录，由 Qt 选择桌面文件管理器。
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path.parent)))
