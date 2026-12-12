"""将 analysis-video 的解析结果导出为独立 HTML 查看器。"""
from __future__ import annotations

import base64
import html
import json
import mimetypes
import os
from pathlib import Path
import re
import tempfile

from PIL import Image

from . import manifest, report_chapters, report_curves, report_gaps, report_media, report_review, report_subtitles, report_translations
from .detect.view import MASK_NAME


TEMPLATE = Path(__file__).resolve().parent / "templates/analysis-report.html"


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def build_data(unit: Path, *, full_signals: bool = False) -> dict:
    metadata = manifest.load_metadata(unit)
    detailed = unit / "frames.json"
    diagnostics = read_json(detailed) if detailed.exists() else None
    if diagnostics is not None:
        records = diagnostics["records"]
    else:
        records = [{**r, "status": "accepted"} for r in metadata["frames"]]
        records += [{**r, "status": "rejected"} for r in metadata.get("rejected", [])]
    records = [dict(r) for r in records]
    for request in metadata.get("requested", []):
        screen = next((i for i, (a, b) in enumerate(metadata["screens"])
                       if a <= request["time"] <= b), None)
        records.append({**request, "status": "accepted", "sources": ["requested"],
                        "screen": screen})
    records = sorted(records, key=lambda r: r["time"])
    images = {}
    for record in records:
        relative = record.get("image")
        if not relative or relative in images:
            continue
        image_path = (unit / relative).resolve()
        if not image_path.is_relative_to(unit):
            raise ValueError(f"图片超出分析目录：{relative}")
        if (not image_path.exists() and not (unit / "frames").exists()
                and Path(relative).parts[0] == "frames"):
            if record.get("status") == "rejected":
                record["image_note"] = "原图已清理"
                continue
            image_path = (unit / "read" / Path(relative).name).resolve()
            if not image_path.is_relative_to(unit):
                raise ValueError(f"图片超出分析目录：{relative}")
            record["image_note"] = "阅读副本"
        with Image.open(image_path) as image:
            mime = {"JPEG": "image/jpeg", "PNG": "image/png", "WEBP": "image/webp",
                    "GIF": "image/gif"}.get(image.format)
            image.verify()
        if mime is None:
            raise ValueError(f"不支持的图片格式：{relative}")
        images[relative] = f"data:{mime};base64," + base64.b64encode(image_path.read_bytes()).decode("ascii")
    sections = [{"index": i, "start": a, "end": b, "frames": [], "segments": []}
                for i, (a, b) in enumerate(metadata["screens"])]
    for i, record in enumerate(records):
        record["id"] = i
        screen = record.get("screen")
        if record.get("status") == "accepted" and isinstance(screen, int) and 0 <= screen < len(sections):
            sections[screen]["frames"].append(i)
    start, end = 0.0, metadata["source"]["duration"]
    segments = []
    for index, segment in enumerate(metadata["transcript"]["segments"]):
        if segment["end"] <= start or segment["start"] >= end:
            continue
        item = {"start": segment["start"], "end": segment["end"], "text": segment["text"],
                "sourceIndex": index}
        segments.append(item)
        if sections:
            overlap = lambda s: max(0, min(s["end"], item["end"]) - max(s["start"], item["start"]))
            owner = max(sections, key=overlap)
            if overlap(owner) == 0:
                midpoint = (item["start"] + item["end"]) / 2
                owner = min(sections, key=lambda s: max(s["start"] - midpoint,
                                                         midpoint - s["end"], 0))
            owner["segments"].append(len(segments) - 1)
    translations, warnings = report_translations.load(unit, metadata["transcript"]["segments"])
    for language in translations.values():
        language["texts"] = {str(s["sourceIndex"]): language["texts"][str(s["sourceIndex"])]
                             for s in segments if str(s["sourceIndex"]) in language["texts"]}
    translations = {key: value for key, value in translations.items() if value["texts"]}
    chapters, chapter_source, chapter_warnings = report_chapters.load(
        unit, Path(metadata["source"]["file"]), metadata["source"]["duration"], [start, end])
    for chapter in chapters:
        candidates = [r for r in records if r.get("status") == "accepted"
                      and r.get("image") in images and chapter["start"] <= r["time"] < chapter["end"]]
        chapter["image"] = candidates[0]["image"] if candidates else None
    subtitle_tracks, subtitle_warnings = report_subtitles.load(unit, Path(metadata["source"]["file"]))
    signal_curves, signal_warnings = report_curves.load(unit, [start, end], full_signals=full_signals)
    params = (diagnostics or {}).get("params", metadata.get("params", {}))
    mask = unit / MASK_NAME
    mask_image = ("data:image/png;base64," + base64.b64encode(mask.read_bytes()).decode("ascii")
                  if params.get("detection_view") and mask.is_file() else None)
    review_key, review_flags, review_warnings = report_review.load(unit, metadata["source"])
    return {"title": Path(metadata["source"]["file"]).name,
            "media": report_media.load(metadata["source"]),
            "subtitleTracks": subtitle_tracks, "subtitleWarnings": subtitle_warnings,
            "signalCurves": signal_curves, "signalWarnings": signal_warnings,
            "subtitleGaps": report_gaps.build(segments),
            "detectionMask": mask_image,
            "reviewKey": review_key, "reviewFlags": review_flags, "reviewWarnings": review_warnings,
            "duration": metadata["source"]["duration"], "window": [start, end],
            "sections": sections, "records": records, "images": images,
            "segments": segments, "params": params,
            "translations": translations, "translationWarnings": warnings,
            "chapters": chapters, "chapterSource": chapter_source, "chapterWarnings": chapter_warnings,
            "transcriptSource": metadata["transcript"].get("backend", "未知"),
            "hasDecisions": detailed.exists(), "video": "", "videoEmbedded": False}


def export_report(directory: Path, output: Path, *,
                  video: Path | None = None, embed_video: bool = False,
                  title: str | None = None, force: bool = False,
                  full_signals: bool = False) -> dict:
    unit = directory.resolve()
    output = output.resolve()
    if output.suffix.lower() != ".html":
        raise ValueError("输出文件须为 .html")
    if output.exists() and not force:
        raise ValueError("输出已存在；明确更新时使用 --force")
    data = build_data(unit, full_signals=full_signals)
    recorded_source = Path(read_json(unit / "metadata.json")["source"]["file"])
    if video is not None and video.resolve() != recorded_source.resolve():
        raise ValueError("指定视频与 metadata.json 记录的源视频不同")
    source = video or recorded_source
    if title:
        data["title"] = title
    if source.is_file():
        source = source.resolve()
        mime = mimetypes.guess_type(source.name)[0] or "video/mp4"
        if embed_video:
            data["video"] = f"data:{mime};base64," + base64.b64encode(source.read_bytes()).decode("ascii")
            data["videoEmbedded"] = True
        else:
            try:
                from urllib.parse import quote
                data["video"] = quote(Path(os.path.relpath(source, output.parent)).as_posix(), safe="/")
            except ValueError:
                data["video"] = source.as_uri()
    elif embed_video or video is not None:
        raise ValueError(f"找不到原视频：{source}")
    document = TEMPLATE.read_text(encoding="utf-8")
    payload = json.dumps(data, ensure_ascii=False).replace("<", "\\u003c").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")
    replacements = {"__REPORT_TITLE__": html.escape(data["title"], quote=True), "__REPORT_DATA__": payload,
                    "__REVIEW_SCRIPT__": TEMPLATE.with_name("report-review.js").read_text(encoding="utf-8"),
                    "__GAPS_SCRIPT__": TEMPLATE.with_name("report-gaps.js").read_text(encoding="utf-8")}
    document = re.sub(r"__REPORT_TITLE__|__REPORT_DATA__|__REVIEW_SCRIPT__|__GAPS_SCRIPT__", lambda match: replacements[match[0]], document)
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".report-", dir=output.parent) as folder:
        temporary = Path(folder) / output.name
        temporary.write_text(document, encoding="utf-8")
        if force:
            os.replace(temporary, output)
        else:
            os.link(temporary, output)
    return {"ok": True, "path": str(output),
            "media": data["media"],
            "subtitle_tracks": [{k: v for k, v in track.items() if k != "vtt"}
                                for track in data["subtitleTracks"]],
            "subtitle_warnings": data["subtitleWarnings"],
            "signal_curves": data["signalCurves"] is not None,
            "signal_curve_warnings": data["signalWarnings"],
            "subtitle_gap_count": data["subtitleGaps"]["statistics"]["count"] if data["subtitleGaps"] else 0,
            "screens": len(data["sections"]), "frames": len(data["records"]),
            "translations": {language: {"translated": len(value["texts"]),
                                        "total": len(data["segments"])}
                             for language, value in data["translations"].items()},
            "translation_warnings": data["translationWarnings"],
            "chapters": len(data["chapters"]), "chapter_source": data["chapterSource"],
            "chapter_warnings": data["chapterWarnings"],
            "video_embedded": data["videoEmbedded"], "bytes": output.stat().st_size}
