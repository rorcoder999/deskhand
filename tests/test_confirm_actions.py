from app.messages import File, Text

CONFIRM = ["close_app", "send_file", "sleep", "restart", "shutdown", "run_script"]


def test_confirm_tiers(reg):
    assert all(reg.get(n).tier == "confirm" for n in CONFIRM)
    assert reg.get("cancel_shutdown").tier == "safe"


async def test_shutdown_has_delay(reg, fake_system):
    out = await reg.get("shutdown").run({})
    assert fake_system.calls == [("shutdown", 30)]
    assert "cancel" in out[0].body


async def test_restart_has_delay(reg, fake_system):
    await reg.get("restart").run({})
    assert fake_system.calls == [("restart", 30)]


async def test_sleep(reg, fake_system):
    await reg.get("sleep").run({})
    assert fake_system.calls == [("sleep",)]


async def test_cancel_shutdown(reg, fake_system):
    await reg.get("cancel_shutdown").run({})
    assert fake_system.calls == [("cancel_shutdown",)]


async def test_close_app(reg, fake_system):
    out = await reg.get("close_app").run({"name": "chrome"})
    assert fake_system.calls == [("close", "Chrome", ["chrome.exe"])]
    assert out == [Text("Closed Google Chrome.")]


async def test_close_app_still_open(reg, fake_system):
    fake_system.closed, fake_system.still_open = 0, 1
    out = await reg.get("close_app").run({"name": "chrome"})
    assert out == [
        Text("Asked Google Chrome to close, but it's still running — it may be waiting for you to save.")
    ]


async def test_close_app_not_running(reg, fake_system):
    fake_system.closed = 0
    assert await reg.get("close_app").run({"name": "chrome"}) == [Text("Google Chrome isn't running.")]


async def test_cancel_when_nothing_scheduled(reg, fake_system):
    fake_system.power_ok = False
    assert await reg.get("cancel_shutdown").run({}) == [Text("There was no shutdown or restart to cancel.")]


async def test_shutdown_refused_is_reported(reg, fake_system):
    fake_system.power_ok = False
    out = await reg.get("shutdown").run({})
    assert out[0].body.startswith("⚠️ Windows refused")


async def test_send_own_env_refused(settings, catalog, fake_system):
    from dataclasses import replace

    from app.actions import build_registry
    from app.config import BASE_DIR

    wide = replace(settings, allowed_folders=(BASE_DIR.parent,))
    reg = build_registry(wide, catalog, fake_system, {})
    assert await reg.get("send_file").run({"path": str(BASE_DIR / ".env.example")}) == [
        Text("That folder isn't allowed.")
    ]


async def test_close_packaged_app_needs_no_config(reg, fake_system):
    out = await reg.get("close_app").run({"name": "claude"})
    assert fake_system.calls == [("close", "Claude_pzs8sxrjxfjjc!Claude", [])]
    assert out == [Text("Closed Claude.")]


async def test_send_file(reg, tmp_allowed):
    f = tmp_allowed / "report.pdf"
    f.write_bytes(b"x" * 10)
    out = await reg.get("send_file").run({"path": str(f)})
    assert out == [File(f.resolve(), "report.pdf")]


async def test_send_file_too_big(reg, tmp_allowed):
    big = tmp_allowed / "big.bin"
    big.write_bytes(b"\0" * (50 * 1024 * 1024 + 1))
    assert "50 MB" in (await reg.get("send_file").run({"path": str(big)}))[0].body


async def test_send_file_outside_refused(reg):
    out = await reg.get("send_file").run({"path": r"C:\Windows\win.ini"})
    assert out == [Text("That folder isn't allowed.")]


async def test_run_script_known(reg, fake_system):
    out = await reg.get("run_script").run({"name": "backup"})
    assert fake_system.calls == [("run", ["cmd", "/c", "echo backup"])]
    assert out == [Text("▶️ Started backup.")]


async def test_run_script_unknown(reg, fake_system):
    out = await reg.get("run_script").run({"name": "rm-all"})
    assert "isn't in scripts.toml" in out[0].body and fake_system.calls == []


def test_summaries(reg, tmp_allowed):
    f = tmp_allowed / "a.txt"
    f.write_bytes(b"x" * 1_300_000)
    assert reg.get("shutdown").summarize({}) == "Shut down the laptop in 30 s"
    assert reg.get("restart").summarize({}) == "Restart the laptop in 30 s"
    assert reg.get("sleep").summarize({}) == "Put the laptop to sleep"
    assert reg.get("close_app").summarize({"name": "chrome"}) == "Close Google Chrome"
    assert reg.get("run_script").summarize({"name": "backup"}) == "Run script: backup"
    assert reg.get("send_file").summarize({"path": str(f)}) == f"Send {f.resolve()} (1.2 MB)"
