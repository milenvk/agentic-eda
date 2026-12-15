"""The days of Chapter 4: the first day of a trip, counted from the day of the run.

The simulators' prices change with the calendar date and with the days of the week covered by
a trip (a Saturday night lowers a return fare), and the Booking agent refuses a date not after
today by its own clock. So no date of the chapter's gate or demo is written out: each is this
function's day, or a number of days or weeks after it, and a trip keeps its days of the week on
every run.
"""

from datetime import UTC, date, datetime, timedelta

WEEKS_AHEAD = 21
SUNDAY = 6  # the first day of a trip, as `date.weekday` numbers the days


def first_day(today: date | None = None) -> date:
    """The first day of a trip: the first Sunday at least `WEEKS_AHEAD` weeks from the day of
    the run, today in UTC where no day is given."""
    earliest = (today or datetime.now(UTC).date()) + timedelta(weeks=WEEKS_AHEAD)
    return earliest + timedelta(days=(SUNDAY - earliest.weekday()) % 7)
