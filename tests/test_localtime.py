"""Checks for skymodel.localtime: US Eastern offsets and the 2026-2030 DST rule.

The rule is a project convention, not a Skyfield oracle result (Skyfield
carries no timezone database), so these tests never compare against Skyfield.
Instead they check the module against independently computed calendar facts --
:mod:`calendar`'s week matrices and :mod:`datetime` dates -- and against the
fold/gap policies the module docstring documents, so a pasted transition table
or a wrong Sunday cannot slip through.

The file also owns the C side of the same rule, swept through the shared
tests/c/final_acceptance_main.c emitter (the N64P-7 final acceptance fold):
the local-to-UTC conversion at every hour of the rule-relevant days of
2025-2031 plus a fixed-seed sample over the whole 1900-2050 library range,
judged against the Python rule above, and the set-time editor's five field
steps against independent :mod:`datetime` and :mod:`calendar` arithmetic.
The fallback chain row and the session-offset clamp sweep live in
tests/test_sky_utc_c.py, which owns the committed band.
"""

import calendar
import json
import re
import subprocess
import sys
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest

from oracle import (  # noqa: F401
    LOCALTIME_ROW_RE,
    final_acceptance_harness,
    localtime_sweep_readings,
    run_final_acceptance_mode,
)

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


def test_the_n64p7_fallback_reading_converts_to_the_reference_instant() -> None:
    """The N64P-7 fixed-source fallback instant 2026-11-29T03:00:00Z, as the
    Python rule reads it: its Beacon wall reading at the session offset is
    2026-11-28 22:00, which sits after the first Sunday of November and so is
    on the standard side (-5.0), and jd_from_local of that reading at -5.0
    lands exactly on the reference instant -- the conversion the C port's
    skytime_jd_from_local reproduces on the console (the committed local-time
    family in tests/vectors/sky_vectors.h carries the same reading and JD)."""
    assert us_eastern_offset_hours(2026, 11, 28, 22) == US_EASTERN_STANDARD_OFFSET_HOURS
    assert not is_dst(2026, 11, 28, 22)
    jd = jd_from_local((2026, 11, 28, 22, 0, 0), US_EASTERN_STANDARD_OFFSET_HOURS)
    assert jd == timeutils.julian_date_from_utc(_utc(2026, 11, 29, 3, 0, 0))
    assert timeutils.jd_to_utc(jd) == _utc(2026, 11, 29, 3, 0, 0)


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


# ---------------------------------------------------------------------------
# The C side: the conversion sweep, the editor's steps, the emitter's refusals
# ---------------------------------------------------------------------------

#: The session offset the harness converts at, the ROM's SKY_UTC_OFFSET_DEFAULT
#: default: US Eastern standard time, hours from UTC.
SESSION_OFFSET_HOURS = -5.0

MODEL_OUTPUTS_JSON = ROOT / "tests" / "vectors" / "model_outputs.json"

#: One `wrap` row of the set-time editor's field-step mode, as the gate pins it.
WRAP_ROW_RE = re.compile(
    r"^wrap i=(\d+) field=(year|month|day|hour|minute) "
    r"y=(-?\d+) mo=(\d+) d=(\d+) h=(\d+) mi=(\d+)$",
    re.MULTILINE,
)

#: The field numbers tests/c/final_acceptance_main.c's wrap mode names.
_WRAP_FIELD_INDICES = {"year": 0, "month": 1, "day": 2, "hour": 3, "minute": 4}

#: The edit range the C steps wrap years inside, 2000-2040 inclusive.
_EDIT_YEAR_MIN = 2000
_EDIT_YEAR_MAX = 2040

#: The wrap rows the ticket's acceptance criteria name in words, with the
#: result each documents: the year field closes 2040 + 1 into 2000, February
#: ends at 28 or 29 with the year's leap rule, the minute carry rolls the
#: day, and a month step clamps the day to the new month's length.  The sweep
#: holds these against the reference and the harness alike.
_PINNED_WRAP_ROWS: dict[tuple[tuple[int, int, int, int, int], str, int], tuple[int, ...]] = {
    ((2040, 12, 31, 23, 59), "day", 1): (2000, 1, 1, 23, 59),
    ((2000, 1, 1, 0, 0), "day", -1): (2040, 12, 31, 0, 0),
    ((2028, 2, 28, 12, 0), "day", 1): (2028, 2, 29, 12, 0),
    ((2027, 2, 28, 12, 0), "day", 1): (2027, 3, 1, 12, 0),
    ((2028, 3, 1, 12, 0), "day", -1): (2028, 2, 29, 12, 0),
    ((2026, 11, 29, 23, 59), "minute", 1): (2026, 11, 30, 0, 0),
    ((2040, 2, 29, 12, 0), "year", 1): (2000, 2, 29, 12, 0),
    ((2028, 1, 31, 10, 0), "month", 1): (2028, 2, 29, 10, 0),
    ((2027, 1, 31, 10, 0), "month", 1): (2027, 2, 28, 10, 0),
}


def _model_document() -> dict[str, object]:
    return json.loads(MODEL_OUTPUTS_JSON.read_text(encoding="utf-8"))


def _int_args(rows: list[tuple[int, ...]]) -> list[str]:
    """Flatten int rows into command-line arguments."""
    args: list[str] = []
    for row in rows:
        args.extend(str(value) for value in row)
    return args


def _wrap_cases() -> list[tuple[tuple[int, int, int, int, int], str, int]]:
    """The set-time editor's five field steps over starts that hold the
    documented boundaries: the 2040-to-2000 year wrap at both ends, leap and
    common Februaries, month ends, the 23:59 and 00:00 hour edges, the
    leap-February borrow, and the fold of a large step across a year
    boundary."""
    cases: list[tuple[tuple[int, int, int, int, int], str, int]] = []
    minute_starts = (
        (2026, 11, 29, 23, 59),
        (2026, 3, 8, 0, 0),
        (2028, 2, 28, 12, 30),
        (2000, 1, 1, 0, 0),
        (2040, 12, 31, 23, 59),
    )
    for start in minute_starts:
        for steps in (-1441, -120, -1, 0, 1, 60, 61, 1439, 1440):
            cases.append((start, "minute", steps))
    hour_starts = (
        (2026, 11, 29, 23, 0),
        (2026, 11, 29, 0, 30),
        (2028, 2, 29, 12, 0),
        (2040, 12, 31, 22, 0),
        (2000, 1, 1, 1, 0),
    )
    for start in hour_starts:
        for steps in (-48, -25, -1, 1, 23, 24, 25, 47):
            cases.append((start, "hour", steps))
    day_starts = (
        (2028, 2, 28, 12, 0),
        (2027, 2, 28, 12, 0),
        (2028, 1, 31, 0, 0),
        (2028, 3, 1, 12, 0),
        (2026, 3, 1, 0, 0),
        (2040, 12, 31, 23, 59),
        (2000, 1, 1, 0, 0),
        (2026, 11, 29, 22, 0),
    )
    for start in day_starts:
        for steps in (-400, -31, -1, 1, 28, 29, 30, 59, 60, 365, 366, 400):
            cases.append((start, "day", steps))
    month_starts = (
        (2028, 1, 31, 10, 0),
        (2027, 1, 31, 10, 0),
        (2026, 12, 31, 23, 59),
        (2040, 12, 15, 0, 0),
        (2000, 2, 29, 12, 0),
        (2026, 3, 8, 2, 0),
    )
    for start in month_starts:
        for steps in (-25, -13, -1, 0, 1, 12, 13, 24):
            cases.append((start, "month", steps))
    year_starts = (
        (2040, 2, 29, 12, 0),
        (2000, 2, 29, 0, 0),
        (2028, 2, 29, 23, 59),
        (2026, 11, 29, 22, 0),
        (2040, 12, 31, 23, 59),
    )
    for start in year_starts:
        for steps in (-41, -1, 1, 14, 41):
            cases.append((start, "year", steps))
    return cases


def _wrap_args(cases: list[tuple[tuple[int, int, int, int, int], str, int]]) -> list[str]:
    """The wrap workload as command-line arguments: the five start fields,
    the field number and the step count, seven ints per case."""
    args: list[str] = []
    for start, field, steps in cases:
        args.extend(str(value) for value in start)
        args.append(str(_WRAP_FIELD_INDICES[field]))
        args.append(str(steps))
    return args


def _days_in_month(year: int, month: int) -> int:
    return calendar.monthrange(year, month)[1]


def _wrapped_year(year: int) -> int:
    """The edit-range year wrap the C steps apply: 2040 + 1 is 2000 and
    2000 - 1 is 2040, and a year outside 2000-2040 never survives a step."""
    if year > _EDIT_YEAR_MAX:
        return _EDIT_YEAR_MIN
    if year < _EDIT_YEAR_MIN:
        return _EDIT_YEAR_MAX
    return year


def _step_reference(
    start: tuple[int, int, int, int, int], field: str, steps: int
) -> tuple[int, int, int, int, int]:
    """The documented step rule re-derived on :mod:`datetime`: the minute,
    hour and day fields move one unit at a time through real calendar
    arithmetic with the year wrapped at every carry, and the month and year
    fields move whole fields with the year wrapped and the day clamped once
    after the whole walk to the new month's length."""
    year, month, day, hour, minute = start
    direction = 1 if steps > 0 else -1
    if field in ("minute", "hour", "day"):
        units = {
            "minute": timedelta(minutes=1),
            "hour": timedelta(hours=1),
            "day": timedelta(days=1),
        }
        unit = units[field]
        for _ in range(abs(steps)):
            moment = datetime(year, month, day, hour, minute) + direction * unit
            year, month, day, hour, minute = (
                moment.year,
                moment.month,
                moment.day,
                moment.hour,
                moment.minute,
            )
            year = _wrapped_year(year)
    elif field == "month":
        for _ in range(abs(steps)):
            month += direction
            if month > 12:
                month = 1
                year += 1
            elif month < 1:
                month = 12
                year -= 1
            year = _wrapped_year(year)
        day = min(day, _days_in_month(year, month))
    else:
        for _ in range(abs(steps)):
            year += direction
            year = _wrapped_year(year)
        day = min(day, _days_in_month(year, month))
    return (year, month, day, hour, minute)


def test_the_localtime_sweep_matches_the_python_rule(
    final_acceptance_harness: Path,  # noqa: F811
) -> None:
    """Every swept reading converts as the Python rule above says: the applied
    offset exactly -- the offsets are categorical, -4.0 inside the 2026-2030
    window and -5.0 outside it, so there is no band -- and the UTC Julian date
    inside the committed ``localtime.jd_tolerance_days`` band (1e-6 days, the
    band tests/c/utc_main.c is judged by).

    The sweep is not vacuous: it walks over 1300 readings, both sides of the
    rule appear in bulk, the outside-rule years 2025 and 2031 come back
    standard at every hour of their transition-shaped days, and every rule
    year's two transition days are covered at every hour.  The chain line the
    walk also prints is judged in tests/test_sky_utc_c.py, which owns the
    committed band."""
    readings = localtime_sweep_readings()
    localtime_block = _model_document()["localtime"]
    assert isinstance(localtime_block, dict)
    band = float(localtime_block["jd_tolerance_days"])  # type: ignore[arg-type]

    out = run_final_acceptance_mode(
        final_acceptance_harness, "localtime", str(len(readings)), *_int_args(readings)
    )
    rows = list(LOCALTIME_ROW_RE.finditer(out))
    assert len(rows) == len(readings), f"{len(rows)} of {len(readings)} rows parsed"

    dst_side = 0
    for row, reading in zip(rows, readings, strict=True):
        index = int(row.group(1))
        got_fields = tuple(int(row.group(k)) for k in range(2, 8))
        assert got_fields == reading, f"row {index} read back {got_fields}, sent {reading}"
        year, month, day, hour = reading[0], reading[1], reading[2], reading[3]
        expected_offset = us_eastern_offset_hours(year, month, day, hour)
        got_offset = float(row.group(8))
        assert got_offset == expected_offset, (
            f"row {index} {reading}: applied offset {got_offset}, the Python rule "
            f"says {expected_offset}"
        )
        dst_side += int(is_dst(year, month, day, hour))
        expected_jd = jd_from_local(reading, SESSION_OFFSET_HOURS)
        got_jd = float(row.group(9))
        assert abs(got_jd - expected_jd) <= band, (
            f"row {index} {reading}: JD {got_jd}, the Python reference says "
            f"{expected_jd}, band {band}"
        )
        if year in (2025, 2031):
            assert got_offset == US_EASTERN_STANDARD_OFFSET_HOURS, (
                f"row {index} {reading} sits outside the rule years and must be "
                f"standard, got {got_offset}"
            )

    assert dst_side > 100, f"only {dst_side} DST-side readings in the sweep"
    assert len(readings) - dst_side > 100, "the sweep carries no standard-side readings"
    covered_days = {(reading[0], reading[1], reading[2]) for reading in readings}
    for year in range(DST_FIRST_YEAR, DST_LAST_YEAR + 1):
        start = second_sunday_of_march(year)
        end = first_sunday_of_november(year)
        assert (start.year, start.month, start.day) in covered_days, year
        assert (end.year, end.month, end.day) in covered_days, year


def test_the_wrap_sweep_matches_independent_calendar_arithmetic(
    final_acceptance_harness: Path,  # noqa: F811
) -> None:
    """Every wrap row lands exactly where the documented rule says, with no
    band: a calendar step is categorical.  The reference is built on
    :mod:`datetime` and :mod:`calendar` arithmetic -- an independent engine
    from the C unit's civil-day machinery -- with the year wrapped inside
    2000-2040 at every carry and the day clamped once after a month or year
    walk.  All five fields are walked, and the rows the acceptance criteria
    name in words hold their documented results."""
    cases = _wrap_cases()
    out = run_final_acceptance_mode(
        final_acceptance_harness, "wrap", str(len(cases)), *_wrap_args(cases)
    )
    rows = list(WRAP_ROW_RE.finditer(out))
    assert len(rows) == len(cases), f"{len(rows)} of {len(cases)} rows parsed"

    fields_seen: set[str] = set()
    results: dict[tuple[tuple[int, int, int, int, int], str, int], tuple[int, ...]] = {}
    for row, (start, field, steps) in zip(rows, cases, strict=True):
        index = int(row.group(1))
        assert row.group(2) == field, f"row {index} walked field {row.group(2)}, sent {field}"
        got = (
            int(row.group(3)),
            int(row.group(4)),
            int(row.group(5)),
            int(row.group(6)),
            int(row.group(7)),
        )
        expected = _step_reference(start, field, steps)
        assert got == expected, (
            f"row {index} {start} {field} {steps:+d}: harness says {got}, the "
            f"calendar reference says {expected}"
        )
        fields_seen.add(field)
        results[(start, field, steps)] = got

    assert fields_seen == {"year", "month", "day", "hour", "minute"}, fields_seen
    for case, pinned in _PINNED_WRAP_ROWS.items():
        start, field, steps = case
        assert case in results, f"the pinned case {case} is not in the sweep"
        assert results[case] == pinned, (
            f"{start} {field} {steps:+d}: documented {pinned}, harness {results[case]}"
        )
        assert _step_reference(start, field, steps) == pinned, case


def test_the_harness_refuses_an_unknown_mode_and_a_bad_workload(
    final_acceptance_harness: Path,  # noqa: F811
) -> None:
    """The emitter fails loudly instead of printing a plausible walk: an
    unknown mode, a field that is not an integer and a workload whose size
    does not match its count each exit 2 and name the problem on stderr, so
    the sweeps above cannot pass on a harness that silently dropped their
    input.  The tonight mode's refusals live with the tonight sweep in
    tests/test_render_harness_c.py, the offsetstep mode's with the clamp
    sweep in tests/test_sky_utc_c.py."""
    unknown = subprocess.run(
        [str(final_acceptance_harness), "nonsense"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert unknown.returncode == 2, unknown.stdout + unknown.stderr
    assert "unknown mode" in unknown.stderr

    malformed = subprocess.run(
        [
            str(final_acceptance_harness),
            "localtime",
            "1",
            "2026",
            "11",
            "not-a-number",
            "22",
            "0",
            "0",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert malformed.returncode == 2, malformed.stdout + malformed.stderr
    assert "malformed" in malformed.stderr

    short = subprocess.run(
        [
            str(final_acceptance_harness),
            "wrap",
            "2",
            "2026",
            "11",
            "29",
            "23",
            "59",
            "4",
            "1",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert short.returncode == 2, short.stdout + short.stderr
    assert "mismatch" in short.stderr
