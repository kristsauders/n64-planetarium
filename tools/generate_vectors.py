"""Generate the committed float32 vector contract (docs/PLAN.md step 1, bead N64P-1/6).

What this writes
----------------

``tests/vectors/instants.json``  — the inputs: the Beacon observer, the model
version, the 50 Harvard Revised numbers of the selected star set, and the 20
fixed UTC instants.

``tests/vectors/model_outputs.json``  — the answers: one record per instant with
``jd``, ``gmst_hours``, ``lst_hours``, ``twilight``, ``sun``, ``moon``, the eight
planets and the 50 stars, plus the tolerance maps the C port compares against.
It also carries the ``localtime`` block: the wall-clock readings the US Eastern
DST rule of :mod:`skymodel.localtime` is committed against -- every 2026-2030
transition Sunday's boundary instants, the fixed fallback instant as Beacon
local time, and readings outside the rule window -- each with the local fields,
the offset the rule applied, the DST flag and the resulting UTC Julian date.

``tests/vectors/site_crosscheck.json``  — the same model, the same 20 instants, at
the two polar sites :mod:`tests.test_twilight` uses for its polar-day, polar-night
and partial-ladder cases (:data:`CROSSCHECK_SITES`, i.e. 78° N and 78° S at 15° E):
one record per site and instant with ``gmst_hours``, ``lst_hours``, the twilight
class, and the Sun's, the Moon's, the eight planets' and the 50 stars' place,
horizon frame and distance.  It borrows the Beacon contract's tolerance bands and
adds no new one; its point is that a hemisphere-flipped horizon frame, or a latitude
used where a colatitude was meant, is invisible in the Beacon records alone.

``tests/vectors/sky_vectors.h``  — the same contract as C data: the 20 instants as
UTC calendar components with their committed Julian dates, the 50 star inputs, the
8 planet names, the observer block, one array per committed output field, and a
``{field, value}`` band per tolerance map, so the console test reads its numbers and
its margins out of one generated file instead of parsing JSON.  It is written by the
same run, from the same documents, through the same number formatter, and it carries
the cross-check records the same way: a ``SkySite`` table and one
``SKY_SITE_XCHECK_<SITE>_<FIELD>`` array per committed cross-check field.  The
localtime family lands the same way: a ``SkyLocaltime`` table with its label array
and the family's JD tolerance define beside it.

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
    localtime,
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
    "CATEGORICAL_ARRAYS",
    "CATEGORICAL_FIELDS",
    "CROSSCHECK_ARRAY_PREFIX",
    "CROSSCHECK_BLOCK_FIELDS",
    "CROSSCHECK_FLOAT32_FIELDS",
    "CROSSCHECK_HEADER_BLOCKS",
    "CROSSCHECK_HEADER_SKIP",
    "CROSSCHECK_PATH",
    "CROSSCHECK_SITES",
    "CROSSCHECK_SITE_ARRAY",
    "C_HEADER_PATH",
    "DOUBLE_FIELDS",
    "FIXED_INSTANTS",
    "FLOAT32_FIELDS",
    "FLOAT_DECIMALS",
    "INSTANTS",
    "LOCALTIME_BASE_OFFSET_HOURS",
    "LOCALTIME_DAY_BEFORE_HOUR",
    "LOCALTIME_JD_PATH",
    "LOCALTIME_JD_TOLERANCE_DAYS",
    "LOCALTIME_OUTSIDE_INSTANTS",
    "LOCALTIME_RECORD_COUNT",
    "LOCALTIME_RECORD_FIELDS",
    "NAMED_STAR_HRS",
    "PLANET_NAMES",
    "REFERENCE_INSTANT",
    "SCHEMA_VERSION",
    "STAR_COUNT",
    "STAR_INPUT_ARRAYS",
    "TOLERANCES_DAY",
    "TOLERANCES_DEGREES",
    "TOLERANCES_HOURS",
    "TOLERANCES_RELATIVE",
    "TOLERANCES_UNITLESS",
    "JsonValue",
    "assert_crosscheck_contract",
    "assert_float32_outputs",
    "assert_localtime_contract",
    "assert_tolerance_contract",
    "bracket_instants",
    "build_crosscheck_instant_outputs",
    "build_instant_outputs",
    "build_instants",
    "build_instants_document",
    "build_localtime_block",
    "build_localtime_records",
    "build_model_outputs",
    "build_observer_block",
    "build_site_crosscheck_document",
    "c_identifier",
    "check",
    "committed_field_paths",
    "crosscheck_identifier",
    "day_line_crossings",
    "documents",
    "dst_transition_sundays",
    "fallback_local_fields",
    "first_difference",
    "format_instant",
    "format_number",
    "load_catalog_records",
    "localtime_field_paths",
    "localtime_instants",
    "main",
    "moon_block",
    "parse_instant",
    "planet_blocks",
    "render_c_header",
    "render_json",
    "render_texts",
    "select_stars",
    "sidereal_times",
    "star_blocks",
    "sun_block",
    "tolerance_bands",
    "twilight_block",
    "whole_second_utc",
    "write_json",
]

VECTOR_DIR = ROOT / "tests" / "vectors"
INSTANTS_PATH = VECTOR_DIR / "instants.json"
MODEL_OUTPUTS_PATH = VECTOR_DIR / "model_outputs.json"
CROSSCHECK_PATH = VECTOR_DIR / "site_crosscheck.json"
C_HEADER_PATH = VECTOR_DIR / "sky_vectors.h"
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

#: Fields compared exactly rather than within a band: the instant labels, the
#: body and star identities, and the local-time family's wall-clock fields,
#: applied offset and DST flag.  "Categorical" means "compared exactly", not
#: "a string": ``stars.hr`` is an exact integer and the family's ``dst`` an
#: exact flag, and the family's ``jd`` is the one banded field of the family.
CATEGORICAL_FIELDS: tuple[str, ...] = (
    "instant",
    "twilight.class",
    "moon.phase_name",
    "stars.hr",
    "stars.name",
    "planets.name",
    "localtime.local",
    "localtime.year",
    "localtime.month",
    "localtime.day",
    "localtime.hour",
    "localtime.minute",
    "localtime.second",
    "localtime.offset_hours",
    "localtime.dst",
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

#: Committed fields that deliberately stay doubles: :mod:`skymodel.precision`
#: requires Julian-date and sidereal-time bookkeeping to be double, so these are
#: banded but not float32-checked, in the Beacon records and in the cross-check.
DOUBLE_FIELDS: frozenset[str] = frozenset({"jd", "gmst_hours", "lst_hours"})

# ---------------------------------------------------------------------------
# The local-time family: the US Eastern DST rule's reference readings
# ---------------------------------------------------------------------------

#: The base UTC offset the family converts at, hours: the US Eastern standard
#: offset, the value the app's build-time offset knob carries and the offset
#: :func:`skymodel.localtime.jd_from_local` applies when DST is off.
LOCALTIME_BASE_OFFSET_HOURS = localtime.US_EASTERN_STANDARD_OFFSET_HOURS

#: The band the family's UTC Julian date comparison is held to, days.  The
#: conversion is exact calendar arithmetic on both sides, so this states the
#: same 1e-6 day as the Beacon ``jd`` band.  It is declared here, in the JSON
#: ``localtime`` block's ``jd_tolerance_days`` and in the header's
#: ``SKY_LOCALTIME_JD_TOLERANCE_DAYS``, beside the comparison it bounds rather
#: than as a row of the ``SKY_TOLERANCES_*`` tables: those tables are the sky
#: harness's per-field contract, and docs/ACCURACY.md records a measured C
#: worst for every field they carry -- a measurement the localtime family,
#: compared by the UTC harness that comes with the C port, has not yet earned.
LOCALTIME_JD_TOLERANCE_DAYS = 1e-6

#: The dotted field path of the family's UTC Julian date: the field the family's
#: own tolerance band bands, named the way :func:`tolerance_bands` names every
#: band, by the field path it bands.
LOCALTIME_JD_PATH = "localtime.jd"

#: The neutral hour the day before each transition Sunday is read at, local:
#: far from the 02:00 transition hour on either side of it.
LOCALTIME_DAY_BEFORE_HOUR = 12

#: The local wall-clock readings outside the rule window, as
#: ``YYYY-MM-DDTHH:MM:SS`` local time: the two years just outside 2026-2030 the
#: PRD names, in both seasons, where the base offset must apply with DST off
#: (interview Q01b).  They are inputs, typed once here; every answer beside them
#: comes out of :mod:`skymodel.localtime`.
LOCALTIME_OUTSIDE_INSTANTS: tuple[str, ...] = (
    "2025-01-15T12:00:00",
    "2025-07-15T12:00:00",
    "2031-01-15T12:00:00",
    "2031-07-15T12:00:00",
)

#: The fields every localtime record carries, in the order the C struct reads
#: them: the wall-clock reading and its label, the offset the rule applied to
#: it, the DST flag the rule set, and the UTC Julian date it converts to.
LOCALTIME_RECORD_FIELDS: tuple[str, ...] = (
    "local",
    "year",
    "month",
    "day",
    "hour",
    "minute",
    "second",
    "offset_hours",
    "dst",
    "jd",
)

#: The record count the family commits: four readings on each of the ten
#: transition Sundays (noon the day before, and 01:59, 02:00 and 02:01 on the
#: Sunday itself), the fixed fallback instant as a Beacon local reading, and the
#: four outside readings.  :func:`build_localtime_records` refuses any other
#: count rather than committing a family that quietly lost a row.
LOCALTIME_RECORD_COUNT = 45

# ---------------------------------------------------------------------------
# The site cross-check: the same model at two polar sites
# ---------------------------------------------------------------------------

#: The two sites the cross-check pass runs the whole model at, with the key each
#: one is committed under.  They are the sites :mod:`tests.test_twilight` uses for
#: its polar-day, polar-night and partial-ladder cases (78° N and its Antarctic
#: mirror at 15° E, :data:`skymodel.observer.Observer` defaults for the height), so
#: this file and that test agree on one site pair without either side inventing a
#: third.  At those latitudes the Sun reaches altitudes Beacon never sees and every
#: altitude and azimuth flips sign with the hemisphere, which is what the cross-check
#: is for: the Beacon records alone cannot tell a hemisphere-flipped horizon frame
#: from a correct one.
CROSSCHECK_SITES: tuple[tuple[str, str, observer.Observer], ...] = (
    ("arctic", "Arctic cross-check site", observer.Observer(78.0, 15.0)),
    ("antarctic", "Antarctic cross-check site", observer.Observer(-78.0, 15.0)),
)

#: The committed fields of each cross-check record block.  They are a subset of the
#: Beacon record's fields: the site-dependent answers the cross-check exists to
#: compare (place, horizon frame, distance, twilight class) and the identity fields
#: that name the body, and none of the Beacon-only extras (the Moon's phase ladder,
#: the catalog Vmag) that a site cannot change.
CROSSCHECK_BLOCK_FIELDS: dict[str, tuple[str, ...]] = {
    "twilight": ("class",),
    "sun": (
        "ra_hours",
        "dec_degrees",
        "distance_au",
        "altitude_degrees",
        "azimuth_degrees",
    ),
    "moon": (
        "ra_hours",
        "dec_degrees",
        "distance_km",
        "altitude_degrees",
        "azimuth_degrees",
        "parallax_degrees",
    ),
    "planets": (
        "name",
        "ra_hours",
        "dec_degrees",
        "distance_au",
        "altitude_degrees",
        "azimuth_degrees",
    ),
    "stars": ("hr", "ra_hours", "dec_degrees", "altitude_degrees", "azimuth_degrees"),
}

#: The float32 guard as it applies to a cross-check record: the same field map the
#: Beacon records are held to, restricted to the fields a cross-check record carries.
CROSSCHECK_FLOAT32_FIELDS: dict[str, tuple[str, ...]] = {
    block: tuple(field for field in fields if field in CROSSCHECK_BLOCK_FIELDS[block])
    for block, fields in FLOAT32_FIELDS.items()
}

#: Cross-check paths the header does not repeat per site are the ones listed in
#: :data:`CATEGORICAL_ARRAYS` below: one committed array already carries the star
#: inputs, the planet names and the instants for every site.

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
# The tolerance contract, as the generator itself enforces it
# ---------------------------------------------------------------------------


def committed_field_paths(records: Sequence[dict[str, Any]]) -> set[str]:
    """Return the dotted ``block.field`` paths of every value in every record."""
    paths: set[str] = set()
    for record in records:
        for block, value in record.items():
            if isinstance(value, dict):
                paths.update(f"{block}.{field}" for field in value)
            elif isinstance(value, list):
                for sample in value:
                    if isinstance(sample, dict):
                        paths.update(f"{block}.{field}" for field in sample)
            else:
                paths.add(block)
    return paths


def tolerance_bands() -> dict[str, float]:
    """Return every committed band, keyed by the field path it bands.

    :raises RuntimeError: when a field is banded in two maps, which would let the
    C port pick whichever of the two it liked.
    """
    bands: dict[str, float] = {}
    for table in (
        TOLERANCES_DEGREES,
        TOLERANCES_HOURS,
        TOLERANCES_DAY,
        TOLERANCES_RELATIVE,
        TOLERANCES_UNITLESS,
    ):
        for field, value in table.items():
            if field in bands:
                raise RuntimeError(
                    f"generate_vectors: {field} is banded in two tolerance maps"
                )
            bands[field] = value
    return bands


def assert_tolerance_contract(
    records: Sequence[dict[str, Any]],
    *,
    where: str,
    extra_fields: frozenset[str] = frozenset(),
    extra_bands: frozenset[str] = frozenset(),
) -> None:
    """Refuse to emit a record set whose fields are not fully banded.

    Every committed field has to land in exactly one tolerance map or in
    :data:`CATEGORICAL_FIELDS`; a field in neither would reach the C port with no
    stated margin, and a band naming no committed field would hide a field that was
    dropped from the records.  Both are generator errors here rather than a gap the
    C side discovers.

    *extra_fields* and *extra_bands* name the committed field paths and band keys
    of a companion family -- the ``localtime`` block -- that shares the document
    but not these records, so the check neither calls them uncommitted nor calls
    their band an orphan.  They default to empty, which is the Beacon-only view;
    the family's own shape is :func:`assert_localtime_contract`'s job.
    """
    bands = tolerance_bands()
    band_keys = bands.keys() | extra_bands
    categorical = set(CATEGORICAL_FIELDS)
    fields = committed_field_paths(records) | extra_fields
    unbanded = sorted(fields - band_keys - categorical)
    if unbanded:
        raise RuntimeError(
            f"generate_vectors: {where} fields with no tolerance band and no "
            f"categorical entry: {unbanded}"
        )
    uncommitted = sorted(band_keys - fields)
    if uncommitted:
        raise RuntimeError(
            f"generate_vectors: {where} tolerance bands naming no committed field: "
            f"{uncommitted}"
        )
    uncategorised = sorted(categorical - fields)
    if uncategorised:
        raise RuntimeError(
            f"generate_vectors: {where} categorical fields naming no committed field: "
            f"{uncategorised}"
        )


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


def assert_float32_outputs(
    records: list[dict[str, Any]],
    *,
    fields: dict[str, tuple[str, ...]] | None = None,
) -> None:
    """Refuse to commit a positional value that is not exactly a float32.

    The vectors are the float32 contract, so this is checked here rather than left
    to the C side to discover: a value that needs more than 24 bits means a call
    went around :mod:`skymodel.precision` and the number the C port is being asked
    to match was never a console number.

    *fields* is the block → field map to hold the records to; it defaults to
    :data:`FLOAT32_FIELDS`, and the cross-check pass passes
    :data:`CROSSCHECK_FLOAT32_FIELDS`, i.e. the same map restricted to the fields a
    cross-check record carries.
    """
    field_map = FLOAT32_FIELDS if fields is None else fields
    for record in records:
        for block_name, block_fields in field_map.items():
            block = record[block_name]
            samples = block if isinstance(block, list) else [block]
            for sample in samples:
                for field in block_fields:
                    value = sample[field]
                    if not precision.is_f32(value):
                        body = sample.get("name", sample.get("hr", block_name))
                        raise AssertionError(
                            f"generate_vectors: {record['instant']} {block_name} {body} "
                            f"{field} = {value!r} is not float32-representable"
                        )


# ---------------------------------------------------------------------------
# The local-time family: readings, records and their contract
# ---------------------------------------------------------------------------


def _fields_of(moment: datetime) -> tuple[int, int, int, int, int, int]:
    """Return *moment*'s calendar fields in the C ``struct sky_local_time`` order."""
    return (moment.year, moment.month, moment.day, moment.hour, moment.minute, moment.second)


def dst_transition_sundays() -> tuple[date, ...]:
    """Return the ten 2026-2030 DST transition Sundays, in chronological order.

    The second Sunday of March and the first Sunday of November of every year the
    rule covers, derived from :func:`skymodel.localtime.second_sunday_of_march`
    and :func:`skymodel.localtime.first_sunday_of_november` -- the rule's own
    calendar arithmetic, never a pasted table of Sundays.
    """
    sundays: list[date] = []
    for year in range(localtime.DST_FIRST_YEAR, localtime.DST_LAST_YEAR + 1):
        sundays.append(localtime.second_sunday_of_march(year))
        sundays.append(localtime.first_sunday_of_november(year))
    return tuple(sundays)


def fallback_local_fields() -> tuple[int, int, int, int, int, int]:
    """Return the fixed fallback instant as a Beacon local wall-clock reading.

    Derived, not typed: :data:`REFERENCE_INSTANT` is deep night after the 2026
    DST end, so the standard offset applies there and the local reading is the
    instant moved by that offset -- with the rule checked to agree, so the family
    can never commit a fallback reading the rule would convert somewhere else.

    :raises RuntimeError: when the rule places the reference instant inside the
    DST window, which would make the fixed instant's local reading ambiguous with
    the family's purpose.
    """
    moment = parse_instant(REFERENCE_INSTANT)
    local = moment + timedelta(hours=localtime.US_EASTERN_STANDARD_OFFSET_HOURS)
    if localtime.is_dst(local.year, local.month, local.day, local.hour):
        raise RuntimeError(
            f"generate_vectors: {REFERENCE_INSTANT} reads as DST local time, so the "
            "fixed fallback instant has no unambiguous Beacon local reading"
        )
    return _fields_of(local)


def localtime_instants() -> tuple[tuple[int, int, int, int, int, int], ...]:
    """Return every committed local reading, sorted into local chronological order.

    Four readings on each of the ten 2026-2030 DST transition Sundays -- noon the
    day before, and 01:59, 02:00 and 02:01 on the Sunday itself, straddling the
    rule's 02:00 local transition hour on both sides of the spring-forward gap
    and the fall-back fold -- plus the fixed fallback instant as a Beacon local
    reading, plus the :data:`LOCALTIME_OUTSIDE_INSTANTS` readings.  The transition
    Sundays come from :func:`dst_transition_sundays`, the rule's own arithmetic,
    and no reading is typed in by hand except the documented outside ones.

    :raises RuntimeError: when an outside reading sits inside the rule window or
    carries a timezone, or when the readings are not all distinct.
    """
    instants: list[tuple[int, int, int, int, int, int]] = []
    for sunday in dst_transition_sundays():
        day_before = sunday - timedelta(days=1)
        instants.append(
            (
                day_before.year,
                day_before.month,
                day_before.day,
                LOCALTIME_DAY_BEFORE_HOUR,
                0,
                0,
            )
        )
        transition = datetime(
            sunday.year, sunday.month, sunday.day, localtime.TRANSITION_LOCAL_HOUR
        )
        instants.append(_fields_of(transition - timedelta(minutes=1)))
        instants.append(_fields_of(transition))
        instants.append(_fields_of(transition + timedelta(minutes=1)))
    instants.append(fallback_local_fields())
    for iso in LOCALTIME_OUTSIDE_INSTANTS:
        moment = datetime.fromisoformat(iso)
        if moment.tzinfo is not None:
            raise RuntimeError(
                f"generate_vectors: the outside reading {iso} carries a timezone; "
                "the family's inputs are local wall-clock readings"
            )
        if localtime.DST_FIRST_YEAR <= moment.year <= localtime.DST_LAST_YEAR:
            raise RuntimeError(
                f"generate_vectors: the outside reading {iso} sits inside the rule "
                f"window {localtime.DST_FIRST_YEAR}-{localtime.DST_LAST_YEAR}"
            )
        instants.append(_fields_of(moment))
    ordered = sorted(instants)
    if len(set(ordered)) != len(ordered):
        raise RuntimeError("generate_vectors: the local readings are not all distinct")
    return tuple(ordered)


def localtime_field_paths(records: Sequence[dict[str, Any]]) -> set[str]:
    """Return the dotted ``localtime.field`` paths of every value in every record.

    The family's records are flat, so the block name is prefixed here rather than
    discovered by :func:`committed_field_paths`: the paths are the same
    ``block.field`` keys the tolerance maps and :data:`CATEGORICAL_FIELDS` use,
    which is what lets the Beacon contract check treat them as committed.
    """
    paths: set[str] = set()
    for record in records:
        paths.update(f"localtime.{field}" for field in record)
    return paths


def build_localtime_records(
    base_offset_hours: float = LOCALTIME_BASE_OFFSET_HOURS,
) -> list[dict[str, Any]]:
    """Return one record per committed local reading, in local chronological order.

    Each reading is converted by :mod:`skymodel.localtime` exactly as the C port
    will convert it: the DST flag from :func:`skymodel.localtime.is_dst`, the
    applied offset the rule states for it, and the Julian date from
    :func:`skymodel.localtime.jd_from_local` at *base_offset_hours*.  Every
    record carries exactly :data:`LOCALTIME_RECORD_FIELDS`.

    :raises RuntimeError: when the rule's offset and the date arithmetic disagree
    on a reading, when the fallback reading does not convert back to the
    reference instant, or when the family is not the documented
    :data:`LOCALTIME_RECORD_COUNT` readings in local chronological order.
    """
    reference_jd = timeutils.julian_date_from_utc(parse_instant(REFERENCE_INSTANT))
    fallback_jd = localtime.jd_from_local(fallback_local_fields(), base_offset_hours)
    if fallback_jd != reference_jd:
        raise RuntimeError(
            f"generate_vectors: the fallback local reading converts to jd {fallback_jd!r}, "
            f"not the reference instant's {reference_jd!r}"
        )
    records: list[dict[str, Any]] = []
    labels: set[str] = set()
    for fields in localtime_instants():
        year, month, day, hour, minute, second = fields
        dst = localtime.is_dst(year, month, day, hour)
        applied = localtime.DST_OFFSET_HOURS if dst else base_offset_hours
        standalone = localtime.us_eastern_offset_hours(year, month, day, hour)
        if applied != standalone:
            raise RuntimeError(
                f"generate_vectors: the rule applied {applied} h at {fields} but "
                f"us_eastern_offset_hours says {standalone} h"
            )
        jd = localtime.jd_from_local(fields, base_offset_hours)
        utc = datetime(year, month, day, hour, minute, second) - timedelta(hours=applied)
        converted = timeutils.julian_date_from_utc(utc)
        if jd != converted:
            raise RuntimeError(
                f"generate_vectors: jd_from_local gave {jd!r} at {fields} but the "
                f"applied offset {applied} h gives {converted!r}"
            )
        label = f"{year:04d}-{month:02d}-{day:02d}T{hour:02d}:{minute:02d}:{second:02d}"
        if label in labels:
            raise RuntimeError(
                f"generate_vectors: the local reading {label} is committed twice"
            )
        labels.add(label)
        records.append(
            {
                "local": label,
                "year": year,
                "month": month,
                "day": day,
                "hour": hour,
                "minute": minute,
                "second": second,
                "offset_hours": applied,
                "dst": dst,
                "jd": jd,
            }
        )
    ordered_labels = [record["local"] for record in records]
    if ordered_labels != sorted(ordered_labels):
        raise RuntimeError(
            "generate_vectors: the localtime records are not in local chronological order"
        )
    if len(records) != LOCALTIME_RECORD_COUNT:
        raise RuntimeError(
            f"generate_vectors: expected {LOCALTIME_RECORD_COUNT} localtime records, "
            f"built {len(records)}"
        )
    return records


def assert_localtime_contract(records: Sequence[dict[str, Any]], *, where: str) -> None:
    """Refuse a localtime block that is not exactly the declared family.

    Every record must carry exactly :data:`LOCALTIME_RECORD_FIELDS`, the family
    must hold exactly :data:`LOCALTIME_RECORD_COUNT` records, and the labels must
    be distinct, because the C side reads the family row by row and a quiet
    missing row would leave a DST boundary unconverted without any test seeing it.
    The band-or-categorical coverage of the family's fields is
    :func:`assert_tolerance_contract`'s job, fed by
    :func:`localtime_field_paths`; this guard is the family's own shape.

    :raises RuntimeError: when a record's fields are not exactly the declared
    set, when the count is wrong, or when two records carry one label.
    """
    expected = set(LOCALTIME_RECORD_FIELDS)
    for index, record in enumerate(records):
        if set(record) != expected:
            missing = sorted(expected - set(record))
            unexpected = sorted(set(record) - expected)
            raise RuntimeError(
                f"generate_vectors: {where} record {index} fields are {sorted(record)}, "
                f"missing {missing} and carrying {unexpected}"
            )
    if len(records) != LOCALTIME_RECORD_COUNT:
        raise RuntimeError(
            f"generate_vectors: {where} commits {len(records)} records, not "
            f"{LOCALTIME_RECORD_COUNT}"
        )
    labels = [record["local"] for record in records]
    if len(set(labels)) != len(labels):
        raise RuntimeError(f"generate_vectors: {where} commits a local label twice")


# ---------------------------------------------------------------------------
# The two documents
# ---------------------------------------------------------------------------


def build_observer_block(
    site: observer.Observer,
    *,
    name: str = observer.OBSERVER_NAME,
) -> dict[str, Any]:
    """Return the observing site the whole vector set was computed at.

    ``longitude_degrees`` is east-positive, so Beacon's 73.9713° W is -73.9713;
    ``lst_offset_hours`` is committed beside it because it is the number the C
    port's ``lst`` line has to reproduce (longitude/15, negative west of Greenwich).

    *name* labels the block; it defaults to the committed observer's name, and the
    cross-check sites pass their own label so a site block never says ``Beacon, NY``
    at a site that is not Beacon.  The shape of the block is the same either way,
    which is why the header can carry both through one writer.
    """
    return {
        "name": name,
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


def build_localtime_block(
    base_offset_hours: float = LOCALTIME_BASE_OFFSET_HOURS,
) -> dict[str, Any]:
    """Return the document's ``localtime`` block: the family's inputs and records.

    The block carries the base offset the readings convert at, the JD tolerance
    band the family's comparison is held to, the record count, and one record per
    committed local reading in local chronological order, so the C port reads the
    family's numbers and its margin out of one place, exactly as it reads the
    Beacon contract out of ``model_outputs.json``.
    """
    records = build_localtime_records(base_offset_hours)
    assert_localtime_contract(records, where="the localtime block")
    return {
        "base_offset_hours": base_offset_hours,
        "jd_tolerance_days": LOCALTIME_JD_TOLERANCE_DAYS,
        "record_count": len(records),
        "records": records,
    }


def build_model_outputs(
    stars: tuple[catalog.StarRecord, ...],
    instants: tuple[datetime, ...] = INSTANTS,
) -> dict[str, Any]:
    """Return the answers document: the contract, the instant records, the localtime block."""
    records = [build_instant_outputs(moment, stars) for moment in instants]
    assert_float32_outputs(records)
    localtime_block = build_localtime_block()
    localtime_records = localtime_block["records"]
    assert_tolerance_contract(
        records,
        where="the Beacon records",
        extra_fields=frozenset(localtime_field_paths(localtime_records)),
        extra_bands=frozenset({LOCALTIME_JD_PATH}),
    )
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
        "localtime": localtime_block,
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
# The site cross-check document: the same model at both polar sites
# ---------------------------------------------------------------------------


def _crosscheck_pick(block: dict[str, Any], block_name: str) -> dict[str, Any]:
    """Return the committed subset *block* carries, refusing a missing field.

    The blocks come from the same model calls the Beacon records come from, so a
    cross-check value is the model's own answer at a different site rather than a
    second computation that could disagree with the first.  A field named in
    :data:`CROSSCHECK_BLOCK_FIELDS` that the model did not return is a generator
    error here, not a key a C test finds missing.
    """
    picked: dict[str, Any] = {}
    for field in CROSSCHECK_BLOCK_FIELDS[block_name]:
        if field not in block:
            raise RuntimeError(
                f"generate_vectors: the {block_name} block has no {field} to cross-check"
            )
        picked[field] = block[field]
    return picked


def build_crosscheck_instant_outputs(
    moment: datetime,
    stars: tuple[catalog.StarRecord, ...],
    site: observer.Observer,
) -> dict[str, Any]:
    """Return one instant's record at *site*: sidereal time, Sun, Moon, planets, stars.

    :func:`sidereal_times`, :func:`sun_block`, :func:`moon_block`,
    :func:`planet_blocks`, :func:`star_blocks` and :func:`twilight_block` are called
    exactly as :func:`build_instant_outputs` calls them, with *site* where Beacon is
    named there, so the only difference between a Beacon record and a cross-check
    record is the site argument.
    """
    jd = timeutils.julian_date_from_utc(moment)
    gmst, lst = sidereal_times(jd, site)
    return {
        "instant": format_instant(moment),
        "jd": jd,
        "gmst_hours": gmst,
        "lst_hours": lst,
        "twilight": _crosscheck_pick(twilight_block(jd, site), "twilight"),
        "sun": _crosscheck_pick(sun_block(jd, lst, site), "sun"),
        "moon": _crosscheck_pick(moon_block(jd, lst, site), "moon"),
        "planets": [
            _crosscheck_pick(block, "planets") for block in planet_blocks(jd, lst, site)
        ],
        "stars": [
            _crosscheck_pick(block, "stars") for block in star_blocks(stars, jd, lst, site)
        ],
    }


def assert_crosscheck_contract(records: Sequence[dict[str, Any]], *, where: str) -> None:
    """Refuse a cross-check record whose fields are not already banded.

    The cross-check borrows the Beacon contract: every field it commits has to sit
    in one of the existing :data:`TOLERANCES_*` maps or in
    :data:`CATEGORICAL_FIELDS`, and every positional field has to be on
    :data:`FLOAT32_FIELDS`, apart from the deliberately double :data:`DOUBLE_FIELDS`.
    The reverse direction of
    :func:`assert_tolerance_contract` is deliberately not applied here, because the
    cross-check commits a subset of the Beacon fields: a band the cross-check does
    not use is fine, a field it commits without a band is not.  No new tolerance
    value is introduced, ever, which is what this guard is for.
    """
    bands = tolerance_bands()
    categorical = set(CATEGORICAL_FIELDS)
    fields = committed_field_paths(records)
    unbanded = sorted(fields - bands.keys() - categorical)
    if unbanded:
        raise RuntimeError(
            f"generate_vectors: {where} cross-check fields with no tolerance band and no "
            f"categorical entry: {unbanded}"
        )
    positional = fields - categorical
    float32_paths = {
        f"{block}.{field}"
        for block, block_fields in FLOAT32_FIELDS.items()
        for field in block_fields
    }
    unguarded = sorted(positional - float32_paths - DOUBLE_FIELDS)
    if unguarded:
        raise RuntimeError(
            f"generate_vectors: {where} cross-check fields outside the float32 field map: "
            f"{unguarded}"
        )


def build_site_crosscheck_document(
    stars: tuple[catalog.StarRecord, ...],
    instants: tuple[datetime, ...] = INSTANTS,
) -> dict[str, Any]:
    """Return the cross-check document: one record set per site, per instant.

    Both documents stay the authority for the Beacon contract; this file adds no new
    contract of its own.  It names the site pair the C port and
    :mod:`tests.test_twilight` share, and points at the bands in
    ``model_outputs.json`` (and in the generated header's tolerance tables) instead
    of restating them, so there is one set of numbers per quantity.
    """
    sites: list[dict[str, Any]] = []
    for key, label, site in CROSSCHECK_SITES:
        records = [
            build_crosscheck_instant_outputs(moment, stars, site) for moment in instants
        ]
        assert_float32_outputs(records, fields=CROSSCHECK_FLOAT32_FIELDS)
        assert_crosscheck_contract(records, where=f"the {key}")
        sites.append(
            {
                "key": key,
                "observer": build_observer_block(site, name=label),
                "records": records,
            }
        )
    return {
        "categorical_fields": list(CATEGORICAL_FIELDS),
        "counts": {
            "instants": len(instants),
            "planets": len(PLANET_NAMES),
            "sites": len(CROSSCHECK_SITES),
            "stars": len(stars),
        },
        "generated_by": "tools/generate_vectors.py",
        "instant_count": len(instants),
        "model_version": skymodel.__version__,
        "schema": SCHEMA_VERSION,
        "sites": sites,
        "tolerance_basis": BASIS,
        "tolerances_from": "tests/vectors/model_outputs.json",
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


# ---------------------------------------------------------------------------
# The generated C header: the same contract without a JSON parser
# ---------------------------------------------------------------------------

#: Generated C lines are wrapped at this width, i.e. inside the 100-column limit
#: every C file in this repo is written to.
C_LINE_WIDTH = 92

#: The committed star inputs land in their own arrays, named apart from the
#: per-instant ``stars.*`` output arrays so a C reader cannot confuse the J2000
#: catalog place with the of-date place it has to reproduce.
STAR_INPUT_ARRAYS: dict[str, str] = {
    "hr": "SKY_STAR_INPUT_HRS",
    "name": "SKY_STAR_INPUT_NAMES",
    "ra_hours": "SKY_STAR_INPUT_RA_HOURS",
    "dec_degrees": "SKY_STAR_INPUT_DEC_DEGREES",
    "vmag": "SKY_STAR_INPUT_VMAG",
}

#: The categorical fields a header declares once instead of per instant, mapped to
#: the array that carries them, so a C reader finds one name per contract field.
CATEGORICAL_ARRAYS: dict[str, str] = {
    "instant": "SKY_INSTANT_STRINGS",
    "planets.name": "SKY_PLANET_NAMES",
    "stars.hr": "SKY_STAR_INPUT_HRS",
    "stars.name": "SKY_STAR_INPUT_NAMES",
}

#: One comment line per tolerance map, so the header says which unit it bands.
TOLERANCE_TABLE_COMMENTS: dict[str, str] = {
    "tolerances_degrees": "Angular quantities, degrees.",
    "tolerances_hours": "Right ascensions and sidereal times, hours.",
    "tolerances_days": "Julian dates and lunar age, days.",
    "tolerances_relative": "Distances, as a fraction of the committed value.",
    "tolerances_unitless": "Quantities with no unit of their own.",
}

TOLERANCE_TABLES: tuple[str, ...] = (
    "tolerances_degrees",
    "tolerances_hours",
    "tolerances_days",
    "tolerances_relative",
    "tolerances_unitless",
)

#: Every cross-check array in the generated header starts with this prefix, so a C
#: test can tell a Beacon array from a polar-site one by name, and so no cross-check
#: array can shadow the ``SKY_<FIELD>`` name the Beacon contract uses.
CROSSCHECK_ARRAY_PREFIX = "SKY_SITE_XCHECK"

#: The header name the cross-check site table itself is declared under.  It is the
#: cross-check equivalent of the ``SKY_OBSERVER_*`` defines: the same
#: :func:`build_observer_block` writes both, so a site can only be wrong in one place.
CROSSCHECK_SITE_ARRAY = "SKY_SITE_XCHECK_SITES"

#: Cross-check paths the header does not repeat per site: :data:`CATEGORICAL_ARRAYS`
#: already declares the star inputs, the planet names and the instant strings once,
#: and they are the same at every site.
CROSSCHECK_HEADER_SKIP: frozenset[str] = frozenset(CATEGORICAL_ARRAYS)

#: Cross-check fields emitted as one flat array per site and block, in this order.
CROSSCHECK_HEADER_BLOCKS: tuple[str, ...] = ("twilight", "sun", "moon", "planets", "stars")


def crosscheck_identifier(site_key: str, field_path: str) -> str:
    """Return the C array name *site_key*'s cross-check array for *field_path* has.

    ``("arctic", "stars.altitude_degrees")`` becomes
    ``SKY_SITE_XCHECK_ARCTIC_STARS_ALTITUDE_DEGREES``: the same
    :func:`c_identifier` spelling of the committed field path, prefixed with the
    site, so a C test reads a cross-check array out of the header by naming the
    field path it already knows from ``model_outputs.json``.
    """
    return f"{CROSSCHECK_ARRAY_PREFIX}_{site_key.upper()}_{c_identifier(field_path)[len('SKY_'):]}"


def c_identifier(field_path: str) -> str:
    """Return the C constant name the committed field path *field_path* emits as.

    ``stars.altitude_degrees`` becomes ``SKY_STARS_ALTITUDE_DEGREES``, so the header
    and a C test agree on a name without either side inventing one.
    """
    return f"SKY_{field_path.replace('.', '_').upper()}"


def _c_string(value: str) -> str:
    """Return *value* as a portable C string literal."""
    escaped: list[str] = []
    for char in value:
        code = ord(char)
        if char == '"':
            escaped.append('\\"')
        elif char == "\\":
            escaped.append("\\\\")
        elif 0x20 <= code < 0x7F:
            escaped.append(char)
        else:
            escaped.append(f"\\{code:03o}")
    return f'"{"".join(escaped)}"'


def _c_number(value: float) -> str:
    """Return *value* as a C double literal carrying the committed six decimals.

    The same :func:`format_number` text the JSON writes, so ``strtod`` of the header
    and the JSON parser land on the identical double: the literals round-trip the
    committed six-decimal value exactly, which is what every band is stated against.
    """
    return format_number(value)


def _c_tolerance(value: float) -> str:
    """Return the shortest decimal text of a tolerance that parses back exactly.

    :raises RuntimeError: when the literal does not parse back to the band's double,
    i.e. when the C port would compare against a different band than the JSON states.
    """
    number = float(value)
    if not 0.0 < number < 1.0:
        raise ValueError(f"generate_vectors: tolerance {value!r} is not a fraction in (0, 1)")
    text = repr(number)
    if float(text) != number:
        raise RuntimeError(
            f"generate_vectors: tolerance {value!r} has no round-tripping C literal ({text})"
        )
    return text


def _c_rows(values: Sequence[str], indent: str) -> list[str]:
    """Return *values* as indented lines, each packed up to :data:`C_LINE_WIDTH`."""
    lines: list[str] = []
    row = ""
    for value in values:
        candidate = f"{row}, {value}" if row else value
        if row and len(indent) + len(candidate) > C_LINE_WIDTH:
            lines.append(f"{indent}{row},")
            row = value
        else:
            row = candidate
    if row:
        lines.append(f"{indent}{row}")
    return lines


def _c_array(name: str, values: Sequence[str], *, kind: str = "double") -> list[str]:
    """Return a ``static const`` array *name* holding *values*."""
    if kind == "string":
        declaration = "static const char *const"
    elif kind == "int":
        declaration = "static const int"
    else:
        declaration = "static const double"
    lines = [f"{declaration} {name}[{len(values)}] = {{"]
    lines.extend(_c_rows(values, "    "))
    lines.append("};")
    return lines


def _block_fields(records: Sequence[dict[str, Any]], block: str) -> list[str]:
    """Return the sorted committed fields of *block* in every record.

    :raises RuntimeError: when the records do not all carry the same fields, i.e.
    when one instant committed a field the others did not.
    """
    reference: set[str] | None = None
    for record in records:
        contents = record[block]
        samples = contents if isinstance(contents, list) else [contents]
        for sample in samples:
            fields = set(sample)
            if reference is None:
                reference = fields
            elif fields != reference:
                raise RuntimeError(
                    f"generate_vectors: {block} commits different fields per instant: "
                    f"{sorted(fields)} vs {sorted(reference)}"
                )
    if reference is None:
        raise RuntimeError(f"generate_vectors: {block} commits no fields")
    return sorted(reference)


def _record_field_values(
    records: Sequence[dict[str, Any]],
    block: str,
    field: str,
) -> list[Any]:
    """Return *field* of *block* for every record, flattened in committed order."""
    values: list[Any] = []
    for record in records:
        value = record[block]
        samples = value if isinstance(value, list) else [value]
        values.extend(sample[field] for sample in samples)
    return values


def _c_values(values: Sequence[Any]) -> tuple[list[str], str]:
    """Return the C literals for *values* and the array kind they need."""
    if isinstance(values[0], str):
        return [_c_string(value) for value in values], "string"
    return [_c_number(value) for value in values], "double"


def _c_block_arrays(records: Sequence[dict[str, Any]], block: str) -> list[str]:
    """Return one array per committed field of *block*, in sorted field order.

    The categorical fields that are the same every instant are skipped: they are
    already declared once, as the star inputs or as the planet name table.
    """
    lines: list[str] = []
    for field in _block_fields(records, block):
        path = f"{block}.{field}"
        if path in CATEGORICAL_ARRAYS:
            continue
        literals, kind = _c_values(_record_field_values(records, block, field))
        lines.extend(_c_array(c_identifier(path), literals, kind=kind))
    return lines


def _c_instant_block(instants: tuple[datetime, ...], records: list[dict[str, Any]]) -> list[str]:
    """Return the instant table: calendar components plus the committed jd."""
    lines = [
        "/* One committed instant: its UTC calendar components and its committed jd. */",
        "typedef struct {",
        "    int year;",
        "    int month;",
        "    int day;",
        "    int hour;",
        "    int minute;",
        "    int second;",
        "    double jd;",
        "} SkyInstant;",
        "",
    ]
    lines.extend(
        _c_array(
            "SKY_INSTANT_STRINGS",
            [_c_string(record["instant"]) for record in records],
            kind="string",
        )
    )
    lines.append("")
    lines.append(f"static const SkyInstant SKY_INSTANTS[{len(instants)}] = {{")
    for moment, record in zip(instants, records, strict=True):
        moment_utc = moment.astimezone(UTC)
        components = (
            moment_utc.year,
            moment_utc.month,
            moment_utc.day,
            moment_utc.hour,
            moment_utc.minute,
            moment_utc.second,
        )
        lines.append(
            f"    /* {record['instant']} */ {{{', '.join(str(c) for c in components)}, "
            f"{_c_number(record['jd'])}}},"
        )
    lines.append("};")
    return lines


def _c_tolerance_block(document: dict[str, Any]) -> list[str]:
    """Return the tolerance maps as field-keyed entry tables."""
    lines = [
        "/* A committed tolerance band and the record field path it bands. */",
        "typedef struct {",
        "    const char *field;",
        "    double value;",
        "} SkyTolerance;",
    ]
    for name in TOLERANCE_TABLES:
        table = document[name]
        lines.append("")
        lines.append(f"/* {TOLERANCE_TABLE_COMMENTS[name]} */")
        lines.append(f"static const SkyTolerance SKY_{name.upper()}[{len(table)}] = {{")
        for field in sorted(table):
            lines.append(f'    {{"{field}", {_c_tolerance(table[field])}}},')
        lines.append("};")
    return lines


def _c_crosscheck_site_table(document: dict[str, Any]) -> list[str]:
    """Return the cross-check site table: which site each cross-check array belongs to.

    The site inputs are written by :func:`build_observer_block`, the writer of the
    committed observer block, from the site blocks of ``site_crosscheck.json``, so
    the header repeats the cross-check sites in the shape the contract already has
    for an observing site rather than inventing a second place to type a latitude.
    """
    sites = document["sites"]
    lines = [
        "/* A cross-check observing site: the committed observer block's own numbers. */",
        "typedef struct {",
        "    const char *key;",
        "    double latitude_degrees;",
        "    double longitude_degrees;",
        "    double elevation_m;",
        "    double lst_offset_hours;",
        "} SkySite;",
        "",
    ]
    lines.append(f"static const SkySite {CROSSCHECK_SITE_ARRAY}[{len(sites)}] = {{")
    for site in sites:
        block = site["observer"]
        numbers = (
            block["latitude_degrees"],
            block["longitude_degrees"],
            block["elevation_m"],
            block["lst_offset_hours"],
        )
        entries = ", ".join([_c_string(site["key"]), *[_c_number(n) for n in numbers]])
        lines.append(f"    /* {site['key']} */ {{{entries}}},")
    lines.append("};")
    return lines


def _c_crosscheck_site_block(key: str, records: Sequence[dict[str, Any]]) -> list[str]:
    """Return one array per committed cross-check field of the site *key*.

    Same field walk, same number formatter and same index order as the Beacon
    arrays, under the :data:`CROSSCHECK_ARRAY_PREFIX`-prefixed names, so a C test
    compares a polar site against the Beacon contract with one loop.
    """
    lines: list[str] = []
    for field in ("jd", "gmst_hours", "lst_hours"):
        literals = [_c_number(record[field]) for record in records]
        lines.extend(_c_array(crosscheck_identifier(key, field), literals))
        lines.append("")
    for block in CROSSCHECK_HEADER_BLOCKS:
        for field in sorted(_block_fields(records, block)):
            path = f"{block}.{field}"
            if path in CROSSCHECK_HEADER_SKIP:
                continue
            literals, kind = _c_values(_record_field_values(records, block, field))
            lines.extend(_c_array(crosscheck_identifier(key, path), literals, kind=kind))
            lines.append("")
    return lines


def _c_crosscheck_block(
    document: dict[str, Any],
    instants: tuple[datetime, ...],
) -> list[str]:
    """Return the site cross-check section of the generated header."""
    sites = document["sites"]
    if not sites:
        raise RuntimeError("generate_vectors: the cross-check document commits no site")
    labels = [format_instant(moment) for moment in instants]
    for site in sites:
        site_labels = [record["instant"] for record in site["records"]]
        if site_labels != labels:
            raise RuntimeError(
                f"generate_vectors: the {site['key']} cross-check records do not carry "
                "the committed instants in order"
            )
    lines = [
        "/* Site cross-check: the same model and the same 20 instants at two polar sites.",
        " *",
        " * tests/vectors/site_crosscheck.json is the authority for these numbers and for",
        " * the site inputs below, exactly as model_outputs.json is for the Beacon arrays;",
        " * both are written by the same run from the same model calls.",
        " *",
        " * The bands are the SKY_TOLERANCES_* tables above: every field committed here is",
        " * already banded there, so the cross-check adds no tolerance of its own.",
        " *",
        " * Each array is indexed exactly like its Beacon counterpart -- one entry per",
        " * instant in SKY_INSTANTS order, instant-major body slot for the body lists --",
        " * so SKY_PLANET_INDEX and SKY_STAR_INDEX apply to these arrays unchanged.",
        " */",
        f"#define SKY_SITE_XCHECK_SITE_COUNT {len(sites)}",
        f"#define SKY_SITE_XCHECK_INSTANT_COUNT {len(sites[0]['records'])}",
        f"#define SKY_SITE_XCHECK_TOLERANCES_FROM "
        f"{_c_string('tests/vectors/model_outputs.json')}",
        "",
    ]
    lines.extend(_c_crosscheck_site_table(document))
    for site in sites:
        lines.append("")
        lines.append(
            f"/* {site['key']}: {len(site['records'])} instants x "
            f"{len(site['records'][0]['stars'])} stars and "
            f"{len(site['records'][0]['planets'])} planets at "
            f"({site['observer']['latitude_degrees']}, "
            f"{site['observer']['longitude_degrees']}). */"
        )
        lines.extend(_c_crosscheck_site_block(site["key"], site["records"]))
    return lines


def _c_localtime_block(document: dict[str, Any]) -> list[str]:
    """Return the local-time family section of the generated header.

    The numbers are the ``localtime`` block of ``model_outputs.json`` itself, so
    the header cannot disagree with the JSON: the label array and the struct
    table are written from the same records the JSON commits, through the same
    :func:`format_number` text.  The family's JD tolerance is declared beside
    the table it bounds as ``SKY_LOCALTIME_JD_TOLERANCE_DAYS`` rather than as a
    row of the ``SKY_TOLERANCES_DAYS`` table: the ``SKY_TOLERANCES_*`` tables
    are the sky harness's per-field contract, and docs/ACCURACY.md holds them
    to a measured C worst per field, which the family -- compared by the UTC
    harness that comes with the C port -- has not yet earned.
    """
    block = document["localtime"]
    records = block["records"]
    if not records:
        raise RuntimeError("generate_vectors: the localtime block commits no records")
    lines = [
        "/* The local-time family: the wall-clock readings at Beacon the US",
        " * Eastern DST rule of skymodel.localtime is committed against, and what",
        " * the rule makes of each one.",
        " *",
        " * tests/vectors/model_outputs.json's \"localtime\" block is the authority",
        " * for these numbers.  Every reading was converted by",
        " * skymodel.localtime.jd_from_local at the committed base offset, so the",
        " * C port checks skytime_jd_from_local against SKY_LOCALTIMES[i].jd",
        " * within SKY_LOCALTIME_JD_TOLERANCE_DAYS, and the offset and DST rule",
        " * against SKY_LOCALTIMES[i].offset_hours and .dst exactly.",
        " *",
        " * The readings cover every 2026-2030 DST boundary -- noon the day before",
        " * each transition Sunday, and 01:59, 02:00 and 02:01 on the Sunday",
        " * itself -- the fixed fallback instant 2026-11-29T03:00Z as a Beacon",
        " * local reading, and local readings outside the rule window, where the",
        " * base offset must apply with DST off.",
        " */",
        f"#define SKY_LOCALTIME_COUNT {len(records)}",
        f"#define SKY_LOCALTIME_BASE_OFFSET_HOURS {format_number(block['base_offset_hours'])}",
        f"#define SKY_LOCALTIME_JD_TOLERANCE_DAYS {format_number(block['jd_tolerance_days'])}",
        "",
        "/* One committed local-time reading and what the DST rule makes of it. */",
        "typedef struct {",
        "    int year;",
        "    int month;",
        "    int day;",
        "    int hour;",
        "    int minute;",
        "    int second;",
        "    double offset_hours;",
        "    int dst;",
        "    double jd;",
        "} SkyLocaltime;",
        "",
    ]
    lines.extend(
        _c_array(
            "SKY_LOCALTIME_LABELS",
            [_c_string(record["local"]) for record in records],
            kind="string",
        )
    )
    lines.append("")
    lines.append(f"static const SkyLocaltime SKY_LOCALTIMES[{len(records)}] = {{")
    for record in records:
        entry = ", ".join(
            (
                str(record["year"]),
                str(record["month"]),
                str(record["day"]),
                str(record["hour"]),
                str(record["minute"]),
                str(record["second"]),
                _c_number(record["offset_hours"]),
                "1" if record["dst"] else "0",
                _c_number(record["jd"]),
            )
        )
        lines.append(f"    /* {record['local']} */ {{{entry}}},")
    lines.append("};")
    return lines


def render_c_header(
    stars: tuple[catalog.StarRecord, ...],
    instants: tuple[datetime, ...] = INSTANTS,
    outputs: dict[str, Any] | None = None,
    crosscheck: dict[str, Any] | None = None,
) -> str:
    """Return the generated C header text carrying the whole committed contract.

    The numbers are the ones :func:`build_model_outputs` and
    :func:`build_site_crosscheck_document` just produced, so the header cannot
    disagree with ``model_outputs.json`` or ``site_crosscheck.json``, and every
    literal is written by the same formatter the JSON path uses.
    """
    document = outputs if outputs is not None else build_model_outputs(stars, instants)
    crosscheck_document = (
        crosscheck
        if crosscheck is not None
        else build_site_crosscheck_document(stars, instants)
    )
    if "localtime" not in document:
        raise RuntimeError(
            "generate_vectors: the outputs document carries no localtime block"
        )
    records = document["records"]
    labels = [record["instant"] for record in records]
    if labels != [format_instant(moment) for moment in instants]:
        raise RuntimeError(
            "generate_vectors: the records do not carry the committed instants in order"
        )
    localtime_records = document["localtime"]["records"]
    assert_localtime_contract(localtime_records, where="the header's localtime block")
    assert_tolerance_contract(
        records,
        where="the header's",
        extra_fields=frozenset(localtime_field_paths(localtime_records)),
        extra_bands=frozenset({LOCALTIME_JD_PATH}),
    )
    observer_block = build_observer_block(observer.BEACON)
    lines = [
        "/* tests/vectors/sky_vectors.h -- GENERATED FILE, DO NOT EDIT BY HAND.",
        " *",
        " * Written by tools/generate_vectors.py: `make vectors` regenerates it and",
        " * `make vectors-check` fails on any byte difference against the committed copy.",
        " *",
        " * tests/vectors/instants.json, tests/vectors/model_outputs.json and",
        " * tests/vectors/site_crosscheck.json stay the authority; this header carries",
        " * the same numbers, the same tolerance bands and",
        " * the same field-name keys so a C test can read the contract with no JSON",
        " * parser.  Every number is written with exactly the six decimals the JSON",
        " * commits, so a C literal and the JSON number parse to the same double; the",
        " * basis of each band is the \"tolerance_basis\" text in model_outputs.json.",
        " *",
        " * Arrays are indexed by instant, and by instant-major body slot for the body",
        " * lists: see SKY_PLANET_INDEX and SKY_STAR_INDEX below.  The local-time",
        " * family at the end of the header is indexed by its own committed row order.",
        " */",
        "#ifndef SKY_VECTORS_H",
        "#define SKY_VECTORS_H",
        "",
        f"#define SKY_VECTORS_SCHEMA {SCHEMA_VERSION}",
        f"#define SKY_VECTORS_MODEL_VERSION {_c_string(skymodel.__version__)}",
        f"#define SKY_VECTORS_GENERATED_BY {_c_string('tools/generate_vectors.py')}",
        f"#define SKY_VECTORS_DECIMALS {FLOAT_DECIMALS}",
        f"#define SKY_VECTORS_INSTANT_COUNT {len(instants)}",
        f"#define SKY_VECTORS_PLANET_COUNT {len(PLANET_NAMES)}",
        f"#define SKY_VECTORS_STAR_COUNT {len(stars)}",
        f"#define SKY_REFERENCE_INSTANT {_c_string(REFERENCE_INSTANT)}",
        "",
        "#define SKY_PLANET_INDEX(instant, planet) \\",
        "    ((instant) * SKY_VECTORS_PLANET_COUNT + (planet))",
        "#define SKY_STAR_INDEX(instant, star) \\",
        "    ((instant) * SKY_VECTORS_STAR_COUNT + (star))",
        "",
        "/* The observer every committed altitude and azimuth was computed at. */",
    ]
    for key in sorted(observer_block):
        value = observer_block[key]
        formatted = _c_string(value) if isinstance(value, str) else _c_number(value)
        lines.append(f"#define SKY_OBSERVER_{key.upper()} {formatted}")
    lines.append("")
    lines.extend(
        _c_array(
            "SKY_PLANET_NAMES",
            [_c_string(name) for name in PLANET_NAMES],
            kind="string",
        )
    )
    lines.append("")
    lines.append("/* Fields a C comparison checks exactly rather than within a band. */")
    lines.extend(
        _c_array(
            "SKY_CATEGORICAL_FIELDS",
            [_c_string(field) for field in CATEGORICAL_FIELDS],
            kind="string",
        )
    )
    lines.append("")
    lines.extend(_c_tolerance_block(document))
    lines.append("")
    lines.append("/* The 50 committed star inputs, in the committed (vmag, hr) order. */")
    for field, name in sorted(STAR_INPUT_ARRAYS.items()):
        values = [getattr(star, field) for star in stars]
        if field == "hr":
            literals = [str(int(value)) for value in values]
            kind = "int"
        else:
            literals, kind = _c_values(values)
        lines.extend(_c_array(name, literals, kind=kind))
        lines.append("")
    lines.extend(_c_instant_block(instants, records))
    lines.append("")
    lines.append("/* Sidereal time at each committed instant. */")
    for field in ("jd", "gmst_hours", "lst_hours"):
        lines.extend(
            _c_array(
                c_identifier(field),
                [_c_number(record[field]) for record in records],
            )
        )
        lines.append("")
    lines.append("/* Per instant: twilight, Sun, Moon, then the 8 planets and the 50 stars. */")
    for block in ("twilight", "sun", "moon"):
        lines.extend(_c_block_arrays(records, block))
        lines.append("")
    for block in ("planets", "stars"):
        lines.extend(_c_block_arrays(records, block))
        lines.append("")
    lines.extend(_c_crosscheck_block(crosscheck_document, instants))
    lines.append("")
    lines.extend(_c_localtime_block(document))
    lines.append("")
    lines.append("#endif /* SKY_VECTORS_H */")
    return "\n".join(lines)


def documents(stars: tuple[catalog.StarRecord, ...]) -> dict[Path, JsonValue]:
    """Return the committed JSON documents, keyed by the path each one belongs at."""
    return {
        INSTANTS_PATH: build_instants_document(stars),
        MODEL_OUTPUTS_PATH: build_model_outputs(stars),
        CROSSCHECK_PATH: build_site_crosscheck_document(stars),
    }


def render_texts(
    stars: tuple[catalog.StarRecord, ...],
    instants: tuple[datetime, ...] = INSTANTS,
) -> dict[Path, str]:
    """Return every committed file's text: the three JSONs and the generated C header.

    One function renders all four, which is what makes the write path and the
    ``--check`` path comparable byte for byte, and what makes the header's cross-check
    arrays the same numbers the cross-check JSON commits: they are rendered from one
    document, not computed twice.
    """
    instants_document = build_instants_document(stars, instants)
    outputs_document = build_model_outputs(stars, instants)
    crosscheck_document = build_site_crosscheck_document(stars, instants)
    return {
        INSTANTS_PATH: render_json(instants_document),
        MODEL_OUTPUTS_PATH: render_json(outputs_document),
        CROSSCHECK_PATH: render_json(crosscheck_document),
        C_HEADER_PATH: render_c_header(stars, instants, outputs_document, crosscheck_document),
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
            "Regenerate tests/vectors/instants.json, tests/vectors/model_outputs.json and "
            "the generated C header tests/vectors/sky_vectors.h from the Python reference "
            "model, or, with --check, regenerate them in memory and fail if they differ "
            "from the committed files."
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
            "write the two JSONs and the generated C header into this directory "
            "instead of tests/vectors/, so a regeneration can be compared with the "
            "committed files without touching them"
        ),
    )
    arguments = parser.parse_args(argv)

    stars = select_stars(load_catalog_records())
    rendered = render_texts(stars)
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
            f"{len(PLANET_NAMES)} planets per instant, {LOCALTIME_RECORD_COUNT} local readings"
        )
        return 0

    for path, fresh in rendered.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"{fresh}\n", encoding="utf-8")
        print(f"wrote {path.relative_to(ROOT)}: {len(fresh.splitlines())} lines")
    print(
        f"schema {SCHEMA_VERSION}, {len(INSTANTS)} instants, {STAR_COUNT} stars "
        f"(V {stars[0].vmag}..{stars[-1].vmag}, {len(NAMED_STAR_HRS)} named), "
        f"{len(PLANET_NAMES)} planets per instant, {LOCALTIME_RECORD_COUNT} local readings"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
