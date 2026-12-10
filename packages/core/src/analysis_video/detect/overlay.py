"""检测固定叠加带（内嵌字幕、横幅），确定测量时应排除的区域。

字幕变化既会把同一画面误判为不同，也会掩盖正文差异。video3 中重复目录与不同板书的全图差异分别为 1.47% 和 1.30%；排除底部 12% 后为 0% 和 0.44%。差异的位置比总量更关键。

按逐行变化频率计算每个视频的边缘连续高频带，不写死位置；中央高频区域属于动画，不应遮挡。"""
import numpy as np

# 一行中变化像素超过此比例时，计为该行发生变化。
ROW_HIT_RATIO = 0.02
# 相对正文中位数的频率倍数阈值。
HOT_MULTIPLE = 4.0
# 绝对频率下限：静态视频中位数趋零，单靠倍数会把噪声当作字幕带。频率按相邻帧计算，30fps 字幕更换只影响一对帧。实测字幕行约 0.013~0.015，正文中位数约 0.0009。
MIN_HOT = 0.005
# 边缘带超过此画面比例时应视为正文。
MAX_BAND = 0.20

FULL: tuple[float, float] = (0.0, 1.0)

# 判定像素显著变化的灰度差，与 CUT_DELTA 含义相同：高于编码噪声，低于笔迹与背景的差异。
CHANGE_DELTA = 25.0


def body_band(row_freq: np.ndarray) -> tuple[float, float]:
    """由逐行变化频率计算正文的垂直起止比例；无字幕带时返回 (0, 1)。"""
    freq = np.asarray(row_freq, dtype=float)
    n = len(freq)
    if n < 8:
        return FULL  # 行数过少时无法可靠判断字幕带。
    hot = freq > max(HOT_MULTIPLE * float(np.median(freq)), MIN_HOT)

    top = 0
    while top < n and hot[top]:
        top += 1
    bottom = n
    while bottom > top and hot[bottom - 1]:
        bottom -= 1
    # 忽略不与边缘相连的高频行：中央动画属于正文，不能裁掉。
    if top > n * MAX_BAND:
        top = 0
    if n - bottom > n * MAX_BAND:
        bottom = n
    if top >= bottom:
        return FULL
    return (top / n, bottom / n)


def crop(img: np.ndarray, band: tuple[float, float]) -> np.ndarray:
    """只保留正文垂直范围，后续比较、哈希与内容量测量均基于它。"""
    lo, hi = band
    if (lo, hi) == FULL:
        return img
    h = img.shape[0]
    a, b = int(round(h * lo)), int(round(h * hi))
    return img[a:b] if b - a >= 1 else img


def content_area(img: np.ndarray, delta: float = 25.0, *, weights: np.ndarray | None = None) -> float:
    """返回与背景明显不同的像素比例，用于判断画面是否有内容。

暗色主题中，正常帧与空白帧的平均亮度连续重叠，固定亮度阈值会误删内容；按偏离背景中位数的面积判断，能区分完全黑屏（0%）与有内容的帧（实测至少 0.21%）。"""
    a = np.asarray(img, dtype=np.float32)
    if weights is None:
        background = float(np.median(a))
    else:
        order = np.argsort(a)
        cumulative = np.cumsum(weights[order], dtype=np.float64)
        half = cumulative[-1] / 2
        low, high = np.searchsorted(cumulative, half, side="left"), np.searchsorted(cumulative, half, side="right")
        background = float((a[order[low]] + a[order[high]]) / 2)
    return float(np.average(np.abs(a - background) > delta, weights=weights))
