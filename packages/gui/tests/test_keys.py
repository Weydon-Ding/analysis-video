"""合成韩语输入事件验证物理快捷键：key 可能为韩文字母或 unknown，仍须按原生位置工作。"""
import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QKeyEvent

from analysis_video_gui.keys import NATIVE_FIELD, NATIVE_KEYCODES, physical_key

HANGUL = 0x314F   # U+314F 是韩语布局中 K 物理位置产生的字符，保留此测试值。
UNKNOWN = int(Qt.Key.Key_unknown)


def _native_of(qt_key) -> int:
    """查找本平台对应 Qt.Key 的原生键码。"""
    return next(code for code, k in NATIVE_KEYCODES.items() if k == qt_key)


def _ev(key: int, at, mods=Qt.KeyboardModifier.NoModifier, text="") -> QKeyEvent:
    """合成按下 at 位置、但 OS 返回 key 字符的事件。"""
    code = _native_of(at)
    scan = code if NATIVE_FIELD == "nativeScanCode" else 0
    virt = code if NATIVE_FIELD == "nativeVirtualKey" else 0
    return QKeyEvent(QKeyEvent.Type.KeyPress, key, mods, scan, virt, 0, text, False, 1)


# 覆盖全局与时间线实际使用的全部键位。
SHORTCUT_KEYS = [
    Qt.Key.Key_Space, Qt.Key.Key_K, Qt.Key.Key_J, Qt.Key.Key_L, Qt.Key.Key_M,
    Qt.Key.Key_N, Qt.Key.Key_G, Qt.Key.Key_R, Qt.Key.Key_F,
    Qt.Key.Key_V, Qt.Key.Key_H, Qt.Key.Key_Z,
    Qt.Key.Key_Comma, Qt.Key.Key_Period, Qt.Key.Key_Slash,
    Qt.Key.Key_Home, Qt.Key.Key_End, Qt.Key.Key_Escape,
    Qt.Key.Key_Left, Qt.Key.Key_Right, Qt.Key.Key_Up, Qt.Key.Key_Down,
    *[getattr(Qt.Key, f"Key_{d}") for d in range(10)],
]


@pytest.mark.parametrize("key", SHORTCUT_KEYS, ids=lambda k: k.name)
@pytest.mark.parametrize("delivered", [HANGUL, UNKNOWN], ids=["jamo", "unknown"])
def test_hangul_input_falls_back_to_the_pressed_position(key, delivered, qapp):
    """非拉丁或未知字符按原生键码回退。"""
    assert physical_key(_ev(delivered, key, text="\u314f")) == key


def test_latin_layout_keeps_the_printed_letter(qapp):
    """AZERTY/Dvorak 的有效拉丁字符优先，不能按 QWERTY 位置改写用户实际按下的字母。"""
    assert physical_key(_ev(Qt.Key.Key_A, Qt.Key.Key_Q, text="a")) == Qt.Key.Key_A


@pytest.mark.parametrize("delivered,folded", [
    (Qt.Key.Key_Less, Qt.Key.Key_Comma),
    (Qt.Key.Key_Greater, Qt.Key.Key_Period),
    (Qt.Key.Key_Question, Qt.Key.Key_Slash),
])
def test_shift_variants_fold_to_the_unshifted_key(delivered, folded, qapp):
    """Shift 标点归一到基本键，Shift 状态单独读取。"""
    ev = _ev(delivered, folded, mods=Qt.KeyboardModifier.ShiftModifier)
    assert physical_key(ev) == folded


def test_unmapped_position_passes_the_key_through(qapp):
    """未映射键位保留原值，不触发快捷键。"""
    ev = QKeyEvent(QKeyEvent.Type.KeyPress, HANGUL, Qt.KeyboardModifier.NoModifier,
                   0xFFFF, 0xFFFF, 0, "\u314f", False, 1)
    assert physical_key(ev) == HANGUL


def test_synthetic_events_without_native_codes_still_work(qapp):
    """无原生码的 QTest/自动化事件仍可按字符处理。"""
    ev = QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_Space,
                   Qt.KeyboardModifier.NoModifier, "")
    assert physical_key(ev) == Qt.Key.Key_Space


def test_keycode_table_is_a_bijection():
    """原生码不可重复映射到不同快捷键。"""
    from analysis_video_gui.keys import _KEY_TABLE

    for column, what in ((1, "macOS kVK"), (2, "Windows VK"), (3, "X11 keycode")):
        codes = [row[column] for row in _KEY_TABLE]
        assert len(set(codes)) == len(codes), f"{what} 映射存在重复键码"
    keys = [row[0] for row in _KEY_TABLE]
    assert len(set(keys)) == len(keys), "同一 Qt.Key 出现两次"
    assert set(SHORTCUT_KEYS) <= set(keys), "映射缺少快捷键使用的键位"
