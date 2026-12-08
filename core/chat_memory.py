"""Layouts remembered per chat or browser tab, recognised by the window title.

Telegram Desktop titles its window after the open chat, a browser after the open
tab. These names are private, so only their hashes are kept and written to disk. This hides names from a casual
look at the file; it is not strong protection, a guessed name can be checked.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
from pathlib import Path

from core.config import Layout

log = logging.getLogger(__name__)

LIMIT = 2000  # chats; the least recently used are dropped first
TAB_LIMIT = 5000  # pages pile up much faster than chats

_BIDI = dict.fromkeys(map(ord, "‎‏‪‫‬‭‮⁦⁧⁨⁩"))


def chat_name(title: str) -> str:
    """The title without unread counters, which change while the chat stays.

    Telegram builds: "(3) Name – (12)" or "(3) Name @ Account (12)".
    """
    name = title.translate(_BIDI).strip()
    name = re.sub(r"^\(\d+\)\s+", "", name)  # unread in this chat
    name = re.sub(r"\s+–(\s*\(\d+\))?$", "", name)  # total unread
    name = re.sub(r"( @ .+?)\s+\(\d+\)$", r"\1", name)  # total after the account
    return name.strip()


def chat_id(process: str, title: str) -> str:
    return _hash(process, chat_name(title))


def _hash(process: str, name: str) -> str:
    text = f"{process.casefold()}\0{name}"
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:32]


_BROWSER = re.compile(r"(^|\s+[-–—]\s+)(Google Chrome|Mozilla Firefox)\b.*$")
_NEW_TAB = frozenset({"", "New Tab", "Новая вкладка", "Нова вкладка"})


def page_name(title: str) -> str:
    """The tab title without the browser name and unread counters."""
    name = _BROWSER.sub("", title.translate(_BIDI).strip())
    name = re.sub(r"\(\d{1,3}\+?\)", "", name)  # "(3) YouTube", "Inbox (12) - Gmail"
    name = re.sub(r"^\s*[•●*]\s*", "", name)  # unread marker
    return " ".join(name.split())


def is_new_tab(title: str) -> bool:
    return page_name(title) in _NEW_TAB


def tab_id(process: str, title: str) -> str:
    return _hash(process, page_name(title))


class ChatMemory:
    def __init__(self, path: Path | None = None, limit: int = LIMIT) -> None:
        """``path`` None keeps the memory only until exit."""
        self.path = path
        self.limit = limit
        self._chats: dict[str, Layout] = {}
        if path and path.exists():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                self._chats = {key: Layout(value) for key, value in data["chats"].items()}
            except (OSError, ValueError, KeyError, TypeError, AttributeError):
                log.warning("cannot read %s, starting with an empty chat memory", path)

    def get(self, key: str) -> Layout | None:
        return self._chats.get(key)

    def set(self, key: str, layout: Layout) -> None:
        previous = self._chats.pop(key, None)
        self._chats[key] = layout  # the most recently used go last
        if previous is layout:
            return  # called on every poll: write only changes
        while len(self._chats) > self.limit:
            del self._chats[next(iter(self._chats))]
        self._save()

    def _save(self) -> None:
        if not self.path:
            return
        data = {"version": 1, "chats": {k: v.value for k, v in self._chats.items()}}
        temporary = self.path.with_name(self.path.name + ".tmp")
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temporary.write_text(json.dumps(data), encoding="utf-8")
            os.replace(temporary, self.path)
        except OSError:
            log.exception("cannot save the chat memory")
