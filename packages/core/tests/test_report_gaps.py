import json

import pytest

from analysis_video import report_gaps
from analysis_video.report import export_report
from packages.core.tests.test_html_report import analysis, payload


def segments_with_gaps(gaps):
    result = [{"start": 0., "end": 1., "text": "first"}]
    for gap in gaps:
        start = result[-1]["end"] + gap
        result.append({"start": start, "end": start + 1., "text": "next"})
    return result


def test_signed_gaps_zero_statistics_and_thresholds_are_not_rounded_for_comparison():
    data = report_gaps.build(segments_with_gaps([0, .5, 1, 1.5, 4]))
    assert data["gaps"] == [0, .5, 1, 1.5, 4]
    stats = data["statistics"]
    assert stats["mean"] == 1.4
    assert stats["std"] == pytest.approx(1.3928388277184118)
    assert (stats["q1"], stats["median"], stats["q3"], stats["mad"]) == (.5, 1, 1.5, .5)
    thresholds = {t["key"]: t for t in data["thresholds"]}
    assert thresholds["iqr"]["value"] == 3
    assert thresholds["iqr"]["count"] == 1
    assert thresholds["mean"]["count"] == 2
    assert thresholds["mean_std"]["value"] == pytest.approx(2.792838827718412)
    overlap = report_gaps.build(segments_with_gaps([-.25, 0, .25]))
    assert overlap["gaps"] == [-.25, 0, .25]
    assert overlap["statistics"]["overlapCount"] == 1
    assert overlap["statistics"]["zeroCount"] == 1


@pytest.mark.parametrize("gaps", [[0], [2], [0, 0, 0], [2, 2, 2]])
def test_one_gap_and_constant_sequences_have_finite_thresholds_and_strict_comparison(gaps):
    data = report_gaps.build(segments_with_gaps(gaps))
    assert all(t["value"] == gaps[0] and t["count"] == 0 for t in data["thresholds"])
    assert all(t["degenerate"] for t in data["thresholds"] if t["key"] != "mean")
    json.dumps(data, allow_nan=False)


def test_zero_heavy_subtitles_do_not_turn_quartiles_into_a_normal_distribution_claim():
    data = report_gaps.build(segments_with_gaps([0] * 95 + [1] * 5))
    thresholds = {t["key"]: t for t in data["thresholds"]}
    assert data["statistics"]["zeroCount"] == 95
    assert thresholds["iqr"]["value"] == thresholds["mad_2"]["value"] == 0
    assert thresholds["iqr"]["degenerate"] and thresholds["mad_2"]["degenerate"]
    assert thresholds["iqr"]["count"] == 5


def test_fewer_than_two_cues_has_no_gap_series():
    assert report_gaps.build([]) is None
    assert report_gaps.build(segments_with_gaps([])) is None


def test_report_refresh_embeds_gap_data_without_modifying_subtitles_or_chapter_files(analysis):
    root, unit = analysis
    before = {p: p.read_bytes() for p in unit.rglob('*') if p.is_file()}
    target = unit / 'report.html'
    receipt = export_report(root, target)
    data = payload(target)
    assert receipt["subtitle_gap_count"] == 1
    assert data["subtitleGaps"]["gaps"] == [.2]
    assert data["subtitleGaps"]["times"] == [2.1]
    assert all(p.read_bytes() == content for p, content in before.items())
    assert not (unit / 'chapters.json').exists()
    assert {p for p in unit.rglob('*') if p.is_file()} == set(before) | {target}
    assert '__GAPS_SCRIPT__' not in target.read_text(encoding='utf-8')


@pytest.mark.parametrize('cue_count', [0, 1])
def test_no_dialogue_or_single_cue_still_exports_a_report(analysis, cue_count):
    root, unit = analysis
    path = unit / 'metadata.json'
    metadata = json.loads(path.read_text(encoding='utf-8'))
    metadata['transcript']['segments'] = metadata['transcript']['segments'][:cue_count]
    path.write_text(json.dumps(metadata), encoding='utf-8')
    target = unit / 'report.html'
    result = export_report(root, target)
    assert result['ok'] and result['subtitle_gap_count'] == 0
    assert payload(target)['subtitleGaps'] is None
