"""OS backends."""

from __future__ import annotations

import sys

from platforms.base import OSBackend


def create_backend() -> OSBackend:
    if sys.platform == "win32":
        from platforms.windows import WindowsBackend

        return WindowsBackend()
    if sys.platform.startswith("linux"):
        from platforms.linux_x11 import LinuxX11Backend

        return LinuxX11Backend()
    raise RuntimeError(f"unsupported platform: {sys.platform}")
