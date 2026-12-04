"""Layouts remembered per chat, recognised by the window title.

Telegram Desktop titles its window after the open chat. Chat names are private,
so only their hashes are kept and written to disk. This hides names from a casual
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

LIMIT = 2000  # chats; the least recently changed are dropped first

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
    text = f"{process.casefold()}\0{chat_name(title)}"
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:32]


class ChatMemory:
    def __init__(self, path: Path | None = None) -> None:
        """``path`` None keeps the memory only until exit."""
        self.path = path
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
        if self._chats.get(key) is layout:
            return  # called on every poll: write only changes
        self._chats.pop(key, None)
        self._chats[key] = layout
        while len(self._chats) > LIMIT:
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
