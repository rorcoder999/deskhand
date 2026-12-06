"""Channel-agnostic message types passed between adapters and the core."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Incoming:
    channel: str
    sender_id: int
    text: str


@dataclass(frozen=True)
class Text:
    body: str


@dataclass(frozen=True)
class Photo:
    data: bytes
    caption: str = ""


@dataclass(frozen=True)
class File:
    path: Path
    caption: str = ""


@dataclass(frozen=True)
class Confirm:
    request_id: str
    summary: str


@dataclass(frozen=True)
class Choice:
    """A message with buttons. Each option is (label, value sent back on tap)."""

    body: str
    options: list[tuple[str, str]]


@dataclass(frozen=True)
class Keyboard:
    """Text plus a persistent button keyboard under the chat box."""

    body: str
    buttons: list[list[str]]


Outgoing = Text | Photo | File | Confirm | Choice | Keyboard
