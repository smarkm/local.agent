A local Telegram bot that routes requests to:

- LLM chat (Ollama / DeepSeek / Gemini / Qwen)
- Local UI automation: **Windows** (`pywinauto` + UIA) or **macOS** (Quartz window list, `osascript` focus, `pynput` keys, `screencapture` / `mss`)
- Cursor command dispatch (forwarding Telegram instructions into Cursor chat input)

## Features

- Telegram long-polling bot runtime
- Intent routing between normal chat and UI actions
- Configurable LLM provider through environment variables
- Optional user allowlist and message length limits
- Local screenshots and desktop interaction (platform-specific; see below)

## Requirements

- Python **3.9+** (3.10+ recommended). On macOS, Apple’s `/usr/bin/python3` is supported: PyObjC is pinned to **wheels-only** versions to avoid broken source builds.
- **Windows**: full feature set including UIA `click_button` / `click_named`.
- **macOS**: focus window, keyboard shortcuts, typing, screenshots, window list; `click_*` steps are reported as unsupported (prefer keyboard flows). Grant **Accessibility** (and **Screen Recording** if capturing windows) to the app running the bot (Terminal, iTerm, or `python`).
- Telegram bot token from `@BotFather`

## Quick Start

1. Create and activate a virtual environment.
2. Install dependencies:

```bash
pip install -r requirements.txt
```

3. Create `.env` from `.env.example`:

```bash
cp .env.example .env   # macOS / Linux
copy .env.example .env # Windows cmd
```

4. Fill required values in `.env`:
   - `TELEGRAM_BOT_TOKEN`
   - LLM provider settings (`LLM_PROVIDER` + matching API/model variables)

5. Run:

```bash
python main.py
```

## macOS notes

- Default `CURSOR_PROCESS_NAME` is **`Cursor`** (override if needed).
- In shortcut strings, **`^` is treated as Command (⌘)** for letter keys (e.g. `^l` → ⌘L), while `^{TAB}` stays **Control+Tab**. Align `CURSOR_AGENT_HOTKEY` with your Cursor keybindings.
- If `osascript` or `pynput` cannot focus apps, enable **System Settings → Privacy & Security → Accessibility** for your terminal Python host.
- Window capture uses `screencapture -l`; allow **Screen Recording** if macOS prompts.

## Main Configuration

See `.env.example` for all options. Important ones:

- `TELEGRAM_BOT_TOKEN`: Telegram bot token (required)
- `TELEGRAM_ALLOWED_USER_IDS`: optional allowlist of Telegram user IDs
- `TELEGRAM_MAX_MESSAGE_CHARS`: per-message input cap
- `LLM_PROVIDER`: `ollama` | `deepseek` | `gemini` | `qwen`
- `UI_BACKEND`: `uia` (recommended) or `win32` (**Windows only**; ignored on macOS)
- Cursor forwarding options:
  - `CURSOR_PROCESS_NAME` (e.g. `Cursor.exe` on Windows, `Cursor` on macOS)
  - `CURSOR_AGENT_HOTKEY`
  - `CURSOR_AGENT_AFTER_OPEN_KEYS`
  - `CURSOR_AGENT_PANEL_DELAY`
  - `CURSOR_AGENT_SEND_ENTER`

## Project Entry Point

- `main.py` -> imports and runs `telegram_agent.bot.main()`

## Security Notes

Read `security.md` before production use. In short:

- Restrict users with `TELEGRAM_ALLOWED_USER_IDS`
- Keep secrets only in local `.env`
- Avoid running the bot in unrestricted mode on exposed networks

## Troubleshooting

- `ModuleNotFoundError: No module named 'telegram'`
  - Install dependencies in the active environment: `pip install -r requirements.txt`
- Bot starts but cannot reply
  - Check `TELEGRAM_BOT_TOKEN`, proxy settings, and network access to Telegram
- UI actions fail
  - Ensure target window is open and the process name/title matches expected values
- macOS: PyObjC build failures
  - Use the pinned versions in `requirements.txt` or upgrade to Python 3.10+ with a recent pip; avoid letting pip upgrade PyObjC to tarball-only releases on older Python.
