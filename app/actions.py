"""Every laptop action the bot can take, as one registry.

Quick commands and the AI both go through here, so the list below is the whole
of what Deskhand can do to the laptop. There is deliberately no shell action.
"""

from __future__ import annotations

import asyncio
import logging
import tomllib
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from .apps import AppCatalog
from .config import BASE_DIR, Settings
from .messages import File, Outgoing, Photo, Text
from .paths import PathNotAllowed, resolve_allowed
from .system import System

logger = logging.getLogger(__name__)

Tier = Literal["safe", "confirm"]
MAX_LISTED = 50
MAX_SEND_BYTES = 50 * 1024 * 1024
POWER_DELAY_S = 30
REFUSED = "⚠️ Windows refused — a shutdown or restart may already be pending. Send \"cancel\" first."


@dataclass(frozen=True)
class ActionSpec:
    name: str
    tier: Tier
    description: str
    parameters: dict
    run: Callable[[dict], Awaitable[list[Outgoing]]]
    summarize: Callable[[dict], str]
    # As a quick command, may this run as-is? False sends the message to the AI.
    quick_ok: Callable[[dict], bool] = lambda args: True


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
    denied: tuple[Path, ...] = (BASE_DIR,),
) -> ActionRegistry:
    reg = ActionRegistry()
    allowed = settings.allowed_folders
    # `denied` defaults to the bot's own folder: its .env holds the token and API key.

    def add(name, tier, description, parameters, run, summarize=None, quick_ok=None):
        reg.add(
            ActionSpec(
                name, tier, description, parameters, run, summarize or (lambda a: name), quick_ok or (lambda a: True)
            )
        )

    def names_an_app(args: dict) -> bool:
        return catalog.match(_str_arg(args, "name")).entry is not None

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
        quick_ok=names_an_app,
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
            folder = resolve_allowed(raw, allowed, denied)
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

    async def cancel_shutdown(args: dict) -> list[Outgoing]:
        if not await asyncio.to_thread(system.cancel_shutdown):
            return [Text("There was no shutdown or restart to cancel.")]
        return [Text("Shutdown / restart cancelled.")]

    add("cancel_shutdown", "safe", "Cancel a pending shutdown or restart.", _params(), cancel_shutdown)

    # --- confirm: only run after the owner taps ✅ -----------------------------

    def app_label(args: dict) -> str:
        entry = catalog.match(_str_arg(args, "name")).entry
        return entry.name if entry else _str_arg(args, "name")

    async def close_app(args: dict) -> list[Outgoing]:
        entry = catalog.match(_str_arg(args, "name")).entry
        if entry is None:
            return [Text(f'I couldn\'t find an app called "{_str_arg(args, "name")}".')]
        closed, still = await asyncio.to_thread(
            system.close_app, entry.app_id, entry.name, catalog.processes_for(entry)
        )
        if still:
            return [Text(f"Asked {entry.name} to close, but it's still running — it may be waiting for you to save.")]
        if closed == 0:
            return [Text(f"{entry.name} isn't running.")]
        return [Text(f"Closed {entry.name}.")]

    add(
        "close_app",
        "confirm",
        "Close an app on the laptop (unsaved work may be lost).",
        _params({"name": {"type": "string"}}, ["name"]),
        close_app,
        lambda a: f"Close {app_label(a)}",
        quick_ok=names_an_app,
    )

    def file_target(args: dict):
        return resolve_allowed(_str_arg(args, "path"), allowed, denied)

    def send_summary(args: dict) -> str:
        try:
            path = file_target(args)
            return f"Send {path} ({path.stat().st_size / 1024**2:.1f} MB)"
        except (PathNotAllowed, OSError):
            return f"Send {_str_arg(args, 'path')}"

    async def send_file(args: dict) -> list[Outgoing]:
        try:
            path = file_target(args)
        except PathNotAllowed:
            return [Text("That folder isn't allowed.")]
        if not path.is_file():
            return [Text("That file doesn't exist.")]
        if path.stat().st_size > MAX_SEND_BYTES:
            return [Text("That file is over 50 MB, which is Telegram's limit for bots.")]
        return [File(path, path.name)]

    add(
        "send_file",
        "confirm",
        "Send a file from an allowed folder to the owner's chat (max 50 MB).",
        _params({"path": {"type": "string", "description": "File path, e.g. Downloads\\report.pdf"}}, ["path"]),
        send_file,
        send_summary,
    )

    async def sleep(args: dict) -> list[Outgoing]:
        await asyncio.to_thread(system.sleep)
        return [Text("😴 Going to sleep. I won't answer until the laptop wakes up.")]

    add("sleep", "confirm", "Put the laptop to sleep.", _params(), sleep, lambda a: "Put the laptop to sleep")

    async def restart(args: dict) -> list[Outgoing]:
        if not await asyncio.to_thread(system.restart, POWER_DELAY_S):
            return [Text(REFUSED)]
        return [Text(f"🔄 Restarting in {POWER_DELAY_S} s. Send \"cancel\" to stop it.")]

    add(
        "restart",
        "confirm",
        "Restart the laptop.",
        _params(),
        restart,
        lambda a: f"Restart the laptop in {POWER_DELAY_S} s",
    )

    async def shutdown(args: dict) -> list[Outgoing]:
        if not await asyncio.to_thread(system.shutdown, POWER_DELAY_S):
            return [Text(REFUSED)]
        return [Text(f"⏻ Shutting down in {POWER_DELAY_S} s. Send \"cancel\" to stop it.")]

    add(
        "shutdown",
        "confirm",
        "Shut down the laptop.",
        _params(),
        shutdown,
        lambda a: f"Shut down the laptop in {POWER_DELAY_S} s",
    )

    async def run_script(args: dict) -> list[Outgoing]:
        name = _str_arg(args, "name")
        argv = scripts.get(name)
        if not argv:
            known = ", ".join(scripts) or "none yet"
            return [Text(f'"{name}" isn\'t in scripts.toml. Known scripts: {known}.')]
        await asyncio.to_thread(system.run, list(argv))
        return [Text(f"▶️ Started {name}.")]

    add(
        "run_script",
        "confirm",
        "Run one of the owner's pre-approved scripts by name. Known: "
        + (", ".join(scripts) or "none"),
        _params({"name": {"type": "string"}}, ["name"]),
        run_script,
        lambda a: f"Run script: {_str_arg(a, 'name')}",
    )

    return reg


def describe(outputs: list[Outgoing]) -> str:
    """A short text version of an action's output, for the log and the model."""
    parts = []
    for item in outputs:
        if isinstance(item, Text):
            parts.append(item.body)
        elif isinstance(item, Photo):
            parts.append("Sent a screenshot to the owner." + (f" {item.caption}" if item.caption else ""))
        elif isinstance(item, File):
            parts.append(f"Sent the file {item.path.name} to the owner.")
    return " ".join(parts) or "done"


async def execute(spec: ActionSpec, args: dict, log, confirmed: bool = False) -> list[Outgoing]:
    """Run an action, turning any crash into a message, and log the outcome."""
    try:
        outputs = await spec.run(args)
    except Exception as exc:  # an action failing must never take the bot down
        logger.exception("Action %s failed", spec.name)
        outputs = [Text(f"⚠️ {spec.name} failed: {str(exc)[:200] or type(exc).__name__}")]
    log.record(spec.name, args, spec.tier, confirmed, describe(outputs)[:500])
    return outputs


def load_scripts(path: Path) -> dict[str, list[str]]:
    """Named scripts from scripts.toml: `[scripts]` name = ["exe", "arg", ...]."""
    if not path.exists():
        return {}
    data = tomllib.loads(path.read_text(encoding="utf-8")).get("scripts", {})
    return {str(k): [str(x) for x in v] for k, v in data.items() if isinstance(v, list) and v}
