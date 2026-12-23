import unittest

from tg_sched_gui import (
    build_schedule_raw,
    describe_schedule_raw,
    make_default_job,
    split_event_list,
    split_time_list,
)
from tg_schedule_core import ConfigError, parse_schedule, schedule_text


class GuiHelperTests(unittest.TestCase):
    def test_split_time_list(self):
        self.assertEqual(split_time_list("00:00, 12:00；03:30"), ["00:00", "12:00", "03:30"])
        self.assertEqual(split_time_list("  "), [])
        self.assertEqual(split_time_list("09:00\n21:00"), ["09:00", "21:00"])

    def test_split_event_list(self):
        self.assertEqual(
            split_event_list("2026-12-24 12:00; 2026-12-25 00:00"),
            ["2026-12-24 12:00", "2026-12-25 00:00"],
        )
        self.assertEqual(split_event_list("  "), [])

    def test_times_schedule_with_weekdays_and_dates(self):
        raw = build_schedule_raw(
            "times",
            times_text="00:00, 12:00",
            use_weekdays=True,
            weekday_codes=["mon", "fri"],
            start_date="2026-12-20",
            end_date="2027-01-31",
        )
        self.assertEqual(
            raw,
            {
                "times": ["00:00", "12:00"],
                "weekdays": ["mon", "fri"],
                "start_date": "2026-12-20",
                "end_date": "2027-01-31",
            },
        )
        normalized = parse_schedule(raw)
        self.assertEqual(normalized["type"], "times")
        self.assertEqual(normalized["weekdays"], [0, 4])
        self.assertIn("12:00", schedule_text(normalized))

    def test_times_requires_time_and_weekday(self):
        with self.assertRaises(ConfigError):
            build_schedule_raw("times", times_text=" , ")
        with self.assertRaises(ConfigError):
            build_schedule_raw("times", times_text="12:00", use_weekdays=True, weekday_codes=[])
        with self.assertRaises(ConfigError):
            build_schedule_raw("times", times_text="25:00")

    def test_interval_schedule(self):
        raw = build_schedule_raw(
            "interval",
            every_minutes="45",
            active_start="08:00",
            active_end="24:00",
            start_date="2026-12-24",
        )
        self.assertEqual(
            raw,
            {
                "interval": {"every_minutes": 45, "active_start": "08:00", "active_end": "24:00"},
                "start_date": "2026-12-24",
            },
        )
        self.assertEqual(parse_schedule(raw)["every_minutes"], 45)

    def test_interval_invalid(self):
        with self.assertRaises(ConfigError):
            build_schedule_raw("interval", every_minutes="abc", active_start="08:00", active_end="20:00")
        with self.assertRaises(ConfigError):
            build_schedule_raw("interval", every_minutes="30", active_start="20:00", active_end="08:00")

    def test_once_single_and_multiple(self):
        raw = build_schedule_raw("once", once_text="2026-12-24 03:00")
        self.assertEqual(raw, {"once": "2026-12-24 03:00"})
        multi = build_schedule_raw("once", once_text="2026-12-24 03:00；2026-12-25 00:00")
        self.assertEqual(multi, {"once": ["2026-12-24 03:00", "2026-12-25 00:00"]})
        with self.assertRaises(ConfigError):
            build_schedule_raw("once", once_text="")

    def test_describe_and_default_job(self):
        self.assertEqual(describe_schedule_raw({"once": "2026-12-24 03:00"}), "一次：2026-12-24 03:00")
        self.assertIn("無效", describe_schedule_raw({"times": []}))
        job = make_default_job(2)
        self.assertEqual(job["name"], "job-2")
        self.assertEqual(job["schedule"], {"times": ["12:00"]})
        self.assertEqual(job["max_pending"], 100)


if __name__ == "__main__":
    unittest.main()
