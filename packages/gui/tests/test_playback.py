"""播放引擎回归，防止已确认问题重现。"""
import numpy as np

from analysis_video_gui.playback import PlayerEngine, _AudioRing


def test_ring_discards_stale_generation():
    """reset 后旧世代 push 必须丢弃，避免 seek 后混入旧音频。"""
    ring = _AudioRing()
    gen = ring.reset(10.0)
    ring.push(gen, np.ones(480, dtype=np.float32))
    assert ring.buffered_seconds() > 0

    ring.reset(20.0)  # GUI 重设时钟锚点导致 reset。
    ring.push(gen, np.ones(4800, dtype=np.float32))  # 旧世代解码结果。
    assert ring.buffered_seconds() == 0.0


def test_playback_advances_and_steps(video_av, pump):
    engine = PlayerEngine(video_av, duration=8.0)
    try:
        frames = []
        engine.frameReady.connect(lambda img, pts: frames.append(pts))

        engine.play()
        pump(2.0)
        engine.pause()
        assert len(frames) > 10, "播放时应持续输出帧"
        assert engine.position() > 1.0

        engine.seek(4.0)
        pump(1.0)
        before = engine.position()
        for _ in range(3):
            engine.step_frame(1)
            pump(0.4)
        # 10fps 视频三帧约为 0.3 秒。
        assert 0.2 < engine.position() - before < 0.45
    finally:
        engine.shutdown()


def test_prime_does_not_starve_playback(video_av, pump):
    """视频末尾 prime 无法满足时，后续播放仍能恢复。"""
    engine = PlayerEngine(video_av, duration=8.0)
    try:
        engine.seek(7.96)   # 可能不存在目标之后帧的位置。
        pump(0.6)
        frames = []
        engine.frameReady.connect(lambda img, pts: frames.append(pts))
        engine.seek(2.0)
        pump(0.4)
        engine.play()
        pump(2.0)
        assert len(frames) > 10, "残留 prime 不能阻断播放"
        assert engine.position() > 3.0
    finally:
        engine.shutdown()


def test_audio_eof_does_not_stall_clock(video_short_audio, pump):
    """音频短于视频时，音频 EOF 后时钟继续至视频结束。"""
    engine = PlayerEngine(video_short_audio, duration=8.0)
    try:
        engine.seek(3.0)
        pump(0.6)
        engine.play()
        pump(6.5)
        assert engine.position() > 7.5, "音频 EOF 后应切换单调时钟"
        assert not engine.playing, "到达末尾应自动停止"
    finally:
        engine.shutdown()


def test_scrub_previews_during_drag(video_av, pump):
    """拖动释放前画面就须跟随。"""
    engine = PlayerEngine(video_av, duration=8.0)
    try:
        pump(0.5)
        frames, positions = [], []
        engine.frameReady.connect(lambda img, pts: frames.append(pts))
        engine.positionChanged.connect(positions.append)

        engine.begin_scrub()
        for i in range(1, 13):
            engine.scrub_to(7.5 * i / 12)
            pump(0.08)
        assert len(positions) >= 12, "位置应跟随拖动"
        assert len(frames) >= 3, "拖动中须更新画面"
        assert frames == sorted(frames), "画面应沿拖动方向变化"

        engine.end_scrub()
        pump(0.6)
        assert abs(engine.position() - 7.5) < 0.3
        assert not engine.playing, "暂停开始的拖动应以暂停结束"
    finally:
        engine.shutdown()


def test_fast_scrub_does_not_stall(video_av, pump):
    """验证请求合并，避免每次拖动都换世代而始终无帧输出。"""
    engine = PlayerEngine(video_av, duration=8.0)
    try:
        pump(0.5)
        frames = []
        engine.frameReady.connect(lambda img, pts: frames.append(pts))
        engine.begin_scrub()
        for i in range(200):        # 不处理事件队列，快速连续发出拖动请求。
            engine.scrub_to(7.5 * (i % 60) / 60)
        pump(1.2)
        assert frames, "请求拥塞时仍须显示最新目标帧"
        engine.end_scrub()
        pump(0.5)
    finally:
        engine.shutdown()


def test_scrub_resumes_playback(video_av, pump):
    """播放中拖动暂停音频和时钟，释放后从最终位置继续。"""
    engine = PlayerEngine(video_av, duration=8.0)
    try:
        engine.seek(1.0)
        pump(0.5)
        engine.play()
        pump(0.6)

        engine.begin_scrub()
        engine.scrub_to(5.0)
        pump(0.3)
        assert not engine._playing, "拖动中时钟应暂停"
        assert not engine._ring.active, "拖动中不输出音频"
        assert engine.playing, "保持逻辑播放状态"

        engine.end_scrub()
        pump(0.8)
        assert engine._playing and engine.position() > 5.0
    finally:
        engine.shutdown()


def test_shutdown_joins_threads(video_av, pump):
    engine = PlayerEngine(video_av, duration=8.0)
    engine.play()
    pump(0.5)
    engine.shutdown()
    assert not engine._video.is_alive()
    assert engine._audio_thread is None or not engine._audio_thread.is_alive()
