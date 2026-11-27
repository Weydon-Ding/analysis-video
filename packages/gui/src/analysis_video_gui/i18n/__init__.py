"""GUI 本地化统一入口，使用 Python 目录避免新增 Qt .qm 编译流程。

所有显示文本经 tr；各语言按同一键并排维护；语言切换只经 Session.set_language，窗口响应 languageChanged 后 retranslate。"""
from PySide6.QtCore import QLocale

from ..settings import app_settings
from .catalog import CATALOG

# 语言代码与本语言名称并列，方便无法阅读当前界面的用户找到自己的语言。
LANGUAGES = (("zh", "中文"), ("en", "English"), ("ja", "日本語"))
CODES = tuple(code for code, _ in LANGUAGES)
DEFAULT = "en"          # 系统语言无法识别及缺失翻译时的最终回退。
SETTINGS_KEY = "language"

_current = DEFAULT


def current() -> str:
    return _current


def set_language(code: str) -> bool:
    """设置当前语言，确实改变时返回 True，供调用方决定是否重译。"""
    global _current
    # 兼容旧版保存或调用的韩语界面选项，统一迁移到中文。
    code = "zh" if code == "ko" else code
    if code not in CODES or code == _current:
        return False
    _current = code
    return True


def _system_language() -> str | None:
    """从系统 UI 语言偏好中选择首个支持项。使用 uiLanguages 而非日期数字格式的 name，忽略标签中的文字和地区后缀。"""
    for tag in QLocale.system().uiLanguages():
        code = tag.split("-")[0].lower()
        if code in CODES:
            return code
    return None


def init() -> str:
    """启动语言顺序：用户上次选择、系统 UI 语言、英语默认值。需能在 QApplication 创建前执行，以便本地化命令帮助和启动错误。"""
    global _current
    settings = app_settings()
    saved = settings.value(SETTINGS_KEY)
    if saved == "ko":
        saved = "zh"
        settings.setValue(SETTINGS_KEY, saved)
        settings.sync()
    if isinstance(saved, str) and saved in CODES:
        _current = saved
    else:
        _current = _system_language() or DEFAULT
    return _current


def has(key: str) -> bool:
    """判断键是否存在，供显示流水线产生的开放值集合。"""
    return key in CATALOG


def tr(key: str, **kwargs) -> str:
    """按当前语言查键并用 str.format 填参数。翻译缺失回退默认语言，未知键原样显示，以便发现遗漏；完整性由测试保证。"""
    entry = CATALOG.get(key)
    if entry is None:
        return key
    text = entry.get(_current) or entry.get(DEFAULT) or key
    return text.format(**kwargs) if kwargs else text


def native_name(code: str) -> str:
    return dict(LANGUAGES).get(code, code)
