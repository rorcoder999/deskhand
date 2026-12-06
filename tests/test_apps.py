from app.apps import AppCatalog, AppEntry, load_aliases

ENTRIES = [
    AppEntry("Claude", "Claude_pzs8sxrjxfjjc!Claude"),
    AppEntry("Visual Studio Code", "Microsoft.VisualStudioCode"),
    AppEntry("STK Codesamples 11 x64", "{X}\\STK"),
    AppEntry("Google Chrome", "Chrome"),
    AppEntry("WhatsApp", "5319275A.WhatsAppDesktop_cv1g1gvanyjgm!App"),
    AppEntry("Notepad", "Microsoft.WindowsNotepad_8wekyb3d8bbwe!App"),
]


def cat(aliases=None, processes=None):
    return AppCatalog(ENTRIES, aliases or {}, processes or {})


def test_exact_name():
    assert cat().match("claude").entry.name == "Claude"


def test_alias():
    r = cat(aliases={"vs code": "Visual Studio Code"}).match("vs code")
    assert r.entry.name == "Visual Studio Code"


def test_partial_unique_word():
    assert cat().match("chrome").entry.name == "Google Chrome"


def test_ambiguous_gives_suggestions():
    r = cat().match("code")
    assert r.entry is None
    assert "Visual Studio Code" in r.suggestions
    assert len(r.suggestions) <= 3


def test_no_match():
    r = cat().match("photoshop")
    assert r.entry is None


def test_launch_uses_apps_folder():
    calls = []
    cat().launch(ENTRIES[0], calls.append)
    assert calls == [["explorer.exe", r"shell:AppsFolder\Claude_pzs8sxrjxfjjc!Claude"]]


def test_processes_for():
    c = cat(processes={"Google Chrome": ["chrome.exe"]})
    assert c.processes_for(ENTRIES[3]) == ["chrome.exe"]
    assert c.processes_for(ENTRIES[0]) == []


def test_load_aliases(tmp_path):
    p = tmp_path / "apps.toml"
    p.write_text(
        '[aliases]\n"vs code" = "Visual Studio Code"\n\n[processes]\n"Google Chrome" = ["chrome.exe"]\n'
    )
    aliases, procs = load_aliases(p)
    assert aliases == {"vs code": "Visual Studio Code"}
    assert procs == {"Google Chrome": ["chrome.exe"]}


# --- which running processes belong to an app (used by close) -----------------

from app.apps import process_belongs  # noqa: E402

CLAUDE_ID = "Claude_pzs8sxrjxfjjc!Claude"
CHATGPT_ID = "OpenAI.Codex_2p2nqsd0c76g0!App"


def test_packaged_app_matches_its_install_folder():
    path = r"C:\Program Files\WindowsApps\Claude_18.35363.2.0_x64__pzs8sxrjxfjjc\app\Claude.exe"
    assert process_belongs(CLAUDE_ID, "Claude", [], "claude.exe", path)


def test_claude_code_cli_is_not_the_claude_app():
    # Same exe name, different program: closing the app must never kill it.
    path = r"C:\Users\x\AppData\Local\Claude-Data\claude_pzs8sxrjxfjjc\claude-code\2.1.335\claude.exe"
    assert not process_belongs(CLAUDE_ID, "Claude", [], "claude.exe", path)


def test_packaged_app_with_other_display_name():
    path = r"C:\Program Files\WindowsApps\OpenAI.Codex_26.1201.5006.0_x64__2p2nqsd0c76g0\app\ChatGPT.exe"
    assert process_belongs(CHATGPT_ID, "ChatGPT", [], "ChatGPT.exe", path)


def test_desktop_app_by_configured_exe():
    path = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
    assert process_belongs("Chrome", "Google Chrome", ["chrome.exe"], "chrome.exe", path)
    assert not process_belongs("Chrome", "Google Chrome", ["chrome.exe"], "notepad.exe", r"C:\Windows\notepad.exe")


def test_desktop_app_by_name_when_unconfigured():
    path = r"C:\Users\x\AppData\Roaming\Spotify\Spotify.exe"
    assert process_belongs("Spotify.Spotify", "Spotify", [], "Spotify.exe", path)
    assert not process_belongs("Spotify.Spotify", "Spotify", [], "explorer.exe", r"C:\Windows\explorer.exe")


def test_packaged_app_ignores_configured_names_elsewhere():
    path = r"C:\Users\x\AppData\Local\Claude-Data\claude_pzs8sxrjxfjjc\claude-code\claude.exe"
    assert not process_belongs(CLAUDE_ID, "Claude", ["claude.exe"], "claude.exe", path)
