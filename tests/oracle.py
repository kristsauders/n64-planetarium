"""The shared Skyfield oracle: the one place tests build the reference sky.

docs/PLAN.md step 1 gives the Python model a numeric oracle: every position the
model computes is compared with Skyfield over ``data/de421.bsp``.  Four test
files would otherwise each re-derive the same comparisons and could each get a
frame or a refraction detail subtly wrong, so this module builds every Skyfield
input once and pins the conventions the model is written against:

* **Frame.**  Right ascension and declination come back as
  :meth:`Apparent.radec(epoch='date') <skyfield.positionlib.Apparent.radec>`:
  the true equator and equinox of date, which is what the model's
  of-date Earth-rotation and precession series produce.  Skyfield's default
   ``radec()`` is ICRS/J2000 like the catalog columns; comparing the model
  against that would compare against the wrong equinox.
* **Refraction.**  Altitude and azimuth come from
  :meth:`Apparent.altaz() <skyfield.positionlib.Apparent.altaz>` called with no
  ``temperature_C`` and no ``pressure_mbar``, so the altitude is the geometric
  (unrefracted) one: the console model has no atmosphere, so a refracted
  comparison would blame the model for an atmosphere it does not have.
  :func:`skyfield_radec` has the matching switch -- ``aberration=False`` returns the
  of-date position *before* Skyfield's annual-aberration step, so a residual can be
  charged to the right thing.
* **Time scale.**  :func:`time_at` reads a Julian date as UT1, matching the
  ``DUT1 = 0.0`` policy of :mod:`skymodel.timeutils`; a ``datetime`` is read as
  UTC.
* **Proper motion.**  The BSC5 ``pmRA`` column is the *projected* motion
  ``cos(dec) dRA/dt`` in arcsec/yr (see ``data/bsc5-readme.txt``), which is the
  quantity Skyfield's ``ra_mas_per_year`` wants, so the mapping is a unit change
  from arcsec to milliarcsec and nothing else.

Nothing here downloads: the loader is rooted at the repository's ``data/``
directory and refuses to fetch a file it cannot find there.
"""

from __future__ import annotations

import functools
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

from skyfield import almanac
from skyfield.api import Loader, Star, wgs84
from skyfield.searchlib import find_discrete
from skyfield.timelib import Time

if TYPE_CHECKING:
    from skyfield.jpllib import SpiceKernel
    from skyfield.positionlib import ICRF, Apparent, Astrometric
    from skyfield.timelib import Timescale
    from skyfield.toposlib import Topos
    from skyfield.vectorlib import VectorFunction, VectorSum

    from skymodel.catalog import StarRecord

    KernelBody = str | int | VectorFunction | Star
    Moment = Time | datetime | float | Sequence[float]

__all__ = [
    "BEACON_ELEVATION_M",
    "BEACON_LATITUDE_DEGREES",
    "BEACON_LONGITUDE_DEGREES",
    "DATA_DIRECTORY",
    "EPHEMERIS_NAME",
    "TWILIGHT_CLASSES",
    "AltAzReading",
    "RadecReading",
    "angular_separation_degrees",
    "ephemeris",
    "loader",
    "observer",
    "skyfield_aberration_degrees",
    "skyfield_altaz",
    "skyfield_body",
    "skyfield_illuminated_fraction",
    "skyfield_lst_hours",
    "skyfield_radec",
    "skyfield_star",
    "skyfield_sunrise_sunset",
    "skyfield_twilight_class",
    "time_at",
    "topos",
]

#: Repository ``data/`` directory: the only place this module reads files from.
DATA_DIRECTORY = Path(__file__).resolve().parent.parent / "data"

#: The JPL planetary ephemeris committed in ``data/`` (1900-2050).
EPHEMERIS_NAME = "de421.bsp"

#: Beacon, NY (docs/PLAN.md and AGENTS.md): 41.4897 N, 73.9713 W, 60 m.
BEACON_LATITUDE_DEGREES = 41.4897
BEACON_LONGITUDE_DEGREES = -73.9713
BEACON_ELEVATION_M = 60.0

#: Twilight classes named in the order Skyfield's ``dark_twilight_day()``
#: numbers them: 0 dark of night, 1 astronomical, 2 nautical, 3 civil, 4 Sun up.
TWILIGHT_CLASSES = ("night", "astronomical", "nautical", "civil", "day")

ARCSEC_TO_MARCSEC = 1000.0


class AltAzReading(NamedTuple):
    """Unrefracted horizon coordinates: degrees above the horizon, and azimuth."""

    altitude_degrees: float
    azimuth_degrees: float
    distance_au: float


class RadecReading(NamedTuple):
    """Equatorial coordinates of date: right ascension in hours, declination in degrees."""

    ra_hours: float
    dec_degrees: float
    distance_au: float


@functools.lru_cache(maxsize=1)
def loader() -> Loader:
    """Return the offline :class:`Loader` rooted at ``data/``."""
    return Loader(str(DATA_DIRECTORY), verbose=False)


@functools.lru_cache(maxsize=1)
def ephemeris() -> SpiceKernel:
    """Return the DE421 kernel read from ``data/de421.bsp``, once per session."""
    load = loader()
    if not load.exists(EPHEMERIS_NAME):
        raise FileNotFoundError(
            f"Skyfield oracle needs {DATA_DIRECTORY / EPHEMERIS_NAME}; "
            "the kernel is committed in data/ and this helper never downloads"
        )
    return load(EPHEMERIS_NAME)


@functools.lru_cache(maxsize=1)
def timescale() -> Timescale:
    """Return the Skyfield :class:`Timescale` built from the bundled leap-second tables."""
    return loader().timescale()


@functools.lru_cache(maxsize=1)
def topos() -> Topos:
    """Return the Beacon observer site as a WGS84 topos."""
    return wgs84.latlon(
        BEACON_LATITUDE_DEGREES,
        BEACON_LONGITUDE_DEGREES,
        elevation_m=BEACON_ELEVATION_M,
    )


@functools.lru_cache(maxsize=1)
def observer() -> VectorSum:
    """Return the moving Earth-centre body carried to :func:`topos`.

    ``ephemeris()['earth'] + topos()`` is how Skyfield turns a fixed site into an
    observer that can be asked for a body's topocentric position with ``.at(t)``.
    """
    return ephemeris()["earth"] + topos()


def time_at(moment: Moment) -> Time:
    """Return a Skyfield ``Time`` for *moment*.

    Accepts, in the order the model hands them over:

    * a Skyfield ``Time`` -- returned unchanged, so a test can pass a time it
      already built;
    * a ``datetime`` -- UTC if it is naive, otherwise converted to UTC;
    * an ``int`` or ``float`` -- read as a **Julian date in UT1**, which is what
      :func:`skymodel.timeutils.julian_date_from_utc` produces under that
      module's ``DUT1 = 0.0`` policy;
    * a sequence of three to six numbers -- a UTC calendar date
      ``(year, month, day[, hour[, minute[, second]]])``.
    """
    ts = timescale()

    if isinstance(moment, Time):
        return moment
    if isinstance(moment, datetime):
        return ts.from_datetime(moment if moment.tzinfo else moment.replace(tzinfo=UTC))
    if isinstance(moment, bool):
        raise TypeError(
            "time_at reads a plain number as a Julian date, and a bool is not one;"
            " pass a datetime, a Julian date, a calendar tuple or a Skyfield Time"
        )
    if isinstance(moment, (int, float)):
        return ts.ut1_jd(float(moment))

    if isinstance(moment, Sequence) and not isinstance(moment, str):
        values = list(moment)
        if not 3 <= len(values) <= 6 or any(isinstance(v, bool) for v in values):
            raise ValueError(
                f"time_at calendar date needs (year, month, day[, hour[, minute"
                f" [, second]]]), got {tuple(values)!r}"
            )
        return ts.utc(*values)

    raise TypeError(f"time_at cannot build a time from {moment!r}")


def skyfield_body(body: str | int | VectorFunction | Star) -> VectorFunction | Star:
    """Return the Skyfield body for *body*: a kernel name or code, or a body as-is.

    ``de421.bsp`` only holds the barycenter, the Sun, the Moon and the planets, so
    a star has to come from :func:`skyfield_star` instead of from a name.
    """
    if isinstance(body, (str, int)):
        try:
            return ephemeris()[body]
        except (KeyError, ValueError) as exc:
            raise KeyError(
                f"the Skyfield oracle has no body {body!r} in {EPHEMERIS_NAME};"
                " build stars with skyfield_star()"
            ) from exc
    return body


def skyfield_star(record: StarRecord, *, proper_motion: bool = True) -> Star:
    """Return a Skyfield ``Star`` for a :class:`skymodel.catalog.StarRecord`.

    The record's J2000/ICRS columns go in unchanged, and ``pm_ra``/``pm_dec`` are
    scaled from arcsec/yr to the mas/yr Skyfield wants; ``pm_ra`` is already the
    projected ``cos(dec) dRA/dt`` form, so no ``cos(dec)`` is applied here.  With
    ``proper_motion=False`` both rates are zero, which is how a test isolates the
    effect of proper motion from the effect of precession.
    """
    pm_ra = 0.0 if proper_motion is False else record.pm_ra * ARCSEC_TO_MARCSEC
    pm_dec = 0.0 if proper_motion is False else record.pm_dec * ARCSEC_TO_MARCSEC
    return Star(
        ra_hours=record.ra_hours,
        dec_degrees=record.dec_degrees,
        ra_mas_per_year=pm_ra,
        dec_mas_per_year=pm_dec,
    )


def _observed_apparent(body: KernelBody, when: Time) -> Apparent:
    """Return the apparent topocentric position of *body* at *when*."""
    return observer().at(when).observe(skyfield_body(body)).apparent()


def _observed_astrometric(body: KernelBody, when: Time) -> Astrometric:
    """Return *body*'s light-time-corrected position with **no** aberration.

    Dropping the ``.apparent()`` step leaves Skyfield's light-time correction (and,
    for a kernel body, its light deflection by the Sun) in place but switches off
    annual aberration, so a test can measure that step rather than guess it.
    """
    return observer().at(when).observe(skyfield_body(body))


def skyfield_altaz(body: KernelBody, when: Moment) -> AltAzReading:
    """Return the unrefracted apparent altitude and azimuth of *body*.

    ``altaz()`` is called with no ``temperature_C`` and no ``pressure_mbar``,
    which is Skyfield's signal to leave the altitude geometric instead of
    refracted.
    """
    altitude, azimuth, distance = _observed_apparent(body, time_at(when)).altaz()
    return AltAzReading(
        altitude_degrees=float(altitude.degrees),
        azimuth_degrees=float(azimuth.degrees),
        distance_au=float(distance.au),
    )


def skyfield_radec(body: KernelBody, when: Moment, *, aberration: bool = True) -> RadecReading:
    """Return the apparent right ascension and declination of *body*, of date.

    ``epoch='date'`` asks for the true equator and equinox of date, the frame the
    model's precession and Earth-rotation series live in; Skyfield's default
    would be ICRS, which is the catalog's frame, not the model's.

    With ``aberration=False`` the same of-date position comes back **without**
    annual aberration (and without the deflection step), which is how a test tells
    that 21 arcsec apart from an error of its own: the difference between the two
    answers is Skyfield's aberration, not the model's maths.
    """
    moment = time_at(when)
    position = (
        _observed_apparent(body, moment)
        if aberration
        else _observed_astrometric(body, moment)
    )
    ra, dec, distance = position.radec(epoch="date")
    return RadecReading(
        ra_hours=float(ra.hours),
        dec_degrees=float(dec.degrees),
        distance_au=float(distance.au),
    )


def skyfield_aberration_degrees(body: KernelBody, when: Moment) -> float:
    """Return the angle Skyfield's aberration step moves *body*, in degrees.

    ``observe()`` alone is the light-time-corrected position; ``.apparent()`` adds
    annual aberration (and solar deflection for kernel bodies), so the separation of
    those two positions is exactly the correction the model does not carry.  Annual
    aberration is at most the constant of aberration, 20.49552 arcsec (IAU 2006, the
    value Skyfield applies), and this helper is what a residual against Skyfield's
    apparent positions has to explain first.
    """
    moment = time_at(when)
    observed = _observed_astrometric(body, moment)
    return angular_separation_degrees(observed, observed.apparent())


def skyfield_lst_hours(when: Moment) -> float:
    """Return the local apparent sidereal time at Beacon, in hours from 0 to 24."""
    return float(topos().lst_hours_at(time_at(when)))


def angular_separation_degrees(first: ICRF, second: ICRF) -> float:
    """Return the angle in degrees between two observed positions.

    Both arguments are positions from ``.at(t).observe(body)`` (or its
    ``.apparent()``), not bodies: a body has no angle to another body until a
    time and an observer have been chosen for it.
    """
    missing = [name for name, value in (("first", first), ("second", second))
               if not hasattr(value, "separation_from")]
    if missing:
        raise TypeError(
            "angular_separation_degrees needs observed positions; "
            f"{', '.join(missing)} has no separation_from(); use "
            "observer().at(t).observe(body).apparent()"
        )
    return float(first.separation_from(second).degrees)


def skyfield_illuminated_fraction(body: KernelBody, when: Moment) -> float:
    """Return the illuminated fraction 0.0-1.0 of *body* as Beacon sees it.

    A name or NAIF code goes through :func:`skyfield.almanac.fraction_illuminated`,
    which resolves it in the kernel; anything else is observed from Beacon first,
    which is how a body the kernel does not know about gets a phase angle.
    """
    when = time_at(when)
    if isinstance(body, (str, int)):
        return float(almanac.fraction_illuminated(ephemeris(), body, when))
    position = _observed_apparent(body, when)
    return float(position.fraction_illuminated(ephemeris()["sun"]))


@functools.lru_cache(maxsize=1)
def _dark_twilight_day():
    """Build Skyfield's twilight classifier once per session."""
    return almanac.dark_twilight_day(ephemeris(), topos())


def skyfield_twilight_class(when: Moment) -> str:
    """Return the twilight class at *when*: night, astronomical, nautical, civil or day."""
    code = int(_dark_twilight_day()(time_at(when)))
    if not 0 <= code < len(TWILIGHT_CLASSES):
        raise ValueError(f"dark_twilight_day() returned an unknown class {code}")
    return TWILIGHT_CLASSES[code]


def skyfield_sunrise_sunset(
    start: Moment,
    end: Moment,
) -> tuple[tuple[Time, Time], ...]:
    """Return ``(sunrise, sunset)`` pairs whose sunrise falls between *start* and *end*.

    Pairs are ordered by sunrise; a setting the window cut in half has no matching
    rising inside it, so it is left out rather than guessed at.
    """
    events = almanac.sunrise_sunset(ephemeris(), topos())
    times, rising = find_discrete(time_at(start), time_at(end), events)
    pairs: list[tuple[Time, Time]] = []
    pending: Time | None = None
    for time, is_day in zip(times, rising, strict=True):
        if bool(is_day):
            pending = time
        elif pending is not None:
            pairs.append((pending, time))
            pending = None
    return tuple(pairs)
