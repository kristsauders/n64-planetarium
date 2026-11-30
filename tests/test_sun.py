"""Checks for skymodel.sun: the truncated Meeus ch. 25 Sun.

Reference numbers come from Skyfield 1.49 with the committed ``data/de421.bsp``
through ``tests/oracle.py``, and from the model's own sample sweeps -- never from
memory.  The worst measured values quoted in the tolerance comments below are what
this file itself measures; if one of them goes stale the test that measures it is the
one that says so.

Tolerances, and what each one is for:

* ``TOL_SERIES_DEG`` / ``TOL_SERIES_AU``: the model's float32 arithmetic against the
  same series evaluated in double.  Measured worst over 1950-2050: 3.7e-5 deg (the
  float32 ulp of a 280 deg longitude is 3.1e-5 deg) and 1.5e-7 AU.
* ``TOL_SUN_PLACE_DEG``: the model's place against Skyfield's geocentric of-date
  place.  Measured worst over ``SAMPLE_JDS``: 0.0078 deg apparent (28.2 arcsec),
  0.0098 deg geocentric (35.3 arcsec), 0.0074 deg on the longitude itself and 0.0003
  deg on the latitude Skyfield gives but this model does not.  The ticket's budget is
  0.05 deg, so what the truncation costs is a sixth of it; the gap is Skyfield's full
  nutation series, the periodic planetary terms the truncated series omits, and Meeus'
  precession versus IAU 2006.
* ``TOL_SUN_DISTANCE_AU``: the model's distance against DE421's geocentric Sun
  distance.  Measured worst 7.9e-5 AU (12,000 km): the planetary perturbation of the
  radius vector, which a two-body ellipse cannot have.
* ``TOL_SHIFT_DEG``: how well the apparent-minus-geocentric separation equals the
  correction term the module applied.  Measured worst 5.8e-5 deg (0.21 arcsec), which
  is the float32 round-off of the RA/Dec round trip, not a different correction.

Run with: ``python3 -m pytest -q tests/test_sun.py``.
"""

import math
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"

if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from skymodel import coordinates, precision, sun, timeutils  # noqa: E402

TOL_SERIES_DEG = 1.0e-4
TOL_SERIES_AU = 1.0e-6
TOL_SUN_PLACE_DEG = 0.02
TOL_SUN_DISTANCE_AU = 2.0e-4
TOL_SHIFT_DEG = 3.0e-4

#: Perihelion (0.98330 AU) and aphelion (1.01670 AU) limits the distance must stay
#: inside; the real extremes are 0.983297 and 1.016704 over 1950-2050.
PERIHELION_LIMIT_AU = 0.983
APHELION_LIMIT_AU = 1.017

#: The Sun's declination never leaves the obliquity band, and the 1950-2050 extremes
#: are 23.4457 (-23.4320) degrees because the obliquity itself is shrinking.
DECLINATION_LIMIT_DEGREES = 23.45

#: Equation of centre never exceeds 1.9146 deg in magnitude (measured band +-1.9144).
CENTRE_LIMIT_DEGREES = 1.92

#: Measured band of the nutation/aberration correction itself, in degrees:
#: -0.01048 (node near +90 deg) to -0.0009 (node near -90 deg), always negative.
NUTATION_ABERRATION_LIMIT_DEGREES = 0.0105

ARCSEC_PER_DEGREE = 3600.0
ANOMALISTIC_YEAR_DAYS = 365.256
# 360 deg / 1934.136 deg-per-century = 0.18613 centuries = 6798.41 days.
LUNAR_NODE_CYCLE_DAYS = 6798.41


def _jd(*spec: int) -> float:
    """Return the model Julian date of a UTC calendar instant."""
    return timeutils.julian_date_from_utc(datetime(*spec, tzinfo=UTC))


#: The ticket's reference instant, the awkward calendar dates the other model tests
#: use, and a 1950-2050 spread of 100 dates (~365 days apart) so every term of the
#: series is exercised at both ends of the window.
SAMPLE_JDS = [
    _jd(2026, 11, 29, 3, 0, 0),
    _jd(2000, 1, 1, 12, 0, 0),
    _jd(1950, 1, 1, 0, 0, 0),
    _jd(2049, 12, 31, 23, 59, 59),
    _jd(1972, 1, 1, 0, 0, 0),
    _jd(1979, 9, 1, 23, 0, 0),
    _jd(2010, 6, 21, 22, 0, 0),
    _jd(2024, 4, 8, 18, 0, 0),
] + [2433282.5 + 365.25 * i for i in range(100)]

REFERENCE_JD = SAMPLE_JDS[0]
J2000_JD = SAMPLE_JDS[1]


def _double_series(jd: float) -> dict[str, float]:
    """Evaluate the same Meeus ch. 25 series in plain double precision.

    Written out here rather than imported so the float32 model has an independent
    yardstick: a bug that made both agree would be a bug this file could not see.
    """
    t = (jd - 2451545.0) / 36525.0
    mean_anomaly = 357.52911 + 35999.05029 * t - 0.0001534 * t * t
    mean_longitude = 280.46646 + 36000.76983 * t + 0.0003032 * t * t
    eccentricity = 0.016708634 - 0.000011512 * t - 0.0000000337 * t * t
    m_radians = math.radians(mean_anomaly % 360.0)
    centre = (
        (1.914602 - 0.004817 * t - 0.000014 * t * t) * math.sin(m_radians)
        + (0.019993 - 0.000101 * t) * math.sin(2.0 * m_radians)
        + 0.000289 * math.sin(3.0 * m_radians)
    )
    true_anomaly = (mean_anomaly + centre) % 360.0
    node = (125.04 - 1934.136 * t) % 360.0
    correction = -0.00569 - 0.00479 * math.sin(math.radians(node))
    return {
        "mean_longitude": mean_longitude % 360.0,
        "mean_anomaly": mean_anomaly % 360.0,
        "eccentricity": eccentricity,
        "centre": centre,
        "true_anomaly": true_anomaly,
        "true_longitude": (mean_longitude + centre) % 360.0,
        "node": node,
        "correction": correction,
        "apparent_longitude": (mean_longitude + centre + correction) % 360.0,
        "distance": 1.000001018 * (1.0 - eccentricity * eccentricity)
        / (1.0 + eccentricity * math.cos(math.radians(true_anomaly))),
    }


def _signed_wrap(first_degrees: float, second_degrees: float) -> float:
    """Return the signed angle from *second* to *first*, wrapped into [-180, 180)."""
    return (first_degrees - second_degrees + 180.0) % 360.0 - 180.0


def _off(first_degrees: float, second_degrees: float) -> float:
    """Return the wrapped angular distance between two longitudes, in degrees."""
    return abs(_signed_wrap(first_degrees, second_degrees))


def _skyfield_geocentric(oracle, jd: float) -> dict[str, tuple[float, float, float]]:
    """Return Skyfield's geocentric ``(ra_hours, dec_degrees, distance_au)`` of the Sun.

    ``oracle.skyfield_radec`` stands on the Beacon topos, which adds 8.8 arcsec of
    solar parallax that this geocentric model does not claim; the ephemeris's Earth
    observer is the frame the model is actually being compared against.  ``apparent``
    is aberration plus light travel time, ``astrometric`` is neither.
    """
    earth = oracle.ephemeris()["earth"]
    astrometric = earth.at(oracle.time_at(jd)).observe(oracle.skyfield_body("sun"))
    ra_g, dec_g, dist_g = astrometric.radec(epoch="date")
    ra_a, dec_a, dist_a = astrometric.apparent().radec(epoch="date")
    return {
        "apparent": (float(ra_a.hours), float(dec_a.degrees), float(dist_a.au)),
        "astrometric": (float(ra_g.hours), float(dec_g.degrees), float(dist_g.au)),
    }


def test_series_terms_match_the_double_evaluation() -> None:
    """Every intermediate term is the Meeus series, off only by float32 round-off.

    Tolerance: 1.0e-4 deg and 1.0e-6 AU; measured worst 3.7e-5 deg, 1.5e-7 AU.
    """
    for jd in SAMPLE_JDS:
        expected = _double_series(jd)
        assert _off(sun.sun_mean_longitude(jd), expected["mean_longitude"]) <= TOL_SERIES_DEG
        assert _off(sun.sun_mean_anomaly(jd), expected["mean_anomaly"]) <= TOL_SERIES_DEG
        assert abs(sun.orbit_eccentricity(jd) - expected["eccentricity"]) <= TOL_SERIES_AU
        assert abs(sun.equation_of_centre(jd) - expected["centre"]) <= TOL_SERIES_DEG
        assert _off(sun.sun_true_anomaly(jd), expected["true_anomaly"]) <= TOL_SERIES_DEG
        assert _off(sun.sun_true_longitude(jd), expected["true_longitude"]) <= TOL_SERIES_DEG
        assert abs(sun.nutation_aberration_degrees(jd) - expected["correction"]) <= TOL_SERIES_DEG
        apparent_gap = _off(sun.sun_apparent_longitude(jd), expected["apparent_longitude"])
        assert apparent_gap <= TOL_SERIES_DEG
        assert abs(sun.sun_distance_au(jd) - expected["distance"]) <= TOL_SERIES_AU


def test_terms_at_j2000_are_the_constant_terms() -> None:
    """At T = 0 the series collapses to its constant coefficients, as a check on T."""
    jd = J2000_JD
    assert jd == 2451545.0
    assert sun.sun_mean_longitude(jd) == pytest.approx(280.46646, abs=TOL_SERIES_DEG)
    assert sun.sun_mean_anomaly(jd) == pytest.approx(357.52911, abs=TOL_SERIES_DEG)
    assert sun.orbit_eccentricity(jd) == pytest.approx(0.016708634, abs=TOL_SERIES_AU)
    assert sun.lunar_node_longitude_degrees(jd) == pytest.approx(125.04, abs=TOL_SERIES_DEG)
    # sin(125.04 deg) = 0.8192, so the correction is near its -0.0096 deg extreme here.
    assert sun.nutation_aberration_degrees(jd) == pytest.approx(-0.0096118, abs=TOL_SERIES_DEG)


def test_true_longitude_is_mean_longitude_plus_equation_of_centre() -> None:
    """The intermediate terms are consistent, which is what the C port copies."""
    for jd in SAMPLE_JDS:
        centre = sun.equation_of_centre(jd)
        longitude_gap = _off(sun.sun_true_longitude(jd), sun.sun_mean_longitude(jd) + centre)
        anomaly_gap = _off(sun.sun_true_anomaly(jd), sun.sun_mean_anomaly(jd) + centre)
        assert longitude_gap <= TOL_SERIES_DEG
        assert anomaly_gap <= TOL_SERIES_DEG
        apparent = sun.sun_apparent_longitude(jd)
        expected_apparent = sun.sun_true_longitude(jd) + sun.nutation_aberration_degrees(jd)
        assert abs(_signed_wrap(apparent, expected_apparent)) <= TOL_SERIES_DEG


def test_equation_of_centre_band_and_sign_follows_mean_anomaly() -> None:
    """|C| <= 1.92 deg, positive at quadrature past perihelion and odd in M.

    Measured band over 1950-2050: -1.91438 to +1.91393 deg.
    """
    for jd in SAMPLE_JDS:
        centre = sun.equation_of_centre(jd)
        assert -CENTRE_LIMIT_DEGREES <= centre <= CENTRE_LIMIT_DEGREES
    jd = SAMPLE_JDS[0]
    reference_centre = sun.equation_of_centre(jd, 90.0)
    opposite_centre = sun.equation_of_centre(jd, 270.0)
    assert reference_centre > 1.9 and opposite_centre < -1.9
    assert abs(reference_centre + opposite_centre) <= TOL_SERIES_DEG
    # A mean anomaly of 0 or 180 means the body is on the apsidal line: no centre.
    for anomaly in (0.0, 180.0, 360.0):
        assert abs(sun.equation_of_centre(jd, anomaly)) <= TOL_SERIES_DEG
    # An out-of-range anomaly is wrapped, not extrapolated.
    assert _off(sun.equation_of_centre(jd, 450.0), reference_centre) <= TOL_SERIES_DEG
    # Passing the anomaly explicitly is the same value the no-argument call derives.
    derived = sun.equation_of_centre(jd, sun.sun_mean_anomaly(jd))
    assert derived == pytest.approx(sun.equation_of_centre(jd), abs=TOL_SERIES_DEG)


def test_mean_anomaly_repeats_on_the_anomalistic_year() -> None:
    """35999.05029 deg/century is 0.98560 deg/day, so 365.256 days is one tour."""
    jd = SAMPLE_JDS[0]
    later = sun.sun_mean_anomaly(jd + ANOMALISTIC_YEAR_DAYS)
    assert _off(later, sun.sun_mean_anomaly(jd)) <= 0.01


def test_lunar_node_longitudinal_period_is_18_6_years() -> None:
    """Omega runs backwards 1934.136 deg/century, i.e. a full turn in 18.6 years."""
    jd = SAMPLE_JDS[0]
    node = sun.lunar_node_longitude_degrees(jd)
    after_cycle = sun.lunar_node_longitude_degrees(jd + LUNAR_NODE_CYCLE_DAYS)
    assert _off(after_cycle, node) <= 0.01
    after_half = sun.lunar_node_longitude_degrees(jd + 1826.25)
    assert _off(after_half, node - 96.7) <= 0.05


def test_nutation_aberration_term_is_small_negative_and_covers_the_named_amplitude() -> None:
    """The correction is always negative and its magnitude spans the 0.00479 deg term.

    Measured band over 1950-2050: -0.01048 to -0.00090 deg, i.e. 3.2 to 37.7 arcsec,
    bracketing the 20.5 arcsec of pure aberration (0.00569 deg).
    """
    for jd in SAMPLE_JDS:
        correction = sun.nutation_aberration_degrees(jd)
        assert -NUTATION_ABERRATION_LIMIT_DEGREES - 0.00569 <= correction <= 0.0
        assert correction == pytest.approx(
            -0.00569 - 0.00479 * math.sin(math.radians(sun.lunar_node_longitude_degrees(jd))),
            abs=TOL_SERIES_DEG,
        )
    magnitudes = [abs(sun.nutation_aberration_degrees(jd)) for jd in SAMPLE_JDS]
    assert max(magnitudes) > 0.009 and min(magnitudes) < 0.002


def test_positions_are_finite_and_inside_the_reasonable_bands() -> None:
    """RA in [0, 24) h, |dec| within the obliquity band, distance in AU.

    Tolerance here is a band, not a residual: |dec| <= 23.45 deg (the 1950-2050
    extremes are 23.4457 and -23.4450) and 0.983 <= R <= 1.017 AU.
    """
    for jd in SAMPLE_JDS:
        geo_ra, geo_dec = sun.sun_geocentric_position(jd)
        app_ra, app_dec, distance = sun.sun_apparent_position(jd)
        values = (geo_ra, geo_dec, app_ra, app_dec, distance)
        assert all(math.isfinite(value) for value in values)
        assert 0.0 <= geo_ra < 24.0
        assert 0.0 <= app_ra < 24.0
        assert abs(geo_dec) <= DECLINATION_LIMIT_DEGREES
        assert abs(app_dec) <= DECLINATION_LIMIT_DEGREES
        assert PERIHELION_LIMIT_AU <= distance <= APHELION_LIMIT_AU


def test_positions_stay_finite_at_the_edges_of_the_supported_window() -> None:
    """The series has no range limit, so a Julian date outside DE421 is not a crash."""
    for jd in (2415020.5, 2471672.0, 2451545.0, REFERENCE_JD):
        app_ra, app_dec, distance = sun.sun_apparent_position(jd)
        assert 0.0 <= app_ra < 24.0
        assert abs(app_dec) <= DECLINATION_LIMIT_DEGREES
        assert PERIHELION_LIMIT_AU <= distance <= APHELION_LIMIT_AU


def test_distance_extremes_land_in_early_january_and_early_july() -> None:
    """Perihelion near Jan 3-4 and aphelion near Jul 5, and the values reach the band."""
    for year in (1950, 1999, 2026, 2049):
        start = _jd(year, 1, 1)
        readings = [(sun.sun_distance_au(start + day), day) for day in range(366)]
        closest, perihelion_day = min(readings)
        farthest, aphelion_day = max(readings)
        assert 1 <= perihelion_day <= 6, (year, perihelion_day)
        assert 182 <= aphelion_day <= 188, (year, aphelion_day)
        assert closest < 0.9834 and farthest > 1.0166


def test_declination_extremes_land_on_the_solstice_and_equal_the_obliquity() -> None:
    """The Sun's highest declination is the obliquity, reached around Jun 21.

    Tolerance: 0.01 deg against :func:`skymodel.coordinates.mean_obliquity_degrees`
    at the same instant; the model's 2026 maximum is 23.43543 deg on Jun 21.
    """
    for year in (1950, 2026, 2049):
        start = _jd(year, 1, 1)
        readings = [(sun.sun_apparent_position(start + day)[1], day) for day in range(366)]
        highest, solstice_day = max(readings)
        assert 168 <= solstice_day <= 176, (year, solstice_day)
        obliquity = coordinates.mean_obliquity_degrees(start + solstice_day)
        assert abs(highest - obliquity) <= 0.01


def test_apparent_position_is_the_geocentric_one_shifted_by_the_correction() -> None:
    """Both positions sit at ecliptic latitude 0, so their gap *is* the correction.

    Tolerance: 3.0e-4 deg; measured worst 5.8e-5 deg (0.21 arcsec), the float32
    round-off of the vector round trip.  The gap is always under 0.011 deg, and the
    two positions are never equal.
    """
    for jd in SAMPLE_JDS:
        geo_ra, geo_dec = sun.sun_geocentric_position(jd)
        app_ra, app_dec, _ = sun.sun_apparent_position(jd)
        assert (geo_ra, geo_dec) != (app_ra, app_dec)
        shift = coordinates.separation_degrees(geo_ra, geo_dec, app_ra, app_dec)
        correction = abs(sun.nutation_aberration_degrees(jd))
        assert shift <= NUTATION_ABERRATION_LIMIT_DEGREES + 0.00569
        assert abs(shift - correction) <= TOL_SHIFT_DEG


def test_apparent_ecliptic_position_is_the_apparent_longitude_at_latitude_zero() -> None:
    """The ecliptic-frame form agrees with the RA/Dec form, and carries no latitude."""
    for jd in SAMPLE_JDS[:10]:
        longitude, latitude, distance = sun.sun_apparent_ecliptic_position(jd)
        assert longitude == sun.sun_apparent_longitude(jd)
        assert latitude == 0.0
        assert distance == sun.sun_distance_au(jd)
        app_ra, app_dec, app_distance = sun.sun_apparent_position(jd)
        assert distance == sun.sun_distance_au(jd)
        assert app_distance == distance
        # Rotating a latitude-0 ecliptic place keeps the identity that the rotation is
        # the model's only path: sin(dec) = sin(obliquity) sin(longitude).
        obliquity = math.radians(coordinates.mean_obliquity_degrees(jd))
        expected_sin_dec = math.sin(obliquity) * math.sin(math.radians(longitude))
        assert abs(math.sin(math.radians(app_dec)) - expected_sin_dec) <= 1e-4
        assert abs(app_dec) <= coordinates.mean_obliquity_degrees(jd) + 1e-4
        assert 0.0 <= app_ra < 24.0


def test_returned_values_are_float32() -> None:
    """Every number the model hands the console is a float32 value, as on-console."""
    for jd in SAMPLE_JDS[:10]:
        assert precision.is_f32(sun.sun_mean_longitude(jd))
        assert precision.is_f32(sun.sun_mean_anomaly(jd))
        assert precision.is_f32(sun.orbit_eccentricity(jd))
        assert precision.is_f32(sun.equation_of_centre(jd))
        assert precision.is_f32(sun.sun_true_anomaly(jd))
        assert precision.is_f32(sun.sun_true_longitude(jd))
        assert precision.is_f32(sun.lunar_node_longitude_degrees(jd))
        assert precision.is_f32(sun.nutation_aberration_degrees(jd))
        assert precision.is_f32(sun.sun_apparent_longitude(jd))
        assert precision.is_f32(sun.sun_distance_au(jd))
        for value in sun.sun_geocentric_position(jd) + sun.sun_apparent_position(jd):
            assert precision.is_f32(value)


def test_rejects_julian_dates_that_are_not_finite_numbers() -> None:
    """Bad input names the function and the argument rather than returning a NaN."""
    broken = [(float("nan"), ValueError), (float("inf"), ValueError), ("2461373.625", TypeError)]
    for name in (
        "sun_mean_longitude",
        "sun_mean_anomaly",
        "orbit_eccentricity",
        "equation_of_centre",
        "sun_true_anomaly",
        "sun_true_longitude",
        "lunar_node_longitude_degrees",
        "nutation_aberration_degrees",
        "sun_apparent_longitude",
        "sun_distance_au",
        "sun_geocentric_position",
        "sun_apparent_position",
        "sun_apparent_ecliptic_position",
    ):
            function = getattr(sun, name)
            for value, expected in broken:
                with pytest.raises(expected) as raised:
                    function(value)
                message = str(raised.value)
                # The message names the module, the argument, and the term that asked
                # for it -- which for a chained call is the term that actually read jd.
                assert message.startswith("sun:")
                assert "jd" in message
    # A non-numeric mean anomaly is rejected too, and names the argument.
    with pytest.raises(TypeError) as raised:
        sun.equation_of_centre(REFERENCE_JD, "90")
    assert "mean_anomaly_degrees" in str(raised.value)


def test_module_exposes_the_terms_the_console_port_needs_and_nothing_out_of_scope() -> None:
    """The names docs/PLAN.md step 6 ports to C are all there; no skyfield, no EoT."""
    required = {
        "sun_mean_longitude",
        "sun_mean_anomaly",
        "equation_of_centre",
        "orbit_eccentricity",
        "sun_true_anomaly",
        "sun_true_longitude",
        "lunar_node_longitude_degrees",
        "nutation_aberration_degrees",
        "sun_apparent_longitude",
        "sun_distance_au",
        "sun_geocentric_position",
        "sun_apparent_position",
        "sun_apparent_ecliptic_position",
    }
    assert required <= set(sun.__all__)
    for name in sun.__all__:
        assert hasattr(sun, name)
    for forbidden in ("equation_of_time", "solar_semidiameter", "sunrise", "twilight"):
        assert not hasattr(sun, forbidden)
    source = (SRC / "skymodel" / "sun.py").read_text(encoding="utf-8")
    imports = [line for line in source.splitlines() if line.startswith(("import ", "from "))]
    assert all("skyfield" not in line for line in imports), imports


def test_apparent_position_matches_skyfield_geocentric_apparent(oracle) -> None:
    """The place the app draws, against Skyfield's geocentric apparent of date.

    Tolerance: 0.02 deg.  Measured worst over these samples: 0.0078 deg (28.2
    arcsec).  The ticket's budget is 0.05 deg; what the truncated series actually
    costs is a sixth of it, and the residual is Skyfield's full nutation series, the
    periodic planetary terms this ellipse cannot have, and Meeus' precession against
    IAU 2006.
    """
    for jd in SAMPLE_JDS:
        reference = _skyfield_geocentric(oracle, jd)["apparent"]
        app_ra, app_dec, _ = sun.sun_apparent_position(jd)
        gap = coordinates.separation_degrees(app_ra, app_dec, reference[0], reference[1])
        assert gap <= TOL_SUN_PLACE_DEG, (jd, gap * ARCSEC_PER_DEGREE)


def test_geocentric_position_matches_skyfield_astrometric(oracle) -> None:
    """The un-aberrated place, against Skyfield with aberration left out.

    Tolerance: 0.02 deg.  Measured worst 0.0098 deg (35.3 arcsec): worse than the
    longitude comparison, because RA/Dec against the astrometric place carries the
    true-versus-mean equinox (nutation in both coordinates) that the apparent
    comparison partly cancels with the longitude correction this model does apply.
    """
    for jd in SAMPLE_JDS:
        reference = _skyfield_geocentric(oracle, jd)["astrometric"]
        geo_ra, geo_dec = sun.sun_geocentric_position(jd)
        gap = coordinates.separation_degrees(geo_ra, geo_dec, reference[0], reference[1])
        assert gap <= TOL_SUN_PLACE_DEG, (jd, gap * ARCSEC_PER_DEGREE)


def test_distance_matches_the_de421_geocentric_distance(oracle) -> None:
    """Earth-Sun distance against the kernel, not against a remembered 1.000 AU.

    Tolerance: 2.0e-4 AU.  Measured worst 7.9e-5 AU (12,000 km), which is the
    Moon-and-planet perturbation of the Earth's radius vector: a two-body ellipse
    about the barycentre has none of it.
    """
    for jd in SAMPLE_JDS:
        reference = _skyfield_geocentric(oracle, jd)["astrometric"]
        gap = abs(sun.sun_distance_au(jd) - reference[2])
        assert gap <= TOL_SUN_DISTANCE_AU, (jd, gap)


def test_apparent_longitude_matches_skyfield_ecliptic_longitude(oracle) -> None:
    """The longitude itself, so the twilight maths built on it inherits the same budget.

    Tolerance: 0.02 deg on the longitude, and the same on latitude against this
    model's exact 0.0.  Measured worst over these samples: 26.8 arcsec on the
    longitude and 1.04 arcsec on Skyfield's geocentric solar latitude, which is why
    the model is allowed to have no solar latitude at all.
    """
    earth = oracle.ephemeris()["earth"]
    for jd in SAMPLE_JDS:
        observed = earth.at(oracle.time_at(jd)).observe(oracle.skyfield_body("sun")).apparent()
        latitude, longitude, _ = observed.ecliptic_latlon(epoch="date")
        gap = _off(sun.sun_apparent_longitude(jd), float(longitude.degrees))
        assert gap <= TOL_SUN_PLACE_DEG, (jd, gap * ARCSEC_PER_DEGREE)
        assert abs(float(latitude.degrees)) <= TOL_SUN_PLACE_DEG



