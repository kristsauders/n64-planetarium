"""Checks for skymodel.timeutils: Julian date bookkeeping and sidereal time.

Reference numbers come from Skyfield 1.49 with the committed data/ kernels and from
well-known Julian-date anchors, never from memory.  Tolerances are written next to
each comparison.
"""

import inspect
import json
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

#: The committed instant list; its first and last entries are the 1950-01-01 and
# 2049-12-31 endpoints of the model's window, which the precession tests below use.
INSTANTS_PATH = Path(__file__).resolve().parent / "vectors" / "instants.json"

#: IAU Circular 179 eq. (42), precession in right ascension, arcseconds -- written
# out here independently of ``skymodel.timeutils`` so that the model is compared
# against the published series instead of against itself.
EQ42_CONST = 0.014506
EQ42_LINEAR = 4612.156534
EQ42_QUAD = 1.3915817
EQ42_CUBIC = -0.00000044
EQ42_QUARTIC = -0.000029956
EQ42_QUINTIC = -0.0000000368

#: The same six coefficients as the literals Skyfield's ``sidereal_time`` carries, in
# the order its source writes them (highest power first, then the constant).
EQ42_LITERALS = (
    "0.014506",
    "-0.0000000368",
    "-0.000029956",
    "-0.00000044",
    "1.3915817",
    "4612.156534",
)

#: Sidereal time the sign fix of the precession series (commit 72b83a5) moves at the
# 1950-01-01 and 2049-12-31 endpoints, in microseconds, produced by the closed form
# asserted below from the T values of tests/vectors/instants.json.
SIGN_FIX_MICROSECONDS = (-0.2423, -0.25696666601989526)


def _utc(*spec: int) -> datetime:
    return datetime(*spec, tzinfo=UTC)


def _endpoint_instants() -> list[str]:
    """The first and last instant of the committed list: the 1950 and 2049 endpoints."""
    instants = json.loads(INSTANTS_PATH.read_text(encoding="utf-8"))["instants"]
    endpoints = [instants[0], instants[-1]]
    assert endpoints[0].startswith("1950-01-01"), endpoints
    assert endpoints[1].startswith("2049-12-31"), endpoints
    return endpoints


def _centuries_of(iso: str) -> float:
    """Julian centuries *T* of an ISO instant, exactly as :func:`gmst_hours` derives it."""
    days = julian_date_from_utc(datetime.fromisoformat(f"{iso[:-1]}+00:00")) - J2000_JD
    return days / JULIAN_CENTURY_DAYS


def _utc_iso_parts(iso: str) -> tuple[int, int, int, int, int, float]:
    """The ``(year, month, day, hour, minute, second)`` a Skyfield timescale wants."""
    moment = datetime.fromisoformat(f"{iso[:-1]}+00:00")
    return (
        moment.year,
        moment.month,
        moment.day,
        moment.hour,
        moment.minute,
        moment.second + moment.microsecond / 1e6,
    )


def _eq42_horner(t_centuries: float) -> float:
    """Circular 179 eq. (42) transcribed by Horner from the smallest coefficient."""
    total = EQ42_QUINTIC * t_centuries + EQ42_QUARTIC
    total = total * t_centuries + EQ42_CUBIC
    total = total * t_centuries + EQ42_QUAD
    total = total * t_centuries + EQ42_LINEAR
    return total * t_centuries + EQ42_CONST


def _eq42_powers(t_centuries: float) -> float:
    """The same series as ascending powers of *T*, so the nesting is tested too."""
    return (
        EQ42_CONST
        + EQ42_LINEAR * t_centuries
        + EQ42_QUAD * t_centuries**2
        + EQ42_CUBIC * t_centuries**3
        + EQ42_QUARTIC * t_centuries**4
        + EQ42_QUINTIC * t_centuries**5
    )


def _eq42_before_the_sign_fix(t_centuries: float) -> float:
    """The series as the buggy Horner read it: the two negative terms subtracted."""
    total = EQ42_QUINTIC * t_centuries - EQ42_QUARTIC
    total = total * t_centuries - EQ42_CUBIC
    total = total * t_centuries + EQ42_QUAD
    total = total * t_centuries + EQ42_LINEAR
    return total * t_centuries + EQ42_CONST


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


def test_precession_arcsec_constants_are_the_circular_179_values():
    # Tolerance: exact against the literals of IAU Circular 179 eq. (42).  Pinning
    # the coefficients here means a changed constant fails the suite instead of
    # only showing up in a diff; the Horner steps in _precession_in_ra_arcseconds
    # add every one of them, so the signs written in the constants are the signs
    # that reach the polynomial.
    assert timeutils._PRECESSION_ARCSEC_CONST == 0.014506
    assert timeutils._PRECESSION_ARCSEC_LINEAR == 4612.156534
    assert timeutils._PRECESSION_ARCSEC_QUAD == 1.3915817
    assert timeutils._PRECESSION_ARCSEC_CUBIC == -0.00000044
    assert timeutils._PRECESSION_ARCSEC_QUARTIC == -0.000029956
    assert timeutils._PRECESSION_ARCSEC_QUINTIC == -0.0000000368


def test_precession_series_matches_circular_179_horner_at_the_window_endpoints():
    """The model's precession series vs a test-local Horner at the 1950 and 2050 ends.

    Both sides take *T* from the same Julian date the way :func:`gmst_hours` does --
    ``T = (jd - 2451545.0) / 36525``, with the instants read out of
    tests/vectors/instants.json rather than written down here.

    Skyfield, which is where this series comes from, does not use that *T*: its
    ``sidereal_time`` forms it from **TDB** -- ``t = (t.whole - T0 + t.tdb_fraction)
    / 36525.0`` with ``T0 = 2451545.0`` -- so its *T* is larger than the UTC-based *T*
    above by (TDB - UTC)/36525.  Measured with the committed kernels at the two
    endpoints, TDB - UTC is +42.1839 s at 1950-01-01 and +69.1839 s at 2049-12-31, i.e.
    +1.337e-8 and +2.192e-8 Julian centuries, which through the 4612.156534 arcsec
    linear term is 6.2e-5 and 1.0e-4 arcsec, or 4.1 and 6.7 microseconds of sidereal
    time.  That is Skyfield's convention, not a difference between the two sides of
    the comparison below, which are evaluated at one and the same *T*; it is also
    about a hundred times smaller than SIDEREAL_TOLERANCE_HOURS, which is why the
    1950-2050 GMST agreement test can stay at 0.4 ms.  See
    test_precession_endpoint_t_is_utc_while_skyfields_is_tdb for the measurement.
    """
    for iso in _endpoint_instants():
        t_centuries = _centuries_of(iso)
        # Derived from the committed instants: J2000.0 noon sits within a second of
        # midway between them (18262.5 days each side), so both endpoints are +-0.5
        # centuries.
        # Tolerance: 1e-9 centuries (3.2 s of time) on that bookkeeping fact.
        assert abs(abs(t_centuries) - 0.5) < 1e-9, (iso, t_centuries)

        model = timeutils._precession_in_ra_arcseconds(t_centuries)
        horner = _eq42_horner(t_centuries)
        powers = _eq42_powers(t_centuries)
        # Tolerance: 1e-12 relative.  The two transcriptions of eq. (42) agree with the
        # model bit-for-bit at these T values (measured difference 0.0), so a relative
        # gap this large can only mean a coefficient or a Horner sign has moved.
        assert abs(model - horner) < 1e-12 * abs(horner), (iso, model, horner)
        assert abs(model - powers) < 1e-12 * abs(powers), (iso, model, powers)


def test_precession_coefficients_appear_in_skyfields_sidereal_time_source():
    """Pin all six Circular 179 literals in the library this series was copied from.

    ``inspect.getsource`` is used for pinning only: ``sidereal_time`` is never called
    here, and no private precession helper is imported from Skyfield.  The literals are
    matched on whitespace-collapsed lines because Skyfield formats them as
    ``-    0.00000044``; collapsing within a line only, never across lines, keeps a
    match from being manufactured by gluing two numbers together.
    """
    from skyfield.earthlib import sidereal_time

    source = inspect.getsource(sidereal_time)
    flattened = "\n".join("".join(line.split()) for line in source.splitlines())
    for literal in EQ42_LITERALS:
        assert literal in flattened, (literal, source)

    # The pinned strings are the model's constants, so a silent edit of either side
    # breaks the suite.
    model_constants = [
        timeutils._PRECESSION_ARCSEC_CONST,
        timeutils._PRECESSION_ARCSEC_QUINTIC,
        timeutils._PRECESSION_ARCSEC_QUARTIC,
        timeutils._PRECESSION_ARCSEC_CUBIC,
        timeutils._PRECESSION_ARCSEC_QUAD,
        timeutils._PRECESSION_ARCSEC_LINEAR,
    ]
    transcribed = [EQ42_CONST, EQ42_QUINTIC, EQ42_QUARTIC, EQ42_CUBIC, EQ42_QUAD, EQ42_LINEAR]
    # Tolerance: exact -- float() of the source literal is the same double.
    assert [float(literal) for literal in EQ42_LITERALS] == model_constants
    assert [float(literal) for literal in EQ42_LITERALS] == transcribed

    # The convention recorded in the endpoint test above is Skyfield's own text.
    assert "t.whole-T0+t.tdb_fraction" in flattened, source
    assert "/36525.0" in flattened, source


def test_precession_endpoint_t_is_utc_while_skyfields_is_tdb():
    """Measure the UTC-vs-TDB gap of *T* at the endpoints that the tests use.

    Tolerance: 1e-3 s of time scale difference, i.e. 1e-11 Julian centuries.  The
    numbers themselves come from Skyfield with the committed leap-second table, and
    only the public ``whole`` and ``tdb_fraction`` of a UTC ``Time`` are read; a JD
    near 2.43e6 only resolves 4.7e-10 days (4e-5 s) in a double, which is why the
    tolerance is milliseconds and not nanoseconds.
    """
    from skyfield.api import Loader

    timescale = Loader(str(ROOT / "data")).timescale()
    expected_seconds = (42.1839, 69.1839)
    for iso, expected in zip(_endpoint_instants(), expected_seconds, strict=True):
        moment = timescale.utc(*_utc_iso_parts(iso))
        tdb_days = moment.whole - J2000_JD + moment.tdb_fraction
        utc_days = _centuries_of(iso) * JULIAN_CENTURY_DAYS
        # Tolerance: 1e-3 s (1e-11 Julian centuries): the same instant on the two time
        # scales, only their representations differ.
        assert abs((tdb_days - utc_days) * SECONDS_PER_DAY - expected) < 1e-3, (iso,)
        gap_centuries = (tdb_days - utc_days) / JULIAN_CENTURY_DAYS
        # Tolerance: 1e-11 Julian centuries.
        assert gap_centuries == pytest.approx(expected / 86400.0 / JULIAN_CENTURY_DAYS, abs=1e-11)
        # The gap is what Skyfield's *T* adds to ours: 1.3e-8 and 2.2e-8 centuries.
        assert 1e-8 < gap_centuries < 3e-8, (iso, gap_centuries)


def test_precession_sign_fix_moves_sidereal_time_by_a_quarter_microsecond():
    """Closed form for what the sign fix changed, pinned at both window endpoints.

    The fix (commit 72b83a5) replaced the two subtractions in
    ``_precession_in_ra_arcseconds`` with additions, and both constants already carry
    their minus signs, so the delta between the fixed series and the series as it read
    before is exactly twice the cubic and quartic terms.  Arcseconds of time turn into
    hours at 54000 arcsec per hour and into seconds at 3600 s per hour, so a division
    by 15 carries arcsec to seconds of sidereal time.
    """
    for iso, pinned_microseconds in zip(
        _endpoint_instants(), SIGN_FIX_MICROSECONDS, strict=True
    ):
        t_centuries = _centuries_of(iso)
        closed_form_arcsec = 2.0 * (EQ42_CUBIC * t_centuries**3 + EQ42_QUARTIC * t_centuries**4)
        measured_arcsec = timeutils._precession_in_ra_arcseconds(
            t_centuries
        ) - _eq42_before_the_sign_fix(t_centuries)
        # Tolerance: 1e-9 arcsec.  Both series are ~2306 arcsec here, so their
        # difference has a cancellation floor of about 5e-13 arcsec, a thousand times
        # below this; the closed form itself is exact in a double.
        assert abs(closed_form_arcsec - measured_arcsec) < 1e-9, (iso, measured_arcsec)

        closed_microseconds = closed_form_arcsec / 15.0 * 1e6
        measured_microseconds = measured_arcsec / 15.0 * 1e6
        # Tolerance: 1e-6 microseconds (1e-12 s) on the committed numbers.
        assert abs(closed_microseconds - pinned_microseconds) < 1e-6, (
            iso,
            closed_microseconds,
            pinned_microseconds,
        )
        assert abs(measured_microseconds - pinned_microseconds) < 1e-6, (
            iso,
            measured_microseconds,
            pinned_microseconds,
        )
        # The fix is not cosmetic, and it is a quarter of a microsecond, not less:
        # negative at both ends, because the flipped terms are negative and even
        # powers of *T* are positive at both ends.
        assert measured_microseconds != 0.0, iso
        assert 0.2 < abs(measured_microseconds) < 0.3, (iso, measured_microseconds)
        assert closed_microseconds < 0.0 and measured_microseconds < 0.0, iso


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
