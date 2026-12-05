"""Observer site value object and the BEACON constant (docs/PLAN.md step 1).

One leaf module pins the observing site for the whole model: every body module
takes an :class:`Observer` instead of carrying its own copy of the Beacon
numbers, so the site can only be wrong in one place.  The site is a project
default, not a property of the app: ``BEACON`` is the committed example site, and
changing it here (the C library mirrors it in ``src/sky/observer.c``) or
constructing your own :class:`Observer` renders the sky from your own location.

It imports nothing from the rest of the package except :mod:`skymodel.precision` (which is itself a
leaf), so importing it costs no catalog, no ephemeris and no Skyfield.

Longitude convention — the one ``timeutils.lst_hours`` depends on
``longitude_degrees`` is **east-positive** (AGENTS.md), which is the sign
convention almost all astronomy software and the ``.bsp``/geocentric vectors
use.  Beacon, NY sits at 73.9713° **west**, so it is written ``-73.9713``:
the west half of the globe is the negative half here, and the PLAN.md shorthand
"(41.4897, -73.9713)" is that same east-positive number, not a west-positive one.

Local sidereal time uses it additively, so the sign is not cosmetic::

    lst_hours = gmst_hours + observer.lst_offset_hours
              = gmst_hours + observer.longitude_degrees / 15.0

Beacon's offset is negative (≈ -4.931 h), i.e. the local sky is ~4 h 56 min
*behind* Greenwich: when the vernal point crosses the Greenwich meridian, it
crosses Beacon's meridian 4 h 56 min later.  Flipping the sign moves the whole
sky by ~9.86 h (148°) and puts the star field upside down, so every module that
consumes ``lst_hours`` reads it from here rather than re-deriving it.

The latitude trigonometry is cached on the instance as single-precision values
(see :mod:`skymodel.precision`), which is what the C port precomputes as
``sin_lat``/``cos_lat`` constants for the equatorial → horizontal conversion.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from skymodel import precision

__all__ = ["BEACON", "OBSERVER_NAME", "Observer"]

OBSERVER_NAME = "Beacon, NY"

# Beacon, NY (Maidenhead FN31AL) as given in AGENTS.md and docs/PLAN.md:
# 41.4897° N, 73.9713° W, 60 m above mean sea level.
BEACON_LATITUDE_DEGREES = 41.4897
BEACON_LONGITUDE_DEGREES = -73.9713
BEACON_ELEVATION_M = 60.0

LATITUDE_LIMIT_DEGREES = 90.0
LONGITUDE_LIMIT_DEGREES = 180.0
HOURS_PER_DEGREE = 1.0 / 15.0


def _checked_angle(name: str, value: float, limit: float) -> float:
    """Return *value* as a finite float inside [-limit, limit]."""
    number = float(value)
    if math.isnan(number):
        raise ValueError(f"Observer.{name} is NaN")
    if math.isinf(number):
        raise ValueError(f"Observer.{name} is infinite ({number!r})")
    if number < -limit or number > limit:
        raise ValueError(
            f"Observer.{name} {number!r} is outside "
            f"[-{limit}, {limit}] degrees"
        )
    return number


def _checked_length(name: str, value: float) -> float:
    """Return *value* as a finite float, with no range limit."""
    number = float(value)
    if math.isnan(number):
        raise ValueError(f"Observer.{name} is NaN")
    if math.isinf(number):
        raise ValueError(f"Observer.{name} is infinite ({number!r})")
    return number


@dataclass(frozen=True)
class Observer:
    """A fixed observing site: geodetic latitude, east-positive longitude, height.

    Immutable value object, so it can be shared by every computation and used as
    a dictionary key.  The constructor normalises each input to a plain float
    and rejects NaN, infinities and out-of-range angles rather than letting a
    bad site produce NaN positions far away from the mistake.

    ``sin_lat`` and ``cos_lat`` are computed once here (single precision, like
    the console's ``sinf``/``cosf``) because the horizontal conversion needs
    them for every star, every frame.
    """

    latitude_degrees: float
    longitude_degrees: float
    elevation_m: float = BEACON_ELEVATION_M

    sin_lat: float = field(init=False)
    cos_lat: float = field(init=False)

    def __post_init__(self) -> None:
        latitude = _checked_angle(
            "latitude_degrees", self.latitude_degrees, LATITUDE_LIMIT_DEGREES
        )
        longitude = _checked_angle(
            "longitude_degrees", self.longitude_degrees, LONGITUDE_LIMIT_DEGREES
        )
        elevation = _checked_length("elevation_m", self.elevation_m)

        object.__setattr__(self, "latitude_degrees", latitude)
        object.__setattr__(self, "longitude_degrees", longitude)
        object.__setattr__(self, "elevation_m", elevation)

        latitude_radians = math.radians(latitude)
        object.__setattr__(self, "sin_lat", precision.sinf(latitude_radians))
        object.__setattr__(self, "cos_lat", precision.cosf(latitude_radians))

    @property
    def latitude_radians(self) -> float:
        """Geodetic latitude in radians, negative south of the equator."""
        return math.radians(self.latitude_degrees)

    @property
    def lst_offset_hours(self) -> float:
        """Local sidereal time minus Greenwich sidereal time, in hours.

        East-positive longitude divided by 15°/h: positive east of Greenwich,
        negative (Beacon) west of it.  ``lst_hours`` is
        ``gmst_hours + lst_offset_hours``; keep the sign, do not take the
        absolute value and do not re-apply a west-positive convention.
        """
        return self.longitude_degrees * HOURS_PER_DEGREE

    @property
    def in_northern_hemisphere(self) -> bool:
        """True at and north of the equator."""
        return self.latitude_degrees >= 0.0


BEACON = Observer(
    latitude_degrees=BEACON_LATITUDE_DEGREES,
    longitude_degrees=BEACON_LONGITUDE_DEGREES,
    elevation_m=BEACON_ELEVATION_M,
)
