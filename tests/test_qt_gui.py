"""Offscreen tests for the PySide6 GUI (layout, editing, preferences)."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

try:
    from PySide6.QtGui import QFontDatabase
    from PySide6.QtWidgets import QApplication, QMessageBox, QScrollArea

    import tg_sched_gui_qt as qg

    QT_IMPORT_ERROR: Exception | None = None
except Exception as exc:  # pragma: no cover - depends on optional runtime
    QT_IMPORT_ERROR = exc


def _base_config(jobs: list[dict] | None = None) -> dict:
    if jobs is None:
        jobs = [
            {
                "name": "TEST 群組測試",
                "chat": "TEST",
                "chat_type": "群組",
                "message": "telegram-scheduler 測試訊息（可刪除）\n第二行",
                "schedule": {"times": ["12:00"]},
                "max_pending": 2,
            }
        ]
    return {
        "timezone": "Asia/Hong_Kong",
        "min_lead_seconds": 120,
        "watch_interval_seconds": 300,
        "state_file": "state.json",
        "log_dir": "logs",
        "jobs": jobs,
    }


@unittest.skipIf(QT_IMPORT_ERROR is not None, f"PySide6 unavailable: {QT_IMPORT_ERROR}")
class QtGuiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication(["qt-tests"])

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.prefs = self.tmp / "ui_prefs.json"
        self.cfg_path = self.tmp / "config.json"
        self._old_prefs = qg.UI_PREFS_FILE
        qg.UI_PREFS_FILE = self.prefs
        self._windows: list = []
        self._dialogs: list = []
        self._old_messagebox = {
            name: getattr(qg.QMessageBox, name)
            for name in ("critical", "information", "warning", "question")
        }
        qg.QMessageBox.critical = lambda *a, **k: self._dialogs.append(("critical", a)) or QMessageBox.StandardButton.Ok
        qg.QMessageBox.information = lambda *a, **k: self._dialogs.append(("information", a)) or QMessageBox.StandardButton.Ok
        qg.QMessageBox.warning = lambda *a, **k: self._dialogs.append(("warning", a)) or QMessageBox.StandardButton.Ok
        qg.QMessageBox.question = lambda *a, **k: self._dialogs.append(("question", a)) or QMessageBox.StandardButton.Yes

    def tearDown(self) -> None:
        for window in self._windows:
            try:
                window._closing = True
                window.close()
            except Exception:
                pass
        self._pump(0.05)
        for name, original in self._old_messagebox.items():
            setattr(qg.QMessageBox, name, original)
        qg.UI_PREFS_FILE = self._old_prefs
        self._tmp.cleanup()

    def _pump(self, seconds: float = 0.25) -> None:
        end = time.time() + seconds
        while time.time() < end:
            self.app.processEvents()
            time.sleep(0.01)

    def _make_window(
        self,
        config: dict | None = None,
        *,
        prefs: dict | None = None,
        size: tuple[int, int] = (1180, 820),
    ):
        if config is not None:
            self.cfg_path.write_text(json.dumps(config, ensure_ascii=False, indent=2), encoding="utf-8")
        elif not self.cfg_path.exists():
            self.cfg_path.write_text(json.dumps(_base_config(), ensure_ascii=False, indent=2), encoding="utf-8")
        if prefs is not None and not self.prefs.exists():
            self.prefs.write_text(json.dumps(prefs), encoding="utf-8")
        window = qg.SchedulerWindow(self.cfg_path, app=self.app)
        window.resize(*size)
        window.show()
        self._windows.append(window)
        self._pump(0.35)
        return window

    def test_window_starts_and_preferences_persist(self) -> None:
        window = self._make_window(prefs={"language": "zh-Hant", "theme": "light", "font_size": 10})
        self.assertEqual(window.lang, "zh-Hant")
        self.assertEqual(window.theme, "light")
        self.assertEqual(window.font_size, 10)

        window._set_theme("dark")
        window._adjust_font_size(2)
        idx = window.lang_combo.findData("zh-Hans")
        self.assertGreaterEqual(idx, 0)
        window.lang_combo.setCurrentIndex(idx)
        self._pump(0.4)

        self.assertEqual(window.theme, "dark")
        self.assertEqual(window.font_size, 12)
        self.assertEqual(window.lang, "zh-Hans")
        saved = json.loads(self.prefs.read_text(encoding="utf-8"))
        self.assertEqual(saved["theme"], "dark")
        self.assertEqual(saved["font_size"], 12)
        self.assertEqual(saved["language"], "zh-Hans")

        self._windows.remove(window)
        window._closing = True
        window.close()
        self._pump(0.15)
        reloaded = self._make_window()
        self.assertEqual(reloaded.theme, "dark")
        self.assertEqual(reloaded.font_size, 12)
        self.assertEqual(reloaded.lang, "zh-Hans")

    def test_edit_chat_name_and_message_save_persist(self) -> None:
        window = self._make_window()
        window.name_edit.setText("群組 A 中文 123 & !")
        window.chat_edit.setText("  我的群組 Test 123 & !  ")
        window.msg_text.setPlainText("第一行 hello\n第二行 world")
        window.times_edit.setText("00:00, 12:00")
        self.assertTrue(window._apply_editor(show_errors=False))
        self.assertTrue(window._save_config(show_errors=False))

        saved = json.loads(self.cfg_path.read_text(encoding="utf-8"))
        job = saved["jobs"][0]
        self.assertEqual(job["name"], "群組 A 中文 123 & !")
        self.assertEqual(job["chat"], "我的群組 Test 123 & !")
        self.assertEqual(job["message"], "第一行 hello\n第二行 world")
        self.assertEqual(job["schedule"]["times"], ["00:00", "12:00"])
        self.assertEqual(window.jobs_table.item(0, 1).text(), "我的群組 Test 123 & !")

        self._windows.remove(window)
        window._closing = True
        window.close()
        self._pump(0.15)
        reloaded = self._make_window()
        self.assertEqual(reloaded.chat_edit.text(), "我的群組 Test 123 & !")
        self.assertEqual(reloaded.name_edit.text(), "群組 A 中文 123 & !")
        self.assertIn("第二行 world", reloaded.msg_text.toPlainText())

    def test_schedule_kinds_roundtrip(self) -> None:
        jobs = [
            {
                "name": "每日雙時段",
                "chat": "TEST",
                "chat_type": "群組",
                "message": "hello",
                "schedule": {
                    "times": ["09:00"],
                    "weekdays": ["mon", "wed", "fri"],
                    "start_date": "2026-12-25",
                    "end_date": "2027-01-10",
                },
                "max_pending": 5,
            },
            {
                "name": "區間",
                "chat": "TEST",
                "chat_type": "群組",
                "message": "interval",
                "schedule": {
                    "interval": {
                        "every_minutes": 30,
                        "active_start": "09:00",
                        "active_end": "18:00",
                    }
                },
                "max_pending": 8,
            },
            {
                "name": "一次",
                "chat": "TEST",
                "chat_type": "群組",
                "message": "once",
                "schedule": {"at": "2026-12-26 06:00"},
                "max_pending": 1,
            },
        ]
        window = self._make_window(_base_config(jobs))
        self.assertEqual(len(window.jobs), 3)

        window.jobs_table.selectRow(0)
        self._pump(0.15)
        self.assertEqual(window.sched_kind_combo.currentData(), "times")
        self.assertTrue(window.weekdays_enabled.isChecked())
        self.assertTrue(window.weekday_checks["mon"].isChecked())
        self.assertFalse(window.weekday_checks["tue"].isChecked())
        self.assertEqual(window.start_date_edit.text(), "2026-12-25")

        window.jobs_table.selectRow(1)
        self._pump(0.15)
        self.assertEqual(window.sched_kind_combo.currentData(), "interval")
        self.assertEqual(window.every_minutes_spin.value(), 30)
        self.assertEqual(window.active_start_edit.text(), "09:00")

        window.jobs_table.selectRow(2)
        self._pump(0.15)
        self.assertEqual(window.sched_kind_combo.currentData(), "once")
        self.assertEqual(window.once_edit.text(), "2026-12-26 06:00")

        # Edit each and save; schedules must keep their own kind.
        for index in range(3):
            window.jobs_table.selectRow(index)
            self._pump(0.1)
            self.assertTrue(window._apply_editor(show_errors=False))
        self.assertTrue(window._save_config(show_errors=False))
        saved = json.loads(self.cfg_path.read_text(encoding="utf-8"))
        self.assertIn("times", saved["jobs"][0]["schedule"])
        self.assertIn("interval", saved["jobs"][1]["schedule"])
        self.assertTrue("at" in saved["jobs"][2]["schedule"] or "once" in saved["jobs"][2]["schedule"])

    def test_job_list_stays_in_sync_and_table_fills_width(self) -> None:
        window = self._make_window()
        window._add_job()
        self._pump(0.2)
        self.assertEqual(len(window.jobs), 2)
        window.chat_edit.setText("TEST")
        window.msg_text.setPlainText("duplicate test")
        self.assertTrue(window._apply_editor(show_errors=False))
        window._duplicate_job()
        self._pump(0.2)
        self.assertEqual(len(window.jobs), 3)
        window._move_job(-1)
        self._pump(0.15)
        self.assertEqual(window.current_index, 1)
        orig_question = qg.QMessageBox.question
        try:
            qg.QMessageBox.question = lambda *a, **k: QMessageBox.StandardButton.Yes
            window._delete_job()
        finally:
            qg.QMessageBox.question = orig_question
        self._pump(0.2)
        self.assertEqual(len(window.jobs), 2)
        self.assertFalse([d for d in self._dialogs if d[0] == "critical"])

        for width, height in ((1180, 820), (1600, 900)):
            window.resize(width, height)
            self._pump(0.35)
            self.assertEqual(
                sum(window.jobs_table.columnWidth(i) for i in range(5)),
                window.jobs_table.viewport().width(),
            )
        window._adjust_font_size(2)  # 12pt
        self._pump(0.35)
        self.assertEqual(
            sum(window.jobs_table.columnWidth(i) for i in range(5)),
            window.jobs_table.viewport().width(),
        )

    def test_splitter_and_right_panel_fit_at_different_window_sizes(self) -> None:
        if not QFontDatabase.families():
            self.skipTest("offscreen Qt 沒有可用字型，無法量測文字寬度；請用 QT_QPA_PLATFORM=windows 執行完整測試")
        window = self._make_window()
        scroll = window.tab_job.findChild(QScrollArea)
        self.assertIsNotNone(scroll)
        for width, height in ((1060, 720), (1180, 820), (1600, 900), (1920, 1080), (2560, 1400)):
            window.resize(width, height)
            self._pump(0.35)
            left, right = window.splitter.sizes()
            self.assertGreaterEqual(left, 340)
            expected_left = int(round(window.splitter.width() * 0.36))
            self.assertLessEqual(abs(left - expected_left), 8)
            self.assertGreaterEqual(right, 560)
            self.assertEqual(
                sum(window.jobs_table.columnWidth(i) for i in range(5)),
                window.jobs_table.viewport().width(),
            )
            metrics = window.jobs_table.fontMetrics()
            headers = [
                window.t("名稱"),
                window.t("對話"),
                window.t("類型"),
                window.t("排程規則"),
                window.t("上限"),
            ]
            for col, header in enumerate(headers):
                self.assertGreaterEqual(
                    window.jobs_table.columnWidth(col),
                    metrics.horizontalAdvance(header) + 12,
                    f"header clipped at {width}x{height}, col {col}: {header!r}",
                )
            if width >= 1180:
                self.assertEqual(scroll.horizontalScrollBar().maximum(), 0)

        # At the largest font size, 1180x820 must still show every column
        # heading in full without a horizontal scrollbar.
        window.resize(1180, 820)
        window._adjust_font_size(2)
        self._pump(0.35)
        metrics = window.jobs_table.fontMetrics()
        for col, header in enumerate(headers):
            self.assertGreaterEqual(
                window.jobs_table.columnWidth(col),
                metrics.horizontalAdvance(header) + 12,
                f"header clipped at 12pt, col {col}: {header!r}",
            )
        self.assertEqual(
            sum(window.jobs_table.columnWidth(i) for i in range(5)),
            window.jobs_table.viewport().width(),
        )
        self.assertEqual(scroll.horizontalScrollBar().maximum(), 0)

        # The left panel must stay manually resizable even in a maximized-wide
        # window (no fixed maximum-width clamp that blocks dragging right).
        self.assertEqual(window._left_panel.maximumWidth(), 16777215)
        window.resize(2560, 1400)
        self._pump(0.35)
        window.splitter.moveSplitter(900, 1)
        self._pump(0.35)
        widened_left, widened_right = window.splitter.sizes()
        self.assertGreater(widened_left, 700)
        self.assertGreaterEqual(widened_right, 560)
        self.assertEqual(
            sum(window.jobs_table.columnWidth(i) for i in range(5)),
            window.jobs_table.viewport().width(),
        )
        # The manual splitter position must survive another window resize.
        window.resize(2400, 1300)
        self._pump(0.35)
        resized_left, _ = window.splitter.sizes()
        self.assertGreaterEqual(resized_left, widened_left - 5)

    def test_maximize_restores_splitter_ratio_after_manual_resize(self) -> None:
        if not QFontDatabase.families():
            self.skipTest("offscreen Qt 沒有可用字型；請用 QT_QPA_PLATFORM=windows 執行完整測試")
        window = self._make_window()
        # Manually widen the job list, as a user would on a normal window.
        window.splitter.moveSplitter(650, 1)
        window._splitter_user_sized = True
        self._pump(0.15)
        self.assertTrue(window._splitter_user_sized)
        # Maximizing (full screen) must immediately restore the normal 36% ratio.
        window.showMaximized()
        self._pump(0.5)
        left, right = window.splitter.sizes()
        total = max(window.splitter.width(), 1)
        self.assertFalse(window._splitter_user_sized)
        self.assertAlmostEqual(left / total, 0.36, delta=0.02)
        self.assertGreaterEqual(right, 560)
        # Restoring the window also returns to the normal ratio.
        window.showNormal()
        window.resize(1180, 820)
        self._pump(0.45)
        left, right = window.splitter.sizes()
        total = max(window.splitter.width(), 1)
        self.assertAlmostEqual(left / total, 0.36, delta=0.02)

    def test_table_columns_refit_without_deferred_timers(self) -> None:
        if not QFontDatabase.families():
            self.skipTest("offscreen Qt 沒有可用字型；請用 QT_QPA_PLATFORM=windows 執行完整測試")
        window = self._make_window()
        # Simulate the resize event path without allowing delayed 0/80ms
        # timers: the event filter itself must synchronously align columns.
        with patch.object(qg.QTimer, "singleShot", lambda *a, **k: None):
            for width, height in ((1500, 900), (2560, 1400), (1180, 820)):
                window.resize(width, height)
                self._pump(0.25)
                self.assertEqual(
                    sum(window.jobs_table.columnWidth(i) for i in range(5)),
                    window.jobs_table.viewport().width(),
                    f"columns misaligned at {width}x{height}",
                )

    def _select_job_rows(self, window, rows: list[int]) -> None:
        from PySide6.QtCore import QItemSelectionModel

        flags = QItemSelectionModel.SelectionFlag
        selection = window.jobs_table.selectionModel()
        selection.clearSelection()
        for row in rows:
            index = window.jobs_table.model().index(row, 0)
            selection.select(index, flags.Select | flags.Rows)

    def test_multi_select_delete_removes_selected_jobs(self) -> None:
        names = ["甲", "乙", "丙", "丁"]
        jobs = [
            {
                "name": name,
                "chat": "TEST",
                "chat_type": "群組",
                "message": f"msg {name}",
                "schedule": {"times": ["12:00"]},
                "max_pending": 2,
            }
            for name in names
        ]
        window = self._make_window(_base_config(jobs))
        self.assertTrue(window.btn_job_del.toolTip())
        self.assertIn("Ctrl", window.btn_job_del.toolTip())

        self._select_job_rows(window, [1, 3])
        self._pump(0.2)
        self.assertEqual(window._selected_job_rows(), [1, 3])
        self.assertEqual(window.btn_job_del.text(), window.t("刪除選取（{count}）", count=2))

        self._dialogs.clear()
        orig_question = qg.QMessageBox.question
        try:
            qg.QMessageBox.question = lambda *a, **k: (
                self._dialogs.append(("question", a)) or QMessageBox.StandardButton.Yes
            )
            window._delete_job()
        finally:
            qg.QMessageBox.question = orig_question
        self._pump(0.2)
        self.assertEqual([job["name"] for job in window.jobs], ["甲", "丙"])
        self.assertEqual(window.jobs_table.rowCount(), 2)
        self.assertIn("2", self._dialogs[-1][1][2])
        self.assertIn("乙", window.log_text.toPlainText())
        self.assertIn("丁", window.log_text.toPlainText())
        self.assertEqual(window.current_index, 1)
        self.assertEqual(window._selected_job_rows(), [1])

        # Deleting every remaining selected job must keep at least one job.
        self._select_job_rows(window, [0, 1])
        self._pump(0.2)
        self._dialogs.clear()
        window._delete_job()
        self._pump(0.2)
        self.assertEqual([job["name"] for job in window.jobs], ["甲", "丙"])
        self.assertTrue(
            any(dialog[0] == "information" for dialog in self._dialogs),
            "expected the keep-at-least-one-job message",
        )

    def test_theme_font_and_language_update_immediately(self) -> None:
        window = self._make_window()
        old_bg = window.log_text.palette().base().color().name()
        window._set_theme("dark")
        self._pump(0.2)
        new_bg = window.log_text.palette().base().color().name()
        self.assertEqual(window.theme, "dark")
        self.assertNotEqual(old_bg, new_bg)
        self.assertEqual(window.btn_theme_dark.isChecked(), True)

        window._set_font_size(14)
        self.assertEqual(window.font_size, qg.FONT_SIZE_MAX)  # clamped to max 12
        self._pump(0.15)

        idx = window.lang_combo.findData("en")
        window.lang_combo.setCurrentIndex(idx)
        self._pump(0.35)
        self.assertEqual(window.theme, "dark")
        self.assertEqual(window.font_size, qg.FONT_SIZE_MAX)
        self.assertEqual(window.lang, "en")
        self.assertEqual(window.btn_theme_dark.isChecked(), True)

    def test_tab_bar_base_line_is_hidden_and_fusion_palette_is_themed(self) -> None:
        from PySide6.QtGui import QPalette

        window = self._make_window(prefs={"language": "zh-Hant", "theme": "dark", "font_size": 10})
        self.assertFalse(window.tabs.tabBar().drawBase())
        palette = window.app.palette()
        self.assertEqual(
            palette.color(QPalette.ColorRole.Light).name().lower(),
            window.palette["surface"].lower(),
        )
        self.assertEqual(
            palette.color(QPalette.ColorRole.Shadow).name().lower(),
            window.palette["bg"].lower(),
        )
        self.assertIn("qproperty-drawBase: 0", window.app.styleSheet())

    def test_connection_badge_checks_every_second_and_detects_telegram(self) -> None:
        window = self._make_window()
        self.assertEqual(window._conn_timer.interval(), 1000)
        with patch.object(qg, "detect_telegram_window", return_value="Telegram (19942)"):
            window._refresh_connection_badge()
        self.assertEqual(window.conn_badge.text(), "● " + window.t("Telegram 已偵測"))
        self.assertTrue(window.conn_badge.property("online"))
        with patch.object(qg, "detect_telegram_window", return_value=None):
            window._refresh_connection_badge()
        self.assertEqual(window.conn_badge.text(), "○ " + window.t("未偵測到 Telegram"))
        self.assertFalse(window.conn_badge.property("online"))

    def test_launcher_uses_qt_entrypoint(self) -> None:
        # The connection badge must only trust Telegram Desktop's own process.
        self.assertFalse(
            qg.is_telegram_window("pythonw.exe", "Telegram 排程訊息管理 — config.json")
        )
        self.assertFalse(
            qg.is_telegram_window("Telegram.exe", "Telegram 排程訊息管理 — config.json")
        )
        self.assertFalse(qg.is_telegram_window("chrome.exe", "Telegram — Google Chrome"))
        self.assertTrue(qg.is_telegram_window("Telegram.exe", "Telegram (19942)"))
        self.assertTrue(qg.is_telegram_window("Telegram.exe", "TEST – (10750)"))
        self.assertTrue(qg.is_telegram_window(r"C:\Apps\Telegram.exe", "抖喵酱（榨精花版） – (9957)"))

        self.assertTrue((ROOT / "tg_sched_gui_qt.pyw").exists())
        content = (ROOT / "tg_sched_gui_qt.pyw").read_text(encoding="utf-8")
        self.assertIn("from tg_sched_gui_qt import main", content)
        vbs = (ROOT / "tg_sched_gui.vbs").read_text(encoding="utf-8")
        self.assertIn("tg_sched_gui_qt.pyw", vbs)
        self.assertIn("shell.Run cmd, 1, False", vbs)
        qt_source = (ROOT / "tg_sched_gui_qt.py").read_text(encoding="utf-8")
        self.assertIn("ShowWindow", qt_source)
        for name in ("tg_sched_gui.vbs", "tg_sched_gui.bat", "tg_sched.bat"):
            raw = (ROOT / name).read_bytes()
            self.assertFalse(raw.startswith(b"\xef\xbb\xbf"), f"{name} must not have a UTF-8 BOM")
            self.assertNotIn(b"\x00", raw, f"{name} must be plain ASCII/ANSI")
            self.assertIn(b"\r\n", raw, f"{name} should use CRLF line endings")
        req = (ROOT / "requirements.txt").read_text(encoding="utf-8")
        self.assertIn("PySide6-Essentials", req)


if __name__ == "__main__":
    unittest.main()
