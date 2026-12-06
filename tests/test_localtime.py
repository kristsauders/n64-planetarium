"""Checks for skymodel.localtime: US Eastern offsets and the 2026-2030 DST rule.

The rule is a project convention, not a Skyfield oracle result (Skyfield
carries no timezone database), so these tests never compare against Skyfield.
Instead they check the module against independently computed calendar facts --
:mod:`calendar`'s week matrices and :mod:`datetime` dates -- and against the
fold/gap policies the module docstring documents, so a pasted transition table
or a wrong Sunday cannot slip through.
"""

import calendar
import re
import sys
from datetime import UTC, date, datetime
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"

if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from skymodel import localtime, timeutils  # noqa: E402
from skymodel.localtime import (  # noqa: E402
    DST_FIRST_YEAR,
    DST_LAST_YEAR,
    DST_OFFSET_HOURS,
    TRANSITION_LOCAL_HOUR,
    US_EASTERN_STANDARD_OFFSET_HOURS,
    first_sunday_of_november,
    is_dst,
    jd_from_local,
    second_sunday_of_march,
    us_eastern_offset_hours,
)

#: The years the DST rule covers, and the two years just outside it that the
#: ticket names explicitly (2025 and 2031, inside the 1900-2050 model window).
RULE_YEARS = range(2026, 2031)
OUTSIDE_YEARS = (2025, 2031)


def _independent_sunday(year: int, month: int, count: int) -> date:
    """The *count*-th Sunday of ``month`` in *year* via :mod:`calendar`'s week
    matrix -- an implementation independent of the module's date arithmetic."""
    sundays = [
        week[calendar.SUNDAY]
        for week in calendar.monthcalendar(year, month)
        if week[calendar.SUNDAY] != 0
    ]
    return date(year, month, sundays[count - 1])


def _utc(*spec: int) -> datetime:
    return datetime(*spec, tzinfo=UTC)


# ---------------------------------------------------------------------------
# The transition days are computed, and computed correctly
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("year", RULE_YEARS)
def test_second_sunday_of_march_matches_independent_calendar(year: int) -> None:
    computed = second_sunday_of_march(year)
    assert computed == _independent_sunday(year, 3, 2)
    assert computed.weekday() == calendar.SUNDAY
    # The second Sunday of March can only fall on day 8-14; a wrong rule that
    # picked the first or third Sunday would leave this range.
    assert 8 <= computed.day <= 14


@pytest.mark.parametrize("year", RULE_YEARS)
def test_first_sunday_of_november_matches_independent_calendar(year: int) -> None:
    computed = first_sunday_of_november(year)
    assert computed == _independent_sunday(year, 11, 1)
    assert computed.weekday() == calendar.SUNDAY
    assert 1 <= computed.day <= 7


def test_transition_days_are_derived_not_pasted() -> None:
    """The module computes the rule; it must not paste transition instants or
    import a timezone database (docs/ACCURACY.md: rule-based reference)."""
    source = (SRC / "skymodel" / "localtime.py").read_text(encoding="utf-8")
    assert not re.search(r"\d{4}-\d{2}-\d{2}", source), (
        "localtime.py pastes an ISO date literal; transitions must come from the rule"
    )
    for line in source.splitlines():
        stripped = line.strip()
        if stripped.startswith(("import ", "from ")):
            assert not any(name in stripped for name in ("zoneinfo", "pytz", "tzdata")), (
                f"localtime.py imports a timezone database: {stripped}"
            )


# ---------------------------------------------------------------------------
# The offsets across the window
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("year", RULE_YEARS)
def test_start_sunday_0300_local_is_dst(year: int) -> None:
    start = second_sunday_of_march(year)
    assert us_eastern_offset_hours(year, start.month, start.day, 3) == DST_OFFSET_HOURS
    assert is_dst(year, start.month, start.day, 3)


@pytest.mark.parametrize("year", RULE_YEARS)
def test_transition_sunday_hour_ladders(year: int) -> None:
    """The full hour-by-hour answer on both transition Sundays.

    Start Sunday: standard until 02:00, then DST -- so the 02:00-03:00 gap
    hour reads as DST (the documented gap policy).  End Sunday: DST until
    02:00, then standard -- so the 01:00-02:00 fold hour reads as DST, the
    earliest-reading policy, and 02:00 onward is standard.
    """
    start = second_sunday_of_march(year)
    start_ladder = [
        us_eastern_offset_hours(year, start.month, start.day, hour) for hour in range(24)
    ]
    assert start_ladder == [-5.0, -5.0] + [-4.0] * 22

    end = first_sunday_of_november(year)
    end_ladder = [
        us_eastern_offset_hours(year, end.month, end.day, hour) for hour in range(24)
    ]
    assert end_ladder == [-4.0, -4.0] + [-5.0] * 22


@pytest.mark.parametrize("year", RULE_YEARS)
def test_offset_agrees_with_is_dst_across_the_years(year: int) -> None:
    start = second_sunday_of_march(year)
    end = first_sunday_of_november(year)
    days = [(year, month, day) for month in range(1, 13) for day in (1, 15)]
    days += [(start.year, start.month, start.day), (end.year, end.month, end.day)]
    for y, m, d in days:
        for hour in range(24):
            assert (us_eastern_offset_hours(y, m, d, hour) == DST_OFFSET_HOURS) is is_dst(
                y, m, d, hour
            )


def test_offsets_away_from_the_transitions() -> None:
    # Inside a rule year but outside the DST window: standard.
    assert us_eastern_offset_hours(2026, 1, 15, 12) == -5.0
    assert us_eastern_offset_hours(2026, 3, 7, 23) == -5.0  # day before spring forward
    assert us_eastern_offset_hours(2026, 3, 8, 1) == -5.0  # before the 02:00 jump
    assert us_eastern_offset_hours(2026, 6, 15, 12) == -4.0  # mid-window
    assert us_eastern_offset_hours(2026, 11, 2, 0) == -5.0  # day after fall back
    assert us_eastern_offset_hours(2026, 12, 25, 12) == -5.0
    # Outside the rule years but inside the 1900-2050 model window: base offset.
    assert us_eastern_offset_hours(1950, 6, 15, 12) == -5.0
    assert us_eastern_offset_hours(2049, 12, 31, 23) == -5.0


@pytest.mark.parametrize("year", OUTSIDE_YEARS)
def test_outside_rule_years_have_dst_off(year: int) -> None:
    """2025 and 2031 dates inside 1900-2050 return the base offset, even on
    the days that would be transition days in a rule year."""
    assert us_eastern_offset_hours(year, 7, 15, 12) == -5.0
    assert not is_dst(year, 7, 15, 12)
    march_sunday = second_sunday_of_march(year)
    november_sunday = first_sunday_of_november(year)
    # The would-be spring-forward day at 03:00 and the would-be fall-back day
    # at 01:00 -- both inside where the window would be -- are standard.
    assert us_eastern_offset_hours(year, march_sunday.month, march_sunday.day, 3) == -5.0
    assert us_eastern_offset_hours(year, november_sunday.month, november_sunday.day, 1) == -5.0
    assert not is_dst(year, march_sunday.month, march_sunday.day, 3)
    assert not is_dst(year, november_sunday.month, november_sunday.day, 1)


def test_constants() -> None:
    assert US_EASTERN_STANDARD_OFFSET_HOURS == -5.0
    assert DST_OFFSET_HOURS == -4.0
    assert DST_OFFSET_HOURS - US_EASTERN_STANDARD_OFFSET_HOURS == 1.0
    assert (DST_FIRST_YEAR, DST_LAST_YEAR) == (2026, 2030)
    assert TRANSITION_LOCAL_HOUR == 2


def test_all_exports_exist() -> None:
    for name in localtime.__all__:
        assert hasattr(localtime, name), f"skymodel.localtime.__all__ lists missing {name}"
    expected = {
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
    }
    assert expected <= set(localtime.__all__)


# ---------------------------------------------------------------------------
# Local fields to Julian date
# ---------------------------------------------------------------------------


def test_jd_from_local_required_case_is_exact() -> None:
    """2026-11-29 22:00 local (EST) is 2026-11-30 03:00 UTC, exactly."""
    jd = jd_from_local((2026, 11, 29, 22), -5.0)
    expected = timeutils.julian_date_from_utc(_utc(2026, 11, 30, 3, 0, 0))
    assert jd == expected
    assert timeutils.jd_to_utc(jd) == _utc(2026, 11, 30, 3, 0, 0)


def test_jd_from_local_spring_forward_gap() -> None:
    """Local times in [02:00, 03:00) on the 2026-03-08 transition Sunday do
    not exist on the wall clock; the gap policy reads them as DST (-4), so
    02:30 local becomes 06:30 UTC, before the 07:00 UTC spring-forward."""
    assert us_eastern_offset_hours(2026, 3, 8, 2) == DST_OFFSET_HOURS
    cases = [
        ((2026, 3, 8, 2, 0), _utc(2026, 3, 8, 6, 0, 0)),
        ((2026, 3, 8, 2, 30), _utc(2026, 3, 8, 6, 30, 0)),
        ((2026, 3, 8, 2, 59, 59), _utc(2026, 3, 8, 6, 59, 59)),
        ((2026, 3, 8, 3, 0), _utc(2026, 3, 8, 7, 0, 0)),  # past the gap, still DST
    ]
    for fields, expected_utc in cases:
        jd = jd_from_local(fields, -5.0)
        assert jd == timeutils.julian_date_from_utc(expected_utc), fields
        assert timeutils.jd_to_utc(jd) == expected_utc, fields


def test_jd_from_local_fold_reads_earliest() -> None:
    """The 01:00-02:00 fold on the 2026-11-01 end Sunday is read with the DST
    offset (earliest reading): 01:30 local becomes 05:30 UTC, the earlier of
    the two instants that carry that wall-clock time."""
    assert us_eastern_offset_hours(2026, 11, 1, 1) == DST_OFFSET_HOURS
    jd = jd_from_local((2026, 11, 1, 1, 30), -5.0)
    expected = _utc(2026, 11, 1, 5, 30, 0)
    assert jd == timeutils.julian_date_from_utc(expected)
    assert timeutils.jd_to_utc(jd) == expected


def test_jd_from_local_uses_base_offset_when_dst_is_off() -> None:
    # Outside the rule years the base offset applies as given.
    jd = jd_from_local((2025, 7, 15, 12), -5.0)
    assert jd == timeutils.julian_date_from_utc(_utc(2025, 7, 15, 17, 0, 0))
    # Inside a rule year but outside the window, the base offset still applies,
    # so a session override is honoured.
    jd = jd_from_local((2026, 1, 15, 12), 0.0)
    assert jd == timeutils.julian_date_from_utc(_utc(2026, 1, 15, 12, 0, 0))
    # Inside the window the DST offset wins over any base.
    jd = jd_from_local((2026, 6, 15, 12), -7.0)
    assert jd == timeutils.julian_date_from_utc(_utc(2026, 6, 15, 16, 0, 0))


def test_jd_from_local_accepts_lists_and_full_six_field() -> None:
    assert jd_from_local([2026, 11, 29, 22, 0, 0], -5.0) == jd_from_local(
        (2026, 11, 29, 22), -5.0
    )
    assert jd_from_local((2026, 11, 29, 22, 30, 15), -5.0) == timeutils.julian_date_from_utc(
        _utc(2026, 11, 30, 3, 30, 15)
    )


# ---------------------------------------------------------------------------
# Refusals
# ---------------------------------------------------------------------------


def test_field_validation_refuses_bad_input() -> None:
    with pytest.raises(ValueError, match="4 to 6 entries"):
        jd_from_local((2026, 1, 1), -5.0)
    with pytest.raises(ValueError, match="4 to 6 entries"):
        jd_from_local((2026, 1, 1, 12, 0, 0, 0), -5.0)
    with pytest.raises(ValueError, match="month 13 is outside 1-12"):
        jd_from_local((2026, 13, 1, 12), -5.0)
    with pytest.raises(ValueError, match="not a valid calendar date"):
        jd_from_local((2026, 2, 30, 12), -5.0)
    with pytest.raises(ValueError, match="hour 24 is outside 0-23"):
        jd_from_local((2026, 1, 1, 24), -5.0)
    with pytest.raises(ValueError, match="minute 60 is outside 0-59"):
        jd_from_local((2026, 1, 1, 12, 60), -5.0)
    with pytest.raises(ValueError, match="second 61 is outside 0-59"):
        jd_from_local((2026, 1, 1, 12, 0, 61), -5.0)
    with pytest.raises(TypeError, match="year must be an int"):
        jd_from_local((2026.0, 1, 1, 12), -5.0)
    with pytest.raises(TypeError, match="sequence of ints"):
        jd_from_local("2026-01-01", -5.0)
    with pytest.raises(TypeError, match="sequence of ints"):
        jd_from_local(20260101, -5.0)


def test_offset_validation_refuses_bad_input() -> None:
    with pytest.raises(ValueError, match="must be finite"):
        jd_from_local((2026, 1, 1, 12), float("nan"))
    with pytest.raises(ValueError, match="must be finite"):
        jd_from_local((2026, 1, 1, 12), float("inf"))
    with pytest.raises(TypeError, match="must be a number, got the string"):
        jd_from_local((2026, 1, 1, 12), "-5")


def test_year_validation_refuses_bad_input() -> None:
    with pytest.raises(TypeError, match="year must be an int"):
        second_sunday_of_march("2026")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="outside the supported calendar range"):
        second_sunday_of_march(0)
    with pytest.raises(ValueError, match="outside the supported calendar range"):
        first_sunday_of_november(10000)
    with pytest.raises(ValueError, match="hour 24 is outside 0-23"):
        us_eastern_offset_hours(2026, 1, 1, 24)
    with pytest.raises(TypeError, match="year must be an int"):
        is_dst(True, 1, 1, 12)  # type: ignore[arg-type]


def test_jd_from_local_refuses_calendar_overflow() -> None:
    # 9999-12-31 23:00 local at -5 h is 10000-01-01 04:00 UTC: past datetime's
    # range, so the conversion refuses with a named error instead of raising
    # OverflowError bare.
    with pytest.raises(ValueError, match="overflows the supported calendar range"):
        jd_from_local((9999, 12, 31, 23), -5.0)
