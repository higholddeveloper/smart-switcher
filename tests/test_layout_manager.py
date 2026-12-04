import pytest

from core.config import AppConfig, AppRule, Layout, RuleMode
from core.layout_manager import LayoutManager, Status, WindowInfo

EN, RU, UA = Layout.EN, Layout.RU, Layout.UA

EDITOR = WindowInfo("notepad.exe", 1)
BROWSER = WindowInfo("firefox.exe", 2)
TERMINAL = WindowInfo("WindowsTerminal.exe", 3)
GAME = WindowInfo("game.exe", 4)


@pytest.fixture
def config():
    return AppConfig(
        rules=[AppRule(process="WindowsTerminal.exe", mode=RuleMode.FIXED, layout=EN)],
        exclusions=["game.exe"],
        ignore_fullscreen=True,
        new_windows_english=False,
    )


@pytest.fixture
def manager(config):
    return LayoutManager(config)


def test_new_window_is_remember_without_target(manager):
    decision = manager.activate(EDITOR)
    assert (decision.status, decision.target, decision.ignored) == (Status.REMEMBER, None, False)


def test_remember_restores_layout_per_window(manager):
    manager.activate(EDITOR)
    manager.update_layout(UA)
    manager.activate(BROWSER)
    manager.update_layout(EN)
    assert manager.activate(EDITOR).target is UA
    assert manager.activate(BROWSER).target is EN


def test_two_windows_of_one_process_are_independent(manager):
    first, second = WindowInfo("notepad.exe", 10), WindowInfo("notepad.exe", 11)
    manager.activate(first)
    manager.update_layout(RU)
    assert manager.activate(second).target is None


def test_reused_window_id_of_another_process_is_not_confused(manager):
    manager.activate(EDITOR)
    manager.update_layout(RU)
    assert manager.activate(WindowInfo("other.exe", EDITOR.window_id)).target is None


def test_repeated_poll_does_not_override_manual_switch(manager):
    assert manager.activate(TERMINAL).target is EN
    manager.update_layout(RU)
    assert manager.activate(TERMINAL).target is None


def test_fixed_applies_on_every_return(manager):
    manager.activate(TERMINAL)
    manager.update_layout(RU)
    manager.activate(EDITOR)
    assert manager.activate(TERMINAL).target is EN
    assert manager.remembered(TERMINAL) is None


def test_explicit_remember_rule(config):
    config.set_rule("notepad.exe", RuleMode.REMEMBER)
    assert LayoutManager(config).activate(EDITOR).status is Status.REMEMBER


def test_process_names_ignore_case(manager):
    assert manager.activate(WindowInfo("windowsterminal.EXE", 3)).target is EN
    assert manager.activate(WindowInfo("GAME.EXE", 4)).status is Status.EXCLUDED


def test_excluded_window_is_ignored(manager):
    decision = manager.activate(GAME)
    assert (decision.status, decision.target, decision.ignored) == (Status.EXCLUDED, None, True)
    assert not manager.hotkeys_allowed
    manager.update_layout(RU)
    assert manager.remembered(GAME) is None


def test_exclusion_beats_fixed_rule(config):
    config.add_exclusion("WindowsTerminal.exe")
    decision = LayoutManager(config).activate(TERMINAL)
    assert (decision.status, decision.target) == (Status.EXCLUDED, None)


def test_leaving_excluded_window_keeps_other_memory(manager):
    manager.activate(EDITOR)
    manager.update_layout(UA)
    manager.activate(GAME)
    manager.update_layout(EN)
    assert manager.activate(EDITOR).target is UA
    assert manager.hotkeys_allowed


def test_fullscreen_beats_fixed(manager):
    decision = manager.activate(WindowInfo("WindowsTerminal.exe", 3, is_fullscreen=True))
    assert (decision.status, decision.target) == (Status.FULLSCREEN, None)
    assert not manager.hotkeys_allowed


def test_fullscreen_ignored_when_game_mode_off(config):
    config.ignore_fullscreen = False
    decision = LayoutManager(config).activate(
        WindowInfo("WindowsTerminal.exe", 3, is_fullscreen=True)
    )
    assert (decision.status, decision.target) == (Status.FIXED, EN)


def test_fullscreen_toggle_on_same_window(manager):
    manager.activate(EDITOR)
    manager.update_layout(UA)
    full = WindowInfo(EDITOR.process, EDITOR.window_id, is_fullscreen=True)
    assert manager.activate(full).status is Status.FULLSCREEN
    manager.update_layout(EN)  # not saved while fullscreen
    assert manager.activate(EDITOR).target is UA


def test_config_change_reapplies_to_current_window(manager, config):
    manager.activate(EDITOR)
    config.set_rule("notepad.exe", RuleMode.FIXED, RU)
    manager.set_config(config)
    assert manager.activate(EDITOR).target is RU


def test_forget(manager):
    manager.activate(EDITOR)
    manager.update_layout(UA)
    manager.forget(EDITOR)
    assert manager.remembered(EDITOR) is None


def test_update_before_any_window_is_harmless(manager):
    manager.update_layout(RU)
    assert manager.window is None
