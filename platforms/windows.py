"""Windows backend on ctypes (user32, kernel32) and winreg."""

from __future__ import annotations

import ctypes
import os
import subprocess
import time
import winreg
from contextlib import contextmanager
from ctypes import wintypes

from core.config import Layout
from core.layout_manager import WindowInfo
from platforms.base import APP_NAME, OSBackend, launch_command

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
dwmapi = ctypes.WinDLL("dwmapi")

# LANGID primary language -> layout
_LANGUAGES = {0x09: Layout.EN, 0x19: Layout.RU, 0x22: Layout.UA}
# Shell surfaces: focusing them must not change anything, and the desktop covers
# the whole screen without being a fullscreen application.
_SHELL_CLASSES = frozenset({
    "Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd",
    # the "hidden icons" flyout of the tray (Windows 10 / 11)
    "NotifyIconOverflowWindow", "TopLevelWindowForOverflowXamlIsland",
    # Alt+Tab and task view
    "MultitaskingViewFrame", "XamlExplorerHostIslandWindow", "ForegroundStaging",
})
_RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"

VK_SHIFT, VK_CONTROL, VK_MENU, VK_LWIN, VK_RWIN = 0x10, 0x11, 0x12, 0x5B, 0x5C
VK_LEFT, VK_C, VK_V = 0x25, 0x43, 0x56
CF_UNICODETEXT = 13
WM_INPUTLANGCHANGEREQUEST = 0x0050


class _MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]


class _GUITHREADINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("flags", wintypes.DWORD),
                ("hwndActive", wintypes.HWND), ("hwndFocus", wintypes.HWND),
                ("hwndCapture", wintypes.HWND), ("hwndMenuOwner", wintypes.HWND),
                ("hwndMoveSize", wintypes.HWND), ("hwndCaret", wintypes.HWND),
                ("rcCaret", wintypes.RECT)]


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class _MOUSEINPUT(ctypes.Structure):  # only to give the union its real size
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD),
                ("dwExtraInfo", ctypes.c_size_t)]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("ki", _KEYBDINPUT), ("mi", _MOUSEINPUT)]


class _INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("u", _INPUTUNION)]


_WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)


def _declare(dll, name, restype, *argtypes):
    function = getattr(dll, name)
    function.restype, function.argtypes = restype, argtypes


# Explicit prototypes: the default int return type truncates 64-bit handles.
_declare(user32, "GetForegroundWindow", wintypes.HWND)
_declare(user32, "GetShellWindow", wintypes.HWND)
_declare(user32, "EnumWindows", wintypes.BOOL, _WNDENUMPROC, wintypes.LPARAM)
_declare(user32, "IsWindowVisible", wintypes.BOOL, wintypes.HWND)
_declare(user32, "GetWindowTextLengthW", ctypes.c_int, wintypes.HWND)
_declare(user32, "GetWindowTextW", ctypes.c_int, wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
_declare(user32, "GetWindowThreadProcessId", wintypes.DWORD,
         wintypes.HWND, ctypes.POINTER(wintypes.DWORD))
_declare(user32, "GetClassNameW", ctypes.c_int, wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
_declare(user32, "EnumChildWindows", wintypes.BOOL, wintypes.HWND, _WNDENUMPROC, wintypes.LPARAM)
_declare(user32, "GetWindowRect", wintypes.BOOL, wintypes.HWND, ctypes.POINTER(wintypes.RECT))
_declare(user32, "MonitorFromWindow", wintypes.HANDLE, wintypes.HWND, wintypes.DWORD)
_declare(user32, "GetMonitorInfoW", wintypes.BOOL, wintypes.HANDLE, ctypes.POINTER(_MONITORINFO))
_declare(user32, "IsZoomed", wintypes.BOOL, wintypes.HWND)
_declare(user32, "GetWindowLongW", wintypes.LONG, wintypes.HWND, ctypes.c_int)
_declare(user32, "GetGUIThreadInfo", wintypes.BOOL, wintypes.DWORD, ctypes.POINTER(_GUITHREADINFO))
_declare(user32, "GetKeyboardLayout", wintypes.HKL, wintypes.DWORD)
_declare(user32, "GetKeyboardLayoutList", ctypes.c_int, ctypes.c_int, ctypes.POINTER(wintypes.HKL))
_declare(user32, "PostMessageW", wintypes.BOOL,
         wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
_declare(user32, "GetAsyncKeyState", wintypes.SHORT, ctypes.c_int)
_declare(user32, "SendInput", wintypes.UINT, wintypes.UINT, ctypes.POINTER(_INPUT), ctypes.c_int)
_declare(user32, "MapVirtualKeyW", wintypes.UINT, wintypes.UINT, wintypes.UINT)
_declare(user32, "CreateWindowExW", wintypes.HWND, wintypes.DWORD, wintypes.LPCWSTR,
         wintypes.LPCWSTR, wintypes.DWORD, ctypes.c_int, ctypes.c_int, ctypes.c_int,
         ctypes.c_int, wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID)
_declare(user32, "DestroyWindow", wintypes.BOOL, wintypes.HWND)
_declare(user32, "OpenClipboard", wintypes.BOOL, wintypes.HWND)
_declare(user32, "CloseClipboard", wintypes.BOOL)
_declare(user32, "EmptyClipboard", wintypes.BOOL)
_declare(user32, "GetClipboardData", wintypes.HANDLE, wintypes.UINT)
_declare(user32, "SetClipboardData", wintypes.HANDLE, wintypes.UINT, wintypes.HANDLE)
_declare(user32, "GetClipboardSequenceNumber", wintypes.DWORD)
_declare(user32, "RegisterClipboardFormatW", wintypes.UINT, wintypes.LPCWSTR)
_declare(dwmapi, "DwmGetWindowAttribute", ctypes.c_long,
         wintypes.HWND, wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD)
_declare(kernel32, "OpenProcess", wintypes.HANDLE, wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
_declare(kernel32, "CloseHandle", wintypes.BOOL, wintypes.HANDLE)
_declare(kernel32, "QueryFullProcessImageNameW", wintypes.BOOL, wintypes.HANDLE,
         wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD))
_declare(kernel32, "GlobalAlloc", wintypes.HGLOBAL, wintypes.UINT, ctypes.c_size_t)
_declare(kernel32, "GlobalLock", wintypes.LPVOID, wintypes.HGLOBAL)
_declare(kernel32, "GlobalUnlock", wintypes.BOOL, wintypes.HGLOBAL)
_declare(kernel32, "GlobalFree", wintypes.HGLOBAL, wintypes.HGLOBAL)


def _window_pid(hwnd) -> tuple[int, int]:
    """(thread id, process id) of a window."""
    pid = wintypes.DWORD()
    thread = user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return thread, pid.value


def _is_cloaked(hwnd) -> bool:
    """Reported as visible but hidden: suspended Store apps, other desktops."""
    value = wintypes.DWORD()
    dwmapi.DwmGetWindowAttribute(hwnd, 14, ctypes.byref(value), ctypes.sizeof(value))
    return bool(value.value)


def _title(hwnd) -> str:
    buffer = ctypes.create_unicode_buffer(user32.GetWindowTextLengthW(hwnd) + 1)
    user32.GetWindowTextW(hwnd, buffer, len(buffer))
    return buffer.value


def _class_name(hwnd) -> str:
    buffer = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(hwnd, buffer, len(buffer))
    return buffer.value


def _process_name(pid: int) -> str | None:
    handle = kernel32.OpenProcess(0x1000, False, pid)  # QUERY_LIMITED_INFORMATION
    if not handle:
        return None
    try:
        buffer = ctypes.create_unicode_buffer(1024)
        size = wintypes.DWORD(len(buffer))
        if not kernel32.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(size)):
            return None
        return os.path.basename(buffer.value)
    finally:
        kernel32.CloseHandle(handle)


def _hosted_pid(hwnd, host_pid: int) -> int:
    """Store apps live inside ApplicationFrameHost.exe: find the real process."""
    found = [host_pid]

    @_WNDENUMPROC
    def visit(child, _):
        pid = _window_pid(child)[1]
        if pid != host_pid:
            found[0] = pid
            return False
        return True

    user32.EnumChildWindows(hwnd, visit, 0)
    return found[0]


class WindowsBackend(OSBackend):
    def __init__(self) -> None:
        # Without DPI awareness window and monitor rectangles are scaled
        # differently and fullscreen detection fails. Harmless if already set.
        try:
            user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
        except AttributeError:
            pass
        # Keeps our temporary clipboard writes out of the Win+V history.
        self._private_format = user32.RegisterClipboardFormatW(
            "ExcludeClipboardContentFromMonitorProcessing")

    # --- windows ----------------------------------------------------------

    def get_active_app(self) -> WindowInfo | None:
        hwnd = user32.GetForegroundWindow()
        if not hwnd or hwnd == user32.GetShellWindow() or _class_name(hwnd) in _SHELL_CLASSES:
            return None
        if _window_pid(hwnd)[1] == os.getpid():
            return None
        name = self._window_process(hwnd)
        if not name:
            return None
        return WindowInfo(name, hwnd, self.is_fullscreen(hwnd), _title(hwnd))

    @staticmethod
    def _window_process(hwnd) -> str | None:
        pid = _window_pid(hwnd)[1]
        name = _process_name(pid)
        if name and name.casefold() == "applicationframehost.exe":
            name = _process_name(_hosted_pid(hwnd, pid))
        return name

    def list_window_processes(self) -> list[str]:
        names: dict[str, str] = {}

        @_WNDENUMPROC
        def visit(hwnd, _):
            if (user32.IsWindowVisible(hwnd) and user32.GetWindowTextLengthW(hwnd)
                    and not _is_cloaked(hwnd)
                    and not user32.GetWindowLongW(hwnd, -20) & 0x80  # tool window
                    and _class_name(hwnd) not in _SHELL_CLASSES
                    and _window_pid(hwnd)[1] != os.getpid()):
                name = self._window_process(hwnd)
                # A frame without its app (a minimized Store app) is of no use.
                if name and name.casefold() != "applicationframehost.exe":
                    names.setdefault(name.casefold(), name)
            return True

        user32.EnumWindows(visit, 0)
        return [names[key] for key in sorted(names)]

    def is_fullscreen(self, window_id) -> bool:
        rect = wintypes.RECT()
        info = _MONITORINFO(cbSize=ctypes.sizeof(_MONITORINFO))
        monitor = user32.MonitorFromWindow(window_id, 2)  # nearest
        if not user32.GetWindowRect(window_id, ctypes.byref(rect)):
            return False
        if not user32.GetMonitorInfoW(monitor, ctypes.byref(info)):
            return False
        screen = info.rcMonitor
        covers = (rect.left <= screen.left and rect.top <= screen.top
                  and rect.right >= screen.right and rect.bottom >= screen.bottom)
        # A maximized window with a title bar also covers the screen when the
        # taskbar is hidden automatically.
        has_caption = user32.GetWindowLongW(window_id, -16) & 0x00C00000 == 0x00C00000
        return covers and not (user32.IsZoomed(window_id) and has_caption)

    # --- layout -----------------------------------------------------------

    def _focus_window(self):
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return None
        info = _GUITHREADINFO(cbSize=ctypes.sizeof(_GUITHREADINFO))
        if user32.GetGUIThreadInfo(_window_pid(hwnd)[0], ctypes.byref(info)) and info.hwndFocus:
            return info.hwndFocus
        return hwnd

    def _layout_handles(self) -> dict[Layout, int]:
        count = user32.GetKeyboardLayoutList(0, None)
        handles = (wintypes.HKL * count)()
        user32.GetKeyboardLayoutList(count, handles)
        result: dict[Layout, int] = {}
        for handle in handles:
            layout = _LANGUAGES.get(handle & 0x3FF)
            if layout:
                result.setdefault(layout, handle)
        return result

    def installed_layouts(self) -> set[Layout]:
        return set(self._layout_handles())

    def get_layout(self) -> Layout | None:
        hwnd = self._focus_window()
        if not hwnd:
            return None
        handle = user32.GetKeyboardLayout(_window_pid(hwnd)[0]) or 0
        return _LANGUAGES.get(handle & 0x3FF)

    def set_layout(self, layout: Layout) -> bool:
        hwnd, handle = self._focus_window(), self._layout_handles().get(layout)
        if not hwnd or not handle:
            return False
        return bool(user32.PostMessageW(hwnd, WM_INPUTLANGCHANGEREQUEST, 0, handle))

    # --- clipboard --------------------------------------------------------

    @contextmanager
    def _clipboard(self):
        # SetClipboardData needs an owner window; a hidden one is enough.
        owner = user32.CreateWindowExW(0, "STATIC", None, 0, 0, 0, 0, 0, None, None, None, None)
        try:
            for _ in range(50):  # another program may hold the clipboard briefly
                if user32.OpenClipboard(owner):
                    break
                time.sleep(0.01)
            else:
                raise OSError("clipboard is busy")
            try:
                yield
            finally:
                user32.CloseClipboard()
        finally:
            if owner:
                user32.DestroyWindow(owner)

    def get_clipboard_text(self) -> str | None:
        with self._clipboard():
            handle = user32.GetClipboardData(CF_UNICODETEXT)
            if not handle:
                return None
            pointer = kernel32.GlobalLock(handle)
            if not pointer:
                return None
            try:
                return ctypes.wstring_at(pointer)
            finally:
                kernel32.GlobalUnlock(handle)

    def _put(self, fmt: int, data: bytes) -> None:
        handle = kernel32.GlobalAlloc(0x0002, len(data))  # GMEM_MOVEABLE
        if not handle:
            raise MemoryError("GlobalAlloc failed")
        ctypes.memmove(kernel32.GlobalLock(handle), data, len(data))
        kernel32.GlobalUnlock(handle)
        if not user32.SetClipboardData(fmt, handle):
            kernel32.GlobalFree(handle)  # ownership was not transferred
            raise ctypes.WinError(ctypes.get_last_error())

    def set_clipboard_text(self, text: str | None) -> None:
        with self._clipboard():
            user32.EmptyClipboard()
            if text is not None:
                self._put(CF_UNICODETEXT, (text + "\0").encode("utf-16-le"))
                self._put(self._private_format, b"\0\0\0\0")

    def clipboard_sequence(self) -> int | None:
        return user32.GetClipboardSequenceNumber() or None

    # --- keys -------------------------------------------------------------

    def pressed_modifiers(self) -> frozenset[str]:
        def down(vk):
            return bool(user32.GetAsyncKeyState(vk) & 0x8000)

        states = {"ctrl": down(VK_CONTROL), "shift": down(VK_SHIFT), "alt": down(VK_MENU),
                  "cmd": down(VK_LWIN) or down(VK_RWIN)}
        return frozenset(name for name, held in states.items() if held)

    def _chord(self, *keys: int) -> None:
        events = [(vk, False) for vk in keys] + [(vk, True) for vk in reversed(keys)]
        inputs = (_INPUT * len(events))()
        for item, (vk, release) in zip(inputs, events):
            flags = 0x0002 if release else 0  # KEYEVENTF_KEYUP
            if vk == VK_LEFT:
                flags |= 0x0001  # extended: the arrow, not numpad 4
            item.type = 1  # INPUT_KEYBOARD
            item.u.ki = _KEYBDINPUT(vk, user32.MapVirtualKeyW(vk, 0), flags, 0, 0)
        # Virtual-key codes, so Ctrl+C works whatever layout is active.
        if user32.SendInput(len(inputs), inputs, ctypes.sizeof(_INPUT)) != len(inputs):
            raise ctypes.WinError(ctypes.get_last_error())

    def send_copy(self) -> None:
        self._chord(VK_CONTROL, VK_C)

    def send_paste(self) -> None:
        self._chord(VK_CONTROL, VK_V)

    def send_select_word(self) -> None:
        self._chord(VK_CONTROL, VK_SHIFT, VK_LEFT)

    # --- autostart --------------------------------------------------------

    def set_autostart(self, enabled: bool) -> None:
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, _RUN_KEY) as key:
            if enabled:
                command = subprocess.list2cmdline(launch_command())
                winreg.SetValueEx(key, APP_NAME, 0, winreg.REG_SZ, command)
            else:
                try:
                    winreg.DeleteValue(key, APP_NAME)
                except FileNotFoundError:
                    pass

    def get_autostart(self) -> bool:
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_KEY) as key:
                winreg.QueryValueEx(key, APP_NAME)
            return True
        except FileNotFoundError:
            return False
