"""字幕与空对白共用的产物结构；保留 transcript.json 字段以便既有消费者读取。"""

from . import lang

SOURCE_KINDS = ("explicit", "sidecar", "embedded", "none")


def build_source(kind: str, *, path: str | None = None, track: int | None = None,
                 format: str | None = None, language: str | None = None,
                 n_cues: int = 0, coverage: float = 0.0,
                 span: tuple[float, float] | list[float] | None = None,
                 notes: list[str] | None = None) -> dict:
    """统一记录转录来源，所有键始终存在。

language 表示实际文本语言；target_language 表示用户要求或系统默认语言，由了解请求的调用方通过 mark_target_language 填充。语言未回传时留空，不能把用户的语言提示当作检测结果。

记录字幕性质与来源，便于区分人工、自动、forced 。非字幕来源也明确填 n_cues=0、coverage=0，避免消费者猜测字段。notes 累积拒绝、清理和回退原因，不能只写 stderr 后丢失追溯依据。"""
    if kind not in SOURCE_KINDS:
        # 非法 kind 是调用代码错误，应暴露为内部错误，不能把无法识别的来源写入产物。
        raise ValueError(f"未知转录来源类型：{kind!r}（可用：{SOURCE_KINDS}）")
    return {
        "kind": kind,
        "path": path,
        "track": track,
        "format": format,
        "language": lang.normalize(language),
        # 始终创建目标语言字段，值由了解请求的 mark_target_language 填入。
        "target_language": None,
        "n_cues": n_cues,
        # 四舍五入仅供展示，判定使用原始数值。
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


def mark_target_language(result: dict, target: str | None,
                         requested: bool = True) -> bool:
    """记录目标语言并报告与实际语言是否不符，返回布尔判定。

区分用户显式请求与系统默认，以免将默认语言与正确转录不一致误解为识别失败。语言等价规则由 subtitles.lang 统一处理，不能直接比较字符串。只报告，不翻译；原对白必须保留以核对画面和时间。任一语言未知时不声称不匹配。"""
    source = result["source"]
    source["target_language"] = lang.normalize(target)
    # 记录目标来自用户还是系统；没有目标时为 null，区别于系统选择了某种语言。
    source["target_language_source"] = (
        None if source["target_language"] is None
        else ("requested" if requested else "locale"))
    found, want = source["language"], source["target_language"]
    if want is None or found is None or lang.matches(found, want):
        return False
    origin = ("请求的字幕语言为" if requested
              else "系统区域设置确定的目标语言为")
    tail = ("" if requested else
            "（通过 --sub-lang 指定语言后，将以该请求作为比较依据）")
    source["notes"].append(
        f"转录语言为 '{found}'，而{origin} '{want}' — "
        f"本工具不执行翻译，因此对白保持为 '{found}'{tail}")
    return True
