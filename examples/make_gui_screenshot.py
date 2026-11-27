"""离屏截取展示真实分析结果的 GUI 窗口。

使用 QT_QPA_PLATFORM=offscreen 和 QWidget.grab()，避免截图混入桌面、鼠标、窗口装饰和个人文件名。方法与 GUI 测试一致。

在首次创建 QSettings 前切换为 IniFormat 并指向临时目录，同时显式指定语言，防止截图依赖用户已有设置或覆盖其真实设置。macOS 的 NativeFormat 会忽略自定义目录，因此必须切换格式。

窗口布局、数据和尺寸可复现，但系统字体会导致跨机器字距不同。先生成并分析演示视频，再运行本脚本。"""
import argparse
import contextlib
import io
import os
import shutil
import tempfile
import time
from pathlib import Path

# 必须在导入 PySide6 前设置；平台插件在 QApplication 创建时确定，之后修改无效。
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication

from analysis_video_gui import app as gui_app, i18n
from analysis_video_gui.session import REGISTRY, Session

WINDOWS = [wid for wid, _key in REGISTRY]

# 工作台合成布局用于一图展示工具的全部窗口。各窗口尺寸足以完整显示内容：控制中心窄而长，时间线横跨全宽。
HUB = "__hub__"
WORKBENCH = [
    [("player", 956, 660), ("gallery", 956, 660)],
    [("frame_sync", 440, 480), ("dialogue", 440, 480), ("compare", 620, 480), (HUB, 380, 480)],
    [("timeline", 1928, 520)],
]
PAD, GAP, TITLE_H = 16, 14, 26


def ascii_title(s: str) -> str:
    """将窗口标题中的圈号、长破折号替换为等义 ASCII，以适配内置字体。不能直接删去序号，否则无法与控制中心窗口列表对应。"""
    out = []
    for ch in s:
        o = ord(ch)
        if 0x2460 <= o <= 0x2473:        # ① .. ⑳
            out.append(f"{o - 0x2460 + 1}.")
        elif ch in "—–":
            out.append("-")
        elif ch == "·":
            out.append("/")
        else:
            out.append(ch)
    return "".join(out)


def stage(path: Path) -> Path:
    """仅将视频和字幕复制到中性路径，重新分析后截取该副本。不能只复制分析目录，因为 state.json 仍记录旧绝对路径；重新分析才能隐藏账号名并统一截图中的路径长度。"""
    # 优先使用 /tmp；macOS 的 gettempdir() 常返回较长的 /var/folders/.../T，容易再次触发路径省略。
    base = Path("/tmp") if Path("/tmp").is_dir() else Path(tempfile.gettempdir())
    dst_dir = base / "analysis-video-demo"
    if dst_dir.exists():
        shutil.rmtree(dst_dir)
    dst_dir.mkdir(parents=True)
    for item in path.parent.iterdir():
        if item.is_file() and item.name.startswith(path.stem):
            shutil.copy2(item, dst_dir / item.name)

    staged = dst_dir / path.name
    from analysis_video.cli import main as cli_main
    with contextlib.redirect_stdout(io.StringIO()):   # 分析流程的 JSON 不属于本脚本输出。
        rc = cli_main(["analyze", str(staged)])
    if rc != 0:
        raise SystemExit(f"无法分析复制后的文件（退出码 {rc}）：{staged}")
    return staged


def isolate_settings() -> None:
    """将 QSettings 指向临时目录，必须在创建首个 QSettings 实例前调用。"""
    QSettings.setDefaultFormat(QSettings.Format.IniFormat)
    QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope,
                      tempfile.mkdtemp(prefix="analysis-video-shot-"))


def capture(path: Path, wid: str, lang: str, at: float, size: tuple[int, int],
            out: Path) -> None:
    isolate_settings()
    i18n.set_language(lang)
    qapp = QApplication([])
    # 复用 GUI 入口的路径解析函数，避免自行拼接 .analysis 后与目录规则脱节。
    video, out_dir = gui_app._resolve(path)
    session = Session(video, out_dir)
    if not session.store.metadata:
        raise SystemExit(f"没有分析结果：{out_dir}\n"
                         f"请先运行 `analysis-video analyze {path}`。")

    session.engine.seek(at)
    window = session.open_window(wid)
    window.resize(*size)

    # 窗口刚创建时，图库缩略图和 pyqtgraph 布局尚未完成；先充分处理事件循环，再截图。
    deadline = time.monotonic() + 3.0
    while time.monotonic() < deadline:
        qapp.processEvents()
        time.sleep(0.01)

    out.parent.mkdir(parents=True, exist_ok=True)
    if not window.grab().save(str(out)):
        raise SystemExit(f"无法保存截图：{out}")


def capture_workbench(path: Path, lang: str, at: float, out: Path,
                      max_width: int = 0, colors: int = 0) -> None:
    """逐个截取七个窗口后用 Pillow 合成工作台，避免整屏截图混入桌面和个人信息。grab() 不包含标题栏，因此在此自行绘制标题条，明确各面板对应的窗口。"""
    from PIL import Image, ImageDraw

    from demo_style import BG, INK, MUTED, PANEL, RULE, text

    isolate_settings()
    i18n.set_language(lang)
    qapp = QApplication([])
    video, out_dir = gui_app._resolve(path)
    session = Session(video, out_dir)
    if not session.store.metadata:
        raise SystemExit(f"没有分析结果：{out_dir}\n"
                         f"请先运行 `analysis-video analyze {path}`。")
    session.engine.seek(at)

    from analysis_video_gui.windows.hub import HubWindow

    # 先创建所有窗口并设置尺寸，再处理事件；逐个创建、立即截图会使图库定时加载的缩略图尚未显示。
    widgets: dict[str, object] = {}
    for row in WORKBENCH:
        for wid, w, h in row:
            win = HubWindow(session) if wid == HUB else session.open_window(wid)
            win.resize(w, h)
            widgets[wid] = win

    deadline = time.monotonic() + 6.0
    while time.monotonic() < deadline:
        qapp.processEvents()
        time.sleep(0.01)

    inner = max(sum(w for _, w, _ in row) + GAP * (len(row) - 1) for row in WORKBENCH)
    height = PAD * 2 + sum(TITLE_H + row[0][2] for row in WORKBENCH) + GAP * (len(WORKBENCH) - 1)
    canvas = Image.new("RGB", (inner + PAD * 2, height), BG)
    draw = ImageDraw.Draw(canvas)

    tmp = Path(tempfile.mkdtemp(prefix="analysis-video-wb-"))
    y = PAD
    for row in WORKBENCH:
        x = PAD
        for wid, w, h in row:
            shot = tmp / f"{wid}.png"
            if not widgets[wid].grab().save(str(shot)):
                raise SystemExit(f"无法截取窗口：{wid}")
            title = (widgets[wid].windowTitle() if wid == HUB
                     else session.window_title(wid))
            draw.rectangle([x, y, x + w - 1, y + TITLE_H - 1], fill=PANEL, outline=RULE)
            text(draw, (x + 10, y + TITLE_H / 2), ascii_title(title), 13, fill=INK,
                 anchor="lm")
            canvas.paste(Image.open(shot).convert("RGB").resize((w, h)), (x, y + TITLE_H))
            draw.rectangle([x, y, x + w - 1, y + TITLE_H + h - 1], outline=RULE)
            x += w + GAP
        y += TITLE_H + row[0][2] + GAP

    text(draw, (canvas.width - PAD, height - PAD + 2),
         "analysis-video-gui / offscreen capture, examples/make_gui_screenshot.py",
         12, fill=MUTED, anchor="rs")

    # 先按完整尺寸渲染，最后仅缩小一次。直接缩小窗口会让 Qt 重新布局并截断图例或表格；单次重采样只略微降低文字锐度。
    if max_width and canvas.width > max_width:
        canvas = canvas.resize(
            (max_width, round(canvas.height * max_width / canvas.width)),
            Image.LANCZOS)

    # 减少调色板颜色数以压缩体积。缩放会生成大量过渡色，使原本少色的 UI 接近照片。关闭抖动，避免细碎噪点降低压缩率。
    if colors:
        canvas = canvas.quantize(colors=colors, method=Image.Quantize.MEDIANCUT,
                                 dither=Image.Dither.NONE)

    out.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out, "PNG", optimize=True)
    shutil.rmtree(tmp, ignore_errors=True)


def main() -> int:
    root = Path(__file__).resolve().parent.parent
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--path", type=Path, default=root / "docs/media/demo-pipeline.mp4",
                    help="视频文件或 .analysis 目录")
    ap.add_argument("--window", choices=[*WINDOWS, "workbench"], default="timeline",
                    help="要截取的窗口（默认：timeline，同时显示三个信号和判定阈值）。"
                         "workbench 会将七个窗口合成为一张图")
    ap.add_argument("--stage", action="store_true",
                    help="将视频和分析结果复制到临时目录后截图 — "
                         "隐藏控制中心绝对路径中的主目录（账号名）。"
                         "workbench 模式默认启用")
    ap.add_argument("--no-stage", dest="stage", action="store_false")
    ap.set_defaults(stage=None)
    # 最大宽度 1400px：网页正文约 1040 CSS px，保留 1960px 原图只会增加传输量。传入 0 可禁用缩小。
    ap.add_argument("--max-width", type=int, default=1400,
                    help="工作台合成图的最大宽度（像素；默认 1400，0 表示不缩小）")
    ap.add_argument("--colors", type=int, default=256,
                    help="调色板颜色数（默认 256，0 表示真彩色），直接影响文件大小")
    ap.add_argument("--lang", choices=i18n.CODES, default="en", help="界面语言")
    ap.add_argument("--at", type=float, default=20.0,
                    help="播放位置（秒），默认位于板书画面中间")
    ap.add_argument("--size", default="1400x760", help="窗口尺寸（宽x高）")
    ap.add_argument("--out", type=Path, default=None,
                    help="默认：docs/media/gui-<窗口>.png")
    args = ap.parse_args()

    out = args.out or root / f"docs/media/gui-{args.window}.png"
    path = args.path
    if args.stage or (args.stage is None and args.window == "workbench"):
        path = stage(path)

    if args.window == "workbench":
        capture_workbench(path, args.lang, args.at, out, args.max_width, args.colors)
    else:
        w, _, h = args.size.partition("x")
        capture(path, args.window, args.lang, args.at, (int(w), int(h)), out)
    print(f"{out} ({out.stat().st_size / 1024:.0f} KB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
