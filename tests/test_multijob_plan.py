from __future__ import annotations

import sys
import tempfile
import types
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tg_sched  # noqa: E402
import tg_schedule_core as core  # noqa: E402


class MultiJobPlanningTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tz = ZoneInfo("Asia/Hong_Kong")
        self.now_local = datetime(2026, 12, 26, 1, 0)
        self.now_utc = self.now_local.replace(tzinfo=self.tz).astimezone(timezone.utc)

    def _job(self, name: str, chat: str, schedule: dict, max_pending: int = 10) -> dict:
        return {
            "name": name,
            "chat": chat,
            "chat_type": "群組",
            "message": "hello",
            "message_sha256": core.message_hash("hello"),
            "schedule": core.parse_schedule(schedule),
            "max_pending": max_pending,
        }

    def _ctx(self) -> dict:
        return core.compute_time_context(
            {
                "timezone": "Asia/Hong_Kong",
                "min_lead_seconds": 120,
                "jobs": [],
            },
            now_utc=self.now_utc,
        )

    def test_past_once_job_has_clear_skip_reason(self) -> None:
        ledger = core.Ledger(Path(tempfile.mkdtemp()) / "state.json")
        job = self._job("過去工作", "群組A", {"once": ["2026-12-25 10:00"]})
        ctx = self._ctx()
        reason = tg_sched.job_skip_reason(
            job,
            ledger,
            now_local=ctx["now_local"],
            start_from_occ=ctx["start_from_occ"],
            to_local=ctx["to_local"],
        )
        self.assertIn("沒有未來的時段", reason)
        self.assertIn("一次性", reason)

    def test_future_once_job_is_available(self) -> None:
        ledger = core.Ledger(Path(tempfile.mkdtemp()) / "state.json")
        job = self._job("未來工作", "群組B", {"once": ["2026-12-26 10:00"]})
        ctx = self._ctx()
        self.assertIsNone(
            tg_sched.job_skip_reason(
                job,
                ledger,
                now_local=ctx["now_local"],
                start_from_occ=ctx["start_from_occ"],
                to_local=ctx["to_local"],
            )
        )

    def test_skip_reason_reports_job_limit_and_recorded_slots(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            ledger = core.Ledger(Path(td) / "state.json")
            job = self._job("每日", "群組A", {"once": ["2026-12-26 10:00"]}, max_pending=1)
            ctx = self._ctx()
            occ = next(
                core.expand_occurrences(job["schedule"], ctx["start_from_occ"], max_count=1)
            )
            local_dt = ctx["to_local"](occ)
            entry = core.PlannedEntry(
                job_index=0,
                job_name=job["name"],
                chat=job["chat"],
                chat_type=job["chat_type"],
                message=job["message"],
                message_sha256=job["message_sha256"],
                occurrence_at=occ,
                scheduled_at_local=local_dt,
                key=core.Ledger.entry_key(job["chat"], local_dt, job["message_sha256"]),
            )
            ledger.mark_scheduled(entry, verified=True, tz_name="Asia/Hong_Kong")
            reason = tg_sched.job_skip_reason(
                job,
                ledger,
                now_local=ctx["now_local"],
                start_from_occ=ctx["start_from_occ"],
                to_local=ctx["to_local"],
            )
            self.assertIn("上限", reason)
            # With a higher limit the same single slot is reported as already recorded.
            job["max_pending"] = 5
            reason = tg_sched.job_skip_reason(
                job,
                ledger,
                now_local=ctx["now_local"],
                start_from_occ=ctx["start_from_occ"],
                to_local=ctx["to_local"],
            )
            self.assertIn("都已記錄", reason)

    def test_all_skipped_jobs_return_without_telegram_and_log_reason(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            cfg = {
                "timezone": "Asia/Hong_Kong",
                "min_lead_seconds": 120,
                "state_file": "state.json",
                "log_dir": "logs",
                "_base_dir": base,
                "jobs": [
                    self._job("過去工作", "群組A", {"once": ["2020-01-01 10:00"]}),
                    self._job("未來工作", "群組B", {"once": ["2099-01-01 10:00"]}),
                ],
            }
            # Force the "future" job to be already fully recorded so both are skipped.
            ledger = core.Ledger(base / "state.json")
            ctx = self._ctx()
            job = cfg["jobs"][1]
            occ = next(core.expand_occurrences(job["schedule"], ctx["start_from_occ"], max_count=1))
            local_dt = ctx["to_local"](occ)
            ledger.mark_scheduled(
                core.PlannedEntry(
                    1, job["name"], job["chat"], job["chat_type"], job["message"],
                    job["message_sha256"], occ, local_dt,
                    core.Ledger.entry_key(job["chat"], local_dt, job["message_sha256"]),
                ),
                verified=True,
                tz_name="Asia/Hong_Kong",
            )
            self.assertEqual(tg_sched.run_cycle(cfg), 0)
            log_text = (base / "logs" / "tg_sched.log").read_text(encoding="utf-8")
            self.assertIn("工作「過去工作」", log_text)
            self.assertIn("已跳過", log_text)
            self.assertIn("目前沒有可執行的排程工作", log_text)

    def test_two_valid_jobs_in_different_chats_are_both_planned(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            ledger = core.Ledger(Path(td) / "state.json")
            ctx = self._ctx()
            jobs = [
                self._job("工作一", "群組A", {"once": ["2026-12-26 10:00"]}),
                self._job("工作二", "群組B", {"once": ["2026-12-26 11:00"]}),
            ]
            plan = core.plan_entries(
                jobs,
                ledger,
                {"群組A": 0, "群組B": 0},
                now_local=ctx["now_local"],
                start_from_occ=ctx["start_from_occ"],
                to_local=ctx["to_local"],
            )
            self.assertEqual([entry.chat for entry in plan], ["群組A", "群組B"])
            self.assertEqual([entry.job_name for entry in plan], ["工作一", "工作二"])

    def test_run_cycle_skips_past_job_without_touching_its_chat(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            cfg = {
                "timezone": "Asia/Hong_Kong",
                "min_lead_seconds": 120,
                "state_file": "state.json",
                "log_dir": "logs",
                "window": {},
                "_base_dir": base,
                "jobs": [
                    self._job("舊工作", "舊群組", {"once": ["2026-12-25 10:00"]}),
                    self._job("新工作", "新群組", {"once": ["2099-01-01 10:00"]}),
                ],
            }
            calls = {"select": [], "create": []}

            class FakeUI:
                def __init__(self, *_a, **_k):
                    pass

                def title(self):
                    return "Fake Telegram"

                def select_chat(self, chat, chat_type="any"):
                    calls["select"].append(chat)

                def count_pending(self):
                    return 0

                def create_scheduled(self, message, local_dt, expected_pending=0):
                    calls["create"].append((message, local_dt))
                    return {"verified": True, "pending_after": expected_pending + 1}

                def ensure_chat_view(self):
                    pass

                def close(self):
                    pass

            fake = types.ModuleType("tg_ui")
            fake.TelegramUI = FakeUI
            old = sys.modules.get("tg_ui")
            sys.modules["tg_ui"] = fake
            try:
                self.assertEqual(tg_sched.run_cycle(cfg), 0)
            finally:
                if old is None:
                    sys.modules.pop("tg_ui", None)
                else:
                    sys.modules["tg_ui"] = old
            self.assertEqual(calls["create"][0][1], datetime(2099, 1, 1, 10, 0))
            # Only the active job's chat is inspected/created; the past once job is
            # annotated in the log and never entered.
            self.assertEqual(calls["select"], ["新群組", "新群組"])
            log_text = (base / "logs" / "tg_sched.log").read_text(encoding="utf-8")
            self.assertIn("工作「舊工作」", log_text)
            self.assertIn("一次性時間已過", log_text)
            self.assertIn("先檢查各對話目前的排程數量", log_text)

    def test_run_cycle_finishes_first_chat_before_entering_second_chat(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            cfg = {
                "timezone": "Asia/Hong_Kong",
                "min_lead_seconds": 120,
                "state_file": "state.json",
                "log_dir": "logs",
                "window": {},
                "_base_dir": base,
                "jobs": [
                    self._job("工作一", "群組A", {"once": ["2099-01-01 10:00"]}),
                    self._job("工作二", "群組B", {"once": ["2099-01-01 11:00"]}),
                ],
            }
            events: list[tuple[str, str]] = []

            class FakeUI:
                def __init__(self, *_a, **_k):
                    pass

                def title(self):
                    return "Fake Telegram"

                def select_chat(self, chat, chat_type="any"):
                    events.append(("select", chat))

                def count_pending(self):
                    events.append(("count", ""))
                    return 0

                def create_scheduled(self, message, local_dt, expected_pending=0):
                    events.append(("create", local_dt.strftime("%Y-%m-%d %H:%M")))
                    return {"verified": True, "pending_after": expected_pending + 1}

                def ensure_chat_view(self):
                    pass

                def close(self):
                    pass

            fake = types.ModuleType("tg_ui")
            fake.TelegramUI = FakeUI
            old = sys.modules.get("tg_ui")
            old_sleep = tg_sched.time.sleep
            sys.modules["tg_ui"] = fake
            tg_sched.time.sleep = lambda _seconds: None
            try:
                self.assertEqual(tg_sched.run_cycle(cfg), 0)
            finally:
                tg_sched.time.sleep = old_sleep
                if old is None:
                    sys.modules.pop("tg_ui", None)
                else:
                    sys.modules["tg_ui"] = old
            self.assertEqual(
                events,
                [
                    ("select", "群組A"),
                    ("count", ""),
                    ("select", "群組A"),
                    ("create", "2099-01-01 10:00"),
                    ("select", "群組B"),
                    ("count", ""),
                    ("select", "群組B"),
                    ("create", "2099-01-01 11:00"),
                ],
            )
            ledger = core.Ledger(base / "state.json").load()
            self.assertEqual(len(ledger.future_entries(datetime(2026, 1, 1))), 2)


if __name__ == "__main__":
    unittest.main()
