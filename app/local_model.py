"""Load the local model into memory only when the owner chooses Local.

Ollama keeps a model in RAM/VRAM for `keep_alive` after its last use; we set
10 minutes, and unload it straight away when the owner switches to the API.
"""

from __future__ import annotations

import asyncio
import logging
import subprocess
import time
from collections.abc import Callable

import httpx

logger = logging.getLogger(__name__)


class LocalModelError(Exception):
    def __init__(self, detail: str, user_message: str) -> None:
        super().__init__(detail)
        self.user_message = user_message


def _start_hidden(argv: list[str]) -> None:
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "DETACHED_PROCESS", 0)
    subprocess.Popen(argv, creationflags=flags, close_fds=True)


class LocalModel:
    def __init__(
        self,
        *,
        model: str,
        base_url: str = "http://localhost:11434",
        ollama_exe: str = "ollama",
        http: httpx.AsyncClient | None = None,
        start_server: Callable[[list[str]], None] | None = None,
        keep_alive: str = "10m",
    ) -> None:
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.ollama_exe = ollama_exe
        self.http = http or httpx.AsyncClient(timeout=httpx.Timeout(120, connect=3))
        self.start_server = start_server or _start_hidden
        self.keep_alive = keep_alive

    async def is_up(self) -> bool:
        try:
            r = await self.http.get(f"{self.base_url}/api/version")
            return r.status_code == 200
        except httpx.HTTPError:
            return False

    async def ensure_up(self, timeout_s: float = 20) -> bool:
        if await self.is_up():
            return True
        logger.info("Ollama is not running; starting it")
        try:
            self.start_server([self.ollama_exe, "serve"])
        except OSError:
            logger.exception("Could not start Ollama")
            return False
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            await asyncio.sleep(0.5)
            if await self.is_up():
                return True
        return False

    async def load(self) -> float:
        """Load the model into memory; returns how many seconds it took."""
        started = time.monotonic()
        try:
            r = await self.http.post(
                f"{self.base_url}/api/generate",
                json={"model": self.model, "keep_alive": self.keep_alive},
            )
        except httpx.HTTPError as exc:
            raise LocalModelError(str(exc), "⚠️ Couldn't reach Ollama, so the local model isn't loaded.") from exc
        if r.status_code == 404:
            raise LocalModelError(
                r.text, f"⚠️ Ollama doesn't have {self.model}. Run: ollama pull {self.model}"
            )
        if r.status_code != 200:
            raise LocalModelError(r.text, f"⚠️ Ollama couldn't load {self.model} ({r.status_code}).")
        return time.monotonic() - started

    async def unload(self) -> None:
        try:
            await self.http.post(f"{self.base_url}/api/generate", json={"model": self.model, "keep_alive": 0})
        except httpx.HTTPError:
            pass  # not running means nothing is loaded

    async def is_loaded(self) -> bool:
        try:
            r = await self.http.get(f"{self.base_url}/api/ps")
            names = {m.get("name") for m in r.json().get("models", [])}
        except (httpx.HTTPError, ValueError):
            return False
        return self.model in names

    async def aclose(self) -> None:
        await self.http.aclose()
