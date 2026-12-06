"""Entry point: python -m app.main"""

from __future__ import annotations

import ctypes
import logging
import logging.handlers
import os
import shutil
import sys
import traceback

from dotenv import load_dotenv
from telegram import BotCommand
from telegram.error import TelegramError

from . import llm
from .actionlog import ActionLog
from .actions import build_registry, load_scripts
from .apps import AppCatalog, load_aliases, load_start_apps
from .approvals import PendingStore
from .config import BASE_DIR, ConfigError, load_settings
from .core import BACKEND_LABELS, MAIN_BUTTONS, Core
from .local_model import LocalModel
from .messages import Keyboard
from .system import WindowsSystem
from .telegram_bot import BOT_COMMANDS, Handlers, build_application, render

logger = logging.getLogger("deskhand")

MUTEX_NAME = "Local\\DeskhandTelegramBot"
DEFAULT_OLLAMA = os.path.expandvars(r"%LOCALAPPDATA%\Programs\Ollama\ollama.exe")
POLLING_KWARGS = {
    "allowed_updates": ["message", "callback_query"],
    # Messages sent while the laptop was off are dropped, so a stale "lock"
    # doesn't fire the moment it boots.
    "drop_pending_updates": True,
    # At logon Wi-Fi is often not up yet: keep retrying instead of exiting.
    "bootstrap_retries": -1,
}

_mutex_handle = None  # held for the life of the process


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
    for name in ("httpx", "httpx2", "httpcore"):
        logging.getLogger(name).setLevel(logging.WARNING)


def redact(text: str, secrets: list) -> str:
    for secret in secrets:
        if secret:
            text = text.replace(secret, "[redacted]")
    return text


def install_excepthook(secrets: list) -> None:
    """Log crashes to the file (pythonw has no console), with secrets removed."""

    def hook(exc_type, exc, tb):
        detail = "".join(traceback.format_exception(exc_type, exc, tb))
        logger.error("Deskhand crashed:\n%s", redact(detail, secrets))

    sys.excepthook = hook


def single_instance(name: str = MUTEX_NAME):
    """A handle to keep while running, or None if another copy holds `name`."""
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateMutexW.restype = ctypes.c_void_p
    handle = kernel32.CreateMutexW(None, False, name)
    if ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
        kernel32.CloseHandle(ctypes.c_void_p(handle))
        return None
    return handle


async def announce(bot, chat_id: int, text: str, reply_markup) -> bool:
    """Send a message without letting a network hiccup kill start-up."""
    try:
        await bot.send_message(chat_id, text, reply_markup=reply_markup)
        return True
    except TelegramError as exc:
        logger.warning("Could not send %r: %s", text[:40], exc)
        return False


def main() -> int:
    global _mutex_handle
    load_dotenv(BASE_DIR / ".env")
    try:
        settings = load_settings(os.environ)
    except ConfigError as exc:
        # pythonw has no console: leave the reason where the owner will look.
        (BASE_DIR / "logs").mkdir(exist_ok=True)
        (BASE_DIR / "logs" / "config-error.txt").write_text(f"Config error: {exc}\n", encoding="utf-8")
        if sys.stderr is not None:
            print(f"Config error: {exc}", file=sys.stderr)
        return 1

    secrets = [settings.telegram_token, settings.deepseek_key]
    _setup_logging(settings.log_dir)
    install_excepthook(secrets)
    _mutex_handle = single_instance()
    if _mutex_handle is None:
        logger.warning("Deskhand is already running; exiting.")
        return 0

    aliases, processes = load_aliases(BASE_DIR / "apps.toml")
    catalog = AppCatalog(load_start_apps(), aliases, processes)
    logger.info("Found %d launchable apps", len(catalog.entries))
    registry = build_registry(settings, catalog, WindowsSystem(), load_scripts(BASE_DIR / "scripts.toml"))
    local_model = LocalModel(
        model=settings.local_model,
        base_url=settings.local_base_url.rstrip("/").removesuffix("/v1"),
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
        try:
            await app.bot.set_my_commands([BotCommand(c, d) for c, d in BOT_COMMANDS])
            current = BACKEND_LABELS[core.backend]
            await render(
                app.bot,
                settings.owner_id,
                [Keyboard(f"🟢 Laptop online. Using: {current}.", MAIN_BUTTONS), core.backend_choice()],
            )
        except TelegramError as exc:
            # Never let the greeting stop the bot from starting.
            logger.warning("Start-up greeting failed: %s", exc)

    async def post_shutdown(app) -> None:
        await llm.aclose()
        await local_model.aclose()

    app = build_application(settings.telegram_token, Handlers(core, settings.owner_id), post_init, post_shutdown)
    logger.info("Deskhand started (owner %s, backend %s)", settings.owner_id, core.backend)
    try:
        app.run_polling(**POLLING_KWARGS)
    except Exception:
        logger.error("Polling stopped:\n%s", redact(traceback.format_exc(), secrets))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
