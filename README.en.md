# telegram-scheduler

> ▶ **Getting started: open `tg_sched_gui.bat` to launch the GUI program.** (Requires Python 3.10+ and Pillow; see below.)

Language: [繁體中文](README.md) | [简体中文](README.zh-CN.md) | [English](README.en.md)

A Windows desktop utility for managing Telegram Desktop scheduled messages: create **native Telegram scheduled messages** for any group, channel, or chat through a GUI or CLI, and automatically top up the schedule according to your own recurring rules.

![English UI](screenshots/ui_main_en.png)

> The screenshot uses the test configuration (target group `TEST`) and does not represent any real private setup.

## 1. What This Project Does

Telegram Desktop's native "Schedule message" feature creates one message at a time and has a limit of **100 pending scheduled messages per chat**. This project:

1. Expands recurring rules into future delivery slots.
2. Operates the logged-in Telegram Desktop window through UI Automation to create native scheduled messages.
3. Records created schedules to avoid duplicates.
4. Automatically fills freed slots with the next batch of occurrences.

The tool **does not use the Telegram API, a Bot Token, or account passwords**, and it never sends messages directly. Once scheduled, Telegram's servers perform the actual delivery, so the messages are still sent even if your computer is turned off.

## 2. Key Features

### 2.1 Any chat, any message, any recurrence rule

- **Any chat**: Search by the exact display name and switch to groups, channels, bots, private chats, or Saved Messages; optionally specify the chat type.
- **Any message**: Type text directly (emoji, multiline text, and blank lines are supported), or load it from a UTF-8 text file (`message_file`).
- **Multiple schedule types**:
  - Daily/weekly fixed times (multiple `HH:MM` entries, weekdays, start/end dates)
  - Fixed interval (every N minutes, with a daily active window and optional start/end dates)
  - One-time events (multiple date-times can be listed at once)
- **Multiple jobs**: One configuration file can define several jobs, each with its own chat, message, rule, and pending limit.

### 2.2 Auto top-up and slot management

- Counts how many pending schedules each chat already has and only uses the remaining slots.
- `watch` (or "Start auto-schedule" in the GUI) periodically re-plans and tops up the schedule until the limit is reached or there are no more eligible occurrences.
- Each job has `max_pending` (0–100); multiple jobs targeting the same chat share Telegram's overall 100-slot limit.
- `min_lead_seconds` skips occurrences that are too close to the current time (default 120 seconds).

### 2.3 Duplicate prevention and state ledger

- `state.json` (ledger) records created entries by **job + occurrence time + message content**.
- The same schedule is never created twice. If the message content changes, it is treated as a new entry.
- `--force` ignores the ledger (and may create duplicates; not recommended).
- `dry-run` and the GUI's "Preview" only calculate a plan: they do not touch Telegram or write the state file.

### 2.4 Full graphical interface (Tkinter)

- Jobs list: add, duplicate, delete, move up/down.
- Job editor: name, chat type, max pending, chat name, message content, and schedule rule.
- Global settings: timezone, minimum lead time, auto-schedule interval, state file, log directory, Telegram window position and size.
- Action buttons:
  - **Preview**: show upcoming slots (CLI `dry-run`).
  - **Create schedules now**: run one actual creation pass (CLI `run`).
  - **Start auto-schedule / Stop auto-schedule**: periodically top up in the background (CLI `watch`), with a stop button.
  - **Check count**: read-only check of how many pending schedules exist in the configured chats.
- Live log panel; editing fields are locked while a background operation runs to prevent mismatched settings.
- Closing the window while a background operation is active prompts for confirmation.

### 2.5 Multilingual interface

- Interface languages: **繁體中文 / 简体中文 / English**.
- A language dropdown at the top-right switches the whole interface immediately, without restarting.
- The preference is stored in `ui_prefs.json` and reused on the next launch.
- Switching the UI language does not change entered settings, message content, or the Telegram Desktop interface language.
- Interface strings are centralized in `tg_i18n.py`, so adding more languages is straightforward.

### 2.6 Command-line interface

- `tg_sched.py` provides `run`, `dry-run`, `watch`, and `status`.
- `--config` selects a configuration file; `--force` ignores the ledger.
- Windows batch wrappers `tg_sched.bat` and `tg_sched_gui.bat` can be double-clicked or used in Task Scheduler.
- Exit codes: `0` success (including nothing to do), `1` GUI automation failure, `2` configuration error.

### 2.7 Logging and failure screenshots

- Logs and failure screenshots go to `log_dir` (default `logs/`).
- On failure (chat not found, schedule dialog not opened, count mismatch, etc.) a screenshot and log entries are saved for diagnosis.
- `tg_sched.py status` shows the configuration and future ledger entries.

## 3. Requirements

- Windows 10 / 11 (Win32, Windows PowerShell 5.1, UI Automation)
- Telegram Desktop, running and already logged in
- Python 3.10+ (tested with Python 3.14)
- Pillow: `python -m pip install pillow`
- The Windows desktop must be unlocked while creating schedules.

## 4. Installation and Launch

1. Extract the ZIP (or clone the repository) to any folder, for example `C:\telegram-scheduler`.
2. Install Pillow:
   ```powershell
   python -m pip install pillow
   ```
3. If `config.json` is missing, copy the example:
   ```powershell
   copy config.example.json config.json
   ```
   Then edit it with your chats, messages, and schedule rules.
4. Launch the GUI:
   ```powershell
   python tg_sched_gui.py --config config.json
   ```
   Or double-click `tg_sched_gui.bat`.

## 5. Quick Start (GUI)

1. Open `tg_sched_gui.bat` (optionally with `--config config.test.json` for a test).
2. In the "Jobs" list on the left, click "Add" and edit:
   - Name, chat type (Any / Group / Channel / Bot / Private chat / User), max pending
   - Chat name (must exactly match the Telegram display name)
   - Message: enter directly, or check "Load text file (message_file)"
   - Schedule: daily/weekly fixed times, fixed interval, or one-time
3. Click "Save config".
4. Click "Preview" first to check the slots that would be created (Telegram is not touched).
5. Click "Create schedules now" to run one pass; after confirming, do not use the mouse or keyboard until it finishes.
6. Click "Start auto-schedule" to keep topping up; use "Stop auto-schedule" at any time.
7. Click "Check count" for a read-only view of the current pending count.

> For the first try, use `config.test.json`: target group `TEST`, daily 12:00, maximum 2 entries, with a test message marked as deletable. Once that works, switch to your real configuration.

## 6. Schedule Rules

- **Fixed times (daily/weekly)**:
  ```json
  { "times": ["00:00", "12:00"], "weekdays": ["mon", "tue"], "start_date": "2027-01-01", "end_date": "2027-03-31" }
  ```
  `times` uses 24-hour `HH:MM`. `weekdays` accepts `mon..sun` or full weekday names; omit it for every day. `start_date` and `end_date` are optional and inclusive.
- **Fixed interval**:
  ```json
  { "interval": { "every_minutes": 30, "active_start": "08:00", "active_end": "22:00" }, "start_date": "2027-01-01" }
  ```
  Runs every N minutes from `active_start`, excluding `active_end`; `every_minutes` is 1–1440.
- **One-time**:
  ```json
  { "once": ["2027-01-01 09:00", "2027-01-02 09:00"] }
  ```
  A single `at` value is also accepted, in `YYYY-MM-DD HH:MM` or ISO 8601 format.

Rules are expanded in the configured timezone into future occurrences, then each occurrence is created as a native Telegram schedule.

## 7. Configuration Reference

### Top-level fields

| Field | Description |
| --- | --- |
| `timezone` | IANA timezone name, e.g. `Asia/Hong_Kong`; defaults to the system timezone |
| `window` | `x`, `y`, `width`, `height` (at least 1200x800; 1500x1000 recommended), `restore` (restore the Telegram window position afterwards) |
| `min_lead_seconds` | Skip occurrences closer than this many seconds (default 120) |
| `watch_interval_seconds` | Interval between `watch` rounds in seconds (default 300) |
| `state_file` | Ledger JSON path (default `state.json`; relative to the config folder) |
| `log_dir` | Log and failure screenshot directory (default `logs`) |
| `jobs` | Non-empty list of jobs |

### Job fields

| Field | Description |
| --- | --- |
| `name` | Job name (used in logs/ledger; defaults to `job-1`…) |
| `chat` | Exact chat display name (avoid publishing private names in public docs) |
| `chat_type` | `any`, `群組`, `頻道`, `機器人`, `私聊`, or `使用者` |
| `message` or `message_file` | Exactly one of: message text or a file path. Message cannot be empty and is limited to 4096 UTF-16 units. Files are read as UTF-8 and trailing newlines are stripped; internal newlines and emoji are preserved |
| `schedule` | Schedule rule (fixed times / interval / one-time) |
| `max_pending` | Maximum pending schedules to keep for this job in its chat (0–100, default 100; multiple jobs in the same chat share the overall limit of 100) |

See `config.example.json` for a complete example.

## 8. Command-Line Reference

```powershell
python tg_sched.py dry-run --config config.json   # preview only
python tg_sched.py run --config config.json       # run one top-up pass
python tg_sched.py watch --config config.json     # periodically top up (Ctrl+C to stop)
python tg_sched.py status --config config.json    # show config and future ledger entries
```

- `--force` ignores entries already recorded in the ledger (may create duplicates).
- Batch wrappers such as `tg_sched.bat run` are also available.

### Unattended / background operation

You can create a Windows Task Scheduler task: program `tg_sched.bat`, argument `run`, a repeat interval (for example every 5 minutes), and check "Run only when user is logged on". Alternatively, leave the GUI open and use "Start auto-schedule".

> Note: `tg_sched.py watch` drives Telegram Desktop in the foreground; do not use the mouse or keyboard while it runs. Automation will fail if the desktop is locked or a screensaver starts.

## 9. Project Structure

| File / folder | Purpose |
| --- | --- |
| `tg_sched.py` | CLI entry point |
| `tg_sched_gui.py` | Tkinter GUI |
| `tg_sched_gui.bat` | Batch launcher for the GUI |
| `tg_sched.bat` | Batch wrapper for the CLI |
| `tg_i18n.py` | UI translations and language preference storage |
| `tg_schedule_core.py` | Config validation, schedule expansion, ledger dedupe, planning |
| `tg_ui.py` | Telegram Desktop automation (window, chat, count, scheduling) |
| `tg_uia.ps1` | PowerShell UI Automation bridge |
| `config.example.json` | Configuration example |
| `config.test.json` | Test configuration (group `TEST`) |
| `messages/` | Sample UTF-8 message files |
| `screenshots/` | Interface screenshots in three languages |
| `tests/` | `unittest` suite (core, GUI helpers, menu detection, i18n) |
| `state.json` | Schedule ledger (maintained by the program; do not edit by hand) |
| `ui_prefs.json` | GUI language preference (optional; defaults to Traditional Chinese) |
| `logs/` | Logs and failure screenshots |

## 10. How It Works and Safety Design

1. Read and validate the configuration.
2. Compute due occurrences from the current time, rules, existing ledger, and remaining slot count per chat.
3. Use `tg_uia.ps1` / UI Automation to inspect the Telegram Desktop window, chat list, buttons, and menu items, and simulate mouse/keyboard input.
4. Enter the message in the target chat, open the "Schedule message" (or "Set reminder" in Saved Messages) dialog, set the date and time, and submit.
5. Update the ledger after each successfully created schedule and report the result when done.
6. On failure, save log output and a screenshot for diagnosis.

Security and privacy:

- No Telegram password, Bot Token, or network API is used.
- `config.json`, `state.json`, `logs/`, and `ui_prefs.json` contain local settings and operation records and are excluded by `.gitignore`. Do not commit your private versions, and check screenshots before sharing them.
- This is desktop automation that drives the foreground window; use it in a controlled environment.

## 11. Tests and Verification

```powershell
python -m unittest discover -s tests -v
```

The suite currently contains **46 tests, all passing**, covering:

- Core config validation, schedule expansion, slot planning, and ledger deduplication
- GUI helper parsing of manually entered values
- Telegram send-menu item detection (normal chats / Saved Messages)
- Translation strings, formatting, preference persistence, and preserving settings across UI language switches

The GUI was also tested end-to-end with Telegram group `TEST`: check count → preview → create one test schedule → verify the scheduled list's content and time → delete the test schedule → count returns to 0. Auto-schedule start/stop and config editing/saving were verified too.

## 12. Known Limitations

- **Maximum 100 pending scheduled messages per chat** (a Telegram limit): wait for existing schedules to be delivered before adding more.
- **Recurrence is expanded into multiple native one-time schedules** because Telegram Desktop's repeat option is currently locked.
- **No deletion/modification of existing schedules** through this tool; manage them in Telegram's "Scheduled messages".
- **No direct sending**: the tool only creates scheduled messages for future times.
- **Requires an unlocked desktop and running Telegram**: automation uses foreground mouse/keyboard input.
- **Window geometry baseline**: calendar and dialog coordinates are calibrated for 1500x1000; other sizes are approximate adjustments, so the default is recommended.
- **Telegram UI language**: the send menu is detected by UI Automation using labels such as 排程訊息, 設定提醒, Schedule, and Remind. For other languages, extend the keyword list in `tg_ui.py`.
- **Dates and timezone**: all times use the configured `timezone`; make sure the system settings agree.

---

Made with Deepseek Hannes (DeepSeek Harness)
