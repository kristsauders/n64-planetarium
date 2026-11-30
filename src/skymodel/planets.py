"""Keplerian planets: a linear element table and the two-body model built on it.

docs/PLAN.md picks "Keplerian elements or truncated VSOP87" for the planets and this
is the cheap half of that choice: nine bodies (the eight planets plus the Earth, which
the model needs as the origin of every geocentric place) described by six elements
each, every element a straight line ``value + rate * T`` in Julian centuries from
J2000.  One Kepler solve plus one rotation per body per frame is what the VR4300 can
afford next to ~9,000 star points and the Sun and Moon series.

The table is the Standish/JPL "approximate elements" construction: for each body the
osculating elements of its **heliocentric ecliptic** state vector (DE421 position and
velocity minus the Sun's, rotated from the ICRS frame into the mean ecliptic and
equinox of J2000 through ``23.439291``) fitted with a straight line over the window
2415020.5--2469807.5 (1900-01-01 to 2050-01-01), the values reported at J2000.  The
fitter is what produced :data:`KEPLERIAN_ELEMENTS` -- no element was copied from a
printed table -- and the numbers land on the published Standish set to a few units of
the last printed digit (Mercury ``a`` 0.38709837 vs 0.38709927, ``L`` rate
149472.6747 vs 149472.6741 deg/century), which is the fit's own scatter rather than a
different ephemeris.

Every angle is referred to the **mean ecliptic and equinox of J2000**, and the outer
five rows are the planet **barycenters**, which is what DE421 publishes for them and
what a planet's own ephemeris day counts.  Earth's inclination to the ecliptic is
0.0042 degrees, so its node longitude is numerically meaningless on its own (the fit
hands back 229.49 deg and a large rate); only the sum
``longitude_of_perihelion`` -- which is what the forward rotation uses -- is
determined, and the Earth row reproduces the Earth's own place to 0.023 degrees.

Measured against DE421 over 1900-2050 (15-day sampling, ``tests/test_planets.py``),
the geocentric place error is:

.. code-block:: none

    Mercury 0.0401 deg   Venus 0.0664   Mars 0.0566   Jupiter 0.1619
    Saturn  0.1596 deg   Uranus 0.0796  Neptune 0.1821  Pluto 0.1871

so the Keplerian model is honest to about 0.2 degrees, ten times the star budget:
a straight line cannot carry the Jupiter-Saturn inequality or Pluto's 366-year node
turn, and it is the *outer* planets that pay for it.  That is still far better than
the arcminute dots the renderer draws, and it is what a per-frame model costs.  The
ticket's own budget -- 0.5 degrees per body, per instant, against Skyfield's apparent
place of date -- is asserted in ``tests/test_oracle_planets.py``, whose worst is
0.183 degrees (Pluto) and 0.174 (Neptune).

What the model leaves out, in the order it matters:

* **light time** -- deliberately not corrected (see the note on
  :func:`heliocentric_state_vector`), worth at most 0.019 deg (68 arcsec, Mars at
  opposition; Venus 0.018, Mercury 0.011, and under 0.004 deg from Jupiter outward),
  because it is the body's own motion during the light travel that the correction
  removes -- see ``test_light_time_is_the_step_the_model_omits``;
* **annual aberration** -- at most the constant of aberration, 20.5 arcsec, the same
  term the Sun module applies to the Sun and no body module applies to anything else;
* **the planet's own topocentric parallax** -- :func:`planet_altaz` converts an
  RA/Dec, which assumes the body is at infinite distance, so a near planet is
  displaced by its own parallax (Mercury at 0.55 AU: 2.4 arcsec);
* **nutation** (9 arcsec) and the difference between this model's precession and the
  IAU 2006 one, both shared with the rest of the model.

Precision follows :mod:`skymodel.precision`: ``T`` and the element lines are doubles
(a float32 ``T`` at 2050 costs 4e-8 centuries, which is 1e-5 deg of mean longitude),
while the Kepler solve, the orbital-plane rotation and the horizon conversion are
float32 with ``precision.sinf``/``cosf``/``atan2f``/``sqrtf`` so the C port computes
exactly what this module reports.
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, NamedTuple

from skymodel import coordinates, precision, timeutils

if TYPE_CHECKING:  # annotations only: the helpers accept any site with the two angles
    from skymodel.observer import Observer

__all__ = [
    "BODY_NAMES",
    "ELEMENT_ORDER",
    "ELEMENT_WINDOW_JD",
    "KEPLERIAN_ELEMENTS",
    "KEPLER_CONVERGENCE_RADIANS",
    "KEPLER_MAX_ITERATIONS",
    "MU_SUN_AU3_PER_DAY2",
    "elements_at",
    "geocentric_state_vector",
    "heliocentric_state_vector",
    "kepler_eccentric_anomaly",
    "planet_altaz",
    "planet_geocentric_radec",
]

#: Bodies in :data:`KEPLERIAN_ELEMENTS`.  The Earth is in the table because every
#: geocentric place is a subtraction of the Earth's own heliocentric vector.
BODY_NAMES = (
    "mercury",
    "venus",
    "earth",
    "mars",
    "jupiter",
    "saturn",
    "uranus",
    "neptune",
    "pluto",
)

#: The six element slots of every :data:`KEPLERIAN_ELEMENTS` row, in table order.
ELEMENT_ORDER = (
    "semi_major_axis_au",
    "eccentricity",
    "inclination_degrees",
    "mean_longitude_degrees",
    "longitude_of_perihelion_degrees",
    "longitude_of_ascending_node_degrees",
)

#: Julian dates the fitted lines are valid between, inclusive: 1900-01-01 to
#: 2050-01-01.  Outside them :func:`elements_at` refuses instead of extrapolating a
#: straight line that was never fitted there (the DE421 kernel the fit used stops at
#: 2053-10-09 and starts at 1899-07-29).
ELEMENT_WINDOW_JD = (2415020.5, 2469807.5)

#: The Sun's gravitational parameter as DE421 uses it, in AU^3/day^2: the mean motion
#: ``sqrt(MU / a^3)`` of :func:`heliocentric_state_vector`'s velocity comes from here.
MU_SUN_AU3_PER_DAY2 = 0.00029591220828572624

#: Newton's Kepler solve stops when ``|E - e sin E - M|`` falls under this many
#: radians, and it does so in fewer than :data:`KEPLER_MAX_ITERATIONS` steps for every
#: eccentricity in the table (the largest is Pluto's 0.2498).
KEPLER_CONVERGENCE_RADIANS = 1e-6
KEPLER_MAX_ITERATIONS = 10

# Fitted heliocentric ecliptic elements, referred to the mean ecliptic and equinox of
# J2000; each entry is the (value at J2000, rate per Julian century) pair the C port
# pastes as a static array.  Rows follow ELEMENT_ORDER.
KEPLERIAN_ELEMENTS = {
    "mercury": (
        (0.3870983712730707, 5.104530623247079e-09),
        (0.20563183600831983, 2.0434670720561815e-05),
        (7.004977778156523, -0.0059514094860876705),
        (252.2508837506466, 149472.67466227623),
        (77.4560938409426, 0.15881153082801283),
        (48.330891360438464, -0.12537795845918784),
    ),
    "venus": (
        (0.7233315812945533, 1.0686633681597816e-08),
        (0.006771889110340172, -4.7922570738655765e-05),
        (3.3946495266994736, -0.0008399475695483056),
        (181.98001898365328, 58517.8170462006),
        (131.56534225613277, 0.005585115540458718),
        (76.68001036154583, -0.2780547795949672),
    ),
    "earth": (
        (1.000004896554371, -3.810900655740083e-07),
        (0.0167152584298554, -4.316191406686366e-05),
        (0.0041741720685646265, -0.006035953381410252),
        (100.46425027841178, 35999.37163029628),
        (102.93742725396754, 0.32162382458825245),
        (229.48724033791495, -11079.76880601605),
    ),
    "mars": (
        (1.5236797492516954, 3.611826464432356e-07),
        (0.09339976834636228, 9.078395080949827e-05),
        (1.8497146970707181, -0.008141710369614879),
        (355.446499329435, 19140.30151169809),
        (336.0587068234489, 0.4431710289553445),
        (49.55843698541858, -0.2944718119807792),
    ),
    "jupiter": (
        (5.2078641287793195, 2.7461647411062135e-05),
        (0.04838433120426653, -6.966414646758347e-05),
        (1.3042500323620418, -0.001990202996230702),
        (34.39566862701304, 3034.6978360628955),
        (14.744119268593522, 0.295797507929833),
        (100.47828203702292, 0.20786003008285012),
    ),
    "saturn": (
        (9.554556971927365, -0.001558743786046062),
        (0.05409292489316186, -0.00021320660913368164),
        (2.4865323882342736, 0.0023590178335538745),
        (49.9800597225892, 1222.6303697933527),
        (92.62351807127192, -0.14592786339554512),
        (113.659883098052, -0.29553387040208406),
    ),
    "uranus": (
        (19.217217407715285, -0.002520824687974338),
        (0.04728549250484803, 0.000601540667201552),
        (0.7725969242282095, -0.002415032925502878),
        (313.23929702876205, 428.4624153186937),
        (170.59503415083654, -0.6914111418018921),
        (74.00910720060776, 0.012612128108041859),
    ),
    "neptune": (
        (30.11833533148627, 0.0134244053025087),
        (0.00923649758577609, 0.0009715694341807528),
        (1.7700468654546577, 0.0002716902102986108),
        (304.8796045306096, 218.48446911600573),
        (41.98560677276356, -10.024319682342535),
        (131.78499749882792, -0.006259084738166453),
    ),
    "pluto": (
        (39.56388535213736, 0.029421686702141292),
        (0.24977062335986205, 0.00096439866728112),
        (17.14036255032948, -0.0025258865126771357),
        (238.92895701190307, 145.2030151711032),
        (224.1624483742001, 0.46992783713622455),
        (110.30644553451822, -0.003353223235212781),
    ),
}

_TAU_RADIANS = 2.0 * math.pi
_DEGREES_PER_RADIAN = 180.0 / math.pi


class KeplerAnomaly(NamedTuple):
    """The eccentric anomaly of a Kepler orbit, and how the solve got it."""

    eccentric_anomaly_degrees: float
    iterations: int
    residual_radians: float


class HeliocentricState(NamedTuple):
    """Heliocentric ecliptic position and velocity of a body at a Julian date."""

    x_au: float
    y_au: float
    z_au: float
    vx_au_per_day: float
    vy_au_per_day: float
    vz_au_per_day: float
    distance_au: float


class GeocentricState(NamedTuple):
    """Body position relative to the Earth, in the J2000 ecliptic frame."""

    x_au: float
    y_au: float
    z_au: float
    distance_au: float


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _finite(name: str, value: object) -> float:
    """Return *value* as a finite float, naming the argument that broke."""
    if isinstance(value, str):
        raise TypeError(f"planets: {name} must be a number, got the string {value!r}")
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError) as error:
        raise TypeError(f"planets: {name} must be a number, got {value!r}") from error
    if not math.isfinite(number):
        raise ValueError(f"planets: {name} must be finite, got {number!r}")
    return number


def _table(name: str, body: object) -> tuple[tuple[float, float], ...]:
    """Return the element row of *body*, naming the argument that broke."""
    if not isinstance(body, str):
        raise TypeError(f"planets: {name} must be one of {BODY_NAMES}, got {body!r}")
    row = KEPLERIAN_ELEMENTS.get(body)
    if row is None:
        raise ValueError(f"planets: {name} must be one of {BODY_NAMES}, got {body!r}")
    return row


def _centuries(name: str, jd: float) -> float:
    """Return Julian centuries from J2000 for *jd*, refusing dates outside the window."""
    jd_value = _finite(f"{name}.jd", jd)
    start, stop = ELEMENT_WINDOW_JD
    if not start <= jd_value <= stop:
        raise ValueError(
            f"planets: {name}.jd={jd_value!r} is outside the fitted element window "
            f"{start}..{stop} (1900-01-01..2050-01-01)"
        )
    return timeutils.julian_centuries(jd_value)


def _observer(name: str, value: object) -> Observer:
    """Return *value* as an observing site, naming the argument that broke."""
    latitude = getattr(value, "latitude_degrees", None)
    longitude = getattr(value, "longitude_degrees", None)
    if latitude is None or longitude is None:
        raise TypeError(
            f"planets: {name} must supply latitude_degrees and longitude_degrees, got {value!r}"
        )
    return value  # type: ignore[return-value]


def _linear(row: tuple[tuple[float, float], ...], index: int, t_centuries: float) -> float:
    """Evaluate element *index* of *row* at *t_centuries*, in double precision."""
    value, rate = row[index]
    return value + rate * t_centuries


def _wrapped_degrees(angle_degrees: float) -> float:
    """Return *angle_degrees* reduced into ``[0, 360)`` as a float32."""
    return precision.f32(timeutils.normalize_deg(angle_degrees))


def _product(*factors: float) -> float:
    """Multiply in float32, rounding after each factor."""
    result = precision.f32(factors[0])
    for factor in factors[1:]:
        result = precision.f32(result * factor)
    return result


def _sum(*terms: float) -> float:
    """Add in float32, rounding after each term."""
    total = 0.0
    for term in terms:
        total = precision.f32(total + term)
    return total


def _kepler_residual(
    anomaly_radians: float, eccentricity: float, mean_anomaly_radians: float
) -> float:
    """Return ``E - e sin E - M`` in float32, the quantity Newton drives to zero."""
    return precision.f32(
        anomaly_radians
        - _product(eccentricity, precision.sinf(anomaly_radians))
        - mean_anomaly_radians
    )


# ---------------------------------------------------------------------------
# Elements and the Kepler solve
# ---------------------------------------------------------------------------


def elements_at(name: str, jd: float) -> tuple[float, float, float, float, float, float]:
    """Return the six elements of *name* at Julian date *jd*, in :data:`ELEMENT_ORDER`.

    Each element is the fitted straight line ``value + rate * T`` evaluated at
    ``T = (jd - 2451545.0) / 36525`` in double precision -- the angles come back
    wrapped into ``[0, 360)`` as float32, the semi-major axis in AU and the
    eccentricity as they are.  *jd* must lie inside :data:`ELEMENT_WINDOW_JD`,
    because these are fitted lines and not a theory: past the window the line for
    Neptune's perihelion, say, is no longer the planet.

    Raises :exc:`ValueError` naming ``elements_at.jd`` outside the window, and
    :exc:`ValueError` naming the body if a fitted line leaves the physical range
    (``a > 0`` and ``0 <= e < 1``) it was fitted inside.
    """
    row = _table("elements_at.name", name)
    t_centuries = _centuries("elements_at", jd)
    semi_major_axis = _linear(row, 0, t_centuries)
    eccentricity = _linear(row, 1, t_centuries)
    if semi_major_axis <= 0.0:
        raise ValueError(
            f"planets: elements_at: {name} has semi_major_axis_au={semi_major_axis!r} at jd={jd!r}"
        )
    if not 0.0 <= eccentricity < 1.0:
        raise ValueError(
            f"planets: elements_at: {name} has eccentricity={eccentricity!r} at jd={jd!r}"
        )
    return (
        semi_major_axis,
        eccentricity,
        _wrapped_degrees(_linear(row, 2, t_centuries)),
        _wrapped_degrees(_linear(row, 3, t_centuries)),
        _wrapped_degrees(_linear(row, 4, t_centuries)),
        _wrapped_degrees(_linear(row, 5, t_centuries)),
    )


def kepler_eccentric_anomaly(mean_anomaly_degrees: float, eccentricity: float) -> KeplerAnomaly:
    """Solve ``E - e sin E = M`` by Newton's method in float32.

    The start is Meeus' ``E0 = M + e sin M``, then
    ``E <- E - (E - e sin E - M) / (1 - e cos E)`` until
    ``|E - e sin E - M| < ``:data:`KEPLER_CONVERGENCE_RADIANS`, at most
    :data:`KEPLER_MAX_ITERATIONS` corrections.  Every sine, cosine, product and
    difference is rounded to float32, so the C port that copies these four lines
    reaches the same ``E`` bit for bit.

    Worst over ``M`` in ``[0, 360)`` across the table's eccentricities the loop's own
    residual stays under 1.0e-6 rad within 2 corrections, and against the same solve
    in double precision the anomaly it returns agrees to 1.7e-6 rad (Pluto,
    ``e = 0.2498``) -- see tests/test_planets.py.

    Returns the anomaly in degrees as float32 with the iteration count and the
    final residual in radians, so a caller (or a test) can see the convergence
    rather than trust it.
    """
    mean_anomaly_input = _finite(
        "kepler_eccentric_anomaly.mean_anomaly_degrees", mean_anomaly_degrees
    )
    eccentricity_value = _finite("kepler_eccentric_anomaly.eccentricity", eccentricity)
    if not 0.0 <= eccentricity_value < 1.0:
        raise ValueError(
            f"planets: kepler_eccentric_anomaly: eccentricity must satisfy "
            f"0 <= e < 1, got {eccentricity_value!r}"
        )
    mean_anomaly = precision.f32(math.radians(timeutils.normalize_deg(mean_anomaly_input)))
    eccentric = precision.f32(eccentricity_value)
    anomaly = precision.f32(mean_anomaly + _product(eccentric, precision.sinf(mean_anomaly)))
    residual = _kepler_residual(anomaly, eccentric, mean_anomaly)
    iterations = 0
    while abs(residual) >= KEPLER_CONVERGENCE_RADIANS and iterations < KEPLER_MAX_ITERATIONS:
        derivative = precision.f32(1.0 - _product(eccentric, precision.cosf(anomaly)))
        anomaly = precision.f32(anomaly - precision.f32(residual / derivative))
        iterations += 1
        residual = _kepler_residual(anomaly, eccentric, mean_anomaly)
    return KeplerAnomaly(
        eccentric_anomaly_degrees=precision.f32(anomaly * _DEGREES_PER_RADIAN),
        iterations=iterations,
        residual_radians=residual,
    )


# ---------------------------------------------------------------------------
# State vectors
# ---------------------------------------------------------------------------


def _orbital_rotation(
    inclination_degrees: float,
    perihelion_degrees: float,
    node_degrees: float,
) -> tuple[tuple[float, float], tuple[float, float], tuple[float, float]]:
    """Return the rows that turn orbital-plane components into ecliptic ones.

    With ``omega = longitude_of_perihelion - longitude_of_ascending_node`` (the
    argument of perihelion) and ``Omega`` the node longitude, the pair
    ``(X, Y)`` measured from the perihelion in the orbital plane becomes

    .. code-block:: none

        x = (cos w cos O - sin w sin O cos i) X + (-sin w cos O - cos w sin O cos i) Y
        y = (cos w sin O + sin w cos O cos i) X + (-sin w sin O + cos w cos O cos i) Y
        z = (sin w sin i)                   X + ( cos w sin i)                   Y

    which is the ecliptic-frame form of the usual ``R3(Omega) R1(i) R3(omega)``
    product.  All twelve coefficients are float32.
    """
    argument = precision.f32(
        math.radians(timeutils.normalize_deg(perihelion_degrees - node_degrees))
    )
    node = precision.f32(math.radians(node_degrees))
    inclination = precision.f32(math.radians(inclination_degrees))
    cos_argument, sin_argument = precision.cosf(argument), precision.sinf(argument)
    cos_node, sin_node = precision.cosf(node), precision.sinf(node)
    cos_inclination, sin_inclination = precision.cosf(inclination), precision.sinf(inclination)
    return (
        (
            _sum(
                _product(cos_argument, cos_node),
                -_product(sin_argument, sin_node, cos_inclination),
            ),
            _sum(
                -_product(sin_argument, cos_node),
                -_product(cos_argument, sin_node, cos_inclination),
            ),
        ),
        (
            _sum(
                _product(cos_argument, sin_node),
                _product(sin_argument, cos_node, cos_inclination),
            ),
            _sum(
                -_product(sin_argument, sin_node),
                _product(cos_argument, cos_node, cos_inclination),
            ),
        ),
        (
            _product(sin_argument, sin_inclination),
            _product(cos_argument, sin_inclination),
        ),
    )


def heliocentric_state_vector(name: str, jd: float) -> HeliocentricState:
    """Return the heliocentric ecliptic position and velocity of *name* at *jd*.

    The Kepler solve turns the mean longitude into the eccentric anomaly, the
    anomaly into the orbital-plane pair

    .. code-block:: none

        X = a (cos E - e)        Y = a sqrt(1 - e^2) sin E

    and :func:`_orbital_rotation` puts that pair in the mean ecliptic and equinox of
    J2000 -- the frame the table itself is referred to.  The velocity is the same
    pair differentiated with ``dE/dt = n / (1 - e cos E)`` for the mean motion
    ``n = sqrt(MU_SUN_AU3_PER_DAY2 / a^3)`` in rad/day, so ``(x, y, z)`` is AU from
    the Sun and ``(vx, vy, vz)`` is AU/day; ``distance_au`` is ``|r|``.

    **No light time is applied, and none is wanted here**: this is where the body
    *is*, which is what a subtraction of the Earth needs.  Reading the body where it
    *was* instead -- what a telescope sees -- moves a planet by at most 0.0113 deg
    (40.6 arcsec, Mercury at 1.32 AU, measured over 1900-2050 in
    tests/test_planets.py against DE421 by delaying the body by ``distance / c``);
    for the other seven it is under 0.007 deg, and for the outer planets under
    0.002 deg.  The renderer draws dots of an arcminute, so the correction would buy
    nothing at 60 fps and would need the body's velocity a second time.

    The Earth's own row is in the table because this is the vector every geocentric
    place subtracts; :func:`geocentric_state_vector` of the Earth is therefore the
    zero vector.
    """
    _table("heliocentric_state_vector.name", name)
    semi_major_axis, eccentricity, inclination, mean_longitude, perihelion, node = elements_at(
        name, jd
    )
    solve = kepler_eccentric_anomaly(mean_longitude - perihelion, eccentricity)
    anomaly = precision.f32(math.radians(solve.eccentric_anomaly_degrees))
    sin_anomaly, cos_anomaly = precision.sinf(anomaly), precision.cosf(anomaly)
    eccentric_factor = precision.f32(1.0 - _product(eccentricity, cos_anomaly))
    root_one_minus_e2 = precision.sqrtf(precision.f32(1.0 - eccentricity * eccentricity))
    semi_latus_rectum = _product(semi_major_axis, root_one_minus_e2)
    x_plane = _product(semi_major_axis, precision.f32(cos_anomaly - eccentricity))
    y_plane = _product(semi_latus_rectum, sin_anomaly)
    mean_motion = precision.f32(math.sqrt(MU_SUN_AU3_PER_DAY2 / (semi_major_axis**3)))
    anomaly_rate = precision.f32(mean_motion / eccentric_factor)
    x_dot = -_product(semi_major_axis, sin_anomaly, anomaly_rate)
    y_dot = _product(semi_latus_rectum, cos_anomaly, anomaly_rate)
    row_x, row_y, row_z = _orbital_rotation(inclination, perihelion, node)
    x = _sum(_product(row_x[0], x_plane), _product(row_x[1], y_plane))
    y = _sum(_product(row_y[0], x_plane), _product(row_y[1], y_plane))
    z = _sum(_product(row_z[0], x_plane), _product(row_z[1], y_plane))
    vx = _sum(_product(row_x[0], x_dot), _product(row_x[1], y_dot))
    vy = _sum(_product(row_y[0], x_dot), _product(row_y[1], y_dot))
    vz = _sum(_product(row_z[0], x_dot), _product(row_z[1], y_dot))
    return HeliocentricState(
        x_au=x,
        y_au=y,
        z_au=z,
        vx_au_per_day=vx,
        vy_au_per_day=vy,
        vz_au_per_day=vz,
        distance_au=precision.sqrtf(_sum(x * x, y * y, z * z)),
    )


def geocentric_state_vector(name: str, jd: float) -> GeocentricState:
    """Return *name* relative to the Earth, in the J2000 ecliptic frame.

    The Earth's own :func:`heliocentric_state_vector` is subtracted from the body's,
    both evaluated at the same *jd* and both from the same table: the difference is
    the geocentric vector, and the frame never has to be changed to take it.

    No light time is applied to either vector (see
    :func:`heliocentric_state_vector`), so this is the geometric direction to where
    the body is now.
    """
    _table("geocentric_state_vector.name", name)
    target = heliocentric_state_vector(name, jd)
    origin = heliocentric_state_vector("earth", jd)
    x = precision.f32(target.x_au - origin.x_au)
    y = precision.f32(target.y_au - origin.y_au)
    z = precision.f32(target.z_au - origin.z_au)
    return GeocentricState(
        x_au=x,
        y_au=y,
        z_au=z,
        distance_au=precision.sqrtf(_sum(x * x, y * y, z * z)),
    )


# ---------------------------------------------------------------------------
# Places
# ---------------------------------------------------------------------------


def planet_geocentric_radec(name: str, jd: float) -> tuple[float, float, float]:
    """Return ``(ra_hours, dec_degrees, distance_au)`` of *name* as seen from the Earth.

    :func:`geocentric_state_vector` is scaled to a unit vector (so the float32
    sines and cosines see numbers of order 1 whether the body is 0.27 AU or 48 AU
    away), turned from the J2000 ecliptic into the J2000 equator through
    :data:`skymodel.coordinates.OBLIQUITY_AT_J2000_DEGREES` -- the obliquity the
    table's frame was cut with, not the obliquity of the date -- and handed to
    :func:`skymodel.coordinates.precess`, which carries it to the equator and
    equinox of *jd*.  The result is directly comparable with Skyfield's
    ``radec(epoch='date')``.

    The rotation is about the x axis, the shared equinox line:

    .. code-block:: none

        x_equatorial = x
        y_equatorial = y cos(eps_2000) - z sin(eps_2000)
        z_equatorial = y sin(eps_2000) + z cos(eps_2000)

    and the RA/Dec pair comes from ``atan2`` of the turned vector, so the quadrant
    is right for every body.  ``distance_au`` is the geocentric distance, which is
    what a renderer needs for its dot size and what a parallax argument would need.

    No annual aberration (at most 20.5 arcsec) and no light time (at most 68 arcsec,
    Mars at opposition, 65 arcsec Venus, 41 arcsec Mercury, and 12 arcsec or less from
    Jupiter outward) is applied: the place is the geometric one, of date.
    """
    jd_value = _finite("planet_geocentric_radec.jd", jd)
    state = geocentric_state_vector(name, jd_value)
    if state.distance_au == 0.0:
        raise ValueError(
            f"planets: planet_geocentric_radec: {name} has no direction from the Earth "
            f"at jd={jd_value!r} (distance 0)"
        )
    inverse_distance = precision.f32(1.0 / state.distance_au)
    x = _product(state.x_au, inverse_distance)
    y = _product(state.y_au, inverse_distance)
    z = _product(state.z_au, inverse_distance)
    obliquity = precision.f32(math.radians(coordinates.OBLIQUITY_AT_J2000_DEGREES))
    sin_obliquity, cos_obliquity = precision.sinf(obliquity), precision.cosf(obliquity)
    y_equatorial = _sum(_product(y, cos_obliquity), -_product(z, sin_obliquity))
    z_equatorial = _sum(_product(y, sin_obliquity), _product(z, cos_obliquity))
    ra_hours = precision.f32(
        math.degrees(precision.atan2f(y_equatorial, x)) / coordinates.DEGREES_PER_HOUR
    )
    horizontal = precision.sqrtf(_sum(x * x, y_equatorial * y_equatorial))
    dec_degrees = precision.f32(math.degrees(precision.atan2f(z_equatorial, horizontal)))
    ra_of_date, dec_of_date = coordinates.precess(
        timeutils.normalize_hours(ra_hours), dec_degrees, jd_value
    )
    return ra_of_date, dec_of_date, state.distance_au


def planet_altaz(name: str, jd: float, observer: Observer) -> tuple[float, float, float]:
    """Return ``(altitude_degrees, azimuth_degrees, distance_au)`` of *name* at *observer*.

    :func:`planet_geocentric_radec` turned into the horizon frame by
    :func:`skymodel.coordinates.altaz_from_equatorial` at the model's own sidereal
    time (:func:`skymodel.timeutils.gmst_hours` plus the observer's longitude) --
    the same topocentric path the stars, the Sun and the Moon use, so one horizon
    maths serves the whole sky.

    Azimuth is north through east, as everywhere in this model.  No refraction is
    applied, and the conversion carries no parallax: it assumes the body is at
    infinite distance, so a nearby planet sits up to a couple of arcsec higher than
    an observer at *observer* actually sees it (Mercury at 0.55 AU: 2.4 arcsec), on
    top of the 0.2 deg the Keplerian table itself carries.
    """
    jd_value = _finite("planet_altaz.jd", jd)
    site = _observer("planet_altaz.observer", observer)
    ra_hours, dec_degrees, distance_au = planet_geocentric_radec(name, jd_value)
    sidereal_hours = timeutils.lst_hours(
        timeutils.gmst_hours(jd_value),
        site.longitude_degrees,
    )
    altitude, azimuth = coordinates.altaz_from_equatorial(
        ra_hours,
        dec_degrees,
        sidereal_hours,
        site.latitude_degrees,
    )
    return altitude, azimuth, distance_au
