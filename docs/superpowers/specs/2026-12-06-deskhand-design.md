# Deskhand — design

Personal assistant that runs on the laptop and is controlled from Telegram (now)
and WhatsApp (later). Date: 2026-12-06. Status: draft, awaiting approval.

## 1. Intent

The owner wants to control their Windows laptop from their phone by chatting:
"open Claude" opens Claude on the laptop, "screenshot" sends back the screen,
and ordinary questions get answered by an AI. It is a private, single-user
assistant: one owner, one laptop.

Telegram comes first because its bot API is official (no ban risk) and the
owner already runs Python Telegram bots. WhatsApp follows as a second channel
into the same core.

## 2. Goals, non-goals, anti-goals

**Goals (v1, Telegram)**
- Only the owner's Telegram user ID can use it. Everyone else is ignored.
- Plain commands run instantly without any AI call: open app, screenshot,
  status, lock, volume, media keys, help.
- Free-form messages go to an AI that can call the same laptop actions as tools.
- Two AI backends behind one client:
  - **Local**: Ollama on the RTX 5060 (default, free, private).
  - **API**: DeepSeek, reusing the existing client from `team-telegram-bot`.
- Risky actions (close app, sleep, restart, shutdown, send file, run script)
  need a ✅ tap before they run.
- Starts with Windows and tells the owner "laptop online".
- The core does not depend on Telegram, so WhatsApp plugs in later without
  rewriting it.

**Non-goals (v1)**
- WhatsApp (phase 2, separate design pass).
- Handing tasks to Claude Code (`claude -p`). Possible later; not in v1.
- Voice messages, image understanding, reading the screen.
- Multiple users, groups, a web dashboard.
- Keeping the laptop awake. If it sleeps or is off, nothing answers; that is
  documented, not solved.

**Anti-goals (a failure even if it "works")**
- A raw shell reachable from chat. The AI can only call listed actions.
- Any action triggered by someone other than the owner.
- Destructive actions (delete files, install software, change system settings)
  being possible at all in v1.
- Secrets (bot token, API key) in code, logs or replies.

## 3. Constraints and facts found

- Laptop: Intel Core Ultra 7 255HX, 16 GB RAM, RTX 5060 Laptop 8 GB, Intel NPU.
  The NPU is not used: Ollama has no official NPU support, and the GPU is faster.
- Ollama is installed with `qwen3.5:4b`. Ollama exposes an OpenAI-compatible
  API at `http://localhost:11434/v1`, so the same `AsyncOpenAI` client serves
  both backends with a different `base_url`.
- Python 3.14 (default) and 3.12 are installed.
- Telegram long polling is outbound-only: no ports, tunnels or public URL.
- Store apps (Claude, WhatsApp, Notepad) launch via
  `explorer.exe shell:AppsFolder\<AppID>`; `Get-StartApps` lists name → AppID
  for every launchable app (e.g. `Claude` → `Claude_pzs8sxrjxfjjc!Claude`).
- **DeepSeek model names changed.** `team-telegram-bot/.env` uses
  `deepseek-chat`, but `deepseek-telegram-bot`'s README records that
  `deepseek-chat` / `deepseek-reasoner` were retired on 2026-07-24; the live
  models are `deepseek-v4-flash` and `deepseek-v4-pro`. In V4, thinking is on by
  default and must be disabled with `extra_body={"thinking": {"type": "disabled"}}`,
  and sampling parameters are ignored while thinking. Deskhand uses
  `deepseek-v4-flash` with thinking disabled.

## 4. Approaches considered

| | Approach | Trade-off |
|---|---|---|
| **A (chosen)** | Python core + Telegram via `python-telegram-bot`; later a small Node bridge runs Baileys for WhatsApp | Reuses the owner's DeepSeek client and approval pattern; Python is the easiest way to drive Windows. Two processes once WhatsApp arrives. |
| B | All TypeScript (grammY + Baileys) | One process, but nothing reused and Windows control is clumsier. |
| C | Python only, WhatsApp via `neonize` | One language, but neonize is far less maintained than Baileys. |

The owner picked A and asked for the same DeepSeek client.

## 5. Design

### 5.1 Shape

```
Telegram ──► channels/telegram.py ──┐
(WhatsApp later: Node bridge ──► channels/http_bridge.py, 127.0.0.1 only)
                                    ▼
                              core.handle(Incoming) -> list[Outgoing]
                                    │
                 ┌──────────────────┼────────────────────┐
                 ▼                  ▼                    ▼
           quick commands      AI router            approvals
           (regex, no AI)   local │ api (llm.py)   (pending actions,
                 │                ▼                 ✅ / ✖️, expiry)
                 └────────► actions/ (the only code that touches Windows)
```

- `Incoming`: channel, sender id, text.
- `Outgoing`: text, photo (bytes), file (path), or a confirmation request
  (action + summary + id). The channel adapter decides how to render each.
  Telegram renders confirmations as inline ✅ Run / ✖️ Cancel buttons.

### 5.2 Message flow

1. Adapter checks sender == `OWNER_TELEGRAM_ID` and chat is private. Otherwise
   drop silently and log the attempt (id, username, first 50 chars).
2. Quick-command parser tries first (case-insensitive, no AI):
   `open <app>`, `close <app>`, `screenshot` / `ss`, `status`, `lock`, `sleep`,
   `restart`, `shutdown`, `volume <0-100>`, `mute`, `play` / `pause` / `next` /
   `prev`, `help`.
3. Anything else goes to the AI:
   - `/ask <text>` → API backend (DeepSeek) for this message.
   - `/mode local|api` sets the default backend (default: `local`).
   - If the local backend fails (Ollama not running, timeout), fall back to API
     and mark the reply "(via DeepSeek — local model unavailable)".
4. The AI sees the action list as tools. Safe tools run immediately; confirm
   tools return a confirmation request instead of running. Tool results go back
   to the model for at most 3 rounds, then it must answer.
5. Every reply from the AI carries a small footer naming the backend
   (`· local` / `· DeepSeek`). Footer can be turned off later; on by default.

### 5.3 Actions (v1)

| Action | Tier | Notes |
|---|---|---|
| `open_app(name)` | safe | Fuzzy-match against cached `Get-StartApps` (+ aliases in `apps.toml`); launch via `shell:AppsFolder`. If no good match, reply with the top 3 guesses. |
| `screenshot()` | safe | `mss`, all monitors, sent as a photo. |
| `system_status()` | safe | Battery %/plugged, CPU %, RAM, disk free, GPU via `nvidia-smi`, uptime. |
| `lock()` | safe | `LockWorkStation`. |
| `set_volume(level)` / `mute()` | safe | `pycaw`. |
| `media(key)` | safe | play/pause/next/prev via virtual media keys. |
| `list_files(folder)` | safe | Only inside `ALLOWED_FOLDERS` (default Desktop, Documents, Downloads). |
| `close_app(name)` | confirm | Process names come from `apps.toml`; graceful close first. |
| `send_file(path)` | confirm | Only inside `ALLOWED_FOLDERS`, ≤ 50 MB (Telegram bot limit). |
| `sleep()` / `restart()` / `shutdown()` | confirm | Restart/shutdown with a 30 s delay and a "cancel" quick command. |
| `run_script(name)` | confirm | Only scripts listed in `scripts.toml` by name; no arguments from chat in v1. |

Confirmations expire after 2 minutes. The owner id is checked again when a
button is tapped.

### 5.4 LLM client

Copy `team-telegram-bot/llm.py` (retries, error classes, tool-call parsing,
`assistant_message`) into `deskhand/llm.py` and generalise it:

- `Backend` config: name, base_url, api_key, model, timeout, extra_body.
- `local`: `http://localhost:11434/v1`, key `ollama`, model from
  `LOCAL_MODEL` (default `qwen3.5:4b`).
- `api`: DeepSeek, `deepseek-v4-flash`, thinking disabled via extra_body.
- Error messages name the backend instead of always saying "DeepSeek".
- Conversation memory: last `MAX_CONTEXT_TURNS` (default 8) turns, in memory
  only; `/new` clears it.

### 5.5 Config (`.env`)

```
TELEGRAM_BOT_TOKEN=
OWNER_TELEGRAM_ID=
DEEPSEEK_API_KEY=
DEEPSEEK_MODEL=deepseek-v4-flash
LOCAL_MODEL=qwen3.5:4b
DEFAULT_BACKEND=local
ALLOWED_FOLDERS=%USERPROFILE%\Desktop;%USERPROFILE%\Documents;%USERPROFILE%\Downloads
```

The bot refuses to start if `OWNER_TELEGRAM_ID` is missing. `.env` is
git-ignored; `.env.example` is committed.

### 5.6 Logging and running

- `logs/deskhand.log` (rotating) and `logs/actions.jsonl` — one line per action
  with time, action, arguments, tier, confirmed or not, result.
- `start.bat` runs it from its own venv. A Task Scheduler entry starts it at
  logon. On start it sends the owner "🟢 Laptop online".

### 5.7 Testing

pytest, as in the owner's other bots:
- quick-command parsing, app fuzzy matching, path allow-list checks;
- owner check and confirmation expiry;
- AI tool dispatch with a fake client (safe tool runs, confirm tool only
  proposes);
- every action sits behind an interface so tests never lock, sleep or shut
  down the laptop.

## 6. Build phases

1. **Skeleton:** venv, Telegram polling, owner lock, `help`, "laptop online".
2. **Quick commands:** open app, screenshot, status, lock, volume, media.
3. **AI:** generalised `llm.py`, local + DeepSeek, tools, `/ask`, `/mode`, fallback.
4. **Confirmations:** close app, send file, power actions, scripts; action log.
5. **Always on:** Task Scheduler entry, README.
6. **WhatsApp:** separate design pass (Node + Baileys bridge into the same core).

## 7. Calls made by Claude (owner can override)

- Project name and folder: `deskhand/` in the workspace.
- Python 3.12 venv rather than 3.14, for safer wheels (`pycaw`, `comtypes`, `mss`).
- Default backend is local; `/ask` sends a single message to DeepSeek.
- Automatic fallback to DeepSeek when Ollama is down, clearly marked.
- `lock` runs without confirmation; close app / power / files / scripts need ✅.
- Allowed folders default to Desktop, Documents, Downloads.
- If `qwen3.5:4b` picks tools poorly in testing, try a larger tool-capable
  Ollama model that fits 8 GB VRAM; the model is one `.env` line.

- The DeepSeek API key is the same one `team-telegram-bot` uses; it is copied
  into `deskhand/.env` by the owner or at setup, never into code.
- When the laptop is locked, `screenshot` shows the lock screen; the reply says so.

## 7a. Change requested during the build (2026-12-06): low RAM, choose backend

The owner asked that the always-running part use very little RAM, that the
local model only occupy memory when chosen, and that starting the bot offers a
Local / API choice.

- The resident process is only the Python bot (Telegram polling). Nothing else
  is loaded until a message needs it.
- "🟢 Laptop online" and `/start` carry two buttons: **🖥 Local** and **☁️ API**.
  - **Local:** if Ollama isn't answering, start `ollama serve` hidden; then
    preload the model with `keep_alive=10m`, so Ollama unloads it after 10 idle
    minutes. Reply with how long loading took.
  - **API:** unload the local model (`keep_alive=0`) so it frees RAM/VRAM.
    Ollama's own server process is left alone.
- `/mode local|api` does exactly the same as the buttons.
- `DEFAULT_BACKEND` (until a button is tapped) — owner's `.env` set to `api`,
  so a fresh boot uses no local-model memory.
- Every local AI call sends `keep_alive=10m`, so the idle timer restarts on use.
- A text cannot wake a sleeping or powered-off laptop; this stays a documented limit.

## 8. Left to the builder

- Confirm `deepseek-v4-flash` returns tool calls with thinking disabled; if it
  needs thinking on, drop sampling params as `deepseek-telegram-bot` does.

- Fuzzy-match threshold and alias file format.
- Exact library versions (current `python-telegram-bot` that supports the chosen
  Python).
- Message wording and the `help` text.
