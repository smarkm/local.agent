# Local Telegram Agent

A local Telegram bot that routes requests to:

- LLM chat (Ollama / DeepSeek / Gemini / Qwen)
- Windows UI automation via `pywinauto`
- Cursor command dispatch (forwarding Telegram instructions into Cursor chat input)

## Features

- Telegram long-polling bot runtime
- Intent routing between normal chat and UI actions
- Configurable LLM provider through environment variables
- Optional user allowlist and message length limits
- Local screenshots and desktop interaction support (Windows)

## Requirements

- Python 3.10+
- Windows (required for UI automation features)
- Telegram bot token from `@BotFather`

## Quick Start

1. Create and activate a virtual environment.
2. Install dependencies:

```bash
pip install -r requirements.txt
```

3. Create `.env` from `.env.example`:

```bash
copy .env.example .env
```

4. Fill required values in `.env`:
   - `TELEGRAM_BOT_TOKEN`
   - LLM provider settings (`LLM_PROVIDER` + matching API/model variables)

5. Run:

```bash
python main.py
```

## Main Configuration

See `.env.example` for all options. Important ones:

- `TELEGRAM_BOT_TOKEN`: Telegram bot token (required)
- `TELEGRAM_ALLOWED_USER_IDS`: optional allowlist of Telegram user IDs
- `TELEGRAM_MAX_MESSAGE_CHARS`: per-message input cap
- `LLM_PROVIDER`: `ollama` | `deepseek` | `gemini` | `qwen`
- `UI_BACKEND`: `uia` (recommended) or `win32`
- Cursor forwarding options:
  - `CURSOR_PROCESS_NAME`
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
