"""分析目录中可随时重建的内部文件。"""
from pathlib import Path

from .errors import CliError, EXIT_INPUT


VIDEO = "video.mkv"
SIGNALS = "detect_signals.npz"
ADAPTIVE = "detect_adaptive.json"
FILES = (VIDEO, SIGNALS, ADAPTIVE)


def directory(out_dir: Path) -> Path:
    path = out_dir / "cache"
    if path.is_symlink() or path.resolve() != out_dir.resolve() / "cache":
        raise CliError(EXIT_INPUT, "unsafe-output-directory", f"不是分析目录内的普通目录：{path}")
    return path


def read_path(out_dir: Path, name: str) -> Path:
    current = directory(out_dir) / name
    legacy = out_dir / name
    return legacy if not current.is_file() and legacy.is_file() else current


def write_path(out_dir: Path, name: str) -> Path:
    path = directory(out_dir) / name
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_symlink() or path.resolve() != path.parent.resolve() / name:
        raise CliError(EXIT_INPUT, "unsafe-output-directory", f"不是缓存目录内的普通文件：{path}")
    return path
