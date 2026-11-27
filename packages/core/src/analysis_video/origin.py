"""按需解析视频来源：原始网页 URL 与绝对路径，不保存到 metadata，也不访问网络。

来源是文件周边信息，不属于分析过程；按需读取可避免升级数据格式而使旧分析失效。先查旁挂 info.json（yt-dlp 下载时留下，成本低），再查容器元数据。两者都无有效 URL 时返回 None，绝不猜测，因为 GUI 会用它打开浏览器。任何输入都不能抛异常，损坏的来源信息不应阻止窗口显示。

使用 origin 命名，避免与已有转录 source 和视频 source.file 混淆。"""
import json
from pathlib import Path
from urllib.parse import urlsplit

import av

# yt-dlp --write-info-json 的扩展名，也可能附在完整视频文件名后。
INFO_JSON_SUFFIX = ".info.json"
# 依次读取网页地址、原始请求地址、媒体直链；最后一种可能是会过期的 CDN 地址。
INFO_JSON_KEYS = ("webpage_url", "original_url", "url")
# 容器依次查 PURL、comment、WWW；PURL 为专用来源字段，部分 MP4 混流器仅保留 comment。
CONTAINER_KEYS = ("PURL", "comment", "WWW")
# 允许浏览器打开的协议白名单，见 _as_url。
SAFE_SCHEMES = ("http", "https")

# url_from 的取值集中定义，避免 GUI 对来源分支的识别与生成方不一致。
FROM_INFO_JSON = "info-json"
FROM_CONTAINER = "container"


def _as_url(value: object) -> str | None:
    """验证值本身是否为可安全交给浏览器的 URL，否则返回 None。

仅允许 http/https 且必须有主机名；拒绝空白、嵌在句子中的地址，以及缺少协议的值。不能使用危险协议黑名单，也不能猜测补全地址。"""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text or any(ch.isspace() or ord(ch) < 0x20 or ord(ch) == 0x7f for ch in text):
        return None
    try:
        parts = urlsplit(text)
    except ValueError:
        # urlsplit 也可能因损坏的 IPv6 等输入抛异常；宁可不显示 URL，也不能阻止窗口打开。
        return None
    if parts.scheme.lower() not in SAFE_SCHEMES or not parts.netloc:
        return None
    return text


def _info_json_paths(video: Path) -> list[Path]:
    """生成视频旁的 info.json 候选，与字幕旁挂规则使用相同的文件名主干顺序。

完整文件名加后缀优先于去扩展名后的主干，避免同名不同格式视频混用来源。不复用字幕候选函数，因为其语言、格式和 forced 策略不适用于来源文件。用 parent / name，避免无名称路径使 with_name 抛异常。"""
    names = dict.fromkeys((video.name + INFO_JSON_SUFFIX,
                           video.stem + INFO_JSON_SUFFIX))
    return [video.parent / name for name in names]


def _url_from_info_json(video: Path) -> str | None:
    """从 info.json 读取 URL，缺失或损坏时返回 None。"""
    for path in _info_json_paths(video):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            # 统一处理文件缺失、权限、JSON 与编码错误；这些情况都表示该文件无法提供来源。
            continue
        if not isinstance(data, dict):
            continue          # 顶层为数组或数字时，不是预期的 yt-dlp 对象。
        for key in INFO_JSON_KEYS:
            url = _as_url(data.get(key))
            if url is not None:
                return url
    return None


def _url_from_container(video: Path) -> str | None:
    """从容器元数据读取 URL，打不开时返回 None。键名忽略大小写，因为 MKV、MP4 混流器可能分别写 COMMENT、comment。"""
    try:
        with av.open(str(video)) as container:
            meta = dict(container.metadata or {})
    except (OSError, ValueError, av.FFmpegError):
        # 文件缺失、媒体无效或解复用失败均视为来源未知；视频有效性由流水线阶段负责验证。
        return None
    lowered = {str(key).lower(): value for key, value in meta.items()}
    for key in CONTAINER_KEYS:
        url = _as_url(lowered.get(key.lower()))
        if url is not None:
            return url
    return None


def _absolute(video: Path) -> str:
    """显示路径与 manifest 一样使用 resolve，以便符号链接指向的同一视频具有一致表示。

这不同于输出目录命名：输出应留在用户指定路径旁。若 resolve 因网络挂载等失败，退回不访问文件系统的 absolute，避免路径显示阻止窗口打开。"""
    try:
        return str(video.resolve())
    except OSError:
        return str(video.absolute())


def resolve(video: Path) -> dict:
    """返回视频来源对象：path 为始终填写的绝对路径；url 为网页地址或 None；url_from 为 FROM_INFO_JSON、FROM_CONTAINER 或 None。

info.json 命中后不再打开容器，减少 GUI 绘制时的解复用开销。"""
    url = _url_from_info_json(video)
    if url is not None:
        return {"path": _absolute(video), "url": url, "url_from": FROM_INFO_JSON}
    url = _url_from_container(video)
    return {"path": _absolute(video), "url": url,
            "url_from": FROM_CONTAINER if url is not None else None}
