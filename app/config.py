"""Settings loaded from an environment mapping (normally os.environ after .env)."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

BASE_DIR = Path(__file__).resolve().parent.parent

DEFAULT_ALLOWED = r"%USERPROFILE%\Desktop;%USERPROFILE%\Documents;%USERPROFILE%\Downloads"


class ConfigError(Exception):
    pass


@dataclass(frozen=True)
class Settings:
    telegram_token: str
    owner_id: int
    deepseek_key: str
    deepseek_model: str
    deepseek_base_url: str
    local_model: str
    local_base_url: str
    default_backend: Literal["local", "api"]
    allowed_folders: tuple[Path, ...]
    max_context_turns: int
    log_dir: Path


def _expand(value: str, env: Mapping[str, str]) -> str:
    return re.sub(r"%([^%]+)%", lambda m: env.get(m.group(1), m.group(0)), value)


def load_settings(env: Mapping[str, str]) -> Settings:
    def get(key: str, default: str = "") -> str:
        return (env.get(key) or default).strip()

    token = get("TELEGRAM_BOT_TOKEN")
    if not token:
        raise ConfigError("TELEGRAM_BOT_TOKEN is missing from .env")

    raw_owner = get("OWNER_TELEGRAM_ID")
    if not raw_owner:
        raise ConfigError("OWNER_TELEGRAM_ID is missing from .env")
    try:
        owner_id = int(raw_owner)
    except ValueError as exc:
        raise ConfigError("OWNER_TELEGRAM_ID must be a number") from exc

    backend = get("DEFAULT_BACKEND", "local").lower()
    if backend not in ("local", "api"):
        raise ConfigError("DEFAULT_BACKEND must be 'local' or 'api'")

    folders = tuple(
        Path(_expand(part.strip(), env))
        for part in get("ALLOWED_FOLDERS", DEFAULT_ALLOWED).split(";")
        if part.strip()
    )

    try:
        turns = int(get("MAX_CONTEXT_TURNS", "8"))
    except ValueError as exc:
        raise ConfigError("MAX_CONTEXT_TURNS must be a number") from exc

    return Settings(
        telegram_token=token,
        owner_id=owner_id,
        deepseek_key=get("DEEPSEEK_API_KEY"),
        deepseek_model=get("DEEPSEEK_MODEL", "deepseek-v4-flash"),
        deepseek_base_url=get("DEEPSEEK_BASE_URL", "https://api.deepseek.com"),
        local_model=get("LOCAL_MODEL", "qwen3.5:4b"),
        local_base_url=get("LOCAL_BASE_URL", "http://localhost:11434/v1"),
        default_backend=backend,  # type: ignore[arg-type]
        allowed_folders=folders,
        max_context_turns=turns,
        log_dir=BASE_DIR / "logs",
    )
