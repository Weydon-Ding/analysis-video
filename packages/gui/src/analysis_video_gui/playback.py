"""播放核心：PyAV 解码、sounddevice 音频及自有同步时钟。

视频线程输出 PTS/QImage 队列，音频线程填充环形缓冲，GUI 定时器展示。正常倍速且音频可用时以实际播放样本数为主时钟，欠载则画面等待；其他情况使用单调时钟乘速度。

seek 用世代编号丢弃旧帧；暂停 seek/单步只显示目标后的首帧。拖动时位置立即跟随鼠标，解码请求合并为至多一个未完成请求，避免连续 seek 使画面停滞。"""
import queue
import threading
import time as _time
from pathlib import Path

import av
import numpy as np
from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtGui import QImage

AUDIO_RATE = 48000
RATES = (0.25, 0.5, 0.75, 1.0, 1.25, 1.5, 2.0)


class _VideoDecodeThread(threading.Thread):
    def __init__(self, path: Path, out_q: queue.Queue):
        super().__init__(daemon=True)
        self.path = path
        self.out_q = out_q
        self.stop_flag = False
        self.gen = 0                # seek 世代变化后重新定位并解码。
        self.seek_target = 0.0
        self._lock = threading.Lock()

    def request_seek(self, t: float) -> None:
        with self._lock:
            self.gen += 1
            self.seek_target = max(0.0, t)

    def run(self) -> None:
        container = av.open(str(self.path))
        stream = container.streams.video[0]
        stream.thread_type = "AUTO"
        fps = float(stream.average_rate or 25)
        local_gen = -1
        it = None
        skip_until: float | None = None

        while not self.stop_flag:
            with self._lock:
                if local_gen != self.gen:
                    local_gen = self.gen
                    target = self.seek_target
                    try:
                        container.seek(max(int(target / stream.time_base), 0), stream=stream)
                    except av.FFmpegError:
                        # 不能 seek 时重新打开，从头顺序解码。
                        container.close()
                        container = av.open(str(self.path))
                        stream = container.streams.video[0]
                        stream.thread_type = "AUTO"
                    it = container.decode(stream)
                    skip_until = target
            if it is None:
                it = container.decode(stream)
            try:
                frame = next(it)
            except (StopIteration, av.error.EOFError):
                _time.sleep(0.03)  # 到达 EOF，等待 seek 请求。
                continue
            except av.error.FFmpegError:
                continue
            if frame.time is None:
                continue
            if skip_until is not None:
                if frame.time < skip_until - 0.6 / fps:
                    continue  # 丢弃关键帧到目标之间的帧，不入队。
                skip_until = None
            arr = frame.to_ndarray(format="rgb24")
            h, w, _ = arr.shape
            img = QImage(arr.data, w, h, arr.strides[0], QImage.Format_RGB888).copy()
            entry = (local_gen, frame.time, img)
            while not self.stop_flag:
                with self._lock:
                    if local_gen != self.gen:
                        break  # 发生新 seek，丢弃当前帧。
                try:
                    self.out_q.put(entry, timeout=0.1)
                    break
                except queue.Full:
                    continue
        container.close()


class _AudioDecodeThread(threading.Thread):
    """将原音轨解码为 float32 单声道 48kHz，填充环形缓冲。"""

    def __init__(self, path: Path, ring: "_AudioRing"):
        super().__init__(daemon=True)
        self.path = path
        self.ring = ring
        self.stop_flag = False
        self.gen = 0
        self.seek_target = 0.0
        self._lock = threading.Lock()

    def request_seek(self, t: float) -> None:
        with self._lock:
            self.gen += 1
            self.seek_target = max(0.0, t)

    def run(self) -> None:
        container = av.open(str(self.path))
        stream = container.streams.audio[0]
        resampler = av.AudioResampler(format="flt", layout="mono", rate=AUDIO_RATE)
        local_gen = -1
        push_gen = -1   # 使用缓冲 reset 返回的世代；过期 push 会被丢弃。
        it = None
        self.eof = False

        while not self.stop_flag:
            with self._lock:
                if local_gen != self.gen:
                    local_gen = self.gen
                    target = self.seek_target
                    try:
                        container.seek(max(int(target / stream.time_base), 0), stream=stream)
                    except av.FFmpegError:
                        container.close()
                        container = av.open(str(self.path))
                        stream = container.streams.audio[0]
                    it = container.decode(stream)
                    resampler = av.AudioResampler(format="flt", layout="mono", rate=AUDIO_RATE)
                    push_gen = self.ring.reset(target)
                    self.eof = False
            if it is None:
                it = container.decode(stream)
            if self.ring.buffered_seconds() > 1.0:
                _time.sleep(0.05)
                continue
            try:
                frame = next(it)
            except (StopIteration, av.error.EOFError):
                self.eof = True  # 真实音轨结束，通知引擎回退单调时钟。
                _time.sleep(0.05)
                continue
            except av.error.FFmpegError:
                continue
            for rf in resampler.resample(frame):
                pcm = rf.to_ndarray().reshape(-1).astype(np.float32)
                # seek 后裁掉目标前的样本，处理关键帧回退区间。
                if rf.time is not None and rf.time < self.ring.anchor_pts - 0.001:
                    cut = int((self.ring.anchor_pts - rf.time) * AUDIO_RATE)
                    if cut >= len(pcm):
                        continue
                    pcm = pcm[cut:]
                self.ring.push(push_gen, pcm)
        container.close()


class _AudioRing:
    """解码线程 push、音频回调 pull，实际播放样本数构成音频时钟。仅 reset 分配世代；若 GUI 已再次 reset，旧位置解码出的 PCM 必须丢弃。"""

    def __init__(self):
        self.lock = threading.Lock()
        self.chunks: list[np.ndarray] = []
        self.offset = 0          # 首个数据块中的消费位置。
        self.played = 0          # 实际输出样本数，作为时钟依据。
        self.anchor_pts = 0.0    # played=0 对应的媒体时间。
        self.gen = 0             # reset 分配的当前有效世代。
        self.active = False      # 音频是否为主时钟。

    def reset(self, anchor_pts: float) -> int:
        with self.lock:
            self.chunks.clear()
            self.offset = 0
            self.played = 0
            self.anchor_pts = anchor_pts
            self.gen += 1
            return self.gen

    def push(self, gen: int, pcm: np.ndarray) -> None:
        with self.lock:
            if gen != self.gen:
                return  # reset 后丢弃旧世代数据。
            self.chunks.append(pcm)

    def buffered_seconds(self) -> float:
        with self.lock:
            total = sum(len(c) for c in self.chunks) - self.offset
        return total / AUDIO_RATE

    def position(self) -> float:
        with self.lock:
            return self.anchor_pts + self.played / AUDIO_RATE

    def pull_into(self, outdata: np.ndarray) -> None:
        n = len(outdata)
        with self.lock:
            if not self.active:
                outdata[:] = 0.0
                return
            filled = 0
            while filled < n and self.chunks:
                chunk = self.chunks[0]
                take = min(len(chunk) - self.offset, n - filled)
                outdata[filled:filled + take, 0] = chunk[self.offset:self.offset + take]
                self.offset += take
                filled += take
                if self.offset >= len(chunk):
                    self.chunks.pop(0)
                    self.offset = 0
            if filled < n:
                outdata[filled:, 0] = 0.0
            self.played += filled  # 只有实际输出样本才推进时钟，欠载时停止。


class PlayerEngine(QObject):
    positionChanged = Signal(float)
    stateChanged = Signal(bool)          # 播放状态。
    frameReady = Signal(QImage, float)   # 帧与 PTS。
    rateChanged = Signal(float)
    mutedChanged = Signal(bool)

    def __init__(self, video_path: Path, duration: float, parent=None):
        super().__init__(parent)
        self.video_path = video_path
        self.duration = duration
        with av.open(str(video_path)) as c:
            self.fps = float(c.streams.video[0].average_rate or 25)
            self.has_audio = len(c.streams.audio) > 0

        self._playing = False
        self._rate = 1.0
        self._muted = False
        self._pos = 0.0              # 暂停时间或时钟锚点。
        self._wall_anchor = 0.0
        self._prime = False          # 暂停 seek/单步后仅显示一帧。
        self._prime_target = 0.0
        self._prime_deadline = 0.0   # 避免无法满足的 prime 永久等待。
        self._pending: tuple | None = None  # 已出队但尚未到播放时间的一帧。

        self._scrubbing = False
        self._scrub_resume = False          # 拖动结束是否恢复播放。
        self._scrub_target = 0.0            # 鼠标指向的最新时间。
        self._scrub_served: float | None = None  # 实际送往解码器的时间。
        self._scrub_inflight = False        # 是否仍有请求等待响应。

        self._q: queue.Queue = queue.Queue(maxsize=4)
        self._video = _VideoDecodeThread(video_path, self._q)
        self._video.start()
        self._video.request_seek(0.0)

        self._ring = _AudioRing()
        self._audio_thread = None
        self._stream = None
        self._audio_ok = False
        if self.has_audio:
            try:
                import sounddevice as sd
                self._stream = sd.OutputStream(
                    samplerate=AUDIO_RATE, channels=1, dtype="float32",
                    callback=lambda out, n, t, s: self._ring.pull_into(out))
                self._stream.start()
                self._audio_thread = _AudioDecodeThread(video_path, self._ring)
                self._audio_thread.start()
                self._audio_ok = True
            except Exception:
                self._audio_ok = False  # 无音频设备等情况回退单调时钟。

        self._timer = QTimer(self)
        self._timer.setInterval(15)
        self._timer.timeout.connect(self._tick)
        self._timer.start()
        self.seek(0.0)

    # 时钟。

    def _audio_master(self) -> bool:
        return (self._audio_ok and self._playing
                and self._rate == 1.0 and not self._muted)

    @property
    def muted(self) -> bool:
        return self._muted

    @property
    def rate(self) -> float:
        return self._rate

    @property
    def playing(self) -> bool:
        # 拖动中虽暂停时钟，若释放后继续播放，逻辑状态仍为播放。
        return self._scrub_resume if self._scrubbing else self._playing

    @property
    def scrubbing(self) -> bool:
        return self._scrubbing

    def position(self) -> float:
        if not self._playing:
            return self._pos
        if self._audio_master():
            # 音频 EOF 且缓冲耗尽后切换单调时钟，避免显示播放中却永久冻结。
            if getattr(self._audio_thread, "eof", False) \
                    and self._ring.buffered_seconds() <= 0.0:
                return self._pos + (_time.perf_counter() - self._wall_anchor) * self._rate
            return self._ring.position()
        return self._pos + (_time.perf_counter() - self._wall_anchor) * self._rate

    # 控制 API。

    def toggle(self) -> None:
        self.pause() if self.playing else self.play()

    def play(self) -> None:
        if self._scrubbing:
            # 拖动中的播放请求在释放后执行，避免时钟与鼠标争夺位置。
            self._scrub_resume = True
            self.stateChanged.emit(True)
            return
        if self._playing:
            return
        if self.duration and self._pos >= self.duration - 0.05:
            self.seek(0.0)
        self._playing = True
        self._prime = False  # 解除暂停时的 prime，避免饿死正常播放路径。
        self._anchor_clock(self._pos)
        self.stateChanged.emit(True)

    def pause(self) -> None:
        if self._scrubbing:
            self._scrub_resume = False
            self.stateChanged.emit(False)
            return
        if not self._playing:
            return
        self._halt()
        self.stateChanged.emit(False)

    def _halt(self) -> None:
        """仅暂停时钟和音频，是否发状态信号由调用方决定。"""
        self._pos = self.position()
        self._playing = False
        self._ring.active = False

    def seek(self, t: float) -> None:
        t = min(max(0.0, t), max(0.0, self.duration - 0.05))
        self._drain_queue()
        self._video.request_seek(t)
        if self._audio_thread:
            self._audio_thread.request_seek(t)
        if self._playing:
            self._prime = False
            self._anchor_clock(t)
        else:
            self._pos = t
            self._arm_prime(t)
        self.positionChanged.emit(t)

    def seek_relative(self, dt: float) -> None:
        self.seek(self.position() + dt)

    # 拖动预览。

    def begin_scrub(self) -> None:
        """开始拖动时暂停时钟和音频，不发 stateChanged，避免播放按钮闪烁。"""
        if self._scrubbing:
            return
        self._scrub_resume = self._playing
        if self._playing:
            self._halt()
        self._scrubbing = True
        self._scrub_target = self._pos
        self._scrub_served = None
        self._scrub_inflight = False

    def scrub_to(self, t: float) -> None:
        """拖动位置立即通知观察窗口，视频按解码器处理速度更新。"""
        if not self._scrubbing:
            self.begin_scrub()
        t = min(max(0.0, t), max(0.0, self.duration - 0.05))
        self._pos = t
        self._scrub_target = t
        self.positionChanged.emit(t)
        self._pump_scrub()

    def end_scrub(self) -> None:
        """释放后对最终位置正式 seek（含音频），按需恢复播放。"""
        if not self._scrubbing:
            return
        self._scrubbing = False
        self._scrub_inflight = False
        self._scrub_served = None
        resume, self._scrub_resume = self._scrub_resume, False
        self.seek(self._scrub_target)
        if resume:
            self.play()

    def _pump_scrub(self) -> None:
        """合并请求，始终至多一个未响应 seek；完成后请求最新目标，使预览跟随解码速度，避免每个鼠标事件都换世代而丢掉所有在途帧。"""
        if not self._scrubbing or self._scrub_inflight:
            return
        if self._scrub_served is not None \
                and abs(self._scrub_target - self._scrub_served) < 1e-6:
            return
        self._scrub_served = self._scrub_target
        self._scrub_inflight = True
        self._drain_queue()
        self._video.request_seek(self._scrub_target)
        self._arm_prime(self._scrub_target)

    def step_frame(self, direction: int = 1) -> None:
        self.pause()
        if direction > 0:
            self._arm_prime(self._pos + 0.4 / self.fps)
        else:
            self.seek(self._pos - 1.1 / self.fps)

    def set_rate(self, rate: float) -> None:
        pos = self.position()
        self._rate = rate
        if self._playing:
            self._anchor_clock(pos)
        self.rateChanged.emit(rate)

    def set_muted(self, muted: bool) -> None:
        pos = self.position()
        self._muted = muted
        if self._playing:
            self._anchor_clock(pos)
        self.mutedChanged.emit(muted)

    def shutdown(self) -> None:
        self._timer.stop()
        if self._stream is not None:
            try:
                self._stream.stop()
                self._stream.close()
            except Exception:
                pass
        self._video.stop_flag = True
        if self._audio_thread:
            self._audio_thread.stop_flag = True
        self._drain_queue()  # 释放等待 put 的解码线程。
        # 等待线程清理，避免解释器退出与 PyAV C 代码执行重叠。
        self._video.join(timeout=2.0)
        if self._audio_thread:
            self._audio_thread.join(timeout=2.0)

    # 内部实现。

    def _arm_prime(self, target: float) -> None:
        """暂停时请求一帧，设置截止时间，避免视频末尾无目标帧而永久等待。"""
        self._prime = True
        self._prime_target = target
        self._prime_deadline = _time.perf_counter() + 2.0

    def _anchor_clock(self, pos: float) -> None:
        self._pos = pos
        self._wall_anchor = _time.perf_counter()
        if self._audio_master():
            self._ring.reset(pos)
            if self._audio_thread:
                self._audio_thread.request_seek(pos)
            self._ring.active = True
        else:
            self._ring.active = False

    def _drain_queue(self) -> None:
        self._pending = None
        while True:
            try:
                self._q.get_nowait()
            except queue.Empty:
                return

    def _tick(self) -> None:
        if self._prime and not self._playing:
            # 丢弃目标前帧，仅显示满足目标的第一帧。
            while True:
                try:
                    gen, pts, img = self._q.get_nowait()
                except queue.Empty:
                    break
                if gen != self._video.gen:
                    continue
                if pts < self._prime_target - 0.6 / self.fps:
                    continue
                self._prime = False
                self.frameReady.emit(img, pts)
                if self._scrubbing:
                    # 拖动时位置由鼠标决定，不用解码 PTS 回写导致光标后跳；只更新图像并请求下一目标。
                    self._scrub_inflight = False
                    self._pump_scrub()
                else:
                    self._pos = pts
                    self.positionChanged.emit(pts)
                return
            if _time.perf_counter() > self._prime_deadline:
                self._prime = False  # 视频末尾等情况没有满足目标的帧。
                if self._scrubbing:
                    self._scrub_inflight = False
                    self._pump_scrub()
            return

        if not self._playing:
            return

        pos = self.position()
        latest = None
        while True:
            # 先处理 _pending，未来帧未到时间时不继续出队。
            if self._pending is not None:
                gen, pts, img = self._pending
                if gen != self._video.gen:
                    self._pending = None
                    continue
                if pts <= pos + 0.006:
                    latest = (pts, img)  # 已过时帧仅保留最新一张。
                    self._pending = None
                    continue
                break
            try:
                self._pending = self._q.get_nowait()
            except queue.Empty:
                break
        if latest is not None:
            self.frameReady.emit(latest[1], latest[0])
        self.positionChanged.emit(min(pos, self.duration))
        if self.duration and pos >= self.duration:
            self.pause()
