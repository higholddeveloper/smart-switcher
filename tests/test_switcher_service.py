from types import SimpleNamespace

import pytest

from core.config import AppConfig, AppRule, Layout, RuleMode
from core.layout_manager import Status, WindowInfo
from core.switcher_service import SwitcherService, key_name
from platforms.base import OSBackend

EN, RU, UA = Layout.EN, Layout.RU, Layout.UA
EDITOR = WindowInfo("notepad.exe", 1)
TERMINAL = WindowInfo("term.exe", 2)
GAME = WindowInfo("game.exe", 3)


class FakeBackend(OSBackend):
    def __init__(self, has_sequence=True):
        self.window = EDITOR
        self.layout = EN
        self.clipboard = "user data"
        self.selection = ""  # what Ctrl+C would copy
        self.word = ""  # what Ctrl+Shift+Left would select
        self.pasted = []
        self.modifiers = frozenset()
        self.sequence = 1 if has_sequence else None
        self.writes = 0
        self.fail_paste = False

    def get_active_app(self):
        return self.window

    def is_fullscreen(self, window_id):
        return False

    def get_layout(self):
        return self.layout

    def set_layout(self, layout):
        self.layout = layout
        return True

    def installed_layouts(self):
        return set(Layout)

    def get_clipboard_text(self):
        return self.clipboard

    def set_clipboard_text(self, text):
        self.clipboard = text
        self.writes += 1
        if self.sequence is not None:
            self.sequence += 1

    def clipboard_sequence(self):
        return self.sequence

    def pressed_modifiers(self):
        return self.modifiers

    def send_copy(self):
        if self.selection:
            self.set_clipboard_text(self.selection)

    def send_paste(self):
        if self.fail_paste:
            raise OSError("blocked")
        self.pasted.append(self.clipboard)
        self.selection = self.clipboard

    def send_select_word(self):
        self.selection = self.word

    def set_autostart(self, enabled):
        pass

    def get_autostart(self):
        return False


def make(backend=None, **settings):
    settings.setdefault("rules", [AppRule(process="term.exe", mode=RuleMode.FIXED, layout=EN)])
    settings.setdefault("exclusions", ["game.exe"])
    settings.setdefault("new_windows_english", False)
    backend = backend or FakeBackend()
    return SwitcherService(backend, AppConfig(**settings), sleep=lambda _: None), backend


@pytest.mark.parametrize("has_sequence", [True, False])
def test_converts_selection_and_restores_clipboard(has_sequence):
    service, backend = make(FakeBackend(has_sequence))
    backend.selection = "ghbdtn"
    service.run_action("convert_selection")
    assert backend.pasted == ["привет"]
    assert backend.layout is RU
    assert backend.clipboard == "user data"


@pytest.mark.parametrize("has_sequence", [True, False])
def test_nothing_selected_pastes_nothing(has_sequence):
    service, backend = make(FakeBackend(has_sequence))
    service.run_action("convert_selection")
    assert backend.pasted == [] and backend.clipboard == "user data" and backend.layout is EN


def test_nothing_selected_does_not_rewrite_clipboard():
    service, backend = make()
    service.run_action("convert_selection")
    assert backend.writes == 0


def test_clipboard_restored_when_paste_fails():
    service, backend = make()
    backend.selection, backend.fail_paste = "ghbdtn", True
    with pytest.raises(OSError):
        service.run_action("convert_selection")
    assert backend.clipboard == "user data"


def test_repeat_cycles_through_layouts():
    service, backend = make()
    backend.selection = "ghbdsn"
    seen = []
    for _ in range(3):
        service.run_action("convert_selection")
        seen.append((backend.selection, backend.layout))
    assert seen == [("привыт", RU), ("привіт", UA), ("ghbdsn", EN)]


def test_repeat_skips_a_step_that_changes_nothing():
    service, backend = make()
    backend.selection = "ghbdtn"
    service.run_action("convert_selection")
    service.run_action("convert_selection")  # RU -> UA is identical here
    assert (backend.selection, backend.layout) == ("ghbdtn", EN)


def test_cycle_hotkey():
    service, backend = make()
    backend.selection = "ghbdtn"
    service.run_action("cycle_layout")
    assert (backend.selection, backend.layout) == ("привет", RU)


def test_last_word():
    service, backend = make()
    backend.word = "руддщ"
    service.run_action("convert_last_word")
    assert backend.pasted == ["hello"] and backend.layout is EN


@pytest.mark.parametrize("window", [GAME, WindowInfo("x.exe", 9, is_fullscreen=True), None])
def test_ignored_windows_get_no_keys(window):
    service, backend = make()
    backend.window, backend.selection, backend.word = window, "ghbdtn", "ghbdtn"
    service.run_action("convert_selection")
    service.run_action("convert_last_word")
    assert backend.pasted == [] and backend.writes == 0


def test_held_modifiers_block_conversion():
    service, backend = make()
    backend.selection, backend.modifiers = "ghbdtn", frozenset({"shift"})
    service.run_action("convert_selection")
    assert backend.pasted == []


def test_pause_blocks_rules_and_conversion_then_reapplies():
    service, backend = make()
    service.run_action("toggle_pause")
    backend.window, backend.layout, backend.selection = TERMINAL, RU, "ghbdtn"
    service.poll()
    service.run_action("convert_selection")
    assert backend.layout is RU and backend.pasted == [] and service.state.paused
    service.run_action("toggle_pause")
    assert backend.layout is EN


def test_poll_remembers_and_restores():
    service, backend = make()
    backend.layout = UA
    service.poll()
    backend.window = TERMINAL
    service.poll()
    assert backend.layout is EN
    backend.window = EDITOR
    service.poll()
    assert backend.layout is UA


def leave_editor_with(service, backend, layout):
    """Remember ``layout`` for the editor, then move to another window in EN."""
    backend.layout = layout
    service.poll()
    backend.window = WindowInfo("browser.exe", 7)
    backend.layout = EN
    service.poll()


def test_late_reset_after_restore_does_not_replace_memory():
    service, backend = make()
    leave_editor_with(service, backend, RU)
    backend.window = EDITOR
    service.poll()
    backend.layout = EN  # the system puts the previous layout back
    service.poll()
    assert backend.layout is RU
    assert service.manager.remembered(EDITOR) is RU


def test_brief_focus_during_show_desktop_is_retried():
    service, backend = make()
    leave_editor_with(service, backend, RU)
    backend.window = EDITOR  # focused for an instant
    service.poll()
    backend.window, backend.layout = None, EN  # the desktop
    for _ in range(20):
        service.poll()
    backend.window = EDITOR
    service.poll()
    assert backend.layout is RU


def test_window_that_refuses_the_switch_is_given_up():
    service, backend = make()
    leave_editor_with(service, backend, RU)
    requests = []
    backend.set_layout = lambda layout: requests.append(layout) or True
    backend.window = EDITOR
    for _ in range(20):
        service.poll()
    assert len(requests) == 6
    assert service.manager.remembered(EDITOR) is EN  # what the window really has


def test_manual_switch_after_settling_is_kept():
    service, backend = make()
    leave_editor_with(service, backend, RU)
    backend.window = EDITOR
    for _ in range(6):
        service.poll()
    backend.layout = UA
    service.poll()
    assert backend.layout is UA and service.manager.remembered(EDITOR) is UA


def test_conversion_is_not_undone_by_a_pending_switch():
    service, backend = make()
    leave_editor_with(service, backend, RU)
    backend.window, backend.selection = EDITOR, "руддщ"
    service.run_action("convert_selection")
    service.poll()
    assert backend.layout is EN


def test_state_is_published_only_on_change():
    states = []
    backend = FakeBackend()
    service = SwitcherService(backend, AppConfig(new_windows_english=False), on_state=states.append)
    service.poll()
    service.poll()
    backend.window = None
    service.poll()
    assert len(states) == 1 and states[0].status is Status.REMEMBER


@pytest.mark.parametrize(
    "key,name",
    [
        (SimpleNamespace(name="pause"), "pause"),
        (SimpleNamespace(vk=0x03, char=None), "pause"),
        (SimpleNamespace(vk=0x41, char="ф"), "a"),
        (SimpleNamespace(vk=None, char=None), None),
        (None, None),
    ],
)
def test_key_name(key, name):
    assert key_name(key) == name


def test_hotkey_press_queues_action():
    service, _ = make()
    queued = []
    service.post_action = queued.append
    service._on_press(SimpleNamespace(name="pause"))
    assert queued == ["convert_selection"]
