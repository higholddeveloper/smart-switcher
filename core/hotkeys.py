"""Hotkey parsing and exact matching, independent of the keyboard layout.

pynput's GlobalHotKeys only checks that the required keys are down, so "<pause>"
would also fire on Shift+Pause. Here the set of modifiers must match exactly.
"""

from __future__ import annotations

import string
from collections.abc import Mapping
from dataclasses import dataclass

MODIFIERS = ("ctrl", "shift", "alt", "cmd")

_NAMED_KEYS = frozenset(
    "backspace caps_lock delete down end enter esc home left page_down page_up "
    "right space tab up insert menu num_lock pause print_screen scroll_lock".split()
) | {f"f{n}" for n in range(1, 25)}
_CHAR_KEYS = frozenset(string.ascii_lowercase + string.digits)


@dataclass(frozen=True)
class Hotkey:
    modifiers: frozenset[str]
    key: str


def parse_hotkey(text: str) -> Hotkey:
    """Parse "<ctrl>+<shift>+a". Raises ValueError."""
    modifiers: set[str] = set()
    keys: list[str] = []
    for part in text.lower().split("+"):
        part = part.strip()
        named = part.startswith("<") and part.endswith(">")
        name = part[1:-1] if named else part
        if named and name in MODIFIERS:
            modifiers.add(name)
        elif name in (_NAMED_KEYS if named else _CHAR_KEYS):
            keys.append(name)
        else:
            raise ValueError(f"unknown key {part!r} in hotkey {text!r}")
    if len(keys) != 1:
        raise ValueError(f"hotkey {text!r} needs exactly one non-modifier key")
    return Hotkey(frozenset(modifiers), keys[0])


class HotkeyMatcher:
    """Turns key presses into action names, once per press (no auto-repeat)."""

    def __init__(self, bindings: Mapping[str, str]) -> None:
        """``bindings`` maps an action name to a hotkey string ("" disables it)."""
        self._actions = {parse_hotkey(v): name for name, v in bindings.items() if v}
        self._down: set[str] = set()

    def press(self, key: str, modifiers: frozenset[str]) -> str | None:
        if key in self._down:
            return None
        self._down.add(key)
        return self._actions.get(Hotkey(frozenset(modifiers), key))

    def release(self, key: str) -> None:
        self._down.discard(key)
