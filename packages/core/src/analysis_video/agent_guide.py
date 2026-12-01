"""按主题输出随包分发的中文指南，默认值从代码常量填入。"""
from importlib.resources import files

from .budget import READ_LONG_EDGE
from .presets import guide_table
from .frames import (DEFAULT_ANCHOR_THRESHOLD, DEFAULT_CUT_AREA_THRESHOLD,
                     DEFAULT_RATE_THRESHOLD, RECOMMENDED_CUT_AREA_THRESHOLD)
from .review import MAX_BYTES as REVIEW_MAX_BYTES
from .stt import BACKENDS, STT_EXTRA, STT_REQUIREMENT
from .stt.backend_asr import DEFAULT_TIMEOUT as ASR_TIMEOUT
from .stt.base import DEFAULT_MODEL, MODEL_SIZES
from .stt.subtitles import MAX_ROLLUP, MIN_COVERAGE, MIN_CUES

TOPICS = ("workflow", "commands", "transcription", "translations",
          "frames", "outputs", "troubleshooting")

_VALUES = {
    "@VIDEO_PRESETS@": guide_table(),
    "@MODELS@": " | ".join(f"`{m}`" for m in MODEL_SIZES),
    "@MODEL_DEFAULT@": f"`{DEFAULT_MODEL}`",
    "@BACKENDS@": " | ".join(f"`{b}`" for b in ("auto", *BACKENDS)),
    # 可选依赖名称以 stt 模块为唯一来源，使 CLI 错误提示与指南中的安装方式保持一致。
    "@STT_EXTRA@": STT_EXTRA,
    "@STT_REQUIREMENT@": STT_REQUIREMENT,
    "@ASR_TIMEOUT@": f"{ASR_TIMEOUT:g}",
    "@ANCHOR@": f"`{DEFAULT_ANCHOR_THRESHOLD}`",
    "@RATE@": f"`{DEFAULT_RATE_THRESHOLD}`",
    "@CUT@": f"`{DEFAULT_CUT_AREA_THRESHOLD}`",
    # 推荐值不是默认值，只在显式传参时生效。它们也从常量注入，避免重新评估推荐阈值后文档仍给出旧数字。
    "@CUT_RECOMMENDED@": f"`{RECOMMENDED_CUT_AREA_THRESHOLD}`",
    "@READ_LONG_EDGE@": f"`{READ_LONG_EDGE}`",
    "@REVIEW_MAX@": (f"{REVIEW_MAX_BYTES // 1024}KB" if REVIEW_MAX_BYTES < 1 << 20
                     else f"{REVIEW_MAX_BYTES / (1 << 20):g}MB"),
    # 字幕拒绝阈值同样从常量注入；这些判定线不是 CLI 参数，文档必须准确解释字幕为何被拒绝。
    "@MIN_CUES@": f"{MIN_CUES}",
    "@MIN_COVERAGE@": f"{MIN_COVERAGE:.0%}",
    "@MAX_ROLLUP@": f"{MAX_ROLLUP:.0%}",
}


def render(topic: str = "all") -> str:
    """默认保留完整指南；指定主题时只读取该主题。"""
    if topic != "all" and topic not in TOPICS:
        raise ValueError(f"未知指南主题：{topic}")
    selected = TOPICS if topic == "all" else (topic,)
    root = files("analysis_video").joinpath("guides")
    text = "\n\n".join(
        root.joinpath(f"{name}.md").read_text(encoding="utf-8").strip()
        for name in selected
    ) + "\n"
    for token, value in _VALUES.items():
        text = text.replace(token, value)
    return text


GUIDE = render()
