"""Telegram Desktop GUI automation used by telegram-scheduler.

The module drives the user's already logged-in Telegram Desktop window through
Windows UI Automation (via a small persistent PowerShell helper), mouse/keyboard
input and small colour checks. It never uses Telegram network APIs and never
sends a message directly: every message is created as a native scheduled
message through the Telegram UI.
"""
from __future__ import annotations

import base64
import ctypes
import json
import os
import re
import shutil
import subprocess
import time
from ctypes import wintypes
from datetime import date, datetime
from pathlib import Path
from typing import Any

from PIL import ImageGrab
from tg_paths import resource_dir


# ---------------------------------------------------------------------------
# Win32 wrappers
# ---------------------------------------------------------------------------

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
AUTO_CURSOR_ENV = "TG_SCHED_AUTO_CURSOR_FILE"


class RECT(ctypes.Structure):
    _fields_ = [
        ("left", ctypes.c_long),
        ("top", ctypes.c_long),
        ("right", ctypes.c_long),
        ("bottom", ctypes.c_long),
    ]


WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

user32.EnumWindows.argtypes = [WNDENUMPROC, wintypes.LPARAM]
user32.EnumWindows.restype = wintypes.BOOL
user32.IsWindowVisible.argtypes = [wintypes.HWND]
user32.IsWindowVisible.restype = wintypes.BOOL
user32.IsIconic.argtypes = [wintypes.HWND]
user32.IsIconic.restype = wintypes.BOOL
user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
user32.ShowWindow.restype = wintypes.BOOL
user32.MoveWindow.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.BOOL]
user32.MoveWindow.restype = wintypes.BOOL
user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(RECT)]
user32.GetWindowRect.restype = wintypes.BOOL
user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
user32.GetWindowTextLengthW.restype = ctypes.c_int
user32.GetWindowTextW.argtypes = [wintypes.HWND, ctypes.c_wchar_p, ctypes.c_int]
user32.GetWindowTextW.restype = ctypes.c_int
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
user32.GetWindowThreadProcessId.restype = wintypes.DWORD
user32.GetForegroundWindow.restype = wintypes.HWND
user32.SetForegroundWindow.argtypes = [wintypes.HWND]
user32.SetForegroundWindow.restype = wintypes.BOOL
user32.BringWindowToTop.argtypes = [wintypes.HWND]
user32.BringWindowToTop.restype = wintypes.BOOL
user32.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
user32.AttachThreadInput.restype = wintypes.BOOL
user32.SetCursorPos.argtypes = [ctypes.c_int, ctypes.c_int]
user32.SetCursorPos.restype = wintypes.BOOL
user32.mouse_event.argtypes = [
    wintypes.DWORD,
    wintypes.DWORD,
    wintypes.DWORD,
    wintypes.DWORD,
    ctypes.c_void_p,
]
user32.mouse_event.restype = None
user32.keybd_event.argtypes = [wintypes.BYTE, wintypes.BYTE, wintypes.DWORD, ctypes.c_void_p]
user32.keybd_event.restype = None
user32.GetSystemMetrics.argtypes = [ctypes.c_int]
user32.GetSystemMetrics.restype = ctypes.c_int
user32.SetProcessDPIAware.restype = wintypes.BOOL
user32.OpenClipboard.argtypes = [wintypes.HWND]
user32.OpenClipboard.restype = wintypes.BOOL
user32.CloseClipboard.restype = wintypes.BOOL
user32.EmptyClipboard.restype = wintypes.BOOL
user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
user32.SetClipboardData.restype = wintypes.HANDLE
kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
kernel32.GlobalAlloc.restype = ctypes.c_void_p
kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
kernel32.GlobalLock.restype = ctypes.c_void_p
kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
kernel32.GlobalFree.argtypes = [ctypes.c_void_p]
kernel32.GlobalFree.restype = ctypes.c_void_p
kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
kernel32.OpenProcess.restype = wintypes.HANDLE
kernel32.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.c_wchar_p, ctypes.POINTER(wintypes.DWORD)]
kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
kernel32.CloseHandle.restype = wintypes.BOOL

try:
    user32.SetProcessDPIAware()
except Exception:
    pass


def get_window_rect(hwnd: int) -> tuple[int, int, int, int]:
    r = RECT()
    if not user32.GetWindowRect(hwnd, ctypes.byref(r)):
        raise ctypes.WinError(ctypes.get_last_error())
    return r.left, r.top, r.right, r.bottom


def window_title(hwnd: int) -> str:
    length = user32.GetWindowTextLengthW(hwnd)
    buf = ctypes.create_unicode_buffer(max(length + 2, 8))
    user32.GetWindowTextW(hwnd, buf, len(buf))
    return buf.value


def _process_exe(pid: int) -> str:
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return ""
    try:
        size = wintypes.DWORD(2048)
        buf = ctypes.create_unicode_buffer(size.value)
        if kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            return buf.value
        return ""
    finally:
        kernel32.CloseHandle(handle)


def find_telegram_window() -> int:
    """Return the largest visible top-level window of Telegram.exe."""
    found: list[tuple[int, int]] = []

    def callback(hwnd, lparam):
        if not user32.IsWindowVisible(hwnd):
            return True
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if not pid.value:
            return True
        exe = _process_exe(pid.value)
        if not exe or not exe.replace("/", "\\").lower().endswith("\\telegram.exe"):
            return True
        left, top, right, bottom = get_window_rect(hwnd)
        width, height = right - left, bottom - top
        if width >= 400 and height >= 300:
            found.append((width * height, hwnd))
        return True

    user32.EnumWindows(WNDENUMPROC(callback), 0)
    if not found:
        raise RuntimeError("找不到 Telegram Desktop 視窗；請先開啟並登入 Telegram Desktop")
    found.sort(key=lambda t: t[0], reverse=True)
    return found[0][1]


def focus_window(hwnd: int) -> None:
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, 9)
        time.sleep(0.2)
    if user32.GetForegroundWindow() == hwnd:
        return
    fg = user32.GetForegroundWindow()
    fg_pid = wintypes.DWORD()
    fg_thread = user32.GetWindowThreadProcessId(fg, ctypes.byref(fg_pid))
    tg_pid = wintypes.DWORD()
    tg_thread = user32.GetWindowThreadProcessId(hwnd, ctypes.byref(tg_pid))
    if fg_thread and tg_thread:
        user32.AttachThreadInput(fg_thread, tg_thread, True)
    user32.BringWindowToTop(hwnd)
    user32.SetForegroundWindow(hwnd)
    if fg_thread and tg_thread:
        user32.AttachThreadInput(fg_thread, tg_thread, False)
    time.sleep(0.25)
    if user32.GetForegroundWindow() != hwnd:
        # Alt-key tap lets a background process take the foreground.
        keybd_event(0x12, 0, 0, None)
        time.sleep(0.08)
        user32.SetForegroundWindow(hwnd)
        keybd_event(0x12, 0, 2, None)
        time.sleep(0.25)
    if user32.GetForegroundWindow() != hwnd:
        user32.ShowWindow(hwnd, 6)
        time.sleep(0.2)
        user32.ShowWindow(hwnd, 9)
        time.sleep(0.25)
    if user32.GetForegroundWindow() != hwnd:
        raise RuntimeError("無法把 Telegram 視窗切到前景（桌面可能已鎖定或被其他程式阻擋）")


def set_clipboard(text: str) -> None:
    for _ in range(20):
        if user32.OpenClipboard(None):
            break
        time.sleep(0.05)
    else:
        raise RuntimeError("無法開啟 Windows 剪貼簿")
    try:
        user32.EmptyClipboard()
        data = (text + "\0").encode("utf-16-le")
        handle = kernel32.GlobalAlloc(0x0002, len(data))
        if not handle:
            raise ctypes.WinError(ctypes.get_last_error())
        ptr = kernel32.GlobalLock(handle)
        if not ptr:
            kernel32.GlobalFree(handle)
            raise ctypes.WinError(ctypes.get_last_error())
        ctypes.memmove(ptr, data, len(data))
        kernel32.GlobalUnlock(handle)
        if not user32.SetClipboardData(13, handle):
            kernel32.GlobalFree(handle)
            raise ctypes.WinError(ctypes.get_last_error())
    finally:
        user32.CloseClipboard()


def keybd_event(vk: int, scan: int = 0, flags: int = 0, extra=None) -> None:
    user32.keybd_event(vk, scan, flags, extra)


def press_key(vk: int, pause: float = 0.035) -> None:
    keybd_event(vk, 0, 0, None)
    time.sleep(pause)
    keybd_event(vk, 0, 2, None)
    time.sleep(pause)


def ctrl_key(vk: int) -> None:
    keybd_event(0x11, 0, 0, None)
    time.sleep(0.04)
    press_key(vk)
    keybd_event(0x11, 0, 2, None)
    time.sleep(0.04)


VK_DIGITS = {str(d): 0x30 + d for d in range(10)}
VK_A = 0x41
VK_V = 0x56
VK_ESC = 0x1B


def type_digits(text: str) -> None:
    for ch in text:
        if ch not in VK_DIGITS:
            raise ValueError(f"not a digit: {ch!r}")
        press_key(VK_DIGITS[ch])


def move_cursor(x: int, y: int) -> None:
    """Move the cursor and, when launched by the GUI, record it as an internal move."""
    path = os.environ.get(AUTO_CURSOR_ENV)
    if path:
        try:
            # Record before moving: the GUI polls every 100 ms, so writing the
            # marker first prevents a poll from seeing the move as a user move.
            Path(path).write_text(f"{int(x)},{int(y)},{time.time():.3f}", encoding="utf-8")
        except OSError:
            pass
    if not user32.SetCursorPos(int(x), int(y)) and path:
        try:
            Path(path).unlink(missing_ok=True)
        except OSError:
            pass


def click_at(x: int, y: int, *, right: bool = False, hold: float = 0.06, after: float = 0.16) -> None:
    move_cursor(x, y)
    time.sleep(0.10)
    if right:
        user32.mouse_event(0x0008, 0, 0, 0, None)
    else:
        user32.mouse_event(0x0002, 0, 0, 0, None)
    time.sleep(hold)
    if right:
        user32.mouse_event(0x0010, 0, 0, 0, None)
    else:
        user32.mouse_event(0x0004, 0, 0, 0, None)
    time.sleep(after)


def wheel_at(x: int, y: int, notches: int) -> None:
    move_cursor(x, y)
    time.sleep(0.08)
    delta = (int(notches) * 120) & 0xFFFFFFFF
    user32.mouse_event(0x0800, 0, 0, delta, None)
    time.sleep(0.15)


# ---------------------------------------------------------------------------
# UI Automation bridge
# ---------------------------------------------------------------------------


class UiaBridge:
    """Persistent Windows PowerShell process exposing snapshots of the UIA tree."""

    def __init__(self, hwnd: int, script_path: Path):
        exe = shutil.which("powershell.exe")
        if not exe:
            candidate = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
            exe = str(candidate)
        process_options: dict[str, Any] = {}
        if os.name == "nt":
            startupinfo = subprocess.STARTUPINFO()
            startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            startupinfo.wShowWindow = subprocess.SW_HIDE
            process_options["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
            process_options["startupinfo"] = startupinfo
        self.proc = subprocess.Popen(
            [
                exe,
                "-NoProfile",
                "-STA",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                str(script_path),
                "-Hwnd",
                str(int(hwnd)),
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            **process_options,
        )

    def request(self, cmd: str) -> dict[str, Any]:
        if self.proc.poll() is not None:
            err = (self.proc.stderr.read() if self.proc.stderr else "").strip()
            raise RuntimeError(f"UIA 查詢失敗：PowerShell 已結束 {err}")
        assert self.proc.stdin is not None and self.proc.stdout is not None
        self.proc.stdin.write(json.dumps({"cmd": cmd}) + "\n")
        self.proc.stdin.flush()
        line = self.proc.stdout.readline()
        if not line:
            err = ""
            try:
                if self.proc.stderr:
                    err = self.proc.stderr.read().strip()
            except Exception:
                pass
            raise RuntimeError(f"UIA 查詢失敗：沒有回應 {err}")
        line = line.strip()
        try:
            if line.startswith("B64:"):
                resp = json.loads(base64.b64decode(line[4:]).decode("utf-8"))
            else:
                resp = json.loads(line)
        except Exception as exc:
            raise RuntimeError(f"UIA 回應無法解析：{line[:200]!r}") from exc
        if not resp.get("ok"):
            raise RuntimeError(f"UIA 查詢失敗：{resp.get('error', 'unknown error')}")
        return resp

    def snapshot(self) -> dict[str, Any]:
        return self.request("snapshot")

    def close(self) -> None:
        proc = self.proc
        if proc.poll() is None:
            try:
                if proc.stdin:
                    proc.stdin.write(json.dumps({"cmd": "close"}) + "\n")
                    proc.stdin.flush()
            except Exception:
                pass
            try:
                proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                proc.terminate()
                try:
                    proc.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    proc.kill()
        for stream in (proc.stdin, proc.stdout, proc.stderr):
            try:
                if stream:
                    stream.close()
            except Exception:
                pass


# ---------------------------------------------------------------------------
# Telegram Desktop interaction
# ---------------------------------------------------------------------------


def _center(rect: dict[str, int]) -> tuple[int, int]:
    return int(rect["x"] + rect["w"] / 2), int(rect["y"] + rect["h"] / 2)


class TelegramUI:
    def __init__(
        self,
        window_cfg: dict[str, Any],
        logger: Any,
        log_dir: Path,
        *,
        script_dir: Path | None = None,
    ):
        self.window_cfg = window_cfg
        self.log = logger
        self.log_dir = Path(log_dir)
        self.log_dir.mkdir(parents=True, exist_ok=True)
        script_dir = Path(script_dir) if script_dir else resource_dir()
        self.bridge_script = script_dir / "tg_uia.ps1"
        if not self.bridge_script.exists():
            raise RuntimeError(f"找不到 UIA 橋接程式：{self.bridge_script}")

        find_telegram_window()  # clear error if Telegram is not running
        self.hwnd = find_telegram_window()
        self.original_rect = get_window_rect(self.hwnd)
        self.original_foreground = user32.GetForegroundWindow()
        self.active_chat: str | None = None
        self.active_chat_type: str | None = None
        self._closed = False
        self.bridge: UiaBridge | None = None

        focus_window(self.hwnd)
        cfg = self.window_cfg
        user32.MoveWindow(
            self.hwnd,
            int(cfg["x"]),
            int(cfg["y"]),
            int(cfg["width"]),
            int(cfg["height"]),
            True,
        )
        time.sleep(0.35)
        focus_window(self.hwnd)
        self._refresh_geometry()
        self.bridge = UiaBridge(self.hwnd, self.bridge_script)
        self.bridge.request("snapshot")  # verify bridge and tree are ready

    def _refresh_geometry(self) -> None:
        left, top, right, bottom = get_window_rect(self.hwnd)
        self.left, self.top = left, top
        self.W, self.H = right - left, bottom - top
        self.right, self.bottom = right, bottom
        self.cx = left + self.W // 2
        self.cy = top + self.H // 2

    def _ensure_window(self) -> None:
        cfg = self.window_cfg
        if user32.GetForegroundWindow() != self.hwnd:
            focus_window(self.hwnd)
        left, top, right, bottom = get_window_rect(self.hwnd)
        if (
            left != int(cfg["x"])
            or top != int(cfg["y"])
            or (right - left) != int(cfg["width"])
            or (bottom - top) != int(cfg["height"])
        ):
            user32.MoveWindow(
                self.hwnd,
                int(cfg["x"]),
                int(cfg["y"]),
                int(cfg["width"]),
                int(cfg["height"]),
                True,
            )
            time.sleep(0.3)
            focus_window(self.hwnd)
        self._refresh_geometry()

    def title(self) -> str:
        return window_title(self.hwnd)

    def snapshot(self) -> dict[str, Any]:
        if self.bridge is None:
            raise RuntimeError("UIA 橋接尚未啟動")
        return self.bridge.snapshot()

    def _visible(self, item: dict[str, Any]) -> bool:
        r = item.get("rect") or {}
        if r.get("w", 0) <= 0 or r.get("h", 0) <= 0:
            return False
        return (
            r["x"] + r["w"] > self.left
            and r["x"] < self.right
            and r["y"] + r["h"] > self.top
            and r["y"] < self.bottom
        )

    def _visible_buttons(self, snap: dict[str, Any]) -> list[dict[str, Any]]:
        return [b for b in snap.get("buttons", []) if self._visible(b)]

    def _visible_edits(self, snap: dict[str, Any]) -> list[dict[str, Any]]:
        return [e for e in snap.get("edits", []) if self._visible(e)]

    def _visible_rows(self, snap: dict[str, Any]) -> list[dict[str, Any]]:
        result = []
        for row in snap.get("rows", []):
            r = row.get("rect") or {}
            if r.get("w", 0) <= 0 or r.get("h", 0) <= 0:
                continue
            if r["x"] + r["w"] > self.left and r["x"] < self.right and r["y"] + r["h"] > self.top and r["y"] < self.bottom:
                result.append(row)
        return result

    def _find_button(self, snap: dict[str, Any], name: str) -> dict[str, Any] | None:
        for b in self._visible_buttons(snap):
            if b.get("name") == name:
                return b
        return None

    def _find_schedule_menu_item(self, snap: dict[str, Any]) -> dict[str, Any] | None:
        """Find the schedule/reminder entry in the send-button context menu.

        Sending to a normal chat shows "排程訊息" (Schedule message) while
        Saved Messages shows "設定提醒" (Set reminder), and the item order
        differs, so the entry is located by name through UI Automation.
        """
        screen_w = user32.GetSystemMetrics(0)
        screen_h = user32.GetSystemMetrics(1)
        include = ("排程", "排定", "提醒", "定時", "預約", "schedule", "remind")
        exclude = ("rewrite", "翻譯", "translate", "無聲", "靜音", "mute", "without sound")
        for item in snap.get("menu_items", []) or []:
            name = str(item.get("name") or "").strip()
            if not name:
                continue
            r = item.get("rect") or {}
            if r.get("w", 0) <= 0 or r.get("h", 0) <= 0:
                continue
            if not (0 <= r["x"] < screen_w and 0 <= r["y"] < screen_h):
                continue
            if not (
                r["x"] + r["w"] > self.left
                and r["x"] < self.right + 300
                and r["y"] + r["h"] > self.top
                and r["y"] < self.bottom + 600
            ):
                continue
            low = name.casefold()
            if any(word in low for word in exclude):
                continue
            if any(word in low for word in include):
                if item.get("enabled", True) is False:
                    continue
                return item
        return None

    def _is_scheduled_view(self, snap: dict[str, Any]) -> bool:
        return self._find_button(snap, "返回") is not None

    def _side_panel_open(self, buttons: list[dict[str, Any]]) -> bool:
        for b in buttons:
            name = b.get("name", "")
            if name.startswith("選擇表情符號") or name.startswith("選擇貼圖"):
                r = b["rect"]
                rel_center_x = r["x"] + r["w"] / 2 - self.left
                return rel_center_x < self.W * 0.85
        return False

    def _find_input_edit(self, snap: dict[str, Any]) -> dict[str, Any] | None:
        edits = self._visible_edits(snap)
        bottom = [e for e in edits if e.get("rect", {}).get("y", 0) + e.get("rect", {}).get("h", 0) > self.top + self.H * 0.7]
        preferred = [e for e in bottom if e.get("name", "").startswith("輸入訊息")]
        if preferred:
            return preferred[0]
        wide = [e for e in bottom if e.get("rect", {}).get("w", 0) > 100]
        if wide:
            wide.sort(key=lambda e: e["rect"]["w"], reverse=True)
            return wide[0]
        return None

    def _find_search_edit(self, snap: dict[str, Any]) -> dict[str, Any] | None:
        edits = self._visible_edits(snap)
        for e in edits:
            r = e["rect"]
            if "搜尋" in e.get("name", "") and r["y"] < self.top + self.H * 0.3:
                return e
        for e in edits:
            r = e["rect"]
            if r["x"] < self.left + self.W * 0.35 and r["y"] < self.top + self.H * 0.3 and r["w"] > 80:
                return e
        return None

    def _tap_escape(self) -> None:
        press_key(VK_ESC)
        time.sleep(0.15)

    def ensure_chat_view(self) -> None:
        """Leave scheduled-messages view, close sticker panel and focus the input."""
        for attempt in range(6):
            self._ensure_window()
            snap = self.snapshot()
            buttons = self._visible_buttons(snap)
            back = self._find_button(snap, "返回")
            if back is not None:
                self.click_rect(back["rect"])
                time.sleep(0.45)
                continue
            if self._side_panel_open(buttons):
                for b in buttons:
                    name = b.get("name", "")
                    if name.startswith("選擇表情符號") or name.startswith("選擇貼圖"):
                        self.click_rect(b["rect"])
                        time.sleep(0.45)
                        break
                continue
            if self._find_input_edit(snap) is not None:
                return
            if attempt < 2:
                self._tap_escape()
        raise RuntimeError("無法回到聊天輸入畫面（找不到聊天輸入框）")

    def click_rect(self, rect: dict[str, int], *, right: bool = False) -> None:
        x, y = _center(rect)
        click_at(x, y, right=right)

    @staticmethod
    def _strip_bidi(text: str) -> str:
        return text.replace("\u200e", "").replace("\u200f", "")

    @staticmethod
    def _name_has_prefix(name: str, prefix: str) -> bool:
        if not name.startswith(prefix):
            return False
        return len(name) == len(prefix) or name[len(prefix)] in (",", "\n", "\r", "\t")

    @staticmethod
    def _window_chat_name(title: str) -> str:
        """Return the chat name from a Telegram Desktop window title."""
        clean = TelegramUI._strip_bidi(title).strip()
        clean = re.sub(r"\s*[\u2010-\u2015\u2212-]\s*\(\d+\)\s*$", "", clean)
        return clean.strip()

    def _search_value(self, snap: dict[str, Any]) -> str:
        for edit in self._visible_edits(snap):
            if "搜尋" in edit.get("name", "") and edit.get("value"):
                return str(edit["value"])
        return ""

    def _fill_chat_search(self, chat: str) -> None:
        """Click Telegram's search field, paste the chat name, and verify it."""
        last_value = ""
        for _attempt in range(3):
            snap = self.snapshot()
            search = self._find_search_edit(snap)
            if search is None:
                raise RuntimeError("找不到聊天搜尋框")
            self.click_rect(search["rect"])
            time.sleep(0.18)
            ctrl_key(VK_A)
            time.sleep(0.06)
            set_clipboard(chat)
            time.sleep(0.08)
            ctrl_key(VK_V)
            time.sleep(0.65)
            snap = self.snapshot()
            last_value = self._search_value(snap)
            if last_value == chat:
                return
            time.sleep(0.35)
        raise RuntimeError(
            f"Telegram 聊天搜尋框沒有正確輸入名稱：{chat!r}（目前內容：{last_value!r}）"
        )

    def _require_active_chat(self) -> None:
        if not self.active_chat:
            return
        title = self.title()
        if self._window_chat_name(title) != self.active_chat:
            raise RuntimeError(
                f"目前 Telegram 開啟的對話不是預期對象：{title!r}（預期 {self.active_chat!r}）"
            )

    def _row_matches(self, name: str, chat: str, chat_type: str) -> bool:
        name = self._strip_bidi(name)
        chat = self._strip_bidi(chat)
        group_types = ("群組", "頻道", "機器人")
        if chat_type in group_types:
            prefixes = [f"{chat_type}, {chat}"]
        elif chat_type in ("私聊", "使用者"):
            prefixes = [chat]
        elif chat == "儲存的訊息" or chat.lower() == "saved messages":
            prefixes = ["儲存的訊息", "Saved Messages"]
        else:
            prefixes = [chat]
            prefixes.extend(f"{t}, {chat}" for t in group_types)
        return any(self._name_has_prefix(name, p) for p in prefixes)

    def select_chat(self, chat: str, chat_type: str = "any") -> None:
        self.ensure_chat_view()
        title = self.title()
        # Only skip the search when the exact same chat (+ type) was already
        # selected by this instance. A substring check like `chat in title`
        # wrongly matched names such as "TEST 2" or "My TEST group" and never
        # typed the target name into Telegram's search field.
        if (
            self.active_chat == chat
            and self.active_chat_type == chat_type
            and self._window_chat_name(title) == chat
        ):
            return
        self._ensure_window()
        self._fill_chat_search(chat)
        time.sleep(0.35)
        matches: list[dict[str, Any]] = []
        rows: list[dict[str, Any]] = []
        for _ in range(4):
            snap = self.snapshot()
            rows = self._visible_rows(snap)
            matches = [r for r in rows if self._row_matches(r.get("name", ""), chat, chat_type)]
            if len(matches) == 1:
                break
            if len(matches) > 1:
                names = " | ".join(self._strip_bidi(m.get("name", "")).split("\n")[0] for m in matches[:5])
                raise RuntimeError(f"搜尋「{chat}」得到多個符合的對話：{names}")
            time.sleep(0.6)
        if len(matches) != 1:
            preview = " | ".join(self._strip_bidi(r.get("name", "")).split("\n")[0] for r in rows[:8])
            raise RuntimeError(f"找不到符合的對話：{chat}（搜尋結果：{preview or '無'}）")
        self.click_rect(matches[0]["rect"])
        time.sleep(1.0)
        title = self.title()
        if self._window_chat_name(title) != chat:
            time.sleep(0.8)
            title = self.title()
        if self._window_chat_name(title) != chat:
            saved = chat in ("儲存的訊息", "Saved Messages")
            if saved and ("儲存" in self._window_chat_name(title) or "Saved" in self._window_chat_name(title)):
                self.active_chat = chat
                self.active_chat_type = chat_type
                return
            raise RuntimeError(
                f"選取對話後視窗標題不符：{title!r}（預期為 {chat!r}）"
            )
        self.active_chat = chat
        self.active_chat_type = chat_type

    def count_pending(self) -> int:
        self.ensure_chat_view()
        self._ensure_window()
        self._require_active_chat()
        snap = self.snapshot()
        buttons = self._visible_buttons(snap)
        sched_btn = None
        for b in buttons:
            if b.get("name", "").strip():
                continue
            r = b["rect"]
            cx = r["x"] + r["w"] / 2
            cy = r["y"] + r["h"] / 2
            if cy > self.top + self.H - 100 and 24 <= r["w"] <= 72 and cx > self.left + self.W * 0.3:
                sched_btn = b
                break
        if sched_btn is None:
            return 0
        self.click_rect(sched_btn["rect"])
        time.sleep(0.8)
        snap = self.snapshot()
        if not self._is_scheduled_view(snap):
            time.sleep(0.5)
            snap = self.snapshot()
        if not self._is_scheduled_view(snap):
            self.save_failure_screenshot("scheduled_view_not_open")
            raise RuntimeError("點擊排程圖示後沒有進入已排程清單")
        count = len(snap.get("scheduled", []))
        back = self._find_button(snap, "返回")
        if back is None:
            self.save_failure_screenshot("scheduled_back_missing")
            raise RuntimeError("已排程清單找不到返回按鈕")
        self.click_rect(back["rect"])
        time.sleep(0.55)
        return count

    def _teal_count(self, bbox: tuple[int, int, int, int]) -> int:
        img = ImageGrab.grab(bbox=bbox).convert("RGB")
        count = 0
        for r, g, b in img.getdata():
            if g > 140 and b > 130 and r < 130 and (g - r) > 40:
                count += 1
        return count

    def dialog_open(self) -> bool:
        x1 = self.cx + 50
        y1 = self.cy
        x2 = self.cx + 140
        y2 = self.cy + 15
        a = self._teal_count((x1, y1, x2, y2))
        b = self._teal_count((self.cx + 120, self.cy + 88, self.cx + 160, self.cy + 105))
        return a > 20 and b > 15

    def save_failure_screenshot(self, tag: str) -> None:
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")[:-3]
        base = self.log_dir / f"fail_{stamp}_{tag}"
        try:
            ImageGrab.grab().save(str(base) + "_full.png")
        except Exception:
            pass
        try:
            left, top, right, bottom = get_window_rect(self.hwnd)
            ImageGrab.grab(bbox=(left, top, right, bottom)).save(str(base) + "_window.png")
        except Exception:
            pass
        try:
            self.log.error(f"已儲存失敗截圖：{base}_*.png")
        except Exception:
            pass

    def _dismiss_dialog_if_open(self) -> None:
        try:
            if self.dialog_open():
                press_key(VK_ESC)
                time.sleep(0.25)
        except Exception:
            pass

    def create_scheduled(self, message: str, local_dt: datetime, *, expected_pending: int) -> dict[str, Any]:
        self.ensure_chat_view()
        self._ensure_window()
        self._require_active_chat()
        snap = self.snapshot()
        edit = self._find_input_edit(snap)
        if edit is None:
            raise RuntimeError("找不到訊息輸入框")
        r = edit["rect"]
        self.click_rect({"x": r["x"] + 40, "y": r["y"] + r["h"] - 16, "w": 40, "h": 14})
        time.sleep(0.12)
        ctrl_key(VK_A)
        time.sleep(0.06)
        set_clipboard(message)
        time.sleep(0.08)
        ctrl_key(VK_V)
        time.sleep(0.4)

        # Open the send-button context menu (lowest-right icon in the input row).
        sx = self.left + self.W - 36
        sy = self.top + self.H - 29
        click_at(sx, sy, right=True)
        time.sleep(0.45)
        menu_item = None
        for _ in range(5):
            menu_snap = self.snapshot()
            menu_item = self._find_schedule_menu_item(menu_snap)
            if menu_item is not None:
                break
            time.sleep(0.2)
        if menu_item is None:
            self.save_failure_screenshot("schedule_menu_not_found")
            raise RuntimeError("右鍵選單中找不到排程／提醒選項")
        mr = menu_item["rect"]
        self.click_at_center(mr["x"] + mr["w"] / 2, mr["y"] + mr["h"] / 2)
        time.sleep(0.7)
        if not self.dialog_open():
            self.save_failure_screenshot("dialog_not_open")
            raise RuntimeError("選單點擊後排程對話框沒有開啟")

        self.click_at_center(self.cx - 86, self.cy - 13)  # date field
        time.sleep(0.55)
        today = date.today()
        months = (local_dt.year - today.year) * 12 + (local_dt.month - today.month)
        if months > 0:
            for i in range(months):
                self.click_at_center(self.cx + 143, self.cy - 153)  # next month
                time.sleep(0.50 if i == 0 else 0.32)
        elif months < 0:
            for i in range(-months):
                self.click_at_center(self.cx + 95, self.cy - 153)  # previous month
                time.sleep(0.50 if i == 0 else 0.32)
        first_weekday = date(local_dt.year, local_dt.month, 1).weekday()  # Mon=0
        first_col = (first_weekday + 1) % 7  # calendar columns start at Sunday
        col = (local_dt.weekday() + 1) % 7
        row = (first_col + local_dt.day - 1) // 7
        if row > 5:
            self.save_failure_screenshot("calendar_row")
            raise RuntimeError("日期超出日曆列範圍")
        col_offsets = (-143, -99, -51, -3, 45, 93, 140)
        row_offsets = (-70, -32, 8, 48, 88, 127)
        self.click_at_center(self.cx + col_offsets[col], self.cy + row_offsets[row])
        time.sleep(0.45)

        self.click_at_center(self.cx + 82, self.cy - 13)  # hour
        time.sleep(0.12)
        ctrl_key(VK_A)
        time.sleep(0.06)
        type_digits(f"{local_dt.hour:02d}")
        time.sleep(0.12)
        self.click_at_center(self.cx + 116, self.cy - 13)  # minute
        time.sleep(0.12)
        ctrl_key(VK_A)
        time.sleep(0.06)
        type_digits(f"{local_dt.minute:02d}")
        time.sleep(0.22)

        self.click_at_center(self.cx + 142, self.cy + 96)  # submit
        time.sleep(1.0)
        if self.dialog_open():
            self.save_failure_screenshot("dialog_still_open")
            raise RuntimeError("按下排程後對話框沒有關閉（可能已滿 100 則、時間已過或被限制發送）")

        pending_after: int | None = None
        for _ in range(4):
            time.sleep(0.3)
            snap = self.snapshot()
            if self._is_scheduled_view(snap):
                pending_after = len(snap.get("scheduled", []))
                if pending_after == expected_pending + 1:
                    return {"verified": True, "pending_after": pending_after}
                time.sleep(0.4)
                snap = self.snapshot()
                if self._is_scheduled_view(snap):
                    pending_after = len(snap.get("scheduled", []))
                    if pending_after == expected_pending + 1:
                        return {"verified": True, "pending_after": pending_after}
                break
        if pending_after is None:
            pending_after = self.count_pending()
            verified = pending_after == expected_pending + 1
        else:
            verified = pending_after == expected_pending + 1
        if not verified:
            self.save_failure_screenshot("pending_count_mismatch")
            try:
                self.log.warning(
                    f"排程已提交但清單數量核對不符：建立前 {expected_pending}，目前 {pending_after}（預期 {expected_pending + 1}）"
                )
            except Exception:
                pass
        return {"verified": verified, "pending_after": pending_after}

    def click_at_center(self, x: float, y: float) -> None:
        click_at(int(round(x)), int(round(y)))

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._dismiss_dialog_if_open()
        if self.bridge is not None:
            try:
                self.bridge.close()
            except Exception:
                pass
            self.bridge = None
        if self.window_cfg.get("restore", True) and self.original_rect:
            try:
                left, top, right, bottom = self.original_rect
                current = get_window_rect(self.hwnd)
                if current != (left, top, right, bottom):
                    user32.MoveWindow(self.hwnd, left, top, right - left, bottom - top, True)
                    time.sleep(0.3)
            except Exception:
                pass
