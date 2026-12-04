"""Owns the saved configuration and applies changes to it. No Qt here."""

from __future__ import annotations

import logging
from collections.abc import Callable
from pathlib import Path

from core.config import AppConfig, Layout, RuleMode, default_config_path
from core.switcher_service import SwitcherService

log = logging.getLogger(__name__)


class AppController:
    def __init__(
        self,
        service: SwitcherService,
        config: AppConfig,
        path: Path | None = None,
    ) -> None:
        self.service = service
        self.backend = service.backend
        self.path = path or default_config_path()
        # The service works on its own thread, so it always gets a copy.
        self._config = config.model_copy(deep=True)
        self.listeners: list[Callable[[], None]] = []

    @property
    def config(self) -> AppConfig:
        """A copy: change it and pass it to apply()."""
        return self._config.model_copy(deep=True)

    def apply(self, config: AppConfig) -> None:
        """Save and activate a new configuration.

        Raises OSError if it cannot be saved or autostart cannot be changed;
        nothing is activated in that case.
        """
        config = config.model_copy(deep=True)
        if config.autostart != self._config.autostart:
            self.backend.set_autostart(config.autostart)
        try:
            config.save(self.path)
        except OSError:
            if config.autostart != self._config.autostart:
                self.backend.set_autostart(self._config.autostart)
            raise
        self._config = config
        self.service.post_config(config.model_copy(deep=True))
        for listener in self.listeners:
            listener()

    def refresh_autostart(self) -> None:
        """Rewrite the autostart entry in case the program has been moved."""
        if self._config.autostart:
            try:
                self.backend.set_autostart(True)
            except OSError:
                log.exception("cannot update autostart")

    # --- quick actions of the tray menu ------------------------------------

    def set_fixed(self, process: str, layout: Layout) -> None:
        config = self.config
        config.remove_exclusion(process)
        config.set_rule(process, RuleMode.FIXED, layout)
        self.apply(config)

    def set_remember(self, process: str) -> None:
        config = self.config
        config.remove_exclusion(process)
        config.remove_rule(process)
        self.apply(config)

    def set_excluded(self, process: str, excluded: bool) -> None:
        config = self.config
        if excluded:
            config.add_exclusion(process)
        else:
            config.remove_exclusion(process)
        self.apply(config)

    def set_autostart(self, enabled: bool) -> None:
        config = self.config
        config.autostart = enabled
        self.apply(config)
