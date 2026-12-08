"""Entry point: Qt application, OS backend, switcher service and tray."""

from __future__ import annotations

import logging
import platform
import shutil
import sys
from logging.handlers import RotatingFileHandler

from PySide6.QtCore import QLockFile
from PySide6.QtWidgets import QApplication, QMessageBox, QSystemTrayIcon

from core.app_controller import AppController
from core.chat_memory import TAB_LIMIT, ChatMemory
from core.config import AppConfig, ConfigError, default_config_path
from core.switcher_service import SwitcherService
from platforms import create_backend
from ui.tray import StateBridge, Tray

log = logging.getLogger("smart-switcher")


def _setup_logging(folder) -> None:
    handlers: list[logging.Handler] = [
        RotatingFileHandler(folder / "smartswitcher.log", maxBytes=200_000,
                            backupCount=1, encoding="utf-8")
    ]
    if sys.stderr:  # absent under pythonw and in a --windowed build
        handlers.append(logging.StreamHandler())
    logging.basicConfig(level=logging.INFO, handlers=handlers,
                        format="%(asctime)s %(levelname)s %(message)s")


def _load_config(path) -> AppConfig:
    try:
        return AppConfig.load(path)
    except ConfigError as exc:
        log.error("%s", exc)
        # Keep the broken file: the next save would overwrite it.
        backup = path.with_name(path.name + ".bak")
        shutil.copyfile(path, backup)
        QMessageBox.warning(
            None, "SmartSwitcher",
            f"Файл настроек повреждён, используются значения по умолчанию.\n"
            f"Копия сохранена в {backup}\n\n{exc}")
        return AppConfig()


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("SmartSwitcher")
    app.setQuitOnLastWindowClosed(False)

    path = default_config_path()
    path.parent.mkdir(parents=True, exist_ok=True)

    # Two instances would convert the same text twice.
    lock = QLockFile(str(path.parent / "instance.lock"))
    lock.setStaleLockTime(0)
    if not lock.tryLock(100):
        QMessageBox.information(None, "SmartSwitcher", "SmartSwitcher уже запущен.")
        return 0

    _setup_logging(path.parent)
    if not QSystemTrayIcon.isSystemTrayAvailable():
        QMessageBox.critical(None, "SmartSwitcher", "Системный трей недоступен.")
        return 1

    config = _load_config(path)
    bridge = StateBridge()
    backend = create_backend()
    log.info("system %s, layouts %s", platform.platform(),
             sorted(x.value for x in backend.installed_layouts()))
    log.info("rules %s", [(r.process, r.mode.value, r.layout and r.layout.value)
                          for r in config.rules])
    service = SwitcherService(backend, config, on_state=bridge.changed.emit,
                              chats=ChatMemory(path.parent / "chats.json"),
                              tabs=ChatMemory(path.parent / "tabs.json", TAB_LIMIT))
    controller = AppController(service, config, path)
    controller.refresh_autostart()
    tray = Tray(controller, bridge)
    tray.show()
    service.start()
    log.info("started")
    try:
        return app.exec()
    finally:
        service.stop()
        tray.icon.hide()
        lock.unlock()
        log.info("stopped")


if __name__ == "__main__":
    sys.exit(main())
