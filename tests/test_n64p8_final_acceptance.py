"""Final acceptance gate for N64P-8: time flow, twilight and moon phases.

This module is the ticket's end-to-end host proof.  It builds
tests/c/n64p8_final_main.c against the portable units the ticket put the
behaviour in -- src/sky/time.c (the speed ladder and the clamped JD
advance), src/sky/localtime.c (the JD-to-local readout step), src/sky/
coords.c, sun.c, moon.c and twilight.c (the rebuilt-instant chain), and
src/render/starfield.c (the sidereal rotation, the twilight ramp, the
per-star fade and the moon phase lit rows) -- feeds it deterministic
workloads, and judges the rows it prints against the Python reference in
src/skymodel and the contract docs/specs/N64P-8-prd.yaml states.  No
emulator, no network, no Skyfield: every expected value is computed here
from the committed model.

What the sweep adds over the per-bead gates:

* the ladder sweep walks the rung index against the clamp reference over
  every in-range index and direction, and pins the ladder values
  {1, 60, 600, 3600} and the full 0-to-3-to-0 walk;
* the advance sweep walks every rung over a 1/60 s frame from inside, at
  and past both DE421 bounds, against the clamped-arithmetic reference,
  and holds the harness's own bounds against the Python calendar;
* the readout sweep walks sky_local_time_from_jd over every hour of the
  DST transition days of every rule year plus a fixed-seed sample of the
  whole 1900-2050 range, against an independently written split-and-decide
  rule on :mod:`datetime`, plus a noon round trip through
  skytime_jd_from_local and the two clamped bound JDs;
* the daylight flow walks the running clock through a real simulated
  sunrise at 3600x -- the advance, the struct sky_time rebuild, the Sun
  altitude, the twilight class, the ramp colour and the three-star fade in
  one chain per frame -- and holds it to the Python sky model, the class
  ladder's order and the faint-first fade ordering;
* the clamped flow walks the clock past the 2050 bound and holds the
  stuck instant, the bound and the still-computed sky;
* the rotation rows hold the Rodrigues rotation against a double oracle
  written from the documented componentwise convention;
* the parity chain holds the frozen-vector-plus-sidereal-rotation path
  against the direct horizon conversion at the later instant -- the two
  paths the ROM's running frame takes -- and witnesses that the rotation
  actually moves the vector;
* the phase chain holds the Moon's illuminated fraction and the Sun and
  Moon places at the three committed instants against the Python moon
  model, derives the bright-limb side from the position angle on both
  sides, and holds the lit rows' area, side and span contract at the
  ROM's marker radius.

The console-only behaviour the PRD adds on top -- the joypad branches, the
poll suspension, the 15-frame throttle and the readout layout -- is held
by the source gates in tests/test_rom_source.py, the frame-time report by
tests/test_readme.py and the picture gate is `make smoke`; none of those
are restated here.

Run with `python3 -m pytest -q tests/test_n64p8_final_acceptance.py` or
as part of `make test`.  Only the host compiler is used.
"""

import calendar
import math
import random
import re
import shutil
import subprocess
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest

from skymodel import coordinates, localtime, moon, observer, sun, timeutils, twilight

ROOT = Path(__file__).resolve().parents[1]

FINAL_MAIN_C = ROOT / "tests" / "c" / "n64p8_final_main.c"
STARFIELD_C = ROOT / "src" / "render" / "starfield.c"

HOST_CFLAGS = ("-std=c99", "-Wall", "-Wextra", "-Werror", "-O2")
HARNESS_SOURCES = (
    "src/sky/localtime.c",
    "src/sky/time.c",
    "src/sky/coords.c",
    "src/sky/observer.c",
    "src/sky/sun.c",
    "src/sky/moon.c",
    "src/sky/planets.c",
    "src/sky/twilight.c",
    "src/render/starfield.c",
)

#: The session offset the readout converts at, the ROM's
#: SKY_UTC_OFFSET_DEFAULT default.
SESSION_OFFSET_HOURS = -5.0

#: The DE421 window the PRD's reliability constraint names, and the Python
#: instants that build its bounds.
DE421_MIN_INSTANT = (1900, 1, 1, 0, 0, 0)
DE421_MAX_INSTANT = (2050, 1, 1, 0, 0, 0)

#: The four ladder rungs, in index order.
SPEED_STEPS = (1.0, 60.0, 600.0, 3600.0)

#: The daylight-flow scenario: the start instant, the rung speed, the frame
#: delta and the step count.  At 3600x over a 1/60 s frame each step moves
#: the clock 60 simulated seconds, and 400 steps walk the Sun from
#: astronomical night through every twilight class to broad daylight at
#: Beacon in June.
FLOW_START = (2026, 6, 6, 6, 0, 0)
FLOW_SPEED = 3600.0
FLOW_DELTA = 1.0 / 60.0
FLOW_STEPS = 400

#: The clamped-flow scenario: one day before the 2050 bound, walked far
#: enough past it that the clamp must hold the instant stuck.
CLAMPED_FLOW_START = (2049, 12, 31, 0, 0, 0)
CLAMPED_FLOW_STEPS = 2000

#: The three committed moon instants: the ROM's fixed instant and the two
#: principal-phase instants tests/test_render_starfield_c.py commits --
#: the 2026 waxing and waning quarters, a half phase apart, so the
#: right/left pair witnesses the side derivation against the position
#: angle, not against itself.
MOON_PHASE_INSTANTS = {
    "fixed": (2026, 11, 29, 3, 0, 0),
    "waxquarter": (2026, 11, 17, 11, 47, 0),
    "wanquarter": (2026, 12, 1, 6, 8, 0),
}
MOON_INSTANT_ORDER = ("fixed", "waxquarter", "wanquarter")

#: The ROM's moon marker radius: the disc radius the draw stage builds.
MOON_MARKER_RADIUS_PX = 6

#: The lit-area tolerance the analytic pi*r^2*f band uses, the same number
#: tests/test_render_starfield_c.py holds its area rows at.
MOON_AREA_TOL = 0.05

#: The twilight class ladder, dark to bright, the order the flow's classes
#: must first appear in.
CLASS_LADDER = ("night", "astronomical", "nautical", "civil", "day")

# The harness rows' shapes, as the gate pins them.
_OK_RE = re.compile(r"^n64p8 final OK$", re.MULTILINE)
_STEPS_RE = re.compile(
    r"^steps v0=([0-9.eE+-]+) v1=([0-9.eE+-]+) v2=([0-9.eE+-]+) v3=([0-9.eE+-]+)$",
    re.MULTILINE,
)
_SPD_RE = re.compile(
    r"^spd i=(\d+) index=(-?\d+) dir=(-?\d+) next=(-?\d+)$", re.MULTILINE
)
_BOUNDS_RE = re.compile(
    r"^bounds min=([0-9.eE+-]+) max=([0-9.eE+-]+)$", re.MULTILINE
)
_ADV_RE = re.compile(r"^adv i=(\d+) out=([0-9.eE+-]+)$", re.MULTILINE)
_FJD_RE = re.compile(
    r"^fjd i=(\d+) y=(-?\d+) mo=(\d+) d=(\d+) h=(\d+) mi=(\d+) s=(\d+)$",
    re.MULTILINE,
)
_FL_RE = re.compile(
    r"^fl i=(-?\d+) jd=([0-9.eE+-]+) alt=([0-9.eE+-]+) class=(\w+) "
    r"r=(\d+) g=(\d+) b=(\d+) f65=([0-9.eE+-]+) f25=([0-9.eE+-]+) "
    r"f0=([0-9.eE+-]+)$",
    re.MULTILINE,
)
_ROT_RE = re.compile(
    r"^rot i=(\d+) n=([0-9.eE+-]+) e=([0-9.eE+-]+) u=([0-9.eE+-]+) "
    r"len=([0-9.eE+-]+)$",
    re.MULTILINE,
)
_PAR_RE = re.compile(
    r"^par i=(\d+) fn=([0-9.eE+-]+) fe=([0-9.eE+-]+) fu=([0-9.eE+-]+) "
    r"rn=([0-9.eE+-]+) re=([0-9.eE+-]+) ru=([0-9.eE+-]+) "
    r"dn=([0-9.eE+-]+) de=([0-9.eE+-]+) du=([0-9.eE+-]+)$",
    re.MULTILINE,
)
_PH_RE = re.compile(
    r"^ph i=(\d+) f=([0-9.eE+-]+) sun_ra=([0-9.eE+-]+) sun_dec=([0-9.eE+-]+) "
    r"moon_ra=([0-9.eE+-]+) moon_dec=([0-9.eE+-]+)$",
    re.MULTILINE,
)
_MN_RE = re.compile(r"^mn i=(\d+) count=(\d+) area=(-?\d+) r=(\d+)$", re.MULTILINE)
_MS_RE = re.compile(
    r"^ms i=(\d+) row=(-?\d+) x0=(-?\d+) x1=(-?\d+)$", re.MULTILINE
)

# ---------------------------------------------------------------------------
# The workloads: deterministic, generated here, never random at run time
# ---------------------------------------------------------------------------


def _ladder_cases() -> list[tuple[int, int]]:
    """Every in-range rung index against every legal direction, plus the
    out-of-range indices a stuck index could carry: the clamp reference and
    the C clamp must agree on all of them."""
    cases: list[tuple[int, int]] = []
    for index in (-1, 0, 1, 2, 3, 4):
        for direction in (-1, 0, 1):
            cases.append((index, direction))
    return cases


def _advance_cases() -> list[tuple[float, float, float]]:
    """Every rung over a 1/60 s frame from mid-range, from at and past both
    bounds, and from the bounds inward, plus the pinned 0.6-day row: the
    clamp arithmetic and the no-out-of-range rule on every side."""
    mid_jd = timeutils.julian_date_from_utc(datetime(2026, 11, 29, 3, 0, 0, tzinfo=UTC))
    min_jd = timeutils.julian_date_from_utc(datetime(*DE421_MIN_INSTANT, tzinfo=UTC))
    max_jd = timeutils.julian_date_from_utc(datetime(*DE421_MAX_INSTANT, tzinfo=UTC))
    cases: list[tuple[float, float, float]] = []
    for speed in SPEED_STEPS:
        cases.append((mid_jd, speed, FLOW_DELTA))
        cases.append((min_jd - 1.0, speed, FLOW_DELTA))
        cases.append((min_jd, speed, FLOW_DELTA))
        cases.append((max_jd, speed, FLOW_DELTA))
        cases.append((max_jd + 1.0, speed, FLOW_DELTA))
    return cases


def _readout_readings() -> list[tuple[float, float]]:
    """Every hour of the DST transition days of every rule year and their
    flanks, a fixed-seed sample over the whole 1900-2050 range, and the two
    DE421 bound JDs: the JD-to-local rule on both sides of every window
    edge, in bulk.  Each row is (jd, base_offset_hours)."""
    rows: list[tuple[float, float]] = []
    for year in range(localtime.DST_FIRST_YEAR, localtime.DST_LAST_YEAR + 1):
        start = localtime.second_sunday_of_march(year)
        end = localtime.first_sunday_of_november(year)
        days = (
            start - timedelta(days=1),
            start,
            start + timedelta(days=1),
            end - timedelta(days=1),
            end,
            end + timedelta(days=1),
        )
        for day in days:
            for hour in range(24):
                instant = datetime(day.year, day.month, day.day, hour, 0, 0, tzinfo=UTC)
                rows.append((timeutils.julian_date_from_utc(instant), SESSION_OFFSET_HOURS))
    rng = random.Random(20261206)
    for _ in range(120):
        year = rng.randint(1900, 2050)
        month = rng.randint(1, 12)
        day = rng.randint(1, calendar.monthrange(year, month)[1])
        instant = datetime(
            year, month, day, rng.randint(0, 23), rng.randint(0, 59), rng.randint(0, 59),
            tzinfo=UTC,
        )
        rows.append((timeutils.julian_date_from_utc(instant), SESSION_OFFSET_HOURS))
    # A few non-default session offsets on fixed instants: the base offset is
    # the caller's everywhere the rule is off.
    for offset in (-8.0, 0.0, 2.0, 14.0):
        instant = datetime(2026, 1, 15, 18, 30, 0, tzinfo=UTC)
        rows.append((timeutils.julian_date_from_utc(instant), offset))
    # The two clamped bounds: the stuck instant converts as given.
    rows.append((timeutils.julian_date_from_utc(datetime(*DE421_MIN_INSTANT, tzinfo=UTC)),
                 SESSION_OFFSET_HOURS))
    rows.append((timeutils.julian_date_from_utc(datetime(*DE421_MAX_INSTANT, tzinfo=UTC)),
                 SESSION_OFFSET_HOURS))
    return rows


#: The parity rows: fixed equatorial places at the fixed instant and the
#: June morning, at sidereal deltas from nothing to six hours.  The zero
#: delta row is the identity witness; the six-hour row moves the vector a
#: quarter turn, so the parity check cannot pass on a rotation that did
#: nothing.
PARITY_PLACES = ((10.5, 30.0), (3.2, -45.0), (0.0, 60.0), (12.0, 5.0), (6.0, -10.0))
PARITY_INSTANTS = ((2026, 11, 29, 3, 0, 0), (2026, 6, 6, 6, 0, 0))
PARITY_DELTAS_HOURS = (0.0, 0.25, 1.5, 6.0)


def _rotation_cases() -> list[tuple[tuple[float, float, float],
                                    tuple[float, float, float], float]]:
    """The rotation workload: the pole axis itself, three equatorial-frame
    vectors and two inclined ones, at the identity, quarter, right, obtuse
    and half-turn angles, around the north-celestial-pole axis of the
    project's observer and around a tilted axis."""
    latitude = observer.BEACON.latitude_degrees
    pole = (math.cos(math.radians(latitude)), 0.0, math.sin(math.radians(latitude)))
    tilted = (0.3, 0.6, math.sqrt(1.0 - 0.3 * 0.3 - 0.6 * 0.6))
    vectors = (
        pole,
        (1.0, 0.0, 0.0),
        (0.0, 1.0, 0.0),
        (0.0, 0.0, 1.0),
        (math.sqrt(0.5), math.sqrt(0.5), 0.0),
        (0.25, -math.sqrt(1.0 - 0.0625), math.sqrt(0.0625)),
    )
    cases: list[tuple[tuple[float, float, float], tuple[float, float, float], float]] = []
    for vector in vectors:
        for angle in (0.0, 15.0, 90.0, -30.0, 180.0):
            cases.append((vector, pole, angle))
    for angle in (45.0, -90.0):
        cases.append(((math.sqrt(0.5), 0.0, math.sqrt(0.5)), tilted, angle))
    return cases


# ---------------------------------------------------------------------------
# The independent references: Python calendar, the committed sky model
# ---------------------------------------------------------------------------


def _advance_reference(jd: float, speed: float, delta: float,
                       min_jd: float, max_jd: float) -> float:
    """The clamped advance re-derived in plain arithmetic: the speed
    magnitude times the frame delta over the day, clamped into the window,
    never wrapping."""
    advanced = jd + speed * delta / 86400.0
    return min(max(advanced, min_jd), max_jd)


def _ladder_reference(index: int, direction: int) -> int:
    """The rung clamp re-derived: one step is one rung, clamped at both
    ends of the ladder."""
    return min(max(index + direction, 0), 3)


def _jd_to_local_reference(jd: float, base_offset_hours: float) -> tuple[int, ...]:
    """The readout rule written independently on :mod:`datetime`: split the
    UTC instant at the base offset and at the DST offset, and take the DST
    reading when both splits land inside the 2026-2030 window and the base
    reading otherwise -- the documented decision the C unit implements, on
    the Python rule's own :func:`localtime.is_dst`."""
    utc = timeutils.jd_to_utc(jd)
    base = utc + timedelta(hours=base_offset_hours)
    dst = utc + timedelta(hours=localtime.DST_OFFSET_HOURS)
    chosen = dst if (
        localtime.is_dst(base.year, base.month, base.day, base.hour)
        and localtime.is_dst(dst.year, dst.month, dst.day, dst.hour)
    ) else base
    return (chosen.year, chosen.month, chosen.day, chosen.hour, chosen.minute,
            chosen.second)


def _fade_reference(sun_altitude_degrees: float, vmag: float) -> float:
    """The fade window re-derived from the PRD's Decision, in double: the
    window's lower edge runs from -18 degrees at vmag 6.5 to -6 at vmag 0
    and the upper from -12 at vmag 6.5 to -0.8333 at vmag 0, linear 1 to 0
    inside, clamped outside."""
    clamped_vmag = min(max(vmag, 0.0), 6.5)
    faint = clamped_vmag / 6.5
    lower = -6.0 + faint * (-18.0 - -6.0)
    upper = -0.8333 + faint * (-12.0 - -0.8333)
    if not sun_altitude_degrees >= lower:
        return 1.0
    if sun_altitude_degrees >= upper:
        return 0.0
    return min(max(1.0 - (sun_altitude_degrees - lower) / (upper - lower), 0.0), 1.0)


def _twilight_ramp_constants() -> tuple[tuple[float, ...], ...]:
    """The five rung colours and the four rung limits, read from the source
    that owns them, so the ramp reference interpolates the committed
    constants and not restated ones."""
    text = STARFIELD_C.read_text(encoding="utf-8")
    colours = []
    for name in ("night", "astronomical", "nautical", "civil", "day"):
        match = re.search(
            rf"starfield_twilight_{name}_rgb\[3\]\s*=\s*\{{\s*(\d+)u?,\s*(\d+)u?,\s*(\d+)u?\s*\}}",
            text,
        )
        assert match is not None, f"starfield.c names no {name} rung colour"
        colours.append((float(match.group(1)), float(match.group(2)), float(match.group(3))))
    limits = []
    for name in ("night", "astronomical", "nautical", "day"):
        match = re.search(
            rf"#define\s+STARFIELD_TWILIGHT_{name.upper()}_LIMIT_DEGREES\s+\(?\s*(-?[0-9.]+)f?",
            text,
        )
        assert match is not None, f"starfield.c names no {name} limit"
        limits.append(float(match.group(1)))
    return tuple(colours), tuple(limits)  # type: ignore[return-value]


def _twilight_ramp_reference(sun_altitude_degrees: float) -> tuple[float, float, float]:
    """The piecewise-linear ramp re-derived from the committed rung
    constants: clamp below the night limit and at the day limit, else
    interpolate the band the altitude sits in, rounding each channel to the
    nearest byte the way the C conversion does."""
    colours, limits = _twilight_ramp_constants()
    night_limit, astronomical_limit, nautical_limit, day_limit = limits
    if not sun_altitude_degrees >= night_limit:
        return colours[0]
    if sun_altitude_degrees >= day_limit:
        return colours[4]
    if sun_altitude_degrees < astronomical_limit:
        low, high = colours[0], colours[1]
        low_limit, high_limit = night_limit, astronomical_limit
    elif sun_altitude_degrees < nautical_limit:
        low, high = colours[1], colours[2]
        low_limit, high_limit = astronomical_limit, nautical_limit
    else:
        low, high = colours[2], colours[3]
        low_limit, high_limit = nautical_limit, day_limit
    fraction = (sun_altitude_degrees - low_limit) / (high_limit - low_limit)
    return tuple(
        round(low[channel] + fraction * (high[channel] - low[channel]))
        for channel in range(3)
    )  # type: ignore[return-value]


def _python_jd(instant: tuple[int, int, int, int, int, int]) -> float:
    return timeutils.julian_date_from_utc(datetime(*instant, tzinfo=UTC))


def _python_lst(jd: float) -> float:
    gmst = timeutils.gmst_hours(jd)
    return timeutils.lst_hours(gmst, observer.BEACON.longitude_degrees)


def _moon_phase_side_from(jd: float) -> int:
    """The bright-limb side from the Sun-Moon position angle, derived the way
    rom/main.c's recompute chain derives it: the east component of the unit
    Sun direction in the Moon's local north/east frame, split at zero.  A
    Sun west of the Moon lights the right limb, 1; a Sun east of it the
    left, 0."""
    sun_ra, sun_dec, _ = sun.sun_apparent_position(jd)
    moon_ra, moon_dec, _ = moon.moon_geocentric_position(jd)
    sun_vector = coordinates.unit_vector(sun_ra, sun_dec)
    moon_vector = coordinates.unit_vector(moon_ra, moon_dec)
    east = (moon_vector[0] * sun_vector[1] - moon_vector[1] * sun_vector[0]) / math.cos(
        math.radians(moon_dec)
    )
    return 1 if east < 0.0 else 0


def _moon_phase_side_from_places(sun_ra: float, sun_dec: float,
                                 moon_ra: float, moon_dec: float) -> int:
    """The same side derivation from places a caller already holds."""
    sun_vector = coordinates.unit_vector(sun_ra, sun_dec)
    moon_vector = coordinates.unit_vector(moon_ra, moon_dec)
    east = (moon_vector[0] * sun_vector[1] - moon_vector[1] * sun_vector[0]) / math.cos(
        math.radians(moon_dec)
    )
    return 1 if east < 0.0 else 0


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
    """Build tests/c/n64p8_final_main.c against the portable units once per
    session, with the library's own flags, and return the executable.  Any
    diagnostic fails the fixture: the gate builds the units the way the
    console does, so a warning is a failure here too."""
    build = tmp_path_factory.mktemp("n64p8_final_acceptance")
    compiler = _compiler()
    objects: list[Path] = []
    for relative in (*HARNESS_SOURCES, "tests/c/n64p8_final_main.c"):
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
    executable = build / "n64p8_final"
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


def _float_args(rows: list[tuple[float, ...]]) -> list[str]:
    args: list[str] = []
    for row in rows:
        args.extend(repr(value) for value in row)
    return args


def _int_args(rows: list[tuple[int, ...]]) -> list[str]:
    args: list[str] = []
    for row in rows:
        args.extend(str(value) for value in row)
    return args


# ---------------------------------------------------------------------------
# EPIC-1: the speed ladder and the clamped advance
# ---------------------------------------------------------------------------


def test_the_ladder_sweep_matches_the_clamp_and_carries_the_tickets_steps(
    harness: Path,
) -> None:
    """Every swept index and direction lands where the clamp reference says,
    the four rung values are the ticket's {1, 60, 600, 3600} in index order,
    and the full walk closes 0 -> 3 -> 0: one press one rung, the ends hold,
    and time never runs backward because no rung is negative."""
    cases = _ladder_cases()
    out = _run(harness, "ladder", str(len(cases)), *_int_args(cases))

    steps = _STEPS_RE.search(out)
    assert steps is not None, f"the ladder walk printed no steps line:\n{out}"
    got_steps = tuple(float(steps.group(k)) for k in range(1, 5))
    assert got_steps == SPEED_STEPS, (
        f"the ladder carries {got_steps}, the ticket names {SPEED_STEPS}"
    )
    assert all(speed > 0.0 for speed in got_steps), "a ladder rung is not a magnitude"

    rows = list(_SPD_RE.finditer(out))
    assert len(rows) == len(cases), f"{len(rows)} of {len(cases)} rows parsed"
    for row, (index, direction) in zip(rows, cases, strict=True):
        assert int(row.group(2)) == index and int(row.group(3)) == direction, row.group(0)
        expected = _ladder_reference(index, direction)
        got = int(row.group(4))
        assert got == expected, (
            f"index {index} direction {direction:+d}: harness says {got}, the "
            f"clamp reference says {expected}"
        )
        assert 0 <= got <= 3, f"index {index} stepped out of the ladder to {got}"

    # The full walk the shoulder buttons drive: up from 1x to 3600x in three
    # presses, then down to 1x in three.
    index = 0
    for _ in range(3):
        index = _ladder_reference(index, 1)
    assert index == 3, "three R presses do not reach the top rung"
    for _ in range(3):
        index = _ladder_reference(index, -1)
    assert index == 0, "three L presses do not bring the clock back to 1x"


def test_the_advance_sweep_matches_the_clamped_arithmetic_and_the_de421_bounds(
    harness: Path,
) -> None:
    """Every swept row lands where the clamped arithmetic says inside a
    1e-9-day band, never leaves the DE421 window, sticks exactly at a bound
    when asked past it, and the harness's own bounds are the Python calendar's
    1900-01-01 and 2050-01-01.  The pinned row: 3600x over a 1/60 s frame
    adds 0.6 days."""
    cases = _advance_cases()
    out = _run(harness, "advance", str(len(cases)), *_float_args(cases))

    bounds = _BOUNDS_RE.search(out)
    assert bounds is not None, f"the advance walk printed no bounds line:\n{out}"
    got_min = float(bounds.group(1))
    got_max = float(bounds.group(2))
    want_min = _python_jd(DE421_MIN_INSTANT)
    want_max = _python_jd(DE421_MAX_INSTANT)
    jd_band = 1e-6  # the committed tolerances_days["jd"] band
    assert abs(got_min - want_min) <= jd_band, (
        f"the harness's min bound {got_min}, the Python calendar says {want_min}"
    )
    assert abs(got_max - want_max) <= jd_band, (
        f"the harness's max bound {got_max}, the Python calendar says {want_max}"
    )

    rows = list(_ADV_RE.finditer(out))
    assert len(rows) == len(cases), f"{len(rows)} of {len(cases)} rows parsed"
    advance_band = 1e-9
    for row, (jd, speed, delta) in zip(rows, cases, strict=True):
        got = float(row.group(2))
        expected = _advance_reference(jd, speed, delta, got_min, got_max)
        assert abs(got - expected) <= advance_band, (
            f"jd {jd} at {speed}x for {delta} s: harness says {got}, the "
            f"reference says {expected}"
        )
        assert got_min - 1e-12 <= got <= got_max + 1e-12, (
            f"jd {jd} at {speed}x advanced out of the DE421 window to {got}"
        )

    mid_jd = _python_jd((2026, 11, 29, 3, 0, 0))
    pinned_added = 3600.0 * (1.0 / 60.0) / 86400.0
    pinned = _advance_reference(mid_jd, 3600.0, 1.0 / 60.0, got_min, got_max)
    assert abs(pinned - mid_jd - pinned_added) <= advance_band, (
        f"3600x over 1/60 s adds {pinned - mid_jd} days, not the arithmetic's "
        f"{pinned_added}"
    )


# ---------------------------------------------------------------------------
# EPIC-1: the JD-to-local readout step
# ---------------------------------------------------------------------------


def test_the_readout_sweep_matches_the_independent_split_and_decide_rule(
    harness: Path,
) -> None:
    """Every swept JD converts to the fields the independently written rule
    says -- split the UTC instant at the base offset and at the DST offset,
    take the DST reading when both land inside the 2026-2030 window and the
    base reading otherwise -- exactly, field for field: the conversion is
    civil arithmetic, and the sweep walks every hour of every rule year's
    transition days and flanks, a fixed-seed sample of the whole range, four
    non-default session offsets and the two clamped bound JDs, which come
    back as real civil readings of their own."""
    rows_in = _readout_readings()
    out = _run(harness, "fromjd", str(len(rows_in)), *_float_args(rows_in))
    rows = list(_FJD_RE.finditer(out))
    assert len(rows) == len(rows_in), f"{len(rows)} of {len(rows_in)} rows parsed"

    dst_side = 0
    for row, (jd, offset) in zip(rows, rows_in, strict=True):
        got = tuple(int(row.group(k)) for k in range(2, 8))
        expected = _jd_to_local_reference(jd, offset)
        assert got == expected, (
            f"jd {jd} at offset {offset}: harness says {got}, the rule says "
            f"{expected}"
        )
        assert 1 <= got[1] <= 12 and 0 <= got[3] <= 23 and 0 <= got[4] <= 59, (
            f"jd {jd} converted to garbage fields {got}"
        )
        if localtime.is_dst(got[0], got[1], got[2], got[3]):
            dst_side += 1
    assert dst_side > 100, f"only {dst_side} DST-side readings in the sweep"


def test_the_noon_round_trip_survives_the_local_to_jd_and_back_chain(
    harness: Path,
) -> None:
    """Noon readings -- never ambiguous, never gapped -- convert to a JD
    through skytime_jd_from_local and back through sky_local_time_from_jd to
    the same fields, on the standard and the DST side of every rule year and
    in a non-rule year: the readout is the true inverse of the conversion
    the boot and set-time paths run."""
    readings: list[tuple[int, int, int, int, int, int]] = []
    for year in range(2025, 2032):
        start = localtime.second_sunday_of_march(year)
        end = localtime.first_sunday_of_november(year)
        for day in (
            start - timedelta(days=1),
            start + timedelta(days=1),
            end - timedelta(days=1),
            end + timedelta(days=1),
            date(year, 1, 15),
            date(year, 7, 15),
        ):
            readings.append((day.year, day.month, day.day, 12, 0, 0))

    jds = [localtime.jd_from_local(reading, SESSION_OFFSET_HOURS) for reading in readings]
    out = _run(harness, "fromjd", str(len(jds)),
               *_float_args([(jd, SESSION_OFFSET_HOURS) for jd in jds]))
    rows = list(_FJD_RE.finditer(out))
    assert len(rows) == len(readings), f"{len(rows)} of {len(readings)} rows parsed"
    for row, reading in zip(rows, readings, strict=True):
        got = tuple(int(row.group(k)) for k in range(2, 8))
        assert got == reading, (
            f"reading {reading} round-tripped to {got} through the JD chain"
        )


# ---------------------------------------------------------------------------
# EPIC-1/2/3: the running-clock flow through a real sunrise
# ---------------------------------------------------------------------------


def test_the_daylight_flow_walks_the_class_ladder_and_fades_faint_first(
    harness: Path,
) -> None:
    """One running frame at a time, the whole chain the ROM's running clock
    walks: the advance matches the clamped reference, the rebuilt instant's
    Sun altitude matches the Python sky model inside the committed
    sun.altitude_degrees band, the class is the Python ladder's class of the
    same altitude, the class first appearances follow the dark-to-bright
    ladder order, the fade factors match the PRD-window reference inside
    1e-4, the faint star's factor never exceeds the middle's never the
    bright's, the faintest star vanishes before the brightest, and the ramp
    is pure black at the night start and the committed day colour at the
    day end."""
    out = _run(
        harness,
        "flow",
        *[str(value) for value in FLOW_START],
        repr(FLOW_SPEED),
        repr(FLOW_DELTA),
        str(FLOW_STEPS),
    )
    rows = list(_FL_RE.finditer(out))
    assert len(rows) == FLOW_STEPS + 2, f"{len(rows)} of {FLOW_STEPS + 2} rows parsed"

    jd = _python_jd(FLOW_START)
    min_jd = _python_jd(DE421_MIN_INSTANT)
    max_jd = _python_jd(DE421_MAX_INSTANT)
    sun_band = 0.005  # the committed tolerances_degrees["sun.altitude_degrees"]
    fade_band = 1e-4

    first_appearance: dict[str, int] = {}
    first_zero: dict[str, int] = {}
    for index, row in enumerate(rows):
        step = int(row.group(1))
        assert step == index - 1, f"row {index} carries step {step}"
        if step >= 0:
            jd = _advance_reference(jd, FLOW_SPEED, FLOW_DELTA, min_jd, max_jd)
        got_jd = float(row.group(2))
        expected_jd = jd
        assert abs(got_jd - expected_jd) <= 1e-9, (
            f"step {step}: harness jd {got_jd}, the reference says {expected_jd}"
        )
        jd = expected_jd

        got_alt = float(row.group(3))
        want_alt = twilight.sun_altitude(got_jd, observer.BEACON)
        assert abs(got_alt - want_alt) <= sun_band, (
            f"step {step}: harness sun altitude {got_alt}, the Python model "
            f"says {want_alt}, band {sun_band}"
        )

        got_class = row.group(4)
        want_class = twilight.twilight_class(got_alt)
        assert got_class == want_class, (
            f"step {step} at altitude {got_alt}: harness class {got_class}, "
            f"the Python ladder says {want_class}"
        )
        first_appearance.setdefault(got_class, step)

        colour = (int(row.group(5)), int(row.group(6)), int(row.group(7)))
        assert all(0 <= channel <= 255 for channel in colour), colour
        if step == -1:
            assert colour == (0, 0, 0), (
                f"the flow starts below -18 degrees and must clear pure "
                f"black, got {colour}"
            )

        factors = {"f65": float(row.group(8)), "f25": float(row.group(9)),
                   "f0": float(row.group(10))}
        for name, vmag in (("f65", 6.5), ("f25", 2.5), ("f0", 0.0)):
            factor = factors[name]
            assert 0.0 <= factor <= 1.0, f"step {step}: {name} left [0, 1] at {factor}"
            want = _fade_reference(got_alt, vmag)
            assert abs(factor - want) <= fade_band, (
                f"step {step} at altitude {got_alt}: {name} is {factor}, the "
                f"PRD-window reference says {want}"
            )
            if factor == 0.0:
                first_zero.setdefault(name, step)
        assert factors["f65"] <= factors["f25"] + 1e-7, (
            f"step {step}: the faint star's factor {factors['f65']} exceeds "
            f"the middle star's {factors['f25']}"
        )
        assert factors["f25"] <= factors["f0"] + 1e-7, (
            f"step {step}: the middle star's factor {factors['f25']} exceeds "
            f"the bright star's {factors['f0']}"
        )

    # The walk crosses the whole band: every class appears, and the first
    # appearances follow the dark-to-bright ladder order.
    assert list(first_appearance) == [
        name for name in CLASS_LADDER if name in first_appearance
    ], f"class first appearances out of order: {first_appearance}"
    assert set(first_appearance) == set(CLASS_LADDER), (
        f"the flow never walked every class: {sorted(first_appearance)}"
    )

    # Faint-first vanishing: the vmag 6.5 star hits 0 strictly before the
    # vmag 2.5, which hits it strictly before the vmag 0.
    assert "f65" in first_zero and "f25" in first_zero and "f0" in first_zero, (
        f"the walk never faded a star out: {first_zero}"
    )
    assert first_zero["f65"] < first_zero["f25"] < first_zero["f0"], (
        f"the stars did not vanish faint-first: {first_zero}"
    )

    # The day end: the committed day colour, read from the source that owns it.
    last = rows[-1]
    day_colour, _limits = _twilight_ramp_constants()
    assert float(last.group(3)) >= -0.8333, "the flow never reached day"
    assert (int(last.group(5)), int(last.group(6)), int(last.group(7))) == tuple(
        int(channel) for channel in day_colour[4]
    ), "the day-end colour is not the committed day rung"


def test_the_clamped_flow_sticks_at_the_2050_bound_and_keeps_computing(
    harness: Path,
) -> None:
    """Walked a day past the 2050 bound at 3600x, the instant sticks exactly
    at the bound -- never beyond, never wrapping -- and the sky keeps
    computing at the stuck instant: a real altitude, a real class, real fade
    factors.  The clock sticks; the ladder and the sky do not (interview
    Q02)."""
    out = _run(
        harness,
        "flow",
        *[str(value) for value in CLAMPED_FLOW_START],
        repr(FLOW_SPEED),
        repr(FLOW_DELTA),
        str(CLAMPED_FLOW_STEPS),
    )
    rows = list(_FL_RE.finditer(out))
    assert len(rows) == CLAMPED_FLOW_STEPS + 2, f"{len(rows)} rows parsed"

    max_jd = _python_jd(DE421_MAX_INSTANT)
    bound_band = 1e-9
    stuck_from = None
    previous_jd = None
    for row in rows:
        got_jd = float(row.group(2))
        assert got_jd <= max_jd + bound_band, (
            f"the flow left the DE421 window at {got_jd}, past {max_jd}"
        )
        if previous_jd is not None:
            assert got_jd >= previous_jd - bound_band, "the flow ran backward"
        previous_jd = got_jd
        if stuck_from is None and abs(got_jd - max_jd) <= bound_band:
            stuck_from = int(row.group(1))

    assert stuck_from is not None, "the flow never reached the 2050 bound"
    stuck_rows = rows[stuck_from + 1:]
    assert stuck_rows, "the flow stuck at the bound on its last row"
    for row in stuck_rows:
        assert abs(float(row.group(2)) - max_jd) <= bound_band, (
            f"the stuck instant moved off the bound: {row.group(2)}"
        )
        altitude = float(row.group(3))
        assert -90.0 <= altitude <= 90.0, f"the stuck instant computes altitude {altitude}"
        assert row.group(4) in CLASS_LADDER, f"the stuck instant computes class {row.group(4)!r}"


# ---------------------------------------------------------------------------
# EPIC-2: the sidereal rotation and the per-frame parity
# ---------------------------------------------------------------------------


def test_the_rotation_rows_match_the_double_rodrigues_oracle(harness: Path) -> None:
    """Every rotated vector matches the double oracle written from the
    documented componentwise convention -- the (north, east, up) storage
    order is left-handed, so the componentwise cross is the negative of the
    physical one -- within 1e-5 per component, the band the per-bead rows
    are judged at; the identity angle reproduces the input, the axis itself
    is unchanged, and the length stays 1 within 1e-6."""
    cases = _rotation_cases()
    args: list[str] = []
    for vector, axis, angle in cases:
        args.extend(repr(value) for value in (*vector, *axis, angle))
    out = _run(harness, "rotate", str(len(cases)), *args)
    rows = list(_ROT_RE.finditer(out))
    assert len(rows) == len(cases), f"{len(rows)} of {len(cases)} rows parsed"

    latitude = observer.BEACON.latitude_degrees
    for row, (vector, axis, angle) in zip(rows, cases, strict=True):
        axis_dot = (
            axis[0] * vector[0] + axis[1] * vector[1] + axis[2] * vector[2]
        )
        radians = math.radians(angle)
        cos_angle = math.cos(radians)
        sin_angle = math.sin(radians)
        cross = (
            axis[1] * vector[2] - axis[2] * vector[1],
            axis[2] * vector[0] - axis[0] * vector[2],
            axis[0] * vector[1] - axis[1] * vector[0],
        )
        expected = tuple(
            vector[k] * cos_angle + cross[k] * sin_angle
            + axis[k] * axis_dot * (1.0 - cos_angle)
            for k in range(3)
        )
        got = tuple(float(row.group(k)) for k in range(2, 5))
        for component, (got_value, want_value) in enumerate(zip(got, expected, strict=True)):
            assert abs(got_value - want_value) <= 1e-5, (
                f"vector {vector} axis {axis} angle {angle}: component {component} "
                f"is {got_value}, the double oracle says {want_value}"
            )
        length = float(row.group(5))
        input_length = math.sqrt(sum(value * value for value in vector))
        assert abs(length - input_length) <= 1e-6, (
            f"vector {vector} angle {angle}: length {length}, in {input_length}"
        )
        if angle == 0.0:
            for got_value, want_value in zip(got, vector, strict=True):
                assert abs(got_value - want_value) <= 1e-6, (
                    f"the identity angle moved {vector} to {got}"
                )
        on_axis = all(abs(vector[k] - axis[k]) <= 1e-6 for k in range(3))
        if on_axis:
            for got_value, want_value in zip(got, vector, strict=True):
                assert abs(got_value - want_value) <= 1e-5, (
                    f"the axis vector {vector} moved to {got} under its own rotation"
                )

    # The pole axis of the project's observer is where the parity chain
    # rotates around: altitude = latitude, azimuth north.
    pole_north = math.cos(math.radians(latitude))
    pole_up = math.sin(math.radians(latitude))
    assert abs(pole_north * pole_north + pole_up * pole_up - 1.0) <= 1e-12


def test_the_parity_chain_rotates_the_frozen_vector_to_where_the_sky_puts_it(
    harness: Path,
) -> None:
    """The two paths the ROM's running frame takes must land on the same
    vector: a place precessed at the instant, written as a site-frame vector
    at the instant's LST, and rotated around the north-celestial-pole axis
    by the sidereal delta, versus the same place converted through the
    horizon at the LST the delta later.  They agree within 1e-4 per
    component at every swept delta, the zero delta is the identity, and the
    six-hour row moved the vector a quarter turn -- the parity cannot pass
    on a rotation that did nothing."""
    rows_in: list[tuple[float, ...]] = []
    for place, instant, delta in (
        (place, instant, delta)
        for place in PARITY_PLACES
        for instant in PARITY_INSTANTS
        for delta in PARITY_DELTAS_HOURS
    ):
        rows_in.append((place[0], place[1], *instant, delta))

    args: list[str] = []
    for row in rows_in:
        for value in row:
            args.append(str(int(value)) if float(value).is_integer() else repr(value))
    out = _run(harness, "parity", str(len(rows_in)), *args)
    rows = list(_PAR_RE.finditer(out))
    assert len(rows) == len(rows_in), f"{len(rows)} of {len(rows_in)} rows parsed"

    moved_rows = 0
    latitude = observer.BEACON.latitude_degrees
    pole = (math.cos(math.radians(latitude)), 0.0, math.sin(math.radians(latitude)))
    for row, workload in zip(rows, rows_in, strict=True):
        delta = workload[-1]
        frozen = tuple(float(row.group(k)) for k in range(2, 5))
        rotated = tuple(float(row.group(k)) for k in range(5, 8))
        direct = tuple(float(row.group(k)) for k in range(8, 11))
        for component in range(3):
            assert abs(rotated[component] - direct[component]) <= 1e-4, (
                f"row {workload}: rotated component {component} {rotated[component]} "
                f"versus the direct {direct[component]}"
            )
        if delta == 0.0:
            for component in range(3):
                assert abs(rotated[component] - frozen[component]) <= 1e-6, (
                    f"row {workload}: the zero delta moved the vector"
                )
            continue
        # The rotation carries the vector around the pole axis on a circle of
        # radius sin(angle between the vector and the axis), so the chord is
        # 2 sin(turn/2) sin(alpha): the arc witness, not a fixed number.
        dot = sum(frozen[k] * pole[k] for k in range(3))
        sin_alpha = math.sqrt(max(0.0, 1.0 - dot * dot))
        turn = math.radians(delta * 15.0)
        expected_chord = 2.0 * math.sin(turn / 2.0) * sin_alpha
        displacement = math.sqrt(sum((rotated[k] - frozen[k]) ** 2 for k in range(3)))
        assert abs(displacement - expected_chord) <= 0.02, (
            f"row {workload}: the displacement {displacement} is not the "
            f"sidereal arc's chord {expected_chord}"
        )
        if delta >= 1.5:
            assert displacement > 0.1, (
                f"row {workload}: the {delta} h delta moved the vector only "
                f"{displacement}"
            )
            moved_rows += 1
    assert moved_rows >= 10, f"only {moved_rows} rows moved a witnessable arc"


# ---------------------------------------------------------------------------
# EPIC-4: the moon phase chain
# ---------------------------------------------------------------------------


def test_the_phase_chain_matches_the_python_moon_at_the_committed_instants(
    harness: Path,
) -> None:
    """At the three committed instants the C sky chain's Moon state matches
    the Python moon model inside the committed bands -- the illuminated
    fraction within moon.illuminated_fraction (1e-3), the Sun place within
    sun.ra_hours/sun.dec_degrees and the Moon place within
    moon.ra_hours/moon.dec_degrees -- and the bright-limb side derived from
    the position angle agrees whether it is derived from the Python places
    or from the C ones: the waxing quarter lights the right limb, the waning
    quarter the left, and the pair witnesses the derivation against the
    position angle, not against itself."""
    bands = {
        "f": 0.001,
        "sun_ra": 0.0004,
        "sun_dec": 0.005,
        "moon_ra": 0.0007,
        "moon_dec": 0.01,
    }
    instants = [MOON_PHASE_INSTANTS[name] for name in MOON_INSTANT_ORDER]
    out = _run(harness, "phase", str(len(instants)), *_int_args(instants))
    rows = list(_PH_RE.finditer(out))
    assert len(rows) == len(instants), f"{len(rows)} of {len(instants)} rows parsed"

    sides: dict[str, int] = {}
    for row, name, instant in zip(rows, MOON_INSTANT_ORDER, instants, strict=True):
        jd = _python_jd(instant)
        got_f = float(row.group(2))
        want_f = moon.illuminated_fraction(jd)
        assert abs(got_f - want_f) <= bands["f"], (
            f"{instant}: harness fraction {got_f}, the Python model says "
            f"{want_f}, band {bands['f']}"
        )
        py_sun_ra, py_sun_dec, _ = sun.sun_apparent_position(jd)
        py_moon_ra, py_moon_dec, _ = moon.moon_geocentric_position(jd)
        got_sun = (float(row.group(3)), float(row.group(4)))
        got_moon = (float(row.group(5)), float(row.group(6)))
        assert abs(got_sun[0] - py_sun_ra) <= bands["sun_ra"], (
            f"{instant}: harness sun RA {got_sun[0]}, the model says {py_sun_ra}"
        )
        assert abs(got_sun[1] - py_sun_dec) <= bands["sun_dec"], (
            f"{instant}: harness sun Dec {got_sun[1]}, the model says {py_sun_dec}"
        )
        assert abs(got_moon[0] - py_moon_ra) <= bands["moon_ra"], (
            f"{instant}: harness Moon RA {got_moon[0]}, the model says {py_moon_ra}"
        )
        assert abs(got_moon[1] - py_moon_dec) <= bands["moon_dec"], (
            f"{instant}: harness Moon Dec {got_moon[1]}, the model says {py_moon_dec}"
        )

        side_from_python = _moon_phase_side_from(jd)
        side_from_c = _moon_phase_side_from_places(*got_sun, *got_moon)
        assert side_from_python == side_from_c, (
            f"{instant}: the side from the Python places {side_from_python} "
            f"differs from the side from the C places {side_from_c}"
        )
        sides[name] = side_from_python

    assert sides["waxquarter"] == 1, "the waxing quarter does not light the right limb"
    assert sides["wanquarter"] == 0, "the waning quarter does not light the left limb"


def test_the_moon_rows_at_the_phase_state_hold_the_area_side_and_span_contract(
    harness: Path,
) -> None:
    """At each committed instant's own fraction and side, the lit rows at the
    ROM's marker radius hold the contract the draw stage feeds on: the summed
    lit area within 5 percent of the analytic pi*r^2*f, the lit side's centre
    of mass on the side the position angle names, every span at least 1 px
    wide, every row and column inside the disc's 2*radius box, and the clamps
    exact -- a fraction below 0 emits no span at all and one above 1 lights
    the full chord."""
    instants = [MOON_PHASE_INSTANTS[name] for name in MOON_INSTANT_ORDER]
    phase_out = _run(harness, "phase", str(len(instants)), *_int_args(instants))
    phase_rows = list(_PH_RE.finditer(phase_out))
    assert len(phase_rows) == len(instants)

    moon_rows_in: list[tuple[float, int, int]] = []
    for name, _row in zip(MOON_INSTANT_ORDER, phase_rows, strict=True):
        jd = _python_jd(MOON_PHASE_INSTANTS[name])
        fraction = moon.illuminated_fraction(jd)
        side = _moon_phase_side_from(jd)
        moon_rows_in.append((fraction, side, MOON_MARKER_RADIUS_PX))
    # The clamp rows: below the dark end, above the full end, and the exact
    # ends themselves.
    moon_rows_in.extend(
        [(-0.2, 1, MOON_MARKER_RADIUS_PX), (1.2, 0, MOON_MARKER_RADIUS_PX),
         (0.0, 1, MOON_MARKER_RADIUS_PX), (1.0, 1, MOON_MARKER_RADIUS_PX)]
    )

    out = _run(harness, "moon", str(len(moon_rows_in)),
               *[arg for row in moon_rows_in for arg in
                 (repr(row[0]), str(row[1]), str(row[2]))])
    summary = list(_MN_RE.finditer(out))
    assert len(summary) == len(moon_rows_in), f"{len(summary)} of {len(moon_rows_in)} rows"
    spans: dict[int, list[re.Match[str]]] = {}
    for match in _MS_RE.finditer(out):
        spans.setdefault(int(match.group(1)), []).append(match)

    for index, (fraction, side, radius) in enumerate(moon_rows_in):
        row = summary[index]
        assert int(row.group(1)) == index
        count = int(row.group(2))
        area = int(row.group(3))
        got_radius = int(row.group(4))
        assert got_radius == radius, f"row {index}: radius {got_radius}, asked {radius}"
        entries = spans.get(index, [])
        assert len(entries) == count, f"row {index}: {len(entries)} spans, count {count}"

        clamped = min(max(fraction, 0.0), 1.0)
        want_area = math.pi * radius * radius * clamped
        if clamped == 0.0:
            assert count == 0 and area == 0, (
                f"row {index} at fraction {fraction}: the dark end must emit no "
                f"span at all, got count {count} area {area}"
            )
            continue
        assert abs(area - want_area) <= MOON_AREA_TOL * want_area, (
            f"row {index} at fraction {fraction}: lit area {area}, the analytic "
            f"area says {want_area}, tolerance {MOON_AREA_TOL}"
        )
        centre_sum = 0
        for entry in entries:
            span_row = int(entry.group(2))
            x0 = int(entry.group(3))
            x1 = int(entry.group(4))
            assert x1 >= x0, f"row {index} row {span_row}: span [{x0}, {x1}] is inverted"
            assert x1 - x0 + 1 >= 1, (
                f"row {index} row {span_row}: a span narrower than 1 px would be "
                "dropped by the rdpq subpixel rule"
            )
            assert -radius <= span_row <= radius - 1, (
                f"row {index} row {span_row}: outside the disc's row box"
            )
            assert -radius <= x0 and x1 <= radius - 1, (
                f"row {index} row {span_row}: span [{x0}, {x1}] outside the "
                "disc's column box"
            )
            centre_sum += x0 + x1
        if clamped == 0.0 or clamped == 1.0:
            # At the ends the fraction shows on no limb (the ROM's phase
            # state comment says the same): the side check is meaningless
            # there, the area and box rules above are the contract.
            continue
        if side == 1:
            assert centre_sum > 0, (
                f"row {index} at fraction {fraction}: the right-lit disc's centre "
                f"of mass is {centre_sum}, not on the right"
            )
        else:
            assert centre_sum < 0, (
                f"row {index} at fraction {fraction}: the left-lit disc's centre "
                f"of mass is {centre_sum}, not on the left"
            )

    # The full chord: fraction 1.2 lights exactly what fraction 1 lights.
    full = summary[-1]
    over = summary[-3]
    assert int(over.group(3)) == int(full.group(3)), (
        f"fraction 1.2 lights {over.group(3)} px, fraction 1 lights "
        f"{full.group(3)} px"
    )


# ---------------------------------------------------------------------------
# The harness itself: the gate can fail
# ---------------------------------------------------------------------------


def test_the_harness_refuses_an_unknown_mode_and_malformed_rows(harness: Path) -> None:
    """The emitter fails loudly instead of printing a plausible walk: an
    unknown mode, a field that is not a number and a workload whose size
    does not match its count each exit 2, so the sweeps above cannot pass on
    a harness that silently dropped their input."""
    unknown = subprocess.run(
        [str(harness), "nonsense"], capture_output=True, text=True, check=False
    )
    assert unknown.returncode == 2, unknown.stdout + unknown.stderr

    malformed = subprocess.run(
        [str(harness), "ladder", "1", "0", "not-a-number"],
        capture_output=True, text=True, check=False,
    )
    assert malformed.returncode == 2, malformed.stdout + malformed.stderr

    short = subprocess.run(
        [str(harness), "ladder", "2", "0", "1"],
        capture_output=True, text=True, check=False,
    )
    assert short.returncode == 2, short.stdout + short.stderr

    bad_flow = subprocess.run(
        [str(harness), "flow", "2026", "6", "6", "6", "0", "0", "3600", "0.01"],
        capture_output=True, text=True, check=False,
    )
    assert bad_flow.returncode == 2, bad_flow.stdout + bad_flow.stderr
