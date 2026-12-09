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

The module also carries the shared reader for the emulator's own log,
``build/ares_stdout.log``: :func:`read_ares_log` opens it, :func:`parse_frame_timing`
turns every ``stage: frame timing:`` line into a :class:`FrameTiming` of raw tick
counts, :func:`parse_stage_lines` returns the ROM's startup and measurement markers,
and :func:`ares_environment_gap` recognises the lines ares prints when it has no RDP
renderer.  The frame-cost gate (``tests/test_frame_cost.py``) is the reader's caller;
the patterns mirror what ``rom/main.c`` prints and what the Makefile's smoke guard
already names, so no gate grows an emulator boot of its own.

And it carries the shared scratch build of ``tests/c/final_acceptance_main.c``, the
time-flow emitter the feature gates feed: :func:`build_final_acceptance_harness` and
the :func:`final_acceptance_harness` session fixture compile it warning-free once
per session, :func:`run_final_acceptance_mode` runs one workload, and the two
workloads more than one gate judges (:func:`localtime_sweep_readings` and the
``TONIGHT_SWEEP_*`` instants) plus the row regexes that pin the emitter's output
format live beside them, so every feature file that inherits a mode runs the same
binary over the same rows instead of copying the compile-and-link steps.
"""

from __future__ import annotations

import calendar
import functools
import random
import re
import shutil
import subprocess
from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

import pytest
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
    "FINAL_ACCEPTANCE_MAIN_C",
    "FINAL_ACCEPTANCE_OK_RE",
    "FINAL_ACCEPTANCE_SOURCES",
    "LOCALTIME_ROW_RE",
    "TONIGHT_ENTRY_ROW_RE",
    "TONIGHT_ROW_RE",
    "TONIGHT_SWEEP_DAY_INSTANTS",
    "TONIGHT_SWEEP_NIGHT_INSTANTS",
    "TWILIGHT_CLASSES",
    "AltAzReading",
    "FrameTiming",
    "RadecReading",
    "angular_separation_degrees",
    "ares_environment_gap",
    "build_final_acceptance_harness",
    "ephemeris",
    "final_acceptance_harness",
    "host_c_compiler",
    "loader",
    "localtime_sweep_readings",
    "observer",
    "parse_frame_timing",
    "parse_stage_lines",
    "read_ares_log",
    "run_final_acceptance_mode",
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


# ---------------------------------------------------------------------------
# The ares emulator log reader: build/ares_stdout.log as numbers.
#
# `make smoke` boots the ROM in ares with its stdout redirected into
# build/ares_stdout.log, and the ROM's own stage markers are the only per-frame
# measurement the repository has of the real thing.  The frame-cost gate parses
# that log instead of booting an emulator of its own (the N64P-18 Decision), so
# the parsing lives here once, shared, rather than in each gate's regexes.
# ---------------------------------------------------------------------------

#: The one documented shape of a ``stage: frame timing:`` line, as
#: rom/main.c's STAGE_LOG_TIMING_FORMAT prints it: the raw COP0 COUNT tick
#: distance of each stage and its TICKS_TO_MS milliseconds, then the frame total,
#: then display_get_delta_time's own frame time.  The ``added_ticks``/``added_ms``
#: pair the format appends is optional, so a log written by a ROM without it still
#: parses and the fields read ``None``.
FRAME_TIMING_RE = re.compile(
    r"^stage: frame timing:"
    r" cpu_ticks=(?P<cpu_ticks>-?\d+) cpu_ms=(?P<cpu_ms>-?\d+)"
    r" proj_ticks=(?P<proj_ticks>-?\d+) proj_ms=(?P<proj_ms>-?\d+)"
    r" rdp_ticks=(?P<rdp_ticks>-?\d+) rdp_ms=(?P<rdp_ms>-?\d+)"
    r" text_ticks=(?P<text_ticks>-?\d+) text_ms=(?P<text_ms>-?\d+)"
    r" total_ticks=(?P<total_ticks>-?\d+) total_ms=(?P<total_ms>-?\d+)"
    r" delta_ms=(?P<delta_ms>-?\d+\.\d+)"
    r"(?: added_ticks=(?P<added_ticks>-?\d+) added_ms=(?P<added_ms>-?\d+))?",
    re.MULTILINE,
)

#: Every ``stage: ...`` line the ROM prints about itself: the startup markers
#: (catalog loaded, sky precomputed, bodies placed, ...), the measurement lines
#: (frame timing, simulated pan) and whatever a future stage adds under the same
#: prefix.  A log without any of them never reached the ROM's own stage log.
STAGE_LINE_RE = re.compile(r"^stage: .*$", re.MULTILINE)

#: The lines ares prints when it cannot get an RDP renderer, the same patterns
#: the Makefile's SMOKE_RDP_FAILURE_PATTERN guard names: ares presents the N64
#: picture through paraLLEl-RDP and needs a Vulkan driver, and without one the
#: emulated picture is black whatever the ROM draws.
RDP_FAILURE_RE = re.compile(
    r"No RDP rendering support|Vulkan init failed"
    r"|Failed to create Vulkan instance|Found no Vulkan GPU"
)


class FrameTiming(NamedTuple):
    """One ``stage: frame timing:`` line as numbers.

    The tick fields are the raw counter distances of the frame that last logged
    (CPU window, the projection stage inside it, the RDP drain, the text strip
    and the whole frame), each beside its TICKS_TO_MS milliseconds; ``delta_ms``
    is display_get_delta_time's own frame time, not a conversion of the ticks.
    ``added_ticks``/``added_ms`` are the optional pair the line's format
    appends, and read ``None`` when the line does not carry them.
    """

    cpu_ticks: int
    cpu_ms: int
    proj_ticks: int
    proj_ms: int
    rdp_ticks: int
    rdp_ms: int
    text_ticks: int
    text_ms: int
    total_ticks: int
    total_ms: int
    delta_ms: float
    added_ticks: int | None = None
    added_ms: int | None = None


def read_ares_log(path: Path) -> str:
    """Return the text of the emulator log at *path*.

    Raises:
        FileNotFoundError: when *path* does not exist, which is the state of a
            worktree where no ``make smoke`` has run; callers that treat the
            absence as a skip check ``path.exists()`` first.
    """
    if not path.exists():
        raise FileNotFoundError(
            f"{path} does not exist: no emulator run left a log for the gate to parse"
        )
    return path.read_text(encoding="utf-8", errors="replace")


def parse_frame_timing(text: str) -> list[FrameTiming]:
    """Return every ``stage: frame timing:`` line in *text*, in log order."""
    timings: list[FrameTiming] = []
    for match in FRAME_TIMING_RE.finditer(text):
        added_ticks = match.group("added_ticks")
        added_ms = match.group("added_ms")
        timings.append(
            FrameTiming(
                cpu_ticks=int(match.group("cpu_ticks")),
                cpu_ms=int(match.group("cpu_ms")),
                proj_ticks=int(match.group("proj_ticks")),
                proj_ms=int(match.group("proj_ms")),
                rdp_ticks=int(match.group("rdp_ticks")),
                rdp_ms=int(match.group("rdp_ms")),
                text_ticks=int(match.group("text_ticks")),
                text_ms=int(match.group("text_ms")),
                total_ticks=int(match.group("total_ticks")),
                total_ms=int(match.group("total_ms")),
                delta_ms=float(match.group("delta_ms")),
                added_ticks=None if added_ticks is None else int(added_ticks),
                added_ms=None if added_ms is None else int(added_ms),
            )
        )
    return timings


def parse_stage_lines(text: str) -> list[str]:
    """Return every ``stage: ...`` line in *text*, whole, in log order.

    The lines are the ROM's own markers, so a log whose stage lines are empty or
    carry no ``stage: catalog loaded`` never reached the ROM's stage log, and a
    gate judging the run has nothing to judge it with.
    """
    return STAGE_LINE_RE.findall(text)


def ares_environment_gap(text: str) -> str | None:
    """Return the RDP/Vulkan failure marker matched in *text*, or ``None``.

    A log carrying one of those markers is an environment gap -- the emulator
    could not create a Vulkan device -- and says nothing about the ROM: the gate
    skips on it rather than blaming the picture for a missing driver.
    """
    match = RDP_FAILURE_RE.search(text)
    return match.group(0) if match is not None else None


# ---------------------------------------------------------------------------
# The shared scratch build of tests/c/final_acceptance_main.c
#
# tests/c/final_acceptance_main.c is the time-flow emitter the N64P-7 ticket
# keeps: an argv-mode walker over the portable localtime units and the tonight
# list that prints deterministic rows and lets the pytest side hold the
# oracles -- the emitter-not-checker pattern docs/specs/N64P-18-prd.yaml names
# for the folded harnesses.  Several feature-named gates inherit its modes:
# the DST sweep and the editor field steps in tests/test_localtime.py, the
# localtime JD band's fallback chain and the session-offset clamp in
# tests/test_sky_utc_c.py, the tonight list in tests/test_render_harness_c.py
# and its Sun altitude column in tests/test_sky_twilight_c.py.  The build
# lives here once, so every feature file that runs a mode gets the same
# warning-free binary through the session fixture below and never a copy of
# the compile-and-link steps.  The two workloads more than one gate judges
# (the localtime sweep and the tonight instants) and the row regexes that pin
# the emitter's output format live beside them, so the judges cannot drift
# apart from the rows they judge.
# ---------------------------------------------------------------------------

#: The emitter the feature gates feed, relative to the repository root.
FINAL_ACCEPTANCE_MAIN_C = "tests/c/final_acceptance_main.c"

#: The portable units the emitter links against, the set its own header
#: documents: the localtime unit, the time, coords and observer units it
#: reaches, the sun, moon and planets the tonight list calls, and the render
#: unit that builds the list.
FINAL_ACCEPTANCE_SOURCES = (
    "src/sky/localtime.c",
    "src/sky/time.c",
    "src/sky/coords.c",
    "src/sky/observer.c",
    "src/sky/sun.c",
    "src/sky/moon.c",
    "src/sky/planets.c",
    "src/render/starfield.c",
)

#: The library's own host C flags, the set every C gate compiles with; the
#: emitter is held to a warning-free build like the units it links.
FINAL_ACCEPTANCE_HOST_CFLAGS = ("-std=c99", "-Wall", "-Wextra", "-Werror", "-O2")

#: The line the emitter prints after a full walk: its presence is the walk's
#: completion, the way the render harness's `result PASS` is.
FINAL_ACCEPTANCE_OK_RE = re.compile(r"^final acceptance OK$", re.MULTILINE)

#: One `lt` row of the localtime mode: the reading read back, the applied
#: offset and the UTC Julian date at the session offset.
LOCALTIME_ROW_RE = re.compile(
    r"^lt i=(\d+) y=(-?\d+) mo=(\d+) d=(\d+) h=(\d+) mi=(\d+) s=(-?\d+) "
    r"offset=([0-9.eE+-]+) jd=([0-9.eE+-]+)$",
    re.MULTILINE,
)

#: One `tn` header row of the tonight mode: the instant's index, the list's
#: count, the Sun altitude the reason path reads and the reason itself.
TONIGHT_ROW_RE = re.compile(
    r"^tn i=(\d+) count=(\d+) sun=([0-9.eE+-]+) reason=(.+)$",
    re.MULTILINE,
)

#: One `tn` entry row of the tonight mode: an entry's index, name, altitude,
#: azimuth and compass direction.
TONIGHT_ENTRY_ROW_RE = re.compile(
    r"^tn i=(\d+) e=(\d+) name=(.+) alt=([0-9.eE+-]+) az=([0-9.eE+-]+) dir=(\S+)$",
    re.MULTILINE,
)

#: The seven Sun-down nights the tonight sweep gathers at, UTC: spanning both
#: 2026 DST transition days and the seasons -- the ROM's fixed fallback
#: instant, a DST-window midnight, the spring-forward and fall-back Sundays
#: themselves, the solstice and a January night.  The two Sun-up days below
#: witness that the list's altitude gate is the only filter, the PRD naming no
#: solar filter.
TONIGHT_SWEEP_NIGHT_INSTANTS: tuple[tuple[int, int, int, int, int, int], ...] = (
    (2026, 11, 29, 3, 0, 0),
    (2026, 8, 1, 4, 0, 0),
    (2026, 3, 8, 7, 0, 0),
    (2026, 11, 1, 6, 30, 0),
    (2026, 6, 21, 3, 0, 0),
    (2026, 1, 15, 5, 0, 0),
    (2026, 7, 4, 2, 0, 0),
)
TONIGHT_SWEEP_DAY_INSTANTS: tuple[tuple[int, int, int, int, int, int], ...] = (
    (2026, 2, 14, 15, 0, 0),
    (2026, 11, 29, 15, 0, 0),
)


def host_c_compiler() -> str:
    """Return the host C compiler on PATH (gcc, then cc), the one every C gate
    uses; a missing compiler is an environment gap, named as one."""
    compiler = shutil.which("gcc") or shutil.which("cc")
    assert compiler is not None, (
        "no host C compiler on PATH: install gcc or run the gate with "
        "make test-c CC=/path/to/cc"
    )
    return compiler


def build_final_acceptance_harness(build: Path) -> Path:
    """Compile the portable units and ``tests/c/final_acceptance_main.c`` into
    one executable under *build* and return it.

    The build uses the library's own flags and fails on any diagnostic: the
    gate builds the units the way the console does, so a warning is a failure
    here too.  *build* is created when it does not exist.
    """
    root = Path(__file__).resolve().parents[1]
    build.mkdir(parents=True, exist_ok=True)
    compiler = host_c_compiler()
    objects: list[Path] = []
    for relative in (*FINAL_ACCEPTANCE_SOURCES, FINAL_ACCEPTANCE_MAIN_C):
        source = root / relative
        assert source.is_file(), f"{relative} does not exist"
        object_file = build / f"{source.stem}.o"
        completed = subprocess.run(
            [compiler, *FINAL_ACCEPTANCE_HOST_CFLAGS, "-I", str(root),
             "-c", str(source), "-o", str(object_file)],
            capture_output=True,
            text=True,
            check=False,
        )
        assert completed.returncode == 0, (
            f"{relative} does not compile:\n{completed.stdout}{completed.stderr}"
        )
        assert not completed.stderr.strip(), (
            f"{relative} compiles with diagnostics:\n{completed.stderr}"
        )
        objects.append(object_file)
    executable = build / "final_acceptance"
    link = subprocess.run(
        [compiler, *FINAL_ACCEPTANCE_HOST_CFLAGS, "-o", str(executable),
         *(str(object_file) for object_file in objects), "-lm"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert link.returncode == 0, (
        f"linking the final acceptance harness failed:\n{link.stdout}{link.stderr}"
    )
    return executable


def run_final_acceptance_mode(executable: Path, *args: str) -> str:
    """Run the emitter on one workload and return its stdout, asserting the
    walk completed: exit 0 and the closing ``final acceptance OK`` line.  A
    refusal (exit 2) is the subject of the gates that test it, so those run
    the executable themselves instead of going through this helper."""
    root = Path(__file__).resolve().parents[1]
    completed = subprocess.run(
        [str(executable), *args],
        capture_output=True,
        text=True,
        check=False,
        cwd=root,
    )
    assert completed.returncode == 0, (
        f"the final acceptance harness failed:\n{completed.stdout}\n{completed.stderr}"
    )
    assert FINAL_ACCEPTANCE_OK_RE.search(completed.stdout) is not None, completed.stdout
    return completed.stdout


_FINAL_ACCEPTANCE_EXECUTABLE: Path | None = None


@pytest.fixture(scope="session")
def final_acceptance_harness(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The session build of ``tests/c/final_acceptance_main.c``, shared by
    every feature file that runs one of its modes.

    pytest instantiates an imported session fixture once per importing
    module, so the executable is cached at module level: the first caller
    builds it, the rest reuse it, and the session pays for one warning-free
    build however many gates inherit the modes.
    """
    global _FINAL_ACCEPTANCE_EXECUTABLE
    if _FINAL_ACCEPTANCE_EXECUTABLE is None:
        build = tmp_path_factory.mktemp("final_acceptance")
        _FINAL_ACCEPTANCE_EXECUTABLE = build_final_acceptance_harness(build)
    return _FINAL_ACCEPTANCE_EXECUTABLE


def localtime_sweep_readings() -> list[tuple[int, int, int, int, int, int]]:
    """Every hour of the rule-relevant days for 2025-2031, plus a fixed-seed
    sample over the library's 1900-2050 range.

    The structured part walks, for each year, the day before and the day of
    the second Sunday of March, the day of the first Sunday of November and
    the day after it, and January 15, July 15 and December 15, at every whole
    hour: the transition days at every hour hold the window edges and both
    documented policies (the fall-back fold hour and the spring-forward gap
    hour), and the fixed days hold the middle of the window and the dead of
    winter.  2025 and 2031 sit outside the rule years but inside the library
    range, where the base offset must apply with DST off whatever the calendar
    says.  The seeded sample adds scattered readings across the whole range,
    minutes and seconds included; the seed is fixed, so the walk repeats.

    The rule's own Sunday finders pick the swept days; those finders are
    validated independently of this workload in tests/test_localtime.py
    against :mod:`calendar`'s week matrices.
    """
    from skymodel import localtime

    readings: list[tuple[int, int, int, int, int, int]] = []
    for year in range(2025, 2032):
        start = localtime.second_sunday_of_march(year)
        end = localtime.first_sunday_of_november(year)
        days = (
            start - timedelta(days=1),
            start,
            end,
            end + timedelta(days=1),
            date(year, 1, 15),
            date(year, 7, 15),
            date(year, 12, 15),
        )
        for day in days:
            for hour in range(24):
                readings.append((day.year, day.month, day.day, hour, 0, 0))
    rng = random.Random(20261129)
    for _ in range(150):
        year = rng.randint(1900, 2050)
        month = rng.randint(1, 12)
        day = rng.randint(1, calendar.monthrange(year, month)[1])
        readings.append(
            (year, month, day, rng.randint(0, 23), rng.randint(0, 59), rng.randint(0, 59))
        )
    return readings
