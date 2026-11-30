"""Time utilities for the sky model: Julian dates, centuries and sidereal time.

The chain the rest of the model uses is

    julian_date_from_utc(dt) -> jd -> julian_centuries(jd) -> T
                                  \\-> gmst_hours(jd) -> lst_hours(gmst, lon)

Scale policy (docs/PLAN.md step 1):

* ``jd`` is read as **UT1**.  This module's policy is ``DUT1 = 0.0``: UTC and UT1
  are taken to be the same instant, so :func:`julian_date_from_utc` directly
  produces the UT1 date the Earth-rotation polynomial wants.  The cost is
  documented at :func:`dut1_seconds`.
* ``jd`` and the Julian centuries ``T`` stay **Python doubles**; this module
  deliberately does not import :mod:`skymodel.precision`.  Near JD 2.46e6 a double
  has a spacing of 4.7e-10 days (40 microseconds) and a float32 would have 0.25
  days, so a float32 JD is unusable while a double is 25,000 times finer than the
  one-second clock the app works with.  Only the *output* angles are handed to the
  float32 render math.

Sidereal time here is the IAU 2000 Earth-rotation-angle (ERO) polynomial of
Resolution B1.8 plus the precession-in-RA arcsecond series of IAU Circular 179
eq. (42) -- the form the *Astronomical Almanac* and Skyfield both use.  Measured
against Skyfield 1.49 :attr:`skyfield.timelib.Time.gmst` it agrees to better than
0.1 ms of time across 1950-2050 (see ``tests/test_timeutils.py``).
"""

from __future__ import annotations

import math
from datetime import UTC, datetime, timedelta

__all__ = [
    "DUT1_SECONDS",
    "HOURS_PER_DAY",
    "J2000_JD",
    "JD_AT_MARCH_ORIGIN",
    "JULIAN_CENTURY_DAYS",
    "SECONDS_PER_DAY",
    "SECONDS_PER_SIDEREAL_DAY",
    "SIDEREAL_RATE",
    "dut1_seconds",
    "dut1_sidereal_seconds",
    "gmst_hours",
    "jd_to_utc",
    "julian_centuries",
    "julian_date_from_utc",
    "lst_hours",
    "normalize_deg",
    "normalize_hours",
]

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

#: Julian date of epoch J2000.0 = 2000-01-01 12:00:00 TT, which under the
#: ``DUT1 = 0.0`` policy is also the JD of 2000-01-01 12:00:00 UTC.
J2000_JD = 2451545.0

#: Length of a Julian century: ``T = (jd - J2000_JD) / JULIAN_CENTURY_DAYS``.
JULIAN_CENTURY_DAYS = 36525.0

#: JD of ``0000-03-01 00:00:00``, the origin of the day count used below.  A
#: March-based origin makes the month arithmetic exact: 1 March of year Y is
#: exactly ``1461*Y/4`` days (floor) after 1 March of year 0, leap days included,
#: with no January/February special case.  Verified against :mod:`datetime`:
#: ``1900-01-01 -> 2415020.5``, ``1950-01-01 -> 2433282.5``,
#: ``2000-01-01 12:00 -> 2451545.0``.
JD_AT_MARCH_ORIGIN = 1721119.5

SECONDS_PER_DAY = 86400.0
SECONDS_PER_HOUR = 3600.0
HOURS_PER_DAY = 24.0
MICROSECONDS_PER_DAY = 86_400_000_000.0

#: IAU 2000 Resolution B1.6: GMST advances this many times faster than UT1.
SIDEREAL_RATE = 1.002737909350795982

#: Length of the mean sidereal day in seconds of UT1, derived from :data:`SIDEREAL_RATE`
#: rather than quoted from memory: 86400 / 1.002737909350795982 = 86164.098 s, i.e.
#: 23h 56m 04.1s, which is the 236.5554 s per day that GMST gets ahead of the clock.
SECONDS_PER_SIDEREAL_DAY = SECONDS_PER_DAY / SIDEREAL_RATE

#: Policy: this model does not model UT1-UTC.  Every JD is UT1 == UTC, and the
#: sidereal-time docstrings state the size of the error that buys.
DUT1_SECONDS = 0.0

# IAU 2000 Resolution B1.8 (note): Earth rotation angle in turns of rotation,
# theta = 0.77905727328248144 + 1.00273781191135448 * (UT1 days since J2000.0).
_ERA_TURNS_AT_J2000 = 0.77905727328248144
_ERA_TURNS_PER_DAY = 1.00273781191135448

# IAU Circular 179 eq. (42), precession-in-RA terms of mean sidereal time, in
# arcseconds of time, as a polynomial in Julian centuries.
_PRECESSION_ARCSEC_CONST = 0.014506
_PRECESSION_ARCSEC_LINEAR = 4612.156534
_PRECESSION_ARCSEC_QUAD = 1.3915817
_PRECESSION_ARCSEC_CUBIC = -0.00000044
_PRECESSION_ARCSEC_QUARTIC = -0.000029956
_PRECESSION_ARCSEC_QUINTIC = -0.0000000368
_ARCSEC_PER_HOUR = 54000.0  # 15 degrees/hour * 3600 arcseconds/degree

#: How close to a whole second :func:`jd_to_utc` snaps.  A double JD near 2.4e6
#: resolves 4.7e-10 days = 40 microseconds, so a whole second survives conversion
#: to within tens of microseconds; snapping within 1 ms (25,000 times that
#: resolution) makes the round trip exact for whole-second instants while leaving
#: any genuinely sub-second ``jd`` alone.
_SECOND_SNAP_MICROSECONDS = 1000


# ---------------------------------------------------------------------------
# UTC <-> Julian date
# ---------------------------------------------------------------------------


def _days_from_civil(year: int, month: int, day: int) -> int:
    """Days from 0000-03-01 to ``year-month-day`` in the proleptic Gregorian calendar.

    Howard Hinnant's ``days_from_civil`` with its ``- 719468`` (days to 1970-01-01)
    dropped, so the count starts at 0000-03-01.  Python's floor division is what
    makes the era step correct for ``year < 1`` too.
    """
    march_year = year - 1 if month <= 2 else year
    era = (march_year if march_year >= 0 else march_year - 399) // 400
    year_of_era = march_year - era * 400  # [0, 399]
    day_of_year = (153 * (month - 3 if month > 2 else month + 9) + 2) // 5 + day - 1  # [0, 365]
    day_of_era = year_of_era * 365 + year_of_era // 4 - year_of_era // 100 + day_of_year
    return era * 146097 + day_of_era


def _civil_from_days(day_number: int) -> tuple[int, int, int]:
    """Inverse of :func:`_days_from_civil`: days since 0000-03-01 -> (year, month, day)."""
    era = day_number // 146097
    day_of_era = day_number - era * 146097  # [0, 146096]
    year_of_era = (
        day_of_era - day_of_era // 1460 + day_of_era // 36524 - day_of_era // 146096
    ) // 365  # [0, 399]
    march_year = year_of_era + era * 400
    day_of_year = day_of_era - (365 * year_of_era + year_of_era // 4 - year_of_era // 100)
    month_of_march = (5 * day_of_year + 2) // 153  # [0, 11]: 0 is March
    day = day_of_year - (153 * month_of_march + 2) // 5 + 1
    month = month_of_march + 3 if month_of_march < 10 else month_of_march - 9
    return (march_year if month > 2 else march_year + 1), month, day


def _microseconds_of_day(dt: datetime) -> int:
    """Microseconds elapsed in the calendar day of *dt* (naive datetimes are UTC)."""
    micros = (dt.hour * 3600 + dt.minute * 60 + dt.second) * 1_000_000 + dt.microsecond
    if micros < 0:
        raise ValueError(f"time of day of {dt!r} is negative")
    return micros


def julian_date_from_utc(dt: datetime) -> float:
    """Julian date of *dt*, read as UT1 (see the ``DUT1 = 0.0`` policy).

    The proleptic Gregorian calendar is used, exactly like :mod:`datetime`, so any
    year a caller can name converts (1900-2100 is comfortably inside DE421's
    1900-2050 span plus the model's 1950-2049 window).  A naive ``dt`` is taken as
    UTC; an aware ``dt`` is converted to UTC first.

    Whole-second datetimes convert exactly enough that
    ``jd_to_utc(julian_date_from_utc(dt)) == dt`` holds; sub-microsecond fractions
    are carried as-is and are resolved by the double's own spacing.
    """
    if not isinstance(dt, datetime):
        raise TypeError(f"julian_date_from_utc: expected datetime, got {type(dt).__name__}")
    if dt.tzinfo is not None:
        dt = dt.astimezone(UTC)
    day_number = _days_from_civil(dt.year, dt.month, dt.day)
    return JD_AT_MARCH_ORIGIN + day_number + _microseconds_of_day(dt) / MICROSECONDS_PER_DAY


def jd_to_utc(jd: float) -> datetime:
    """UTC :class:`datetime` for Julian date *jd*: the inverse of the converter.

    *jd* is a UTC (== UT1, by policy) Julian date.  The result is UTC-aware.  A
    *jd* that lies within :data:`_SECOND_SNAP_MICROSECONDS` of a whole second is
    reported as that whole second, which is what makes
    ``jd_to_utc(julian_date_from_utc(dt)) == dt`` exact for whole-second
    datetimes; every other *jd* is snapped to the nearest microsecond.  Near
    JD 2.4e6 a double resolves 40 microseconds, which is the real limit of the
    round trip, not the snap.
    """
    jd = _as_finite_number("jd_to_utc", "jd", jd)
    days = jd - JD_AT_MARCH_ORIGIN
    day_number = math.floor(days)
    micros = (days - day_number) * MICROSECONDS_PER_DAY
    nearest_second = round(micros / 1_000_000.0) * 1_000_000
    if abs(micros - nearest_second) <= _SECOND_SNAP_MICROSECONDS:
        micros = nearest_second  # a whole-second instant, recovered exactly
    else:
        micros = round(micros)
    if micros >= MICROSECONDS_PER_DAY:  # a snap can roll over into the next day
        day_number, micros = day_number + 1, 0
    year, month, day = _civil_from_days(day_number)
    try:
        midnight = datetime(year, month, day, tzinfo=UTC)
    except (ValueError, OverflowError) as exc:  # outside datetime's 0001-01-01..9999-12-31 range
        raise ValueError(f"jd_to_utc: jd {jd!r} is outside the supported calendar range") from exc
    return midnight + timedelta(microseconds=micros)


def julian_centuries(jd: float, epoch_jd: float = J2000_JD) -> float:
    """Julian centuries *T* of the jd's timescale (UT1 here) since *epoch_jd*."""
    jd_value = _as_finite_number("julian_centuries", "jd", jd)
    epoch_value = _as_finite_number("julian_centuries", "jd", epoch_jd)
    return (jd_value - epoch_value) / JULIAN_CENTURY_DAYS


def _as_finite_number(name: str, kind: str, value: object) -> float:
    """Coerce *value* to a finite float, naming the caller and the kind in errors.

    A string is refused rather than quietly converted: a caller that has a Julian
    date as text has a bug somewhere earlier, and ``float("2461373.625")`` would
    hide it.
    """
    if isinstance(value, str):
        raise TypeError(f"{name}: {kind} must be a number, got the string {value!r}")
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError) as exc:
        raise TypeError(f"{name}: {kind} must be a number, got {value!r}") from exc
    if not math.isfinite(number):
        raise ValueError(f"{name}: {kind} must be finite, got {number!r}")
    return number


# ---------------------------------------------------------------------------
# Sidereal time
# ---------------------------------------------------------------------------


def dut1_seconds() -> float:
    """UT1 - UTC used by this model: always :data:`DUT1_SECONDS` (0.0).

    The Earth's rotation is not predicted by this project, so UT1 and UTC are the
    same instant.  Real UT1 - UTC has stayed within +/-0.9 s since 1972 (Skyfield
    1.49 reports +0.0816 s at 2026-11-29 03:00 UTC), and a leap second is at most
    1 s, so the whole policy error is under a second while GMST needs 1 s.  It is
    also smaller than the 40 microsecond resolution of a double JD near 2.46e6 in
    the sense that both are far below the model's one-second clock.
    """
    return DUT1_SECONDS


def dut1_sidereal_seconds(dut1: float) -> float:
    """Sidereal seconds a real UT1 - UTC of *dut1* is worth, in seconds of time.

    :func:`gmst_hours` advances :data:`SIDEREAL_RATE` times faster than UT1, so a
    caller that hands it a UTC Julian date where a UT1 one belongs moves the sky by
    ``dut1 * SIDEREAL_RATE`` seconds of sidereal time.  This is the bookkeeping the
    sidereal oracle tests use to tell that policy cost apart from a polynomial
    error: the measured Skyfield gap minus this term is the part the polynomial
    (and the mean-vs-apparent equinox) has to explain.

    *dut1* is in seconds of time -- the unit Skyfield's ``Time.dut1`` reports and
    the unit :func:`dut1_seconds` returns.
    """
    return _as_finite_number("dut1_sidereal_seconds", "seconds", dut1) * SIDEREAL_RATE


def _precession_in_ra_arcseconds(t_centuries: float) -> float:
    """Precession-in-RA terms of mean sidereal time, arcseconds, Circular 179 eq. (42).

    Evaluated by Horner's scheme from the smallest coefficient, as Skyfield does.
    """
    total = _PRECESSION_ARCSEC_QUINTIC * t_centuries - _PRECESSION_ARCSEC_QUARTIC
    total = total * t_centuries - _PRECESSION_ARCSEC_CUBIC
    total = total * t_centuries + _PRECESSION_ARCSEC_QUAD
    total = total * t_centuries + _PRECESSION_ARCSEC_LINEAR
    return total * t_centuries + _PRECESSION_ARCSEC_CONST


def gmst_hours(jd: float) -> float:
    """Greenwich mean sidereal time in hours for Julian date *jd*.

    *jd* is taken as **UT1**; under this module's ``DUT1 = 0.0`` policy a
    :func:`julian_date_from_utc` result is already the right input, which costs up
    to 0.9 s of sidereal time (see :func:`dut1_seconds`).

    The value is the IAU 2000 Earth rotation angle (ERO) polynomial, Res. B1.8

        theta_turns = 0.77905727328248144 + 1.00273781191135448 * days_since_J2000

    converted to hours of time, plus the precession-in-RA arcsecond series of IAU
    Circular 179 eq. (42) divided by 54000 (arcseconds of time per hour).  That is
    the formulation the *Astronomical Almanac* and Skyfield use; the equivalent
    older *Astronomical Almanac* cubic
    ``67310.54841 + (876600h + 8640184.812866) T + 0.093104 T^2 - 6.2e-6 T^3``
    seconds agrees with it to about 10 ms over 1950-2050.  Agreement with Skyfield
    1.49 is under 0.1 ms of time when the same UT1 instant is given to both.

    Returned in ``[0, 24)`` hours.
    """
    jd_ut1 = _as_finite_number("gmst_hours", "jd", jd) + dut1_seconds() / SECONDS_PER_DAY
    days = jd_ut1 - J2000_JD
    era_hours = (_ERA_TURNS_AT_J2000 + _ERA_TURNS_PER_DAY * days) % 1.0 * HOURS_PER_DAY
    arcsec_hours = _precession_in_ra_arcseconds(days / JULIAN_CENTURY_DAYS) / _ARCSEC_PER_HOUR
    return normalize_hours(era_hours + arcsec_hours)


def lst_hours(gmst: float, longitude_degrees: float) -> float:
    """Local mean sidereal time in hours: GMST plus east-positive longitude.

    *gmst* is hours from :func:`gmst_hours`, *longitude_degrees* is east-positive
    (the convention of :mod:`skymodel.observer`, so Beacon, NY is -73.9713).  Both
    are validated as finite; the result is in ``[0, 24)`` hours.
    """
    gmst_value = _as_finite_number("lst_hours", "hours", gmst)
    longitude = _as_finite_number("lst_hours", "degrees", longitude_degrees)
    return normalize_hours(gmst_value + longitude / 15.0)


def normalize_deg(angle_degrees: float) -> float:
    """Wrap an angle into ``[0, 360)`` degrees."""
    return _as_finite_number("normalize_deg", "degrees", angle_degrees) % 360.0


def normalize_hours(hours: float) -> float:
    """Wrap a time angle into ``[0, 24)`` hours."""
    return _as_finite_number("normalize_hours", "hours", hours) % 24.0
