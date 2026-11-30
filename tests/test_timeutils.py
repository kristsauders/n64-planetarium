"""Checks for skymodel.timeutils: Julian date bookkeeping and sidereal time.

Reference numbers come from Skyfield 1.49 with the committed data/ kernels and from
well-known Julian-date anchors, never from memory.  Tolerances are written next to
each comparison.
"""

import math
import sys
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"

if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from skymodel import precision, timeutils  # noqa: E402
from skymodel.observer import BEACON  # noqa: E402
from skymodel.timeutils import (  # noqa: E402
    DUT1_SECONDS,
    J2000_JD,
    JD_AT_MARCH_ORIGIN,
    JULIAN_CENTURY_DAYS,
    SECONDS_PER_DAY,
    SECONDS_PER_SIDEREAL_DAY,
    SIDEREAL_RATE,
    dut1_seconds,
    dut1_sidereal_seconds,
    gmst_hours,
    jd_to_utc,
    julian_centuries,
    julian_date_from_utc,
    lst_hours,
    normalize_deg,
    normalize_hours,
)

# GMST comparison tolerance: 0.4 ms of time, i.e. 1.1e-7 hours.  Measured agreement
# with Skyfield 1.49 on the same UT1 instant is 0.013 ms across 1950-2050; the extra
# margin covers the IAU constant differences between the two implementations.
SIDEREAL_TOLERANCE_HOURS = 1.1e-7

# How far the DUT1 = 0.0 policy may drift from Skyfield's UT1-aware GMST, expressed
# as the residual after subtracting the expected DUT1 term: 5 ms of time.
DUT1_RESIDUAL_TOLERANCE_HOURS = 1.4e-6

#: Instants used across the sidereal tests: the ticket's reference instant plus
# awkward calendar dates inside the model's 1950-2049 window.
SAMPLE_INSTANTS = [
    (2026, 11, 29, 3, 0, 0),
    (2026, 11, 29, 0, 0, 0),
    (2026, 11, 29, 12, 0, 0),
    (2026, 11, 29, 21, 30, 0),
    (2000, 1, 1, 12, 0, 0),
    (1999, 2, 28, 23, 59, 59),
    (2000, 2, 29, 6, 30, 0),
    (1972, 1, 1, 0, 0, 0),
    (1950, 1, 1, 0, 0, 0),
    (2049, 12, 31, 23, 59, 59),
]


def _utc(*spec: int) -> datetime:
    return datetime(*spec, tzinfo=UTC)


def _skyfield_moments():
    """Skyfield Time objects for SAMPLE_INSTANTS, from the committed data/ kernels."""
    from skyfield.api import Loader

    load = Loader(str(ROOT / "data"))
    timescale = load.timescale()
    return [timescale.utc(*spec) for spec in SAMPLE_INSTANTS]


def test_julian_date_matches_known_anchors():
    # Tolerance: 1e-9 day (0.086 ms) -- these anchors are exact in a double, so the
    # converter must land on them bit-for-bit.
    anchors = [
        ((1858, 11, 17, 0, 0, 0), 2400000.5),  # JD 2,400,000.0
        ((1900, 1, 1, 0, 0, 0), 2415020.5),
        ((1950, 1, 1, 0, 0, 0), 2433282.5),
        ((1970, 1, 1, 0, 0, 0), 2440587.5),
        ((2000, 1, 1, 12, 0, 0), 2451545.0),  # epoch J2000.0
        ((2026, 11, 29, 3, 0, 0), 2461373.625),  # the ticket's reference instant
        ((2026, 11, 29, 3, 10, 0), 2461373.6319444444),
        ((2049, 12, 31, 23, 59, 59), 2469807.4999884259),
    ]
    for spec, expected in anchors:
        got = julian_date_from_utc(_utc(*spec))
        assert abs(got - expected) < 1e-9, (spec, got, expected)

    # The ticket asks for 2461373.625 within 1e-6 days; the converter is 1e9 times
    # better than that.
    assert abs(julian_date_from_utc(_utc(2026, 11, 29, 3, 0, 0)) - 2461373.625) < 1e-6


def test_julian_date_of_naive_datetime_is_read_as_utc():
    # Tolerance: exact equality of the two conversions.
    aware = _utc(2026, 11, 29, 3, 0, 0)
    assert julian_date_from_utc(aware.replace(tzinfo=None)) == julian_date_from_utc(aware)
    # An offset-aware datetime is converted to UTC first.
    plus_two = datetime(2026, 11, 29, 5, 0, 0, tzinfo=timezone(timedelta(hours=2)))
    assert julian_date_from_utc(plus_two) == julian_date_from_utc(aware)


def test_jd_to_utc_round_trips_whole_seconds_across_1950_to_2049():
    # Tolerance: exact datetime equality at second and hour granularity.
    for start, stop, step in (
        ((1950, 1, 1), (1950, 1, 3), timedelta(seconds=1)),
        ((1972, 6, 30, 23, 59, 50), (1972, 7, 1, 0, 0, 10), timedelta(seconds=1)),
        ((2000, 2, 29, 23, 59, 50), (2000, 3, 1, 0, 0, 10), timedelta(seconds=1)),
        ((2049, 12, 31, 23, 59, 50), (2050, 1, 1, 0, 0, 10), timedelta(seconds=1)),
        ((1950, 1, 1), (2050, 1, 1), timedelta(hours=1)),
    ):
        moment = _utc(*start)
        end = _utc(*stop)
        while moment < end:
            assert jd_to_utc(julian_date_from_utc(moment)) == moment, moment
            moment += step


def test_jd_to_utc_round_trips_from_the_jd_side():
    # Tolerance: 1e-9 day (0.086 ms) on the JD side.  Each jd is built from whole
    # numbers instead of accumulated additions, so the test does not manufacture
    # its own rounding drift.
    for offset in range(366):  # every day of 1950
        jd = 2433282.5 + offset
        assert abs(julian_date_from_utc(jd_to_utc(jd)) - jd) < 1e-9, jd
    for hour in range(48):  # every hour across 2026-11-28/29
        jd = 2461373.0 + hour / 24.0
        assert abs(julian_date_from_utc(jd_to_utc(jd)) - jd) < 1e-9, jd
    for second in range(60):  # every second of a minute
        jd = 2461373.625 + second / 86400.0
        assert abs(julian_date_from_utc(jd_to_utc(jd)) - jd) < 1e-9, jd
    # Sub-second jds are kept: the nearest microsecond, not a whole second.
    sub_second = julian_date_from_utc(_utc(2026, 11, 29, 3, 0, 0)) + 0.000_000_5
    back = jd_to_utc(sub_second)
    assert back.second == 0
    assert back.microsecond != 0


def test_julian_centuries_are_double_and_zero_at_the_epoch():
    # Tolerance: exact for the epoch, 1e-12 centuries (38 microseconds) elsewhere.
    assert julian_centuries(J2000_JD) == 0.0
    assert julian_centuries(J2000_JD + JULIAN_CENTURY_DAYS) == 1.0
    reference = julian_date_from_utc(_utc(2026, 11, 29, 3, 0, 0))
    assert abs(julian_centuries(reference) - 0.2690930869267625) < 1e-12
    # A custom epoch is centred on that epoch.
    jd = julian_date_from_utc(_utc(2026, 11, 29, 3, 0, 0))
    assert abs(julian_centuries(jd, jd) - 0.0) < 1e-12
    assert julian_centuries(jd) == pytest.approx((jd - J2000_JD) / 36525.0)


def test_julian_dates_and_centuries_stay_double():
    # Tolerance: exact -- the module must not route JD or T through float32.
    jd = julian_date_from_utc(_utc(2026, 11, 29, 3, 0, 0))
    t_century = julian_centuries(jd)
    assert isinstance(jd, float)
    assert isinstance(t_century, float)
    assert precision.f32(jd) != jd, "JD bookkeeping must stay double"
    assert precision.f32(t_century) != t_century, "Julian centuries must stay double"
    # One second of JD is far below a double's spacing near 2.46e6 (4.7e-10 day),
    # and one second of *sidereal time* is what the model needs, so both survive.
    assert (jd + 1.0 / 86400.0) != jd
    assert (jd + 1.0 / 86400.0) - jd < 1.0 / 86400.0 * 1.001


def test_timeutils_rejects_unusable_input():
    for bad in (float("nan"), float("inf"), "-inf", "2461373.625", None):
        with pytest.raises((TypeError, ValueError)):
            gmst_hours(bad)
        with pytest.raises((TypeError, ValueError)):
            julian_centuries(bad)
    with pytest.raises(TypeError):
        julian_date_from_utc("2026-11-29")
    with pytest.raises(ValueError):
        jd_to_utc(-1.0)  # before datetime's 0001-01-01 range
    with pytest.raises(ValueError):
        jd_to_utc(2451545.0 + 1e12)  # past datetime's 9999-12-31 range
    with pytest.raises(TypeError):
        normalize_deg(None)
    with pytest.raises(ValueError):
        normalize_deg(float("nan"))
    with pytest.raises(TypeError):
        lst_hours("12.0", -73.9713)
    with pytest.raises(ValueError):
        lst_hours(12.0, float("inf"))


def test_gmst_matches_skyfield_on_the_same_ut1_instant():
    # Tolerance: SIDEREAL_TOLERANCE_HOURS (0.4 ms of time).  Skyfield is given its
    # own UT1 Julian date, so the only difference left is the constants each
    # implementation carries (IAU 2000 vs Skyfield's stored ERO constant).
    for spec, moment in zip(SAMPLE_INSTANTS, _skyfield_moments(), strict=True):
        expected = float(moment.gmst)
        got = gmst_hours(float(moment.ut1))
        assert abs(got - expected) < SIDEREAL_TOLERANCE_HOURS, (spec, got, expected)
        # The same instant expressed as UTC must not be confused with UT1: feeding
        # the UTC jd is a different (policy) answer, not a bug in the polynomial.
        utc_got = gmst_hours(julian_date_from_utc(_utc(*spec)))
        expected_utc_shift = float(moment.dut1) * SIDEREAL_RATE / 3600.0
        assert abs(utc_got - (expected - expected_utc_shift)) < DUT1_RESIDUAL_TOLERANCE_HOURS, (
            spec,
            utc_got,
            expected,
        )


def test_gmst_uses_the_dut1_zero_policy_and_says_so():
    # Tolerance: exact for the policy value itself.
    assert dut1_seconds() == 0.0
    assert DUT1_SECONDS == 0.0
    assert timeutils.DUT1_SECONDS == DUT1_SECONDS
    # The policy is visible in the docstrings, which is where a caller meets it.
    assert "DUT1 = 0.0" in gmst_hours.__doc__
    assert "UT1 - UTC" in dut1_seconds.__doc__
    # Skyfield's own UT1 - UTC at the reference instant, for the record: the policy
    # error is a fraction of a second, far under the model's 1 s clock.
    moment = _skyfield_moments()[0]
    assert abs(float(moment.dut1)) < 1.0


def test_dut1_sidereal_seconds_is_the_policy_term_gmst_moves_by():
    # Tolerance: 1e-12 s on the arithmetic, 1e-4 s against what gmst_hours actually
    # moves for a one-second JD step: near JD 2.46e6 a double resolves 4.7e-10 days
    # (40 microseconds), so the step itself is not exact, and the ERO rate constant
    # differs from SIDEREAL_RATE in the 8th decimal place.
    assert dut1_sidereal_seconds(0.0) == 0.0
    assert dut1_sidereal_seconds(dut1_seconds()) == 0.0
    assert dut1_sidereal_seconds(1.0) == pytest.approx(SIDEREAL_RATE, abs=1e-12)
    assert dut1_sidereal_seconds(-0.5) == pytest.approx(-0.5 * SIDEREAL_RATE, abs=1e-12)

    jd = julian_date_from_utc(_utc(2026, 11, 29, 3, 0, 0))
    moved_hours = ((gmst_hours(jd + 1.0 / 86400.0) - gmst_hours(jd)) % 24.0) * 3600.0
    assert abs(moved_hours - dut1_sidereal_seconds(1.0)) < 1e-4

    for bad in ("0.5", None, float("nan"), float("inf")):
        with pytest.raises((TypeError, ValueError)):
            dut1_sidereal_seconds(bad)


def test_gmst_at_j2000_is_the_era_polynomial_plus_the_precession_term():
    # Test vector generated by the implementation and cross-checked with Skyfield:
    # GMST at JD 2451545.0 (2000-01-01 12:00 UT1) = 18.697374827409 h.
    # Tolerance: 1e-9 hours (3.6 microseconds).
    assert abs(gmst_hours(J2000_JD) - 18.6973748274) < 1e-9
    # The ERO part alone (0.77905727328248144 turns) is 18.697374558 h; the extra
    # 0.00000027 h is the 0.014506 arcsecond constant term of Circular 179.
    era_only = 0.77905727328248144 * 24.0
    assert abs((gmst_hours(J2000_JD) - era_only) * 54000.0 - 0.014506) < 1e-6


def test_gmst_stays_in_range_and_gains_a_sidereal_interval_per_solar_day():
    # Tolerance: 1e-6 hours (3.6 ms) on the daily gain, 0.01 s on the SI-second form.
    sidereal_gain_hours = 24.0 * (SIDEREAL_RATE - 1.0)
    for jd_start in (2433282.5, 2451545.0, 2461373.5, 2469807.5):
        gain_hours = (gmst_hours(jd_start + 1.0) - gmst_hours(jd_start)) % 24.0
        assert abs(gain_hours - sidereal_gain_hours) < 1e-6, jd_start
        # GMST's own seconds are sidereal seconds, so the gain measured in them
        # (236.5554 s) is the UT1 shortfall (235.9095 s) seen through SIDEREAL_RATE.
        gain_sidereal_seconds = gain_hours * 3600.0
        ut1_shortfall = SECONDS_PER_DAY - SECONDS_PER_SIDEREAL_DAY
        assert abs(gain_sidereal_seconds - ut1_shortfall * SIDEREAL_RATE) < 0.01, jd_start

    moment = _utc(1950, 1, 1)
    end = _utc(2050, 1, 1)
    while moment < end:
        gmst = gmst_hours(julian_date_from_utc(moment))
        lst = lst_hours(gmst, BEACON.longitude_degrees)
        assert 0.0 <= gmst < 24.0, moment
        assert 0.0 <= lst < 24.0, moment
        moment += timedelta(hours=3)


def test_lst_hours_adds_east_positive_longitude_to_gmst():
    # Tolerance: 1e-9 hours (3.6 microseconds).
    gmst = gmst_hours(julian_date_from_utc(_utc(2026, 11, 29, 3, 0, 0)))
    beacon_hours = BEACON.longitude_degrees / 15.0
    lst = lst_hours(gmst, BEACON.longitude_degrees)
    assert abs(lst - ((gmst + beacon_hours) % 24.0)) < 1e-9
    assert abs(((lst - gmst) % 24.0) - (beacon_hours % 24.0)) < 1e-9
    expected_lst = (gmst + BEACON.lst_offset_hours) % 24.0
    assert abs(lst - expected_lst) < 1e-9, "must match Observer.lst_offset_hours"

    # Wrapping and the sign of longitude.
    assert lst_hours(0.0, 180.0) == 12.0
    assert lst_hours(0.0, -180.0) == 12.0
    assert lst_hours(23.5, 90.0) == 5.5  # +6 h wraps past midnight
    assert lst_hours(1.0, -45.0) == 22.0  # -3 h wraps below zero
    assert lst_hours(12.0, 0.0) == 12.0
    # A whole number of rotations of longitude changes nothing.
    assert abs(lst_hours(gmst, 360.0) - gmst) < 1e-9


def test_normalize_deg_and_hours_wrap_into_their_ranges():
    # Tolerance: exact for the pinned values, 1e-9 elsewhere.
    assert normalize_deg(0.0) == 0.0
    assert normalize_deg(360.0) == 0.0
    assert normalize_deg(-1.0) == 359.0
    assert normalize_deg(720.5) == 0.5
    assert normalize_deg(-360.5) == 359.5
    assert normalize_deg(1e8) == 280.0
    assert normalize_hours(0.0) == 0.0
    assert normalize_hours(24.0) == 0.0
    assert normalize_hours(-0.5) == 23.5
    assert normalize_hours(47.5) == 23.5
    assert normalize_hours(-24.0) == 0.0

    for value in (-1e6, -720.25, -0.001, 0.0, 359.999, 360.001, 1e6):
        degrees = normalize_deg(value)
        hours = normalize_hours(value)
        assert 0.0 <= degrees < 360.0
        assert 0.0 <= hours < 24.0
        # Both are reductions by whole turns / whole days.
        assert abs((value - degrees) / 360.0 - round((value - degrees) / 360.0)) < 1e-9
        assert abs((value - hours) / 24.0 - round((value - hours) / 24.0)) < 1e-9


def test_timeutils_does_not_import_the_float32_helpers():
    # The module must keep JD and T arithmetic in doubles, so it may not reach for
    # precision.py at all (the f32 checks above prove the values stay double).
    source = (SRC / "skymodel" / "timeutils.py").read_text(encoding="utf-8")
    assert "from skymodel import precision" not in source
    assert "from skymodel.precision import" not in source
    assert "precision." not in source
    assert "numpy" not in source
    assert math.isclose(JULIAN_CENTURY_DAYS, 36525.0)
    assert math.isclose(J2000_JD, 2451545.0)
    assert math.isclose(JD_AT_MARCH_ORIGIN, 1721119.5)
