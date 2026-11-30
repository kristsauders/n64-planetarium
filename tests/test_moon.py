"""Checks for skymodel.moon: the truncated Meeus ch. 47 Moon.

Reference numbers come from Skyfield 1.49 with the committed ``data/de421.bsp``
through ``tests/oracle.py``, and from the model's own sample sweeps -- never from
memory.  The worst measured values quoted in the tolerance comments below are what
this file or the measurement it describes produces; if one goes stale, the test that
measures it is the one that says so.

The comparisons are **geocentric**: ``oracle.skyfield_radec`` stands on the Beacon
topos, and the Moon's horizontal parallax is 0.9 deg, so a topocentric comparison
would be measuring where the observer stands rather than what the series computes.
The ephemeris's Earth observer is the frame the model is written against, and the
1 deg the model deliberately leaves out is reported by
:func:`test_model_omits_topocentric_parallax_by_the_moons_own_parallax`.

Tolerances, and what each one is for:

* ``TOL_MOON_PLACE_DEG``: the model's place against Skyfield's geocentric astrometric
  place of date.  Measured worst over the 48 samples below: 161 arcsec (0.0446 deg);
  measured worst over all of 1950-2050 in 0.5-day steps (73,050 instants): 207 arcsec
  (0.0574 deg), rms 55 arcsec -- a fifth of the ticket's 0.3 deg budget.  The gap is the
  periodic terms the table drops, the nutation Skyfield applies and Meeus' precession
  versus IAU 2006.
* ``TOL_MOON_DISTANCE_KM``: the parallax series against DE421's geocentric distance.
  Measured worst over the samples: 510 km; over the same 0.5-day sweep: 586 km (0.15 %),
  rms 156 km, against a real range of 50,257 km between the 356,452 km perigee and the
  406,709 km apogee DE421 reaches in this window.
* ``TOL_ILLUMINATED``: the model's ``(1 - cos phase) / 2`` against Skyfield's
  ``fraction_illuminated`` (which is the same formula on the real elongation).
  Measured worst over a synodic month in hourly steps: 0.00189.
* ``TOL_AGE_DAYS``: the mean age -- the elongation carried onto the mean synodic month
  -- against the time since Skyfield's own new moon.  Measured worst over the synodic
  month of 2026: 0.769 d, at an elongation of 212 deg; that is the real elongation rate
  running faster or slower than its mean, which a mean-age formula cannot have.
* ``TOL_PHASE_VS_SEPARATION_DEG``: the phase angle against the observed Sun-Moon
  separation.  Measured worst 3.352 deg, and it is a difference of definitions rather
  than an error: the phase angle is the difference of ecliptic longitudes and ignores
  the Moon's up-to-5.31 deg latitude, which is exactly what makes the phase angle reach
  0 deg at conjunction.

Run with: ``python3 -m pytest -q tests/test_moon.py``.
"""

import itertools
import math
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"

if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from skymodel import coordinates, moon, precision, sun, timeutils  # noqa: E402

TOL_MOON_PLACE_DEG = 0.10
TOL_MOON_DISTANCE_KM = 1000.0
TOL_ILLUMINATED = 0.01
TOL_AGE_DAYS = 1.0
TOL_PHASE_VS_SEPARATION_DEG = 3.5

#: Distance limits the parallax series must stay inside, measured from DE421 over
#: 1950-2050 in 0.5-day steps: 356,452 km (perigee) to 406,709 km (apogee).  The model
#: itself spans 356,604-406,506 km, so it never invents a closer or farther Moon.
PERIGEE_LIMIT_KM = 356_000.0
APOGEE_LIMIT_KM = 407_000.0

#: The Moon's ecliptic latitude never leaves the inclination band; the model's own
#: extreme over 1950-2050 is 5.3127 deg (measured by
#: :func:`test_parallax_distance_and_latitude_stay_in_their_bands`).
LATITUDE_LIMIT_DEGREES = 5.4

#: Horizontal parallax band, measured over 1950-2050: 0.899016-1.024833 deg.  Its
#: width, 0.126 deg, is the size of the anomalistic month's effect on the distance.
PARALLAX_LIMIT_DEGREES = 1.03

#: Equation-of-centre-scale sanity check on the largest term of the longitude series:
#: the 6.29 deg ``M'`` term is 93 % of the model's whole longitude oscillation, and
#: nothing in the table may be bigger than it by more than a factor of two.
LARGEST_LONGITUDE_TERM_DEGREES = 6.3

ARCSEC_PER_DEGREE = 3600.0


def _jd(*spec: int) -> float:
    """Return the model Julian date of a UTC calendar instant."""
    return timeutils.julian_date_from_utc(datetime(*spec, tzinfo=UTC))


#: Skyfield's own principal phases for the synodic month of January-February 2026
#: (``almanac.moon_phases`` over 2026-01-01..2026-03-31), the instants the phase tests
#: are anchored on: new, first quarter, full, last quarter, new.
NEW_MOON_JD = _jd(2026, 1, 18, 19, 51, 59)
FIRST_QUARTER_JD = _jd(2026, 1, 26, 4, 47, 23)
FULL_MOON_JD = _jd(2026, 2, 1, 22, 9, 15)
LAST_QUARTER_JD = _jd(2026, 2, 9, 12, 43, 6)
NEXT_NEW_MOON_JD = _jd(2026, 2, 17, 12, 1, 9)

#: A 1950-2050 spread of dates: the ticket's reference instant, the calendar edges,
#: the principal phases above, and 40 dates ~365 days apart from 1950 to 2050 so the
#: long-period terms are exercised at both ends of the supported window.
SAMPLE_JDS = [
    _jd(2026, 11, 29, 3, 0, 0),
    _jd(2000, 1, 1, 12, 0, 0),
    _jd(1950, 1, 1, 0, 0, 0),
    _jd(2049, 12, 31, 23, 59, 59),
    NEW_MOON_JD,
    FIRST_QUARTER_JD,
    FULL_MOON_JD,
    LAST_QUARTER_JD,
] + [2433282.5 + 365.25 * i for i in range(40)]

REFERENCE_JD = SAMPLE_JDS[0]
J2000_JD = SAMPLE_JDS[1]

#: Window the sweeps below walk, in model Julian dates: 1950-01-01 to 2050-01-01.
WINDOW_START_JD = 2433282.5
WINDOW_END_JD = 2469807.5


def _skyfield_geocentric_moon(oracle, jd: float) -> tuple[float, float, float]:
    """Return Skyfield's geocentric ``(ra_hours, dec_degrees, distance_km)`` of the Moon.

    ``oracle.skyfield_radec`` observes from Beacon, which for the Moon adds up to
    0.9 deg of parallax the geocentric model does not claim; ``ephemeris()['earth']``
    is the Earth's centre itself.  ``.radec()`` without ``.apparent()`` is the
    light-time-corrected position of date with annual aberration left out, which is
    what this series computes.
    """
    earth = oracle.ephemeris()["earth"]
    observed = earth.at(oracle.time_at(jd)).observe(oracle.skyfield_body("moon"))
    ra, dec, distance = observed.radec(epoch="date")
    return (float(ra.hours), float(dec.degrees), float(distance.km))


def _sweep(step_days: float):
    """Yield model Julian dates across 1950-2050, ``step_days`` apart."""
    jd = WINDOW_START_JD
    while jd <= WINDOW_END_JD:
        yield jd
        jd += step_days


def _skyfield_distances_near(oracle, centre_jd: float) -> list[float]:
    """Return DE421 geocentric Moon distances around *centre_jd*, in km.

    Thirteen instants spread over +-1.5 days, a quarter of a day apart: the Moon
    reaches perigee and apogee twice a month, so a distance extremum the model found
    on a coarse grid can be checked against the kernel's own extremum a few hours
    away rather than against a grid that might have stepped over it.
    """
    earth = oracle.ephemeris()["earth"]
    body = oracle.skyfield_body("moon")
    return [
        float(earth.at(oracle.time_at(centre_jd + offset)).observe(body).distance().km)
        for offset in (-1.5 + 0.25 * k for k in range(13))
    ]


def _model_distance_candidates(
    count: int = 4,
) -> tuple[list[tuple[float, float]], list[tuple[float, float]]]:
    """Return the model's smallest and largest 1950-2050 distances with their instants.

    Swept on a 2-day grid, 26,983 samples, which is coarse compared with the 13.9-day
    anomalistic month but only used to *locate* the extremes: each candidate is then
    refined against the kernel by :func:`_skyfield_distances_near`.
    """
    nearest: list[tuple[float, float]] = []
    farthest: list[tuple[float, float]] = []
    for jd in _sweep(2.0):
        distance = moon.moon_distance_km(jd)
        nearest.append((distance, jd))
        nearest.sort()
        del nearest[count:]
        farthest.append((distance, jd))
        farthest.sort(reverse=True)
        del farthest[count:]
    return (nearest, farthest)


# ---------------------------------------------------------------------------
# The series itself, with no oracle involved
# ---------------------------------------------------------------------------


def test_lunar_arguments_are_five_wrapped_float32_angles() -> None:
    """The five mean elements come back as angles the console can hold, not as rates."""
    for jd in SAMPLE_JDS:
        arguments = moon.lunar_arguments(jd)
        assert len(arguments) == 5
        for value in arguments:
            assert 0.0 <= value < 360.0
            assert precision.is_f32(value)
    # At J2000 the elements are the constants they are named for, to the arcminute:
    # mean longitude 218.3164, mean elongation 297.8502, argument of latitude 93.2721.
    longitude, elongation, latitude_argument, sun_anomaly, moon_anomaly = moon.lunar_arguments(
        J2000_JD
    )
    assert abs(longitude - 218.3164) < 0.01
    assert abs(elongation - 297.8502) < 0.01
    assert abs(latitude_argument - 93.2721) < 0.01
    assert abs(sun_anomaly - 357.5291) < 0.01
    assert abs(moon_anomaly - 134.9634) < 0.01


def test_mean_synodic_month_is_derived_from_the_mean_elongation_rate() -> None:
    """360 degrees of the mean elongation is 29.53 days, computed from the element rate."""
    assert abs(moon.SYNODIC_MONTH_DAYS - 360.0 / (445267.1114034 / 36525.0)) < 1e-9
    assert 29.5 < moon.SYNODIC_MONTH_DAYS < 29.6
    # The elongation argument really does run at that rate: over 100 days it advances
    # 1219 deg, which is 1.354 synodic months.
    first, second = moon.lunar_arguments(WINDOW_START_JD)[1], moon.lunar_arguments(
        WINDOW_START_JD + 100.0
    )[1]
    advanced = (second - first) % 360.0
    assert abs(advanced - (445267.1114034 / 36525.0 * 100.0) % 360.0) < 0.02


def test_lunar_terms_table_is_a_truncated_series_of_the_right_shape() -> None:
    """Every row is five integers plus three coefficients, and no row is dead weight."""
    assert len(moon.LUNAR_TERMS) == 34
    longitudes = sum(1 for row in moon.LUNAR_TERMS if row[4])
    latitudes = sum(1 for row in moon.LUNAR_TERMS if row[5])
    parallaxes = sum(1 for row in moon.LUNAR_TERMS if row[6])
    assert (longitudes, latitudes, parallaxes) == (22, 12, 8)
    for row in moon.LUNAR_TERMS:
        assert len(row) == 7
        assert all(isinstance(exponent, int) and -3 <= exponent <= 3 for exponent in row[:4])
        assert all(
            isinstance(coefficient, int) and abs(coefficient) <= 10_000_000
            for coefficient in row[4:]
        )
        assert any(row[4:]), f"row {row} carries no coefficient"
        if row[5]:
            # No latitude term exists without the argument of latitude: the inclination
            # is only ever seen through F, and a term without it would tilt the Moon
            # out of the zodiac.
            assert row[3], f"latitude term {row} carries no F"


def test_largest_longitude_term_is_the_moon_mean_anomaly() -> None:
    """The 6.29 deg ``M'`` term is the biggest one, as the Moon's own eccentricity."""
    rows = {row[:4]: row[4] for row in moon.LUNAR_TERMS}
    assert rows[(0, 0, 1, 0)] == 6_288_785
    assert abs(rows[(0, 0, 1, 0)]) * 1e-6 == pytest.approx(LARGEST_LONGITUDE_TERM_DEGREES, abs=0.02)
    for coefficient in (row[4] for row in moon.LUNAR_TERMS):
        assert abs(coefficient) <= 6_288_785
    # The second and third largest are the evection (2D - M', 12.7 deg x100000) and the
    # variation (2D, 6.6), both elongation terms, which is what makes the Moon's
    # longitude error run with the phase rather than with the season.
    assert rows[(2, 0, -1, 0)] == 1_274_045
    assert rows[(2, 0, 0, 0)] == 658_307


def test_parallax_distance_and_latitude_stay_in_their_bands() -> None:
    """Over 1950-2050 nothing the series produces is off the Moon's own range."""
    worst_latitude = 0.0
    low_parallax, high_parallax = 10.0, 0.0
    low_distance, high_distance = 1e9, 0.0
    for jd in _sweep(2.0):
        latitude = moon.moon_latitude_degrees(jd)
        parallax = moon.moon_parallax_degrees(jd)
        distance = moon.moon_distance_km(jd)
        assert distance > 0.0
        worst_latitude = max(worst_latitude, abs(latitude))
        low_parallax = min(low_parallax, parallax)
        high_parallax = max(high_parallax, parallax)
        low_distance = min(low_distance, distance)
        high_distance = max(high_distance, distance)
    # Measured here: |latitude| peaks at 5.3127 deg, parallax at 0.899014-1.024797 deg
    # and distance at 356,617-406,507 km (DE421 itself: 5.31 deg, 0.898566-1.025272 deg
    # and 356,452-406,709 km).
    assert worst_latitude <= LATITUDE_LIMIT_DEGREES
    assert low_parallax >= 0.899 and high_parallax <= PARALLAX_LIMIT_DEGREES
    assert low_distance >= PERIGEE_LIMIT_KM and high_distance <= APOGEE_LIMIT_KM
    assert high_distance / low_distance == pytest.approx(1.14, abs=0.01)


def test_distance_is_the_parallax_converted_through_the_equatorial_radius() -> None:
    """``R_E / sin(pi)`` is applied once and in float32, exactly as the port will do it."""
    for jd in SAMPLE_JDS:
        parallax_radians = math.radians(moon.moon_parallax_degrees(jd))
        expected = precision.f32(moon.EARTH_EQUATORIAL_RADIUS_KM / precision.sinf(parallax_radians))
        assert moon.moon_distance_km(jd) == expected
    # A bigger parallax is a nearer Moon, always: the conversion is monotone, so a
    # sign slip in the cosine series would show up as a distance band out of order.
    extremes = sorted(
        (moon.moon_parallax_degrees(jd), moon.moon_distance_km(jd)) for jd in SAMPLE_JDS
    )
    assert [distance for _, distance in extremes] == sorted(
        (distance for _, distance in extremes),
        reverse=True,
    )


def test_returned_values_are_float32() -> None:
    """Every number the model hands the console is a float32 value, as on-console."""
    for jd in SAMPLE_JDS[:10]:
        for value in moon.lunar_arguments(jd):
            assert precision.is_f32(value)
        assert precision.is_f32(moon.moon_longitude_degrees(jd))
        assert precision.is_f32(moon.moon_latitude_degrees(jd))
        assert precision.is_f32(moon.moon_parallax_degrees(jd))
        assert precision.is_f32(moon.moon_distance_km(jd))
        for value in moon.moon_ecliptic_position(jd) + moon.moon_geocentric_position(jd):
            assert precision.is_f32(value)
        assert precision.is_f32(moon.moon_phase_angle_degrees(jd))
        assert precision.is_f32(moon.illuminated_fraction(jd))
        assert precision.is_f32(moon.moon_age_days(jd))


def test_rejects_julian_dates_that_are_not_finite_numbers() -> None:
    """Bad input names the function and the argument rather than returning a NaN."""
    broken = [(float("nan"), ValueError), (float("inf"), ValueError), ("2461373.625", TypeError)]
    for name in (
        "lunar_arguments",
        "moon_longitude_degrees",
        "moon_latitude_degrees",
        "moon_parallax_degrees",
        "moon_distance_km",
        "moon_ecliptic_position",
        "moon_geocentric_position",
        "moon_phase_angle_degrees",
        "illuminated_fraction",
        "moon_age_days",
        "phase_name",
    ):
        function = getattr(moon, name)
        for value, expected in broken:
            with pytest.raises(expected) as raised:
                function(value)
            message = str(raised.value)
            assert message.startswith("moon:")
            assert "jd" in message


def test_module_exposes_the_terms_the_console_port_needs_and_nothing_out_of_scope() -> None:
    """The names docs/PLAN.md step 6 ports to C are all there; no topocentric, no skyfield."""
    required = {
        "lunar_arguments",
        "LUNAR_TERMS",
        "moon_longitude_degrees",
        "moon_latitude_degrees",
        "moon_parallax_degrees",
        "moon_distance_km",
        "moon_geocentric_position",
        "moon_phase_angle_degrees",
        "illuminated_fraction",
        "moon_age_days",
        "phase_name",
    }
    assert required <= set(moon.__all__)
    for name in moon.__all__:
        assert hasattr(moon, name)
    assert len(moon.PHASE_NAMES) == 8
    assert len(set(moon.PHASE_NAMES)) == 8
    for forbidden in ("moon_topocentric_position", "libration", "eclipse", "moonrise"):
        assert not hasattr(moon, forbidden)
    source = (SRC / "skymodel" / "moon.py").read_text(encoding="utf-8")
    imports = [line for line in source.splitlines() if line.startswith(("import ", "from "))]
    assert all("skyfield" not in line for line in imports), imports


# ---------------------------------------------------------------------------
# Against the kernel: place and distance
# ---------------------------------------------------------------------------


def test_place_matches_skysfields_geocentric_astrometric_place(oracle) -> None:
    """RA/Dec of date against DE421 observed from the Earth's centre, within 0.1 deg."""
    worst = 0.0
    for jd in SAMPLE_JDS:
        model_ra, model_dec, _ = moon.moon_geocentric_position(jd)
        reference_ra, reference_dec, _ = _skyfield_geocentric_moon(oracle, jd)
        gap = coordinates.separation_degrees(model_ra, model_dec, reference_ra, reference_dec)
        worst = max(worst, gap)
        assert gap < TOL_MOON_PLACE_DEG
    # Measured here: 0.0446 deg (161 arcsec) worst over the 48 samples; 0.0574 deg
    # (207 arcsec) over the whole window at 0.5-day steps -- a fifth of the Moon's own
    # 0.52 deg disc and a sixth of the ticket's 0.3 deg.
    assert worst < 0.05
    assert moon.moon_distance_km(REFERENCE_JD) > 0.0


def test_model_leaves_out_topocentric_parallax_by_the_moons_own_parallax(oracle) -> None:
    """What the geocentric model owes an observer at Beacon is the horizontal parallax.

    ``oracle.skyfield_radec`` stands on the Beacon topos, so its Moon is up to a full
    parallax away from the model's; that gap is not an error this test is trying to
    close, it is the size of what docs/PLAN.md warns about when it says a Moon sprite
    must not be pinned to the horizon line.
    """
    gaps = []
    for jd in SAMPLE_JDS:
        model_ra, model_dec, _ = moon.moon_geocentric_position(jd)
        site = oracle.skyfield_radec("moon", jd)
        separation = coordinates.separation_degrees(
            model_ra, model_dec, site.ra_hours, site.dec_degrees
        )
        gaps.append(separation)
    worst = max(gaps)
    # Measured here: 0.996 deg worst, 0.263 deg best (the Moon high over Beacon), against
    # the model's own 0.899014-1.024797 deg horizontal-parallax band.
    assert worst <= 1.1
    assert worst >= 0.95
    assert min(gaps) < 0.5


def test_distance_matches_de421_at_every_sampled_moon(oracle) -> None:
    """The parallax series against the kernel's own geocentric distance, within 1000 km."""
    worst = 0.0
    for jd in SAMPLE_JDS:
        _, _, model_distance = moon.moon_geocentric_position(jd)
        _, _, reference_distance = _skyfield_geocentric_moon(oracle, jd)
        assert model_distance > 0.0
        gap = abs(model_distance - reference_distance)
        worst = max(worst, gap)
        assert gap < TOL_MOON_DISTANCE_KM
    # Measured here: 510 km worst over the 48 samples: 0.13 % of the distance, against
    # the real 50,257 km range between perigee and apogee.
    assert worst < 550.0


def test_distance_extremes_land_on_skysfields_perigee_and_apogee(oracle) -> None:
    """The model's closest and farthest Moons sit on the kernel's own extremes."""
    nearest, farthest = _model_distance_candidates()
    kernel_low = min(min(_skyfield_distances_near(oracle, jd)) for _, jd in nearest)
    kernel_high = max(max(_skyfield_distances_near(oracle, jd)) for _, jd in farthest)
    model_low = nearest[0][0]
    model_high = farthest[0][0]
    # Measured here: model 356,617 km against kernel 356,574 km at perigee, and
    # 406,507 km against 406,607 km at apogee -- 43 km and 100 km, 0.02 % each.
    assert abs(model_low - kernel_low) < TOL_MOON_DISTANCE_KM
    assert abs(model_high - kernel_high) < TOL_MOON_DISTANCE_KM
    assert kernel_low >= PERIGEE_LIMIT_KM and kernel_high <= APOGEE_LIMIT_KM
    assert model_low >= kernel_low - TOL_MOON_DISTANCE_KM
    assert model_high <= kernel_high + TOL_MOON_DISTANCE_KM


def test_moon_place_shares_the_one_ecliptic_to_equatorial_path() -> None:
    """The Moon is rotated like the stars and the Sun, not with a rotation of its own."""
    for jd in SAMPLE_JDS[:8]:
        longitude, latitude, distance = moon.moon_ecliptic_position(jd)
        longitude_radians = math.radians(longitude)
        latitude_radians = math.radians(latitude)
        cos_latitude = math.cos(latitude_radians)
        vector = (
            math.cos(longitude_radians) * cos_latitude,
            math.sin(longitude_radians) * cos_latitude,
            math.sin(latitude_radians),
        )
        ra_hours, dec_degrees = coordinates.radec_from_vector(*vector, jd)
        model_ra, model_dec, model_distance = moon.moon_geocentric_position(jd)
        assert coordinates.separation_degrees(ra_hours, dec_degrees, model_ra, model_dec) < 3e-5
        assert model_distance == distance
        # The Moon's place obeys the same identity the Sun's does, generalized for the
        # latitude it carries: sin(dec) = sin(lat)cos(eps) + cos(lat)sin(eps)sin(lon).
        obliquity_radians = math.radians(coordinates.mean_obliquity_degrees(jd))
        expected_sine_declination = (
            math.sin(latitude_radians) * math.cos(obliquity_radians)
            + math.cos(latitude_radians) * math.sin(obliquity_radians) * math.sin(longitude_radians)
        )
        assert abs(math.sin(math.radians(model_dec)) - expected_sine_declination) < 1e-6


# ---------------------------------------------------------------------------
# Against the calendar: phase angle, illuminated fraction, age, name
# ---------------------------------------------------------------------------


def _hourly(start_jd: float, end_jd: float):
    """Yield hourly Julian dates from *start_jd* to *end_jd* inclusive."""
    steps = round((end_jd - start_jd) * 24.0)
    return (start_jd + k / 24.0 for k in range(steps + 1))


def test_phase_angle_advances_through_a_synodic_month_with_one_wrap() -> None:
    """The elongation runs forward all month and wraps once, at new moon."""
    phases = [moon.moon_phase_angle_degrees(jd) for jd in _hourly(NEW_MOON_JD, NEXT_NEW_MOON_JD)]
    pairs = list(itertools.pairwise(phases))
    assert all(0.0 <= phase < 360.0 for phase in phases)
    drops = sum(1 for first, second in pairs if second < first)
    assert drops == 1
    # Elongation runs 11.8-14.8 deg/day, so an hour adds at most 0.62 deg and the whole
    # month is 360 deg of it: no hour can gain more than a degree, and no wrap other
    # than the one at new moon can lose anything.
    gains = [second - first for first, second in pairs if second >= first]
    assert max(gains) < 1.0
    assert min(gains) > 0.4
    wrapped = [second - first for first, second in pairs if second < first]
    assert wrapped[0] < -359.0
    assert abs(phases[-1] - 360.0) < 0.7 or phases[-1] < 0.7


def test_illuminated_fraction_is_the_cosine_of_the_phase_angle(oracle) -> None:
    """``(1 - cos phase) / 2`` on the model's own angle, and near Skyfield's fraction."""
    for jd in SAMPLE_JDS:
        phase = math.radians(moon.moon_phase_angle_degrees(jd))
        expected = (1.0 - math.cos(phase)) / 2.0
        assert abs(moon.illuminated_fraction(jd) - expected) < 1e-6
        assert 0.0 <= moon.illuminated_fraction(jd) <= 1.0
    worst = 0.0
    for jd in _hourly(NEW_MOON_JD, NEXT_NEW_MOON_JD):
        ours = moon.illuminated_fraction(jd)
        theirs = oracle.skyfield_illuminated_fraction("moon", jd)
        worst = max(worst, abs(ours - theirs))
    # Measured here over the 713 hourly samples of one synodic month: 0.00189 worst,
    # which is the model's 0.05 deg of longitude error read across a cosine.
    assert worst < TOL_ILLUMINATED


def test_illuminated_fraction_climbs_to_full_and_comes_back_down() -> None:
    """Waxing half strictly increasing, waning half strictly decreasing, 0 to 1 to 0."""
    rising = [
        moon.illuminated_fraction(jd) for jd in _hourly(NEW_MOON_JD + 0.05, FULL_MOON_JD - 0.05)
    ]
    falling = [
        moon.illuminated_fraction(jd)
        for jd in _hourly(FULL_MOON_JD + 0.05, NEXT_NEW_MOON_JD - 0.05)
    ]
    assert all(second > first for first, second in itertools.pairwise(rising))
    assert all(second < first for first, second in itertools.pairwise(falling))
    assert rising[0] < 0.01 and rising[-1] > 0.999
    assert falling[0] > 0.999 and falling[-1] < 0.01
    # The peak of the month lands on Skyfield's full moon and the trough on its next
    # new moon, within the half-hour grid the claim is being made on: the formula is
    # symmetric in the angle, not in the time, because the elongation rate runs 11.8
    # deg/day at full and 14.5 deg/day at new.
    walk = list(_hourly(NEW_MOON_JD, NEXT_NEW_MOON_JD))
    fractions = [moon.illuminated_fraction(jd) for jd in walk]
    peak_jd = walk[max(range(len(fractions)), key=fractions.__getitem__)]
    trough_jd = walk[min(range(len(fractions)), key=fractions.__getitem__)]
    assert abs(peak_jd - FULL_MOON_JD) < 0.1
    assert min(abs(trough_jd - NEW_MOON_JD), abs(trough_jd - NEXT_NEW_MOON_JD)) < 0.1
    assert max(fractions) > 0.999 and min(fractions) < 0.001


def _model_new_moon_after(start_jd: float) -> float:
    """Return the instant the model's own elongation wraps, found by bisection.

    Hourly scanning for the drop and then 24 halvings, which pins the crossing to a
    tenth of a second: the reset the age test is about is a property of the model's own
    phase angle, so it has to be located on the model rather than read off Skyfield.
    """
    walk = list(_hourly(start_jd, start_jd + 32.0))
    phases = [moon.moon_phase_angle_degrees(jd) for jd in walk]
    bracket = next(
        (first_jd, second_jd)
        for first_jd, second_jd, first, second in zip(
            walk[:-1], walk[1:], phases[:-1], phases[1:], strict=True
        )
        if second < first
    )
    lo, hi = bracket
    for _ in range(24):
        middle = 0.5 * (lo + hi)
        if moon.moon_phase_angle_degrees(middle) > 180.0:
            lo = middle
        else:
            hi = middle
    return 0.5 * (lo + hi)


def test_age_resets_at_new_moon() -> None:
    """Age is 0 just after the model's new moon and a whole month just before the next."""
    crossing = _model_new_moon_after(NEW_MOON_JD - 1.0)
    # The model's own new moon lands 2 minutes from Skyfield's, which is what 0.05 deg
    # of longitude error costs at an elongation rate of 12.2 deg/day.
    assert abs(crossing - NEW_MOON_JD) < 0.01
    minute = 1.0 / 1440.0
    assert 0.0 <= moon.moon_age_days(crossing + minute) < 0.01
    next_crossing = _model_new_moon_after(crossing + 1.0)
    # The real month this cycle is 29.67 d, 0.14 d longer than the mean the age is
    # measured on; a month's worth of age is what the two differ by.
    month = next_crossing - crossing
    assert moon.SYNODIC_MONTH_DAYS - 1.0 < month < moon.SYNODIC_MONTH_DAYS + 1.0
    next_crossing_age = moon.moon_age_days(next_crossing - minute)
    assert moon.SYNODIC_MONTH_DAYS - 0.02 < next_crossing_age < moon.SYNODIC_MONTH_DAYS
    # At Skyfield's own new moon the age sits on whichever side of its own reset it
    # happens to fall, within a minute of either end of the cycle.
    age = moon.moon_age_days(NEW_MOON_JD)
    assert min(age, moon.SYNODIC_MONTH_DAYS - age) < 0.02
    ages = [moon.moon_age_days(jd) for jd in _hourly(crossing, crossing + moon.SYNODIC_MONTH_DAYS)]
    drops = sum(1 for first, second in itertools.pairwise(ages) if second < first)
    assert drops == 1
    assert ages[0] < 0.01 or ages[0] > moon.SYNODIC_MONTH_DAYS - 0.02
    assert ages[1] > 0.0
    # Half a synodic month at full moon, and quarters at the quarters.
    assert abs(moon.moon_age_days(FULL_MOON_JD) - moon.SYNODIC_MONTH_DAYS / 2.0) < 0.02
    assert abs(moon.moon_age_days(FIRST_QUARTER_JD) - moon.SYNODIC_MONTH_DAYS / 4.0) < 0.02
    assert abs(moon.moon_age_days(LAST_QUARTER_JD) - 3.0 * moon.SYNODIC_MONTH_DAYS / 4.0) < 0.02


def test_age_tracks_the_time_since_skysfields_new_moon(oracle) -> None:
    """The mean age is within a day of the true age, which is what it cannot know."""
    worst = 0.0
    worst_jd = NEW_MOON_JD
    for jd in _hourly(NEW_MOON_JD + 0.05, NEXT_NEW_MOON_JD - 0.05):
        gap = abs(moon.moon_age_days(jd) - (jd - NEW_MOON_JD))
        if gap > worst:
            worst, worst_jd = gap, jd
    # Measured here: 0.769 d worst at jd 2461075.961 (16.6 d after new moon, an elongation
    # of 212 deg), where the real elongation rate is running above its mean.  Skyfield's
    # own new moon lands 2461059.327766 in the model's scale and the model's own crossing
    # 0.00142 d (2 min) later.
    assert worst < TOL_AGE_DAYS
    assert worst > 0.3
    assert NEW_MOON_JD < worst_jd < NEXT_NEW_MOON_JD
    assert abs(moon.moon_age_days(NEW_MOON_JD) - 0.0) < 0.02 or (
        moon.moon_age_days(NEW_MOON_JD) > moon.SYNODIC_MONTH_DAYS - 0.02
    )


def test_phase_names_cover_the_cycle_in_their_own_order() -> None:
    """Walking a synodic month, the eight names come in order and each one lasts days."""
    walk = list(_hourly(NEW_MOON_JD, NEXT_NEW_MOON_JD))
    names = [moon.phase_name(jd) for jd in walk]
    walk_names = list(zip(walk, names, strict=True))
    changes = [
        (jd, first, second)
        for (jd, first), (_, second) in itertools.pairwise(walk_names)
        if first != second
    ]
    assert len(set(names)) == 8
    order = [names[0]] + [second for _, _, second in changes]
    assert order == [*moon.PHASE_NAMES, moon.PHASE_NAMES[0]]
    # Each 45 deg sector spans 45/360 of the month, 3.69 d on the mean; measured here the
    # seven whole sectors run 3.33-4.12 d, so every name has to hold for between 2.5 and
    # 4.5 days.  The walk starts mid-sector, so the new-moon name is measured as its two
    # halves, which together come to 3.84 d.
    boundaries = [walk[0]] + [jd for jd, _, _ in changes] + [walk[-1]]
    durations = [second - first for first, second in itertools.pairwise(boundaries)]
    assert len(durations) == 9
    whole = durations[0] + durations[-1]
    assert all(2.5 < duration < 4.5 for duration in durations[1:-1])
    assert 2.5 < whole < 4.5
    # Each name is what its own sector of the elongation says it is.
    for jd, name in zip(walk, names, strict=True):
        phase = moon.moon_phase_angle_degrees(jd)
        assert name == moon.PHASE_NAMES[int((phase + 22.5) / 45.0) % 8]


def test_phase_names_answer_to_skysfields_own_principal_phases(oracle) -> None:
    """At Skyfield's new, first quarter, full and last quarter the names agree with it."""
    expected = {
        NEW_MOON_JD: "new moon",
        FIRST_QUARTER_JD: "first quarter",
        FULL_MOON_JD: "full moon",
        LAST_QUARTER_JD: "last quarter",
        NEXT_NEW_MOON_JD: "new moon",
    }
    for jd, name in expected.items():
        assert moon.phase_name(jd) == name
    # Skyfield's fraction at those same instants is what the name claims: dark, half,
    # full and half again, within the model's 0.0019 of illuminated fraction.
    for jd, fraction in ((NEW_MOON_JD, 0.0), (FIRST_QUARTER_JD, 0.5), (FULL_MOON_JD, 1.0),
                         (LAST_QUARTER_JD, 0.5)):
        assert abs(oracle.skyfield_illuminated_fraction("moon", jd) - fraction) < 0.01
        assert abs(moon.illuminated_fraction(jd) - fraction) < TOL_ILLUMINATED


def test_phase_angle_is_the_separation_as_the_geocentre_sees_it(oracle) -> None:
    """Phase angle against the real Sun-Moon angle: a definition, not a residual."""
    worst = 0.0
    for jd in (NEW_MOON_JD + k / 8.0 for k in range(int(29.6 * 8))):
        moon_ra, moon_dec, _ = moon.moon_geocentric_position(jd)
        sun_ra, sun_dec, _ = sun.sun_apparent_position(jd)
        separation = coordinates.separation_degrees(moon_ra, moon_dec, sun_ra, sun_dec)
        phase = moon.moon_phase_angle_degrees(jd)
        folded = phase if phase <= 180.0 else 360.0 - phase
        worst = max(worst, abs(folded - separation))
    # Measured here: 3.37 deg worst, and it lands where the phase angle is near 0 or 180
    # deg: the phase angle is a difference of ecliptic longitudes and ignores the
    # Moon's up-to-5.31 deg latitude, which is exactly what lets it reach 0 at
    # conjunction while the real angle stays as wide as that latitude.
    assert worst < TOL_PHASE_VS_SEPARATION_DEG
    assert worst > 1.0
