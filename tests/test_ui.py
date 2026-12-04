import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from PySide6.QtCore import QEvent, Qt  # noqa: E402
from PySide6.QtGui import QKeyEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from core.app_controller import AppController  # noqa: E402
from core.config import AppConfig, Layout, RuleMode  # noqa: E402
from core.layout_manager import Status, WindowInfo  # noqa: E402
from core.switcher_service import State, SwitcherService  # noqa: E402
from tests.test_switcher_service import FakeBackend  # noqa: E402
from ui.hotkey_edit import HotkeyEdit, combo_from_event, pretty  # noqa: E402
from ui.settings_window import SettingsWindow  # noqa: E402
from ui.tray import StateBridge, Tray, is_muted, make_icon  # noqa: E402

EN, RU, UA = Layout.EN, Layout.RU, Layout.UA
MOD = Qt.KeyboardModifier


class Backend(FakeBackend):
    autostart = False
    fail_autostart = False

    def set_autostart(self, enabled):
        if self.fail_autostart:
            raise OSError("denied")
        self.autostart = enabled


@pytest.fixture(scope="session")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def controller(tmp_path):
    config = AppConfig()
    service = SwitcherService(Backend(), config, sleep=lambda _: None)
    return AppController(service, config, tmp_path / "config.json")


@pytest.fixture
def window(app, controller, monkeypatch):
    dialog = SettingsWindow(controller)
    dialog.warnings = []
    monkeypatch.setattr(dialog, "_warn", dialog.warnings.append)
    monkeypatch.setattr("ui.settings_window.QMessageBox.information", lambda *a: None)
    return dialog


def saved(controller):
    return AppConfig.import_json(controller.path)


# --- controller -------------------------------------------------------------

def test_quick_actions_are_saved_and_reach_the_service(controller):
    controller.set_excluded("a.exe", True)
    controller.set_fixed("a.exe", UA)
    assert not saved(controller).is_excluded("a.exe")
    assert saved(controller).find_rule("a.exe").layout is UA
    controller.set_remember("a.exe")
    assert saved(controller).find_rule("a.exe") is None
    while not controller.service._queue.empty():
        controller.service._queue.get()()
    assert controller.service.config == controller.config
    assert controller.service.config is not controller._config


def test_autostart_failure_changes_nothing(controller):
    controller.backend.fail_autostart = True
    with pytest.raises(OSError):
        controller.set_autostart(True)
    assert not controller.config.autostart and not controller.path.exists()


def test_failed_save_reverts_autostart(controller, tmp_path):
    controller.path = tmp_path  # a directory cannot be written as a file
    with pytest.raises(OSError):
        controller.set_autostart(True)
    assert controller.backend.autostart is False


# --- hotkey recording --------------------------------------------------------

@pytest.mark.parametrize(
    "key,vk,modifiers,expected",
    [
        (Qt.Key.Key_Pause, 0x13, MOD.NoModifier, "<pause>"),
        (Qt.Key.Key_Pause, 0x13, MOD.ShiftModifier, "<shift>+<pause>"),
        (Qt.Key.Key_Cancel, 0x03, MOD.ControlModifier | MOD.AltModifier, "<ctrl>+<alt>+<pause>"),
        (Qt.Key.Key_Space, 0x20, MOD.ControlModifier | MOD.ShiftModifier, "<ctrl>+<shift>+<space>"),
        (0x0424, 0x41, MOD.ControlModifier, "<ctrl>+a"),  # "Ф" in the RU layout
        (Qt.Key.Key_F9, 0x78, MOD.NoModifier, "<f9>"),
        (Qt.Key.Key_A, 0x41, MOD.NoModifier, None),
        (Qt.Key.Key_A, 0x41, MOD.ShiftModifier, None),
        (Qt.Key.Key_Control, 0x11, MOD.ControlModifier, None),
    ],
)
def test_combo_from_event(key, vk, modifiers, expected):
    assert combo_from_event(key, vk, modifiers) == expected


def test_hotkey_edit_records_and_clears(app):
    edit = HotkeyEdit()
    edit.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_F2, MOD.ControlModifier))
    assert edit.combo() == "<ctrl>+<f2>" and edit.text() == "Ctrl + F2"
    edit.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Backspace, MOD.NoModifier))
    assert edit.combo() == "" and pretty("") == ""


# --- settings ----------------------------------------------------------------

def test_form_round_trips_the_config(window, controller):
    assert window.collect() == controller.config


def test_editing_and_saving(window, controller):
    window.add_rule("code.exe", RuleMode.FIXED, UA)
    window.add_exclusion("Game.exe")
    window.add_exclusion("game.EXE")
    window.fullscreen.setChecked(False)
    window.delay.setValue(250)
    assert window.save()
    config = saved(controller)
    assert config.find_rule("code.exe").layout is UA
    assert config.exclusions.count("Game.exe") == 1
    assert (config.ignore_fullscreen, config.clipboard_delay_ms) == (False, 250)


def test_remove_rows_and_presets(window):
    window.rules.selectRow(0)
    window.remove_selected_rules()
    assert window.rules.rowCount() == 1
    window.exclusions.clear()
    window.add_presets()
    assert window.exclusions.count() == 3


@pytest.mark.parametrize(
    "break_form",
    [
        lambda w: w.add_rule("windowsterminal.EXE"),  # duplicate of a preset rule
        lambda w: w.add_rule("  "),
        lambda w: w.hotkeys["cycle_layout"].set_combo("<pause>"),
        lambda w: w.active[RU].setChecked(False),  # RU is still the main layout
    ],
)
def test_invalid_form_is_not_saved(window, controller, break_form):
    break_form(window)
    assert not window.save()
    assert window.warnings and not controller.path.exists()


def test_export_then_import(window, controller, tmp_path):
    path = str(tmp_path / "export.json")
    window.add_exclusion("x.exe")
    window.export_to(path)
    window.exclusions.clear()
    window.import_from(path)
    assert "x.exe" in window.collect().exclusions
    assert not controller.path.exists()  # not applied yet


def test_bad_import_leaves_the_form(window, tmp_path):
    path = tmp_path / "bad.json"
    path.write_text("{}", encoding="utf-8")
    before = window.collect()
    window.import_from(str(path))
    assert window.warnings and window.collect() == before


# --- tray ---------------------------------------------------------------------

def test_icons_differ(app):
    images = [make_icon(x, m).pixmap(64, 64).toImage()
              for x, m in ((EN, False), (RU, False), (UA, False), (EN, True))]
    assert all(a != b for i, a in enumerate(images) for b in images[i + 1:])


def test_muted_states():
    assert is_muted(State(paused=True))
    assert is_muted(State(status=Status.FULLSCREEN))
    assert not is_muted(State(status=Status.FIXED))


def test_tray_menu_follows_state_and_config(app, controller):
    bridge = StateBridge()
    tray = Tray(controller, bridge)
    assert not tray.exclude_action.isEnabled()
    bridge.changed.emit(State(WindowInfo("a.exe", 1), Status.REMEMBER, RU))
    assert tray.app_action.text() == "Приложение: a.exe"
    assert tray.remember_action.isChecked()
    tray.fixed_actions[UA].trigger()
    assert saved(controller).find_rule("a.exe").layout is UA
    assert tray.fixed_actions[UA].isChecked() and not tray.remember_action.isChecked()
    tray.exclude_action.trigger()
    assert saved(controller).is_excluded("a.exe") and tray.exclude_action.isChecked()
    tray.exclude_action.trigger()
    assert not saved(controller).is_excluded("a.exe")


def test_quick_actions_disabled_while_settings_open(app, controller):
    tray = Tray(controller, StateBridge())
    tray.set_state(State(WindowInfo("a.exe", 1), Status.REMEMBER, EN))
    tray.open_settings()
    assert not tray.exclude_action.isEnabled()
    tray.settings.hotkey_recording.emit(True)
    assert controller.service.hotkeys_suspended
    tray.settings.reject()
    assert tray.settings is None and not controller.service.hotkeys_suspended
    assert tray.exclude_action.isEnabled()
