from pathlib import Path
from types import SimpleNamespace

import pytest

from app.messages import Choice, Confirm, File, Keyboard, Photo, Text
from app.telegram_bot import (
    Handlers,
    confirm_keyboard,
    is_owner,
    render,
    split_text,
)

OWNER = 42


class FakeBot:
    def __init__(self, photo_error=None):
        self.sent: list[tuple] = []
        self.photo_error = photo_error

    async def send_message(self, chat_id, text, reply_markup=None, **kw):
        self.sent.append(("message", chat_id, text, reply_markup))

    async def send_photo(self, chat_id, photo, caption=None, **kw):
        if self.photo_error:
            raise self.photo_error
        self.sent.append(("photo", chat_id, photo, caption))

    async def send_document(self, chat_id, document, filename=None, caption=None, **kw):
        self.sent.append(("document", chat_id, filename, caption))

    async def send_chat_action(self, chat_id, action, **kw):
        pass


class CoreSpy:
    def __init__(self, reply=None, confirm_reply=None, error=None):
        self.reply = reply or [Text("ok")]
        self.confirm_reply = confirm_reply or [Text("done")]
        self.error = error
        self.calls: list = []

    async def handle(self, msg):
        self.calls.append(("handle", msg.sender_id, msg.text))
        if self.error:
            raise self.error
        return self.reply

    async def confirm(self, request_id, user_id, approve):
        self.calls.append(("confirm", request_id, user_id, approve))
        return self.confirm_reply

    async def set_backend(self, name):
        self.calls.append(("backend", name))
        return [Text(f"now {name}")]


def stub_update(user, chat_type="private", text="hi", photo=False, data=None):
    message = SimpleNamespace(text=text, photo=[object()] if photo else [])
    query = None
    if data is not None:
        edits: list = []

        async def answer(*a, **k):
            pass

        async def edit_message_text(text, **k):
            edits.append(text)

        query = SimpleNamespace(
            data=data,
            answer=answer,
            edit_message_text=edit_message_text,
            message=SimpleNamespace(text="Shut down the laptop in 30 s"),
            edits=edits,
        )
    return SimpleNamespace(
        effective_user=SimpleNamespace(id=user, username="someone"),
        effective_chat=SimpleNamespace(id=user, type=chat_type),
        effective_message=message,
        callback_query=query,
    )


@pytest.fixture
def ctx():
    return SimpleNamespace(bot=FakeBot())


def test_split_long():  # Review Focus 2
    parts = split_text("line\n" * 2000)
    assert len(parts) > 1 and all(len(p) <= 4096 for p in parts)
    assert "".join(parts).replace("\n", "") == "line" * 2000


def test_split_no_newlines():
    parts = split_text("x" * 9000)
    assert [len(p) for p in parts] == [4096, 4096, 808]


def test_split_short():
    assert split_text("hi") == ["hi"]


def test_owner_only():
    assert is_owner(stub_update(user=OWNER), OWNER)
    assert not is_owner(stub_update(user=7), OWNER)
    assert not is_owner(stub_update(user=OWNER, chat_type="group"), OWNER)


def test_keyboard_callback_data():
    kb = confirm_keyboard("abc")
    assert [b.callback_data for b in kb.inline_keyboard[0]] == ["ok:abc", "no:abc"]


async def test_render_all_kinds(tmp_path):
    bot = FakeBot()
    f = tmp_path / "r.pdf"
    f.write_bytes(b"x")
    await render(
        bot,
        OWNER,
        [
            Text("hello"),
            Photo(b"png", "cap"),
            File(Path(f), "r.pdf"),
            Confirm("abc", "Shut down"),
            Choice("Which AI?", [("🖥 Local", "backend:local"), ("☁️ API", "backend:api")]),
        ],
    )
    kinds = [s[0] for s in bot.sent]
    assert kinds == ["message", "photo", "document", "message", "message"]
    assert bot.sent[3][3].inline_keyboard[0][0].callback_data == "ok:abc"
    assert [b.callback_data for b in bot.sent[4][3].inline_keyboard[0]] == ["backend:local", "backend:api"]


async def test_non_text_message_reply(ctx):  # Review Focus 1
    core = CoreSpy()
    await Handlers(core, OWNER).on_message(stub_update(user=OWNER, text=None, photo=True), ctx)
    assert core.calls == []
    assert ctx.bot.sent == [("message", OWNER, "I only understand text for now.", None)]


async def test_stranger_ignored(ctx):
    core = CoreSpy()
    await Handlers(core, OWNER).on_message(stub_update(user=7, text="open claude"), ctx)
    assert core.calls == [] and ctx.bot.sent == []


async def test_owner_text_goes_to_core(ctx):
    core = CoreSpy([Text("Opening Claude.")])
    await Handlers(core, OWNER).on_message(stub_update(user=OWNER, text="open claude"), ctx)
    assert core.calls == [("handle", OWNER, "open claude")]
    assert ctx.bot.sent == [("message", OWNER, "Opening Claude.", None)]


async def test_callback_approve(ctx):
    core = CoreSpy()
    upd = stub_update(user=OWNER, data="ok:abc")
    await Handlers(core, OWNER).on_callback(upd, ctx)
    assert core.calls == [("confirm", "abc", OWNER, True)]
    assert upd.callback_query.edits == ["Shut down the laptop in 30 s\n\n✅ Approved"]
    assert ctx.bot.sent == [("message", OWNER, "done", None)]


async def test_callback_expired_does_not_say_approved(ctx):
    from app.core import EXPIRED_TEXT

    core = CoreSpy(confirm_reply=[Text(EXPIRED_TEXT)])
    upd = stub_update(user=OWNER, data="ok:abc")
    await Handlers(core, OWNER).on_callback(upd, ctx)
    assert upd.callback_query.edits == ["Shut down the laptop in 30 s\n\n⌛ Expired"]


async def test_unexpected_error_still_replies(ctx):
    core = CoreSpy(error=RuntimeError("boom"))
    await Handlers(core, OWNER).on_message(stub_update(user=OWNER, text="hello"), ctx)
    assert ctx.bot.sent == [("message", OWNER, "⚠️ Something went wrong. Details are in logs\\deskhand.log.", None)]


async def test_photo_too_big_falls_back_to_document():
    from telegram.error import BadRequest

    bot = FakeBot(photo_error=BadRequest("Photo_invalid_dimensions"))
    await render(bot, OWNER, [Photo(b"png", "cap")])
    assert bot.sent == [("document", OWNER, "screenshot.png", "cap")]


async def test_callback_cancel(ctx):
    core = CoreSpy()
    upd = stub_update(user=OWNER, data="no:abc")
    await Handlers(core, OWNER).on_callback(upd, ctx)
    assert core.calls == [("confirm", "abc", OWNER, False)]
    assert upd.callback_query.edits[0].endswith("✖️ Cancelled")


async def test_callback_backend(ctx):
    core = CoreSpy()
    await Handlers(core, OWNER).on_callback(stub_update(user=OWNER, data="backend:local"), ctx)
    assert core.calls == [("backend", "local")]


async def test_callback_from_stranger_ignored(ctx):
    core = CoreSpy()
    await Handlers(core, OWNER).on_callback(stub_update(user=7, data="ok:abc"), ctx)
    assert core.calls == [] and ctx.bot.sent == []


async def test_keyboard_renders_persistent_reply_keyboard():
    bot = FakeBot()
    await render(bot, OWNER, [Keyboard("Options", [["📸 Screenshot", "🔒 Lock"], ["/mode"]])])
    markup = bot.sent[0][3]
    assert markup.is_persistent and [[b.text for b in row] for row in markup.keyboard] == [
        ["📸 Screenshot", "🔒 Lock"],
        ["/mode"],
    ]


def test_slash_menu_lists_mode():
    from app.telegram_bot import BOT_COMMANDS

    assert [c for c, _ in BOT_COMMANDS] == ["start", "mode", "ask", "new", "help"]
