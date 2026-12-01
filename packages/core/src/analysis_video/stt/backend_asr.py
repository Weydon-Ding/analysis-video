"""whisper-asr-webservice /asr：上传临时 WAV，接收段落与词级时间戳。"""
import json
import math
import os
import tempfile
import uuid
import wave
from http.client import HTTPException
from urllib import error, parse, request

import numpy as np

from ..errors import EXIT_DEPS, EXIT_INPUT, CliError
from .base import build_result, build_source

BACKEND = "whisper-asr"
DEFAULT_TIMEOUT = 1800.0
MAX_RESPONSE_BYTES = 64 * 1024 * 1024


def configuration(url: str | None = None, timeout: float | None = None) -> tuple[str, float]:
    value = (url if url is not None else os.environ.get("ANALYSIS_VIDEO_ASR_URL", "")).strip()
    try:
        parts = parse.urlsplit(value)
        valid = (parts.scheme in ("http", "https") and parts.hostname
                 and not parts.username and not parts.password
                 and not parts.query and not parts.fragment and parts.port != 0
                 and not any(ch.isspace() or ord(ch) < 32 for ch in value))
    except ValueError:
        valid = False
    if not valid:
        raise CliError(EXIT_INPUT, "asr-url-invalid",
                       "请提供有效的 Whisper ASR 服务地址",
                       hint="通过 --asr-url 或 ANALYSIS_VIDEO_ASR_URL 设置 http(s) 地址；"
                            "可包含 /asr，不包含账号、密码、查询参数或片段")
    path = parts.path.rstrip("/")
    if not path.endswith("/asr"):
        path += "/asr"
    endpoint = parse.urlunsplit((parts.scheme, parts.netloc, path, "", ""))
    try:
        seconds = float(timeout if timeout is not None else
                        os.environ.get("ANALYSIS_VIDEO_ASR_TIMEOUT", DEFAULT_TIMEOUT))
        if not math.isfinite(seconds) or seconds <= 0:
            raise ValueError
    except (TypeError, ValueError):
        raise CliError(EXIT_INPUT, "asr-timeout-invalid", "ASR 超时必须是正的有限秒数") from None
    return endpoint, seconds


class _NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _upload(file, endpoint: str, timeout: float, language: str | None) -> dict:
    boundary = uuid.uuid4().hex
    prefix = (f'--{boundary}\r\nContent-Disposition: form-data; name="audio_file"; '
              'filename="audio.wav"\r\nContent-Type: audio/wav\r\n\r\n').encode()
    suffix = f"\r\n--{boundary}--\r\n".encode()
    file.seek(0, 2)
    size = file.tell()
    file.seek(0)

    def chunks():
        yield prefix
        while block := file.read(1024 * 1024):
            yield block
        yield suffix

    params = {"task": "transcribe", "output": "json",
              "encode": "true", "word_timestamps": "true"}
    if language:
        params["language"] = language
    headers = {"Content-Type": f"multipart/form-data; boundary={boundary}",
               "Content-Length": str(len(prefix) + size + len(suffix)),
               "Accept": "application/json"}
    key = os.environ.get("ANALYSIS_VIDEO_ASR_API_KEY", "")
    if key:
        if any(ord(ch) < 32 or ord(ch) > 126 for ch in key):
            raise CliError(EXIT_INPUT, "asr-key-invalid", "ASR API Key 含无效字符")
        headers["X-API-Key"] = key
    req = request.Request(endpoint + "?" + parse.urlencode(params),
                          data=chunks(), headers=headers, method="POST")
    try:
        with request.build_opener(_NoRedirect()).open(req, timeout=timeout) as response:
            raw = response.read(MAX_RESPONSE_BYTES + 1)
    except error.HTTPError as exc:
        status = exc.code
        exc.close()
        raise CliError(EXIT_DEPS, "asr-http-error", f"ASR 服务返回 HTTP {status}",
                       hint="检查服务地址、API Key、上传大小限制和服务端日志；不自动重试或切换后端",
                       details={"status": status}) from None
    except (error.URLError, OSError, HTTPException):
        raise CliError(EXIT_DEPS, "asr-unavailable", "无法连接 ASR 服务，或请求已超时",
                       hint="检查网络、服务运行状态和 --asr-timeout；不会回退到本地转录") from None
    if len(raw) > MAX_RESPONSE_BYTES:
        raise CliError(EXIT_INPUT, "asr-response-invalid", "ASR 响应超过 64 MiB")
    try:
        return json.loads(raw)
    except (ValueError, UnicodeDecodeError):
        raise CliError(EXIT_INPUT, "asr-response-invalid", "ASR 服务未返回有效 JSON") from None


# 新版服务返回语言全名，旧版通常返回 Whisper 语言代码。
_LANGUAGES = dict(pair.split(":", 1) for pair in (
    "english:en chinese:zh german:de spanish:es russian:ru korean:ko french:fr japanese:ja "
    "portuguese:pt turkish:tr polish:pl catalan:ca dutch:nl arabic:ar swedish:sv italian:it "
    "indonesian:id hindi:hi finnish:fi vietnamese:vi hebrew:he ukrainian:uk greek:el malay:ms "
    "czech:cs romanian:ro danish:da hungarian:hu tamil:ta norwegian:no thai:th urdu:ur "
    "croatian:hr bulgarian:bg lithuanian:lt latin:la maori:mi malayalam:ml welsh:cy slovak:sk "
    "telugu:te persian:fa latvian:lv bengali:bn serbian:sr azerbaijani:az slovenian:sl kannada:kn "
    "estonian:et macedonian:mk breton:br basque:eu icelandic:is armenian:hy nepali:ne mongolian:mn "
    "bosnian:bs kazakh:kk albanian:sq swahili:sw galician:gl marathi:mr punjabi:pa sinhala:si "
    "khmer:km shona:sn yoruba:yo somali:so afrikaans:af occitan:oc georgian:ka belarusian:be "
    "tajik:tg sindhi:sd gujarati:gu amharic:am yiddish:yi lao:lo uzbek:uz faroese:fo "
    "pashto:ps turkmen:tk nynorsk:nn maltese:mt sanskrit:sa luxembourgish:lb myanmar:my "
    "tibetan:bo tagalog:tl malagasy:mg assamese:as tatar:tt hawaiian:haw lingala:ln hausa:ha "
    "bashkir:ba javanese:jw sundanese:su cantonese:yue"
).split())
_LANGUAGES["haitian creole"] = "ht"


def _timed(item: dict, field: str) -> dict:
    start, end, text = item["start"], item["end"], item[field]
    if (isinstance(start, bool) or isinstance(end, bool)
            or not isinstance(start, (int, float)) or not isinstance(end, (int, float))
            or not math.isfinite(start) or not math.isfinite(end)
            or not 0 <= start <= end or not isinstance(text, str)):
        raise ValueError
    return {"start": float(start), "end": float(end), field: text.strip()}


def normalize_response(data: dict, endpoint: str) -> dict:
    try:
        if not isinstance(data, dict) or not isinstance(data.get("segments"), list):
            raise ValueError
        segments = [_timed(s, "text") for s in data["segments"]]
        for source, segment in zip(data["segments"], segments):
            if isinstance(source.get("speaker"), str):
                segment["speaker"] = source["speaker"]
        segments.sort(key=lambda s: s["start"])
        text = data.get("text", " ".join(s["text"] for s in segments))
        if not isinstance(text, str) or (text.strip() and not segments):
            raise ValueError
        raw_words = data.get("words")
        if raw_words is None:
            raw_words = [w for s in data["segments"] for w in (s.get("words") or [])]
        if not isinstance(raw_words, list):
            raise ValueError
        words = []
        omitted = 0
        for word in raw_words:
            if not isinstance(word, dict):
                raise ValueError
            if word.get("start") is None or word.get("end") is None:
                omitted += 1
                continue
            words.append(_timed(word, "word"))
        words.sort(key=lambda w: w["start"])
        language = data.get("language")
        if language is not None and not isinstance(language, str):
            raise ValueError
    except (KeyError, TypeError, ValueError, AttributeError):
        raise CliError(EXIT_INPUT, "asr-response-invalid",
                       "ASR JSON 缺少有效的分段时间戳或字段格式不正确",
                       hint="需要 /asr?output=json 的 segments[start,end,text]，不能仅返回全文") from None
    language = language.strip().lower() if language else None
    notes = ["模型由 whisper-asr-webservice 的 ASR_MODEL 配置，客户端不选择模型"]
    if omitted:
        notes.append(f"忽略 {omitted} 个缺少时间戳的词；对应文字仍保留在段落中")
    source = build_source("whisper", language=_LANGUAGES.get(language, language), notes=notes)
    source["endpoint"] = endpoint
    return build_result(text, segments, words, backend=BACKEND, device="remote",
                        model="server-configured", source=source)


def transcribe(audio: np.ndarray, language: str | None = None, *,
               url: str | None = None, timeout: float | None = None) -> dict:
    endpoint, seconds = configuration(url, timeout)
    with tempfile.TemporaryFile(suffix=".wav") as file:
        with wave.open(file, "wb") as wav:
            wav.setnchannels(1)
            wav.setsampwidth(2)
            wav.setframerate(16000)
            for pos in range(0, len(audio), 16000 * 60):
                block = np.clip(audio[pos:pos + 16000 * 60] * 32768, -32768, 32767)
                wav.writeframesraw(block.astype("<i2").tobytes())
        data = _upload(file, endpoint, seconds, language)
    return normalize_response(data, endpoint)
