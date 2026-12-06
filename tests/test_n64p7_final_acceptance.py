"""Final acceptance gate for N64P-7: real time and the "what's up tonight" mode.

This module is the ticket's end-to-end host proof.  It builds
tests/c/final_acceptance_main.c against the portable units the ticket put the
behaviour in -- src/sky/localtime.c (the local-to-UTC conversion, the US
Eastern offsets and the 2026-2030 DST rule, and the set-time editor's field
and offset steps) and src/render/starfield.c with the src/sky/ units it
reaches (the tonight list) -- feeds it deterministic workloads, and judges
the rows it prints against the Python reference in src/skymodel and the
contract docs/specs/N64P-7-prd.yaml states.  No emulator, no network, no
Skyfield: every expected value is computed here from the committed model.

What the sweep adds over the per-bead gates:

* the localtime sweep walks the C conversion over every hour of every DST
  transition day of every rule year 2026-2030, of the flanking days, and of
  three fixed days per year for 2025 and 2031 (outside the rule years but
  inside the library's 1900-2050 range), plus a fixed-seed sample over the
  whole range -- the committed family in tests/c/utc_main.c holds 45 rows,
  this holds over 1300, and the offsets are compared exactly (they are
  categorical) while the JDs are compared inside the committed
  ``localtime.jd_tolerance_days`` band (1e-6 days);
* the wrap sweep walks the set-time editor's five field steps against an
  independent reference built on :mod:`datetime` and :mod:`calendar`
  arithmetic, including the documented boundary rows (the 2040-to-2000 year
  wrap, leap Februaries, the 23:59-to-00:00 carry) and the whole-hour offset
  step clamped to UTC-12..UTC+14;
* the tonight sweep gathers the list at nine instants spanning both DST
  transition days, the seasons and day and night, and holds every build to
  the PRD's list contract -- the uniform strictly-above-ten-degree gate,
  descending altitude order, the fixed capacity, at most ten star entries
  from the committed table's first ten rows, one entry per body, the
  eight-point compass direction of each azimuth, and the deterministic
  reason on an empty build -- and, where the list carries the Moon or a
  planet, to the Python sky model's own altitude and azimuth inside the
  committed per-body bands;
* the chain line ties the fallback instant 2026-11-29T03:00:00Z to its
  Beacon local reading through skytime_jd_from_local, skytime_jd_from_utc
  and sky_time_build, and to the N64P-3 reference JD the committed vectors
  carry.

The console-only behaviour the PRD adds on top -- the RTC boot read and its
readout, the Start/Z/A screen control flow, the recompute-on-time-change
gate and the no-RTC-write rule -- is held by the source gates in
tests/test_rom_source.py and tests/test_n64p7_end_to_end.py, and the picture
gate is `make smoke`; none of those are restated here.

Run with `python3 -m pytest -q tests/test_n64p7_final_acceptance.py` or as
part of `make test`.  Only the host compiler is used.
"""

import calendar
import json
import random
import re
import shutil
import subprocess
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

from skymodel import coordinates, localtime, moon, observer, planets, timeutils, twilight

ROOT = Path(__file__).resolve().parents[1]

FINAL_MAIN_C = ROOT / "tests" / "c" / "final_acceptance_main.c"
STARFIELD_C = ROOT / "src" / "render" / "starfield.c"
STARFIELD_H = ROOT / "src" / "render" / "starfield.h"
MODEL_OUTPUTS_JSON = ROOT / "tests" / "vectors" / "model_outputs.json"

HOST_CFLAGS = ("-std=c99", "-Wall", "-Wextra", "-Werror", "-O2")
HARNESS_SOURCES = (
    "src/sky/localtime.c",
    "src/sky/time.c",
    "src/sky/coords.c",
    "src/sky/observer.c",
    "src/sky/sun.c",
    "src/sky/moon.c",
    "src/sky/planets.c",
    "src/render/starfield.c",
)

# The lines tests/c/final_acceptance_main.c prints, as the gate pins them.
_OK_RE = re.compile(r"^final acceptance OK$", re.MULTILINE)
_CHAIN_RE = re.compile(
    r"^chain jd_utc=([0-9.eE+-]+) jd_local=([0-9.eE+-]+) jd_built=([0-9.eE+-]+)$",
    re.MULTILINE,
)
_LT_RE = re.compile(
    r"^lt i=(\d+) y=(-?\d+) mo=(\d+) d=(\d+) h=(\d+) mi=(\d+) s=(-?\d+) "
    r"offset=([0-9.eE+-]+) jd=([0-9.eE+-]+)$",
    re.MULTILINE,
)
_WRAP_RE = re.compile(
    r"^wrap i=(\d+) field=(year|month|day|hour|minute) "
    r"y=(-?\d+) mo=(\d+) d=(\d+) h=(\d+) mi=(\d+)$",
    re.MULTILINE,
)
_OFFS_RE = re.compile(
    r"^offs i=(\d+) in=([0-9.eE+-]+) steps=(-?\d+) out=([0-9.eE+-]+)$",
    re.MULTILINE,
)
_TN_RE = re.compile(
    r"^tn i=(\d+) count=(\d+) sun=([0-9.eE+-]+) reason=(.+)$",
    re.MULTILINE,
)
_TN_ENTRY_RE = re.compile(
    r"^tn i=(\d+) e=(\d+) name=(.+) alt=([0-9.eE+-]+) az=([0-9.eE+-]+) dir=(\S+)$",
    re.MULTILINE,
)

#: The session offset the harness converts at, the ROM's SKY_UTC_OFFSET_DEFAULT
#: default: US Eastern standard time, hours from UTC.
SESSION_OFFSET_HOURS = -5.0

#: The fallback instant and its Beacon local reading at the session offset:
#: 2026-11-29T03:00:00Z is 2026-11-28 22:00 EST, on the standard side of the
#: 2026 rule (the first Sunday of November is November 1).
FALLBACK_UTC_INSTANT = (2026, 11, 29, 3, 0, 0)
FALLBACK_LOCAL_READING = (2026, 11, 28, 22, 0, 0)
FALLBACK_INSTANT_ISO = "2026-11-29T03:00:00Z"

# ---------------------------------------------------------------------------
# The workloads: deterministic, generated here, never random at run time
# ---------------------------------------------------------------------------


def _localtime_readings() -> list[tuple[int, int, int, int, int, int]]:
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
    """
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


#: The field numbers tests/c/final_acceptance_main.c's wrap mode names.
_WRAP_FIELD_INDICES = {"year": 0, "month": 1, "day": 2, "hour": 3, "minute": 4}


def _wrap_cases() -> list[tuple[tuple[int, int, int, int, int], str, int]]:
    """The set-time editor's five field steps over starts that hold the
    documented boundaries: the 2040-to-2000 year wrap at both ends, leap and
    common Februaries, month ends, the 23:59 and 00:00 hour edges, the
    leap-February borrow, and the fold of a large step across a year
    boundary."""
    cases: list[tuple[tuple[int, int, int, int, int], str, int]] = []
    minute_starts = (
        (2026, 11, 29, 23, 59),
        (2026, 3, 8, 0, 0),
        (2028, 2, 28, 12, 30),
        (2000, 1, 1, 0, 0),
        (2040, 12, 31, 23, 59),
    )
    for start in minute_starts:
        for steps in (-1441, -120, -1, 0, 1, 60, 61, 1439, 1440):
            cases.append((start, "minute", steps))
    hour_starts = (
        (2026, 11, 29, 23, 0),
        (2026, 11, 29, 0, 30),
        (2028, 2, 29, 12, 0),
        (2040, 12, 31, 22, 0),
        (2000, 1, 1, 1, 0),
    )
    for start in hour_starts:
        for steps in (-48, -25, -1, 1, 23, 24, 25, 47):
            cases.append((start, "hour", steps))
    day_starts = (
        (2028, 2, 28, 12, 0),
        (2027, 2, 28, 12, 0),
        (2028, 1, 31, 0, 0),
        (2028, 3, 1, 12, 0),
        (2026, 3, 1, 0, 0),
        (2040, 12, 31, 23, 59),
        (2000, 1, 1, 0, 0),
        (2026, 11, 29, 22, 0),
    )
    for start in day_starts:
        for steps in (-400, -31, -1, 1, 28, 29, 30, 59, 60, 365, 366, 400):
            cases.append((start, "day", steps))
    month_starts = (
        (2028, 1, 31, 10, 0),
        (2027, 1, 31, 10, 0),
        (2026, 12, 31, 23, 59),
        (2040, 12, 15, 0, 0),
        (2000, 2, 29, 12, 0),
        (2026, 3, 8, 2, 0),
    )
    for start in month_starts:
        for steps in (-25, -13, -1, 0, 1, 12, 13, 24):
            cases.append((start, "month", steps))
    year_starts = (
        (2040, 2, 29, 12, 0),
        (2000, 2, 29, 0, 0),
        (2028, 2, 29, 23, 59),
        (2026, 11, 29, 22, 0),
        (2040, 12, 31, 23, 59),
    )
    for start in year_starts:
        for steps in (-41, -1, 1, 14, 41):
            cases.append((start, "year", steps))
    return cases


def _wrap_args(cases: list[tuple[tuple[int, int, int, int, int], str, int]]) -> list[str]:
    """The wrap workload as command-line arguments: the five start fields,
    the field number and the step count, seven ints per case."""
    args: list[str] = []
    for start, field, steps in cases:
        args.extend(str(value) for value in start)
        args.append(str(_WRAP_FIELD_INDICES[field]))
        args.append(str(steps))
    return args


#: The wrap rows the ticket's acceptance criteria name in words, with the
#: result each documents: the year field closes 2040 + 1 into 2000, February
#: ends at 28 or 29 with the year's leap rule, the minute carry rolls the
#: day, and a month step clamps the day to the new month's length.  The sweep
#: holds these against the reference and the harness alike.
_PINNED_WRAP_ROWS: dict[tuple[tuple[int, int, int, int, int], str, int], tuple[int, ...]] = {
    ((2040, 12, 31, 23, 59), "day", 1): (2000, 1, 1, 23, 59),
    ((2000, 1, 1, 0, 0), "day", -1): (2040, 12, 31, 0, 0),
    ((2028, 2, 28, 12, 0), "day", 1): (2028, 2, 29, 12, 0),
    ((2027, 2, 28, 12, 0), "day", 1): (2027, 3, 1, 12, 0),
    ((2028, 3, 1, 12, 0), "day", -1): (2028, 2, 29, 12, 0),
    ((2026, 11, 29, 23, 59), "minute", 1): (2026, 11, 30, 0, 0),
    ((2040, 2, 29, 12, 0), "year", 1): (2000, 2, 29, 12, 0),
    ((2028, 1, 31, 10, 0), "month", 1): (2028, 2, 29, 10, 0),
    ((2027, 1, 31, 10, 0), "month", 1): (2027, 2, 28, 10, 0),
}

_OFFSET_CASES: tuple[tuple[float, int], ...] = (
    (-5.0, -7),
    (-5.0, -8),
    (-12.0, -1),
    (14.0, 1),
    (0.0, 0),
    (-5.0, 19),
    (13.0, 1),
    (-12.0, 26),
    (14.0, -26),
    (-8.0, 3),
)

#: The nine tonight instants, UTC: seven Sun-down nights spanning both 2026
#: DST transition days and the seasons -- the ROM's fixed fallback instant,
#: a DST-window midnight, the spring-forward and fall-back Sundays themselves,
#: the solstice and a January night -- and two Sun-up days, the mid-winter
#: morning and the render harness's day instant.  The PRD names no solar
#: filter, so the day instants witness that the gate is the only filter.
_TONIGHT_NIGHT_INSTANTS: tuple[tuple[int, int, int, int, int, int], ...] = (
    (2026, 11, 29, 3, 0, 0),
    (2026, 8, 1, 4, 0, 0),
    (2026, 3, 8, 7, 0, 0),
    (2026, 11, 1, 6, 30, 0),
    (2026, 6, 21, 3, 0, 0),
    (2026, 1, 15, 5, 0, 0),
    (2026, 7, 4, 2, 0, 0),
)
_TONIGHT_DAY_INSTANTS: tuple[tuple[int, int, int, int, int, int], ...] = (
    (2026, 2, 14, 15, 0, 0),
    (2026, 11, 29, 15, 0, 0),
)

#: The Sun-side margin the scenario check keeps: a night instant must sit at
#: least this many degrees below the horizon and a day instant above it, so
#: the reason contract reads a side the horizon maths cannot flip.
_SUN_SIDE_MARGIN_DEGREES = 1.0

#: The eight compass points, from north through east, and the bucketing the
#: header documents: nearest 45-degree bucket, boundaries at 22.5 + 45*k.
_COMPASS_POINTS = ("N", "NE", "E", "SE", "S", "SW", "W", "NW")

# ---------------------------------------------------------------------------
# The independent references: Python calendar, the committed sky model
# ---------------------------------------------------------------------------

_EDIT_YEAR_MIN = 2000
_EDIT_YEAR_MAX = 2040


def _days_in_month(year: int, month: int) -> int:
    return calendar.monthrange(year, month)[1]


def _wrapped_year(year: int) -> int:
    """The edit-range year wrap the C steps apply: 2040 + 1 is 2000 and
    2000 - 1 is 2040, and a year outside 2000-2040 never survives a step."""
    if year > _EDIT_YEAR_MAX:
        return _EDIT_YEAR_MIN
    if year < _EDIT_YEAR_MIN:
        return _EDIT_YEAR_MAX
    return year


def _step_reference(
    start: tuple[int, int, int, int, int], field: str, steps: int
) -> tuple[int, int, int, int, int]:
    """The documented step rule re-derived on :mod:`datetime`: the minute,
    hour and day fields move one unit at a time through real calendar
    arithmetic with the year wrapped at every carry, and the month and year
    fields move whole fields with the year wrapped and the day clamped once
    after the whole walk to the new month's length."""
    year, month, day, hour, minute = start
    direction = 1 if steps > 0 else -1
    if field in ("minute", "hour", "day"):
        units = {
            "minute": timedelta(minutes=1),
            "hour": timedelta(hours=1),
            "day": timedelta(days=1),
        }
        unit = units[field]
        for _ in range(abs(steps)):
            moment = datetime(year, month, day, hour, minute) + direction * unit
            year, month, day, hour, minute = (
                moment.year,
                moment.month,
                moment.day,
                moment.hour,
                moment.minute,
            )
            year = _wrapped_year(year)
    elif field == "month":
        for _ in range(abs(steps)):
            month += direction
            if month > 12:
                month = 1
                year += 1
            elif month < 1:
                month = 12
                year -= 1
            year = _wrapped_year(year)
        day = min(day, _days_in_month(year, month))
    else:
        for _ in range(abs(steps)):
            year += direction
            year = _wrapped_year(year)
        day = min(day, _days_in_month(year, month))
    return (year, month, day, hour, minute)


def _offset_reference(hours: float, steps: int) -> float:
    """The offset step re-derived: whole hours added, clamped to the civil
    offset range UTC-12 to UTC+14, never wrapped."""
    return min(max(hours + steps, -12.0), 14.0)


def _compass_point(azimuth_degrees: float) -> str:
    """The eight-point compass name re-derived from the header's rule:
    normalise into [0, 360), add half a bucket, divide one bucket out, and
    wrap the top bucket back to north."""
    normalised = azimuth_degrees % 360.0
    bucket = int((normalised + 22.5) / 45.0)
    if bucket >= len(_COMPASS_POINTS):
        bucket -= len(_COMPASS_POINTS)
    return _COMPASS_POINTS[bucket]


def _angular_delta(first: float, second: float) -> float:
    """The smaller of the two arcs between two azimuths, degrees."""
    delta = abs(first - second) % 360.0
    return min(delta, 360.0 - delta)


def _model_document() -> dict[str, object]:
    return json.loads(MODEL_OUTPUTS_JSON.read_text(encoding="utf-8"))


def _python_jd(instant: tuple[int, int, int, int, int, int]) -> float:
    """The UTC Julian date of a UTC instant, the way the committed vectors
    build it."""
    return timeutils.julian_date_from_utc(datetime(*instant))


def _python_lst(jd: float) -> float:
    """The Beacon local sidereal time at *jd*, hours."""
    gmst = timeutils.gmst_hours(jd)
    return timeutils.lst_hours(gmst, observer.BEACON.longitude_degrees)


def _python_moon_altaz(jd: float, lst: float) -> tuple[float, float]:
    """The Moon's geocentric altitude and azimuth at Beacon, the chain
    tools/generate_vectors.py's moon block commits: the geocentric place
    through the same horizon conversion everything else uses, no parallax
    applied (docs/ACCURACY.md's Moon section)."""
    ra_hours, dec_degrees, _distance = moon.moon_geocentric_position(jd)
    altitude, azimuth = coordinates.altaz_from_equatorial(
        ra_hours, dec_degrees, lst, observer.BEACON.latitude_degrees
    )
    return altitude, azimuth


# ---------------------------------------------------------------------------
# The contract numbers, read from the sources that own them, never restated
# ---------------------------------------------------------------------------


def _starfield_capacity() -> int:
    text = STARFIELD_H.read_text(encoding="utf-8")
    match = re.search(r"#define\s+STARFIELD_TONIGHT_CAPACITY\s+(\d+)", text)
    assert match is not None, "src/render/starfield.h defines no STARFIELD_TONIGHT_CAPACITY"
    return int(match.group(1))


def _tonight_gate_and_star_rows() -> tuple[float, int]:
    text = STARFIELD_C.read_text(encoding="utf-8")
    gate = re.search(r"#define\s+STARFIELD_TONIGHT_MIN_ALTITUDE_DEGREES\s+([0-9.]+)f", text)
    rows = re.search(r"#define\s+STARFIELD_TONIGHT_STAR_ROWS\s+(\d+)", text)
    assert gate is not None, "src/render/starfield.c defines no altitude gate"
    assert rows is not None, "src/render/starfield.c defines no star-row cap"
    return float(gate.group(1)), int(rows.group(1))


def _committed_tonight_names() -> tuple[set[str], list[str], dict[str, str]]:
    """The names the tonight builder may carry, as src/render/starfield.c
    states them: the "Moon" literal it inserts, the catalog-to-label pairs of
    its planet table, and the committed star table's proper names in order.
    Returns (body labels, all star names brightest-first, label-to-catalog)."""
    text = STARFIELD_C.read_text(encoding="utf-8")
    labels = set()
    moon_literal = re.search(r'tonight_insert\(out,\s*"([^"]+)"', text)
    assert moon_literal is not None, "src/render/starfield.c inserts no Moon literal"
    labels.add(moon_literal.group(1))
    planet_block = re.search(
        r"starfield_tonight_planets\[STARFIELD_TONIGHT_PLANET_COUNT\]\s*=\s*\{(.*?)\n\};",
        text,
        re.DOTALL,
    )
    assert planet_block is not None, "src/render/starfield.c holds no planet table"
    planet_pairs = re.findall(r'\{\s*"([a-z]+)",\s*"([^"]+)"\s*\}', planet_block.group(1))
    assert len(planet_pairs) == 5, planet_pairs
    catalog_by_label = {label: catalog for catalog, label in planet_pairs}
    labels.update(catalog_by_label)
    start = text.index("/* BEGIN GENERATED STAR NAME TABLE */")
    end = text.index("/* END GENERATED STAR NAME TABLE */", start)
    star_names = re.findall(r'\{\s*\d+,\s*"([^"]+)"', text[start:end])
    assert len(star_names) >= 10, star_names
    return labels, star_names, catalog_by_label


# ---------------------------------------------------------------------------
# The harness: built once per session, run per test
# ---------------------------------------------------------------------------


def _compiler() -> str:
    compiler = shutil.which("gcc") or shutil.which("cc")
    assert compiler is not None, (
        "no host C compiler on PATH: install gcc or run the gate with "
        "make test-c CC=/path/to/cc"
    )
    return compiler


@pytest.fixture(scope="session")
def harness(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Build tests/c/final_acceptance_main.c against the portable units once
    per session, with the library's own flags, and return the executable.
    Any diagnostic fails the fixture: the gate builds the units the way the
    console does, so a warning is a failure here too."""
    build = tmp_path_factory.mktemp("n64p7_final_acceptance")
    compiler = _compiler()
    objects: list[Path] = []
    for relative in (*HARNESS_SOURCES, "tests/c/final_acceptance_main.c"):
        source = ROOT / relative
        assert source.is_file(), f"{relative} does not exist"
        obj = build / f"{source.stem}.o"
        completed = subprocess.run(
            [compiler, *HOST_CFLAGS, "-I", str(ROOT), "-c", str(source), "-o", str(obj)],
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
        objects.append(obj)
    executable = build / "final_acceptance"
    link = subprocess.run(
        [compiler, *HOST_CFLAGS, "-o", str(executable), *(str(o) for o in objects), "-lm"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert link.returncode == 0, (
        f"linking the final acceptance harness failed:\n{link.stdout}{link.stderr}"
    )
    return executable


def _run(harness: Path, *args: str) -> str:
    """Run the harness on one workload and return its stdout, asserting the
    walk completed."""
    completed = subprocess.run(
        [str(harness), *args],
        capture_output=True,
        text=True,
        check=False,
        cwd=ROOT,
    )
    assert completed.returncode == 0, (
        f"the final acceptance harness failed:\n{completed.stdout}\n{completed.stderr}"
    )
    assert _OK_RE.search(completed.stdout) is not None, completed.stdout
    return completed.stdout


def _int_args(rows: list[tuple[int, ...]]) -> list[str]:
    """Flatten int rows into command-line arguments."""
    args: list[str] = []
    for row in rows:
        args.extend(str(value) for value in row)
    return args


def _parse_tonight(out: str) -> tuple[list[re.Match[str]], dict[int, list[re.Match[str]]]]:
    """Split the harness's tonight output into its per-instant header rows
    and its per-instant entry rows, in print order."""
    headers: list[re.Match[str]] = []
    entries: dict[int, list[re.Match[str]]] = {}
    for line in out.splitlines():
        header = _TN_RE.match(line)
        if header is not None:
            headers.append(header)
            continue
        entry = _TN_ENTRY_RE.match(line)
        if entry is not None:
            entries.setdefault(int(entry.group(1)), []).append(entry)
    return headers, entries


# ---------------------------------------------------------------------------
# US-2: the local-to-UTC conversion, swept against the Python reference
# ---------------------------------------------------------------------------


def test_the_localtime_sweep_matches_the_python_reference_across_the_whole_rule_range(
    harness: Path,
) -> None:
    """Every swept reading converts as src/skymodel/localtime.py says: the
    applied offset exactly -- the offsets are categorical, -4.0 inside the
    2026-2030 window and -5.0 outside it, so there is no band -- and the UTC
    Julian date inside the committed ``localtime.jd_tolerance_days`` band
    (1e-6 days, the band tests/c/utc_main.c is judged by).

    The sweep is not vacuous: it walks over 1300 readings, both sides of the
    rule appear in bulk, the outside-rule years 2025 and 2031 come back
    standard at every hour of their transition-shaped days, and every rule
    year's two transition days are covered at every hour."""
    readings = _localtime_readings()
    localtime_block = _model_document()["localtime"]
    assert isinstance(localtime_block, dict)
    band = float(localtime_block["jd_tolerance_days"])  # type: ignore[arg-type]

    out = _run(harness, "localtime", str(len(readings)), *_int_args(readings))
    rows = list(_LT_RE.finditer(out))
    assert len(rows) == len(readings), f"{len(rows)} of {len(readings)} rows parsed"

    dst_side = 0
    for row, reading in zip(rows, readings, strict=True):
        index = int(row.group(1))
        got_fields = tuple(int(row.group(k)) for k in range(2, 8))
        assert got_fields == reading, f"row {index} read back {got_fields}, sent {reading}"
        year, month, day, hour = reading[0], reading[1], reading[2], reading[3]
        expected_offset = localtime.us_eastern_offset_hours(year, month, day, hour)
        got_offset = float(row.group(8))
        assert got_offset == expected_offset, (
            f"row {index} {reading}: applied offset {got_offset}, the Python rule "
            f"says {expected_offset}"
        )
        dst_side += int(localtime.is_dst(year, month, day, hour))
        expected_jd = localtime.jd_from_local(reading, SESSION_OFFSET_HOURS)
        got_jd = float(row.group(9))
        assert abs(got_jd - expected_jd) <= band, (
            f"row {index} {reading}: JD {got_jd}, the Python reference says "
            f"{expected_jd}, band {band}"
        )
        if year in (2025, 2031):
            assert got_offset == localtime.US_EASTERN_STANDARD_OFFSET_HOURS, (
                f"row {index} {reading} sits outside the rule years and must be "
                f"standard, got {got_offset}"
            )

    assert dst_side > 100, f"only {dst_side} DST-side readings in the sweep"
    assert len(readings) - dst_side > 100, "the sweep carries no standard-side readings"
    covered_days = {(reading[0], reading[1], reading[2]) for reading in readings}
    for year in range(localtime.DST_FIRST_YEAR, localtime.DST_LAST_YEAR + 1):
        start = localtime.second_sunday_of_march(year)
        end = localtime.first_sunday_of_november(year)
        assert (start.year, start.month, start.day) in covered_days, year
        assert (end.year, end.month, end.day) in covered_days, year

    chain = _CHAIN_RE.search(out)
    assert chain is not None, f"the localtime walk printed no chain line:\n{out}"


# ---------------------------------------------------------------------------
# US-3: the set-time editor's field steps, swept against calendar arithmetic
# ---------------------------------------------------------------------------


def test_the_wrap_sweep_matches_independent_calendar_arithmetic(harness: Path) -> None:
    """Every wrap row lands exactly where the documented rule says, with no
    band: a calendar step is categorical.  The reference is built on
    :mod:`datetime` and :mod:`calendar` arithmetic -- an independent engine
    from the C unit's civil-day machinery -- with the year wrapped inside
    2000-2040 at every carry and the day clamped once after a month or year
    walk.  All five fields are walked, and the rows the acceptance criteria
    name in words hold their documented results."""
    cases = _wrap_cases()
    out = _run(harness, "wrap", str(len(cases)), *_wrap_args(cases))
    rows = list(_WRAP_RE.finditer(out))
    assert len(rows) == len(cases), f"{len(rows)} of {len(cases)} rows parsed"

    fields_seen: set[str] = set()
    results: dict[tuple[tuple[int, int, int, int, int], str, int], tuple[int, ...]] = {}
    for row, (start, field, steps) in zip(rows, cases, strict=True):
        index = int(row.group(1))
        assert row.group(2) == field, f"row {index} walked field {row.group(2)}, sent {field}"
        got = (
            int(row.group(3)),
            int(row.group(4)),
            int(row.group(5)),
            int(row.group(6)),
            int(row.group(7)),
        )
        expected = _step_reference(start, field, steps)
        assert got == expected, (
            f"row {index} {start} {field} {steps:+d}: harness says {got}, the "
            f"calendar reference says {expected}"
        )
        fields_seen.add(field)
        results[(start, field, steps)] = got

    assert fields_seen == {"year", "month", "day", "hour", "minute"}, fields_seen
    for case, pinned in _PINNED_WRAP_ROWS.items():
        start, field, steps = case
        assert case in results, f"the pinned case {case} is not in the sweep"
        assert results[case] == pinned, (
            f"{start} {field} {steps:+d}: documented {pinned}, harness {results[case]}"
        )
        assert _step_reference(start, field, steps) == pinned, case


def test_the_offset_step_sweep_clamps_in_whole_hours_to_the_civil_range(
    harness: Path,
) -> None:
    """The session-offset field steps by whole hours and clamps to UTC-12 to
    UTC+14, never wrapping, and whole hours stay whole: every row equals the
    clamp of ``hours + steps`` exactly (the arithmetic is small-integer
    float32, so there is no band), and both clamp ends are witnessed."""
    args: list[str] = []
    for hours, steps in _OFFSET_CASES:
        args.append(repr(hours))
        args.append(str(steps))
    out = _run(harness, "offsetstep", str(len(_OFFSET_CASES)), *args)
    rows = list(_OFFS_RE.finditer(out))
    assert len(rows) == len(_OFFSET_CASES), f"{len(rows)} of {len(_OFFSET_CASES)} rows"

    clamp_ends = set()
    for row, (hours, steps) in zip(rows, _OFFSET_CASES, strict=True):
        got_hours = float(row.group(2))
        got_steps = int(row.group(3))
        got_out = float(row.group(4))
        assert got_hours == hours and got_steps == steps, row.group(0)
        expected = _offset_reference(hours, steps)
        assert got_out == expected, (
            f"offset {hours} {steps:+d}: harness says {got_out}, the clamp "
            f"reference says {expected}"
        )
        assert got_out == int(got_out), f"offset {hours} {steps:+d} left whole hours: {got_out}"
        clamp_ends.add(got_out)
    assert -12.0 in clamp_ends and 14.0 in clamp_ends, clamp_ends


# ---------------------------------------------------------------------------
# US-4/US-5: the tonight list, swept against the list contract and the model
# ---------------------------------------------------------------------------


def test_the_tonight_sweep_holds_the_list_contract_at_every_instant(harness: Path) -> None:
    """At every swept instant the gathered list holds the PRD's contract:
    the count inside the fixed capacity (read from the header's macro), the
    uniform strictly-above-gate rule (the builder's own 10.0f literal), the
    descending-altitude order, no body twice, every name a committed body or
    one of the committed table's first ten star rows with at most ten star
    entries, and every compass direction equal to the eight-point bucket the
    header's rule names for that azimuth.  A non-empty build carries no
    reason; an empty one would carry the Sun-matching string.  The instants
    are not vacuous: the scenario rows put the Sun a full degree to the side
    they claim, and with the committed sixteen-body set the list is never
    empty, so every property row here is walked on real entries."""
    capacity = _starfield_capacity()
    gate, star_rows = _tonight_gate_and_star_rows()
    # The PRD's three numbers, pinned to the values the ticket names: one
    # Moon + five planets + ten stars fill the sixteen slots, the uniform
    # gate is strictly above ten degrees, and the star source is the
    # committed table's first ten rows.  Reading them from the sources that
    # own them and pinning them here is what keeps a silently changed
    # constant from walking through the sweep unchallenged.
    assert capacity == 16, f"STARFIELD_TONIGHT_CAPACITY is {capacity}, the PRD names 16"
    assert gate == 10.0, f"the altitude gate is {gate}, the PRD names 10.0f"
    assert star_rows == 10, f"STARFIELD_TONIGHT_STAR_ROWS is {star_rows}, the PRD names 10"
    labels, star_names, _catalog_by_label = _committed_tonight_names()
    brightest = set(star_names[:star_rows])
    allowed = labels | brightest

    instants = list(_TONIGHT_NIGHT_INSTANTS) + list(_TONIGHT_DAY_INSTANTS)
    out = _run(harness, "tonight", str(len(instants)), *_int_args(instants))
    headers, entries_by_instant = _parse_tonight(out)
    assert len(headers) == len(instants), f"{len(headers)} of {len(instants)} headers"

    total_entries = 0
    for index, (header, instant) in enumerate(zip(headers, instants, strict=True)):
        assert int(header.group(1)) == index
        count = int(header.group(2))
        reason = header.group(4).strip()
        assert 0 <= count <= capacity, f"instant {instant}: count {count}"
        entries = entries_by_instant.get(index, [])
        assert len(entries) == count, f"instant {instant}: {len(entries)} of {count} entries"

        altitudes: list[float] = []
        names: list[str] = []
        star_entries = 0
        for position, entry in enumerate(entries):
            assert int(entry.group(2)) == position
            name = entry.group(3)
            altitude = float(entry.group(4))
            azimuth = float(entry.group(5))
            direction = entry.group(6)
            assert altitude > gate, (
                f"instant {instant} entry {position} {name}: altitude {altitude} "
                f"is not strictly above the {gate} degree gate"
            )
            assert name in allowed, f"instant {instant} entry {position}: {name} uncommitted"
            if name in brightest:
                star_entries += 1
            expected_direction = _compass_point(azimuth)
            assert direction == expected_direction, (
                f"instant {instant} entry {position} {name}: azimuth {azimuth} "
                f"names {expected_direction}, the list carries {direction}"
            )
            altitudes.append(altitude)
            names.append(name)
        assert star_entries <= star_rows, (
            f"instant {instant}: {star_entries} star entries, cap {star_rows}"
        )
        assert len(set(names)) == len(names), f"instant {instant}: a body is listed twice"
        assert altitudes == sorted(altitudes, reverse=True), (
            f"instant {instant}: altitudes are not non-increasing: {altitudes}"
        )
        assert count > 0, (
            f"instant {instant}: the committed sixteen-body set never leaves the "
            "list empty, so an empty build here is a regression"
        )
        assert reason == "-", f"instant {instant}: a non-empty build carries reason {reason!r}"
        total_entries += count

    # The scenario rows: the Sun sits the claimed side of the horizon by a
    # full degree at every instant, in the Python model the reason contract
    # reads.
    for instant in _TONIGHT_NIGHT_INSTANTS:
        altitude = twilight.sun_altitude(_python_jd(instant), observer.BEACON)
        assert altitude < -_SUN_SIDE_MARGIN_DEGREES, (
            f"night instant {instant}: the Python Sun stands at {altitude} degrees"
        )
    for instant in _TONIGHT_DAY_INSTANTS:
        altitude = twilight.sun_altitude(_python_jd(instant), observer.BEACON)
        assert altitude > _SUN_SIDE_MARGIN_DEGREES, (
            f"day instant {instant}: the Python Sun stands at {altitude} degrees"
        )

    # The anti-vacuity floor for the sweep as a whole: of the sixteen bodies
    # gathered, an instant with the Sun down still lists several above the
    # gate, so require an average of four entries per instant across the
    # nine -- a harness that printed empty or truncated lists fails here even
    # though every single-instant row above would pass.
    assert total_entries >= 4 * len(instants), (
        f"the sweep gathered only {total_entries} entries across {len(instants)} "
        "instants, under the four-per-instant floor"
    )


def test_the_tonight_entries_sit_where_the_python_sky_model_puts_them(harness: Path) -> None:
    """Where the list places the bodies it names outside the star table:
    every Moon and planet entry sits at the altitude and azimuth the
    committed Python model computes for that instant, inside the bands
    tests/vectors/model_outputs.json commits for the C port against this
    model -- ``moon.altitude_degrees``/``moon.azimuth_degrees`` (1e-2
    degrees) and ``planets.altitude_degrees``/``planets.azimuth_degrees``
    (5e-2 degrees), the same bands the per-body harnesses are judged by.
    Azimuth is compared as the smaller arc between the two values.  The
    sweep is not vacuous: the Moon appears, every one of the five committed
    planets appears at least once, and the banded entries number in the
    dozens."""
    tolerances = _model_document()["tolerances_degrees"]
    assert isinstance(tolerances, dict)
    moon_band = float(tolerances["moon.altitude_degrees"])
    moon_az_band = float(tolerances["moon.azimuth_degrees"])
    planet_band = float(tolerances["planets.altitude_degrees"])
    planet_az_band = float(tolerances["planets.azimuth_degrees"])

    _labels, _star_names, catalog_by_label = _committed_tonight_names()
    instants = list(_TONIGHT_NIGHT_INSTANTS) + list(_TONIGHT_DAY_INSTANTS)
    out = _run(harness, "tonight", str(len(instants)), *_int_args(instants))
    headers, entries_by_instant = _parse_tonight(out)
    assert len(headers) == len(instants)

    moon_entries = 0
    planet_labels_seen: set[str] = set()
    banded = 0
    for index, (header, instant) in enumerate(zip(headers, instants, strict=True)):
        count = int(header.group(2))
        jd = _python_jd(instant)
        lst = _python_lst(jd)
        moon_altitude, moon_azimuth = _python_moon_altaz(jd, lst)
        entries = entries_by_instant.get(index, [])
        assert len(entries) == count
        for entry in entries:
            name = entry.group(3)
            altitude = float(entry.group(4))
            azimuth = float(entry.group(5))
            if name == "Moon":
                moon_entries += 1
                banded += 1
                assert abs(altitude - moon_altitude) <= moon_band, (
                    f"instant {instant} Moon altitude {altitude}, the model says "
                    f"{moon_altitude}, band {moon_band}"
                )
                assert _angular_delta(azimuth, moon_azimuth) <= moon_az_band, (
                    f"instant {instant} Moon azimuth {azimuth}, the model says "
                    f"{moon_azimuth}, band {moon_az_band}"
                )
            elif name in catalog_by_label:
                planet_labels_seen.add(name)
                banded += 1
                py_altitude, py_azimuth, _distance = planets.planet_altaz(
                    catalog_by_label[name], jd, observer.BEACON
                )
                assert abs(altitude - py_altitude) <= planet_band, (
                    f"instant {instant} {name} altitude {altitude}, the model says "
                    f"{py_altitude}, band {planet_band}"
                )
                assert _angular_delta(azimuth, py_azimuth) <= planet_az_band, (
                    f"instant {instant} {name} azimuth {azimuth}, the model says "
                    f"{py_azimuth}, band {planet_az_band}"
                )

    assert moon_entries >= 1, "the sweep never listed the Moon"
    assert planet_labels_seen == set(catalog_by_label), (
        f"the sweep never listed every committed planet: {sorted(planet_labels_seen)}"
    )
    assert banded >= 20, f"only {banded} entries were checked against the model"


def test_the_sun_under_the_reason_contract_matches_the_python_model(harness: Path) -> None:
    """The Sun altitude the reason path reads, at every swept instant: the
    harness's ``sky_sun_altitude`` lands on the Python model's own
    ``twilight.sun_altitude`` inside the committed ``sun.altitude_degrees``
    band (5e-3 degrees), the band the committed sun vectors judge the C port
    by.  This is the number the empty-build reason branches on, so the two
    languages must not disagree about which side of the horizon it stands
    at."""
    tolerances = _model_document()["tolerances_degrees"]
    assert isinstance(tolerances, dict)
    band = float(tolerances["sun.altitude_degrees"])
    instants = list(_TONIGHT_NIGHT_INSTANTS) + list(_TONIGHT_DAY_INSTANTS)
    out = _run(harness, "tonight", str(len(instants)), *_int_args(instants))
    headers, _entries = _parse_tonight(out)
    assert len(headers) == len(instants)
    for header, instant in zip(headers, instants, strict=True):
        expected = twilight.sun_altitude(_python_jd(instant), observer.BEACON)
        got = float(header.group(3))
        assert abs(got - expected) <= band, (
            f"instant {instant}: C sun altitude {got}, the Python model says "
            f"{expected}, band {band}"
        )


# ---------------------------------------------------------------------------
# US-1/US-2: the fallback instant, chained end to end
# ---------------------------------------------------------------------------


def test_the_fallback_chain_links_the_local_conversion_to_the_built_instant(
    harness: Path,
) -> None:
    """The chain the ROM's fixed-source branch walks, in one place: the
    fallback instant 2026-11-29T03:00:00Z, its Beacon local reading
    2026-11-28 22:00 EST at the session offset, sky_time_build's own JD for
    the instant, the N64P-3 reference JD the committed vectors carry for it,
    and the Python reference's own conversion of the reading -- all one
    instant inside the committed ``localtime.jd_tolerance_days`` band
    (1e-6 days), with the reading on the standard side of the 2026 rule.  A
    sign flip, a widened window or a moved origin would break the instant
    here, in the numbers the ROM actually boots on."""
    localtime_block = _model_document()["localtime"]
    assert isinstance(localtime_block, dict)
    band = float(localtime_block["jd_tolerance_days"])  # type: ignore[arg-type]
    out = _run(harness, "localtime", "0")
    chain = _CHAIN_RE.search(out)
    assert chain is not None, f"no chain line:\n{out}"
    jd_utc = float(chain.group(1))
    jd_local = float(chain.group(2))
    jd_built = float(chain.group(3))

    assert abs(jd_local - jd_utc) <= band, (
        f"the local reading converts to {jd_local}, the UTC instant is {jd_utc}"
    )
    assert abs(jd_built - jd_utc) <= band, (
        f"sky_time_build carries {jd_built}, the instant is {jd_utc}"
    )

    records = _model_document()["records"]
    assert isinstance(records, list)
    matches = [record for record in records if record["instant"] == FALLBACK_INSTANT_ISO]
    assert len(matches) == 1, f"{len(matches)} committed records for {FALLBACK_INSTANT_ISO}"
    reference = float(matches[0]["jd"])
    assert abs(jd_utc - reference) <= band, (
        f"the library's JD {jd_utc} is not the N64P-3 reference {reference}"
    )

    year, month, day, hour = FALLBACK_LOCAL_READING[:4]
    assert not localtime.is_dst(year, month, day, hour), (
        "the fallback reading sits on the DST side, but 2026-11-28 22:00 is "
        "after the first Sunday of November"
    )
    py_jd = localtime.jd_from_local(FALLBACK_LOCAL_READING, SESSION_OFFSET_HOURS)
    assert abs(py_jd - jd_utc) <= band, (
        f"the Python reference converts the reading to {py_jd}, the chain says {jd_utc}"
    )
    utc_jd = _python_jd(FALLBACK_UTC_INSTANT)
    assert abs(utc_jd - jd_utc) <= band, (
        f"the Python instant {utc_jd} is not the chain's {jd_utc}"
    )


# ---------------------------------------------------------------------------
# The harness itself: the gate can fail
# ---------------------------------------------------------------------------


def test_the_harness_refuses_an_unknown_mode_and_a_malformed_row(harness: Path) -> None:
    """The emitter fails loudly instead of printing a plausible walk: an
    unknown mode, a field that is not an integer and a workload whose size
    does not match its count each exit 2, so the sweeps above cannot pass on
    a harness that silently dropped their input."""
    unknown = subprocess.run(
        [str(harness), "nonsense"], capture_output=True, text=True, check=False
    )
    assert unknown.returncode == 2, unknown.stdout + unknown.stderr

    malformed = subprocess.run(
        [str(harness), "tonight", "1", "2026", "11", "not-a-number", "3", "0", "0"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert malformed.returncode == 2, malformed.stdout + malformed.stderr

    short = subprocess.run(
        [str(harness), "tonight", "2", "2026", "11", "29", "3", "0", "0"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert short.returncode == 2, short.stdout + short.stderr
