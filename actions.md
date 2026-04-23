# Supported Actions in This Project

The following actions are used for **LLM-planned UI automation steps** (`execute_steps` allowlist). The `action` field must be lowercase and one of the values below.

## JSON Step Format

Planner output must be a single JSON object:

```json
{
  "steps": [
    {
      "action": "string",
      "title_substring": "string(optional)",
      "process_name": "string(optional)",
      "text": "string(optional)",
      "button": "string(optional)",
      "name": "string(optional)",
      "control_type": "string(optional)",
      "keys": "string(optional)",
      "all_monitors": true,
      "max_count": 40
    }
  ],
  "summary": "string"
}
```

## Action List

| action | Description |
|--------|------|
| **focus_window** | text.text `title_substring` text `process_name` text.`process_name` text exe text(text `Cursor.exe`,`chrome.exe`);Electron/VS Code/Cursor text `process_name`. |
| **type_text** | text.text `text`;optional `title_substring`,`process_name` text. |
| **send_keys** | text.`^` = Ctrl,`%` = Alt,`+` = Shift;text `^{TAB}`(Ctrl+Tab),`{ENTER}`. |
| **click_button** | text **Button** text;text `button` text. |
| **click_named** | text;text `name`,optional `control_type`.text:Cursor/VS Code text Agent text Chromium WebView text,UIA text,text `focus_window(process_name=Cursor.exe)` text `send_keys` text `screenshot` text. |
| **screenshot** | text.text `title_substring` text `process_name` text;`all_monitors` text `true` text(text). |
| **list_windows** | text(text).`max_count` text 40(text 1-80),text"Cursor"text. |

text;text `action` text.

## Other Capabilities (outside steps allowlist)

- **Cursor text**:text `cursor ...` text,text `try_cursor_agent_dispatch` text,text Cursor text(text `.env` / `config`),text `steps` JSON.

## Reference

text `telegram_agent/ui_runner.py`(`ALLOWED_ACTIONS`,`PLANNER_SYSTEM`,`execute_steps`).
