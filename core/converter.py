"""Text conversion between EN, RU and UA keyboard layouts.

A character is converted by finding the physical key (and Shift state) that
produces it in the source layout and taking what the same key produces in the
target layout. Tables follow the Windows layouts "US", "Russian" and
"Ukrainian (Enhanced)".

One deliberate difference: Windows types ґ/Ґ with AltGr+Г and puts "\\" and "/"
on the backslash key. Here the backslash key gives ґ/Ґ, so that ґ survives a
round trip through EN.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from core.config import Layout

# Same key order in every string: number row, then the q, a and z rows;
# first all keys without Shift, then all keys with Shift.
_KEYS: dict[Layout, str] = {
    Layout.EN: (
        "`1234567890-=" "qwertyuiop[]" "asdfghjkl;'\\" "zxcvbnm,./"
        "~!@#$%^&*()_+" "QWERTYUIOP{}" 'ASDFGHJKL:"|' "ZXCVBNM<>?"
    ),
    Layout.RU: (
        "ё1234567890-=" "йцукенгшщзхъ" "фывапролджэ\\" "ячсмитьбю."
        'Ё!"№;%:?*()_+' "ЙЦУКЕНГШЩЗХЪ" "ФЫВАПРОЛДЖЭ/" "ЯЧСМИТЬБЮ,"
    ),
    Layout.UA: (
        "'1234567890-=" "йцукенгшщзхї" "фівапролджєґ" "ячсмитьбю."
        '₴!"№;%:?*()_+' "ЙЦУКЕНГШЩЗХЇ" "ФІВАПРОЛДЖЄҐ" "ЯЧСМИТЬБЮ,"
    ),
}

# Typographic apostrophes that editors substitute in Ukrainian text.
_ALIASES: dict[Layout, dict[str, str]] = {Layout.UA: {"’": "'", "ʼ": "'"}}

_UA_ONLY = frozenset("іїєґІЇЄҐ")
_RU_ONLY = frozenset("ыъэёЫЪЭЁ")


@dataclass(frozen=True)
class ConversionResult:
    text: str
    source: Layout | None  # None: the text has no letters, nothing was changed
    target: Layout | None


def _build_table(source: Layout, target: Layout) -> dict[int, str]:
    table = {ord(a): b for a, b in zip(_KEYS[source], _KEYS[target], strict=True)}
    for alias, char in _ALIASES.get(source, {}).items():
        table[ord(alias)] = table[ord(char)]
    return table


_TABLES = {(s, t): _build_table(s, t) for s in Layout for t in Layout if s is not t}


def convert(text: str, source: Layout, target: Layout) -> str:
    """Convert ``text`` typed in ``source`` as if it was typed in ``target``.

    Characters the source layout cannot produce are kept as they are.
    """
    if source is target:
        return text
    return text.translate(_TABLES[source, target])


def detect_layout(
    text: str,
    cyrillic_layout: Layout = Layout.RU,
    hint: Layout | None = None,
) -> Layout | None:
    """Guess which layout ``text`` was typed in, or None if it has no letters.

    ``hint`` (the current system layout) settles what the letters alone cannot:
    Cyrillic text without RU- or UA-specific letters, and an equal mix of Latin
    and Cyrillic.
    """
    latin = sum(c.isascii() and c.isalpha() for c in text)
    cyrillic = sum("Ѐ" <= c <= "ӿ" and c.isalpha() for c in text)
    if not latin and not cyrillic:
        return None
    if latin > cyrillic or (latin == cyrillic and hint is Layout.EN):
        return Layout.EN

    ua = sum(c in _UA_ONLY for c in text)
    ru = sum(c in _RU_ONLY for c in text)
    if ua != ru:
        return Layout.UA if ua > ru else Layout.RU
    if hint in (Layout.RU, Layout.UA):
        return hint
    return cyrillic_layout


def convert_auto(
    text: str,
    cyrillic_layout: Layout = Layout.RU,
    hint: Layout | None = None,
) -> ConversionResult:
    """Default hotkey rule: Cyrillic goes to EN, Latin to the main Cyrillic layout."""
    source = detect_layout(text, cyrillic_layout, hint)
    if source is None:
        return ConversionResult(text, None, None)
    target = cyrillic_layout if source is Layout.EN else Layout.EN
    return ConversionResult(convert(text, source, target), source, target)


def next_layout(current: Layout, active: Sequence[Layout]) -> Layout:
    """The layout after ``current`` in the cycle of active layouts."""
    if current not in active:
        return active[0]
    return active[(active.index(current) + 1) % len(active)]
