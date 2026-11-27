"""重算 frames 必须保留 requested 图片及理由，同时完整替换检测产物，避免混入旧阈值结果。"""
import json
from pathlib import Path

from analysis_video import budget, manifest, runs
from analysis_video.cli import _merge_requested, _recompute_request


def _unit_with_leftovers(tmp_path):
    unit = tmp_path / "runs" / "full"
    (unit / "frames").mkdir(parents=True)
    (unit / "frames" / "scene_000.jpg").write_bytes(b"old")
    # 读取副本与检测原图成对重建，不能混入旧副本。
    (unit / budget.READ_DIRNAME).mkdir()
    (unit / budget.READ_DIRNAME / "scene_000.jpg").write_bytes(b"old-copy")
    (unit / "metadata.json").write_text("{}", encoding="utf-8")
    req = unit / runs.REQUESTED
    req.mkdir()
    (req / "req_0042.10.jpg").write_bytes(b"ordered")
    (req / "requests.json").write_text("[]", encoding="utf-8")
    return unit


def test_reset_keeps_orders_and_drops_verdicts(tmp_path):
    unit = _unit_with_leftovers(tmp_path)
    runs.reset_unit(unit)

    assert (unit / runs.REQUESTED / "req_0042.10.jpg").read_bytes() == b"ordered"
    assert (unit / runs.REQUESTED / "requests.json").exists()
    assert not (unit / "frames").exists(), "不能残留旧判定"
    assert not (unit / budget.READ_DIRNAME).exists(), "读取副本也属于检测产物"
    assert not (unit / "metadata.json").exists()


def test_reset_on_a_missing_unit_just_creates_it(tmp_path):
    unit = tmp_path / "runs" / "full"
    runs.reset_unit(unit)
    assert unit.is_dir() and not any(unit.iterdir())


def test_interrupted_reset_is_recovered_on_the_next_run(tmp_path):
    """中断后，下次运行须恢复旁置暂存，不能吞掉用户请求历史。"""
    unit = tmp_path / "runs" / "full"
    unit.mkdir(parents=True)
    stash = unit.parent / f".{unit.name}.{runs.REQUESTED}"
    stash.mkdir()
    (stash / "requests.json").write_text("[1]", encoding="utf-8")

    runs.reset_unit(unit)

    assert (unit / runs.REQUESTED / "requests.json").read_text(encoding="utf-8") == "[1]"
    assert not stash.exists()


def test_stash_directory_is_not_mistaken_for_a_run(tmp_path):
    """暂存目录不能被索引当成分析单位。"""
    unit = _unit_with_leftovers(tmp_path)
    (unit.parent / f".{unit.name}.{runs.REQUESTED}").mkdir()
    got = runs.merge_index(tmp_path, [{"name": "full", "range": None}])
    assert [e["name"] for e in got] == ["full"]


def _metadata(frames, segments):
    return {"source": {"duration": 100.0}, "frames": frames,
            "transcript": {"segments": segments}}


def test_surviving_ledger_is_recomputed_against_the_new_frames(tmp_path):
    """保留的请求账本须按新画面集合重新计算区间与对白。"""
    unit = tmp_path / "runs" / "full"
    (unit / runs.REQUESTED).mkdir(parents=True)
    old = [{"at": 42.0, "time": 42.1, "reason": "\uce60\ud310 \uc644\uc131",
            "image": "requested/req_0042.10.jpg",
            "interval": [40.0, 45.0], "dialogue": [], "said_at": ""}]
    (unit / runs.REQUESTED / "requests.json").write_text(
        json.dumps(old, ensure_ascii=False), encoding="utf-8")

    segments = [{"start": 41.0, "end": 43.0, "text": "\uc774 \ud56d\uc744 \uc815\ub9ac\ud558\uba74"}]
    metadata = _metadata(
        [{"time": 30.0, "image": "frames/a.jpg", "interval": [30.0, 60.0],
          "dialogue": segments}], segments)
    _merge_requested(unit, metadata)

    entry = metadata["requested"][0]
    assert entry["interval"] == [30.0, 60.0], "应跟随新帧区间"
    assert entry["dialogue"] == segments
    assert entry["said_at"] == "\uc774 \ud56d\uc744 \uc815\ub9ac\ud558\uba74", "保留请求时刻对应的对白"
    # 账本文件也要更新，避免下次重算读到旧数据。
    saved = json.loads((unit / runs.REQUESTED / "requests.json").read_text(encoding="utf-8"))
    assert saved[0]["interval"] == [30.0, 60.0]


def test_request_between_screens_attaches_to_the_nearest_frame():
    """位于画面过渡区间的请求也必须分配有效区间。"""
    segments = [{"start": 9.0, "end": 11.0, "text": "\ub2e4\uc74c \uc7a5"}]
    metadata = _metadata(
        [{"time": 0.0, "image": "frames/a.jpg", "interval": [0.0, 9.9],
          "dialogue": segments},
         {"time": 20.0, "image": "frames/b.jpg", "interval": [20.0, 40.0],
          "dialogue": []}], segments)
    entry = {"at": 10.0, "time": 10.0, "reason": "\uc804\ud658 \uc9c1\ud6c4"}
    _recompute_request(entry, metadata)
    assert entry["interval"] == [0.0, 9.9], "应附到最近画面"


def test_metadata_always_carries_the_requested_key():
    """无请求时 requested 键也应存在，消费者可直接读取。"""
    # 无帧时没有读取副本，images 应为 count 和 tokens 均为 0 的空摘要。
    build = {"records": [], "duration": 10.0, "fps": 30.0, "params": {},
             "window": [0.0, 10.0], "images": budget.summary([])}
    transcript = {"backend": "none", "model": "none", "text": "", "segments": []}
    metadata = manifest.build_metadata(Path("v.mp4"), transcript, build, [])
    assert metadata["requested"] == []
