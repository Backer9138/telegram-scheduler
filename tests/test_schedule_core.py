from __future__ import annotations

import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tg_schedule_core as core  # noqa: E402


def base_config() -> dict:
    return {
        "timezone": "Asia/Hong_Kong",
        "jobs": [
            {
                "name": "job-a",
                "chat": "測試群組",
                "chat_type": "群組",
                "message": "hello",
                "schedule": {"times": ["12:00"]},
                "max_pending": 100,
            }
        ],
    }


def make_entry(job_name: str, chat: str, dt: datetime, message: str = "hi", job_index: int = 0, chat_type: str = "群組"):
    sha = core.message_hash(message)
    return core.PlannedEntry(
        job_index=job_index,
        job_name=job_name,
        chat=chat,
        chat_type=chat_type,
        message=message,
        message_sha256=sha,
        occurrence_at=dt,
        scheduled_at_local=dt,
        key=core.Ledger.entry_key(chat, dt, sha),
    )


class TimeParsingTests(unittest.TestCase):
    def test_parse_time_string(self):
        self.assertEqual(core.parse_time_string("00:00"), 0)
        self.assertEqual(core.parse_time_string("9:05"), 9 * 60 + 5)
        self.assertEqual(core.parse_time_string("23:59"), 23 * 60 + 59)
        self.assertEqual(core.parse_time_string("24:00", allow_24=True), 24 * 60)
        for bad in ("24:00", "24:01", "12:60", "abc", "12", "12:5", 120, None):
            with self.assertRaises(core.ConfigError):
                core.parse_time_string(bad)

    def test_parse_event_datetime(self):
        self.assertEqual(core.parse_event_datetime("2027-01-01 09:30"), datetime(2027, 1, 1, 9, 30))
        self.assertEqual(core.parse_event_datetime({"at": "2027-01-01 09:30"}), datetime(2027, 1, 1, 9, 30))
        for bad in ("2027-01-01 09:30:01", "2027-01-01 09:30+08:00", "not-a-date", {"when": "2027-01-01 09:30"}):
            with self.assertRaises(core.ConfigError):
                core.parse_event_datetime(bad)

    def test_parse_schedule_times(self):
        parsed = core.parse_schedule(
            {
                "times": ["12:00", "00:00", "12:00"],
                "weekdays": ["mon", "Friday", "SUN"],
                "start_date": "2026-12-21",
                "end_date": "2027-01-01",
            }
        )
        self.assertEqual(parsed["type"], "times")
        self.assertEqual(parsed["times"], [0, 720])
        self.assertEqual(parsed["weekdays"], [0, 4, 6])
        self.assertEqual(parsed["start_date"].isoformat(), "2026-12-21")
        self.assertEqual(parsed["end_date"].isoformat(), "2027-01-01")

    def test_parse_schedule_times_validation(self):
        with self.assertRaises(core.ConfigError):
            core.parse_schedule({"times": ["12:00"], "once": "2027-01-01 09:00"})
        with self.assertRaises(core.ConfigError):
            core.parse_schedule({"times": []})
        with self.assertRaises(core.ConfigError):
            core.parse_schedule({"times": ["12:00"], "weekdays": ["monday-ish"]})
        with self.assertRaises(core.ConfigError):
            core.parse_schedule({"times": ["12:00"], "extra": 1})
        with self.assertRaises(core.ConfigError):
            core.parse_schedule({"times": ["12:00"], "start_date": "2027-01-02", "end_date": "2027-01-01"})

    def test_parse_schedule_interval(self):
        parsed = core.parse_schedule(
            {"interval": {"every_minutes": 30, "active_start": "09:00", "active_end": "24:00"}}
        )
        self.assertEqual(parsed["type"], "interval")
        self.assertEqual(parsed["every_minutes"], 30)
        self.assertEqual(parsed["active_start"], 540)
        self.assertEqual(parsed["active_end"], 1440)
        with self.assertRaises(core.ConfigError):
            core.parse_schedule({"interval": {"every_minutes": 30, "active_start": "18:00", "active_end": "09:00"}})
        with self.assertRaises(core.ConfigError):
            core.parse_schedule({"interval": {"every_minutes": 0, "active_start": "09:00", "active_end": "18:00"}})
        with self.assertRaises(core.ConfigError):
            core.parse_schedule({"interval": {"every_minutes": 30, "active_start": "09:00"}})

    def test_parse_schedule_once(self):
        parsed = core.parse_schedule({"once": ["2027-01-01 09:00", "2027-01-01 08:00"]})
        self.assertEqual(parsed["type"], "once")
        self.assertEqual(parsed["times"], [datetime(2027, 1, 1, 8), datetime(2027, 1, 1, 9)])
        parsed_at = core.parse_schedule({"at": "2027-01-01 09:00"})
        self.assertEqual(parsed_at["times"], [datetime(2027, 1, 1, 9)])

    def test_schedule_text(self):
        self.assertIn("12:00", core.schedule_text(core.parse_schedule({"times": ["12:00"]})))
        self.assertIn("每 30 分鐘", core.schedule_text(
            core.parse_schedule({"interval": {"every_minutes": 30, "active_start": "09:00", "active_end": "18:00"}})
        ))
        self.assertIn("一次", core.schedule_text(core.parse_schedule({"at": "2027-01-01 09:00"})))


class ExpansionTests(unittest.TestCase):
    def test_daily_expansion(self):
        schedule = core.parse_schedule({"times": ["00:00", "12:00"]})
        out = list(core.expand_occurrences(schedule, datetime(2026, 12, 21, 3, 0), max_count=3))
        self.assertEqual(
            out,
            [
                datetime(2026, 12, 21, 12, 0),
                datetime(2026, 12, 22, 0, 0),
                datetime(2026, 12, 22, 12, 0),
            ],
        )

    def test_weekday_expansion(self):
        schedule = core.parse_schedule({"times": ["09:00"], "weekdays": ["mon", "wed"]})
        out = list(core.expand_occurrences(schedule, datetime(2026, 12, 21, 0, 0), max_count=3))
        self.assertEqual(
            out,
            [
                datetime(2026, 12, 21, 9, 0),
                datetime(2026, 12, 23, 9, 0),
                datetime(2026, 12, 28, 9, 0),
            ],
        )

    def test_start_and_end_date(self):
        schedule = core.parse_schedule(
            {"times": ["00:00", "12:00"], "start_date": "2026-12-24", "end_date": "2026-12-25"}
        )
        out = list(core.expand_occurrences(schedule, datetime(2026, 12, 20, 0, 0)))
        self.assertEqual(
            out,
            [
                datetime(2026, 12, 24, 0, 0),
                datetime(2026, 12, 24, 12, 0),
                datetime(2026, 12, 25, 0, 0),
                datetime(2026, 12, 25, 12, 0),
            ],
        )
        out2 = list(core.expand_occurrences(schedule, datetime(2026, 12, 24, 3, 0)))
        self.assertEqual(out2[0], datetime(2026, 12, 24, 12, 0))

    def test_interval_expansion(self):
        schedule = core.parse_schedule(
            {"interval": {"every_minutes": 30, "active_start": "09:00", "active_end": "10:00"}}
        )
        out = list(core.expand_occurrences(schedule, datetime(2026, 12, 21, 0, 0), max_count=4))
        self.assertEqual(
            out,
            [
                datetime(2026, 12, 21, 9, 0),
                datetime(2026, 12, 21, 9, 30),
                datetime(2026, 12, 22, 9, 0),
                datetime(2026, 12, 22, 9, 30),
            ],
        )
        out2 = list(core.expand_occurrences(schedule, datetime(2026, 12, 21, 9, 40), max_count=1))
        self.assertEqual(out2, [datetime(2026, 12, 22, 9, 0)])

    def test_once_expansion_skips_past(self):
        schedule = core.parse_schedule({"once": ["2026-12-20 09:00", "2026-12-22 09:00"]})
        out = list(core.expand_occurrences(schedule, datetime(2026, 12, 21, 0, 0)))
        self.assertEqual(out, [datetime(2026, 12, 22, 9, 0)])


class MessageTests(unittest.TestCase):
    def test_validate_message_length_units(self):
        self.assertEqual(core.validate_message("ok"), "ok")
        self.assertEqual(core.validate_message("a" * 4096), "a" * 4096)
        with self.assertRaises(core.ConfigError):
            core.validate_message("a" * 4097)
        core.validate_message("😀" * 2048)  # 2048 emoji = 4096 UTF-16 units
        with self.assertRaises(core.ConfigError):
            core.validate_message("😀" * 2049)
        with self.assertRaises(core.ConfigError):
            core.validate_message("   \n\t ")
        with self.assertRaises(core.ConfigError):
            core.validate_message(123)  # type: ignore[arg-type]


class ConfigTests(unittest.TestCase):
    def test_defaults_and_normalization(self):
        cfg = core.prepare_config(base_config(), ".")
        self.assertEqual(cfg["timezone"], "Asia/Hong_Kong")
        self.assertEqual(cfg["window"], {"x": 100, "y": 100, "width": 1500, "height": 1000, "restore": True})
        self.assertEqual(cfg["min_lead_seconds"], 120)
        self.assertEqual(cfg["watch_interval_seconds"], 300)
        self.assertEqual(cfg["state_file"], "state.json")
        self.assertEqual(cfg["log_dir"], "logs")
        job = cfg["jobs"][0]
        self.assertEqual(job["name"], "job-a")
        self.assertEqual(job["chat"], "測試群組")
        self.assertEqual(job["chat_type"], "群組")
        self.assertEqual(job["max_pending"], 100)
        self.assertEqual(job["message_sha256"], core.message_hash("hello"))

    def test_minimal_defaults(self):
        raw = {
            "jobs": [
                {"chat": "G", "message": "hi", "schedule": {"times": ["12:00"]}}
            ]
        }
        cfg = core.prepare_config(raw, ".")
        self.assertIsNone(cfg["timezone"])
        self.assertEqual(cfg["jobs"][0]["name"], "job-1")
        self.assertEqual(cfg["jobs"][0]["chat_type"], "any")

    def test_message_file_relative_and_newlines(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            (tmp_path / "msg.txt").write_bytes(
                b"\xef\xbb\xbf" + "第一行\r\n第二行\r\n\r\n".encode("utf-8")
            )
            raw = base_config()
            del raw["jobs"][0]["message"]
            raw["jobs"][0]["message_file"] = "msg.txt"
            cfg = core.prepare_config(raw, tmp_path)
            self.assertEqual(cfg["jobs"][0]["message"], "第一行\n第二行")

    def test_config_validation_errors(self):
        with self.assertRaises(core.ConfigError):
            core.prepare_config({"jobs": "not-a-list"}, ".")
        with self.assertRaises(core.ConfigError):
            core.prepare_config({"jobs": []}, ".")

        raw = base_config()
        raw["unknown"] = 1
        with self.assertRaises(core.ConfigError):
            core.prepare_config(raw, ".")

        raw = base_config()
        raw["window"] = {"width": 1200, "height": 800}
        self.assertEqual(core.prepare_config(raw, ".")["window"]["width"], 1200)
        raw["window"] = {"width": 1199, "height": 800}
        with self.assertRaises(core.ConfigError):
            core.prepare_config(raw, ".")

        raw = base_config()
        raw["timezone"] = "Invalid/Zone"
        with self.assertRaises(core.ConfigError):
            core.prepare_config(raw, ".")

        raw = base_config()
        raw["jobs"][0]["chat_type"] = "不存在的類型"
        with self.assertRaises(core.ConfigError):
            core.prepare_config(raw, ".")

        raw = base_config()
        raw["jobs"][0]["message_file"] = "x.txt"
        with self.assertRaises(core.ConfigError):
            core.prepare_config(raw, ".")

        raw = base_config()
        del raw["jobs"][0]["message"]
        with self.assertRaises(core.ConfigError):
            core.prepare_config(raw, ".")

        raw = base_config()
        del raw["jobs"][0]["schedule"]
        with self.assertRaises(core.ConfigError):
            core.prepare_config(raw, ".")

        raw = base_config()
        raw["jobs"][0]["max_pending"] = 101
        with self.assertRaises(core.ConfigError):
            core.prepare_config(raw, ".")

        raw = base_config()
        raw["jobs"][0]["unknown"] = 1
        with self.assertRaises(core.ConfigError):
            core.prepare_config(raw, ".")

    def test_load_config_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            with self.assertRaises(core.ConfigError):
                core.load_config(tmp_path / "missing.json")
            bad = tmp_path / "bad.json"
            bad.write_text("{not json", encoding="utf-8")
            with self.assertRaises(core.ConfigError):
                core.load_config(bad)
            good = tmp_path / "good.json"
            raw = base_config()
            raw["jobs"][0]["message_file"] = "m.txt"
            del raw["jobs"][0]["message"]
            (tmp_path / "m.txt").write_text("file message\n", encoding="utf-8")
            good.write_text(json.dumps(raw), encoding="utf-8")
            cfg = core.load_config(good)
            self.assertEqual(cfg["jobs"][0]["message"], "file message")


class LedgerTests(unittest.TestCase):
    def test_save_load_mark_future_prune(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "state.json"
            ledger = core.Ledger(path).load()
            self.assertEqual(ledger.entries, {})
            now = datetime(2026, 12, 21, 3, 0)
            e1 = make_entry("job-a", "G", datetime(2026, 12, 21, 12, 0))
            e2 = make_entry("job-a", "G", datetime(2026, 12, 25, 12, 0))
            e3 = make_entry("job-b", "G", datetime(2026, 12, 21, 6, 0), message="other")
            ledger.mark_scheduled(e1, verified=True, tz_name="Asia/Hong_Kong")
            ledger.mark_scheduled(e2, verified=False, tz_name=None)
            ledger.mark_scheduled(e3, verified=True, tz_name="Asia/Hong_Kong")
            self.assertTrue(ledger.is_scheduled(e1.key))
            self.assertEqual(ledger.count_future_by_job("G", "job-a", now), 2)
            self.assertEqual(ledger.count_future_by_job("G", "job-b", now), 1)
            future = ledger.future_entries(now)
            self.assertEqual([row["scheduled_dt"] for row in future], [datetime(2026, 12, 21, 6, 0), datetime(2026, 12, 21, 12, 0), datetime(2026, 12, 25, 12, 0)])
            self.assertEqual(future[0]["key"], e3.key)

            loaded = core.Ledger(path).load()
            self.assertEqual(set(loaded.entries), {e1.key, e2.key, e3.key})
            self.assertTrue(loaded.entries[e1.key]["verified"])
            self.assertFalse(loaded.entries[e2.key]["verified"])
            self.assertNotIn("secret", path.read_text(encoding="utf-8"))
            self.assertEqual(sorted(p.name for p in Path(tmp).iterdir()), ["state.json"])

            # prune: entries older than 30 days before now are removed
            old = make_entry("job-a", "G", datetime(2026, 10, 1, 12, 0))
            loaded.mark_scheduled(old, verified=True, tz_name=None)
            loaded.prune(now, keep_days=30)
            self.assertNotIn(old.key, loaded.entries)
            self.assertIn(e2.key, loaded.entries)

    def test_entry_key_format(self):
        sha = core.message_hash("hello")
        key = core.Ledger.entry_key("群組", datetime(2026, 12, 21, 12, 0), sha)
        parts = key.split("\x1f")
        self.assertEqual(parts, ["群組", "2026-12-21T12:00:00", sha[:16]])


class TimeContextTests(unittest.TestCase):
    def test_time_context_with_timezone(self):
        cfg = {"timezone": "Asia/Hong_Kong", "min_lead_seconds": 120}
        now_utc = datetime(2026, 12, 20, 18, 0, tzinfo=timezone.utc)
        ctx = core.compute_time_context(cfg, now_utc)
        self.assertEqual(ctx["now_in_schedule_tz"], datetime(2026, 12, 21, 2, 0))
        self.assertEqual(ctx["start_from_occ"], datetime(2026, 12, 21, 2, 2))
        maybe = datetime(2026, 12, 21, 12, 0)
        expected = maybe.replace(tzinfo=ZoneInfo("Asia/Hong_Kong")).astimezone().replace(tzinfo=None)
        self.assertEqual(ctx["to_local"](maybe), expected)
        self.assertEqual(ctx["now_local"], now_utc.astimezone().replace(tzinfo=None))

    def test_time_context_without_timezone(self):
        cfg = {"timezone": None, "min_lead_seconds": 120}
        now_utc = datetime(2026, 12, 20, 18, 0, tzinfo=timezone.utc)
        ctx = core.compute_time_context(cfg, now_utc)
        self.assertEqual(ctx["now_in_schedule_tz"], ctx["now_local"])
        self.assertEqual(ctx["start_from_occ"], ctx["now_local"] + timedelta(seconds=120))
        sample = datetime(2026, 12, 21, 12, 0)
        self.assertIs(ctx["to_local"](sample), sample)


class PlanTests(unittest.TestCase):
    def test_global_capacity_and_ordering(self):
        jobs = [
            {"name": "A", "chat": "G1", "chat_type": "群組", "message": "m1",
             "message_sha256": core.message_hash("m1"),
             "schedule": core.parse_schedule({"times": ["12:00"]}), "max_pending": 100},
            {"name": "B", "chat": "G1", "chat_type": "群組", "message": "m2",
             "message_sha256": core.message_hash("m2"),
             "schedule": core.parse_schedule({"times": ["00:00"]}), "max_pending": 100},
        ]
        ledger = core.Ledger("unused.json")
        plan = core.plan_entries(
            jobs,
            ledger,
            {"G1": 98},
            now_local=datetime(2026, 12, 21, 3, 5),
            start_from_occ=datetime(2026, 12, 21, 3, 7),
            to_local=lambda dt: dt,
        )
        self.assertEqual([(e.job_name, e.scheduled_at_local) for e in plan],
                         [("A", datetime(2026, 12, 21, 12, 0)), ("B", datetime(2026, 12, 22, 0, 0))])

    def test_per_job_max_pending_and_ledger_skip(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "state.json"
            ledger = core.Ledger(path).load()
            jobs = [
                {"name": "A", "chat": "G1", "chat_type": "群組", "message": "m1",
                 "message_sha256": core.message_hash("m1"),
                 "schedule": core.parse_schedule({"times": ["12:00"]}), "max_pending": 2},
                {"name": "B", "chat": "G1", "chat_type": "群組", "message": "m2",
                 "message_sha256": core.message_hash("m2"),
                 "schedule": core.parse_schedule({"times": ["00:00"]}), "max_pending": 10},
            ]
            now = datetime(2026, 12, 21, 3, 0)
            kwargs = dict(
                now_local=now,
                start_from_occ=datetime(2026, 12, 21, 3, 2),
                to_local=lambda dt: dt,
            )
            plan = core.plan_entries(jobs, ledger, {"G1": 0}, **kwargs)
            a_entries = [e for e in plan if e.job_name == "A"]
            self.assertEqual(len(a_entries), 2)
            self.assertEqual(a_entries[0].scheduled_at_local, datetime(2026, 12, 21, 12, 0))
            self.assertEqual(a_entries[1].scheduled_at_local, datetime(2026, 12, 22, 12, 0))

            # Mark the first two A entries as scheduled; A should no longer be planned.
            for e in a_entries:
                ledger.mark_scheduled(e, verified=True, tz_name=None)
            plan2 = core.plan_entries(jobs, ledger, {"G1": 2}, **kwargs)
            self.assertFalse(any(e.job_name == "A" for e in plan2))
            self.assertTrue(any(e.job_name == "B" for e in plan2))

            # --force ignores the ledger but still obeys max_pending.
            plan3 = core.plan_entries(jobs, ledger, {"G1": 2}, force=True, **kwargs)
            self.assertEqual(len([e for e in plan3 if e.job_name == "A"]), 2)
            self.assertIn(a_entries[0].key, {e.key for e in plan3})

    def test_capacity_zero_and_multiple_chats(self):
        jobs = [
            {"name": "A", "chat": "G1", "chat_type": "群組", "message": "m1",
             "message_sha256": core.message_hash("m1"),
             "schedule": core.parse_schedule({"times": ["12:00"]}), "max_pending": 100},
            {"name": "B", "chat": "G2", "chat_type": "群組", "message": "m2",
             "message_sha256": core.message_hash("m2"),
             "schedule": core.parse_schedule({"times": ["12:00"]}), "max_pending": 100},
        ]
        ledger = core.Ledger("unused.json")
        kwargs = dict(now_local=datetime(2026, 12, 21, 3, 0),
                      start_from_occ=datetime(2026, 12, 21, 3, 2), to_local=lambda dt: dt)
        self.assertEqual(core.plan_entries(jobs, ledger, {"G1": 100, "G2": 100}, **kwargs), [])
        plan = core.plan_entries(jobs, ledger, {"G1": 99, "G2": 99}, **kwargs)
        self.assertEqual(sorted(e.chat for e in plan), ["G1", "G2"])

    def test_min_lead_and_timezone(self):
        cfg = {"timezone": "Asia/Hong_Kong", "min_lead_seconds": 120}
        now_utc = datetime(2026, 12, 21, 3, 59, tzinfo=timezone.utc)  # 11:59 HKT
        ctx = core.compute_time_context(cfg, now_utc)
        job = {"name": "A", "chat": "G", "chat_type": "群組", "message": "m",
               "message_sha256": core.message_hash("m"),
               "schedule": core.parse_schedule({"times": ["00:00", "12:00"]}), "max_pending": 2}
        plan = core.plan_entries([job], core.Ledger("unused.json"), {"G": 0},
                                 now_local=ctx["now_local"],
                                 start_from_occ=ctx["start_from_occ"],
                                 to_local=ctx["to_local"])
        expected = [ctx["to_local"](datetime(2026, 12, 22, 0, 0)),
                    ctx["to_local"](datetime(2026, 12, 22, 12, 0))]
        self.assertEqual([e.scheduled_at_local for e in plan], expected)

    def test_preview_occurrences_marks_ledger(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = core.Ledger(Path(tmp) / "state.json").load()
            job = {"name": "A", "chat": "G", "chat_type": "群組", "message": "m",
                   "message_sha256": core.message_hash("m"),
                   "schedule": core.parse_schedule({"times": ["12:00"]}), "max_pending": 5}
            first = make_entry("A", "G", datetime(2026, 12, 21, 12, 0), message="m")
            ledger.mark_scheduled(first, verified=True, tz_name=None)
            rows = core.preview_occurrences(
                job,
                start_from_occ=datetime(2026, 12, 21, 3, 2),
                to_local=lambda dt: dt,
                ledger=ledger,
                limit=3,
            )
            self.assertEqual([r[1] for r in rows], [
                datetime(2026, 12, 21, 12, 0),
                datetime(2026, 12, 22, 12, 0),
                datetime(2026, 12, 23, 12, 0),
            ])
            self.assertEqual([r[2] for r in rows], [True, False, False])


if __name__ == "__main__":
    unittest.main()
