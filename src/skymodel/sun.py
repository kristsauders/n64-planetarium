"""Low-precision Sun position: the truncated Meeus ch. 25 series (docs/PLAN.md step 1).

The Sun is the one body this model computes from a *series* rather than from the
DE421 kernel: the app needs its position every frame at 60 fps, and the truncated
series below is a handful of ``sinf``/``cosf`` calls, which is what the VR4300 can
afford next to ~9,000 star points.  Every term is the one Meeus gives for the Sun's
apparent place (Astronomical Algorithms ch. 25, the same formula the *Astronomical
Almanac* used for 1984-2010), kept to the size the model's 0.05° budget needs:

.. code-block:: none

    T    = (jd - 2451545.0) / 36525                     Julian centuries, double
    L0   = 280.46646 + 36000.76983 T + 0.0003032 T^2    mean longitude, deg
    M    = 357.52911 + 35999.05029 T - 0.0001534 T^2    mean anomaly, deg
    e    = 0.016708634 - 0.000011512 T - 0.0000000337 T^2
    C    = (1.914602 - 0.004817 T - 0.000014 T^2) sin M
         + (0.019993 - 0.000101 T) sin 2M + 0.000289 sin 3M       equation of centre
    nu   = M + C            true anomaly        lambda = L0 + C    true longitude
    Omega = 125.04 - 1934.136 T                  lunar node longitude
    lambda_apparent = lambda - 0.00569 - 0.00479 sin Omega
    R    = a (1 - e cos nu),  a = 1.000001018 AU

``L0`` and ``M`` are referred to the **mean equinox of the date**, so rotating the
result through :func:`skymodel.coordinates.mean_obliquity_degrees` (the same
``23.439291 - 0.0130042 T`` the coordinates module rotates every ecliptic vector
through) lands on the equator and equinox of date that Skyfield's
``radec(epoch='date')`` reports.

What the truncation leaves out, measured against DE421 in ``tests/test_sun.py``
rather than quoted: the periodic terms the real Sun has from the other planets, the
rest of the nutation series, and the difference between Meeus' precession and the
IAU 2006 one Skyfield uses.  Worst over 1950-2050 is 34.6 arcsec of apparent place
(0.0096°, a fifth of the model's 0.05° budget) and 3.3e-4 AU of distance.

The ``- 0.00479 sin(Omega)`` term is the one docs/PLAN.md and the ticket call the
"-0.0047 deg nutation/aberration term"; it is written here with Meeus' other half,
the constant of aberration ``-0.00569 deg`` (= 20.5 arcsec), because the two are one
correction: without the constant the apparent place is 1.4 times worse against
DE421 (measured 51.3 arcsec for a single ``-0.0047 deg`` term, 34.6 for the pair).
The Sun's *geocentric* position is the pre-correction longitude, so
:func:`sun_apparent_position` and :func:`sun_geocentric_position` differ by exactly
this term and by nothing else.

Equation of time and solar semidiameter are out of scope (docs/PLAN.md, PRD "Out of
scope"); the Sun's ecliptic latitude is identically zero, because a truncated
two-body ellipse has none.

Precision follows :mod:`skymodel.precision`'s split: ``T`` and the polynomials in
``T`` stay doubles (a float32 ``T`` destroys the 1e-6 century terms), while every
angle the render math touches is rounded to float32 and every trigonometric call is
one of ``precision.sinf``/``cosf``/``atan2f``.  The intermediate terms are public
(:func:`sun_mean_longitude`, :func:`sun_mean_anomaly`, :func:`equation_of_centre`,
:func:`orbit_eccentricity`, :func:`lunar_node_longitude_degrees`,
:func:`nutation_aberration_degrees`) so the C port carries exactly these in ``float``
instead of re-deriving them.
"""

from __future__ import annotations

import math

from skymodel import coordinates, precision, timeutils

__all__ = [
    "ABERRATION_CONSTANT_DEGREES",
    "NUTATION_AMPLITUDE_DEGREES",
    "SUN_SEMI_MAJOR_AXIS_AU",
    "equation_of_centre",
    "lunar_node_longitude_degrees",
    "nutation_aberration_degrees",
    "orbit_eccentricity",
    "sun_apparent_ecliptic_position",
    "sun_apparent_longitude",
    "sun_apparent_position",
    "sun_distance_au",
    "sun_geocentric_position",
    "sun_mean_anomaly",
    "sun_mean_longitude",
    "sun_true_anomaly",
    "sun_true_longitude",
]

#: Semi-major axis of the Sun's apparent orbit, AU (Meeus ch. 25).  The Earth's
#: orbit is not quite a unit ellipse; this is the 1e-6 correction that puts the
#: mean distance on 1.000001 AU rather than 1.0.
SUN_SEMI_MAJOR_AXIS_AU = 1.000001018

#: Constant of aberration in degrees of ecliptic longitude: 20.5 arcsec, the amount
#: the whole sky is displaced by the Earth's orbital motion.  Meeus ch. 25 applies it
#: to the Sun's longitude; this model applies it here and nowhere else.
ABERRATION_CONSTANT_DEGREES = 0.00569

#: Amplitude of the ``-0.00479 sin(Omega)`` nutation-in-longitude term, in degrees:
#: the "-0.0047 deg" term docs/PLAN.md names.  It is the largest term of the nutation
#: series, taken at the Moon's node; the rest of that series is under 2 arcsec.
NUTATION_AMPLITUDE_DEGREES = 0.00479

# Meeus ch. 25 series, in degrees, ordered as constant + T + T^2 (see _horner).
_MEAN_LONGITUDE_DEGREES = (280.46646, 36000.76983, 0.0003032)
_MEAN_ANOMALY_DEGREES = (357.52911, 35999.05029, -0.0001534)
_ECCENTRICITY = (0.016708634, -0.000011512, -0.0000000337)
_CENTRE_FIRST_DEGREES = (1.914602, -0.004817, -0.000014)
_CENTRE_SECOND_DEGREES = (0.019993, -0.000101)
_CENTRE_THIRD_DEGREES = 0.000289
_NODE_LONGITUDE_DEGREES = (125.04, -1934.136)

_TWO = 2.0
_THREE = 3.0


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _finite(name: str, value: object) -> float:
    """Return *value* as a finite float, naming the argument that broke."""
    if isinstance(value, str):
        raise TypeError(f"sun: {name} must be a number, got the string {value!r}")
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError) as exc:
        raise TypeError(f"sun: {name} must be a number, got {value!r}") from exc
    if not math.isfinite(number):
        raise ValueError(f"sun: {name} must be finite, got {number!r}")
    return number


def _centuries(name: str, jd: float) -> float:
    """Return Julian centuries of *jd*, rejecting a Julian date that is not a number."""
    return timeutils.julian_centuries(_finite(f"sun.{name}.jd", jd))


def _horner(t_centuries: float, coefficients: tuple[float, ...]) -> float:
    """Evaluate ``c0 + c1 T + c2 T^2 ...`` in double with Horner's scheme.

    The series stay doubles on purpose: at ``T = 0.5`` (2050) the mean longitude is
    18,000 degrees and float32 resolves it to 0.002 deg = 7 arcsec of its own error,
    on top of the 35 arcsec the truncation already costs.
    """
    total = coefficients[-1]
    for coefficient in reversed(coefficients[:-1]):
        total = total * t_centuries + coefficient
    return total


def _angle_degrees(angle_degrees: float) -> float:
    """Wrap a degrees angle into [0, 360) in double, then store it as float32."""
    return precision.f32(timeutils.normalize_deg(angle_degrees))


def _radians(angle_degrees: float) -> float:
    """Return *angle_degrees* in radians for a :mod:`skymodel.precision` trig call.

    ``precision.sinf``/``cosf`` round their argument to float32 themselves, so the
    console sees the same bit pattern from ``sinf(radians(M))`` that this call feeds.
    """
    return math.radians(angle_degrees)


def _term(*factors: float) -> float:
    """Return the product of *factors*, every intermediate kept in float32.

    The same helper :mod:`skymodel.coordinates` uses for its rotations: multiplying
    left to right with each step rounded is what the console does with float32
    registers, so the C port's series and this one agree bit for bit rather than to a
    tolerance.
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
# The intermediate terms (docs/PLAN.md: what the C port carries in float)
# ---------------------------------------------------------------------------


def sun_mean_longitude(jd: float) -> float:
    """Return the Sun's mean longitude ``L0`` at Julian date *jd*, degrees in [0, 360).

    Referred to the mean equinox of the date, so it already contains general
    precession; adding the mean obliquity rotation is enough to reach RA/Dec of date.
    """
    return _angle_degrees(_horner(_centuries("sun_mean_longitude", jd), _MEAN_LONGITUDE_DEGREES))


def sun_mean_anomaly(jd: float) -> float:
    """Return the Sun's mean anomaly ``M`` at Julian date *jd*, degrees in [0, 360).

    Angle past perihelion in the mean orbit; its rate (35999.05 deg/century) is
    1.72 deg/century slower than :func:`sun_mean_longitude`, which is the anomalistic
    precession of the line of apsides.
    """
    return _angle_degrees(_horner(_centuries("sun_mean_anomaly", jd), _MEAN_ANOMALY_DEGREES))


def orbit_eccentricity(jd: float) -> float:
    """Return the eccentricity of the Sun's apparent orbit at Julian date *jd*.

    Slowly falling (0.016709 in 1950, 0.016675 in 2050), which is why the distance
    series is written with ``T`` rather than as a constant.
    """
    return precision.f32(_horner(_centuries("orbit_eccentricity", jd), _ECCENTRICITY))


def equation_of_centre(jd: float, mean_anomaly_degrees: float | None = None) -> float:
    """Return the equation of centre ``C`` at Julian date *jd*, in degrees.

    The angle between the mean and the true anomaly: ``C = nu - M``, up to +1.915° at
    perihelion and aphelion and 0 twice per anomaly cycle.  Both the true longitude
    and the distance use it, and the distance uses the *sum* ``M + C``, so a caller
    that already has ``M`` can pass it in and get the same number the model computes.
    """
    t_centuries = _centuries("equation_of_centre", jd)
    mean_anomaly = (
        sun_mean_anomaly(jd)
        if mean_anomaly_degrees is None
        else _angle_degrees(
            _finite("equation_of_centre.mean_anomaly_degrees", mean_anomaly_degrees)
        )
    )
    m_radians = _radians(mean_anomaly)
    first = _horner(t_centuries, _CENTRE_FIRST_DEGREES)
    second = _horner(t_centuries, _CENTRE_SECOND_DEGREES)
    third = _term(_CENTRE_THIRD_DEGREES, precision.sinf(_THREE * m_radians))
    return precision.f32(
        _total(
            _term(first, precision.sinf(m_radians)),
            _term(second, precision.sinf(_TWO * m_radians)),
            third,
        )
    )


# ---------------------------------------------------------------------------
# Longitude, distance, and the two positions the app draws
# ---------------------------------------------------------------------------


def sun_true_anomaly(jd: float) -> float:
    """Return the Sun's true anomaly ``nu = M + C`` at Julian date *jd*, in [0, 360).

    Angle past perihelion in the *true* orbit, which is what the distance formula
    needs; 0 at perihelion (early January) and 180 at aphelion (early July).
    """
    mean_anomaly = sun_mean_anomaly(jd)
    return _angle_degrees(mean_anomaly + equation_of_centre(jd, mean_anomaly))


def sun_true_longitude(jd: float) -> float:
    """Return the Sun's true (geometric) ecliptic longitude ``L0 + C``, in [0, 360).

    Of the mean equinox of the date, in the ecliptic plane: the place the Sun would
    be with no aberration and no nutation, and therefore the longitude
    :func:`sun_geocentric_position` puts it at.
    """
    return _angle_degrees(sun_mean_longitude(jd) + equation_of_centre(jd))


def lunar_node_longitude_degrees(jd: float) -> float:
    """Return the longitude of the Moon's ascending node ``Omega`` at *jd*, in [0, 360).

    The argument of the Sun's nutation term: it runs backwards through the zodiac in
    18.6 years (1934.136 deg/century), which is why the Sun's aberration-corrected
    longitude wobbles on that period rather than the annual one.
    """
    node_centuries = _centuries("lunar_node_longitude_degrees", jd)
    return _angle_degrees(_horner(node_centuries, _NODE_LONGITUDE_DEGREES))


def nutation_aberration_degrees(jd: float) -> float:
    """Return the signed degrees that turn the true longitude into the apparent one.

    ``-(0.00569 + 0.00479 sin(Omega))``: the constant of aberration plus the largest
    nutation term.  Always negative (the apparent Sun is ahead of the geometric one in
    longitude), and its magnitude runs 0.0009 to 0.0105 degrees over the 18.6-year
    node cycle -- 3 to 38 arcsec, against the 20.5 arcsec a fixed aberration would be.
    """
    node_radians = _radians(lunar_node_longitude_degrees(jd))
    variable = _term(NUTATION_AMPLITUDE_DEGREES, precision.sinf(node_radians))
    return precision.f32(-_total(ABERRATION_CONSTANT_DEGREES, variable))


def sun_apparent_longitude(jd: float) -> float:
    """Return the Sun's apparent ecliptic longitude at Julian date *jd*, in [0, 360).

    :func:`sun_true_longitude` plus :func:`nutation_aberration_degrees`, the longitude
    an observer actually sees and the one the twilight and sunrise maths must use.
    """
    return _angle_degrees(sun_true_longitude(jd) + nutation_aberration_degrees(jd))


def sun_distance_au(jd: float) -> float:
    """Return the Earth-Sun distance at Julian date *jd*, in astronomical units.

    The conic form ``a (1 - e^2) / (1 + e cos nu)``, which is the same ellipse as
    ``a (1 - e cos E)`` and, unlike the look-alike ``a (1 - e cos C)``, reaches
    0.9833 AU at perihelion and 1.0167 at aphelion instead of sitting at perihelion
    all year.  Worst against the DE421 geocentric distance over 1950-2050 is 7.9e-5 AU
    (:func:`tests.test_sun` measures it), which is the planetary perturbation the
    truncated series does not carry.
    """
    eccentricity = orbit_eccentricity(jd)
    cos_anomaly = precision.cosf(_radians(sun_true_anomaly(jd)))
    numerator = _term(SUN_SEMI_MAJOR_AXIS_AU, _total(1.0, -_term(eccentricity, eccentricity)))
    denominator = _total(1.0, _term(eccentricity, cos_anomaly))
    return precision.f32(numerator / denominator)


def sun_apparent_ecliptic_position(jd: float) -> tuple[float, float, float]:
    """Return ``(longitude_degrees, latitude_degrees, distance_au)`` of the apparent Sun.

    The ecliptic-frame form of :func:`sun_apparent_position`, for the callers that
    want the longitude itself.  The latitude is 0.0 by construction: a truncated
    two-body ellipse lies exactly in the ecliptic plane, so the model has no solar
    latitude to report (the real one is under 1 arcsec).
    """
    return (
        sun_apparent_longitude(jd),
        precision.f32(0.0),
        sun_distance_au(jd),
    )


def _ecliptic_unit_vector(longitude_degrees: float) -> tuple[float, float, float]:
    """Return the ecliptic-frame unit vector for an ecliptic longitude, latitude 0."""
    longitude_radians = _radians(longitude_degrees)
    return (
        precision.cosf(longitude_radians),
        precision.sinf(longitude_radians),
        precision.f32(0.0),
    )


def sun_geocentric_position(jd: float) -> tuple[float, float]:
    """Return ``(ra_hours, dec_degrees)`` of the geometric Sun at Julian date *jd*.

    The true longitude rotated into equatorial coordinates of date by
    :func:`skymodel.coordinates.radec_from_vector` -- the model's one ecliptic to
    equatorial path, so the Sun shares the obliquity the rest of the model uses.
    Aberration and nutation are *not* applied; compare with
    ``oracle.skyfield_radec("sun", jd, aberration=False)``.
    """
    return coordinates.radec_from_vector(
        *_ecliptic_unit_vector(sun_true_longitude(jd)),
        jd,
    )


def sun_apparent_position(jd: float) -> tuple[float, float, float]:
    """Return ``(ra_hours, dec_degrees, distance_au)`` of the apparent Sun at *jd*.

    The position the app draws and the one the twilight gradient is driven from: the
    apparent longitude through the same :func:`skymodel.coordinates.radec_from_vector`
    as the geocentric position, plus :func:`sun_distance_au`.  The difference from
    :func:`sun_geocentric_position` is exactly
    :func:`nutation_aberration_degrees` -- both sit at ecliptic latitude 0, so an
    ecliptic-longitude shift of that size *is* their separation.
    """
    ra_hours, dec_degrees = coordinates.radec_from_vector(
        *_ecliptic_unit_vector(sun_apparent_longitude(jd)),
        jd,
    )
    return (ra_hours, dec_degrees, sun_distance_au(jd))


