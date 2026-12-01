"""所有转录来源共用结果契约。

text 为全文；segments 含 start/end/text；words 含 word/start/end；backend 为 subtitle、mlx、faster-whisper、whisper-asr 或 none；device 为 none、metal、cuda、cpu 或 remote；model 为字幕格式、模型名或 server-configured；source 记录来源。

无音频且无字幕也遵循相同模式。字幕仅有句级时间，words 始终为空，不能虚构词级精度。"""

import contextlib

from ..errors import EXIT_DEPS, CliError
from . import lang

MODEL_SIZES = ("tiny", "base", "small", "medium", "large", "turbo")
# CLI 与 agent-guide 共用默认模型。字幕优先策略启用后，仅无可用字幕时才运行 Whisper，因此从 tiny 改为 small 以优先转录质量。small 的速度和准确率尚未实测，不能沿用 tiny/MLX 的 37.6 倍实时数据；权重约从 74MB 增至 460MB。
DEFAULT_MODEL = "small"

# source.kind 与选择阶梯一致：explicit 显式字幕；sidecar 旁挂字幕；embedded 内置轨；whisper 语音识别；none 无转录内容。
SOURCE_KINDS = ("explicit", "sidecar", "embedded", "whisper", "none")


# 延迟收集权重获取异常，兼容未安装 STT 依赖及不同 huggingface_hub 版本，缺失异常类型时跳过。
_HF_ERROR_NAMES = (
    "LocalEntryNotFoundError",   # 本地无缓存且网络不可获取。
    "OfflineModeIsEnabled",      # HF_HUB_OFFLINE=1
    "HfHubHTTPError",            # 服务器错误、代理拦截等。
    "GatedRepoError",            # 需要授权的仓库。
    "RepositoryNotFoundError",
    "EntryNotFoundError",
)


def _model_fetch_error_types() -> tuple[type[BaseException], ...]:
    try:
        from huggingface_hub import errors as hf
    except ImportError:
        types: tuple[type[BaseException], ...] = ()
    else:
        types = tuple(t for t in (getattr(hf, n, None) for n in _HF_ERROR_NAMES)
                      if isinstance(t, type) and issubclass(t, BaseException))
    return types + (ConnectionError, TimeoutError)


@contextlib.contextmanager
def model_download_guard(model_ref: str):
    """将权重获取失败转为环境缺失（退出码 4）。

模型不随包分发，首次需从 Hugging Face 下载。离线、代理或服务故障不应误报内部错误；仅匹配下载相关异常，推理阶段的真正缺陷继续向外传播。"""
    try:
        yield
    except CliError:
        raise
    except _model_fetch_error_types() as e:
        raise CliError(
            EXIT_DEPS, "stt-model-unavailable",
            f"无法获取 STT 模型 '{model_ref}'：{type(e).__name__}: {e}",
            hint="首次转录需要联网下载模型。"
                 "离线使用前，请联网并使用相同 --model 运行一次以建立缓存，"
                 "再重新运行。缓存位置和状态可通过 'analysis-video doctor' 查看。",
        ) from e


def build_source(kind: str, *, path: str | None = None, track: int | None = None,
                 format: str | None = None, language: str | None = None,
                 n_cues: int = 0, coverage: float = 0.0,
                 span: tuple[float, float] | list[float] | None = None,
                 notes: list[str] | None = None) -> dict:
    """统一记录转录来源，所有键始终存在。

language 表示实际文本语言；target_language 表示用户要求或系统默认语言，由了解请求的调用方通过 mark_target_language 填充。source.kind 已区分字幕声明语言与 Whisper 检测语言，无需另建重复字段。

记录字幕性质与来源，便于区分人工、自动、forced 和模型推断结果。非字幕来源也明确填 n_cues=0、coverage=0，避免消费者猜测字段。notes 累积拒绝、清理和回退原因，不能只写 stderr 后丢失追溯依据。"""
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
    """无可转录内容时返回符合完整模式的空结果。统一经 build_result 组装；notes 同时保留此前字幕拒绝原因和无音轨原因。"""
    return build_result("", [], [], backend="none", device="none", model="none",
                        source=build_source("none", notes=notes))


def add_notes(result: dict, notes: list[str]) -> dict:
    """将选择阶梯累积的原因附入结果。后端不知道为何被调用，调用方在此统一添加，避免分散操作来源字段。"""
    result["source"]["notes"].extend(notes)
    return result


def mark_target_language(result: dict, target: str | None,
                         requested: bool = True) -> bool:
    """记录目标语言并报告与实际语言是否不符，返回布尔判定。

区分用户显式请求与系统默认，以免将默认语言与正确转录不一致误解为识别失败。语言等价规则由 stt.lang 统一处理，不能直接比较字符串。只报告，不翻译；原对白必须保留以核对画面和时间。任一语言未知时不声称不匹配。"""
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
