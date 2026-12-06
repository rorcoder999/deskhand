# Deskhand (Telegram v1) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A Telegram bot running on the owner's Windows laptop that only the owner can use, runs quick laptop commands instantly, answers everything else with a local (Ollama) or API (DeepSeek) model that can call the same laptop actions, and asks before risky actions.

**Architecture:** A channel-agnostic `Core` turns an `Incoming` message into a list of `Outgoing` items (text, photo, file, confirmation request). Quick commands are parsed by regex; everything else goes through an AI tool loop over one OpenAI-compatible client with two backends. Every Windows side effect lives behind an `ActionRegistry`, so tests never touch the real machine. Telegram is a thin adapter over `Core`.

**Tech Stack:** Python 3.12 venv, python-telegram-bot 22.x (polling), openai SDK (AsyncOpenAI for both Ollama and DeepSeek), mss, psutil, pycaw/comtypes, python-dotenv, pytest + pytest-asyncio.

**Spec:** `docs/superpowers/specs/2026-12-06-deskhand-design.md`

## Global Constraints

- Project root: `C:\Users\you\Documents\claude\deskhand`; venv at `.venv` created with `py -3.12 -m venv .venv`.
- Only `OWNER_TELEGRAM_ID` in a private chat is served; everyone else is dropped silently and logged (id, username, first 50 chars).
- Bot refuses to start if `TELEGRAM_BOT_TOKEN` or `OWNER_TELEGRAM_ID` is missing.
- Local backend: `http://localhost:11434/v1`, api key `ollama`, model `LOCAL_MODEL` (default `qwen3.5:4b`).
- API backend: DeepSeek, base `https://api.deepseek.com`, model `DEEPSEEK_MODEL` (default `deepseek-v4-flash`), always sent `extra_body={"thinking": {"type": "disabled"}}`.
- `DEFAULT_BACKEND` default `local`; local failure falls back to API with the note `(via DeepSeek — local model unavailable)`.
- AI replies end with footer ` · local` or ` · DeepSeek`.
- AI tool loop: at most 3 tool rounds, then the model must answer without tools.
- Confirmations expire after 120 s; owner id re-checked on tap.
- `ALLOWED_FOLDERS` default: `%USERPROFILE%\Desktop;%USERPROFILE%\Documents;%USERPROFILE%\Downloads`. `send_file` limit 50 MB.
- Conversation memory: last `MAX_CONTEXT_TURNS` (default 8) turns, in memory; `/new` clears.
- No raw shell, no delete, no install, no system-settings changes anywhere in the code.
- Secrets only in `.env` (git-ignored); never logged or echoed.
- Logs: `logs/deskhand.log` (rotating) and `logs/actions.jsonl`.

## Review Focus

1. **Non-text message** (photo, sticker, voice) from the owner → reply "I only understand text for now.", no crash. Test in Task 9.
2. **Reply longer than Telegram's 4096-char limit** → split into several messages, none over 4096. Test in Task 9.
3. **Path escape** in `send_file` / `list_files` (`..\..\Windows\win.ini`, `C:\Windows`, a path on another drive) → refused with "That folder isn't allowed." Test in Task 4.
4. **Same ✅ tapped twice** (or after expiry) → second tap answers "That request already ran or expired." and the action runs once. Test in Task 5.
5. **Ambiguous app name** ("open code" with both "Visual Studio Code" and "STK Codesamples 11 x64") → launches the best match only when its score beats the threshold and the runner-up by a margin; otherwise replies with the top 3 names. Test in Task 3.

---

## File map

```
deskhand/
  .env.example  .gitignore  requirements.txt  requirements-dev.txt  pytest.ini
  start.bat  install_autostart.ps1  README.md  apps.toml  scripts.toml
  app/
    __init__.py
    config.py        Settings + load_settings()
    messages.py      Incoming / Outgoing dataclasses
    commands.py      parse_quick()
    apps.py          AppCatalog (Get-StartApps cache, fuzzy match, launch, close)
    actions.py       ActionSpec, ActionRegistry, build_registry()
    system.py        thin Windows wrappers (screenshot, status, lock, volume, media, power)
    paths.py         allowed-folder checks
    approvals.py     PendingStore
    actionlog.py     append-only JSONL log
    llm.py           Backend + complete()  (generalised from team-telegram-bot/llm.py)
    ai.py            run_ai() tool loop with fallback
    core.py          Core.handle() / Core.confirm()
    telegram_bot.py  adapter: auth, rendering, buttons, splitting
    main.py          entry point
  tests/  one test file per module above
```

---

### Task 1: Skeleton and config

**Files:**
- Create: `.gitignore` (`.venv/`, `.env`, `logs/`, `__pycache__/`, `.pytest_cache/`), `.env.example` (all keys from spec §5.5, empty secrets), `requirements.txt`, `requirements-dev.txt`, `pytest.ini` (`asyncio_mode = auto`, `testpaths = tests`), `app/__init__.py`, `app/config.py`
- Test: `tests/test_config.py`

**Interfaces:**
- Produces: `@dataclass(frozen=True) Settings(telegram_token: str, owner_id: int, deepseek_key: str, deepseek_model: str, deepseek_base_url: str, local_model: str, local_base_url: str, default_backend: Literal["local","api"], allowed_folders: tuple[Path, ...], max_context_turns: int, log_dir: Path)`; `load_settings(env: Mapping[str, str]) -> Settings`; `class ConfigError(Exception)`.

- [ ] **Step 1: Create venv and install**

Run: `py -3.12 -m venv .venv` then `.venv\Scripts\python -m pip install -r requirements.txt -r requirements-dev.txt`
`requirements.txt`: `python-telegram-bot>=22,<23`, `openai>=1.59`, `python-dotenv>=1.0`, `mss>=9`, `psutil>=6`, `pycaw>=20240316`, `comtypes>=1.4`. `requirements-dev.txt`: `pytest>=8`, `pytest-asyncio>=0.24`.
Expected: installs without errors.

- [ ] **Step 2: Write failing tests**

```python
def test_missing_owner_id_raises():
    with pytest.raises(ConfigError, match="OWNER_TELEGRAM_ID"):
        load_settings({"TELEGRAM_BOT_TOKEN": "t"})

def test_defaults():
    s = load_settings({"TELEGRAM_BOT_TOKEN": "t", "OWNER_TELEGRAM_ID": "42", "USERPROFILE": r"C:\Users\x"})
    assert s.owner_id == 42
    assert s.deepseek_model == "deepseek-v4-flash"
    assert s.local_model == "qwen3.5:4b"
    assert s.local_base_url == "http://localhost:11434/v1"
    assert s.default_backend == "local"
    assert s.max_context_turns == 8
    assert s.allowed_folders == (Path(r"C:\Users\x\Desktop"), Path(r"C:\Users\x\Documents"), Path(r"C:\Users\x\Downloads"))

def test_bad_backend_raises():
    with pytest.raises(ConfigError, match="DEFAULT_BACKEND"):
        load_settings({"TELEGRAM_BOT_TOKEN": "t", "OWNER_TELEGRAM_ID": "1", "DEFAULT_BACKEND": "cloud"})
```

- [ ] **Step 3: Run** `.venv\Scripts\python -m pytest tests/test_config.py -v` — Expected: FAIL (import error).
- [ ] **Step 4: Implement `load_settings` in `app/config.py`.** Expand `%VAR%` in `ALLOWED_FOLDERS` from the given `env` mapping (not `os.environ`) so tests are deterministic; non-integer owner id is a `ConfigError`.
- [ ] **Step 5: Run tests** — Expected: PASS.
- [ ] **Step 6: Commit** `git add -A && git commit -m "feat: project skeleton and settings"`

---

### Task 2: Messages and quick-command parser

**Files:**
- Create: `app/messages.py`, `app/commands.py`
- Test: `tests/test_commands.py`

**Interfaces:**
- Produces (`messages.py`): `Incoming(channel: str, sender_id: int, text: str)`; `Outgoing` union of `Text(body: str)`, `Photo(data: bytes, caption: str = "")`, `File(path: Path, caption: str = "")`, `Confirm(request_id: str, summary: str)`.
- Produces (`commands.py`): `QuickCommand(action: str, args: dict)`; `parse_quick(text: str) -> QuickCommand | None`. Action names are exactly the registry names from Task 4/5: `open_app`, `close_app`, `screenshot`, `system_status`, `lock`, `sleep`, `restart`, `shutdown`, `cancel_shutdown`, `set_volume`, `mute`, `media`, plus `help`.

- [ ] **Step 1: Write failing tests**

```python
@pytest.mark.parametrize("text,expected", [
    ("open claude", QuickCommand("open_app", {"name": "claude"})),
    ("Open  VS Code ", QuickCommand("open_app", {"name": "vs code"})),
    ("close chrome", QuickCommand("close_app", {"name": "chrome"})),
    ("screenshot", QuickCommand("screenshot", {})),
    ("ss", QuickCommand("screenshot", {})),
    ("status", QuickCommand("system_status", {})),
    ("lock", QuickCommand("lock", {})),
    ("shutdown", QuickCommand("shutdown", {})),
    ("cancel", QuickCommand("cancel_shutdown", {})),
    ("volume 40", QuickCommand("set_volume", {"level": 40})),
    ("mute", QuickCommand("mute", {})),
    ("pause", QuickCommand("media", {"key": "play_pause"})),
    ("next", QuickCommand("media", {"key": "next"})),
    ("help", QuickCommand("help", {})),
])
def test_parses(text, expected):
    assert parse_quick(text) == expected

@pytest.mark.parametrize("text", ["volume 140", "open", "can you open claude for me and then check mail", "what is a lock-in amplifier?"])
def test_not_quick(text):
    assert parse_quick(text) is None
```

- [ ] **Step 2: Run** `pytest tests/test_commands.py -v` — Expected: FAIL.
- [ ] **Step 3: Implement.** Whole-message, case-insensitive anchored regexes; collapse whitespace; `play` and `pause` both map to `play_pause`; `prev`/`previous` → `prev`. Long sentences must fall through to the AI (the `open` pattern accepts at most 4 words after "open").
- [ ] **Step 4: Run tests** — Expected: PASS.
- [ ] **Step 5: Commit** `git add app tests && git commit -m "feat: message types and quick-command parser"`.

---

### Task 3: App catalog

**Files:**
- Create: `app/apps.py`, `apps.toml`
- Test: `tests/test_apps.py`

**Interfaces:**
- Produces: `AppEntry(name: str, app_id: str)`; `MatchResult(entry: AppEntry | None, suggestions: list[str])`; `class AppCatalog(entries: list[AppEntry], aliases: dict[str, str], process_names: dict[str, list[str]])` with `match(query: str) -> MatchResult`, `launch(entry: AppEntry, runner: Callable[[list[str]], None]) -> None`, `processes_for(entry: AppEntry) -> list[str]`; `load_start_apps() -> list[AppEntry]` (runs `powershell -NoProfile -Command "Get-StartApps | ConvertTo-Json"`); `load_aliases(path: Path) -> tuple[dict[str,str], dict[str,list[str]]]`.
- `apps.toml` format: `[aliases]` `"vs code" = "Visual Studio Code"`, `"claude" = "Claude"`; `[processes]` `"Visual Studio Code" = ["Code.exe"]`, `"Google Chrome" = ["chrome.exe"]`, `"Claude" = ["claude.exe"]`, `"WhatsApp" = ["WhatsApp.exe"]`.

- [ ] **Step 1: Write failing tests** (catalog built from fixed entries, never from the real machine)

```python
ENTRIES = [AppEntry("Claude", "Claude_pzs8sxrjxfjjc!Claude"), AppEntry("Visual Studio Code", "Microsoft.VisualStudioCode"),
           AppEntry("STK Codesamples 11 x64", "{X}\\STK"), AppEntry("Google Chrome", "Chrome"), AppEntry("WhatsApp", "5319275A.WhatsAppDesktop_cv1g1gvanyjgm!App")]

def test_exact_name():            assert cat().match("claude").entry.name == "Claude"
def test_alias():                 assert cat(aliases={"vs code": "Visual Studio Code"}).match("vs code").entry.name == "Visual Studio Code"
def test_ambiguous_gives_suggestions():
    r = cat().match("code")
    assert r.entry is None and "Visual Studio Code" in r.suggestions and len(r.suggestions) <= 3
def test_no_match():              assert cat().match("photoshop").entry is None
def test_launch_uses_apps_folder():
    calls = []; cat().launch(ENTRIES[0], calls.append)
    assert calls == [["explorer.exe", r"shell:AppsFolder\Claude_pzs8sxrjxfjjc!Claude"]]
```

- [ ] **Step 2: Run** — Expected: FAIL.
- [ ] **Step 3: Implement.** Order: alias → exact (case-insensitive) → `difflib.SequenceMatcher` ratio plus a bonus when the query is a whole word of the name. Accept the best when score ≥ 0.75 and ≥ 0.15 above the runner-up; else return top-3 suggestions with score ≥ 0.3. `load_start_apps` is not unit-tested (manual check in Task 9).
- [ ] **Step 4: Run tests** — Expected: PASS.
- [ ] **Step 5: Commit** `feat: app catalog with fuzzy matching`.

---

### Task 4: Action registry, safe actions, allowed folders

**Files:**
- Create: `app/actions.py`, `app/system.py`, `app/paths.py`
- Test: `tests/test_actions.py`, `tests/test_paths.py`

**Interfaces:**
- Consumes: `AppCatalog` (Task 3), `Outgoing` types (Task 2), `Settings.allowed_folders`.
- Produces (`paths.py`): `resolve_allowed(raw: str, allowed: tuple[Path, ...]) -> Path` raising `PathNotAllowed`.
- Produces (`system.py`): `class System(Protocol)` with `screenshot() -> bytes`, `status() -> str`, `lock() -> None`, `set_volume(level: int) -> None`, `mute() -> None`, `media(key: str) -> None`, `sleep() -> None`, `restart(delay_s: int) -> None`, `shutdown(delay_s: int) -> None`, `cancel_shutdown() -> None`, `close_processes(names: list[str]) -> int`, `run(argv: list[str]) -> None`; `WindowsSystem` implements it.
- Produces (`actions.py`): `ActionSpec(name: str, tier: Literal["safe","confirm"], description: str, parameters: dict, run: Callable[[dict], Awaitable[list[Outgoing]]], summarize: Callable[[dict], str])`; `ActionRegistry` with `get(name) -> ActionSpec | None`, `tool_schemas() -> list[dict]` (OpenAI `tools` format), `names() -> list[str]`; `build_registry(settings, catalog, system, scripts: dict[str, list[str]]) -> ActionRegistry`. This task registers the safe actions: `open_app`, `screenshot`, `system_status`, `lock`, `set_volume`, `mute`, `media`, `list_files`.

- [ ] **Step 1: Write failing tests** with a `FakeSystem` recording calls.

```python
def test_path_inside_allowed(tmp_path):
    (tmp_path / "a.txt").write_text("x")
    assert resolve_allowed(str(tmp_path / "a.txt"), (tmp_path,)) == (tmp_path / "a.txt").resolve()

@pytest.mark.parametrize("raw", [r"..\..\Windows\win.ini", r"C:\Windows\win.ini", r"D:\secret.txt"])
def test_path_escape_refused(tmp_path, raw):
    with pytest.raises(PathNotAllowed):
        resolve_allowed(str(tmp_path / raw) if raw.startswith("..") else raw, (tmp_path,))

async def test_open_app_launches(reg, fake_system):
    out = await reg.get("open_app").run({"name": "claude"})
    assert fake_system.calls == [("run", ["explorer.exe", r"shell:AppsFolder\Claude_pzs8sxrjxfjjc!Claude"])]
    assert out == [Text("Opening Claude.")]

async def test_open_app_unknown_suggests(reg):
    out = await reg.get("open_app").run({"name": "code"})
    assert "Did you mean" in out[0].body

async def test_screenshot_returns_photo(reg):  assert isinstance((await reg.get("screenshot").run({}))[0], Photo)
async def test_volume_range(reg):
    assert "0 and 100" in (await reg.get("set_volume").run({"level": 150}))[0].body
def test_safe_tiers(reg):
    assert all(reg.get(n).tier == "safe" for n in ["open_app","screenshot","system_status","lock","set_volume","mute","media","list_files"])
def test_tool_schemas_shape(reg):
    s = reg.tool_schemas(); assert all(t["type"] == "function" and "parameters" in t["function"] for t in s)
```

- [ ] **Step 2: Run** — Expected: FAIL.
- [ ] **Step 3: Implement.** `resolve_allowed`: `Path(raw).expanduser().resolve()` then require `is_relative_to` one resolved allowed root. `WindowsSystem`: `mss` (all monitors → PNG bytes), `psutil` + `nvidia-smi --query-gpu=name,utilization.gpu,memory.used,memory.total --format=csv,noheader` (omit GPU line if it fails), `ctypes.windll.user32.LockWorkStation`, pycaw `IAudioEndpointVolume.SetMasterVolumeLevelScalar(level/100)`, media keys via `keybd_event` with `VK_MEDIA_PLAY_PAUSE=0xB3`, `VK_MEDIA_NEXT_TRACK=0xB0`, `VK_MEDIA_PREV_TRACK=0xB1`. `list_files` returns at most 50 names, folders first. When `LogonUI.exe` is running (laptop locked), the screenshot caption is `"Laptop is locked — this is the lock screen."`. Run blocking calls with `asyncio.to_thread`.
- [ ] **Step 4: Run tests** — Expected: PASS.
- [ ] **Step 5: Manual check** — `.venv\Scripts\python -c "from app.system import WindowsSystem; print(WindowsSystem().status())"` prints battery/CPU/RAM/disk/GPU lines.
- [ ] **Step 6: Commit** `feat: action registry and safe laptop actions`.

---

### Task 5: Confirm-tier actions, approvals, action log

**Files:**
- Create: `app/approvals.py`, `app/actionlog.py`, `scripts.toml` (empty `[scripts]` table with a commented example)
- Modify: `app/actions.py` (register confirm actions)
- Test: `tests/test_approvals.py`, `tests/test_confirm_actions.py`

**Interfaces:**
- Consumes: `ActionRegistry`, `System`, `resolve_allowed`.
- Produces (`approvals.py`): `Pending(request_id: str, action: str, args: dict, owner_id: int, created: float)`; `class PendingStore(ttl_s: float = 120, clock: Callable[[], float] = time.monotonic)` with `propose(action: str, args: dict, owner_id: int) -> str` and `take(request_id: str, user_id: int) -> Pending | None` (removes on success; `None` when unknown, expired or wrong user).
- Produces (`actionlog.py`): `class ActionLog(path: Path)` with `record(action: str, args: dict, tier: str, confirmed: bool, result: str) -> None` (one JSON line, ISO timestamp).
- Registers confirm actions: `close_app(name)`, `send_file(path)`, `sleep()`, `restart()`, `shutdown()`, `run_script(name)`. `cancel_shutdown()` is safe. Each has `summarize(args)` e.g. `"Shut down the laptop in 30 s"`, `"Send C:\Users\…\report.pdf (1.2 MB)"`.

- [ ] **Step 1: Write failing tests**

```python
def test_take_once():
    s = PendingStore(); rid = s.propose("shutdown", {}, 42)
    assert s.take(rid, 42).action == "shutdown"
    assert s.take(rid, 42) is None            # Review Focus 4: second tap

def test_expired():
    t = [0.0]; s = PendingStore(ttl_s=120, clock=lambda: t[0]); rid = s.propose("sleep", {}, 42)
    t[0] = 121; assert s.take(rid, 42) is None

def test_wrong_user():
    s = PendingStore(); rid = s.propose("sleep", {}, 42); assert s.take(rid, 7) is None

def test_confirm_tiers(reg):
    assert all(reg.get(n).tier == "confirm" for n in ["close_app","send_file","sleep","restart","shutdown","run_script"])
    assert reg.get("cancel_shutdown").tier == "safe"

async def test_shutdown_has_delay(reg, fake_system):
    await reg.get("shutdown").run({}); assert fake_system.calls == [("shutdown", 30)]

async def test_send_file_too_big(reg, tmp_allowed):
    big = tmp_allowed / "big.bin"; big.write_bytes(b"\0" * (50 * 1024 * 1024 + 1))
    assert "50 MB" in (await reg.get("send_file").run({"path": str(big)}))[0].body

async def test_run_script_unknown(reg):
    assert "isn't in scripts.toml" in (await reg.get("run_script").run({"name": "rm-all"}))[0].body

def test_log_line(tmp_path):
    ActionLog(tmp_path / "a.jsonl").record("lock", {}, "safe", False, "ok")
    row = json.loads((tmp_path / "a.jsonl").read_text().splitlines()[0])
    assert row["action"] == "lock" and row["confirmed"] is False and "time" in row
```

- [ ] **Step 2: Run** — Expected: FAIL.
- [ ] **Step 3: Implement.** Request ids from `secrets.token_urlsafe(8)`. Shutdown/restart: `shutdown /s /t 30` / `shutdown /r /t 30`; cancel: `shutdown /a`; sleep: `rundll32.exe powrprof.dll,SetSuspendState 0,1,0`. `close_app` closes graceful first (`psutil` `terminate`), replies with how many processes closed. `run_script` runs the argv list from `scripts.toml` exactly, never with chat-supplied arguments.
- [ ] **Step 4: Run tests** — Expected: PASS.
- [ ] **Step 5: Commit** `feat: confirmations, risky actions and action log`.

---

### Task 6: LLM client with two backends

**Files:**
- Create: `app/llm.py` (start from a copy of `..\team-telegram-bot\llm.py`)
- Test: `tests/test_llm.py`

**Interfaces:**
- Keeps from the original: `ToolCall`, `LLMResult`, `assistant_message()`, `_parse_tool_calls()`, retry/backoff, error classes `LLMError`, `NotConfigured`, `InsufficientBalance`, `ModelBusy`, `ModelTimeout`.
- Produces: `Backend(name: Literal["local","api"], label: str, base_url: str, api_key: str, model: str, timeout_s: float, extra_body: dict)`; `backends_from(settings) -> dict[str, Backend]` (labels `"local"` / `"DeepSeek"`; api backend `extra_body={"thinking": {"type": "disabled"}}`; local timeout 60 s, api 90 s); `async complete(backend: Backend, messages: list[dict], *, tools: list[dict] | None = None, max_tokens: int = 900, temperature: float = 0.3, client: AsyncOpenAI | None = None) -> LLMResult`. One cached `AsyncOpenAI` per backend name. Errors carry `backend.label` in `user_message` (e.g. `"⚠️ DeepSeek is busy…"`, `"⚠️ local model isn't running — is Ollama started?"` on connection error for local).

- [ ] **Step 1: Write failing tests** using a fake client object whose `chat.completions.create` records kwargs and returns canned responses.

```python
def test_api_backend_disables_thinking(settings):
    assert backends_from(settings)["api"].extra_body == {"thinking": {"type": "disabled"}}
    assert backends_from(settings)["api"].model == "deepseek-v4-flash"

async def test_sends_extra_body_and_tools(fake_client, api_backend):
    await complete(api_backend, [{"role": "user", "content": "hi"}], tools=[TOOL], client=fake_client)
    kw = fake_client.last_kwargs
    assert kw["extra_body"] == {"thinking": {"type": "disabled"}} and kw["tools"] == [TOOL] and kw["tool_choice"] == "auto"

async def test_parses_tool_call(fake_client_tool_call, local_backend):
    r = await complete(local_backend, MSGS, tools=[TOOL], client=fake_client_tool_call)
    assert r.tool_calls[0].name == "open_app" and r.tool_calls[0].arguments == {"name": "claude"}

async def test_local_connection_error_message(fake_client_conn_error, local_backend):
    with pytest.raises(ModelBusy) as e: await complete(local_backend, MSGS, client=fake_client_conn_error)
    assert "Ollama" in e.value.user_message
```

- [ ] **Step 2: Run** — Expected: FAIL.
- [ ] **Step 3: Implement** by generalising the copied file; drop `import config` globals in favour of the `Backend` argument.
- [ ] **Step 4: Run tests** — Expected: PASS.
- [ ] **Step 5: Live check (needs `.env` with the DeepSeek key, Ollama running)** — `.venv\Scripts\python -m app.llm "say hi"` (add a small `__main__` block that calls both backends) prints one reply from each. If DeepSeek returns no tool calls with thinking disabled, follow spec §8 and note the change in the commit message.
- [ ] **Step 6: Commit** `feat: LLM client for Ollama and DeepSeek`.

---

### Task 7: AI tool loop with fallback and memory

**Files:**
- Create: `app/ai.py`
- Test: `tests/test_ai.py`

**Interfaces:**
- Consumes: `complete`, `Backend`, `LLMError`, `ActionRegistry`, `PendingStore`, `ActionLog`.
- Produces: `class Conversation(max_turns: int)` with `messages() -> list[dict]`, `add(role: str, content: str) -> None`, `clear() -> None`; `async run_ai(text: str, *, backend: str, backends: dict[str, Backend], registry: ActionRegistry, pending: PendingStore, log: ActionLog, convo: Conversation, owner_id: int, complete_fn=complete) -> list[Outgoing]`; `SYSTEM_PROMPT: str` (assistant on the owner's laptop; use tools only for laptop actions; never claim an action ran unless a tool result says so; short replies).

- [ ] **Step 1: Write failing tests** with a scripted `complete_fn` returning a queue of `LLMResult`s.

```python
async def test_plain_answer_gets_footer(deps):
    out = await run_ai("what is 2+2", backend="local", **deps(script=[result("4")]))
    assert out == [Text("4\n\n· local")]

async def test_safe_tool_runs_then_answers(deps, fake_system):
    out = await run_ai("open claude please", backend="local", **deps(script=[tool("open_app", {"name": "claude"}), result("Done.")]))
    assert ("run", ["explorer.exe", r"shell:AppsFolder\Claude_pzs8sxrjxfjjc!Claude"]) in fake_system.calls
    assert out[-1] == Text("Done.\n\n· local")

async def test_confirm_tool_only_proposes(deps, fake_system):
    out = await run_ai("shut it down", backend="local", **deps(script=[tool("shutdown", {})]))
    assert fake_system.calls == [] and isinstance(out[0], Confirm) and "Shut down" in out[0].summary

async def test_round_limit(deps):
    d = deps(script=[tool("system_status", {})] * 3 + [result("ok")])
    await run_ai("status loop", backend="local", **d)
    assert d["complete_fn"].calls[-1]["tools"] is None      # 4th call has no tools

async def test_local_failure_falls_back(deps):
    out = await run_ai("hi", backend="local", **deps(script=[ModelBusy("x"), result("hello")]))
    assert out[-1].body.endswith("(via DeepSeek — local model unavailable)\n\n· DeepSeek")

async def test_unknown_tool_is_reported_to_model(deps):
    d = deps(script=[tool("format_disk", {}), result("I can't do that.")])
    await run_ai("format my disk", backend="local", **d)
    assert "unknown action" in d["complete_fn"].calls[1]["messages"][-1]["content"]

def test_conversation_trims():
    c = Conversation(max_turns=2)
    for i in range(5): c.add("user", f"u{i}"); c.add("assistant", f"a{i}")
    assert [m["content"] for m in c.messages()] == ["u3", "a3", "u4", "a4"]
```

- [ ] **Step 2: Run** — Expected: FAIL.
- [ ] **Step 3: Implement.** Safe tool output that is a `Photo`/`File` is passed straight to the returned list and the model gets the text result `"sent a screenshot"` etc. A confirm-tier call stops the loop, stores a `Pending`, and returns its `Confirm`. Only user text and the final assistant text go into `Conversation` (no tool messages). Fallback happens only from `local` to `api`, once; an api failure returns `Text(err.user_message)`.
- [ ] **Step 4: Run tests** — Expected: PASS.
- [ ] **Step 5: Commit** `feat: AI tool loop with fallback`.

---

### Task 7b: Local model lifecycle (added mid-build, spec §7a)

**Files:**
- Create: `app/local_model.py`
- Modify: `app/llm.py` (local backend also sends `keep_alive: "10m"` in `extra_body`)
- Test: `tests/test_local_model.py`

**Interfaces:**
- Produces: `class LocalModel(base_url: str = "http://localhost:11434", model: str, ollama_exe: str = "ollama", http: httpx.AsyncClient | None = None, start_server: Callable[[list[str]], None] | None = None, keep_alive: str = "10m")` with `async is_up() -> bool` (GET `/api/version`), `async ensure_up(timeout_s: float = 20) -> bool` (start `ollama serve` once if down, poll every 0.5 s), `async load() -> float` (POST `/api/generate` `{"model", "keep_alive": "10m"}` with no prompt; returns seconds; raises `LocalModelError` with a user message on failure), `async unload() -> None` (POST `/api/generate` `{"model", "keep_alive": 0}`; ignores connection errors), `async is_loaded() -> bool` (GET `/api/ps`).

- [ ] **Step 1: Failing tests** with `httpx.MockTransport`: `load` posts keep_alive `"10m"`; `unload` posts keep_alive `0`; `unload` when Ollama is down raises nothing; `ensure_up` when down calls `start_server` with `[ollama_exe, "serve"]` exactly once and returns True after the mock starts answering; `ensure_up` returns False if it never answers (timeout 1 s); `is_loaded` true only when `/api/ps` lists the model; local backend `extra_body == {"reasoning_effort": "none", "keep_alive": "10m"}`.
- [ ] **Step 2: Run** — Expected: FAIL.
- [ ] **Step 3: Implement.** `start_server` default: `subprocess.Popen` hidden and detached.
- [ ] **Step 4: Run** — Expected: PASS; live: `python -c` load then `/api/ps` lists the model, unload then it doesn't.
- [ ] **Step 5: Commit** `feat: load and unload the local model on demand`.

---

### Task 8: Core

**Files:**
- Create: `app/core.py`
- Test: `tests/test_core.py`

**Interfaces:**
- Consumes: everything above.
- Produces: `class Core(settings, registry, pending, log, backends, run_ai_fn=run_ai)` with `async handle(msg: Incoming) -> list[Outgoing]` and `async confirm(request_id: str, user_id: int, approve: bool) -> list[Outgoing]`; attribute `backend: str` (starts at `settings.default_backend`).
- Spec §7a additions: `Core` also takes `local_model: LocalModel`; `Outgoing` gains `Choice(body: str, options: list[tuple[str, str]])` (label, value) rendered as buttons; `async set_backend(name) -> list[Outgoing]` — local: `ensure_up` + `load`, reply `"🖥 Local model loaded (3.2 s). It unloads after 10 idle minutes."`, on failure stay on API and say why; api: `unload`, reply `"☁️ Using DeepSeek. Local model unloaded."`; `backend_choice() -> Choice` with options `("🖥 Local", "backend:local")`, `("☁️ API", "backend:api")`. `/start` returns HELP_TEXT plus `backend_choice()`; `/mode local|api` calls `set_backend`.
- Slash commands handled in `handle`: `/start` and `help` → `HELP_TEXT`; `/new` → clears conversation, `Text("Fresh start.")`; `/mode local|api` → switches, `Text("Default is now local.")`; `/mode` alone shows current; `/ask <text>` → `run_ai` with backend `api` for that message only.

- [ ] **Step 1: Write failing tests**

```python
async def test_quick_command_skips_ai(core, ai_spy):
    out = await core.handle(Incoming("telegram", 42, "lock"))
    assert ai_spy.calls == [] and fake_system.calls == [("lock",)]

async def test_quick_confirm_tier_proposes(core):
    out = await core.handle(Incoming("telegram", 42, "shutdown")); assert isinstance(out[0], Confirm)

async def test_ask_uses_api(core, ai_spy):
    await core.handle(Incoming("telegram", 42, "/ask why is the sky blue"))
    assert ai_spy.calls[0]["backend"] == "api" and ai_spy.calls[0]["text"] == "why is the sky blue" and core.backend == "local"

async def test_mode_switch(core):
    assert (await core.handle(Incoming("telegram", 42, "/mode api")))[0] == Text("Default is now DeepSeek.")
    assert core.backend == "api"

async def test_confirm_runs_once_and_logs(core, log_path):
    rid = (await core.handle(Incoming("telegram", 42, "sleep")))[0].request_id
    await core.confirm(rid, 42, approve=True)
    assert (await core.confirm(rid, 42, approve=True)) == [Text("That request already ran or expired.")]
    assert json.loads(log_path.read_text().splitlines()[-1])["confirmed"] is True

async def test_cancel_does_not_run(core):
    rid = (await core.handle(Incoming("telegram", 42, "sleep")))[0].request_id
    assert (await core.confirm(rid, 42, approve=False)) == [Text("Cancelled.")] and fake_system.calls == []
```

- [ ] **Step 2: Run** — Expected: FAIL.
- [ ] **Step 3: Implement.** Every executed action (quick, AI, confirmed) goes through one private `_execute(spec, args, confirmed)` that runs it and writes the `ActionLog` line, catching exceptions into `Text("⚠️ <action> failed: <short reason>")`. `help` quick command returns `HELP_TEXT` listing quick commands, `/ask`, `/mode`, `/new`.
- [ ] **Step 4: Run tests** — Expected: PASS.
- [ ] **Step 5: Commit** `feat: core message handling`.

---

### Task 9: Telegram adapter and entry point

**Files:**
- Create: `app/telegram_bot.py`, `app/main.py`
- Test: `tests/test_telegram_bot.py`

**Interfaces:**
- Consumes: `Core`, `Settings`, `Outgoing` types.
- Produces: `is_owner(update, owner_id: int) -> bool` (private chat and `effective_user.id == owner_id`); `split_text(body: str, limit: int = 4096) -> list[str]` (prefers splitting at newlines); `confirm_keyboard(request_id: str) -> InlineKeyboardMarkup` with callback data `ok:<id>` / `no:<id>`; `build_application(settings, core) -> Application`; `main()` in `app/main.py` (load `.env` via python-dotenv, `load_settings(os.environ)`, logging to rotating `logs/deskhand.log` 1 MB × 3, build catalog/registry/core, send `"🟢 Laptop online"` to owner in `post_init`, `run_polling(allowed_updates=["message","callback_query"])`).

- [ ] **Step 1: Write failing tests** (pure helpers plus handlers called with stub `Update`/`Context` objects)

```python
def test_split_long():                       # Review Focus 2
    parts = split_text("line\n" * 2000)
    assert all(len(p) <= 4096 for p in parts) and "".join(parts).replace("\n", "") == "line" * 2000
def test_split_short():                      assert split_text("hi") == ["hi"]
def test_owner_only():
    assert is_owner(stub_update(user=42, chat_type="private"), 42)
    assert not is_owner(stub_update(user=7, chat_type="private"), 42)
    assert not is_owner(stub_update(user=42, chat_type="group"), 42)
def test_keyboard_callback_data():
    kb = confirm_keyboard("abc"); assert [b.callback_data for b in kb.inline_keyboard[0]] == ["ok:abc", "no:abc"]
async def test_non_text_message_reply(handlers):          # Review Focus 1
    upd = stub_update(user=42, chat_type="private", text=None, photo=True)
    await handlers.on_message(upd, ctx); assert upd.message.replies == ["I only understand text for now."]
async def test_stranger_ignored(handlers, core_spy):
    upd = stub_update(user=7, chat_type="private", text="open claude")
    await handlers.on_message(upd, ctx); assert core_spy.calls == [] and upd.message.replies == []
```

- [ ] **Step 2: Run** — Expected: FAIL.
- [ ] **Step 3: Implement.** Render `Text` → `reply_text` per split part (plain text, no Markdown parse mode, so model output can't break formatting); `Photo` → `reply_photo`; `File` → `reply_document`; `Confirm` → summary text with `confirm_keyboard`. Show `ChatAction.TYPING` while the core works. On callback: answer the query, call `core.confirm`, then edit the button message to append "✅ Approved" or "✖️ Cancelled" and remove the keyboard. Strangers: log once per user id per hour.
- [ ] **Step 4: Run tests** — Expected: PASS (full suite `pytest -v` also PASS).
- [ ] **Step 5: Live smoke test** (owner fills `.env` with the new bot token, owner id and DeepSeek key first). Run `.venv\Scripts\python -m app.main`. From the phone, check in order: receives "🟢 Laptop online"; `help`; `open claude` opens Claude; `screenshot` returns an image; `status`; `volume 30`; `what's the capital of Japan` answers with `· local`; `/ask same question` answers with `· DeepSeek`; `shutdown` shows buttons, tap ✖️ → "Cancelled"; from a second Telegram account the bot stays silent. Stop Ollama and send a question → fallback note appears.
- [ ] **Step 6: Commit** `feat: Telegram adapter and entry point`.

---

### Task 10: Always on and README

**Files:**
- Create: `start.bat`, `install_autostart.ps1`, `README.md`

**Interfaces:**
- Consumes: `app.main`.

- [ ] **Step 1: `start.bat`** — `cd /d "%~dp0"` then `.venv\Scripts\pythonw.exe -m app.main` (no console window).
- [ ] **Step 2: `install_autostart.ps1`** — registers a Task Scheduler task named `Deskhand` for the current user: trigger `AtLogOn`, action `start.bat`, restart on failure 3 times every 1 minute, no time limit; `-Uninstall` switch removes it.
- [ ] **Step 3: Verify** — run `powershell -ExecutionPolicy Bypass -File install_autostart.ps1`, then `Start-ScheduledTask Deskhand`; Expected: "🟢 Laptop online" arrives on the phone, and `Get-ScheduledTask Deskhand` shows state `Running`.
- [ ] **Step 4: README** — what it does, setup (BotFather token, how to find your user ID via @userinfobot, `.env`, Ollama model), quick-command list, `/ask` `/mode` `/new`, confirmation tiers, `apps.toml` / `scripts.toml`, the "laptop asleep = no replies" limitation, log locations.
- [ ] **Step 5: Commit** `docs: autostart and README`.
