"""Per-application layout rules: exclusions/fullscreen -> fixed -> remember.

Pure logic with no OS calls. The service is expected to:

* call ``activate()`` with the foreground window, on every poll if convenient;
* switch the system layout if the decision has a ``target``;
* call ``update_layout()`` with the layout of that window while it has focus.

Windows keeps a layout per thread, so after a focus change the system already
reports the new window's layout. That is why the layout of the window being left
is collected while it is still focused, not at the moment of the switch.
"""

from __future__ import annotations

from collections.abc import Hashable
from dataclasses import dataclass, field
from enum import Enum

from core.chat_memory import ChatMemory, chat_id
from core.config import AppConfig, Layout, RuleMode


class Status(str, Enum):
    EXCLUDED = "excluded"
    FULLSCREEN = "fullscreen"  # excluded because of game mode
    FIXED = "fixed"
    REMEMBER = "remember"


@dataclass(frozen=True)
class WindowInfo:
    process: str
    window_id: Hashable = None  # None: remember per process
    is_fullscreen: bool = False
    title: str = field(default="", repr=False)  # may hold a contact's name: never log it


@dataclass(frozen=True)
class Decision:
    status: Status
    target: Layout | None = None  # layout to switch to now, if any

    @property
    def ignored(self) -> bool:
        """The window must be left completely alone, hotkeys included."""
        return self.status in (Status.EXCLUDED, Status.FULLSCREEN)


class LayoutManager:
    def __init__(self, config: AppConfig, chats: ChatMemory | None = None) -> None:
        self._config = config
        self._chats = chats or ChatMemory()
        self._memory: dict[tuple[str, Hashable], Layout] = {}
        self._window: WindowInfo | None = None
        self._key: tuple[str, Hashable] | None = None
        self._status: Status | None = None

    @property
    def window(self) -> WindowInfo | None:
        return self._window

    @property
    def status(self) -> Status | None:
        return self._status

    @property
    def hotkeys_allowed(self) -> bool:
        return self._status not in (Status.EXCLUDED, Status.FULLSCREEN)

    def set_config(self, config: AppConfig) -> None:
        """Apply changed settings; the next ``activate()`` re-evaluates the window."""
        self._config = config
        self._status = None

    def by_title(self, window: WindowInfo) -> bool:
        return bool(window.title) and self._config.remembers_by_title(window.process)

    def key(self, window: WindowInfo) -> tuple[str, Hashable]:
        """What a layout is remembered for: a window, or a chat inside a program."""
        process = window.process.casefold()
        if self.by_title(window):
            # Without the window id: the chat stays itself after a restart.
            return (process, chat_id(process, window.title))
        # The process is part of the key because the OS reuses window handles.
        return (process, window.window_id)

    def evaluate(self, window: WindowInfo) -> Status:
        if self._config.is_excluded(window.process):
            return Status.EXCLUDED
        if window.is_fullscreen and self._config.ignore_fullscreen:
            return Status.FULLSCREEN
        rule = self._config.find_rule(window.process)
        if rule is not None and rule.mode is RuleMode.FIXED:
            return Status.FIXED
        return Status.REMEMBER

    def activate(self, window: WindowInfo) -> Decision:
        """Register the foreground window.

        A target is returned only when the window or its status changes, so a
        layout the user switches by hand is not overridden on the next poll.
        """
        status = self.evaluate(window)
        key = self.key(window)
        unchanged = self._key == key and self._status is status
        self._window, self._key, self._status = window, key, status
        if unchanged:
            return Decision(status)

        target = None
        if status is Status.FIXED:
            target = self._config.find_rule(window.process).layout
        elif status is Status.REMEMBER:
            target = self.remembered(window)
            if target is None:
                if self.by_title(window):
                    target = self._config.title_default_layout
                elif self._config.new_windows_english:
                    target = Layout.EN
        return Decision(status, target)

    def update_layout(self, layout: Layout) -> None:
        """Record the current layout of the active window."""
        if self._window is not None and self._status is Status.REMEMBER:
            if self.by_title(self._window):
                self._chats.set(self._key[1], layout)
            else:
                self._memory[self._key] = layout

    def remembered(self, window: WindowInfo) -> Layout | None:
        if self.by_title(window):
            return self._chats.get(self.key(window)[1])
        return self._memory.get(self.key(window))

    def forget(self, window: WindowInfo) -> None:
        """Drop the memory of a closed window."""
        self._memory.pop(self.key(window), None)
