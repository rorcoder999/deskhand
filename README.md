# Deskhand

Control this Windows laptop from Telegram. Quick commands run instantly; anything
else goes to an AI (a local Ollama model or DeepSeek) that can use the same
laptop actions. Only your Telegram account can use it. WhatsApp comes later.

## Setup

1. Make a bot with **@BotFather** and copy its token.
2. Get your numeric user id from **@userinfobot**.
3. `copy .env.example .env` and fill in `TELEGRAM_BOT_TOKEN`, `OWNER_TELEGRAM_ID`,
   `DEEPSEEK_API_KEY`.
4. Python 3.12 environment:
   ```
   py -3.12 -m venv .venv
   .venv\Scripts\python -m pip install -r requirements.txt
   ```
5. Optional, for the local AI: install Ollama and `ollama pull qwen3.5:4b`.
6. Run it: `start.bat` (no window) or `.venv\Scripts\python -m app.main` (with logs in the console).
7. Start with Windows: `powershell -ExecutionPolicy Bypass -File install_autostart.ps1`
   (remove with `-Uninstall`).

## Using it

On start it sends **🟢 Laptop online** with two buttons:

- **🖥 Local**: starts Ollama if needed and loads the model into memory. Ollama
  unloads it after 10 idle minutes.
- **☁️ API**: uses DeepSeek and unloads the local model.

`/mode` shows the buttons again. The bot itself idles at about 70 MB of RAM.

| Quick command | Does |
|---|---|
| `open <app>` / `close <app>` | Any Start-menu app; close needs ✅ |
| `screenshot` / `ss` | Sends the screen |
| `status` | Battery, CPU, RAM, disk, GPU, uptime |
| `lock` | Locks the screen |
| `sleep` / `restart` / `shutdown` | Need ✅; restart/shutdown wait 30 s, `cancel` stops them |
| `volume 0-100` / `mute` | Speaker volume |
| `play` `pause` `next` `prev` | Media keys |
| `help` | This list |

| Command | Does |
|---|---|
| `/ask <question>` | Ask DeepSeek once, whatever the mode |
| `/mode` · `/mode local` · `/mode api` | Choose the AI |
| `/new` | Forget the conversation |

**Needs your ✅:** close app, send file, sleep, restart, shutdown, run script.
Buttons expire after 2 minutes. There is no shell access and nothing can delete
or install anything.

## Files you can edit

- `apps.toml`: extra app names (`"vs code" = "Visual Studio Code"`) and the
  process names `close` uses.
- `scripts.toml`: named scripts the bot may run (with ✅). Arguments are fixed
  in the file; nothing from chat is passed to them.
- `.env` `ALLOWED_FOLDERS`: the only folders `list_files` / `send_file` may touch
  (default Desktop, Documents, Downloads).

## Limits

- If the laptop is asleep or off, nothing answers. A message can't wake it.
  Let the screen turn off, but don't let the laptop sleep, if you want it reachable.
- Messages sent while the laptop was off are dropped at start-up.
- Telegram's bot upload limit is 50 MB.

## Logs

- `logs/deskhand.log`: what happened (rotates at 1 MB, 3 files kept).
- `logs/actions.jsonl`: one line per action, with whether you confirmed it.

## Tests

```
.venv\Scripts\python -m pip install -r requirements-dev.txt
.venv\Scripts\python -m pytest
```
