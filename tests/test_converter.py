import pytest

from core import converter
from core.config import Layout
from core.converter import convert, convert_auto, detect_layout, next_layout

EN, RU, UA = Layout.EN, Layout.RU, Layout.UA
PAIRS = [(s, t) for s in Layout for t in Layout if s is not t]


@pytest.mark.parametrize("layout", list(Layout))
def test_tables_are_complete_and_unambiguous(layout):
    keys = converter._KEYS[layout]
    assert len(keys) == 94  # 47 keys, with and without Shift
    assert len(set(keys)) == len(keys)


@pytest.mark.parametrize("source,target", PAIRS)
def test_every_key_round_trips(source, target):
    text = converter._KEYS[source]
    assert convert(convert(text, source, target), target, source) == text


@pytest.mark.parametrize(
    "typed,source,target,expected",
    [
        ("ghbdtn", EN, RU, "привет"),
        ("Ghbdtn? vbh!", EN, RU, "Привет, мир!"),
        ("GHBDTN", EN, RU, "ПРИВЕТ"),
        ("руддщ", RU, EN, "hello"),
        ("Руддщб Цщкдв", RU, EN, "Hello, World"),
        ("ghbdsn", EN, UA, "привіт"),
        ("привіт", UA, EN, "ghbdsn"),
        ("ы ъ э ё Ы Ъ Э Ё", RU, EN, "s ] ' ` S } \" ~"),
        ("s ] ' ` S } \" ~", EN, RU, "ы ъ э ё Ы Ъ Э Ё"),
        ("і ї є ґ І Ї Є Ґ", UA, EN, "s ] ' \\ S } \" |"),
        ("s ] ' \\ S } \" |", EN, UA, "і ї є ґ І Ї Є Ґ"),
        ("[];',./", EN, RU, "хъжэбю."),
        ('{}:"<>?', EN, RU, "ХЪЖЭБЮ,"),
        ("@#$^&", EN, RU, '"№;:?'),
        ("ыъэ", RU, UA, "ії" "є"),
        ("ії" "є", UA, RU, "ыъэ"),
    ],
)
def test_convert(typed, source, target, expected):
    assert convert(typed, source, target) == expected


@pytest.mark.parametrize("apostrophe", ["'", "’", "ʼ"])
def test_ukrainian_apostrophes(apostrophe):
    assert convert(f"м{apostrophe}яч", UA, EN) == "v`zx"


def test_foreign_characters_are_kept():
    text = "привет\n\tмир 123 🙂 hello"
    assert convert(text, RU, EN) == "ghbdtn\n\tvbh 123 🙂 hello"


def test_same_layout_is_identity():
    assert convert("abc [] абв", EN, EN) == "abc [] абв"


@pytest.mark.parametrize(
    "text,cyrillic,hint,expected",
    [
        ("hello", RU, None, EN),
        ("привет", RU, None, RU),
        ("привет", UA, None, UA),
        ("привет", RU, UA, UA),
        ("привет", UA, EN, UA),
        ("привіт", RU, RU, UA),
        ("объект", UA, UA, RU),
        ("привет ok", RU, None, RU),
        ("hello мир", RU, None, EN),
        ("ab аб", RU, EN, EN),
        ("ab аб", RU, None, RU),
        ("123 !?", RU, EN, None),
        ("", RU, None, None),
    ],
)
def test_detect_layout(text, cyrillic, hint, expected):
    assert detect_layout(text, cyrillic, hint) is expected


def test_auto_latin_goes_to_primary_cyrillic():
    assert convert_auto("ghbdsn", UA) == converter.ConversionResult("привіт", EN, UA)
    assert convert_auto("ghbdtn", RU) == converter.ConversionResult("привет", EN, RU)


@pytest.mark.parametrize("text,source", [("руддщ", RU), ("руддщ є", UA)])
def test_auto_cyrillic_goes_to_en(text, source):
    result = convert_auto(text)
    assert (result.source, result.target) == (source, EN)
    assert result.text.startswith("hello")


def test_auto_without_letters_changes_nothing():
    assert convert_auto("[1; 2]") == converter.ConversionResult("[1; 2]", None, None)


def test_next_layout_cycles():
    active = [EN, RU, UA]
    assert [next_layout(x, active) for x in active] == [RU, UA, EN]
    assert next_layout(RU, [EN, UA]) is EN
