"""物理键解释，保证非拉丁输入法下快捷键可用。

QKeyEvent.key 返回布局产生的字符，不一定是物理键；macOS 韩语布局直接返回韩文字母，普通 QShortcut 也不会为无 Command 的单键自动回退拉丁键。

优先使用可用 ASCII 或方向键等具名键，尊重 AZERTY/Dvorak 的字面布局；否则按平台原生键码回退到 QWERTY 物理位置。各平台键码来源由下方映射定义，Shift 单独读取 modifiers。"""
import sys

from PySide6.QtCore import Qt

# 将 Shift 标点变体归一到基本键，修饰状态单独读取 modifiers。
_SHIFTED = {
    Qt.Key.Key_Less: Qt.Key.Key_Comma,
    Qt.Key.Key_Greater: Qt.Key.Key_Period,
    Qt.Key.Key_Question: Qt.Key.Key_Slash,
}

# 每行对应同一物理键的 Qt、macOS、Windows、X11 代码，集中维护防止漂移。
_KEY_TABLE = (
    (Qt.Key.Key_A, 0x00, 0x41, 38),
    (Qt.Key.Key_B, 0x0B, 0x42, 56),
    (Qt.Key.Key_C, 0x08, 0x43, 54),
    (Qt.Key.Key_D, 0x02, 0x44, 40),
    (Qt.Key.Key_E, 0x0E, 0x45, 26),
    (Qt.Key.Key_F, 0x03, 0x46, 41),
    (Qt.Key.Key_G, 0x05, 0x47, 42),
    (Qt.Key.Key_H, 0x04, 0x48, 43),
    (Qt.Key.Key_I, 0x22, 0x49, 31),
    (Qt.Key.Key_J, 0x26, 0x4A, 44),
    (Qt.Key.Key_K, 0x28, 0x4B, 45),
    (Qt.Key.Key_L, 0x25, 0x4C, 46),
    (Qt.Key.Key_M, 0x2E, 0x4D, 58),
    (Qt.Key.Key_N, 0x2D, 0x4E, 57),
    (Qt.Key.Key_O, 0x1F, 0x4F, 32),
    (Qt.Key.Key_P, 0x23, 0x50, 33),
    (Qt.Key.Key_Q, 0x0C, 0x51, 24),
    (Qt.Key.Key_R, 0x0F, 0x52, 27),
    (Qt.Key.Key_S, 0x01, 0x53, 39),
    (Qt.Key.Key_T, 0x11, 0x54, 28),
    (Qt.Key.Key_U, 0x20, 0x55, 30),
    (Qt.Key.Key_V, 0x09, 0x56, 55),
    (Qt.Key.Key_W, 0x0D, 0x57, 25),
    (Qt.Key.Key_X, 0x07, 0x58, 53),
    (Qt.Key.Key_Y, 0x10, 0x59, 29),
    (Qt.Key.Key_Z, 0x06, 0x5A, 52),

    (Qt.Key.Key_0, 0x1D, 0x30, 19),
    (Qt.Key.Key_1, 0x12, 0x31, 10),
    (Qt.Key.Key_2, 0x13, 0x32, 11),
    (Qt.Key.Key_3, 0x14, 0x33, 12),
    (Qt.Key.Key_4, 0x15, 0x34, 13),
    (Qt.Key.Key_5, 0x17, 0x35, 14),
    (Qt.Key.Key_6, 0x16, 0x36, 15),
    (Qt.Key.Key_7, 0x1A, 0x37, 16),
    (Qt.Key.Key_8, 0x1C, 0x38, 17),
    (Qt.Key.Key_9, 0x19, 0x39, 18),

    (Qt.Key.Key_Minus, 0x1B, 0xBD, 20),         # VK_OEM_MINUS
    (Qt.Key.Key_Equal, 0x18, 0xBB, 21),         # VK_OEM_PLUS
    (Qt.Key.Key_BracketLeft, 0x21, 0xDB, 34),   # VK_OEM_4
    (Qt.Key.Key_BracketRight, 0x1E, 0xDD, 35),  # VK_OEM_6
    (Qt.Key.Key_Backslash, 0x2A, 0xDC, 51),     # VK_OEM_5
    (Qt.Key.Key_Semicolon, 0x29, 0xBA, 47),     # VK_OEM_1
    (Qt.Key.Key_Apostrophe, 0x27, 0xDE, 48),    # VK_OEM_7
    (Qt.Key.Key_QuoteLeft, 0x32, 0xC0, 49),     # VK_OEM_3
    (Qt.Key.Key_Comma, 0x2B, 0xBC, 59),         # VK_OEM_COMMA
    (Qt.Key.Key_Period, 0x2F, 0xBE, 60),        # VK_OEM_PERIOD
    (Qt.Key.Key_Slash, 0x2C, 0xBF, 61),         # VK_OEM_2

    (Qt.Key.Key_Escape, 0x35, 0x1B, 9),
    (Qt.Key.Key_Tab, 0x30, 0x09, 23),
    (Qt.Key.Key_Backspace, 0x33, 0x08, 22),
    (Qt.Key.Key_Return, 0x24, 0x0D, 36),
    (Qt.Key.Key_Space, 0x31, 0x20, 65),
    (Qt.Key.Key_Home, 0x73, 0x24, 110),
    (Qt.Key.Key_End, 0x77, 0x23, 115),
    (Qt.Key.Key_PageUp, 0x74, 0x21, 112),
    (Qt.Key.Key_PageDown, 0x79, 0x22, 117),
    (Qt.Key.Key_Left, 0x7B, 0x25, 113),
    (Qt.Key.Key_Up, 0x7E, 0x26, 111),
    (Qt.Key.Key_Right, 0x7C, 0x27, 114),
    (Qt.Key.Key_Down, 0x7D, 0x28, 116),
)

# 按平台选择 QKeyEvent 原生访问器及代码映射。
if sys.platform == "darwin":
    _COLUMN, NATIVE_FIELD = 1, "nativeVirtualKey"
elif sys.platform == "win32":
    _COLUMN, NATIVE_FIELD = 2, "nativeVirtualKey"
else:
    _COLUMN, NATIVE_FIELD = 3, "nativeScanCode"

# 本平台原生键码到 Qt.Key 的映射，也是测试合成物理按键的唯一来源。
NATIVE_KEYCODES = {row[_COLUMN]: row[0] for row in _KEY_TABLE}

# 方向键、Home 等不产生字符，与输入布局无关。
_NAMED = frozenset(row[0] for row in _KEY_TABLE if row[0] > Qt.Key.Key_AsciiTilde)


def physical_key(ev) -> int:
    """从事件获取与输入法无关的键。返回去掉 Shift 变体的 Qt.Key，修饰键由调用方读取；无法解释时保留 ev.key，未映射快捷键自然不执行。"""
    key = _SHIFTED.get(ev.key(), ev.key())
    if Qt.Key.Key_Space <= key <= Qt.Key.Key_AsciiTilde or key in _NAMED:
        return key
    return NATIVE_KEYCODES.get(getattr(ev, NATIVE_FIELD)(), key)
