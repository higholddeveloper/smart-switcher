"""The interface between the platform-independent service and an OS."""

from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path

from core.config import Layout
from core.layout_manager import WindowInfo

APP_NAME = "SmartSwitcher"


class OSBackend(ABC):
    # --- windows ----------------------------------------------------------

    @abstractmethod
    def get_active_app(self) -> WindowInfo | None:
        """The foreground window, or None for our own windows and the desktop shell."""

    @abstractmethod
    def is_fullscreen(self, window_id) -> bool: ...

    def list_window_processes(self) -> list[str]:
        """Process names that own a visible window, sorted."""
        return []

    # --- layout -----------------------------------------------------------

    @abstractmethod
    def get_layout(self) -> Layout | None:
        """Layout of the foreground window; None if unknown or not EN/RU/UA."""

    @abstractmethod
    def set_layout(self, layout: Layout) -> bool:
        """Request a switch. False if the layout is not installed."""

    @abstractmethod
    def installed_layouts(self) -> set[Layout]: ...

    # --- clipboard and keys ----------------------------------------------

    @abstractmethod
    def get_clipboard_text(self) -> str | None: ...

    @abstractmethod
    def set_clipboard_text(self, text: str | None) -> None:
        """Replace the clipboard with ``text``; None empties it."""

    def clipboard_sequence(self) -> int | None:
        """A counter that changes with the clipboard, or None if unsupported."""
        return None

    @abstractmethod
    def pressed_modifiers(self) -> frozenset[str]:
        """Which of "ctrl", "shift", "alt", "cmd" are physically held."""

    @abstractmethod
    def send_copy(self) -> None: ...

    @abstractmethod
    def send_paste(self) -> None: ...

    @abstractmethod
    def send_select_word(self) -> None:
        """Ctrl+Shift+Left."""

    # --- autostart --------------------------------------------------------

    @abstractmethod
    def set_autostart(self, enabled: bool) -> None: ...

    @abstractmethod
    def get_autostart(self) -> bool: ...


def launch_command() -> list[str]:
    """Command line that starts this application."""
    import sys

    if getattr(sys, "frozen", False):  # PyInstaller
        return [sys.executable]
    interpreter = Path(sys.executable)
    windowless = interpreter.with_name("pythonw.exe")
    if windowless.exists():
        interpreter = windowless
    return [str(interpreter), str(Path(__file__).resolve().parent.parent / "main.py")]
