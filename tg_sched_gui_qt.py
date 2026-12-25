"""PySide6 (Qt 6) interface for the Telegram scheduled-message manager.

This module is the modern replacement for the legacy Tkinter GUI.  It keeps the
same JSON configuration, UI preferences, ledger and CLI/UIA backend modules so
existing configurations and schedules continue to work unchanged.
"""
from __future__ import annotations

import argparse
import copy
import ctypes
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

try:
    from PySide6.QtCore import QEvent, Qt, QTimer, QSize
    from PySide6.QtGui import QColor, QFont, QFontDatabase, QIcon, QPainter, QPalette, QPixmap
    from PySide6.QtWidgets import (
        QAbstractItemView,
        QApplication,
        QButtonGroup,
        QCheckBox,
        QComboBox,
        QFileDialog,
        QFrame,
        QGridLayout,
        QHBoxLayout,
        QHeaderView,
        QLabel,
        QLineEdit,
        QMainWindow,
        QMessageBox,
        QPlainTextEdit,
        QPushButton,
        QRadioButton,
        QScrollArea,
        QSizePolicy,
        QSpinBox,
        QSplitter,
        QStackedWidget,
        QTabWidget,
        QTableWidget,
        QTableWidgetItem,
        QVBoxLayout,
        QWidget,
    )
except ImportError as exc:  # pragma: no cover - dependency message
    raise SystemExit(
        "PySide6 is required for the new GUI. Install it with: "
        "python -m pip install PySide6-Essentials"
    ) from exc

from tg_i18n import (
    LANG_BY_DISPLAY,
    LANGUAGES,
    chat_type_label,
    load_language,
    save_language,
    schedule_kind_label,
    translate,
    weekday_label,
)
from tg_schedule_core import (
    ConfigError,
    Ledger,
    load_config,
    parse_schedule,
    prepare_config,
    resolve_path,
    schedule_text,
)
from tg_theme import (
    FONT_SIZE_DEFAULT,
    FONT_SIZE_MAX,
    FONT_SIZE_MIN,
    FONT_SIZE_STEP,
    THEME_DARK,
    THEME_LIGHT,
    clamp_font_size,
    get_palette,
    load_font_size,
    load_theme,
    save_font_size,
    save_theme,
)
from tg_paths import app_dir, build_cli_command, ensure_default_config, resource_dir


SCRIPT_DIR = app_dir()
RESOURCE_DIR = resource_dir()
UI_PREFS_FILE = SCRIPT_DIR / "ui_prefs.json"
UI_FONT_FAMILY = "Microsoft JhengHei UI"
LOG_FONT_FAMILY = "Consolas"
APP_VERSION = "1.0.0"
CONNECTION_CHECK_INTERVAL_MS = 1000

ACTION_NAMES = {
    "dry-run": "預覽",
    "run": "建立排程",
    "watch": "自動排程",
    "check": "查看排程數",
}

CHAT_TYPE_DISPLAY = [
    ("any", "不限（自動判斷）"),
    ("群組", "群組"),
    ("頻道", "頻道"),
    ("機器人", "機器人"),
    ("私聊", "私聊"),
    ("使用者", "使用者"),
]
CHAT_TYPE_CODES = {code for code, _label in CHAT_TYPE_DISPLAY}

SCHEDULE_KIND_DISPLAY = [
    ("times", "每日／每週固定時間"),
    ("interval", "固定區間重複"),
    ("once", "一次性"),
]
SCHEDULE_KIND_CODES = {code for code, _label in SCHEDULE_KIND_DISPLAY}

WEEKDAY_OPTIONS = [
    ("mon", "一"), ("tue", "二"), ("wed", "三"), ("thu", "四"),
    ("fri", "五"), ("sat", "六"), ("sun", "日"),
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
# Pure helpers shared with the legacy GUI and covered by unit tests
# ---------------------------------------------------------------------------


def split_time_list(text: str) -> list[str]:
    return [part for part in re.split(r"[,，;；\s]+", (text or "").strip()) if part]


def split_event_list(text: str) -> list[str]:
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
        except (TypeError, ValueError) as exc:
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
    text = (text or "").replace("\r\n", " ").replace("\r", " ").replace("\n", " ")
    text = text.replace("\t", " ").replace("\x0b", " ").replace("\x0c", " ")
    return text.strip()


def normalize_chat_name(text: str) -> str:
    return normalize_single_line(text)


def hidden_process_options() -> dict[str, Any]:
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


def gui_error_log_path() -> Path:
    return SCRIPT_DIR / "logs" / "gui_error.log"


def write_gui_error_log(text: str) -> None:
    try:
        path = gui_error_log_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y-%m-%d %H:%M:%S")
        with path.open("a", encoding="utf-8") as handle:
            handle.write(f"[{stamp}] {text.rstrip()}\n")
    except Exception:
        pass


def is_telegram_window(exe_name: str, title: str) -> bool:
    """Return True only for a visible Telegram Desktop main window.

    Checking the window title alone is not enough: this scheduler window itself
    contains the word "Telegram", and browsers or other apps can do the same.
    """
    return (
        os.path.basename(exe_name).lower() == "telegram.exe"
        and bool(re.search(r"\(\d+\)\s*$", title))
    )


def detect_telegram_window() -> str | None:
    """Return the title of a visible Telegram Desktop window, if any."""
    if os.name != "nt":
        return None
    try:
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        process_query_limited_information = 0x1000
        kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.QueryFullProcessImageNameW.argtypes = [
            wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD),
        ]
        kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle.restype = wintypes.BOOL
        user32.GetWindowThreadProcessId.argtypes = [
            wintypes.HWND, ctypes.POINTER(wintypes.DWORD),
        ]
        user32.GetWindowThreadProcessId.restype = wintypes.DWORD
        user32.IsWindowVisible.argtypes = [wintypes.HWND]
        user32.IsWindowVisible.restype = wintypes.BOOL
        user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
        user32.GetWindowTextLengthW.restype = ctypes.c_int
        user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
        user32.GetWindowTextW.restype = ctypes.c_int
        found: list[str] = []

        @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        def callback(hwnd, _lparam):
            if not user32.IsWindowVisible(hwnd):
                return True
            length = user32.GetWindowTextLengthW(hwnd)
            if length <= 0:
                return True
            pid = wintypes.DWORD(0)
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if not pid.value:
                return True
            process = kernel32.OpenProcess(process_query_limited_information, False, pid.value)
            if not process:
                return True
            exe_name = ""
            try:
                path_buf = ctypes.create_unicode_buffer(1024)
                size = wintypes.DWORD(len(path_buf))
                if kernel32.QueryFullProcessImageNameW(process, 0, path_buf, ctypes.byref(size)):
                    exe_name = path_buf.value
            finally:
                kernel32.CloseHandle(process)
            if not exe_name:
                return True
            buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buf, length + 1)
            title = buf.value
            if is_telegram_window(exe_name, title):
                found.append(title)
                return False
            return True

        user32.EnumWindows(callback, 0)
        return found[0] if found else None
    except Exception:
        return None


class UiLogger:
    def __init__(self, sink):
        self._sink = sink

    def _emit(self, _level: str, message: Any, *args: Any) -> None:
        try:
            text = str(message)
            if args:
                text = text.format(*args)
            self._sink(text)
        except Exception:
            pass

    def info(self, message: Any, *args: Any, **_kwargs: Any) -> None:
        self._emit("INFO", message, *args)

    def warning(self, message: Any, *args: Any, **_kwargs: Any) -> None:
        self._emit("WARNING", message, *args)

    def error(self, message: Any, *args: Any, **_kwargs: Any) -> None:
        self._emit("ERROR", message, *args)

    def exception(self, message: Any, *args: Any, **_kwargs: Any) -> None:
        self._emit("ERROR", message, *args)


def _theme_colors(theme: str) -> dict[str, str]:
    """Palette extended with the clean blue accent used by the Qt concept."""
    p = get_palette(theme)
    if theme == THEME_DARK:
        p.update(
            {
                "accent": "#60A5FA", "accent_soft": "#172554", "accent_border": "#3B82F6",
                "accent_text": "#FFFFFF", "primary_bg": "#3B82F6", "primary_hover": "#2563EB",
                "primary_pressed": "#1D4ED8", "primary_disabled_bg": "#25364D",
                "primary_disabled_fg": "#7C8CA3", "tree_select_bg": "#1E3A8A",
                "tree_select_fg": "#DBEAFE", "tab_selected_fg": "#60A5FA",
                "title": "#F1F5F9", "status_bg": "#0B1220", "danger": "#F87171",
                "danger_hover": "#EF4444", "danger_soft": "#2A1318", "success_bg": "#0F766E",
                "success_hover": "#115E59",
            }
        )
    else:
        p.update(
            {
                "accent": "#2563EB", "accent_soft": "#EFF6FF", "accent_border": "#BFDBFE",
                "accent_text": "#FFFFFF", "primary_bg": "#2563EB", "primary_hover": "#1D4ED8",
                "primary_pressed": "#1E40AF", "primary_disabled_bg": "#93C5FD",
                "primary_disabled_fg": "#F8FAFC", "tree_select_bg": "#EFF6FF",
                "tree_select_fg": "#1D4ED8", "tab_selected_fg": "#2563EB",
                "title": "#0F172A", "status_bg": "#F8FAFC", "danger": "#DC2626",
                "danger_hover": "#B91C1C", "danger_soft": "#FEF2F2", "success_bg": "#0D9488",
                "success_hover": "#0F766E",
            }
        )
    return p


def _make_stylesheet(p: dict[str, str], base: int) -> str:
    hint = max(8, base - 1)
    mono = max(8, base - 1)
    title = base + 8
    return f"""
QWidget {{
    color: {p['text']};
    font-family: "{UI_FONT_FAMILY}", "Segoe UI", sans-serif;
    font-size: {base}pt;
}}
QMainWindow, QWidget#root {{ background: {p['bg']}; }}
QWidget#transparent, QWidget#tabContent, QScrollArea#tabScroll {{ background: transparent; }}
QScrollArea#tabScroll > QWidget > QWidget {{ background: transparent; }}
QFrame#card, QFrame#toolbarCard {{
    background: {p['surface']};
    border: 1px solid {p['border_soft']};
    border-radius: 14px;
}}
QFrame#sectionBox {{
    background: {p['surface_alt']};
    border: 1px solid {p['border_soft']};
    border-radius: 10px;
}}
QFrame#divider {{ background: {p['border_soft']}; border: none; }}
QFrame#themeSwitch {{
    background: {p['surface_alt']};
    border: 1px solid {p['border_soft']};
    border-radius: 10px;
}}
QLabel {{ background: transparent; }}
QLabel#brandIcon {{
    background: {p['primary_bg']};
    color: #FFFFFF;
    border-radius: 12px;
    font-size: {base + 8}pt;
    font-weight: 700;
}}
QLabel#title {{ font-size: {title}pt; font-weight: 700; color: {p['title']}; }}
QLabel#subtitle {{ font-size: {hint}pt; color: {p['subtitle']}; }}
QLabel#sectionTitle {{ font-size: {base + 1}pt; font-weight: 700; color: {p['title']}; }}
QLabel#sectionHeading {{ font-size: {base}pt; font-weight: 700; color: {p['accent']}; }}
QLabel#hint, QLabel#mutedHint {{ font-size: {hint}pt; color: {p['subtle']}; }}
QLabel#badge {{
    background: {p['surface_alt']};
    border: 1px solid {p['border_soft']};
    border-radius: 11px;
    padding: 2px 10px;
    color: {p['muted']};
    font-size: {hint}pt;
}}
QLabel#connBadge {{
    border-radius: 14px;
    padding: 5px 12px;
    font-size: {hint}pt;
    font-weight: 500;
}}
QLabel#connBadge[online="true"] {{
    background: {p['accent_soft']};
    color: {p['accent']};
    border: 1px solid {p['accent_border']};
}}
QLabel#connBadge[online="false"] {{
    background: {p['surface_alt']};
    color: {p['muted']};
    border: 1px solid {p['border_soft']};
}}
QLabel#editingLabel {{ color: {p['accent']}; font-weight: 700; }}
QLabel#resultOk {{ color: {p['accent']}; font-weight: 600; }}
QLabel#resultFail {{ color: {p['danger']}; font-weight: 600; }}
QLabel#pauseLabel {{ color: {p['muted']}; font-size: {hint}pt; }}
QLabel#statusLabel {{ color: {p['status_fg']}; font-size: {hint}pt; }}
QPushButton {{
    background: {p['button_bg']};
    color: {p['button_fg']};
    border: 1px solid {p['button_border']};
    border-radius: 8px;
    padding: 6px 13px;
    font-weight: 500;
}}
QPushButton:hover {{ background: {p['button_hover']}; }}
QPushButton:pressed {{ background: {p['button_pressed']}; }}
QPushButton:disabled {{
    background: {p['disabled_bg']};
    color: {p['disabled_fg']};
    border-color: {p['border_soft']};
}}
QPushButton[variant="primary"] {{
    background: {p['primary_bg']};
    color: #FFFFFF;
    border: 1px solid {p['primary_bg']};
}}
QPushButton[variant="primary"]:hover {{ background: {p['primary_hover']}; }}
QPushButton[variant="primary"]:pressed {{ background: {p['primary_pressed']}; }}
QPushButton[variant="primary"]:disabled {{
    background: {p['primary_disabled_bg']};
    color: {p['primary_disabled_fg']};
    border-color: {p['primary_disabled_bg']};
}}
QPushButton[variant="success"] {{
    background: {p['success_bg']};
    color: #FFFFFF;
    border: 1px solid {p['success_bg']};
}}
QPushButton[variant="success"]:hover {{ background: {p['success_hover']}; }}
QPushButton[variant="success"]:disabled {{
    background: {p['disabled_bg']};
    color: {p['disabled_fg']};
    border-color: {p['border_soft']};
}}
QPushButton[variant="danger"] {{
    background: transparent;
    color: {p['danger']};
    border: 1px solid {p['danger']};
}}
QPushButton[variant="danger"]:hover {{ background: {p['danger_soft']}; }}
QPushButton[variant="danger"]:disabled {{
    background: {p['disabled_bg']};
    color: {p['disabled_fg']};
    border-color: {p['border_soft']};
}}
QPushButton#themeBtn {{
    background: transparent;
    border: 1px solid transparent;
    border-radius: 8px;
    padding: 5px 13px;
}}
QPushButton#themeBtn:hover {{ background: {p['button_hover']}; }}
QPushButton#themeBtn:checked {{
    background: {p['primary_bg']};
    color: #FFFFFF;
    border: 1px solid {p['primary_bg']};
}}
QPushButton#fontBtn {{
    padding: 0;
    min-width: 28px;
    max-width: 28px;
    min-height: 28px;
    max-height: 28px;
    border-radius: 8px;
}}
QPushButton#fontValue {{
    padding: 0;
    min-width: 34px;
    max-width: 34px;
    min-height: 28px;
    max-height: 28px;
    border-radius: 8px;
    font-weight: 700;
}}
QPushButton#weekdayChip {{
    padding: 3px 8px;
    min-width: 26px;
    border-radius: 7px;
}}
QPushButton#weekdayChip:checked {{
    background: {p['accent_soft']};
    color: {p['accent']};
    border: 1px solid {p['accent']};
}}
QPushButton#logToggle {{
    background: transparent;
    border: none;
    padding: 2px 6px;
    color: {p['muted']};
}}
QPushButton#logToggle:hover {{ color: {p['accent']}; }}
QLineEdit, QPlainTextEdit, QSpinBox, QComboBox {{
    background: {p['field_bg']};
    color: {p['field_fg']};
    border: 1px solid {p['field_border']};
    border-radius: 8px;
    padding: 5px 8px;
    selection-background-color: {p['accent']};
    selection-color: #FFFFFF;
}}
QLineEdit:focus, QPlainTextEdit:focus, QSpinBox:focus, QComboBox:focus {{
    border: 1px solid {p['accent']};
}}
QLineEdit:disabled, QPlainTextEdit:disabled, QSpinBox:disabled, QComboBox:disabled {{
    background: {p['disabled_bg']};
    color: {p['disabled_fg']};
    border-color: {p['border_soft']};
}}
QSpinBox::up-button, QSpinBox::down-button {{
    subcontrol-origin: border;
    width: 18px;
    background: {p['surface_alt']};
    border-left: 1px solid {p['border_soft']};
    border-top: 0; border-bottom: 0; border-right: 0;
    margin: 1px;
}}
QSpinBox::up-button {{ subcontrol-position: top right; border-top-right-radius: 6px; }}
QSpinBox::down-button {{ subcontrol-position: bottom right; border-bottom-right-radius: 6px; }}
QSpinBox::up-arrow, QSpinBox::down-arrow {{ width: 7px; height: 7px; }}
QComboBox QAbstractItemView {{
    background: {p['surface']};
    color: {p['text']};
    border: 1px solid {p['border']};
    selection-background-color: {p['accent_soft']};
    selection-color: {p['accent']};
    outline: 0;
}}
QPlainTextEdit#msgText {{
    background: {p['surface']};
    border: 1px solid {p['field_border']};
    border-radius: 8px;
    padding: 6px 8px;
    font-size: {base}pt;
}}
QPlainTextEdit#logText {{
    background: {p['log_bg']};
    color: {p['log_fg']};
    border: 1px solid {p['border_soft']};
    border-radius: 10px;
    padding: 6px 8px;
    font-family: "{LOG_FONT_FAMILY}", "Cascadia Mono", monospace;
    font-size: {mono}pt;
}}
QTableWidget#jobsTable {{
    background: {p['tree_bg']};
    color: {p['tree_fg']};
    border: 1px solid {p['border_soft']};
    border-radius: 10px;
    gridline-color: {p['border_soft']};
    outline: 0;
    selection-background-color: {p['tree_select_bg']};
    selection-color: {p['tree_select_fg']};
}}
QTableWidget#jobsTable::item {{ padding: 0 8px; border: none; }}
QTableWidget#jobsTable::item:selected {{
    background: {p['tree_select_bg']};
    color: {p['tree_select_fg']};
}}
QHeaderView {{ background: transparent; }}
QHeaderView::section {{
    background: {p['tree_heading_bg']};
    color: {p['tree_heading_fg']};
    border: none;
    border-bottom: 1px solid {p['border_soft']};
    padding: 8px 8px;
    font-weight: 600;
}}
QTableCornerButton::section {{
    background: {p['tree_heading_bg']};
    border: none;
}}
QTabWidget::pane {{ border: none; background: transparent; top: -1px; }}
QTabBar {{ background: transparent; qproperty-drawBase: 0; }}
QTabBar::tab {{
    background: transparent;
    color: {p['tab_fg']};
    border: none;
    border-bottom: 2px solid transparent;
    padding: 8px 18px;
    font-weight: 500;
}}
QTabBar::tab:selected {{
    color: {p['tab_selected_fg']};
    border-bottom: 2px solid {p['accent']};
    font-weight: 700;
}}
QScrollBar:vertical {{
    background: transparent;
    width: 12px;
    margin: 2px;
}}
QScrollBar::handle:vertical {{
    background: {p['scroll_bg']};
    border-radius: 5px;
    min-height: 26px;
}}
QScrollBar::handle:vertical:hover {{ background: {p['accent_border']}; }}
QScrollBar:horizontal {{
    background: transparent;
    height: 12px;
    margin: 2px;
}}
QScrollBar::handle:horizontal {{
    background: {p['scroll_bg']};
    border-radius: 5px;
    min-width: 26px;
}}
QScrollBar::handle:horizontal:hover {{ background: {p['accent_border']}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0px; height: 0px; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
QSplitter::handle {{ background: transparent; }}
QToolTip {{
    background: {p['surface']};
    color: {p['text']};
    border: 1px solid {p['border']};
    padding: 4px 6px;
}}
"""


class SchedulerWindow(QMainWindow):
    MOUSE_IDLE_SECONDS = 5.0

    def __init__(self, config_path: Path, *, app: QApplication | None = None):
        super().__init__()
        self.app = app or QApplication.instance()
        if self.app is None:
            raise RuntimeError("QApplication must be created before SchedulerWindow")
        self.prefs_path = UI_PREFS_FILE
        self.lang = load_language(self.prefs_path)
        self.theme = load_theme(self.prefs_path)
        self.font_size = load_font_size(self.prefs_path)
        self.palette = _theme_colors(self.theme)

        self.config_path = Path(config_path).expanduser().resolve()
        self.raw_config: dict[str, Any] = {}
        self.jobs: list[dict[str, Any]] = []
        self.current_index: int | None = None
        self._loading = False
        self._closing = False
        self._log_collapsed = False
        self._tab_index = 0
        self._status_text = self.t("就緒")
        self._result_text = self.t("尚未執行")
        self._result_ok: bool | None = None
        self._editing_text = ""
        self._last_window_state = None
        self._splitter_ratio_timers: list[QTimer] = []

        self.action_name: str | None = None
        self.watch_active = False
        self.stop_event = threading.Event()
        self.queue: queue.Queue = queue.Queue()
        self.worker: threading.Thread | None = None
        self.proc: subprocess.Popen | None = None
        nonce = f"{os.getpid()}_{id(self)}_{time.time_ns()}"
        self._pause_flag = Path(tempfile.gettempdir()) / f"tg_sched_pause_{nonce}.flag"
        self._auto_cursor_file = Path(tempfile.gettempdir()) / f"tg_sched_auto_cursor_{nonce}.txt"
        self._last_cursor_pos: tuple[int, int] | None = None
        self._last_user_move_time: float = time.monotonic()
        self._auto_cursor_consumed: tuple[int, int, float] | None = None
        self._auto_started = False
        self._mouse_paused = False
        self._last_pause_label = ""

        self.setWindowTitle(self.t("Telegram 排程訊息管理"))
        self.setWindowIcon(self._make_window_icon())
        self.resize(1240, 860)
        self.setMinimumSize(1060, 720)

        self._build_ui()
        self._apply_stylesheet()
        ensure_default_config(self.config_path, RESOURCE_DIR)
        self._load_config_file(initial=True)

        self._poll_timer = QTimer(self)
        self._poll_timer.timeout.connect(self._poll_queue)
        self._poll_timer.start(100)
        self._conn_timer = QTimer(self)
        self._conn_timer.timeout.connect(self._refresh_connection_badge)
        self._conn_timer.start(CONNECTION_CHECK_INTERVAL_MS)
        QTimer.singleShot(50, self._refresh_connection_badge)

    # ------------------------------------------------------------------ basics

    def t(self, text: str, **kwargs: Any) -> str:
        return translate(self.lang, text, **kwargs)

    def _localized_error(self, exc: Exception) -> str:
        msg = str(exc)
        if self.lang == "zh-Hant":
            return msg
        if msg.startswith("未知的排程類型："):
            return self.t("未知的排程類型：{kind}", kind=msg.split("：", 1)[1])
        return self.t(msg)

    def _chat_type_code(self, code_or_display: str, lang: str | None = None) -> str:
        language = lang or self.lang
        if code_or_display in CHAT_TYPE_CODES:
            return code_or_display
        for code, _label in CHAT_TYPE_DISPLAY:
            if chat_type_label(language, code) == code_or_display:
                return code
        return "any"

    def _schedule_kind_code(self, code_or_display: str, lang: str | None = None) -> str:
        language = lang or self.lang
        if code_or_display in SCHEDULE_KIND_CODES:
            return code_or_display
        for code, _label in SCHEDULE_KIND_DISPLAY:
            if schedule_kind_label(language, code) == code_or_display:
                return code
        return "times"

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
        if sched.get("weekdays") is not None:
            if self.lang == "en":
                days = ",".join(weekday_label("en", WEEKDAY_OPTIONS[i][0]) for i in sched["weekdays"])
            else:
                days = ",".join(WEEKDAY_OPTIONS[i][1] for i in sched["weekdays"])
            text += self.t(" 星期 {days}", days=days)
        return text

    def _make_window_icon(self) -> QIcon:
        pm = QPixmap(64, 64)
        pm.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pm)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setBrush(QColor("#2563EB"))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawRoundedRect(2, 2, 60, 60, 16, 16)
        painter.setPen(QColor("#FFFFFF"))
        font = QFont(UI_FONT_FAMILY, 28, QFont.Weight.Bold)
        painter.setFont(font)
        painter.drawText(pm.rect(), Qt.AlignmentFlag.AlignCenter, "✈")
        painter.end()
        return QIcon(pm)

    # ------------------------------------------------------------------ styling

    def _apply_stylesheet(self) -> None:
        self.palette = _theme_colors(self.theme)
        p = self.palette
        pal = QPalette()
        pal.setColor(QPalette.ColorRole.Window, QColor(p["bg"]))
        pal.setColor(QPalette.ColorRole.WindowText, QColor(p["text"]))
        pal.setColor(QPalette.ColorRole.Base, QColor(p["field_bg"]))
        pal.setColor(QPalette.ColorRole.AlternateBase, QColor(p["surface_alt"]))
        pal.setColor(QPalette.ColorRole.Text, QColor(p["text"]))
        pal.setColor(QPalette.ColorRole.Button, QColor(p["button_bg"]))
        pal.setColor(QPalette.ColorRole.ButtonText, QColor(p["button_fg"]))
        pal.setColor(QPalette.ColorRole.Highlight, QColor(p["accent"]))
        pal.setColor(QPalette.ColorRole.HighlightedText, QColor("#FFFFFF"))
        pal.setColor(QPalette.ColorRole.PlaceholderText, QColor(p["subtle"]))
        pal.setColor(QPalette.ColorRole.ToolTipBase, QColor(p["surface"]))
        pal.setColor(QPalette.ColorRole.ToolTipText, QColor(p["text"]))
        # Fusion style uses the Light/Midlight/Dark/Shadow roles for native
        # looking primitives such as the tab-bar base line. Leaving these at
        # their default (light-theme) values draws bright lines in dark mode.
        pal.setColor(QPalette.ColorRole.Light, QColor(p["surface"]))
        pal.setColor(QPalette.ColorRole.Midlight, QColor(p["border_soft"]))
        pal.setColor(QPalette.ColorRole.Dark, QColor(p["border"]))
        pal.setColor(QPalette.ColorRole.Mid, QColor(p["border_soft"]))
        pal.setColor(QPalette.ColorRole.Shadow, QColor(p["bg"]))
        pal.setColor(QPalette.ColorRole.BrightText, QColor("#FFFFFF"))
        pal.setColor(QPalette.ColorRole.Link, QColor(p["accent"]))
        pal.setColor(QPalette.ColorRole.LinkVisited, QColor(p["accent"]))
        self.app.setPalette(pal)
        family = UI_FONT_FAMILY if UI_FONT_FAMILY in QFontDatabase.families() else "Segoe UI"
        self.app.setFont(QFont(family, self.font_size))
        self.app.setStyleSheet(_make_stylesheet(p, self.font_size))
        if getattr(self, "jobs_table", None) is not None:
            self.jobs_table.verticalHeader().setDefaultSectionSize(max(34, int(self.font_size * 3.2)))
            QTimer.singleShot(0, self._fit_table_columns)
            QTimer.singleShot(80, self._fit_table_columns)
        if getattr(self, "log_text", None) is not None:
            log_font = QFont(LOG_FONT_FAMILY if LOG_FONT_FAMILY in QFontDatabase.families() else "Consolas")
            log_font.setPointSize(max(7, self.font_size - 1))
            self.log_text.setFont(log_font)
        if getattr(self, "msg_text", None) is not None:
            msg_font = QFont(family)
            msg_font.setPointSize(self.font_size)
            self.msg_text.setFont(msg_font)
        if getattr(self, "btn_theme_light", None) is not None:
            self.btn_theme_light.setChecked(self.theme == THEME_LIGHT)
            self.btn_theme_dark.setChecked(self.theme == THEME_DARK)
        if getattr(self, "font_value_label", None) is not None:
            self.font_value_label.setText(str(self.font_size))
            self.font_value_label.setToolTip(
                self.t("字體大小：目前 {size}（範圍 {min}–{max}，點擊重設為 {default}）",
                       size=self.font_size, min=FONT_SIZE_MIN, max=FONT_SIZE_MAX, default=FONT_SIZE_DEFAULT)
            )

    def _set_theme(self, theme: str) -> None:
        if theme not in (THEME_LIGHT, THEME_DARK):
            return
        if theme == self.theme:
            self.btn_theme_light.setChecked(self.theme == THEME_LIGHT)
            self.btn_theme_dark.setChecked(self.theme == THEME_DARK)
            return
        self.theme = theme
        save_theme(self.prefs_path, theme)
        self._apply_stylesheet()

    def _adjust_font_size(self, delta: int) -> None:
        self._set_font_size(clamp_font_size(self.font_size + delta))

    def _set_font_size(self, size: Any) -> None:
        new_size = clamp_font_size(size)
        if new_size == self.font_size:
            self._apply_stylesheet()
            return
        self.font_size = save_font_size(self.prefs_path, new_size)
        self._apply_stylesheet()

    def _refresh_connection_badge(self) -> None:
        title = detect_telegram_window()
        online = bool(title)
        self.conn_badge.setText(
            "● " + self.t("Telegram 已偵測") if online else "○ " + self.t("未偵測到 Telegram")
        )
        self.conn_badge.setToolTip((title or "").replace("\u200e", "").strip())
        if self.conn_badge.property("online") != online:
            self.conn_badge.setProperty("online", online)
            self.conn_badge.style().unpolish(self.conn_badge)
            self.conn_badge.style().polish(self.conn_badge)

    # ------------------------------------------------------------------ UI build

    def _section_heading(self, text: str) -> QLabel:
        lbl = QLabel("▍ " + text)
        lbl.setObjectName("sectionHeading")
        return lbl

    def _hint_label(self, text: str, *, wrap: bool = False) -> QLabel:
        lbl = QLabel(text)
        lbl.setObjectName("hint")
        lbl.setWordWrap(wrap)
        return lbl

    def _make_button(self, text: str, variant: str | None = None, object_name: str | None = None) -> QPushButton:
        btn = QPushButton(text)
        if variant:
            btn.setProperty("variant", variant)
        if object_name:
            btn.setObjectName(object_name)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        return btn

    def _make_spin(self, minimum: int, maximum: int, value: int = 0, width: int = 78) -> QSpinBox:
        spin = QSpinBox()
        spin.setRange(minimum, maximum)
        spin.setValue(value)
        spin.setFixedWidth(width)
        return spin

    def _build_ui(
        self,
        snapshot: dict[str, Any] | None = None,
        *,
        log_text: str = "",
        status_text: str | None = None,
        result_text: str | None = None,
        result_ok: bool | None = None,
        tab_index: int = 0,
        collapsed: bool = False,
    ) -> None:
        old_central = self.centralWidget()
        central = QWidget()
        central.setObjectName("root")
        self.setCentralWidget(central)
        root_layout = QVBoxLayout(central)
        root_layout.setContentsMargins(18, 12, 18, 8)
        root_layout.setSpacing(10)

        self._build_header(root_layout)
        self._build_toolbar(root_layout)

        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.setChildrenCollapsible(False)
        self.splitter.setHandleWidth(8)
        self._build_left_panel()
        self._build_right_panel()
        self.splitter.setStretchFactor(0, 0)
        self.splitter.setStretchFactor(1, 1)
        self.splitter.setSizes([400, 900])
        self._splitter_programmatic = False
        self._splitter_user_sized = False
        self.splitter.splitterMoved.connect(self._on_splitter_moved)
        root_layout.addWidget(self.splitter, 1)
        QTimer.singleShot(0, self._apply_splitter_ratio)

        self._build_log_panel(root_layout)
        self._build_status_row(root_layout)

        self._log_collapsed = collapsed
        self.log_text.setVisible(not collapsed)
        self.btn_log_toggle.setText(self.t("收合") if not collapsed else self.t("展開"))

        self._status_text = status_text if status_text is not None else self.t("就緒")
        self._result_text = result_text if result_text is not None else self.t("尚未執行")
        self._result_ok = result_ok
        self.status_label.setText(self._status_text)
        self._update_result_label()
        if log_text:
            self.log_text.setPlainText(log_text)
            cursor = self.log_text.textCursor()
            cursor.movePosition(cursor.MoveOperation.End)
            self.log_text.setTextCursor(cursor)

        self._refresh_table(select_index=self.current_index)
        if snapshot is not None:
            self._apply_snapshot(snapshot)
        elif self.current_index is not None:
            self._load_job(self.current_index)
        self.tabs.setCurrentIndex(max(0, min(1, tab_index)))
        try:
            self._refresh_connection_badge()
        except Exception:
            pass
        if old_central is not None:
            old_central.deleteLater()

    def _build_header(self, root_layout: QVBoxLayout) -> None:
        header = QWidget()
        hl = QHBoxLayout(header)
        hl.setContentsMargins(6, 0, 6, 2)
        hl.setSpacing(12)
        brand = QLabel("✈")
        brand.setObjectName("brandIcon")
        brand.setAlignment(Qt.AlignmentFlag.AlignCenter)
        brand.setFixedSize(44, 44)
        hl.addWidget(brand)
        title_box = QVBoxLayout()
        title_box.setSpacing(2)
        title = QLabel(self.t("Telegram 排程訊息管理"))
        title.setObjectName("title")
        subtitle = QLabel(self.t("編輯設定 → 預覽 → 立即建立排程／自動排程"))
        subtitle.setObjectName("subtitle")
        title_box.addWidget(title)
        title_box.addWidget(subtitle)
        hl.addLayout(title_box)
        hl.addStretch(1)

        self.conn_badge = QLabel("○ " + self.t("未偵測到 Telegram"))
        self.conn_badge.setObjectName("connBadge")
        self.conn_badge.setProperty("online", False)
        hl.addWidget(self.conn_badge)
        hl.addSpacing(4)

        theme_box = QFrame()
        theme_box.setObjectName("themeSwitch")
        tl = QHBoxLayout(theme_box)
        tl.setContentsMargins(3, 3, 3, 3)
        tl.setSpacing(2)
        self.theme_group = QButtonGroup(self)
        self.theme_group.setExclusive(True)
        self.btn_theme_light = self._make_button("☀ " + self.t("淺色"), object_name="themeBtn")
        self.btn_theme_dark = self._make_button("☾ " + self.t("深色"), object_name="themeBtn")
        for btn in (self.btn_theme_light, self.btn_theme_dark):
            btn.setCheckable(True)
            self.theme_group.addButton(btn)
            tl.addWidget(btn)
        self.btn_theme_light.setChecked(self.theme == THEME_LIGHT)
        self.btn_theme_dark.setChecked(self.theme == THEME_DARK)
        self.btn_theme_light.clicked.connect(lambda: self._set_theme(THEME_LIGHT))
        self.btn_theme_dark.clicked.connect(lambda: self._set_theme(THEME_DARK))
        hl.addWidget(theme_box)

        font_label = QLabel(self.t("字體大小"))
        font_label.setObjectName("hint")
        hl.addWidget(font_label)
        self.btn_font_minus = self._make_button("−", object_name="fontBtn")
        self.btn_font_minus.setToolTip(self.t("縮小字體"))
        self.btn_font_value = self._make_button(str(self.font_size), object_name="fontValue")
        self.btn_font_value.setToolTip(
            self.t("字體大小：目前 {size}（範圍 {min}–{max}，點擊重設為 {default}）",
                   size=self.font_size, min=FONT_SIZE_MIN, max=FONT_SIZE_MAX, default=FONT_SIZE_DEFAULT)
        )
        self.font_value_label = self.btn_font_value
        self.btn_font_plus = self._make_button("+", object_name="fontBtn")
        self.btn_font_plus.setToolTip(self.t("放大字體"))
        self.btn_font_minus.clicked.connect(lambda: self._adjust_font_size(-FONT_SIZE_STEP))
        self.btn_font_plus.clicked.connect(lambda: self._adjust_font_size(FONT_SIZE_STEP))
        self.btn_font_value.clicked.connect(lambda: self._set_font_size(FONT_SIZE_DEFAULT))
        hl.addWidget(self.btn_font_minus)
        hl.addWidget(self.btn_font_value)
        hl.addWidget(self.btn_font_plus)

        lang_label = QLabel(self.t("語言"))
        lang_label.setObjectName("hint")
        hl.addWidget(lang_label)
        self.lang_combo = QComboBox()
        for code, display in LANGUAGES:
            self.lang_combo.addItem(display, code)
        self.lang_combo.setCurrentIndex(max(0, [c for c, _n in LANGUAGES].index(self.lang)))
        self.lang_combo.setFixedWidth(112)
        self.lang_combo.currentIndexChanged.connect(self._on_language_changed)
        hl.addWidget(self.lang_combo)
        root_layout.addWidget(header)

    def _build_toolbar(self, root_layout: QVBoxLayout) -> None:
        card = QFrame()
        card.setObjectName("toolbarCard")
        vl = QVBoxLayout(card)
        vl.setContentsMargins(0, 0, 0, 0)
        vl.setSpacing(0)

        cfg_row = QWidget()
        cl = QHBoxLayout(cfg_row)
        cl.setContentsMargins(14, 9, 12, 9)
        cl.setSpacing(8)
        cl.addWidget(QLabel(self.t("設定檔")))
        self.config_edit = QLineEdit(str(self.config_path))
        self.config_edit.setMinimumWidth(200)
        cl.addWidget(self.config_edit, 1)
        self.btn_browse_cfg = self._make_button(self.t("瀏覽…"))
        self.btn_load = self._make_button(self.t("載入"))
        self.btn_save = self._make_button(self.t("儲存設定"))
        cl.addWidget(self.btn_browse_cfg)
        cl.addWidget(self.btn_load)
        cl.addWidget(self.btn_save)
        self._config_row = cfg_row
        vl.addWidget(cfg_row)

        divider = QFrame()
        divider.setObjectName("divider")
        divider.setFixedHeight(1)
        vl.addWidget(divider)

        action_row = QWidget()
        al = QHBoxLayout(action_row)
        al.setContentsMargins(12, 8, 12, 8)
        al.setSpacing(8)
        self.btn_preview = self._make_button(self.t("預覽"))
        self.btn_run = self._make_button(self.t("立即建立排程"), "primary")
        self.btn_watch = self._make_button(self.t("開始自動排程"), "success")
        self.btn_stop = self._make_button(self.t("停止自動排程"))
        self.btn_stop.setEnabled(False)
        self.btn_check = self._make_button(self.t("查看排程數"))
        self.btn_clear_history = self._make_button(self.t("清除歷史記錄"), "danger")
        for btn in (self.btn_preview, self.btn_run, self.btn_watch, self.btn_stop,
                    self.btn_check, self.btn_clear_history):
            al.addWidget(btn)
        al.addStretch(1)
        self.pause_label = QLabel("")
        self.pause_label.setObjectName("pauseLabel")
        al.addWidget(self.pause_label)
        self.busy_label = self.pause_label
        vl.addWidget(action_row)
        root_layout.addWidget(card)

        self.btn_browse_cfg.clicked.connect(self._browse_config)
        self.btn_load.clicked.connect(lambda: self._load_config_file())
        self.btn_save.clicked.connect(self._save_config_clicked)
        self.btn_preview.clicked.connect(lambda: self.start_action("dry-run"))
        self.btn_run.clicked.connect(lambda: self.start_action("run"))
        self.btn_watch.clicked.connect(self.start_watch)
        self.btn_stop.clicked.connect(self.stop_watch)
        self.btn_check.clicked.connect(lambda: self.start_action("check"))
        self.btn_clear_history.clicked.connect(self.clear_history)

    def _build_left_panel(self) -> None:
        left = QFrame()
        left.setObjectName("card")
        left.setMinimumWidth(360)
        # Keep the panel resizable by the user; the splitter layout gives it a
        # balanced default width and the right panel's minimum width is enforced
        # in _apply_splitter_ratio().
        left.setMaximumWidth(16777215)
        vl = QVBoxLayout(left)
        vl.setContentsMargins(14, 12, 14, 12)
        vl.setSpacing(8)
        top = QHBoxLayout()
        title = QLabel(self.t("工作清單"))
        title.setObjectName("sectionTitle")
        top.addWidget(title)
        top.addStretch(1)
        self.job_count_label = QLabel("0")
        self.job_count_label.setObjectName("badge")
        top.addWidget(self.job_count_label)
        vl.addLayout(top)

        self.jobs_table = QTableWidget(0, 5)
        self.jobs_table.setObjectName("jobsTable")
        self.jobs_table.setHorizontalHeaderLabels(
            [self.t("名稱"), self.t("對話"), self.t("類型"), self.t("排程規則"), self.t("上限")]
        )
        self.jobs_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.jobs_table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.jobs_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.jobs_table.verticalHeader().setVisible(False)
        self.jobs_table.setShowGrid(False)
        self.jobs_table.setWordWrap(False)
        self.jobs_table.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.jobs_table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.jobs_table.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.jobs_table.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        header = self.jobs_table.horizontalHeader()
        header.setHighlightSections(False)
        header.setMinimumSectionSize(48)
        for col in range(5):
            header.setSectionResizeMode(col, QHeaderView.ResizeMode.Fixed)
        header.setStretchLastSection(False)
        self.jobs_table.viewport().installEventFilter(self)
        self.jobs_table.verticalHeader().setDefaultSectionSize(max(34, int(self.font_size * 3.2)))
        self.jobs_table.itemSelectionChanged.connect(self._on_table_selection_changed)
        self.tree = self.jobs_table  # compatibility alias
        vl.addWidget(self.jobs_table, 1)

        btns = QHBoxLayout()
        btns.setSpacing(6)
        self.btn_job_add = self._make_button("＋ " + self.t("新增任務"))
        self.btn_job_dup = self._make_button(self.t("複製"))
        self.btn_job_del = self._make_button(self.t("刪除"), "danger")
        self.btn_job_del.setToolTip(self.t("按住 Ctrl 或 Shift 可同時選取多個工作，再按刪除。"))
        self.btn_job_up = self._make_button("↑")
        self.btn_job_down = self._make_button("↓")
        self.btn_job_up.setFixedWidth(38)
        self.btn_job_down.setFixedWidth(38)
        btns.addWidget(self.btn_job_add)
        btns.addWidget(self.btn_job_dup)
        btns.addWidget(self.btn_job_del)
        btns.addStretch(1)
        btns.addWidget(self.btn_job_up)
        btns.addWidget(self.btn_job_down)
        vl.addLayout(btns)
        self.splitter.addWidget(left)
        self._left_panel = left

        self.btn_job_add.clicked.connect(self._add_job)
        self.btn_job_dup.clicked.connect(self._duplicate_job)
        self.btn_job_del.clicked.connect(self._delete_job)
        self.btn_job_up.clicked.connect(lambda: self._move_job(-1))
        self.btn_job_down.clicked.connect(lambda: self._move_job(1))

    def _build_right_panel(self) -> None:
        right = QFrame()
        right.setObjectName("card")
        right.setMinimumWidth(560)
        vl = QVBoxLayout(right)
        vl.setContentsMargins(8, 4, 8, 8)
        vl.setSpacing(0)
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.tabs.setUsesScrollButtons(False)
        self.tabs.tabBar().setDrawBase(False)
        self.tab_job = QWidget()
        self.tab_global = QWidget()
        self.tabs.addTab(self.tab_job, self.t("工作設定"))
        self.tabs.addTab(self.tab_global, self.t("全域設定"))
        self._build_job_tab()
        self._build_global_tab()
        vl.addWidget(self.tabs)
        self.splitter.addWidget(right)

    def _build_job_tab(self) -> None:
        scroll = QScrollArea()
        scroll.setObjectName("tabScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        content = QWidget()
        content.setObjectName("tabContent")
        vl = QVBoxLayout(content)
        vl.setContentsMargins(16, 10, 16, 12)
        vl.setSpacing(8)

        # Category with clean white card background comes from parent card.
        row = QHBoxLayout()
        row.addStretch(1)
        self.editing_label = QLabel("")
        self.editing_label.setObjectName("editingLabel")
        row.addWidget(self.editing_label)
        vl.addLayout(row)

        vl.addWidget(self._section_heading(self.t("基本資料")))
        basic = QGridLayout()
        basic.setHorizontalSpacing(10)
        basic.setVerticalSpacing(6)
        basic.setColumnStretch(1, 2)
        basic.setColumnStretch(3, 1)
        basic.addWidget(QLabel(self.t("名稱")), 0, 0)
        self.name_edit = QLineEdit()
        self.name_edit.setObjectName("nameEdit")
        self.name_edit.setMinimumWidth(90)
        basic.addWidget(self.name_edit, 0, 1)
        basic.addWidget(QLabel(self.t("對話類型")), 0, 2)
        self.chat_type_combo = QComboBox()
        for code, _label in CHAT_TYPE_DISPLAY:
            self.chat_type_combo.addItem(chat_type_label(self.lang, code), code)
        self.chat_type_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.chat_type_combo.setMinimumContentsLength(6)
        self.chat_type_combo.setMinimumWidth(118)
        basic.addWidget(self.chat_type_combo, 0, 3)
        basic.addWidget(QLabel(self.t("最多保留")), 0, 4)
        self.max_pending_spin = self._make_spin(0, 100, 100, 64)
        basic.addWidget(self.max_pending_spin, 0, 5)
        basic.addWidget(QLabel(self.t("對話名稱")), 1, 0)
        self.chat_edit = QLineEdit()
        self.chat_edit.setObjectName("chatEdit")
        self.chat_edit.setMinimumWidth(90)
        basic.addWidget(self.chat_edit, 1, 1, 1, 5)
        basic.addWidget(self._hint_label(self.t("（需與 Telegram 顯示名稱完全一致）"), wrap=True), 2, 0, 1, 6)
        vl.addLayout(basic)

        vl.addWidget(self._section_heading(self.t("訊息內容")))
        msg_box = QFrame()
        msg_box.setObjectName("sectionBox")
        ml = QVBoxLayout(msg_box)
        ml.setContentsMargins(12, 8, 12, 10)
        ml.setSpacing(6)
        mode_row = QHBoxLayout()
        mode_row.setSpacing(12)
        self.msg_mode_group = QButtonGroup(self)
        self.radio_text = QRadioButton(self.t("直接輸入"))
        self.radio_file = QRadioButton(self.t("讀取文字檔（message_file）"))
        self.radio_text.setChecked(True)
        self.msg_mode_group.addButton(self.radio_text)
        self.msg_mode_group.addButton(self.radio_file)
        mode_row.addWidget(self.radio_text)
        mode_row.addWidget(self.radio_file)
        mode_row.addStretch(1)
        self.msg_info_label = self._hint_label("0 / 4096 (UTF-16)")
        mode_row.addWidget(self.msg_info_label)
        ml.addLayout(mode_row)
        file_row = QHBoxLayout()
        file_row.setSpacing(8)
        self.msg_file_edit = QLineEdit()
        self.msg_file_edit.setPlaceholderText(self.t("（未選擇檔案；使用「讀取文字檔」模式時必填）"))
        self.msg_file_edit.setMinimumWidth(90)
        file_row.addWidget(self.msg_file_edit, 1)
        self.btn_msg_file = self._make_button(self.t("瀏覽文字檔…"))
        file_row.addWidget(self.btn_msg_file)
        ml.addLayout(file_row)
        self.msg_text = QPlainTextEdit()
        self.msg_text.setObjectName("msgText")
        self.msg_text.setMinimumHeight(72)
        self.msg_text.setMaximumHeight(108)
        self.msg_text.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.msg_text.setTabChangesFocus(True)
        ml.addWidget(self.msg_text, 1)
        vl.addWidget(msg_box)

        vl.addWidget(self._section_heading(self.t("排程時間")))
        sched_box = QFrame()
        sched_box.setObjectName("sectionBox")
        sl = QVBoxLayout(sched_box)
        sl.setContentsMargins(12, 8, 12, 10)
        sl.setSpacing(6)
        kind_row = QHBoxLayout()
        kind_row.addWidget(QLabel(self.t("規則類型")))
        self.sched_kind_combo = QComboBox()
        for code, _label in SCHEDULE_KIND_DISPLAY:
            self.sched_kind_combo.addItem(schedule_kind_label(self.lang, code), code)
        self.sched_kind_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.sched_kind_combo.setMinimumContentsLength(8)
        self.sched_kind_combo.setMinimumWidth(160)
        kind_row.addWidget(self.sched_kind_combo, 1)
        sl.addLayout(kind_row)

        self.sched_stack = QStackedWidget()
        sl.addWidget(self.sched_stack)

        # times page
        times_page = QWidget()
        tl = QVBoxLayout(times_page)
        tl.setContentsMargins(0, 2, 0, 0)
        tl.setSpacing(5)
        row_time = QHBoxLayout()
        row_time.setSpacing(8)
        row_time.addWidget(QLabel(self.t("時間（HH:MM）")))
        self.times_edit = QLineEdit()
        self.times_edit.setPlaceholderText("00:00, 12:00")
        self.times_edit.setMinimumWidth(90)
        row_time.addWidget(self.times_edit, 1)
        tl.addLayout(row_time)
        tl.addWidget(self._hint_label(self.t("多個時間以逗號分隔，例如 00:00, 12:00"), wrap=True))
        row_week = QHBoxLayout()
        row_week.setSpacing(4)
        self.weekdays_enabled = QCheckBox(self.t("限制星期"))
        row_week.addWidget(self.weekdays_enabled)
        row_week.addStretch(1)
        tl.addLayout(row_week)
        row_weekdays = QHBoxLayout()
        row_weekdays.setSpacing(4)
        self.weekday_checks: dict[str, QPushButton] = {}
        for code, _label in WEEKDAY_OPTIONS:
            label = weekday_label(self.lang, code)
            chip = self._make_button(label, object_name="weekdayChip")
            chip.setCheckable(True)
            chip_width = max(32, self.fontMetrics().horizontalAdvance(label) + 16)
            chip.setFixedSize(chip_width, 28)
            chip.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
            self.weekday_checks[code] = chip
            row_weekdays.addWidget(chip)
        row_weekdays.addStretch(1)
        tl.addLayout(row_weekdays)
        row_dates = QHBoxLayout()
        row_dates.setSpacing(8)
        row_dates.addWidget(QLabel(self.t("開始日期（選填）")))
        self.start_date_edit = QLineEdit()
        self.start_date_edit.setMinimumWidth(80)
        self.start_date_edit.setPlaceholderText("YYYY-MM-DD")
        row_dates.addWidget(self.start_date_edit, 1)
        row_dates.addWidget(QLabel(self.t("結束日期（選填）")))
        self.end_date_edit = QLineEdit()
        self.end_date_edit.setMinimumWidth(80)
        self.end_date_edit.setPlaceholderText("YYYY-MM-DD")
        row_dates.addWidget(self.end_date_edit, 1)
        row_dates.addWidget(self._hint_label("YYYY-MM-DD"))
        tl.addLayout(row_dates)
        self.sched_stack.addWidget(times_page)

        # interval page
        interval_page = QWidget()
        il = QVBoxLayout(interval_page)
        il.setContentsMargins(0, 2, 0, 0)
        il.setSpacing(6)
        row_interval = QHBoxLayout()
        row_interval.setSpacing(8)
        row_interval.addWidget(QLabel(self.t("每")))
        self.every_minutes_spin = self._make_spin(1, 1440, 60, 72)
        row_interval.addWidget(self.every_minutes_spin)
        row_interval.addWidget(QLabel(self.t("分鐘；每日")))
        self.active_start_edit = QLineEdit("09:00")
        self.active_start_edit.setFixedWidth(68)
        row_interval.addWidget(self.active_start_edit)
        row_interval.addWidget(QLabel(self.t("至")))
        self.active_end_edit = QLineEdit("21:00")
        self.active_end_edit.setFixedWidth(68)
        row_interval.addWidget(self.active_end_edit)
        row_interval.addStretch(1)
        il.addLayout(row_interval)
        il.addWidget(self._hint_label(self.t("HH:MM，結束可填 24:00"), wrap=True))
        row_idates = QHBoxLayout()
        row_idates.setSpacing(8)
        row_idates.addWidget(QLabel(self.t("開始日期（選填）")))
        self.interval_start_edit = QLineEdit()
        self.interval_start_edit.setMinimumWidth(80)
        self.interval_start_edit.setPlaceholderText("YYYY-MM-DD")
        row_idates.addWidget(self.interval_start_edit, 1)
        row_idates.addWidget(QLabel(self.t("結束日期（選填）")))
        self.interval_end_edit = QLineEdit()
        self.interval_end_edit.setMinimumWidth(80)
        self.interval_end_edit.setPlaceholderText("YYYY-MM-DD")
        row_idates.addWidget(self.interval_end_edit, 1)
        row_idates.addWidget(self._hint_label("YYYY-MM-DD"))
        il.addLayout(row_idates)
        self.sched_stack.addWidget(interval_page)

        # once page
        once_page = QWidget()
        ol = QGridLayout(once_page)
        ol.setContentsMargins(0, 2, 0, 0)
        ol.setHorizontalSpacing(8)
        ol.setVerticalSpacing(6)
        ol.setColumnStretch(1, 1)
        ol.addWidget(QLabel(self.t("日期時間")), 0, 0)
        self.once_edit = QLineEdit()
        self.once_edit.setPlaceholderText("2026-12-31 12:00")
        ol.addWidget(self.once_edit, 0, 1)
        ol.addWidget(self._hint_label(self.t("格式 YYYY-MM-DD HH:MM（本地時間）；多筆請用分號分隔"), wrap=True), 1, 0, 1, 2)
        self.sched_stack.addWidget(once_page)
        vl.addWidget(sched_box)

        apply_row = QHBoxLayout()
        apply_row.setSpacing(8)
        self.btn_apply_job = self._make_button(self.t("套用此工作"), "primary")
        self.btn_reload_job = self._make_button(self.t("重新載入此工作"))
        apply_row.addWidget(self.btn_apply_job)
        apply_row.addWidget(self.btn_reload_job)
        apply_row.addStretch(1)
        vl.addLayout(apply_row)
        vl.addWidget(self._hint_label(self.t("執行或儲存設定時會自動套用目前編輯內容"), wrap=True))
        vl.addStretch(1)
        scroll.setWidget(content)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        tab_layout = QVBoxLayout(self.tab_job)
        tab_layout.setContentsMargins(0, 0, 0, 0)
        tab_layout.addWidget(scroll)

        self.name_edit.textChanged.connect(self._update_editing_label)
        self.radio_text.toggled.connect(self._on_mode_changed)
        self.radio_file.toggled.connect(self._on_mode_changed)
        self.btn_msg_file.clicked.connect(self._browse_message_file)
        self.msg_file_edit.editingFinished.connect(self._on_msg_file_finished)
        self.msg_text.textChanged.connect(self._update_msg_info)
        self.sched_kind_combo.currentIndexChanged.connect(self._on_sched_kind_changed)
        self.weekdays_enabled.toggled.connect(self._on_weekday_toggle)
        self.btn_apply_job.clicked.connect(self._apply_button_clicked)
        self.btn_reload_job.clicked.connect(self._reload_job_clicked)
        self._msg_mode = "text"
        self._update_msg_mode_widgets()
        self._update_msg_info()
        self._on_weekday_toggle()
        self._show_schedule_page("times")

    def _build_global_tab(self) -> None:
        scroll = QScrollArea()
        scroll.setObjectName("tabScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        content = QWidget()
        content.setObjectName("tabContent")
        vl = QVBoxLayout(content)
        vl.setContentsMargins(18, 12, 18, 16)
        vl.setSpacing(10)
        vl.addWidget(self._section_heading(self.t("一般設定")))
        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(7)
        grid.setColumnStretch(1, 1)
        grid.setColumnStretch(2, 1)
        rows = [
            ("時區（IANA 名稱）", "timezone_edit", "Asia/Hong_Kong"),
            ("最小提前量（秒）", "min_lead_spin", "例如 120；太接近現在的時間會被略過"),
            ("自動排程間隔（秒）", "watch_interval_spin", "每隔幾秒重新檢查並補上排程"),
            ("狀態檔（state.json）", "state_file_edit", "相對於設定檔資料夾"),
            ("日誌資料夾", "log_dir_edit", "失敗截圖與 tg_sched.log 所在位置"),
        ]
        for i, (label, attr, hint) in enumerate(rows):
            grid.addWidget(QLabel(self.t(label)), i, 0)
            if attr == "timezone_edit":
                w = QLineEdit()
            elif attr == "min_lead_spin":
                w = self._make_spin(0, 86400, 120, 110)
            elif attr == "watch_interval_spin":
                w = self._make_spin(5, 86400, 300, 110)
            elif attr == "state_file_edit":
                w = QLineEdit()
            else:
                w = QLineEdit()
            setattr(self, attr, w)
            grid.addWidget(w, i, 1)
            grid.addWidget(self._hint_label(self.t(hint), wrap=True), i, 2)
        vl.addLayout(grid)

        vl.addWidget(self._section_heading(self.t("Telegram 視窗")))
        win_box = QFrame()
        win_box.setObjectName("sectionBox")
        wl = QVBoxLayout(win_box)
        wl.setContentsMargins(12, 10, 12, 10)
        wl.setSpacing(6)
        row = QHBoxLayout()
        for label, attr, minimum, maximum, default in (
            ("X", "win_x_spin", 0, 10000, 100),
            ("Y", "win_y_spin", 0, 10000, 100),
            ("寬度", "win_w_spin", 1000, 4000, 1500),
            ("高度", "win_h_spin", 700, 2500, 1000),
        ):
            row.addWidget(QLabel(self.t(label)))
            spin = self._make_spin(minimum, maximum, default, 76)
            setattr(self, attr, spin)
            row.addWidget(spin)
        row.addStretch(1)
        wl.addLayout(row)
        self.win_restore_cb = QCheckBox(self.t("操作後還原 Telegram 視窗位置與大小"))
        self.win_restore_cb.setChecked(True)
        wl.addWidget(self.win_restore_cb)
        wl.addWidget(self._hint_label(self.t("視窗至少 1200x800，建議 1500x1000；建立排程或自動排程期間請勿移動 Telegram 視窗。"), wrap=True))
        vl.addWidget(win_box)

        vl.addWidget(self._section_heading(self.t("說明")))
        about = QLabel(self.t(
            "• Telegram 原生排程是一次性的，重複規則由本工具展開並建立多筆原生排程。\n"
            "• 每個對話最多 100 則待發排程；「自動排程」會定時補滿空出的名額。\n"
            "• 「立即建立排程」與「自動排程」會實際操作已登入的 Telegram Desktop，期間請保持桌面解鎖。\n"
            "• 「查看排程數」只讀取設定中對話的已排程數量，不會建立或刪除訊息。"
        ))
        about.setWordWrap(True)
        vl.addWidget(about)
        vl.addStretch(1)
        scroll.setWidget(content)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        tab_layout = QVBoxLayout(self.tab_global)
        tab_layout.setContentsMargins(0, 0, 0, 0)
        tab_layout.addWidget(scroll)

    def _build_log_panel(self, root_layout: QVBoxLayout) -> None:
        card = QFrame()
        card.setObjectName("card")
        vl = QVBoxLayout(card)
        vl.setContentsMargins(14, 8, 14, 10)
        vl.setSpacing(6)
        header = QHBoxLayout()
        header.setSpacing(6)
        title = QLabel(self.t("執行日誌"))
        title.setObjectName("sectionTitle")
        header.addWidget(title)
        header.addStretch(1)
        self.result_label = QLabel("")
        self.result_label.setObjectName("resultOk")
        header.addWidget(self.result_label)
        self.btn_log_toggle = self._make_button(self.t("收合"), object_name="logToggle")
        self.btn_log_toggle.clicked.connect(self._toggle_log)
        header.addWidget(self.btn_log_toggle)
        vl.addLayout(header)
        self.log_text = QPlainTextEdit()
        self.log_text.setObjectName("logText")
        self.log_text.setReadOnly(True)
        self.log_text.setFixedHeight(96)
        self.log_text.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        vl.addWidget(self.log_text)
        root_layout.addWidget(card)
        self._log_card = card

    def _build_status_row(self, root_layout: QVBoxLayout) -> None:
        row = QWidget()
        row.setObjectName("transparent")
        hl = QHBoxLayout(row)
        hl.setContentsMargins(8, 0, 8, 2)
        self.status_label = QLabel(self.t("就緒"))
        self.status_label.setObjectName("statusLabel")
        hl.addWidget(self.status_label)
        hl.addStretch(1)
        footer = self._hint_label("Telegram Desktop 原生排程 · v" + APP_VERSION)
        footer.setObjectName("mutedHint")
        hl.addWidget(footer)
        root_layout.addWidget(row)

    def _toggle_log(self) -> None:
        self._log_collapsed = not self._log_collapsed
        self.log_text.setVisible(not self._log_collapsed)
        self.btn_log_toggle.setText(self.t("展開") if self._log_collapsed else self.t("收合"))

    def _update_result_label(self) -> None:
        if self._result_ok is None:
            self.result_label.setText("○ " + self._result_text)
        elif self._result_ok:
            self.result_label.setText("✓ " + self._result_text)
        else:
            self.result_label.setText("✕ " + self._result_text)
        self.result_label.setObjectName("resultOk" if self._result_ok is not False else "resultFail")
        self.result_label.style().unpolish(self.result_label)
        self.result_label.style().polish(self.result_label)

    # ------------------------------------------------------------------ form state

    def _update_editing_label(self, *_args: Any) -> None:
        if getattr(self, "editing_label", None) is None:
            return
        name = normalize_single_line(self.name_edit.text()) if hasattr(self, "name_edit") else ""
        if not name and self.current_index is not None:
            name = f"job-{self.current_index + 1}"
        self.editing_label.setText(self.t("正在編輯：{name}", name=name or "—"))

    def _snapshot_form(self) -> dict[str, Any] | None:
        if getattr(self, "name_edit", None) is None:
            return None
        global_snapshot = {
            "timezone": self.timezone_edit.text(),
            "min_lead": self.min_lead_spin.value(),
            "watch_interval": self.watch_interval_spin.value(),
            "state_file": self.state_file_edit.text(),
            "log_dir": self.log_dir_edit.text(),
            "x": self.win_x_spin.value(),
            "y": self.win_y_spin.value(),
            "w": self.win_w_spin.value(),
            "h": self.win_h_spin.value(),
            "restore": self.win_restore_cb.isChecked(),
        }
        return {
            "current_index": self.current_index,
            "name": self.name_edit.text(),
            "chat": self.chat_edit.text(),
            "chat_type": self.chat_type_combo.currentData(),
            "max_pending": self.max_pending_spin.value(),
            "msg_mode": self._msg_mode,
            "msg_text": self.msg_text.toPlainText(),
            "msg_file": self.msg_file_edit.text(),
            "sched_kind": self.sched_kind_combo.currentData(),
            "times": self.times_edit.text(),
            "weekdays_enabled": self.weekdays_enabled.isChecked(),
            "weekday_codes": [code for code, btn in self.weekday_checks.items() if btn.isChecked()],
            "times_start": self.start_date_edit.text(),
            "times_end": self.end_date_edit.text(),
            "every_minutes": self.every_minutes_spin.value(),
            "active_start": self.active_start_edit.text(),
            "active_end": self.active_end_edit.text(),
            "interval_start": self.interval_start_edit.text(),
            "interval_end": self.interval_end_edit.text(),
            "once": self.once_edit.text(),
            "global": global_snapshot,
            "log_collapsed": self._log_collapsed,
        }

    def _apply_snapshot(self, snap: dict[str, Any]) -> None:
        self._loading = True
        try:
            self.current_index = snap.get("current_index")
            if self.current_index is not None:
                self._select_row(self.current_index)
            self.name_edit.setText(snap.get("name", ""))
            self.chat_edit.setText(snap.get("chat", ""))
            self._set_combo_data(self.chat_type_combo, snap.get("chat_type", "any"))
            self.max_pending_spin.setValue(int(snap.get("max_pending", 100)))
            self._set_msg_mode(snap.get("msg_mode", "text"))
            self.msg_file_edit.setText(snap.get("msg_file", ""))
            self._set_plain_text(self.msg_text, snap.get("msg_text", ""))
            self._set_combo_data(self.sched_kind_combo, snap.get("sched_kind", "times"))
            self.times_edit.setText(snap.get("times", ""))
            self.weekdays_enabled.setChecked(bool(snap.get("weekdays_enabled", False)))
            codes = set(snap.get("weekday_codes", []))
            for code, btn in self.weekday_checks.items():
                btn.setChecked(code in codes)
            self.start_date_edit.setText(snap.get("times_start", ""))
            self.end_date_edit.setText(snap.get("times_end", ""))
            self.every_minutes_spin.setValue(int(snap.get("every_minutes", 60)))
            self.active_start_edit.setText(snap.get("active_start", "09:00"))
            self.active_end_edit.setText(snap.get("active_end", "21:00"))
            self.interval_start_edit.setText(snap.get("interval_start", ""))
            self.interval_end_edit.setText(snap.get("interval_end", ""))
            self.once_edit.setText(snap.get("once", ""))
            self._update_msg_mode_widgets()
            self._update_msg_info()
            self._on_weekday_toggle()
            self._show_schedule_page(self.sched_kind_combo.currentData() or "times")
            g = snap.get("global") or {}
            self.timezone_edit.setText(g.get("timezone", self.timezone_edit.text()))
            self.min_lead_spin.setValue(int(g.get("min_lead", self.min_lead_spin.value())))
            self.watch_interval_spin.setValue(int(g.get("watch_interval", self.watch_interval_spin.value())))
            self.state_file_edit.setText(g.get("state_file", self.state_file_edit.text()))
            self.log_dir_edit.setText(g.get("log_dir", self.log_dir_edit.text()))
            self.win_x_spin.setValue(int(g.get("x", self.win_x_spin.value())))
            self.win_y_spin.setValue(int(g.get("y", self.win_y_spin.value())))
            self.win_w_spin.setValue(int(g.get("w", self.win_w_spin.value())))
            self.win_h_spin.setValue(int(g.get("h", self.win_h_spin.value())))
            self.win_restore_cb.setChecked(bool(g.get("restore", True)))
            self._update_editing_label()
        finally:
            self._loading = False

    @staticmethod
    def _set_combo_data(combo: QComboBox, code: Any) -> None:
        idx = combo.findData(code)
        combo.setCurrentIndex(idx if idx >= 0 else 0)

    @staticmethod
    def _set_plain_text(edit: QPlainTextEdit, text: str) -> None:
        blocked = edit.blockSignals(True)
        edit.setPlainText(text)
        edit.blockSignals(blocked)

    def _rebuild_ui(self) -> None:
        snap = self._snapshot_form()
        log = self.log_text.toPlainText()
        status = self.status_label.text()
        result = self._result_text
        result_ok = self._result_ok
        tab_index = self.tabs.currentIndex() if getattr(self, "tabs", None) is not None else 0
        collapsed = self._log_collapsed
        self._build_ui(snap, log_text=log, status_text=status, result_text=result,
                       result_ok=result_ok, tab_index=tab_index, collapsed=collapsed)
        self._apply_stylesheet()

    def _on_language_changed(self, _index: int) -> None:
        if self._loading:
            return
        code = self.lang_combo.currentData()
        if code == self.lang or code not in [c for c, _n in LANGUAGES]:
            return
        self.lang = code
        save_language(self.prefs_path, code)
        self._rebuild_ui()

    # ------------------------------------------------------------------ log/status

    def _append_log(self, text: str) -> None:
        if not text:
            return
        self.log_text.appendPlainText(text.rstrip("\n"))
        doc = self.log_text.document()
        if doc.blockCount() > 4000:
            cursor = self.log_text.textCursor()
            cursor.movePosition(cursor.MoveOperation.Start)
            cursor.movePosition(cursor.MoveOperation.Down, cursor.MoveMode.KeepAnchor, 1000)
            cursor.removeSelectedText()
            cursor.deleteChar()
        scrollbar = self.log_text.verticalScrollBar()
        scrollbar.setValue(scrollbar.maximum())

    def _log(self, text: str) -> None:
        self._append_log(f"[{time.strftime('%H:%M:%S')}] {text}")

    def _set_status(self, text: str) -> None:
        self._status_text = text
        self.status_label.setText(text)

    # ------------------------------------------------------------------ config

    def _browse_config(self) -> None:
        initial = self.config_path.parent if self.config_path else SCRIPT_DIR
        path, _ = QFileDialog.getOpenFileName(
            self, self.t("選擇設定檔"), str(initial),
            f"{self.t('JSON 設定檔')} (*.json);;{self.t('所有檔案')} (*.*)",
        )
        if path:
            self.config_edit.setText(str(Path(path).resolve()))
            self._load_config_file()

    def _load_config_file(self, initial: bool = False) -> bool:
        if self._busy():
            return False
        raw_path = self.config_edit.text().strip()
        if not raw_path:
            if not initial:
                QMessageBox.critical(self, self.t("設定檔"), self.t("請輸入設定檔路徑。"))
            return False
        path = Path(raw_path).expanduser()
        if not path.is_absolute():
            path = (Path.cwd() / path).resolve()
        try:
            raw = json.loads(path.read_text(encoding="utf-8-sig"))
            prepare_config(raw, path.parent)
        except Exception as exc:
            self._log(self.t("載入設定失敗：{error}", error=exc))
            if not initial:
                QMessageBox.critical(self, self.t("載入設定失敗"), self._localized_error(exc))
            else:
                self._set_status(self.t("尚未載入設定"))
            self.jobs = []
            self.current_index = None
            if hasattr(self, "jobs_table"):
                self._refresh_table()
            return False
        self.config_path = path
        self.config_edit.setText(str(path))
        self.raw_config = raw
        self._populate_global_fields(raw)
        self.jobs = copy.deepcopy(raw.get("jobs") or [])
        self.current_index = 0 if self.jobs else None
        self._refresh_table(select_index=self.current_index)
        if self.current_index is not None:
            self._load_job(self.current_index)
        self.setWindowTitle(f"{self.t('Telegram 排程訊息管理')} — {path.name}")
        self._log(self.t("已載入設定檔：{path}（{count} 個工作）", path=path, count=len(self.jobs)))
        self._set_status(self.t("就緒｜設定檔：{name}｜工作 {n} 筆", name=path.name, n=len(self.jobs)))
        return True

    def _populate_global_fields(self, raw: dict[str, Any]) -> None:
        gw = raw.get("window") or {}
        self.timezone_edit.setText(str(raw.get("timezone") or ""))
        self.min_lead_spin.setValue(int(raw.get("min_lead_seconds", 120)))
        self.watch_interval_spin.setValue(int(raw.get("watch_interval_seconds", 300)))
        self.state_file_edit.setText(str(raw.get("state_file", "state.json")))
        self.log_dir_edit.setText(str(raw.get("log_dir", "logs")))
        self.win_x_spin.setValue(int(gw.get("x", 100)))
        self.win_y_spin.setValue(int(gw.get("y", 100)))
        self.win_w_spin.setValue(int(gw.get("width", 1500)))
        self.win_h_spin.setValue(int(gw.get("height", 1000)))
        self.win_restore_cb.setChecked(bool(gw.get("restore", True)))

    def _collect_global_raw(self) -> dict[str, Any]:
        tz = self.timezone_edit.text().strip()
        return {
            "timezone": tz or None,
            "window": {
                "x": self.win_x_spin.value(),
                "y": self.win_y_spin.value(),
                "width": self.win_w_spin.value(),
                "height": self.win_h_spin.value(),
                "restore": bool(self.win_restore_cb.isChecked()),
            },
            "min_lead_seconds": self.min_lead_spin.value(),
            "watch_interval_seconds": self.watch_interval_spin.value(),
            "state_file": self.state_file_edit.text().strip(),
            "log_dir": self.log_dir_edit.text().strip(),
            "jobs": copy.deepcopy(self.jobs),
        }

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
                QMessageBox.critical(self, self.t("設定錯誤"), self._localized_error(exc))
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
                QMessageBox.critical(self, self.t("儲存設定失敗"), self._localized_error(exc))
            return False
        self.raw_config = copy.deepcopy(raw)
        self._log(self.t("設定已儲存：{path}", path=path))
        self._set_status(self.t("設定已儲存｜{name}", name=path.name))
        return True

    def _save_config_clicked(self) -> None:
        if self._save_config():
            QMessageBox.information(self, self.t("已儲存"),
                                    self.t("設定已儲存到：\n{path}", path=self.config_path))

    # ------------------------------------------------------------------ jobs list

    def _job_row_values(self, job: dict[str, Any], index: int) -> tuple[str, ...]:
        name = str(job.get("name") or f"job-{index + 1}")
        chat = str(job.get("chat") or self.t("（未設定）"))
        ctype = str(job.get("chat_type", "any"))
        type_label = chat_type_label(self.lang, ctype) if ctype in CHAT_TYPE_CODES else ctype
        schedule = self._schedule_display(job.get("schedule"))
        return name, chat, type_label, schedule, str(job.get("max_pending", 100))

    def _refresh_table(self, select_index: int | None = None) -> None:
        if getattr(self, "jobs_table", None) is None:
            return
        blocked = self.jobs_table.blockSignals(True)
        try:
            self.jobs_table.setRowCount(len(self.jobs))
            for i, job in enumerate(self.jobs):
                values = self._job_row_values(job, i)
                for col, val in enumerate(values):
                    item = QTableWidgetItem(val)
                    item.setToolTip(val)
                    if col == 4:
                        item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                    elif col == 2:
                        item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                    self.jobs_table.setItem(i, col, item)
            self.job_count_label.setText(self.t("{count} 個任務", count=len(self.jobs)))
            if select_index is not None and 0 <= select_index < len(self.jobs):
                self.jobs_table.selectRow(select_index)
            elif len(self.jobs) == 0:
                self.jobs_table.clearSelection()
        finally:
            self.jobs_table.blockSignals(blocked)
        self._update_editing_label()
        self._update_delete_button()
        QTimer.singleShot(0, self._fit_table_columns)
        QTimer.singleShot(80, self._fit_table_columns)

    def eventFilter(self, watched, event) -> bool:  # noqa: N802 - Qt API name
        table = getattr(self, "jobs_table", None)
        if table is not None and watched is table.viewport() and event.type() == QEvent.Type.Resize:
            # Fit synchronously before the repaint that follows this resize;
            # otherwise the header and rows can be shown with the old widths
            # for one or more frames after maximizing/restoring the window.
            self._fit_table_columns()
            QTimer.singleShot(0, self._fit_table_columns)
            QTimer.singleShot(80, self._fit_table_columns)
        return super().eventFilter(watched, event)

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt API name
        super().resizeEvent(event)
        if not getattr(self, "_splitter_user_sized", False):
            self._schedule_splitter_ratio()

    def changeEvent(self, event) -> None:  # noqa: N802 - Qt API name
        super().changeEvent(event)
        if event.type() != QEvent.Type.WindowStateChange:
            return
        state = self.windowState()
        if state == getattr(self, "_last_window_state", None):
            return
        self._last_window_state = state
        # Maximizing/restoring changes the available width abruptly.  Drop a
        # manual splitter width so the job list returns to its normal ratio,
        # then apply it again after the native window has settled.
        self._splitter_user_sized = False
        self._schedule_splitter_ratio(extra_delay_ms=160)

    def _schedule_splitter_ratio(self, *, extra_delay_ms: int = 0) -> None:
        if getattr(self, "_splitter_user_sized", False):
            return
        delays = [0, 60]
        if extra_delay_ms:
            delays.append(extra_delay_ms)
        for delay in delays:
            timer = QTimer(self)
            timer.setSingleShot(True)
            timer.timeout.connect(self._apply_splitter_ratio)
            timer.timeout.connect(lambda t=timer: self._splitter_ratio_timers.remove(t) if t in self._splitter_ratio_timers else None)
            self._splitter_ratio_timers.append(timer)
            timer.start(delay)

    def _on_splitter_moved(self, _pos: int, _index: int) -> None:
        if not getattr(self, "_splitter_programmatic", False):
            self._splitter_user_sized = True

    def _apply_splitter_ratio(self) -> None:
        """Keep the job list at a balanced share and let the settings panel grow."""
        splitter = getattr(self, "splitter", None)
        if splitter is None or splitter.count() < 2 or getattr(self, "_splitter_programmatic", False):
            return
        total = splitter.width()
        if total < 300:
            return
        right_min = 560
        # Keep the same 36 % share at every width (including maximized
        # windows).  The old 500 px cap made the list look cramped once the
        # window was maximized.
        left = int(round(total * 0.36))
        left = max(340, left)
        left = min(left, max(300, total - right_min))
        if left <= 0 or total - left <= 0:
            return
        current = splitter.sizes()
        target = [left, total - left]
        if len(current) == 2 and abs(current[0] - target[0]) <= 1:
            return
        self._splitter_programmatic = True
        try:
            splitter.setSizes(target)
        finally:
            self._splitter_programmatic = False

    def _fit_table_columns(self) -> None:
        """Distribute the table width across all five columns with no blank gutter."""
        table = getattr(self, "jobs_table", None)
        if table is None:
            return
        try:
            available = int(table.viewport().width())
        except Exception:
            return
        if available < 120:
            return
        metrics = table.fontMetrics()
        headers = [self.t("名稱"), self.t("對話"), self.t("類型"), self.t("排程規則"), self.t("上限")]
        # Every header must stay readable at any supported window/font size; long
        # cell values are elided (with a tooltip) before any heading is clipped.
        header_floors = [max(36, metrics.horizontalAdvance(h) + 20) for h in headers]
        mins: list[int] = []
        for col, header in enumerate(headers):
            width = metrics.horizontalAdvance(header) + 26
            for row in range(table.rowCount()):
                item = table.item(row, col)
                if item is not None:
                    width = max(width, metrics.horizontalAdvance(item.text()) + 22)
            mins.append(max(44, width))
        total_min = sum(mins)
        weights = [2.2, 1.3, 0.6, 2.0, 0.5]
        total_weight = sum(weights)
        min_cell = 28 if total_min > available else 44
        if available < 5 * min_cell:
            min_cell = max(18, available // 5)
        if total_min <= available:
            extra = available - total_min
            widths = [mins[i] + int(extra * weights[i] / total_weight) for i in range(5)]
            widths[3] += available - sum(widths)
        else:
            if sum(header_floors) <= available:
                # Start from readable headers, then satisfy content widths in
                # priority order (name/chat/type/limit before the long schedule
                # summary). Any leftover is distributed using the same weights
                # as the roomy branch so the table always fills its viewport.
                widths = list(header_floors)
                remaining = available - sum(widths)
                for idx in (0, 1, 2, 4, 3):
                    if remaining <= 0:
                        break
                    add = min(remaining, max(0, mins[idx] - widths[idx]))
                    widths[idx] += add
                    remaining -= add
                if remaining > 0:
                    for idx in range(5):
                        add = int(remaining * weights[idx] / total_weight)
                        widths[idx] += add
                    widths[4] += available - sum(widths)
            else:
                # Extremely narrow viewport: shrink proportionally as a last
                # resort while keeping the exact viewport width.
                floors_total = sum(header_floors)
                widths = [max(18, int(header_floors[i] * available / floors_total)) for i in range(5)]
                widths[3] += available - sum(widths)
            widths[3] += available - sum(widths)
        widths[3] += available - sum(widths)
        header = table.horizontalHeader()
        header.setMinimumSectionSize(18)
        blocked = header.blockSignals(True)
        try:
            for col, width in enumerate(widths):
                header.resizeSection(col, max(18, width))
        finally:
            header.blockSignals(blocked)

    def _update_tree_item(self, index: int) -> None:
        if not (0 <= index < len(self.jobs)):
            return
        values = self._job_row_values(self.jobs[index], index)
        for col, val in enumerate(values):
            item = QTableWidgetItem(val)
            item.setToolTip(val)
            if col == 4:
                item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            elif col == 2:
                item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self.jobs_table.setItem(index, col, item)

    def _select_row(self, index: int) -> None:
        if 0 <= index < self.jobs_table.rowCount():
            blocked = self.jobs_table.blockSignals(True)
            try:
                self.jobs_table.selectRow(index)
            finally:
                self.jobs_table.blockSignals(blocked)

    def _selected_job_rows(self) -> list[int]:
        rows: set[int] = set()
        model = self.jobs_table.selectionModel()
        if model is not None:
            for index in model.selectedRows():
                row = index.row()
                if 0 <= row < len(self.jobs):
                    rows.add(row)
        if not rows and self.current_index is not None and 0 <= self.current_index < len(self.jobs):
            rows.add(self.current_index)
        return sorted(rows)

    def _update_delete_button(self) -> None:
        button = getattr(self, "btn_job_del", None)
        if button is None:
            return
        count = len(self._selected_job_rows())
        if count > 1:
            button.setText(self.t("刪除選取（{count}）", count=count))
        else:
            button.setText(self.t("刪除"))

    def _on_table_selection_changed(self) -> None:
        if self._loading:
            return
        model = self.jobs_table.selectionModel()
        rows = sorted(
            {
                index.row()
                for index in (model.selectedRows() if model is not None else [])
                if 0 <= index.row() < len(self.jobs)
            }
        )
        self._update_delete_button()
        if not rows:
            return
        row = rows[0]
        if len(rows) > 1 and self.current_index in rows:
            # Multi-selection: keep the current editor anchored to the job
            # that was loaded before the extra rows were Ctrl/Shift-clicked.
            return
        if row == self.current_index:
            return
        old_index = self.current_index
        if old_index is not None:
            try:
                self._apply_editor(show_errors=False)
            except ConfigError:
                # Keep the old in-memory job; discard invalid edit rather than
                # silently losing the selection.
                self._refresh_table(select_index=old_index)
                return
        self.current_index = row
        self._load_job(row)

    def _add_job(self) -> None:
        if self._busy():
            return
        old_index = self.current_index
        if old_index is not None:
            try:
                self._apply_editor(show_errors=True)
            except ConfigError:
                return
        self.jobs.append(make_default_job(len(self.jobs) + 1))
        self.current_index = len(self.jobs) - 1
        self._refresh_table(select_index=self.current_index)
        self._load_job(self.current_index)
        self._log(self.t("已新增工作：{name}", name=self.jobs[self.current_index]["name"]))

    def _duplicate_job(self) -> None:
        if self._busy() or self.current_index is None:
            return
        try:
            self._apply_editor(show_errors=True)
        except ConfigError:
            return
        job = copy.deepcopy(self.jobs[self.current_index])
        job["name"] = self.t("{name} 複製", name=job.get("name", "job"))
        self.jobs.insert(self.current_index + 1, job)
        self.current_index += 1
        self._refresh_table(select_index=self.current_index)
        self._load_job(self.current_index)
        self._log(self.t("已複製工作：{name}", name=job["name"]))

    def _delete_job(self) -> None:
        if self._busy():
            return
        rows = self._selected_job_rows()
        if not rows:
            return
        if len(rows) >= len(self.jobs):
            QMessageBox.information(self, self.t("刪除"), self.t("至少需要保留一個工作。"))
            return
        names = [
            str(self.jobs[row].get("name") or f"job-{row + 1}")
            for row in rows
        ]
        if len(rows) == 1:
            prompt = self.t("確定要刪除工作「{name}」？", name=names[0])
        else:
            prompt = self.t("確定要刪除選取的 {count} 個工作？", count=len(rows))
        answer = QMessageBox.question(
            self, self.t("刪除"), prompt,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        current = self.current_index
        if current is not None and current not in rows:
            try:
                self._apply_editor(show_errors=True)
            except ConfigError:
                return
        if current is not None:
            removed_before = sum(1 for row in rows if row < current)
            current_deleted = current in rows
        else:
            removed_before = 0
            current_deleted = False
        delete_set = set(rows)
        self.jobs = [job for i, job in enumerate(self.jobs) if i not in delete_set]
        if current_deleted or current is None:
            self.current_index = min(rows[0], len(self.jobs) - 1)
        else:
            self.current_index = max(0, current - removed_before)
        self._refresh_table(select_index=self.current_index)
        self._load_job(self.current_index)
        if len(rows) == 1:
            self._log(self.t("已刪除工作：{name}", name=names[0]))
        else:
            self._log(self.t("已刪除 {count} 個工作：{names}", count=len(rows), names=", ".join(names)))

    def _move_job(self, delta: int) -> None:
        if self._busy() or self.current_index is None:
            return
        new_index = self.current_index + delta
        if not (0 <= new_index < len(self.jobs)):
            return
        self.jobs[self.current_index], self.jobs[new_index] = self.jobs[new_index], self.jobs[self.current_index]
        self.current_index = new_index
        self._refresh_table(select_index=new_index)
        self._load_job(new_index)
        self._set_status(self.t("工作已移到第 {pos} 位", pos=new_index + 1))

    def _load_job(self, index: int) -> None:
        if not (0 <= index < len(self.jobs)):
            return
        job = self.jobs[index]
        self._loading = True
        try:
            self.name_edit.setText(str(job.get("name") or f"job-{index + 1}"))
            self.chat_edit.setText(str(job.get("chat") or ""))
            ctype = str(job.get("chat_type") or "any")
            if ctype not in CHAT_TYPE_CODES:
                ctype = "any"
            self._set_combo_data(self.chat_type_combo, ctype)
            self.max_pending_spin.setValue(int(job.get("max_pending", 100)))
            is_file = "message_file" in job and job.get("message_file") is not None
            self._set_msg_mode("file" if is_file else "text")
            if is_file:
                self.msg_file_edit.setText(str(job.get("message_file") or ""))
                text = self._read_message_file_preview(self.msg_file_edit.text())
            else:
                self.msg_file_edit.setText("")
                text = str(job.get("message") or "")
            self._set_plain_text(self.msg_text, text)
            self._update_msg_mode_widgets()
            self._update_msg_info()
            raw_sched = job.get("schedule") if isinstance(job.get("schedule"), dict) else {}
            if "interval" in raw_sched:
                kind = "interval"
            elif "once" in raw_sched or "at" in raw_sched:
                kind = "once"
            else:
                kind = "times"
            self._set_combo_data(self.sched_kind_combo, kind)
            self.times_edit.setText(", ".join(str(x) for x in (raw_sched.get("times") or [])))
            weekdays = raw_sched.get("weekdays")
            self.weekdays_enabled.setChecked(weekdays is not None)
            wd_set = set(weekdays or [])
            for code, btn in self.weekday_checks.items():
                btn.setChecked(code in wd_set)
            self.start_date_edit.setText(str(raw_sched.get("start_date") or ""))
            self.end_date_edit.setText(str(raw_sched.get("end_date") or ""))
            interval = raw_sched.get("interval") if isinstance(raw_sched.get("interval"), dict) else {}
            try:
                self.every_minutes_spin.setValue(int(interval.get("every_minutes", 60)))
            except Exception:
                self.every_minutes_spin.setValue(60)
            self.active_start_edit.setText(str(interval.get("active_start", "09:00")))
            self.active_end_edit.setText(str(interval.get("active_end", "21:00")))
            self.interval_start_edit.setText(str(raw_sched.get("start_date") or ""))
            self.interval_end_edit.setText(str(raw_sched.get("end_date") or ""))
            once_value = raw_sched.get("once", raw_sched.get("at"))
            if isinstance(once_value, list):
                self.once_edit.setText("；".join(str(x) for x in once_value))
            else:
                self.once_edit.setText(str(once_value or ""))
            self._show_schedule_page(kind)
            self._on_weekday_toggle()
            self._update_editing_label()
        finally:
            self._loading = False

    # ------------------------------------------------------------------ editor actions

    def _set_msg_mode(self, mode: str) -> None:
        self._msg_mode = "file" if mode == "file" else "text"
        self.radio_file.setChecked(self._msg_mode == "file")
        self.radio_text.setChecked(self._msg_mode != "file")

    def _on_mode_changed(self, *_args: Any) -> None:
        if self._loading:
            return
        self._msg_mode = "file" if self.radio_file.isChecked() else "text"
        if self._msg_mode == "file" and self.msg_file_edit.text().strip():
            self._set_plain_text(self.msg_text, self._read_message_file_preview(self.msg_file_edit.text()))
        self._update_msg_mode_widgets()
        self._update_msg_info()

    def _update_msg_mode_widgets(self) -> None:
        is_file = self._msg_mode == "file"
        self.msg_file_edit.setEnabled(is_file)
        self.btn_msg_file.setEnabled(is_file)
        self.msg_text.setReadOnly(is_file)

    def _on_msg_file_finished(self) -> None:
        if self._loading:
            return
        if self._msg_mode == "file":
            self._set_plain_text(self.msg_text, self._read_message_file_preview(self.msg_file_edit.text()))
            self._update_msg_info()

    def _browse_message_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, self.t("選擇訊息文字檔"), str(self.config_path.parent),
            f"{self.t('文字檔')} (*.txt);;{self.t('所有檔案')} (*.*)",
        )
        if not path:
            return
        try:
            rel = os.path.relpath(path, self.config_path.parent)
            if rel.startswith(".."):
                rel = path
            self.msg_file_edit.setText(rel)
        except Exception:
            self.msg_file_edit.setText(path)
        self._set_plain_text(self.msg_text, self._read_message_file_preview(self.msg_file_edit.text()))
        self._update_msg_info()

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

    def _update_msg_info(self, *_args: Any) -> None:
        if getattr(self, "msg_info_label", None) is None:
            return
        text = self.msg_text.toPlainText() if self.msg_text is not None else ""
        units = len(text.encode("utf-16-le")) // 2
        mode = self.t("檔案預覽") if self._msg_mode == "file" else "UTF-16"
        if self.lang == "en":
            self.msg_info_label.setText(f"{units} / 4096 ({mode})")
        else:
            self.msg_info_label.setText(f"{units} / 4096（{mode}）")

    def _on_weekday_toggle(self, *_args: Any) -> None:
        enabled = bool(self.weekdays_enabled.isChecked())
        for btn in self.weekday_checks.values():
            btn.setEnabled(enabled)

    def _on_sched_kind_changed(self, *_args: Any) -> None:
        if self._loading:
            return
        self._show_schedule_page(self.sched_kind_combo.currentData() or "times")

    def _show_schedule_page(self, kind: str) -> None:
        page = {"times": 0, "interval": 1, "once": 2}.get(kind, 0)
        self.sched_stack.setCurrentIndex(page)

    def _build_job_from_editor(self) -> dict[str, Any]:
        index = self.current_index if self.current_index is not None else 0
        name = normalize_single_line(self.name_edit.text()) or f"job-{index + 1}"
        chat = normalize_chat_name(self.chat_edit.text())
        if not chat:
            raise ConfigError(self.t("請填寫「對話名稱」"))
        ctype = self._chat_type_code(self.chat_type_combo.currentData() or "any")
        max_pending = self.max_pending_spin.value()
        if self._msg_mode == "file":
            msg_file = self.msg_file_edit.text().strip()
            if not msg_file:
                raise ConfigError(self.t("已選擇「讀取文字檔」，請填寫或選擇訊息檔案"))
            msg_part: dict[str, Any] = {"message_file": msg_file}
        else:
            message = self.msg_text.toPlainText()
            if not message.strip():
                raise ConfigError(self.t("訊息內容不能是空的"))
            msg_part = {"message": message}
        kind = self._schedule_kind_code(self.sched_kind_combo.currentData() or "times")
        weekdays = [code for code, btn in self.weekday_checks.items() if btn.isChecked()]
        start = self.start_date_edit.text() if kind == "times" else self.interval_start_edit.text()
        end = self.end_date_edit.text() if kind == "times" else self.interval_end_edit.text()
        schedule = build_schedule_raw(
            kind,
            times_text=self.times_edit.text(),
            use_weekdays=bool(self.weekdays_enabled.isChecked()),
            weekday_codes=weekdays,
            start_date=start,
            end_date=end,
            every_minutes=str(self.every_minutes_spin.value()),
            active_start=self.active_start_edit.text(),
            active_end=self.active_end_edit.text(),
            once_text=self.once_edit.text(),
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
                QMessageBox.critical(self, self.t("設定錯誤"), localized)
            raise
        self.name_edit.setText(job["name"])
        self.chat_edit.setText(job["chat"])
        self._update_tree_item(self.current_index)
        self._update_editing_label()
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

    # ------------------------------------------------------------------ pause guard

    def _clear_pause_flag(self) -> None:
        try:
            if self._pause_flag.exists():
                self._pause_flag.unlink()
        except OSError:
            pass

    def _current_cursor_pos(self) -> tuple[int, int] | None:
        try:
            from PySide6.QtGui import QCursor

            pt = QCursor.pos()
            return int(pt.x()), int(pt.y())
        except Exception:
            return None

    def _read_auto_cursor(self) -> tuple[int, int, float] | None:
        try:
            parts = self._auto_cursor_file.read_text(encoding="utf-8").strip().split(",")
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
            active = self._busy() and self.action_name in ("run", "watch") and not self.stop_event.is_set()
        else:
            active = active_override
        if not active:
            self._clear_pause_flag()
            self._mouse_paused = False
            self._update_pause_label(False)
            return
        now = time.monotonic()
        pos = self._current_cursor_pos()
        auto = self._read_auto_cursor()
        if self._last_cursor_pos is not None and pos is not None and pos != self._last_cursor_pos:
            internal = False
            if (auto is not None and pos == (auto[0], auto[1])
                    and abs(time.time() - auto[2]) < 2.0
                    and self._auto_cursor_consumed != auto):
                self._auto_cursor_consumed = auto
                internal = True
            if not internal:
                self._last_user_move_time = now
        self._last_cursor_pos = pos
        idle = now - self._last_user_move_time
        should_pause = idle < self.MOUSE_IDLE_SECONDS
        try:
            if should_pause:
                self._pause_flag.write_text("paused\n", encoding="utf-8")
            else:
                self._clear_pause_flag()
        except OSError:
            pass
        if should_pause:
            if not self._mouse_paused:
                self._mouse_paused = True
                if not self._auto_started:
                    self._log(self.t("已暫停自動化：等待滑鼠停止移動 5 秒後開始"))
                else:
                    self._log(self.t("偵測到滑鼠移動，已暫停自動化；停止移動 5 秒後自動繼續"))
        elif self._mouse_paused:
            self._mouse_paused = False
            if not self._auto_started:
                self._auto_started = True
                self._log(self.t("滑鼠已停止移動 5 秒，開始自動化"))
            else:
                self._log(self.t("滑鼠已停止移動 5 秒，繼續自動化"))
        self._update_pause_label(active=True)

    def _update_pause_label(self, active: bool) -> None:
        if active:
            text = self.t("已暫停：等待滑鼠停止移動 5 秒") if self._mouse_paused else self.t("自動化中")
        elif self._busy():
            text = self.t("背景執行中…")
        else:
            text = self.t("待命")
        if text != self._last_pause_label:
            self._last_pause_label = text
            self.pause_label.setText(text)

    def _wait_for_mouse_resume(self) -> None:
        while not self.stop_event.is_set() and self._pause_flag.exists():
            time.sleep(0.15)

    # ------------------------------------------------------------------ clear history

    def clear_history(self) -> None:
        if self._busy():
            return
        cfg = self.raw_config
        base_dir = self.config_path.parent
        log_dir = resolve_path(base_dir, cfg.get("log_dir", "logs"))
        state_file = resolve_path(base_dir, cfg.get("state_file", "state.json"))
        answer = QMessageBox.question(
            self, self.t("清除歷史記錄"),
            self.t("這會清除本程式的執行日誌、logs 目錄中的 *.log 檔案，並重置已建立排程紀錄（state.json）。\n\n"
                   "已建立在 Telegram 的排程訊息不會被刪除，但本工具會忘記這些紀錄，下次執行可能重複建立相同時段。\n\n"
                   "確定要清除嗎？"),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        errors: list[str] = []
        self.log_text.clear()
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
            QMessageBox.critical(self, self.t("清除歷史記錄"),
                                 self.t("清除歷史記錄時發生錯誤：{error}", error=error_text))
            return
        self._log(self.t("歷史記錄已清除（執行日誌、日誌檔與已建立排程紀錄）"))
        self._set_status(self.t("已清除歷史記錄"))
        QMessageBox.information(self, self.t("清除歷史記錄"), self.t("歷史記錄已清除。"))

    # ------------------------------------------------------------------ background actions

    def _busy(self) -> bool:
        return bool(self.worker is not None and self.worker.is_alive())

    def _lockable_widgets(self) -> list[QWidget]:
        names = (
            "config_edit", "btn_browse_cfg", "btn_load", "btn_save", "btn_preview", "btn_run",
            "btn_watch", "btn_check", "btn_clear_history", "btn_job_add", "btn_job_dup",
            "btn_job_del", "btn_job_up", "btn_job_down", "btn_theme_light", "btn_theme_dark",
            "btn_font_minus", "btn_font_plus", "btn_font_value", "lang_combo",
        )
        return [getattr(self, name) for name in names if getattr(self, name, None) is not None]

    def _set_busy_ui(self, busy: bool, *, watch: bool = False) -> None:
        for widget in self._lockable_widgets():
            widget.setEnabled(not busy)
        self.btn_stop.setEnabled(bool(busy and watch))
        if not busy:
            self.pause_label.setText(self.t("待命"))
            self._last_pause_label = self.t("待命")
        else:
            self._update_pause_label(False)

    def start_action(self, action: str, *, confirm: bool = True) -> None:
        if self._busy():
            return
        if not self._save_config(show_errors=True):
            return
        if action == "run" and confirm:
            answer = QMessageBox.question(
                self, self.t("確認立即建立排程"),
                self.t("這會實際操作 Telegram Desktop 建立原生排程訊息（每個對話最多 100 則）。\n\n確定要繼續嗎？"),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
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
        self._log(self.t("開始自動排程：每隔設定的秒數會檢查並補上排程，按「停止自動排程」結束（目前這一輪會先完成）"))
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
        self.btn_stop.setEnabled(False)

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
                        self.queue.put(("log", self.t("[WARN] 重新讀取設定失敗，使用 300 秒：{error}", error=exc), None))
                    self.queue.put(("log", self.t("[GUI] 下一次自動排程將在 {interval} 秒後進行", interval=interval), None))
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
        cmd = build_cli_command(command, config_path, project_dir=SCRIPT_DIR, executable=sys.executable)
        self.proc = subprocess.Popen(
            cmd, cwd=str(SCRIPT_DIR), env=env,
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, encoding="utf-8", errors="replace", bufsize=1,
            **hidden_process_options(),
        )
        try:
            assert self.proc.stdout is not None
            for line in self.proc.stdout:
                self.queue.put(("log", line.rstrip("\r\n"), None))
            rc = self.proc.wait(timeout=3600)
        except Exception as exc:
            self.queue.put(("log", self.t("[GUI ERROR] 執行子程序失敗：{error}", error=exc), None))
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
            ui = TelegramUI(cfg["window"], logger, log_dir, script_dir=RESOURCE_DIR)
            logger.info(self.t("已連接視窗：{title}", title=ui.title().replace("\u200e", "")))
            seen: list[tuple[str, str]] = []
            for job in cfg["jobs"]:
                key = (job["chat"], job["chat_type"])
                if key not in seen:
                    seen.append(key)
            for chat, chat_type in seen:
                ui.select_chat(chat, chat_type)
                count = ui.count_pending()
                type_label = chat_type_label(self.lang, chat_type) if chat_type in CHAT_TYPE_CODES else (chat_type or "any")
                logger.info(self.t("對話「{chat}」（{type}）目前已有 {count} 則排程",
                                   chat=chat, type=type_label, count=count))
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
            self._result_text = self.t("最新：完成")
            self._result_ok = True
        else:
            self._log(self.t("失敗：{action}（代碼 {code}）", action=action_name, code=rc))
            self._set_status(self.t("失敗（{action}，代碼 {code}）", action=action_name, code=rc))
            self._result_text = self.t("最新：失敗")
            self._result_ok = False
        self._update_result_label()

    # ------------------------------------------------------------------ closing

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt API name
        if self._closing:
            event.accept()
            return
        self._closing = True
        try:
            if getattr(self, "_poll_timer", None) is not None:
                self._poll_timer.stop()
            if getattr(self, "_conn_timer", None) is not None:
                self._conn_timer.stop()
        except Exception:
            pass
        self._clear_pause_flag()
        self._clear_auto_cursor_file()
        if self._busy():
            answer = QMessageBox.question(
                self, self.t("關閉程式"),
                self.t("背景工作仍在執行。關閉可能中斷正在進行的 Telegram 操作（例如排程對話框）。\n\n確定要關閉嗎？"),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                self._closing = False
                if getattr(self, "_poll_timer", None) is not None:
                    self._poll_timer.start(100)
                if getattr(self, "_conn_timer", None) is not None:
                    self._conn_timer.start(CONNECTION_CHECK_INTERVAL_MS)
                event.ignore()
                return
            self.stop_event.set()
            self._clear_pause_flag()
            if self.proc is not None and self.proc.poll() is None:
                try:
                    self.proc.terminate()
                except Exception:
                    pass
        event.accept()

    def on_close(self) -> None:
        self.close()


def _main(argv: list[str] | None = None) -> int:
    lang = load_language(UI_PREFS_FILE)

    def msg(text: str) -> str:
        return translate(lang, text)

    parser = argparse.ArgumentParser(description=msg("Telegram 排程訊息管理 UI"))
    parser.add_argument("--config", default=str(SCRIPT_DIR / "config.json"),
                        help=msg("設定檔路徑（預設：config.json）"))
    args = parser.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    app = QApplication.instance() or QApplication([sys.argv[0]])
    try:
        app.setStyle("Fusion")
    except Exception:
        pass
    window = SchedulerWindow(Path(args.config), app=app)
    window.show()
    # A VBS/pyw launcher can inherit SW_HIDE from STARTUPINFO, which makes
    # Qt's first show() create an invisible top-level window.  Force the
    # native window to be shown so shortcuts and double-clicks always open it.
    if os.name == "nt":
        try:
            ctypes.windll.user32.ShowWindow(int(window.winId()), 5)  # SW_SHOW
        except Exception:
            pass
    window.raise_()
    window.activateWindow()
    return app.exec()


def main(argv: list[str] | None = None) -> int:
    try:
        return _main(argv)
    except Exception:
        write_gui_error_log(traceback.format_exc())
        try:
            app = QApplication.instance()
            if app is not None:
                QMessageBox.critical(None, "Telegram Scheduler",
                                     "Unexpected error. Details were written to logs/gui_error.log.")
        except Exception:
            pass
        return 1


if __name__ == "__main__":
    sys.exit(main())
