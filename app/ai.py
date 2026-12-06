"""Free-form messages: the model answers, or calls laptop actions as tools."""

from __future__ import annotations

import json
import logging
from collections import deque

from .actionlog import ActionLog
from .actions import ActionRegistry, describe, execute
from .approvals import PendingStore
from .llm import Backend, LLMError, assistant_message, complete
from .messages import Confirm, Outgoing, Text

logger = logging.getLogger(__name__)

MAX_TOOL_ROUNDS = 3
FALLBACK_NOTE = "(via DeepSeek — local model unavailable)"

SYSTEM_PROMPT = (
    "You are Deskhand, a personal assistant running on the owner's Windows laptop. "
    "The owner talks to you from their phone. "
    "Use the tools only when the owner wants something done on the laptop; "
    "otherwise just answer. Never claim an action happened unless a tool result says so. "
    "Risky actions (closing apps, sending files, sleep, restart, shutdown, scripts) "
    "are confirmed by the owner with a button after you call them, so call them directly "
    "instead of asking in text. "
    "Keep replies short: this is a phone chat. Plain text, no Markdown tables."
)


class Conversation:
    """The last few user/assistant text turns. Tool traffic is never stored."""

    def __init__(self, max_turns: int) -> None:
        self._items: deque[dict] = deque(maxlen=max(1, max_turns) * 2)

    def messages(self) -> list[dict]:
        return list(self._items)

    def add(self, role: str, content: str) -> None:
        self._items.append({"role": role, "content": content})

    def clear(self) -> None:
        self._items.clear()


async def run_ai(
    text: str,
    *,
    backend: str,
    backends: dict[str, Backend],
    registry: ActionRegistry,
    pending: PendingStore,
    log: ActionLog,
    convo: Conversation,
    owner_id: int,
    complete_fn=complete,
) -> list[Outgoing]:
    current = backends[backend]
    fell_back = False
    messages = [{"role": "system", "content": SYSTEM_PROMPT}, *convo.messages(), {"role": "user", "content": text}]
    tools = registry.tool_schemas()
    outputs: list[Outgoing] = []

    async def ask(with_tools: bool):
        nonlocal current, fell_back
        try:
            return await complete_fn(current, messages, tools=tools if with_tools else None)
        except LLMError:
            if current.name != "local" or fell_back:
                raise
            logger.warning("Local model failed; falling back to %s", backends["api"].label)
            current, fell_back = backends["api"], True
            return await complete_fn(current, messages, tools=tools if with_tools else None)

    try:
        for round_no in range(MAX_TOOL_ROUNDS + 1):
            reply = await ask(with_tools=round_no < MAX_TOOL_ROUNDS)
            if not reply.tool_calls:
                break
            messages.append(assistant_message(reply.content, reply.tool_calls))
            for call in reply.tool_calls:
                spec = registry.get(call.name)
                if spec is None:
                    result = f"unknown action: {call.name}. Available: {', '.join(registry.names())}"
                elif spec.tier == "confirm":
                    summary = spec.summarize(call.arguments)
                    request_id = pending.propose(spec.name, call.arguments, owner_id)
                    log.record(spec.name, call.arguments, spec.tier, False, "proposed")
                    convo.add("user", text)
                    convo.add("assistant", f"(asked the owner to confirm: {summary})")
                    return [*outputs, Confirm(request_id, summary)]
                else:
                    produced = await execute(spec, call.arguments, log)
                    outputs.extend(item for item in produced if not isinstance(item, Text))
                    result = describe(produced)
                logger.info("tool %s(%s) -> %s", call.name, json.dumps(call.arguments)[:200], result[:200])
                messages.append(call.result_message(result))
    except LLMError as exc:
        return [*outputs, Text(exc.user_message)]

    answer = reply.content
    convo.add("user", text)
    convo.add("assistant", answer)
    footer = f"\n\n{FALLBACK_NOTE}" if fell_back else ""
    return [*outputs, Text(f"{answer}{footer}\n\n· {current.label}")]
