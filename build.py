"""Build the single-file executable: python build.py -> dist/SmartSwitcher(.exe)."""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BUILD = ROOT / "build"


def make_ico() -> Path:
    """The executable's icon, drawn by the same code as the tray icon."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen" if sys.platform != "win32" else "windows")
    from PySide6.QtWidgets import QApplication

    from core.config import Layout
    from ui.tray import make_icon

    app = QApplication.instance() or QApplication([])
    path = BUILD / "app.ico"
    BUILD.mkdir(exist_ok=True)
    if not make_icon(Layout.EN, False).pixmap(64, 64).save(str(path), "ICO"):
        raise RuntimeError("cannot write the icon")
    del app
    return path


def main() -> None:
    import PyInstaller.__main__

    sys.path.insert(0, str(ROOT))
    if sys.platform == "win32":
        make_ico()
    PyInstaller.__main__.run([
        str(ROOT / "SmartSwitcher.spec"),
        "--noconfirm",
        "--clean",
        f"--distpath={ROOT / 'dist'}",
        f"--workpath={BUILD}",
    ])


if __name__ == "__main__":
    main()
