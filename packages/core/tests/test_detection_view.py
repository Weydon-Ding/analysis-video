import json

import av
import numpy as np
from PIL import Image
import pytest

from analysis_video import cli, frames, report, report_curves
from analysis_video.detect import overlay, signals
from analysis_video.detect.view import DetectionView, MASK_INPUT_NAME, MASK_NAME, RasterMask, SIGNAL_SHAPE, parse_rect


def test_mask_is_roi_minus_union_and_preview_matches(tmp_path):
    view = DetectionView((0.25, 0, 1, 0.75), ((0, 0, 0.5, 0.5), (0.25, 0.25, 0.75, 0.5)))
    expected = np.zeros(SIGNAL_SHAPE, dtype=bool)
    expected[:27, 16:] = True
    expected[:18, :32] = False
    expected[9:18, :48] = False
    np.testing.assert_array_equal(view.mask(SIGNAL_SHAPE), expected)
    path = tmp_path / MASK_NAME
    view.render(path)
    with Image.open(path) as preview:
        np.testing.assert_array_equal(np.asarray(preview)[::8, ::8], expected * 255)


@pytest.mark.parametrize("value", ["0,0,0,1", "0,0,1", "0,0,1,2", "0,0,nan,1", "0,0,1,inf"])
def test_bad_rectangle(value):
    with pytest.raises(ValueError):
        parse_rect(value)


def test_signal_ratios_use_only_valid_pixels(monkeypatch, tmp_path):
    view = DetectionView(exclude=((0.5, 0, 1, 1),))
    first = np.zeros(SIGNAL_SHAPE, dtype=np.float32)
    excluded_change = first.copy()
    excluded_change[:, 32:] = 255
    included_change = excluded_change.copy()
    included_change[:, :16] = 255
    monkeypatch.setattr(signals.media, "get_fps", lambda path: 1.0)
    monkeypatch.setattr(signals.media, "decode_gray_frames", lambda path, **kwargs:
                        iter(enumerate((first, excluded_change, included_change))))
    result = signals.measure(tmp_path / "clip.mkv", (0, 1), view=view,
                             anchor_threshold=0.02, rate_threshold=0.01, cut_area_threshold=0.02)
    for name in ("anchor_series", "rate_series", "area_series"):
        np.testing.assert_array_equal(result[name], [0, 0, 0.5])
    assert view.similarity(first, excluded_change) == 1.0
    assert view.similarity(first, included_change) < 0.93


def _write_clip(path):
    with av.open(str(path), "w") as container:
        stream = container.add_stream("ffv1", rate=10)
        stream.width, stream.height, stream.pix_fmt = 128, 72, "gray"
        for index in range(60):
            pixels = np.full((72, 128), 95, dtype=np.uint8)
            left = 36 if index < 40 else 4
            pixels[8:60, left:left + 16] = 240
            pixels[:, 64:] = 25 if index < 20 else 230
            container.mux(stream.encode(av.VideoFrame.from_ndarray(pixels, format="gray")))
        container.mux(stream.encode(None))


def test_cli_preview_cache_and_original_frames(tmp_path, monkeypatch, capsys):
    video = tmp_path / "clip.mkv"
    analysis = tmp_path / "analysis"
    _write_clip(video)
    measured = []
    original = signals.measure

    def measure(*args, **kwargs):
        measured.append(kwargs.get("view"))
        return original(*args, **kwargs)

    monkeypatch.setattr(signals, "measure", measure)
    adaptive_calls = []
    monkeypatch.setattr(frames, "_cached_adaptive", lambda *args: adaptive_calls.append(args) or [])

    def run(command, *options, expected=0):
        flags = ("--no-write-back",) if command == "analyze" else ()
        assert cli.main([command, str(video), "--out", str(analysis), *flags, *options]) == expected
        return json.loads(capsys.readouterr().out)

    hole = "0.5,0,1,1"
    outside_roi = "0.95,0.95,1,1"
    roi = ("--roi", "0,0,1,0.9")
    options = (*roi, "--exclude", hole, "--exclude", outside_roi)
    result = run("analyze", *options)
    assert result["stages"][-1]["detection_mask"] == str(analysis / MASK_NAME)
    assert len(measured) == 1 and not adaptive_calls
    detail_path = analysis / "frames.json"
    first_detail = detail_path.read_bytes()
    details = json.loads(first_detail)
    assert [event["time"] for event in details["events"]] == [4.0]
    accepted = [record for record in details["records"] if record["status"] == "accepted"]
    assert len(accepted) == 2
    with Image.open(analysis / accepted[-1]["image"]) as screenshot:
        assert screenshot.size == (128, 72)
        assert screenshot.getpixel((100, 50))[0] > 200
    with Image.open(analysis / MASK_NAME) as preview:
        np.testing.assert_array_equal(np.asarray(preview)[::8, ::8] > 0, measured[0].mask(SIGNAL_SHAPE))
    assert report.build_data(analysis)["detectionMask"].startswith("data:image/png;base64,")
    assert report_curves.load(analysis, [0, 6])[0] is not None

    for invalid in [("--exclude", "0,0,1,1"), (*options, "--video-type", "dynamic_person"),
                    (*options, *roi)]:
        assert run("frames", *invalid, expected=2)["error"]["kind"] == "invalid-detection-view"
        assert detail_path.read_bytes() == first_detail
        assert (analysis / accepted[-1]["image"]).is_file()

    original_mask = (analysis / MASK_NAME).read_bytes()
    run("frames", *roi, "--exclude", outside_roi, "--exclude", hole, "--exclude", hole,
        "--anchor-threshold", "0.03")
    assert len(measured) == 1
    assert (analysis / MASK_NAME).read_bytes() == original_mask

    run("frames", *roi, "--exclude", "0.75,0,1,1")
    assert len(measured) == 2 and not adaptive_calls
    assert (analysis / MASK_NAME).read_bytes() != original_mask
    current_detail = detail_path.read_bytes()
    detail_path.write_bytes(first_detail)
    curves, warnings = report_curves.load(analysis, [0, 6])
    assert curves is None and "检测区域不一致" in warnings[0]
    detail_path.write_bytes(current_detail)

    run("frames")
    assert len(measured) == 3 and measured[-1] is None and len(adaptive_calls) == 1
    assert not (analysis / MASK_NAME).exists()
    assert report.build_data(analysis)["detectionMask"] is None


def test_gray_weights_change_metrics_and_preview(monkeypatch, tmp_path):
    grayscale = np.full(SIGNAL_SHAPE, 255, dtype=np.uint8)
    grayscale[:, 32:48] = 128
    grayscale[:, 48:] = 0
    path = tmp_path / "mask.bmp"
    Image.fromarray(grayscale).save(path)
    view = DetectionView(raster=RasterMask.read(path))
    first = np.zeros(SIGNAL_SHAPE, dtype=np.float32)
    second = first.copy()
    second[:, 32:] = 255
    monkeypatch.setattr(signals.media, "get_fps", lambda path: 1.0)
    monkeypatch.setattr(signals.media, "decode_gray_frames",
                        lambda path, **kwargs: iter(enumerate((first, second))))
    result = signals.measure(tmp_path / "clip.mkv", (0, 1), view=view,
                             anchor_threshold=0.02, rate_threshold=0.01, cut_area_threshold=0.02)
    expected = 128 / (2 * 255 + 128)
    for name in ("anchor_series", "rate_series", "area_series"):
        assert result[name][1] == pytest.approx(expected)
    valid = view.mask(SIGNAL_SHAPE)
    weights = view.weights(SIGNAL_SHAPE)[valid]
    assert overlay.content_area(second[valid], weights=weights) == pytest.approx(expected)
    assert frames._dedup_difference(first[valid, None], second[valid, None], weights) == pytest.approx(100 * expected)
    changed_only_in_black = first.copy()
    changed_only_in_black[:, 48:] = 255
    assert view.similarity(first, changed_only_in_black) == pytest.approx(1)
    preview = tmp_path / MASK_NAME
    view.render(preview)
    with Image.open(preview) as image:
        np.testing.assert_array_equal(np.asarray(image)[::8, ::8], grayscale)


def test_file_mask_cli_cache_and_snapshot(tmp_path, monkeypatch, capsys):
    video = tmp_path / "clip.mkv"
    analysis = tmp_path / "analysis"
    path = tmp_path / "mask.png"
    _write_clip(video)
    grayscale = np.full(SIGNAL_SHAPE, 255, dtype=np.uint8)
    grayscale[:, 32:] = 0
    Image.fromarray(grayscale).save(path)
    measures = []
    original = signals.measure

    def measure(*args, **kwargs):
        measures.append(kwargs["view"].config)
        return original(*args, **kwargs)

    def run(command, *options, expected=0):
        flags = ("--no-write-back",) if command == "analyze" else ()
        assert cli.main([command, str(video), "--out", str(analysis), *flags, *map(str, options)]) == expected
        return json.loads(capsys.readouterr().out)

    monkeypatch.setattr(signals, "measure", measure)
    run("analyze", "--mask", path)
    snapshot = analysis / MASK_INPUT_NAME
    details = analysis / "frames.json"
    assert snapshot.exists()
    initial = details.read_bytes()
    assert [event["time"] for event in json.loads(initial)["events"]] == [4.0]
    run("frames", "--mask", path, "--anchor-threshold", "0.03")
    assert len(measures) == 1
    unchanged = details.read_bytes()

    transparent = tmp_path / "transparent.png"
    Image.new("RGBA", (64, 36), (255, 255, 255, 128)).save(transparent)
    bad_aspect = tmp_path / "square.bmp"
    Image.new("L", (48, 48), 255).save(bad_aspect)
    empty = tmp_path / "empty.png"
    Image.new("L", (64, 36), 0).save(empty)
    for flags in [("--mask", transparent), ("--mask", bad_aspect), ("--mask", empty),
                  ("--mask", path, "--exclude", "0,0,0.1,0.1")]:
        assert run("frames", *flags, expected=2)["error"]["kind"] == "invalid-detection-view"
        assert details.read_bytes() == unchanged

    grayscale[:, 32:] = 128
    Image.fromarray(grayscale).save(path)
    run("frames", "--mask", path)
    assert len(measures) == 2 and measures[0] != measures[1]
    path.unlink()
    run("frame", "--at", "1", "--reason", "snapshot reproduction")
    Image.new("L", (64, 36), 255).save(snapshot)
    assert run("frame", "--at", "1.5", "--reason", "checksum", expected=2)["error"]["kind"] == "invalid-detection-view"
    run("frames", "--roi", "0,0,0.5,1")
    assert not snapshot.exists()
