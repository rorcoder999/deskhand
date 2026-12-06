"""Telegram adapter: owner check, rendering replies, buttons. No logic of its own."""

from __future__ import annotations

import logging
import time

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ChatAction, ChatType
from telegram.error import TelegramError
from telegram.ext import Application, CallbackQueryHandler, ContextTypes, MessageHandler, filters

from .messages import Choice, Confirm, File, Incoming, Outgoing, Photo, Text

logger = logging.getLogger(__name__)

TELEGRAM_LIMIT = 4096
STRANGER_LOG_EVERY_S = 3600


def is_owner(update, owner_id: int) -> bool:
    user, chat = update.effective_user, update.effective_chat
    return bool(user and chat and user.id == owner_id and chat.type == ChatType.PRIVATE)


def split_text(body: str, limit: int = TELEGRAM_LIMIT) -> list[str]:
    """Split into chunks of at most `limit` characters, preferring line breaks."""
    parts: list[str] = []
    while len(body) > limit:
        cut = body.rfind("\n", 0, limit)
        cut = cut + 1 if cut > 0 else limit
        parts.append(body[:cut])
        body = body[cut:]
    if body or not parts:
        parts.append(body)
    return parts


def confirm_keyboard(request_id: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [[
            InlineKeyboardButton("✅ Run", callback_data=f"ok:{request_id}"),
            InlineKeyboardButton("✖️ Cancel", callback_data=f"no:{request_id}"),
        ]]
    )


def choice_keyboard(options: list[tuple[str, str]]) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([[InlineKeyboardButton(label, callback_data=value) for label, value in options]])


async def render(bot, chat_id: int, outputs: list[Outgoing]) -> None:
    for item in outputs:
        if isinstance(item, Text):
            for part in split_text(item.body):
                await bot.send_message(chat_id, part)
        elif isinstance(item, Photo):
            await bot.send_photo(chat_id, photo=item.data, caption=item.caption or None)
        elif isinstance(item, File):
            with item.path.open("rb") as fh:
                await bot.send_document(chat_id, document=fh, filename=item.path.name, caption=item.caption or None)
        elif isinstance(item, Confirm):
            await bot.send_message(chat_id, item.summary + "?", reply_markup=confirm_keyboard(item.request_id))
        elif isinstance(item, Choice):
            await bot.send_message(chat_id, item.body, reply_markup=choice_keyboard(item.options))


class Handlers:
    def __init__(self, core, owner_id: int) -> None:
        self.core = core
        self.owner_id = owner_id
        self._stranger_seen: dict[int, float] = {}

    def _note_stranger(self, update, what: str) -> None:
        user = update.effective_user
        uid = user.id if user else 0
        now = time.monotonic()
        if now - self._stranger_seen.get(uid, -STRANGER_LOG_EVERY_S) >= STRANGER_LOG_EVERY_S:
            self._stranger_seen[uid] = now
            logger.warning(
                "Ignored %s from non-owner id=%s username=%s: %r",
                what,
                uid,
                getattr(user, "username", None),
                (what if what != "message" else (getattr(update.effective_message, "text", "") or ""))[:50],
            )

    async def on_message(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not is_owner(update, self.owner_id):
            self._note_stranger(update, "message")
            return
        chat_id = update.effective_chat.id
        text = getattr(update.effective_message, "text", None)
        if not text:
            await context.bot.send_message(chat_id, "I only understand text for now.")
            return
        try:
            await context.bot.send_chat_action(chat_id, ChatAction.TYPING)
        except TelegramError:
            pass
        outputs = await self.core.handle(Incoming("telegram", update.effective_user.id, text))
        await render(context.bot, chat_id, outputs)

    async def on_callback(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        query = update.callback_query
        if not is_owner(update, self.owner_id):
            self._note_stranger(update, "button tap")
            return
        try:
            await query.answer()
        except TelegramError:
            pass
        kind, _, value = (query.data or "").partition(":")
        user_id = update.effective_user.id
        original = getattr(query.message, "text", "") or ""

        if kind in ("ok", "no"):
            approve = kind == "ok"
            await self._edit(query, f"{original}\n\n{'✅ Approved' if approve else '✖️ Cancelled'}")
            outputs = await self.core.confirm(value, user_id, approve)
        elif kind == "backend":
            await self._edit(query, f"{original}\n\n→ {'🖥 Local' if value == 'local' else '☁️ API'}")
            if value == "local":
                await context.bot.send_message(update.effective_chat.id, "Loading the local model…")
            outputs = await self.core.set_backend(value)
        else:
            return
        await render(context.bot, update.effective_chat.id, outputs)

    @staticmethod
    async def _edit(query, text: str) -> None:
        try:
            await query.edit_message_text(text)  # also removes the buttons
        except TelegramError:
            pass


async def _on_error(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    logger.error("Unhandled error", exc_info=context.error)


def build_application(token: str, handlers: Handlers, post_init=None, post_shutdown=None) -> Application:
    builder = Application.builder().token(token)
    if post_init:
        builder = builder.post_init(post_init)
    if post_shutdown:
        builder = builder.post_shutdown(post_shutdown)
    app = builder.build()
    app.add_handler(CallbackQueryHandler(handlers.on_callback))
    app.add_handler(MessageHandler(filters.ALL & ~filters.StatusUpdate.ALL, handlers.on_message))
    app.add_error_handler(_on_error)
    return app
