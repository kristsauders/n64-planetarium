"""Generate the committed float32 vector contract (docs/PLAN.md step 1, bead N64P-1/6).

What this writes
----------------

``tests/vectors/instants.json``  — the inputs: the Beacon observer, the model
version, the 50 Harvard Revised numbers of the selected star set, and the 20
fixed UTC instants.

``tests/vectors/model_outputs.json``  — the answers: one record per instant with
``jd``, ``gmst_hours``, ``lst_hours``, ``twilight``, ``sun``, ``moon``, the eight
planets and the 50 stars, plus the tolerance maps the C port compares against.

Byte-determinism is the point of this file: the C port has to be able to diff its
own output against these numbers, so the instant list, the star selection, the
key order and the number format are all fixed here rather than discovered at
run time.  Nothing in either file depends on the host: no timestamps, no absolute
paths, no dictionary iteration order, no locale.

How the numbers are produced
----------------------------

The model is called exactly the way the C port will call it:

* Julian dates stay doubles (:mod:`skymodel.timeutils`), because a float32 JD near
  2.46e6 has 0.25-day spacing;
* every angle and position comes out of the ``precision.sinf``/``cosf``/``atan2f``
  float32 paths in :mod:`skymodel.coordinates`, :mod:`skymodel.sun`,
  :mod:`skymodel.moon` and :mod:`skymodel.planets`;
* bodies are stored **topocentric** (altitude and azimuth at Beacon), so the C
  test reads the numbers the renderer consumes instead of re-deriving the horizon
  conversion, and the shared conversion is exercised once for the whole sky.

The 50 stars are :data:`NAMED_STAR_HRS` (Sirius, Polaris, Vega, Betelgeuse, the
four named stars the catalog ticket pins by HR) plus the brightest non-named
catalog stars that fill the rest of the 50, all ordered by ``(vmag, hr)``; the
fill is ``catalog.brightest``, so only the four HR numbers are named and every
other slot is the catalog's own brightness order.  Polaris is named because it is
the pole star the app's polar alignment reads, and it would otherwise miss the
cut by one place (V 2.02, 51st).  The 20 instants are the fixed list below plus
the sunrise and sunset brackets derived from the model's own
:func:`twilight.twilight_boundaries` crossings of the day line on 2026-11-29.
Neither the fill nor the bracket instants is typed in by hand.

The tolerance maps (``tolerances_degrees`` and friends) are the contract: the C
port is not required to reproduce a float32 result bit for bit, because a C
``sinf`` and numpy's float32 sine may differ by an ulp and a different-but-correct
expression order lands elsewhere in the last ulp.  Each band is stated per
quantity, several times the float32 ulp of that quantity at its largest value and
well inside the model's own measured error against the Skyfield oracle
(docs/ACCURACY.md), so a wrong frame, a wrong sign or a missing precession is
still far outside its band.

Run it with ``make vectors`` (writes) or ``make vectors-check`` (regenerates and
fails on any drift against the committed files).
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"

if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

import skymodel  # noqa: E402
from skymodel import (  # noqa: E402
    catalog,
    coordinates,
    moon,
    observer,
    planets,
    precision,
    sun,
    timeutils,
    twilight,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

#: What a committed document may hold.  Declared instead of ``Any`` so the
#: canonical writer has to say what it can serialise: the ANN gate of
#: ``make typecheck`` rejects ``Any`` in a parameter annotation.
JsonValue = dict[str, "JsonValue"] | list["JsonValue"] | tuple["JsonValue", ...] | str | int | float

__all__ = [
    "BASIS",
    "BRACKET_DATE",
    "BRACKET_OFFSET_SECONDS",
    "CATEGORICAL_FIELDS",
    "FIXED_INSTANTS",
    "FLOAT32_FIELDS",
    "FLOAT_DECIMALS",
    "INSTANTS",
    "NAMED_STAR_HRS",
    "PLANET_NAMES",
    "REFERENCE_INSTANT",
    "SCHEMA_VERSION",
    "STAR_COUNT",
    "TOLERANCES_DAY",
    "TOLERANCES_DEGREES",
    "TOLERANCES_HOURS",
    "TOLERANCES_RELATIVE",
    "TOLERANCES_UNITLESS",
    "JsonValue",
    "assert_float32_outputs",
    "bracket_instants",
    "build_instant_outputs",
    "build_instants",
    "build_instants_document",
    "build_model_outputs",
    "build_observer_block",
    "check",
    "day_line_crossings",
    "documents",
    "first_difference",
    "format_instant",
    "format_number",
    "load_catalog_records",
    "main",
    "moon_block",
    "parse_instant",
    "planet_blocks",
    "render_json",
    "select_stars",
    "sidereal_times",
    "star_blocks",
    "sun_block",
    "twilight_block",
    "whole_second_utc",
    "write_json",
]

VECTOR_DIR = ROOT / "tests" / "vectors"
INSTANTS_PATH = VECTOR_DIR / "instants.json"
MODEL_OUTPUTS_PATH = VECTOR_DIR / "model_outputs.json"
CATALOG_PATH = ROOT / "data" / "bsc5.dat.gz"

#: Schema revision of both JSON files.  A C reader dispatches on this integer.
SCHEMA_VERSION = 1

#: How many decimals every committed number is written with.  6 decimals is 1e-6
#: of the quantity's own unit: 0.086 s of a Julian date, 3.6 ms of a sidereal
#: hour, 86 microarcseconds of an angle, i.e. far below every tolerance below.
FLOAT_DECIMALS = 6

#: Number of stars whose alt/az is committed per instant (docs/PLAN.md: the app's
#: named-star layer; the full catalog is packed separately in a later step).
STAR_COUNT = 50

#: The four stars the vectors must carry whatever the brightness cut does: the
#: named stars :mod:`tests.test_catalog` pins by HR (Sirius 2491, Polaris 424,
#: Vega 7001, Betelgeuse 2061), i.e. the sky markers the app labels.  Polaris is
#: the 51st brightest entry in this edition (V 2.02), so a pure brightest-50 cut
#: would leave the pole star out of the vectors the C port is checked against.
#: These are HR lookups into the catalog, not hand-typed coordinates.
NAMED_STAR_HRS: tuple[int, ...] = (2491, 424, 7001, 2061)

#: The eight planets, i.e. :data:`skymodel.planets.BODY_NAMES` without the Earth,
#: which has no place in the sky the app draws (it is the observer's own body).
PLANET_NAMES = tuple(name for name in planets.BODY_NAMES if name != "earth")

#: The date whose sunrise and sunset the bracket instants surround.
BRACKET_DATE = date(2026, 11, 29)

#: How far the bracket instants sit from each day-line crossing, in seconds:
#: half an hour, which is 2-3 times the length of Beacon's civil twilight, so the
#: bracket contains the whole sunrise (or sunset) rather than grazing it.
BRACKET_OFFSET_SECONDS = 1800

# ---------------------------------------------------------------------------
# Tolerance maps: the band a C-vs-vectors comparison is allowed
# ---------------------------------------------------------------------------

BASIS = (
    "Bands are per quantity, in the unit the key names.  Each is several orders "
    "above the float32 ulp of the quantity at its largest value (see "
    "skymodel.precision.ulp32) and above the 1e-6 quantisation the committed "
    "numbers themselves carry, so a C port may use a different-but-correct "
    "expression order or a libm sinf/cosf that differs from numpy's float32 sine "
    "by an ulp; and each stays well below the model's own measured error against "
    "the Skyfield oracle in docs/ACCURACY.md, so a missing precession, a flipped "
    "azimuth sign, a geocentric place used as a topocentric one, or radians "
    "passed where degrees were meant all land outside their band."
)

#: Angular quantities, degrees.  ``*_degrees`` keys.
TOLERANCES_DEGREES: dict[str, float] = {
    "twilight.sun_altitude_degrees": 5e-3,
    "sun.dec_degrees": 5e-3,
    "sun.altitude_degrees": 5e-3,
    "sun.azimuth_degrees": 5e-3,
    "moon.dec_degrees": 1e-2,
    "moon.altitude_degrees": 1e-2,
    "moon.azimuth_degrees": 1e-2,
    "moon.phase_angle_degrees": 1e-2,
    "moon.parallax_degrees": 1e-2,
    "stars.dec_degrees": 5e-3,
    "stars.altitude_degrees": 5e-3,
    "stars.azimuth_degrees": 5e-3,
    "planets.dec_degrees": 5e-2,
    "planets.altitude_degrees": 5e-2,
    "planets.azimuth_degrees": 5e-2,
}

#: Hour-unit quantities (right ascension, sidereal time), hours.  1e-2 deg is
#: 6.7e-4 h, so a RA band is its body's angular band divided by 15 deg/h.
TOLERANCES_HOURS: dict[str, float] = {
    "gmst_hours": 1e-5,
    "lst_hours": 1e-5,
    "sun.ra_hours": 4e-4,
    "moon.ra_hours": 7e-4,
    "stars.ra_hours": 4e-4,
    "planets.ra_hours": 4e-3,
}

#: Day-unit quantities, days.  The committed 6-decimal JD carries 5e-7 day of
#: quantisation (43 ms), so 1e-6 day (86 ms) is the loosest honest band.
TOLERANCES_DAY: dict[str, float] = {
    "jd": 1e-6,
    "moon.age_days": 3e-3,
}

#: Distances, as a fraction of the committed value: float32 carries about 1.2e-7
#: relative precision, and the Kepler solve and the parallax inversion each add a
#: little more, so 1e-5 to 1e-4 relative is room to breathe and still 4-5 orders
#: tighter than the model's own distance error against DE421 (0.08 AU).
TOLERANCES_RELATIVE: dict[str, float] = {
    "sun.distance_au": 1e-5,
    "moon.distance_km": 1e-5,
    "planets.distance_au": 1e-4,
}

#: Quantities with no unit of their own.  ``illuminated_fraction`` is band-limited
#: absolutely because it sits at 0.0 at new moon, where any relative band is
#: meaningless; 1e-3 of the disc is a fifth of the 0.005 the model is measured
#: against Skyfield's own fraction.  ``stars.vmag`` is a catalog value copied
#: through unchanged, so its band is only the file's own quantisation.
TOLERANCES_UNITLESS: dict[str, float] = {
    "moon.illuminated_fraction": 1e-3,
    "stars.vmag": 1e-6,
}

#: Fields compared exactly rather than within a band: strings only.
CATEGORICAL_FIELDS: tuple[str, ...] = (
    "instant",
    "twilight.class",
    "moon.phase_name",
    "stars.hr",
    "stars.name",
    "planets.name",
)

#: Per block, the committed fields the generator asserts are exactly
#: float32-representable.  They are the fields that come out of the model's
#: ``precision.sinf``/``cosf``/``atan2f``/``sqrtf`` chains, so the C port is
#: comparing against float32 numbers rather than doubles rounded to six decimals.
#: ``jd``, ``gmst_hours``, ``lst_hours`` and the catalog's ``vmag`` are deliberately
#: not on the list: :mod:`skymodel.precision` requires Julian-date bookkeeping to
#: stay double, and Vmag is a catalog value, not a computed angle.
FLOAT32_FIELDS: dict[str, tuple[str, ...]] = {
    "twilight": ("sun_altitude_degrees",),
    "sun": ("ra_hours", "dec_degrees", "altitude_degrees", "azimuth_degrees", "distance_au"),
    "moon": (
        "ra_hours",
        "dec_degrees",
        "distance_km",
        "altitude_degrees",
        "azimuth_degrees",
        "parallax_degrees",
        "phase_angle_degrees",
        "illuminated_fraction",
        "age_days",
    ),
    "planets": ("ra_hours", "dec_degrees", "distance_au", "altitude_degrees", "azimuth_degrees"),
    "stars": ("ra_hours", "dec_degrees", "altitude_degrees", "azimuth_degrees"),
}

# ---------------------------------------------------------------------------
# The fixed inputs: 20 instants and 50 stars
# ---------------------------------------------------------------------------

#: The 14 instants that are written down: both ends of the model window (the
#: Keplerian table's :data:`skymodel.planets.ELEMENT_WINDOW_JD` and the DE421
#: coverage the oracle tests run over), J2000.0 itself, the 2026-11-29 03:00Z
#: reference instant every bead in this ticket names, Beacon's 2026 equinox and
#: solstice days, and a spread of instants across the century at assorted clock
#: times, deliberately some in Beacon's night and some in its day, so the set
#: exercises every rung of the twilight ladder and both halves of the Moon's
#: phase cycle rather than only the deep-sky half the app draws at night.  All
#: whole seconds, all UTC, all sorted into chronological order below.
FIXED_INSTANTS: tuple[str, ...] = (
    "1950-01-01T00:00:00Z",
    "1950-06-21T12:00:00Z",
    "1962-03-20T12:00:00Z",
    "1979-01-25T05:35:00Z",
    "1985-07-04T21:00:00Z",
    "1993-12-21T21:00:00Z",
    "2000-01-01T12:00:00Z",
    "2007-12-03T03:00:00Z",
    "2015-01-15T03:00:00Z",
    "2021-06-21T21:00:00Z",
    "2026-03-20T00:00:00Z",
    "2026-06-21T00:00:00Z",
    "2026-11-29T03:00:00Z",
    "2049-12-31T23:59:59Z",
)

#: The instant the whole model is quoted at: Beacon, 2026-11-29 03:00 UTC, deep
#: night (docs/PLAN.md and every bead's sanity check).
REFERENCE_INSTANT = "2026-11-29T03:00:00Z"


def parse_instant(iso: str) -> datetime:
    """Return the aware UTC datetime of an ``YYYY-MM-DDTHH:MM:SSZ`` instant."""
    if not iso.endswith("Z"):
        raise ValueError(f"generate_vectors: instant {iso!r} does not end in 'Z'")
    moment = datetime.fromisoformat(f"{iso[:-1]}+00:00")
    if moment.microsecond != 0:
        raise ValueError(f"generate_vectors: instant {iso!r} is not a whole second")
    return moment


def format_instant(moment: datetime) -> str:
    """Return *moment* as the canonical ``YYYY-MM-DDTHH:MM:SSZ`` text."""
    return f"{moment.astimezone(UTC).isoformat().replace('+00:00', '')}Z"


def whole_second_utc(jd: float) -> datetime:
    """Return *jd* as a whole-second aware UTC datetime (nearest second)."""
    moment = timeutils.jd_to_utc(jd)
    remainder = timedelta(microseconds=moment.microsecond)
    if remainder >= timedelta(microseconds=500_000):
        return moment + timedelta(microseconds=1_000_000) - remainder
    return moment - remainder


def day_line_crossings(site: observer.Observer) -> tuple[float, ...]:
    """Return the Julian dates the Sun crosses Beacon's day line on BRACKET_DATE.

    Read out of the model's own :func:`skymodel.twilight.twilight_boundaries`
    crossings of the :data:`skymodel.twilight.HORIZON_DEG` limit (the
    ``civil``/``day`` transitions), not from an almanac: these are the same
    instants the twilight ladder test measures against Skyfield to a few seconds,
    so the bracket instants below sit around the sunrise and sunset the app will
    actually draw.
    """
    crossings = [
        boundary.jd
        for boundary in twilight.twilight_boundaries(BRACKET_DATE, site)
        if {boundary.from_class, boundary.to_class} == {twilight.CIVIL, twilight.DAY}
    ]
    if len(crossings) != 2:
        raise RuntimeError(
            f"generate_vectors: expected the sunrise and sunset of {BRACKET_DATE} at "
            f"{site.latitude_degrees}, {site.longitude_degrees} to give 2 civil/day "
            f"crossings, got {len(crossings)}: {crossings}"
        )
    return tuple(crossings)


def bracket_instants(site: observer.Observer) -> tuple[datetime, ...]:
    """Return the six instants bracketing that sunrise and sunset.

    For each crossing: the crossing itself rounded to the nearest second, and the
    same instant half an hour either side.  All three are whole seconds, so they
    are fixed text in the committed files even though their times were derived.
    """
    offset = timedelta(seconds=BRACKET_OFFSET_SECONDS)
    instants: list[datetime] = []
    for jd in day_line_crossings(site):
        crossing = whole_second_utc(jd)
        instants.extend((crossing - offset, crossing, crossing + offset))
    return tuple(instants)


def build_instants(site: observer.Observer) -> tuple[datetime, ...]:
    """Return the 20 committed instants in chronological order."""
    instants = sorted(
        [*(parse_instant(iso) for iso in FIXED_INSTANTS), *bracket_instants(site)]
    )
    if len(instants) != 20:
        raise RuntimeError(
            f"generate_vectors: expected 20 instants, built {len(instants)}: "
            f"{[format_instant(moment) for moment in instants]}"
        )
    if len({format_instant(moment) for moment in instants}) != len(instants):
        raise RuntimeError("generate_vectors: the 20 instants are not all distinct")
    if REFERENCE_INSTANT not in {format_instant(moment) for moment in instants}:
        raise RuntimeError(f"generate_vectors: {REFERENCE_INSTANT} is not an instant")
    return tuple(instants)


INSTANTS = build_instants(observer.BEACON)


def load_catalog_records() -> list[catalog.StarRecord]:
    """Return the committed BSC5 catalog, skipping the entries with no position."""
    return catalog.load_catalog(CATALOG_PATH)


def select_stars(records: list[catalog.StarRecord]) -> tuple[catalog.StarRecord, ...]:
    """Return the :data:`STAR_COUNT` committed stars, ordered by ``(vmag, hr)``.

    The set is :data:`NAMED_STAR_HRS` plus the brightest non-named catalog stars
    that fill the remaining slots, i.e. ``catalog.brightest`` with the four named
    stars held back from the cut.  :func:`skymodel.catalog.brightest` sorts on
    ``(vmag, hr)``, which is a total order on unique HR numbers: the same catalog
    always gives the same 50 stars in the same order, and the C port reproduces
    the selection with one comparator instead of depending on the order the file
    was read in.

    :raises RuntimeError: when the catalog cannot fill the count, or does not hold
    one of the named HRs (a mis-sliced HR column, or a catalog that dropped it).
    """
    named: list[catalog.StarRecord] = []
    for hr in NAMED_STAR_HRS:
        record = catalog.by_hr(records, hr)
        if record is None:
            raise RuntimeError(
                f"generate_vectors: the catalog has no HR {hr}, so a named star "
                "cannot be committed"
            )
        named.append(record)
    named_hrs = {record.hr for record in named}
    fill_count = STAR_COUNT - len(named)
    if fill_count < 0:
        raise RuntimeError(
            f"generate_vectors: {len(NAMED_STAR_HRS)} named stars do not fit "
            f"STAR_COUNT={STAR_COUNT}"
        )
    fillers = [
        record
        for record in catalog.brightest(records, STAR_COUNT + len(named_hrs))
        if record.hr not in named_hrs
    ]
    if len(fillers) < fill_count:
        raise RuntimeError(
            f"generate_vectors: asked for {fill_count} filler stars, the catalog "
            f"gave {len(fillers)}"
        )
    selected = sorted(named + fillers[:fill_count], key=lambda record: (record.vmag, record.hr))
    if len(selected) != STAR_COUNT:
        raise RuntimeError(
            f"generate_vectors: asked for {STAR_COUNT} stars, the catalog gave "
            f"{len(selected)}"
        )
    missing = sorted(named_hrs - {record.hr for record in selected})
    if missing:
        raise RuntimeError(f"generate_vectors: named stars dropped by the cut: {missing}")
    return tuple(selected)


# ---------------------------------------------------------------------------
# One instant's answers
# ---------------------------------------------------------------------------


def sidereal_times(jd: float, site: observer.Observer) -> tuple[float, float]:
    """Return ``(gmst_hours, lst_hours)`` at *jd* for *site*.

    One pair per instant, committed once, so the C port checks its sidereal chain
    against these numbers rather than against the numbers its own body calls
    happen to carry.  ``lst_hours`` is built from *site*'s east-positive longitude,
    i.e. Beacon's -73.9713, which is the sign convention the whole model depends on.
    """
    gmst = timeutils.gmst_hours(jd)
    return gmst, timeutils.lst_hours(gmst, site.longitude_degrees)


def star_blocks(
    stars: tuple[catalog.StarRecord, ...],
    jd: float,
    lst: float,
    site: observer.Observer,
) -> list[dict[str, Any]]:
    """Return the 50 committed stars' of-date place and Beacon alt/az.

    The catalog numbers are J2000; they are precessed with
    :func:`skymodel.coordinates.precess` and put through the same
    :func:`skymodel.coordinates.altaz_from_equatorial` the Sun, the Moon and the
    planets use, so the vectors carry the whole chain a star goes through in the
    renderer: precession, hour angle, horizon frame.
    """
    blocks: list[dict[str, Any]] = []
    for star in stars:
        ra_hours, dec_degrees = coordinates.precess(star.ra_hours, star.dec_degrees, jd)
        altitude, azimuth = coordinates.altaz_from_equatorial(
            ra_hours, dec_degrees, lst, site.latitude_degrees
        )
        blocks.append(
            {
                "hr": star.hr,
                "name": star.name,
                "vmag": star.vmag,
                "ra_hours": ra_hours,
                "dec_degrees": dec_degrees,
                "altitude_degrees": altitude,
                "azimuth_degrees": azimuth,
            }
        )
    return blocks


def sun_block(jd: float, lst: float, site: observer.Observer) -> dict[str, Any]:
    """Return the apparent Sun's of-date place, distance and Beacon alt/az."""
    ra_hours, dec_degrees, distance_au = sun.sun_apparent_position(jd)
    altitude, azimuth = coordinates.altaz_from_equatorial(
        ra_hours, dec_degrees, lst, site.latitude_degrees
    )
    return {
        "ra_hours": ra_hours,
        "dec_degrees": dec_degrees,
        "distance_au": distance_au,
        "altitude_degrees": altitude,
        "azimuth_degrees": azimuth,
    }


def moon_block(jd: float, lst: float, site: observer.Observer) -> dict[str, Any]:
    """Return the Moon's geocentric place, distance, Beacon alt/az and its phase.

    The place is the geocentric one :func:`skymodel.moon.moon_geocentric_position`
    answers, turned into the horizon frame by the same conversion as everything
    else: the ~1 deg the geocentric place is off what Beacon sees is the horizontal
    parallax in ``parallax_degrees``, which is committed next to it so the C port
    can see that the model deliberately does not apply it (docs/ACCURACY.md's Moon
    section), rather than hunting for a missing term.
    """
    ra_hours, dec_degrees, distance_km = moon.moon_geocentric_position(jd)
    altitude, azimuth = coordinates.altaz_from_equatorial(
        ra_hours, dec_degrees, lst, site.latitude_degrees
    )
    return {
        "ra_hours": ra_hours,
        "dec_degrees": dec_degrees,
        "distance_km": distance_km,
        "altitude_degrees": altitude,
        "azimuth_degrees": azimuth,
        "parallax_degrees": moon.moon_parallax_degrees(jd),
        "phase_angle_degrees": moon.moon_phase_angle_degrees(jd),
        "illuminated_fraction": moon.illuminated_fraction(jd),
        "age_days": moon.moon_age_days(jd),
        "phase_name": moon.phase_name(jd),
    }


def planet_blocks(jd: float, lst: float, site: observer.Observer) -> list[dict[str, Any]]:
    """Return the eight planets' of-date place, distance and Beacon alt/az.

    Both public entry points are called: :func:`skymodel.planets.planet_geocentric_radec`
    for the place and :func:`skymodel.planets.planet_altaz` for the horizon frame.
    They are checked against each other here, so the committed alt/az is provably the
    committed RA/Dec through the committed sidereal time, which is exactly the identity
    a C port has to keep.
    """
    blocks: list[dict[str, Any]] = []
    for name in PLANET_NAMES:
        ra_hours, dec_degrees, distance_au = planets.planet_geocentric_radec(name, jd)
        altitude, azimuth, altaz_distance = planets.planet_altaz(name, jd, site)
        from_radec = coordinates.altaz_from_equatorial(
            ra_hours, dec_degrees, lst, site.latitude_degrees
        )
        if (altitude, azimuth) != from_radec or altaz_distance != distance_au:
            raise RuntimeError(
                f"generate_vectors: {name} at jd {jd}: planet_altaz gave "
                f"{(altitude, azimuth, altaz_distance)}, its own RA/Dec through "
                f"altaz_from_equatorial gave {(*from_radec, distance_au)}"
            )
        blocks.append(
            {
                "name": name,
                "ra_hours": ra_hours,
                "dec_degrees": dec_degrees,
                "distance_au": distance_au,
                "altitude_degrees": altitude,
                "azimuth_degrees": azimuth,
            }
        )
    return blocks


def twilight_block(jd: float, site: observer.Observer) -> dict[str, Any]:
    """Return the Sun's geometric altitude at *site* and the twilight class it sorts to."""
    altitude = twilight.sun_altitude(jd, site)
    return {"sun_altitude_degrees": altitude, "class": twilight.twilight_class(altitude)}


def build_instant_outputs(
    moment: datetime,
    stars: tuple[catalog.StarRecord, ...],
    site: observer.Observer = observer.BEACON,
) -> dict[str, Any]:
    """Return one instant's record: sidereal time, twilight, Sun, Moon, planets, stars."""
    jd = timeutils.julian_date_from_utc(moment)
    gmst, lst = sidereal_times(jd, site)
    return {
        "instant": format_instant(moment),
        "jd": jd,
        "gmst_hours": gmst,
        "lst_hours": lst,
        "twilight": twilight_block(jd, site),
        "sun": sun_block(jd, lst, site),
        "moon": moon_block(jd, lst, site),
        "planets": planet_blocks(jd, lst, site),
        "stars": star_blocks(stars, jd, lst, site),
    }


def assert_float32_outputs(records: list[dict[str, Any]]) -> None:
    """Refuse to commit a positional value that is not exactly a float32.

    The vectors are the float32 contract, so this is checked here rather than left
    to the C side to discover: a value that needs more than 24 bits means a call
    went around :mod:`skymodel.precision` and the number the C port is being asked
    to match was never a console number.
    """
    for record in records:
        for block_name, fields in FLOAT32_FIELDS.items():
            block = record[block_name]
            samples = block if isinstance(block, list) else [block]
            for sample in samples:
                for field in fields:
                    value = sample[field]
                    if not precision.is_f32(value):
                        body = sample.get("name", sample.get("hr", block_name))
                        raise AssertionError(
                            f"generate_vectors: {record['instant']} {block_name} {body} "
                            f"{field} = {value!r} is not float32-representable"
                        )


# ---------------------------------------------------------------------------
# The two documents
# ---------------------------------------------------------------------------


def build_observer_block(site: observer.Observer) -> dict[str, Any]:
    """Return the observing site the whole vector set was computed at.

    ``longitude_degrees`` is east-positive, so Beacon's 73.9713° W is -73.9713;
    ``lst_offset_hours`` is committed beside it because it is the number the C
    port's ``lst`` line has to reproduce (longitude/15, negative west of Greenwich).
    """
    return {
        "name": observer.OBSERVER_NAME,
        "latitude_degrees": site.latitude_degrees,
        "longitude_degrees": site.longitude_degrees,
        "elevation_m": site.elevation_m,
        "lst_offset_hours": site.lst_offset_hours,
    }


def build_instants_document(
    stars: tuple[catalog.StarRecord, ...],
    instants: tuple[datetime, ...] = INSTANTS,
) -> dict[str, Any]:
    """Return the inputs document: site, model version, the 50 HRs, the 20 instants."""
    return {
        "generated_by": "tools/generate_vectors.py",
        "instant_count": len(instants),
        "instants": [format_instant(moment) for moment in instants],
        "model_version": skymodel.__version__,
        "observer": build_observer_block(observer.BEACON),
        "planet_names": list(PLANET_NAMES),
        "reference_instant": REFERENCE_INSTANT,
        "schema": SCHEMA_VERSION,
        "star_count": len(stars),
        "star_hrs": [star.hr for star in stars],
    }


def build_model_outputs(
    stars: tuple[catalog.StarRecord, ...],
    instants: tuple[datetime, ...] = INSTANTS,
) -> dict[str, Any]:
    """Return the answers document: the tolerance contract plus one record per instant."""
    records = [build_instant_outputs(moment, stars) for moment in instants]
    assert_float32_outputs(records)
    return {
        "categorical_fields": list(CATEGORICAL_FIELDS),
        "counts": {
            "instants": len(instants),
            "planets": len(PLANET_NAMES),
            "stars": len(stars),
        },
        "format": {
            "decimals": FLOAT_DECIMALS,
            "key_order": "sorted",
            "precision": (
                "angles, positions and alt/az are float32 (skymodel.precision); "
                "jd, gmst_hours and lst_hours stay double, as skymodel.precision "
                "requires of Julian-date bookkeeping"
            ),
        },
        "generated_by": "tools/generate_vectors.py",
        "model_version": skymodel.__version__,
        "observer": build_observer_block(observer.BEACON),
        "records": records,
        "schema": SCHEMA_VERSION,
        "tolerance_basis": BASIS,
        "tolerances_days": TOLERANCES_DAY,
        "tolerances_degrees": TOLERANCES_DEGREES,
        "tolerances_hours": TOLERANCES_HOURS,
        "tolerances_relative": TOLERANCES_RELATIVE,
        "tolerances_unitless": TOLERANCES_UNITLESS,
    }


# ---------------------------------------------------------------------------
# Canonical JSON: sorted keys, fixed 6-decimal numbers, no host anything
# ---------------------------------------------------------------------------


def format_number(value: float) -> str:
    """Return *value* with :data:`FLOAT_DECIMALS` decimals, never as ``-0.000000``.

    Fixed decimals rather than ``repr``: the committed text is what the C side
    diffs against, and ``repr`` of a float32-representable value can switch to
    exponent form (``1e-06``) or print a different number of digits depending on
    the value.  A negative value that rounds to zero is written unsigned so the
    text is stable across the tiny sign flips a float32 subtraction produces.
    """
    number = float(value)
    if math.isnan(number) or math.isinf(number):
        raise ValueError(f"generate_vectors: refusing to commit the non-finite {number!r}")
    text = f"{number:.{FLOAT_DECIMALS}f}"
    if text.startswith("-") and float(text) == 0.0:
        return text[1:]
    return text


def render_json(value: JsonValue, indent: int = 0) -> str:
    """Return *value* as canonical JSON text: sorted keys, two-space indent."""
    pad = "  " * indent
    if isinstance(value, dict):
        if not value:
            return "{}"
        lines = [
            f"{'  ' * (indent + 1)}{json.dumps(key)}: {render_json(value[key], indent + 1)}"
            for key in sorted(value)
        ]
        return "{\n" + ",\n".join(lines) + "\n" + pad + "}"
    if isinstance(value, (list, tuple)):
        if not value:
            return "[]"
        lines = [f"{'  ' * (indent + 1)}{render_json(item, indent + 1)}" for item in value]
        return "[\n" + ",\n".join(lines) + "\n" + pad + "]"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=True)
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return format_number(value)
    raise TypeError(f"generate_vectors: cannot commit a {type(value).__name__}")


def write_json(path: Path, document: JsonValue) -> str:
    """Write *document* to *path* as canonical JSON and return the text written."""
    text = render_json(document)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"{text}\n", encoding="utf-8")
    return text


def documents(stars: tuple[catalog.StarRecord, ...]) -> dict[Path, JsonValue]:
    """Return both committed documents, keyed by the path each one belongs at."""
    return {
        INSTANTS_PATH: build_instants_document(stars),
        MODEL_OUTPUTS_PATH: build_model_outputs(stars),
    }


def first_difference(committed: str, fresh: str) -> tuple[int, str, str]:
    """Return the 1-based line number where the two texts differ, plus both lines."""
    committed_lines = committed.splitlines()
    fresh_lines = fresh.splitlines()
    shared = min(len(committed_lines), len(fresh_lines))
    for index in range(shared):
        if committed_lines[index] != fresh_lines[index]:
            return index + 1, committed_lines[index], fresh_lines[index]
    if len(committed_lines) != len(fresh_lines):
        which = committed_lines if len(committed_lines) > shared else fresh_lines
        return shared + 1, "<missing>", which[shared]
    return 0, "", ""


def check(rendered: dict[Path, str]) -> int:
    """Compare the freshly rendered texts with the committed files; 0 when identical."""
    failures = 0
    for path, fresh in rendered.items():
        if not path.is_file():
            print(f"MISSING {path.relative_to(ROOT)}: run 'make vectors'")
            failures += 1
            continue
        committed = path.read_text(encoding="utf-8")
        fresh_text = f"{fresh}\n"
        if committed == fresh_text:
            print(f"OK {path.relative_to(ROOT)}: {len(fresh.splitlines())} lines unchanged")
            continue
        line, old, new = first_difference(committed, fresh_text)
        committed_lines = committed.splitlines()
        fresh_lines = fresh.splitlines()
        print(
            f"DRIFT {path.relative_to(ROOT)}: {len(committed_lines)} committed lines vs "
            f"{len(fresh_lines)} regenerated"
        )
        print(f"DRIFT first difference at line {line}:")
        print(f"  committed:   {old}")
        print(f"  regenerated: {new}")
        failures += 1
    return 1 if failures else 0


def main(argv: Sequence[str] | None = None) -> int:
    """Regenerate the vectors, or check them against the committed files with --check."""
    parser = argparse.ArgumentParser(
        description=(
            "Regenerate tests/vectors/instants.json and tests/vectors/model_outputs.json "
            "from the Python reference model, or, with --check, regenerate them in memory "
            "and fail if they differ from the committed files."
        )
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="write nothing; exit 1 if the committed vectors are not exactly what the model gives",
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=None,
        help=(
            "write the two files into this directory instead of tests/vectors/, so a "
            "regeneration can be compared with the committed files without touching them"
        ),
    )
    arguments = parser.parse_args(argv)

    stars = select_stars(load_catalog_records())
    rendered = {path: render_json(document) for path, document in documents(stars).items()}
    if arguments.check:
        return check(rendered)

    if arguments.out_dir is not None:
        for path, fresh in rendered.items():
            target = arguments.out_dir / path.name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(f"{fresh}\n", encoding="utf-8")
            print(f"wrote {target}: {len(fresh.splitlines())} lines")
        print(
            f"schema {SCHEMA_VERSION}, {len(INSTANTS)} instants, {STAR_COUNT} stars "
            f"(V {stars[0].vmag}..{stars[-1].vmag}, {len(NAMED_STAR_HRS)} named), "
            f"{len(PLANET_NAMES)} planets per instant"
        )
        return 0

    for path, fresh in rendered.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"{fresh}\n", encoding="utf-8")
        print(f"wrote {path.relative_to(ROOT)}: {len(fresh.splitlines())} lines")
    print(
        f"schema {SCHEMA_VERSION}, {len(INSTANTS)} instants, {STAR_COUNT} stars "
        f"(V {stars[0].vmag}..{stars[-1].vmag}, {len(NAMED_STAR_HRS)} named), "
        f"{len(PLANET_NAMES)} planets per instant"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
