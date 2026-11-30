"""Checks for skymodel.coordinates: RA/Dec vectors, precession, horizon math, separations.

Every numeric expectation here comes from Skyfield over the committed
``data/de421.bsp`` (``tests/oracle.py``) or from an independent double-precision
formula written next to the assertion; the tolerance is stated beside each
comparison together with the worst value actually measured, so a loosening has to
be argued for in words.  What the module deliberately does *not* model -- nutation
(<= 9 arcsec), annual aberration (21 arcsec) and atmospheric refraction (~34 arcmin
at the horizon) -- is where most of the allowance against Skyfield's *apparent*
positions goes, and the precession tests therefore also compare against Skyfield's
precession matrix alone (:data:`TOL_PRECESS_ARCSEC`), which isolates what this
module is responsible for.

Run with: ``python3 -m pytest -q tests/test_coordinates.py``.
"""

from __future__ import annotations

import ast
import inspect
import math
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from skyfield.api import Star

from skymodel import coordinates, precision, timeutils

if TYPE_CHECKING:
    from skymodel.observer import Observer

ROOT = Path(__file__).resolve().parent.parent
MODULE_SOURCE = ROOT / "src" / "skymodel" / "coordinates.py"

ARCSEC_PER_DEGREE = 3600.0
J2000_JD = 2451545.0

#: Julian dates spanning the model's 1900-2050 window, including the epoch itself
#: and the 2026 instant the rest of the repo uses as "today".
SAMPLE_JDS = (2415020.5, 2433282.5, 2451545.0, 2457000.0, 2461373.625, 2465000.0, 2469900.0)

#: ICRS positions sampled over the sky: a near-pole position (where ``asin`` and
#: RA arithmetic are worst), one exactly at the equinox, and spread in declination.
SAMPLE_RADDEC = (
    (18.0, 20.0),
    (6.45, -30.0),
    (0.0, 0.0),
    (23.9, 88.0),
    (2.3, -12.4),
    (11.06, 58.0),
    (17.9, -25.0),
)

#: Latitude samples: Beacon, the equator and both poles (poles make the site trig
#: degenerate, so they are checked rather than assumed to work).
SAMPLE_LATITUDES = (-90.0, -45.0, 0.0, 41.4897, 90.0)

# ---------------------------------------------------------------------------
# Tolerances, each with what was actually measured
# ---------------------------------------------------------------------------

#: :func:`skymodel.coordinates.precession_matrix` at ``T = 0``: off-diagonals are
#: exactly 0.0, diagonal elements are float32 ``cos(0)`` = 1.0 minus the float32
#: rounding of the tiny sine-squared terms.  Measured worst deviation 6.0e-8.
TOL_IDENTITY_ELEMENT = 1.0e-6

#: The matrix itself against Skyfield's ``compute_precession`` (IAU 2006, double
#: precision) over SAMPLE_JDS.  Measured worst element difference 1.14e-7, i.e.
#: the float32 rounding of matrix entries of size 1.
TOL_PRECESSION_MATRIX_ELEMENT = 5.0e-7

#: :func:`skymodel.coordinates.precess` against the same Skyfield matrix applied
#: in double precision to this module's own unit vector: isolates precession, so
#: it can be tight.  Measured worst 0.226 arcsec.
TOL_PRECESS_ARCSEC = 1.0

#: :func:`skymodel.coordinates.precess` against Skyfield's *apparent* of-date
#: position, which is what a comparison with the ephemeris bodies looks like.  The
#: allowance is not this module's error but what it does not model: annual
#: aberration (21 arcsec), nutation (9 arcsec) and deflection by the Sun.
#: Measured worst 34.8 arcsec.
TOL_PRECESS_APPARENT_ARCSEC = 60.0

#: :func:`skymodel.coordinates.altaz_from_equatorial` against Skyfield's
#: ``altaz()``, fed with Skyfield's own of-date RA/Dec and Skyfield's own local
#: sidereal time, so only the horizon rotation is under test.  Measured worst
#: 1.2e-5 degrees (0.04 arcsec).
TOL_ALTAZ_DEG = 1.0e-4

#: The whole chain the app runs: this module's ``precess`` plus
#: :func:`skymodel.timeutils.lst_hours` against Skyfield's ``altaz()``.  The
#: allowance is the ignored aberration and nutation plus the ``DUT1 = 0.0`` sidereal
#: policy (see tests/test_oracle_stars.py), not the horizon rotation.  Measured
#: worst 0.0067 degrees in altitude, 0.0159 degrees in azimuth.
TOL_ALTAZ_CHAIN_DEG = 0.05

#: Round trip :func:`skymodel.coordinates.equatorial_from_altaz` of
#: :func:`skymodel.coordinates.altaz_from_equatorial`, measured as angular
#: separation.  Measured worst 2.7e-5 degrees across SAMPLE_LATITUDES.
TOL_ROUNDTRIP_DEG = 1.0e-4

#: :func:`skymodel.coordinates.separation_degrees` against
#: ``observed1.separation_from(observed2)`` on Skyfield's own positions.  Measured
#: worst 0.074 arcsec; 1 arcsec leaves room for float32 across the range.
TOL_SEPARATION_ARCSEC = 1.0

#: Elements of :func:`skymodel.coordinates.unit_vector`: float32, so the length is
#: 1 to within a few 1e-8.  Measured worst deviation 6.0e-8.
TOL_UNIT_VECTOR_ELEMENT = 1.0e-6

#: Mean obliquity against the formula ``23.439291 - 0.0130042 T`` evaluated
#: independently in doubles.  Measured exactly equal (double arithmetic).
TOL_OBLIQUITY_DEG = 1.0e-9

#: The physical check on the obliquity used for the ecliptic rotation: the Sun's
#: ecliptic latitude implied by it.  The Sun sits on the ecliptic, so a wrong
#: obliquity would show up here as a latitude of order the error.  Measured worst
#: 0.0034 degrees (the Sun's true latitude against the *mean* ecliptic).
TOL_SUN_ECLIPTIC_LATITUDE_DEG = 0.01

#: Sun: equatorial -> ecliptic -> :func:`skymodel.coordinates.radec_from_vector`
#: round trip.  Measured worst 1.4e-5 degrees.
TOL_SUN_ROUNDTRIP_DEG = 1.0e-3


def _angle_difference_degrees(first: float, second: float) -> float:
    """Return the unsigned difference between two angles in degrees, wrapped."""
    difference = abs(first - second) % 360.0
    return min(difference, 360.0 - difference)


def _great_circle_degrees(ra1_hours: float, dec1: float, ra2_hours: float, dec2: float) -> float:
    """Return the separation in degrees from an independent double-precision formula."""
    def vector(ra_hours: float, dec_degrees: float) -> tuple[float, float, float]:
        dec_radians = math.radians(dec_degrees)
        ra_radians = math.radians(ra_hours * 15.0)
        return (
            math.cos(dec_radians) * math.cos(ra_radians),
            math.cos(dec_radians) * math.sin(ra_radians),
            math.sin(dec_radians),
        )

    first = vector(ra1_hours, dec1)
    second = vector(ra2_hours, dec2)
    dot = max(-1.0, min(1.0, sum(a * b for a, b in zip(first, second, strict=True))))
    return math.degrees(math.acos(dot))


# ---------------------------------------------------------------------------
# Unit vectors
# ---------------------------------------------------------------------------


def test_unit_vector_points_at_the_frame_axes() -> None:
    """RA 0h Dec 0 is x, RA 6h Dec 0 is y, Dec +90 is z, within float32."""
    axes = (
        ((0.0, 0.0), (1.0, 0.0, 0.0)),
        ((6.0, 0.0), (0.0, 1.0, 0.0)),
        ((12.0, 0.0), (-1.0, 0.0, 0.0)),
        ((18.0, 0.0), (0.0, -1.0, 0.0)),
        ((0.0, 90.0), (0.0, 0.0, 1.0)),
        ((0.0, -90.0), (0.0, 0.0, -1.0)),
    )
    for (ra_hours, dec_degrees), expected in axes:
        got = coordinates.unit_vector(ra_hours, dec_degrees)
        for value, want in zip(got, expected, strict=True):
            # Tolerance: 1e-6 on an element of a unit vector; float32 of an exact
            # axis measures 0.0 or 6.1e-8 rather than the exact 0/1.
            assert abs(value - want) < TOL_UNIT_VECTOR_ELEMENT, (ra_hours, dec_degrees, got)


def test_unit_vector_is_normalised_and_wraps_right_ascension() -> None:
    """RA outside [0, 24) is the same direction, and |v| = 1 within float32."""
    reference = coordinates.unit_vector(6.45, -30.0)
    for ra_hours in (6.45 + 24.0, 6.45 - 24.0, 6.45 + 72.0, -17.55):
        assert coordinates.unit_vector(ra_hours, -30.0) == reference
    for ra_hours, dec_degrees in SAMPLE_RADDEC:
        x, y, z = coordinates.unit_vector(ra_hours, dec_degrees)
        length = math.sqrt(x * x + y * y + z * z)
        # Tolerance: 1e-6 on the length of a float32 unit vector (measured 6e-8).
        assert abs(length - 1.0) < TOL_UNIT_VECTOR_ELEMENT


def test_unit_vector_results_are_single_precision() -> None:
    """Every element is exactly a float32 value, as the console would hold it."""
    for ra_hours, dec_degrees in SAMPLE_RADDEC:
        for value in coordinates.unit_vector(ra_hours, dec_degrees):
            assert precision.is_f32(value), (ra_hours, dec_degrees, value)


def test_unit_vector_rejects_bad_input() -> None:
    with pytest.raises(ValueError, match=r"dec_degrees.*outside \[-90, 90\]"):
        coordinates.unit_vector(6.0, 91.0)
    with pytest.raises(ValueError, match=r"must be finite"):
        coordinates.unit_vector(math.nan, 0.0)
    with pytest.raises(TypeError, match=r"must be a number"):
        coordinates.unit_vector("6.0", 0.0)


# ---------------------------------------------------------------------------
# Precession
# ---------------------------------------------------------------------------


def test_precession_matrix_is_the_identity_at_the_epoch() -> None:
    """At T = 0 the of-date frame *is* the ICRS frame for this model."""
    rows = coordinates.precession_matrix(0.0)
    assert len(rows) == 3
    for row_index, row in enumerate(rows):
        assert len(row) == 3
        for column_index, value in enumerate(row):
            want = 1.0 if row_index == column_index else 0.0
            # Tolerance: 1e-6 per element (measured 0.0 off-diagonal, 6.0e-8 on the
            # diagonal, which is the float32 representation of cos 0 = 1.0).
            assert abs(value - want) < TOL_IDENTITY_ELEMENT, (row_index, column_index, value)
            assert precision.is_f32(value)


@pytest.mark.parametrize("jd", SAMPLE_JDS)
def test_precession_matrix_matches_skyfield_precession(oracle, jd: float) -> None:
    """P agrees with Skyfield's IAU 2006 precession matrix, element by element."""
    skyfield_matrix = oracle.time_at(jd).P
    for row_index in range(3):
        for column_index in range(3):
            want = float(skyfield_matrix[row_index][column_index])
            rows = coordinates.precession_matrix(timeutils.julian_centuries(jd))
            got = rows[row_index][column_index]
            # Tolerance: 5e-7 per element, measured worst 1.14e-7 over the window.
            assert abs(got - want) < TOL_PRECESSION_MATRIX_ELEMENT, (jd, row_index, column_index)


def test_precess_matches_skyfield_precession_alone(oracle) -> None:
    """With only Skyfield's P applied, the RA/Dec agree to under an arcsecond."""
    worst = 0.0
    for ra_hours, dec_degrees in SAMPLE_RADDEC:
        for jd in SAMPLE_JDS:
            matrix = oracle.time_at(jd).P
            x, y, z = coordinates.unit_vector(ra_hours, dec_degrees)
            rotated = [
                float(matrix[0][0] * x + matrix[0][1] * y + matrix[0][2] * z),
                float(matrix[1][0] * x + matrix[1][1] * y + matrix[1][2] * z),
                float(matrix[2][0] * x + matrix[2][1] * y + matrix[2][2] * z),
            ]
            want_ra = (math.degrees(math.atan2(rotated[1], rotated[0])) % 360.0) / 15.0
            want_dec = math.degrees(math.atan2(rotated[2], math.hypot(rotated[0], rotated[1])))
            got_ra, got_dec = coordinates.precess(ra_hours, dec_degrees, jd)
            worst = max(
                worst,
                _angle_difference_degrees(got_ra * 15.0, want_ra * 15.0) * ARCSEC_PER_DEGREE,
                abs(got_dec - want_dec) * ARCSEC_PER_DEGREE,
            )
    # Tolerance: 1 arcsec, measured worst 0.226 arcsec.
    assert worst < TOL_PRECESS_ARCSEC, worst


@pytest.mark.parametrize("jd", SAMPLE_JDS)
def test_precess_matches_skyfield_of_date_positions(oracle, jd: float) -> None:
    """Precessed catalog positions land on Skyfield's of-date positions."""
    for ra_hours, dec_degrees in SAMPLE_RADDEC:
        body = Star(ra_hours=ra_hours, dec_degrees=dec_degrees)
        want = oracle.skyfield_radec(body, jd)
        got_ra, got_dec = coordinates.precess(ra_hours, dec_degrees, jd)
        gap_arcsec = coordinates.separation_degrees(
            got_ra, got_dec, want.ra_hours, want.dec_degrees
        ) * ARCSEC_PER_DEGREE
        # Tolerance: 60 arcsec, measured worst 34.8 arcsec; the gap is annual
        # aberration (21 arcsec) plus nutation (9 arcsec), which this model does
        # not carry -- see the module docstring.
        assert gap_arcsec < TOL_PRECESS_APPARENT_ARCSEC, (jd, ra_hours, gap_arcsec)


def test_precess_at_the_epoch_leaves_the_position_alone() -> None:
    """precess(ra, dec, J2000) is the input, because P(0) is the identity."""
    for ra_hours, dec_degrees in SAMPLE_RADDEC:
        got_ra, got_dec = coordinates.precess(ra_hours, dec_degrees, J2000_JD)
        # Tolerance: 1 arcsec (measured 0.0 in RA, 6e-8 deg in Dec).
        assert _angle_difference_degrees(got_ra * 15.0, ra_hours * 15.0) * ARCSEC_PER_DEGREE < 1.0
        assert abs(got_dec - dec_degrees) * ARCSEC_PER_DEGREE < 1.0


def test_precess_result_is_normalised_and_single_precision() -> None:
    """RA comes back in [0, 24) hours, Dec in [-90, 90], both as float32."""
    for ra_hours, dec_degrees in SAMPLE_RADDEC:
        for jd in (2415020.5, 2469900.0):
            ra, dec = coordinates.precess(ra_hours - 30.0, dec_degrees, jd)
            assert 0.0 <= ra < 24.0, ra
            assert -90.0 <= dec <= 90.0, dec
            assert precision.is_f32(ra) and precision.is_f32(dec)


def test_precess_rejects_bad_input() -> None:
    with pytest.raises(ValueError, match=r"dec_degrees.*outside \[-90, 90\]"):
        coordinates.precess(6.0, -95.0, 2461373.625)
    with pytest.raises(ValueError, match=r"jd must be finite"):
        coordinates.precess(6.0, 20.0, math.inf)


# ---------------------------------------------------------------------------
# The horizon: alt/az and its exact inverse
# ---------------------------------------------------------------------------


def _model_lst_hours(jd: float, longitude_degrees: float) -> float:
    """Local sidereal time as the model computes it: GMST plus east-positive longitude."""
    return timeutils.lst_hours(timeutils.gmst_hours(jd), longitude_degrees)


@pytest.mark.parametrize("jd", SAMPLE_JDS)
def test_altaz_matches_skyfield_altaz(oracle, jd: float, beacon: Observer) -> None:
    """Fed Skyfield's own of-date RA/Dec and sidereal time, the rotation is Skyfield's."""
    for ra_hours, dec_degrees in SAMPLE_RADDEC:
        body = Star(ra_hours=ra_hours, dec_degrees=dec_degrees)
        want = oracle.skyfield_altaz(body, jd)
        reading = oracle.skyfield_radec(body, jd)
        lst_hours = oracle.skyfield_lst_hours(jd)
        altitude, azimuth = coordinates.altaz_from_equatorial(
            reading.ra_hours, reading.dec_degrees, lst_hours, beacon.latitude_degrees
        )
        # Tolerance: 1e-4 degrees = 0.36 arcsec; measured worst 1.2e-5 degrees.
        assert abs(altitude - want.altitude_degrees) < TOL_ALTAZ_DEG, (jd, ra_hours, altitude, want)
        assert _angle_difference_degrees(azimuth, want.azimuth_degrees) < TOL_ALTAZ_DEG, (
            jd,
            ra_hours,
            azimuth,
            want,
        )


def test_altaz_full_chain_matches_skyfield_altaz(oracle, beacon: Observer) -> None:
    """precess -> this module's sidereal time -> alt/az against Skyfield's altaz()."""
    jd = 2461373.625
    lst_hours = _model_lst_hours(jd, beacon.longitude_degrees)
    worst_altitude = worst_azimuth = 0.0
    for ra_hours, dec_degrees in SAMPLE_RADDEC:
        body = Star(ra_hours=ra_hours, dec_degrees=dec_degrees)
        want = oracle.skyfield_altaz(body, jd)
        of_date_ra, of_date_dec = coordinates.precess(ra_hours, dec_degrees, jd)
        altitude, azimuth = coordinates.altaz_from_equatorial(
            of_date_ra, of_date_dec, lst_hours, beacon.latitude_degrees
        )
        worst_altitude = max(worst_altitude, abs(altitude - want.altitude_degrees))
        worst_azimuth = max(worst_azimuth, _angle_difference_degrees(azimuth, want.azimuth_degrees))
    # Tolerance: 0.05 degrees; measured worst 0.0067 degrees in altitude and
    # 0.0159 degrees in azimuth.  The gap is the unmodelled aberration and nutation
    # in the of-date position, plus the DUT1 = 0.0 sidereal policy -- the horizon
    # rotation itself is held to 1e-4 degrees by the test above.
    assert worst_altitude < TOL_ALTAZ_CHAIN_DEG, worst_altitude
    assert worst_azimuth < TOL_ALTAZ_CHAIN_DEG, worst_azimuth


def test_altaz_cardinal_geometry(beacon: Observer) -> None:
    """Zenith, the meridian and the rising/setting points on the celestial equator."""
    lst_hours = 5.5
    latitude = beacon.latitude_degrees

    zenith_altitude, _zenith_azimuth = coordinates.altaz_from_equatorial(
        lst_hours, latitude, lst_hours, latitude
    )
    # Tolerance: 1e-4 degrees; measured 90.0 exactly.
    assert abs(zenith_altitude - 90.0) < TOL_ALTAZ_DEG, zenith_altitude

    south_altitude, south_azimuth = coordinates.altaz_from_equatorial(
        lst_hours, latitude - 20.0, lst_hours, latitude
    )
    east_altitude, east_azimuth = coordinates.altaz_from_equatorial(
        lst_hours + 6.0, 0.0, lst_hours, 0.0
    )
    west_altitude, west_azimuth = coordinates.altaz_from_equatorial(
        lst_hours - 6.0, 0.0, lst_hours, 0.0
    )
    north_altitude, north_azimuth = coordinates.altaz_from_equatorial(
        lst_hours, latitude + 20.0, lst_hours, latitude
    )

    # Tolerance: 1e-4 degrees on each of these; measured 7e-6 degrees or better.
    assert abs(south_altitude - 70.0) < TOL_ALTAZ_DEG, south_altitude
    assert _angle_difference_degrees(south_azimuth, 180.0) < TOL_ALTAZ_DEG, south_azimuth
    assert abs(east_altitude) < TOL_ALTAZ_DEG, east_altitude
    assert _angle_difference_degrees(east_azimuth, 90.0) < TOL_ALTAZ_DEG, east_azimuth
    assert abs(west_altitude) < TOL_ALTAZ_DEG, west_altitude
    assert _angle_difference_degrees(west_azimuth, 270.0) < TOL_ALTAZ_DEG, west_azimuth
    assert abs(north_altitude - 70.0) < TOL_ALTAZ_DEG, north_altitude
    assert _angle_difference_degrees(north_azimuth, 0.0) < TOL_ALTAZ_DEG, north_azimuth


def test_altaz_azimuth_runs_north_through_east(beacon: Observer) -> None:
    """Azimuth 0 is north and 90 is east, the convention the renderer's yaw must match."""
    lst_hours = 5.5
    latitude = beacon.latitude_degrees
    # A body that transits due south at altitude 70 (Dec = latitude - 20) is the
    # clean case: on the meridian its azimuth is 180, three hours before transit it
    # is in the south-east, three hours after it is in the south-west.  A body whose
    # RA is *past* the sidereal time has not reached the meridian yet, so it is on
    # the east side -- getting this backwards is the mistake that mirrors a sky.
    dec_degrees = latitude - 20.0
    before_transit = coordinates.altaz_from_equatorial(
        lst_hours + 3.0, dec_degrees, lst_hours, latitude
    )
    on_transit = coordinates.altaz_from_equatorial(lst_hours, dec_degrees, lst_hours, latitude)
    after_transit = coordinates.altaz_from_equatorial(
        lst_hours - 3.0, dec_degrees, lst_hours, latitude
    )
    azimuths = [before_transit[1], on_transit[1], after_transit[1]]
    assert all(0.0 <= azimuth < 360.0 for azimuth in azimuths), azimuths
    # Tolerance: 1e-4 degrees on the meridian value; measured 180.0 to 7e-6 degrees.
    assert _angle_difference_degrees(on_transit[1], 180.0) < TOL_ALTAZ_DEG, on_transit
    assert 90.0 < before_transit[1] < 180.0, before_transit
    assert 180.0 < after_transit[1] < 270.0, after_transit
    # Altitude rises to transit and falls after it, which is the other half of the
    # same handedness check.
    assert before_transit[0] < on_transit[0], (before_transit, on_transit)
    assert after_transit[0] < on_transit[0], (after_transit, on_transit)


@pytest.mark.parametrize("latitude", SAMPLE_LATITUDES)
def test_altaz_and_equatorial_from_altaz_round_trip(latitude: float) -> None:
    """The inverse recovers the position it started from, at every latitude."""
    jd = 2461373.625
    lst_hours = _model_lst_hours(jd, -73.9713)
    worst = 0.0
    for ra_hours, dec_degrees in SAMPLE_RADDEC:
        altitude, azimuth = coordinates.altaz_from_equatorial(
            ra_hours, dec_degrees, lst_hours, latitude
        )
        assert -90.0 <= altitude <= 90.0, altitude
        assert 0.0 <= azimuth < 360.0, azimuth
        assert precision.is_f32(altitude) and precision.is_f32(azimuth)
        back_ra, back_dec = coordinates.equatorial_from_altaz(
            altitude, azimuth, lst_hours, latitude
        )
        assert 0.0 <= back_ra < 24.0, back_ra
        assert -90.0 <= back_dec <= 90.0, back_dec
        worst = max(worst, coordinates.separation_degrees(ra_hours, dec_degrees, back_ra, back_dec))
    # Tolerance: 1e-4 degrees; measured worst 2.7e-5 degrees over these latitudes.
    assert worst < TOL_ROUNDTRIP_DEG, worst


def test_equatorial_from_altaz_returns_the_ra_on_the_meridian(beacon: Observer) -> None:
    """A due-south point at altitude 45 is (RA = LST, Dec = latitude - 45)."""
    lst_hours = 5.5
    latitude = beacon.latitude_degrees
    ra_hours, dec_degrees = coordinates.equatorial_from_altaz(45.0, 180.0, lst_hours, latitude)
    # Tolerance: 1 arcsec in RA and 1e-4 degrees in Dec; measured 2e-7 hours (0.007
    # arcsec) and 4e-7 degrees.  Sidereal time *is* the RA on the meridian.
    ra_gap_arcsec = _angle_difference_degrees(ra_hours * 15.0, lst_hours * 15.0) * ARCSEC_PER_DEGREE
    assert ra_gap_arcsec < 1.0, ra_hours
    assert abs(dec_degrees - (latitude - 45.0)) < TOL_ROUNDTRIP_DEG, dec_degrees


def test_altaz_at_the_poles() -> None:
    """At a pole the altitude of a body is its declination measured from that pole."""
    jd = 2461373.625
    for ra_hours, dec_degrees in SAMPLE_RADDEC:
        for latitude in (90.0, -90.0):
            altitude, azimuth = coordinates.altaz_from_equatorial(
                ra_hours, dec_degrees, _model_lst_hours(jd, 0.0), latitude
            )
            # Tolerance: 1e-4 degrees; measured 1e-6 degrees.  The north pole sees
            # dec = altitude directly, the south pole sees its negative.
            want = dec_degrees if latitude > 0.0 else -dec_degrees
            assert abs(altitude - want) < TOL_ALTAZ_DEG, (latitude, ra_hours, dec_degrees, altitude)
            assert 0.0 <= azimuth < 360.0, azimuth


def test_altaz_and_inverse_reject_bad_input(beacon: Observer) -> None:
    with pytest.raises(ValueError, match=r"latitude_degrees.*outside \[-90, 90\]"):
        coordinates.altaz_from_equatorial(6.0, 20.0, 5.5, 91.0)
    with pytest.raises(ValueError, match=r"dec_degrees.*outside \[-90, 90\]"):
        coordinates.altaz_from_equatorial(6.0, 95.0, 5.5, beacon.latitude_degrees)
    with pytest.raises(TypeError, match=r"lst_hours must be a number"):
        coordinates.altaz_from_equatorial(6.0, 20.0, None, beacon.latitude_degrees)
    with pytest.raises(ValueError, match=r"altitude_degrees.*outside \[-90, 90\]"):
        coordinates.equatorial_from_altaz(-91.0, 180.0, 5.5, 41.4897)
    with pytest.raises(ValueError, match=r"latitude_degrees must be finite"):
        coordinates.equatorial_from_altaz(45.0, 180.0, 5.5, math.nan)


# ---------------------------------------------------------------------------
# Separation
# ---------------------------------------------------------------------------


def test_separation_of_identical_points_is_zero() -> None:
    """The same position twice gives exactly 0.0 degrees, not a float32 dust value."""
    for ra_hours, dec_degrees in SAMPLE_RADDEC:
        assert coordinates.separation_degrees(
            ra_hours, dec_degrees, ra_hours, dec_degrees
        ) == 0.0
    # The poles too: two positions at Dec +90 with unrelated RA are the same point.
    # They are not *exactly* zero the way an identical (RA, Dec) pair is, because
    # cos(90 deg) in float32 is 6.1e-8 rather than 0 and the two poles' vectors
    # differ by that much; 1e-4 degrees (0.36 arcsec) is the honest bound.
    assert coordinates.separation_degrees(0.0, 90.0, 12.0, 90.0) < 1.0e-4
    assert coordinates.separation_degrees(3.0, -90.0, 21.0, -90.0) < 1.0e-4


def test_separation_is_symmetric_and_wrap_free() -> None:
    """Swapping the two positions gives the identical float, and RA wraps correctly."""
    for ra1, dec1 in SAMPLE_RADDEC:
        for ra2, dec2 in SAMPLE_RADDEC:
            forward = coordinates.separation_degrees(ra1, dec1, ra2, dec2)
            backward = coordinates.separation_degrees(ra2, dec2, ra1, dec1)
            assert forward == backward, (ra1, dec1, ra2, dec2)
    # A pair straddling RA 0h: 23.99999 h and 0.00001 h are 0.12 arcmin apart in
    # RA, not 24h apart.
    straddle = coordinates.separation_degrees(23.99999, 45.0, 0.00001, 45.0)
    exact = _great_circle_degrees(23.99999, 45.0, 0.00001, 45.0)
    # Tolerance: 1 arcsec; measured 0.0005 arcsec.
    assert abs(straddle - exact) * ARCSEC_PER_DEGREE < TOL_SEPARATION_ARCSEC, (straddle, exact)


def test_separation_of_known_geometry() -> None:
    """Angles that follow from the geometry of the sphere, without an oracle."""
    cases = (
        # Pole to the equator, and to mid-declination: the colatitude is the angle.
        ((0.0, 90.0, 6.0, 0.0), 90.0),
        ((0.0, 90.0, 6.0, 45.0), 45.0),
        # Six hours of RA apart on the equator is a quarter of a great circle.
        ((0.0, 0.0, 6.0, 0.0), 90.0),
        ((0.0, 0.0, 12.0, 0.0), 180.0),
        # Antipodes.
        ((18.0, 20.0, 6.0, -20.0), 180.0),
        # One degree of declination is one degree of arc.
        ((6.0, 10.0, 6.0, 11.0), 1.0),
    )
    for (ra1, dec1, ra2, dec2), want in cases:
        got = coordinates.separation_degrees(ra1, dec1, ra2, dec2)
        gap_arcsec = abs(got - want) * ARCSEC_PER_DEGREE
        # Tolerance: 1 arcsec.  The antipode case is what an acos(dot) or a haversine
        # implementation gets wrong by up to 100 arcsec in float32; measured 0.0 here.
        assert gap_arcsec < TOL_SEPARATION_ARCSEC, (ra1, dec1, ra2, dec2, got)


def test_separation_is_accurate_at_the_small_and_large_ends() -> None:
    """Arcsecond-scale and near-180-degree separations both keep their accuracy."""
    cases = (
        (18.0, 20.0, 18.0, 20.001),  # 3.6 arcsec
        (18.0, 20.0, 18.0001, 20.0),  # 5.1 arcsec near dec 20
        (18.0, 20.0, 17.99999999, 20.0),  # 0.5 milliarcsec: the acos trap
        (6.0, 89.999, 18.0, 89.999),  # 7.2 arcsec at 90 degrees declination
        (18.0, 20.0, 6.0, -19.9999),  # 180 deg minus 0.36 arcsec
        (0.0, 0.0, 12.0, 0.0001),  # 180 deg minus 0.36 arcsec across RA 0/12h
    )
    worst = 0.0
    for ra1, dec1, ra2, dec2 in cases:
        got = coordinates.separation_degrees(ra1, dec1, ra2, dec2)
        exact = _great_circle_degrees(ra1, dec1, ra2, dec2)
        worst = max(worst, abs(got - exact) * ARCSEC_PER_DEGREE)
        assert 0.0 <= got <= 180.0, got
    # Tolerance: 1 arcsec against the double-precision great-circle formula;
    # measured worst 0.025 arcsec over these cases.
    assert worst < TOL_SEPARATION_ARCSEC, worst


def test_separation_matches_skyfield_separations(oracle) -> None:
    """The same two Skyfield positions, measured by Skyfield and by this module."""
    jd = 2461373.625
    time = oracle.time_at(jd)
    positions = [
        oracle.observer().at(time).observe(Star(ra_hours=ra, dec_degrees=dec)).apparent()
        for ra, dec in SAMPLE_RADDEC
    ]
    worst = 0.0
    for index, first in enumerate(positions):
        for second_index, second in enumerate(positions):
            if second_index <= index:
                continue
            want = oracle.angular_separation_degrees(first, second)
            first_star = Star(ra_hours=SAMPLE_RADDEC[index][0], dec_degrees=SAMPLE_RADDEC[index][1])
            second_star = Star(
                ra_hours=SAMPLE_RADDEC[second_index][0],
                dec_degrees=SAMPLE_RADDEC[second_index][1],
            )
            first_radec = oracle.skyfield_radec(first_star, jd)
            second_radec = oracle.skyfield_radec(second_star, jd)
            got = coordinates.separation_degrees(
                first_radec.ra_hours,
                first_radec.dec_degrees,
                second_radec.ra_hours,
                second_radec.dec_degrees,
            )
            worst = max(worst, abs(got - want) * ARCSEC_PER_DEGREE)
    # Tolerance: 1 arcsec; measured worst 0.074 arcsec over the 21 pairs.
    assert worst < TOL_SEPARATION_ARCSEC, worst


def test_separation_rejects_bad_input() -> None:
    with pytest.raises(ValueError, match=r"dec2_degrees.*outside \[-90, 90\]"):
        coordinates.separation_degrees(6.0, 20.0, 6.5, -90.5)
    with pytest.raises(TypeError, match=r"ra1_hours must be a number"):
        coordinates.separation_degrees([], 20.0, 6.5, 20.0)


# ---------------------------------------------------------------------------
# The ecliptic -> equatorial path
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("jd", SAMPLE_JDS)
def test_mean_obliquity_degrees_follows_the_formula(jd: float) -> None:
    """23.439291 - 0.0130042 T degrees, evaluated independently in doubles."""
    centuries = (jd - J2000_JD) / 36525.0
    want = 23.439291 - 0.0130042 * centuries
    got = coordinates.mean_obliquity_degrees(jd)
    # Tolerance: 1e-9 degrees; measured identical to the double expression.
    assert abs(got - want) < TOL_OBLIQUITY_DEG, (jd, got, want)


def test_mean_obliquity_degrees_decreases_over_the_model_window() -> None:
    """The obliquity falls by 0.013 degrees per century across 1900-2050."""
    values = [coordinates.mean_obliquity_degrees(jd) for jd in sorted(SAMPLE_JDS)]
    assert values == sorted(values, reverse=True), values
    span = values[0] - values[-1]
    # Tolerance: 1e-9 degrees on a span of 0.0194 degrees (1.5 centuries at
    # 0.0130042 degrees/century), i.e. the linear rate itself.
    assert abs(span - 0.0130042 * (SAMPLE_JDS[-1] - SAMPLE_JDS[0]) / 36525.0) < TOL_OBLIQUITY_DEG


def test_radec_from_vector_recovers_the_equinox_direction() -> None:
    """The ecliptic's x axis is the equinox, so (1, 0, 0) is RA 0h Dec 0 unchanged."""
    for jd in SAMPLE_JDS:
        ra_hours, dec_degrees = coordinates.radec_from_vector(1.0, 0.0, 0.0, jd)
        # Tolerance: 1 arcsec; measured exactly 0.0 hours and 0.0 degrees, because
        # the two frames share the equinox axis.
        equinox_gap_arcsec = _angle_difference_degrees(ra_hours * 15.0, 0.0) * ARCSEC_PER_DEGREE
        assert equinox_gap_arcsec < 1.0, (jd, ra_hours)
        assert abs(dec_degrees) * ARCSEC_PER_DEGREE < 1.0, (jd, dec_degrees)


@pytest.mark.parametrize("jd", SAMPLE_JDS)
def test_radec_from_vector_rotates_the_ecliptic_axes(jd: float) -> None:
    """The ecliptic pole and the ecliptic longitude-90 point land where eps says."""
    obliquity = coordinates.mean_obliquity_degrees(jd)

    pole_ra, pole_dec = coordinates.radec_from_vector(0.0, 0.0, 1.0, jd)
    # Tolerance: 1 arcsec; measured 18.0 hours and 90 - eps degrees exactly.
    pole_gap_arcsec = _angle_difference_degrees(pole_ra * 15.0, 270.0) * ARCSEC_PER_DEGREE
    assert pole_gap_arcsec < 1.0, (jd, pole_ra)
    assert abs(pole_dec - (90.0 - obliquity)) * ARCSEC_PER_DEGREE < 1.0, (jd, pole_dec)

    longitude_ra, longitude_dec = coordinates.radec_from_vector(0.0, 1.0, 0.0, jd)
    # Tolerance: 1 arcsec; measured 6.0 hours and +eps degrees.
    longitude_gap_arcsec = _angle_difference_degrees(longitude_ra * 15.0, 90.0) * ARCSEC_PER_DEGREE
    assert longitude_gap_arcsec < 1.0, (jd, longitude_ra)
    assert abs(longitude_dec - obliquity) * ARCSEC_PER_DEGREE < 1.0, (jd, longitude_dec)


def test_radec_from_vector_returns_the_sun_back_to_itself(oracle) -> None:
    """Skyfield's Sun, pushed through ecliptic components and back, is the Sun."""
    worst_latitude = worst_round_trip = 0.0
    for jd in SAMPLE_JDS:
        sun = oracle.skyfield_radec("sun", jd)
        obliquity_radians = math.radians(coordinates.mean_obliquity_degrees(jd))
        x, y, z = coordinates.unit_vector(sun.ra_hours, sun.dec_degrees)
        # The inverse of the module's rotation, done here in doubles so the test is
        # not the module checking its own arithmetic.
        ecliptic_y = y * math.cos(obliquity_radians) + z * math.sin(obliquity_radians)
        ecliptic_z = -y * math.sin(obliquity_radians) + z * math.cos(obliquity_radians)

        back_ra, back_dec = coordinates.radec_from_vector(x, ecliptic_y, ecliptic_z, jd)
        worst_round_trip = max(
            worst_round_trip,
            coordinates.separation_degrees(back_ra, back_dec, sun.ra_hours, sun.dec_degrees),
        )
        horizontal = math.hypot(x, ecliptic_y)
        latitude = math.degrees(math.atan2(ecliptic_z, horizontal))
        worst_latitude = max(worst_latitude, abs(latitude))

    # Tolerance on the round trip: 1e-3 degrees; measured worst 1.4e-5 degrees.
    assert worst_round_trip < TOL_SUN_ROUNDTRIP_DEG, worst_round_trip
    # Tolerance on the implied ecliptic latitude: 0.01 degrees; measured worst
    # 0.0034 degrees.  The Sun sits on the ecliptic, so this is a check of the
    # obliquity itself against the ephemeris rather than of the rotation only.
    assert worst_latitude < TOL_SUN_ECLIPTIC_LATITUDE_DEG, worst_latitude


def test_radec_from_vector_rejects_bad_input() -> None:
    with pytest.raises(ValueError, match=r"z must be finite"):
        coordinates.radec_from_vector(0.0, 0.0, math.nan, 2461373.625)
    with pytest.raises(TypeError, match=r"jd must be a number"):
        coordinates.radec_from_vector(1.0, 0.0, 0.0, "2461373.625")


# ---------------------------------------------------------------------------
# Shape of the module
# ---------------------------------------------------------------------------


def test_public_api_is_the_functions_the_model_is_built_on() -> None:
    """The names and argument lists the body and renderer beads call against."""
    expected = {
        "unit_vector": ["ra_hours", "dec_degrees"],
        "precession_matrix": ["t_centuries"],
        "precess": ["ra_hours", "dec_degrees", "jd"],
        "altaz_from_equatorial": ["ra_hours", "dec_degrees", "lst_hours", "latitude_degrees"],
        "equatorial_from_altaz": [
            "altitude_degrees",
            "azimuth_degrees",
            "lst_hours",
            "latitude_degrees",
        ],
        "separation_degrees": ["ra1_hours", "dec1_degrees", "ra2_hours", "dec2_degrees"],
        "mean_obliquity_degrees": ["jd"],
        "radec_from_vector": ["x", "y", "z", "jd"],
    }
    for name, arguments in expected.items():
        function = getattr(coordinates, name)
        signature = inspect.signature(function)
        assert list(signature.parameters) == arguments, (name, signature)
        assert callable(function)


def test_module_imports_no_skyfield_and_carries_no_site_data() -> None:
    """The console-facing model stays free of Skyfield and of Beacon's coordinates."""
    source = MODULE_SOURCE.read_text(encoding="utf-8")
    flat: list[str] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            flat.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            flat.extend(f"{module}:{alias.name}" for alias in node.names)
    # Parsed from the AST rather than by scanning lines, because the docstrings
    # quote Skyfield as the source of the coefficients they transcribe -- which is
    # what they should say -- and a line scan cannot tell a quote from an import.
    assert not [entry for entry in flat if "skyfield" in entry], flat
    assert sorted(flat) == sorted(
        [
            "math",
            "collections.abc:Sequence",
            "typing:TYPE_CHECKING",
            "__future__:annotations",
            "skymodel:precision",
            "skymodel:timeutils",
        ]
    ), flat
    for hard_coded in ("41.4897", "-73.9713", "BEACON", "elevation_m"):
        assert hard_coded not in source, hard_coded


def test_module_uses_single_precision_trig_not_double() -> None:
    """No double-precision trig sneaks into the path the C port has to match."""
    source = MODULE_SOURCE.read_text(encoding="utf-8")
    code = "\n".join(
        line for line in source.splitlines() if not line.strip().startswith(("#", '"', "'"))
    )
    for banned in ("math.sin(", "math.cos(", "math.tan(", "math.asin(", "math.acos(", "math.atan("):
        assert banned not in code, banned
    assert "math.atan2(" not in code, "the console path uses precision.atan2f"
    for required in ("precision.sinf(", "precision.cosf(", "precision.atan2f(", "precision.f32("):
        assert required in code, required





