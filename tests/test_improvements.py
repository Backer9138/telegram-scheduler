import json
import os
import subprocess
import sys
import tempfile
import time
import tkinter as tk
from pathlib import Path
from tkinter import font as tkfont
from tkinter import ttk
import unittest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tg_sched_gui
import tg_theme


class HelperAndPreferenceTests(unittest.TestCase):
    def test_normalize_single_line_and_chat_name(self):
        self.assertEqual(tg_sched_gui.normalize_single_line("  A  B  "), "A  B")
        self.assertEqual(tg_sched_gui.normalize_single_line("A\r\nB\tC\x0bD"), "A B C D")
        self.assertEqual(tg_sched_gui.normalize_chat_name(" 群組 中文 & 123  "), "群組 中文 & 123")

    def test_font_size_preference_roundtrip_and_validation(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "ui_prefs.json"
            self.assertEqual(tg_theme.load_font_size(path), tg_theme.FONT_SIZE_DEFAULT)
            tg_theme.save_font_size(path, 12)
            self.assertEqual(tg_theme.load_font_size(path), 12)
            tg_theme.save_theme(path, "dark")
            tg_theme.save_font_size(path, 12)
            data = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(data["theme"], "dark")
            self.assertEqual(data["font_size"], 12)
            tg_theme.save_font_size(path, 99)
            self.assertEqual(tg_theme.load_font_size(path), tg_theme.FONT_SIZE_MAX)
            tg_theme.save_font_size(path, 1)
            self.assertEqual(tg_theme.load_font_size(path), tg_theme.FONT_SIZE_MIN)
            self.assertEqual(tg_theme.clamp_font_size("bad"), tg_theme.FONT_SIZE_DEFAULT)
            self.assertEqual(tg_theme.clamp_font_size(True), tg_theme.FONT_SIZE_DEFAULT)

    def test_hidden_process_options_and_launchers(self):
        options = tg_sched_gui.hidden_process_options()
        if os.name == "nt":
            self.assertIn("creationflags", options)
            self.assertTrue(options["creationflags"] & subprocess.CREATE_NO_WINDOW)
            self.assertIn("startupinfo", options)
        self.assertTrue((ROOT / "tg_sched_gui.pyw").exists())
        vbs = (ROOT / "tg_sched_gui.vbs").read_text(encoding="utf-8")
        self.assertIn("pythonw", vbs)
        # pythonw suppresses the console; window style 1 is required so the
        # Qt top-level window is not hidden by STARTUPINFO SW_HIDE.
        self.assertIn("shell.Run cmd, 1, False", vbs)
        bat = (ROOT / "tg_sched_gui.bat").read_text(encoding="utf-8")
        self.assertIn("wscript", bat.lower())
        self.assertIn(
            "from tg_sched_gui import main",
            (ROOT / "tg_sched_gui.pyw").read_text(encoding="utf-8"),
        )

    def test_slim_scrollbar_coalesces_and_skips_same_state(self):
        try:
            root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(f"Tk display unavailable: {exc}")
        root.geometry("80x300+3000+3000")
        root.overrideredirect(True)
        try:
            sb = tg_sched_gui.SlimScrollbar(root, lambda *_a: None, tg_theme.DARK)
            sb.pack(fill="y", expand=True)
            root.update()
            sb.set(0.0, 0.5)
            root.update_idletasks()
            first = sb.redraw_count
            self.assertGreaterEqual(first, 1)
            sb.set(0.0, 0.5)
            root.update_idletasks()
            self.assertEqual(sb.redraw_count, first)
            sb.set(0.25, 0.75)
            sb.set(0.3, 0.8)
            root.update_idletasks()
            self.assertEqual(sb.redraw_count, first + 1)
        finally:
            root.destroy()


class GuiImprovementTests(unittest.TestCase):
    def _make_app(self, td_path: Path, *, write_cfg: bool = True):
        cfg_path = td_path / "config.json"
        if write_cfg:
            cfg = {
                "timezone": "Asia/Hong_Kong",
                "state_file": "state.json",
                "log_dir": "logs",
                "jobs": [
                    {
                        "name": "daily-test",
                        "chat": "TEST",
                        "chat_type": "群組",
                        "message": "hello",
                        "schedule": {"times": ["12:00"]},
                        "max_pending": 2,
                    }
                ],
            }
            cfg_path.write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
        prefs_path = td_path / "ui_prefs.json"
        old_prefs = tg_sched_gui.UI_PREFS_FILE
        tg_sched_gui.UI_PREFS_FILE = prefs_path
        try:
            root = tk.Tk()
        except tk.TclError as exc:
            tg_sched_gui.UI_PREFS_FILE = old_prefs
            self.skipTest(f"Tk display unavailable: {exc}")
        root.withdraw()
        try:
            app = tg_sched_gui.SchedulerApp(root, cfg_path)
            root.update()
        except Exception:
            tg_sched_gui.UI_PREFS_FILE = old_prefs
            root.destroy()
            raise
        return root, app, prefs_path, old_prefs

    def _close(self, root, old_prefs):
        tg_sched_gui.UI_PREFS_FILE = old_prefs
        try:
            root.destroy()
        except Exception:
            pass

    def test_chat_entry_paste_save_and_restart(self):
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            root, app, prefs_path, old_prefs = self._make_app(td_path)
            try:
                self.assertEqual(app.chat_entry.get(), "TEST")
                app.root.clipboard_clear()
                app.root.clipboard_append("  抖喵酱（榨精花版） & 123  ")
                app.chat_entry.delete(0, "end")
                app._paste_into_entry(app.chat_entry)
                self.assertEqual(app.chat_entry.get(), "  抖喵酱（榨精花版） & 123  ")

                app.root.clipboard_clear()
                app.root.clipboard_append("A B\nC\tD")
                app.chat_entry.delete(0, "end")
                app._paste_into_entry(app.chat_entry)
                self.assertEqual(app.chat_entry.get(), "A B C D")

                app.chat_var.set("  My Group 中文 & 123  ")
                self.assertTrue(app._save_config(show_errors=False))
                saved = json.loads((td_path / "config.json").read_text(encoding="utf-8"))
                self.assertEqual(saved["jobs"][0]["chat"], "My Group 中文 & 123")
                self.assertEqual(app.chat_var.get(), "My Group 中文 & 123")
            finally:
                self._close(root, old_prefs)

            root2, app2, _prefs2, old_prefs2 = self._make_app(td_path, write_cfg=False)
            try:
                self.assertEqual(app2.chat_var.get(), "My Group 中文 & 123")
                self.assertEqual(app2.tree.set(app2.tree.get_children()[0], "chat"), "My Group 中文 & 123")
            finally:
                self._close(root2, old_prefs2)

    def test_font_size_live_update_and_restart(self):
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            root, app, prefs_path, old_prefs = self._make_app(td_path)
            try:
                self.assertEqual(app.font_size, tg_theme.FONT_SIZE_DEFAULT)
                app.font_size_var.set("12")
                root.update_idletasks()
                root.update()
                self.assertEqual(app.font_size, 12)
                self.assertEqual(int(tkfont.nametofont("TkDefaultFont").cget("size")), 12)
                self.assertEqual(
                    int(tkfont.Font(font=app.msg_text.cget("font")).cget("size")), 12
                )
                self.assertEqual(int(ttk.Style().lookup("Treeview", "rowheight")), 31)
                data = json.loads(prefs_path.read_text(encoding="utf-8"))
                self.assertEqual(data["font_size"], 12)

                app.lang_var.set("English")
                app._on_language_change()
                root.update()
                self.assertEqual(app.font_size, 12)
                self.assertEqual(app.font_spin.get(), "12")

                app.font_size_var.set("999")
                app._on_font_size_commit()
                root.update()
                self.assertEqual(app.font_size, tg_theme.FONT_SIZE_MAX)
                app.font_size_var.set("abc")
                app._on_font_size_commit()
                root.update()
                self.assertEqual(app.font_size, tg_theme.FONT_SIZE_MAX)
                app.font_size_var.set("12")
                app._on_font_size_commit()
                root.update()
                self.assertEqual(app.font_size, 12)
            finally:
                self._close(root, old_prefs)

            root2, app2, _prefs2, old_prefs2 = self._make_app(td_path)
            try:
                self.assertEqual(app2.font_size, 12)
                self.assertEqual(app2.font_spin.get(), "12")
            finally:
                self._close(root2, old_prefs2)

    def test_window_move_repaints_and_left_panel_follows(self):
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            root, app, _prefs_path, old_prefs = self._make_app(td_path)
            try:
                root.deiconify()
                root.geometry("900x700+3000+3000")
                root.update()
                root_x0, root_y0 = root.winfo_rootx(), root.winfo_rooty()
                left_x0, left_y0 = app._left_panel.winfo_rootx(), app._left_panel.winfo_rooty()
                offset_x, offset_y = left_x0 - root_x0, left_y0 - root_y0
                count_before = app._move_refresh_count

                root.geometry("900x700+3060+3040")
                end = time.time() + 0.6
                while time.time() < end:
                    root.update_idletasks()
                    root.update()
                    time.sleep(0.03)

                self.assertEqual((root.winfo_rootx(), root.winfo_rooty()), (root_x0 + 60, root_y0 + 40))
                self.assertEqual((app._left_panel.winfo_rootx(), app._left_panel.winfo_rooty()),
                                 (root_x0 + 60 + offset_x, root_y0 + 40 + offset_y))
                self.assertGreater(app._move_refresh_count, count_before)
            finally:
                self._close(root, old_prefs)

    def test_tree_columns_use_actual_job_values(self):
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            cfg_path = td_path / "config.json"
            long_chat = "抖喵酱（榨精花版） Long Group Name 123"
            cfg = {
                "timezone": "Asia/Hong_Kong",
                "state_file": "state.json",
                "log_dir": "logs",
                "jobs": [
                    {
                        "name": "每日問候",
                        "chat": long_chat,
                        "chat_type": "群組",
                        "message": "hello",
                        "schedule": {
                            "times": [
                                "00:00",
                                "03:00",
                                "06:00",
                                "09:00",
                                "12:00",
                                "15:00",
                                "18:00",
                                "21:00",
                            ]
                        },
                        "max_pending": 100,
                    }
                ],
            }
            cfg_path.write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
            old_prefs = tg_sched_gui.UI_PREFS_FILE
            tg_sched_gui.UI_PREFS_FILE = td_path / "ui_prefs.json"
            try:
                root = tk.Tk()
            except tk.TclError as exc:
                tg_sched_gui.UI_PREFS_FILE = old_prefs
                self.skipTest(f"Tk display unavailable: {exc}")
            try:
                app = tg_sched_gui.SchedulerApp(root, cfg_path)
                root.geometry("1600x900+3000+3000")
                end = time.time() + 0.9
                while time.time() < end:
                    root.update_idletasks()
                    root.update()
                    time.sleep(0.03)

                normal = tkfont.Font(
                    family=tg_sched_gui.UI_FONT_FAMILY, size=app.font_size
                )
                schedule_text = app.tree.set(app.tree.get_children()[0], "schedule")
                self.assertNotIn("…", schedule_text)
                self.assertIn("21:00", schedule_text)
                self.assertGreaterEqual(
                    app.tree.column("chat", "width"), normal.measure(long_chat) + 22
                )
                self.assertGreaterEqual(
                    app.tree.column("schedule", "width"),
                    normal.measure(schedule_text) + 18,
                )
                self.assertIsNotNone(app.tree_xscroll)
                self.assertGreaterEqual(app._top_paned.sashpos(0), sum(
                    app.tree.column(col, "width")
                    for col in ("name", "chat", "type", "schedule", "max")
                ) + 20)
            finally:
                tg_sched_gui.UI_PREFS_FILE = old_prefs
                try:
                    root.destroy()
                except Exception:
                    pass

    def test_clear_history_removes_logs_and_resets_state(self):
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            root, app, _prefs_path, old_prefs = self._make_app(td_path)
            old_ask = tg_sched_gui.messagebox.askyesno
            old_info = tg_sched_gui.messagebox.showinfo
            infos = []
            try:
                (td_path / "logs").mkdir(exist_ok=True)
                (td_path / "logs" / "tg_sched.log").write_text("old log\n", encoding="utf-8")
                (td_path / "logs" / "gui_error.log").write_text("old error\n", encoding="utf-8")
                (td_path / "state.json").write_text(
                    json.dumps({"version": 1, "entries": {"old": {"status": "scheduled"}}}),
                    encoding="utf-8",
                )
                app._log("KEEP_SENTINEL_OLD_HISTORY")
                tg_sched_gui.messagebox.askyesno = lambda *a, **k: True
                tg_sched_gui.messagebox.showinfo = lambda *a, **k: infos.append(a)
                app.clear_history()
                root.update()
                self.assertEqual(list((td_path / "logs").glob("*.log")), [])
                state = json.loads((td_path / "state.json").read_text(encoding="utf-8"))
                self.assertEqual(state, {"version": 1, "entries": {}})
                log_text = app.log_text.get("1.0", "end-1c")
                self.assertNotIn("KEEP_SENTINEL_OLD_HISTORY", log_text)
                self.assertIn("歷史記錄已清除", log_text)
                self.assertEqual(app.status_var.get(), "已清除歷史記錄")
                self.assertEqual(len(infos), 1)
            finally:
                tg_sched_gui.messagebox.askyesno = old_ask
                tg_sched_gui.messagebox.showinfo = old_info
                self._close(root, old_prefs)

    def test_mouse_idle_pause_and_resume(self):
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            root, app, _prefs_path, old_prefs = self._make_app(td_path)
            try:
                pos = [(100, 100)]
                app._current_cursor_pos = lambda: pos[0]
                app.action_name = "run"
                app.stop_event.clear()
                app._begin_mouse_guard()
                app._update_mouse_pause(active_override=True)
                self.assertTrue(app._pause_flag.exists())
                self.assertTrue(app._mouse_paused)
                self.assertIn(
                    "等待滑鼠停止移動 5 秒後開始",
                    app.log_text.get("1.0", "end-1c"),
                )
                # After five seconds without movement, automation starts.
                app._last_user_move_time = (
                    time.monotonic() - app.MOUSE_IDLE_SECONDS - 0.2
                )
                app._update_mouse_pause(active_override=True)
                self.assertFalse(app._pause_flag.exists())
                self.assertFalse(app._mouse_paused)
                self.assertIn(
                    "滑鼠已停止移動 5 秒，開始自動化",
                    app.log_text.get("1.0", "end-1c"),
                )
                # Any manual cursor movement pauses immediately.
                pos[0] = (200, 200)
                app._update_mouse_pause(active_override=True)
                self.assertTrue(app._pause_flag.exists())
                self.assertTrue(app._mouse_paused)
                self.assertIn(
                    "偵測到滑鼠移動",
                    app.log_text.get("1.0", "end-1c"),
                )
                app._last_user_move_time = (
                    time.monotonic() - app.MOUSE_IDLE_SECONDS - 0.2
                )
                app._update_mouse_pause(active_override=True)
                self.assertFalse(app._pause_flag.exists())
                self.assertFalse(app._mouse_paused)
                self.assertIn(
                    "滑鼠已停止移動 5 秒，繼續自動化",
                    app.log_text.get("1.0", "end-1c"),
                )
                # Cursor moves recorded by tg_ui.py itself are ignored.
                app._last_cursor_pos = (200, 200)
                pos[0] = (300, 300)
                app._auto_cursor_file.write_text(
                    f"300,300,{time.time():.3f}", encoding="utf-8"
                )
                app._update_mouse_pause(active_override=True)
                self.assertFalse(app._pause_flag.exists())
                self.assertFalse(app._mouse_paused)
                self.assertIsNotNone(app._auto_cursor_consumed)
            finally:
                self._close(root, old_prefs)

    def test_cli_pause_flag_blocks_then_resumes(self):
        import threading
        import tg_sched

        with tempfile.TemporaryDirectory() as td:
            flag = Path(td) / "pause.flag"
            flag.write_text("paused\n", encoding="utf-8")
            old_env = os.environ.get(tg_sched.PAUSE_FLAG_ENV)
            os.environ[tg_sched.PAUSE_FLAG_ENV] = str(flag)
            elapsed = []
            try:
                def wait_flag():
                    start = time.time()
                    tg_sched._wait_while_paused()
                    elapsed.append(time.time() - start)

                worker = threading.Thread(target=wait_flag)
                worker.start()
                time.sleep(0.3)
                self.assertTrue(worker.is_alive())
                flag.write_text("paused\n", encoding="utf-8")
                # keep waiting; then release and let wait_while_paused finish
                time.sleep(0.2)
                flag.unlink()
                worker.join(timeout=2.0)
                self.assertFalse(worker.is_alive())
                self.assertGreaterEqual(elapsed[0], 0.4)
            finally:
                if old_env is None:
                    os.environ.pop(tg_sched.PAUSE_FLAG_ENV, None)
                else:
                    os.environ[tg_sched.PAUSE_FLAG_ENV] = old_env

    def test_run_cli_stream_passes_pause_flag_env(self):
        class FakeProc:
            stdout = iter(())
            poll = lambda self: 0
            def wait(self, timeout=None):
                return 0
        old_popen = tg_sched_gui.subprocess.Popen
        captured = {}
        def fake_popen(cmd, **kwargs):
            captured.update(kwargs)
            return FakeProc()
        try:
            tg_sched_gui.subprocess.Popen = fake_popen
            root = tk.Tk()
            root.withdraw()
            try:
                app = tg_sched_gui.SchedulerApp.__new__(tg_sched_gui.SchedulerApp)
                app.queue = __import__("queue").Queue()
                app.t = lambda text, **kw: text
                app.proc = None
                import tempfile as _tf
                app._pause_flag = Path(_tf.gettempdir()) / "test_pause_flag_unit.flag"
                app._auto_cursor_file = Path(_tf.gettempdir()) / "test_auto_cursor_unit.txt"
                rc = app._run_cli_stream("run", Path("config.json"))
                self.assertEqual(rc, 0)
                self.assertEqual(captured["env"]["TG_SCHED_PAUSE_FLAG"], str(app._pause_flag))
                self.assertEqual(
                    captured["env"]["TG_SCHED_AUTO_CURSOR_FILE"],
                    str(app._auto_cursor_file),
                )
            finally:
                root.destroy()
        finally:
            tg_sched_gui.subprocess.Popen = old_popen

    def test_tg_ui_move_cursor_records_auto_cursor_file(self):
        import os
        import tg_ui

        class FakeUser32:
            def __init__(self):
                self.moved = []

            def SetCursorPos(self, x, y):
                self.moved.append((x, y))
                return 1

        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "cursor.txt"
            old_env = os.environ.get(tg_ui.AUTO_CURSOR_ENV)
            old_user32 = tg_ui.user32
            fake = FakeUser32()
            os.environ[tg_ui.AUTO_CURSOR_ENV] = str(path)
            tg_ui.user32 = fake
            try:
                tg_ui.move_cursor(123, 456)
                self.assertEqual(fake.moved, [(123, 456)])
                raw = path.read_text(encoding="utf-8").strip().split(",")
                self.assertEqual(raw[:2], ["123", "456"])
                float(raw[2])
            finally:
                tg_ui.user32 = old_user32
                if old_env is None:
                    os.environ.pop(tg_ui.AUTO_CURSOR_ENV, None)
                else:
                    os.environ[tg_ui.AUTO_CURSOR_ENV] = old_env


if __name__ == "__main__":
    unittest.main()
