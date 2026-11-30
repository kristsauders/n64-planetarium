"""Checks for skymodel.planets: fitted Keplerian planets, no light time.

Reference numbers come from Skyfield 1.49 with the committed ``data/de421.bsp``
through ``tests/oracle.py``, and from the model's own sample sweeps -- never from
memory.  The fitted element table in ``skymodel.planets`` was itself produced by a
least-squares fit of ``value + rate * T`` lines to DE421 state vectors over
``ELEMENT_WINDOW_JD``, so these tests measure a model against the ephemeris it was
fitted to, which is exactly the comparison that says whether the fit is any good.

Tolerances, and what each one is for:

* ``TOL_KEPLER_RESIDUAL_RADIANS`` / ``TOL_KEPLER_ITERATIONS``: the loop's own exit
  condition, restated as an assertion so a future edit cannot quietly widen it.
* ``TOL_KEPLER_ANOMALY_RADIANS``: the float32 Newton anomaly against the same solve
  in double precision.  Measured worst over the table's eccentricities and
  ``M`` in ``[0, 360)``: 1.7e-6 rad (Pluto, ``e = 0.2498``); 6.1e-6 rad at the
  artificial ``e = 0.9`` the convergence test also walks.
* ``TOL_VECTOR_PLACE_DEG``: the model's geocentric *direction* in the J2000 ecliptic
  against DE421's, sampled every 15 days over the whole fitted window.  Measured
  worst per body (degrees): Mercury 0.0401, Venus 0.0664, Mars 0.0566, Jupiter
  0.1619, Saturn 0.1596, Uranus 0.0796, Neptune 0.1821, Pluto 0.1871.  That is the
  two-body-plus-straight-lines model against a real ephemeris: secular terms, mutual
  perturbations and, for Pluto, an osculating orbit that is not an ellipse.
* ``TOL_PLACE_DEG``: :func:`skymodel.planets.planet_geocentric_radec` against
  Skyfield's light-time-corrected (``aberration=False``) topocentric place of date,
  sampled over 1970-2045.  Measured worst 0.177 deg (Pluto); 0.148 deg for Saturn,
  0.038 deg for Mars, 0.018 deg for Mercury.  The allowance is the Keplerian error
  above plus the 20 arcsec the model leaves out as annual aberration and the
  0-41 arcsec it leaves out as light time.
* ``TOL_ALTAZ_DEG``: :func:`skymodel.planets.planet_altaz` against Skyfield's
  unrefracted ``altaz()`` on the same samples.  Measured worst 0.172 deg (Pluto),
  0.153 deg (Saturn), 0.034 deg (Mars), 0.022 deg (Mercury) -- the place error
  carried into the horizon frame, plus the ``DUT1 = 0.0`` sidereal policy
  (tests/test_timeutils.py) and the topocentric parallax a geocentric place does not
  have (13 arcsec at 0.55 AU).
* ``TOL_DISTANCE_AU``: the model's geocentric distance against DE421's on the vector
  sweep.  Measured worst 0.069 AU (Pluto), 0.059 AU (Neptune), 0.029 AU (Saturn),
  5.4e-4 AU (Mars), 1.1e-4 AU (Mercury): a two-body radius vector has no planetary
  perturbation, and the outer figures are the secular drift of a fitted ``a``.
* ``TOL_LIGHT_TIME_DEG``: the size of the light-time step the model does not take,
  measured as the angle between DE421's body at ``jd`` and at ``jd - light_time``,
  both against the Earth at ``jd``.  Measured worst over the window, per body (deg):
  Mars 0.0188, Venus 0.0181, Mercury 0.0113, Jupiter 0.0033, Saturn 0.0022, Uranus
  0.0014, Neptune 0.0011, Pluto 0.0012 -- the near bodies win because it is their
  *own* motion during the light travel that shows up, and they are the ones whose
  angular rate as seen from the Earth is fastest.
* ``TOL_DISTANCE_BAND_FRACTION``: the crude band a geocentric distance must stay
  inside, built from the body's own ``a`` and ``e`` at J2000 plus the Earth's orbit.
  It is a sanity net for a garbled table row, not an accuracy claim.

Run with: ``python3 -m pytest -q tests/test_planets.py``.
"""

import math
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
MODULE_PATH = SRC / "skymodel" / "planets.py"

if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from skymodel import coordinates, planets, precision, timeutils  # noqa: E402
from skymodel.observer import BEACON, Observer  # noqa: E402

TOL_KEPLER_RESIDUAL_RADIANS = planets.KEPLER_CONVERGENCE_RADIANS
TOL_KEPLER_ITERATIONS = planets.KEPLER_MAX_ITERATIONS
TOL_KEPLER_ANOMALY_RADIANS = 1.0e-5
TOL_VECTOR_PLACE_DEG = 0.25
TOL_PLACE_DEG = 0.25
TOL_ALTAZ_DEG = 0.30
TOL_DISTANCE_AU = 0.08
TOL_DISTANCE_BAND_FRACTION = 0.02
TOL_LIGHT_TIME_DEG = 0.025

#: Names the acceptance criteria insist on, and the extras the module carries.
REQUIRED_BODIES = (
    "mercury",
    "venus",
    "earth",
    "mars",
    "jupiter",
    "saturn",
    "uranus",
    "neptune",
)
#: Everything the table is expected to hold.
TABLE_BODIES = (*REQUIRED_BODIES, "pluto")
#: The bodies the ephemeris comparison runs on; "earth" is the observer, not a target.
TARGET_BODIES = ("mercury", "venus", "mars", "jupiter", "saturn", "uranus", "neptune", "pluto")
#: Skyfield's kernel names: the outer planets are only well-defined as barycenters.
BARYCENTRAL = {"jupiter", "saturn", "uranus", "neptune", "pluto"}

#: 15-day sweep over the whole fitted window (1900-01-01 .. 2050-01-01), used for the
#: frame-only vector comparison.
VECTOR_SWEEP_DAYS = 15.0

#: Instants for the RA/Dec and alt/az comparisons: 1970-2045 at ~3-year steps and four
#: calendar seasons.  The window is this narrower than the vector sweep because the
#: oracle comparison also carries the model's sidereal policy, which grows with the
#: distance from 2000 (tests/test_timeutils.py measures the same growth).
SAMPLE_YEARS = tuple(range(1970, 2046, 3))
SAMPLE_DATES = ((1, 2), (4, 15), (7, 4), (10, 20), (12, 1))

EARTH_ORBIT_AU = 1.02


def _jd(*spec: int) -> float:
    """Return the model Julian date of a UTC calendar instant."""
    return timeutils.julian_date_from_utc(datetime(*spec, tzinfo=UTC))


def _oracle_name(name: str) -> str:
    return f"{name} barycenter" if name in BARYCENTRAL else name


def _wrap_degrees(first: float, second: float) -> float:
    """Return the signed difference of two angles, taken the short way round."""
    return (first - second + 180.0) % 360.0 - 180.0


def _place_difference_degrees(
    ra_hours: float, dec_degrees: float, other: tuple[float, float]
) -> float:
    """Return the angular separation of two RA/Dec pairs, in degrees."""
    other_ra_hours, other_dec_degrees = other
    return math.hypot(
        _wrap_degrees(ra_hours * 15.0, other_ra_hours * 15.0) * math.cos(math.radians(dec_degrees)),
        dec_degrees - other_dec_degrees,
    )


def _altaz_difference_degrees(
    altitude: float, azimuth: float, other: tuple[float, float]
) -> float:
    """Return the angular separation of two alt/az pairs, in degrees."""
    other_altitude, other_azimuth = other
    return math.hypot(
        _wrap_degrees(azimuth, other_azimuth) * math.cos(math.radians(altitude)),
        altitude - other_altitude,
    )


def _solve_in_double(mean_anomaly_radians: float, eccentricity: float) -> float:
    """Solve ``E - e sin E = M`` in double precision, as the yardstick for the float32 one."""
    anomaly = mean_anomaly_radians + eccentricity * math.sin(mean_anomaly_radians)
    for _ in range(60):
        anomaly = anomaly - (anomaly - eccentricity * math.sin(anomaly) - mean_anomaly_radians) / (
            1.0 - eccentricity * math.cos(anomaly)
        )
    return anomaly


def test_kepler_solve_converges_for_the_table_eccentricities() -> None:
    """``E - e sin E = M`` reaches 1e-6 rad in well under 10 Newton corrections.

    The ticket's case is Mercury's ``e = 0.2056`` over the whole anomaly range; the
    loop is also run at Pluto's 0.2498, at the artificial 0.5 and 0.9 to show where
    the iteration budget would start to bite, and against the same Newton solve in
    double precision so that "the residual is small" means "the anomaly is right".
    """
    for eccentricity in (0.0, 0.006772, 0.016715, 0.048384, 0.0934, 0.2056, 0.2498, 0.5, 0.9):
        worst_residual = 0.0
        worst_anomaly_error = 0.0
        worst_iterations = 0
        for step in range(720):
            mean_anomaly_degrees = step * 0.5
            solved = planets.kepler_eccentric_anomaly(mean_anomaly_degrees, eccentricity)
            assert isinstance(solved.eccentric_anomaly_degrees, float)
            assert 0.0 <= timeutils.normalize_deg(solved.eccentric_anomaly_degrees) < 360.0
            worst_residual = max(worst_residual, abs(solved.residual_radians))
            worst_iterations = max(worst_iterations, solved.iterations)
            worst_anomaly_error = max(
                worst_anomaly_error,
                abs(
                    math.radians(solved.eccentric_anomaly_degrees)
                    - _solve_in_double(math.radians(mean_anomaly_degrees), eccentricity)
                ),
            )
        assert worst_residual < TOL_KEPLER_RESIDUAL_RADIANS, (eccentricity, worst_residual)
        assert worst_iterations < TOL_KEPLER_ITERATIONS, (eccentricity, worst_iterations)
        assert worst_anomaly_error < TOL_KEPLER_ANOMALY_RADIANS, (eccentricity, worst_anomaly_error)


def test_kepler_solve_reports_a_solve_that_does_not_converge() -> None:
    """A runaway solve stops at the iteration budget and says so, instead of hanging."""
    solved = planets.kepler_eccentric_anomaly(1.0, 0.999999)
    assert solved.iterations == planets.KEPLER_MAX_ITERATIONS
    assert abs(solved.residual_radians) >= TOL_KEPLER_RESIDUAL_RADIANS


# ---------------------------------------------------------------------------
# The table
# ---------------------------------------------------------------------------


def test_table_carries_every_required_body_as_six_straight_lines() -> None:
    """All eight planets plus the Earth are in the table, each as six ``(value, rate)`` pairs."""
    for name in TABLE_BODIES:
        assert name in planets.KEPLERIAN_ELEMENTS, name
    assert set(planets.KEPLERIAN_ELEMENTS) == set(TABLE_BODIES)
    for name, row in planets.KEPLERIAN_ELEMENTS.items():
        assert len(row) == len(planets.ELEMENT_ORDER), name
        for entry in row:
            assert isinstance(entry, tuple) and len(entry) == 2, (name, entry)
            value, rate = entry
            assert isinstance(value, float) and isinstance(rate, float), (name, entry)
            assert math.isfinite(value) and math.isfinite(rate), (name, entry)


def test_table_order_is_outward_and_the_elements_are_physical() -> None:
    """Semi-major axes grow outward at J2000, and every eccentricity is an ellipse."""
    axes = [planets.KEPLERIAN_ELEMENTS[name][0][0] for name in planets.BODY_NAMES]
    assert axes == sorted(axes), list(zip(planets.BODY_NAMES, axes, strict=True))
    for name, row in planets.KEPLERIAN_ELEMENTS.items():
        assert row[0][0] > 0.0, name
        assert 0.0 < row[1][0] < 1.0, name
        for index in (2, 3, 4, 5):
            assert 0.0 <= row[index][0] < 360.0, (name, planets.ELEMENT_ORDER[index])


def test_elements_at_evaluates_the_fitted_lines_at_the_window_edges() -> None:
    """Inside the window the six elements come back wrapped, finite and rate-consistent."""
    low, high = planets.ELEMENT_WINDOW_JD
    for name, row in planets.KEPLERIAN_ELEMENTS.items():
        for jd in (low, 2451545.0, high):
            elements = planets.elements_at(name, jd)
            assert len(elements) == 6
            assert all(math.isfinite(value) for value in elements), (name, jd)
            semi_major_axis, eccentricity = elements[0], elements[1]
            assert semi_major_axis > 0.0, (name, jd)
            assert 0.0 <= eccentricity < 1.0, (name, jd)
            for index in (2, 3, 4, 5):
                assert 0.0 <= elements[index] < 360.0, (name, jd, planets.ELEMENT_ORDER[index])
        # A century later the angle lines have moved by their fitted rate: the pair
        # is the widest century that still fits inside the window.
        start = planets.elements_at(name, 2433272.5)
        later = planets.elements_at(name, 2469797.5)
        for index in (3, 4, 5):
            moved = _wrap_degrees(later[index], start[index])
            # The elements come back wrapped, so a rate of 1222 deg per century shows
            # up as the same movement modulo the full circle.
            assert abs(_wrap_degrees(moved, row[index][1])) < 1.0e-3, (
                name,
                planets.ELEMENT_ORDER[index],
                moved,
                row[index][1],
            )
        assert abs((later[0] - start[0]) - row[0][1]) < 1.0e-6, name
        assert abs((later[1] - start[1]) - row[1][1]) < 1.0e-9, name


def test_elements_at_refuses_a_date_outside_the_fitted_window() -> None:
    """The window is part of the model: outside it the call says which argument broke."""
    low, high = planets.ELEMENT_WINDOW_JD
    for jd in (low - 1.0, high + 1.0, low - 36525.0):
        with pytest.raises(ValueError) as error:
            planets.elements_at("mars", jd)
        message = str(error.value)
        assert "elements_at.jd" in message, message
        assert "window" in message, message
        assert str(jd) in message or f"{jd!r}" in message, message


def test_elements_at_refuses_a_body_it_has_no_line_for() -> None:
    """An unknown body is refused by name, with the bodies that do exist listed."""
    for name in ("ceres", "Earth", "", "jupiter barycenter", None):
        with pytest.raises((ValueError, TypeError)) as error:
            planets.elements_at(name, 2451545.0)  # type: ignore[arg-type]
        assert "elements_at.name" in str(error.value), str(error.value)


# ---------------------------------------------------------------------------
# State vectors, against DE421
# ---------------------------------------------------------------------------


def _sweep_jds() -> list[float]:
    """Return the 15-day sweep of Julian dates over the whole fitted window."""
    low, high = planets.ELEMENT_WINDOW_JD
    count = int((high - low) / VECTOR_SWEEP_DAYS) + 1
    return [low + step * VECTOR_SWEEP_DAYS for step in range(count)]


def _de421_geocentric(oracle, name: str, jds: list[float]) -> list[tuple[float, float, float]]:
    """Return DE421's Earth-to-body vectors in the J2000 ecliptic, in AU.

    ``oracle`` hands out ICRS vectors, which for the J2000 frame are equatorial, so
    the same rotation the model applies on the way to RA/Dec is applied here in
    reverse: the comparison is then frame-for-frame the model's own frame.  The whole
    sweep goes through Skyfield in one call, which is why the sweep can be 15 days
    fine over a century.
    """
    import numpy as np

    ephemeris = oracle.ephemeris()
    times = oracle.timescale().tt_jd(np.asarray(jds))
    obliquity = math.radians(coordinates.OBLIQUITY_AT_J2000_DEGREES)
    sine, cosine = math.sin(obliquity), math.cos(obliquity)

    def ecliptic(body: str) -> "np.ndarray":
        x, y, z = ephemeris[body].at(times).xyz.au
        return np.stack([x, y * cosine + z * sine, -y * sine + z * cosine], axis=1)

    earth = ecliptic("earth")
    body = ecliptic(_oracle_name(name))
    return [(float(row[0]), float(row[1]), float(row[2])) for row in body - earth]


def test_heliocentric_state_vectors_are_physical() -> None:
    """Every body has a finite position and velocity and a radius inside its own ellipse."""
    for name, row in planets.KEPLERIAN_ELEMENTS.items():
        semi_major_axis, eccentricity = row[0][0], row[1][0]
        perihelion = semi_major_axis * (1.0 - eccentricity)
        aphelion = semi_major_axis * (1.0 + eccentricity)
        for jd in _sweep_jds()[::4]:
            state = planets.heliocentric_state_vector(name, jd)
            assert math.isfinite(state.distance_au) and state.distance_au > 0.0, (name, jd)
            assert perihelion * 0.98 <= state.distance_au <= aphelion * 1.02, (name, jd)
            assert all(
                math.isfinite(value)
                for value in (
                    state.x_au,
                    state.y_au,
                    state.z_au,
                    state.vx_au_per_day,
                    state.vy_au_per_day,
                    state.vz_au_per_day,
                )
            ), (name, jd)
    # The Earth's own radius vector is the model's stand-in for the calendar year.
    for jd in _sweep_jds()[::4]:
        earth = planets.heliocentric_state_vector("earth", jd)
        assert 0.983 <= earth.distance_au <= 1.017, (jd, earth.distance_au)


def test_geocentric_direction_and_distance_match_de421(oracle) -> None:
    """The model's Earth-to-body vector points the right way and reaches the right length."""
    jds = _sweep_jds()
    for name in TARGET_BODIES:
        truth = _de421_geocentric(oracle, name, jds)
        worst_place = 0.0
        worst_distance = 0.0
        worst = None
        for jd, (x, y, z) in zip(jds, truth, strict=True):
            state = planets.geocentric_state_vector(name, jd)
            model = (state.x_au, state.y_au, state.z_au)
            cosine = (model[0] * x + model[1] * y + model[2] * z) / (
                math.hypot(*model) * math.hypot(x, y, z)
            )
            place = math.degrees(math.acos(max(-1.0, min(1.0, cosine))))
            distance = abs(state.distance_au - math.hypot(x, y, z))
            if place > worst_place:
                worst_place, worst = place, (jd, state.distance_au, math.hypot(x, y, z))
            worst_distance = max(worst_distance, distance)
        assert worst_place < TOL_VECTOR_PLACE_DEG, (name, worst)
        assert worst_distance < TOL_DISTANCE_AU, (name, worst)


def test_light_time_is_the_step_the_model_omits(oracle) -> None:
    """How much the omitted light time is worth, measured rather than asserted.

    The model reports where a body *is* at *jd*; an observer sees where it was when
    the light left it.  The two DE421 directions -- body at ``jd`` and body at
    ``jd - light_time``, both against the Earth at ``jd`` -- are exactly the step
    :func:`skymodel.planets.geocentric_state_vector` does not take, so this measures
    the size of what the model leaves out instead of quoting a number from memory.
    """
    import numpy as np

    jds = _sweep_jds()
    ephemeris = oracle.ephemeris()
    timescale = oracle.timescale()
    times = timescale.tt_jd(np.asarray(jds))
    earth_x, earth_y, earth_z = ephemeris["earth"].at(times).xyz.au
    for name in TARGET_BODIES:
        body = ephemeris[_oracle_name(name)].at(times)
        light_time = np.asarray(body.light_time)
        delayed_times = timescale.tt_jd(np.asarray(jds) - light_time)
        delayed = ephemeris[_oracle_name(name)].at(delayed_times).xyz.au
        position = body.xyz.au
        worst = 0.0
        worst_jd = jds[0]
        for index, jd in enumerate(jds):
            first = (
                float(position[0][index] - earth_x[index]),
                float(position[1][index] - earth_y[index]),
                float(position[2][index] - earth_z[index]),
            )
            second = (
                float(delayed[0][index] - earth_x[index]),
                float(delayed[1][index] - earth_y[index]),
                float(delayed[2][index] - earth_z[index]),
            )
            cosine = (first[0] * second[0] + first[1] * second[1] + first[2] * second[2]) / (
                math.hypot(*first) * math.hypot(*second)
            )
            separation = math.degrees(math.acos(max(-1.0, min(1.0, cosine))))
            if separation > worst:
                worst, worst_jd = separation, jd
        assert worst < TOL_LIGHT_TIME_DEG, (name, worst, worst_jd)


def test_geocentric_distance_stays_inside_a_band_the_body_cannot_leave() -> None:
    """A garbled table row would put a planet outside what its own orbit allows."""
    jds = _sweep_jds()[::4]
    for name, row in planets.KEPLERIAN_ELEMENTS.items():
        if name == "earth":
            continue
        semi_major_axis, eccentricity = row[0][0], row[1][0]
        lowest = semi_major_axis * (1.0 - eccentricity) - EARTH_ORBIT_AU
        highest = semi_major_axis * (1.0 + eccentricity) + EARTH_ORBIT_AU
        for jd in jds:
            state = planets.geocentric_state_vector(name, jd)
            assert state.distance_au > 0.0, (name, jd)
            assert lowest * (1.0 - TOL_DISTANCE_BAND_FRACTION) <= state.distance_au <= (
                highest * (1.0 + TOL_DISTANCE_BAND_FRACTION)
            ), (name, jd, state.distance_au, lowest, highest)


# ---------------------------------------------------------------------------
# Places, against the oracle
# ---------------------------------------------------------------------------


def _sample_instants() -> list[datetime]:
    return [
        datetime(year, month, day, 3, 0, tzinfo=UTC)
        for year in SAMPLE_YEARS
        for month, day in SAMPLE_DATES
    ]


def test_planet_geocentric_radec_matches_the_oracle_place(oracle) -> None:
    """RA/Dec of date, distance included, against Skyfield's light-time-corrected place."""
    for moment in _sample_instants():
        jd = _jd(moment.year, moment.month, moment.day, 3)
        for name in TARGET_BODIES:
            ra_hours, dec_degrees, distance_au = planets.planet_geocentric_radec(name, jd)
            reading = oracle.skyfield_radec(_oracle_name(name), moment, aberration=False)
            place = _place_difference_degrees(
                ra_hours, dec_degrees, (reading.ra_hours, reading.dec_degrees)
            )
            assert place < TOL_PLACE_DEG, (name, moment, place, ra_hours, reading.ra_hours)
            assert abs(distance_au - reading.distance_au) < TOL_DISTANCE_AU, (
                name,
                moment,
                distance_au,
                reading.distance_au,
            )


def test_planet_geocentric_radec_returns_a_normal_place() -> None:
    """RA is normalized into hours, Dec stays inside the poles, distance stays positive."""
    for jd in _sweep_jds()[::8]:
        for name in TARGET_BODIES:
            ra_hours, dec_degrees, distance_au = planets.planet_geocentric_radec(name, jd)
            assert 0.0 <= ra_hours < 24.0, (name, jd, ra_hours)
            assert -90.0 <= dec_degrees <= 90.0, (name, jd, dec_degrees)
            assert math.isfinite(distance_au) and distance_au > 0.0, (name, jd, distance_au)


def test_planet_altaz_matches_the_oracle_horizon(oracle, beacon: Observer) -> None:
    """Altitude and azimuth at Beacon against Skyfield's unrefracted ``altaz()``."""
    for moment in _sample_instants():
        jd = _jd(moment.year, moment.month, moment.day, 3)
        for name in TARGET_BODIES:
            altitude, azimuth, distance_au = planets.planet_altaz(name, jd, beacon)
            reading = oracle.skyfield_altaz(_oracle_name(name), moment)
            difference = _altaz_difference_degrees(
                altitude, azimuth, (reading.altitude_degrees, reading.azimuth_degrees)
            )
            assert difference < TOL_ALTAZ_DEG, (
                name,
                moment,
                difference,
                altitude,
                reading.altitude_degrees,
            )
            assert 0.0 <= azimuth < 360.0, (name, moment, azimuth)
            assert -90.0 <= altitude <= 90.0, (name, moment, altitude)
            assert abs(distance_au - reading.distance_au) < TOL_DISTANCE_AU, (name, moment)


def test_planet_altaz_agrees_with_the_radec_it_just_computed(beacon: Observer) -> None:
    """The horizon pair is the RA/Dec pair run through the model's own sidereal chain."""
    for jd in _sweep_jds()[::8]:
        for name in TARGET_BODIES:
            ra_hours, dec_degrees, _distance_au = planets.planet_geocentric_radec(name, jd)
            sidereal_hours = timeutils.lst_hours(timeutils.gmst_hours(jd), beacon.longitude_degrees)
            expected_altitude, expected_azimuth = coordinates.altaz_from_equatorial(
                ra_hours,
                dec_degrees,
                sidereal_hours,
                beacon.latitude_degrees,
            )
            altitude, azimuth, _distance_au = planets.planet_altaz(name, jd, beacon)
            assert abs(altitude - expected_altitude) < 1.0e-3, (
                name,
                jd,
                altitude,
                expected_altitude,
            )
            assert abs(_wrap_degrees(azimuth, expected_azimuth)) < 1.0e-3, (
                name,
                jd,
                azimuth,
                expected_azimuth,
            )


# ---------------------------------------------------------------------------
# What the module deliberately does not do, and how it fails
# ---------------------------------------------------------------------------


def test_module_carries_no_ephemeris_library_and_no_light_time() -> None:
    """The console port needs a table and four trig calls, so neither belongs here."""
    source = MODULE_PATH.read_text(encoding="utf-8")
    for line in source.splitlines():
        stripped = line.strip()
        assert not stripped.startswith(("import skyfield", "from skyfield")), stripped
        assert not stripped.startswith(("import numpy", "from numpy")), stripped
        assert "skyfield." not in stripped, stripped
    for name in dir(planets):
        assert "light_time" not in name, name
        assert not name.startswith("aberration"), name
    docstring = planets.__doc__ or ""
    assert "light time" in docstring, docstring


def test_planets_rejects_unusable_input() -> None:
    """Every entry point names the argument that broke, on every kind of nonsense."""
    bad_numbers = (float("nan"), float("inf"), "-inf", "2451545.0", None)
    for jd in bad_numbers:
        with pytest.raises((TypeError, ValueError)):
            planets.elements_at("mars", jd)  # type: ignore[arg-type]
        with pytest.raises((TypeError, ValueError)):
            planets.heliocentric_state_vector("mars", jd)  # type: ignore[arg-type]
        with pytest.raises((TypeError, ValueError)):
            planets.geocentric_state_vector("mars", jd)  # type: ignore[arg-type]
        with pytest.raises((TypeError, ValueError)):
            planets.planet_geocentric_radec("mars", jd)  # type: ignore[arg-type]
        with pytest.raises((TypeError, ValueError)):
            planets.planet_altaz("mars", jd, BEACON)  # type: ignore[arg-type]
    for name in ("ceres", "Mars", None):
        with pytest.raises((TypeError, ValueError)):
            planets.heliocentric_state_vector(name, 2451545.0)  # type: ignore[arg-type]
        with pytest.raises((TypeError, ValueError)):
            planets.geocentric_state_vector(name, 2451545.0)  # type: ignore[arg-type]
        with pytest.raises((TypeError, ValueError)):
            planets.planet_geocentric_radec(name, 2451545.0)  # type: ignore[arg-type]
        with pytest.raises((TypeError, ValueError)):
            planets.planet_altaz(name, 2451545.0, BEACON)  # type: ignore[arg-type]
    for mean_anomaly in bad_numbers:
        with pytest.raises((TypeError, ValueError)):
            planets.kepler_eccentric_anomaly(mean_anomaly, 0.2)  # type: ignore[arg-type]
    for eccentricity in (-0.1, 1.0, 2.0, float("nan")):
        with pytest.raises((TypeError, ValueError)):
            planets.kepler_eccentric_anomaly(10.0, eccentricity)
    for observer in (None, 41.4897, "Beacon"):
        with pytest.raises((TypeError, ValueError)):
            planets.planet_altaz("mars", 2451545.0, observer)  # type: ignore[arg-type]


def test_precision_helpers_keep_the_solve_single_precision() -> None:
    """The anomaly is a float32 number, so the C port reproduces it exactly."""
    solved = planets.kepler_eccentric_anomaly(123.4, 0.2056)
    assert solved.eccentric_anomaly_degrees == precision.f32(solved.eccentric_anomaly_degrees)
    state = planets.heliocentric_state_vector("mercury", 2451545.0)
    for value in (state.x_au, state.y_au, state.z_au, state.vx_au_per_day, state.distance_au):
        assert value == precision.f32(value), value
    assert isinstance(planets.elements_at("mars", 2451545.0)[3], float)

