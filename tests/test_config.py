from pathlib import Path

import pytest

from app.config import ConfigError, load_settings


def test_missing_owner_id_raises():
    with pytest.raises(ConfigError, match="OWNER_TELEGRAM_ID"):
        load_settings({"TELEGRAM_BOT_TOKEN": "t"})


def test_missing_token_raises():
    with pytest.raises(ConfigError, match="TELEGRAM_BOT_TOKEN"):
        load_settings({"OWNER_TELEGRAM_ID": "42"})


def test_non_numeric_owner_raises():
    with pytest.raises(ConfigError, match="OWNER_TELEGRAM_ID"):
        load_settings({"TELEGRAM_BOT_TOKEN": "t", "OWNER_TELEGRAM_ID": "me"})


def test_defaults():
    s = load_settings(
        {"TELEGRAM_BOT_TOKEN": "t", "OWNER_TELEGRAM_ID": "42", "USERPROFILE": r"C:\Users\x"}
    )
    assert s.owner_id == 42
    assert s.deepseek_model == "deepseek-v4-flash"
    assert s.deepseek_base_url == "https://api.deepseek.com"
    assert s.local_model == "qwen3.5:4b"
    assert s.local_base_url == "http://localhost:11434/v1"
    assert s.default_backend == "local"
    assert s.max_context_turns == 8
    assert s.allowed_folders == (
        Path(r"C:\Users\x\Desktop"),
        Path(r"C:\Users\x\Documents"),
        Path(r"C:\Users\x\Downloads"),
    )


def test_bad_backend_raises():
    with pytest.raises(ConfigError, match="DEFAULT_BACKEND"):
        load_settings(
            {"TELEGRAM_BOT_TOKEN": "t", "OWNER_TELEGRAM_ID": "1", "DEFAULT_BACKEND": "cloud"}
        )
