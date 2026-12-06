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
