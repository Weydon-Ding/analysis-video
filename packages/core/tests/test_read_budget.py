"""测试读取预算真实反映成本、引用副本存在且淘汰副本已删除。原分辨率图片可能使长视频超过百万 token，不能只报告数量。"""
from pathlib import Path

import pytest
from PIL import Image

from analysis_video import budget


# 成本估算。

@pytest.mark.parametrize("size,expected", [
    ((768, 432), 442),      # 读取副本的实际尺寸。
    ((1024, 576), 786),
    ((1920, 1080), 1843),   # 原图长边超过 1568，先按规则缩放再估算。
    ((100, 100), 13),       # 小图不放大。
])
def test_image_tokens_follows_the_documented_rule(size, expected):
    assert budget.image_tokens(*size) == expected


def test_the_reduced_copy_is_never_upscaled(tmp_path):
    """插值放大不会增加信息，只会提高 token 成本。"""
    assert budget.reduced_size(400, 300, 768) == (400, 300)
    assert budget.reduced_size(1920, 1080, 768) == (768, 432)


def test_read_path_keeps_the_filename_and_swaps_the_directory():
    assert budget.read_path("frames/scene_007_t0012.30.jpg") == \
        "read/scene_007_t0012.30.jpg"


def test_summary_carries_both_the_count_and_the_cost():
    got = budget.summary([(768, 432)] * 3)
    assert got["count"] == 3
    assert got["tokens"] == 442 * 3
    assert got["read_dir"] == budget.READ_DIRNAME
    assert got["rule"], "需提供规则名，让其他模型调用方识别估算依据"


def test_cost_is_derived_from_the_summary_not_recomputed():
    """是否读取 metadata 前就需要知道预算，成本应直接提供。"""
    images = budget.summary([(768, 432)] * 5)
    assert budget.cost(images) == {"images": 5, "image_tokens": 442 * 5,
                                   "rule": images["rule"]}


# 产物一致性。

# 采纳副本由 test_read_copies_are_made_and_counted 覆盖；这里验证淘汰后删除同次解码生成的副本，保证成本分母真实。

def _blank_pipeline(monkeypatch, tmp_path, content: bool):
    """仅一个候选的检测；content=False 时被内容量筛选淘汰。"""
    import numpy as np

    from analysis_video import frames as frames_mod

    fps = 30.0
    monkeypatch.setattr(frames_mod, "_cached_signals", lambda vp, cd: {
        "fps": fps, "band": (0.0, 1.0),
        "anchor_series": np.zeros(60), "rate_series": np.zeros(60),
        "area_series": np.zeros(60), "time_series": np.arange(60) / fps,
        "row_change_freq": np.zeros(36)})
    monkeypatch.setattr(frames_mod.events_mod, "find", lambda m, **kw: [])
    monkeypatch.setattr(frames_mod, "_cached_adaptive", lambda vp, od, dur, ft: [])
    monkeypatch.setattr(frames_mod.media, "get_duration", lambda p: 10.0)
    monkeypatch.setattr(frames_mod.adaptive, "pick_stable_time",
                        lambda p, t, d, **kw: t + 0.5)

    def fake_extract(video_path, t, out_path, quality=90, reduced=None):
        a = np.zeros((540, 960), dtype=np.uint8)
        if content:
            a[120:360, 180:720] = 255
        img = Image.fromarray(a, mode="L").convert("RGB")
        img.save(out_path, quality=quality)
        if reduced is None:
            return img.size
        dst, long_edge = reduced
        size = budget.reduced_size(img.width, img.height, long_edge)
        dst.parent.mkdir(parents=True, exist_ok=True)
        img.resize(size).save(dst, quality=quality)
        return size

    monkeypatch.setattr(frames_mod.media, "extract_frame", fake_extract)
    return frames_mod


def test_a_rejected_candidate_leaves_no_read_copy(monkeypatch, tmp_path):
    """read/ 文件数量必须准确反映全量读取成本。"""
    frames_mod = _blank_pipeline(monkeypatch, tmp_path, content=False)
    out = tmp_path / "a"
    r = frames_mod.build_frames(tmp_path / "v.mkv", out)

    assert all(c["status"] == "rejected" for c in r["records"]), "测试数据前提不成立"
    assert list((out / budget.READ_DIRNAME).iterdir()) == [], \
        "淘汰副本残留会虚增读取成本"
    assert r["images"]["count"] == 0 and r["images"]["tokens"] == 0


def test_an_accepted_candidate_keeps_both_resolutions(monkeypatch, tmp_path):
    """副本是额外产物，原图仍供 GUI 与精细核对使用。"""
    frames_mod = _blank_pipeline(monkeypatch, tmp_path, content=True)
    out = tmp_path / "a"
    r = frames_mod.build_frames(tmp_path / "v.mkv", out)
    accepted = [c for c in r["records"] if c["status"] == "accepted"]

    assert accepted, "测试数据前提不成立"
    name = Path(accepted[0]["image"]).name
    assert Image.open(out / "frames" / name).size == (960, 540)
    assert Image.open(out / budget.READ_DIRNAME / name).size == (768, 432)
    # context 的路径生成规则须与实际布局一致。
    ref = budget.read_path(accepted[0]["image"], r["images"]["read_dir"])
    assert (out / ref).exists(), f"context.md 将引用的 {ref} 不存在"
