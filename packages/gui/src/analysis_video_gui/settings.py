"""应用设置的唯一入口，集中组织及应用标识，保证启动语言与 Session 布局使用同一存储。"""
from PySide6.QtCore import QSettings

ORG = "analysis-video"
APP = "gui"


def app_settings() -> QSettings:
    """显式传组织、应用及存储格式，可在 QApplication 前使用。遵循默认格式以便测试重定向设置，避免写入开发者真实配置；生产仍默认 NativeFormat。"""
    return QSettings(QSettings.defaultFormat(), QSettings.Scope.UserScope, ORG, APP)
