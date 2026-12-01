from contextlib import nullcontext
from fractions import Fraction
from types import SimpleNamespace

import av
import numpy as np
import pytest

from analysis_video import report_media as media


def test_real_video_metadata_without_decoding_or_modifying_source(tmp_path, monkeypatch):
    video = tmp_path / "示例.mp4"
    with av.open(str(video), "w") as container:
        stream = container.add_stream("mpeg4", rate=Fraction(30000, 1001))
        stream.width, stream.height = 64, 32
        stream.pix_fmt = "yuv420p"
        for _ in range(3):
            frame = av.VideoFrame.from_ndarray(np.zeros((32, 64, 3), dtype=np.uint8), format="rgb24")
            for packet in stream.encode(frame):
                container.mux(packet)
        for packet in stream.encode():
            container.mux(packet)
    before = video.read_bytes()
    real_open = av.open

    class HeaderOnly:
        def __init__(self, *args, **kwargs):
            self.container = real_open(*args, **kwargs)

        def __enter__(self):
            return SimpleNamespace(format=self.container.format, duration=self.container.duration,
                                   metadata=self.container.metadata,
                                   streams=self.container.streams)

        def __exit__(self, *args):
            self.container.close()

    monkeypatch.setattr(media.av, "open", HeaderOnly)
    result = media.load({"file": str(video), "fps": 1})
    assert result["filename"] == "示例.mp4"
    assert (result["width"], result["height"]) == (64, 32)
    assert result["fps"] == pytest.approx(30000 / 1001)
    assert result["duration"] > 0
    assert result["videoCodec"] == "mpeg4"
    assert result["size"] == len(before)
    assert "mp4" in result["format"]
    assert "audio" not in result
    assert video.read_bytes() == before


@pytest.mark.parametrize("bad", [None, 0, -1, True, "30", float("nan"), float("inf")])
def test_missing_or_invalid_values_are_omitted(bad):
    assert media.load({k: bad for k in ("duration", "fps", "width", "height")}) == {}


def test_missing_and_unreadable_video_keep_recorded_values(tmp_path):
    video = tmp_path / "missing.mp4"
    source = {"file": str(video), "duration": 42, "fps": 25}
    expected = {"filename": "missing.mp4", "duration": 42, "fps": 25}
    assert media.load(source) == expected
    video.write_bytes(b"invalid media")
    assert media.load(source) == {**expected, "size": 13}


def test_optional_fields_and_multiple_audio_tracks(tmp_path, monkeypatch):
    video = tmp_path / "audio.mkv"
    video.write_bytes(b"test")
    tracks = [SimpleNamespace(codec_context=SimpleNamespace(name="aac", sample_rate=48000, channels=2)),
              SimpleNamespace(codec_context=SimpleNamespace(name="opus", sample_rate=0, channels=1))]
    video_stream = SimpleNamespace(metadata={"creation_time": "2024-03-02T01:02:03Z"},
                                   codec_context=SimpleNamespace(name="h264", width=1920, height=1080),
                                   average_rate=None)
    container = SimpleNamespace(format=SimpleNamespace(name="matroska"), duration=None, metadata={},
                                streams=SimpleNamespace(video=[video_stream], audio=tracks))
    monkeypatch.setattr(media.av, "open", lambda *a, **kw: nullcontext(container))
    result = media.load({"file": str(video)})
    assert result["audio"] == [{"codec": "aac", "sampleRate": 48000, "channels": 2},
                               {"codec": "opus", "channels": 1}]
    assert result["createdAt"] == "2024-03-02T01:02:03Z"
    assert (result["width"], result["height"], result["videoCodec"]) == (1920, 1080, "h264")
    assert not {"fps", "duration"} & result.keys()


def test_container_creation_time_wins_and_saved_value_is_fallback(tmp_path, monkeypatch):
    video = tmp_path / "video.mp4"
    video.write_bytes(b"test")
    container = SimpleNamespace(format=SimpleNamespace(name="mp4"), duration=None,
        metadata={"CREATION_TIME": "2025-06-07T08:09:10Z"},
        streams=SimpleNamespace(video=[], audio=[]))
    monkeypatch.setattr(media.av, "open", lambda *a, **kw: nullcontext(container))
    result = media.load({"file": str(video), "creation_time": "2020-01-01"})
    assert result["createdAt"] == "2025-06-07T08:09:10Z"
