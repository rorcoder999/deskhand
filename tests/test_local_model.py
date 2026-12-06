import json

import httpx
import pytest

from app.llm import backends_from
from app.local_model import LocalModel, LocalModelError


class FakeOllama:
    """An Ollama HTTP API in memory. `up` controls whether it answers."""

    def __init__(self, up=True, loaded=()):
        self.up = up
        self.loaded = set(loaded)
        self.posts: list[dict] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        if not self.up:
            raise httpx.ConnectError("refused", request=request)
        path = request.url.path
        if path == "/api/version":
            return httpx.Response(200, json={"version": "0.40"})
        if path == "/api/ps":
            return httpx.Response(200, json={"models": [{"name": m} for m in self.loaded]})
        if path == "/api/generate":
            body = json.loads(request.content)
            self.posts.append(body)
            if body["keep_alive"] == 0:
                self.loaded.discard(body["model"])
            else:
                self.loaded.add(body["model"])
            return httpx.Response(200, json={"done": True})
        return httpx.Response(404)


def make(fake, started=None):
    http = httpx.AsyncClient(transport=httpx.MockTransport(fake.handler))

    def start(argv):
        started.append(argv)
        fake.up = True

    return LocalModel(model="qwen3.5:4b", http=http, start_server=start if started is not None else None)


async def test_load_posts_keep_alive():
    fake = FakeOllama()
    seconds = await make(fake).load()
    assert fake.posts == [{"model": "qwen3.5:4b", "keep_alive": "10m"}]
    assert seconds >= 0


async def test_unload_posts_zero():
    fake = FakeOllama(loaded={"qwen3.5:4b"})
    lm = make(fake)
    await lm.unload()
    assert fake.posts == [{"model": "qwen3.5:4b", "keep_alive": 0}]
    assert not await lm.is_loaded()


async def test_unload_when_down_is_quiet():
    await make(FakeOllama(up=False)).unload()


async def test_is_loaded():
    assert await make(FakeOllama(loaded={"qwen3.5:4b"})).is_loaded()
    assert not await make(FakeOllama(loaded={"other:1b"})).is_loaded()


async def test_ensure_up_starts_server_once():
    started: list = []
    fake = FakeOllama(up=False)
    assert await make(fake, started).ensure_up(timeout_s=2)
    assert started == [["ollama", "serve"]]


async def test_ensure_up_already_running_does_not_start():
    started: list = []
    assert await make(FakeOllama(up=True), started).ensure_up(timeout_s=2)
    assert started == []


async def test_ensure_up_gives_up():
    started: list = []
    fake = FakeOllama(up=False)
    lm = make(fake, started)
    lm.start_server = lambda argv: started.append(argv)  # never comes up
    assert not await lm.ensure_up(timeout_s=1)


async def test_load_when_down_raises():
    with pytest.raises(LocalModelError) as e:
        await make(FakeOllama(up=False)).load()
    assert "Ollama" in e.value.user_message


def test_local_backend_keep_alive(settings):
    assert backends_from(settings)["local"].extra_body == {"reasoning_effort": "none", "keep_alive": "10m"}
