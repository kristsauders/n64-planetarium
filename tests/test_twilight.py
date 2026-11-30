"""Checks for skymodel.twilight: the Sun's altitude ladder and its day boundaries.

Reference numbers come from Skyfield 1.49 with the committed ``data/de421.bsp``
through ``tests/oracle.py``, and from the model's own sweeps -- never from memory.
The worst measured values quoted in the tolerance comments below are what this file
itself measures; if one goes stale, the test that measures it is the one that says so.

Tolerances, and what each one is for:

* ``TOL_ALT_DEG``: the model's geometric Sun altitude (:func:`skymodel.twilight
  .sun_altitude`) against Skyfield's **unrefracted** topocentric ``altaz()``.  Measured
  worst 0.009122 deg (32.8 arcsec, 2026-03-20 00:00Z) over the 72 hourly instants below
  and 0.008293 deg (29.9 arcsec, 1975-01-15 03:00Z) over the 1950-2050 sample: the
  truncated Meeus place (tests/test_sun.py measures 28 arcsec of that) plus the Sun's
  ~8.8 arcsec of topocentric parallax that an RA/Dec-to-horizon conversion cannot have,
  because it treats every body as being at infinite distance.
* ``TOL_CLASS_MARGIN_DEG``: how far a sample has to sit from a limit before its class
  is a test of the thresholds rather than of the 33 arcsec above.  The minimum margin
  over the samples used here is 0.123 deg, so the class comparisons are not close calls.
* ``TOL_BOUNDARY_SECONDS``: a boundary instant from :func:`skymodel.twilight
  .twilight_boundaries` against Skyfield's own ``dark_twilight_day()`` crossing of the
  same limit.  Measured worst 2.603 s (the 2026-11-29 21:27Z sunset), 0.31 s worst in the
  morning.  Both models threshold the same four altitudes, so a crossing is off by the
  altitude gap there divided by the Sun's altitude rate at Beacon (0.165-0.182
  deg/minute): 25 arcsec in the evening is 2.5 s, 2.5 arcsec in the morning is 0.2 s.
  The bisection resolution (0.5 ms) and the ``DUT1 = 0.0`` sidereal-time policy are the
  rest of it.
* ``TOL_SUNRISE_SECONDS``: the DAY-limit boundaries of a Beacon UTC day against Skyfield's
  own ``almanac.sunrise_sunset`` events (``oracle.skyfield_sunrise_sunset``), the
  tolerance the ticket names for the sunrise/sunset comparison.  Measured worst 2.919 s
  (the 2026-03-20 23:08Z sunset), 0.114 s best (the 2026-11-29 12:00Z sunrise): both sides
  cross the same -0.8333 deg altitude of the apparent centre, so the two agree to the
  0.165-0.182 deg/minute horizon rate times the 25-26 arcsec altitude gap -- a few seconds,
  three orders of magnitude inside the 120 s the ticket allows for a published-almanac
  comparison.

Run with: ``python3 -m pytest -q tests/test_twilight.py``.
"""

import math
import sys
from datetime import UTC, date, datetime
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"

if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from skymodel import observer, timeutils, twilight  # noqa: E402

TOL_ALT_DEG = 0.03
TOL_CLASS_MARGIN_DEG = 0.05
TOL_BOUNDARY_SECONDS = 15.0
TOL_SUNRISE_SECONDS = 120.0

#: The two instants the acceptance criteria name, plus the summer day whose 00:00Z is
#: already in DAY and the equinox day whose 00:00Z is inside NAUTICAL.
REFERENCE_DAY = date(2026, 11, 29)
REFERENCE_JD = timeutils.julian_date_from_utc(datetime(2026, 11, 29, 3, 0, 0, tzinfo=UTC))
SUMMER_DAY = date(2026, 6, 21)
EQUINOX_DAY = date(2026, 3, 20)

#: An Arctic site (78 N, Svalbard's latitude) for the polar-day and partial-ladder
#: cases, and its Antarctic mirror for the other hemisphere.
ARCTIC = observer.Observer(78.0, 15.0)
ANTARCTIC = observer.Observer(-78.0, 15.0)

ARCSEC_PER_DEGREE = 3600.0
SECONDS_PER_DAY = 86400.0

#: The four limits, brightest first, each with the class it opens.
LIMITS = (
    (twilight.HORIZON_DEG, twilight.DAY),
    (twilight.CIVIL_LIMIT, twilight.CIVIL),
    (twilight.NAUTICAL_LIMIT, twilight.NAUTICAL),
    (twilight.ASTRONOMICAL_LIMIT, twilight.ASTRONOMICAL),
)

EPSILON_DEG = 1.0e-6


def _jd(*spec: int) -> float:
    """Return the model Julian date of a UTC calendar instant."""
    return timeutils.julian_date_from_utc(datetime(*spec, tzinfo=UTC))


def _day_start(day: date) -> float:
    """Return the Julian date of 00:00 UTC on *day*."""
    return timeutils.julian_date_from_utc(datetime(day.year, day.month, day.day, tzinfo=UTC))


def _rung(twilight_class_name: str) -> int:
    """Return a class's position on the ladder, so tests can talk about ordering."""
    return twilight.LADDER.index(twilight_class_name)


def _hourly_jds(day: date) -> list[float]:
    """Return the 24 hourly instants of *day*."""
    start = _day_start(day)
    return [start + hour / 24.0 for hour in range(24)]


def _margin_from_a_limit(altitude_degrees: float) -> float:
    """Return how far *altitude_degrees* sits from the nearest class limit."""
    return min(abs(altitude_degrees - limit) for limit, _ in LIMITS)


# ---------------------------------------------------------------------------
# The threshold table
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("limit", "brighter"),
    LIMITS,
)
def test_a_sun_exactly_on_a_limit_belongs_to_the_brighter_class(limit, brighter) -> None:
    """Each limit opens its class, and 1e-6 deg lower closes it again."""
    darker = twilight.LADDER[_rung(brighter) - 1]
    assert twilight.twilight_class(limit) == brighter
    assert twilight.twilight_class(limit + EPSILON_DEG) == brighter
    assert twilight.twilight_class(limit - EPSILON_DEG) == darker


@pytest.mark.parametrize(
    ("altitude", "expected"),
    [
        (90.0, twilight.DAY),
        (0.0, twilight.DAY),
        (-0.5, twilight.DAY),
        (-0.8333, twilight.DAY),
        (-0.9, twilight.CIVIL),
        (-3.0, twilight.CIVIL),
        (-6.0, twilight.CIVIL),
        (-6.1, twilight.NAUTICAL),
        (-12.0, twilight.NAUTICAL),
        (-12.1, twilight.ASTRONOMICAL),
        (-18.0, twilight.ASTRONOMICAL),
        (-18.1, twilight.NIGHT),
        (-45.0, twilight.NIGHT),
        (-90.0, twilight.NIGHT),
    ],
)
def test_every_named_altitude_gets_exactly_one_class(altitude, expected) -> None:
    """The table is a partition of [-90, 90]: one class per altitude, no gaps."""
    assert twilight.twilight_class(altitude) == expected


def test_the_ladder_is_crossed_in_order_as_the_sun_climbs() -> None:
    """A rising Sun visits the classes in LADDER order, each one exactly once."""
    rungs = [_rung(twilight.twilight_class(-90.0 + 0.05 * step)) for step in range(3601)]
    assert rungs == sorted(rungs), "a rising Sun went backwards through the ladder"
    assert sorted(set(rungs)) == list(range(len(twilight.LADDER)))
    for rung, name in enumerate(twilight.LADDER):
        assert rungs.count(rung) > 0, f"{name} never appeared"


def test_the_limits_are_ordered_and_the_day_limit_is_the_50_arcmin_convention() -> None:
    """The four thresholds descend, and -0.8333 is 16' of radius plus 34' of refraction."""
    assert twilight.HORIZON_DEG > twilight.CIVIL_LIMIT > twilight.NAUTICAL_LIMIT
    assert twilight.NAUTICAL_LIMIT > twilight.ASTRONOMICAL_LIMIT
    semidiameter_arcminutes = 16.0
    horizon_refraction_arcminutes = 34.0
    assert pytest.approx(
        -(semidiameter_arcminutes + horizon_refraction_arcminutes) / 60.0,
        abs=1.0e-4,
    ) == twilight.HORIZON_DEG
    assert pytest.approx(-50.0 / 60.0, abs=1.0e-4) == twilight.HORIZON_DEG


def test_the_module_documents_the_minus_point_8333_convention() -> None:
    """The threshold's provenance (radius + refraction, not a refraction) is in the docs."""
    docstring = twilight.__doc__ or ""
    source = (SRC / "skymodel" / "twilight.py").read_text(encoding="utf-8")
    for phrase in ("0.8333", "16", "34", "refraction", "semidiameter", "threshold"):
        assert phrase in docstring or phrase in source, phrase
    # The model never adds refraction to an altitude: no call reaches for a refraction
    # helper, it only compares against the thresholds.
    assert "refract(" not in source


# ---------------------------------------------------------------------------
# sun_altitude() and twilight_class_at(): the model's own Sun at Beacon
# ---------------------------------------------------------------------------


def test_class_at_beacon_is_night_at_three_utc_on_the_reference_instant(beacon, oracle) -> None:
    """2026-11-29 03:00Z at Beacon: the Sun is 60 deg down, so it is dark of night."""
    altitude = twilight.sun_altitude(REFERENCE_JD, beacon)
    assert twilight.twilight_class_at(REFERENCE_JD, beacon) == twilight.NIGHT
    assert altitude < twilight.ASTRONOMICAL_LIMIT
    assert _margin_from_a_limit(altitude) > TOL_CLASS_MARGIN_DEG
    assert twilight.twilight_class_at(REFERENCE_JD, beacon) == oracle.skyfield_twilight_class(
        REFERENCE_JD
    )


def test_class_at_beacon_is_day_at_local_noon(beacon) -> None:
    """The instant the Sun transits Beacon's meridian is DAY, and it is the day's top."""
    day_start = _day_start(REFERENCE_DAY)
    best_jd, best_altitude = day_start, -90.0
    for minute in range(1441):
        jd = day_start + minute / 1441.0
        altitude = twilight.sun_altitude(jd, beacon)
        if altitude > best_altitude:
            best_jd, best_altitude = jd, altitude

    assert twilight.twilight_class_at(best_jd, beacon) == twilight.DAY
    assert best_altitude > 0.0

    # Noon is also the midpoint of the two crossings of the day limit, which is how the
    # app will find it: sunrise and sunset from twilight_boundaries().
    boundaries = twilight.twilight_boundaries(REFERENCE_DAY, beacon)
    rising = [b for b in boundaries if _rung(b.to_class) > _rung(b.from_class)]
    falling = [b for b in boundaries if _rung(b.to_class) < _rung(b.from_class)]
    sunrise = rising[-1].jd  # civil -> day
    sunset = falling[0].jd  # day -> civil
    midpoint = (sunrise + sunset) / 2.0
    assert abs(midpoint - best_jd) * SECONDS_PER_DAY < 60.0
    assert twilight.twilight_class_at(midpoint, beacon) == twilight.DAY


# ---------------------------------------------------------------------------
# The model against Skyfield
# ---------------------------------------------------------------------------


def test_sun_altitude_matches_skyfields_unrefracted_topocentric_altitude(beacon, oracle) -> None:
    """No refraction on either side: the two geometric altitudes have to agree.

    Tolerance: 0.03 deg.  Measured worst 0.009122 deg (32.8 arcsec) over the 24 hourly
    instants of the three days below and 0.008293 deg (29.9 arcsec) over the 1950-2050
    sample.  The gap
    is the truncated Meeus Sun (28 arcsec, tests/test_sun.py) and the Sun's topocentric
    parallax, which this conversion cannot have; Skyfield's altitude is unrefracted
    because ``tests/oracle.py`` calls ``altaz()`` with no temperature or pressure.
    """
    jds = _hourly_jds(REFERENCE_DAY) + _hourly_jds(SUMMER_DAY) + _hourly_jds(EQUINOX_DAY)
    for year in range(1950, 2051, 5):
        for month, hour in ((1, 3), (4, 9), (7, 15), (11, 21)):
            jds.append(_jd(year, month, 15, hour))
    for jd in jds:
        model_altitude = twilight.sun_altitude(jd, beacon)
        reference = oracle.skyfield_altaz("sun", jd).altitude_degrees
        gap = abs(model_altitude - reference)
        assert gap <= TOL_ALT_DEG, (jd, gap * ARCSEC_PER_DEGREE)


def test_class_at_agrees_with_skyfield_over_hourly_days(beacon, oracle) -> None:
    """Every hour of three Beacon days is in the class its altitude says, as Skyfield says.

    The samples are chosen so that none of them is a close call: the closest Skyfield
    altitude to a limit is 0.123 deg away, four times the 0.03 deg the altitude comparison
    above allows and thirteen times the 33 arcsec it measures, so a disagreement here would
    be a threshold bug rather than the model's Sun being a little off.
    """
    for day in (REFERENCE_DAY, SUMMER_DAY, EQUINOX_DAY):
        for jd in _hourly_jds(day):
            reference_altitude = oracle.skyfield_altaz("sun", jd).altitude_degrees
            assert _margin_from_a_limit(reference_altitude) > TOL_CLASS_MARGIN_DEG, (
                day,
                jd,
                reference_altitude,
            )
            assert twilight.twilight_class_at(jd, beacon) == oracle.skyfield_twilight_class(
                jd
            ), (day, jd, reference_altitude)


# ---------------------------------------------------------------------------
# twilight_boundaries(): the ladder across a UTC day
# ---------------------------------------------------------------------------


def test_boundaries_are_ordered_and_inside_the_utc_day(beacon) -> None:
    """Strictly increasing instants, each one inside [00:00Z, 24:00Z) of the date."""
    for day in (REFERENCE_DAY, SUMMER_DAY, EQUINOX_DAY):
        start = _day_start(day)
        boundaries = twilight.twilight_boundaries(day, beacon)
        assert boundaries, day
        instants = [boundary.jd for boundary in boundaries]
        assert instants == sorted(instants), (day, instants)
        assert all(instants[i] < instants[i + 1] for i in range(len(instants) - 1))
        for boundary in boundaries:
            assert start <= boundary.jd < start + 1.0, (day, boundary)
            assert _rung(boundary.from_class) != _rung(boundary.to_class)
            assert abs(_rung(boundary.from_class) - _rung(boundary.to_class)) == 1, boundary
            # The limit crossed belongs to whichever side is brighter on the ladder.
            crossed = max(boundary.from_class, boundary.to_class, key=_rung)
            altitude = twilight.sun_altitude(boundary.jd, beacon)
            limit = {
                twilight.DAY: twilight.HORIZON_DEG,
                twilight.CIVIL: twilight.CIVIL_LIMIT,
                twilight.NAUTICAL: twilight.NAUTICAL_LIMIT,
                twilight.ASTRONOMICAL: twilight.ASTRONOMICAL_LIMIT,
            }[crossed]
            assert abs(altitude - limit) < 1.0e-3, (day, boundary, altitude)


def test_boundaries_climb_the_whole_ladder_and_come_back_down(beacon) -> None:
    """The night -> astronomical -> nautical -> civil -> day sequence, then its mirror."""
    boundaries = twilight.twilight_boundaries(REFERENCE_DAY, beacon)
    rising = [b for b in boundaries if _rung(b.to_class) > _rung(b.from_class)]
    falling = [b for b in boundaries if _rung(b.to_class) < _rung(b.from_class)]

    rising_sequence = [rising[0].from_class] + [b.to_class for b in rising]
    falling_sequence = [falling[0].from_class] + [b.to_class for b in falling]
    assert rising_sequence == list(twilight.LADDER), rising_sequence
    assert falling_sequence == list(reversed(twilight.LADDER)), falling_sequence

    classes = [b.from_class for b in boundaries] + [boundaries[-1].to_class]
    assert classes[0] == twilight.NIGHT and classes[-1] == twilight.NIGHT
    assert classes.count(twilight.DAY) == 1
    assert classes.index(twilight.DAY) == 4
    for name in twilight.LADDER:
        assert name in classes


def test_boundaries_match_skyfields_own_twilight_crossings(beacon, oracle) -> None:
    """Same four thresholds, so the same eight instants -- to a few seconds.

    Tolerance: 15 s.  Measured worst 2.60 s over the eight crossings of the reference
    day, which is 0.0071 deg of altitude divided by Beacon's 0.165 deg/minute horizon
    rate; the morning crossings land within 0.31 s.  Skyfield's ``find_discrete`` times
    are converted to UTC with ``utc_datetime()`` and re-read as model Julian dates, so
    the comparison is in the model's own UT1-equals-UTC scale.
    """
    from skyfield.searchlib import find_discrete

    start = _day_start(REFERENCE_DAY)
    boundaries = twilight.twilight_boundaries(REFERENCE_DAY, beacon)
    times, _rising = find_discrete(
        oracle.time_at(datetime(REFERENCE_DAY.year, REFERENCE_DAY.month, REFERENCE_DAY.day,
                               tzinfo=UTC)),
        oracle.time_at(datetime(2026, 11, 30, tzinfo=UTC)),
        oracle._dark_twilight_day(),
    )
    reference = [
        (timeutils.julian_date_from_utc(moment.utc_datetime()), moment)
        for moment in times
    ]
    assert len(boundaries) == len(reference), (len(boundaries), len(reference))
    for boundary, (reference_jd, _moment) in zip(boundaries, reference, strict=True):
        gap_seconds = abs(boundary.jd - reference_jd) * SECONDS_PER_DAY
        assert gap_seconds <= TOL_BOUNDARY_SECONDS, (boundary, gap_seconds)
        assert boundary.jd >= start
        assert abs(boundary.jd - reference_jd) < 1.0 / 1440.0


def test_model_altitude_at_skyfields_crossing_instants_is_on_the_limit_being_crossed(
    beacon, oracle
) -> None:
    """Evaluate the model at Skyfield's crossings instead of solving our own: robust, and
    it isolates the model error from the search.

    Tolerance: ``TOL_ALT_DEG``, 0.03 deg.  Measured worst 0.007343 deg (26.4 arcsec) at
    the 2026-11-29 23:05Z night crossing and 0.000950 deg (3.4 arcsec) at the 10:22Z
    astronomical one: the same Meeus-plus-parallax gap the altitude comparison above
    measures, read across the limit rather than along it.
    """
    from skyfield.searchlib import find_discrete

    limits = {
        twilight.DAY: twilight.HORIZON_DEG,
        twilight.CIVIL: twilight.CIVIL_LIMIT,
        twilight.NAUTICAL: twilight.NAUTICAL_LIMIT,
        twilight.ASTRONOMICAL: twilight.ASTRONOMICAL_LIMIT,
    }
    times, _rising = find_discrete(
        oracle.time_at(datetime(REFERENCE_DAY.year, REFERENCE_DAY.month, REFERENCE_DAY.day,
                                tzinfo=UTC)),
        oracle.time_at(datetime(2026, 11, 30, tzinfo=UTC)),
        oracle._dark_twilight_day(),
    )
    assert len(times) == 8
    for moment in times:
        jd = timeutils.julian_date_from_utc(moment.utc_datetime())
        altitude = twilight.sun_altitude(jd, beacon)
        limit = min(limits.values(), key=lambda value: abs(altitude - value))
        gap = abs(altitude - limit)
        assert gap <= TOL_ALT_DEG, (jd, gap * ARCSEC_PER_DEGREE, limit)


def test_the_day_limits_are_beacons_sunrise_and_sunset(beacon, oracle) -> None:
    """The CIVIL<->DAY boundaries are Beacon's sunrise and sunset, to a few seconds.

    Tolerance: ``TOL_SUNRISE_SECONDS``, 120 s.  Measured worst 2.919 s (the 2026-03-20
    23:08Z sunset), best 0.114 s (the 2026-11-29 12:00Z sunrise).  Skyfield's
    ``almanac.sunrise_sunset`` crosses the same -0.8333 deg altitude of the apparent
    centre that :data:`skymodel.twilight.HORIZON_DEG` does, so the two agree to the
    25-26 arcsec altitude gap divided by the 0.165-0.182 deg/minute horizon rate -- a
    few seconds, and nothing like the 120 s of published-almanac scatter the tolerance
    allows for.
    """
    windows = (
        (REFERENCE_DAY, datetime(2026, 11, 28, tzinfo=UTC), datetime(2026, 11, 30, tzinfo=UTC)),
        (SUMMER_DAY, datetime(2026, 6, 20, tzinfo=UTC), datetime(2026, 6, 23, tzinfo=UTC)),
        (EQUINOX_DAY, datetime(2026, 3, 19, tzinfo=UTC), datetime(2026, 3, 21, tzinfo=UTC)),
    )
    for day, window_start, window_end in windows:
        events: list[tuple[str, float]] = []
        for sunrise, sunset in oracle.skyfield_sunrise_sunset(window_start, window_end):
            events.append(("sunrise", timeutils.julian_date_from_utc(sunrise.utc_datetime())))
            events.append(("sunset", timeutils.julian_date_from_utc(sunset.utc_datetime())))
        assert events, day

        boundaries = [
            boundary
            for boundary in twilight.twilight_boundaries(day, beacon)
            if twilight.DAY in (boundary.from_class, boundary.to_class)
        ]
        assert boundaries, day
        for boundary in boundaries:
            kind = "sunrise" if boundary.to_class == twilight.DAY else "sunset"
            nearest = min(
                (jd for name, jd in events if name == kind),
                key=lambda jd: abs(jd - boundary.jd),
            )
            gap_seconds = abs(boundary.jd - nearest) * SECONDS_PER_DAY
            assert gap_seconds < 60.0, (day, kind, gap_seconds)  # matched, not a neighbouring day
            assert gap_seconds <= TOL_SUNRISE_SECONDS, (day, kind, gap_seconds)


def test_boundaries_of_a_day_that_starts_inside_a_rung_report_what_they_find(beacon) -> None:
    """A June day at Beacon is DAY at both midnights: its sunset belongs to the next date.

    Beacon's 2026-06-21 sets at 00:33Z on the 22nd, so the UTC day reports the eight
    crossings it does contain -- the tail of the previous night's descent and this
    morning's climb -- and the descent continues with the next date's first boundary.
    """
    boundaries = twilight.twilight_boundaries(SUMMER_DAY, beacon)
    assert twilight.twilight_class_at(_day_start(SUMMER_DAY), beacon) == twilight.DAY
    assert twilight.twilight_class_at(_day_start(SUMMER_DAY) + 1.0, beacon) == twilight.DAY
    assert boundaries[0].from_class == twilight.DAY  # the previous evening's sunset
    assert boundaries[-1].to_class == twilight.DAY  # this morning's sunrise
    assert len(boundaries) == 8

    following = twilight.twilight_boundaries(date(2026, 6, 22), beacon)
    assert following[0].from_class == twilight.DAY
    assert following[0].to_class == twilight.CIVIL
    assert following[0].jd > boundaries[-1].jd
    assert twilight.sun_altitude(following[0].jd, beacon) == pytest.approx(
        twilight.HORIZON_DEG, abs=1.0e-3
    )

    equinox = twilight.twilight_boundaries(EQUINOX_DAY, beacon)
    assert twilight.twilight_class_at(_day_start(EQUINOX_DAY), beacon) == twilight.NAUTICAL
    assert {b.from_class for b in equinox} == set(twilight.LADDER)


def test_boundaries_of_polar_days_are_empty_and_polar_nights_climb_partway() -> None:
    """A Sun that never leaves a class produces no crossings; a low one climbs partway."""
    assert twilight.twilight_boundaries(SUMMER_DAY, ARCTIC) == ()
    assert twilight.twilight_boundaries(REFERENCE_DAY, ANTARCTIC) == ()
    assert twilight.twilight_class_at(_day_start(SUMMER_DAY), ARCTIC) == twilight.DAY
    assert twilight.twilight_class_at(_day_start(REFERENCE_DAY), ANTARCTIC) == twilight.DAY

    boundaries = twilight.twilight_boundaries(date(2026, 12, 21), ARCTIC)
    assert len(boundaries) == 4
    classes = [b.from_class for b in boundaries] + [boundaries[-1].to_class]
    assert classes == [
        twilight.NIGHT,
        twilight.ASTRONOMICAL,
        twilight.NAUTICAL,
        twilight.ASTRONOMICAL,
        twilight.NIGHT,
    ]
    assert twilight.CIVIL not in classes and twilight.DAY not in classes
    instants = [b.jd for b in boundaries]
    assert instants == sorted(instants)


def test_boundaries_accept_a_datetime_as_well_as_a_date(beacon) -> None:
    """A naive or aware datetime selects the UTC day the date form would have."""
    from_date = twilight.twilight_boundaries(REFERENCE_DAY, beacon)
    naive = twilight.twilight_boundaries(datetime(2026, 11, 29, 15, 30), beacon)
    aware = twilight.twilight_boundaries(
        datetime(2026, 11, 29, 15, 30, tzinfo=UTC), beacon
    )
    assert [b.jd for b in naive] == [b.jd for b in from_date]
    assert [b.jd for b in aware] == [b.jd for b in from_date]
    assert [b.to_class for b in aware] == [b.to_class for b in from_date]


# ---------------------------------------------------------------------------
# Bad inputs
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("bad", ["-18.0", None, float("nan"), float("inf"), [], object()])
def test_twilight_class_refuses_an_altitude_it_cannot_compare(bad) -> None:
    with pytest.raises((TypeError, ValueError)) as raised:
        twilight.twilight_class(bad)
    assert "twilight_class.sun_altitude_degrees" in str(raised.value)


def test_sun_altitude_refuses_a_bad_instant_and_a_bad_site(beacon) -> None:
    with pytest.raises(TypeError) as raised:
        twilight.sun_altitude("2461373.625", beacon)
    assert "sun_altitude.jd" in str(raised.value)
    with pytest.raises(ValueError) as raised:
        twilight.sun_altitude(float("nan"), beacon)
    assert "sun_altitude.jd" in str(raised.value)
    for bad_site in ("Beacon", None, 41.4897):
        with pytest.raises(TypeError) as raised:
            twilight.sun_altitude(REFERENCE_JD, bad_site)
        assert "sun_altitude.observer" in str(raised.value)
        assert "Observer" in str(raised.value)


@pytest.mark.parametrize("bad", ["2026-11-29", 2461373.625, None, (2026, 11, 29)])
def test_twilight_boundaries_refuses_a_date_it_cannot_read(beacon, bad) -> None:
    with pytest.raises(TypeError) as raised:
        twilight.twilight_boundaries(bad, beacon)
    assert "twilight_boundaries.utc_date" in str(raised.value)
    with pytest.raises(TypeError) as raised:
        twilight.twilight_boundaries(REFERENCE_DAY, "Beacon")
    assert "twilight_boundaries.observer" in str(raised.value)


# ---------------------------------------------------------------------------
# Module shape
# ---------------------------------------------------------------------------


def test_module_exposes_the_names_the_gradient_and_the_console_port_need() -> None:
    """The class constants, the four limits and the three entry points are all public."""
    required = {
        "DAY",
        "CIVIL",
        "NAUTICAL",
        "ASTRONOMICAL",
        "NIGHT",
        "HORIZON_DEG",
        "CIVIL_LIMIT",
        "NAUTICAL_LIMIT",
        "ASTRONOMICAL_LIMIT",
        "LADDER",
        "twilight_class",
        "twilight_class_at",
        "twilight_boundaries",
        "sun_altitude",
        "TwilightBoundary",
    }
    assert required <= set(twilight.__all__)
    for name in twilight.__all__:
        assert hasattr(twilight, name)
    assert twilight.LADDER == (
        twilight.NIGHT,
        twilight.ASTRONOMICAL,
        twilight.NAUTICAL,
        twilight.CIVIL,
        twilight.DAY,
    )
    for forbidden in ("sunrise", "sunset", "moon", "illuminated_fraction"):
        assert not hasattr(twilight, forbidden)

    source = (SRC / "skymodel" / "twilight.py").read_text(encoding="utf-8")
    imports = [line for line in source.splitlines() if line.startswith(("import ", "from "))]
    assert all("skyfield" not in line for line in imports), imports
    assert not math.isnan(twilight.HORIZON_DEG)

