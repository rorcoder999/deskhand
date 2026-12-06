import json

import pytest

from app.actionlog import ActionLog
from app.approvals import PendingStore
from app.core import EXPIRED_TEXT, HELP_TEXT, MAIN_BUTTONS, Core
from app.llm import backends_from
from app.local_model import LocalModelError
from app.messages import Choice, Confirm, Incoming, Keyboard, Text


class AiSpy:
    def __init__(self):
        self.calls: list[dict] = []

    async def __call__(self, text, **kw):
        self.calls.append({"text": text, **kw})
        return [Text("ai says hi")]


class FakeLocal:
    def __init__(self, up=True, load_error=None):
        self.up = up
        self.load_error = load_error
        self.events: list[str] = []

    async def ensure_up(self, timeout_s=20):
        self.events.append("ensure_up")
        return self.up

    async def load(self):
        self.events.append("load")
        if self.load_error:
            raise self.load_error
        return 3.24

    async def unload(self):
        self.events.append("unload")


@pytest.fixture
def ai_spy():
    return AiSpy()


@pytest.fixture
def local():
    return FakeLocal()


@pytest.fixture
def log_path(tmp_path):
    return tmp_path / "actions.jsonl"


@pytest.fixture
def core(settings, reg, log_path, ai_spy, local):
    return Core(settings, reg, PendingStore(), ActionLog(log_path), backends_from(settings), local, run_ai_fn=ai_spy)


def msg(text):
    return Incoming("telegram", 42, text)


async def test_quick_command_skips_ai(core, ai_spy, fake_system):
    out = await core.handle(msg("lock"))
    assert ai_spy.calls == [] and fake_system.calls == [("lock",)] and out == [Text("🔒 Locked.")]


async def test_quick_confirm_tier_proposes(core, fake_system):
    out = await core.handle(msg("shutdown"))
    assert isinstance(out[0], Confirm) and out[0].summary == "Shut down the laptop in 30 s"
    assert fake_system.calls == []


async def test_free_text_goes_to_ai_with_current_backend(core, ai_spy):
    out = await core.handle(msg("what's the weather like on mars"))
    assert out == [Text("ai says hi")]
    assert ai_spy.calls[0]["backend"] == "local" and ai_spy.calls[0]["text"] == "what's the weather like on mars"


async def test_ask_uses_api(core, ai_spy):
    await core.handle(msg("/ask why is the sky blue"))
    assert ai_spy.calls[0]["backend"] == "api" and ai_spy.calls[0]["text"] == "why is the sky blue"
    assert core.backend == "local"


async def test_ask_without_text(core, ai_spy):
    assert await core.handle(msg("/ask")) == [Text("Usage: /ask <question>")]
    assert ai_spy.calls == []


async def test_start_offers_backend_choice(core):
    out = await core.handle(msg("/start"))
    assert out[0] == Keyboard(HELP_TEXT, MAIN_BUTTONS)
    assert isinstance(out[1], Choice) and out[1].options == [("🖥 Local", "backend:local"), ("☁️ API", "backend:api")]


async def test_help(core):
    assert await core.handle(msg("help")) == [Text(HELP_TEXT)]
    assert await core.handle(msg("/help")) == [Text(HELP_TEXT)]


async def test_mode_api_unloads(core, local):
    out = await core.handle(msg("/mode api"))
    assert out == [Text("☁️ Using DeepSeek. Local model unloaded.")]
    assert core.backend == "api" and local.events == ["unload"]


async def test_mode_local_loads(core, local):
    core.backend = "api"
    out = await core.set_backend("local")
    assert out == [Text("🖥 Local model loaded (3.2 s). It unloads after 10 idle minutes.")]
    assert core.backend == "local" and local.events == ["ensure_up", "load"]


async def test_mode_local_ollama_down_stays_api(core, local):
    core.backend = "api"
    local.up = False
    out = await core.set_backend("local")
    assert core.backend == "api" and "Staying on DeepSeek" in out[0].body
    assert "load" not in local.events


async def test_mode_local_load_error_stays_api(core, local):
    core.backend = "api"
    local.load_error = LocalModelError("x", "⚠️ Ollama doesn't have qwen3.5:4b.")
    out = await core.set_backend("local")
    assert core.backend == "api"
    assert out == [Text("⚠️ Ollama doesn't have qwen3.5:4b. Staying on DeepSeek.")]


async def test_mode_shows_current(core):
    out = await core.handle(msg("/mode"))
    assert out[0] == Text("Using: local model.") and isinstance(out[1], Choice)


async def test_new_clears_memory(core):
    core.convo.add("user", "hi")
    assert await core.handle(msg("/new")) == [Text("Fresh start.")]
    assert core.convo.messages() == []


async def test_unknown_slash(core, ai_spy):
    assert await core.handle(msg("/frobnicate")) == [Text("Unknown command. Send help for the list.")]
    assert ai_spy.calls == []


async def test_confirm_runs_once_and_logs(core, log_path, fake_system):
    rid = (await core.handle(msg("sleep")))[0].request_id
    await core.confirm(rid, 42, approve=True)
    assert fake_system.calls == [("sleep",)]
    assert await core.confirm(rid, 42, approve=True) == [Text(EXPIRED_TEXT)]
    assert EXPIRED_TEXT == "That request already ran or expired."
    assert fake_system.calls == [("sleep",)]
    assert json.loads(log_path.read_text(encoding="utf-8").splitlines()[-1])["confirmed"] is True


async def test_cancel_does_not_run(core, fake_system):
    rid = (await core.handle(msg("sleep")))[0].request_id
    assert await core.confirm(rid, 42, approve=False) == [Text("Cancelled.")]
    assert fake_system.calls == []


async def test_action_crash_becomes_message(core, fake_system):
    def boom():
        raise RuntimeError("no audio device")

    fake_system.mute = boom
    out = await core.handle(msg("mute"))
    assert out == [Text("⚠️ mute failed: no audio device")]


async def test_close_pronoun_goes_to_ai(core, ai_spy, fake_system):
    await core.handle(msg("close it"))
    assert ai_spy.calls[0]["text"] == "close it" and fake_system.calls == []


async def test_open_sentence_goes_to_ai(core, ai_spy, fake_system):
    await core.handle(msg("open chatgpt in my laptop"))
    assert ai_spy.calls[0]["text"] == "open chatgpt in my laptop" and fake_system.calls == []


async def test_open_known_app_stays_quick(core, ai_spy):
    assert await core.handle(msg("open claude")) == [Text("Opening Claude.")]
    assert ai_spy.calls == []


def test_every_main_button_is_understood(core):
    from app.commands import parse_quick

    for row in MAIN_BUTTONS:
        for label in row:
            assert label.startswith("/") or parse_quick(label) is not None, label
