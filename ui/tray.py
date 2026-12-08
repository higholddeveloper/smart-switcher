"""System tray icon and its menu."""

from __future__ import annotations

from functools import lru_cache

from PySide6.QtCore import QObject, QRectF, Qt, Signal
from PySide6.QtGui import QAction, QColor, QFont, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import QApplication, QMenu, QMessageBox, QSystemTrayIcon

from core.app_controller import AppController
from core.config import Layout, RuleMode
from core.layout_manager import Status
from core.switcher_service import State
from ui.settings_window import SettingsWindow

# (background, text)
_COLORS = {
    Layout.EN: ("#1f5fbf", "#ffffff"),
    Layout.RU: ("#c0392b", "#ffffff"),
    Layout.UA: ("#ffd500", "#10233f"),
    None: ("#444444", "#ffffff"),
}
_MUTED = ("#8a8a8a", "#e4e4e4")


@lru_cache(maxsize=16)
def make_icon(layout: Layout | None, muted: bool) -> QIcon:
    background, foreground = _MUTED if muted else _COLORS[layout]
    pixmap = QPixmap(64, 64)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(background))
    painter.drawRoundedRect(QRectF(0, 0, 64, 64), 12, 12)
    font = QFont("Segoe UI")
    font.setPixelSize(36)  # fills a 16 px tray slot and stays readable
    font.setBold(True)
    painter.setFont(font)
    painter.setPen(QColor(foreground))
    painter.drawText(pixmap.rect(), Qt.AlignmentFlag.AlignCenter,
                     layout.value if layout else "??")
    painter.end()
    return QIcon(pixmap)


def is_muted(state: State) -> bool:
    return state.paused or state.status in (Status.EXCLUDED, Status.FULLSCREEN)


def status_text(state: State, controller: AppController) -> str:
    if state.paused:
        return "Пауза"
    if state.status is Status.EXCLUDED:
        return "В исключениях"
    if state.status is Status.FULLSCREEN:
        return "Полный экран (игровой режим)"
    if state.status is Status.FIXED:
        rule = controller.config.find_rule(state.window.process)
        return f"Всегда {rule.layout.value}" if rule and rule.layout else "Фиксированный"
    if state.status is Status.REMEMBER:
        process = state.window.process if state.window else ""
        if controller.config.remembers_by_title(process):
            return "Запоминать по чатам"
        if controller.config.remembers_by_tab(process):
            return "Запоминать по вкладкам"
        return "Запоминать"
    return "—"


class StateBridge(QObject):
    """Carries states from the service thread to the UI thread."""

    changed = Signal(object)


class Tray(QObject):
    def __init__(self, controller: AppController, bridge: StateBridge, parent=None) -> None:
        super().__init__(parent)
        self.controller = controller
        self.state = State()
        self.settings: SettingsWindow | None = None

        self.menu = QMenu()
        self.app_action = self._action("", None, enabled=False)
        self.rule_action = self._action("", None, enabled=False)
        self.menu.addSeparator()
        self.fixed_actions = {
            layout: self._action(f"Всегда {layout.value}",
                                 lambda _, x=layout: self._quick(controller.set_fixed, x),
                                 checkable=True)
            for layout in Layout
        }
        self.remember_action = self._action(
            "Запоминать", lambda _: self._quick(controller.set_remember), checkable=True)
        self.exclude_action = self._action(
            "Добавить в исключения",
            lambda checked: self._quick(controller.set_excluded, checked), checkable=True)
        self.menu.addSeparator()
        self.pause_action = self._action(
            "Пауза", lambda _: controller.service.post_action("toggle_pause"))
        self.settings_action = self._action("Настройки…", lambda _: self.open_settings())
        self.autostart_action = self._action(
            "Автозапуск с ОС",
            lambda checked: self._guard(controller.set_autostart, checked), checkable=True)
        self.menu.addSeparator()
        self.quit_action = self._action("Выход", lambda _: QApplication.quit())

        self.icon = QSystemTrayIcon(self)
        self.icon.setContextMenu(self.menu)
        self.icon.activated.connect(self._activated)
        self.menu.aboutToShow.connect(self.refresh)
        bridge.changed.connect(self.set_state)
        controller.listeners.append(self.refresh)
        self.refresh()

    def _action(self, text, slot, *, enabled=True, checkable=False) -> QAction:
        action = QAction(text, self.menu)
        action.setEnabled(enabled)
        action.setCheckable(checkable)
        if slot:
            action.triggered.connect(slot)
        self.menu.addAction(action)
        return action

    def show(self) -> None:
        self.icon.show()

    def set_state(self, state: State) -> None:
        self.state = state
        self.refresh()

    def refresh(self) -> None:
        state, config = self.state, self.controller.config
        process = state.window.process if state.window else None
        status = status_text(state, self.controller)
        self.icon.setIcon(make_icon(state.layout, is_muted(state)))
        layout = state.layout.value if state.layout else "?"
        self.icon.setToolTip(f"SmartSwitcher: {layout}\n{process or '—'}: {status}")
        # "&" would be read as a menu shortcut marker.
        self.app_action.setText(f"Приложение: {(process or '—').replace('&', '&&')}")
        self.rule_action.setText(f"Правило: {status}")

        excluded = bool(process) and config.is_excluded(process)
        rule = config.find_rule(process) if process else None
        fixed = rule.layout if rule and rule.mode is RuleMode.FIXED else None
        # An open settings window holds its own copy of the config and would
        # overwrite changes made here.
        editing = self.settings is not None
        usable = bool(process) and not editing
        for item, action in self.fixed_actions.items():
            action.setEnabled(usable)
            action.setChecked(not excluded and fixed is item)
            action.setVisible(item in config.active_layouts)
        self.remember_action.setEnabled(usable)
        self.remember_action.setChecked(bool(process) and not excluded and fixed is None)
        self.exclude_action.setEnabled(usable)
        self.exclude_action.setChecked(excluded)
        self.pause_action.setText("Возобновить" if state.paused else "Пауза")
        self.autostart_action.setChecked(config.autostart)
        self.autostart_action.setEnabled(not editing)

    def _quick(self, method, *args) -> None:
        if self.state.window:
            self._guard(method, self.state.window.process, *args)

    def _guard(self, method, *args) -> None:
        try:
            method(*args)
        except OSError as exc:
            QMessageBox.warning(None, "SmartSwitcher", f"Не удалось сохранить:\n{exc}")
        self.refresh()

    def _activated(self, reason) -> None:
        if reason == QSystemTrayIcon.ActivationReason.DoubleClick:
            self.open_settings()

    def open_settings(self) -> None:
        if self.settings is None:
            self.settings = SettingsWindow(self.controller)
            self.settings.setWindowIcon(make_icon(Layout.EN, False))
            self.settings.hotkey_recording.connect(self._suspend_hotkeys)
            self.settings.finished.connect(self._settings_closed)
            self.refresh()
        self.settings.show()
        self.settings.raise_()
        self.settings.activateWindow()

    def _suspend_hotkeys(self, suspended: bool) -> None:
        self.controller.service.hotkeys_suspended = suspended

    def _settings_closed(self, _result=0) -> None:
        self._suspend_hotkeys(False)
        self.settings.deleteLater()
        self.settings = None
        self.refresh()
