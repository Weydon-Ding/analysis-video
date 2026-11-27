"""每个区间是独立 run，重叠也不合并；分目录保持原有画面时间分区和数据格式。"""
import pytest

from analysis_video import runs
from analysis_video.errors import CliError


def test_parse_and_sort_without_merging():
    got = runs.resolve(["250-500", "100-300"], 1000.0)
    assert got == [(100.0, 300.0), (250.0, 500.0)], "仅排序，不合并"


def test_identical_ranges_are_deduped():
    """完全相同区间应去重，避免同名目录冲突。"""
    assert runs.resolve(["100-300", "100-300"], 1000.0) == [(100.0, 300.0)]


def test_no_range_means_one_full_unit():
    assert runs.resolve(None, 500.0) == [None]
    assert runs.resolve([], 500.0) == [None]
    assert runs.name(None) == "full"


def test_unit_names_are_distinct_and_filesystem_safe():
    a, b = runs.resolve(["100-300", "250-500"], 1000.0)
    na, nb = runs.name(a), runs.name(b)
    assert na != nb
    for n in (na, nb):
        assert "." not in n and "/" not in n, f"{n} 含可能被误认为路径或扩展名的字符"


@pytest.mark.parametrize("bad", ["120", "300-120", "100-100", "a-b", "1-2-3"])
def test_bad_range_is_rejected(bad):
    with pytest.raises(CliError):
        runs.resolve([bad], 1000.0)


def test_range_beyond_duration_is_rejected():
    with pytest.raises(CliError, match="超出"):
        runs.resolve(["100-5000"], 500.0)


def test_window_and_label():
    assert runs.window(None, 500.0) == (0.0, 500.0)
    assert runs.window((10.0, 20.0), 500.0) == (10.0, 20.0)
    assert runs.label(None) == "完整视频"
    assert "10.0-20.0" in runs.label((10.0, 20.0))


def test_index_accumulates_and_drops_dead_units(tmp_path):
    """新增分析时保留其他有效单位，删除不存在目录对应的索引项。"""
    for n in ("full", "a"):
        (tmp_path / "runs" / n).mkdir(parents=True)
    runs.merge_index(tmp_path, [{"name": "full", "range": None}])
    got = runs.merge_index(tmp_path, [{"name": "a", "range": [10.0, 20.0]}])
    assert [e["name"] for e in got] == ["full", "a"], "应保留以前的分析单位"

    import shutil
    shutil.rmtree(tmp_path / "runs" / "a")
    got = runs.merge_index(tmp_path, [])
    assert [e["name"] for e in got] == ["full"], "不存在的单位须从索引移除"
