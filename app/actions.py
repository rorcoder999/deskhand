"""Every laptop action the bot can take, as one registry.

Quick commands and the AI both go through here, so the list below is the whole
of what Deskhand can do to the laptop. There is deliberately no shell action.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Literal

from .apps import AppCatalog
from .config import Settings
from .messages import Outgoing, Photo, Text
from .paths import PathNotAllowed, resolve_allowed
from .system import System

Tier = Literal["safe", "confirm"]
MAX_LISTED = 50


@dataclass(frozen=True)
class ActionSpec:
    name: str
    tier: Tier
    description: str
    parameters: dict
    run: Callable[[dict], Awaitable[list[Outgoing]]]
    summarize: Callable[[dict], str]


class ActionRegistry:
    def __init__(self) -> None:
        self._specs: dict[str, ActionSpec] = {}

    def add(self, spec: ActionSpec) -> None:
        self._specs[spec.name] = spec

    def get(self, name: str) -> ActionSpec | None:
        return self._specs.get(name)

    def names(self) -> list[str]:
        return list(self._specs)

    def tool_schemas(self) -> list[dict]:
        return [
            {
                "type": "function",
                "function": {
                    "name": s.name,
                    "description": s.description,
                    "parameters": s.parameters,
                },
            }
            for s in self._specs.values()
        ]


def _params(props: dict | None = None, required: list[str] | None = None) -> dict:
    return {"type": "object", "properties": props or {}, "required": required or []}


def _str_arg(args: dict, key: str) -> str:
    return str(args.get(key) or "").strip()


def build_registry(
    settings: Settings,
    catalog: AppCatalog,
    system: System,
    scripts: dict[str, list[str]],
) -> ActionRegistry:
    reg = ActionRegistry()
    allowed = settings.allowed_folders

    def add(name, tier, description, parameters, run, summarize=None):
        reg.add(ActionSpec(name, tier, description, parameters, run, summarize or (lambda a: name)))

    # --- safe: run immediately ------------------------------------------------

    async def open_app(args: dict) -> list[Outgoing]:
        name = _str_arg(args, "name")
        result = catalog.match(name)
        if result.entry is None:
            if result.suggestions:
                return [Text(f'I couldn\'t find "{name}". Did you mean: {", ".join(result.suggestions)}?')]
            return [Text(f'I couldn\'t find an app called "{name}".')]
        await asyncio.to_thread(catalog.launch, result.entry, system.run)
        return [Text(f"Opening {result.entry.name}.")]

    add(
        "open_app",
        "safe",
        "Open an app on the laptop by its name, e.g. Claude, Chrome, VS Code, WhatsApp.",
        _params({"name": {"type": "string", "description": "App name"}}, ["name"]),
        open_app,
    )

    async def screenshot(args: dict) -> list[Outgoing]:
        data = await asyncio.to_thread(system.screenshot)
        locked = await asyncio.to_thread(system.is_locked)
        return [Photo(data, "Laptop is locked — this is the lock screen." if locked else "")]

    add("screenshot", "safe", "Take a screenshot of the laptop screen and send it.", _params(), screenshot)

    async def system_status(args: dict) -> list[Outgoing]:
        return [Text(await asyncio.to_thread(system.status))]

    add(
        "system_status",
        "safe",
        "Battery, CPU, memory, disk, GPU and uptime of the laptop.",
        _params(),
        system_status,
    )

    async def lock(args: dict) -> list[Outgoing]:
        await asyncio.to_thread(system.lock)
        return [Text("🔒 Locked.")]

    add("lock", "safe", "Lock the laptop screen.", _params(), lock)

    async def set_volume(args: dict) -> list[Outgoing]:
        try:
            level = int(args.get("level"))
        except (TypeError, ValueError):
            level = -1
        if not 0 <= level <= 100:
            return [Text("Volume must be between 0 and 100.")]
        await asyncio.to_thread(system.set_volume, level)
        return [Text(f"🔊 Volume {level}%.")]

    add(
        "set_volume",
        "safe",
        "Set the laptop's speaker volume (0-100). Also unmutes.",
        _params({"level": {"type": "integer", "minimum": 0, "maximum": 100}}, ["level"]),
        set_volume,
    )

    async def mute(args: dict) -> list[Outgoing]:
        await asyncio.to_thread(system.mute)
        return [Text("🔇 Muted.")]

    add("mute", "safe", "Mute the laptop's speakers.", _params(), mute)

    media_keys = ["play_pause", "next", "prev"]

    async def media(args: dict) -> list[Outgoing]:
        key = _str_arg(args, "key")
        if key not in media_keys:
            return [Text(f"Media key must be one of: {', '.join(media_keys)}.")]
        await asyncio.to_thread(system.media, key)
        return [Text({"play_pause": "⏯️", "next": "⏭️", "prev": "⏮️"}[key])]

    add(
        "media",
        "safe",
        "Press a media key: play_pause, next or prev.",
        _params({"key": {"type": "string", "enum": media_keys}}, ["key"]),
        media,
    )

    async def list_files(args: dict) -> list[Outgoing]:
        raw = _str_arg(args, "folder") or str(allowed[0] if allowed else "")
        try:
            folder = resolve_allowed(raw, allowed)
        except PathNotAllowed:
            return [Text("That folder isn't allowed.")]
        if not folder.is_dir():
            return [Text("That's not a folder.")]
        items = sorted(folder.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
        lines = [f"{'📁' if p.is_dir() else '📄'} {p.name}" for p in items[:MAX_LISTED]]
        more = f"\n… and {len(items) - MAX_LISTED} more" if len(items) > MAX_LISTED else ""
        return [Text(f"{folder}\n" + ("\n".join(lines) or "(empty)") + more)]

    add(
        "list_files",
        "safe",
        "List files in one of the allowed folders (Desktop, Documents, Downloads or a subfolder).",
        _params({"folder": {"type": "string", "description": "Folder path or name, e.g. Downloads"}}),
        list_files,
    )

    return reg
