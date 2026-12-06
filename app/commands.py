"""Quick commands: whole-message patterns that run without any AI call."""

from __future__ import annotations

import re
from dataclasses import dataclass, field


@dataclass(frozen=True)
class QuickCommand:
    action: str
    args: dict = field(default_factory=dict)


_FIXED = {
    "screenshot": QuickCommand("screenshot"),
    "ss": QuickCommand("screenshot"),
    "status": QuickCommand("system_status"),
    "lock": QuickCommand("lock"),
    "sleep": QuickCommand("sleep"),
    "restart": QuickCommand("restart"),
    "shutdown": QuickCommand("shutdown"),
    "shut down": QuickCommand("shutdown"),
    "cancel": QuickCommand("cancel_shutdown"),
    "mute": QuickCommand("mute"),
    "play": QuickCommand("media", {"key": "play_pause"}),
    "pause": QuickCommand("media", {"key": "play_pause"}),
    "play/pause": QuickCommand("media", {"key": "play_pause"}),
    "next": QuickCommand("media", {"key": "next"}),
    "prev": QuickCommand("media", {"key": "prev"}),
    "previous": QuickCommand("media", {"key": "prev"}),
    "help": QuickCommand("help"),
}

# At most four words after open/close: longer sentences go to the AI.
# Whitespace is collapsed first, so single spaces suffice; this form is linear
# (the earlier `(?:\S+\s?){1,4}` backtracked: 400 chars took 20 s).
_APP = re.compile(r"^(open|close) (\S+(?: \S+){0,3})$")
_VOLUME = re.compile(r"^volume (\d{1,3})$")
# Keyboard buttons carry an emoji in front ("📸 screenshot").
_LEADING_SYMBOLS = re.compile(r"^[^\w/]+")


def parse_quick(text: str) -> QuickCommand | None:
    norm = _LEADING_SYMBOLS.sub("", " ".join(text.lower().split()))
    if norm in _FIXED:
        return _FIXED[norm]

    if m := _VOLUME.match(norm):
        level = int(m.group(1))
        return QuickCommand("set_volume", {"level": level}) if level <= 100 else None

    if m := _APP.match(norm):
        verb, name = m.group(1), m.group(2).strip()
        return QuickCommand("open_app" if verb == "open" else "close_app", {"name": name})

    return None
