"""A line edit that records a key combination."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QLineEdit

from core.hotkeys import MODIFIERS, parse_hotkey

_QT_MODIFIERS = {
    "ctrl": Qt.KeyboardModifier.ControlModifier,
    "shift": Qt.KeyboardModifier.ShiftModifier,
    "alt": Qt.KeyboardModifier.AltModifier,
    "cmd": Qt.KeyboardModifier.MetaModifier,
}
_QT_KEYS = {
    Qt.Key.Key_Pause: "pause", Qt.Key.Key_Space: "space", Qt.Key.Key_Insert: "insert",
    Qt.Key.Key_Delete: "delete", Qt.Key.Key_Home: "home", Qt.Key.Key_End: "end",
    Qt.Key.Key_PageUp: "page_up", Qt.Key.Key_PageDown: "page_down", Qt.Key.Key_Up: "up",
    Qt.Key.Key_Down: "down", Qt.Key.Key_Left: "left", Qt.Key.Key_Right: "right",
    Qt.Key.Key_Return: "enter", Qt.Key.Key_Enter: "enter", Qt.Key.Key_Backspace: "backspace",
    Qt.Key.Key_Tab: "tab", Qt.Key.Key_Backtab: "tab", Qt.Key.Key_Escape: "esc",
    Qt.Key.Key_ScrollLock: "scroll_lock", Qt.Key.Key_CapsLock: "caps_lock",
    Qt.Key.Key_NumLock: "num_lock", Qt.Key.Key_Menu: "menu",
}
# Keys that may be used alone: pressing them does not type anything.
_STANDALONE = {"pause", "scroll_lock", "insert"} | {f"f{n}" for n in range(1, 25)}


def combo_from_event(key: int, native_vk: int, modifiers) -> str | None:
    """Hotkey string for a Qt key press, or None if it cannot be a hotkey."""
    if native_vk == 0x03:  # Ctrl+Pause arrives as "Break"
        name, named = "pause", True
    elif key in _QT_KEYS:
        name, named = _QT_KEYS[key], True
    elif Qt.Key.Key_F1 <= key <= Qt.Key.Key_F24:
        name, named = f"f{key - Qt.Key.Key_F1 + 1}", True
    else:
        # The virtual key is the same whatever layout is active; Qt's key is not.
        code = native_vk if chr(native_vk & 0x7F).isalnum() and native_vk < 128 else key
        char = chr(code).lower() if code < 128 else ""
        if not char.isalnum():
            return None
        name, named = char, False
    held = [m for m in MODIFIERS if modifiers & _QT_MODIFIERS[m]]
    if name not in _STANDALONE and not {"ctrl", "alt", "cmd"} & set(held):
        return None  # it would fire during normal typing
    parts = [f"<{m}>" for m in held] + [f"<{name}>" if named else name]
    return "+".join(parts)


def pretty(combo: str) -> str:
    if not combo:
        return ""
    hotkey = parse_hotkey(combo)
    names = [m for m in MODIFIERS if m in hotkey.modifiers] + [hotkey.key]
    return " + ".join("Win" if n == "cmd" else n.replace("_", " ").title() for n in names)


class HotkeyEdit(QLineEdit):
    """Focus it and press a combination. Backspace or Delete disables the hotkey."""

    recording = Signal(bool)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._combo = ""
        self.setReadOnly(True)
        self.setPlaceholderText("не назначено")
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)

    def combo(self) -> str:
        return self._combo

    def set_combo(self, combo: str) -> None:
        self._combo = combo
        self.setText(pretty(combo))

    def focusInEvent(self, event) -> None:
        super().focusInEvent(event)
        self.recording.emit(True)

    def focusOutEvent(self, event) -> None:
        super().focusOutEvent(event)
        self.recording.emit(False)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        key = event.key()
        modifiers = event.modifiers() & ~Qt.KeyboardModifier.KeypadModifier
        if modifiers in (Qt.KeyboardModifier.NoModifier, Qt.KeyboardModifier.ShiftModifier):
            if key in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab, Qt.Key.Key_Escape):
                super().keyPressEvent(event)  # keep keyboard navigation working
                return
        if modifiers == Qt.KeyboardModifier.NoModifier and key in (
            Qt.Key.Key_Backspace, Qt.Key.Key_Delete,
        ):
            self.set_combo("")
            return
        combo = combo_from_event(key, event.nativeVirtualKey(), modifiers)
        if combo:
            self.set_combo(combo)
        event.accept()
