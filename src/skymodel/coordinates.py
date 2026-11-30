"""Coordinate frames for the sky model: unit vectors, precession, horizon math.

The model works with three frames and one shared vector spine between them::

    ICRS/J2000 RA,Dec  --unit_vector-->  ICRS unit vector
            |                                 |
            |                     precession_matrix(T) · v
            v                                 v
        (catalog frame)               equatorial-of-date unit vector
                                          |            |
                              radec_from_vector   site axes (n, e, u)
                              (ecliptic -> eq)         |
                                                       v
                                              altitude, azimuth

Everything the render code needs is a unit vector or an (alt, az) pair, and the
only frame changes the console pays for are the two rotations here: precession
(a 3x3 matrix, so ~9 multiplies per body per frame) and the horizon rotation
(which the console folds into the site's ``sin_lat``/``cos_lat`` and the local
sidereal time).

Conventions, all of them shared with Skyfield (see ``tests/oracle.py``):

* **Right ascension in hours, declination in degrees.**  RA is normalised into
  ``[0, 24)`` hours and declination stays in ``[-90, 90]``.
* **Azimuth measured north through east.**  0° is north, 90° east, 180° south:
  the convention Skyfield's ``altaz()`` uses, and the one the renderer's camera
  yaw must match.  It is *not* the astronomical convention that measures from
  the south.
* **Precession is IAU 2006** (Capitaine et al. 2003), applied to the ICRS
  vector, so ``precess()`` returns the true-equator-and-equinox-of-date
  position that Skyfield's ``radec(epoch='date')`` reports.  Comparing against
  Skyfield's default ``radec()`` -- ICRS, the catalog frame -- would compare
  the model against a frame it does not use.
* **Nutation and refraction are ignored** (docs/PLAN.md gives the model no
  atmosphere and no nutation table).  The whole nutation series moves a body by
  at most ~9 arcsec, and atmospheric refraction lifts a body at the horizon by
  ~34 arcmin, so a body this model puts on the horizon is really ~0.57° higher
  than it says.  Both gaps are recorded for docs/ACCURACY.md.

Angular and positional arithmetic goes through :mod:`skymodel.precision`
(single precision, like the console's ``sinf``/``cosf``/``atan2f``/``sqrtf``);
the Julian date and the Julian centuries ``T`` stay doubles, as
:mod:`skymodel.timeutils` requires.  No site data lives here: latitude is a
parameter, taken from :attr:`skymodel.observer.Observer.latitude_degrees`, and
sidereal time comes from :func:`skymodel.timeutils.lst_hours`.

There is no ``asin`` in :mod:`skymodel.precision` (and the console's ``asinf``
is the awkward one), so every inverse sine here is written as
``atan2(opposite, adjacent)`` and every ``acos`` as ``atan2(sqrt(1-h), sqrt(h))``
with ``h`` clamped: both are well behaved at the poles and at zero separation,
where the naive ``asin(1 - eps)``/``acos(1 + eps)`` either loses half its
significant digits or returns NaN.
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING

from skymodel import precision, timeutils

if TYPE_CHECKING:
    from collections.abc import Sequence

__all__ = [
    "OBLIQUITY_AT_J2000_DEGREES",
    "OBLIQUITY_RATE_DEGREES_PER_CENTURY",
    "altaz_from_equatorial",
    "equatorial_from_altaz",
    "mean_obliquity_degrees",
    "precess",
    "precession_matrix",
    "radec_from_vector",
    "separation_degrees",
    "unit_vector",
]

DEGREES_PER_ROTATION = 360.0
DEGREES_PER_HOUR = 15.0
ARCSEC_PER_DEGREE = 3600.0
#: One arcsecond expressed in radians: pi / (180 * 3600), derived here rather
#: than quoted, so the precession angles are converted with the same constant
#: the C port will define.
ARCSEC_TO_RADIANS = math.pi / (180.0 * ARCSEC_PER_DEGREE)

#: Mean obliquity of the ecliptic at J2000.0, in degrees: 23°26'21.448".
#: This is the obliquity the truncated Meeus sun and moon series expect, and it
#: is what :func:`radec_from_vector` rotates through.
OBLIQUITY_AT_J2000_DEGREES = 23.439291

#: Its rate, degrees per Julian century (Meeus ch. 25: -0.0130042"/... in
#: degrees, i.e. -46.8150 arcsec per century).
OBLIQUITY_RATE_DEGREES_PER_CENTURY = -0.0130042

# IAU 2006 general precession, the four-angle (Capitaine et al. 2003, eqs. 4,
# 37, 39) factorisation of the same precession the pA/wA half-angle series
# build: psi_A (accumulated precession in right ascension), omega_A (accumulated
# motion of the equinox about the mean equator, whose constant term is the
# J2000 obliquity eps0 = 84381.406") and chi_A.  The coefficients are transcribed
# from the installed Skyfield 1.49 ``skyfield/precessionlib.py``, which is also
# the oracle every precession test in tests/test_coordinates.py compares against;
# they are not recalled from memory, per AGENTS.md.
_PRECESSION_EPS0_ARCSEC = 84381.406
_PRECESSION_PSI_A = (5038.481507, -1.0790069, -0.00114045, 0.000132851, -0.0000000951)
_PRECESSION_OMEGA_A = (-0.025754, 0.0512623, -0.00772503, -0.000000467, 0.0000003337)
_PRECESSION_CHI_A = (10.556403, -2.3814292, -0.00121197, 0.000170663, -0.0000000560)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _finite(name: str, value: object) -> float:
    """Return *value* as a finite float, naming the argument that broke."""
    if isinstance(value, str):
        raise TypeError(f"coordinates: {name} must be a number, got the string {value!r}")
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError) as exc:
        raise TypeError(f"coordinates: {name} must be a number, got {value!r}") from exc
    if not math.isfinite(number):
        raise ValueError(f"coordinates: {name} must be finite, got {number!r}")
    return number


def _check_dec(name: str, dec_degrees: float) -> float:
    """Return declination in [-90, 90] degrees."""
    dec = _finite(name, dec_degrees)
    if dec < -90.0 or dec > 90.0:
        raise ValueError(f"coordinates: {name} {dec!r} is outside [-90, 90] degrees")
    return dec


def _rotation_arcseconds(t_centuries: float, coefficients: tuple[float, ...]) -> float:
    """Evaluate a precession series in arcseconds with Horner's scheme.

    The series are written ``t * (c0 + t * (c1 + ...))``, so the constant term is
    multiplied by ``t`` and every angle is exactly 0 at ``T = 0`` -- which is what
    makes :func:`precession_matrix` the identity at the epoch rather than a
    rotation by the J2000 obliquity.
    """
    total = coefficients[-1]
    for coefficient in reversed(coefficients[:-1]):
        total = total * t_centuries + coefficient
    return total * t_centuries


def _term(*factors: float) -> float:
    """Return the product of *factors*, every intermediate kept in float32.

    Multiplying left to right with each step rounded is what the console does
    with float32 registers, so the C port's matrix and this one agree to the
    last bit rather than to a tolerance.
    """
    product = precision.f32(factors[0])
    for factor in factors[1:]:
        product = precision.f32(product * factor)
    return product


def _total(*terms: float) -> float:
    """Return the sum of *terms*, every partial sum kept in float32."""
    running = precision.f32(terms[0])
    for term in terms[1:]:
        running = precision.f32(running + term)
    return running


# ---------------------------------------------------------------------------
# Unit vectors and RA/Dec
# ---------------------------------------------------------------------------


def unit_vector(ra_hours: float, dec_degrees: float) -> tuple[float, float, float]:
    """Return the unit vector for ``(ra_hours, dec_degrees)`` in that RA/Dec frame.

    ``x`` points at RA 0h Dec 0 (the frame's equinox), ``y`` at RA 6h Dec 0 and
    ``z`` at the frame's north pole.  The values are float32 (single precision,
    like the console), so the vector length is 1 within ~1e-7 rather than
    exactly 1; the model only ever uses them to take dot products and angles.
    """
    ra = _finite("unit_vector.ra_hours", ra_hours)
    dec = _check_dec("unit_vector.dec_degrees", dec_degrees)
    ra_hours_normalized = timeutils.normalize_hours(ra)
    ra_radians = precision.f32(math.radians(ra_hours_normalized * DEGREES_PER_HOUR))
    dec_radians = precision.f32(math.radians(dec))
    cos_dec = precision.cosf(dec_radians)
    return (
        _term(cos_dec, precision.cosf(ra_radians)),
        _term(cos_dec, precision.sinf(ra_radians)),
        precision.sinf(dec_radians),
    )


def _radec_from_equatorial_vector(x: float, y: float, z: float) -> tuple[float, float]:
    """Return ``(ra_hours, dec_degrees)`` for an equatorial-frame unit vector.

    Declination is ``atan2(z, hypot(x, y))`` instead of ``asin(z)``: it stays
    accurate near the poles, where ``asin`` flattens out, and it cannot leave
    the valid range because the hypotenuse is never outside the vector length.
    """
    horizontal = precision.sqrtf(
        _total(_term(x, x), _term(y, y))
    )
    dec_radians = precision.atan2f(z, horizontal)
    ra_degrees = precision.f32(precision.atan2f(y, x)) * precision.F32_DEG_PER_RAD
    # The wrapping is done in doubles (timeutils' helpers) and the result rounded
    # back to float32, which is what a console does with fmodf: the number the
    # model carries forward is a float32 RA in hours, not a double remainder.
    ra_hours = timeutils.normalize_hours(timeutils.normalize_deg(ra_degrees) / DEGREES_PER_HOUR)
    return (
        precision.f32(ra_hours),
        precision.f32(dec_radians * precision.F32_DEG_PER_RAD),
    )


# ---------------------------------------------------------------------------
# Precession (ICRS/J2000 -> equator and equinox of date)
# ---------------------------------------------------------------------------


def precession_matrix(t_centuries: float) -> tuple[tuple[float, float, float], ...]:
    """Return the IAU 2006 precession matrix P as a 3x3 tuple of float32 rows.

    ``P`` takes an ICRS (J2000, the catalog's frame) unit vector to the **mean
    equator and equinox of the date** of ``t_centuries``: ``v_of_date = P @ v``,
    the same rotation Skyfield carries in :attr:`Time.P <skyfield.timelib.Time.P>`
    (its ``M = N @ P @ B`` adds nutation and the frame bias on top, which this
    model does not have).

    ``t_centuries`` is Julian centuries -- :func:`skymodel.timeutils.julian_centuries`
    of the Julian date -- kept in double, because the series below need their
    full precision and a float32 ``T`` would destroy them.  The matrix entries
    come out in single precision: at ``T = 0.5`` (2050) the largest entry differs
    from the identity by 1.2e-2, which float32 resolves to 2e-9 rad = 4e-4 arcsec,
    tens of thousands of times finer than the model's budget.

    At ``T = 0`` the matrix is the identity: every rotation angle is written with
    an explicit factor of ``T`` (see :func:`_rotation_arcseconds`), so nothing is
    precessed at the epoch.
    """
    t = _finite("precession_matrix.t_centuries", t_centuries)

    eps0 = _PRECESSION_EPS0_ARCSEC * ARCSEC_TO_RADIANS
    psi_a = _rotation_arcseconds(t, _PRECESSION_PSI_A) * ARCSEC_TO_RADIANS
    omega_arcsec = _rotation_arcseconds(t, _PRECESSION_OMEGA_A)
    omega_a = (_PRECESSION_EPS0_ARCSEC + omega_arcsec) * ARCSEC_TO_RADIANS
    chi_a = _rotation_arcseconds(t, _PRECESSION_CHI_A) * ARCSEC_TO_RADIANS

    sa = precision.sinf(eps0)
    ca = precision.cosf(eps0)
    sb = precision.sinf(-psi_a)
    cb = precision.cosf(-psi_a)
    sc = precision.sinf(-omega_a)
    cc = precision.cosf(-omega_a)
    sd = precision.sinf(chi_a)
    cd = precision.cosf(chi_a)

    return (
        (
            _total(_term(cd, cb), -_term(sb, sd, cc)),
            _total(_term(cd, sb, ca), _term(sd, cc, cb, ca), -_term(sa, sd, sc)),
            _total(_term(cd, sb, sa), _term(sd, cc, cb, sa), _term(ca, sd, sc)),
        ),
        (
            _total(-_term(sd, cb), -_term(sb, cd, cc)),
            _total(-_term(sd, sb, ca), _term(cd, cc, cb, ca), -_term(sa, cd, sc)),
            _total(-_term(sd, sb, sa), _term(cd, cc, cb, sa), _term(ca, cd, sc)),
        ),
        (
            _term(sb, sc),
            _total(-_term(sc, cb, ca), -_term(sa, cc)),
            _total(-_term(sc, cb, sa), _term(cc, ca)),
        ),
    )


def precess(ra_hours: float, dec_degrees: float, jd: float) -> tuple[float, float]:
    """Precess a J2000/ICRS position to the equator and equinox of Julian date *jd*.

    The position is turned into an ICRS unit vector, rotated by
    :func:`precession_matrix` at ``T = (jd - J2000_JD) / 36525`` and turned back
    into RA and Dec, so the result is directly comparable with Skyfield's
    ``radec(epoch='date')`` and with the positions the sun/moon/planet series
    produce.  Nutation (<=9 arcsec) is not applied.

    ``jd`` is the model's Julian date (UT1 by :mod:`skymodel.timeutils` policy)
    and stays a double; Skyfield evaluates the same series at TDB, which is a
    70 s difference in the argument and 1e-4 arcsec in the result.
    """
    ra = _finite("precess.ra_hours", ra_hours)
    dec = _check_dec("precess.dec_degrees", dec_degrees)
    jd_value = _finite("precess.jd", jd)
    t = timeutils.julian_centuries(jd_value)
    return _radec_from_equatorial_vector(*_rotate(precession_matrix(t), unit_vector(ra, dec)))


def _rotate(
    matrix: tuple[tuple[float, float, float], ...],
    vector: Sequence[float],
) -> tuple[float, float, float]:
    """Return ``matrix @ vector`` with each product and sum in float32."""
    x, y, z = vector
    rows: list[float] = []
    for row in matrix:
        rows.append(_total(_term(row[0], x), _term(row[1], y), _term(row[2], z)))
    return (rows[0], rows[1], rows[2])


# ---------------------------------------------------------------------------
# Equatorial <-> horizontal (altitude/azimuth)
# ---------------------------------------------------------------------------


def _site_trig(latitude_degrees: float) -> tuple[float, float]:
    """Return ``(sin_lat, cos_lat)`` in float32 for a validated latitude."""
    lat = _check_dec("_site_trig.latitude_degrees", latitude_degrees)
    lat_radians = precision.f32(math.radians(lat))
    return precision.sinf(lat_radians), precision.cosf(lat_radians)


def altaz_from_equatorial(
    ra_hours: float,
    dec_degrees: float,
    lst_hours: float,
    latitude_degrees: float,
) -> tuple[float, float]:
    """Return ``(altitude_degrees, azimuth_degrees)`` of an of-date equatorial position.

    *dec_degrees* must already be **of date** -- what :func:`precess` or
    :func:`radec_from_vector` returns -- and *lst_hours* is the local *sidereal*
    time (:func:`skymodel.timeutils.lst_hours` of the observer's east-positive
    longitude), not the clock time.  Latitude comes from the caller's
    :class:`skymodel.observer.Observer`; no site data is hard-coded here.

    The hour angle is ``H = LST - RA``, and

    .. code-block:: none

        up    = sin(lat) sin(dec) + cos(lat) cos(dec) cos(H)
        east  = -cos(dec) sin(H)
        north = sin(dec) cos(lat) - cos(dec) cos(H) sin(lat)

    with ``alt = atan2(up, hypot(east, north))`` and
    ``az = atan2(east, north)``: the atan2 pair keeps the quadrant correct for
    every hour angle, and the azimuth is **measured north through east** -- 0°
    north, 90° east, 180° south -- which is Skyfield's ``altaz()`` convention and
    the one the renderer's camera yaw has to agree with.  Azimuth is normalised
    into ``[0, 360)``; altitude is in ``[-90, 90]``.

    The altitude is the geometric one: refraction is not modelled, so a body
    this returns at altitude 0° is really about 34 arcmin higher (see the module
    docstring and docs/ACCURACY.md).
    """
    ra = _finite("altaz_from_equatorial.ra_hours", ra_hours)
    dec = _check_dec("altaz_from_equatorial.dec_degrees", dec_degrees)
    lst = _finite("altaz_from_equatorial.lst_hours", lst_hours)
    sin_lat, cos_lat = _site_trig(latitude_degrees)

    hour_angle_degrees = timeutils.normalize_deg((lst - ra) * DEGREES_PER_HOUR)
    hour_angle = precision.f32(math.radians(hour_angle_degrees))
    dec_radians = precision.f32(math.radians(dec))
    sin_dec, cos_dec = precision.sinf(dec_radians), precision.cosf(dec_radians)
    sin_hour, cos_hour = precision.sinf(hour_angle), precision.cosf(hour_angle)

    up = _total(
        _term(sin_lat, sin_dec),
        _term(cos_lat, cos_dec, cos_hour),
    )
    east = -_term(cos_dec, sin_hour)
    north = _total(
        _term(sin_dec, cos_lat),
        -_term(cos_dec, cos_hour, sin_lat),
    )

    horizon = precision.sqrtf(_total(_term(east, east), _term(north, north)))
    altitude = precision.f32(precision.atan2f(up, horizon) * precision.F32_DEG_PER_RAD)
    azimuth_degrees = precision.f32(precision.atan2f(east, north)) * precision.F32_DEG_PER_RAD
    azimuth = precision.f32(timeutils.normalize_deg(azimuth_degrees))
    return altitude, azimuth


def equatorial_from_altaz(
    altitude_degrees: float,
    azimuth_degrees: float,
    lst_hours: float,
    latitude_degrees: float,
) -> tuple[float, float]:
    """Return ``(ra_hours, dec_degrees)`` of date for a horizon position.

    Algebraically the inverse of :func:`altaz_from_equatorial`: the horizon
    components ``(north, east, up)`` are rotated back through the same site axes.
    Numerically it is a second pass of float32 arithmetic, so the round trip comes
    back to the starting position to about 3e-5 degrees (see
    tests/test_coordinates.py), not to the last bit.  The RA it returns is the
    **of-date** RA of that direction, i.e. sidereal time is the RA on the meridian:
    ``equatorial_from_altaz`` of a point on the meridian gives
    ``ra_hours == lst_hours``.
    """
    alt = _check_dec("equatorial_from_altaz.altitude_degrees", altitude_degrees)
    az = _finite("equatorial_from_altaz.azimuth_degrees", azimuth_degrees)
    lst = _finite("equatorial_from_altaz.lst_hours", lst_hours)
    sin_lat, cos_lat = _site_trig(latitude_degrees)

    alt_radians = precision.f32(math.radians(alt))
    az_radians = precision.f32(math.radians(timeutils.normalize_deg(az)))
    sin_alt, cos_alt = precision.sinf(alt_radians), precision.cosf(alt_radians)
    sin_az, cos_az = precision.sinf(az_radians), precision.cosf(az_radians)

    north = _term(cos_alt, cos_az)
    east = _term(cos_alt, sin_az)
    up = sin_alt

    # The site's up axis is (cos(lat)cos(theta), cos(lat)sin(theta), sin(lat))
    # and its north axis is (-sin(lat)cos(theta), -sin(lat)sin(theta), cos(lat)),
    # with theta the local sidereal angle: undo that rotation component by
    # component rather than inverting anything.
    lst_degrees = timeutils.normalize_hours(lst) * DEGREES_PER_HOUR
    lst_radians = precision.f32(math.radians(lst_degrees))
    sin_lst, cos_lst = precision.sinf(lst_radians), precision.cosf(lst_radians)

    x = _total(
        -_term(north, sin_lat, cos_lst),
        -_term(east, sin_lst),
        _term(up, cos_lat, cos_lst),
    )
    y = _total(
        -_term(north, sin_lat, sin_lst),
        _term(east, cos_lst),
        _term(up, cos_lat, sin_lst),
    )
    z = _total(_term(north, cos_lat), _term(up, sin_lat))
    return _radec_from_equatorial_vector(x, y, z)


# ---------------------------------------------------------------------------
# Separation and the ecliptic -> equatorial path
# ---------------------------------------------------------------------------


def separation_degrees(
    ra1_hours: float,
    dec1_degrees: float,
    ra2_hours: float,
    dec2_degrees: float,
) -> float:
    """Return the angle in degrees between two positions in the same frame.

    The two directions are turned into unit vectors and the angle is

    .. code-block:: none

        separation = atan2(|v1 x v2|, v1 . v2)

    instead of ``acos(v1 . v2)``.  ``acos`` is bad at both ends of the range that
    the model actually uses: a separation of a few arcseconds -- a planet against
    a comparison star, a body against the horizon -- has a dot product that is 1
    to within float32, and ``acos`` flattens there (and can be handed something
    above 1); a separation near 180° has the same problem on the other side, where
    the haversine form a naive implementation reaches for loses the last 100
    arcsec.  ``atan2`` of the cross product's length against the dot product is
    conditioned at both ends, gives exactly ``0.0`` for two identical positions
    (the cross product of a vector with itself is exactly zero in float32) and
    ``180.0`` for antipodes, and is symmetric because swapping the arguments
    negates both the cross product and nothing else that matters.

    Across the samples in tests/test_coordinates.py the worst error against a
    double-precision great-circle computation is 0.025 arcsec, i.e. float32
    rounding and nothing structural.

    Both positions must be in the same frame: precess the catalog RA/Dec first
    if one of them came from the ICRS columns.
    """
    ra1 = _finite("separation_degrees.ra1_hours", ra1_hours)
    ra2 = _finite("separation_degrees.ra2_hours", ra2_hours)
    dec1 = _check_dec("separation_degrees.dec1_degrees", dec1_degrees)
    dec2 = _check_dec("separation_degrees.dec2_degrees", dec2_degrees)

    x1, y1, z1 = unit_vector(ra1, dec1)
    x2, y2, z2 = unit_vector(ra2, dec2)

    cross_x = _total(_term(y1, z2), -_term(z1, y2))
    cross_y = _total(_term(z1, x2), -_term(x1, z2))
    cross_z = _total(_term(x1, y2), -_term(y1, x2))
    cross = precision.sqrtf(
        _total(_term(cross_x, cross_x), _term(cross_y, cross_y), _term(cross_z, cross_z))
    )
    dot = _total(_term(x1, x2), _term(y1, y2), _term(z1, z2))

    return precision.f32(precision.atan2f(cross, dot) * precision.F32_DEG_PER_RAD)


def mean_obliquity_degrees(jd: float) -> float:
    """Return the mean obliquity of the ecliptic at Julian date *jd*, in degrees.

    ``23.439291 - 0.0130042 T`` degrees with ``T`` the Julian centuries of the
    date: the mean obliquity (no nutation in ``eps``, which this model ignores
    anyway, and whose whole amplitude is 9 arcsec).  At 2026-11-29 (T = 0.26911)
    it is 23.4357917°, and it is what :func:`radec_from_vector` rotates the
    ecliptic vectors through.
    """
    jd_value = _finite("mean_obliquity_degrees.jd", jd)
    t = timeutils.julian_centuries(jd_value)
    return OBLIQUITY_AT_J2000_DEGREES + OBLIQUITY_RATE_DEGREES_PER_CENTURY * t


def radec_from_vector(
    x: float,
    y: float,
    z: float,
    jd: float,
) -> tuple[float, float]:
    """Return ``(ra_hours, dec_degrees)`` of date for an ecliptic unit vector.

    **The one ecliptic-to-equatorial path in the model**: the truncated sun,
    moon and planet series produce ecliptic rectangular components (x toward the
    vernal equinox, y in the ecliptic plane toward ecliptic longitude 90°, z
    toward the ecliptic north pole), and every body module hands them here so
    they all share a single obliquity rotation instead of each carrying its own.

    The rotation is about the x axis (the equinox line, shared by the ecliptic
    and the equator) through the mean obliquity of the date from
    :func:`mean_obliquity_degrees`:

    .. code-block:: none

        x_equatorial = x
        y_equatorial = y cos(eps) - z sin(eps)
        z_equatorial = y sin(eps) + z cos(eps)

    which sends the ecliptic pole ``(0, 0, 1)`` to dec ``90 - eps = 66.56`` at
    RA 18h and the equinox ``(1, 0, 0)`` to RA 0h Dec 0 -- unchanged, because the
    two frames share that axis.

    *jd* is the same Julian date the body series were evaluated at: the
    obliquity is of that date, and the RA/Dec that comes out is of that date,
    comparable with Skyfield's ``radec(epoch='date')``.
    """
    x_ecliptic = _finite("radec_from_vector.x", x)
    y_ecliptic = _finite("radec_from_vector.y", y)
    z_ecliptic = _finite("radec_from_vector.z", z)
    obliquity_radians = precision.f32(math.radians(mean_obliquity_degrees(jd)))
    sin_eps, cos_eps = precision.sinf(obliquity_radians), precision.cosf(obliquity_radians)
    y_equatorial = _total(_term(y_ecliptic, cos_eps), -_term(z_ecliptic, sin_eps))
    z_equatorial = _total(_term(y_ecliptic, sin_eps), _term(z_ecliptic, cos_eps))
    return _radec_from_equatorial_vector(x_ecliptic, y_equatorial, z_equatorial)

