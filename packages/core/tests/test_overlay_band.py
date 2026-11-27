"""测试边缘字幕带和内容量判定，避免全图均值忽略小而重要的正文变化、却对字幕过敏。"""
import numpy as np

from analysis_video.detect import overlay


def _freq(n=36, body=0.03, bottom_rows=3, bottom=0.20):
    f = np.full(n, body)
    if bottom_rows:
        f[-bottom_rows:] = bottom
    return f


def test_bottom_subtitle_band_is_found():
    """实测 video3：正文频率 0.03，底部三行 0.18~0.23。"""
    lo, hi = overlay.body_band(_freq())
    assert lo == 0.0
    assert 0.85 < hi < 1.0, f"未裁掉底部字幕带：{hi}"


def test_no_band_when_nothing_stands_out():
    """无字幕视频不应生成遮罩，避免裁掉正文。"""
    assert overlay.body_band(_freq(bottom_rows=0)) == overlay.FULL


def test_busy_middle_is_not_a_band():
    """中央高频区域是动画，只有与边缘相连的区域才视为字幕带。"""
    f = np.full(36, 0.02)
    f[15:20] = 0.5
    assert overlay.body_band(f) == overlay.FULL


def test_band_wider_than_a_fifth_is_content_not_overlay():
    f = np.full(36, 0.02)
    f[-12:] = 0.5           # 占画面三分之一，过宽，不能视为字幕。
    assert overlay.body_band(f) == overlay.FULL


def test_crop_only_touches_rows():
    img = np.arange(100 * 7, dtype=np.uint8).reshape(100, 7)
    out = overlay.crop(img, (0.0, 0.9))
    assert out.shape == (90, 7)
    assert overlay.crop(img, overlay.FULL).shape == img.shape


def test_content_area_separates_blank_from_dark_content():
    """暗色主题中正常与空白帧平均亮度重叠，不能用它判断内容存在。"""
    blank = np.zeros((90, 160), dtype=np.uint8)
    dark_text = blank.copy()
    dark_text[40:44, 20:80] = 200        # 黑背景上少量白字。

    assert overlay.content_area(blank) == 0.0
    assert overlay.content_area(dark_text) > 0.001
    # 两者平均亮度都很低，旧亮度筛选会误删正文。
    assert dark_text.mean() < 5.0


def test_content_area_is_background_relative():
    """白底幻灯片也应正确判断内容。"""
    white = np.full((90, 160), 235, dtype=np.uint8)
    with_text = white.copy()
    with_text[40:46, 20:80] = 20
    assert overlay.content_area(white) == 0.0
    assert overlay.content_area(with_text) > 0.001


def test_real_measured_scale_is_handled():
    """字幕带频率按相邻帧计算，不能沿用稀疏采样时的高阈值；使用真实测量值锁定回归。"""
    v3 = np.full(36, 0.0009)
    v3[33:] = [0.013, 0.015, 0.014]
    lo, hi = overlay.body_band(v3)
    assert (lo, hi) != overlay.FULL, "未检测到 video3 字幕带"
    assert hi == 33 / 36

    # 无字幕视频峰值仅为中位数的 2.2~2.6 倍，应排除。
    v1 = np.full(36, 0.0047); v1[11:16] = 0.012
    v2 = np.full(36, 0.0040); v2[14] = 0.0089
    assert overlay.body_band(v1) == overlay.FULL
    assert overlay.body_band(v2) == overlay.FULL
