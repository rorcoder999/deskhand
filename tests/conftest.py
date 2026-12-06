from pathlib import Path

import pytest

from app.actions import build_registry
from app.apps import AppCatalog, AppEntry
from app.config import load_settings

ENTRIES = [
    AppEntry("Claude", "Claude_pzs8sxrjxfjjc!Claude"),
    AppEntry("Visual Studio Code", "Microsoft.VisualStudioCode"),
    AppEntry("STK Codesamples 11 x64", "{X}\\STK"),
    AppEntry("Google Chrome", "Chrome"),
]


class FakeSystem:
    """Records every call instead of touching the laptop."""

    def __init__(self) -> None:
        self.calls: list[tuple] = []
        self.locked = False
        self.closed = 1
        self.still_open = 0
        self.power_ok = True

    def screenshot(self) -> bytes:
        self.calls.append(("screenshot",))
        return b"\x89PNG fake"

    def status(self) -> str:
        self.calls.append(("status",))
        return "🔋 80% (plugged in)\nCPU 5%"

    def is_locked(self) -> bool:
        return self.locked

    def lock(self) -> None:
        self.calls.append(("lock",))

    def set_volume(self, level: int) -> None:
        self.calls.append(("set_volume", level))

    def mute(self) -> None:
        self.calls.append(("mute",))

    def media(self, key: str) -> None:
        self.calls.append(("media", key))

    def sleep(self) -> None:
        self.calls.append(("sleep",))

    def restart(self, delay_s: int) -> bool:
        self.calls.append(("restart", delay_s))
        return self.power_ok

    def shutdown(self, delay_s: int) -> bool:
        self.calls.append(("shutdown", delay_s))
        return self.power_ok

    def cancel_shutdown(self) -> bool:
        self.calls.append(("cancel_shutdown",))
        return self.power_ok

    def close_app(self, app_id: str, app_name: str, exe_names: list[str]) -> tuple[int, int]:
        self.calls.append(("close", app_id, exe_names))
        return self.closed, self.still_open

    def run(self, argv: list[str]) -> None:
        self.calls.append(("run", argv))


@pytest.fixture
def tmp_allowed(tmp_path) -> Path:
    root = tmp_path / "allowed"
    root.mkdir()
    return root


@pytest.fixture
def settings(tmp_allowed):
    return load_settings(
        {
            "TELEGRAM_BOT_TOKEN": "t",
            "OWNER_TELEGRAM_ID": "42",
            "DEEPSEEK_API_KEY": "sk-test",
            "ALLOWED_FOLDERS": str(tmp_allowed),
        }
    )


@pytest.fixture
def fake_system() -> FakeSystem:
    return FakeSystem()


@pytest.fixture
def catalog() -> AppCatalog:
    return AppCatalog(ENTRIES, {}, {"Google Chrome": ["chrome.exe"]})


@pytest.fixture
def scripts() -> dict[str, list[str]]:
    return {"backup": ["cmd", "/c", "echo backup"]}


@pytest.fixture
def reg(settings, catalog, fake_system, scripts):
    # Tests' temp folder lives inside the project, which is denied by default.
    return build_registry(settings, catalog, fake_system, scripts, denied=())
