from app.messages import Photo, Text

SAFE = ["open_app", "screenshot", "system_status", "lock", "set_volume", "mute", "media", "list_files"]


async def test_open_app_launches(reg, fake_system):
    out = await reg.get("open_app").run({"name": "claude"})
    assert fake_system.calls == [
        ("run", ["explorer.exe", r"shell:AppsFolder\Claude_pzs8sxrjxfjjc!Claude"])
    ]
    assert out == [Text("Opening Claude.")]


async def test_open_app_ambiguous_suggests(reg, fake_system):
    out = await reg.get("open_app").run({"name": "code"})
    assert "Did you mean" in out[0].body and "Visual Studio Code" in out[0].body
    assert fake_system.calls == []


async def test_open_app_unknown(reg):
    out = await reg.get("open_app").run({"name": "photoshop"})
    assert out == [Text('I couldn\'t find an app called "photoshop".')]


async def test_screenshot_returns_photo(reg):
    out = await reg.get("screenshot").run({})
    assert isinstance(out[0], Photo) and out[0].data.startswith(b"\x89PNG")


async def test_screenshot_when_locked(reg, fake_system):
    fake_system.locked = True
    out = await reg.get("screenshot").run({})
    assert out[0].caption == "Laptop is locked — this is the lock screen."


async def test_status(reg):
    assert (await reg.get("system_status").run({}))[0].body.startswith("🔋")


async def test_lock(reg, fake_system):
    out = await reg.get("lock").run({})
    assert fake_system.calls == [("lock",)] and out == [Text("🔒 Locked.")]


async def test_volume_sets(reg, fake_system):
    out = await reg.get("set_volume").run({"level": 30})
    assert fake_system.calls == [("set_volume", 30)] and out == [Text("🔊 Volume 30%.")]


async def test_volume_range(reg, fake_system):
    out = await reg.get("set_volume").run({"level": 150})
    assert "0 and 100" in out[0].body and fake_system.calls == []


async def test_media_bad_key(reg, fake_system):
    out = await reg.get("media").run({"key": "rewind"})
    assert fake_system.calls == [] and "play_pause" in out[0].body


async def test_list_files(reg, tmp_allowed):
    (tmp_allowed / "b.txt").write_text("x")
    (tmp_allowed / "sub").mkdir()
    out = await reg.get("list_files").run({"folder": str(tmp_allowed)})
    assert out[0].body.splitlines()[1:] == ["📁 sub", "📄 b.txt"]


async def test_list_files_outside_refused(reg):
    out = await reg.get("list_files").run({"folder": r"C:\Windows"})
    assert out == [Text("That folder isn't allowed.")]


def test_safe_tiers(reg):
    assert all(reg.get(n).tier == "safe" for n in SAFE)


def test_unknown_action(reg):
    assert reg.get("format_disk") is None


def test_tool_schemas_shape(reg):
    schemas = reg.tool_schemas()
    assert {s["function"]["name"] for s in schemas} >= set(SAFE)
    assert all(s["type"] == "function" and s["function"]["parameters"]["type"] == "object" for s in schemas)
