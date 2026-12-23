import ast
import json
import re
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


class I18nTests(unittest.TestCase):
    def test_translate_three_languages_and_format(self):
        self.assertEqual(tg_i18n.translate("zh-Hant", "建立排程"), "建立排程")
        self.assertEqual(tg_i18n.translate("zh-Hans", "建立排程"), "创建排程")
        self.assertEqual(tg_i18n.translate("en", "建立排程"), "Create schedules")
        self.assertEqual(
            tg_i18n.translate("en", "工作已移到第 {pos} 位", pos=3),
            "Job moved to position 3",
        )
        self.assertEqual(
            tg_i18n.translate("zh-Hans", "工作已移到第 {pos} 位", pos=3),
            "工作已移到第 3 位",
        )

    def test_unknown_key_falls_back_safely(self):
        self.assertEqual(tg_i18n.translate("en", "尚未翻譯的字串"), "尚未翻譯的字串")
        self.assertEqual(tg_i18n.translate("unknown", "建立排程"), "建立排程")

    def test_code_labels(self):
        self.assertEqual(tg_i18n.chat_type_label("en", "群組"), "Group")
        self.assertEqual(tg_i18n.chat_type_label("zh-Hans", "頻道"), "频道")
        self.assertEqual(tg_i18n.chat_type_label("zh-Hant", "any"), "不限（自動判斷）")
        self.assertEqual(tg_i18n.schedule_kind_label("en", "times"), "Daily / weekly fixed times")
        self.assertEqual(tg_i18n.schedule_kind_label("zh-Hans", "interval"), "固定间隔重复")
        self.assertEqual(tg_i18n.weekday_label("en", "mon"), "Mon")
        self.assertEqual(tg_i18n.weekday_label("zh-Hans", "sun"), "日")

    def test_language_preference_roundtrip(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "ui_prefs.json"
            self.assertEqual(tg_i18n.load_language(path), "zh-Hant")
            tg_i18n.save_language(path, "en")
            self.assertEqual(tg_i18n.load_language(path), "en")
            data = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(data["language"], "en")
            tg_i18n.save_language(path, "zh-Hans")
            self.assertEqual(tg_i18n.load_language(path), "zh-Hans")

    def test_all_literal_gui_strings_have_translations(self):
        src = (ROOT / "tg_sched_gui.py").read_text(encoding="utf-8")
        tree = ast.parse(src)
        keys = set()
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr in ("t", "translate", "msg")
                and node.args
                and isinstance(node.args[0], ast.Constant)
                and isinstance(node.args[0].value, str)
            ):
                keys.add(node.args[0].value)
        missing = sorted(k for k in keys if k not in tg_i18n._T)
        self.assertEqual(missing, [])
        for label, _var, hint in getattr(tg_sched_gui, "GLOBAL_FIELDS", []):
            self.assertIn(label, tg_i18n._T)
            self.assertIn(hint, tg_i18n._T)

    def test_translation_table_has_no_empty_entries(self):
        for key, pair in tg_i18n._T.items():
            self.assertEqual(len(pair), 2, key)
            self.assertTrue(pair[0] and pair[1], key)


class GuiLanguageSwitchTests(unittest.TestCase):
    def test_language_switch_rebuilds_labels_and_keeps_values(self):
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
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
                        "schedule": {"times": ["12:00"], "weekdays": ["mon", "wed"]},
                        "max_pending": 2,
                    }
                ],
            }
            cfg_path = td_path / "config.json"
            cfg_path.write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
            old_prefs = tg_sched_gui.UI_PREFS_FILE
            tg_sched_gui.UI_PREFS_FILE = td_path / "ui_prefs.json"
            root = None
            try:
                try:
                    root = tk.Tk()
                except tk.TclError as exc:
                    self.skipTest(f"Tk display unavailable: {exc}")
                root.withdraw()
                app = tg_sched_gui.SchedulerApp(root, cfg_path)
                root.update()
                self.assertEqual(app.lang, "zh-Hant")
                self.assertEqual(app.btn_preview.cget("text"), "預覽")
                self.assertEqual(app.name_var.get(), "daily-test")

                app.lang_var.set("简体中文")
                app._on_language_change()
                root.update()
                self.assertEqual(app.lang, "zh-Hans")
                self.assertEqual(app.btn_preview.cget("text"), "预览")
                self.assertEqual(app.tree.heading("schedule")["text"], "排程规则")
                self.assertEqual(app.name_var.get(), "daily-test")
                self.assertEqual(app.chat_type_var.get(), "群组")
                self.assertEqual(app.msg_text.get("1.0", "end-1c"), "hello")
                saved = json.loads((td_path / "ui_prefs.json").read_text(encoding="utf-8"))
                self.assertEqual(saved["language"], "zh-Hans")
                rebuilt = app._build_job_from_editor()
                self.assertEqual(rebuilt["chat_type"], "群組")
                self.assertEqual(rebuilt["schedule"]["times"], ["12:00"])

                app.lang_var.set("English")
                app._on_language_change()
                root.update()
                self.assertEqual(app.lang, "en")
                self.assertEqual(app.btn_preview.cget("text"), "Preview")
                self.assertEqual(app.tree.heading("schedule")["text"], "Schedule")
                self.assertEqual(app.chat_type_var.get(), "Group")
                self.assertEqual(app.msg_text.get("1.0", "end-1c"), "hello")
                rebuilt = app._build_job_from_editor()
                self.assertEqual(rebuilt["chat_type"], "群組")
                self.assertEqual(rebuilt["schedule"]["times"], ["12:00"])
            finally:
                tg_sched_gui.UI_PREFS_FILE = old_prefs
                if root is not None:
                    try:
                        root.destroy()
                    except Exception:
                        pass


if __name__ == "__main__":
    unittest.main()
