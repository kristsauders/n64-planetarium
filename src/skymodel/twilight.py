"""Twilight classification: the Sun's altitude ladder (docs/PLAN.md steps 4-5).

The render code never asks "what time is it", it asks "how dark is the sky".  One
altitude -- the apparent Sun's height above Beacon's horizon -- answers that, and
this module turns it into the five classes docs/PLAN.md step 5 fades its gradient
through::

    night  ->  astronomical  ->  nautical  ->  civil  ->  day
      |            |               |            |         |
   alt < -18    -18..-12        -12..-6      -6..-0.8333  >= -0.8333

Each class owns the half-open band that starts at its own limit and ends at the
next one up, so a Sun exactly on a limit belongs to the brighter class and there is
no band that two classes both claim.  :func:`twilight_class` is the threshold table
and nothing else; :func:`twilight_class_at` is that table applied to the model's Sun
(:mod:`skymodel.sun`) at the model's horizon (:func:`skymodel.coordinates
.altaz_from_equatorial` at the caller's :class:`skymodel.observer.Observer`);
:func:`twilight_boundaries` walks a whole UTC day and reports the instants at which
the ladder is crossed, which is what the step-5 gradient ramps between.

The -0.8333° convention, and why a model with no atmosphere still uses it
--------------------------------------------------------------------------------

The line between civil twilight and day is not "the centre of the Sun crosses the
horizon" but the United States Naval Observatory definition Skyfield also uses: the
Sun is up when its centre reaches **-0.8333°**, because

.. code-block:: none

    16'  the Sun's angular radius: the upper limb appears on the horizon
         while the centre is still 16 arcmin below it
    34'  average atmospheric refraction at the horizon: the whole image is lifted
         by about this much, so the centre can be 34' geometrically below the
         horizon and still be seen

    50' = 0.8333 deg  the two together

The number is therefore a **classification threshold**, not a correction applied to
a position.  This model has no atmosphere and no solar semidiameter (docs/PLAN.md,
PRD "Out of scope") and its altitudes are the geometric ones
:mod:`skymodel.coordinates` produces, so the 34 arcmin is deliberately *not* baked
into the altitude: the model compares its geometric altitude against -0.8333° exactly
as Skyfield's ``almanac.sunrise_sunset`` and ``almanac.dark_twilight_day`` compare
their geometric (unrefracted ``altaz()``) altitudes against the same four numbers.
What the convention is doing here is putting the *class boundary* where an observer
with an atmosphere and a disk of a Sun would see it, rather than pretending the
model has an atmosphere.  The cost, measured in tests/test_twilight.py rather than
quoted: the model's own Sun sits up to ~50 arcsec from Skyfield's geometric one
(the truncated Meeus place, and the topocentric parallax the horizon conversion does
not carry), so a class can flip when the true Sun is within about a hundredth of a
degree of a limit -- 4 minutes of a Beacon winter dawn.

Everything else the model leaves out is smaller than that: nutation (the model applies
the Sun's largest term and nothing else), the DUT1 = 0.0 sidereal-time policy
(:mod:`skymodel.timeutils`), and the 9 arcsec of stellar nutation this module never
touches because it only ever asks about the Sun.

Precision: :func:`sun_altitude` inherits :mod:`skymodel.coordinates`' single-precision
horizon maths (the altitude it returns is a float32, the same number the console
would compare against its own copy of the thresholds), while the Julian dates of
:func:`twilight_boundaries` stay doubles, as :mod:`skymodel.timeutils` requires.  The
thresholds are plain double constants: float32 would move -0.8333 by 1e-7 degrees,
which is nothing against the arcminute convention above, but the C port is expected to
write the same literals as ``float`` constants and compare with ``>=``.
"""

from __future__ import annotations

import math
from datetime import UTC, date, datetime
from typing import TYPE_CHECKING, NamedTuple

from skymodel import coordinates, sun, timeutils

if TYPE_CHECKING:
    from skymodel.observer import Observer

__all__ = [
    "ASTRONOMICAL",
    "ASTRONOMICAL_LIMIT",
    "CIVIL",
    "CIVIL_LIMIT",
    "DAY",
    "HORIZON_DEG",
    "LADDER",
    "NAUTICAL",
    "NAUTICAL_LIMIT",
    "NIGHT",
    "TwilightBoundary",
    "sun_altitude",
    "twilight_boundaries",
    "twilight_class",
    "twilight_class_at",
]

#: Dark of night: the Sun is below astronomical twilight, so the sky is as dark as it
#: gets at that site and every catalog star that rises is visible.
NIGHT = "night"

#: Astronomical twilight: Sun below -12°, above -18°.  The faintest objects an
#: astronomer plans around are already gone.
ASTRONOMICAL = "astronomical"

#: Nautical twilight: Sun below -6°, above -12°.  The horizon is still distinguishable.
NAUTICAL = "nautical"

#: Civil twilight: Sun below the -0.8333° day line, above -6°.  Outdoors you can still
#: make out the landscape without a lamp.
CIVIL = "civil"

#: Day: the Sun's centre is at or above -0.8333°, so the disk is up.
DAY = "day"

#: The five classes in the order the Sun's altitude climbs through them.  Step 5's
#: gradient is built on this order; a class name is only ever adjacent to its neighbour
#: in this tuple.
LADDER = (NIGHT, ASTRONOMICAL, NAUTICAL, CIVIL, DAY)

#: Day/civil limit, degrees: 50 arcmin = the Sun's 16' semidiameter plus 34' of average
#: horizon refraction, applied as a threshold rather than as a refraction (see the
#: module docstring).
HORIZON_DEG = -0.8333

#: Civil/nautical limit, degrees.
CIVIL_LIMIT = -6.0

#: Nautical/astronomical limit, degrees.
NAUTICAL_LIMIT = -12.0

#: Astronomical/night limit, degrees.
ASTRONOMICAL_LIMIT = -18.0

# Each class from NIGHT upwards owns the altitude band that starts at its own limit;
# NIGHT has no limit of its own, because its band is open downwards.  A transition's
# limit is the limit of whichever of its two classes is higher on LADDER.
_CLASS_LIMITS = {
    ASTRONOMICAL: ASTRONOMICAL_LIMIT,
    NAUTICAL: NAUTICAL_LIMIT,
    CIVIL: CIVIL_LIMIT,
    DAY: HORIZON_DEG,
}

#: How finely :func:`twilight_boundaries` samples the day: one minute.  At Beacon's
#: horizon on 2026-11-29 the Sun's altitude changes by 0.165 deg/minute, so a rung of the
#: ladder (6 deg wide) lasts ~40 minutes and cannot be stepped over; only a site and date
#: where the Sun grazes a limit tangentially can hide a rung for less than this step.
_SCAN_STEP_DAYS = 1.0 / 1440.0

#: Bisection steps refining a scanned transition (:data:`_SCAN_STEP_DAYS` / 2**steps).
_BISECTION_STEPS = 24


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _finite(name: str, value: object) -> float:
    """Return *value* as a finite float, naming the argument that broke."""
    if isinstance(value, str):
        raise TypeError(f"twilight: {name} must be a number, got the string {value!r}")
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError) as exc:
        raise TypeError(f"twilight: {name} must be a number, got {value!r}") from exc
    if not math.isfinite(number):
        raise ValueError(f"twilight: {name} must be finite, got {number!r}")
    return number


def _observer(name: str, value: object) -> Observer:
    """Return *value* as an observing site, naming the argument that broke.

    Checked by the two attributes the horizon maths needs rather than by
    ``isinstance``, so a test site or a C-port mirror object with the same fields
    works; anything that cannot supply a latitude and a longitude cannot.
    """
    latitude = getattr(value, "latitude_degrees", None)
    longitude = getattr(value, "longitude_degrees", None)
    if latitude is None or longitude is None:
        raise TypeError(
            f"twilight: {name} must be an skymodel.observer.Observer (it needs "
            f"latitude_degrees and longitude_degrees), got {value!r}"
        )
    return value


def _index(twilight_class_name: str) -> int:
    """Return the position of a class on :data:`LADDER`, naming a bad one."""
    try:
        return LADDER.index(twilight_class_name)
    except ValueError as exc:
        raise ValueError(
            f"twilight: unknown twilight class {twilight_class_name!r}; "
            f"the classes are {LADDER}"
        ) from exc


# ---------------------------------------------------------------------------
# The threshold table
# ---------------------------------------------------------------------------


def twilight_class(sun_altitude_degrees: float) -> str:
    """Return the twilight class of a Sun altitude, in degrees above the horizon.

    The bands are half-open and start at the class's own limit, so a Sun exactly on a
    limit belongs to the **brighter** class and no altitude belongs to two classes:

    .. code-block:: none

        alt >= -0.8333      DAY
        -6      <= alt < -0.8333   CIVIL
        -12     <= alt < -6        NAUTICAL
        -18     <= alt < -12       ASTRONOMICAL
        alt < -18         NIGHT

    *sun_altitude_degrees* is a geometric (unrefracted) altitude, which is what
    :func:`sun_altitude` and :mod:`skymodel.coordinates` produce, and the day limit is
    the -0.8333° convention described in the module docstring: a threshold that stands
    in for the Sun's radius and the atmosphere's refraction, not a refraction added to
    the altitude.
    """
    altitude = _finite("twilight_class.sun_altitude_degrees", sun_altitude_degrees)
    if altitude >= HORIZON_DEG:
        return DAY
    if altitude >= CIVIL_LIMIT:
        return CIVIL
    if altitude >= NAUTICAL_LIMIT:
        return NAUTICAL
    if altitude >= ASTRONOMICAL_LIMIT:
        return ASTRONOMICAL
    return NIGHT


# ---------------------------------------------------------------------------
# The Sun's altitude, and the class it implies
# ---------------------------------------------------------------------------


def sun_altitude(jd: float, observer: Observer) -> float:
    """Return the geometric altitude of the apparent Sun at *jd*, degrees.

    :func:`skymodel.sun.sun_apparent_position` (the aberration-and-nutation-corrected
    place, because the Sun's apparent disk is what an observer classifies) rotated into
    the horizon frame of *observer* by :func:`skymodel.coordinates
    .altaz_from_equatorial` with :func:`skymodel.timeutils.lst_hours` -- the same
    topocentric path the stars use, at the model's own sidereal time.

    No refraction is applied, and no solar semidiameter: the altitude is the geometric
    one, in float32 like the rest of the horizon maths.  Against Skyfield's unrefracted
    topocentric Sun altitude the worst over the samples in tests/test_twilight.py is
    0.0091 deg (33 arcsec), which is the truncated Meeus
    place plus the Sun's ~8.8 arcsec of topocentric parallax that an RA/Dec-to-horizon
    conversion cannot have (it assumes the body is at infinite distance).
    """
    jd_value = _finite("sun_altitude.jd", jd)
    site = _observer("sun_altitude.observer", observer)
    ra_hours, dec_degrees, _distance = sun.sun_apparent_position(jd_value)
    sidereal_hours = timeutils.lst_hours(
        timeutils.gmst_hours(jd_value),
        site.longitude_degrees,
    )
    altitude, _azimuth = coordinates.altaz_from_equatorial(
        ra_hours,
        dec_degrees,
        sidereal_hours,
        site.latitude_degrees,
    )
    return altitude


def twilight_class_at(jd: float, observer: Observer) -> str:
    """Return the twilight class at Julian date *jd* as *observer* sees it.

    :func:`twilight_class` of :func:`sun_altitude`: the model's Sun, the model's
    horizon, the model's thresholds.  *jd* is the model's UT1 Julian date
    (:func:`skymodel.timeutils.julian_date_from_utc` of a UTC instant, under the
    ``DUT1 = 0.0`` policy).
    """
    return twilight_class(sun_altitude(jd, observer))


# ---------------------------------------------------------------------------
# The ladder across a UTC day
# ---------------------------------------------------------------------------


class TwilightBoundary(NamedTuple):
    """One crossing of a rung of :data:`LADDER`, refined to the second.

    * ``from_class`` / ``to_class`` -- the classes on either side of the crossing, in
      the order the day meets them: on the way up ``NIGHT -> ASTRONOMICAL``, on the way
      down the same boundary reads ``ASTRONOMICAL -> NIGHT``.
    * ``jd`` -- the model's UT1 Julian date at which the Sun's altitude crosses the
      limit the two classes share, found by bisection (:data:`_BISECTION_STEPS` steps
      from a one-minute bracket, i.e. to a few milliseconds of time).
    """

    from_class: str
    to_class: str
    jd: float


def _limit_between(from_class: str, to_class: str) -> float:
    """Return the altitude limit a transition between two classes crossed.

    The limit always belongs to whichever class is higher on :data:`LADDER`: climbing
    from night into astronomical twilight crosses the astronomical limit, and falling
    back into night crosses that same limit on the way down.
    """
    higher = from_class if _index(from_class) > _index(to_class) else to_class
    if higher not in _CLASS_LIMITS:  # NIGHT is never the higher class of a pair
        raise ValueError(
            f"twilight: cannot find the limit between {from_class!r} and {to_class!r}"
        )
    return _CLASS_LIMITS[higher]


def _refine_limit_crossing(
    start_jd: float,
    end_jd: float,
    limit_degrees: float,
    site: Observer,
) -> float:
    """Bisect a bracket whose endpoints are on opposite sides of *limit_degrees*."""
    low, high = start_jd, end_jd
    low_is_above = sun_altitude(low, site) >= limit_degrees
    for _ in range(_BISECTION_STEPS):
        middle = (low + high) * 0.5
        above = sun_altitude(middle, site) >= limit_degrees
        if above == low_is_above:
            low = middle
        else:
            high = middle
    return (low + high) * 0.5


def _day_start_jd(utc_date: object) -> float:
    """Return the Julian date of 00:00 UTC on the calendar day of *utc_date*.

    A :class:`datetime.date` is that day; a :class:`datetime.datetime` is read as UTC
    (a naive one) or converted to UTC (an aware one) and then reduced to its day, so
    the window is always a whole UTC day rather than a local one.
    """
    if isinstance(utc_date, datetime):
        moment = utc_date.astimezone(UTC) if utc_date.tzinfo is not None else utc_date
        day = moment.date()
    elif isinstance(utc_date, date):
        day = utc_date
    else:
        raise TypeError(
            "twilight: twilight_boundaries.utc_date must be a datetime.date or a "
            f"datetime.datetime, got {utc_date!r}"
        )
    return timeutils.julian_date_from_utc(
        datetime(day.year, day.month, day.day, tzinfo=UTC)
    )


def twilight_boundaries(utc_date: object, observer: Observer) -> tuple[TwilightBoundary, ...]:
    """Return the ladder crossings of the UTC day of *utc_date*, in time order.

    The tuple is **ordered by increasing** :attr:`TwilightBoundary.jd`, it lies inside
    ``[day 00:00Z, day 24:00Z)``, and every boundary is a crossing between two
    neighbouring rungs of :data:`LADDER`.  For a mid-latitude day that means the whole
    night-to-day-to-night walk in the order the day actually meets it:

    .. code-block:: none

        night -> astronomical -> nautical -> civil -> day
            -> civil -> nautical -> astronomical -> night

    which is the ladder read up and then back down: the rising half is exactly the
    ``night -> astronomical -> nautical -> civil -> day`` sequence docs/PLAN.md step 5
    ramps its gradient along, and the setting half is that sequence reversed.  A day
    that starts already inside a rung (a summer day at Beacon, whose 00:00Z is still
    nautical twilight) reports the crossings it does have; a polar day reports only
    the rungs the Sun actually reaches, and a polar night can return the empty tuple
    because its Sun never climbs off :data:`NIGHT` at all.

    The day is scanned at :data:`_SCAN_STEP_DAYS` (one minute) and each change of class
    is refined by bisection on the limit's altitude, which is accurate to milliseconds
    of time -- far finer than the arcminute convention of :data:`HORIZON_DEG`, and far
    coarser than it needs to be against Skyfield's own crossings, which are the yardstick
    tests/test_twilight.py measures against.
    """
    site = _observer("twilight_boundaries.observer", observer)
    day_start = _day_start_jd(utc_date)
    boundaries: list[TwilightBoundary] = []

    previous_jd = day_start
    previous_class = twilight_class_at(previous_jd, site)
    for step in range(1, int(1.0 / _SCAN_STEP_DAYS) + 1):
        current_jd = day_start + step * _SCAN_STEP_DAYS
        current_class = twilight_class_at(current_jd, site)
        if current_class != previous_class:
            boundaries.append(
                TwilightBoundary(
                    from_class=previous_class,
                    to_class=current_class,
                    jd=_refine_limit_crossing(
                        previous_jd,
                        current_jd,
                        _limit_between(previous_class, current_class),
                        site,
                    ),
                )
            )
        previous_jd, previous_class = current_jd, current_class

    return tuple(boundaries)
