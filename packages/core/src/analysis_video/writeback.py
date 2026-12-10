"""Validated container write-back for analysis segments and optional soft subtitles."""
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path
from tempfile import TemporaryDirectory

import av

from . import split, subtitles
from .errors import CliError, EXIT_DEPS, EXIT_INPUT


SEGMENTS_KEY = "videolab.segments"
SUBTITLE_TITLE = "VideoLab"


def tools_for(video: Path) -> tuple[str, ...]:
    names = (("ffmpeg", "ffprobe") if video.suffix.lower() == ".mp4" else
             ("mkvmerge", "ffprobe", "mkvextract", "mkvpropedit")
             if video.suffix.lower() == ".mkv" else ())
    if not names:
        raise CliError(EXIT_INPUT, "write-back-unsupported", "写回仅支持 MP4 和 MKV；没有修改视频")
    tools = tuple(shutil.which(name) for name in names)
    missing = [name for name, tool in zip(names, tools) if not tool]
    if missing:
        raise CliError(EXIT_DEPS, "write-back-dependencies", f"写回需要 PATH 中的 {', '.join(missing)}")
    return tuple(tool for tool in tools if tool)


def _language(value: str | None) -> str:
    tag = (value or "").lower().split("-")[0]
    return {"chi": "zho", "fre": "fra", "ger": "deu", "dut": "nld",
            "cze": "ces", "rum": "ron", "gre": "ell", "per": "fas",
            "may": "msa", "tib": "bod", "wel": "cym", "baq": "eus",
            "alb": "sqi", "arm": "hye", "ice": "isl", "geo": "kat",
            "mac": "mkd", "bur": "mya", "slo": "slk", "mao": "mri"}.get(tag, tag)


def choose_track(tracks: list[dict], language: str, *, adding: bool) -> int | None:
    complete = [track for track in tracks if not track["forced"]]
    matching = [track for track in complete
                if _language(track["language"]) == _language(language)]
    for track in matching:
        if track["path"] and not track["skipped"]:
            return track["track"]
    if adding and (matching or any(not track["language"] for track in complete)):
        raise CliError(EXIT_INPUT, "write-back-subtitle-ambiguous",
                       "已有同语言但不可读取的字幕，或有未标语言的字幕；不会新增可能重复的轨道")
    return None


def _command(tool: str, *args: str) -> str:
    result = subprocess.run([tool, *args], capture_output=True, encoding="utf-8", errors="replace")
    if result.returncode:
        raise ValueError(result.stderr.strip() or f"{Path(tool).name} 执行失败")
    return result.stdout


def _probe(ffprobe: str, path: Path) -> dict:
    return json.loads(_command(ffprobe, "-v", "error", "-show_streams", "-show_chapters",
                               "-show_format", "-show_data_hash", "sha256", "-of", "json", str(path)))


def _mkv_json(mkvmerge: str, path: Path) -> dict:
    return json.loads(_command(mkvmerge, "-J", str(path)).lstrip("﻿"))


def _mkv_tags(mkvextract: str, path: Path) -> ET.Element:
    raw = _command(mkvextract, str(path), "tags").lstrip("﻿")
    return ET.fromstring(raw) if raw.strip() else ET.Element("Tags")


def _format_tags(ffprobe: str, path: Path) -> dict:
    data = json.loads(_command(ffprobe, "-v", "error", "-show_format", "-of", "json", str(path)))
    return data.get("format", {}).get("tags", {})


def read_segments(video: Path, *, mkvextract: str | None = None,
                  ffprobe: str | None = None) -> dict | None:
    if ffprobe is None:
        ffprobe = shutil.which("ffprobe")
    if ffprobe:
        tags = _format_tags(ffprobe, video)
        value = next((v for k, v in tags.items() if k.lower() == SEGMENTS_KEY), None)
        if value:
            return _validate_segments(value)
    if video.suffix.lower() == ".mkv" and mkvextract:
        tags = _mkv_tags(mkvextract, video)
        values = [simple.findtext("String") for tag in tags.findall("Tag")
                  for simple in tag.findall("Simple")
                  if (simple.findtext("Name") or "").lower() == SEGMENTS_KEY]
        return _validate_segments(values[0]) if values else None
    with av.open(str(video), metadata_errors="replace") as container:
        value = next((v for k, v in container.metadata.items() if k.lower() == SEGMENTS_KEY), None)
    return _validate_segments(value) if value else None


def _validate_segments(value: str) -> dict:
    data = json.loads(value)
    if (not isinstance(data, dict) or type(data.get("version")) is not int
            or data["version"] != 1 or not isinstance(data.get("segments"), list)):
        raise ValueError("无法识别已有的 VideoLab 分段版本")
    return data


def _chapter_carrier(stream: dict, chapters: list[dict]) -> bool:
    return (bool(chapters) and stream.get("codec_type") == "data"
            and stream.get("codec_name") == "bin_data" and stream.get("codec_tag_string") == "text")


def _packets(path: Path, indexes: set[int]) -> dict:
    hashes = {index: hashlib.sha256() for index in indexes}
    with av.open(str(path)) as container:
        for packet in container.demux():
            index = packet.stream.index
            if index not in hashes or not packet.size:
                continue
            digest = hashes[index]
            digest.update(packet.size.to_bytes(8, "big"))
            digest.update(bytes(packet))
            for timestamp in (packet.pts, packet.dts):
                value = (round(timestamp * packet.time_base * 1_000_000)
                         if timestamp is not None and packet.time_base is not None else None)
                digest.update(f"{value};".encode("ascii"))
    return {index: digest.digest() for index, digest in hashes.items()}


def _verify(original: Path, temporary: Path, before: dict, after: dict, adding: bool) -> tuple[list[dict], dict[int, int]]:
    old_chapters, new_chapters = before.get("chapters", []), after.get("chapters", [])
    chapter_values = lambda chapters: [(float(c["start_time"]), float(c["end_time"]), c.get("tags", {}))
                                       for c in chapters]
    if chapter_values(old_chapters) != chapter_values(new_chapters):
        raise ValueError("原有章节未完整保留")
    old_streams = [s for s in before["streams"] if not _chapter_carrier(s, old_chapters)]
    new_streams = [s for s in after["streams"] if not _chapter_carrier(s, new_chapters)]
    if len(before["streams"]) - len(old_streams) > len(after["streams"]) - len(new_streams):
        raise ValueError("原有章节轨道未完整保留")
    if len(new_streams) != len(old_streams) + int(adding):
        raise ValueError("轨道数量不符")
    old_packets = _packets(original, {s["index"] for s in old_streams})
    new_packets = _packets(temporary, {s["index"] for s in new_streams[:len(old_streams)]})
    for old, new in zip(old_streams, new_streams):
        keys = ("codec_type", "codec_name", "codec_tag_string", "extradata_hash", "disposition", "side_data_list")
        if (any(old.get(key) != new.get(key) for key in keys)
                or any(new.get("tags", {}).get(key) != value for key, value in old.get("tags", {}).items())
                or old_packets[old["index"]] != new_packets[new["index"]]):
            raise ValueError(f"原有轨道 {old['index']} 的数据、时间戳或属性发生变化")
    return new_streams, {old["index"]: new["index"] for old, new in zip(old_streams, new_streams)}


def _escape(value: str) -> str:
    return re.sub(r"([\\=;#\n])", r"\\\1", value)


def _source_stamp(path: Path) -> tuple[int, ...]:
    info = path.stat()
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def _mkv_rewrite(original: Path, temporary: Path, tools: tuple[str, ...], payload: dict,
                 transcript: dict | None, language: str | None, stamp: tuple[int, ...]) -> dict:
    merge, _, extract, edit = tools
    before = _mkv_json(merge, original)
    existing_subtitle = None
    if transcript is not None:
        requested = _language(language or "und")
        existing_subtitle = next(
            (track for track in before["tracks"]
             if track["type"] == "subtitles"
             and not track["properties"].get("forced_track")
             and _language(track["properties"].get("language")) == requested),
            None,
        )
    adding = transcript is not None and existing_subtitle is None
    tags = _mkv_tags(extract, original)
    owned = [simple for tag in tags.findall("Tag") for simple in tag.findall("Simple")
             if (simple.findtext("Name") or "").lower() == SEGMENTS_KEY]
    if len(owned) > 1:
        raise ValueError("有多个同名全局分段标签，无法安全更新")
    if owned and _validate_segments(owned[0].findtext("String") or "") == payload and not adding:
        return {"status": "unchanged", "subtitle_track":
                existing_subtitle["id"] if existing_subtitle else None, "track_map": {}}
    if not owned:
        tag = ET.SubElement(tags, "Tag")
        ET.SubElement(tag, "Targets")
        simple = ET.SubElement(tag, "Simple")
        ET.SubElement(simple, "Name").text = SEGMENTS_KEY
        ET.SubElement(simple, "String")
    else:
        simple = owned[0]
    simple.find("String").text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    with TemporaryDirectory(prefix=".analysis-video-mkv-", dir=original.parent) as directory:
        folder = Path(directory)
        tag_file = folder / "tags.xml"
        ET.ElementTree(tags).write(tag_file, encoding="utf-8", xml_declaration=True)
        subtitle_file = None
        if adding:
            subtitle_file = folder / "transcript.srt"
            subtitle_file.write_text(split._to_srt(transcript["segments"]), encoding="utf-8")
            language = language or "und"
            _command(merge, "--output", str(temporary), "--disable-track-statistics-tags",
                     str(original), "--language", f"0:{language}",
                     "--track-name", f"0:{SUBTITLE_TITLE}", "--default-track-flag", "0:no",
                     str(subtitle_file))
        else:
            shutil.copyfile(original, temporary)
        _command(edit, str(temporary), "--tags", f"all:{tag_file}")
        after = _mkv_json(merge, temporary)
        if (len(after["tracks"]) != len(before["tracks"]) + int(adding)
                or len(after.get("attachments", [])) != len(before.get("attachments", []))):
            raise ValueError("原有 MKV 轨道或附件未完整保留")
        if len(after.get("chapters", [])) != len(before.get("chapters", [])):
            raise ValueError("原有 MKV 章节未完整保留")
        values = [simple.findtext("String") for tag in _mkv_tags(extract, temporary).findall("Tag")
                  for simple in tag.findall("Simple")
                  if (simple.findtext("Name") or "").lower() == SEGMENTS_KEY]
        if not values or _validate_segments(values[0]) != payload:
            raise ValueError("未能读回 MKV 标签")
        if transcript is not None:
            subtitle_tracks = [track for track in after["tracks"] if track["type"] == "subtitles"]
            if (not subtitle_tracks
                    or _language(subtitle_tracks[-1]["properties"].get("language")) != _language(language)):
                raise ValueError("未读回对应语言的 MKV 字幕轨")
            subtitle_track = subtitle_tracks[-1]["id"]
        else:
            subtitle_track = None
        if _source_stamp(original) != stamp:
            raise ValueError("源视频在写入期间发生变化")
        temporary.chmod(original.stat().st_mode & 0o777)
        os.replace(temporary, original)
    return {"status": "written", "subtitle_track": subtitle_track, "track_map": {}}


def rewrite(video: Path, tools: tuple[str, ...], screens: list, transcript: dict | None,
            language: str | None) -> dict:
    original = video.resolve()
    payload = {"version": 1, "segments": [
        {"start": start, "end": end, "title": f"分段 {index}"}
        for index, (start, end) in enumerate(screens, 1) if start < end]}
    adding = transcript is not None
    try:
        stamp = _source_stamp(original)
        if original.suffix.lower() == ".mkv":
            return _mkv_rewrite(original, original.with_name(original.name + ".tmp"), tools,
                                payload, transcript, language, stamp)
        ffmpeg, ffprobe = tools
        before = _probe(ffprobe, original)
        tags = before["format"].get("tags", {})
        owned = next((value for key, value in tags.items() if key.lower() == SEGMENTS_KEY), None)
        if owned is not None:
            previous = json.loads(owned)
            if (not isinstance(previous, dict) or type(previous.get("version")) is not int
                    or previous["version"] != 1 or not isinstance(previous.get("segments"), list)):
                raise ValueError("无法识别已有的 VideoLab 分段版本")
            if previous == payload and not adding:
                return {"status": "unchanged", "subtitle_track": None}
        with TemporaryDirectory(prefix=".analysis-video-", dir=original.parent) as directory:
            folder = Path(directory)
            temporary = folder / "verified.mp4"
            metadata = folder / "metadata.txt"
            ignored = {"minor_version", "major_brand", "compatible_brands", "encoder", SEGMENTS_KEY}
            preserved = {key: value for key, value in tags.items() if key.lower() not in ignored}
            metadata.write_text(";FFMETADATA1\n" + "".join(
                f"{_escape(key)}={_escape(value)}\n" for key, value in
                {**preserved, SEGMENTS_KEY: json.dumps(payload, ensure_ascii=False, separators=(",", ":"))}.items()),
                encoding="utf-8")
            args = ["-v", "error", "-nostdin", "-copyts", "-i", str(original),
                    "-f", "ffmetadata", "-i", str(metadata)]
            mapping = ["-map", "0", "-map_metadata", "1", "-map_chapters", "0", "-c", "copy"]
            if adding:
                subtitle = folder / "transcript.srt"
                subtitle.write_text(split._to_srt(transcript["segments"]), encoding="utf-8")
                args += ["-i", str(subtitle)]
                index = sum(s["codec_type"] == "subtitle" for s in before["streams"])
                mapping += ["-map", "2:0", f"-c:s:{index}", "mov_text",
                            f"-metadata:s:s:{index}", f"language={language}",
                            f"-metadata:s:s:{index}", f"handler_name={SUBTITLE_TITLE}",
                            f"-disposition:s:{index}", "0"]
            _command(ffmpeg, *args, *mapping, "-movflags", "+use_metadata_tags",
                     "-write_btrt", "0", str(temporary))
            after = _probe(ffprobe, temporary)
            streams, track_map = _verify(original, temporary, before, after, adding)
            written_tags = after["format"].get("tags", {})
            if (json.loads(written_tags.get(SEGMENTS_KEY, "null")) != payload
                    or any(written_tags.get(key) != value for key, value in preserved.items())):
                raise ValueError("未能完整读回写入的分段或原有元数据")
            track = None
            if adding:
                stream = streams[-1]
                if (stream["codec_name"] != "mov_text"
                        or stream.get("tags", {}).get("language") != language):
                    raise ValueError("未读回对应语言的软字幕轨")
                track = stream["index"]
                extracted = next(item for item in split.extract_subtitles(temporary, folder) if item["track"] == track)
                if not extracted["path"]:
                    raise ValueError("新增字幕轨无法解码")
                decoded, _ = subtitles.result_from_file(Path(extracted["path"]), kind="embedded")
                if not decoded or decoded["segments"] != transcript["segments"]:
                    raise ValueError("新增字幕的对白或时间轴与输入不同")
            if _source_stamp(original) != stamp:
                raise ValueError("源视频在写入期间发生变化")
            temporary.chmod(stat.S_IMODE(original.stat().st_mode))
            os.replace(temporary, original)
        return {"status": "written", "subtitle_track": track, "track_map": track_map}
    except (OSError, ValueError, KeyError, StopIteration) as exc:
        if original.suffix.lower() == ".mkv":
            original.with_name(original.name + ".tmp").unlink(missing_ok=True)
        raise CliError(EXIT_INPUT, "write-back-failed", str(exc)) from exc
