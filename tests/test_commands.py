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
    ],
)
def test_parses(text, expected):
    assert parse_quick(text) == expected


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
