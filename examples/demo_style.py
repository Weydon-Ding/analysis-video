"""演示素材共用的尺寸、配色和字体。

make_demo_video.py 与 make_context_figure.py 共用此处的视觉定义，避免同一文档中的图片风格不一致。字体仅使用 Pillow 自带的 Aileron（ImageFont.load_default(size=)），防止系统字体差异破坏可复现性，也无需额外分发字体许可证。该字体不包含中韩文字形，因此演示幻灯片和字幕使用英文。"""
from functools import cache

from PIL import ImageFont

# 演示视频使用 720p：提取帧可直接放入文档阅读，且静态幻灯片为主时文件仍只有数百 KB。
WIDTH, HEIGHT = 1280, 720

# 使用浅色系。内容量筛选按偏离背景中位数的像素面积判定，不要求特定亮度；浅色更适合文档打印和浅色主题。
BG = (250, 250, 248)        # 纸张色背景
PANEL = (240, 241, 237)     # 正文中的浅色面板
INK = (28, 34, 46)          # 正文文字
MUTED = (108, 116, 130)     # 辅助说明
ACCENT = (15, 110, 110)     # 标题下划线与强调色（青绿）
WARM = (176, 84, 20)        # 第二强调色（橙色）
RULE = (214, 217, 211)      # 细分隔线


@cache
def font(size: int) -> ImageFont.FreeTypeFont:
    """按指定字号加载 Pillow 内置字体。`load_default(size=...)` 从 Pillow 10.1 起可用；旧版会返回不支持字号的位图字体，导致文字过小，因此不静默回退。"""
    try:
        return ImageFont.load_default(size=size)
    except TypeError as exc:  # pragma: no cover - 仅旧版 Pillow 会进入此分支
        raise SystemExit(
            "需要 Pillow 10.1 或更新版本（ImageFont.load_default(size=...)）。"
            "请运行 `uv sync` 同步工作区环境。"
        ) from exc


def text(draw, xy, s: str, size: int, fill=INK, anchor: str = "la") -> None:
    """绘制单行文字；anchor 沿用 Pillow 语义（la 为左上，ls 为左侧基线）。不绘制 ASCII 之外的字符，遇到即停止。Aileron 缺少的字形会变成空方框且不报错，必须提前发现，避免错误图片进入文档。"""
    bad = [c for c in s if not c.isascii()]
    if bad:
        raise ValueError(
            f"内置字体不包含这些字符，将显示为空方框：{bad!r}（文本：{s!r}）。"
            "请改用 ASCII：例如将长破折号改为 '-'，间隔点改为 '/'。"
        )
    draw.text(xy, s, font=font(size), fill=fill, anchor=anchor)


def text_width(s: str, size: int) -> float:
    """返回绘制宽度，供板书游标定位和图片连接线布局使用。"""
    return font(size).getlength(s)
