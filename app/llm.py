"""Chat completions for two backends (local Ollama, DeepSeek) through one client.

Generalised from team-telegram-bot/llm.py: same retries, error classes and
tool-call parsing, but every call names its Backend instead of reading globals.
Errors carry a ready-made user_message so no caller inspects HTTP statuses.
"""

from __future__ import annotations

import asyncio
import json
import logging
import random
import time
from dataclasses import dataclass, field
from typing import Literal

from openai import (
    APIConnectionError,
    APIStatusError,
    APITimeoutError,
    AsyncOpenAI,
    InternalServerError,
    RateLimitError,
)

from .config import Settings

logger = logging.getLogger(__name__)

MAX_ATTEMPTS = 3
RETRY_STATUS = (429, 500, 502, 503, 504)


class LLMError(RuntimeError):
    def __init__(self, detail: str = "", user_message: str | None = None) -> None:
        super().__init__(detail)
        self.user_message = user_message or "⚠️ Something went wrong talking to the AI. Try again."


class NotConfigured(LLMError):
    pass


class InsufficientBalance(LLMError):
    pass


class ModelBusy(LLMError):
    pass


class ModelTimeout(LLMError):
    pass


@dataclass(frozen=True)
class Backend:
    name: Literal["local", "api"]
    label: str
    base_url: str
    api_key: str
    model: str
    timeout_s: float
    extra_body: dict = field(default_factory=dict)


def backends_from(settings: Settings) -> dict[str, Backend]:
    return {
        "local": Backend(
            name="local",
            label="local",
            base_url=settings.local_base_url,
            api_key="ollama",
            model=settings.local_model,
            timeout_s=60,
            # Qwen 3.x thinks before answering by default: ~24 s vs ~1 s.
            # keep_alive restarts Ollama's unload timer on every use (spec §7a).
            extra_body={"reasoning_effort": "none", "keep_alive": "10m"},
        ),
        "api": Backend(
            name="api",
            label="DeepSeek",
            base_url=settings.deepseek_base_url,
            api_key=settings.deepseek_key,
            model=settings.deepseek_model,
            timeout_s=90,
            extra_body={"thinking": {"type": "disabled"}},
        ),
    }


@dataclass(frozen=True, slots=True)
class ToolCall:
    name: str
    arguments: dict
    # The API's id for this call; needed to send its result back.
    id: str = ""

    def as_assistant_entry(self) -> dict:
        return {
            "id": self.id,
            "type": "function",
            "function": {"name": self.name, "arguments": json.dumps(self.arguments)},
        }

    def result_message(self, content: str) -> dict:
        return {"role": "tool", "tool_call_id": self.id, "content": content}


@dataclass(frozen=True, slots=True)
class LLMResult:
    content: str
    prompt_tokens: int
    completion_tokens: int
    latency_ms: int
    tool_calls: tuple[ToolCall, ...] = ()


_clients: dict[str, AsyncOpenAI] = {}


def _client_for(backend: Backend) -> AsyncOpenAI:
    if not backend.api_key:
        raise NotConfigured(
            f"{backend.label} has no API key",
            f"⚠️ {backend.label} isn't configured — its API key is missing from .env.",
        )
    if backend.name not in _clients:
        _clients[backend.name] = AsyncOpenAI(
            api_key=backend.api_key,
            base_url=backend.base_url,
            timeout=backend.timeout_s,
            max_retries=0,  # we do our own, with backoff
        )
    return _clients[backend.name]


async def aclose() -> None:
    for client in _clients.values():
        await client.close()
    _clients.clear()


def _backoff(attempt: int) -> float:
    return min(2**attempt, 8) + random.uniform(0, 0.75)


def _parse_tool_calls(message) -> tuple[ToolCall, ...]:
    raw = getattr(message, "tool_calls", None) or ()
    calls: list[ToolCall] = []
    for call in raw:
        function = getattr(call, "function", None)
        if function is None:
            continue
        try:
            arguments = json.loads(function.arguments or "{}")
        except json.JSONDecodeError:
            logger.warning("Model sent unparseable arguments for %s", function.name)
            continue
        if isinstance(arguments, dict):
            calls.append(ToolCall(function.name, arguments, getattr(call, "id", "") or ""))
    return tuple(calls)


def assistant_message(content: str, calls: tuple[ToolCall, ...]) -> dict:
    """Rebuild the assistant turn so tool results can be attached to it."""
    return {
        "role": "assistant",
        "content": content or None,
        "tool_calls": [c.as_assistant_entry() for c in calls],
    }


def _busy_message(backend: Backend) -> str:
    if backend.name == "local":
        return "⚠️ The local model isn't running — is Ollama started?"
    return f"⚠️ {backend.label} is busy. Give it a few seconds and try again."


async def complete(
    backend: Backend,
    messages: list[dict],
    *,
    tools: list[dict] | None = None,
    max_tokens: int = 900,
    temperature: float = 0.3,
    client: AsyncOpenAI | None = None,
) -> LLMResult:
    """One chat completion, retrying transient failures with backoff."""
    client = client or _client_for(backend)
    label = backend.label
    started = time.monotonic()
    extra: dict = {}
    if tools:
        extra["tools"] = tools
        extra["tool_choice"] = "auto"
    if backend.extra_body:
        extra["extra_body"] = backend.extra_body

    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            resp = await client.chat.completions.create(
                model=backend.model,
                messages=messages,  # type: ignore[arg-type]
                max_tokens=max_tokens,
                temperature=temperature,
                **extra,
            )
            break
        except APITimeoutError as exc:
            raise ModelTimeout(str(exc), f"⏱️ {label} took too long and timed out.") from exc
        except APIStatusError as exc:
            if exc.status_code == 402:
                raise InsufficientBalance(str(exc), f"⚠️ The {label} account is out of credit.") from exc
            if exc.status_code == 401:
                raise NotConfigured(str(exc), f"⚠️ {label} rejected the API key.") from exc
            if exc.status_code == 404 and backend.name == "local":
                raise NotConfigured(
                    str(exc), f"⚠️ Ollama doesn't have the model {backend.model}. Run: ollama pull {backend.model}"
                ) from exc
            if exc.status_code not in RETRY_STATUS:
                raise LLMError(f"{exc.status_code}: {exc}", f"⚠️ {label} returned an error ({exc.status_code}).") from exc
            if attempt == MAX_ATTEMPTS:
                raise ModelBusy(str(exc), _busy_message(backend)) from exc
            await asyncio.sleep(_backoff(attempt))
        except APIConnectionError as exc:
            # Ollama not running won't fix itself in a few seconds: fail fast.
            if backend.name == "local" or attempt == MAX_ATTEMPTS:
                raise ModelBusy(str(exc), _busy_message(backend)) from exc
            await asyncio.sleep(_backoff(attempt))
        except (RateLimitError, InternalServerError) as exc:
            if attempt == MAX_ATTEMPTS:
                raise ModelBusy(str(exc), _busy_message(backend)) from exc
            await asyncio.sleep(_backoff(attempt))
    else:  # pragma: no cover - loop always breaks or raises
        raise ModelBusy("exhausted retries", _busy_message(backend))

    choice_message = resp.choices[0].message
    content = (choice_message.content or "").strip()
    tool_calls = _parse_tool_calls(choice_message)
    if not content and not tool_calls:
        raise LLMError("empty response", f"⚠️ {label} sent back an empty reply. Try again.")

    usage = resp.usage
    result = LLMResult(
        content=content,
        prompt_tokens=getattr(usage, "prompt_tokens", 0) or 0,
        completion_tokens=getattr(usage, "completion_tokens", 0) or 0,
        latency_ms=int((time.monotonic() - started) * 1000),
        tool_calls=tool_calls,
    )
    logger.info(
        "%s/%s in=%d out=%d %dms tools=%d",
        label,
        backend.model,
        result.prompt_tokens,
        result.completion_tokens,
        result.latency_ms,
        len(tool_calls),
    )
    return result


async def _smoke(prompt: str) -> None:  # pragma: no cover - live check
    import os

    from dotenv import load_dotenv

    from .config import BASE_DIR, load_settings

    load_dotenv(BASE_DIR / ".env")
    backends = backends_from(load_settings(os.environ))
    tool = {
        "type": "function",
        "function": {
            "name": "open_app",
            "description": "Open an app on the laptop by name.",
            "parameters": {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]},
        },
    }
    for key in ("local", "api"):
        backend = backends[key]
        for msgs, tools in (([{"role": "user", "content": prompt}], None), ([{"role": "user", "content": "open claude"}], [tool])):
            try:
                r = await complete(backend, msgs, tools=tools)
                print(f"[{backend.label}] {r.latency_ms}ms content={r.content[:120]!r} tools={[(c.name, c.arguments) for c in r.tool_calls]}")
            except LLMError as exc:
                print(f"[{backend.label}] ERROR {exc.user_message} ({exc})")
    await aclose()


if __name__ == "__main__":  # pragma: no cover
    import sys

    asyncio.run(_smoke(" ".join(sys.argv[1:]) or "say hi in five words"))
