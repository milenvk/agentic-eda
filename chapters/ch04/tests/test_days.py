"""The chapter's days, counted from the day of the run: the first day of a trip is the first
Sunday at least 21 weeks ahead, so that a trip keeps its days of the week on every run.

The tests fix the day of a run, to test the computing: no other file of the chapter writes a
date out.
"""

from datetime import UTC, date, datetime, timedelta

import days


def test_the_first_day_is_the_first_sunday_at_least_21_weeks_ahead():
    monday = date(2026, 12, 14)
    first = days.first_day(monday)
    assert first.weekday() == 6
    assert timedelta(weeks=21) <= first - monday < timedelta(weeks=22)
    assert first == date(2027, 5, 16)


def test_a_run_on_a_sunday_starts_its_trips_21_weeks_later_to_the_day():
    sunday = date(2026, 12, 20)
    assert days.first_day(sunday) == sunday + timedelta(weeks=21)


def test_every_day_of_a_week_of_runs_gives_a_sunday_within_the_week_after_21_weeks():
    for n in range(7):
        run = date(2026, 12, 14) + timedelta(days=n)
        first = days.first_day(run)
        assert first.weekday() == 6, run
        assert timedelta(weeks=21) <= first - run < timedelta(weeks=22), run


def test_with_no_day_given_the_day_of_the_run_is_todays_in_utc():
    today = datetime.now(UTC).date()
    assert days.first_day() in (days.first_day(today), days.first_day(today + timedelta(days=1)))
