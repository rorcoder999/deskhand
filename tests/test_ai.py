import pytest

from app.actionlog import ActionLog
from app.ai import Conversation, run_ai
from app.approvals import PendingStore
from app.llm import LLMResult, ModelBusy, ToolCall, backends_from
from app.messages import Confirm, Photo, Text


def result(text):
    return LLMResult(text, 1, 1, 5)


def tool(name, args, cid="c1"):
    return LLMResult("", 1, 1, 5, (ToolCall(name, args, cid),))


class ScriptedComplete:
    """Stands in for llm.complete: returns (or raises) queued results in order."""

    def __init__(self, script):
        self.script = list(script)
        self.calls: list[dict] = []

    async def __call__(self, backend, messages, *, tools=None, **kw):
        self.calls.append({"backend": backend.name, "messages": [dict(m) for m in messages], "tools": tools})
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


@pytest.fixture
def deps(settings, reg, tmp_path):
    def make(script):
        return {
            "backends": backends_from(settings),
            "registry": reg,
            "pending": PendingStore(),
            "log": ActionLog(tmp_path / "actions.jsonl"),
            "convo": Conversation(8),
            "owner_id": 42,
            "complete_fn": ScriptedComplete(script),
        }

    return make


async def test_plain_answer_gets_footer(deps):
    out = await run_ai("what is 2+2", backend="local", **deps([result("4")]))
    assert out == [Text("4\n\n· local")]


async def test_api_footer(deps):
    out = await run_ai("what is 2+2", backend="api", **deps([result("4")]))
    assert out == [Text("4\n\n· DeepSeek")]


async def test_safe_tool_runs_then_answers(deps, fake_system):
    out = await run_ai(
        "open claude please", backend="local", **deps([tool("open_app", {"name": "claude"}), result("Done.")])
    )
    assert ("run", ["explorer.exe", r"shell:AppsFolder\Claude_pzs8sxrjxfjjc!Claude"]) in fake_system.calls
    assert out[-1] == Text("Done.\n\n· local")


async def test_tool_result_fed_back(deps):
    d = deps([tool("open_app", {"name": "claude"}), result("Done.")])
    await run_ai("open claude please", backend="local", **d)
    second = d["complete_fn"].calls[1]["messages"]
    assert second[-2]["role"] == "assistant" and second[-2]["tool_calls"][0]["function"]["name"] == "open_app"
    assert second[-1] == {"role": "tool", "tool_call_id": "c1", "content": "Opening Claude."}


async def test_photo_passed_through(deps):
    out = await run_ai("show me my screen", backend="local", **deps([tool("screenshot", {}), result("Here it is.")]))
    assert isinstance(out[0], Photo) and out[-1] == Text("Here it is.\n\n· local")


async def test_confirm_tool_only_proposes(deps, fake_system):
    d = deps([tool("shutdown", {})])
    out = await run_ai("shut it down", backend="local", **d)
    assert fake_system.calls == []
    assert isinstance(out[0], Confirm) and "Shut down" in out[0].summary
    assert d["pending"].take(out[0].request_id, 42).action == "shutdown"


async def test_round_limit(deps):
    d = deps([tool("system_status", {})] * 3 + [result("ok")])
    await run_ai("status loop", backend="local", **d)
    calls = d["complete_fn"].calls
    assert len(calls) == 4 and calls[-1]["tools"] is None


async def test_local_failure_falls_back(deps):
    d = deps([ModelBusy("x", "busy"), result("hello")])
    out = await run_ai("hi", backend="local", **d)
    assert out[-1].body == "hello\n\n(via DeepSeek — local model unavailable)\n\n· DeepSeek"
    assert [c["backend"] for c in d["complete_fn"].calls] == ["local", "api"]


async def test_api_failure_reports(deps):
    out = await run_ai("hi", backend="api", **deps([ModelBusy("x", "⚠️ DeepSeek is busy.")]))
    assert out == [Text("⚠️ DeepSeek is busy.")]


async def test_unknown_tool_is_reported_to_model(deps):
    d = deps([tool("format_disk", {}), result("I can't do that.")])
    await run_ai("format my disk", backend="local", **d)
    assert "unknown action" in d["complete_fn"].calls[1]["messages"][-1]["content"]


async def test_memory_keeps_only_text(deps):
    d = deps([tool("open_app", {"name": "claude"}), result("Done.")])
    await run_ai("open claude please", backend="local", **d)
    assert d["convo"].messages() == [
        {"role": "user", "content": "open claude please"},
        {"role": "assistant", "content": "Done."},
    ]


async def test_safe_tool_logged(deps, tmp_path):
    d = deps([tool("lock", {}), result("Locked.")])
    await run_ai("lock it", backend="local", **d)
    assert '"action": "lock"' in (tmp_path / "actions.jsonl").read_text(encoding="utf-8")


def test_conversation_trims():
    c = Conversation(max_turns=2)
    for i in range(5):
        c.add("user", f"u{i}")
        c.add("assistant", f"a{i}")
    assert [m["content"] for m in c.messages()] == ["u3", "a3", "u4", "a4"]
