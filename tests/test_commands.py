import pytest

from app.commands import QuickCommand, parse_quick


@pytest.mark.parametrize(
    "text,expected",
    [
        ("open claude", QuickCommand("open_app", {"name": "claude"})),
        ("Open  VS Code ", QuickCommand("open_app", {"name": "vs code"})),
        ("close chrome", QuickCommand("close_app", {"name": "chrome"})),
        ("screenshot", QuickCommand("screenshot", {})),
        ("ss", QuickCommand("screenshot", {})),
        ("status", QuickCommand("system_status", {})),
        ("lock", QuickCommand("lock", {})),
        ("sleep", QuickCommand("sleep", {})),
        ("restart", QuickCommand("restart", {})),
        ("shutdown", QuickCommand("shutdown", {})),
        ("cancel", QuickCommand("cancel_shutdown", {})),
        ("volume 40", QuickCommand("set_volume", {"level": 40})),
        ("mute", QuickCommand("mute", {})),
        ("pause", QuickCommand("media", {"key": "play_pause"})),
        ("play", QuickCommand("media", {"key": "play_pause"})),
        ("next", QuickCommand("media", {"key": "next"})),
        ("prev", QuickCommand("media", {"key": "prev"})),
        ("previous", QuickCommand("media", {"key": "prev"})),
        ("help", QuickCommand("help", {})),
        ("📸 Screenshot", QuickCommand("screenshot", {})),
        ("🔒 Lock", QuickCommand("lock", {})),
    ],
)
def test_parses(text, expected):
    assert parse_quick(text) == expected


def test_long_open_is_fast():
    # The old pattern backtracked catastrophically: 400 chars took 20 s.
    import time

    started = time.perf_counter()
    assert parse_quick("open " + "a" * 5000 + " b c d e") is None
    assert parse_quick("open https://" + "x" * 2000 + " in chrome for me") is None
    assert time.perf_counter() - started < 0.1


@pytest.mark.parametrize(
    "text",
    [
        "volume 140",
        "open",
        "can you open claude for me and then check mail",
        "open claude and then my email in chrome please",
        "what is a lock-in amplifier?",
    ],
)
def test_not_quick(text):
    assert parse_quick(text) is None
