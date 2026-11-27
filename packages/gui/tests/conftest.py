"""GUI 共用测试：离屏 Qt 与动态生成媒体，不依赖仅用户本地存在的 testdata。"""
import os
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pathlib import Path

import av
import numpy as np
import pytest
from PySide6.QtWidgets import QApplication


@pytest.fixture(scope="session", autouse=True)
def _isolated_settings(tmp_path_factory):
    """将 QSettings 隔离到临时目录。测试使用 IniFormat 并设置路径，避免 macOS NativeFormat 忽略重定向而写入真实用户配置；在首个设置对象创建前生效。"""
    from PySide6.QtCore import QSettings

    QSettings.setDefaultFormat(QSettings.Format.IniFormat)
    QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope,
                      str(tmp_path_factory.mktemp("qsettings")))
    yield


@pytest.fixture(scope="session")
def qapp():
    app = QApplication.instance() or QApplication([])
    yield app


@pytest.fixture(autouse=True)
def _default_language():
    """每个测试恢复默认语言，避免全局状态污染后续断言。"""
    from analysis_video_gui import i18n

    i18n.set_language(i18n.DEFAULT)
    yield
    i18n.set_language(i18n.DEFAULT)


@pytest.fixture
def pump(qapp):
    def _pump(seconds: float) -> None:
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            qapp.processEvents()
            time.sleep(0.004)
    return _pump


def _slide_frame(i: int, fps: int) -> "av.VideoFrame":
    """合成幻灯片视频：亮背景上的暗块每两秒改变布局，保证检测可触发且有足够内容。"""
    slide = i // (fps * 2)
    arr = np.full((180, 320, 3), 235, dtype=np.uint8)
    # 每页改变方块位置和数量，产生明显画面变化。
    for k in range(slide + 1):
        y = 20 + (k * 45) % 130
        x = 20 + (slide * 60 + k * 40) % 220
        arr[y:y + 35, x:x + 80] = 40 + 30 * k
    frame = av.VideoFrame.from_ndarray(arr, format="rgb24")
    frame.pts = i
    return frame


def _write_video(path: Path, seconds: float, audio_seconds: float | None,
                 fps: int = 10) -> None:
    out = av.open(str(path), "w")
    # 首次 mux 写入头部前声明全部流。
    vs = out.add_stream("libx264", rate=fps)
    vs.width, vs.height, vs.pix_fmt = 320, 180, "yuv420p"
    a = None
    if audio_seconds:
        a = out.add_stream("aac", rate=48000)
        a.layout = "mono"

    for i in range(int(seconds * fps)):
        for p in vs.encode(_slide_frame(i, fps)):
            out.mux(p)

    if a is not None:
        # 音轨必须静音：播放测试使用真实设备，但时钟只计样本数，与振幅无关。不可加入正弦提示音干扰用户。
        pcm = np.zeros(int(audio_seconds * 48000), dtype=np.float32)
        resampler = av.AudioResampler(format="fltp", layout="mono", rate=48000)
        af = av.AudioFrame.from_ndarray(pcm.reshape(1, -1), format="flt", layout="mono")
        af.sample_rate = 48000
        for rf in resampler.resample(af):
            for p in a.encode(rf):
                out.mux(p)
        for p in a.encode(None):
            out.mux(p)

    for p in vs.encode(None):
        out.mux(p)
    out.close()


@pytest.fixture
def video_av(tmp_path) -> Path:
    """八秒视频与八秒音频。"""
    p = tmp_path / "av.mkv"
    _write_video(p, 8.0, 8.0)
    return p


@pytest.fixture
def video_short_audio(tmp_path) -> Path:
    """八秒视频、四秒音频，用于验证音频结束后的时钟。"""
    p = tmp_path / "short_audio.mkv"
    _write_video(p, 8.0, 4.0)
    return p


@pytest.fixture
def analyzed(video_av, tmp_path) -> tuple[Path, Path]:
    """实际运行 CLI 生成 GUI 所需分析产物。显式使用 tiny，避免默认 small 导致额外下载；此测试关心产物结构，不测试识别质量。"""
    from analysis_video import cli

    out_dir = tmp_path / "out.analysis"
    assert cli.main(["split", str(video_av), "--out", str(out_dir)]) == 0
    assert cli.main(["transcribe", str(video_av), "--out", str(out_dir),
                     "--model", "tiny"]) == 0
    assert cli.main(["frames", str(video_av), "--out", str(out_dir)]) == 0
    return video_av, out_dir
