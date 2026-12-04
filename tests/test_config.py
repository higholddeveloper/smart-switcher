import json

import pytest
from pydantic import ValidationError

from core.config import (
    AppConfig,
    AppRule,
    ConfigError,
    Hotkeys,
    Layout,
    RuleMode,
    default_config_path,
)

EN, RU, UA = Layout.EN, Layout.RU, Layout.UA


def test_defaults_are_valid():
    config = AppConfig()
    assert config.cyrillic_layout is RU
    assert config.ignore_fullscreen
    assert config.find_rule("windowsterminal.exe").layout is EN
    assert config.find_rule("telegram.exe") is None
    assert config.title_memory == ["Telegram.exe"] and config.title_default_layout is RU
    assert config.new_windows_english
    assert config.exclusions


def test_export_import_round_trip(tmp_path):
    config = AppConfig(
        rules=[AppRule(process="code.exe", mode=RuleMode.FIXED, layout=EN)],
        exclusions=["игра.exe"],
        ignore_fullscreen=False,
        hotkeys=Hotkeys(convert_selection="<ctrl>+<shift>+<space>"),
        active_layouts=[EN, UA],
        cyrillic_layout=UA,
        autostart=True,
        clipboard_delay_ms=250,
    )
    path = tmp_path / "nested" / "settings.json"
    config.export_json(path)
    assert AppConfig.import_json(path) == config
    assert [p.name for p in path.parent.iterdir()] == ["settings.json"]  # no temp files


def test_empty_lists_stay_empty(tmp_path):
    path = tmp_path / "c.json"
    AppConfig(rules=[], exclusions=[]).save(path)
    loaded = AppConfig.load(path)
    assert loaded.rules == [] and loaded.exclusions == []


def test_load_missing_file_gives_defaults(tmp_path):
    assert AppConfig.load(tmp_path / "none.json") == AppConfig()


def test_import_accepts_bom(tmp_path):
    path = tmp_path / "c.json"
    path.write_text('{"version": 1}', encoding="utf-8-sig")
    assert AppConfig.import_json(path) == AppConfig()


@pytest.mark.parametrize(
    "content",
    [
        "not json",
        "[]",
        "{}",
        '{"version": 99}',
        '{"version": 1, "typo_field": true}',
        '{"version": 1, "cyrillic_layout": "EN"}',
        '{"version": 1, "clipboard_delay_ms": -1}',
        '{"version": 1, "rules": [{"process": "a.exe", "mode": "fixed"}]}',
    ],
)
def test_bad_files_raise_and_are_untouched(tmp_path, content):
    path = tmp_path / "c.json"
    path.write_text(content, encoding="utf-8")
    with pytest.raises(ConfigError):
        AppConfig.load(path)
    assert path.read_text(encoding="utf-8") == content


def test_import_missing_file_raises(tmp_path):
    with pytest.raises(ConfigError):
        AppConfig.import_json(tmp_path / "none.json")


def test_json_uses_plain_strings(tmp_path):
    path = tmp_path / "c.json"
    AppConfig().export_json(path)
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["cyrillic_layout"] == "RU"
    assert data["rules"][0] == {"process": "WindowsTerminal.exe", "mode": "fixed", "layout": "EN"}


@pytest.mark.parametrize(
    "kwargs",
    [
        {"cyrillic_layout": EN},
        {"cyrillic_layout": UA, "active_layouts": [EN, RU]},
        {"active_layouts": [RU, UA]},
        {"active_layouts": [EN]},
        {"exclusions": ["  "]},
    ],
)
def test_invalid_settings(kwargs):
    with pytest.raises(ValidationError):
        AppConfig(**kwargs)


def test_duplicate_hotkeys_rejected_regardless_of_order():
    with pytest.raises(ValidationError):
        Hotkeys(convert_selection="<ctrl>+<shift>+a", convert_last_word="<shift>+<ctrl>+A")


def test_disabled_hotkeys_do_not_clash():
    Hotkeys(toggle_pause="", cycle_layout="")


def test_full_path_is_reduced_to_exe_name():
    config = AppConfig(exclusions=[r"C:\Games\Doom\doom.exe", "/usr/bin/steam"])
    assert config.exclusions == ["doom.exe", "steam"]


def test_duplicates_are_merged():
    config = AppConfig(
        exclusions=["A.exe", "a.EXE"],
        rules=[
            AppRule(process="x.exe", mode=RuleMode.FIXED, layout=EN),
            AppRule(process="X.exe", mode=RuleMode.FIXED, layout=UA),
        ],
    )
    assert config.exclusions == ["A.exe"]
    assert [r.layout for r in config.rules] == [UA]


def test_rule_and_exclusion_editing():
    config = AppConfig(rules=[], exclusions=[])
    config.set_rule("a.exe", RuleMode.FIXED, UA)
    config.set_rule("A.EXE", RuleMode.REMEMBER, UA)
    assert len(config.rules) == 1 and config.find_rule("a.exe").layout is None
    config.remove_rule("a.exe")
    assert config.rules == []
    config.add_exclusion("b.exe")
    assert config.is_excluded("B.EXE")
    config.remove_exclusion("B.exe")
    assert config.exclusions == []


def test_default_path_on_windows(monkeypatch, tmp_path):
    monkeypatch.setattr("sys.platform", "win32")
    monkeypatch.setenv("APPDATA", str(tmp_path))
    assert default_config_path() == tmp_path / "SmartSwitcher" / "config.json"


def test_default_path_on_linux(monkeypatch, tmp_path):
    monkeypatch.setattr("sys.platform", "linux")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    assert default_config_path() == tmp_path / "smart-switcher" / "config.json"
