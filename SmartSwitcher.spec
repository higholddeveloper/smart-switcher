# PyInstaller build description. Run it through build.py, which also makes the icon.
import sys
from pathlib import Path

ROOT = Path(SPECPATH)
ICON = ROOT / "build" / "app.ico"

# Parts of Qt and Python that a widgets-only, offline application never loads.
UNUSED = (
    "opengl32sw",  # software OpenGL, the largest single file
    "qt6network", "qtnetwork", "libssl", "libcrypto",
    "qt6pdf", "qt6qml", "qt6quick", "qt6virtualkeyboard", "qt6opengl", "qt6svg",
    "/translations/", "/plugins/tls/", "/plugins/networkinformation/",
    "/plugins/imageformats/", "/plugins/iconengines/", "/plugins/generic/",
    "/plugins/platforminputcontexts/", "qdirect2d", "qminimal", "qoffscreen",
)


def wanted(entry):
    name = "/" + entry[0].replace("\\", "/").lower()
    # The ICO plugin writes and reads Windows icons: keep it.
    return "qico" in name or not any(part in name for part in UNUSED)


a = Analysis(
    [str(ROOT / "main.py")],
    pathex=[str(ROOT)],
    excludes=["pytest", "setuptools", "ssl", "_ssl", "_hashlib", "PySide6.QtNetwork"],
)
a.binaries = [entry for entry in a.binaries if wanted(entry)]
a.datas = [entry for entry in a.datas if wanted(entry)]

exe = EXE(
    PYZ(a.pure),
    a.scripts,
    a.binaries,
    a.datas,
    name="SmartSwitcher",
    console=False,
    upx=False,  # packed executables are flagged by antivirus more often
    icon=str(ICON) if sys.platform == "win32" else None,
)
