"""Linux X11 backend on xdotool, xprop, xkb-switch, xclip and python-xlib.

Not yet tried on a real Linux system.
"""

from __future__ import annotations

import os
import shlex
import subprocess
from pathlib import Path

from core.config import Layout
from core.layout_manager import WindowInfo
from platforms.base import APP_NAME, OSBackend, launch_command

_XKB_TO_LAYOUT = {"us": Layout.EN, "gb": Layout.EN, "ru": Layout.RU, "ua": Layout.UA}


def _run(*command: str, text_input: str | None = None) -> str | None:
    """Output of a command, or None if it is missing or fails."""
    try:
        # xclip stays alive to serve the selection: do not capture when writing.
        done = subprocess.run(
            command, input=text_input, text=True, timeout=2, check=True,
            stdout=subprocess.DEVNULL if text_input is not None else subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout or ""


def _layout_of(xkb_name: str) -> Layout | None:
    return _XKB_TO_LAYOUT.get(xkb_name.strip().split("(")[0])


def _autostart_file() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
    return Path(base) / "autostart" / "smart-switcher.desktop"


class LinuxX11Backend(OSBackend):
    def __init__(self) -> None:
        self._display = None

    def list_window_processes(self) -> list[str]:
        names = set()
        for window in (_run("xdotool", "search", "--onlyvisible", "--name", ".") or "").split():
            pid = (_run("xdotool", "getwindowpid", window) or "").strip()
            if pid.isdigit() and int(pid) != os.getpid():
                try:
                    names.add(os.path.basename(os.readlink(f"/proc/{pid}/exe")))
                except OSError:
                    pass
        return sorted(names, key=str.casefold)

    def get_active_app(self) -> WindowInfo | None:
        window = (_run("xdotool", "getactivewindow") or "").strip()
        pid = (_run("xdotool", "getwindowpid", window) or "").strip() if window else ""
        if not pid.isdigit() or int(pid) == os.getpid():
            return None
        try:
            name = os.path.basename(os.readlink(f"/proc/{pid}/exe"))
        except OSError:
            return None
        title = (_run("xdotool", "getwindowname", window) or "").strip()
        return WindowInfo(name, int(window), self.is_fullscreen(int(window)), title)

    def is_fullscreen(self, window_id) -> bool:
        state = _run("xprop", "-id", str(window_id), "_NET_WM_STATE") or ""
        return "_NET_WM_STATE_FULLSCREEN" in state

    def get_layout(self) -> Layout | None:
        return _layout_of(_run("xkb-switch", "-p") or "")

    def _xkb_names(self) -> dict[Layout, str]:
        names: dict[Layout, str] = {}
        for name in (_run("xkb-switch", "-l") or "").split():
            layout = _layout_of(name)
            if layout:
                names.setdefault(layout, name)
        return names

    def installed_layouts(self) -> set[Layout]:
        return set(self._xkb_names())

    def set_layout(self, layout: Layout) -> bool:
        name = self._xkb_names().get(layout)
        return name is not None and _run("xkb-switch", "-s", name) is not None

    def get_clipboard_text(self) -> str | None:
        return _run("xclip", "-selection", "clipboard", "-o")

    def set_clipboard_text(self, text: str | None) -> None:
        if _run("xclip", "-selection", "clipboard", "-i", text_input=text or "") is None:
            raise OSError("xclip failed")

    def pressed_modifiers(self) -> frozenset[str]:
        if self._display is None:
            from Xlib import display

            self._display = display.Display()
        mask = self._display.screen().root.query_pointer().mask
        bits = {"shift": 1, "ctrl": 4, "alt": 8, "cmd": 64}
        return frozenset(name for name, bit in bits.items() if mask & bit)

    def _key(self, combo: str) -> None:
        if _run("xdotool", "key", "--clearmodifiers", combo) is None:
            raise OSError("xdotool failed")

    def send_copy(self) -> None:
        self._key("ctrl+c")

    def send_paste(self) -> None:
        self._key("ctrl+v")

    def send_select_word(self) -> None:
        self._key("ctrl+shift+Left")

    def set_autostart(self, enabled: bool) -> None:
        path = _autostart_file()
        if not enabled:
            path.unlink(missing_ok=True)
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            f"[Desktop Entry]\nType=Application\nName={APP_NAME}\n"
            f"Exec={shlex.join(launch_command())}\nTerminal=false\n",
            encoding="utf-8",
        )

    def get_autostart(self) -> bool:
        return _autostart_file().exists()
