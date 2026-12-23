"""Unit tests for locating the native schedule/reminder entry in send menu."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import tg_ui  # noqa: E402


def make_ui():
    ui = object.__new__(tg_ui.TelegramUI)
    ui.left, ui.top, ui.right, ui.bottom = 100, 100, 1600, 1100
    return ui


def item(name, y, x=1569, w=178, h=34, enabled=True):
    return {"name": name, "enabled": enabled, "rect": {"x": x, "y": y, "w": w, "h": h}}


class ScheduleMenuItemTests(unittest.TestCase):
    def test_normal_chat_menu_picks_schedule_message(self):
        ui = make_ui()
        snap = {
            "menu_items": [
                item("無聲傳送", 1076),
                item("排程訊息", 1110),
                item("Rewrite with AI", 1160),
            ]
        }
        found = ui._find_schedule_menu_item(snap)
        self.assertIsNotNone(found)
        self.assertEqual(found["name"], "排程訊息")

    def test_saved_messages_menu_picks_set_reminder(self):
        ui = make_ui()
        snap = {
            "menu_items": [
                item("設定提醒", 1076),
                item("Rewrite with AI", 1124),
            ]
        }
        found = ui._find_schedule_menu_item(snap)
        self.assertIsNotNone(found)
        self.assertEqual(found["name"], "設定提醒")

    def test_english_labels_are_supported(self):
        ui = make_ui()
        snap = {
            "menu_items": [
                item("Send without sound", 1076),
                item("Schedule message", 1110),
                item("Rewrite with AI", 1160),
            ]
        }
        found = ui._find_schedule_menu_item(snap)
        self.assertIsNotNone(found)
        self.assertEqual(found["name"], "Schedule message")

    def test_missing_or_disabled_entry_returns_none(self):
        ui = make_ui()
        snap = {"menu_items": [item("無聲傳送", 1076), item("排程訊息", 1110, enabled=False)]}
        self.assertIsNone(ui._find_schedule_menu_item(snap))
        self.assertIsNone(ui._find_schedule_menu_item({}))
        # Off-screen stale items are ignored.
        snap = {"menu_items": [item("排程訊息", -5000)]}
        self.assertIsNone(ui._find_schedule_menu_item(snap))


if __name__ == "__main__":
    unittest.main()
