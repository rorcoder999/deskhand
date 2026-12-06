import json
from types import SimpleNamespace

import httpx
import openai
import pytest

from app.llm import (
    InsufficientBalance,
    ModelBusy,
    NotConfigured,
    backends_from,
    complete,
)

TOOL = {"type": "function", "function": {"name": "open_app", "parameters": {"type": "object"}}}
MSGS = [{"role": "user", "content": "hi"}]


def response(content="hello", tool_calls=None):
    message = SimpleNamespace(content=content, tool_calls=tool_calls)
    usage = SimpleNamespace(prompt_tokens=3, completion_tokens=2)
    return SimpleNamespace(choices=[SimpleNamespace(message=message)], usage=usage)


class FakeClient:
    def __init__(self, *results):
        self.results = list(results)
        self.calls: list[dict] = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    async def _create(self, **kwargs):
        self.calls.append(kwargs)
        result = self.results.pop(0)
        if isinstance(result, Exception):
            raise result
        return result

    @property
    def last_kwargs(self):
        return self.calls[-1]


def conn_error():
    return openai.APIConnectionError(request=httpx.Request("POST", "http://localhost:11434/v1"))


def status_error(code):
    req = httpx.Request("POST", "https://api.deepseek.com")
    return openai.APIStatusError("err", response=httpx.Response(code, request=req), body=None)


@pytest.fixture
def backends(settings):
    return backends_from(settings)


def test_api_backend(backends):
    api = backends["api"]
    assert api.extra_body == {"thinking": {"type": "disabled"}}
    assert api.model == "deepseek-v4-flash" and api.label == "DeepSeek"
    assert api.base_url == "https://api.deepseek.com" and api.timeout_s == 90


def test_local_backend(backends):
    local = backends["local"]
    assert local.base_url == "http://localhost:11434/v1" and local.api_key == "ollama"
    assert local.model == "qwen3.5:4b" and local.label == "local" and local.timeout_s == 60
    # qwen3.5 thinks by default: 24 s+ per reply instead of ~1 s
    assert local.extra_body == {"reasoning_effort": "none", "keep_alive": "10m"}


async def test_sends_extra_body_and_tools(backends):
    client = FakeClient(response())
    await complete(backends["api"], MSGS, tools=[TOOL], client=client)
    kw = client.last_kwargs
    assert kw["extra_body"] == {"thinking": {"type": "disabled"}}
    assert kw["tools"] == [TOOL] and kw["tool_choice"] == "auto"
    assert kw["model"] == "deepseek-v4-flash"


async def test_no_tools_sends_no_tool_choice(backends):
    client = FakeClient(response())
    result = await complete(backends["local"], MSGS, client=client)
    assert "tools" not in client.last_kwargs and result.content == "hello"


async def test_parses_tool_call(backends):
    call = SimpleNamespace(
        id="c1", function=SimpleNamespace(name="open_app", arguments=json.dumps({"name": "claude"}))
    )
    client = FakeClient(response(content=None, tool_calls=[call]))
    r = await complete(backends["local"], MSGS, tools=[TOOL], client=client)
    assert r.tool_calls[0].name == "open_app" and r.tool_calls[0].arguments == {"name": "claude"}
    assert r.tool_calls[0].id == "c1"


async def test_local_connection_error_message(backends):
    client = FakeClient(conn_error())
    with pytest.raises(ModelBusy) as e:
        await complete(backends["local"], MSGS, client=client)
    assert "Ollama" in e.value.user_message
    assert len(client.calls) == 1  # no retries when Ollama isn't running


async def test_api_402_is_insufficient_balance(backends):
    with pytest.raises(InsufficientBalance) as e:
        await complete(backends["api"], MSGS, client=FakeClient(status_error(402)))
    assert "DeepSeek" in e.value.user_message


async def test_api_retries_then_succeeds(backends, monkeypatch):
    monkeypatch.setattr("app.llm._backoff", lambda attempt: 0)
    client = FakeClient(status_error(503), response("ok"))
    r = await complete(backends["api"], MSGS, client=client)
    assert r.content == "ok" and len(client.calls) == 2


async def test_api_without_key(settings):
    from dataclasses import replace

    api = replace(backends_from(settings)["api"], api_key="")
    with pytest.raises(NotConfigured):
        await complete(api, MSGS)
