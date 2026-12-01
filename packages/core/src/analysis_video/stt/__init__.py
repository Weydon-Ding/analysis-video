"""按平台选择 STT：Apple Silicon 优先 mlx-whisper/Metal，NVIDIA 使用 faster-whisper/CUDA float16，其余使用 CPU int8。可通过 --stt-backend 或 ANALYSIS_VIDEO_STT 覆盖。

后端为可选依赖，未安装是一种能力状态；只有确实需要语音转录时才报错。doctor 报告可用能力，不因可选后端缺失而把可正常处理字幕的环境判为损坏。"""
import os
import platform
import sys
from importlib.util import find_spec
from pathlib import Path

from ..errors import EXIT_DEPS, EXIT_INPUT, CliError
from ..installation import requirement
from .base import DEFAULT_MODEL

# 后端名与用于检测安装情况的导入名集中映射，避免分散定义不一致。
MODULES = {"mlx": "mlx_whisper", "faster-whisper": "faster_whisper"}
BACKENDS = (*MODULES, "whisper-asr")

# extra 名称集中定义，确保 CLI 与 agent-guide 给出一致安装命令。
STT_EXTRA = "analysis-video[stt]"
STT_REQUIREMENT = requirement("stt")
INSTALL_COMMAND = f"pip install '{STT_REQUIREMENT}'"
# Keep optional-dependency installs on the same Git source as the core.
INSTALL_HINT = (f"uvx --from '{STT_REQUIREMENT}' analysis-video · "
                f"uv tool install '{STT_REQUIREMENT}' · "
                f"{INSTALL_COMMAND}，任选一种方式安装")


def preference() -> tuple[str, ...]:
    """返回平台偏好顺序，不检查安装状态。Apple Silicon 优先 MLX，其他平台优先 faster-whisper；用户主动安装的其他后端仍可作为后备。"""
    if sys.platform == "darwin" and platform.machine() == "arm64":
        return ("mlx", "faster-whisper")
    return ("faster-whisper", "mlx")


def installed_backends() -> tuple[str, ...]:
    """按偏好返回已安装后端；空元组是状态，不是错误。"""
    return tuple(name for name in preference() if find_spec(MODULES[name]))


def preferred_backend() -> str | None:
    """返回 auto 会选用的后端，没有则 None；供 doctor 查询能力，不在此抛异常。"""
    backends = installed_backends()
    return backends[0] if backends else None


def resolve_backend(override: str | None = None,
                    notes: list[str] | None = None) -> str:
    """确定真正用于转录的后端，只有此时缺后端才是错误。

notes 保存此前字幕候选不可用的原因，并附入错误 details，便于用户知道可通过提供字幕解决，避免在写转录前丢失回退依据。"""
    choice = override or os.environ.get("ANALYSIS_VIDEO_STT") or "auto"
    if choice not in ("auto", *BACKENDS):
        raise CliError(EXIT_INPUT, "stt-backend-unknown",
                       f"未知 STT 后端：{choice}",
                       hint=f"可用值：auto, {', '.join(BACKENDS)}")

    if choice == "auto":
        resolved = preferred_backend()
        if resolved is not None:
            return resolved
        raise CliError(EXIT_DEPS, "stt-backend-missing",
                       "未安装语音识别（STT）后端 — "
                       "此视频没有可用字幕，需要识别音频",
                       hint=f"{INSTALL_HINT}。将字幕文件（.srt/.vtt/.smi）放在视频旁，"
                            f"或通过 --transcript 指定，即可在没有语音后端时分析",
                       details={"notes": list(notes)} if notes else None)

    if choice == "whisper-asr":
        return choice
    if not find_spec(MODULES[choice]):
        raise CliError(EXIT_DEPS, "stt-backend-missing",
                       f"请求的 STT 后端 '{choice}'（{MODULES[choice]}）尚未"
                       f"安装",
                       hint=f"{INSTALL_HINT}。在 Apple Silicon 上使用 faster-whisper，"
                            f"需要 'analysis-video[stt-fwhisper]' 可选依赖；"
                            f"mlx 仅适用于 Apple Silicon",
                       details={"notes": list(notes)} if notes else None)
    return choice


def model_status(backend: str, model_size: str) -> dict:
    """离线检查模型仓库与缓存状态，供 doctor 判断当前是否能转录。cached=None 表示未知，不等于 False。"""
    repo = None
    if backend == "mlx":
        from . import backend_mlx
        repo = backend_mlx.model_repo(model_size)
    elif backend == "faster-whisper":
        from . import backend_fwhisper
        repo = backend_fwhisper.model_repo(model_size)

    cached: bool | None = None
    cache_dir: str | None = None
    try:
        from huggingface_hub import try_to_load_from_cache
        from huggingface_hub.constants import HF_HUB_CACHE
        cache_dir = str(HF_HUB_CACHE)
        if repo is not None:
            cached = isinstance(try_to_load_from_cache(repo, "config.json"), str)
    except Exception:
        pass
    return {"model": model_size, "repo": repo, "cached": cached, "cache_dir": cache_dir}


def cuda_available() -> bool:
    """CUDA 可用性统一由 faster-whisper 后端判断，包含 pip NVIDIA 库预加载；避免 doctor 与实际转录给出矛盾结果。后端未安装时返回 False。"""
    from . import backend_fwhisper
    return backend_fwhisper.cuda_available()


def transcribe_audio(media_path: Path, model_size: str = DEFAULT_MODEL,
                     backend: str | None = None, language: str | None = None, *,
                     asr_url: str | None = None, asr_timeout: float | None = None) -> dict:
    """从源媒体解码统一音频数组；本地后端直接识别，whisper-asr 上传临时 WAV。默认模型仅用于本地后端。"""
    from .. import media
    name = resolve_backend(backend)
    if name == "whisper-asr":
        from . import backend_asr
        backend_asr.configuration(asr_url, asr_timeout)
        audio = media.load_audio_mono16k(media_path)
        return backend_asr.transcribe(audio, language=language,
                                      url=asr_url, timeout=asr_timeout)
    audio = media.load_audio_mono16k(media_path)
    if name == "mlx":
        from . import backend_mlx
        return backend_mlx.transcribe(audio, model_size, language=language)
    from . import backend_fwhisper
    return backend_fwhisper.transcribe(audio, model_size, language=language)
