"""Orchestrator: window monitoring, layout rules and hotkey actions.

Everything that touches the OS runs on one worker thread. The keyboard hook and
the UI only put commands on a queue: a low-level hook that blocks is removed by
Windows, and a single thread needs no locks.
"""

from __future__ import annotations

import logging
import queue
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

from core import converter
from core.chat_memory import ChatMemory
from core.config import AppConfig, Hotkeys, Layout
from core.hotkeys import HotkeyMatcher
from core.layout_manager import LayoutManager, Status, WindowInfo
from platforms.base import OSBackend

log = logging.getLogger(__name__)

POLL_INTERVAL = 0.2
COPY_TIMEOUT = 0.5
RELEASE_TIMEOUT = 2.0
SETTLE_POLLS = 6  # about a second of checking that a switch took effect
CHAT_SETTLE_POLLS = 2  # a chat change inside a window: nothing to wait for
ACTIONS = tuple(Hotkeys.model_fields)
_SENTINEL = "⁣smart-switcher⁣"


@dataclass(frozen=True)
class State:
    """What the tray needs to show."""

    window: WindowInfo | None = None
    status: Status | None = None
    layout: Layout | None = None
    paused: bool = False


class SwitcherService:
    def __init__(
        self,
        backend: OSBackend,
        config: AppConfig,
        on_state: Callable[[State], None] | None = None,
        sleep: Callable[[float], None] = time.sleep,
        chats: ChatMemory | None = None,
        tabs: ChatMemory | None = None,
    ) -> None:
        self.backend = backend
        self.config = config
        self.manager = LayoutManager(config, chats, tabs)
        self.state = State()
        self.paused = False
        self.hotkeys_suspended = False  # set while the UI records a hotkey
        self._on_state = on_state  # called on the worker thread
        self._sleep = sleep
        self._matcher = self._new_matcher(config)
        self._queue: queue.Queue[Callable[[], None] | None] = queue.Queue()
        self._thread: threading.Thread | None = None
        self._listener = None
        # (window key, converted text, its layout): repeating the hotkey on our
        # own output continues the EN -> RU -> UA cycle.
        self._last: tuple | None = None
        # (window key, wanted layout, polls left) while a switch is being verified
        self._settling: tuple | None = None

    # --- lifecycle (any thread) -------------------------------------------

    def start(self) -> None:
        from pynput import keyboard

        self._thread = threading.Thread(target=self._run, name="switcher", daemon=True)
        self._thread.start()
        self._listener = keyboard.Listener(on_press=self._on_press, on_release=self._on_release)
        self._listener.start()

    def stop(self) -> None:
        if self._listener:
            self._listener.stop()
        if self._thread:
            self._queue.put(None)
            self._thread.join(timeout=5)

    def post_action(self, action: str) -> None:
        self._queue.put(lambda: self.run_action(action))

    def post_config(self, config: AppConfig) -> None:
        self._queue.put(lambda: self.set_config(config))

    # --- keyboard hook thread ---------------------------------------------

    def _on_press(self, key, injected: bool = False) -> None:
        name = key_name(key)
        if not name:
            return
        action = self._matcher.press(name, self.backend.pressed_modifiers())
        if action and not self.hotkeys_suspended:
            self.post_action(action)

    def _on_release(self, key, injected: bool = False) -> None:
        name = key_name(key)
        if name:
            self._matcher.release(name)

    # --- worker thread ----------------------------------------------------

    def _run(self) -> None:
        next_poll = 0.0
        while True:
            try:
                command = self._queue.get(timeout=max(0.0, next_poll - time.monotonic()))
                if command is None:
                    return
            except queue.Empty:
                command = self.poll
                next_poll = time.monotonic() + POLL_INTERVAL
            try:
                command()
            except Exception:  # one failed action must not stop the service
                log.exception("switcher command failed")

    @staticmethod
    def _new_matcher(config: AppConfig) -> HotkeyMatcher:
        return HotkeyMatcher(config.hotkeys.model_dump())

    def set_config(self, config: AppConfig) -> None:
        self.config = config
        self._settling = None
        self.manager.set_config(config)
        self._matcher = self._new_matcher(config)
        self.poll()

    def toggle_pause(self) -> None:
        self.paused = not self.paused
        self._settling = None
        if not self.paused:
            self.manager.set_config(self.config)  # re-apply to the current window
        self.poll()

    def poll(self) -> None:
        """Look at the foreground window and apply the rules."""
        window = self.backend.get_active_app()
        if window is None:  # desktop, taskbar, our own menu: keep the last state
            self._publish(State(self.state.window, self.state.status, self.state.layout,
                                self.paused))
            return

        if self.paused:
            status = self.manager.evaluate(window)
            self._publish(State(window, status, self.backend.get_layout(), True))
            return

        previous = self.manager.window
        decision = self.manager.activate(window)
        key = self.manager.key(window)
        same_window = previous is not None and previous.window_id == window.window_id
        if decision.target:
            # A short check keeps a manual switch right after opening a chat.
            polls = CHAT_SETTLE_POLLS if same_window and self.manager.by_title(window) else SETTLE_POLLS
            self._settling = (key, decision.target, polls)
        elif self._settling and (self._settling[0] != key or decision.ignored):
            # A browser page may rename itself while a switch is still being
            # verified: the switch then carries over to the new title.
            carry = same_window and not decision.ignored and self.manager.by_tab(window)
            self._settling = (key, *self._settling[1:]) if carry else None

        if self._settling:
            layout = self._settle(window)
        else:
            layout = self.backend.get_layout()
            if layout:
                self.manager.update_layout(layout)
        self._publish(State(window, decision.status, layout, False))

    def _settle(self, window: WindowInfo) -> Layout:
        """Check a requested switch and repeat it until the window has settled.

        A window that is being restored may drop the request, or Windows may put
        the previous layout back afterwards. Nothing is remembered meanwhile,
        otherwise that foreign layout would replace the window's own one. Polls
        count only while the window has focus: a brief focus during Win+D does
        not use them up.
        """
        key, target, left = self._settling
        actual = self.backend.get_layout()
        if actual is not target:
            log.info("switch to %s for %s (%s), now %s", target.value, window.process,
                     window.window_id, actual.value if actual else None)
            if not self.backend.set_layout(target):
                log.warning("layout %s is not available", target.value)
                left = 0
        left -= 1
        self._settling = (key, target, left) if left > 0 else None
        if left == 0 and actual is not target:
            log.warning("%s did not accept %s", window.process, target.value)
        return target

    def _publish(self, state: State) -> None:
        if state != self.state:
            self.state = state
            log.info("window %s (%s) status=%s layout=%s paused=%s",
                     state.window.process if state.window else None,
                     state.window.window_id if state.window else None,
                     state.status.value if state.status else None,
                     state.layout.value if state.layout else None, state.paused)
            if self._on_state:
                self._on_state(state)

    def run_action(self, action: str) -> None:
        if action == "toggle_pause":
            self.toggle_pause()
            return
        if action not in ACTIONS:
            raise ValueError(f"unknown action {action!r}")

        self.poll()  # the focus may have changed since the last poll
        window = self.backend.get_active_app()
        if self.paused or window is None or self.manager.evaluate(window) in (
            Status.EXCLUDED, Status.FULLSCREEN,
        ):
            return
        # Keys still held from the hotkey would turn Ctrl+C into Ctrl+Shift+C.
        if not self._wait(lambda: not self.backend.pressed_modifiers(), RELEASE_TIMEOUT):
            return
        if action == "convert_last_word":
            self.backend.send_select_word()
            self._sleep(self.config.clipboard_delay_ms / 1000)
        self._convert_selection(window, cycle=action == "cycle_layout")

    def _wait(self, condition: Callable[[], bool], timeout: float) -> bool:
        for _ in range(int(timeout / 0.01)):
            if condition():
                return True
            self._sleep(0.01)
        return condition()

    def _copy_selection(self) -> str | None:
        """Ctrl+C and return the copied text, or None if nothing was copied."""
        delay = self.config.clipboard_delay_ms / 1000
        sequence = self.backend.clipboard_sequence()
        if sequence is None:
            self.backend.set_clipboard_text(_SENTINEL)
            copied = lambda: self.backend.get_clipboard_text() not in (_SENTINEL, None, "")
        else:
            copied = lambda: self.backend.clipboard_sequence() != sequence
        self.backend.send_copy()
        if not self._wait(copied, max(COPY_TIMEOUT, delay)):
            return None
        self._sleep(delay)  # let the application finish writing all formats
        return self.backend.get_clipboard_text()

    def _plan(self, text: str, window: WindowInfo, cycle: bool) -> converter.ConversionResult:
        config = self.config
        active = config.active_layouts
        repeated = self._last is not None and self._last[:2] == (self.manager.key(window), text)
        if repeated:
            source = self._last[2]
        else:
            source = converter.detect_layout(text, config.cyrillic_layout, self.backend.get_layout())
        if source is None:
            return converter.ConversionResult(text, None, None)
        if not (cycle or repeated):
            target = config.cyrillic_layout if source is Layout.EN else Layout.EN
            return converter.ConversionResult(
                converter.convert(text, source, target), source, target)
        # RU and UA spell many words with the same keys. Skip a step that would
        # change nothing, otherwise the key press looks broken.
        target = source
        for _ in active:
            target = converter.next_layout(target, active)
            converted = converter.convert(text, source, target)
            if target is not source and converted != text:
                return converter.ConversionResult(converted, source, target)
        return converter.ConversionResult(text, None, None)

    def _convert_selection(self, window: WindowInfo, cycle: bool) -> None:
        saved = self.backend.get_clipboard_text()
        sequence = self.backend.clipboard_sequence()
        try:
            text = self._copy_selection()
            if not text or text == _SENTINEL:
                return
            result = self._plan(text, window, cycle)
            if result.target is None:
                return
            if result.text != text:
                self.backend.set_clipboard_text(result.text)
                # Pasting at once sometimes inserted nothing and so erased the
                # selection: give the clipboard time to settle.
                self._sleep(self.config.clipboard_delay_ms / 1000)
                self.backend.send_paste()
                # Restoring too early would make the application paste the old text.
                self._sleep(self.config.clipboard_delay_ms / 1000)
            self._settling = None  # the conversion decides the layout now
            self.backend.set_layout(result.target)
            self.manager.update_layout(result.target)
            self._last = (self.manager.key(window), result.text, result.target)
        finally:
            # Leave the clipboard alone if nothing wrote to it: rewriting it would
            # lose images or files that we cannot save as text.
            if sequence is None or self.backend.clipboard_sequence() != sequence:
                self.backend.set_clipboard_text(saved)


def key_name(key) -> str | None:
    """Name of a pynput key in the vocabulary of core.hotkeys."""
    if key is None:
        return None
    name = getattr(key, "name", None)  # pynput.keyboard.Key
    if name:
        return name
    vk = getattr(key, "vk", None)
    if vk == 0x03:  # Windows reports Ctrl+Pause as VK_CANCEL ("Break")
        return "pause"
    # Letter and digit codes do not depend on the active layout.
    if vk is not None and (0x30 <= vk <= 0x39 or 0x41 <= vk <= 0x5A):
        return chr(vk).lower()
    char = getattr(key, "char", None)  # X11 keysyms
    return char.lower() if char else None
