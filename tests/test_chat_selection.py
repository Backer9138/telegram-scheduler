"""Regression tests for exact Telegram chat selection and search input."""
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import tg_ui  # noqa: E402


class FakeChatUI(tg_ui.TelegramUI):
    def __init__(self, title: str, rows: list[dict], row_click_title: str = "TEST – (123)"):
        self.left, self.top, self.right, self.bottom = 100, 100, 1600, 1100
        self.W, self.H = 1500, 1000
        self.active_chat = None
        self.active_chat_type = None
        self._title = title
        self._row_click_title = row_click_title
        self.rows = rows
        self.search_value = ""
        self.clicks: list[tuple[int, int]] = []
        self.search_clicks = 0
        self.row_clicks = 0

    def ensure_chat_view(self) -> None:
        pass

    def _ensure_window(self) -> None:
        pass

    def title(self) -> str:
        return self._title

    def snapshot(self) -> dict:
        return {
            "edits": [
                {"name": "搜尋", "value": "", "rect": {"x": 162, "y": 134, "w": 205, "h": 35}},
                {"name": "搜尋", "value": self.search_value, "rect": {"x": 174, "y": 142, "w": 163, "h": 22}},
            ],
            "rows": self.rows,
            "buttons": [],
            "scheduled": [],
            "menu_items": [],
        }

    def click_rect(self, rect: dict, *, right: bool = False) -> None:
        self.clicks.append((rect["x"], rect["y"]))
        if rect["y"] == 134:
            self.search_clicks += 1
        elif rect["y"] == 300:
            self.row_clicks += 1
            self._title = "\u200e" + self._row_click_title


def row(name: str, y: int) -> dict:
    return {"name": name, "rect": {"x": 120, "y": y, "w": 300, "h": 40}}


class ChatSelectionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.clipboard = {"text": None}

        def fake_set_clipboard(text: str) -> None:
            self.clipboard["text"] = text

        def fake_ctrl_key(vk: int) -> None:
            ui = self.ui
            if vk == tg_ui.VK_A:
                ui.search_value = ""
            elif vk == tg_ui.VK_V and self.clipboard["text"] is not None:
                ui.search_value = self.clipboard["text"]

        self.patches = [
            mock.patch.object(tg_ui, "set_clipboard", side_effect=fake_set_clipboard),
            mock.patch.object(tg_ui, "ctrl_key", side_effect=fake_ctrl_key),
            mock.patch.object(tg_ui.time, "sleep", lambda *_: None),
        ]
        for p in self.patches:
            p.start()

    def tearDown(self) -> None:
        for p in reversed(self.patches):
            p.stop()

    def make_ui(self, title: str, rows: list[dict], row_click_title: str = "TEST – (123)") -> FakeChatUI:
        self.ui = FakeChatUI(title, rows, row_click_title)
        return self.ui

    def test_window_chat_name_strips_bidi_and_pid_suffix(self) -> None:
        self.assertEqual(tg_ui.TelegramUI._window_chat_name("\u200eTEST – (13984)"), "TEST")
        self.assertEqual(
            tg_ui.TelegramUI._window_chat_name("\u200e抖喵醬（榨精花版） – (10750)"), "抖喵醬（榨精花版）"
        )

    def test_substring_title_does_not_skip_search_or_match_other_chat(self) -> None:
        ui = self.make_ui(
            "\u200eTEST 2 – (100)",
            [
                row("群組, TEST 2, 已關閉通知, 中文: other", 420),
                row("群組, TEST, 已關閉通知, 中文: target", 300),
            ],
        )
        ui.select_chat("TEST", "群組")
        self.assertGreaterEqual(ui.search_clicks, 1)
        self.assertEqual(ui.row_clicks, 1)
        self.assertEqual(ui.active_chat, "TEST")
        self.assertEqual(ui.active_chat_type, "群組")
        self.assertEqual(ui._window_chat_name(ui.title()), "TEST")

    def test_same_chat_already_active_skips_search_only_when_exact(self) -> None:
        ui = self.make_ui(
            "\u200eTEST – (123)",
            [
                row("群組, TEST, 已關閉通知, 中文: target", 300),
                row("群組, TEST 2, 已關閉通知, 中文: other", 420),
            ],
        )
        ui.active_chat = "TEST"
        ui.active_chat_type = "群組"
        ui.select_chat("TEST", "群組")
        self.assertEqual(ui.search_clicks, 0)
        self.assertEqual(ui.clicks, [])

    def test_different_chat_type_forces_search(self) -> None:
        ui = self.make_ui(
            "\u200eTEST – (123)",
            [
                row("群組, TEST, 已關閉通知, 中文: target", 300),
                row("頻道, TEST, 已關閉通知, 中文: other", 420),
            ],
        )
        ui.active_chat = "TEST"
        ui.active_chat_type = "私聊"
        ui.select_chat("TEST", "群組")
        self.assertGreaterEqual(ui.search_clicks, 1)
        self.assertEqual(ui.active_chat_type, "群組")

    def test_search_field_not_filled_raises_clear_error(self) -> None:
        ui = self.make_ui(
            "\u200eOTHER – (1)",
            [row("群組, TEST, 已關閉通知, 中文: target", 300)],
        )
        # Make paste fail: Ctrl+V leaves the search box empty.
        with mock.patch.object(tg_ui, "ctrl_key", side_effect=lambda vk: None):
            with self.assertRaisesRegex(RuntimeError, "沒有正確輸入名稱"):
                ui.select_chat("TEST", "群組")
        self.assertEqual(ui.row_clicks, 0)

    def test_wrong_title_after_row_click_raises(self) -> None:
        ui = self.make_ui(
            "\u200eOTHER – (1)",
            [row("群組, TEST 2, 已關閉通知, 中文: wrong", 300)],
            row_click_title="OTHER – (1)",
        )
        with self.assertRaisesRegex(RuntimeError, "找不到符合的對話"):
            ui.select_chat("TEST", "群組")
        ui2 = self.make_ui(
            "\u200eOTHER – (1)",
            [row("群組, TEST, 已關閉通知, 中文: target", 300)],
            row_click_title="OTHER – (1)",
        )
        with self.assertRaisesRegex(RuntimeError, "視窗標題不符"):
            ui2.select_chat("TEST", "群組")

    def test_active_chat_guard_detects_switched_chat(self) -> None:
        ui = self.make_ui("\u200eOTHER – (1)", [])
        ui.active_chat = "TEST"
        with self.assertRaisesRegex(RuntimeError, "不是預期對象"):
            ui._require_active_chat()
        ui._title = "\u200eTEST – (123)"
        ui._require_active_chat()  # exact match passes


if __name__ == "__main__":
    unittest.main()
