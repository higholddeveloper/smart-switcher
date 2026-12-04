import pytest

from core.config import Hotkeys
from core.hotkeys import Hotkey, HotkeyMatcher, parse_hotkey

NONE: frozenset[str] = frozenset()


def test_parse():
    assert parse_hotkey("<Ctrl>+<shift>+A") == Hotkey(frozenset({"ctrl", "shift"}), "a")
    assert parse_hotkey("<pause>") == Hotkey(NONE, "pause")


@pytest.mark.parametrize("bad", ["", "<ctrl>", "a+b", "<nope>", "pause", "<ctrl>+ф", "<a>"])
def test_parse_rejects(bad):
    with pytest.raises(ValueError):
        parse_hotkey(bad)


def test_config_rejects_unknown_key():
    with pytest.raises(ValueError):
        Hotkeys(convert_selection="<ctrl>+<oops>")


def test_modifiers_must_match_exactly():
    matcher = HotkeyMatcher(Hotkeys().model_dump())
    for modifiers, action in [
        (NONE, "convert_selection"),
        ({"shift"}, "convert_last_word"),
        ({"ctrl", "alt"}, "toggle_pause"),
        ({"ctrl"}, None),
    ]:
        assert matcher.press("pause", frozenset(modifiers)) == action
        matcher.release("pause")


def test_auto_repeat_fires_once():
    matcher = HotkeyMatcher({"x": "<f1>"})
    assert matcher.press("f1", NONE) == "x"
    assert matcher.press("f1", NONE) is None
    matcher.release("f1")
    assert matcher.press("f1", NONE) == "x"
