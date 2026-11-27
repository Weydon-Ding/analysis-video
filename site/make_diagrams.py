"""生成文档流程及交互 SVG，供 README 与落地页共用。SVG 使用阅读端字体，支持中文而无需分发字体文件，缩放清晰且文本可选。

不依赖文字测宽，以固定坐标和居中/末端对齐布局；用元素呈现属性替代 style 块，提高 GitHub 清理后的兼容性。颜色读取 site/style.css。运行 python site/make_diagrams.py 生成中英文图。"""
from __future__ import annotations

import re
from pathlib import Path
from xml.sax.saxutils import escape

SITE = Path(__file__).resolve().parent
ROOT = SITE.parent
OUT = ROOT / "docs" / "media"

MONO = ("ui-monospace, SFMono-Regular, Menlo, Consolas, 'Liberation Mono', "
        "'PingFang SC', 'Microsoft YaHei', monospace")
SANS = ("-apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, "
        "'PingFang SC', 'Microsoft YaHei', sans-serif")


def palette() -> dict[str, str]:
    css = (SITE / "style.css").read_text("utf-8")
    found = dict(re.findall(r"--([a-z-]+):\s*(#[0-9a-fA-F]{6})\s*;", css))
    want = ("bg", "bg-soft", "bg-code", "fg", "muted", "accent", "warm", "line")
    missing = [n for n in want if n not in found]
    if missing:
        raise SystemExit(f"site/style.css 的 :root 缺少颜色：{missing}")
    return {n: found[n] for n in want}


class Svg:
    """按坐标组装 SVG，不提供依赖字体测宽的操作。"""

    def __init__(self, w: int, h: int, title: str, desc: str, c: dict[str, str]):
        self.w, self.h, self.c = w, h, c
        self.parts: list[str] = [
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" '
            f'width="{w}" height="{h}" role="img" '
            f'aria-labelledby="t d" font-family="{escape(SANS)}">',
            f'<title id="t">{escape(title)}</title>',
            f'<desc id="d">{escape(desc)}</desc>',
            f'<rect x="0.5" y="0.5" width="{w - 1}" height="{h - 1}" rx="14" '
            f'fill="{c["bg"]}" stroke="{c["line"]}"/>',
        ]

    def text(self, x, y, s, size=14, fill=None, anchor="middle", mono=False,
             weight="normal", style="normal"):
        self.parts.append(
            f'<text x="{x}" y="{y}" font-size="{size}" fill="{fill or self.c["fg"]}" '
            f'text-anchor="{anchor}" font-family="{escape(MONO if mono else SANS)}" '
            f'font-weight="{weight}" font-style="{style}">{escape(s)}</text>')

    def box(self, x, y, w, h, fill=None, stroke=None, rx=8, dash=None):
        d = f' stroke-dasharray="{dash}"' if dash else ""
        self.parts.append(
            f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{rx}" '
            f'fill="{fill or self.c["bg-soft"]}" stroke="{stroke or self.c["line"]}"{d}/>')

    def line(self, x1, y1, x2, y2, stroke=None, dash=None, width=1):
        d = f' stroke-dasharray="{dash}"' if dash else ""
        self.parts.append(
            f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" '
            f'stroke="{stroke or self.c["line"]}" stroke-width="{width}"{d}/>')

    def arrow(self, x1, y, x2, stroke=None):
        """水平箭头用 path 绘制箭头头部，避免 marker 被清理。"""
        s = stroke or self.c["accent"]
        sign = 1 if x2 > x1 else -1
        tip = x2 - sign * 1
        self.parts.append(
            f'<line x1="{x1}" y1="{y}" x2="{tip - sign * 7}" y2="{y}" '
            f'stroke="{s}" stroke-width="1.6"/>')
        self.parts.append(
            f'<path d="M {tip} {y} L {tip - sign * 9} {y - 4.5} '
            f'L {tip - sign * 9} {y + 4.5} Z" fill="{s}"/>')

    def render(self) -> str:
        return "\n".join(self.parts) + "\n</svg>\n"


# 交互循环图。

LOOP = {
    "en": {
        "title": "The loop your AI agent runs with analysis-video",
        "desc": ("Three lanes: you, your AI agent, and analysis-video. You ask a question; "
                 "the agent runs analyze, receives context.md plus a next object carrying "
                 "the image cost, reads and writes the analysis itself, then stores it with "
                 "review. The tool never calls a model."),
        "lanes": ("YOU", "YOUR AGENT", "analysis-video"),
        "ask": "“summarise lecture.mp4 — include the slides”",
        "run": "analysis-video analyze lecture.mp4",
        "work": ("split", "transcribe", "detect screens"),
        "back": "context.md",
        "back_sub": "next: do=read · 6 images · 2,652 tokens",
        "think": ("reads", "thinks", "writes"),
        "think_cap": "the only step that needs a model — the tool has none",
        "store": "analysis-video review … --write -",
        "stored": "reviews/full.md · next: do=done",
        "answer": ("an answer that cites the screen —", "and a file that outlives the session"),
        "legend": "no LLM call anywhere inside the tool · nothing leaves your machine",
    },
    "zh": {
        "title": "AI 智能体使用 analysis-video 的流程",
        "desc": ("三条泳道：用户、AI 智能体、analysis-video。用户提出请求，智能体运行 analyze，"
                 "获取 context.md 与图片预算，读取材料并撰写分析，"
                 "再用 review 保存。工具本身不调用模型。"),
        "lanes": ("用户", "AI 智能体", "analysis-video"),
        "ask": "“总结 lecture.mp4，也包括幻灯片上的内容”",
        "run": "analysis-video analyze lecture.mp4",
        "work": ("split", "transcribe", "检测画面变化"),
        "back": "context.md",
        "back_sub": "next: do=read · 6 张图片 · 2,652 token",
        "think": ("读取", "判断", "撰写"),
        "think_cap": "唯一需要模型的环节，工具内部不调用模型",
        "store": "analysis-video review … --write -",
        "stored": "reviews/full.md · next: do=done",
        "answer": ("以画面为依据的回答，", "以及会话结束后仍保留的文件"),
        "legend": "流水线不调用 LLM，视频不会离开本机",
    },
}

W, H = 900, 638
LX = (128, 450, 772)          # 三条泳道的横坐标。
BOX_W, BOX_H = 196, 40


def loop_svg(t: dict, c: dict[str, str]) -> str:
    s = Svg(W, H, t["title"], t["desc"], c)

    # 泳道标题。
    for x, name, is_tool in zip(LX, t["lanes"], (False, False, True)):
        s.box(x - BOX_W // 2, 24, BOX_W, BOX_H, fill=c["bg-code"])
        s.text(x, 49, name, 15, c["accent"] if is_tool else c["fg"], mono=is_tool,
               weight="600")
        s.line(x, 64, x, H - 52, dash="3 5")

    def step(y, a, b, label, sub=None, mono=False):
        """标签、箭头和副标题按方向布局；起止偏移须跟随方向，避免向左箭头出现反向钩状。"""
        mid = (LX[a] + LX[b]) / 2
        lines = (label,) if isinstance(label, str) else label
        for i, ln in enumerate(lines):
            s.text(mid, y - 12 - (len(lines) - 1 - i) * 17, ln, 13, c["fg"], mono=mono)
        if sub:
            s.text(mid, y + 22, sub, 12, c["muted"], mono=True)
        d = 1 if b > a else -1
        s.arrow(LX[a] + 16 * d, y, LX[b] - 16 * d)

    # 第一步：提出请求。
    step(104, 0, 1, t["ask"])
    # 第二步：执行工具。
    step(160, 1, 2, t["run"], mono=True)

    # 第三步：工具处理。
    s.box(LX[2] - 104, 186, 208, 76, fill=c["bg-code"])
    for i, w in enumerate(t["work"]):
        s.text(LX[2], 208 + i * 20, w, 13, c["muted"], mono=True)

    # 第四步：返回材料。
    step(302, 2, 1, t["back"], t["back_sub"], mono=True)

    # 第五步：唯一需要模型的分析环节。
    s.box(LX[1] - 118, 348, 236, 92, fill=c["bg-soft"], stroke=c["accent"])
    for i, w in enumerate(t["think"]):
        s.text(LX[1], 374 + i * 24, w, 16, c["accent"], mono=True, weight="600")
        s.text(LX[1], 462, t["think_cap"], 12.5, c["muted"], style="italic")

    # 第六步：保存。
    step(506, 1, 2, t["store"], mono=True)
    # 第七步：确认保存。
    step(552, 2, 1, t["stored"], mono=True)
    # 第八步：回复，使用两行防止越出用户泳道边界。
    step(600, 1, 0, t["answer"])

    s.line(28, H - 40, W - 28, H - 40)
    s.text(W / 2, H - 18, t["legend"], 12, c["muted"])
    return s.render()


# 流水线图。

PIPE = {
    "en": {
        "title": "The analysis-video pipeline: split, transcribe, frames, context.md, review",
        "desc": ("Five stages in order. split writes a video resource and demuxes subtitle "
                 "tracks; transcribe prefers subtitles and falls back to Whisper; frames "
                 "detects screen changes and extracts them; context.md aligns screens with "
                 "time and dialogue; review is where the agent's analysis is kept."),
        "stages": [
            ("split", "video resource", "+ subtitle tracks"),
            ("transcribe", "subtitles first,", "Whisper as fallback"),
            ("frames", "scene change", "(image ops)"),
            ("context.md", "screens + time", "+ dialogue"),
            ("review", "what your agent", "read and wrote"),
        ],
        "head": "video",
        "tool_note": "image processing and file I/O — no model",
        "model_note": "your agent",
    },
    "zh": {
        "title": "analysis-video 流水线：split、transcribe、frames、context.md、review",
        "desc": ("五个顺序阶段：split 拆分视频与字幕资源；"
                 "transcribe 优先字幕，无可用字幕时使用 Whisper；frames 检测画面变化并提取；"
                 "context.md 对齐画面、时间与对白；review 保存智能体"
                 "撰写的分析报告。"),
        "stages": [
            ("split", "视频资源", "与字幕轨"),
            ("transcribe", "字幕优先，", "否则 Whisper"),
            ("frames", "检测画面变化", "（图像运算）"),
            ("context.md", "画面与时间", "加对白"),
            ("review", "智能体", "阅读并撰写"),
        ],
        "head": "视频",
        "tool_note": "图像运算与文件读写，不调用模型",
        "model_note": "你的智能体",
    },
}

PW, PH = 980, 268
SW, SH = 158, 96


def pipe_svg(t: dict, c: dict[str, str]) -> str:
    s = Svg(PW, PH, t["title"], t["desc"], c)
    left = 34
    s.text(left + 22, 96, t["head"], 14, c["muted"], mono=True)

    x0 = left + 62
    gap = 22
    for i, (name, l1, l2) in enumerate(t["stages"]):
        x = x0 + i * (SW + gap)
        last = i == len(t["stages"]) - 1
        s.box(x, 52, SW, SH, fill=c["bg-code"],
              stroke=c["accent"] if last else c["line"])
        s.text(x + SW / 2, 80, name, 15, c["accent"] if last else c["fg"], mono=True,
               weight="600")
        s.text(x + SW / 2, 106, l1, 11.5, c["muted"])
        s.text(x + SW / 2, 122, l2, 11.5, c["muted"])
        s.arrow(x - gap + 4, 100, x - 4, c["line"] if i else c["line"])

    # 底部区域区分工具与模型的职责。
    span_end = x0 + 4 * (SW + gap) - gap
    s.line(x0, 176, span_end, 176, stroke=c["line"])
    s.text((x0 + span_end) / 2, 198, t["tool_note"], 12.5, c["muted"])

    lastx = x0 + 4 * (SW + gap)
    s.line(lastx, 176, lastx + SW, 176, stroke=c["accent"])
    s.text(lastx + SW / 2, 198, t["model_note"], 12.5, c["accent"])
    return s.render()


def main() -> int:
    c = palette()
    written = []
    for lang in ("en", "zh"):
        for name, svg in (("loop", loop_svg(LOOP[lang], c)),
                          ("pipeline", pipe_svg(PIPE[lang], c))):
            p = OUT / f"{name}-{lang}.svg"
            p.write_text(svg, "utf-8")
            written.append((p, len(svg.encode())))
    for p, n in written:
        print(f"→ {p.relative_to(ROOT)}  ({n:,} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
