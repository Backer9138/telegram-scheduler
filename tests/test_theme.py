import json
import sys
import tempfile
import tkinter as tk
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tg_i18n
import tg_sched_gui
import tg_theme


class ThemePaletteTests(unittest.TestCase):
    def test_palettes_have_same_keys_and_fallback(self):
        self.assertEqual(set(tg_theme.LIGHT), set(tg_theme.DARK))
        self.assertEqual(tg_theme.get_palette("dark"), tg_theme.DARK)
        self.assertEqual(tg_theme.get_palette("unknown"), tg_theme.LIGHT)
        self.assertNotEqual(tg_theme.get_palette("unknown"), tg_theme.DARK)
        copy = tg_theme.get_palette("dark")
        copy["bg"] = "#000000"
        self.assertNotEqual(tg_theme.DARK["bg"], "#000000")

    def test_theme_preference_roundtrip_and_preservation(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "ui_prefs.json"
            self.assertEqual(tg_theme.load_theme(path), "light")
            tg_theme.save_theme(path, "dark")
            self.assertEqual(tg_theme.load_theme(path), "dark")
            tg_theme.save_theme(path, "bogus")
            self.assertEqual(tg_theme.load_theme(path), "dark")
            data = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(data["theme"], "dark")
            tg_i18n.save_language(path, "en")
            data = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(data["language"], "en")
            self.assertEqual(data["theme"], "dark")
            tg_theme.save_theme(path, "light")
            data = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(data["language"], "en")
            self.assertEqual(data["theme"], "light")


class GuiThemeSwitchTests(unittest.TestCase):
    def _make_app(self, td_path: Path, theme: str = "light"):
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
        cfg_path = td_path / "config.json"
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
            if theme == "dark":
                tg_theme.save_theme(prefs_path, "dark")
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

    def test_theme_switch_keeps_editor_values_and_preferences(self):
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            root, app, prefs_path, old_prefs = self._make_app(td_path)
            try:
                self.assertEqual(app.theme, "light")
                self.assertEqual(app.msg_text.get("1.0", "end-1c"), "hello")
                app.msg_text.insert("end", " edited")
                self.assertEqual(app.btn_theme_light.cget("text"), "☀ 淺色")

                app._set_theme("dark")
                root.update()
                self.assertEqual(app.theme, "dark")
                self.assertEqual(app.palette, tg_theme.DARK)
                self.assertEqual(app.msg_text.get("1.0", "end-1c"), "hello edited")
                self.assertEqual(app.name_var.get(), "daily-test")
                self.assertEqual(app.tree.heading("schedule")["text"], "排程規則")
                self.assertEqual(app.tree.heading("max")["text"], "上限")
                saved = json.loads(prefs_path.read_text(encoding="utf-8"))
                self.assertEqual(saved["theme"], "dark")

                app.lang_var.set("English")
                app._on_language_change()
                root.update()
                self.assertEqual(app.theme, "dark")
                self.assertEqual(app.lang, "en")
                self.assertEqual(app.btn_theme_dark.cget("text"), "☾ Dark")
                self.assertEqual(app.tree.heading("max")["text"], "Limit")
                self.assertEqual(app.msg_text.get("1.0", "end-1c"), "hello edited")
                saved = json.loads(prefs_path.read_text(encoding="utf-8"))
                self.assertEqual((saved["language"], saved["theme"]), ("en", "dark"))
            finally:
                self._close(root, old_prefs)

    def test_saved_theme_and_language_are_restored(self):
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            root, app, prefs_path, old_prefs = self._make_app(td_path)
            try:
                app.lang_var.set("English")
                app._on_language_change()
                root.update()
                app._set_theme("dark")
                root.update()
                self.assertEqual(app.theme, "dark")
            finally:
                self._close(root, old_prefs)

            root2, app2, prefs_path2, old_prefs2 = self._make_app(td_path, theme="dark")
            try:
                self.assertEqual(app2.theme, "dark")
                self.assertEqual(app2.lang, "en")
                self.assertEqual(app2.btn_preview.cget("text"), "Preview")
            finally:
                self._close(root2, old_prefs2)

    def test_ttkbootstrap_theme_is_applied_and_switches(self):
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            root, app, prefs_path, old_prefs = self._make_app(td_path)
            try:
                self.assertTrue(tg_sched_gui.ttk.__name__.startswith("ttkbootstrap"))
                self.assertEqual(app.style.theme_use(), "bootstrap-light")
                self.assertEqual(str(root.cget("bg")), app.style.colors.bg)
                self.assertEqual(str(app.msg_text.cget("bg")), app.style.colors.inputbg)

                app._set_theme("dark")
                root.update()
                self.assertEqual(app.style.theme_use(), "bootstrap-dark")
                self.assertEqual(str(root.cget("bg")), app.style.colors.bg)
                self.assertEqual(str(app.msg_text.cget("bg")), app.style.colors.inputbg)

                app._set_theme("light")
                root.update()
                self.assertEqual(app.style.theme_use(), "bootstrap-light")
            finally:
                self._close(root, old_prefs)


if __name__ == "__main__":
    unittest.main()
