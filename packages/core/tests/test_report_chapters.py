from fractions import Fraction
import json
from pathlib import Path

import av
import numpy as np
import pytest

from analysis_video import report_chapters as chapters


def chaptered_video(path: Path):
    with av.open(str(path), "w") as container:
        stream = container.add_stream("mpeg4", rate=2)
        stream.width = stream.height = 32
        stream.pix_fmt = "yuv420p"
        container.set_chapters([
            {"id": 0, "start": 0, "end": 1000, "time_base": Fraction(1, 1000),
             "metadata": {"title": "开场"}},
            {"id": 1, "start": 1000, "end": 4000, "time_base": Fraction(1, 1000),
             "metadata": {"title": "第二章 <内容>"}},
        ])
        for _ in range(8):
            frame = av.VideoFrame.from_ndarray(np.zeros((32, 32, 3), dtype=np.uint8), format="rgb24")
            for packet in stream.encode(frame):
                container.mux(packet)
        for packet in stream.encode():
            container.mux(packet)


@pytest.mark.parametrize("extension", ["mp4", "mkv"])
def test_embedded_chapters_take_priority_and_keep_source_time(tmp_path, extension):
    video = tmp_path / f"test.{extension}"
    chaptered_video(video)
    before = video.read_bytes()
    unit = tmp_path
    unit.mkdir(parents=True, exist_ok=True)
    (tmp_path / "chapters.json").write_text(json.dumps({"version": 1, "duration": 4,
        "chapters": [{"start": 0, "end": 4, "title": "不能覆盖内嵌标题"}]}), encoding="utf-8")
    rows, source, warnings = chapters.load(unit, video, 4, [0.5, 3])
    assert source == "embedded" and warnings == []
    assert [(c["start"], c["end"], c["title"]) for c in rows] == [
        (0.5, 1, "开场"), (1, 3, "第二章 <内容>")]
    assert video.read_bytes() == before


def test_sidecar_can_work_without_original_video(tmp_path):
    unit = tmp_path
    unit.mkdir(parents=True, exist_ok=True)
    (tmp_path / "chapters.json").write_text(json.dumps({"version": 1, "duration": 4,
        "chapters": [{"start": 0, "end": 2, "title": "开始"},
                     {"start": 2, "end": 4, "title": "结束"}]}), encoding="utf-8")
    rows, source, warnings = chapters.load(unit, tmp_path / "missing.mp4", 4, [2, 4])
    assert source == "sidecar" and warnings == []
    assert rows == [{"start": 2, "end": 4, "title": "结束", "index": 0}]


def test_absent_chapters_are_not_an_error(tmp_path):
    assert chapters.load(tmp_path, tmp_path / "missing.mp4", 4, [0, 4]) == ([], None, [])


@pytest.mark.parametrize("bad", ["json", "duration", "overlap", "nan", "bool", "title"])
def test_invalid_chapter_file_falls_back_to_scenes(tmp_path, bad):
    data = {"version": 1, "duration": 4, "chapters": [
        {"start": 0, "end": 2, "title": "第一章"}, {"start": 2, "end": 4, "title": "第二章"}]}
    if bad == "duration":
        data["duration"] = 100
    elif bad == "overlap":
        data["chapters"][1]["start"] = 1
    elif bad == "nan":
        data["chapters"][0]["end"] = float("nan")
    elif bad == "bool":
        data["chapters"][0]["start"] = False
    elif bad == "title":
        data["chapters"][0]["title"] = ["非文本"]
    (tmp_path / "chapters.json").write_text("{" if bad == "json" else json.dumps(data), encoding="utf-8")
    rows, source, warnings = chapters.load(tmp_path, tmp_path / "missing.mp4", 4, [0, 4])
    assert rows == [] and source is None and len(warnings) == 1
