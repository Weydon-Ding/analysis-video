"""字幕与空对白共用的产物结构；保留 transcript.json 字段以便既有消费者读取。"""

from . import lang

SOURCE_KINDS = ("explicit", "sidecar", "embedded", "none")


def build_source(kind: str, *, path: str | None = None, track: int | None = None,
                 format: str | None = None, language: str | None = None,
                 n_cues: int = 0, coverage: float = 0.0,
                 span: tuple[float, float] | list[float] | None = None,
                 notes: list[str] | None = None) -> dict:
    """统一记录转录来源，所有键始终存在。

language 是文件名声明或容器声明的语言，仅作记录，不做匹配。coverage、span 保留为固定字段以维持 transcript.json 结构，本工具不据此判断字幕是否可用。notes 累积读取与解析备注。"""
    if kind not in SOURCE_KINDS:
        # 非法 kind 是调用代码错误，应暴露为内部错误，不能把无法识别的来源写入产物。
        raise ValueError(f"未知转录来源类型：{kind!r}（可用：{SOURCE_KINDS}）")
    return {
        "kind": kind,
        "path": path,
        "track": track,
        "format": format,
        "language": lang.normalize(language),
        # 保留字段以维持下游读取兼容；本工具不做语言偏好，始终为空。
        "target_language": None,
        "target_language_source": None,
        "n_cues": n_cues,
        "coverage": round(float(coverage), 4),
        "span": [round(float(span[0]), 2), round(float(span[1]), 2)] if span else None,
        "notes": list(notes or []),
    }


def build_result(text: str, segments: list[dict], words: list[dict],
                 backend: str, device: str, model: str,
                 source: dict | None = None) -> dict:
    """所有来源必须经过的统一结果组装入口。未提供 source 时记为 kind=none，兼容旧调用并明确暴露来源未记录，不伪造信息。"""
    return {
        "text": text.strip(),
        "segments": segments,
        "words": words,
        "backend": backend,
        "device": device,
        "model": model,
        "source": source if source is not None else build_source("none"),
    }


def empty_result(notes: list[str] | None = None) -> dict:
    """无可转录内容时返回符合完整模式的空结果。统一经 build_result 组装；notes 同时保留此前字幕拒绝原因。"""
    return build_result("", [], [], backend="none", device="none", model="none",
                        source=build_source("none", notes=notes))


def add_notes(result: dict, notes: list[str]) -> dict:
    """将选择阶梯累积的原因附入结果。调用方统一添加，避免分散操作来源字段。"""
    result["source"]["notes"].extend(notes)
    return result
