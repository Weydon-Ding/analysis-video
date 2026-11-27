"""测试画面区间与 context：转场前截图属于旧画面结束，不能按下一帧区间分配到新画面对白。"""
import json

import pytest

from analysis_video import align, budget, context


def _seg(a, b, text):
    return {"start": a, "end": b, "text": text}


def _images(n: int) -> dict:
    """images 从真实读取副本尺寸生成，计数须与帧数一致；使用 1920×1080 缩为 768×432 的示例。"""
    return budget.summary([(768, 432)] * n)


EVENTS = [
    {"time": 10.0, "after_time": 10.1},
    {"time": 30.0, "after_time": 30.1},
]


def test_screen_periods_span_between_transitions():
    p = align.screen_periods(EVENTS, 50.0)
    assert p == [(0.0, 10.0), (10.1, 30.0), (30.1, 50.0)]


def test_screen_periods_without_events_is_whole_video():
    assert align.screen_periods([], 50.0) == [(0.0, 50.0)]


def test_pre_frame_keeps_its_own_screen_not_the_next():
    """9.97 秒的转场前帧应属于首屏，不能附上切换后的对白。"""
    records = [
        {"time": 0.5, "status": "accepted", "point_times": []},
        {"time": 9.97, "status": "accepted", "point_times": []},   # 转场前。
        {"time": 10.1, "status": "accepted", "point_times": []},   # 触发点。
        {"time": 35.0, "status": "accepted", "point_times": []},
    ]
    segments = [_seg(0.0, 8.0, "\uccab \ud654\uba74 \uc124\uba85"), _seg(11.0, 25.0, "\ub458\uc9f8 \ud654\uba74 \uc124\uba85"),
                _seg(31.0, 45.0, "\uc14b\uc9f8 \ud654\uba74 \uc124\uba85")]
    align.attach_dialogue(records, segments, 50.0, EVENTS)

    assert records[0]["interval"] == [0.0, 10.0]
    assert records[1]["interval"] == [0.0, 10.0], "转场前帧应留在所属画面"
    assert records[0]["screen"] == records[1]["screen"] == 0
    assert records[2]["interval"] == [10.1, 30.0] and records[2]["screen"] == 1
    assert records[3]["interval"] == [30.1, 50.0]

    texts = lambda r: [s["text"] for s in r["dialogue"]]
    assert texts(records[1]) == ["\uccab \ud654\uba74 \uc124\uba85"], "不能继承切换后的对白"
    assert texts(records[2]) == ["\ub458\uc9f8 \ud654\uba74 \uc124\uba85"]


def test_every_segment_lands_on_exactly_one_screen():
    """每句对白恰好出现一次，不能遗漏或因跨边界而重复。"""
    periods = align.screen_periods(EVENTS, 50.0)
    # 刻意加入跨越 10.0/10.1、30.0/30.1 边界的句子。
    segments = [_seg(8.0, 12.0, "\uacbd\uacc41"), _seg(9.0, 10.05, "\uacbd\uacc42"),
                _seg(29.0, 31.5, "\uacbd\uacc43"), _seg(1.0, 2.0, "\uc548\ucabd1"),
                _seg(20.0, 21.0, "\uc548\ucabd2"), _seg(40.0, 41.0, "\uc548\ucabd3")]
    assigned = align.assign_segments(segments, periods)
    landed = [s for segs in assigned.values() for s in segs]
    assert len(landed) == len(segments), "不能遗漏句子"
    assert len({id(s) for s in landed}) == len(segments), "不能重复句子"
    # 8~12 秒与画面 0 重叠 2 秒，与画面 1 重叠 1.9 秒，应分配给画面 0。
    assert segments[0] in assigned[0]
    assert segments[2] in assigned[2], "29.0~31.5 与画面 2 重叠 1.4 秒，为最长重叠"


def test_same_screen_frames_share_one_dialogue_block():
    records = [{"time": t, "status": "accepted", "point_times": []}
               for t in (0.5, 9.97, 10.1)]
    segments = [_seg(1.0, 2.0, "\uac00"), _seg(12.0, 13.0, "\ub098")]
    align.attach_dialogue(records, segments, 50.0, EVENTS)
    assert records[0]["dialogue"] == records[1]["dialogue"], "同画面应有相同对白"
    assert records[2]["dialogue"] != records[0]["dialogue"]


def test_context_keeps_screens_whose_images_all_dropped():
    """候选全被淘汰的画面也须保留，否则其对白会全部丢失。"""
    metadata = {
        "source": {"duration": 50.0},
        "screens": [[0.0, 10.0], [10.1, 30.0], [30.1, 50.0]],
        "frames": [{"time": 0.5, "image": "frames/a.jpg", "screen": 0,
                    "interval": [0.0, 10.0], "dialogue": [_seg(1.0, 5.0, "\uccab \ud654\uba74")]}],
        "rejected": [
            {"time": 11.0, "screen": 1, "reject_reason": "blank(<=0.001)"},
            {"time": 31.0, "screen": 2, "reject_reason": "blank(<=0.001)"},
        ],
        "transcript": {"segments": [_seg(1.0, 5.0, "\uccab \ud654\uba74"),
                                    _seg(12.0, 20.0, "\ub458\uc9f8 \ud654\uba74 \uc124\uba85"),
                                    _seg(32.0, 40.0, "\uc14b\uc9f8 \ud654\uba74 \uc124\uba85")]},
        "images": _images(1),
    }
    doc = context.render(metadata, "v.mkv")
    assert doc.count("## ") == 3, "无图片的画面也须保留"
    assert "\ub458\uc9f8 \ud654\uba74 \uc124\uba85" in doc and "\uc14b\uc9f8 \ud654\uba74 \uc124\uba85" in doc, "对白不能丢失"
    # 图片只属于自己的画面；引用 read/ 下与原图同名的副本，不借用其他画面图片。
    assert doc.count("![](read/a.jpg)") == 1
    assert doc.count("（无图片") == 2
    # 过暗而无可用图片的画面只保留对白。
    assert "无图片" in doc


def test_context_groups_images_by_screen():
    metadata = {
        "source": {"duration": 50.0},
        "screens": [[0.0, 10.0], [10.1, 30.0]],
        "frames": [
            {"time": 0.5, "image": "frames/a.jpg", "screen": 0,
             "interval": [0.0, 10.0], "dialogue": [_seg(0.0, 8.0, "\uccab \ud654\uba74")]},
            {"time": 9.97, "image": "frames/b.jpg", "screen": 0,
             "interval": [0.0, 10.0], "dialogue": [_seg(0.0, 8.0, "\uccab \ud654\uba74")]},
            {"time": 10.1, "image": "frames/c.jpg", "screen": 1,
             "interval": [10.1, 30.0], "dialogue": []},
        ],
        "transcript": {"segments": [_seg(0.0, 8.0, "\uccab \ud654\uba74")]},
        "images": _images(3),
    }
    doc = context.render(metadata, "lecture.mkv")
    assert doc.count("## ") == 2, "须按画面组织：三张图片、两个画面"
    assert doc.count("![](") == 3, "全部图片都应列出"
    assert doc.count("\uccab \ud654\uba74") == 1, "同一句对白不能出现两次"
    assert "（静音）" in doc, "无对白画面也须保留"
    assert "read/b.jpg" in doc

    # 引用只能指向读取副本，避免误读成本更高的原图。
    assert doc.count("![](read/") == 3 and "![](frames/" not in doc
    # 成本段必须列出数量与 token；三张 768×432 图片为 442×3 token。
    assert "768px" in doc and "1,326" in doc, "须同时提供图片数和 token 数"
    # 不包含诊断数据。
    for noise in ("yavg", "content_area", "reject", "blank", "anchor_threshold"):
        assert noise not in doc, f"AI 文件混入诊断信息 {noise}"


def test_context_stops_instead_of_regrouping_without_screen_keys():
    """缺失 screens、帧的 screen、transcript 或 images 时立即失败，不能用默认值或其他键掩盖上游缺陷。"""
    metadata = {
        "source": {"duration": 30.0},
        "screens": [[0.0, 10.0], [10.1, 30.0]],
        "frames": [{"time": 0.5, "image": "frames/a.jpg", "screen": 0,
                    "interval": [0.0, 10.0], "dialogue": []}],
        "transcript": {"segments": [_seg(0.0, 8.0, "\uccab \ud654\uba74"),
                                    _seg(12.0, 20.0, "\ub458\uc9f8 \ud654\uba74")]},
        "images": _images(1),
    }
    assert context.render(metadata, "v.mkv").count("## ") == 2  # 完整数据可正常渲染。

    with pytest.raises(KeyError):
        context.render({k: v for k, v in metadata.items() if k != "screens"}, "v.mkv")
    with pytest.raises(KeyError):
        context.render({**metadata, "frames": [
            {k: v for k, v in f.items() if k != "screen"}
            for f in metadata["frames"]]}, "v.mkv")
    # 列表为空也应失败，有帧却无段落表示信息丢失。
    with pytest.raises(IndexError):
        context.render({**metadata, "screens": []}, "v.mkv")
    # 缺失转录不能按空对白正常输出。
    with pytest.raises(KeyError):
        context.render({k: v for k, v in metadata.items() if k != "transcript"}, "v.mkv")
    # 读取预算没有默认回退，避免以错误尺寸报告成本。
    with pytest.raises(KeyError):
        context.render({k: v for k, v in metadata.items() if k != "images"}, "v.mkv")


def test_context_write_creates_file(tmp_path):
    metadata = {"source": {"duration": 5.0},
                "screens": [[0.0, 5.0]],
                "frames": [{"time": 1.0, "image": "frames/a.jpg", "screen": 0,
                            "interval": [0.0, 5.0], "dialogue": []}],
                "transcript": {"segments": []},
                "images": _images(1)}
    p = context.write(tmp_path, metadata, "v.mkv")
    assert p.name == "context.md" and p.read_text(encoding="utf-8").startswith("# v.mkv")


def test_context_is_far_smaller_than_metadata():
    """AI 专用上下文应小于完整记录。"""
    segs = [_seg(i, i + 1, "\uac00\ub098\ub2e4\ub77c\ub9c8\ubc14\uc0ac\uc544\uc790\ucc28\uce74\ud0c0\ud30c\ud558" * 3) for i in range(200)]
    metadata = {
        "source": {"duration": 200.0},
        "screens": [[float(i), i + 1.0] for i in range(200)],
        "frames": [{"time": float(i), "image": f"frames/{i}.jpg", "screen": i,
                    "interval": [float(i), i + 1.0], "dialogue": [segs[i]],
                    "yavg": 123.45, "hash": "0" * 16, "sources": ["anchor-diff"]}
                   for i in range(200)],
        "rejected": [{"time": float(i), "reject_reason": "blank(<=0.001)"}
                     for i in range(200)],
        "transcript": {"backend": "mlx", "model": "tiny", "text": " ".join(
            s["text"] for s in segs), "segments": segs},
        "params": {"anchor_threshold": 0.02},
        "images": _images(200),
    }
    doc = context.render(metadata, "v.mkv")
    full = json.dumps(metadata, ensure_ascii=False)
    assert len(doc) < len(full) * 0.5, (
        f"context.md {len(doc)} 字符，metadata {len(full)} 字符，前者应少于一半")
