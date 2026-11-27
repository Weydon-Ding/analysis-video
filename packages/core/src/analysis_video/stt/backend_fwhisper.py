"""faster-whisper/CTranslate2 后端：CUDA 使用 float16，否则 CPU int8。[cuda] 的 NVIDIA pip wheel 即可提供库，无需系统 CUDA 安装。"""
import ctypes
import glob
import os
import sys

import numpy as np

from .base import build_result, build_source, model_download_guard


def _preload_cuda_libs() -> None:
    """在 ctranslate2 加载前显式预加载 pip NVIDIA cublas/cudnn 库；运行后修改 LD_LIBRARY_PATH 无效，因此使用 ctypes RTLD_GLOBAL。未安装或无 GPU 时跳过。"""
    if sys.platform == "darwin":
        return
    try:
        import nvidia.cublas.lib as cublas_lib
        import nvidia.cudnn.lib as cudnn_lib
    except ImportError:
        return
    for mod in (cublas_lib, cudnn_lib):
        d = os.path.dirname(mod.__file__)
        if sys.platform == "win32":
            os.add_dll_directory(d)
        else:
            for so in sorted(glob.glob(os.path.join(d, "*.so*"))):
                try:
                    ctypes.CDLL(so, mode=ctypes.RTLD_GLOBAL)
                except OSError:
                    pass


def cuda_available() -> bool:
    """统一公开 CUDA 可用性判定，供 doctor 复用，确保不会绕过 NVIDIA 库预加载。"""
    try:
        _preload_cuda_libs()
        from ctranslate2 import get_cuda_device_count
        return get_cuda_device_count() > 0
    except Exception:
        return False


def model_repo(model_size: str) -> str | None:
    """查询模型的 Hugging Face 仓库，供 doctor 检查缓存。映射读取上游 faster_whisper.utils._MODELS，缺失时返回 None，不维护可能过期的副本。"""
    try:
        from faster_whisper.utils import _MODELS
        return _MODELS.get(model_size)
    except Exception:
        return None


def transcribe(audio: np.ndarray, model_size: str, language: str | None = None,
               device: str = "auto", compute_type: str | None = None) -> dict:
    from faster_whisper import WhisperModel

    if device == "auto":
        device = "cuda" if cuda_available() else "cpu"
    elif device == "cuda":
        _preload_cuda_libs()
    if compute_type is None:
        compute_type = "float16" if device == "cuda" else "int8"

    # 构造函数获取模型权重，下载失败由 base 转换为退出码 4。
    with model_download_guard(model_repo(model_size) or model_size):
        model = WhisperModel(model_size, device=device, compute_type=compute_type)
    # info 中的语言检测已在 transcribe 返回前完成，不同于延迟消费的分段生成器。
    segments_iter, info = model.transcribe(audio, word_timestamps=True, language=language)

    segments, words, texts = [], [], []
    for seg in segments_iter:
        segments.append({"start": float(seg.start), "end": float(seg.end), "text": seg.text.strip()})
        texts.append(seg.text)
        for w in seg.words or []:
            words.append({"word": w.word.strip(), "start": float(w.start), "end": float(w.end)})

    # 必须保存检测语言；不保存未使用且后端不统一提供的置信度字段，保持来源模式一致。
    return build_result("".join(texts), segments, words,
                        backend="faster-whisper", device=device, model=model_size,
                        source=build_source("whisper", language=info.language))
