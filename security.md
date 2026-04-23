# Security Notes (Local Telegram Agent)

This bot can control local LLM, Windows UI (pywinauto), and Cursor. If your token leaks or access control is weak, anyone with access to your bot can abuse your machine and API quota.

## Threat Model

- A leaked Bot Token or public group access can trigger local automation.
- Very long text can increase LLM cost and UI automation load.
- This file documents protections currently implemented in the codebase.

## Environment Variables

### TELEGRAM_ALLOWED_USER_IDS

- If unset/empty: unrestricted mode (warning is logged on startup).
- If set: only listed Telegram `user_id` values can use `/start` and text handlers.
- Parsing supports comma/space/semicolon separators (`[\s,;]+`).
- Invalid user ID tokens raise startup `RuntimeError`.

### TELEGRAM_MAX_MESSAGE_CHARS

- Default: `12000`.
- Valid range: `256-100000` (inclusive).
- Over-limit input is rejected before LangGraph execution and logged.

## Logging and Secrets

- Keep secrets (for example `TELEGRAM_BOT_TOKEN`) in local `.env`, never commit them.
- Logging formatter redacts Telegram token-like patterns from logs.

## Known Gaps

- No chat-id based allowlist for groups/channels yet.
- No request rate limiting yet.
- No fine-grained policy for non-text message types yet.
- No OS-level sandbox isolation.

## Related Files

- `telegram_agent/security.py`: allowlist parsing and authorization checks.
- `telegram_agent/config.py`: environment loading and validation.
- `telegram_agent/bot.py`: runtime checks in `/start` and text handlers.
