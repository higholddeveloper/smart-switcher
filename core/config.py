"""Configuration models, persistence and JSON export/import."""

from __future__ import annotations

import json
import os
import sys
import tempfile
from enum import Enum
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from core.hotkeys import Hotkey, parse_hotkey

CONFIG_VERSION = 1


class Layout(str, Enum):
    EN = "EN"
    RU = "RU"
    UA = "UA"


class RuleMode(str, Enum):
    FIXED = "fixed"
    REMEMBER = "remember"


class ConfigError(Exception):
    """A config file cannot be read, parsed or validated."""


class _Model(BaseModel):
    # extra="forbid" turns typos in a hand-edited file into errors instead of
    # silently dropping the setting.
    model_config = ConfigDict(extra="forbid", validate_assignment=True)


def _clean_process_name(name: str) -> str:
    name = name.strip()
    if not name:
        raise ValueError("process name must not be empty")
    if "/" in name or "\\" in name:
        # A full path picked in a file dialog: keep only the executable name.
        name = name.replace("\\", "/").rstrip("/").rsplit("/", 1)[-1]
    return name


def same_process(a: str, b: str) -> bool:
    return a.casefold() == b.casefold()


class AppRule(_Model):
    process: str
    mode: RuleMode = RuleMode.REMEMBER
    layout: Layout | None = None

    @field_validator("process")
    @classmethod
    def _process(cls, value: str) -> str:
        return _clean_process_name(value)

    @model_validator(mode="before")
    @classmethod
    def _drop_layout_for_remember(cls, data):
        if isinstance(data, dict) and data.get("mode", RuleMode.REMEMBER) == RuleMode.REMEMBER:
            data = {**data, "layout": None}
        return data

    @model_validator(mode="after")
    def _fixed_needs_layout(self) -> AppRule:
        if self.mode is RuleMode.FIXED and self.layout is None:
            raise ValueError(f"rule for {self.process!r}: fixed mode requires a layout")
        return self


class Hotkeys(_Model):
    """Hotkeys in the "<ctrl>+<shift>+a" syntax of core.hotkeys. An empty string disables one."""

    convert_selection: str = "<pause>"
    convert_last_word: str = "<shift>+<pause>"
    toggle_pause: str = "<ctrl>+<alt>+<pause>"
    cycle_layout: str = ""

    @model_validator(mode="after")
    def _valid_and_unique(self) -> Hotkeys:
        used: dict[Hotkey, str] = {}
        for name in type(self).model_fields:
            combo = getattr(self, name)
            if not combo:
                continue
            key = parse_hotkey(combo)
            if key in used:
                raise ValueError(f"hotkey {combo!r} is assigned to both {used[key]} and {name}")
            used[key] = name
        return self


def default_rules() -> list[AppRule]:
    return [
        AppRule(process="WindowsTerminal.exe", mode=RuleMode.FIXED, layout=Layout.EN),
        AppRule(process="PowerToys.PowerLauncher.exe", mode=RuleMode.FIXED, layout=Layout.EN),
    ]


def default_exclusions() -> list[str]:
    return ["cs2.exe", "dota2.exe", "mstsc.exe"]


class AppConfig(_Model):
    version: int = CONFIG_VERSION
    rules: list[AppRule] = Field(default_factory=default_rules)
    exclusions: list[str] = Field(default_factory=default_exclusions)
    ignore_fullscreen: bool = True
    hotkeys: Hotkeys = Field(default_factory=Hotkeys)
    # Programs whose layout is remembered per window title, that is per chat.
    title_memory: list[str] = Field(default_factory=lambda: ["Telegram.exe"])
    title_default_layout: Layout = Layout.RU  # for a chat seen for the first time
    # Browsers: the window title is the open tab, a layout is remembered per page.
    tab_memory: list[str] = Field(default_factory=lambda: ["chrome.exe", "firefox.exe"])
    tab_default_layout: Layout = Layout.EN  # for a new tab or a new browser window
    # A window seen for the first time: switch to EN, or keep the current layout.
    new_windows_english: bool = True
    active_layouts: list[Layout] = Field(default_factory=lambda: [Layout.EN, Layout.RU, Layout.UA])
    cyrillic_layout: Layout = Layout.RU
    autostart: bool = False
    clipboard_delay_ms: int = Field(default=100, ge=10, le=2000)

    @field_validator("version")
    @classmethod
    def _supported_version(cls, value: int) -> int:
        if value != CONFIG_VERSION:
            raise ValueError(f"unsupported config version {value}, expected {CONFIG_VERSION}")
        return value

    @field_validator("rules")
    @classmethod
    def _unique_rules(cls, rules: list[AppRule]) -> list[AppRule]:
        # The last rule for a process wins.
        unique = {rule.process.casefold(): rule for rule in rules}
        return list(unique.values())

    @field_validator("exclusions", "title_memory", "tab_memory")
    @classmethod
    def _unique_exclusions(cls, names: list[str]) -> list[str]:
        unique: dict[str, str] = {}
        for name in map(_clean_process_name, names):
            unique.setdefault(name.casefold(), name)
        return list(unique.values())

    @field_validator("active_layouts")
    @classmethod
    def _unique_layouts(cls, layouts: list[Layout]) -> list[Layout]:
        layouts = list(dict.fromkeys(layouts))
        if Layout.EN not in layouts or len(layouts) < 2:
            raise ValueError("active layouts must include EN and at least one of RU/UA")
        return layouts

    @model_validator(mode="after")
    def _cyrillic_is_active(self) -> AppConfig:
        if self.cyrillic_layout is Layout.EN:
            raise ValueError("cyrillic_layout must be RU or UA")
        if self.cyrillic_layout not in self.active_layouts:
            raise ValueError(f"cyrillic_layout {self.cyrillic_layout.value} is not an active layout")
        return self

    # --- rules and exclusions ---------------------------------------------

    def find_rule(self, process: str) -> AppRule | None:
        return next((r for r in self.rules if same_process(r.process, process)), None)

    def set_rule(self, process: str, mode: RuleMode, layout: Layout | None = None) -> None:
        rule = AppRule(process=process, mode=mode, layout=layout)
        others = [r for r in self.rules if not same_process(r.process, rule.process)]
        self.rules = [*others, rule]

    def remove_rule(self, process: str) -> None:
        self.rules = [r for r in self.rules if not same_process(r.process, process)]

    def is_excluded(self, process: str) -> bool:
        return any(same_process(name, process) for name in self.exclusions)

    def remembers_by_title(self, process: str) -> bool:
        return any(same_process(name, process) for name in self.title_memory)

    def remembers_by_tab(self, process: str) -> bool:
        return any(same_process(name, process) for name in self.tab_memory)

    def add_exclusion(self, process: str) -> None:
        self.exclusions = [*self.exclusions, process]

    def remove_exclusion(self, process: str) -> None:
        self.exclusions = [n for n in self.exclusions if not same_process(n, process)]

    # --- persistence ------------------------------------------------------

    def export_json(self, path: str | os.PathLike[str]) -> None:
        """Write the whole config to ``path`` atomically."""
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        text = json.dumps(self.model_dump(mode="json"), ensure_ascii=False, indent=2)
        fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".config-", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as file:
                file.write(text + "\n")
            os.replace(tmp, path)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)

    @classmethod
    def import_json(cls, path: str | os.PathLike[str]) -> AppConfig:
        """Read and validate a config file. Raises ConfigError on any problem."""
        try:
            # utf-8-sig: Notepad may add a BOM to a hand-edited file.
            data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            raise ConfigError(f"cannot read {path}: {exc}") from exc
        # Without this check any unrelated JSON object such as {} would be
        # accepted and replace the user's settings with defaults.
        if not isinstance(data, dict) or "version" not in data:
            raise ConfigError(f"{path} is not a SmartSwitcher config (no 'version' field)")
        try:
            return cls.model_validate(data)
        except ValidationError as exc:
            raise ConfigError(f"invalid config {path}: {exc}") from exc

    def save(self, path: str | os.PathLike[str] | None = None) -> None:
        self.export_json(path or default_config_path())

    @classmethod
    def load(cls, path: str | os.PathLike[str] | None = None) -> AppConfig:
        """Load the stored config, or defaults if there is no file yet.

        A broken file raises ConfigError and is left untouched.
        """
        path = Path(path or default_config_path())
        if not path.exists():
            return cls()
        return cls.import_json(path)


def default_config_path() -> Path:
    if sys.platform == "win32":
        base = os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming"
        return Path(base) / "SmartSwitcher" / "config.json"
    base = os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
    return Path(base) / "smart-switcher" / "config.json"
