"""`next_occurrence` van Automatische scans (features/scan_schedules/services/timing.py).

Tijden op de klok van Europe/Amsterdam; zomertijd 2026 begint zondag 29 maart, wintertijd
zondag 25 oktober; zomertijd 2027 begint zondag 28 maart.
"""
import unittest
from datetime import date, datetime, timezone

from app.features.scan_schedules.services.timing import (
    biweekly_anchor,
    is_valid_time,
    next_occurrence,
)


def utc(*args) -> datetime:
    return datetime(*args, tzinfo=timezone.utc)


class WeeklyTests(unittest.TestCase):
    def nxt(self, after, weekday=0, time_of_day="06:00"):
        return next_occurrence("weekly", weekday, None, time_of_day, None, after)

    def test_next_monday_in_winter(self):
        # zondag 13 dec 13:00 → maandag 14 dec 06:00 CET = 05:00 UTC
        self.assertEqual(self.nxt(utc(2026, 12, 13, 12)), utc(2026, 12, 14, 5))

    def test_same_day_before_and_after_time(self):
        self.assertEqual(self.nxt(utc(2026, 12, 14, 4, 59)), utc(2026, 12, 14, 5))
        # strikt later: precies op het moment → volgende week
        self.assertEqual(self.nxt(utc(2026, 12, 14, 5)), utc(2026, 12, 21, 5))

    def test_quarter_hours(self):
        self.assertEqual(self.nxt(utc(2026, 12, 13), weekday=2, time_of_day="23:45"), utc(2026, 12, 16, 22, 45))

    def test_spring_forward_keeps_clock_time(self):
        self.assertEqual(self.nxt(utc(2026, 3, 22)), utc(2026, 3, 23, 5))   # CET
        self.assertEqual(self.nxt(utc(2026, 3, 24)), utc(2026, 3, 30, 4))   # CEST

    def test_fall_back_keeps_clock_time(self):
        self.assertEqual(self.nxt(utc(2026, 10, 18)), utc(2026, 10, 19, 4))  # CEST
        self.assertEqual(self.nxt(utc(2026, 10, 20)), utc(2026, 10, 26, 5))  # CET

    def test_missing_hour_on_transition_day(self):
        # zondag 29 maart 02:30 bestaat niet; het wordt 03:30 CEST = 01:30 UTC
        self.assertEqual(self.nxt(utc(2026, 3, 28), weekday=6, time_of_day="02:30"), utc(2026, 3, 29, 1, 30))

    def test_naive_after_counts_as_utc(self):
        self.assertEqual(self.nxt(datetime(2026, 12, 13, 12)), utc(2026, 12, 14, 5))

    def test_requires_weekday(self):
        with self.assertRaises(ValueError):
            next_occurrence("weekly", None, 1, "06:00", None, utc(2026, 12, 13))


class BiweeklyTests(unittest.TestCase):
    def nxt(self, after, anchor=date(2026, 12, 14), weekday=0):
        return next_occurrence("biweekly", weekday, None, "06:00", anchor, after)

    def test_every_other_week_from_anchor(self):
        self.assertEqual(self.nxt(utc(2026, 12, 13)), utc(2026, 12, 14, 5))
        self.assertEqual(self.nxt(utc(2026, 12, 14, 5)), utc(2026, 12, 28, 5))
        self.assertEqual(self.nxt(utc(2026, 12, 20)), utc(2026, 12, 28, 5))
        self.assertEqual(self.nxt(utc(2026, 12, 28, 5)), utc(2027, 1, 11, 5))

    def test_anchor_in_the_future(self):
        self.assertEqual(self.nxt(utc(2026, 12, 15), anchor=date(2026, 12, 28)), utc(2026, 12, 28, 5))
        self.assertEqual(self.nxt(utc(2026, 12, 1), anchor=date(2026, 12, 28)), utc(2026, 12, 14, 5))

    def test_weekday_other_than_anchor_day_uses_anchor_week(self):
        self.assertEqual(self.nxt(utc(2026, 12, 15), weekday=2), utc(2026, 12, 16, 5))
        self.assertEqual(self.nxt(utc(2026, 12, 17), weekday=2), utc(2026, 12, 30, 5))

    def test_over_spring_forward(self):
        # anker ma 16 maart; 30 maart is twee weken later en dan zomertijd
        self.assertEqual(self.nxt(utc(2026, 3, 16, 6), anchor=date(2026, 3, 16)), utc(2026, 3, 30, 4))

    def test_without_anchor_behaves_weekly(self):
        self.assertEqual(self.nxt(utc(2026, 12, 15), anchor=None), utc(2026, 12, 21, 5))

    def test_anchor_is_first_weekly_occurrence(self):
        self.assertEqual(biweekly_anchor(0, "06:00", utc(2026, 12, 15, 12)), date(2026, 12, 21))
        self.assertEqual(biweekly_anchor(1, "06:00", utc(2026, 12, 15, 4)), date(2026, 12, 15))


class MonthlyTests(unittest.TestCase):
    def nxt(self, after, day=2, time_of_day="06:00"):
        return next_occurrence("monthly", None, day, time_of_day, None, after)

    def test_this_month_or_next(self):
        self.assertEqual(self.nxt(utc(2026, 11, 1)), utc(2026, 11, 2, 5))
        self.assertEqual(self.nxt(utc(2026, 11, 2, 5)), utc(2026, 12, 2, 5))

    def test_over_year_end(self):
        self.assertEqual(self.nxt(utc(2026, 12, 20)), utc(2027, 1, 2, 5))

    def test_day_28_in_february_and_into_summer_time(self):
        self.assertEqual(self.nxt(utc(2027, 2, 27), day=28), utc(2027, 2, 28, 5))
        # 28 maart 2027 is de dag van de zomertijd: 06:00 CEST = 04:00 UTC
        self.assertEqual(self.nxt(utc(2027, 2, 28, 5), day=28), utc(2027, 3, 28, 4))

    def test_day_must_be_1_to_28(self):
        for day in (None, 0, 29, 31):
            with self.assertRaises(ValueError):
                self.nxt(utc(2026, 12, 1), day=day)


class QuarterlyTests(unittest.TestCase):
    def nxt(self, after, day=1):
        return next_occurrence("quarterly", None, day, "06:00", None, after)

    def test_quarter_months(self):
        self.assertEqual(self.nxt(utc(2026, 12, 15)), utc(2027, 1, 1, 5))
        self.assertEqual(self.nxt(utc(2026, 11, 1)), utc(2027, 1, 1, 5))
        self.assertEqual(self.nxt(utc(2027, 1, 1, 5)), utc(2027, 4, 1, 4))   # april: CEST
        self.assertEqual(self.nxt(utc(2027, 2, 10)), utc(2027, 4, 1, 4))
        self.assertEqual(self.nxt(utc(2026, 10, 1, 3)), utc(2026, 10, 1, 4))  # nog dezelfde dag
        self.assertEqual(self.nxt(utc(2026, 7, 29), day=28), utc(2026, 10, 28, 5))  # na wintertijd

    def test_unknown_cadence(self):
        with self.assertRaises(ValueError):
            next_occurrence("daily", 0, None, "06:00", None, utc(2026, 12, 1))


class TimeFormatTests(unittest.TestCase):
    def test_valid_times(self):
        for value in ("00:00", "06:15", "12:30", "23:45"):
            self.assertTrue(is_valid_time(value), value)
        for value in ("6:00", "06:10", "24:00", "06:00:00", "", None, "aa:bb"):
            self.assertFalse(is_valid_time(value), value)


if __name__ == "__main__":
    unittest.main()
