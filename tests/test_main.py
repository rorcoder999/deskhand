import logging
import secrets
import sys

from telegram.error import NetworkError

from app import main

TOKEN = "123456:ABCdefSECRET"


def test_polling_retries_forever_at_boot():
    # Wi-Fi is often not up yet at logon; PTB's default gives up at once.
    assert main.POLLING_KWARGS["bootstrap_retries"] == -1
    assert main.POLLING_KWARGS["drop_pending_updates"] is True


def test_redact_removes_token():
    text = f"InvalidToken: https://api.telegram.org/bot{TOKEN}/getMe"
    assert TOKEN not in main.redact(text, [TOKEN, "sk-xyz"])
    assert "[redacted]" in main.redact(text, [TOKEN])


def test_redact_ignores_empty_secrets():
    assert main.redact("hello", ["", None]) == "hello"


async def test_announce_survives_network_error(caplog):
    class Bot:
        async def send_message(self, *a, **k):
            raise NetworkError("no internet")

    with caplog.at_level(logging.WARNING):
        assert await main.announce(Bot(), 42, "hi", None) is False
    assert "no internet" in caplog.text


def test_excepthook_logs_redacted(caplog, monkeypatch):
    monkeypatch.setattr(sys, "excepthook", sys.__excepthook__)
    main.install_excepthook([TOKEN])
    with caplog.at_level(logging.ERROR):
        try:
            raise RuntimeError(f"bad token {TOKEN}")
        except RuntimeError:
            sys.excepthook(*sys.exc_info())
    assert "bad token" in caplog.text and TOKEN not in caplog.text


def test_single_instance_detects_second_copy():
    name = f"Local\\DeskhandTest-{secrets.token_hex(4)}"
    first = main.single_instance(name)
    assert first is not None
    assert main.single_instance(name) is None
