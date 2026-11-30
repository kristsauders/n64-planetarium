"""Low-precision Moon position and phase: the truncated Meeus ch. 47 series.

The Moon is the second body this model computes from a series rather than from the
DE421 kernel, for the same reason as the Sun: the app wants its place every frame,
and the truncated series below is a few dozen ``sinf``/``cosf`` calls.  The form is
Meeus' (Astronomical Algorithms ch. 47): five mean elements plus a table of periodic
terms for the ecliptic longitude, the ecliptic latitude and the horizontal parallax.
Only the largest terms are kept -- the truncation and what it costs are measured in
``tests/test_moon.py`` and recorded in docs/ACCURACY.md, not quoted.

.. code-block:: none

    T    = (jd - 2451545.0) / 36525                        Julian centuries, double
    d    = 36525 T                                        days from J2000
    L'   = 218.3164477 + 481267.88123421 T - 0.0015786 T^2
           + T^3 / 538841 - T^4 / 65197400               mean longitude, deg
    D    = 297.8501921 + 445267.1114034 T - 0.0018819 T^2
           + T^3 / 54586875 - T^4 / 113065000             mean elongation, deg
    M    = 357.5291092 + 35999.0502909 T - 0.0001536 T^2
           + T^3 / 24490000                              Sun's mean anomaly, deg
    M'   = 134.9633964 + 477198.8676599 T + 0.0087414 T^2
           - T^3 / 69699 - T^4 / 14718000                Moon's mean anomaly, deg
    F    = 93.2720950 + 483202.0175233 T - 0.0036539 T^2
           - T^3 / 3532000 + T^4 / 11542785              argument of latitude, deg

    lambda = L' + sum(L_row sin(D_row d + M_row M + M'_row M' + F_row F))
    beta   = sum(B_row sin(...))
    pi     = PI_MEAN + sum(P_row cos(...))        horizontal parallax, deg
    delta  = EARTH_EQUATORIAL_RADIUS_KM / sin(pi)      geocentric distance, km

``LUNAR_TERMS`` is that table: one row per periodic term, with the integer exponents
of ``(D, M, M', F)`` that build the argument and the three coefficients in units of
1e-6 degrees.  The coefficients are the largest terms measured from DE421 over
1950-2050 (a least-squares fit of the elements above against the kernel), which is
this repo's rule that numbers come from Skyfield rather than from memory; they land
on the values Meeus tabulates, and the term counts are recorded in docs/ACCURACY.md.

The longitude is referred to the **mean equinox of the date**, like the Sun's, so the
ecliptic vector goes through :func:`skymodel.coordinates.radec_from_vector` -- the one
obliquity path the whole model shares -- and the result is comparable with Skyfield's
``radec(epoch='date')``.  Worst separation over 1950-2050 is 206 arcsec (0.057 deg),
a fifth of the 0.3 deg the ticket budgets for the Moon and less than a fifth of the
Moon's own disc.

**Geocentric only.**  No topocentric parallax is applied: the model reports the place
the Moon would have at the centre of the Earth, so an observer at Beacon sees it up to
about 1 deg away from that (the Moon's horizontal parallax is 0.9 deg, the largest of
any body the app draws).  That gap is the near-horizon error docs/PLAN.md warns about,
and it is why a Moon sprite is not put on the horizon line by this module.

Phase follows the ticket's definition: the **phase angle** is the Sun-Moon elongation
as the geocentre sees it (``lambda_moon - lambda_sun``, 0 deg at new moon and 180 deg
at full), the illuminated fraction is ``(1 - cos(phase)) / 2``, and the age is that
elongation carried onto the mean synodic month, which is :data:`SYNODIC_MONTH_DAYS`
derived from the mean-elongation rate of the elements above rather than quoted.
Meeus' own phase angle is the angle *at the Moon*, 180 deg minus this one; the
illuminated fraction is the same either way.

"""

from __future__ import annotations

import math

from skymodel import coordinates, precision, sun, timeutils

__all__ = [
    "EARTH_EQUATORIAL_RADIUS_KM",
    "LUNAR_TERMS",
    "MEAN_PARALLAX_DEGREES",
    "PHASE_NAMES",
    "SYNODIC_MONTH_DAYS",
    "illuminated_fraction",
    "lunar_arguments",
    "moon_age_days",
    "moon_distance_km",
    "moon_ecliptic_position",
    "moon_geocentric_position",
    "moon_latitude_degrees",
    "moon_longitude_degrees",
    "moon_parallax_degrees",
    "moon_phase_angle_degrees",
    "phase_name",
]

#: Earth's equatorial radius in km, the baseline the horizontal parallax is measured
#: against (WGS84, the same value Skyfield's ``wgs84`` uses for its observer heights).
EARTH_EQUATORIAL_RADIUS_KM = 6378.137

#: Mean horizontal parallax in degrees: the constant the parallax series is built on.
#: The mean DE421 geocentric horizontal parallax over 1950-2050 is 0.950732 deg (measured
#: in tests/test_moon.py's distance tests); 0.950735 is the value the term fit lands on,
#: which puts the mean distance 1.2 km under DE421's mean of 384,997 km.
MEAN_PARALLAX_DEGREES = 0.950735

#: Mean synodic month in days: 360 degrees of elongation over the mean elongation rate
#: 445267.1114034 deg/century of the elements below.  Derived, not remembered.
SYNODIC_MONTH_DAYS = 360.0 / (445267.1114034 / 36525.0)

#: The eight phase names, indexed by 45-degree sector of the elongation, so that
#: 0 deg (new), 90 deg (first quarter), 180 deg (full) and 270 deg (last quarter) each
#: sit in the middle of their own name.
PHASE_NAMES = (
    "new moon",
    "waxing crescent",
    "first quarter",
    "waxing gibbous",
    "full moon",
    "waning gibbous",
    "last quarter",
    "waning crescent",
)

# Meeus ch. 47 Table 47.A truncated to its largest terms, in units of 1e-6 degrees.
# Row: (D, M, M', F) exponents, longitude coefficient, latitude coefficient,
# parallax coefficient; a 0 in a coefficient column means the term is not used there.
# Longitude terms are applied as sine, latitude terms as sine, parallax terms as cosine.
LUNAR_TERMS = (
    (0, 0, 1, 0, 6288785, 0, 51822),
    (2, 0, -1, 0, 1274045, 0, 9533),
    (2, 0, 0, 0, 658307, 0, 7843),
    (0, 0, 2, 0, 213656, 0, 2825),
    (0, 1, 0, 0, -185078, 0, 0),
    (0, 0, 0, 2, -114333, 0, 0),
    (2, 0, -2, 0, 58817, 0, 0),
    (2, -1, -1, 0, 57058, 0, 400),
    (2, 0, 1, 0, 53309, 0, 857),
    (2, -1, 0, 0, 45710, 0, 531),
    (0, 1, -1, 0, -40959, 0, 314),
    (1, 0, 0, 0, -34723, 0, 0),
    (0, 1, 1, 0, -30376, 0, 0),
    (2, 0, 0, -2, 15359, 0, 0),
    (0, 0, 1, 2, -12520, 0, 0),
    (0, 0, 1, -2, 10986, 0, 0),
    (0, 0, 3, 0, 10039, 0, 0),
    (2, 1, -1, 0, -7929, 0, 0),
    (1, 0, -1, 0, -5137, 0, 0),
    (1, 1, 0, 0, 4985, 0, 0),
    (2, -1, 1, 0, 4002, 0, 0),
    (2, 0, -3, 0, 3677, 0, 0),
    (0, 0, 0, 1, 0, 5128073, 0),
    (0, 0, 1, 1, 0, 280608, 0),
    (0, 0, 1, -1, 0, 277698, 0),
    (2, 0, 0, -1, 0, 173237, 0),
    (2, 0, -1, 1, 0, 55413, 0),
    (2, 0, -1, -1, 0, 46273, 0),
    (2, 0, 0, 1, 0, 32572, 0),
    (0, 0, 2, 1, 0, 17200, 0),
    (2, 0, 1, -1, 0, 9266, 0),
    (0, 0, 2, -1, 0, 8821, 0),
    (2, -1, 0, -1, 0, 8213, 0),
    (2, 1, 0, -1, 0, -3343, 0),
)

#: Secular parts of the five mean elements, in degrees, ordered as constant + T + T^2
#: + T^3 + T^4 (see _horner); the T^3 and T^4 terms are reciprocals, as Meeus writes
#: them, and are stored as their reciprocal denominators with a sign.
_MEAN_LONGITUDE = (218.3164477, 481267.88123421, -0.0015786, 1.0 / 538841.0, -1.0 / 65197400.0)
_MEAN_ELONGATION = (297.8501921, 445267.1114034, -0.0018819, 1.0 / 54586875.0, -1.0 / 113065000.0)
_SUN_MEAN_ANOMALY = (357.5291092, 35999.0502909, -0.0001536, 1.0 / 24490000.0, 0.0)
_MOON_MEAN_ANOMALY = (134.9633964, 477198.8676599, 0.0087414, -1.0 / 69699.0, -1.0 / 14718000.0)
_ARGUMENT_OF_LATITUDE = (93.2720950, 483202.0175233, -0.0036539, -1.0 / 3532000.0, 1.0 / 11542785.0)

_MEAN_ELEMENTS = (
    _MEAN_LONGITUDE,
    _MEAN_ELONGATION,
    _ARGUMENT_OF_LATITUDE,
    _SUN_MEAN_ANOMALY,
    _MOON_MEAN_ANOMALY,
)

#: Which half of a LUNAR_TERMS row is which quantity, and which trig function applies.
_LONGITUDE_COLUMN = 4
_LATITUDE_COLUMN = 5
_PARALLAX_COLUMN = 6
_SECTOR_DEGREES = 45.0


# ---------------------------------------------------------------------------
# Helpers (the same float32 discipline as skymodel.sun)
# ---------------------------------------------------------------------------


def _finite(name: str, value: object) -> float:
    """Return *value* as a finite float, naming the argument that broke."""
    if isinstance(value, str):
        raise TypeError(f"moon: {name} must be a number, got the string {value!r}")
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError) as exc:
        raise TypeError(f"moon: {name} must be a number, got {value!r}") from exc
    if not math.isfinite(number):
        raise ValueError(f"moon: {name} must be finite, got {number!r}")
    return number


def _centuries(name: str, jd: float) -> float:
    """Return Julian centuries of *jd*, rejecting a Julian date that is not a number."""
    return timeutils.julian_centuries(_finite(f"moon.{name}.jd", jd))


def _horner(t_centuries: float, coefficients: tuple[float, ...]) -> float:
    """Evaluate ``c0 + c1 T + c2 T^2 + ...`` in double with Horner's scheme.

    The elements stay doubles: at ``T = 0.5`` the mean longitude is 240,000 degrees,
    which float32 resolves to 0.03 deg on its own.  Only the wrapped angles are stored
    as float32, exactly as the console would hold them.
    """
    total = coefficients[-1]
    for coefficient in reversed(coefficients[:-1]):
        total = total * t_centuries + coefficient
    return total


def _angle_degrees(angle_degrees: float) -> float:
    """Wrap a degrees angle into [0, 360) in double, then store it as float32.

    The extra comparison is needed because rounding to float32 can push a wrap that
    landed just under 360 up onto 360.0, and an angle of exactly 360 would read as a
    new moon one degree short of the next one.
    """
    wrapped = precision.f32(timeutils.normalize_deg(angle_degrees))
    return 0.0 if wrapped >= 360.0 else wrapped


def _signed_angle_degrees(angle_degrees: float) -> float:
    """Wrap a degrees angle into [-180, 180) in double, then store it as float32."""
    wrapped = timeutils.normalize_deg(angle_degrees)
    return precision.f32(wrapped - 360.0 if wrapped >= 180.0 else wrapped)


def _radians(angle_degrees: float) -> float:
    """Return *angle_degrees* in radians for a :mod:`skymodel.precision` trig call."""
    return math.radians(angle_degrees)


def _term(*factors: float) -> float:
    """Return the product of *factors*, every intermediate kept in float32."""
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


def _row_argument(
    row: tuple[int, ...],
    d_degrees: float,
    m_degrees: float,
    moon_anomaly_degrees: float,
    f_degrees: float,
) -> float:
    """Return the argument of *row*, in [0, 360) float32 degrees.

    ``D_row D + M_row M + M'_row M' + F_row F`` with each product and each partial sum
    rounded to float32, which is what the console's series loop computes; the exponents
    are small integers, so no product here is more than two element-magnitudes wide.
    """
    elements = (d_degrees, m_degrees, moon_anomaly_degrees, f_degrees)
    parts = [
        _term(float(exponent), element)
        for exponent, element in zip(row[:4], elements, strict=True)
        if exponent
    ]
    return _angle_degrees(_total(*parts))


def _series(
    arguments: tuple[float, float, float, float, float],
    coefficient_column: int,
    cosine: bool,
) -> float:
    """Return one column of :data:`LUNAR_TERMS` summed over every row, in degrees.

    The coefficients are integers in units of 1e-6 degrees, as Meeus tabulates them, so
    each term is scaled by 1e-6 before it is accumulated.  Longitude and latitude terms
    are sines of the row argument; parallax terms are cosines, because the parallax
    series is the one whose argument is measured from the Moon's perigee rather than
    from its node.
    """
    _, d_degrees, f_degrees, m_degrees, moon_anomaly_degrees = arguments
    total = 0.0
    for row in LUNAR_TERMS:
        coefficient = row[coefficient_column]
        if coefficient == 0:
            continue
        argument = _row_argument(row, d_degrees, m_degrees, moon_anomaly_degrees, f_degrees)
        trigonometry = precision.cosf if cosine else precision.sinf
        total = _total(total, _term(coefficient * 1e-6, trigonometry(_radians(argument))))
    return total


# ---------------------------------------------------------------------------
# Mean elements and the three series
# ---------------------------------------------------------------------------


def lunar_arguments(jd: float) -> tuple[float, float, float, float, float]:
    """Return ``(L', D, F, M, M')`` at Julian date *jd*, each in [0, 360) degrees.

    The five mean elements of Meeus ch. 47: the Moon's mean longitude ``L'``, its mean
    elongation from the Sun ``D``, its argument of latitude ``F``, the Sun's mean
    anomaly ``M`` and the Moon's own mean anomaly ``M'``.  They are the arguments every
    periodic term in :data:`LUNAR_TERMS` is built from, and they are returned
    separately so the console carries these five floats instead of re-deriving them.

    The rates are what make the Moon move: ``D`` runs at 445267.1 deg/century, which is
    why one full turn of it is one synodic month (:data:`SYNODIC_MONTH_DAYS`), and
    ``M'`` runs at 477198.9 deg/century, the anomalistic month that drives the distance.
    """
    t_centuries = _centuries("lunar_arguments", jd)
    return tuple(  # type: ignore[return-value]
        _angle_degrees(_horner(t_centuries, coefficients)) for coefficients in _MEAN_ELEMENTS
    )


def moon_longitude_degrees(jd: float) -> float:
    """Return the Moon's geometric ecliptic longitude at Julian date *jd*, in [0, 360).

    The mean longitude plus the longitude column of :data:`LUNAR_TERMS`, referred to
    the mean equinox of the date -- the same reference :mod:`skymodel.sun` uses, so the
    two longitudes are comparable and their difference is the phase angle.
    """
    arguments = lunar_arguments(jd)
    return _angle_degrees(arguments[0] + _series(arguments, _LONGITUDE_COLUMN, cosine=False))


def moon_latitude_degrees(jd: float) -> float:
    """Return the Moon's ecliptic latitude at Julian date *jd*, in [-180, 180) degrees.

    Only the latitude column of :data:`LUNAR_TERMS`, whose whole argument set contains
    ``F``: without the argument of latitude there is no lunar latitude at all.  The
    result stays inside the +-5.3 deg band the inclination of the Moon's orbit allows,
    which is why the Moon never strays far from the zodiac the planets and the Sun
    define.
    """
    arguments = lunar_arguments(jd)
    return _signed_angle_degrees(_series(arguments, _LATITUDE_COLUMN, cosine=False))


def moon_parallax_degrees(jd: float) -> float:
    """Return the Moon's geocentric horizontal parallax at Julian date *jd*, degrees.

    :data:`MEAN_PARALLAX_DEGREES` plus the cosine series of the parallax column: the
    angle the Earth's equatorial radius would subtend at the Moon.  It runs 0.899014 to
    1.024797 deg over the anomalistic month (DE421 itself: 0.898566 to 1.025272), which
    is the size of the topocentric error this model deliberately leaves in the Moon's
    place.
    """
    arguments = lunar_arguments(jd)
    return precision.f32(
        _total(MEAN_PARALLAX_DEGREES, _series(arguments, _PARALLAX_COLUMN, cosine=True))
    )


def moon_distance_km(jd: float) -> float:
    """Return the geocentric Moon distance at Julian date *jd*, in kilometres.

    ``R_E / sin(pi)`` from the parallax series, always positive: the series never carries
    a parallax outside its 0.899014-1.024797 deg band, so the distance stays inside
    356,617-406,507 km against DE421's own 356,452-406,709 km for 1950-2050.
    """
    parallax_radians = _radians(moon_parallax_degrees(jd))
    return precision.f32(
        EARTH_EQUATORIAL_RADIUS_KM / precision.sinf(parallax_radians)
    )


def moon_ecliptic_position(jd: float) -> tuple[float, float, float]:
    """Return ``(longitude_degrees, latitude_degrees, distance_km)`` of the Moon.

    The ecliptic-frame form of :func:`moon_geocentric_position`, for the callers that
    want the longitude itself -- the phase angle is exactly a difference of longitudes.
    """
    return (
        moon_longitude_degrees(jd),
        moon_latitude_degrees(jd),
        moon_distance_km(jd),
    )


def _ecliptic_unit_vector(
    longitude_degrees: float,
    latitude_degrees: float,
) -> tuple[float, float, float]:
    """Return the ecliptic-frame unit vector for a longitude and latitude."""
    longitude_radians = _radians(longitude_degrees)
    latitude_radians = _radians(latitude_degrees)
    cos_latitude = precision.cosf(latitude_radians)
    return (
        _term(precision.cosf(longitude_radians), cos_latitude),
        _term(precision.sinf(longitude_radians), cos_latitude),
        precision.sinf(latitude_radians),
    )


def moon_geocentric_position(jd: float) -> tuple[float, float, float]:
    """Return ``(ra_hours, dec_degrees, distance_km)`` of the geocentric Moon at *jd*.

    The ecliptic longitude and latitude turned into equatorial coordinates of date by
    :func:`skymodel.coordinates.radec_from_vector` -- the model's single ecliptic to
    equatorial path, shared with the Sun and with the stars -- plus
    :func:`moon_distance_km`.  Nothing topocentric is applied: this is the place at the
    geocentre, up to about 1 deg away from what Beacon's latitude actually sees.
    """
    ra_hours, dec_degrees = coordinates.radec_from_vector(
        *_ecliptic_unit_vector(moon_longitude_degrees(jd), moon_latitude_degrees(jd)),
        jd,
    )
    return (ra_hours, dec_degrees, moon_distance_km(jd))


# ---------------------------------------------------------------------------
# Phase: elongation, illuminated fraction, age, name
# ---------------------------------------------------------------------------


def moon_phase_angle_degrees(jd: float) -> float:
    """Return the Sun-Moon elongation (phase angle) at Julian date *jd*, in [0, 360).

    ``lambda_moon - lambda_sun``: 0 deg at new moon, 90 deg at first quarter, 180 deg
    at full moon, 270 deg at last quarter, and it increases monotonically across the
    synodic month because the Moon overtakes the Sun at 11.8-14.5 deg/day (measured over
    a synodic month of 2026 in tests/test_moon.py).  The Sun's *apparent* longitude is
    used (aberration and the node term included) and the Moon's geometric one; both are
    displaced by roughly the same aberration, so the difference is barely affected.  The
    Moon's ecliptic latitude is not part of it, which is what makes this the *phase*
    angle rather than the observed separation.

    Skyfield's ``phase_angle`` is the **supplement** of this angle and is folded: it answers
    180 deg at new moon, 90 at either quarter and 0 at full.  A C port has to keep this
    module's zero point, which tests/test_oracle_sun_moon.py asserts against Skyfield's own
    principal-phase instants; measured worst gap between the two, as magnitudes, is 4.943193
    deg (docs/ACCURACY.md's ``moon-phase-angle-vs-oracle``), which is the lunar latitude.
    """
    return _angle_degrees(moon_longitude_degrees(jd) - sun.sun_apparent_longitude(jd))


def illuminated_fraction(jd: float) -> float:
    """Return the illuminated fraction of the Moon's disc at Julian date *jd*, in [0, 1].

    ``(1 - cos(phase)) / 2`` of :func:`moon_phase_angle_degrees`: 0 at new moon, 0.5 at
    either quarter, 1 at full, and symmetric between waxing and waning because the
    cosine does not care about the sign of the elongation.
    """
    cosine = precision.cosf(_radians(moon_phase_angle_degrees(jd)))
    return _term(0.5, _total(1.0, -cosine))


def moon_age_days(jd: float) -> float:
    """Return the Moon's age at Julian date *jd* in days since new moon, [0, 29.53).

    The elongation carried onto :data:`SYNODIC_MONTH_DAYS`, so it is 0 at new moon,
    half a synodic month at full, and it resets the instant the elongation wraps --
    monotone by construction.  It is the *mean* age: the real elongation rate varies
    between 11.8 and 14.5 deg/day over the evection and the annual equation, so the time
    since the last new moon differs from this by up to 0.77 d (measured in
    tests/test_moon.py against Skyfield's own new moons), and a real synodic month runs
    29.4-29.7 d against the 29.53 d of the mean.
    """
    phase = moon_phase_angle_degrees(jd)
    return _term(SYNODIC_MONTH_DAYS / 360.0, phase)


def phase_name(jd: float) -> str:
    """Return one of the eight names in :data:`PHASE_NAMES` for Julian date *jd*.

    Sector of 45 deg of elongation, centred on the four principal phases, so new moon
    covers the 22.5 deg either side of zero conjunction and each quarter sits in the
    middle of its own name rather than on a boundary.
    """
    phase = moon_phase_angle_degrees(jd)
    sector = int((phase + _SECTOR_DEGREES / 2.0) / _SECTOR_DEGREES) % 8
    return PHASE_NAMES[sector]
