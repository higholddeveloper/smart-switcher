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
from dataclasses import dataclass
from enum import Enum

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

    @property
    def key(self) -> tuple[str, Hashable]:
        # The process is part of the key because the OS reuses window handles.
        return (self.process.casefold(), self.window_id)


@dataclass(frozen=True)
class Decision:
    status: Status
    target: Layout | None = None  # layout to switch to now, if any

    @property
    def ignored(self) -> bool:
        """The window must be left completely alone, hotkeys included."""
        return self.status in (Status.EXCLUDED, Status.FULLSCREEN)


class LayoutManager:
    def __init__(self, config: AppConfig) -> None:
        self._config = config
        self._memory: dict[tuple[str, Hashable], Layout] = {}
        self._window: WindowInfo | None = None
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
        unchanged = (
            self._window is not None
            and self._window.key == window.key
            and self._status is status
        )
        self._window, self._status = window, status
        if unchanged:
            return Decision(status)

        target = None
        if status is Status.FIXED:
            target = self._config.find_rule(window.process).layout
        elif status is Status.REMEMBER:
            target = self._memory.get(window.key)
        return Decision(status, target)

    def update_layout(self, layout: Layout) -> None:
        """Record the current layout of the active window."""
        if self._window is not None and self._status is Status.REMEMBER:
            self._memory[self._window.key] = layout

    def remembered(self, window: WindowInfo) -> Layout | None:
        return self._memory.get(window.key)

    def forget(self, window: WindowInfo) -> None:
        """Drop the memory of a closed window."""
        self._memory.pop(window.key, None)
