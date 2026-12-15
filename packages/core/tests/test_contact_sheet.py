import json
from pathlib import Path

from PIL import Image
import pytest

from analysis_video import budget, cli, contact_sheet


def make_frames(folder, count=6):
    (folder / "frames").mkdir()
    records = []
    for index in range(count):
        image = f"frames/scene_{index:03d}_t{index:04}.00.jpg"
        Image.new("RGB", (160, 90), "red").save(folder / image)
        records.append(dict(screen=index // 3, time=index, image=image))
    (folder / "frames.json").write_text(json.dumps({"records": records[::-1]}))


def test_layout_and_cache(tmp_path):
    make_frames(tmp_path)
    first, = contact_sheet.generate(tmp_path)["sheets"]
    assert (first["cols"], first["rows"], first["start"], first["end"]) == (2, 3, 0, 5)
    assert first["tokens_est"] == budget.image_tokens(first["width"], first["height"])
    assert not first["reused"]
    assert contact_sheet.generate(tmp_path)["sheets"][0]["reused"]
    Path(first["path"]).write_bytes(b"broken")
    assert not contact_sheet.generate(tmp_path)["sheets"][0]["reused"]
    assert not contact_sheet.generate(tmp_path, quality=72)["sheets"][0]["reused"]
    original = next((tmp_path / "frames").glob("*.jpg"))
    Image.new("RGB", (160, 90), "green").save(original)
    assert not contact_sheet.generate(tmp_path)["sheets"][0]["reused"]


def test_skip_rejected_and_unlisted_frames(tmp_path):
    make_frames(tmp_path, 2)
    manifest = tmp_path / "frames.json"
    data = json.loads(manifest.read_text())
    data["records"][0].update(status="rejected", image="rejected/unused.jpg")
    manifest.write_text(json.dumps(data))
    assert contact_sheet.generate(tmp_path)["frames"] == 1


def test_cli_pagination(tmp_path, capsys):
    make_frames(tmp_path)
    assert cli.main(["contact-sheet", str(tmp_path), "--max-edge", "410", "--min-cell-w", "380"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["frames"] == 6
    assert [page["start"] for page in result["sheets"]] == list(range(6))
    assert all(page["effective_cell_width"] >= 380 for page in result["sheets"])


def test_screen_export(tmp_path):
    make_frames(tmp_path)
    output = tmp_path / "overview.png"
    sheets = contact_sheet.generate(tmp_path, per_scene=True, output=output)["sheets"]
    assert [(page["screen"], page["frames"]) for page in sheets] == [(0, 3), (1, 3)]
    assert [Path(page["path"]).name for page in sheets] == ["overview_001.png", "overview_002.png"]
    with pytest.raises(ValueError):
        contact_sheet.generate(tmp_path, per_scene=True, output=output)


def test_read_copy_and_fallback(tmp_path):
    make_frames(tmp_path, 1)
    source = next((tmp_path / "frames").glob("*.jpg"))
    cached = tmp_path / "cache/read" / source.name
    cached.parent.mkdir(parents=True)
    Image.new("RGB", (80, 45), "blue").save(cached)
    def pixel():
        sheet, = contact_sheet.generate(tmp_path)["sheets"]
        with Image.open(sheet["path"]) as image:
            return image.getpixel((40, 40))
    assert pixel()[2] > 240
    cached.write_bytes(b"invalid")
    assert pixel()[0] > 240


@pytest.mark.parametrize("kwargs", [{"cols": 0}, {"min_cell_w": 390}, {"max_edge": 20}, {"quality": 101}])
def test_invalid_parameters(tmp_path, kwargs):
    make_frames(tmp_path, 1)
    with pytest.raises(ValueError):
        contact_sheet.generate(tmp_path, **kwargs)
