"""读取独立译文供 HTML 展示；不调用模型，也不修改解析材料。"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re

SCHEMA = "video-translation@1"


def source_digest(segments: list[dict]) -> str:
    source = [[float(s["start"]), float(s["end"]), s["text"]] for s in segments]
    body = json.dumps(source, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def validate(document: dict, segments: list[dict]) -> tuple[str, dict[str, str]]:
    if not isinstance(document, dict) or document.get("schema") != SCHEMA:
        raise ValueError("不支持的译文格式")
    language = document.get("language")
    if not isinstance(language, str) or not re.fullmatch(r"[A-Za-z]{2,8}(?:-[A-Za-z0-9]{1,8})*", language):
        raise ValueError("译文语言代码无效")
    if document.get("source_sha256") != source_digest(segments):
        raise ValueError("原始转录已变化，译文已过期")
    rows = document.get("segments")
    if not isinstance(rows, list):
        raise ValueError("译文缺少 segments")
    texts, seen = {}, set()
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("译文段落格式错误")
        index = row.get("id")
        if type(index) is not int or not 0 <= index < len(segments) or index in seen:
            raise ValueError("译文段落编号重复或越界")
        seen.add(index)
        original = segments[index]
        if (any(type(row.get(key)) not in (int, float) for key in ("start", "end"))
                or row.get("source") != original["text"] or row.get("start") != original["start"]
                or row.get("end") != original["end"]):
            raise ValueError("译文段落的原文或时间戳不匹配")
        text = row.get("text")
        if not isinstance(text, str):
            raise ValueError("译文必须是字符串")
        if text.strip():
            texts[str(index)] = text.strip()
    return language, texts


def load(unit: Path, segments: list[dict]) -> tuple[dict, list[str]]:
    root = unit.parent.parent if unit.parent.name == "runs" else unit
    directory = root / "translations"
    languages, warnings = {}, []
    for path in sorted(directory.glob("*.json")):
        try:
            document = json.loads(path.read_text(encoding="utf-8-sig"))
            language, texts = validate(document, segments)
            if path.stem != language:
                raise ValueError("文件名须与 language 一致")
            if texts:
                languages[language] = {"texts": texts}
        except (OSError, ValueError, TypeError, KeyError) as exc:
            warnings.append(f"{path.name}：{exc}；未加载此译文")
    return languages, warnings
