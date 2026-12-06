"""The channel-agnostic heart: one incoming message in, a list of replies out."""

from __future__ import annotations

import logging

from .actionlog import ActionLog
from .actions import ActionRegistry, execute
from .ai import Conversation, run_ai
from .approvals import PendingStore
from .commands import parse_quick
from .config import Settings
from .llm import Backend
from .local_model import LocalModelError
from .messages import Choice, Confirm, Incoming, Keyboard, Outgoing, Text

logger = logging.getLogger(__name__)

HELP_TEXT = """Deskhand — your laptop from your phone.

Quick commands (instant, no AI):
• open <app> · close <app>
• screenshot (or ss) · status
• lock · sleep · restart · shutdown · cancel
• volume <0-100> · mute · play · pause · next · prev

Anything else goes to the AI, which can do the same things.
• /ask <question> — ask DeepSeek just this once
• /mode — switch between local model and DeepSeek
• /new — forget the conversation so far

Risky actions (close, sleep, restart, shutdown, send file, scripts) wait for your ✅."""

BACKEND_LABELS = {"local": "local model", "api": "DeepSeek"}
EXPIRED_TEXT = "That request already ran or expired."
# The keyboard under the chat box. Labels must parse as quick commands (or be /commands).
MAIN_BUTTONS = [
    ["📸 Screenshot", "📊 Status", "🔒 Lock"],
    ["🔇 Mute", "⏯ Play/Pause", "🔊 Volume 50"],
    ["/mode", "/new", "❓ Help"],
]


class Core:
    def __init__(
        self,
        settings: Settings,
        registry: ActionRegistry,
        pending: PendingStore,
        log: ActionLog,
        backends: dict[str, Backend],
        local_model,
        run_ai_fn=run_ai,
    ) -> None:
        self.settings = settings
        self.registry = registry
        self.pending = pending
        self.log = log
        self.backends = backends
        self.local_model = local_model
        self.run_ai_fn = run_ai_fn
        self.backend: str = settings.default_backend
        self.convo = Conversation(settings.max_context_turns)

    # --- backend choice --------------------------------------------------------

    def backend_choice(self) -> Choice:
        return Choice(
            "Which AI should answer?",
            [("🖥 Local", "backend:local"), ("☁️ API", "backend:api")],
        )

    async def set_backend(self, name: str) -> list[Outgoing]:
        if name == "api":
            await self.local_model.unload()
            self.backend = "api"
            return [Text("☁️ Using DeepSeek. Local model unloaded.")]
        if name != "local":
            return [Text("Use /mode local or /mode api.")]

        if not await self.local_model.ensure_up():
            self.backend = "api"
            return [Text("⚠️ Couldn't start Ollama. Staying on DeepSeek.")]
        try:
            seconds = await self.local_model.load()
        except LocalModelError as exc:
            self.backend = "api"
            return [Text(f"{exc.user_message} Staying on DeepSeek.")]
        self.backend = "local"
        return [Text(f"🖥 Local model loaded ({seconds:.1f} s). It unloads after 10 idle minutes.")]

    # --- messages --------------------------------------------------------------

    async def handle(self, msg: Incoming) -> list[Outgoing]:
        text = msg.text.strip()
        if text.startswith("/"):
            return await self._slash(text, msg.sender_id)

        quick = parse_quick(text)
        if quick is not None:
            if quick.action == "help":
                return [Text(HELP_TEXT)]
            spec = self.registry.get(quick.action)
            if spec is not None and spec.quick_ok(quick.args):
                if spec.tier == "confirm":
                    return [self._propose(spec, quick.args, msg.sender_id)]
                return await execute(spec, quick.args, self.log)

        return await self._ai(text, self.backend, msg.sender_id)

    async def confirm(self, request_id: str, user_id: int, approve: bool) -> list[Outgoing]:
        pending = self.pending.take(request_id, user_id)
        if pending is None:
            return [Text(EXPIRED_TEXT)]
        spec = self.registry.get(pending.action)
        if spec is None:  # pragma: no cover - registry doesn't change at runtime
            return [Text("That action no longer exists.")]
        if not approve:
            self.log.record(spec.name, pending.args, spec.tier, False, "cancelled")
            return [Text("Cancelled.")]
        return await execute(spec, pending.args, self.log, confirmed=True)

    # --- helpers ---------------------------------------------------------------

    def _propose(self, spec, args: dict, owner_id: int) -> Confirm:
        request_id = self.pending.propose(spec.name, args, owner_id)
        self.log.record(spec.name, args, spec.tier, False, "proposed")
        return Confirm(request_id, spec.summarize(args))

    async def _ai(self, text: str, backend: str, owner_id: int) -> list[Outgoing]:
        return await self.run_ai_fn(
            text,
            backend=backend,
            backends=self.backends,
            registry=self.registry,
            pending=self.pending,
            log=self.log,
            convo=self.convo,
            owner_id=owner_id,
        )

    async def _slash(self, text: str, sender_id: int) -> list[Outgoing]:
        command, _, rest = text.partition(" ")
        command = command.lower().split("@")[0]  # "/start@DeskhandBot" in some clients
        rest = rest.strip()

        if command == "/start":
            return [Keyboard(HELP_TEXT, MAIN_BUTTONS), self.backend_choice()]
        if command == "/help":
            return [Text(HELP_TEXT)]
        if command == "/new":
            self.convo.clear()
            return [Text("Fresh start.")]
        if command == "/mode":
            if not rest:
                return [Text(f"Using: {BACKEND_LABELS[self.backend]}."), self.backend_choice()]
            return await self.set_backend(rest.lower())
        if command == "/ask":
            if not rest:
                return [Text("Usage: /ask <question>")]
            return await self._ai(rest, "api", sender_id)
        return [Text("Unknown command. Send help for the list.")]
