"""生成产物示意图：并排展示 context.md 的一个条目及其引用的帧。

文字、路径和时间均从真实分析结果读取，避免手写示例与工具输出脱节。优先选取附有两张图片的画面，以展示首次出现与最终完成状态。Pillow 内置字体不能绘制中文说明，因此只摘录包含时间、路径和英文演示对白的画面条目。

用法：先运行 examples/make_demo_video.py，分析 docs/media/demo-pipeline.mp4，再运行本脚本。"""
import argparse
from pathlib import Path

from PIL import Image, ImageDraw

from demo_style import (ACCENT, BG, INK, MUTED, PANEL, RULE, WARM, text,
                        text_width)

W = 1440                        # 高度随内容计算，见 build。
PANEL_L, PANEL_R = 48, 680      # 左侧 Markdown 原文面板
SHOT_X, SHOT_W = 800, 600       # 右侧图片区域
TOP = 228                       # 左右两栏共同的起始高度
CAP_H = 48                      # 图片下方单行说明的高度
SHOT_GAP = 26


def sections(md: str) -> list[list[str]]:
    """按 `## ` 标题拆分 context.md 的条目，并丢弃文档头部。"""
    out: list[list[str]] = []
    for line in md.splitlines():
        if line.startswith("## "):
            out.append([line])
        elif out:
            out[-1].append(line)
    return [[ln for ln in sec if ln.strip()] for sec in out]


def pick(secs: list[list[str]]) -> list[str]:
    """返回首个至少包含两张图片的条目；若没有则返回首个条目。本脚本负责展示结果而非验证结果，没有双图画面时应如实呈现。"""
    for sec in secs:
        if sum(ln.startswith("![](") for ln in sec) >= 2:
            return sec
    return secs[0]


def wrap(s: str, size: int, width: float) -> list[str]:
    lines, cur = [], ""
    for word in s.split():
        trial = f"{cur} {word}".strip()
        if cur and text_width(trial, size) > width:
            lines.append(cur)
            cur = word
        else:
            cur = trial
    return lines + [cur] if cur else lines


def arrow(draw: ImageDraw.ImageDraw, x0: float, y0: float, gutter: float,
          x1: float, y1: float) -> None:
    """从原文行连接到对应图片，使用折线而非斜线，避免穿过文字。各箭头使用不同的纵向通道，防止连接线重叠后无法判断对应关系。"""
    draw.line([(x0, y0), (gutter, y0), (gutter, y1), (x1 - 12, y1)], fill=ACCENT,
              width=3)
    draw.polygon([(x1, y1), (x1 - 14, y1 - 8), (x1 - 14, y1 + 8)], fill=ACCENT)


def build(run_dir: Path) -> Image.Image:
    md = (run_dir / "context.md").read_text(encoding="utf-8")
    section = pick(sections(md))
    heading = section[0]
    img_lines = [ln for ln in section if ln.startswith("![](")]
    said = " ".join(ln for ln in section[1:] if not ln.startswith("![]("))

    # 画布高度取左右两栏中较长者，避免对白长度或图片数量变化时，底部说明与图片重叠。
    shots = []
    for line in img_lines:
        shot = Image.open(run_dir / line[len("![]("):-1])
        shots.append(shot.resize((SHOT_W, round(SHOT_W * shot.height / shot.width)),
                                 Image.LANCZOS))
    body = wrap(said, 22, PANEL_R - PANEL_L - 64)
    panel_bottom = TOP + 28 + 34 + 54 + 42 * len(img_lines) + 14 + 34 * len(body) + 34
    right_bottom = TOP + sum(s.height + CAP_H for s in shots) + SHOT_GAP * (len(shots) - 1)
    H = int(max(panel_bottom + 96, right_bottom)) + 100

    img = Image.new("RGB", (W, H), BG)
    draw = ImageDraw.Draw(img)

    text(draw, (48, 44), "context.md - what the agent reads", 44, INK)
    draw.rectangle((48, 104, 144, 108), fill=ACCENT)
    text(draw, (48, 132),
         "one section per screen: how long it was up, its images, and what was said",
         26, MUTED)

    # 右侧：先放置真实图片，确定箭头终点。
    text(draw, (SHOT_X, 196), "the frames those two lines point to", 22, MUTED)
    labels = ["the screen when it appeared", "the same screen, finished"]
    centers: list[float] = []
    y = TOP
    for i, shot in enumerate(shots):
        img.paste(shot, (SHOT_X, int(y)))
        draw.rectangle((SHOT_X, y, SHOT_X + SHOT_W, y + shot.height), outline=RULE,
                       width=1)
        centers.append(y + shot.height / 2)
        draw.rectangle((SHOT_X, y + shot.height + 20, SHOT_X + 12,
                        y + shot.height + 32), fill=WARM if i == 0 else ACCENT)
        text(draw, (SHOT_X + 26, y + shot.height + 14),
             labels[i] if i < len(labels) else img_lines[i], 24, INK)
        y += shot.height + CAP_H + SHOT_GAP

    # 左侧：原样展示 Markdown 原文。
    text(draw, (PANEL_L, 196), "runs/full/context.md   (one section, verbatim)",
         22, MUTED)
    draw.rectangle((PANEL_L, TOP, PANEL_R, panel_bottom), fill=PANEL)
    draw.rectangle((PANEL_L, TOP, PANEL_L + 6, panel_bottom), fill=ACCENT)

    y = TOP + 22
    text(draw, (PANEL_L + 32, y), "...", 22, MUTED)   # 注明这是摘录。
    y += 34
    text(draw, (PANEL_L + 32, y), heading, 28, ACCENT)
    y += 54
    anchors: list[tuple[float, float]] = []
    for line in img_lines:
        text(draw, (PANEL_L + 32, y), line, 21, INK)
        anchors.append((PANEL_L + 32 + text_width(line, 21) + 14, y + 12))
        y += 42
    y += 14
    for line in body:
        text(draw, (PANEL_L + 32, y), line, 22, MUTED)
        y += 34
    text(draw, (PANEL_L + 32, y), "...", 22, MUTED)

    # 越靠下的箭头使用越靠左的通道，避免与上方箭头的竖线重叠。
    for i, ((ax, ay), by) in enumerate(zip(anchors, centers)):
        arrow(draw, ax, ay, SHOT_X - 44 - i * 50, SHOT_X - 4, by)

    text(draw, (PANEL_L, panel_bottom + 34),
         "every number, path and sentence above is copied", 22, MUTED)
    text(draw, (PANEL_L, panel_bottom + 66),
         "straight out of the generated file", 22, MUTED)

    draw.rectangle((48, H - 76, W - 48, H - 75), fill=RULE)
    text(draw, (48, H - 56),
         "the same screen, shot twice - a cut detector alone would have kept "
         "the empty board and nothing else", 24, INK)
    return img


def main() -> int:
    root = Path(__file__).resolve().parent.parent
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--run", type=Path,
                    default=root / "docs/media/demo-pipeline.mp4.analysis/runs/full",
                    help="分析单元目录（包含 context.md 和 read/）")
    ap.add_argument("--out", type=Path, default=root / "docs/media/context-example.png")
    args = ap.parse_args()

    if not (args.run / "context.md").is_file():
        raise SystemExit(f"context.md 不存在：{args.run}\n"
                         "请先运行 `analysis-video analyze docs/media/demo-pipeline.mp4`"
                         "。")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    # optimize=True 会额外尝试压缩；图片长期保留在仓库中，值得减少体积。
    build(args.run).save(args.out, optimize=True)
    print(f"{args.out} ({args.out.stat().st_size / 1024:.0f} KB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
