"""Sun and twilight oracle tests: the Meeus Sun and its horizon effects vs Skyfield.

docs/PLAN.md step 1 gives the sky model a numeric oracle, and this file is that
contract for the Sun: the truncated Meeus ch. 25 place (:mod:`skymodel.sun`), the
horizon coordinates the app draws from it at Beacon, the instants its altitude
crosses the -0.8333 deg day line, and the twilight class its altitude implies.  What
is compared is the number the app produces, so every comparison is made at **the
model's own instant** -- the Julian date the model holds (a UT1 Julian date, and
:func:`skymodel.timeutils.julian_date_from_utc` produces it by feeding UTC under the
``DUT1 = 0.0`` policy) handed to Skyfield as a UT1 Julian date, which is what
:func:`oracle.time_at` does with a plain number.  The alternative -- asking Skyfield
at the UTC datetime -- charges the model for the 13.2 s of UT1 - UTC it declines to
model at the 1950 endpoint, so it gets its own bound (:data:`TOL_SUNRISE_AS_FED_SECONDS`)
and its own row in ``docs/ACCURACY.md`` instead of loosening the position bound.

Four numbers are asserted:

* ``TOL_SUN_DEG`` (0.05 deg) on the apparent place: right ascension and declination
  against Skyfield's topocentric apparent ``radec(epoch='date')``, and altitude and
  azimuth against its **unrefracted** ``altaz()``, at 89 instants spread over
  1950-2049 including the ticket's 2026-11-29 03:00 UTC.  Measured worst 0.007715 deg
  (27.8 arcsec) of place, 0.008293 deg (29.9 arcsec) of altitude and 0.012681 deg
  (45.7 arcsec) of azimuth, all a fifth of the budget or less.
* ``TOL_SUNRISE_SECONDS`` (120 s) on the day line, and here the comparison is done the
  numerically robust way: **Skyfield's own sunrise and sunset instants** are taken from
  ``almanac.sunrise_sunset``, the model's Sun is evaluated *at* them, and the altitude
  it reports there is divided by the model's own altitude rate at that instant.  That
  quotient is how far the model's crossing would sit from Skyfield's, without this file
  running a horizon search of its own (which would add a second error to the thing being
  measured).  Measured worst 3.886 s over 14 days from 1950 to 2049.
* ``TOL_SUNRISE_AS_FED_SECONDS`` (120 s) on the same evaluation with the crossing read
  as the app reads a clock -- as a UTC instant converted under ``DUT1 = 0.0``.  Measured
   worst 15.482 s, and 13.24 s of that is Skyfield's own 1950 UT1 - UTC, i.e. the policy,
  not the Sun.
* categorical twilight equality on samples **clear of the band edges**: Skyfield's
  ``dark_twilight_day()`` class against :func:`skymodel.twilight.twilight_class_at` at
  every one of the 168 hourly Beacon instants of seven days spread over 1950-2049, each
  sample first shown to sit at least :data:`TWILIGHT_EDGE_BAND_DEG` from a limit.  The
  instants *inside* that band -- seconds either side of Skyfield's own twilight crossings
  -- are compared too and their disagreements recorded rather than failed: a class is a
  threshold, and a 0.01 deg place error has to flip it sometimes.  Measured 44
   disagreements over 448 edge samples, every one of them within 0.00416 deg of the limit
  it flipped.

Every number here comes from Skyfield 1.49 over the committed ``data/de421.bsp``; the
worst values are recorded in ``docs/ACCURACY.md`` and re-checked by
:func:`test_recorded_sun_rows_match_this_run`.
"""

from __future__ import annotations

import functools
import math
import re
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from skyfield import almanac
from skyfield.searchlib import find_discrete

from skymodel import coordinates, moon, sun, timeutils, twilight

if TYPE_CHECKING:
    from skyfield.timelib import Time

    from skymodel.observer import Observer


ROOT = Path(__file__).resolve().parent.parent
ACCURACY_DOC = ROOT / "docs" / "ACCURACY.md"

ARCSEC_PER_DEGREE = 3600.0
SECONDS_PER_DAY = 86400.0

# ---------------------------------------------------------------------------
# Tolerances (each one named next to the comparison it bounds, below)
# ---------------------------------------------------------------------------

#: The ticket's budget for a place: 0.05 deg = 3 arcmin, a fifth of the Moon's disc.
#: Asserted on the Sun's right ascension/declination and on its altitude and azimuth.
TOL_SUN_DEG = 0.05

#: The ticket's bound on a sunrise or sunset instant.  The model needs far less than
#: this against Skyfield (measured 3.886 s); the 120 s is room for a *published*
#: almanac, whose tabulated times carry minute-level rounding and site conventions.
TOL_SUNRISE_SECONDS = 120.0

#: The same instants with the crossing fed to the model the way the app feeds a clock:
#: a UTC instant read as UT1.  The extra 13.2 s at 1950 is the ``DUT1 = 0.0`` policy,
#: which docs/ACCURACY.md records as its own row rather than folding into the bound
#: above.
TOL_SUNRISE_AS_FED_SECONDS = 120.0

#: A twilight sample is "clear of the band edges" when Skyfield's own altitude sits at
#: least this far from every limit.  Five times the 0.010 deg worst Sun-altitude error
#: measured here, so a clear sample cannot be flipped by that error.
TWILIGHT_EDGE_BAND_DEG = 0.05

#: Guard on the Sun's altitude rate at a crossing used to turn an altitude error into
#: seconds of time.  Beacon's shallowest crossing in the sample is 226 deg/day (0.157
#: deg/minute); 30 deg/day (0.021 deg/minute) is the rate below which a crossing is so
#: tangential that the conversion stops meaning anything, and the test fails loudly
#: instead of dividing a 30 arcsec altitude error into a meaningless number of seconds.
MIN_ALTITUDE_RATE_DEG_PER_DAY = 30.0

#: Central-difference step for :func:`_altitude_rate_degrees_per_day`.
_RATE_STEP_DAYS = 60.0 / SECONDS_PER_DAY

#: How closely the numbers written into docs/ACCURACY.md must track today's run.
RECORDED_MATCH_DEG = 1e-4
RECORDED_MATCH_SECONDS = 1e-3
RECORDED_MATCH_COUNT = 1e-9

# ---------------------------------------------------------------------------
# The samples
# ---------------------------------------------------------------------------

#: The instants the acceptance criteria name, plus the model window's endpoints, the
#: J2000 epoch, the first day of the leap-second era, and Beacon's four 2026 season
#: middays.
FIXED_INSTANTS: tuple[tuple[int, int, int, int], ...] = (
    (2026, 11, 29, 3),
    (1950, 1, 1, 0),
    (2049, 12, 31, 23),
    (2000, 1, 1, 12),
    (1972, 1, 1, 0),
    (2026, 3, 20, 12),
    (2026, 6, 21, 12),
    (2026, 9, 23, 12),
    (2026, 12, 21, 12),
)

#: Every fifth year from 1950 to 2049, sampled at four hours spread over a day (a
#: pre-dawn, a morning, an evening and a late-night hour), so the sweep covers the
#: whole 99-year window and both sides of the meridian: 80 instants on top of the 9
#: fixed ones.
SPREAD_YEARS = range(1950, 2050, 5)
SPREAD_MONTH_HOUR = ((1, 3), (4, 12), (7, 21), (10, 6))

#: Days whose sunrise and sunset are compared with Skyfield's events: the reference day,
#: both 2026 solstices and equinox, and a season day every 7-8 years from 1950 to 2049
#: so the sample spans the whole window including the big-DUT1 1950s.
SUNRISE_DAYS: tuple[date, ...] = (
    date(1950, 1, 15),
    date(1957, 6, 21),
    date(1965, 3, 20),
    date(1972, 11, 29),
    date(1979, 9, 23),
    date(1986, 1, 15),
    date(1993, 6, 21),
    date(2000, 3, 20),
    date(2007, 11, 29),
    date(2014, 9, 23),
    date(2026, 11, 29),
    date(2035, 6, 21),
    date(2043, 12, 21),
    date(2049, 12, 31),
)

#: Days whose 24 hourly instants are classified: the reference day and a season day
#: from each decade of the window.
TWILIGHT_DAYS: tuple[date, ...] = (
    date(1950, 1, 15),
    date(1965, 6, 21),
    date(1978, 11, 29),
    date(1992, 3, 20),
    date(2005, 9, 23),
    date(2026, 11, 29),
    date(2049, 12, 21),
)

#: How far either side of a Skyfield twilight crossing an edge sample is taken, in
#: seconds.  Small enough that Skyfield's own altitude is inside a few tens of arcsec
#: of the limit, which is the situation a 0.01 deg place error can flip.
EDGE_OFFSETS_SECONDS: tuple[float, ...] = (1.0, 2.0, 5.0, 15.0)

#: The four class limits, brightest first.
LIMITS: tuple[tuple[float, str], ...] = (
    (twilight.HORIZON_DEG, twilight.DAY),
    (twilight.CIVIL_LIMIT, twilight.CIVIL),
    (twilight.NAUTICAL_LIMIT, twilight.NAUTICAL),
    (twilight.ASTRONOMICAL_LIMIT, twilight.ASTRONOMICAL),
)

ROW_RE = re.compile(
    r"^\|\s*`(?P<key>[a-z0-9-]+)`\s*\|\s*(?P<measured>[-+0-9.eE]+)\s*"
    r"\|\s*(?P<tolerance>[-+0-9.eE]+)\s*\|"
)

#: The sentence docs/ACCURACY.md uses to record the edge-band disagreements.
EDGE_RE = re.compile(
    r"(?P<disagreements>\d+) disagreements over (?P<edge_samples>\d+) edge samples"
)



@dataclass(frozen=True)
class PlaceGap:
    """One instant, the model's Sun, Skyfield's, and the angles between them."""

    jd: float
    radec_degrees: float
    geocentric_degrees: float
    parallax_degrees: float
    altitude_degrees: float
    azimuth_degrees: float


@dataclass(frozen=True)
class CrossingGap:
    """A Skyfield sunrise or sunset, and how far the model's crossing sits from it."""

    day: date
    kind: str
    instant: datetime
    model_jd: float
    as_fed_jd: float
    altitude_residual_degrees: float
    rate_degrees_per_day: float
    model_seconds: float
    as_fed_seconds: float
    dut1_seconds: float


@dataclass(frozen=True)
class ClassSample:
    """One instant, both twilight classes, and how clear of a limit it sat."""

    jd: float
    model_class: str
    skyfield_class: str
    margin_degrees: float
    clear: bool
    flip_degrees: float


@dataclass(frozen=True)
class AccuracyRecord:
    """A row of docs/ACCURACY.md that records a worst error this file measures."""

    key: str
    tolerance: float
    pick: str
    unit: str = "deg"
    match: float = RECORDED_MATCH_DEG


#: Each measurement this file asserts, the bound it is held to, and the docs/ACCURACY.md
#: row that records its worst value.
ACCURACY_RECORDS: tuple[AccuracyRecord, ...] = (
    AccuracyRecord(key="sun-radec-vs-oracle", tolerance=TOL_SUN_DEG, pick="radec"),
    AccuracyRecord(
        key="sun-geocentric-radec-vs-oracle", tolerance=TOL_SUN_DEG, pick="geocentric"
    ),
    AccuracyRecord(key="sun-altitude-vs-oracle", tolerance=TOL_SUN_DEG, pick="altitude"),
    AccuracyRecord(key="sun-azimuth-vs-oracle", tolerance=TOL_SUN_DEG, pick="azimuth"),
    AccuracyRecord(
        key="sun-sunrise-sunset-seconds",
        tolerance=TOL_SUNRISE_SECONDS,
        pick="crossing",
        unit="s",
        match=RECORDED_MATCH_SECONDS,
    ),
    AccuracyRecord(
        key="sun-sunrise-sunset-as-fed-seconds",
        tolerance=TOL_SUNRISE_AS_FED_SECONDS,
        pick="as-fed",
        unit="s",
        match=RECORDED_MATCH_SECONDS,
    ),
    AccuracyRecord(
        key="sun-twilight-edge-flip",
        tolerance=TWILIGHT_EDGE_BAND_DEG,
        pick="flip",
    ),
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _jd(year: int, month: int, day: int, hour: int) -> float:
    """Return the model's Julian date of a UTC calendar hour."""
    return timeutils.julian_date_from_utc(datetime(year, month, day, hour, tzinfo=UTC))


def _day_start(utc_day: date) -> datetime:
    """Return midnight UTC on *utc_day*."""
    return datetime(utc_day.year, utc_day.month, utc_day.day, tzinfo=UTC)


def _sample_instants() -> list[float]:
    """Return the 89 Sun instants: the fixed ones plus the 1950-2049 spread."""
    instants = [_jd(*spec) for spec in FIXED_INSTANTS]
    for year in SPREAD_YEARS:
        for month, hour in SPREAD_MONTH_HOUR:
            instants.append(_jd(year, month, 15, hour))
    return instants


def _separation_degrees(
    first_ra_hours: float,
    first_dec_degrees: float,
    second_ra_hours: float,
    second_dec_degrees: float,
) -> float:
    """Return the angle between two equatorial positions, in degrees."""
    first_ra, first_dec = math.radians(first_ra_hours * 15.0), math.radians(first_dec_degrees)
    second_ra, second_dec = math.radians(second_ra_hours * 15.0), math.radians(second_dec_degrees)
    cosine = (
        math.sin(first_dec) * math.sin(second_dec)
        + math.cos(first_dec) * math.cos(second_dec) * math.cos(first_ra - second_ra)
    )
    return math.degrees(math.acos(max(-1.0, min(1.0, cosine))))


def _azimuth_gap_degrees(first_degrees: float, second_degrees: float) -> float:
    """Return the angle between two azimuths, reduced to [0, 180] degrees."""
    gap = abs(first_degrees - second_degrees) % 360.0
    return min(gap, 360.0 - gap)


def _model_altaz(jd: float, site: Observer) -> tuple[float, float]:
    """Return the model's own altitude and azimuth of its apparent Sun, in degrees.

    :func:`skymodel.sun.sun_apparent_position` through :func:`skymodel.timeutils
    .gmst_hours` / :func:`skymodel.timeutils.lst_hours` and
    :func:`skymodel.coordinates.altaz_from_equatorial` -- the same chain
    :func:`skymodel.twilight.sun_altitude` runs, with the azimuth the app needs kept
    instead of dropped.
    """
    ra_hours, dec_degrees, _distance = sun.sun_apparent_position(jd)
    sidereal_hours = timeutils.lst_hours(timeutils.gmst_hours(jd), site.longitude_degrees)
    return coordinates.altaz_from_equatorial(
        ra_hours, dec_degrees, sidereal_hours, site.latitude_degrees
    )


def _margin_from_a_limit(altitude_degrees: float) -> float:
    """Return how far *altitude_degrees* sits from the nearest class limit."""
    return min(abs(altitude_degrees - limit) for limit, _ in LIMITS)


def _nearest_limit(altitude_degrees: float) -> float:
    """Return the class limit *altitude_degrees* sits closest to."""
    return min(LIMITS, key=lambda pair: abs(altitude_degrees - pair[0]))[0]


def _altitude_rate_degrees_per_day(jd: float, site: Observer) -> float:
    """Return the model's Sun-altitude rate at *jd*, degrees per day.

    A central difference over :data:`_RATE_STEP_DAYS` (one minute each way), which is
    the number that turns an arcsec of altitude error into seconds of crossing time.
    """
    high = twilight.sun_altitude(jd + _RATE_STEP_DAYS, site)
    low = twilight.sun_altitude(jd - _RATE_STEP_DAYS, site)
    return (high - low) / (2.0 * _RATE_STEP_DAYS)


# ---------------------------------------------------------------------------
# The measurements
# ---------------------------------------------------------------------------


def _place_gaps(oracle, site: Observer) -> tuple[PlaceGap, ...]:
    """Return the place gaps at every sampled instant.

    Three Skyfield answers per instant: the topocentric apparent place of date the
    horizon maths has to match, the **geocentric** apparent place the model's series
    actually is, and the unrefracted altitude/azimuth the app draws.  The gap between
    the first two is the Sun's topocentric parallax, which the model does not carry and
    which :func:`_place_gaps` reports so a residual can be charged to the right thing.
    """
    ephemeris = oracle.ephemeris()
    sun_body = ephemeris["sun"]
    earth = ephemeris["earth"]
    gaps: list[PlaceGap] = []
    for jd in _sample_instants():
        moment = oracle.time_at(jd)
        ra_hours, dec_degrees, _distance = sun.sun_apparent_position(jd)
        topocentric = oracle.skyfield_radec("sun", jd)
        geocentric_place = earth.at(moment).observe(sun_body).apparent()
        geocentric_ra, geocentric_dec, _au = geocentric_place.radec(epoch="date")
        topocentric_place = oracle.observer().at(moment).observe(sun_body).apparent()
        parallax = oracle.angular_separation_degrees(geocentric_place, topocentric_place)
        altitude, azimuth = _model_altaz(jd, site)
        reference = oracle.skyfield_altaz("sun", jd)
        gaps.append(
            PlaceGap(
                jd=jd,
                radec_degrees=_separation_degrees(
                    ra_hours, dec_degrees, topocentric.ra_hours, topocentric.dec_degrees
                ),
                geocentric_degrees=_separation_degrees(
                    ra_hours,
                    dec_degrees,
                    float(geocentric_ra.hours),
                    float(geocentric_dec.degrees),
                ),
                parallax_degrees=parallax,
                altitude_degrees=abs(altitude - reference.altitude_degrees),
                azimuth_degrees=_azimuth_gap_degrees(azimuth, reference.azimuth_degrees),
            )
        )
    return tuple(gaps)


def _crossing_gap(day: date, kind: str, event: Time, site: Observer) -> CrossingGap:
    """Score one Skyfield sunrise or sunset against the model evaluated at it.

    ``event.ut1`` is the crossing's Julian date on the time scale the model itself uses,
    so the altitude :func:`skymodel.twilight.sun_altitude` reports there is the model's
    error at the crossing with no time-scale term in it.  The as-fed variant feeds the
    same crossing through :func:`skymodel.timeutils.julian_date_from_utc`, which is what
    the app does with a UTC clock reading and which carries the ``DUT1 = 0.0`` policy.
    """
    model_jd = float(event.ut1)
    as_fed_jd = timeutils.julian_date_from_utc(event.utc_datetime())
    rate = _altitude_rate_degrees_per_day(model_jd, site)
    as_fed_rate = _altitude_rate_degrees_per_day(as_fed_jd, site)
    residual = twilight.sun_altitude(model_jd, site) - twilight.HORIZON_DEG
    as_fed_residual = twilight.sun_altitude(as_fed_jd, site) - twilight.HORIZON_DEG
    return CrossingGap(
        day=day,
        kind=kind,
        instant=event.utc_datetime(),
        model_jd=model_jd,
        as_fed_jd=as_fed_jd,
        altitude_residual_degrees=residual,
        rate_degrees_per_day=rate,
        model_seconds=residual / rate * SECONDS_PER_DAY,
        as_fed_seconds=as_fed_residual / as_fed_rate * SECONDS_PER_DAY,
        dut1_seconds=(model_jd - as_fed_jd) * SECONDS_PER_DAY,
    )


def _crossing_gaps(oracle, site: Observer) -> tuple[CrossingGap, ...]:
    """Return a gap for Beacon's sunrise and sunset on each sampled day.

    The window runs past the day's end because Beacon's 2057-style summer sunset falls
    a few minutes after UTC midnight and would otherwise be dropped; the pair is kept
    when its **sunrise** belongs to the day being scored.
    """
    gaps: list[CrossingGap] = []
    for day in SUNRISE_DAYS:
        start = _day_start(day)
        pairs = oracle.skyfield_sunrise_sunset(start, start + timedelta(days=2))
        for sunrise, sunset in pairs:
            if not start <= sunrise.utc_datetime() < start + timedelta(days=1):
                continue
            gaps.append(_crossing_gap(day, "sunrise", sunrise, site))
            gaps.append(_crossing_gap(day, "sunset", sunset, site))
    return tuple(gaps)


def _skyfield_twilight_crossings(oracle, day: date) -> tuple[Time, ...]:
    """Return Skyfield's ``dark_twilight_day()`` crossings of the UTC day of *day*."""
    start = _day_start(day)
    times, _directions = find_discrete(
        oracle.time_at(start),
        oracle.time_at(start + timedelta(days=1)),
        almanac.dark_twilight_day(oracle.ephemeris(), oracle.topos()),
    )
    return tuple(times)


def _class_sample(jd: float, oracle, site: Observer) -> ClassSample:
    """Classify one instant with both models and record how clear of a limit it sat."""
    model_altitude = twilight.sun_altitude(jd, site)
    reference_altitude = oracle.skyfield_altaz("sun", jd).altitude_degrees
    margin = _margin_from_a_limit(reference_altitude)
    agreement = twilight.twilight_class(model_altitude) == oracle.skyfield_twilight_class(jd)
    flip = 0.0 if agreement else abs(model_altitude - _nearest_limit(reference_altitude))
    return ClassSample(
        jd=jd,
        model_class=twilight.twilight_class(model_altitude),
        skyfield_class=oracle.skyfield_twilight_class(jd),
        margin_degrees=margin,
        clear=margin >= TWILIGHT_EDGE_BAND_DEG,
        flip_degrees=flip,
    )


def _hourly_samples(oracle, site: Observer) -> tuple[ClassSample, ...]:
    """Return the 24 hourly Beacon samples of each twilight day."""
    samples: list[ClassSample] = []
    for day in TWILIGHT_DAYS:
        start = timeutils.julian_date_from_utc(_day_start(day))
        samples.extend(_class_sample(start + hour / 24.0, oracle, site) for hour in range(24))
    return tuple(samples)


def _edge_samples(oracle, site: Observer) -> tuple[ClassSample, ...]:
    """Return the samples :data:`EDGE_OFFSETS_SECONDS` either side of a limit crossing."""
    samples: list[ClassSample] = []
    for day in TWILIGHT_DAYS:
        for crossing in _skyfield_twilight_crossings(oracle, day):
            for offset in EDGE_OFFSETS_SECONDS:
                for sign in (-1.0, 1.0):
                    samples.append(
                        _class_sample(
                            float(crossing.ut1) + sign * offset / SECONDS_PER_DAY,
                            oracle,
                            site,
                        )
                    )
    return tuple(samples)


_PLACE_FIELDS = {
    "radec": "radec_degrees",
    "geocentric": "geocentric_degrees",
    "altitude": "altitude_degrees",
    "azimuth": "azimuth_degrees",
}


def _worst_place(gaps: tuple[PlaceGap, ...], pick: str) -> float:
    """Return the largest place gap of one kind over the sampled instants."""
    field = _PLACE_FIELDS[pick]
    return max(getattr(gap, field) for gap in gaps)


def _worst_crossing(gaps: tuple[CrossingGap, ...], field: str) -> float:
    """Return the largest crossing offset, in seconds."""
    return max(abs(getattr(gap, field)) for gap in gaps)


def _worst_flip(samples: tuple[ClassSample, ...]) -> float:
    """Return how far from a limit the worst class disagreement sat."""
    return max((sample.flip_degrees for sample in samples), default=0.0)


def _disagreements(samples: tuple[ClassSample, ...]) -> list[ClassSample]:
    """Return the samples whose class differs from Skyfield's."""
    return [sample for sample in samples if sample.model_class != sample.skyfield_class]


def _measured_worst(record: AccuracyRecord, oracle, site: Observer) -> float:
    """Re-measure the value a docs/ACCURACY.md row is supposed to quote."""
    if record.pick in _PLACE_FIELDS:
        return _worst_place(_place_gaps(oracle, site), record.pick)
    if record.pick == "crossing":
        return _worst_crossing(_crossing_gaps(oracle, site), "model_seconds")
    if record.pick == "as-fed":
        return _worst_crossing(_crossing_gaps(oracle, site), "as_fed_seconds")
    if record.pick == "flip":
        return _worst_flip(_edge_samples(oracle, site))
    raise KeyError(f"unknown measurement {record.pick!r}")


def _recorded_rows() -> dict[str, tuple[float, float]]:
    """``{key: (measured, tolerance)}`` from the numeric rows of docs/ACCURACY.md."""
    rows: dict[str, tuple[float, float]] = {}
    for line in ACCURACY_DOC.read_text(encoding="utf-8").splitlines():
        match = ROW_RE.match(line.strip())
        if match is not None:
            rows[match.group("key")] = (
                float(match.group("measured")),
                float(match.group("tolerance")),
            )
    return rows


# ---------------------------------------------------------------------------
# The Sun's place: RA/Dec and Beacon altitude/azimuth
# ---------------------------------------------------------------------------


def test_sun_radec_and_altaz_vs_skyfield(oracle, beacon: Observer) -> None:
    """The apparent Sun's place and its horizon coordinates stay under 0.05 deg.

    Tolerance: ``TOL_SUN_DEG``, 0.05 deg.  Measured worst 0.007715 deg (27.8 arcsec) of
    right ascension/declination, 0.008293 deg (29.9 arcsec) of altitude and 0.012681 deg
    (45.7 arcsec) of azimuth over 89 instants: the nine fixed ones and 80 from every
    fifth year of 1950-2049 at four hours each, including the ticket's 2026-11-29
    03:00 UTC and both window endpoints.

    Skyfield is asked at the model's own Julian date, read as UT1, so what is measured is
    the truncated Meeus series and the horizon conversion -- not the ``DUT1 = 0.0``
    policy, which is charged its own row below.
    """
    gaps = _place_gaps(oracle, beacon)
    instants = [gap.jd for gap in gaps]
    assert len(gaps) == len(FIXED_INSTANTS) + len(list(SPREAD_YEARS)) * len(SPREAD_MONTH_HOUR)
    assert _jd(2026, 11, 29, 3) in instants
    assert _jd(1950, 1, 1, 0) in instants
    assert _jd(2049, 12, 31, 23) in instants

    for gap in gaps:
        assert gap.radec_degrees <= TOL_SUN_DEG, (gap.jd, gap.radec_degrees * ARCSEC_PER_DEGREE)
        assert gap.altitude_degrees <= TOL_SUN_DEG, (
            gap.jd,
            gap.altitude_degrees * ARCSEC_PER_DEGREE,
        )
        assert gap.azimuth_degrees <= TOL_SUN_DEG, (
            gap.jd,
            gap.azimuth_degrees * ARCSEC_PER_DEGREE,
        )


def test_sun_place_gap_is_the_geocentric_gap_plus_the_parallax_it_lacks(
    oracle, beacon: Observer
) -> None:
    """The topocentric place gap is the model's own place gap plus solar parallax.

    :func:`skymodel.sun.sun_apparent_position` is the **geocentric** Sun: an
    RA/Dec-to-horizon conversion has no distance in it, so the model cannot carry the
    Sun's topocentric parallax.  By the triangle inequality the two place gaps can differ
    by no more than the angle between Skyfield's own geocentric and topocentric answers,
    which is what this asserts pair by pair -- so the 0.05 deg row above is the series
    plus a term the model does not have, and not a loose series.  The last line bounds
    that term against the budget instead of against a quoted solar parallax: measured
    worst 8.795 arcsec, under a quarter of :data:`TOL_SUN_DEG`.
    """
    ephemeris = oracle.ephemeris()
    sun_body = ephemeris["sun"]
    earth = ephemeris["earth"]
    gaps = _place_gaps(oracle, beacon)
    for jd, gap in zip(_sample_instants(), gaps, strict=True):
        moment = oracle.time_at(jd)
        geocentric = earth.at(moment).observe(sun_body).apparent()
        topocentric = oracle.observer().at(moment).observe(sun_body).apparent()
        parallax = oracle.angular_separation_degrees(geocentric, topocentric)
        assert abs(gap.radec_degrees - gap.geocentric_degrees) <= parallax, (
            gap.jd,
            gap.radec_degrees * ARCSEC_PER_DEGREE,
            gap.geocentric_degrees * ARCSEC_PER_DEGREE,
            parallax * ARCSEC_PER_DEGREE,
        )
        assert gap.geocentric_degrees <= TOL_SUN_DEG, (
            gap.jd,
            gap.geocentric_degrees * ARCSEC_PER_DEGREE,
        )

    assert max(gap.parallax_degrees for gap in gaps) * 4.0 <= TOL_SUN_DEG


# ---------------------------------------------------------------------------
# The day line: sunrise and sunset instants
# ---------------------------------------------------------------------------


def test_sunrise_sunset_instants_vs_skyfield(oracle, beacon: Observer) -> None:
    """The model's sunrise and sunset agree with Skyfield's within 120 s.

    Tolerance: ``TOL_SUNRISE_SECONDS``, 120 s, and the same bound again as
    ``TOL_SUNRISE_AS_FED_SECONDS`` for the UTC-fed reading.  Measured worst 3.886 s
    (the 1957-06-22 00:32:51 UTC sunset, where the model's Sun sits 36.6 arcsec from
    -0.8333 deg against a 226 deg/day horizon rate) and 15.482 s as-fed, over 28
    crossings on 14 days from 1950 to 2049.

    The comparison takes **Skyfield's** instants -- ``almanac.sunrise_sunset`` through
    :func:`oracle.skyfield_sunrise_sunset` -- and evaluates the model there, converting
    the altitude it reports into seconds of crossing time with the model's own altitude
    rate.  This file deliberately does not run its own horizon search: a search would
    add its own error to the number being measured.
    """
    gaps = _crossing_gaps(oracle, beacon)
    assert len(gaps) == 2 * len(SUNRISE_DAYS)
    assert {gap.kind for gap in gaps} == {"sunrise", "sunset"}
    assert any(gap.day == date(2026, 11, 29) for gap in gaps)

    for gap in gaps:
        assert abs(gap.rate_degrees_per_day) >= MIN_ALTITUDE_RATE_DEG_PER_DAY, (
            gap.day,
            gap.kind,
            gap.rate_degrees_per_day,
        )
        assert abs(gap.altitude_residual_degrees) <= TOL_SUN_DEG, (
            gap.day,
            gap.kind,
            gap.altitude_residual_degrees * ARCSEC_PER_DEGREE,
        )
        assert abs(gap.model_seconds) <= TOL_SUNRISE_SECONDS, (gap.day, gap.kind, gap.model_seconds)
        assert abs(gap.as_fed_seconds) <= TOL_SUNRISE_AS_FED_SECONDS, (
            gap.day,
            gap.kind,
            gap.as_fed_seconds,
        )
        if gap.kind == "sunrise":
            assert gap.instant.date() == gap.day, gap.instant

    # The whole gap between the two readings is the DUT1 = 0.0 policy: feeding a UTC
    # instant to a UT1 function moves the model's sky by exactly that much time, and the
    # crossing therefore moves by the same amount along the (linear) altitude ramp.
    for gap in gaps:
        assert abs((gap.as_fed_seconds - gap.model_seconds) + gap.dut1_seconds) <= 0.5, (
            gap.day,
            gap.kind,
            gap.as_fed_seconds - gap.model_seconds,
            gap.dut1_seconds,
        )


# ---------------------------------------------------------------------------
# The ladder: twilight class against Skyfield's bands
# ---------------------------------------------------------------------------


def test_twilight_class_matches_skyfield_bands(oracle, beacon: Observer) -> None:
    """Every hourly Beacon class equals Skyfield's, on samples clear of the band edges.

    The 24 hourly instants of seven days spread over 1950-2049 (168 samples) are each
    shown to sit at least :data:`TWILIGHT_EDGE_BAND_DEG` (0.05 deg) from any of the four
    limits -- measured worst margin 0.0756 deg -- and are then required to land in the
    same class as Skyfield's ``dark_twilight_day()``.  A categorical comparison is only
    meaningful away from a threshold, so the band-edge instants are a separate test
    (:func:`test_band_edge_class_disagreements_are_recorded_not_asserted`) and a class
    flip there is not a failure of this one.
    """
    samples = _hourly_samples(oracle, beacon)
    assert len(samples) == 24 * len(TWILIGHT_DAYS)

    clear = [sample for sample in samples if sample.clear]
    assert len(clear) == len(samples)
    assert min(sample.margin_degrees for sample in clear) >= TWILIGHT_EDGE_BAND_DEG

    for sample in clear:
        assert sample.model_class == sample.skyfield_class, (
            sample.jd,
            sample.model_class,
            sample.skyfield_class,
            sample.margin_degrees,
        )


def test_band_edge_class_disagreements_are_recorded_not_asserted(oracle, beacon: Observer) -> None:
    """Seconds either side of a Skyfield crossing, the class can flip: recorded, not failed.

    448 samples taken 1, 2, 5 and 15 s either side of each of Skyfield's own twilight
    crossings on those same seven days sit inside a few hundredths of a degree of a limit.
    A 0.01 deg Sun-altitude error has to flip a class there, and it does: measured 44
    disagreements, every one of them within 0.00416 deg of the limit it flipped, which is
    inside :data:`TWILIGHT_EDGE_BAND_DEG`.  None of that is asserted as a pass/fail
    comparison -- the assertion here is only that every disagreement is an edge effect,
    and that the sample set actually contains edge cases.  ``docs/ACCURACY.md`` records
    the counts; :func:`test_recorded_edge_disagreement_counts_match_this_run` re-checks
    them.
    """
    samples = _edge_samples(oracle, beacon)
    assert len(samples) == 2 * len(EDGE_OFFSETS_SECONDS) * sum(
        len(_skyfield_twilight_crossings(oracle, day)) for day in TWILIGHT_DAYS
    )

    edge = [sample for sample in samples if not sample.clear]
    assert edge, "the edge sample set contains no sample inside the band"
    disagreements = _disagreements(samples)
    for sample in disagreements:
        assert sample.flip_degrees <= TWILIGHT_EDGE_BAND_DEG, (
            sample.jd,
            sample.model_class,
            sample.skyfield_class,
            sample.flip_degrees,
        )


# ---------------------------------------------------------------------------
# The recorded rows
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "record", ACCURACY_RECORDS, ids=[record.key for record in ACCURACY_RECORDS]
)
def test_recorded_sun_rows_match_this_run(
    record: AccuracyRecord, oracle, beacon: Observer
) -> None:
    """docs/ACCURACY.md quotes each measured worst error and stays inside its bound.

    Tolerance: ``RECORDED_MATCH_DEG`` (0.36 arcsec) or ``RECORDED_MATCH_SECONDS`` (1 ms)
    between the number in the doc and the number measured now, so a row that goes stale
    fails; the doc's bound must also be the constant the tests assert against.
    """
    measured = _measured_worst(record, oracle, beacon)
    rows = _recorded_rows()
    assert record.key in rows, f"docs/ACCURACY.md has no row for {record.key}"
    recorded_measured, recorded_tolerance = rows[record.key]

    assert measured <= record.tolerance, (
        record.key,
        f"measured worst {measured:.6f} {record.unit} exceeds the "
        f"{record.tolerance} {record.unit} bound",
    )
    assert recorded_tolerance == pytest.approx(record.tolerance, rel=1e-9), (
        record.key,
        f"doc tolerance {recorded_tolerance} does not match the test's {record.tolerance}",
    )
    assert abs(recorded_measured - measured) <= max(record.match, measured * 5e-4), (
        record.key,
        f"docs/ACCURACY.md records {recorded_measured} {record.unit} but the tests measure "
        f"{measured:.6f} {record.unit}",
    )
    assert recorded_measured <= recorded_tolerance, record.key


def test_recorded_edge_disagreement_counts_match_this_run(oracle, beacon: Observer) -> None:
    """The edge-band disagreement counts written into docs/ACCURACY.md are today's counts."""
    samples = _edge_samples(oracle, beacon)
    edge = [sample for sample in samples if not sample.clear]
    disagreements = _disagreements(edge)

    text = ACCURACY_DOC.read_text(encoding="utf-8")
    match = EDGE_RE.search(text)
    assert match is not None, "docs/ACCURACY.md does not record the edge-band disagreements"
    assert int(match.group("disagreements")) == len(disagreements), (
        match.group("disagreements"),
        len(disagreements),
    )
    assert int(match.group("edge_samples")) == len(edge), (match.group("edge_samples"), len(edge))


# ---------------------------------------------------------------------------
# Moon: tolerances, samples and the records that hold them
# ---------------------------------------------------------------------------

#: The ticket's budget for the Moon's place: 0.3 deg, three fifths of the Moon's own
#: 0.5 deg disc.  Asserted on the geocentric right ascension and declination, and on that
#: same geocentric place rotated into Beacon's horizon frame -- the frame the app draws in.
TOL_MOON_DEG = 0.3

#: The Moon's illuminated fraction against Skyfield's ``almanac.fraction_illuminated``.
TOL_MOON_ILLUMINATED = 0.005

#: The place gap a Beacon observer actually gets.  The model reports the Moon at the
#: geocentre, and the Moon's horizontal parallax (0.899-1.025 deg, measured from the
#: model's own series) is the largest of any body the app draws, so Beacon sees it up to a
#: whole degree away.  This bound says the gap is that parallax and nothing else; it is
#: measured and recorded, not closed -- see
#: :func:`test_moon_topocentric_gap_is_the_lunar_parallax_it_omits`.
TOL_MOON_TOPOCENTRIC_DEG = 1.1

#: The model's phase angle -- a difference of **ecliptic longitudes** -- against Skyfield's
#: Sun-Moon elongation, which is a three-dimensional separation.  What the two definitions
#: differ by is the lunar latitude the phase definition deliberately ignores, and the Moon
#: never leaves the +-5.3 deg band its inclination allows: measured worst 4.943193 deg, at a
#: lunar latitude of -4.9414 deg, over 5,796 samples whose largest |latitude| is 5.293936 deg.
TOL_MOON_PHASE_ANGLE_DEG = 5.5

#: The lunation the samples must contain a new and a full moon in: Skyfield's
#: ``almanac.moon_phases`` puts 2026-11-29 inside the lunation that starts at the new moon
#: of 2026-11-09 07:02 UTC, turns full at 2026-11-24 14:53 UTC and closes at the new moon
#: of 2026-12-09 00:51 UTC.
LUNATION_ANCHOR = date(2026, 11, 29)

#: Years whose lunation is walked hour by hour for the illuminated-fraction and phase-angle
#: comparisons: one from each decade of the 1950-2049 window.
LUNATION_YEARS: tuple[int, ...] = (1950, 1965, 1979, 1993, 2007, 2021, 2026, 2043)

#: How far either side of an anchor date the search for the bracketing new moons runs.  One
#: synodic month is 29.53 d, so 31 d each way always brackets exactly the lunation asked for.
_PHASE_SEARCH_DAYS = 31.0

#: One hour in Julian days: the step the lunation walks are taken at.
_HOUR_DAYS = 1.0 / 24.0

#: Skyfield's ``almanac.moon_phases`` kind numbers, mapped onto the principal phase name
#: :func:`skymodel.moon.phase_name` must answer at that instant.
MOON_PRINCIPAL_NAMES: dict[int, str] = {
    0: "new moon",
    1: "first quarter",
    2: "full moon",
    3: "last quarter",
}

#: A phase name's width as a fraction of the mean synodic month, and the band it may leave
#: that fraction in.  Each name covers 45 deg of elongation and the real elongation rate
#: runs 11.8-14.5 deg/day (tests/test_moon.py), so a name lasts 3.1-3.8 d against the 3.69 d
#: of :data:`skymodel.moon.SYNODIC_MONTH_DAYS` divided by eight: 0.84-1.03 of it.
PHASE_NAME_BAND: tuple[float, float] = (0.75, 1.35)


@dataclass(frozen=True)
class MoonGap:
    """One instant, the model's geocentric Moon, Skyfield's two Moons, and the angles."""

    jd: float
    radec_degrees: float
    altitude_degrees: float
    azimuth_degrees: float
    topocentric_radec_degrees: float
    topocentric_altitude_degrees: float
    topocentric_azimuth_degrees: float
    converted_topocentric_altitude_degrees: float
    converted_topocentric_azimuth_degrees: float
    frame_altitude_degrees: float
    frame_azimuth_degrees: float
    skyfield_altitude_degrees: float
    parallax_degrees: float
    model_parallax_degrees: float


@dataclass(frozen=True)
class PhaseEvent:
    """One of Skyfield's own principal-phase instants."""

    kind: int
    name: str
    jd: float
    instant: datetime


@dataclass(frozen=True)
class PhaseGap:
    """One instant on a lunation walk: both fractions and both phase angles."""

    jd: float
    model_fraction: float
    skyfield_fraction: float
    fraction_gap: float
    model_elongation_degrees: float
    skyfield_phase_angle_degrees: float
    elongation_gap_degrees: float


_MOON_GAP_FIELDS = {
    "moon-radec": "radec_degrees",
    "moon-altitude": "altitude_degrees",
    "moon-azimuth": "azimuth_degrees",
    "moon-topocentric-altitude": "topocentric_altitude_degrees",
    "moon-topocentric-azimuth": "topocentric_azimuth_degrees",
    "moon-parallax": "parallax_degrees",
}

#: The Moon measurements this file asserts, each with the bound it is held to and the
#: docs/ACCURACY.md row that records its worst value.
MOON_ACCURACY_RECORDS: tuple[AccuracyRecord, ...] = (
    AccuracyRecord(key="moon-radec-vs-oracle", tolerance=TOL_MOON_DEG, pick="moon-radec"),
    AccuracyRecord(key="moon-altitude-vs-oracle", tolerance=TOL_MOON_DEG, pick="moon-altitude"),
    AccuracyRecord(key="moon-azimuth-vs-oracle", tolerance=TOL_MOON_DEG, pick="moon-azimuth"),
    AccuracyRecord(
        key="moon-illuminated-vs-oracle",
        tolerance=TOL_MOON_ILLUMINATED,
        pick="moon-fraction",
        unit="fraction",
        match=1e-5,
    ),
    AccuracyRecord(
        key="moon-phase-angle-vs-oracle",
        tolerance=TOL_MOON_PHASE_ANGLE_DEG,
        pick="moon-elongation",
    ),
    AccuracyRecord(
        key="moon-topocentric-parallax-gap",
        tolerance=TOL_MOON_TOPOCENTRIC_DEG,
        pick="moon-topocentric-altitude",
    ),
)


# ---------------------------------------------------------------------------
# Moon: the measurements
#
# The Moon measurements are cached: the recorded-rows test re-runs every measurement
# once per row, and a lunation walk costs a few thousand Skyfield answers.
# ---------------------------------------------------------------------------


@functools.cache
def _moon_phase_events(oracle, start: datetime, end: datetime) -> tuple[PhaseEvent, ...]:
    """Return Skyfield's principal-phase instants inside ``[start, end)``."""
    times, kinds = find_discrete(
        oracle.time_at(start), oracle.time_at(end), almanac.moon_phases(oracle.ephemeris())
    )
    return tuple(
        PhaseEvent(
            kind=int(kind),
            name=MOON_PRINCIPAL_NAMES[int(kind)],
            jd=float(moment.ut1),
            instant=moment.utc_datetime(),
        )
        for moment, kind in zip(times, kinds, strict=True)
    )


@functools.cache
def _lunation(oracle, anchor: date) -> tuple[PhaseEvent, ...]:
    """Return the principal instants of the lunation holding *anchor*, new moon to new moon."""
    midnight = _day_start(anchor)
    window = timedelta(days=_PHASE_SEARCH_DAYS)
    events = _moon_phase_events(oracle, midnight - window, midnight + window)
    opened = [event for event in events if event.kind == 0 and event.instant <= midnight]
    closed = [event for event in events if event.kind == 0 and event.instant > midnight]
    if not opened or not closed:
        raise AssertionError(f"no new moon brackets {anchor} within {_PHASE_SEARCH_DAYS} days")
    return tuple(event for event in events if opened[-1].jd <= event.jd <= closed[0].jd)


def _moon_instants(oracle) -> list[float]:
    """Return the Sun instants plus every principal instant of the reference lunation."""
    return _sample_instants() + [event.jd for event in _lunation(oracle, LUNATION_ANCHOR)]


def _lunation_walk(oracle, anchor: date, padding_days: float = 0.0) -> list[float]:
    """Return the hourly instants of the lunation holding *anchor*, hour by hour.

    *padding_days* extends the walk that far past each of the lunation's two new moons,
    which is what lets a phase name be entered and left inside the walk instead of being
    cut by one of its ends.
    """
    events = _lunation(oracle, anchor)
    start = events[0].jd - padding_days
    steps = int((events[-1].jd + padding_days - start) / _HOUR_DAYS) + 1
    return [start + step * _HOUR_DAYS for step in range(steps + 1)]


def _moon_gaps(oracle, site: Observer) -> tuple[MoonGap, ...]:
    """Return the Moon place gaps at every sampled instant.

    Three Moon answers per instant, all of them Skyfield's: the **geocentric** apparent
    place of date (what a series that knows nothing about the observer can be compared
    with), the **topocentric** apparent place Beacon actually sees, and that topocentric
    place's unrefracted ``altaz()``.  The model's own place is turned into the horizon
    frame twice, once from its own right ascension and once from Skyfield's geocentric
    one and with the *same* sidereal time, so ``altitude_degrees`` and ``azimuth_degrees``
    measure the place in the frame the app draws in and the ``topocentric_*`` fields
    measure what the omitted parallax costs a real observer.
    """
    ephemeris = oracle.ephemeris()
    moon_body = ephemeris["moon"]
    earth = ephemeris["earth"]
    gaps: list[MoonGap] = []
    for jd in _moon_instants(oracle):
        moment = oracle.time_at(jd)
        ra_hours, dec_degrees, _distance = moon.moon_geocentric_position(jd)
        geocentric = earth.at(moment).observe(moon_body).apparent()
        geocentric_ra, geocentric_dec, _au = geocentric.radec(epoch="date")
        topocentric = oracle.observer().at(moment).observe(moon_body).apparent()
        topocentric_ra, topocentric_dec, _tau = topocentric.radec(epoch="date")
        topocentric_altitude, topocentric_azimuth, _td = topocentric.altaz()
        sidereal_hours = timeutils.lst_hours(timeutils.gmst_hours(jd), site.longitude_degrees)
        model_altitude, model_azimuth = coordinates.altaz_from_equatorial(
            ra_hours, dec_degrees, sidereal_hours, site.latitude_degrees
        )
        reference_altitude, reference_azimuth = coordinates.altaz_from_equatorial(
            float(geocentric_ra.hours),
            float(geocentric_dec.degrees),
            sidereal_hours,
            site.latitude_degrees,
        )
        converted_altitude, converted_azimuth = coordinates.altaz_from_equatorial(
            float(topocentric_ra.hours),
            float(topocentric_dec.degrees),
            sidereal_hours,
            site.latitude_degrees,
        )
        gaps.append(
            MoonGap(
                jd=jd,
                radec_degrees=_separation_degrees(
                    ra_hours, dec_degrees, float(geocentric_ra.hours), float(geocentric_dec.degrees)
                ),
                altitude_degrees=abs(model_altitude - reference_altitude),
                azimuth_degrees=_azimuth_gap_degrees(model_azimuth, reference_azimuth),
                topocentric_radec_degrees=_separation_degrees(
                    ra_hours,
                    dec_degrees,
                    float(topocentric_ra.hours),
                    float(topocentric_dec.degrees),
                ),
                topocentric_altitude_degrees=abs(
                    model_altitude - float(topocentric_altitude.degrees)
                ),
                topocentric_azimuth_degrees=_azimuth_gap_degrees(
                    model_azimuth, float(topocentric_azimuth.degrees)
                ),
                converted_topocentric_altitude_degrees=abs(model_altitude - converted_altitude),
                converted_topocentric_azimuth_degrees=_azimuth_gap_degrees(
                    model_azimuth, converted_azimuth
                ),
                frame_altitude_degrees=abs(
                    float(topocentric_altitude.degrees) - converted_altitude
                ),
                frame_azimuth_degrees=_azimuth_gap_degrees(
                    float(topocentric_azimuth.degrees), converted_azimuth
                ),
                skyfield_altitude_degrees=float(topocentric_altitude.degrees),
                parallax_degrees=oracle.angular_separation_degrees(geocentric, topocentric),
                model_parallax_degrees=moon.moon_parallax_degrees(jd),
            )
        )
    return tuple(gaps)


def _elongation_gap_degrees(elongation_degrees: float, phase_angle_degrees: float) -> float:
    """Return the model's elongation against Skyfield's phase angle, both folded.

    ``phase_angle`` is the angle **at the Moon** between the light coming from the Sun and
    the light going to the geocentre: 0 deg when the Moon is fully lit and 180 deg when it
    is dark, i.e. the supplement of this model's elongation, and folded -- both quarters
    answer 90 deg.  The magnitudes are therefore what can be compared here; the unfolded
    convention (0 at new, 180 at full) is asserted separately, at Skyfield's own principal
    instants, in :func:`test_moon_illuminated_fraction_vs_skyfield`.
    """
    magnitude = min(elongation_degrees, 360.0 - elongation_degrees)
    return abs(magnitude - (180.0 - phase_angle_degrees))


@functools.cache
def _phase_gaps(oracle) -> tuple[PhaseGap, ...]:
    """Compare illuminated fraction and phase angle over the samples and every lunation walk."""
    ephemeris = oracle.ephemeris()
    earth = ephemeris["earth"]
    moon_body = ephemeris["moon"]
    sun_body = ephemeris["sun"]
    instants = _moon_instants(oracle)
    for year in LUNATION_YEARS:
        instants.extend(_lunation_walk(oracle, date(year, 1, 15)))

    gaps: list[PhaseGap] = []
    for jd in instants:
        elongation = moon.moon_phase_angle_degrees(jd)
        fraction = moon.illuminated_fraction(jd)
        reference = oracle.skyfield_illuminated_fraction("moon", jd)
        phase_angle = float(
            earth.at(oracle.time_at(jd)).observe(moon_body).phase_angle(sun_body).degrees
        )
        gaps.append(
            PhaseGap(
                jd=jd,
                model_fraction=fraction,
                skyfield_fraction=reference,
                fraction_gap=abs(fraction - reference),
                model_elongation_degrees=elongation,
                skyfield_phase_angle_degrees=phase_angle,
                elongation_gap_degrees=_elongation_gap_degrees(elongation, phase_angle),
            )
        )
    return tuple(gaps)


def _worst_moon_gap(gaps: tuple[MoonGap, ...], pick: str) -> float:
    """Return the largest Moon gap of one kind over the sampled instants."""
    return max(getattr(gap, _MOON_GAP_FIELDS[pick]) for gap in gaps)


def _worst_phase_gap(gaps: tuple[PhaseGap, ...], field: str) -> float:
    """Return the largest phase comparison over the sampled instants and lunation walks."""
    return max(getattr(gap, field) for gap in gaps)


def _moon_measured_worst(record: AccuracyRecord, oracle, site: Observer) -> float:
    """Re-measure the value a Moon row of docs/ACCURACY.md is supposed to quote."""
    if record.pick in _MOON_GAP_FIELDS:
        return _worst_moon_gap(_moon_gaps(oracle, site), record.pick)
    if record.pick == "moon-fraction":
        return _worst_phase_gap(_phase_gaps(oracle), "fraction_gap")
    if record.pick == "moon-elongation":
        return _worst_phase_gap(_phase_gaps(oracle), "elongation_gap_degrees")
    raise KeyError(f"unknown Moon measurement {record.pick!r}")


# ---------------------------------------------------------------------------
# Moon: the tests
# ---------------------------------------------------------------------------

#: What a principal phase has to answer at, per Skyfield's ``almanac.moon_phases`` kind:
#: the model's elongation, Skyfield's phase angle (the supplement, folded the other way)
#: and the illuminated fraction.  Holding the model and Skyfield to their own ideals, at
#: Skyfield's own instants, is what pins the convention down for the C port.
MOON_PRINCIPAL_ELONGATION: dict[int, float] = {0: 0.0, 1: 90.0, 2: 180.0, 3: 270.0}
MOON_PRINCIPAL_PHASE_ANGLE: dict[int, float] = {0: 180.0, 1: 90.0, 2: 0.0, 3: 90.0}
MOON_PRINCIPAL_FRACTION: dict[int, float] = {0: 0.0, 1: 0.5, 2: 1.0, 3: 0.5}

#: Moon altitude above which the topocentric place gap is bounded on its own, and that
#: bound.  High in the sky the geocentre is nearly along the line of sight, so the geocentric
#: Moon sits far less than a parallax away from the one Beacon sees; near the horizon the two
#: are a whole parallax apart.  Bounding the high case separately is what shows the 1.1 deg
#: near the horizon is parallax and not a place error.
MOON_HIGH_ALTITUDE_DEG = 45.0
TOL_MOON_HIGH_ALTITUDE_DEG = 0.75

#: The band the model's own horizontal parallax series runs in over the samples, from the
#: series' apogee and perigee (measured in tests/test_moon.py).
MOON_PARALLAX_BAND: tuple[float, float] = (0.899, 1.025)

#: How far the two ways of asking for the topocentric Moon sit from each other: Skyfield's
#: own ``altaz()`` against its topocentric place of date put through this model's sidereal
#: time and horizon conversion.  What separates them is the frame -- the model's Circular 179
#: GMST series against Skyfield's apparent place of date, i.e. the equation of the equinoxes,
#: which docs/ACCURACY.md's star section measures at 16.5 arcsec of right ascension, 0.0046 deg
#: of hour angle.  Measured worst 0.003442 deg of altitude and 0.010923 deg of azimuth over the
#: samples -- the azimuth half the larger, because azimuth reads an hour-angle difference
#: divided by cos(altitude).
TOL_MOON_FRAME_DEG = 0.02

#: Slack on the identities, which run through the model's own horizon conversion:
#: :func:`skymodel.coordinates.altaz_from_equatorial` answers in float32, and a float32 angle
#: near a degree carries about 1.2e-7 deg of last-place error.  1e-6 deg is 0.0036 arcsec, and
#: no sample in the set needs it (the identities hold with 1.2e-5 deg to spare).
FLOAT32_SLACK_DEG = 1e-6

#: Days of lunation walked past each new moon of the reference lunation, so that the
#: "new moon" and "waning crescent" names are each entered and left inside the walk instead
#: of being cut by its ends: a name's half-width is 22.5 deg of elongation, at most 1.9 d at
#: the slowest measured elongation rate, so 3 d covers it.
_PHASE_NAME_PADDING_DAYS = 3.0


def _wrapped_angle_degrees(first_degrees: float, second_degrees: float) -> float:
    """Return the angle between two angles, reduced to [0, 180] degrees."""
    gap = abs(first_degrees - second_degrees) % 360.0
    return min(gap, 360.0 - gap)


def _phase_transitions(walk: list[float]) -> list[tuple[str, str, float]]:
    """Return ``(before, after, jd)`` for every phase-name change along an hourly walk."""
    names = [moon.phase_name(jd) for jd in walk]
    transitions: list[tuple[str, str, float]] = []
    for index, jd in enumerate(walk[1:], start=1):
        if names[index] != names[index - 1]:
            transitions.append((names[index - 1], names[index], jd))
    return transitions


def test_moon_radec_and_altaz_vs_skyfield(oracle, beacon: Observer) -> None:
    """The Moon's geocentric place and its horizon coordinates stay under 0.3 deg.

    Tolerance: ``TOL_MOON_DEG``, 0.3 deg -- three fifths of the 0.5 deg the Moon's own disc
    spans, the ticket's budget for it.  Measured worst 0.052953 deg (190.6 arcsec) of right
    ascension and declination, 0.045273 deg (163.0 arcsec) of altitude and 0.065226 deg
    (234.8 arcsec) of azimuth, over the 89 Sun instants plus the five principal instants of
    the lunation that holds 2026-11-29: new moon 2026-11-09 07:02 UTC, first quarter
    2026-11-17 11:47 UTC, full moon 2026-11-24 14:53 UTC, last quarter 2026-12-01 06:08 UTC
    and the next new moon 2026-12-09 00:51 UTC, all five from Skyfield's own
    ``almanac.moon_phases``.  Those five are what make the sample cover every phase instead
    of only where a Sun test happens to stand.

    Skyfield is asked at the model's own Julian date, read as UT1.  The place compared is the
    **geocentric** apparent Moon, and the altitude and azimuth are the model's and Skyfield's
    geocentric place put through the same sidereal time and the same horizon conversion --
    the frame the app draws in.  A real observer's Moon is a degree away from that, and that
    gap is :func:`test_moon_topocentric_gap_is_the_lunar_parallax_it_omits`, not this one.
    """
    gaps = _moon_gaps(oracle, beacon)
    events = _lunation(oracle, LUNATION_ANCHOR)
    instants = [gap.jd for gap in gaps]
    assert len(gaps) == len(_sample_instants()) + len(events), (len(gaps), len(events))
    lunation_names = ["new moon", "first quarter", "full moon", "last quarter", "new moon"]
    assert [event.name for event in events] == lunation_names, [event.name for event in events]

    for event in events:
        assert event.jd in instants, (event.name, event.jd)

    for gap in gaps:
        assert gap.radec_degrees <= TOL_MOON_DEG, (gap.jd, gap.radec_degrees * ARCSEC_PER_DEGREE)
        assert gap.altitude_degrees <= TOL_MOON_DEG, (
            gap.jd,
            gap.altitude_degrees * ARCSEC_PER_DEGREE,
        )
        assert gap.azimuth_degrees <= TOL_MOON_DEG, (
            gap.jd,
            gap.azimuth_degrees * ARCSEC_PER_DEGREE,
        )


def test_moon_topocentric_gap_is_the_lunar_parallax_it_omits(oracle, beacon: Observer) -> None:
    """The Moon a Beacon observer sees is the model's Moon, moved by the parallax it lacks.

    Tolerances: ``TOL_MOON_TOPOCENTRIC_DEG`` (1.1 deg) on the model's altitude against
    Skyfield's topocentric ``altaz()``, ``TOL_MOON_HIGH_ALTITUDE_DEG`` (0.75 deg) on the same
    comparison where the Moon stands above ``MOON_HIGH_ALTITUDE_DEG``, ``TOL_MOON_FRAME_DEG``
    (0.02 deg) on the difference between that ``altaz()`` and the same topocentric place put
    through this model's own sidereal time and horizon conversion, and no constant at all on
    the two identities, which are geometry.
    Measured worst 0.999952 deg (3599.8 arcsec) of altitude at a Moon 2.3 deg **below** the
    horizon -- where Skyfield's own geocentric-to-topocentric direction shift is 1.001625 deg
    and the model's own horizontal parallax is 1.004262 deg -- 0.684023 deg worst over the 13
    samples standing above 45 deg, and 0.065441 deg worst of topocentric **azimuth** anywhere,
    because parallax moves the Moon down far more than it moves it round.

    :func:`skymodel.moon.moon_geocentric_position` places the Moon at the geocentre; its
    series even carries the horizontal parallax (:func:`skymodel.moon.moon_parallax_degrees`,
    0.899-1.025 deg over the samples) without ever using it to move the place, because an
    RA/Dec-to-horizon conversion has no distance in it.  So this test does not chase the
    degree: it shows the degree **is** that parallax, by checking at every instant that
    Skyfield's own geocentre-to-Beacon direction shift is no larger than the model's parallax,
    that the model's geocentric and topocentric direction gaps differ by no more than that
    shift, and that the topocentric altitude gap is no larger than the geocentric direction gap
    plus that shift.  Those are identities, not budgets: an altitude is a component of a
    direction, so it is bounded by the angle between the two.

    The altitude identity runs on the *converted* topocentric Moon -- Skyfield's topocentric
    place of date put through this model's own sidereal time and horizon conversion -- because
    comparing that against an altitude Skyfield's ``altaz()`` produced also charges the
    difference between the two frames, which :data:`TOL_MOON_FRAME_DEG` measures on its own
    instead of hiding inside an identity.  Azimuth is not chained at all: it reads a separation
    divided by ``cos(altitude)``, so near the horizon it is not bounded by one, and it is held
    to the budget instead (measured 0.065441 deg worst, sixteen times smaller).  What the app
    has to do about the parallax -- draw the Moon at the geocentre or pay for it -- is
    docs/PLAN.md step 4's call, and docs/ACCURACY.md records the size of the question.
    """
    gaps = _moon_gaps(oracle, beacon)
    for gap in gaps:
        assert MOON_PARALLAX_BAND[0] <= gap.model_parallax_degrees <= MOON_PARALLAX_BAND[1], (
            gap.jd,
            gap.model_parallax_degrees,
        )
        assert gap.parallax_degrees <= gap.model_parallax_degrees, (
            gap.jd,
            gap.parallax_degrees,
            gap.model_parallax_degrees,
        )
        assert abs(gap.radec_degrees - gap.topocentric_radec_degrees) <= (
            gap.parallax_degrees + FLOAT32_SLACK_DEG
        ), (
            gap.jd,
            gap.radec_degrees,
            gap.topocentric_radec_degrees,
            gap.parallax_degrees,
        )
        assert gap.converted_topocentric_altitude_degrees <= (
            gap.radec_degrees + gap.parallax_degrees + FLOAT32_SLACK_DEG
        ), (
            gap.jd,
            gap.converted_topocentric_altitude_degrees,
            gap.radec_degrees,
            gap.parallax_degrees,
        )
        assert gap.topocentric_azimuth_degrees <= TOL_MOON_TOPOCENTRIC_DEG, (
            gap.jd,
            gap.topocentric_azimuth_degrees * ARCSEC_PER_DEGREE,
        )
        assert gap.converted_topocentric_azimuth_degrees <= TOL_MOON_TOPOCENTRIC_DEG, (
            gap.jd,
            gap.converted_topocentric_azimuth_degrees * ARCSEC_PER_DEGREE,
        )
        assert gap.frame_altitude_degrees <= TOL_MOON_FRAME_DEG, (
            gap.jd,
            gap.frame_altitude_degrees * ARCSEC_PER_DEGREE,
        )
        assert gap.frame_azimuth_degrees <= TOL_MOON_FRAME_DEG, (
            gap.jd,
            gap.frame_azimuth_degrees * ARCSEC_PER_DEGREE,
        )
        assert gap.topocentric_altitude_degrees <= TOL_MOON_TOPOCENTRIC_DEG, (
            gap.jd,
            gap.skyfield_altitude_degrees,
            gap.topocentric_altitude_degrees * ARCSEC_PER_DEGREE,
        )
        if gap.skyfield_altitude_degrees > MOON_HIGH_ALTITUDE_DEG:
            assert gap.topocentric_altitude_degrees <= TOL_MOON_HIGH_ALTITUDE_DEG, (
                gap.jd,
                gap.skyfield_altitude_degrees,
                gap.topocentric_altitude_degrees * ARCSEC_PER_DEGREE,
            )

    high = [gap for gap in gaps if gap.skyfield_altitude_degrees > MOON_HIGH_ALTITUDE_DEG]
    low = [gap for gap in gaps if gap.skyfield_altitude_degrees < 0.0]
    assert high and low, (len(high), len(low))


def test_moon_illuminated_fraction_vs_skyfield(oracle) -> None:
    """The Moon's illuminated fraction and phase angle follow Skyfield's almanac.

    Tolerances: ``TOL_MOON_ILLUMINATED`` (0.005 of the disc) on
    :func:`skymodel.moon.illuminated_fraction` against ``almanac.fraction_illuminated``, and
    ``TOL_MOON_PHASE_ANGLE_DEG`` (5.5 deg) on :func:`skymodel.moon.moon_phase_angle_degrees`
    against Skyfield's phase angle.  Measured worst 0.002132 of fraction (1979-01-25 05:35
    UTC, the model 0.1313 against Skyfield's 0.1335) and 4.943193 deg of phase angle (a
    lunar latitude of -4.9414 deg, in the 2043 lunation), over the 94 sampled instants plus
    the 5,702 hourly instants of eight lunation walks (one lunation from each decade of
    1950-2049).

    Two conventions are held apart here, because the C port has to get both right.
    :func:`skymodel.moon.moon_phase_angle_degrees` is the **elongation**: the Sun-Moon
    longitude difference, 0 deg at new moon, 90 at first quarter, 180 at full, 270 at last,
    running once round the circle per lunation.  Skyfield's ``phase_angle`` is the angle at
    the Moon between the Sun and the geocentre: 180 deg at new, 90 at **either** quarter, 0
    at full -- the supplement, and folded.  The loop compares the two magnitudes, which is
    where the lunar latitude the phase definition ignores shows up; the block after it
    compares each of them against its own ideal at Skyfield's own principal instants, which
    is what fixes 0-at-new and 180-at-full as *this* model's direction rather than Skyfield's.
    """
    gaps = _phase_gaps(oracle)
    instants = _moon_instants(oracle)
    walk_total = sum(len(_lunation_walk(oracle, date(year, 1, 15))) for year in LUNATION_YEARS)
    assert len(gaps) == len(instants) + walk_total, (len(gaps), len(instants), walk_total)

    for gap in gaps:
        assert gap.fraction_gap <= TOL_MOON_ILLUMINATED, (gap.jd, gap.fraction_gap)
        assert gap.elongation_gap_degrees <= TOL_MOON_PHASE_ANGLE_DEG, (
            gap.jd,
            gap.model_elongation_degrees,
            gap.skyfield_phase_angle_degrees,
            gap.elongation_gap_degrees,
        )

    for event in _lunation(oracle, LUNATION_ANCHOR):
        gap = next(sample for sample in gaps if sample.jd == event.jd)
        assert _wrapped_angle_degrees(
            gap.model_elongation_degrees, MOON_PRINCIPAL_ELONGATION[event.kind]
        ) <= TOL_MOON_PHASE_ANGLE_DEG, (event.name, gap.model_elongation_degrees)
        assert _wrapped_angle_degrees(
            gap.skyfield_phase_angle_degrees, MOON_PRINCIPAL_PHASE_ANGLE[event.kind]
        ) <= TOL_MOON_PHASE_ANGLE_DEG, (event.name, gap.skyfield_phase_angle_degrees)
        assert gap.model_fraction == pytest.approx(
            MOON_PRINCIPAL_FRACTION[event.kind], abs=TOL_MOON_ILLUMINATED
        ), (event.name, gap.model_fraction)
        assert gap.skyfield_fraction == pytest.approx(
            MOON_PRINCIPAL_FRACTION[event.kind], abs=TOL_MOON_ILLUMINATED
        ), (event.name, gap.skyfield_fraction)


def test_moon_phase_names_over_cycle(oracle) -> None:
    """The eight phase names run in order, each for a whole sector of a lunation.

    Tolerance: ``PHASE_NAME_BAND`` (0.75-1.35 of ``SYNODIC_MONTH_DAYS / 8`` = 3.69 d) on how
    long a name lasts, measured between the instants it starts and stops on a lunation walked
    hour by hour; categorical equality with Skyfield's principal names at Skyfield's principal
    instants.  Measured 3.25-4.125 d per name (0.88-1.12 of the mean sector) over the lunation
    holding 2026-11-29, and all four principal names matching at all four of Skyfield's
    instants of it.

    The walk runs 3 d past each of the lunation's own new moons so that no name is measured
    from a cut: the first and last transitions it finds are real ``last quarter -> new moon``
    and ``new moon -> waxing crescent`` crossings, not ends of the sample.  Each transition
    has to advance exactly one sector of :data:`skymodel.moon.PHASE_NAMES`, so a name cannot
    be skipped, repeated or reached out of order; each name's duration is then the distance
    between the crossing that starts it and the crossing that ends it.
    """
    walk = _lunation_walk(oracle, LUNATION_ANCHOR, padding_days=_PHASE_NAME_PADDING_DAYS)
    transitions = _phase_transitions(walk)
    assert len(transitions) >= 9, [(before, after) for before, after, _jd in transitions]

    for before, after, jd in transitions:
        step = (moon.PHASE_NAMES.index(after) - moon.PHASE_NAMES.index(before)) % 8
        assert step == 1, (jd, before, after)

    durations: dict[str, list[float]] = {}
    for index in range(len(transitions) - 1):
        name = transitions[index][1]
        durations.setdefault(name, []).append(transitions[index + 1][2] - transitions[index][2])
    assert set(durations) == set(moon.PHASE_NAMES), sorted(durations)

    mean_days = moon.SYNODIC_MONTH_DAYS / 8.0
    low, high = PHASE_NAME_BAND[0] * mean_days, PHASE_NAME_BAND[1] * mean_days
    for name, spans in sorted(durations.items()):
        for span in spans:
            assert low <= span <= high, (name, span, mean_days)

    for event in _lunation(oracle, LUNATION_ANCHOR):
        named = moon.phase_name(event.jd)
        assert named == event.name, (event.instant, event.name, named)


@pytest.mark.parametrize(
    "record", MOON_ACCURACY_RECORDS, ids=[record.key for record in MOON_ACCURACY_RECORDS]
)
def test_recorded_moon_rows_match_this_run(
    record: AccuracyRecord, oracle, beacon: Observer
) -> None:
    """docs/ACCURACY.md quotes each measured Moon error and stays inside its bound.

    Tolerance: ``RECORDED_MATCH_DEG`` (0.36 arcsec) or the row's own match, between the number
    in the doc and the number measured now; the doc's bound must also be the constant the Moon
    tests assert against.  The parallax row is the one a reader needs most: its bound is
    deliberately looser than the ticket's, because it records a gap the model does not close.
    """
    measured = _moon_measured_worst(record, oracle, beacon)
    rows = _recorded_rows()
    assert record.key in rows, f"docs/ACCURACY.md has no row for {record.key}"
    recorded_measured, recorded_tolerance = rows[record.key]

    assert measured <= record.tolerance, (
        record.key,
        f"measured worst {measured:.6f} {record.unit} exceeds the "
        f"{record.tolerance} {record.unit} bound",
    )
    assert recorded_tolerance == pytest.approx(record.tolerance, rel=1e-9), (
        record.key,
        f"doc tolerance {recorded_tolerance} does not match the test's {record.tolerance}",
    )
    assert abs(recorded_measured - measured) <= max(record.match, measured * 5e-4), (
        record.key,
        f"docs/ACCURACY.md records {recorded_measured} {record.unit} but the tests measure "
        f"{measured:.6f} {record.unit}",
    )
    assert recorded_measured <= recorded_tolerance, record.key
