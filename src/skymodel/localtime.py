"""Local civil time for the sky model: US Eastern offsets and the 2026-2030 DST rule.

The app converts the clock the user reads -- a wall-clock date and time at the
Beacon, NY observing site -- into the UTC (== UT1, by the ``DUT1 = 0.0``
policy of :mod:`skymodel.timeutils`) Julian date the sky model wants.  This
module holds the calendar half of that conversion: the US Eastern offsets,
the daylight-saving-time window, and the local-to-JD step.  The astronomy
half stays in :mod:`skymodel.timeutils`; nothing here touches an ephemeris.

The DST rule is a **project convention, not an oracle result**.  Skyfield
carries no timezone database (docs/ACCURACY.md: the US DST rule for
2026-2030 is rule-based, and correctness rests on the rule and the committed
transition vectors), so this module derives every transition from the rule
itself -- never from a pasted table of instants -- with pure calendar
arithmetic (:mod:`datetime` dates only, no ``zoneinfo``/``pytz``/``tzdata``
and no network):

    DST applies from 02:00 local wall-clock time on the second Sunday of
    March to 02:00 local wall-clock time on the first Sunday of November,
    and only for the years 2026 through 2030.  Every other date -- inside
    or outside that year range -- uses the base offset with DST off.

Both transition hours are ambiguous or missing on the wall clock, and each is
resolved by a stated policy whose error is bounded and named, the way
:mod:`skymodel.timeutils` documents its ``DUT1 = 0.0`` policy:

* **Fall-back fold (first Sunday of November, 01:00-02:00 local).**  The wall
  clock shows this hour twice: once while DST is still in effect (the earlier
  instant) and once after the clocks have turned back (the later instant).
  Policy: **earliest reading, DST side** -- a local time in the fold is read
  with the DST offset (:data:`DST_OFFSET_HOURS`, -4), i.e. as the earlier of
  the two instants.  The error this buys: a wall-clock time on the standard
  side of the fold is placed up to one hour early -- 15 degrees of hour
  angle -- instead of the later instant the caller may have meant.  The
  error is bounded by the one-hour width of the fold, and the app prints the
  offset and DST state it applied, so the choice is visible on screen.

* **Spring-forward gap (second Sunday of March, 02:00-03:00 local).**  The
  wall clock skips this hour: no instant carries it.  Policy: a local time in
  ``[02:00, 03:00)`` on the start Sunday is treated as **DST** (offset -4).
  The error this buys: the converted instant lands up to one hour before the
  spring-forward, at a moment when the true local clock read one hour less
  (01:00-02:00 standard).  Again bounded by the one-hour width of the gap.

Both policies buy an error of at most one hour, and only on the two Sundays
where the rule says the wall clock is ambiguous or missing an hour; every
other conversion is exact to the second.
"""

from __future__ import annotations

import math
from datetime import date, datetime, timedelta
from typing import TYPE_CHECKING

from skymodel import timeutils

if TYPE_CHECKING:
    from collections.abc import Sequence

__all__ = [
    "DST_FIRST_YEAR",
    "DST_LAST_YEAR",
    "DST_OFFSET_HOURS",
    "TRANSITION_LOCAL_HOUR",
    "US_EASTERN_STANDARD_OFFSET_HOURS",
    "first_sunday_of_november",
    "is_dst",
    "jd_from_local",
    "second_sunday_of_march",
    "us_eastern_offset_hours",
]

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

#: US Eastern offset from UTC when DST is off, in hours (EST = UTC-5).  This
#: is also the value the app falls back to outside the 2026-2030 rule.
US_EASTERN_STANDARD_OFFSET_HOURS = -5.0

#: US Eastern offset from UTC while DST is on, in hours (EDT = UTC-4), one
#: hour ahead of :data:`US_EASTERN_STANDARD_OFFSET_HOURS`.
DST_OFFSET_HOURS = -4.0

#: First year the DST rule applies.  Years outside ``[DST_FIRST_YEAR,
#: DST_LAST_YEAR]`` never get DST, inside or outside the model's 1900-2050
#: window.
DST_FIRST_YEAR = 2026

#: Last year the DST rule applies (see :data:`DST_FIRST_YEAR`).
DST_LAST_YEAR = 2030

#: Local hour at which both DST transitions happen: 02:00 local on the second
#: Sunday of March (spring forward) and 02:00 local on the first Sunday of
#: November (fall back).
TRANSITION_LOCAL_HOUR = 2

#: ``date.weekday()`` value for Sunday (Monday is 0), used by the nth-Sunday
#: arithmetic below.
_SUNDAY_WEEKDAY = 6


# ---------------------------------------------------------------------------
# Calendar helpers: the nth Sunday of a month
# ---------------------------------------------------------------------------


def _nth_sunday(year: int, month: int, count: int) -> date:
    """Date of the *count*-th Sunday of ``month`` in *year*, by calendar arithmetic.

    Pure :mod:`datetime` arithmetic: step from the first of the month to its
    first Sunday, then add whole weeks.  No timezone database is involved,
    because the rule the DST window is built from is defined on the wall
    clock, not on any instant.
    """
    first = date(year, month, 1)
    days_to_first_sunday = (_SUNDAY_WEEKDAY - first.weekday()) % 7
    return first + timedelta(days=days_to_first_sunday + 7 * (count - 1))


def _checked_year(name: str, year: object) -> int:
    """Return *year* as an int inside :mod:`datetime`'s calendar range, named on error."""
    if isinstance(year, bool) or not isinstance(year, int):
        raise TypeError(f"{name}: year must be an int, got {type(year).__name__}")
    if not 1 <= year <= 9999:
        raise ValueError(f"{name}: year {year} is outside the supported calendar range 1-9999")
    return year


def _checked_int(name: str, kind: str, value: object, low: int, high: int) -> int:
    """Return *value* as an int inside ``[low, high]``, naming the field on error."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{name}: {kind} must be an int, got {type(value).__name__}")
    if not low <= value <= high:
        raise ValueError(f"{name}: {kind} {value} is outside {low}-{high}")
    return value


def _checked_day(name: str, year: int, month: int, day: int) -> None:
    """Refuse a ``(year, month, day)`` triple that is not a real calendar date."""
    try:
        date(year, month, day)
    except ValueError as exc:
        raise ValueError(f"{name}: {year}-{month}-{day} is not a valid calendar date") from exc


def _checked_fields(
    name: str, year: object, month: object, day: object, hour: object
) -> tuple[int, int, int, int]:
    """Validate ``(year, month, day, hour)`` as a wall-clock reading to the hour."""
    year = _checked_year(name, year)
    month = _checked_int(name, "month", month, 1, 12)
    day = _checked_int(name, "day", day, 1, 31)
    hour = _checked_int(name, "hour", hour, 0, 23)
    _checked_day(name, year, month, day)
    return year, month, day, hour


def second_sunday_of_march(year: int) -> date:
    """Date of the second Sunday of March in *year*: the DST start day.

    Range: *year* is any year :class:`datetime.date` supports (1-9999); the
    DST rule only fires for 2026-2030, but the date is well defined for every
    year.  It is derived from the calendar, never pasted: the second Sunday
    of March always falls on day 8-14.
    """
    year = _checked_year("second_sunday_of_march", year)
    return _nth_sunday(year, 3, 2)


def first_sunday_of_november(year: int) -> date:
    """Date of the first Sunday of November in *year*: the DST end day.

    Range: as :func:`second_sunday_of_march`.  Derived, not pasted: the first
    Sunday of November always falls on day 1-7.
    """
    year = _checked_year("first_sunday_of_november", year)
    return _nth_sunday(year, 11, 1)


# ---------------------------------------------------------------------------
# The DST window and the offsets
# ---------------------------------------------------------------------------


def is_dst(year: int, month: int, day: int, hour: int) -> bool:
    """True when a wall-clock reading is inside the 2026-2030 DST window.

    The window is ``[02:00 local on the second Sunday of March, 02:00 local
    on the first Sunday of November)`` and only exists for years
    ``[DST_FIRST_YEAR, DST_LAST_YEAR]``; every other reading is standard.

    Range: *year* 1-9999, *month* 1-12, *day* a real day of that month,
    *hour* 0-23 (the window edges are on the hour, so minutes and seconds
    cannot change the answer).  The fold hour on the end Sunday (01:00-02:00
    local) is inside the window -- the earliest-reading, DST-side policy of
    the module docstring -- and so is the gap hour on the start Sunday
    (02:00-03:00 local).
    """
    year, month, day, hour = _checked_fields("is_dst", year, month, day, hour)
    if not DST_FIRST_YEAR <= year <= DST_LAST_YEAR:
        return False
    local_day = date(year, month, day)
    start = second_sunday_of_march(year)
    end = first_sunday_of_november(year)
    if local_day < start or local_day > end:
        return False
    if local_day == start:
        return hour >= TRANSITION_LOCAL_HOUR
    if local_day == end:
        return hour < TRANSITION_LOCAL_HOUR
    return True


def us_eastern_offset_hours(year: int, month: int, day: int, hour: int) -> float:
    """US Eastern offset for a wall-clock reading, hours from UTC.

    Returns :data:`DST_OFFSET_HOURS` (-4.0) inside the 2026-2030 DST window
    and :data:`US_EASTERN_STANDARD_OFFSET_HOURS` (-5.0) everywhere else.

    Range: the same fields as :func:`is_dst`.  This is the standalone US
    Eastern answer; :func:`jd_from_local` applies the app's *base* offset
    instead when DST is off, so a session override is honoured.
    """
    if is_dst(year, month, day, hour):
        return DST_OFFSET_HOURS
    return US_EASTERN_STANDARD_OFFSET_HOURS


# ---------------------------------------------------------------------------
# Local fields to Julian date
# ---------------------------------------------------------------------------


def _checked_local_fields(name: str, fields: object) -> tuple[int, int, int, int, int, int]:
    """Validate a ``(year, month, day, hour[, minute[, second]])`` reading.

    Mirrors the C ``struct sky_local_time`` the ROM side converts with, so
    the Python reference and the portable unit agree field for field.  Missing
    ``minute`` and ``second`` default to zero.
    """
    if isinstance(fields, (str, bytes, bytearray)):
        raise TypeError(
            f"{name}: fields must be a sequence of ints (year, month, day, hour"
            f"[, minute[, second]]), got {type(fields).__name__}"
        )
    try:
        values = tuple(fields)
    except TypeError as exc:
        raise TypeError(
            f"{name}: fields must be a sequence of ints (year, month, day, hour"
            f"[, minute[, second]]), got {type(fields).__name__}"
        ) from exc
    if not 4 <= len(values) <= 6:
        raise ValueError(
            f"{name}: fields must have 4 to 6 entries (year, month, day, hour"
            f"[, minute[, second]]), got {len(values)}"
        )
    padded = tuple(values) + (0,) * (6 - len(values))
    year, month, day, hour = _checked_fields(name, padded[0], padded[1], padded[2], padded[3])
    minute = _checked_int(name, "minute", padded[4], 0, 59)
    second = _checked_int(name, "second", padded[5], 0, 59)
    return year, month, day, hour, minute, second


def _checked_offset(name: str, value: object) -> float:
    """Coerce *value* to a finite float offset, naming the caller on error.

    A string is refused rather than quietly converted, the same policy the
    finite-number check in :mod:`skymodel.timeutils` follows.
    """
    if isinstance(value, str):
        raise TypeError(f"{name}: base_offset_hours must be a number, got the string {value!r}")
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError) as exc:
        raise TypeError(f"{name}: base_offset_hours must be a number, got {value!r}") from exc
    if not math.isfinite(number):
        raise ValueError(f"{name}: base_offset_hours must be finite, got {number!r}")
    return number


def jd_from_local(fields: Sequence[int], base_offset_hours: float) -> float:
    """Julian date (UT1) of a local wall-clock reading at the observing site.

    *fields* is ``(year, month, day, hour)`` with optional ``minute`` and
    ``second`` (4-6 ints, mirroring the C ``struct sky_local_time``); the
    reading is local wall-clock time, not UTC.  *base_offset_hours* is the
    offset applied when DST is off -- the app's build-time UTC offset, -5.0
    for US Eastern.  The applied offset is :data:`DST_OFFSET_HOURS` inside
    the 2026-2030 DST window (see :func:`is_dst`) and *base_offset_hours*
    everywhere else; the result is :func:`skymodel.timeutils.julian_date_from_utc`
    of ``local - applied_offset``, read as UT1 under the ``DUT1 = 0.0`` policy.

    Range: the same fields as :func:`is_dst` plus minutes and seconds 0-59,
    and a finite *base_offset_hours*.  The fold and gap policies of the
    module docstring decide the offset on the two ambiguous Sundays; every
    other conversion is exact to the second.
    """
    name = "jd_from_local"
    year, month, day, hour, minute, second = _checked_local_fields(name, fields)
    base = _checked_offset(name, base_offset_hours)
    applied = DST_OFFSET_HOURS if is_dst(year, month, day, hour) else base
    local = datetime(year, month, day, hour, minute, second)
    try:
        utc = local - timedelta(hours=applied)
    except OverflowError as exc:
        raise ValueError(
            f"{name}: fields {tuple(fields)!r} with offset {applied} h"
            " overflows the supported calendar range"
        ) from exc
    return timeutils.julian_date_from_utc(utc)
