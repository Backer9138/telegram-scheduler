#!/usr/bin/env python3
"""Telegram 排程訊息管理 ── telegram-scheduler 的桌面圖形介面。

這個 UI 整合了設定編輯、預覽、立即建立排程、自動排程（watch）與查看
Telegram 目前排程數。實際建立排程仍由 tg_sched.py 呼叫 tg_ui.py 操作
Telegram Desktop 的原生排程功能，不直接使用 Telegram API。
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import queue
import re
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from pathlib import Path
from typing import Any

import tkinter as tk
from tkinter import filedialog, messagebox
from tkinter import font as tkfont

import ttkbootstrap as ttk

from tg_schedule_core import (
    ConfigError,
    Ledger,
    load_config,
    parse_schedule,
    prepare_config,
    resolve_path,
    schedule_text,
)
from tg_i18n import (
    DEFAULT_LANGUAGE,
    LANG_BY_DISPLAY,
    LANG_DISPLAY,
    LANGUAGES,
    WEEKDAY_ORDER,
    chat_type_label,
    load_language,
    save_language,
    schedule_kind_label,
    translate,
    weekday_label,
)
from tg_theme import (
    FONT_SIZE_DEFAULT,
    FONT_SIZE_MAX,
    FONT_SIZE_MIN,
    FONT_SIZE_STEP,
    THEME_DARK,
    THEME_LIGHT,
    THEMES,
    clamp_font_size,
    get_palette,
    load_font_size,
    load_theme,
    save_font_size,
    save_theme,
)


SCRIPT_DIR = Path(__file__).resolve().parent
UI_PREFS_FILE = SCRIPT_DIR / "ui_prefs.json"
UI_FONT_FAMILY = "Microsoft JhengHei UI"
LOG_FONT_FAMILY = "Consolas"
WEEKDAY_CODES_IN_ORDER = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
BOOTSTRAP_THEMES = {
    THEME_LIGHT: "bootstrap-light",
    THEME_DARK: "bootstrap-dark",
}

CHAT_TYPE_DISPLAY = [
    ("any", "不限（自動判斷）"),
    ("群組", "群組"),
    ("頻道", "頻道"),
    ("機器人", "機器人"),
    ("私聊", "私聊"),
    ("使用者", "使用者"),
]
CHAT_TYPE_CODE = {label: code for code, label in CHAT_TYPE_DISPLAY}
CHAT_TYPE_LABEL = {code: label for code, label in CHAT_TYPE_DISPLAY}

ACTION_NAMES = {
    "dry-run": "預覽",
    "run": "建立排程",
    "watch": "自動排程",
    "check": "查看排程數",
}

SCHEDULE_KIND_DISPLAY = [
    ("times", "每日／每週固定時間"),
    ("interval", "固定區間重複"),
    ("once", "一次性"),
]
SCHEDULE_KIND_CODE = {label: code for code, label in SCHEDULE_KIND_DISPLAY}
SCHEDULE_KIND_LABEL = {code: label for code, label in SCHEDULE_KIND_DISPLAY}

WEEKDAY_OPTIONS = [
    ("mon", "一"),
    ("tue", "二"),
    ("wed", "三"),
    ("thu", "四"),
    ("fri", "五"),
    ("sat", "六"),
    ("sun", "日"),
]

DEFAULT_GLOBAL = {
    "timezone": "Asia/Hong_Kong",
    "window": {"x": 100, "y": 100, "width": 1500, "height": 1000, "restore": True},
    "min_lead_seconds": 120,
    "watch_interval_seconds": 300,
    "state_file": "state.json",
    "log_dir": "logs",
}

# ---------------------------------------------------------------------------
# Pure helpers (also covered by tests)
# ---------------------------------------------------------------------------


def split_time_list(text: str) -> list[str]:
    """Split a comma/semicolon/whitespace separated list of HH:MM values."""
    return [part for part in re.split(r"[,，;；\s]+", (text or "").strip()) if part]


def split_event_list(text: str) -> list[str]:
    """Split one or more 'YYYY-MM-DD HH:MM' values separated by ; or newline."""
    return [part.strip() for part in re.split(r"[;；\n]+", (text or "").strip()) if part.strip()]


def build_schedule_raw(
    kind: str,
    *,
    times_text: str = "",
    use_weekdays: bool = False,
    weekday_codes: list[str] | tuple[str, ...] = (),
    start_date: str = "",
    end_date: str = "",
    every_minutes: str = "",
    active_start: str = "",
    active_end: str = "",
    once_text: str = "",
) -> dict[str, Any]:
    """Build and validate a raw schedule object from UI fields."""
    start_date = (start_date or "").strip()
    end_date = (end_date or "").strip()

    if kind == "times":
        times = split_time_list(times_text)
        if not times:
            raise ConfigError("請至少輸入一個時間（HH:MM）")
        raw: dict[str, Any] = {"times": times}
        if use_weekdays:
            if not weekday_codes:
                raise ConfigError("已勾選「限制星期」，請至少選取一個星期")
            raw["weekdays"] = list(weekday_codes)
        if start_date:
            raw["start_date"] = start_date
        if end_date:
            raw["end_date"] = end_date
        parse_schedule(raw)
        return raw

    if kind == "interval":
        try:
            step = int(str(every_minutes).strip())
        except ValueError as exc:
            raise ConfigError("「每 N 分鐘」必須是整數") from exc
        if not str(active_start).strip() or not str(active_end).strip():
            raise ConfigError("請輸入每日區間的開始與結束時間（HH:MM）")
        raw = {
            "interval": {
                "every_minutes": step,
                "active_start": str(active_start).strip(),
                "active_end": str(active_end).strip(),
            }
        }
        if start_date:
            raw["start_date"] = start_date
        if end_date:
            raw["end_date"] = end_date
        parse_schedule(raw)
        return raw

    if kind == "once":
        values = split_event_list(once_text)
        if not values:
            raise ConfigError("請輸入日期時間（YYYY-MM-DD HH:MM）")
        raw = {"once": values[0] if len(values) == 1 else values}
        parse_schedule(raw)
        return raw

    raise ConfigError(f"未知的排程類型：{kind!r}")


def describe_schedule_raw(raw_schedule: Any) -> str:
    try:
        return schedule_text(parse_schedule(raw_schedule))
    except Exception:
        return "（無效規則）"


def make_default_job(index: int) -> dict[str, Any]:
    return {
        "name": f"job-{index}",
        "chat": "",
        "chat_type": "any",
        "message": "",
        "schedule": {"times": ["12:00"]},
        "max_pending": 100,
    }


def normalize_single_line(text: str) -> str:
    """Normalize pasted single-line field text while preserving inner spaces."""
    text = (text or "").replace("\r\n", " ").replace("\r", " ").replace("\n", " ")
    text = text.replace("\t", " ").replace("\x0b", " ").replace("\x0c", " ")
    return text.strip()


def normalize_chat_name(text: str) -> str:
    """Return a clean chat title suitable for exact Telegram matching."""
    return normalize_single_line(text)


def hidden_process_options() -> dict[str, Any]:
    """subprocess.Popen options that never create a visible console window."""
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
    options: dict[str, Any] = {}
    if flags:
        options["creationflags"] = flags
    if os.name == "nt" and hasattr(subprocess, "STARTUPINFO"):
        startupinfo = subprocess.STARTUPINFO()
        startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        startupinfo.wShowWindow = 0
        options["startupinfo"] = startupinfo
    return options


def force_native_window_refresh(window: tk.Misc) -> bool:
    """Ask Windows to fully repaint a Tk window and all child controls.

    Tk on Windows sometimes keeps stale pixels (especially child frames and
    canvas-drawn scrollbars) while the top-level window is being moved.  A
    native RedrawWindow(..., RDW_ALLCHILDREN | RDW_UPDATENOW) after a move
    forces the whole window tree to repaint immediately without rebuilding
    any Python widget layout.
    """
    if os.name != "nt":
        return False
    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        user32.GetParent.argtypes = [wintypes.HWND]
        user32.GetParent.restype = wintypes.HWND
        user32.RedrawWindow.argtypes = [
            wintypes.HWND,
            ctypes.c_void_p,
            wintypes.HANDLE,
            wintypes.UINT,
        ]
        user32.RedrawWindow.restype = wintypes.BOOL

        hwnd = wintypes.HWND(int(window.winfo_id()))
        parent = user32.GetParent(hwnd)
        # RDW_INVALIDATE | RDW_ERASE | RDW_ALLCHILDREN | RDW_UPDATENOW | RDW_FRAME
        flags = 0x0001 | 0x0004 | 0x0080 | 0x0100 | 0x0400
        ok = bool(user32.RedrawWindow(hwnd, None, None, flags))
        if parent and parent != hwnd:
            ok = bool(user32.RedrawWindow(parent, None, None, flags)) or ok
        return ok
    except Exception:
        return False


def gui_error_log_path() -> Path:
    return SCRIPT_DIR / "logs" / "gui_error.log"


def write_gui_error_log(text: str) -> None:
    """Append GUI errors to a file because pythonw has no console."""
    try:
        path = gui_error_log_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y-%m-%d %H:%M:%S")
        with path.open("a", encoding="utf-8") as handle:
            handle.write(f"[{stamp}] {text.rstrip()}\n")
    except Exception:
        pass


class UiLogger:
    """Minimal logger used by the read-only Telegram check worker."""

    def __init__(self, sink):
        self.sink = sink

    def _emit(self, level: str, message: Any, *args: Any) -> None:
        try:
            text = message % args if args else str(message)
        except Exception:
            text = str(message)
        self.sink(f"[{level}] {text}")

    def info(self, message: Any, *args: Any, **kwargs: Any) -> None:
        self._emit("INFO", message, *args)

    def warning(self, message: Any, *args: Any, **kwargs: Any) -> None:
        self._emit("WARN", message, *args)

    def error(self, message: Any, *args: Any, **kwargs: Any) -> None:
        self._emit("ERROR", message, *args)

    def exception(self, message: Any, *args: Any, **kwargs: Any) -> None:
        self._emit("ERROR", message, *args)


# ---------------------------------------------------------------------------
# Main application
# ---------------------------------------------------------------------------


class SlimScrollbar(tk.Canvas):
    """A small themed scrollbar that renders correctly in light and dark mode.

    Native Windows scrollbars ignore most colour options, so the GUI uses this
    canvas based replacement.  It exposes the same ``set``/``command`` protocol
    as a standard scrollbar, supports thumb dragging and clicking the trough to
    page up/down.
    """

    def __init__(
        self,
        parent: tk.Misc,
        command,
        palette: dict[str, str],
        width: int = 14,
        orient: str = "vertical",
    ):
        self._orient = "horizontal" if orient == "horizontal" else "vertical"
        super().__init__(
            parent,
            width=1 if self._orient == "horizontal" else width,
            height=width if self._orient == "horizontal" else 1,
            highlightthickness=0,
            bd=0,
            relief="flat",
            bg=palette["scroll_trough"],
            cursor="hand2",
        )
        self._command = command
        self._palette = palette
        self._first = 0.0
        self._last = 1.0
        self._drag_offset = 0.0
        self._dragging = False
        self._redraw_pending = False
        self._draw_key: tuple[int, int, int, int] | None = None
        self._canvas_size: tuple[int, int] | None = None
        self._state = (0.0, 1.0)
        self.redraw_count = 0
        self._trough_item = self.create_rectangle(0, 0, 1, 1, outline="")
        self._thumb_item = self.create_rectangle(0, 0, 1, 1, outline="")
        self.bind("<Configure>", self._on_configure)
        self.bind("<Button-1>", self._on_press)
        self.bind("<B1-Motion>", self._on_drag)
        self.bind("<ButtonRelease-1>", lambda _e: setattr(self, "_dragging", False))

    def _on_configure(self, event) -> None:
        size = (max(1, int(event.width)), max(1, int(event.height)))
        if size == self._canvas_size:
            return
        self._canvas_size = size
        self._schedule_redraw()

    def _schedule_redraw(self) -> None:
        if self._redraw_pending:
            return
        self._redraw_pending = True
        try:
            self.after_idle(self._flush_redraw)
        except tk.TclError:
            self._redraw_pending = False

    def set(self, first: float, last: float) -> None:
        try:
            new_first = max(0.0, min(1.0, float(first)))
            new_last = max(new_first, min(1.0, float(last)))
        except (TypeError, ValueError):
            return
        state = (round(new_first, 6), round(new_last, 6))
        if state == self._state:
            return
        self._first, self._last = new_first, new_last
        self._state = state
        self._schedule_redraw()

    def _thumb_bounds(self) -> tuple[int, int]:
        h = max(
            1,
            self.winfo_width() if self._orient == "horizontal" else self.winfo_height(),
        )
        top = int(self._first * h)
        bottom = int(self._last * h)
        if bottom - top < 28:
            bottom = min(h, top + 28)
            top = max(0, bottom - 28)
        return top, bottom

    def _flush_redraw(self) -> None:
        self._redraw_pending = False
        self._redraw()

    def _redraw(self) -> None:
        w = max(1, self.winfo_width())
        h = max(1, self.winfo_height())
        top, bottom = self._thumb_bounds()
        key = (w, h, top, bottom)
        if key == self._draw_key:
            return
        self._draw_key = key
        self.coords(self._trough_item, 0, 0, w, h)
        self.itemconfigure(self._trough_item, fill=self._palette["scroll_trough"])
        if self._orient == "horizontal":
            self.coords(self._thumb_item, top + 1, 2, max(top + 2, bottom - 1), h - 2)
        else:
            self.coords(self._thumb_item, 2, top + 1, w - 2, max(top + 2, bottom - 1))
        self.itemconfigure(
            self._thumb_item,
            fill=self._palette["scroll_bg"],
            outline=self._palette["border"],
        )
        self.redraw_count += 1

    def _on_press(self, event) -> None:
        top, bottom = self._thumb_bounds()
        pos = event.x if self._orient == "horizontal" else event.y
        if top <= pos <= bottom:
            self._dragging = True
            self._drag_offset = pos - top
            return
        try:
            self._command("scroll", -1 if pos < top else 1, "pages")
        except Exception:
            pass

    def _on_drag(self, event) -> None:
        if not getattr(self, "_dragging", False):
            return
        h = max(
            1,
            self.winfo_width() if self._orient == "horizontal" else self.winfo_height(),
        )
        pos = event.x if self._orient == "horizontal" else event.y
        span = max(0.01, self._last - self._first)
        frac = (pos - self._drag_offset) / h
        frac = max(0.0, min(1.0 - span, frac))
        try:
            self._command("moveto", frac)
        except Exception:
            pass


class SchedulerApp:
    def __init__(self, root: tk.Tk, config_path: Path):
        self.root = root
        self.config_path = Path(config_path)
        self.lang = load_language(UI_PREFS_FILE)
        self.theme = load_theme(UI_PREFS_FILE)
        self.font_size = load_font_size(UI_PREFS_FILE)
        self.palette = get_palette(self.theme)
        self.raw_config: dict[str, Any] = copy.deepcopy(DEFAULT_GLOBAL)
        self.raw_config["jobs"] = []
        self.jobs: list[dict[str, Any]] = []
        self.current_index: int | None = None
        self._loading = False
        self._updating_tree = False

        self.queue: queue.Queue[tuple[str, Any, Any]] = queue.Queue()
        self.worker: threading.Thread | None = None
        self.proc: subprocess.Popen[str] | None = None
        self.stop_event = threading.Event()
        self.watch_active = False
        self.action_name: str | None = None
        self._setting_font_var = False
        self._font_apply_job: str | None = None
        self._resize_apply_job: str | None = None
        self._tree_width_job: str | None = None
        self._move_repaint_job: str | None = None
        self._move_settle_job: str | None = None
        self._last_root_pos: tuple[int, int] | None = None
        self._move_refresh_count = 0
        self._last_root_size: tuple[int, int] | None = None
        self._entry_menu: tk.Menu | None = None
        self._pause_flag = (
            Path(tempfile.gettempdir())
            / f"telegram_scheduler_pause_{os.getpid()}_{id(root)}.flag"
        )
        self._mouse_paused = False
        self._auto_cursor_file = (
            Path(tempfile.gettempdir())
            / f"telegram_scheduler_cursor_{os.getpid()}_{id(root)}.txt"
        )
        self._last_cursor_pos: tuple[int, int] | None = None
        self._last_user_move_time = time.monotonic()
        self._auto_cursor_consumed: tuple[int, int, float] | None = None
        self._auto_started = False
        try:
            if self._pause_flag.exists():
                self._pause_flag.unlink()
            if self._auto_cursor_file.exists():
                self._auto_cursor_file.unlink()
        except OSError:
            pass

        self.root.title(self.t("Telegram 排程訊息管理"))
        self.root.geometry("1180x820")
        self.root.minsize(1040, 720)
        self.root.configure(bg=self.palette["bg"])
        self._setup_style()
        self._build_vars()
        self._build_ui()
        self.root.bind("<Configure>", self._on_root_configure, add="+")
        self.root.report_callback_exception = self._report_callback_exception
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.root.bind("<Destroy>", self._on_root_destroy, add="+")
        self._closing = False
        self._poll_after_id = self.root.after(100, self._poll_queue)
        self._load_config_file(initial=True)

    # -- setup ----------------------------------------------------------------

    def t(self, text: str, **kwargs: Any) -> str:
        return translate(self.lang, text, **kwargs)

    def _chat_type_code(self, display: str, lang: str | None = None) -> str:
        language = lang or self.lang
        for code, _label in CHAT_TYPE_DISPLAY:
            if chat_type_label(language, code) == display:
                return code
        if display in CHAT_TYPE_LABEL:
            return display
        return CHAT_TYPE_CODE.get(display, "any")

    def _schedule_kind_code(self, display: str, lang: str | None = None) -> str:
        language = lang or self.lang
        for code, _label in SCHEDULE_KIND_DISPLAY:
            if schedule_kind_label(language, code) == display:
                return code
        return SCHEDULE_KIND_CODE.get(display, "times")

    def _schedule_display(self, raw_schedule: Any) -> str:
        try:
            sched = parse_schedule(raw_schedule)
        except Exception:
            return self.t("（無效規則）")
        sep = ", " if self.lang == "en" else "、"
        if sched["type"] == "once":
            times = sep.join(t.strftime("%Y-%m-%d %H:%M") for t in sched["times"])
            return self.t("一次：{times}", times=times)
        if sched["type"] == "interval":
            start = f"{sched['active_start'] // 60:02d}:{sched['active_start'] % 60:02d}"
            end = f"{sched['active_end'] // 60:02d}:{sched['active_end'] % 60:02d}"
            return self.t("每 {every} 分鐘（{start}–{end}）", every=sched["every_minutes"], start=start, end=end)
        times = sep.join(f"{m // 60:02d}:{m % 60:02d}" for m in sched["times"])
        text = self.t("每日 {times}", times=times)
        if sched["weekdays"] is not None:
            if self.lang == "en":
                days = ",".join(weekday_label("en", WEEKDAY_CODES_IN_ORDER[i]) for i in sched["weekdays"])
            else:
                days = ",".join(WEEKDAY_ORDER[i] for i in sched["weekdays"])
            text += self.t(" 星期 {days}", days=days)
        return text

    def _localized_error(self, exc: Exception) -> str:
        msg = str(exc)
        if self.lang == "zh-Hant":
            return msg
        if msg.startswith("未知的排程類型："):
            return self.t("未知的排程類型：{kind}", kind=msg.split("：", 1)[1])
        return self.t(msg)

    def _setup_style(self) -> None:
        base = self.font_size
        hint = max(6, base - 1)
        title = base + 6
        try:
            for name in ("TkDefaultFont", "TkTextFont", "TkMenuFont", "TkHeadingFont"):
                tkfont.nametofont(name).configure(family=UI_FONT_FAMILY, size=base)
        except Exception:
            pass
        # ttkbootstrap owns all widget colours and maps the light/dark themes.
        inst = getattr(ttk.Style, "instance", None)
        if inst is not None:
            try:
                if inst.master is not self.root:
                    ttk.Style.instance = None
            except Exception:
                pass
        theme_name = BOOTSTRAP_THEMES.get(self.theme, BOOTSTRAP_THEMES[THEME_LIGHT])
        self.style = ttk.Style(theme=theme_name)
        try:
            if self.style.theme_use() != theme_name:
                self.style.theme_use(theme_name)
        except Exception:
            pass
        c = self.style.colors
        self.ui_colors = {
            "bg": c.bg,
            "surface": c.bg,
            "border": c.border,
            "border_soft": c.border,
            "text": c.fg,
            "text_secondary": c.fg,
            "muted": c.secondary,
            "subtitle": c.secondary,
            "title": c.primary,
            "accent": c.primary,
            "accent_border": c.primary,
            "accent_soft": c.active,
            "field_bg": c.inputbg,
            "field_fg": c.inputfg,
            "field_border": c.border,
            "disabled_bg": c.inputbg,
            "disabled_fg": c.secondary,
            "log_bg": c.inputbg,
            "log_fg": c.inputfg,
            "log_insert": c.inputfg,
            "tree_bg": c.inputbg,
            "scroll_bg": c.border,
            "scroll_trough": c.bg,
        }
        try:
            self.root.configure(bg=c.bg)
        except Exception:
            pass
        style = self.style
        try:
            style.configure("Hint.TLabel", background=c.bg, foreground=c.secondary, font=(UI_FONT_FAMILY, hint))
            style.configure("CardTitle.TLabel", background=c.bg, foreground=c.fg, font=(UI_FONT_FAMILY, base, "bold"))
            style.configure("Title.TLabel", background=c.bg, foreground=c.fg, font=(UI_FONT_FAMILY, title, "bold"))
            style.configure("Subtitle.TLabel", background=c.bg, foreground=c.secondary, font=(UI_FONT_FAMILY, hint))
            style.configure("Status.TLabel", background=c.bg, foreground=c.secondary, font=(UI_FONT_FAMILY, max(7, base - 1)))
            style.configure(
                "Treeview",
                rowheight=max(22, int(round(base * 2.6))),
                background=c.inputbg,
                fieldbackground=c.inputbg,
                foreground=c.fg,
            )
            style.map(
                "Treeview",
                background=[("selected", c.primary)],
                foreground=[("selected", "#ffffff")],
            )
            style.configure("Treeview.Heading", font=(UI_FONT_FAMILY, base, "bold"))
        except Exception:
            pass

    def _build_vars(self) -> None:
        self.lang_var = tk.StringVar(value=LANG_DISPLAY[self.lang])
        self.font_size_var = tk.StringVar(value=str(self.font_size))
        self.font_size_var.trace_add("write", self._on_font_size_var_changed)
        # Config path
        self.config_path_var = tk.StringVar(value=str(self.config_path.resolve()))
        # Global settings
        self.timezone_var = tk.StringVar()
        self.min_lead_var = tk.StringVar()
        self.watch_interval_var = tk.StringVar()
        self.state_file_var = tk.StringVar()
        self.log_dir_var = tk.StringVar()
        self.win_x_var = tk.StringVar()
        self.win_y_var = tk.StringVar()
        self.win_w_var = tk.StringVar()
        self.win_h_var = tk.StringVar()
        self.win_restore_var = tk.BooleanVar()
        # Job editor
        self.name_var = tk.StringVar()
        self.chat_var = tk.StringVar()
        self.chat_type_var = tk.StringVar()
        self.max_pending_var = tk.StringVar()
        self.msg_mode_var = tk.StringVar(value="text")
        self.msg_file_var = tk.StringVar()
        self.msg_info_var = tk.StringVar()
        self.sched_kind_var = tk.StringVar()
        self.times_var = tk.StringVar()
        self.weekdays_enabled_var = tk.BooleanVar(value=False)
        self.times_start_var = tk.StringVar()
        self.times_end_var = tk.StringVar()
        self.every_minutes_var = tk.StringVar(value="60")
        self.active_start_var = tk.StringVar(value="09:00")
        self.active_end_var = tk.StringVar(value="21:00")
        self.interval_start_var = tk.StringVar()
        self.interval_end_var = tk.StringVar()
        self.once_var = tk.StringVar()
        self.weekday_vars = {code: tk.BooleanVar(value=False) for code, _ in WEEKDAY_OPTIONS}
        # Status
        self.status_var = tk.StringVar(value=self.t("就緒"))

    def _build_ui(self) -> None:
        p = self.ui_colors
        for child in list(self.root.winfo_children()):
            child.destroy()
        self._entry_menu = None
        self._lockable_widgets = []
        self.root.configure(bg=p["bg"])
        self.root.grid_columnconfigure(0, weight=1)
        self.root.grid_rowconfigure(2, weight=1)

        # Header
        header = ttk.Frame(self.root, padding=(16, 12, 16, 6))
        header.grid(row=0, column=0, sticky="ew")
        header.grid_columnconfigure(0, weight=1)
        title_box = ttk.Frame(header)
        title_box.grid(row=0, column=0, sticky="w")
        ttk.Label(title_box, text=self.t("Telegram 排程訊息管理"), style="Title.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(
            title_box,
            text=self.t("編輯設定 → 預覽 → 立即建立排程／開始自動排程；實際發送由 Telegram 伺服器依原生排程執行"),
            style="Subtitle.TLabel",
        ).grid(row=1, column=0, sticky="w", pady=(2, 0))
        controls = ttk.Frame(header)
        controls.grid(row=0, column=1, sticky="ne")
        theme_box = tk.Frame(controls, bg=p["surface"], highlightbackground=p["border"], highlightthickness=1, bd=0)
        theme_box.grid(row=0, column=0, padx=(0, 12), sticky="e")
        theme_box.grid_rowconfigure(0, weight=1)
        self.btn_theme_light = ttk.Button(
            theme_box,
            text="☀ " + self.t("淺色"),
            bootstyle="primary" if self.theme == THEME_LIGHT else "secondary-outline",
            command=lambda: self._set_theme(THEME_LIGHT),
        )
        self.btn_theme_light.grid(row=0, column=0, padx=(0, 3))
        self.btn_theme_dark = ttk.Button(
            theme_box,
            text="☾ " + self.t("深色"),
            bootstyle="primary" if self.theme == THEME_DARK else "secondary-outline",
            command=lambda: self._set_theme(THEME_DARK),
        )
        self.btn_theme_dark.grid(row=0, column=1)
        ttk.Label(controls, text=self.t("字體大小"), bootstyle="secondary").grid(
            row=0, column=1, sticky="e", padx=(0, 4)
        )
        self.font_spin = ttk.Spinbox(
            controls,
            from_=FONT_SIZE_MIN,
            to=FONT_SIZE_MAX,
            increment=FONT_SIZE_STEP,
            textvariable=self.font_size_var,
            width=3,
            command=self._on_font_size_commit,
        )
        self.font_spin.grid(row=0, column=2, sticky="e", padx=(0, 12))
        self.font_spin.bind("<Return>", self._on_font_size_commit)
        self.font_spin.bind("<FocusOut>", self._on_font_size_commit)
        ttk.Label(controls, text=self.t("語言"), bootstyle="secondary").grid(
            row=0, column=3, sticky="e", padx=(0, 6)
        )
        self.lang_combo = ttk.Combobox(
            controls,
            textvariable=self.lang_var,
            values=[name for _code, name in LANGUAGES],
            state="readonly",
            width=10,
        )
        self.lang_combo.grid(row=0, column=4, sticky="e")
        self.lang_combo.bind("<<ComboboxSelected>>", self._on_language_change)

        # Toolbar card: config bar + action bar
        toolbar = tk.Frame(self.root, bg=p["surface"], highlightbackground=p["border"], highlightthickness=1, bd=0)
        toolbar.grid(row=1, column=0, sticky="ew", padx=12, pady=(0, 6))
        toolbar.grid_columnconfigure(0, weight=1)
        cfg_bar = ttk.Frame(toolbar, padding=(12, 8, 12, 5))
        cfg_bar.grid(row=0, column=0, sticky="ew")
        cfg_bar.grid_columnconfigure(1, weight=1)
        ttk.Label(cfg_bar, text=self.t("設定檔")).grid(row=0, column=0, sticky="w", padx=(0, 6))
        self.config_entry = ttk.Entry(cfg_bar, textvariable=self.config_path_var)
        self.config_entry.grid(row=0, column=1, sticky="ew")
        self.btn_browse_cfg = ttk.Button(cfg_bar, text=self.t("瀏覽…"), bootstyle="secondary-outline", command=self._browse_config)
        self.btn_browse_cfg.grid(row=0, column=2, padx=(6, 0))
        self.btn_load = ttk.Button(cfg_bar, text=self.t("載入"), bootstyle="secondary-outline", command=self._load_config_file)
        self.btn_load.grid(row=0, column=3, padx=(6, 0))
        self.btn_save = ttk.Button(cfg_bar, text=self.t("儲存設定"), bootstyle="secondary-outline", command=self._save_config_clicked)
        self.btn_save.grid(row=0, column=4, padx=(6, 0))

        tk.Frame(toolbar, height=1, bg=p["border_soft"]).grid(row=1, column=0, sticky="ew")
        action_bar = ttk.Frame(toolbar, padding=(12, 6, 12, 8))
        action_bar.grid(row=2, column=0, sticky="ew")
        self.btn_preview = ttk.Button(action_bar, text=self.t("預覽"), bootstyle="secondary-outline", command=lambda: self.start_action("dry-run"))
        self.btn_preview.grid(row=0, column=0, padx=(0, 6))
        self.btn_run = ttk.Button(action_bar, text=self.t("立即建立排程"), bootstyle="primary", command=lambda: self.start_action("run"))
        self.btn_run.grid(row=0, column=1, padx=(0, 6))
        self.btn_watch = ttk.Button(action_bar, text=self.t("開始自動排程"), bootstyle="success-outline", command=self.start_watch)
        self.btn_watch.grid(row=0, column=2, padx=(0, 6))
        self.btn_stop = ttk.Button(action_bar, text=self.t("停止自動排程"), bootstyle="danger-outline", command=self.stop_watch, state="disabled")
        self.btn_stop.grid(row=0, column=3, padx=(0, 18))
        self.btn_check = ttk.Button(action_bar, text=self.t("查看排程數"), bootstyle="secondary-outline", command=lambda: self.start_action("check"))
        self.btn_check.grid(row=0, column=4, padx=(0, 6))
        self.btn_clear_history = ttk.Button(action_bar, text=self.t("清除歷史記錄"), bootstyle="danger-outline", command=self.clear_history)
        self.btn_clear_history.grid(row=0, column=5, padx=(0, 6))
        self.busy_label = ttk.Label(action_bar, text="", style="Hint.TLabel")
        self.busy_label.grid(row=0, column=6, sticky="w", padx=(8, 0))

        # Body: vertical paned (top work area + bottom log)
        body = ttk.Panedwindow(self.root, orient=tk.VERTICAL)
        body.grid(row=2, column=0, sticky="nsew", padx=12, pady=(0, 6))

        top = ttk.Panedwindow(body, orient=tk.HORIZONTAL)
        self._top_paned = top
        body.add(top, weight=4)

        # Left: jobs list
        left = tk.Frame(top, bg=p["surface"], highlightbackground=p["border"], highlightthickness=1, bd=0, padx=10, pady=10)
        self._left_panel = left
        top.add(left, weight=1)
        left.grid_rowconfigure(1, weight=1)
        left.grid_columnconfigure(0, weight=1)
        ttk.Label(left, text=self.t("工作清單"), style="CardTitle.TLabel").grid(row=0, column=0, sticky="w", pady=(0, 6))

        tree_frame = ttk.Frame(left)
        tree_frame.grid(row=1, column=0, sticky="nsew")
        tree_frame.grid_rowconfigure(0, weight=1)
        tree_frame.grid_columnconfigure(0, weight=1)
        columns = ("name", "chat", "type", "schedule", "max")
        self.tree = ttk.Treeview(tree_frame, columns=columns, show="headings", selectmode="browse", height=12)
        column_widths = self._tree_column_widths()
        headings = {
            "name": (self.t("名稱"), column_widths["name"]),
            "chat": (self.t("對話"), column_widths["chat"]),
            "type": (self.t("類型"), column_widths["type"]),
            "schedule": (self.t("排程規則"), column_widths["schedule"]),
            "max": (self.t("上限"), column_widths["max"]),
        }
        for col, (text, width) in headings.items():
            self.tree.heading(col, text=text)
            self.tree.column(col, width=width, minwidth=width, anchor="w", stretch=False)
        self.tree.grid(row=0, column=0, sticky="nsew")
        tree_scroll = SlimScrollbar(tree_frame, command=self.tree.yview, palette=p)
        tree_scroll.grid(row=0, column=1, sticky="ns")
        tree_xscroll = SlimScrollbar(
            tree_frame, command=self.tree.xview, palette=p, orient="horizontal"
        )
        tree_xscroll.grid(row=1, column=0, sticky="ew", pady=(4, 0))
        self.tree_scroll = tree_scroll
        self.tree_xscroll = tree_xscroll
        self.tree.configure(
            yscrollcommand=tree_scroll.set, xscrollcommand=self._on_tree_xview
        )
        self.tree.bind("<<TreeviewSelect>>", self._on_tree_select)

        job_buttons = ttk.Frame(left)
        job_buttons.grid(row=2, column=0, sticky="ew", pady=(8, 0))
        self.btn_job_add = ttk.Button(
            job_buttons, text=self.t("新增"), width=len(self.t("新增")) + 1, bootstyle="secondary-outline", command=self._add_job
        )
        self.btn_job_add.grid(row=0, column=0, padx=(0, 4))
        self.btn_job_dup = ttk.Button(
            job_buttons, text=self.t("複製"), width=len(self.t("複製")) + 1, bootstyle="secondary-outline", command=self._duplicate_job
        )
        self.btn_job_dup.grid(row=0, column=1, padx=(0, 4))
        self.btn_job_del = ttk.Button(
            job_buttons, text=self.t("刪除"), width=len(self.t("刪除")) + 1, bootstyle="danger-outline", command=self._delete_job
        )
        self.btn_job_del.grid(row=0, column=2, padx=(0, 12))
        self.btn_job_up = ttk.Button(job_buttons, text="↑", width=3, bootstyle="secondary-outline", command=lambda: self._move_job(-1))
        self.btn_job_up.grid(row=0, column=3, padx=(0, 4))
        self.btn_job_down = ttk.Button(job_buttons, text="↓", width=3, bootstyle="secondary-outline", command=lambda: self._move_job(1))
        self.btn_job_down.grid(row=0, column=4)

        # Right: notebook
        right = tk.Frame(top, bg=p["surface"], highlightbackground=p["border"], highlightthickness=1, bd=0, padx=10, pady=10)
        top.add(right, weight=3)
        right.grid_rowconfigure(0, weight=1)
        right.grid_columnconfigure(0, weight=1)
        self.notebook = ttk.Notebook(right)
        self.notebook.grid(row=0, column=0, sticky="nsew")
        self.tab_job = ttk.Frame(self.notebook, padding=8)
        self.tab_global = ttk.Frame(self.notebook, padding=8)
        self.notebook.add(self.tab_job, text=self.t("工作設定"))
        self.notebook.add(self.tab_global, text=self.t("全域設定"))
        self._build_job_tab()
        self._build_global_tab()

        # Bottom: log
        log_frame = ttk.Labelframe(body, text=self.t("執行日誌"), padding=8)
        body.add(log_frame, weight=1)
        log_frame.grid_rowconfigure(0, weight=1)
        log_frame.grid_columnconfigure(0, weight=1)
        self.log_text = tk.Text(
            log_frame,
            height=4,
            wrap="word",
            state="disabled",
            background=p["log_bg"],
            foreground=p["log_fg"],
            insertbackground=p["log_insert"],
            relief="flat",
            highlightbackground=p["border_soft"],
            highlightthickness=1,
            padx=8,
            pady=6,
            font=(LOG_FONT_FAMILY, max(6, self.font_size - 1)),
        )
        self.log_text.grid(row=0, column=0, sticky="nsew")
        log_scroll = SlimScrollbar(log_frame, command=self.log_text.yview, palette=p)
        log_scroll.grid(row=0, column=1, sticky="ns")
        self.log_text.configure(yscrollcommand=log_scroll.set)

        # Status bar
        status_bar = ttk.Frame(self.root, padding=(16, 4))
        status_bar.grid(row=3, column=0, sticky="ew")
        status_bar.grid_columnconfigure(0, weight=1)
        ttk.Label(status_bar, textvariable=self.status_var, style="Status.TLabel").grid(row=0, column=0, sticky="ew", ipady=2)

        self._lockable_widgets = [
            self.config_entry,
            self.btn_browse_cfg,
            self.btn_load,
            self.btn_save,
            self.btn_preview,
            self.btn_run,
            self.btn_watch,
            self.btn_check,
            self.btn_clear_history,
            self.btn_job_add,
            self.btn_job_dup,
            self.btn_job_del,
            self.btn_job_up,
            self.btn_job_down,
            self.btn_theme_light,
            self.btn_theme_dark,
            self.font_spin,
        ]
        self._tree_width_job = self.root.after_idle(self._flush_tree_width_refresh)

    # -- input helpers ----------------------------------------------------------

    def _attach_entry_assist(self, widget: ttk.Entry) -> None:
        """Keep native IME/paste behavior while adding explicit safe shortcuts."""
        widget.bind("<Control-a>", lambda _e, w=widget: self._select_all_entry(w))
        widget.bind("<Control-A>", lambda _e, w=widget: self._select_all_entry(w))
        widget.bind("<Control-v>", lambda _e, w=widget: self._paste_into_entry(w))
        widget.bind("<Control-V>", lambda _e, w=widget: self._paste_into_entry(w))
        widget.bind("<Shift-Insert>", lambda _e, w=widget: self._paste_into_entry(w))
        widget.bind("<Button-3>", lambda e, w=widget: self._show_entry_menu(e, w))

    def _entry_selection_bounds(self, widget: ttk.Entry) -> tuple[str, str] | None:
        try:
            return widget.index("sel.first"), widget.index("sel.last")
        except tk.TclError:
            return None

    def _select_all_entry(self, widget: ttk.Entry) -> str:
        try:
            widget.selection_range(0, "end")
            widget.icursor("end")
            widget.focus_set()
        except Exception:
            pass
        return "break"

    def _copy_entry_selection(self, widget: ttk.Entry) -> str:
        bounds = self._entry_selection_bounds(widget)
        if bounds is None:
            return "break"
        try:
            self.root.clipboard_clear()
            self.root.clipboard_append(widget.get(bounds[0], bounds[1]))
        except Exception:
            pass
        return "break"

    def _cut_entry_selection(self, widget: ttk.Entry) -> str:
        bounds = self._entry_selection_bounds(widget)
        if bounds is None:
            return "break"
        self._copy_entry_selection(widget)
        try:
            widget.delete(bounds[0], bounds[1])
        except Exception:
            pass
        return "break"

    def _paste_into_entry(self, widget: ttk.Entry) -> str:
        """Paste Unicode text from the clipboard, flattening line breaks."""
        text = ""
        for kind in ("UTF8_STRING", "STRING"):
            try:
                text = self.root.clipboard_get(type=kind)
                break
            except Exception:
                continue
        if not text:
            try:
                text = self.root.clipboard_get()
            except Exception:
                return "break"
        text = re.sub(r"[\r\n\t\x0b\x0c]+", " ", text)
        try:
            bounds = self._entry_selection_bounds(widget)
            if bounds is not None:
                widget.delete(bounds[0], bounds[1])
            widget.insert("insert", text)
            widget.icursor("insert")
            widget.focus_set()
        except Exception:
            pass
        return "break"

    def _show_entry_menu(self, event, widget: ttk.Entry) -> str:
        menu = tk.Menu(self.root, tearoff=0)
        menu.add_command(label=self.t("剪切"), command=lambda: self._cut_entry_selection(widget))
        menu.add_command(label=self.t("複製文字"), command=lambda: self._copy_entry_selection(widget))
        menu.add_command(label=self.t("貼上"), command=lambda: self._paste_into_entry(widget))
        menu.add_separator()
        menu.add_command(label=self.t("全選"), command=lambda: self._select_all_entry(widget))
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            try:
                menu.grab_release()
            except Exception:
                pass
        return "break"

    # -- font size / window -----------------------------------------------------

    def _on_font_size_var_changed(self, *_args: Any) -> None:
        if self._setting_font_var:
            return
        text = self.font_size_var.get().strip()
        try:
            size = int(text)
        except ValueError:
            return
        if not (FONT_SIZE_MIN <= size <= FONT_SIZE_MAX) or size == self.font_size:
            return
        if self._font_apply_job is not None:
            try:
                self.root.after_cancel(self._font_apply_job)
            except Exception:
                pass
        self._font_apply_job = self.root.after_idle(self._apply_pending_font_size)

    def _apply_pending_font_size(self) -> None:
        self._font_apply_job = None
        text = self.font_size_var.get().strip()
        try:
            size = int(text)
        except ValueError:
            return
        if FONT_SIZE_MIN <= size <= FONT_SIZE_MAX and size != self.font_size:
            self._apply_font_size(size)

    def _on_font_size_commit(self, _event: Any = None) -> str:
        if self._font_apply_job is not None:
            try:
                self.root.after_cancel(self._font_apply_job)
            except Exception:
                pass
            self._font_apply_job = None
        text = self.font_size_var.get().strip()
        try:
            size = clamp_font_size(int(text))
        except ValueError:
            size = self.font_size
        self._setting_font_var = True
        try:
            self.font_size_var.set(str(size))
        finally:
            self._setting_font_var = False
        if size != self.font_size:
            self._apply_font_size(size)
        return "break"

    def _apply_font_size(self, size: int, *, persist: bool = True) -> None:
        size = clamp_font_size(size)
        if size == self.font_size and not persist:
            return
        self.font_size = size
        if persist:
            save_font_size(UI_PREFS_FILE, size)
        self._setup_style()
        self._apply_tree_column_widths()
        msg_text = getattr(self, "msg_text", None)
        if msg_text is not None:
            try:
                msg_text.configure(font=(UI_FONT_FAMILY, size))
            except Exception:
                pass
        log_text = getattr(self, "log_text", None)
        if log_text is not None:
            try:
                log_text.configure(font=(LOG_FONT_FAMILY, max(6, size - 1)))
            except Exception:
                pass
        try:
            self.root.update_idletasks()
        except Exception:
            pass

    def _tree_column_widths(self) -> dict[str, int]:
        """Size job-list columns from actual job values and the current font."""
        normal = tkfont.Font(family=UI_FONT_FAMILY, size=self.font_size)
        bold = tkfont.Font(family=UI_FONT_FAMILY, size=self.font_size, weight="bold")

        def measure(text: str) -> int:
            return max(normal.measure(text), bold.measure(text))

        headers = (
            self.t("名稱"),
            self.t("對話"),
            self.t("類型"),
            self.t("排程規則"),
            self.t("上限"),
        )
        rows = [
            self._job_row_values(job, index)
            for index, job in enumerate(getattr(self, "jobs", []))
        ]

        def width_for(index: int, padding: int, minimum: int, cap: int = 520) -> int:
            values = [headers[index]]
            values.extend(row[index] for row in rows if len(row) > index)
            return min(cap, max(minimum, max(measure(v) for v in values) + padding))

        return {
            "name": width_for(0, 22, 72),
            "chat": width_for(1, 22, 60),
            "type": width_for(2, 18, 52),
            "schedule": width_for(3, 18, 86),
            "max": width_for(4, 16, 52, cap=90),
        }

    def _on_tree_xview(self, first: str, last: str) -> None:
        scrollbar = getattr(self, "tree_xscroll", None)
        if scrollbar is None:
            return
        scrollbar.set(first, last)
        try:
            needed = (float(last) - float(first)) < 0.995
            if needed:
                if not scrollbar.winfo_ismapped():
                    scrollbar.grid()
            else:
                scrollbar.grid_remove()
        except Exception:
            pass

    def _schedule_tree_width_refresh(self) -> None:
        if getattr(self, "_closing", False):
            return
        if self._tree_width_job is not None:
            return
        try:
            self._tree_width_job = self.root.after_idle(self._flush_tree_width_refresh)
        except Exception:
            self._tree_width_job = None

    def _flush_tree_width_refresh(self) -> None:
        self._tree_width_job = None
        self._apply_tree_column_widths()

    def _apply_tree_column_widths(self) -> None:
        tree = getattr(self, "tree", None)
        if tree is None:
            return
        try:
            widths = self._tree_column_widths()
            for col, width in widths.items():
                tree.column(col, width=width, minwidth=width, stretch=False)
            paned = getattr(self, "_top_paned", None)
            if paned is not None:
                desired = sum(widths.values()) + 46
                root_width = self.root.winfo_width()
                if root_width <= 1:
                    root_width = 1180
                max_left = max(300, root_width - 540)
                paned.sashpos(0, max(300, min(desired, max_left)))
        except Exception:
            pass

    def _on_root_configure(self, event) -> None:
        """Track window geometry changes without rebuilding layout on every move."""
        if event.widget is not self.root:
            return
        size = (int(event.width), int(event.height))
        if size != self._last_root_size:
            self._last_root_size = size
            if self._resize_apply_job is not None:
                try:
                    self.root.after_cancel(self._resize_apply_job)
                except Exception:
                    pass
            self._resize_apply_job = self.root.after(120, self._apply_tree_column_widths)
        pos = (int(event.x), int(event.y))
        if pos != self._last_root_pos:
            self._last_root_pos = pos
            self._schedule_move_refresh()

    def _schedule_move_refresh(self) -> None:
        """Coalesce move repaint requests and settle once dragging stops."""
        if getattr(self, "_closing", False):
            return
        if self._move_repaint_job is None:
            try:
                self._move_repaint_job = self.root.after_idle(self._flush_move_refresh)
            except Exception:
                self._move_repaint_job = None
        if self._move_settle_job is not None:
            try:
                self.root.after_cancel(self._move_settle_job)
            except Exception:
                pass
        try:
            self._move_settle_job = self.root.after(150, self._flush_move_settle)
        except Exception:
            self._move_settle_job = None

    def _flush_move_refresh(self) -> None:
        self._move_repaint_job = None
        if getattr(self, "_closing", False):
            return
        try:
            # Process only pending idle work (no geometry/layout rebuild) and
            # ask Windows to repaint the top-level window and every child.
            self.root.update_idletasks()
            left = getattr(self, "_left_panel", None)
            if left is not None:
                left.update_idletasks()
            tree = getattr(self, "tree", None)
            if tree is not None:
                tree.update_idletasks()
            force_native_window_refresh(self.root)
            self._move_refresh_count += 1
        except Exception:
            pass

    def _flush_move_settle(self) -> None:
        self._move_settle_job = None
        if self._move_repaint_job is not None:
            try:
                self.root.after_cancel(self._move_repaint_job)
            except Exception:
                pass
            self._move_repaint_job = None
        self._flush_move_refresh()

    def _report_callback_exception(self, exc, value, tb) -> None:
        details = "".join(traceback.format_exception(exc, value, tb))
        write_gui_error_log(details)
        try:
            messagebox.showerror(
                self.t("程式錯誤"),
                self.t("發生未預期的錯誤，詳細資訊已寫入 logs/gui_error.log。"),
            )
        except Exception:
            pass

    def _on_language_change(self, _event: Any = None) -> None:
        if self._busy():
            self.lang_var.set(LANG_DISPLAY[self.lang])
            return
        new_lang = LANG_BY_DISPLAY.get(self.lang_var.get())
        if not new_lang or new_lang == self.lang:
            self.lang_var.set(LANG_DISPLAY[self.lang])
            return
        ctype_code = self._chat_type_code(self.chat_type_var.get(), self.lang)
        kind_code = self._schedule_kind_code(self.sched_kind_var.get(), self.lang)
        old_msg_text = self.msg_text.get("1.0", "end-1c") if hasattr(self, "msg_text") else ""
        old_log = self.log_text.get("1.0", "end-1c") if hasattr(self, "log_text") else ""
        current_tab = 0
        try:
            current_tab = self.notebook.index("current")
        except Exception:
            pass
        self.lang = new_lang
        save_language(UI_PREFS_FILE, new_lang)
        self.lang_var.set(LANG_DISPLAY[new_lang])
        self.chat_type_var.set(chat_type_label(new_lang, ctype_code))
        self.sched_kind_var.set(schedule_kind_label(new_lang, kind_code))
        self._build_ui()
        self._finish_ui_rebuild(old_msg_text, old_log, current_tab, kind_code)

    def _set_theme(self, theme: str) -> None:
        if theme not in THEMES or theme == self.theme or self._busy():
            return
        kind_code = self._schedule_kind_code(self.sched_kind_var.get(), self.lang)
        old_msg_text = self.msg_text.get("1.0", "end-1c") if hasattr(self, "msg_text") else ""
        old_log = self.log_text.get("1.0", "end-1c") if hasattr(self, "log_text") else ""
        current_tab = 0
        try:
            current_tab = self.notebook.index("current")
        except Exception:
            pass
        self.theme = theme
        self.palette = get_palette(theme)
        save_theme(UI_PREFS_FILE, theme)
        self._setup_style()
        self._build_ui()
        self._finish_ui_rebuild(old_msg_text, old_log, current_tab, kind_code)

    def _finish_ui_rebuild(self, old_msg_text: str, old_log: str, current_tab: int, kind_code: str) -> None:
        self.notebook.select(current_tab)
        self._refresh_tree(select_index=self.current_index)
        if self.current_index is not None:
            self._select_tree_index(self.current_index)
        self._set_msg_text(old_msg_text)
        self._update_msg_mode_widgets()
        self._update_msg_info()
        self._show_schedule_frame(kind_code)
        self._on_weekday_toggle()
        self.log_text.configure(state="normal")
        self.log_text.delete("1.0", "end")
        self.log_text.insert("1.0", old_log)
        self.log_text.configure(state="disabled")
        self._set_busy_ui(self._busy(), watch=self.watch_active)
        if self.watch_active:
            self._set_status(self.t("自動排程進行中（按「停止自動排程」結束）"))
        elif self.config_path:
            self._set_status(
                self.t(
                    "就緒｜設定檔：{name}｜工作 {n} 筆",
                    name=self.config_path.name,
                    n=len(self.jobs),
                )
            )
        else:
            self._set_status(self.t("就緒"))
        self.root.title(
            self.t("Telegram 排程訊息管理")
            + (f" — {self.config_path.name}" if self.config_path else "")
        )

    def _build_job_tab(self) -> None:
        tab = self.tab_job
        tab.grid_columnconfigure(1, weight=1)
        tab.grid_columnconfigure(4, weight=1)
        tab.grid_rowconfigure(2, weight=1, minsize=150)

        row = ttk.Frame(tab)
        row.grid(row=0, column=0, columnspan=6, sticky="ew")
        ttk.Label(row, text=self.t("名稱")).grid(row=0, column=0, sticky="w")
        self.name_entry = ttk.Entry(row, textvariable=self.name_var, width=22)
        self.name_entry.grid(row=0, column=1, sticky="w", padx=(4, 12))
        ttk.Label(row, text=self.t("對話類型")).grid(row=0, column=2, sticky="w")
        self.chat_type_combo = ttk.Combobox(
            row,
            textvariable=self.chat_type_var,
            values=[chat_type_label(self.lang, code) for code, _label in CHAT_TYPE_DISPLAY],
            state="readonly",
            width=16,
        )
        self.chat_type_combo.grid(row=0, column=3, sticky="w", padx=(4, 12))
        ttk.Label(row, text=self.t("最多保留")).grid(row=0, column=4, sticky="e")
        ttk.Spinbox(row, from_=0, to=100, textvariable=self.max_pending_var, width=5).grid(row=0, column=5, sticky="w", padx=(4, 0))

        chat_row = ttk.Frame(tab)
        chat_row.grid(row=1, column=0, columnspan=6, sticky="ew", pady=(8, 0))
        chat_row.grid_columnconfigure(1, weight=1)
        ttk.Label(chat_row, text=self.t("對話")).grid(row=0, column=0, sticky="w")
        self.chat_entry = ttk.Entry(chat_row, textvariable=self.chat_var)
        self.chat_entry.grid(row=0, column=1, sticky="ew", padx=(4, 8))
        self._attach_entry_assist(self.name_entry)
        self._attach_entry_assist(self.chat_entry)
        ttk.Label(chat_row, text=self.t("（需與 Telegram 顯示名稱完全一致）"), style="Hint.TLabel").grid(row=0, column=2, sticky="w")

        # Message group
        msg_lf = ttk.LabelFrame(tab, text=self.t("訊息內容"), padding=6)
        msg_lf.grid(row=2, column=0, columnspan=6, sticky="nsew", pady=(8, 0))
        msg_lf.grid_columnconfigure(0, weight=1)
        msg_lf.grid_rowconfigure(2, weight=1)

        msg_mode_row = ttk.Frame(msg_lf)
        msg_mode_row.grid(row=0, column=0, sticky="ew")
        ttk.Radiobutton(
            msg_mode_row,
            text=self.t("直接輸入"),
            variable=self.msg_mode_var,
            value="text",
            command=self._on_mode_change,
        ).grid(row=0, column=0, padx=(0, 12))
        ttk.Radiobutton(
            msg_mode_row,
            text=self.t("讀取文字檔（message_file）"),
            variable=self.msg_mode_var,
            value="file",
            command=self._on_mode_change,
        ).grid(row=0, column=1, padx=(0, 12))
        self.msg_info_label = ttk.Label(msg_mode_row, textvariable=self.msg_info_var, style="Hint.TLabel")
        self.msg_info_label.grid(row=0, column=2, sticky="e")
        msg_mode_row.grid_columnconfigure(2, weight=1)

        file_row = ttk.Frame(msg_lf)
        file_row.grid(row=1, column=0, sticky="ew", pady=(4, 4))
        file_row.grid_columnconfigure(0, weight=1)
        self.msg_file_entry = ttk.Entry(file_row, textvariable=self.msg_file_var)
        self.msg_file_entry.grid(row=0, column=0, sticky="ew")
        self.btn_msg_file = ttk.Button(file_row, text=self.t("瀏覽…"), bootstyle="secondary-outline", command=self._browse_message_file)
        self.btn_msg_file.grid(row=0, column=1, padx=(6, 0))

        text_frame = ttk.Frame(msg_lf)
        text_frame.grid(row=2, column=0, sticky="nsew")
        text_frame.grid_rowconfigure(0, weight=1)
        text_frame.grid_columnconfigure(0, weight=1)
        self.msg_text = tk.Text(
            text_frame,
            height=6,
            wrap="word",
            undo=True,
            relief="flat",
            borderwidth=0,
            background=self.ui_colors["field_bg"],
            foreground=self.ui_colors["field_fg"],
            insertbackground=self.ui_colors["field_fg"],
            highlightbackground=self.ui_colors["field_border"],
            highlightcolor=self.ui_colors["accent"],
            highlightthickness=1,
            selectbackground=self.ui_colors["accent"],
            selectforeground="#ffffff",
        )
        self.msg_text.grid(row=0, column=0, sticky="nsew")
        msg_scroll = SlimScrollbar(text_frame, command=self.msg_text.yview, palette=self.ui_colors)
        msg_scroll.grid(row=0, column=1, sticky="ns")
        self.msg_text.configure(yscrollcommand=msg_scroll.set)
        self.msg_text.bind("<<Modified>>", self._on_msg_text_modified)

        # Schedule group
        sched_lf = ttk.LabelFrame(tab, text=self.t("排程時間"), padding=6)
        sched_lf.grid(row=3, column=0, columnspan=6, sticky="ew", pady=(8, 0))
        sched_lf.grid_columnconfigure(1, weight=1)
        ttk.Label(sched_lf, text=self.t("規則類型")).grid(row=0, column=0, sticky="w")
        self.sched_kind_combo = ttk.Combobox(
            sched_lf,
            textvariable=self.sched_kind_var,
            values=[schedule_kind_label(self.lang, code) for code, _label in SCHEDULE_KIND_DISPLAY],
            state="readonly",
            width=22,
        )
        self.sched_kind_combo.grid(row=0, column=1, sticky="w", padx=(6, 0))
        self.sched_kind_combo.bind("<<ComboboxSelected>>", self._on_sched_kind_change)

        self.sched_container = ttk.Frame(sched_lf)
        self.sched_container.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(8, 0))
        self.sched_container.grid_columnconfigure(0, weight=1)

        # times frame
        self.times_frame = ttk.Frame(self.sched_container)
        self.times_frame.grid_columnconfigure(1, weight=1)
        ttk.Label(self.times_frame, text=self.t("時間（HH:MM）")).grid(row=0, column=0, sticky="w")
        ttk.Entry(self.times_frame, textvariable=self.times_var).grid(row=0, column=1, sticky="ew", padx=(6, 0))
        ttk.Label(self.times_frame, text=self.t("多個時間以逗號分隔，例如 00:00, 12:00"), style="Hint.TLabel").grid(
            row=1, column=0, columnspan=2, sticky="w", pady=(2, 4)
        )
        wd_row = ttk.Frame(self.times_frame)
        wd_row.grid(row=2, column=0, columnspan=2, sticky="w")
        ttk.Checkbutton(
            wd_row,
            text=self.t("限制星期"),
            variable=self.weekdays_enabled_var,
            command=self._on_weekday_toggle,
        ).grid(row=0, column=0, padx=(0, 10))
        self.weekday_checks: list[ttk.Checkbutton] = []
        for i, (code, label) in enumerate(WEEKDAY_OPTIONS):
            cb = ttk.Checkbutton(wd_row, text=weekday_label(self.lang, code), variable=self.weekday_vars[code])
            cb.grid(row=0, column=i + 1, padx=(0, 6))
            self.weekday_checks.append(cb)
        date_row = ttk.Frame(self.times_frame)
        date_row.grid(row=3, column=0, columnspan=2, sticky="ew", pady=(6, 0))
        ttk.Label(date_row, text=self.t("開始日期（選填）")).grid(row=0, column=0, sticky="w")
        ttk.Entry(date_row, textvariable=self.times_start_var, width=12).grid(row=0, column=1, sticky="w", padx=(4, 12))
        ttk.Label(date_row, text=self.t("結束日期（選填）")).grid(row=0, column=2, sticky="w")
        ttk.Entry(date_row, textvariable=self.times_end_var, width=12).grid(row=0, column=3, sticky="w", padx=(4, 0))
        ttk.Label(date_row, text="YYYY-MM-DD", style="Hint.TLabel").grid(row=0, column=4, sticky="w", padx=(8, 0))

        # interval frame
        self.interval_frame = ttk.Frame(self.sched_container)
        self.interval_frame.grid_columnconfigure(1, weight=1)
        int_row = ttk.Frame(self.interval_frame)
        int_row.grid(row=0, column=0, columnspan=2, sticky="ew")
        ttk.Label(int_row, text=self.t("每")).grid(row=0, column=0, sticky="w")
        ttk.Spinbox(int_row, from_=1, to=1440, textvariable=self.every_minutes_var, width=6).grid(row=0, column=1, padx=4)
        ttk.Label(int_row, text=self.t("分鐘；每日")).grid(row=0, column=2, sticky="w")
        ttk.Entry(int_row, textvariable=self.active_start_var, width=8).grid(row=0, column=3, padx=4)
        ttk.Label(int_row, text=self.t("至")).grid(row=0, column=4, sticky="w")
        ttk.Entry(int_row, textvariable=self.active_end_var, width=8).grid(row=0, column=5, padx=4)
        ttk.Label(int_row, text=self.t("HH:MM，結束可填 24:00"), style="Hint.TLabel").grid(row=0, column=6, sticky="w", padx=(6, 0))
        int_date_row = ttk.Frame(self.interval_frame)
        int_date_row.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(6, 0))
        ttk.Label(int_date_row, text=self.t("開始日期（選填）")).grid(row=0, column=0, sticky="w")
        ttk.Entry(int_date_row, textvariable=self.interval_start_var, width=12).grid(row=0, column=1, sticky="w", padx=(4, 12))
        ttk.Label(int_date_row, text=self.t("結束日期（選填）")).grid(row=0, column=2, sticky="w")
        ttk.Entry(int_date_row, textvariable=self.interval_end_var, width=12).grid(row=0, column=3, sticky="w", padx=(4, 0))
        ttk.Label(int_date_row, text="YYYY-MM-DD", style="Hint.TLabel").grid(row=0, column=4, sticky="w", padx=(8, 0))

        # once frame
        self.once_frame = ttk.Frame(self.sched_container)
        self.once_frame.grid_columnconfigure(1, weight=1)
        ttk.Label(self.once_frame, text=self.t("日期時間")).grid(row=0, column=0, sticky="w")
        ttk.Entry(self.once_frame, textvariable=self.once_var).grid(row=0, column=1, sticky="ew", padx=(6, 0))
        ttk.Label(
            self.once_frame,
            text=self.t("格式 YYYY-MM-DD HH:MM（本地時間）；多筆請用分號分隔"),
            style="Hint.TLabel",
        ).grid(row=1, column=0, columnspan=2, sticky="w", pady=(2, 0))

        btn_row = ttk.Frame(tab)
        btn_row.grid(row=4, column=0, columnspan=6, sticky="ew", pady=(8, 0))
        self.btn_apply_job = ttk.Button(btn_row, text=self.t("套用此工作"), bootstyle="primary", command=self._apply_button_clicked)
        self.btn_apply_job.grid(row=0, column=0, padx=(0, 6))
        self.btn_reload_job = ttk.Button(btn_row, text=self.t("重新載入此工作"), bootstyle="secondary-outline", command=self._reload_job_clicked)
        self.btn_reload_job.grid(row=0, column=1, padx=(0, 10))
        ttk.Label(btn_row, text=self.t("執行或儲存設定時會自動套用目前編輯內容"), style="Hint.TLabel").grid(row=0, column=2, sticky="w")

        for child in (self.msg_text,):
            child.configure(font=(UI_FONT_FAMILY, self.font_size))

    def _build_global_tab(self) -> None:
        tab = self.tab_global
        tab.grid_columnconfigure(1, weight=1)
        general = ttk.LabelFrame(tab, text=self.t("一般設定"), padding=10)
        general.grid(row=0, column=0, sticky="ew")
        general.grid_columnconfigure(1, weight=1)
        rows = [
            ("時區（IANA 名稱）", self.timezone_var, "Asia/Hong_Kong"),
            ("最小提前量（秒）", self.min_lead_var, "例如 120；太接近現在的時間會被略過"),
        ("自動排程間隔（秒）", self.watch_interval_var, "每隔幾秒重新檢查並補上排程"),
            ("狀態檔（state.json）", self.state_file_var, "相對於設定檔資料夾"),
            ("日誌資料夾", self.log_dir_var, "失敗截圖與 tg_sched.log 所在位置"),
        ]
        for i, (label, var, hint) in enumerate(rows):
            ttk.Label(general, text=self.t(label)).grid(row=i, column=0, sticky="w", pady=3)
            ttk.Entry(general, textvariable=var).grid(row=i, column=1, sticky="ew", padx=(8, 8), pady=3)
            ttk.Label(general, text=self.t(hint), style="Hint.TLabel").grid(row=i, column=2, sticky="w", pady=3)

        win_lf = ttk.LabelFrame(tab, text=self.t("Telegram 視窗"), padding=10)
        win_lf.grid(row=1, column=0, sticky="ew", pady=(10, 0))
        win_row = ttk.Frame(win_lf)
        win_row.grid(row=0, column=0, sticky="w")
        for i, (label, var) in enumerate(
            [("X", self.win_x_var), ("Y", self.win_y_var), ("寬度", self.win_w_var), ("高度", self.win_h_var)]
        ):
            ttk.Label(win_row, text=self.t(label)).grid(row=0, column=i * 2, sticky="w", padx=(0 if i == 0 else 10, 4))
            ttk.Entry(win_row, textvariable=var, width=7).grid(row=0, column=i * 2 + 1, sticky="w")
        ttk.Checkbutton(win_lf, text=self.t("操作後還原 Telegram 視窗位置與大小"), variable=self.win_restore_var).grid(
            row=1, column=0, sticky="w", pady=(8, 0)
        )
        ttk.Label(
            win_lf,
            text=self.t("視窗至少 1200x800，建議 1500x1000；建立排程或自動排程期間請勿移動 Telegram 視窗。"),
            style="Hint.TLabel",
        ).grid(row=2, column=0, sticky="w", pady=(4, 0))

        about = ttk.LabelFrame(tab, text=self.t("說明"), padding=10)
        about.grid(row=2, column=0, sticky="ew", pady=(10, 0))
        ttk.Label(
            about,
            text=(
                self.t(
                    "• Telegram 原生排程是一次性的，重複規則由本工具展開並建立多筆原生排程。\n"
                    "• 每個對話最多 100 則待發排程；「自動排程」會定時補滿空出的名額。\n"
                    "• 「立即建立排程」與「自動排程」會實際操作已登入的 Telegram Desktop，期間請保持桌面解鎖。\n"
                    "• 「查看排程數」只讀取設定中對話的已排程數量，不會建立或刪除訊息。"
                )
            ),
            justify="left",
        ).grid(row=0, column=0, sticky="w")

    # -- config load/save -------------------------------------------------------

    def _append_log(self, text: str) -> None:
        if not text:
            return
        self.log_text.configure(state="normal")
        self.log_text.insert("end", text.rstrip("\n") + "\n")
        # keep memory reasonable
        try:
            lines = int(self.log_text.index("end-1c").split(".")[0])
            if lines > 4000:
                self.log_text.delete("1.0", f"{lines - 3000}.0")
        except Exception:
            pass
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

    def _log(self, text: str) -> None:
        stamp = time.strftime("%H:%M:%S")
        self._append_log(f"[{stamp}] {text}")

    def _set_status(self, text: str) -> None:
        self.status_var.set(text)

    def _clear_pause_flag(self) -> None:
        try:
            if self._pause_flag.exists():
                self._pause_flag.unlink()
        except OSError:
            pass

    MOUSE_IDLE_SECONDS = 5.0

    def _current_cursor_pos(self) -> tuple[int, int] | None:
        try:
            import ctypes
            from ctypes import wintypes

            point = wintypes.POINT()
            if ctypes.windll.user32.GetCursorPos(ctypes.byref(point)):
                return int(point.x), int(point.y)
        except Exception:
            pass
        try:
            return int(self.root.winfo_pointerx()), int(self.root.winfo_pointery())
        except Exception:
            return None

    def _read_auto_cursor(self) -> tuple[int, int, float] | None:
        try:
            raw = self._auto_cursor_file.read_text(encoding="utf-8").strip()
            parts = raw.split(",")
            if len(parts) == 3:
                return int(parts[0]), int(parts[1]), float(parts[2])
        except (OSError, ValueError):
            pass
        return None

    def _clear_auto_cursor_file(self) -> None:
        try:
            if self._auto_cursor_file.exists():
                self._auto_cursor_file.unlink()
        except OSError:
            pass

    def _begin_mouse_guard(self) -> None:
        self._clear_pause_flag()
        self._clear_auto_cursor_file()
        self._last_cursor_pos = self._current_cursor_pos()
        self._last_user_move_time = time.monotonic()
        self._auto_cursor_consumed = None
        self._auto_started = False
        self._mouse_paused = False

    def _update_mouse_pause(self, *, active_override: bool | None = None) -> None:
        if getattr(self, "_closing", False):
            self._clear_pause_flag()
            return
        if active_override is None:
            active = (
                self._busy()
                and self.action_name in ("run", "watch")
                and not self.stop_event.is_set()
            )
        else:
            active = active_override
        if not active:
            self._clear_pause_flag()
            if self._mouse_paused:
                self._mouse_paused = False
            return
        now = time.monotonic()
        pos = self._current_cursor_pos()
        auto = self._read_auto_cursor()
        if self._last_cursor_pos is not None and pos is not None and pos != self._last_cursor_pos:
            internal = False
            if (
                auto is not None
                and pos == (auto[0], auto[1])
                and abs(time.time() - auto[2]) < 2.0
                and self._auto_cursor_consumed != auto
            ):
                self._auto_cursor_consumed = auto
                internal = True
            if not internal:
                self._last_user_move_time = now
        self._last_cursor_pos = pos
        try:
            if now - self._last_user_move_time >= self.MOUSE_IDLE_SECONDS:
                self._clear_pause_flag()
                if self._mouse_paused:
                    self._mouse_paused = False
                    if self._auto_started:
                        self._log(self.t("滑鼠已停止移動 5 秒，繼續自動化"))
                        self._set_status(self.t("已繼續自動化"))
                    else:
                        self._auto_started = True
                        self._log(self.t("滑鼠已停止移動 5 秒，開始自動化"))
                        self._set_status(self.t("已繼續自動化"))
                    self.busy_label.configure(text=self.t("背景執行中…"))
            else:
                self._pause_flag.write_text("paused\n", encoding="utf-8")
                if not self._mouse_paused:
                    self._mouse_paused = True
                    if self._auto_started:
                        self._log(
                            self.t(
                                "偵測到滑鼠移動，已暫停自動化；停止移動 5 秒後自動繼續"
                            )
                        )
                        self._set_status(
                            self.t("已暫停自動化：滑鼠移動中，停止移動 5 秒後自動繼續")
                        )
                    else:
                        self._log(
                            self.t("已暫停自動化：等待滑鼠停止移動 5 秒後開始")
                        )
                        self._set_status(
                            self.t("等待滑鼠停止移動 5 秒後自動開始")
                        )
                    self.busy_label.configure(
                        text=self.t("等待滑鼠停止移動 5 秒…")
                    )
        except Exception:
            pass

    def _wait_for_mouse_resume(self) -> None:
        """Thread-side wait used between watch cycles."""
        while not self.stop_event.is_set() and self._pause_flag.exists():
            time.sleep(0.15)

    def clear_history(self) -> None:
        if self._busy():
            return
        cfg = self.raw_config
        base_dir = self.config_path.parent
        log_dir = resolve_path(base_dir, cfg.get("log_dir", "logs"))
        state_file = resolve_path(base_dir, cfg.get("state_file", "state.json"))
        if not messagebox.askyesno(
            self.t("清除歷史記錄"),
            self.t(
                "這會清除本程式的執行日誌、logs 目錄中的 *.log 檔案，並重置已建立排程紀錄（state.json）。\n\n已建立在 Telegram 的排程訊息不會被刪除，但本工具會忘記這些紀錄，下次執行可能重複建立相同時段。\n\n確定要清除嗎？"
            ),
        ):
            return
        errors: list[str] = []
        self.log_text.configure(state="normal")
        self.log_text.delete("1.0", "end")
        self.log_text.configure(state="disabled")
        if log_dir.exists():
            for path in sorted(log_dir.glob("*.log")):
                try:
                    path.unlink()
                except OSError as exc:
                    errors.append(f"{path.name}: {exc}")
        try:
            Ledger(state_file).save()
        except Exception as exc:
            errors.append(f"{state_file.name}: {exc}")
        if errors:
            error_text = "; ".join(errors)
            self._log(self.t("清除歷史記錄時發生錯誤：{error}", error=error_text))
            self._set_status(self.t("清除歷史記錄失敗"))
            messagebox.showerror(
                self.t("清除歷史記錄"),
                self.t("清除歷史記錄時發生錯誤：{error}", error=error_text),
            )
            return
        self._log(
            self.t("歷史記錄已清除（執行日誌、日誌檔與已建立排程紀錄）")
        )
        self._set_status(self.t("已清除歷史記錄"))
        messagebox.showinfo(
            self.t("清除歷史記錄"), self.t("歷史記錄已清除。")
        )

    def _browse_config(self) -> None:
        initial = self.config_path.parent if self.config_path else SCRIPT_DIR
        path = filedialog.askopenfilename(
            title=self.t("選擇設定檔"),
            initialdir=str(initial),
            filetypes=[(self.t("JSON 設定檔"), "*.json"), (self.t("所有檔案"), "*.*")],
        )
        if path:
            self.config_path_var.set(str(Path(path).resolve()))
            self._load_config_file()

    def _load_config_file(self, initial: bool = False) -> bool:
        if self.worker is not None and self.worker.is_alive():
            return False
        raw_path = self.config_path_var.get().strip()
        if not raw_path:
            if not initial:
                messagebox.showerror(self.t("設定檔"), self.t("請輸入設定檔路徑。"))
            return False
        path = Path(raw_path).expanduser()
        if not path.is_absolute():
            path = (Path.cwd() / path).resolve()
        try:
            text = path.read_text(encoding="utf-8-sig")
            raw = json.loads(text)
            prepare_config(raw, path.parent)
        except Exception as exc:
            self._log(self.t("載入設定失敗：{error}", error=exc))
            if not initial:
                messagebox.showerror(self.t("載入設定失敗"), self._localized_error(exc))
            else:
                self._set_status(self.t("尚未載入設定"))
            return False

        self.config_path = path
        self.config_path_var.set(str(path))
        self.raw_config = raw
        self._populate_global_fields(raw)
        self.jobs = copy.deepcopy(raw.get("jobs") or [])
        self.current_index = None
        self._refresh_tree(select_index=0)
        if self.jobs:
            self.current_index = 0
            self._load_job(0)
        self.root.title(f"{self.t('Telegram 排程訊息管理')} — {path.name}")
        self._log(self.t("已載入設定檔：{path}（{count} 個工作）", path=path, count=len(self.jobs)))
        self._set_status(
            self.t("就緒｜設定檔：{name}｜工作 {n} 筆", name=path.name, n=len(self.jobs))
        )
        return True

    def _populate_global_fields(self, raw: dict[str, Any]) -> None:
        gw = raw.get("window") or {}
        self.timezone_var.set(raw.get("timezone") or "")
        self.min_lead_var.set(str(raw.get("min_lead_seconds", 120)))
        self.watch_interval_var.set(str(raw.get("watch_interval_seconds", 300)))
        self.state_file_var.set(str(raw.get("state_file", "state.json")))
        self.log_dir_var.set(str(raw.get("log_dir", "logs")))
        self.win_x_var.set(str(gw.get("x", 100)))
        self.win_y_var.set(str(gw.get("y", 100)))
        self.win_w_var.set(str(gw.get("width", 1500)))
        self.win_h_var.set(str(gw.get("height", 1000)))
        self.win_restore_var.set(bool(gw.get("restore", True)))

    def _parse_int_field(self, text: str, name: str, minimum: int, maximum: int) -> int:
        try:
            value = int(str(text).strip())
        except ValueError as exc:
            raise ConfigError(self.t("「{name}」必須是整數", name=self.t(name))) from exc
        if value < minimum or value > maximum:
            raise ConfigError(
                self.t(
                    "「{name}」必須在 {minimum} 到 {maximum} 之間",
                    name=self.t(name),
                    minimum=minimum,
                    maximum=maximum,
                )
            )
        return value

    def _collect_global_raw(self) -> dict[str, Any]:
        tz = self.timezone_var.get().strip()
        raw: dict[str, Any] = {
            "timezone": tz or None,
            "window": {
                "x": self._parse_int_field(self.win_x_var.get(), "視窗 X", 0, 10000),
                "y": self._parse_int_field(self.win_y_var.get(), "視窗 Y", 0, 10000),
                "width": self._parse_int_field(self.win_w_var.get(), "視窗寬度", 1000, 4000),
                "height": self._parse_int_field(self.win_h_var.get(), "視窗高度", 700, 2500),
                "restore": bool(self.win_restore_var.get()),
            },
            "min_lead_seconds": self._parse_int_field(self.min_lead_var.get(), "最小提前量（秒）", 0, 86400),
            "watch_interval_seconds": self._parse_int_field(self.watch_interval_var.get(), "自動排程間隔（秒）", 5, 86400),
            "state_file": self.state_file_var.get().strip(),
            "log_dir": self.log_dir_var.get().strip(),
            "jobs": copy.deepcopy(self.jobs),
        }
        return raw

    def _validate_current_raw(self) -> dict[str, Any]:
        raw = self._collect_global_raw()
        if not raw["state_file"]:
            raise ConfigError(self.t("「狀態檔」不能是空的"))
        if not raw["log_dir"]:
            raise ConfigError(self.t("「日誌資料夾」不能是空的"))
        prepare_config(raw, self.config_path.parent)
        return raw

    def _save_config(self, *, show_errors: bool = True) -> bool:
        if self.current_index is not None:
            try:
                self._apply_editor(show_errors=show_errors)
            except ConfigError:
                return False
        try:
            raw = self._validate_current_raw()
        except ConfigError as exc:
            self._log(self.t("設定錯誤：{error}", error=exc))
            if show_errors:
                messagebox.showerror(self.t("設定錯誤"), self._localized_error(exc))
            return False
        path = self.config_path
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp_name = tempfile.mkstemp(prefix=".config-", suffix=".json", dir=str(path.parent))
            try:
                with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
                    json.dump(raw, handle, ensure_ascii=False, indent=2)
                    handle.write("\n")
                os.replace(tmp_name, path)
            except Exception:
                try:
                    os.unlink(tmp_name)
                except OSError:
                    pass
                raise
        except Exception as exc:
            self._log(self.t("儲存設定失敗：{error}", error=exc))
            if show_errors:
                messagebox.showerror(self.t("儲存設定失敗"), self._localized_error(exc))
            return False
        self.raw_config = copy.deepcopy(raw)
        self._log(self.t("設定已儲存：{path}", path=path))
        self._set_status(self.t("設定已儲存｜{name}", name=path.name))
        return True

    def _save_config_clicked(self) -> None:
        if self._save_config():
            messagebox.showinfo(self.t("已儲存"), self.t("設定已儲存到：\n{path}", path=self.config_path))

    # -- job list ---------------------------------------------------------------

    def _job_row_values(self, job: dict[str, Any], index: int) -> tuple[str, ...]:
        name = str(job.get("name") or f"job-{index + 1}")
        chat = str(job.get("chat") or self.t("（未設定）"))
        raw_ctype = str(job.get("chat_type", "any"))
        if raw_ctype in CHAT_TYPE_LABEL:
            ctype = chat_type_label(self.lang, raw_ctype)
        else:
            ctype = raw_ctype
        sched = self._schedule_display(job.get("schedule"))
        max_pending = str(job.get("max_pending", 100))
        return (name, chat, ctype, sched, max_pending)

    def _refresh_tree(self, select_index: int | None = None) -> None:
        self._updating_tree = True
        try:
            for item in self.tree.get_children():
                self.tree.delete(item)
            for i, job in enumerate(self.jobs):
                self.tree.insert("", "end", iid=str(i), values=self._job_row_values(job, i))
            if select_index is not None and 0 <= select_index < len(self.jobs):
                self.tree.selection_set(str(select_index))
                self.tree.focus(str(select_index))
                self.tree.see(str(select_index))
        finally:
            self._updating_tree = False
        self._schedule_tree_width_refresh()

    def _update_tree_item(self, index: int) -> None:
        if 0 <= index < len(self.jobs) and self.tree.exists(str(index)):
            self.tree.item(str(index), values=self._job_row_values(self.jobs[index], index))
            self._schedule_tree_width_refresh()

    def _select_tree_index(self, index: int) -> None:
        self._updating_tree = True
        try:
            self.tree.selection_set(str(index))
            self.tree.focus(str(index))
            self.tree.see(str(index))
        finally:
            self._updating_tree = False

    def _on_tree_select(self, _event: Any = None) -> None:
        if self._loading or self._updating_tree:
            return
        selection = self.tree.selection()
        if not selection:
            return
        new_index = int(selection[0])
        if new_index == self.current_index:
            return
        if self.current_index is not None:
            try:
                self._apply_editor(show_errors=True)
            except ConfigError:
                self._select_tree_index(self.current_index)
                return
        self.current_index = new_index
        self._load_job(new_index)
        self._set_status(self.t("正在編輯：{name}", name=self.name_var.get() or self.t("(未命名)")))

    def _add_job(self) -> None:
        if self._busy():
            return
        if self.current_index is not None:
            try:
                self._apply_editor(show_errors=True)
            except ConfigError:
                return
        self.jobs.append(make_default_job(len(self.jobs) + 1))
        new_index = len(self.jobs) - 1
        self.current_index = new_index
        self._refresh_tree(select_index=new_index)
        self._load_job(new_index)
        self._set_status(self.t("已新增工作，請填寫內容後儲存"))

    def _duplicate_job(self) -> None:
        if self._busy() or self.current_index is None:
            return
        try:
            self._apply_editor(show_errors=True)
        except ConfigError:
            return
        clone = copy.deepcopy(self.jobs[self.current_index])
        clone["name"] = self.t("{name} 複製", name=clone.get("name") or "job")
        self.jobs.append(clone)
        new_index = len(self.jobs) - 1
        self.current_index = new_index
        self._refresh_tree(select_index=new_index)
        self._load_job(new_index)
        self._set_status(self.t("已複製工作"))

    def _delete_job(self) -> None:
        if self._busy() or self.current_index is None:
            return
        if len(self.jobs) <= 1:
            messagebox.showinfo(self.t("刪除工作"), self.t("至少需要保留一個工作。"))
            return
        name = str(self.jobs[self.current_index].get("name") or f"job-{self.current_index + 1}")
        if not messagebox.askyesno(self.t("刪除工作"), self.t("確定要刪除工作「{name}」？", name=name)):
            return
        self.jobs.pop(self.current_index)
        new_index = min(self.current_index, len(self.jobs) - 1)
        self.current_index = new_index
        self._refresh_tree(select_index=new_index)
        self._load_job(new_index)
        self._set_status(self.t("已刪除工作（尚未儲存）"))

    def _move_job(self, delta: int) -> None:
        if self._busy() or self.current_index is None:
            return
        try:
            self._apply_editor(show_errors=True)
        except ConfigError:
            return
        target = self.current_index + delta
        if target < 0 or target >= len(self.jobs):
            return
        self.jobs[self.current_index], self.jobs[target] = self.jobs[target], self.jobs[self.current_index]
        self.current_index = target
        self._refresh_tree(select_index=target)
        self._set_status(self.t("工作已移到第 {pos} 位", pos=target + 1))

    # -- job editor -------------------------------------------------------------

    def _load_job(self, index: int) -> None:
        if not (0 <= index < len(self.jobs)):
            return
        job = self.jobs[index]
        self._loading = True
        try:
            self.name_var.set(str(job.get("name") or f"job-{index + 1}"))
            self.chat_var.set(str(job.get("chat") or ""))
            ctype = str(job.get("chat_type") or "any")
            if ctype not in CHAT_TYPE_LABEL:
                ctype = "any"
            self.chat_type_var.set(chat_type_label(self.lang, ctype))
            self.max_pending_var.set(str(job.get("max_pending", 100)))

            # message
            is_file = "message_file" in job and job.get("message_file") is not None
            self.msg_mode_var.set("file" if is_file else "text")
            if is_file:
                self.msg_file_var.set(str(job.get("message_file") or ""))
                text = self._read_message_file_preview(self.msg_file_var.get())
            else:
                self.msg_file_var.set("")
                text = str(job.get("message") or "")
            self._set_msg_text(text)
            self._update_msg_mode_widgets()
            self._update_msg_info()

            # schedule
            raw_sched = job.get("schedule") if isinstance(job.get("schedule"), dict) else {}
            if "interval" in raw_sched:
                kind = "interval"
            elif "once" in raw_sched or "at" in raw_sched:
                kind = "once"
            else:
                kind = "times"
            self.sched_kind_var.set(schedule_kind_label(self.lang, kind))
            self.times_var.set(", ".join(str(x) for x in (raw_sched.get("times") or [])))
            weekdays = raw_sched.get("weekdays")
            self.weekdays_enabled_var.set(weekdays is not None)
            wd_set = set(weekdays or [])
            for code, var in self.weekday_vars.items():
                var.set(code in wd_set)
            self.times_start_var.set(str(raw_sched.get("start_date") or ""))
            self.times_end_var.set(str(raw_sched.get("end_date") or ""))
            interval = raw_sched.get("interval") if isinstance(raw_sched.get("interval"), dict) else {}
            self.every_minutes_var.set(str(interval.get("every_minutes", 60)))
            self.active_start_var.set(str(interval.get("active_start", "09:00")))
            self.active_end_var.set(str(interval.get("active_end", "21:00")))
            self.interval_start_var.set(str(raw_sched.get("start_date") or ""))
            self.interval_end_var.set(str(raw_sched.get("end_date") or ""))
            once_value = raw_sched.get("once", raw_sched.get("at"))
            if isinstance(once_value, list):
                self.once_var.set("；".join(str(x) for x in once_value))
            else:
                self.once_var.set(str(once_value or ""))
            self._show_schedule_frame(kind)
            self._on_weekday_toggle()
        finally:
            self._loading = False

    def _set_msg_text(self, text: str) -> None:
        self.msg_text.configure(state="normal")
        self.msg_text.delete("1.0", "end")
        self.msg_text.insert("1.0", text)
        self.msg_text.edit_modified(False)

    def _read_message_file_preview(self, raw_path: str) -> str:
        if not raw_path.strip():
            return ""
        path = Path(raw_path)
        if not path.is_absolute():
            path = self.config_path.parent / path
        try:
            text = path.read_text(encoding="utf-8-sig")
            return text.replace("\r\n", "\n").replace("\r", "\n").rstrip("\n")
        except Exception as exc:
            return self.t("[無法讀取檔案：{error}]", error=exc)

    def _on_mode_change(self) -> None:
        if self._loading:
            return
        if self.msg_mode_var.get() == "file":
            if self.msg_file_var.get().strip():
                self._set_msg_text(self._read_message_file_preview(self.msg_file_var.get()))
        self._update_msg_mode_widgets()
        self._update_msg_info()

    def _update_msg_mode_widgets(self) -> None:
        is_file = self.msg_mode_var.get() == "file"
        self.msg_file_entry.configure(state="normal" if is_file else "disabled")
        self.btn_msg_file.configure(state="normal" if is_file else "disabled")
        self.msg_text.configure(state="disabled" if is_file else "normal")

    def _browse_message_file(self) -> None:
        initial = self.config_path.parent
        path = filedialog.askopenfilename(
            title=self.t("選擇訊息文字檔"),
            initialdir=str(initial),
            filetypes=[(self.t("文字檔"), "*.txt"), (self.t("所有檔案"), "*.*")],
        )
        if not path:
            return
        try:
            rel = os.path.relpath(path, self.config_path.parent)
            if rel.startswith(".."):
                rel = path
            self.msg_file_var.set(rel)
        except Exception:
            self.msg_file_var.set(path)
        self._set_msg_text(self._read_message_file_preview(self.msg_file_var.get()))
        self._update_msg_info()

    def _on_msg_text_modified(self, _event: Any = None) -> None:
        if self._loading:
            self.msg_text.edit_modified(False)
            return
        if self.msg_text.edit_modified():
            self.msg_text.edit_modified(False)
            self._update_msg_info()

    def _update_msg_info(self) -> None:
        text = self.msg_text.get("1.0", "end-1c") if self.msg_text is not None else ""
        units = len(text.encode("utf-16-le")) // 2
        mode = self.t("檔案預覽") if self.msg_mode_var.get() == "file" else "UTF-16"
        if self.lang == "en":
            self.msg_info_var.set(f"{units} / 4096 ({mode})")
        else:
            self.msg_info_var.set(f"{units} / 4096（{mode}）")

    def _on_weekday_toggle(self) -> None:
        state = "normal" if self.weekdays_enabled_var.get() else "disabled"
        for cb in self.weekday_checks:
            cb.configure(state=state)

    def _on_sched_kind_change(self, _event: Any = None) -> None:
        if self._loading:
            return
        kind = self._schedule_kind_code(self.sched_kind_var.get())
        self._show_schedule_frame(kind)

    def _show_schedule_frame(self, kind: str) -> None:
        for frame in (self.times_frame, self.interval_frame, self.once_frame):
            frame.grid_remove()
        frame = {"times": self.times_frame, "interval": self.interval_frame, "once": self.once_frame}.get(kind, self.times_frame)
        frame.grid(row=0, column=0, sticky="ew")

    def _build_job_from_editor(self) -> dict[str, Any]:
        index = self.current_index if self.current_index is not None else 0
        name = normalize_single_line(self.name_var.get()) or f"job-{index + 1}"
        chat = normalize_chat_name(self.chat_var.get())
        if not chat:
            raise ConfigError(self.t("請填寫「對話名稱」"))
        ctype = self._chat_type_code(self.chat_type_var.get())
        max_pending = self._parse_int_field(self.max_pending_var.get(), "最多保留", 0, 100)

        if self.msg_mode_var.get() == "file":
            msg_file = self.msg_file_var.get().strip()
            if not msg_file:
                raise ConfigError(self.t("已選擇「讀取文字檔」，請填寫或選擇訊息檔案"))
            msg_part: dict[str, Any] = {"message_file": msg_file}
        else:
            message = self.msg_text.get("1.0", "end-1c")
            if not message.strip():
                raise ConfigError(self.t("訊息內容不能是空的"))
            msg_part = {"message": message}

        kind = self._schedule_kind_code(self.sched_kind_var.get())
        weekdays = [code for code, _ in WEEKDAY_OPTIONS if self.weekday_vars[code].get()]
        schedule = build_schedule_raw(
            kind,
            times_text=self.times_var.get(),
            use_weekdays=bool(self.weekdays_enabled_var.get()),
            weekday_codes=weekdays,
            start_date=self.times_start_var.get() if kind == "times" else self.interval_start_var.get(),
            end_date=self.times_end_var.get() if kind == "times" else self.interval_end_var.get(),
            every_minutes=self.every_minutes_var.get(),
            active_start=self.active_start_var.get(),
            active_end=self.active_end_var.get(),
            once_text=self.once_var.get(),
        )
        job: dict[str, Any] = {
            "name": name,
            "chat": chat,
            "chat_type": ctype,
            "schedule": schedule,
            "max_pending": max_pending,
        }
        job.update(msg_part)
        return job

    def _apply_editor(self, *, show_errors: bool = True) -> bool:
        if self.current_index is None:
            return False
        try:
            job = self._build_job_from_editor()
            old = self.jobs[self.current_index]
            self.jobs[self.current_index] = job
            try:
                self._validate_current_raw()
            except ConfigError:
                self.jobs[self.current_index] = old
                raise
        except ConfigError as exc:
            if show_errors:
                localized = self._localized_error(exc)
                self._log(self.t("設定錯誤：{error}", error=localized))
                messagebox.showerror(self.t("設定錯誤"), localized)
            raise
        self.name_var.set(job["name"])
        self.chat_var.set(job["chat"])
        self._update_tree_item(self.current_index)
        return True

    def _apply_button_clicked(self) -> None:
        try:
            self._apply_editor(show_errors=True)
        except ConfigError:
            return
        self._log(self.t("已套用目前工作（記憶體中；尚未儲存）"))
        self._set_status(self.t("已套用工作（尚未儲存）"))

    def _reload_job_clicked(self) -> None:
        if self.current_index is None or self._busy():
            return
        self._load_job(self.current_index)
        self._set_status(self.t("已重新載入此工作"))

    # -- background actions -----------------------------------------------------

    def _busy(self) -> bool:
        return bool(self.worker is not None and self.worker.is_alive())

    def _set_busy_ui(self, busy: bool, *, watch: bool = False) -> None:
        state = "disabled" if busy else "normal"
        for widget in self._lockable_widgets:
            widget.configure(state=state)
        self.btn_stop.configure(state="normal" if (busy and watch) else "disabled")
        self.busy_label.configure(text=self.t("背景執行中…") if busy else "")

    def start_action(self, action: str, *, confirm: bool = True) -> None:
        if self._busy():
            return
        if not self._save_config(show_errors=True):
            return
        if action == "run" and confirm:
            if not messagebox.askyesno(
                self.t("確認立即建立排程"),
                self.t(
                    "這會實際操作 Telegram Desktop 建立原生排程訊息（每個對話最多 100 則）。\n\n確定要繼續嗎？"
                ),
            ):
                return
        self.action_name = action
        self.stop_event.clear()
        self._set_busy_ui(True, watch=False)
        action_name = self.t(ACTION_NAMES.get(action, action))
        self._set_status(self.t("正在{action}…", action=action_name))
        self._log(self.t("開始：{action}", action=action_name))
        self._begin_mouse_guard()
        if action == "run":
            self._update_mouse_pause(active_override=True)
        self.worker = threading.Thread(target=self._worker_entry, args=(action, self.config_path), daemon=True)
        self.worker.start()

    def start_watch(self) -> None:
        if self._busy():
            return
        if not self._save_config(show_errors=True):
            return
        self.action_name = "watch"
        self.watch_active = True
        self.stop_event.clear()
        self._set_busy_ui(True, watch=True)
        self._set_status(self.t("自動排程進行中（按「停止自動排程」結束）"))
        self._log(
            self.t(
                "開始自動排程：每隔設定的秒數會檢查並補上排程，按「停止自動排程」結束（目前這一輪會先完成）"
            )
        )
        self._begin_mouse_guard()
        self._update_mouse_pause(active_override=True)
        self.worker = threading.Thread(target=self._worker_entry, args=("watch", self.config_path), daemon=True)
        self.worker.start()

    def stop_watch(self) -> None:
        if not self.watch_active:
            return
        self._mouse_paused = False
        self._auto_started = False
        self._clear_pause_flag()
        self.stop_event.set()
        self._log(self.t("已要求停止自動排程；等待目前動作完成…"))
        self._set_status(self.t("正在停止自動排程…"))
        self.btn_stop.configure(state="disabled")

    def _worker_entry(self, action: str, config_path: Path) -> None:
        rc = 1
        try:
            if action in ("dry-run", "run"):
                rc = self._run_cli_stream(action, config_path)
            elif action == "check":
                rc = self._check_telegram_readonly(config_path)
            elif action == "watch":
                while not self.stop_event.is_set():
                    self._wait_for_mouse_resume()
                    if self.stop_event.is_set():
                        break
                    rc = self._run_cli_stream("run", config_path)
                    if self.stop_event.is_set():
                        break
                    interval = 300
                    try:
                        cfg = load_config(config_path)
                        interval = int(cfg["watch_interval_seconds"])
                    except Exception as exc:
                        self.queue.put(
                            (
                                "log",
                                self.t("[WARN] 重新讀取設定失敗，使用 300 秒：{error}", error=exc),
                                None,
                            )
                        )
                    self.queue.put(
                        (
                            "log",
                            self.t("[GUI] 下一次自動排程將在 {interval} 秒後進行", interval=interval),
                            None,
                        )
                    )
                    remaining = float(interval)
                    while remaining > 0 and not self.stop_event.is_set():
                        if self._pause_flag.exists():
                            self._wait_for_mouse_resume()
                            continue
                        step = min(0.2, remaining)
                        if self.stop_event.wait(step):
                            break
                        remaining -= step
                    if self.stop_event.is_set():
                        break
                rc = 0 if self.stop_event.is_set() else rc
            else:
                rc = 1
        except Exception as exc:
            self.queue.put(("log", self.t("[GUI ERROR] {error}", error=exc), None))
            rc = 1
        finally:
            self.queue.put(("done", action, rc))

    def _run_cli_stream(self, command: str, config_path: Path) -> int:
        env = os.environ.copy()
        env["PYTHONUTF8"] = "1"
        env["PYTHONIOENCODING"] = "utf-8"
        env["TG_SCHED_PAUSE_FLAG"] = str(self._pause_flag)
        env["TG_SCHED_AUTO_CURSOR_FILE"] = str(self._auto_cursor_file)
        cmd = [sys.executable, "-u", str(SCRIPT_DIR / "tg_sched.py"), "--config", str(config_path), command]
        self.proc = subprocess.Popen(
            cmd,
            cwd=str(SCRIPT_DIR),
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            **hidden_process_options(),
        )
        try:
            assert self.proc.stdout is not None
            for line in self.proc.stdout:
                self.queue.put(("log", line.rstrip("\r\n"), None))
            rc = self.proc.wait(timeout=3600)
        except Exception as exc:
            self.queue.put(
                ("log", self.t("[GUI ERROR] 執行子程序失敗：{error}", error=exc), None)
            )
            try:
                self.proc.kill()
            except Exception:
                pass
            rc = 1
        finally:
            self.proc = None
        return rc

    def _check_telegram_readonly(self, config_path: Path) -> int:
        logger = UiLogger(lambda text: self.queue.put(("log", text, None)))
        ui = None
        try:
            cfg = load_config(config_path)
            from tg_ui import TelegramUI

            base_dir = cfg["_base_dir"]
            log_dir = resolve_path(base_dir, cfg["log_dir"])
            logger.info(self.t("連接 Telegram Desktop（查看排程數，只讀取，不會建立排程）…"))
            ui = TelegramUI(cfg["window"], logger, log_dir, script_dir=SCRIPT_DIR)
            logger.info(
                self.t("已連接視窗：{title}", title=ui.title().replace("\u200e", ""))
            )
            seen: list[tuple[str, str]] = []
            for job in cfg["jobs"]:
                key = (job["chat"], job["chat_type"])
                if key not in seen:
                    seen.append(key)
            for chat, chat_type in seen:
                ui.select_chat(chat, chat_type)
                count = ui.count_pending()
                type_label = (
                    chat_type_label(self.lang, chat_type) if chat_type in CHAT_TYPE_LABEL else (chat_type or "any")
                )
                logger.info(
                    self.t(
                        "對話「{chat}」（{type}）目前已有 {count} 則排程",
                        chat=chat,
                        type=type_label,
                        count=count,
                    )
                )
            return 0
        except Exception as exc:
            logger.error(self.t("檢查失敗：{error}", error=exc))
            return 1
        finally:
            if ui is not None:
                try:
                    ui.ensure_chat_view()
                except Exception:
                    pass
                try:
                    ui.close()
                except Exception:
                    pass

    def _poll_queue(self) -> None:
        if getattr(self, "_closing", False):
            return
        try:
            while True:
                kind, payload, extra = self.queue.get_nowait()
                if kind == "log":
                    self._append_log(str(payload))
                elif kind == "done":
                    self._on_worker_done(str(payload), int(extra or 0))
        except queue.Empty:
            pass
        self._update_mouse_pause()
        if not getattr(self, "_closing", False):
            self._poll_after_id = self.root.after(100, self._poll_queue)

    def _on_worker_done(self, action: str, rc: int) -> None:
        self.watch_active = False
        self.action_name = None
        self._mouse_paused = False
        self._auto_started = False
        self._clear_pause_flag()
        self._clear_auto_cursor_file()
        self._set_busy_ui(False, watch=False)
        action_name = self.t(ACTION_NAMES.get(action, action))
        if rc == 0:
            self._log(self.t("完成：{action}", action=action_name))
            self._set_status(self.t("完成（{action}）", action=action_name))
        else:
            self._log(self.t("失敗：{action}（代碼 {code}）", action=action_name, code=rc))
            self._set_status(
                self.t("失敗（{action}，代碼 {code}）", action=action_name, code=rc)
            )

    # -- shutdown ---------------------------------------------------------------

    def on_close(self) -> None:
        self._closing = True
        self._clear_pause_flag()
        self._clear_auto_cursor_file()
        try:
            if self._poll_after_id is not None:
                self.root.after_cancel(self._poll_after_id)
        except Exception:
            pass
        try:
            if self._font_apply_job is not None:
                self.root.after_cancel(self._font_apply_job)
        except Exception:
            pass
        try:
            if self._resize_apply_job is not None:
                self.root.after_cancel(self._resize_apply_job)
        except Exception:
            pass
        try:
            if self._move_repaint_job is not None:
                self.root.after_cancel(self._move_repaint_job)
        except Exception:
            pass
        try:
            if self._move_settle_job is not None:
                self.root.after_cancel(self._move_settle_job)
        except Exception:
            pass
        try:
            if self._tree_width_job is not None:
                self.root.after_cancel(self._tree_width_job)
        except Exception:
            pass
        if self._busy():
            if not messagebox.askyesno(
                self.t("關閉程式"),
                self.t(
                    "背景工作仍在執行。關閉可能中斷正在進行的 Telegram 操作（例如排程對話框）。\n\n確定要關閉嗎？"
                ),
            ):
                return
            self.stop_event.set()
            self._clear_pause_flag()
            if self.proc is not None and self.proc.poll() is None:
                try:
                    self.proc.terminate()
                except Exception:
                    pass
        self.root.destroy()

    def _on_root_destroy(self, event: Any = None) -> None:
        if event is not None and getattr(event, "widget", None) is not self.root:
            return
        self._closing = True
        for name in (
            "_poll_after_id",
            "_font_apply_job",
            "_resize_apply_job",
            "_move_repaint_job",
            "_move_settle_job",
            "_tree_width_job",
        ):
            job = getattr(self, name, None)
            if job is not None:
                try:
                    self.root.after_cancel(job)
                except Exception:
                    pass
                setattr(self, name, None)


def _main(argv: list[str] | None = None) -> int:
    lang = load_language(UI_PREFS_FILE)

    def msg(text: str) -> str:
        return translate(lang, text)

    parser = argparse.ArgumentParser(description=msg("Telegram 排程訊息管理 UI"))
    parser.add_argument(
        "--config",
        default=str(SCRIPT_DIR / "config.json"),
        help=msg("設定檔路徑（預設：config.json）"),
    )
    args = parser.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    root = ttk.Window(themename=BOOTSTRAP_THEMES.get(load_theme(UI_PREFS_FILE), BOOTSTRAP_THEMES[THEME_LIGHT]))
    app = SchedulerApp(root, Path(args.config))
    if not app.jobs:
        root.after(
            200,
            lambda: app._log(app.t("設定檔沒有可顯示的工作；請選擇其他設定檔或新增工作後儲存。")),
        )
    root.mainloop()
    return 0


def main(argv: list[str] | None = None) -> int:
    try:
        return _main(argv)
    except Exception:
        write_gui_error_log(traceback.format_exc())
        try:
            messagebox.showerror(
                "Telegram Scheduler",
                "Unexpected error. Details were written to logs/gui_error.log.",
            )
        except Exception:
            pass
        return 1


if __name__ == "__main__":
    sys.exit(main())
