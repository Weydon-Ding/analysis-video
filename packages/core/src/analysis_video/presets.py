"""视频类型预设：组合现有参数和事件源，不改变检测器或自动识别类型。"""
from . import budget, frames


PRESETS = {
    "lecture_slides": {
        "description": "图解、幻灯片、板书：沿用默认检测参数",
        "overrides": {},
    },
    "screen_recording": {
        "description": "录屏、代码演示：阅读副本长边提高至 1280，便于查看小字",
        "overrides": {"read_long_edge": 1280},
    },
    "talking_head": {
        "description": "口播为主：提高变化面积阈值，尝试减少截图",
        "overrides": {"cut_area_threshold": frames.RECOMMENDED_CUT_AREA_THRESHOLD},
    },
    "dynamic_person": {
        "description": "动态人物、舞蹈：由 AdaptiveDetector 检测的画面切换触发截图，rate 只用于在附近寻找稳定画面",
        "overrides": {"event_sources": ("adaptive",)},
    },
}


def resolve(video_type: str | None, overrides: dict) -> dict:
    """显式参数 > 类型预设 > 默认值；None 表示未指定，0 仍是显式值。"""
    params = {
        "anchor_threshold": frames.DEFAULT_ANCHOR_THRESHOLD,
        "rate_threshold": frames.DEFAULT_RATE_THRESHOLD,
        "cut_area_threshold": frames.DEFAULT_CUT_AREA_THRESHOLD,
        "read_long_edge": budget.READ_LONG_EDGE,
    }
    if video_type is not None:
        params.update(PRESETS[video_type]["overrides"])
        params["video_type"] = video_type
    params.update({key: value for key, value in overrides.items() if value is not None})
    return params


def guide_table() -> str:
    rows = ["| 类型 | 用途 | 事件源 | 变化面积阈值 | 阅读长边 |",
            "|---|---|---|---|---|"]
    for name, preset in PRESETS.items():
        params = resolve(name, {})
        sources = params.get("event_sources", frames.DEFAULT_EVENT_SOURCES)
        rows.append(f"| `{name}` | {preset['description']} | "
                    f"{', '.join(sources)} | {params['cut_area_threshold']} | "
                    f"{params['read_long_edge']} |")
    return "\n".join(rows)
