"""帧候选与筛选：每个事件包含 screen-start 和 screen-end 两个位置。

候选只由视觉变化产生；依据转录的事后补图由 frame --at 处理。保留新画面开始及结束前的完整状态，避免只剩空白板书或丢失切换前后的关系。通过同一画面的首尾比较决定是否需要结束帧，静态幻灯片只保留一张。

候选不能静默消失：淘汰图片进入 frames/rejected/ 并记录原因，合并时保留来源。文件名使用序号，避免时间四舍五入碰撞。先识别峰值事件，再在事件附近选择截图位置。测量缓存不包含判定阈值，改阈值无需重新解码。"""
import json
import math
from pathlib import Path

import numpy as np
from PIL import Image
from skimage.metrics import structural_similarity as ssim

from . import budget, cache as cache_files, media
from .detect import adaptive, events as events_mod, overlay, signals
from .detect.view import DetectionView, MASK_INPUT_NAME, MASK_NAME, SIGNAL_SHAPE, cache_key, gray_options, save_png
from .errors import log

# 使用实际 PTS 映射帧编号的 adaptive 缓存版本；v1 使用声明帧率近似。
ADAPTIVE_SCHEMA = "adaptive/2"
# 引入 cut_area 并将 cum_* 改为 anchor_* 后的缓存；v1 缺少 area_series，不能复用。版本 /2 还保存 anchor_resets，供调试图显示锚点更新，避免读取不存在的事件字段。
SIGNALS_SCHEMA = "signals/2"

# 三种信号的默认基线；CLI 直接引用，避免显示值与实际值不一致。
DEFAULT_ANCHOR_THRESHOLD = 0.02
DEFAULT_RATE_THRESHOLD = 0.0015
DEFAULT_CUT_AREA_THRESHOLD = 0.002
DEFAULT_EVENT_SOURCES = events_mod.EVENT_SOURCES
DEFAULT_DEDUP_WINDOW = 4
DEDUP_SIGNATURE_SIZE = 16
DEDUP_PIXEL_TOLERANCE = 25

# 图片预算不足时优先提高的建议值，不改变默认行为。SKILL 与 agent-guide 共用此常量。
# 6 部视频、13 组阈值共 78 次实测：cut-area 从 0.002 提至 0.010，图片减少 17~43%，视觉回收率 95.2~100%；anchor 从 0.02 提至 0.08，仅减少 1~15%，回收率可降至 83%；提高 rate 反而可能增加图片，因为它也决定画面稳定时机。联合调高并不优于只调 cut-area。
# 不自动选择阈值：累积和、滚动中位数和滚动高分位数方法均未得到可靠结果，各视频最佳点不同。
RECOMMENDED_CUT_AREA_THRESHOLD = 0.010

# 锚点更新属于信号内部状态，与用户判定阈值分离，确保调整 events 阈值不使测量缓存失效。
ANCHOR_RESET_THRESHOLD = 0.02
CUT_RESET_THRESHOLD = 0.02
RATE_SETTLE_THRESHOLD = 0.0015


def sharpness_score(img_path: Path, band: tuple[float, float] = (0.0, 1.0), *,
                    view: DetectionView | None = None) -> float:
    """原分辨率正文区域的灰度拉普拉斯方差；分数受分辨率和纹理影响。"""
    with adaptive._without_avdevice_noise():
        import cv2
    with Image.open(img_path) as image:
        rgb = np.asarray(image.convert("RGB"))
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    if view is not None:
        weights = (view.weights(gray.shape) if view.raster is not None
                   else view.mask(gray.shape).astype(np.uint8))
        kernel = cv2.getStructuringElement(cv2.MORPH_CROSS, (3, 3))
        interior_weights = cv2.erode(weights, kernel)
        interior = interior_weights > 0
        values = cv2.Laplacian(gray, cv2.CV_64F)[interior]
        if values.size and view.raster is not None:
            sample_weights = interior_weights[interior]
            mean = np.average(values, weights=sample_weights)
            return float(np.average((values - mean) ** 2, weights=sample_weights))
        return float(values.var()) if values.size else 0.0
    return float(cv2.Laplacian(overlay.crop(gray, band), cv2.CV_64F).var())


def _gray_for_compare(img_path: Path, w: int = 400, h: int = 225) -> np.ndarray:
    # 使用 float32，防止 uint8 相减溢出导致差异计算错误。
    return np.asarray(Image.open(img_path).convert("L").resize((w, h)),
                      dtype=np.float32)


def _dedup_signature(img_path: Path) -> np.ndarray:
    """缩小为 RGB 网格，供可选滑动窗口去重使用。"""
    with Image.open(img_path) as image:
        resized = image.convert("RGB").resize(
            (DEDUP_SIGNATURE_SIZE, DEDUP_SIGNATURE_SIZE), Image.Resampling.BOX)
        return np.asarray(resized, dtype=np.int16)


def _dedup_difference(a: np.ndarray, b: np.ndarray, weights: np.ndarray | None = None) -> float:
    """返回有明显 RGB 变化的网格比例，取值为 0~100。"""
    changed = np.max(np.abs(a - b), axis=-1) > DEDUP_PIXEL_TOLERANCE
    return float(np.average(changed, weights=weights) * 100.0)


def _pair_changed(video_path: Path, t_pre: float, t_trigger: float,
                  threshold: float, band: tuple[float, float] = (0.0, 1.0), *,
                  view: DetectionView | None = None) -> bool:
    """仅比较同一画面开始与结束是否实质相同。

全局去重不能回答该画面内部是否有进展；同一画面的首尾具有相同背景、光照和构图，更适合 SSIM。实测板书有进展时为 0.831~0.849，静态幻灯片超过 0.98；动画仍需依赖阈值判断。"""
    options = gray_options() if view is not None else {"w": 400, "h": 225}
    a = media.extract_gray_array(video_path, t_pre, **options)
    b = media.extract_gray_array(video_path, t_trigger, **options)
    if a is None or b is None:
        return True  # 读取失败时保留候选，避免因判定失败丢失信息。
    similarity = (view.similarity(a, b) if view is not None
                  else ssim(overlay.crop(a, band), overlay.crop(b, band)))
    return similarity < threshold


def _cached_signals(video_path: Path, out_dir: Path, *, view: DetectionView | None = None) -> dict:
    """只缓存时间序列和字幕带，不包含判定阈值；改阈值无需重新解码。"""
    cache = cache_files.read_path(out_dir, cache_files.SIGNALS)
    key = cache_key(view.config if view is not None else None)
    if cache.exists():
        with np.load(cache, allow_pickle=False) as data:
            if str(data.get("schema", "")) == SIGNALS_SCHEMA and str(data.get("view_key", "")) == key:
                log("[frames] 复用信号测量缓存（detect_signals.npz）")
                return {
                    "fps": float(data["fps"]),
                    "band": tuple(map(float, data["band"])),
                    **{name: data[name] for name in ("time_series", "anchor_series", "rate_series",
                                                    "area_series", "anchor_resets", "row_change_freq")},
                }
        log("[frames] 信号缓存版本或检测区域不匹配 — 正在重新测量")

    if view is None:
        log("[frames] 1/2 正在计算固定叠加区域...")
        freq = signals.scan_rows(video_path)
        band = overlay.body_band(freq)
    else:
        freq, band = np.zeros(0), overlay.FULL
    if band != overlay.FULL:
        log(f"[frames] 检测到固定叠加条带 — 仅测量正文纵向 {band[0]:.0%}~{band[1]:.0%} 区域")
    elif view is None:
        log("[frames] 无固定叠加条带 — 测量整个画面")
    else:
        log("[frames] 使用显式检测区域 — 不自动识别固定叠加条带")
    log("[frames] 正在测量信号...")
    r = signals.measure(video_path, band, anchor_threshold=ANCHOR_RESET_THRESHOLD,
                        rate_threshold=RATE_SETTLE_THRESHOLD,
                        cut_area_threshold=CUT_RESET_THRESHOLD,
                        **({"view": view} if view is not None else {}))
    r["row_change_freq"] = freq
    np.savez_compressed(
        cache_files.write_path(out_dir, cache_files.SIGNALS),
        schema=SIGNALS_SCHEMA, view_key=key, fps=r["fps"], band=np.array(band),
        time_series=r["time_series"], anchor_series=r["anchor_series"],
        rate_series=r["rate_series"], area_series=r["area_series"],
        # 保存锚点更新位置，以区分图中锯齿来自画面恢复还是参照改变。
        anchor_resets=np.array(r["anchor_resets"], dtype=np.int64),
        row_change_freq=freq)
    return r


def _cached_adaptive(video_path: Path, out_dir: Path, duration: float,
                     frame_times) -> list[dict]:
    cache = cache_files.read_path(out_dir, cache_files.ADAPTIVE)
    if cache.exists():
        cached = json.loads(cache.read_text(encoding="utf-8"))
        # v1 使用声明帧率，容器头错误会使全部时间偏移。无版本的旧缓存必须作废重建，不能继续复用。
        if isinstance(cached, dict) and cached.get("schema") == ADAPTIVE_SCHEMA:
            log("[frames] 复用 AdaptiveDetector 缓存（detect_adaptive.json）")
            return cached["entries"]
        log("[frames] AdaptiveDetector 缓存版本过旧 — 正在重新检测")

    log("[frames] 正在运行 AdaptiveDetector...")
    entries = []
    # 用已有 time_series 将帧编号映射到实际 PTS，避免声明帧率错误造成整体偏移。
    for t in adaptive.adaptive_detector_candidates(video_path, frame_times=frame_times):
        # AdaptiveDetector 不跟踪转场完成状态，需要事后选择稳定帧。
        stable = adaptive.pick_stable_time(video_path, t, duration)
        entries.append({"detected_at": t, "time": stable})
    cache_files.write_path(out_dir, cache_files.ADAPTIVE).write_text(
        json.dumps({"schema": ADAPTIVE_SCHEMA, "entries": entries}), encoding="utf-8")
    return entries


def view_event_sources(view: DetectionView, event_sources=DEFAULT_EVENT_SOURCES) -> tuple[str, ...]:
    view.validate()
    sources = tuple(source for source in event_sources if source != "adaptive")
    if not sources:
        raise ValueError("检测区域不能与仅支持全画面的 AdaptiveDetector（如 dynamic_person）同时使用")
    return sources


def build_frames(video_path: Path, out_dir: Path, *,
                 anchor_threshold: float = DEFAULT_ANCHOR_THRESHOLD,
                 rate_threshold: float = DEFAULT_RATE_THRESHOLD,
                 cut_area_threshold: float = DEFAULT_CUT_AREA_THRESHOLD,
                 event_sources: tuple[str, ...] = DEFAULT_EVENT_SOURCES,
                 read_long_edge: int = budget.READ_LONG_EDGE,
                 blank_area_threshold: float = 0.001,
                 pair_dup_threshold: float = 0.93,
                 sharpness_threshold: float | None = None,
                 dedup_threshold: float | None = None,
                 dedup_window: int = DEFAULT_DEDUP_WINDOW,
                 view: DetectionView | None = None) -> dict:
    """在分析目录中测量全片信号并生成关键帧。"""
    if sharpness_threshold is not None and (
            not math.isfinite(sharpness_threshold) or sharpness_threshold < 0):
        raise ValueError("sharpness_threshold 必须是非负有限数值")
    if dedup_threshold is not None and (
            not math.isfinite(dedup_threshold) or dedup_threshold < 0):
        raise ValueError("dedup_threshold 必须是非负有限数值")
    if type(dedup_window) is not int or dedup_window <= 0:
        raise ValueError("dedup_window 必须是正整数")
    view_options = {"view": view} if view is not None else {}
    if view is not None:
        event_sources = view_event_sources(view, event_sources)
    frames_dir = out_dir / "frames"
    rejected_dir = frames_dir / "rejected"
    read_dir = budget.read_directory(out_dir)
    frames_dir.mkdir(parents=True, exist_ok=True)
    read_dir.mkdir(parents=True, exist_ok=True)
    # 仅在确实淘汰图片时创建 rejected/，避免空目录使目录项数量与图片数不符。

    duration = media.get_duration(video_path)

    measured = _cached_signals(video_path, out_dir, **view_options)
    fps = measured["fps"]
    time_series = measured["time_series"]
    band = measured["band"]

    # 第一阶段确定事件时间：默认合并三种信号峰值与 AdaptiveDetector 候选；
    # 视频类型预设可以只启用适合该类画面的事件源。
    adaptive_times = ([e["detected_at"] for e in
                       _cached_adaptive(video_path, out_dir, duration, time_series)]
                      if view is None else [])
    found = events_mod.find(
        measured, anchor_threshold=anchor_threshold, rate_threshold=rate_threshold,
        cut_area_threshold=cut_area_threshold, extra_times=adaptive_times,
        event_sources=event_sources)
    by_signal: dict[str, int] = {}
    for e in found:
        for sig in e["signals"]:
            by_signal[sig] = by_signal.get(sig, 0) + 1
    log(f"[frames] 事件源：{', '.join(event_sources)}；共 {len(found)} 个事件"
        " — 各信号统计：" +
        " ".join(f"{k} {v}" for k, v in sorted(by_signal.items())))

    def new_candidate(time: float, detected_at: float, source: str) -> dict:
        return {"time": time, "detected_at": detected_at, "sources": [source]}

    # 第二阶段在事件附近选择新画面开始和旧画面消失前的完整状态。区间首屏没有区间内转场信号，必须显式加入初始种子。
    initial_t = adaptive.pick_stable_time(video_path, 0.0, duration, offset=0.5, **view_options)
    candidates = [new_candidate(initial_t, 0.0, "initial")]

    n_same = 0
    screen_start = initial_t  # 当前画面的开始时间。
    for e in found:
        t_end = e["before_time"]
        # 将结束状态与本画面开始状态比较；静态幻灯片无需保留两张。
        if t_end - screen_start > 1.0 / max(fps, 1.0):
            if _pair_changed(video_path, screen_start, t_end, pair_dup_threshold, band, **view_options):
                candidates.append(new_candidate(t_end, e["time"], "screen-end"))
            else:
                n_same += 1
        candidates.append(new_candidate(e["after_time"], e["time"], "screen-start"))
        screen_start = e["after_time"]
    if n_same:
        log(f"[frames] {len(found)} 个画面中有 {n_same} 个"
            f"从开始到结束均未改变 — 省略结束状态候选帧")

    # 丢弃超出视频时长的候选；保留首屏种子。
    n_all = len(candidates)
    candidates = [c for c in candidates
                  if c["sources"] == ["initial"] or 0.0 <= c["time"] <= duration]
    if len(candidates) != n_all:
        log(f"[frames] 已排除 {0.0:.1f}~{duration:.1f} 秒区间外的候选"
            f" {n_all - len(candidates)} 帧")

    log(f"[frames] 正在提取并筛选 {len(candidates)} 个候选帧...")
    records: list[dict] = []
    accepted: list[dict] = []
    recent_signatures: list[np.ndarray] = []
    read_sizes: list[tuple[int, int]] = []
    mask = view.mask(SIGNAL_SHAPE) if view is not None else None
    weights = view.weights(SIGNAL_SHAPE)[mask] if view is not None and view.raster is not None else None

    def gate(c: dict, img: Path) -> None:
        """提取后进行内容量筛选，更新候选判定及 records/accepted。

默认只淘汰空白画面，可选按清晰度阈值筛选，不做全局去重。内容量和清晰度均测量排除字幕带后的正文。

读取副本与原图在同次解码中生成；候选淘汰时删除副本，确保 read/ 数量准确反映全量读取成本。"""
        c["image"] = img.relative_to(out_dir).as_posix()
        read_img = read_dir / img.name
        size = media.extract_frame(video_path, c["time"], img,
                                   reduced=(read_img, read_long_edge))
        if size is None:
            c.update(status="rejected", reject_reason="extract-failed", image=None)
            read_img.unlink(missing_ok=True)
            records.append(c)
            return
        if view is None:
            pixels = overlay.crop(_gray_for_compare(img), band)
            rgb = None
        else:
            with Image.open(img) as image:
                rgb = np.asarray(image.convert("RGB").resize(SIGNAL_SHAPE[::-1], Image.Resampling.NEAREST))
            pixels = np.asarray(Image.fromarray(rgb).convert("L"))[mask]
        area = overlay.content_area(pixels, weights=weights)
        c["yavg"] = round(media.yavg(img), 2)
        c["content_area"] = round(area, 4)
        reject_reason = None
        if sharpness_threshold is not None:
            score = sharpness_score(img, band, **view_options)
            c["sharpness"] = score
            if score < sharpness_threshold:
                reject_reason = f"sharpness(<{sharpness_threshold})"
        if area <= blank_area_threshold:
            reject_reason = f"blank(<={blank_area_threshold})"
        signature = None
        if reject_reason is None and dedup_threshold is not None:
            signature = (_dedup_signature(img) if rgb is None
                         else rgb[mask].astype(np.int16))
            distance = min((_dedup_difference(signature, previous, weights)
                            for previous in recent_signatures), default=None)
            if distance is not None:
                c["duplicate_distance"] = round(distance, 3)
                if distance <= dedup_threshold:
                    reject_reason = f"duplicate(<={dedup_threshold}%)"
        if reject_reason is not None:
            rejected_dir.mkdir(parents=True, exist_ok=True)
            dst = rejected_dir / img.name
            img.rename(dst)
            read_img.unlink(missing_ok=True)
            c.update(status="rejected", reject_reason=reject_reason,
                     image=dst.relative_to(out_dir).as_posix())
            records.append(c)
            return
        c["status"] = "accepted"
        if signature is not None:
            recent_signatures.append(signature)
            del recent_signatures[:-dedup_window]
        read_sizes.append(size)
        accepted.append(c)
        records.append(c)

    # 以序号命名，避免时间四舍五入碰撞覆盖已采纳图片。
    for seq, c in enumerate(sorted(candidates, key=lambda c: c["time"])):
        gate(c, frames_dir / f"scene_{seq:03d}_t{c['time']:07.2f}.jpg")

    records.sort(key=lambda r: r["time"])

    mask_path = out_dir / MASK_NAME
    mask_input = out_dir / MASK_INPUT_NAME
    if view is not None and view.raster is not None:
        save_png(view.raster.image(), mask_input)
    else:
        mask_input.unlink(missing_ok=True)
    if view is None:
        mask_path.unlink(missing_ok=True)
    else:
        view.render(mask_path)

    images = budget.summary(read_sizes, read_long_edge)
    log(f"[frames] 完成：保留 {len(accepted)} 帧 / 淘汰 {len(records) - len(accepted)} 帧 "
        f"— 阅读副本 {images['count']} 张 ≈ {images['tokens']:,} token")
    return {
        "records": records, "duration": duration, "fps": fps,
        "events": found, "images": images,
        "params": {
            "anchor_threshold": anchor_threshold, "rate_threshold": rate_threshold,
            "cut_area_threshold": cut_area_threshold,
            "event_sources": list(event_sources),
            "read_long_edge": read_long_edge,
            "blank_area_threshold": blank_area_threshold,
            "pair_dup_threshold": pair_dup_threshold,
            "sharpness_threshold": sharpness_threshold,
            "dedup_threshold": dedup_threshold,
            "dedup_window": dedup_window,
            "body_band": [round(band[0], 3), round(band[1], 3)],
            **({"detection_view": view.config} if view is not None else {}),
        },
    }
