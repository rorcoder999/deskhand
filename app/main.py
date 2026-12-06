"""Entry point: python -m app.main"""

from __future__ import annotations

import ctypes
import logging
import logging.handlers
import os
import shutil
import sys

from dotenv import load_dotenv

from . import llm
from .actionlog import ActionLog
from .actions import build_registry, load_scripts
from .apps import AppCatalog, load_aliases, load_start_apps
from .approvals import PendingStore
from .config import BASE_DIR, ConfigError, load_settings
from .core import BACKEND_LABELS, Core
from .local_model import LocalModel
from .system import WindowsSystem
from .telegram_bot import Handlers, build_application, choice_keyboard

logger = logging.getLogger("deskhand")

MUTEX_NAME = "Local\\DeskhandTelegramBot"
DEFAULT_OLLAMA = os.path.expandvars(r"%LOCALAPPDATA%\Programs\Ollama\ollama.exe")


def _setup_logging(log_dir) -> None:
    log_dir.mkdir(parents=True, exist_ok=True)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    file_handler = logging.handlers.RotatingFileHandler(
        log_dir / "deskhand.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8"
    )
    file_handler.setFormatter(fmt)
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.addHandler(file_handler)
    if sys.stderr is not None:  # pythonw has no console
        console = logging.StreamHandler()
        console.setFormatter(fmt)
        root.addHandler(console)
    # httpx logs every request URL, and Telegram URLs contain the bot token.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)


def _single_instance() -> bool:
    """False if another Deskhand is already running (two pollers would clash)."""
    ctypes.windll.kernel32.CreateMutexW(None, False, MUTEX_NAME)
    return ctypes.windll.kernel32.GetLastError() != 183  # ERROR_ALREADY_EXISTS


def main() -> int:
    load_dotenv(BASE_DIR / ".env")
    try:
        settings = load_settings(os.environ)
    except ConfigError as exc:
        print(f"Config error: {exc}", file=sys.stderr)
        return 1
    _setup_logging(settings.log_dir)
    if not _single_instance():
        logger.warning("Deskhand is already running; exiting.")
        return 0

    aliases, processes = load_aliases(BASE_DIR / "apps.toml")
    catalog = AppCatalog(load_start_apps(), aliases, processes)
    logger.info("Found %d launchable apps", len(catalog.entries))
    registry = build_registry(settings, catalog, WindowsSystem(), load_scripts(BASE_DIR / "scripts.toml"))
    local_model = LocalModel(
        model=settings.local_model,
        base_url=settings.local_base_url.removesuffix("/v1"),
        ollama_exe=shutil.which("ollama") or DEFAULT_OLLAMA,
    )
    core = Core(
        settings,
        registry,
        PendingStore(),
        ActionLog(settings.log_dir / "actions.jsonl"),
        llm.backends_from(settings),
        local_model,
    )

    async def post_init(app) -> None:
        current = BACKEND_LABELS[core.backend]
        await app.bot.send_message(
            settings.owner_id,
            f"🟢 Laptop online. Using: {current}.\nWhich AI should answer?",
            reply_markup=choice_keyboard(core.backend_choice().options),
        )

    async def post_shutdown(app) -> None:
        await llm.aclose()
        await local_model.aclose()

    app = build_application(settings.telegram_token, Handlers(core, settings.owner_id), post_init, post_shutdown)
    logger.info("Deskhand started (owner %s, backend %s)", settings.owner_id, core.backend)
    # Messages sent while the laptop was off are dropped, so nothing queued
    # hours ago (like "lock") fires the moment it boots.
    app.run_polling(allowed_updates=["message", "callback_query"], drop_pending_updates=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
