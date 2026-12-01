"""生成 1200×630 社交分享图，比例符合链接预览并明确展示包名。颜色共用 site/style.css，避免网页与卡片漂移。

卡片展示文件格式与命令，中文介绍由 og:title/description 提供。运行 python site/make_og_card.py 生成 docs/media/og-card.png。"""
from __future__ import annotations

import re
import sys
import tomllib
from pathlib import Path

from PIL import Image, ImageDraw

SITE = Path(__file__).resolve().parent
ROOT = SITE.parent

# 与演示资源共用字体处理、Pillow 版本检查及字形校验，避免输出缺字方框。
sys.path.insert(0, str(ROOT / "examples"))
from demo_style import font, text, text_width  # noqa: E402

WIDTH, HEIGHT = 1200, 630
PAD = 84

TAGLINE = "Markdown / JSON / HTML"
COMMAND = "analysis-video analyze lecture.mp4"
FACTS = "context.md   /   report.html   /   Python 3.11+   /   MIT"
REPO = tomllib.loads((ROOT / "packages/core/pyproject.toml").read_text("utf-8"))["project"]["urls"]["Repository"].removeprefix("https://")


def palette() -> dict[str, tuple[int, int, int]]:
    """从 style.css 的 :root 读取颜色，缺失即报错。"""
    css = (SITE / "style.css").read_text("utf-8")
    found = dict(re.findall(r"--([a-z-]+):\s*(#[0-9a-fA-F]{6})\s*;", css))
    want = ("bg", "bg-soft", "bg-code", "fg", "muted", "accent", "line")
    missing = [n for n in want if n not in found]
    if missing:
        raise SystemExit(
            f"site/style.css 的 :root 缺少颜色：{missing}。"
            "修改名称后，请同步更新本脚本的 want 列表。"
        )
    return {n: tuple(int(found[n][i:i + 2], 16) for i in (1, 3, 5)) for n in want}


def build() -> Image.Image:
    c = palette()
    img = Image.new("RGB", (WIDTH, HEIGHT), c["bg"])
    d = ImageDraw.Draw(img)

    # 左侧竖条与网页标题标记一致；用矩形绘制，避免内置字体缺字。
    d.rectangle([0, 0, 12, HEIGHT], fill=c["accent"])

    y = PAD + 6
    text(d, (PAD, y), "analysis-video", 76, fill=(255, 255, 255))
    y += 104
    text(d, (PAD, y), TAGLINE, 38, fill=c["accent"])

    # 命令框沿用网页 .cmd 样式，保持分享图到页面的视觉一致。
    y += 92
    box_h = 84
    d.rounded_rectangle([PAD, y, WIDTH - PAD, y + box_h], radius=10,
                        fill=c["bg-code"], outline=c["line"], width=2)
    text(d, (PAD + 28, y + box_h / 2), "$", 30, fill=c["accent"], anchor="lm")
    text(d, (PAD + 28 + text_width("$ ", 30), y + box_h / 2), COMMAND, 30,
         fill=c["fg"], anchor="lm")

    # 底部列出事实与仓库地址，用分隔线区别于上方标题。
    y += box_h + 74
    d.line([PAD, y, WIDTH - PAD, y], fill=c["line"], width=2)
    text(d, (PAD, y + 30), FACTS, 25, fill=c["muted"])
    text(d, (WIDTH - PAD, HEIGHT - PAD + 8), REPO, 25, fill=c["muted"], anchor="rs")

    return img


def main() -> int:
    out = ROOT / "docs" / "media" / "og-card.png"
    build().save(out, "PNG", optimize=True)
    print(f"→ {out.relative_to(ROOT)}  ({out.stat().st_size:,} bytes, {WIDTH}x{HEIGHT})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
