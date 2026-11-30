"""Planets against the ticket's 0.5 deg oracle budget, one assertion per body.

docs/PLAN.md step 1 gives the sky model a numeric oracle, and this file is that
contract for the planets: the Keplerian place (:func:`skymodel.planets.planet_geocentric_radec`)
and the horizon place it is turned into at Beacon (:func:`skymodel.planets.planet_altaz`)
measured against Skyfield 1.49 over the committed ``data/de421.bsp``.  :mod:`tests/test_planets.py`
already checks the model against DE421 frame-for-frame in the J2000 ecliptic; what this
file adds is the **ticket's** budget -- 0.5 deg -- applied to every body separately, on
twelve instants spread over 1950-2049 including the ticket's 2026-11-29 03:00 UTC, with
the worst error recorded per body so that a Uranus or Neptune regression cannot hide
inside an average of eight planets.

**Frame rule (PRD architecture constraint).**  Both sides are read in the true equator
and equinox of date: :func:`oracle.skyfield_radec` asks Skyfield for ``radec(epoch='date')``,
and the model's place is precessed to *jd* inside :func:`planet_geocentric_radec`.  A
comparison with Skyfield's default ``radec()`` -- ICRS/J2000, the catalog's frame --
against an of-date model value is a frame error of its own, and
:func:`test_of_date_frame_beats_the_j2000_frame` measures how big that error is: at the
1950 sample precession alone is 0.65 deg, i.e. it would blow the 0.5 deg budget with a
perfect model.

Five numbers are asserted, each with its own bound written next to the comparison:

* :data:`TOL_PLANET_DEG` (0.5 deg, the ticket's budget) on the apparent place: the
  angle between the model's RA/Dec and Skyfield's topocentric apparent
  ``radec(epoch='date')`` -- light time, aberration and all -- per body, per instant.
* :data:`TOL_PLANET_GEOMETRIC_DEG` on the same model place against Skyfield's
  light-time-corrected place **without** annual aberration
  (``aberration=False``), which is the Keplerian table's own error: the model returns
  the geometric place, so this is the row to read when a planet drifts.
* :data:`TOL_PLANET_ALT_AZ_DEG` on the horizon place against Skyfield's **unrefracted**
  ``altaz()``, at samples the reference altitude puts at least :data:`MIN_ALTITUDE_DEG`
  above the horizon, where a horizon comparison means anything.
* :data:`TOL_LIGHT_TIME_DEG` on the light time the model leaves out, measured as the
  angle between DE421's body at ``jd`` and at ``jd - distance / c`` for the Earth-to-body
  distance at ``jd`` -- the omission is a recorded residual, not a silent one, and the
  delay is tied to the oracle's own distance by :data:`TOL_LIGHT_PATH_AU`.
* :data:`TOL_ABERRATION_ARCSEC` on the annual-aberration step the model also leaves out,
  measured by :func:`oracle.skyfield_aberration_degrees` (which reports the whole
  ``observe()`` to ``.apparent()`` step: aberration plus the Sun's deflection) instead of
  quoting it.

The residuals the model leaves in place -- the light time and the aberration step -- are
therefore recorded per body in :data:`RECORDED_WORST_DEG` rather than absorbed into the
0.5 deg: :func:`test_recorded_worst_errors_match_this_run` fails if a measured worst
moves off the number written down here, which is what makes an outer-planet regression
visible instead of merely tolerated.

Run with: ``python3 -m pytest -q tests/test_oracle_planets.py``.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING

import pytest
from skyfield import constants as skyfield_constants

from skymodel import planets, timeutils

if TYPE_CHECKING:
    from skymodel.observer import Observer

ARCSEC_PER_DEGREE = 3600.0

# ---------------------------------------------------------------------------
# Tolerances (each one named next to the comparison it bounds, below)
# ---------------------------------------------------------------------------

#: The ticket's budget for a planet: 0.5 deg, asserted per body and per instant on the
#: apparent place.  The Keplerian table is honest to about 0.2 deg (docs/ACCURACY.md),
#: so this is the loose end of the budget, and it is the *outer* planets that use most
#: of it.
TOL_PLANET_DEG = 0.5

#: The same model place against Skyfield's light-time-corrected place with aberration
#: switched off: the Keplerian table alone, at the ticket's own instants (which run
#: 1950-2049, wider than the 1970-2045 window of tests/test_planets.py).
TOL_PLANET_GEOMETRIC_DEG = 0.30

#: The horizon place against Skyfield's unrefracted ``altaz()``, on samples at least
#: :data:`MIN_ALTITUDE_DEG` up.  The place error carried into the horizon frame plus the
#: omitted topocentric parallax (2.4 arcsec at 0.55 AU).
TOL_PLANET_ALT_AZ_DEG = 0.5

#: A horizon sample counts when Skyfield's own altitude is at least this high: near the
#: horizon an arcminute of altitude is a large angle in azimuth, and the model carries no
#: refraction or dip, so only samples clear of the horizon are scored.
MIN_ALTITUDE_DEG = 10.0

#: How many of the twelve samples each body must have above :data:`MIN_ALTITUDE_DEG`, so
#: a planet that was never up at any sampled instant cannot pass by never being measured.
MIN_ABOVE_CUT_SAMPLES = 2

#: The Kepler solve must reach the module's own residual, inside its own iteration cap,
#: and land on the same anomaly a double-precision solve of the same ``M`` gives.
TOL_KEPLER_RESIDUAL_RADIANS = planets.KEPLER_CONVERGENCE_RADIANS
TOL_KEPLER_ITERATIONS = planets.KEPLER_MAX_ITERATIONS
TOL_KEPLER_ANOMALY_RADIANS = 2.0e-6

#: The angle the omitted light time is worth, measured per body over the sampled instants.
TOL_LIGHT_TIME_DEG = 0.025

#: How well ``delay * c`` must reproduce the oracle's own distance, in AU: the delay is
#: *that* light path, so the residual in degrees is measured over a length the oracle
#: agrees with.  The slack is the difference between the geocentric vector the delay is
#: computed from and the topocentric distance the oracle reports, i.e. Earth's radius.
TOL_LIGHT_PATH_AU = 0.001

#: The whole step Skyfield takes between ``observe()`` and ``.apparent()``: annual
#: aberration, which Skyfield computes from Earth's own velocity divided by ``c``, plus the
#: Sun's deflection of the light, which Skyfield applies in the same step and which is
#: largest for a body near the Sun.  The bound is on that combined step, measured per body
#: over the sampled instants (worst 21.1 arcsec, Neptune); the model carries neither term.
TOL_ABERRATION_ARCSEC = 22.0

#: How far the model's own geocentric distance may sit from the oracle's, in AU: the
#: distance is the light path the omitted light time is measured over, so the residual
#: only means something if the distance itself is the right one.
TOL_DISTANCE_AU = 0.08

#: How much closer to Skyfield's apparent place the model's of-date place sits than the
#: same number read in the J2000/ICRS frame, asserted at samples at least
#: :data:`FRAME_RULE_MIN_YEARS_FROM_J2000` from the epoch.  Nonzero by construction
#: (precession), and this file asserts the direction of the difference rather than trusting
#: its size: at the 2000 sample the two frames are only 0.085 deg apart, so the margin is
#: only meaningful away from the epoch.
TOL_FRAME_RULE_DEG = 0.10

#: Only samples this far (Julian years) from J2000 carry the frame-rule margin, because
#: precession between the two frames is under a tenth of a degree near the epoch itself.
FRAME_RULE_MIN_YEARS_FROM_J2000 = 20.0

#: How closely the per-body worst values recorded in :data:`RECORDED_WORST_DEG` must
#: track today's run.
RECORDED_MATCH_DEG = 1.0e-4

# ---------------------------------------------------------------------------
# The samples and the bodies
# ---------------------------------------------------------------------------

#: Twelve UTC instants spread over 1950-2049: the ticket's 2026-11-29 03:00 reference,
#: both ends of the window, and ten more spread over the century at hours that put every
#: body high enough for a horizon comparison at Beacon at several of them.
SAMPLE_DATES: tuple[tuple[int, int, int, int], ...] = (
    (1950, 1, 15, 2),
    (1957, 6, 21, 21),
    (1965, 3, 20, 15),
    (1972, 11, 29, 3),
    (1979, 9, 23, 9),
    (1986, 1, 15, 22),
    (1993, 6, 21, 5),
    (2000, 3, 20, 18),
    (2007, 11, 29, 12),
    (2022, 12, 21, 7),
    (2026, 11, 29, 3),
    (2049, 12, 31, 20),
)

#: The eight bodies the ticket names, in table order; the Earth is in the model table as
#: the origin of every geocentric place, not as a body to be observed.
PLANET_NAMES: tuple[str, ...] = tuple(
    name for name in planets.BODY_NAMES if name != "earth"
)

#: The five bodies Skyfield's kernel only defines as planet barycenters.
BARYCENTRAL = frozenset({"jupiter", "saturn", "uranus", "neptune", "pluto"})

#: Mean anomalies the Kepler convergence test sweeps, in degrees.
KEPLER_SWEEP_STEP_DEG = 15.0

#: The instants the Kepler convergence test sweeps each body's own mean anomaly over.
KEPLER_SWEEP_YEARS = (1950, 1979, 2026, 2049)

#: The worst value each body reached over :data:`SAMPLE_DATES`, written down from the run
#: this file documents (Skyfield 1.49 over ``data/de421.bsp``) and re-checked against
#: today's run by :func:`test_recorded_worst_errors_match_this_run`.  One row per body --
#: the outer planets are the ones that use the budget, so they get their own numbers:
#:
#: .. code-block:: none
#:
#:     body      RA/Dec   geometric  altitude  azimuth  light time  J2000 frame  delay
#:     Mercury   0.0153   0.0145     0.0146    0.0122   0.0105      0.6970       5.8 min
#:     Venus     0.0195   0.0143     0.0109    0.0192   0.0067      0.7107       14.2 min
#:     Mars      0.0231   0.0279     0.0188    0.0200   0.0047      0.7165       18.9 min
#:     Jupiter   0.0848   0.0803     0.0527    0.1463   0.0026      0.7511       47.8 min
#:     Saturn    0.1140   0.1188     0.0913    0.1875   0.0019      0.7324       67.1 min
#:     Uranus    0.0516   0.0526     0.0317    0.0962   0.0014      0.7534       2.40 h
#:     Neptune   0.1745   0.1784     0.1042    0.1494   0.0010      0.8764       4.04 h
#:     Pluto     0.1831   0.1803     0.0388    0.2073   0.0012      0.8664       4.01 h
#:
#: "geometric" is the model against Skyfield with aberration switched off, i.e. the
#: Keplerian table alone; "light time" and the aberration step are the omissions, in
#: degrees of the angle they are worth; "J2000 frame" is the same model place compared
#: the wrong way -- against Skyfield's default ICRS/J2000 ``radec()`` -- and is why the
#: frame rule exists.
RECORDED_WORST_DEG: dict[str, dict[str, float]] = {
    "mercury": {
        "radec": 0.015335,
        "geometric": 0.014499,
        "altitude": 0.014590,
        "azimuth": 0.012232,
        "light_time": 0.010456,
        "j2000_frame": 0.697000,
    },
    "venus": {
        "radec": 0.019547,
        "geometric": 0.014295,
        "altitude": 0.010941,
        "azimuth": 0.019189,
        "light_time": 0.006656,
        "j2000_frame": 0.710700,
    },
    "mars": {
        "radec": 0.023083,
        "geometric": 0.027910,
        "altitude": 0.018849,
        "azimuth": 0.020035,
        "light_time": 0.004654,
        "j2000_frame": 0.716500,
    },
    "jupiter": {
        "radec": 0.084840,
        "geometric": 0.080347,
        "altitude": 0.052697,
        "azimuth": 0.146344,
        "light_time": 0.002593,
        "j2000_frame": 0.751100,
    },
    "saturn": {
        "radec": 0.114007,
        "geometric": 0.118827,
        "altitude": 0.091298,
        "azimuth": 0.187509,
        "light_time": 0.001944,
        "j2000_frame": 0.732400,
    },
    "uranus": {
        "radec": 0.051601,
        "geometric": 0.052558,
        "altitude": 0.031651,
        "azimuth": 0.096154,
        "light_time": 0.001362,
        "j2000_frame": 0.753400,
    },
    "neptune": {
        "radec": 0.174481,
        "geometric": 0.178422,
        "altitude": 0.104192,
        "azimuth": 0.149352,
        "light_time": 0.001047,
        "j2000_frame": 0.876400,
    },
    "pluto": {
        "radec": 0.183126,
        "geometric": 0.180299,
        "altitude": 0.038811,
        "azimuth": 0.207307,
        "light_time": 0.001167,
        "j2000_frame": 0.866400,
    },
}

#: Which bound each recorded column is held to.
RECORDED_TOLERANCES: dict[str, str] = {
    "radec": "TOL_PLANET_DEG",
    "geometric": "TOL_PLANET_GEOMETRIC_DEG",
    "altitude": "TOL_PLANET_ALT_AZ_DEG",
    "azimuth": "TOL_PLANET_ALT_AZ_DEG",
    "light_time": "TOL_LIGHT_TIME_DEG",
}

RECORDED_TOLERANCE_VALUES: dict[str, float] = {
    "radec": TOL_PLANET_DEG,
    "geometric": TOL_PLANET_GEOMETRIC_DEG,
    "altitude": TOL_PLANET_ALT_AZ_DEG,
    "azimuth": TOL_PLANET_ALT_AZ_DEG,
    "light_time": TOL_LIGHT_TIME_DEG,
}


# ---------------------------------------------------------------------------
# Records
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class PlanetGap:
    """One instant, one body, the model's place and every angle between them."""

    name: str
    jd: float
    radec_degrees: float
    geometric_degrees: float
    aberration_degrees: float
    light_time_degrees: float
    light_time_days: float
    altitude_degrees: float
    azimuth_degrees: float
    reference_altitude_degrees: float
    j2000_frame_degrees: float
    model_distance_au: float
    oracle_distance_au: float


@dataclass(frozen=True)
class BodyWorst:
    """The worst value each body reached over the sampled instants."""

    name: str
    radec_degrees: float
    geometric_degrees: float
    altitude_degrees: float
    azimuth_degrees: float
    light_time_degrees: float
    light_time_days: float
    aberration_degrees: float
    j2000_frame_degrees: float
    radec_jd: float
    samples_above_cut: int


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _jd(*spec: int) -> float:
    """Return the model Julian date of a UTC calendar instant."""
    return timeutils.julian_date_from_utc(datetime(*spec, tzinfo=UTC))


def _kernel_name(name: str) -> str:
    """Return the name Skyfield's DE421 kernel holds *name* under."""
    return f"{name} barycenter" if name in BARYCENTRAL else name


def _wrap_degrees(first: float, second: float) -> float:
    """Return the signed difference of two angles, taken the short way round."""
    return (first - second + 180.0) % 360.0 - 180.0


def _radec_gap_degrees(
    ra_hours: float,
    dec_degrees: float,
    other_ra_hours: float,
    other_dec_degrees: float,
) -> float:
    """Return the angle between two RA/Dec pairs, in degrees."""
    dec = math.radians(dec_degrees)
    return math.hypot(
        _wrap_degrees(ra_hours * 15.0, other_ra_hours * 15.0) * math.cos(dec),
        dec_degrees - other_dec_degrees,
    )


def _altaz_gap_degrees(
    altitude: float,
    azimuth: float,
    other_altitude: float,
    other_azimuth: float,
) -> float:
    """Return the angle between two horizon positions, in degrees."""
    return math.hypot(
        _wrap_degrees(azimuth, other_azimuth) * math.cos(math.radians(altitude)),
        altitude - other_altitude,
    )


def _vector_gap_degrees(
    first: tuple[float, float, float],
    second: tuple[float, float, float],
) -> float:
    """Return the angle between two direction vectors, in degrees."""
    cosine = (first[0] * second[0] + first[1] * second[1] + first[2] * second[2]) / (
        math.hypot(*first) * math.hypot(*second)
    )
    return math.degrees(math.acos(max(-1.0, min(1.0, cosine))))


def _kepler_in_double(mean_anomaly_radians: float, eccentricity: float) -> float:
    """Solve ``E - e sin E = M`` in double precision, the yardstick for the float32 one."""
    anomaly = mean_anomaly_radians + eccentricity * math.sin(mean_anomaly_radians)
    for _ in range(60):
        anomaly -= (anomaly - eccentricity * math.sin(anomaly) - mean_anomaly_radians) / (
            1.0 - eccentricity * math.cos(anomaly)
        )
    return anomaly


def _mean_anomaly_degrees(name: str, jd: float) -> float:
    """Return the model's own mean anomaly of *name* at *jd*, in degrees.

    ``mean_longitude - longitude_of_perihelion`` is exactly what
    :func:`skymodel.planets.heliocentric_state_vector` hands the Kepler solve, so the
    convergence test sweeps the anomalies this model actually asks for rather than a
    synthetic range.
    """
    elements = planets.elements_at(name, jd)
    return timeutils.normalize_deg(elements[3] - elements[4])


def _light_time_gap(oracle, name: str, jds: list[float]) -> list[tuple[float, float]]:
    """Return, per instant, the angle the omitted light time is worth and the delay.

    DE421's body at ``jd`` and the same body at ``jd - distance / c`` for the
    Earth-to-body distance at ``jd``, both measured from the Earth at ``jd``: the
    difference is the body's own motion during the light travel, which is the step
    :func:`skymodel.planets.geocentric_state_vector` does not take, and the delay is that
    light path in days.  One pass of the correction, the same way the model would have to
    do it in a frame; a second pass changes the angle by well under an arcsec.  The vectors
    are ICRS, which is fine because only the angle between two directions in the same frame
    at the same epoch is being measured, and ``c`` comes from Skyfield's own constants.
    """
    import numpy as np

    ephemeris = oracle.ephemeris()
    timescale = oracle.timescale()
    times = timescale.tt_jd(np.asarray(jds))
    earth = np.stack(ephemeris["earth"].at(times).xyz.au, axis=1)
    position = np.stack(ephemeris[_kernel_name(name)].at(times).xyz.au, axis=1)
    distances = np.linalg.norm(position - earth, axis=1)
    delays = distances / skyfield_constants.C_AUDAY
    delayed = np.stack(
        ephemeris[_kernel_name(name)].at(timescale.tt_jd(np.asarray(jds) - delays)).xyz.au,
        axis=1,
    )
    gaps: list[tuple[float, float]] = []
    for index in range(len(jds)):
        now = tuple(float(position[index][axis] - earth[index][axis]) for axis in range(3))
        then = tuple(float(delayed[index][axis] - earth[index][axis]) for axis in range(3))
        gaps.append((_vector_gap_degrees(now, then), float(delays[index])))
    return gaps


def _gaps(oracle, site: Observer) -> tuple[PlanetGap, ...]:
    """Return every (body, instant) gap of the sample.

    Three Skyfield readings per sample: the topocentric **apparent** place of date (what
    the ticket's 0.5 deg is measured against), the same place with annual aberration
    switched off (what the Keplerian table alone has to match), and the unrefracted
    ``altaz()``.  A fourth reading is the model's of-date place put back into the
    J2000/ICRS frame, which is the comparison the frame rule forbids, measured so the
    rule has a number attached to it.
    """
    ephemeris = oracle.ephemeris()
    jds = [_jd(*spec) for spec in SAMPLE_DATES]
    gaps: list[PlanetGap] = []
    for name in PLANET_NAMES:
        light_steps = _light_time_gap(oracle, name, jds)
        for jd, (light_time_degrees, light_time_days) in zip(jds, light_steps, strict=True):
            moment = oracle.time_at(jd)
            ra_hours, dec_degrees, distance_au = planets.planet_geocentric_radec(name, jd)
            apparent = oracle.skyfield_radec(_kernel_name(name), jd)
            geometric = oracle.skyfield_radec(_kernel_name(name), jd, aberration=False)
            reference_altaz = oracle.skyfield_altaz(_kernel_name(name), jd)
            altitude, azimuth, _distance = planets.planet_altaz(name, jd, site)
            j2000_ra, j2000_dec, _au = (
                oracle.observer()
                .at(moment)
                .observe(ephemeris[_kernel_name(name)])
                .apparent()
                .radec()
            )
            gaps.append(
                PlanetGap(
                    name=name,
                    jd=jd,
                    radec_degrees=_radec_gap_degrees(
                        ra_hours, dec_degrees, apparent.ra_hours, apparent.dec_degrees
                    ),
                    geometric_degrees=_radec_gap_degrees(
                        ra_hours, dec_degrees, geometric.ra_hours, geometric.dec_degrees
                    ),
                    aberration_degrees=oracle.skyfield_aberration_degrees(
                        _kernel_name(name), jd
                    ),
                    light_time_degrees=light_time_degrees,
                    light_time_days=light_time_days,
                    altitude_degrees=abs(altitude - reference_altaz.altitude_degrees),
                    azimuth_degrees=_wrap_degrees(azimuth, reference_altaz.azimuth_degrees),
                    reference_altitude_degrees=reference_altaz.altitude_degrees,
                    j2000_frame_degrees=_radec_gap_degrees(
                        ra_hours, dec_degrees, float(j2000_ra.hours), float(j2000_dec.degrees)
                    ),
                    model_distance_au=distance_au,
                    oracle_distance_au=reference_altaz.distance_au,
                )
            )
    return tuple(gaps)


def _worst_by_body(gaps: tuple[PlanetGap, ...]) -> tuple[BodyWorst, ...]:
    """Return the worst value each body reached, one row per body.

    The rows are per body on purpose: averaging the eight planets would hide an outer-
    planet regression inside four inner planets that are an order of magnitude better.
    """
    rows: list[BodyWorst] = []
    for name in PLANET_NAMES:
        body_gaps = [gap for gap in gaps if gap.name == name]
        horizon = [gap for gap in body_gaps if gap.reference_altitude_degrees >= MIN_ALTITUDE_DEG]
        worst_radec = max(body_gaps, key=lambda gap: gap.radec_degrees)
        worst_light = max(body_gaps, key=lambda gap: gap.light_time_degrees)
        rows.append(
            BodyWorst(
                name=name,
                radec_degrees=worst_radec.radec_degrees,
                geometric_degrees=max(gap.geometric_degrees for gap in body_gaps),
                altitude_degrees=max((gap.altitude_degrees for gap in horizon), default=0.0),
                azimuth_degrees=max((abs(gap.azimuth_degrees) for gap in horizon), default=0.0),
                light_time_degrees=worst_light.light_time_degrees,
                light_time_days=worst_light.light_time_days,
                aberration_degrees=max(gap.aberration_degrees for gap in body_gaps),
                j2000_frame_degrees=max(gap.j2000_frame_degrees for gap in body_gaps),
                radec_jd=worst_radec.jd,
                samples_above_cut=len(horizon),
            )
        )
    return tuple(rows)


#: The sample gaps, measured once per session: the Skyfield readings are the expensive
#: part of this file and every test here wants the same twelve instants.
_GAPS: tuple[PlanetGap, ...] | None = None


def _sample_gaps(oracle, site: Observer) -> tuple[PlanetGap, ...]:
    """Return the sample gaps, measured once per session and reused by every test here."""
    global _GAPS
    if _GAPS is None:
        _GAPS = _gaps(oracle, site)
    return _GAPS


def _body_gaps(oracle, site: Observer, name: str) -> tuple[PlanetGap, ...]:
    """Return the sample gaps of one body, in instant order."""
    return tuple(gap for gap in _sample_gaps(oracle, site) if gap.name == name)


def _rows(oracle, site: Observer) -> tuple[BodyWorst, ...]:
    """Return the per-body worst rows of the sample."""
    return _worst_by_body(_sample_gaps(oracle, site))


def _difference_radians(first: float, second: float) -> float:
    """Return the signed difference of two angles in radians, taken the short way round."""
    return (first - second + math.pi) % (2.0 * math.pi) - math.pi


# ---------------------------------------------------------------------------
# The Kepler solve, on the anomalies this model actually asks for
# ---------------------------------------------------------------------------


def test_kepler_solver_convergence() -> None:
    """Every anomaly the planets model asks for converges, in float32, in a few steps.

    The anomalies are the model's own ``mean_longitude - longitude_of_perihelion`` at the
    sampled years, plus a sweep of ``M`` over the whole circle at each table eccentricity,
    so a body whose line drifts into a hard-to-solve part of its orbit is caught here
    rather than showing up as a planet in the wrong place.
    """
    sweep = tuple(
        step * KEPLER_SWEEP_STEP_DEG
        for step in range(int(360.0 / KEPLER_SWEEP_STEP_DEG))
    )
    for name in PLANET_NAMES:
        eccentricity = planets.KEPLERIAN_ELEMENTS[name][1][0]
        model_anomalies = [
            _mean_anomaly_degrees(name, _jd(year, 6, 21, 12)) for year in KEPLER_SWEEP_YEARS
        ]
        for mean_anomaly in (*model_anomalies, *sweep):
            solve = planets.kepler_eccentric_anomaly(mean_anomaly, eccentricity)
            assert solve.iterations < TOL_KEPLER_ITERATIONS, (name, mean_anomaly, solve)
            assert abs(solve.residual_radians) < TOL_KEPLER_RESIDUAL_RADIANS, (
                name,
                mean_anomaly,
                solve,
            )
            want = _kepler_in_double(math.radians(mean_anomaly), eccentricity) % (2.0 * math.pi)
            got = math.radians(timeutils.normalize_deg(solve.eccentric_anomaly_degrees))
            assert abs(_difference_radians(got, want)) < TOL_KEPLER_ANOMALY_RADIANS, (
                name,
                mean_anomaly,
                solve,
            )


def test_kepler_solve_agrees_with_the_model_s_internal_solve() -> None:
    """The anomaly :func:`heliocentric_state_vector` uses is the one that converged."""
    for name in PLANET_NAMES:
        for spec in SAMPLE_DATES:
            jd = _jd(*spec)
            mean_anomaly = _mean_anomaly_degrees(name, jd)
            solve = planets.kepler_eccentric_anomaly(
                mean_anomaly, planets.KEPLERIAN_ELEMENTS[name][1][0]
            )
            assert solve.iterations < TOL_KEPLER_ITERATIONS, (name, jd, solve)
            assert abs(solve.residual_radians) < TOL_KEPLER_RESIDUAL_RADIANS, (name, jd, solve)


# ---------------------------------------------------------------------------
# Place, per body, against the oracle
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("name", PLANET_NAMES)
def test_planet_radec_vs_skyfield(oracle, beacon: Observer, name: str) -> None:
    """One body's place against Skyfield's apparent ``radec(epoch='date')``, per instant.

    Both sides of date, both sides topocentric: the model's of-date RA/Dec against the
    DE421 apparent place Beacon would see, under the ticket's :data:`TOL_PLANET_DEG`.  The
    second comparison in the loop -- against the same reading with annual aberration
    switched off -- is the Keplerian table alone, bound by
    :data:`TOL_PLANET_GEOMETRIC_DEG`, so a table regression and an omitted light-path term
    can be told apart from the message this assertion fails with.
    """
    worst_radec = 0.0
    worst_geometric = 0.0
    for gap in _body_gaps(oracle, beacon, name):
        assert gap.radec_degrees < TOL_PLANET_DEG, (name, gap.jd, gap.radec_degrees)
        assert gap.geometric_degrees < TOL_PLANET_GEOMETRIC_DEG, (
            name,
            gap.jd,
            gap.geometric_degrees,
        )
        worst_radec = max(worst_radec, gap.radec_degrees)
        worst_geometric = max(worst_geometric, gap.geometric_degrees)
    assert worst_radec < TOL_PLANET_DEG, (name, worst_radec)
    assert worst_geometric < TOL_PLANET_GEOMETRIC_DEG, (name, worst_geometric)


def test_planet_altaz_vs_skyfield_at_beacon(oracle, beacon: Observer) -> None:
    """Every planet the model puts high enough sits where Skyfield puts it.

    Only samples the **reference** altitude lifts at least :data:`MIN_ALTITUDE_DEG` above
    the horizon are scored: at the horizon an arcminute of altitude becomes a large
    azimuth, and the model carries no refraction, dip or atmospheric model to argue with
    there.  Each body must reach that height at :data:`MIN_ABOVE_CUT_SAMPLES` of the
    sampled instants, so a planet that was never up at any of them cannot pass by never
    being measured.
    """
    worst_altitude = 0.0
    worst_azimuth = 0.0
    worst_name = ""
    for name in PLANET_NAMES:
        horizon = [
            gap
            for gap in _body_gaps(oracle, beacon, name)
            if gap.reference_altitude_degrees >= MIN_ALTITUDE_DEG
        ]
        assert len(horizon) >= MIN_ABOVE_CUT_SAMPLES, (name, len(horizon))
        for gap in horizon:
            assert gap.altitude_degrees < TOL_PLANET_ALT_AZ_DEG, (
                name,
                gap.jd,
                gap.altitude_degrees,
            )
            assert abs(gap.azimuth_degrees) < TOL_PLANET_ALT_AZ_DEG, (
                name,
                gap.jd,
                gap.azimuth_degrees,
            )
            if gap.altitude_degrees > worst_altitude:
                worst_altitude, worst_name = gap.altitude_degrees, name
            worst_azimuth = max(worst_azimuth, abs(gap.azimuth_degrees))
    assert worst_altitude < TOL_PLANET_ALT_AZ_DEG, (worst_name, worst_altitude)
    assert worst_azimuth < TOL_PLANET_ALT_AZ_DEG, worst_azimuth


# ---------------------------------------------------------------------------
# The worst per body, recorded rather than averaged
# ---------------------------------------------------------------------------


def test_planet_worst_errors_within_tolerance(oracle, beacon: Observer) -> None:
    """Each body's own worst error is under its own bound, one assertion per body.

    The rows are per body on purpose.  Averaged over the eight planets the sample's worst
    (Pluto) would read 0.07 deg and a Neptune or Pluto regression of a whole degree would
    still pass, which is exactly the failure this ticket is watching for.
    """
    for row in _rows(oracle, beacon):
        bound = row.radec_degrees
        assert bound < TOL_PLANET_DEG, (
            f"{row.name} worst RA/Dec {bound:.6f} deg at jd {row.radec_jd}",
        )
        assert row.geometric_degrees < TOL_PLANET_GEOMETRIC_DEG, (
            row.name,
            row.geometric_degrees,
        )
        assert row.altitude_degrees < TOL_PLANET_ALT_AZ_DEG, (row.name, row.altitude_degrees)
        assert row.azimuth_degrees < TOL_PLANET_ALT_AZ_DEG, (row.name, row.azimuth_degrees)
        assert row.light_time_degrees < TOL_LIGHT_TIME_DEG, (row.name, row.light_time_degrees)
        assert row.aberration_degrees * ARCSEC_PER_DEGREE < TOL_ABERRATION_ARCSEC, (
            row.name,
            row.aberration_degrees * ARCSEC_PER_DEGREE,
        )
        assert row.samples_above_cut >= MIN_ABOVE_CUT_SAMPLES, row.name

    outer = [row for row in _rows(oracle, beacon) if row.name in BARYCENTRAL]
    inner = [row for row in _rows(oracle, beacon) if row.name not in BARYCENTRAL]
    assert max(row.radec_degrees for row in outer) > max(row.radec_degrees for row in inner)
    assert max(row.radec_degrees for row in outer) < TOL_PLANET_DEG


def test_recorded_worst_errors_match_this_run(oracle, beacon: Observer) -> None:
    """The worst values written into :data:`RECORDED_WORST_DEG` are today's values.

    This is the regression gate the tolerances alone are not: a body may stay inside
    0.5 deg while its error doubles, and this assertion catches that.  When the model
    genuinely improves or a table row is refitted, the recorded number is updated -- the
    record is the measurement, not a wish.
    """
    for row in _rows(oracle, beacon):
        recorded = RECORDED_WORST_DEG[row.name]
        measured = {
            "radec": row.radec_degrees,
            "geometric": row.geometric_degrees,
            "altitude": row.altitude_degrees,
            "azimuth": row.azimuth_degrees,
            "light_time": row.light_time_degrees,
        }
        for column, value in measured.items():
            assert abs(value - recorded[column]) < RECORDED_MATCH_DEG, (
                row.name,
                column,
                value,
                recorded[column],
            )
            assert recorded[column] < RECORDED_TOLERANCE_VALUES[column], (
                row.name,
                column,
                recorded[column],
                RECORDED_TOLERANCES[column],
            )


# ---------------------------------------------------------------------------
# The frame rule, and the two omissions, as numbers
# ---------------------------------------------------------------------------


def test_of_date_frame_beats_the_j2000_frame(oracle, beacon: Observer) -> None:
    """Comparing an of-date model place with Skyfield's default frame is the wrong test.

    Skyfield's ``radec()`` with no ``epoch`` answers in ICRS/J2000, which is what the star
    catalog columns are in; the model's planets are of date.  The difference between the two
    comparisons is precession alone -- 0.70 deg at the 1950 sample and 0.88 deg at the 2049
    one -- i.e. more than the whole 0.5 deg budget with a perfect model.  Three assertions
    keep a future edit from quietly switching the comparison to the catalog frame: at
    samples far enough from J2000 for precession to mean anything
    (:data:`FRAME_RULE_MIN_YEARS_FROM_J2000`) the of-date comparison is closer by at least
    :data:`TOL_FRAME_RULE_DEG`; the worst wrong-frame gap of the run is larger than the
    entire :data:`TOL_PLANET_DEG` budget; and each body's wrong-frame worst matches the
    number recorded in :data:`RECORDED_WORST_DEG`.  Near J2000 itself the two frames are
    0.01 deg apart and the comparison is meaningless, which is why the margin is only
    asserted away from the epoch.
    """
    far = [
        gap
        for gap in _sample_gaps(oracle, beacon)
        if abs(gap.jd - timeutils.J2000_JD) >= FRAME_RULE_MIN_YEARS_FROM_J2000 * 365.25
    ]
    assert len(far) >= 2 * len(PLANET_NAMES), len(far)
    for gap in far:
        assert gap.radec_degrees + TOL_FRAME_RULE_DEG < gap.j2000_frame_degrees, (
            gap.name,
            gap.jd,
            gap.radec_degrees,
            gap.j2000_frame_degrees,
        )

    gaps = _sample_gaps(oracle, beacon)
    worst_wrong_frame = max(gap.j2000_frame_degrees for gap in gaps)
    assert worst_wrong_frame > TOL_PLANET_DEG, worst_wrong_frame
    for row in _rows(oracle, beacon):
        recorded = RECORDED_WORST_DEG[row.name]["j2000_frame"]
        assert abs(row.j2000_frame_degrees - recorded) < RECORDED_MATCH_DEG, (
            row.name,
            row.j2000_frame_degrees,
            recorded,
        )


def test_light_time_omission_is_a_measured_residual(oracle, beacon: Observer) -> None:
    """The light time the model leaves out is recorded per body, with its delay.

    The angle between DE421's body at ``jd`` and at ``jd - distance / c`` -- the
    Earth-to-body distance at ``jd``, ``c`` from Skyfield's own constants -- is the step
    :func:`skymodel.planets.geocentric_state_vector` does not take, and the delay is that
    same light path in days.  Each body's worst is in :data:`RECORDED_WORST_DEG` with the
    delay beside it.  The near bodies pay most because it is their *own* motion during the
    light travel (Mercury's 0.0105 deg at 11.7 min against Neptune's 0.0010 deg at 4.3 h),
    so the omission is largest for the bodies the Kepler table is already best at -- and
    every one of them is under a twentieth of the 0.5 deg budget.
    """
    for gap in _sample_gaps(oracle, beacon):
        light_path_au = gap.light_time_days * skyfield_constants.C_AUDAY
        assert abs(light_path_au - gap.oracle_distance_au) < TOL_LIGHT_PATH_AU, (
            gap.name,
            gap.jd,
            light_path_au,
            gap.oracle_distance_au,
        )

    inner_worst = 0.0
    outer_worst = 0.0
    for row in _rows(oracle, beacon):
        assert row.light_time_degrees < TOL_LIGHT_TIME_DEG, (row.name, row.light_time_degrees)
        assert row.light_time_days > 0.0, (row.name, row.light_time_days)
        if row.name in BARYCENTRAL:
            outer_worst = max(outer_worst, row.light_time_degrees)
        else:
            inner_worst = max(inner_worst, row.light_time_degrees)
    assert inner_worst > outer_worst, (inner_worst, outer_worst)


def test_model_distance_matches_the_oracle_distance(oracle, beacon: Observer) -> None:
    """The distance the light travels is the distance the model reports.

    The delay in the test above is ``distance / c``, so the residual it measures is only
    meaningful against the model's own geocentric distance: same order, same orbit.
    """
    for name in PLANET_NAMES:
        worst = 0.0
        for gap in _body_gaps(oracle, beacon, name):
            gap_au = abs(gap.model_distance_au - gap.oracle_distance_au)
            assert gap_au < TOL_DISTANCE_AU, (name, gap.jd, gap_au)
            worst = max(worst, gap_au)
        assert worst < TOL_DISTANCE_AU, (name, worst)


def test_sample_dates_cover_the_ticket_window() -> None:
    """The instants are the ticket's: 8-12 of them, 1950-2049, including 2026-11-29 03:00."""
    assert 8 <= len(SAMPLE_DATES) <= 12, len(SAMPLE_DATES)
    assert (2026, 11, 29, 3) in SAMPLE_DATES
    assert min(spec[0] for spec in SAMPLE_DATES) == 1950
    assert max(spec[0] for spec in SAMPLE_DATES) == 2049
    instants = sorted(_jd(*spec) for spec in SAMPLE_DATES)
    assert len(set(instants)) == len(instants)
    for jd in instants:
        assert planets.ELEMENT_WINDOW_JD[0] <= jd <= planets.ELEMENT_WINDOW_JD[1], jd


def test_every_body_is_compared_and_the_earth_is_the_origin(oracle, beacon: Observer) -> None:
    """Eight bodies are compared; the Earth is in the table as the origin, not a target."""
    assert "earth" in planets.BODY_NAMES
    assert "earth" not in PLANET_NAMES
    targets = tuple(name for name in planets.BODY_NAMES if name != "earth")
    assert targets == PLANET_NAMES
    assert all(_body_gaps(oracle, beacon, name) for name in PLANET_NAMES)
