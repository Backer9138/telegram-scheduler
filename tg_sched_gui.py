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
from pathlib import Path
from typing import Any

import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from tkinter import font as tkfont

from tg_schedule_core import (
    ConfigError,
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


SCRIPT_DIR = Path(__file__).resolve().parent
UI_PREFS_FILE = SCRIPT_DIR / "ui_prefs.json"
WEEKDAY_CODES_IN_ORDER = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]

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

ACCENT = "#2a9d8f"
ACCENT_DARK = "#21867a"
APP_BG = "#f4f6f8"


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


class SchedulerApp:
    def __init__(self, root: tk.Tk, config_path: Path):
        self.root = root
        self.config_path = Path(config_path)
        self.lang = load_language(UI_PREFS_FILE)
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

        self.root.title(self.t("Telegram 排程訊息管理"))
        self.root.geometry("1180x820")
        self.root.minsize(1040, 720)
        self.root.configure(bg=APP_BG)
        self._setup_style()
        self._build_vars()
        self._build_ui()
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.root.after(100, self._poll_queue)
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
        try:
            for name in ("TkDefaultFont", "TkTextFont", "TkMenuFont", "TkHeadingFont"):
                tkfont.nametofont(name).configure(family="Microsoft JhengHei UI", size=10)
        except Exception:
            pass
        style = ttk.Style(self.root)
        try:
            if "clam" in style.theme_names():
                style.theme_use("clam")
        except Exception:
            pass
        style.configure("TFrame", background=APP_BG)
        style.configure("TLabelframe", background=APP_BG)
        style.configure("TLabelframe.Label", background=APP_BG, foreground="#334155")
        style.configure("TLabel", background=APP_BG, foreground="#1f2937")
        style.configure("Hint.TLabel", foreground="#64748b", font=("Microsoft JhengHei UI", 9))
        style.configure("Title.TLabel", background=APP_BG, foreground="#0f172a", font=("Microsoft JhengHei UI", 16, "bold"))
        style.configure("Subtitle.TLabel", background=APP_BG, foreground="#64748b")
        style.configure("Status.TLabel", background="#e2e8f0", foreground="#334155")
        style.configure("Accent.TButton", background=ACCENT, foreground="white", padding=(12, 6))
        style.map(
            "Accent.TButton",
            background=[("active", ACCENT_DARK), ("disabled", "#9ca3af")],
            foreground=[("disabled", "#f1f5f9")],
        )
        style.configure("TButton", padding=(9, 5))
        style.configure("Treeview", rowheight=26)
        style.configure("Treeview.Heading", font=("Microsoft JhengHei UI", 10, "bold"))
        style.configure("TNotebook.Tab", padding=(14, 8))

    def _build_vars(self) -> None:
        self.lang_var = tk.StringVar(value=LANG_DISPLAY[self.lang])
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
        for child in list(self.root.winfo_children()):
            child.destroy()
        self._lockable_widgets = []
        self.root.grid_columnconfigure(0, weight=1)
        self.root.grid_rowconfigure(3, weight=1)

        # Header
        header = ttk.Frame(self.root, padding=(16, 12, 16, 4))
        header.grid(row=0, column=0, sticky="ew")
        header.grid_columnconfigure(1, weight=1)
        ttk.Label(header, text=self.t("Telegram 排程訊息管理"), style="Title.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(
            header,
            text=self.t("編輯設定 → 預覽 → 立即建立排程／開始自動排程；實際發送由 Telegram 伺服器依原生排程執行"),
            style="Subtitle.TLabel",
        ).grid(row=1, column=0, columnspan=3, sticky="w", pady=(2, 0))
        lang_box = ttk.Frame(header)
        lang_box.grid(row=0, column=2, sticky="e")
        ttk.Label(lang_box, text=self.t("語言")).grid(row=0, column=0, sticky="e", padx=(0, 6))
        self.lang_combo = ttk.Combobox(
            lang_box,
            textvariable=self.lang_var,
            values=[name for _code, name in LANGUAGES],
            state="readonly",
            width=10,
        )
        self.lang_combo.grid(row=0, column=1, sticky="e")
        self.lang_combo.bind("<<ComboboxSelected>>", self._on_language_change)

        # Config bar
        cfg_bar = ttk.Frame(self.root, padding=(16, 4, 16, 2))
        cfg_bar.grid(row=1, column=0, sticky="ew")
        cfg_bar.grid_columnconfigure(1, weight=1)
        ttk.Label(cfg_bar, text=self.t("設定檔")).grid(row=0, column=0, sticky="w", padx=(0, 6))
        self.config_entry = ttk.Entry(cfg_bar, textvariable=self.config_path_var)
        self.config_entry.grid(row=0, column=1, sticky="ew")
        self.btn_browse_cfg = ttk.Button(cfg_bar, text=self.t("瀏覽…"), command=self._browse_config)
        self.btn_browse_cfg.grid(row=0, column=2, padx=(6, 0))
        self.btn_load = ttk.Button(cfg_bar, text=self.t("載入"), command=self._load_config_file)
        self.btn_load.grid(row=0, column=3, padx=(6, 0))
        self.btn_save = ttk.Button(cfg_bar, text=self.t("儲存設定"), command=self._save_config_clicked)
        self.btn_save.grid(row=0, column=4, padx=(6, 0))

        # Action bar
        action_bar = ttk.Frame(self.root, padding=(16, 8, 16, 4))
        action_bar.grid(row=2, column=0, sticky="ew")
        self.btn_preview = ttk.Button(action_bar, text=self.t("預覽"), command=lambda: self.start_action("dry-run"))
        self.btn_preview.grid(row=0, column=0, padx=(0, 6))
        self.btn_run = ttk.Button(action_bar, text=self.t("立即建立排程"), style="Accent.TButton", command=lambda: self.start_action("run"))
        self.btn_run.grid(row=0, column=1, padx=(0, 6))
        self.btn_watch = ttk.Button(action_bar, text=self.t("開始自動排程"), command=self.start_watch)
        self.btn_watch.grid(row=0, column=2, padx=(0, 6))
        self.btn_stop = ttk.Button(action_bar, text=self.t("停止自動排程"), command=self.stop_watch, state="disabled")
        self.btn_stop.grid(row=0, column=3, padx=(0, 18))
        self.btn_check = ttk.Button(action_bar, text=self.t("查看排程數"), command=lambda: self.start_action("check"))
        self.btn_check.grid(row=0, column=4, padx=(0, 6))
        self.busy_label = ttk.Label(action_bar, text="", style="Hint.TLabel")
        self.busy_label.grid(row=0, column=5, sticky="w", padx=(8, 0))

        # Body: vertical paned (top work area + bottom log)
        body = ttk.Panedwindow(self.root, orient=tk.VERTICAL)
        body.grid(row=3, column=0, sticky="nsew", padx=12, pady=(2, 8))

        top = ttk.Panedwindow(body, orient=tk.HORIZONTAL)
        body.add(top, weight=4)

        # Left: jobs list
        left = ttk.Frame(top, padding=(0, 0, 8, 0))
        top.add(left, weight=1)
        left.grid_rowconfigure(1, weight=1)
        left.grid_columnconfigure(0, weight=1)
        ttk.Label(left, text=self.t("工作清單"), style="Subtitle.TLabel").grid(row=0, column=0, sticky="w", pady=(0, 4))

        tree_frame = ttk.Frame(left)
        tree_frame.grid(row=1, column=0, sticky="nsew")
        tree_frame.grid_rowconfigure(0, weight=1)
        tree_frame.grid_columnconfigure(0, weight=1)
        columns = ("name", "chat", "type", "schedule", "max")
        self.tree = ttk.Treeview(tree_frame, columns=columns, show="headings", selectmode="browse", height=12)
        headings = {
            "name": (self.t("名稱"), 90),
            "chat": (self.t("對話"), 80),
            "type": (self.t("類型"), 60),
            "schedule": (self.t("排程規則"), 135),
            "max": (self.t("上限"), 48),
        }
        for col, (text, width) in headings.items():
            self.tree.heading(col, text=text)
            self.tree.column(col, width=width, minwidth=40, anchor="w", stretch=col in ("chat", "schedule"))
        self.tree.grid(row=0, column=0, sticky="nsew")
        tree_scroll = ttk.Scrollbar(tree_frame, orient=tk.VERTICAL, command=self.tree.yview)
        tree_scroll.grid(row=0, column=1, sticky="ns")
        self.tree.configure(yscrollcommand=tree_scroll.set)
        self.tree.bind("<<TreeviewSelect>>", self._on_tree_select)

        job_buttons = ttk.Frame(left)
        job_buttons.grid(row=2, column=0, sticky="ew", pady=(8, 0))
        self.btn_job_add = ttk.Button(job_buttons, text=self.t("新增"), command=self._add_job)
        self.btn_job_add.grid(row=0, column=0, padx=(0, 4))
        self.btn_job_dup = ttk.Button(job_buttons, text=self.t("複製"), command=self._duplicate_job)
        self.btn_job_dup.grid(row=0, column=1, padx=(0, 4))
        self.btn_job_del = ttk.Button(job_buttons, text=self.t("刪除"), command=self._delete_job)
        self.btn_job_del.grid(row=0, column=2, padx=(0, 12))
        self.btn_job_up = ttk.Button(job_buttons, text="↑", width=3, command=lambda: self._move_job(-1))
        self.btn_job_up.grid(row=0, column=3, padx=(0, 4))
        self.btn_job_down = ttk.Button(job_buttons, text="↓", width=3, command=lambda: self._move_job(1))
        self.btn_job_down.grid(row=0, column=4)

        # Right: notebook
        right = ttk.Frame(top, padding=(8, 0, 0, 0))
        top.add(right, weight=3)
        right.grid_rowconfigure(0, weight=1)
        right.grid_columnconfigure(0, weight=1)
        self.notebook = ttk.Notebook(right)
        self.notebook.grid(row=0, column=0, sticky="nsew")
        self.tab_job = ttk.Frame(self.notebook, padding=10)
        self.tab_global = ttk.Frame(self.notebook, padding=10)
        self.notebook.add(self.tab_job, text=self.t("工作設定"))
        self.notebook.add(self.tab_global, text=self.t("全域設定"))
        self._build_job_tab()
        self._build_global_tab()

        # Bottom: log
        log_frame = ttk.LabelFrame(body, text=self.t("執行日誌"), padding=6)
        body.add(log_frame, weight=1)
        log_frame.grid_rowconfigure(0, weight=1)
        log_frame.grid_columnconfigure(0, weight=1)
        self.log_text = tk.Text(
            log_frame,
            height=10,
            wrap="word",
            state="disabled",
            background="#0f172a",
            foreground="#e2e8f0",
            insertbackground="#e2e8f0",
            relief="flat",
            padx=8,
            pady=6,
            font=("Consolas", 9),
        )
        self.log_text.grid(row=0, column=0, sticky="nsew")
        log_scroll = ttk.Scrollbar(log_frame, orient=tk.VERTICAL, command=self.log_text.yview)
        log_scroll.grid(row=0, column=1, sticky="ns")
        self.log_text.configure(yscrollcommand=log_scroll.set)

        # Status bar
        status_bar = ttk.Frame(self.root, padding=(12, 4))
        status_bar.grid(row=4, column=0, sticky="ew")
        status_bar.grid_columnconfigure(0, weight=1)
        ttk.Label(status_bar, textvariable=self.status_var, style="Status.TLabel").grid(row=0, column=0, sticky="ew", ipady=3)

        self._lockable_widgets = [
            self.config_entry,
            self.btn_browse_cfg,
            self.btn_load,
            self.btn_save,
            self.btn_preview,
            self.btn_run,
            self.btn_watch,
            self.btn_check,
            self.btn_job_add,
            self.btn_job_dup,
            self.btn_job_del,
            self.btn_job_up,
            self.btn_job_down,
        ]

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

        row = ttk.Frame(tab)
        row.grid(row=0, column=0, columnspan=6, sticky="ew")
        ttk.Label(row, text=self.t("名稱")).grid(row=0, column=0, sticky="w")
        ttk.Entry(row, textvariable=self.name_var, width=22).grid(row=0, column=1, sticky="w", padx=(4, 12))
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
        ttk.Entry(chat_row, textvariable=self.chat_var).grid(row=0, column=1, sticky="ew", padx=(4, 8))
        ttk.Label(chat_row, text=self.t("（需與 Telegram 顯示名稱完全一致）"), style="Hint.TLabel").grid(row=0, column=2, sticky="w")

        # Message group
        msg_lf = ttk.LabelFrame(tab, text=self.t("訊息內容"), padding=8)
        msg_lf.grid(row=2, column=0, columnspan=6, sticky="nsew", pady=(10, 0))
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
        self.btn_msg_file = ttk.Button(file_row, text=self.t("瀏覽…"), command=self._browse_message_file)
        self.btn_msg_file.grid(row=0, column=1, padx=(6, 0))

        text_frame = ttk.Frame(msg_lf)
        text_frame.grid(row=2, column=0, sticky="nsew")
        text_frame.grid_rowconfigure(0, weight=1)
        text_frame.grid_columnconfigure(0, weight=1)
        self.msg_text = tk.Text(text_frame, height=6, wrap="word", undo=True, relief="solid", borderwidth=1)
        self.msg_text.grid(row=0, column=0, sticky="nsew")
        msg_scroll = ttk.Scrollbar(text_frame, orient=tk.VERTICAL, command=self.msg_text.yview)
        msg_scroll.grid(row=0, column=1, sticky="ns")
        self.msg_text.configure(yscrollcommand=msg_scroll.set)
        self.msg_text.bind("<<Modified>>", self._on_msg_text_modified)

        # Schedule group
        sched_lf = ttk.LabelFrame(tab, text=self.t("排程時間"), padding=8)
        sched_lf.grid(row=3, column=0, columnspan=6, sticky="ew", pady=(10, 0))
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
        btn_row.grid(row=4, column=0, columnspan=6, sticky="ew", pady=(10, 0))
        self.btn_apply_job = ttk.Button(btn_row, text=self.t("套用此工作"), command=self._apply_button_clicked)
        self.btn_apply_job.grid(row=0, column=0, padx=(0, 6))
        self.btn_reload_job = ttk.Button(btn_row, text=self.t("重新載入此工作"), command=self._reload_job_clicked)
        self.btn_reload_job.grid(row=0, column=1, padx=(0, 10))
        ttk.Label(btn_row, text=self.t("執行或儲存設定時會自動套用目前編輯內容"), style="Hint.TLabel").grid(row=0, column=2, sticky="w")

        for child in (self.msg_text,):
            child.configure(font=("Microsoft JhengHei UI", 10))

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
        if len(sched) > 40:
            sched = sched[:39] + "…"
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

    def _update_tree_item(self, index: int) -> None:
        if 0 <= index < len(self.jobs) and self.tree.exists(str(index)):
            self.tree.item(str(index), values=self._job_row_values(self.jobs[index], index))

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
        name = self.name_var.get().strip() or f"job-{index + 1}"
        chat = self.chat_var.get().strip()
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
        self.worker = threading.Thread(target=self._worker_entry, args=("watch", self.config_path), daemon=True)
        self.worker.start()

    def stop_watch(self) -> None:
        if not self.watch_active:
            return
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
                    if self.stop_event.wait(interval):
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
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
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
            creationflags=creationflags,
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
        try:
            while True:
                kind, payload, extra = self.queue.get_nowait()
                if kind == "log":
                    self._append_log(str(payload))
                elif kind == "done":
                    self._on_worker_done(str(payload), int(extra or 0))
        except queue.Empty:
            pass
        self.root.after(100, self._poll_queue)

    def _on_worker_done(self, action: str, rc: int) -> None:
        self.watch_active = False
        self.action_name = None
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
        if self._busy():
            if not messagebox.askyesno(
                self.t("關閉程式"),
                self.t(
                    "背景工作仍在執行。關閉可能中斷正在進行的 Telegram 操作（例如排程對話框）。\n\n確定要關閉嗎？"
                ),
            ):
                return
            self.stop_event.set()
            if self.proc is not None and self.proc.poll() is None:
                try:
                    self.proc.terminate()
                except Exception:
                    pass
        self.root.destroy()


def main(argv: list[str] | None = None) -> int:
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
    root = tk.Tk()
    app = SchedulerApp(root, Path(args.config))
    if not app.jobs:
        root.after(
            200,
            lambda: app._log(app.t("設定檔沒有可顯示的工作；請選擇其他設定檔或新增工作後儲存。")),
        )
    root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
