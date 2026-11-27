"""生成可公开分发的合成教学视频与字幕。

幻灯片自行绘制，内容介绍本工具的处理流程，无需使用他人的课程画面，任何人都能用此脚本重新生成。演示包括清晰切镜（cut_area）和逐渐完成的板书；后者展示同一画面的初始与完成状态（screen-start / screen-end）。

板书期间不能触发新事件，否则会被拆成多个画面。信号在 64×36 灰度图上测量，完成状态通过 400×225 的 SSIM 比较。需同时满足：每帧新增笔画 cut_area < 0.002（实测 0.00087）；累计 anchor < 0.02（实测 0.00962）；空板与完整板 SSIM < 0.93（实测 0.8856）。分析后可检查 10.1~29.0 秒的 anchor_series / area_series 最大值，并比较 10.13、28.93 秒提取图像的 SSIM。

增加文字会降低 SSIM，却提高 anchor；增大字号也会增大切换面积。因此使用分散排列的小字（BOARD_NOTES：28/26px，共 12 行），每帧只写一个字符（BOARD_CPF=1）。不绘制光标：其移动会同时改变新旧位置，曾使面积由 0.00087 增至 0.00217，造成误切。期望结果为 5 个画面、6 张图，只有板书画面保留两张。

音轨保持静音，但保留音轨以覆盖正常 split/transcribe 流程，避免播放演示或测试时发出声音。不使用随机数、当前时间、区域设置或系统字体；同一机器重复生成的 MP4/SRT 经 SHA256 验证一致。跨机器仅保证内容一致，不保证二进制一致，因为 Pillow 字体或 libx264 构建可能不同。

用法：uv run python examples/make_demo_video.py；随后分析 docs/media/demo-pipeline.mp4。"""
import argparse
from fractions import Fraction
from pathlib import Path

import av
import numpy as np
from PIL import Image, ImageDraw

from demo_style import (ACCENT, BG, HEIGHT, INK, MUTED, PANEL, RULE, WARM, WIDTH,
                        text)

FPS = 15
# 音频采样率必须能被 FPS 整除，使每个视频帧对应等长音频块（48000 / 15 = 3200）。
SAMPLE_RATE = 48000

# 幻灯片起始时间（秒）；最后一个值表示视频结束。
CUTS = [0.0, 5.0, 10.0, 29.0, 35.0, 41.0]

# 板书幻灯片（CUTS 索引 2，10~29 秒）逐字显示的文字，格式为（head/body，文本）。内容介绍 split→transcribe→frames 及每个画面两种状态；cut、drift、burst 分别对应 cut_area、anchor_diff、inst_diff。
BOARD_NOTES = [
    ("head", "split"),
    ("body", "audio out, video out"),
    ("body", "nothing is decided here"),
    ("head", "transcribe"),
    ("body", "subtitles first"),
    ("body", "speech only if there are none"),
    ("head", "frames"),
    ("body", "three signals: a cut, a drift, a burst"),
    ("body", "their union is the list of events"),
    ("head", "shoot twice"),
    ("body", "the screen when it appeared"),
    ("body", "and the same screen, finished"),
]
BOARD_START = 11.0   # 幻灯片出现一秒后开始板书。
BOARD_CPF = 1        # 每帧写入的字符数，受模块说明中的 cut_area 条件约束。
BOARD_CHARS = sum(len(s) for _kind, s in BOARD_NOTES)

FOOTER = "analysis-video / synthetic demo clip, drawn by examples/make_demo_video.py"


def _chrome(draw: ImageDraw.ImageDraw, heading: str) -> None:
    """所有幻灯片共用固定位置的标题和页脚。页脚文字必须完全一致，避免底部持续变化被误判为烧录字幕条带。顶部同理，前 40px 保持空白。"""
    text(draw, (80, 64), heading, 44, INK)
    draw.rectangle((80, 124, 80 + 96, 128), fill=ACCENT)
    text(draw, (80, HEIGHT - 46), FOOTER, 19, MUTED)


def _slide_title(draw: ImageDraw.ImageDraw) -> None:
    text(draw, (80, 210), "analysis-video", 86, INK)
    draw.rectangle((80, 330, 80 + 150, 336), fill=ACCENT)
    text(draw, (80, 378), "Turn a lecture recording into context an agent can read",
         34, INK)
    text(draw, (80, 436), "keyframes, timestamps and transcript in one Markdown file",
         28, MUTED)
    text(draw, (80, HEIGHT - 46), FOOTER, 19, MUTED)


def _slide_problem(draw: ImageDraw.ImageDraw) -> None:
    _chrome(draw, "Why a recording is hard to read")
    rows = [
        ("30 frames a second", "and almost every one of them is a repeat"),
        ("words with no picture", "the transcript never says what was on screen"),
        ("no marks at all", "nothing records when a screen appeared or left"),
    ]
    y = 205
    for title, body in rows:
        draw.rectangle((80, y + 14, 92, y + 26), fill=WARM)
        text(draw, (120, y), title, 34, INK)
        text(draw, (120, y + 48), body, 27, MUTED)
        y += 128


def _slide_board(draw: ImageDraw.ImageDraw, shown: int) -> None:
    """绘制已显示 shown 个字符的板书状态。右侧说明从头到尾保持不变，只让板书区域增长；这也保证最初的空板帧能通过内容量筛选。"""
    _chrome(draw, "What this tool does")
    draw.rectangle((80, 176, 740, HEIGHT - 96), fill=PANEL)
    for i, (kind, line) in enumerate(BOARD_NOTES):
        before = shown - sum(len(s) for _k, s in BOARD_NOTES[:i])  # 此行已写入的字符数
        n = max(0, min(len(line), before))
        if not n:
            continue
        head = kind == "head"
        text(draw, (124 if head else 168, 198 + i * 35), line[:n],
             28 if head else 26, INK if head else MUTED)

    text(draw, (786, 198), "Nothing here is a cut.", 28, INK)
    text(draw, (786, 246), "Every frame is almost", 26, MUTED)
    text(draw, (786, 280), "the same as the one", 26, MUTED)
    text(draw, (786, 314), "before it.", 26, MUTED)
    text(draw, (786, 380), "A second signal watches", 26, MUTED)
    text(draw, (786, 414), "the drift away from", 26, MUTED)
    text(draw, (786, 448), "where the screen started.", 26, MUTED)
    text(draw, (786, 520), "one screen", 30, ACCENT)
    text(draw, (786, 558), "two shots", 30, ACCENT)


def _slide_output(draw: ImageDraw.ImageDraw) -> None:
    _chrome(draw, "What comes out: context.md")
    draw.rectangle((80, 176, WIDTH - 80, 470), fill=PANEL)
    lines = [
        ("## <start>-<end>s", ACCENT),
        ("![](read/<the screen when it appeared>.jpg)", INK),
        ("![](read/<the same screen, finished>.jpg)", INK),
        ("<everything that was said while it was up>", INK),
    ]
    y = 212
    for s, color in lines:
        text(draw, (124, y), s, 30, color)
        y += 62
    text(draw, (80, 512), "one section per screen - that file is all an agent reads",
         30, INK)
    text(draw, (80, 558), "the full record stays in metadata.json next to it", 27, MUTED)


def _slide_repro(draw: ImageDraw.ImageDraw) -> None:
    _chrome(draw, "Reproduce this clip")
    draw.rectangle((80, 190, WIDTH - 80, 400), fill=PANEL)
    text(draw, (124, 226), "uv run python examples/make_demo_video.py", 30, INK)
    text(draw, (124, 296), "uvx analysis-video analyze docs/media/demo-pipeline.mp4",
         30, ACCENT)
    text(draw, (80, 452), "no network, no account, nothing but the file on your disk",
         32, INK)
    text(draw, (80, 506), "every pixel in this clip was drawn by the script above",
         27, MUTED)


def state_at(t: float) -> tuple:
    """表示当前画面状态的缓存键：键相同则图片相同。多数帧与上一帧一致，按键缓存可将绘制次数减少到字符变化次数。"""
    idx = max(i for i, c in enumerate(CUTS[:-1]) if t >= c)
    if idx != 2:
        return (idx, 0)
    written = int(max(0.0, t - BOARD_START) * FPS) * BOARD_CPF
    return (idx, min(BOARD_CHARS, written))


# 幻灯片顺序。板书页（索引 2）需要额外参数，由 render 单独调用。
STATIC_SLIDES = {0: _slide_title, 1: _slide_problem, 3: _slide_output, 4: _slide_repro}


def render(state: tuple) -> Image.Image:
    idx, shown = state
    img = Image.new("RGB", (WIDTH, HEIGHT), BG)
    draw = ImageDraw.Draw(img)
    draw.rectangle((0, HEIGHT - 72, WIDTH, HEIGHT - 71), fill=RULE)
    if idx in STATIC_SLIDES:
        STATIC_SLIDES[idx](draw)
    else:
        _slide_board(draw, shown)
    return img


# 字幕条目为（开始、结束、文本），以讲解对白描述屏幕内容。字幕选择流程会直接采用这些字幕，不运行 Whisper。
CUES = [
    (0.4, 2.7, "This clip was drawn by a script, so it is free to share."),
    (2.9, 4.8, "It shows what analysis-video pulls out of a lecture."),
    (5.2, 7.6, "A recording is thousands of frames that are nearly all the same."),
    (7.8, 9.8, "And a transcript that never says what was on screen."),
    (10.2, 12.8, "So the tool works in four moves, and I will write them out."),
    (13.0, 15.6, "Watch the board. Nothing here is a cut, the picture only grows."),
    (15.8, 18.4, "Every frame is almost identical to the one before it."),
    (18.6, 21.4, "A detector that only hunts for cuts would keep this empty board."),
    (21.6, 24.6, "So a second signal measures the drift away from where it started."),
    (24.8, 28.4, "And when the screen finally leaves, it is shot again, finished."),
    (29.2, 31.6, "Each screen becomes one section of a Markdown file."),
    (31.8, 34.6, "The seconds it was up, its images, and the words spoken over it."),
    (35.2, 37.6, "You can rebuild this clip and rerun the whole pipeline yourself."),
    (37.8, 40.6, "One command, no network, nothing but the file on your disk."),
]


def _srt_time(t: float) -> str:
    ms = round(t * 1000)
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def write_srt(path: Path) -> None:
    blocks = [f"{i}\n{_srt_time(a)} --> {_srt_time(b)}\n{s}\n"
              for i, (a, b, s) in enumerate(CUES, start=1)]
    # 固定使用 LF；避免 Windows 写入 CRLF，破坏相同脚本输出的二进制一致性。
    path.write_text("\n".join(blocks), encoding="utf-8", newline="\n")


# 编码
def encode(path: Path) -> None:
    duration = CUTS[-1]
    n_frames = round(duration * FPS)
    samples_per_frame = SAMPLE_RATE // FPS

    out = av.open(str(path), "w")
    # 必须在第一次 mux（写入容器头）之前声明所有流。
    vs = out.add_stream("libx264", rate=FPS)
    vs.width, vs.height, vs.pix_fmt = WIDTH, HEIGHT, "yuv420p"
    # 静态幻灯片的关键帧间隔显著影响文件大小：34 秒、720p、crf 20 的样例，1 秒间隔约 1173KB，8 秒间隔约 332KB。保留 x264 默认的 scenecut 检测，使换页处有关键帧、便于定位；tune=stillimage 采用适合静态图的量化，减少文字模糊。
    vs.options = {"crf": "20", "preset": "veryslow", "tune": "stillimage",
                  "x264-params": f"keyint={FPS * 8}:min-keyint={FPS}"}
    audio = out.add_stream("aac", rate=SAMPLE_RATE)
    audio.layout = "mono"
    resampler = av.AudioResampler(format="fltp", layout="mono", rate=SAMPLE_RATE)

    cache: dict[tuple, np.ndarray] = {}
    silence = np.zeros((1, samples_per_frame), dtype=np.float32)

    for i in range(n_frames):
        state = state_at(i / FPS)
        if state not in cache:
            cache.clear()  # 状态单调推进，只需缓存上一状态。
            cache[state] = np.asarray(render(state))
        vf = av.VideoFrame.from_ndarray(cache[state], format="rgb24")
        vf.pts = i
        for packet in vs.encode(vf):
            out.mux(packet)

        # 按视频帧交错写入等长音频块，避免集中在末尾导致播放器必须缓冲整个文件才有声音。
        af = av.AudioFrame.from_ndarray(silence, format="flt", layout="mono")
        af.sample_rate = SAMPLE_RATE
        af.pts = i * samples_per_frame
        af.time_base = Fraction(1, SAMPLE_RATE)
        for resampled in resampler.resample(af):
            for packet in audio.encode(resampled):
                out.mux(packet)

    for packet in vs.encode(None):
        out.mux(packet)
    for packet in audio.encode(None):
        out.mux(packet)
    out.close()


def main() -> int:
    default_out = Path(__file__).resolve().parent.parent / "docs" / "media"
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path, default=default_out,
                    help=f"输出目录（默认：{default_out}）")
    ap.add_argument("--name", default="demo-pipeline", help="文件名（不含扩展名）")
    args = ap.parse_args()

    args.out.mkdir(parents=True, exist_ok=True)
    video = args.out / f"{args.name}.mp4"
    # 字幕与视频放在同一目录并使用相同文件名主体，使 sidecar_candidates 能找到它并跳过 Whisper。
    srt = args.out / f"{args.name}.en.srt"

    encode(video)
    write_srt(srt)
    print(f"{video} ({video.stat().st_size / 1024:.0f} KB, {CUTS[-1]:.0f}s @ {FPS}fps)")
    print(f"{srt} ({len(CUES)} cues)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
