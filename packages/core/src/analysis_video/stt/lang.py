"""语言代码格式、等价判断与系统语言解析的唯一来源。

旁挂字幕和 Whisper 常用两字母代码，容器常用三字母代码。统一比较避免相同语言因来源不同被判不符。这里不维护完整 ISO 对照表，仅使用前缀近似；其局限见 matches。结果只影响字幕排序，不直接淘汰候选。"""
import os
import re
from collections.abc import Mapping

# 按 LC_ALL、LC_MESSAGES、LANG、LANGUAGE 优先级读取，第一个已设置值决定结果。
_LOCALE_VARS = ("LC_ALL", "LC_MESSAGES", "LANG", "LANGUAGE")
# 去掉编码、变体和 LANGUAGE 列表后缀，只取第一个分隔符之前的语言名。
_LOCALE_TAIL = re.compile(r"[.@:]")
# C/POSIX 表示不假定语言，不能当成语言代码。
_NEUTRAL_LOCALES = ("", "c", "posix")


def normalize(tag: str | None) -> str | None:
    """仅规范格式：转小写、下划线改连字符，空值为 None。

不转换 ko 与 kor 等标准差异，source.language 应忠实记录来源声明；是否等价由 matches 判断。地区标签也用小写，满足项目比较与记录需求。"""
    if not tag:
        return None
    return tag.strip().replace("_", "-").lower() or None


def matches(tag: str | None, want: str | None) -> bool:
    """判断语言是否匹配，任一缺失则 False。接受相同代码、相同主标签，以及两字母与三字母的前缀近似。

忽略地区和文字变体。近似无法覆盖所有 ISO 639-2/B 别名，也可能将 bo 与 bos 等无关代码误配；仅用于候选排序，不因此淘汰字幕，最终可用性由内容验证决定。"""
    a, b = normalize(tag), normalize(want)
    if a is None or b is None:
        return False
    if a == b:
        return True
    primary_a, primary_b = a.split("-")[0], b.split("-")[0]
    if primary_a == primary_b:
        return True
    short, long_ = sorted((primary_a, primary_b), key=len)
    return len(short) == 2 and len(long_) == 3 and long_.startswith(short)


def from_locale(env: Mapping[str, str] | None = None) -> str | None:
    """从环境解析系统主语言，C/POSIX 或未设置时返回 None。

直接读取环境变量，避免 getlocale 受进程当前状态影响，也不调用会改变全局数字日期格式的 setlocale。支持测试注入环境。第一个已设置变量即决定结果，若为 C 就不能继续从低优先级变量取语言。无系统语言是正常状态，表示不按目标语言筛选。"""
    env = os.environ if env is None else env
    for var in _LOCALE_VARS:
        value = (env.get(var) or "").strip()
        if not value:
            continue
        primary = _LOCALE_TAIL.split(value, 1)[0].replace("_", "-").split("-")[0].lower()
        return None if primary in _NEUTRAL_LOCALES else primary
    return None
