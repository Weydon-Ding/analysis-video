"""Apple Silicon 首选的 MLX/Metal 后端，tiny 模型曾实测达到 37.6 倍实时速度。"""
import numpy as np

from .base import build_result, build_source, model_download_guard

MODEL_REPOS = {
    "tiny": "mlx-community/whisper-tiny",
    "base": "mlx-community/whisper-base-mlx",
    "small": "mlx-community/whisper-small-mlx",
    "medium": "mlx-community/whisper-medium-mlx",
    "large": "mlx-community/whisper-large-v3-mlx",
    "turbo": "mlx-community/whisper-turbo",
}


def model_repo(model_size: str) -> str:
    """获取模型的 Hugging Face 仓库，亦供 doctor 检查缓存。"""
    return MODEL_REPOS[model_size]


def transcribe(audio: np.ndarray, model_size: str, language: str | None = None) -> dict:
    import mlx_whisper

    repo = model_repo(model_size)
    with model_download_guard(repo):
        result = mlx_whisper.transcribe(
            audio, path_or_hf_repo=repo, word_timestamps=True, language=language,
        )
    segments = [
        {"start": float(s["start"]), "end": float(s["end"]), "text": s["text"].strip()}
        for s in result["segments"]
    ]
    words = [
        {"word": w["word"].strip(), "start": float(w["start"]), "end": float(w["end"])}
        for s in result["segments"] for w in s.get("words", [])
    ]
    # 保留语言：显式指定时为该值，否则为模型检测值，以便从产物追查语言选择。source.kind 已区分检测与声明。
    return build_result(result["text"], segments, words,
                        backend="mlx", device="metal", model=repo,
                        source=build_source("whisper", language=result["language"]))
