"""The settings dialog."""

from __future__ import annotations

from pydantic import ValidationError
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog,
    QFormLayout, QHBoxLayout, QHeaderView, QInputDialog, QLabel, QListWidget, QMessageBox,
    QLineEdit, QPushButton, QSpinBox, QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget,
)

from core.app_controller import AppController
from core.config import AppConfig, AppRule, ConfigError, Layout, RuleMode, default_exclusions
from ui.hotkey_edit import HotkeyEdit

_MODES = {RuleMode.FIXED: "Фиксированный", RuleMode.REMEMBER: "Запоминать"}
_HOTKEYS = {
    "convert_selection": "Конвертировать выделенное:",
    "convert_last_word": "Конвертировать последнее слово:",
    "cycle_layout": "Конвертировать по кругу:",
    "toggle_pause": "Пауза / возобновить:",
}
_JSON_FILTER = "JSON (*.json)"


def _button(text: str, slot) -> QPushButton:
    button = QPushButton(text)
    button.setAutoDefault(False)
    button.clicked.connect(lambda _=False: slot())
    return button


def _row(*widgets) -> QHBoxLayout:
    layout = QHBoxLayout()
    for widget in widgets:
        layout.addWidget(widget)
    layout.addStretch()
    return layout


class SettingsWindow(QDialog):
    hotkey_recording = Signal(bool)

    def __init__(self, controller: AppController, parent=None) -> None:
        super().__init__(parent)
        self.controller = controller
        self.setWindowTitle("SmartSwitcher — настройки")
        self.resize(560, 480)

        tabs = QTabWidget()
        tabs.addTab(self._rules_tab(), "Правила приложений")
        tabs.addTab(self._exclusions_tab(), "Исключения")
        tabs.addTab(self._hotkeys_tab(), "Горячие клавиши")
        tabs.addTab(self._general_tab(), "Общие и Экспорт/Импорт")

        buttons = QDialogButtonBox()
        standard = QDialogButtonBox.StandardButton
        buttons.setStandardButtons(standard.Ok | standard.Cancel | standard.Apply)
        buttons.button(standard.Cancel).setText("Отмена")
        buttons.button(standard.Apply).setText("Применить")
        buttons.accepted.connect(lambda: self.save() and self.accept())
        buttons.rejected.connect(self.reject)
        buttons.button(standard.Apply).clicked.connect(lambda _=False: self.save())

        layout = QVBoxLayout(self)
        layout.addWidget(tabs)
        layout.addWidget(buttons)
        self.load(controller.config)

    # --- tabs --------------------------------------------------------------

    def _rules_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        self.rules = QTableWidget(0, 3)
        self.rules.setHorizontalHeaderLabels(["Процесс", "Режим", "Язык"])
        self.rules.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.rules.setColumnWidth(1, 160)
        self.rules.setColumnWidth(2, 80)
        self.rules.verticalHeader().hide()
        self.rules.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        layout.addWidget(self.rules)
        layout.addLayout(_row(
            _button("Из запущенных окон…", lambda: self._pick_running(self.add_rule)),
            _button("Добавить вручную…", lambda: self._ask_name(self.add_rule)),
            _button("Удалить", self.remove_selected_rules),
        ))
        chats = QFormLayout()
        self.new_windows = QComboBox()
        self.new_windows.addItem("Всегда английский", True)
        self.new_windows.addItem("Оставлять выбранную раскладку", False)
        chats.addRow("Раскладка в новом окне:", self.new_windows)
        self.title_memory = QLineEdit()
        self.title_memory.setPlaceholderText("Telegram.exe")
        chats.addRow("Помнить по чатам (через запятую):", self.title_memory)
        self.title_default = QComboBox()
        for value in Layout:
            self.title_default.addItem(value.value, value)
        chats.addRow("Раскладка в новом чате:", self.title_default)
        self.tab_memory = QLineEdit()
        self.tab_memory.setPlaceholderText("chrome.exe, firefox.exe")
        chats.addRow("Помнить по вкладкам (браузеры):", self.tab_memory)
        self.tab_default = QComboBox()
        for value in Layout:
            self.tab_default.addItem(value.value, value)
        chats.addRow("Раскладка в новой вкладке:", self.tab_default)
        hint = QLabel("Чат и вкладка определяются по заголовку окна. Правило «Фиксированный» "
                      "для той же программы имеет приоритет.")
        hint.setWordWrap(True)
        chats.addRow(hint)
        layout.addLayout(chats)
        return page

    def _exclusions_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        label = QLabel("В этих программах раскладка не меняется и горячие клавиши "
                       "конвертации не работают.")
        label.setWordWrap(True)
        layout.addWidget(label)
        self.exclusions = QListWidget()
        self.exclusions.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        layout.addWidget(self.exclusions)
        layout.addLayout(_row(
            _button("Из запущенных окон…", lambda: self._pick_running(self.add_exclusion)),
            _button("Выбрать .exe…", self._browse_exe),
            _button("Ввести имя…", lambda: self._ask_name(self.add_exclusion)),
        ))
        layout.addLayout(_row(
            _button("Удалить", self.remove_selected_exclusions),
            _button("Очистить список", self.exclusions.clear),
            _button("Добавить примеры", self.add_presets),
        ))
        self.fullscreen = QCheckBox(
            "Автоматически игнорировать полноэкранные приложения (Игровой режим)")
        layout.addWidget(self.fullscreen)
        return page

    def _hotkeys_tab(self) -> QWidget:
        page = QWidget()
        layout = QFormLayout(page)
        self.hotkeys: dict[str, HotkeyEdit] = {}
        for name, title in _HOTKEYS.items():
            edit = HotkeyEdit()
            edit.recording.connect(self.hotkey_recording)
            self.hotkeys[name] = edit
            layout.addRow(title, edit)
        hint = QLabel("Щёлкните по полю и нажмите комбинацию. Backspace — отключить. "
                      "Буквы и цифры назначаются только вместе с Ctrl, Alt или Win.")
        hint.setWordWrap(True)
        layout.addRow(hint)
        return page

    def _general_tab(self) -> QWidget:
        page = QWidget()
        layout = QFormLayout(page)
        en = QCheckBox("EN")
        en.setChecked(True)
        en.setEnabled(False)
        self.active = {Layout.RU: QCheckBox("RU"), Layout.UA: QCheckBox("UA")}
        layout.addRow("Активные раскладки:", _row(en, *self.active.values()))
        self.cyrillic = QComboBox()
        for item in (Layout.RU, Layout.UA):
            self.cyrillic.addItem(item.value, item)
        layout.addRow("Основная кириллическая:", self.cyrillic)
        missing = set(Layout) - self.controller.backend.installed_layouts()
        if missing:
            names = ", ".join(sorted(x.value for x in missing))
            warning = QLabel(f"Не установлены в системе: {names}. Переключиться на них "
                             "нельзя, пока они не добавлены в параметрах языка.")
            warning.setWordWrap(True)
            layout.addRow(warning)
        self.autostart = QCheckBox("Запускать вместе с системой")
        layout.addRow(self.autostart)
        self.delay = QSpinBox()
        self.delay.setRange(10, 2000)
        self.delay.setSuffix(" мс")
        layout.addRow("Задержка буфера обмена:", self.delay)
        layout.addRow(_row(
            _button("Экспортировать настройки в JSON…", self._export_dialog),
            _button("Импортировать из JSON…", self._import_dialog),
        ))
        return page

    # --- form <-> config ----------------------------------------------------

    def load(self, config: AppConfig) -> None:
        self.rules.setRowCount(0)
        for rule in config.rules:
            self.add_rule(rule.process, rule.mode, rule.layout)
        self.title_memory.setText(", ".join(config.title_memory))
        self.title_default.setCurrentIndex(self.title_default.findData(config.title_default_layout))
        self.tab_memory.setText(", ".join(config.tab_memory))
        self.tab_default.setCurrentIndex(self.tab_default.findData(config.tab_default_layout))
        self.new_windows.setCurrentIndex(self.new_windows.findData(config.new_windows_english))
        self.exclusions.clear()
        self.exclusions.addItems(config.exclusions)
        self.fullscreen.setChecked(config.ignore_fullscreen)
        for name, edit in self.hotkeys.items():
            edit.set_combo(getattr(config.hotkeys, name))
        for layout, box in self.active.items():
            box.setChecked(layout in config.active_layouts)
        self.cyrillic.setCurrentIndex(self.cyrillic.findData(config.cyrillic_layout))
        self.autostart.setChecked(config.autostart)
        self.delay.setValue(config.clipboard_delay_ms)

    def collect(self) -> AppConfig:
        """The config shown in the form. Raises ValueError if it is invalid."""
        rules, seen = [], set()
        for row in range(self.rules.rowCount()):
            process = self.rules.item(row, 0).text().strip()
            if not process:
                raise ValueError(f"Правило в строке {row + 1}: не указан процесс.")
            rule = AppRule(
                process=process,
                mode=self.rules.cellWidget(row, 1).currentData(),
                layout=self.rules.cellWidget(row, 2).currentData(),
            )
            if rule.process.casefold() in seen:
                raise ValueError(f"Для «{rule.process}» задано несколько правил.")
            seen.add(rule.process.casefold())
            rules.append(rule)
        return AppConfig(
            rules=rules,
            title_memory=[x for x in self.title_memory.text().split(",") if x.strip()],
            title_default_layout=self.title_default.currentData(),
            tab_memory=[x for x in self.tab_memory.text().split(",") if x.strip()],
            tab_default_layout=self.tab_default.currentData(),
            new_windows_english=self.new_windows.currentData(),
            exclusions=[self.exclusions.item(i).text() for i in range(self.exclusions.count())],
            ignore_fullscreen=self.fullscreen.isChecked(),
            hotkeys={name: edit.combo() for name, edit in self.hotkeys.items()},
            active_layouts=[Layout.EN, *(x for x, box in self.active.items() if box.isChecked())],
            cyrillic_layout=self.cyrillic.currentData(),
            autostart=self.autostart.isChecked(),
            clipboard_delay_ms=self.delay.value(),
        )

    def _validated(self) -> AppConfig | None:
        try:
            return self.collect()
        except ValidationError as exc:
            message = "\n".join(error["msg"] for error in exc.errors())
        except ValueError as exc:
            message = str(exc)
        self._warn(message)
        return None

    def save(self) -> bool:
        config = self._validated()
        if config is None:
            return False
        try:
            self.controller.apply(config)
        except OSError as exc:
            self._warn(f"Не удалось сохранить настройки:\n{exc}")
            return False
        return True

    def _warn(self, message: str) -> None:
        QMessageBox.warning(self, "SmartSwitcher", message)

    # --- editing ------------------------------------------------------------

    def add_rule(self, process: str, mode: RuleMode = RuleMode.FIXED,
                 layout: Layout | None = Layout.EN) -> None:
        row = self.rules.rowCount()
        self.rules.insertRow(row)
        self.rules.setItem(row, 0, QTableWidgetItem(process))
        modes, layouts = QComboBox(), QComboBox()
        for value, title in _MODES.items():
            modes.addItem(title, value)
        for value in Layout:
            layouts.addItem(value.value, value)
        modes.setCurrentIndex(modes.findData(mode))
        layouts.setCurrentIndex(layouts.findData(layout or Layout.EN))
        layouts.setEnabled(mode is RuleMode.FIXED)
        modes.currentIndexChanged.connect(
            lambda _: layouts.setEnabled(modes.currentData() == RuleMode.FIXED))
        self.rules.setCellWidget(row, 1, modes)
        self.rules.setCellWidget(row, 2, layouts)

    def remove_selected_rules(self) -> None:
        rows = {index.row() for index in self.rules.selectedIndexes()}
        for row in sorted(rows, reverse=True):
            self.rules.removeRow(row)

    def add_exclusion(self, process: str) -> None:
        if not self.exclusions.findItems(process, Qt.MatchFlag.MatchFixedString):
            self.exclusions.addItem(process)

    def remove_selected_exclusions(self) -> None:
        for item in self.exclusions.selectedItems():
            self.exclusions.takeItem(self.exclusions.row(item))

    def add_presets(self) -> None:
        for name in default_exclusions():
            self.add_exclusion(name)

    # --- dialogs ------------------------------------------------------------

    def _pick_running(self, add) -> None:
        names = self.controller.backend.list_window_processes()
        if not names:
            self._warn("Не найдено ни одного открытого окна.")
            return
        name, ok = QInputDialog.getItem(self, "Запущенные окна", "Процесс:", names, 0, False)
        if ok:
            add(name)

    def _ask_name(self, add) -> None:
        name, ok = QInputDialog.getText(self, "Процесс", "Имя файла (например, app.exe):")
        if ok and name.strip():
            add(name.strip())

    def _browse_exe(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Выберите программу", "",
                                              "Программы (*.exe);;Все файлы (*)")
        if path:
            self.add_exclusion(path.replace("\\", "/").rsplit("/", 1)[-1])

    def _export_dialog(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Экспорт настроек",
                                              "smartswitcher.json", _JSON_FILTER)
        if path:
            self.export_to(path)

    def _import_dialog(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Импорт настроек", "", _JSON_FILTER)
        if path:
            self.import_from(path)

    def export_to(self, path: str) -> None:
        """Export what the form shows, applied or not."""
        config = self._validated()
        if config is None:
            return
        try:
            config.export_json(path)
        except OSError as exc:
            self._warn(f"Не удалось экспортировать:\n{exc}")

    def import_from(self, path: str) -> None:
        """Fill the form from a file; nothing changes until OK or Apply."""
        try:
            config = AppConfig.import_json(path)
        except ConfigError as exc:
            self._warn(f"Не удалось импортировать:\n{exc}")
            return
        self.load(config)
        QMessageBox.information(
            self, "SmartSwitcher",
            "Настройки загружены в окно. Нажмите «Применить» или OK, чтобы сохранить их.")
