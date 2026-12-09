"""Checks for the C time layer in src/sky/time.c.

The layer is the library's once-per-frame setup, so what has to hold is the
committed vector contract and the scale policy, not anything new:

* src/sky/time.c compiles warning-free with the library's own flags
  (`-std=c99 -Wall -Wextra -Werror -O2`) and against nothing but <math.h> and
  src/sky/sky.h;
* tests/c/time_main.c compares the JD, GMST and LST of all 20 committed
  instants against the committed values in tests/vectors/sky_vectors.h, inside
  the bands that same header commits (1e-6 days, 1e-5 hours), and compares
  Beacon's LST offset so the east-positive longitude sign is pinned;
* every constant the C file transcribes is the double the Python module writes;
* the full-precision GMST row tests/c/time_main.c prints for every committed
  instant carries the corrected precession series: asserted against
  skymodel.timeutils.gmst_hours to 1e-12 hours, with the two window endpoints
  shown to sit further from the pre-fix (cubic and quartic subtracted) chain
  than the sign-fix gap floor, so the tight band cannot pass by accident;
* every double declaration in it carries an inline comment naming why it stays
  double (docs/ACCURACY.md "The float32 / double porting contract");
* the N64P-8 speed ladder and clamped JD advance hold: the whole-library
  harness's speed rows are re-checked here against expectations derived from
  plain arithmetic -- the {1, 60, 600, 3600} rungs, the one-press index step
  clamped at 0 and 3, the per-frame day delta at a 1e-9 day tolerance, the
  clamp at the DE421 1900-2050 bounds, and the repeated 3600x advance from
  near 2050 sticking at the max bound -- and the folded advance mode's bulk
  sweep is judged against the same clamped arithmetic over every rung at and
  past both bounds.

Run with `python3 -m pytest -q tests/test_sky_time.py` or as part of `make test`.
Only the host compiler is used: `make test` stays host-only, and `make cross` is
where the MIPS toolchain is proven.
"""

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"

if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

TIME_C = ROOT / "src" / "sky" / "time.c"
TEST_MAIN_C = ROOT / "tests" / "c" / "time_main.c"
VECTORS_HEADER = ROOT / "tests" / "vectors" / "sky_vectors.h"
INSTANTS_JSON = ROOT / "tests" / "vectors" / "instants.json"
MODEL_OUTPUTS_JSON = ROOT / "tests" / "vectors" / "model_outputs.json"
SKY_H = ROOT / "src" / "sky" / "sky.h"
HARNESS_MAIN_C = ROOT / "tests" / "c" / "main.c"

HOST_CFLAGS = ("-std=c99", "-Wall", "-Wextra", "-Werror", "-O2")

# The N64P-8 speed ladder: the four rungs, the one-frame advance tolerance the
# bead states in days, and the DE421 1900-2050 bounds skytime_advance_jd
# clamps to (JD 2415020.5 through 2469807.5, as sky.h's RANGE calendar names
# them).  The expectations below are plain arithmetic on these, never values
# read back from the C program.
SPEED_LADDER_VALUES = (1.0, 60.0, 600.0, 3600.0)
SPEED_TOLERANCE_DAYS = 1e-9
SPEED_FRAME_SECONDS = 1.0 / 60.0
DE421_MIN_JD = 2415020.5
DE421_MAX_JD = 2469807.5

# Every src/sky/ unit, in the order the Makefile's whole-library harness links
# them: tests/c/main.c is built against exactly this set.
SKY_SOURCES = (
    ROOT / "src" / "sky" / "time.c",
    ROOT / "src" / "sky" / "localtime.c",
    ROOT / "src" / "sky" / "coords.c",
    ROOT / "src" / "sky" / "observer.c",
    ROOT / "src" / "sky" / "sun.c",
    ROOT / "src" / "sky" / "moon.c",
    ROOT / "src" / "sky" / "planets.c",
    ROOT / "src" / "sky" / "twilight.c",
)

# The constants src/sky/time.c transcribes, as (C macro, skymodel.timeutils name).
TRANSCRIBED_CONSTANTS: tuple[tuple[str, str], ...] = (
    ("SKYTIME_J2000_JD", "J2000_JD"),
    ("SKYTIME_JULIAN_CENTURY_DAYS", "JULIAN_CENTURY_DAYS"),
    ("SKYTIME_JD_AT_MARCH_ORIGIN", "JD_AT_MARCH_ORIGIN"),
    ("SKYTIME_SECONDS_PER_DAY", "SECONDS_PER_DAY"),
    ("SKYTIME_SECONDS_PER_HOUR", "SECONDS_PER_HOUR"),
    ("SKYTIME_HOURS_PER_DAY", "HOURS_PER_DAY"),
    ("SKYTIME_SIDEREAL_RATE", "SIDEREAL_RATE"),
    ("SKYTIME_DUT1_SECONDS", "DUT1_SECONDS"),
    ("SKYTIME_ERA_TURNS_AT_J2000", "_ERA_TURNS_AT_J2000"),
    ("SKYTIME_ERA_TURNS_PER_DAY", "_ERA_TURNS_PER_DAY"),
    ("SKYTIME_PRECESSION_ARCSEC_CONST", "_PRECESSION_ARCSEC_CONST"),
    ("SKYTIME_PRECESSION_ARCSEC_LINEAR", "_PRECESSION_ARCSEC_LINEAR"),
    ("SKYTIME_PRECESSION_ARCSEC_QUAD", "_PRECESSION_ARCSEC_QUAD"),
    ("SKYTIME_PRECESSION_ARCSEC_CUBIC", "_PRECESSION_ARCSEC_CUBIC"),
    ("SKYTIME_PRECESSION_ARCSEC_QUARTIC", "_PRECESSION_ARCSEC_QUARTIC"),
    ("SKYTIME_PRECESSION_ARCSEC_QUINTIC", "_PRECESSION_ARCSEC_QUINTIC"),
    ("SKYTIME_ARCSEC_PER_HOUR", "_ARCSEC_PER_HOUR"),
)

# The three reasons docs/ACCURACY.md allows a double for; each inline comment on
# a double declaration has to name one of them.
DOUBLE_REASONS = re.compile(r"JD spacing|1e-12|turns|wrap")

# A line that declares a double, whether a variable or a function returning one.
DOUBLE_DECLARATION = re.compile(r"^\s*(?:static\s+)?double\s")


def _compiler() -> str:
    compiler = shutil.which("gcc") or shutil.which("cc")
    assert compiler is not None, (
        "no host C compiler on PATH: install gcc or run the C gate with "
        "make test-c CC=/path/to/cc"
    )
    return compiler


def _compile(build: Path, source: Path, output: Path) -> None:
    """Compile one C file with the library's own flags and fail on any diagnostic."""
    completed = subprocess.run(
        [_compiler(), *HOST_CFLAGS, "-I", str(ROOT), "-c", str(source), "-o", str(output)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 0, (
        f"{source.relative_to(ROOT)} does not compile:\n{completed.stdout}{completed.stderr}"
    )
    assert not completed.stderr.strip(), (
        f"{source.relative_to(ROOT)} compiles with diagnostics:\n{completed.stderr}"
    )


def _tolerances() -> dict[str, float]:
    """The committed bands, keyed by field, from tests/vectors/model_outputs.json."""
    document = json.loads(MODEL_OUTPUTS_JSON.read_text(encoding="utf-8"))
    bands = {"jd": document["tolerances_days"]["jd"]}
    bands.update(document["tolerances_hours"])
    return bands


@pytest.fixture(scope="session")
def time_vectors(tmp_path_factory: pytest.TempPathFactory) -> str:
    """Build and run tests/c/time_main.c against src/sky/time.c once per session.

    Returns the program's stdout; the assertion carries both streams, so a
    vector miss prints the instant, field, committed value, computed value and
    band instead of only a nonzero exit code.
    """
    build = tmp_path_factory.mktemp("sky_time")
    time_object = build / "time.o"
    main_object = build / "time_main.o"
    executable = build / "time_main"
    _compile(build, TIME_C, time_object)
    _compile(build, TEST_MAIN_C, main_object)

    link = subprocess.run(
        [_compiler(), *HOST_CFLAGS, "-o", str(executable), str(time_object), str(main_object),
         "-lm"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert link.returncode == 0, f"linking the time test failed:\n{link.stdout}{link.stderr}"
    run = subprocess.run(
        [str(executable)], capture_output=True, text=True, check=False, cwd=ROOT
    )
    assert run.returncode == 0, f"the time vectors failed:\n{run.stdout}\n{run.stderr}"
    return run.stdout


def _worst(stdout: str, label: str) -> float:
    """The worst delta the C program reported for one comparison family."""
    match = re.search(rf"^worst {re.escape(label)} delta ([0-9.eE+-]+)", stdout, re.MULTILINE)
    assert match is not None, f"the time test reported no {label} delta:\n{stdout}"
    return float(match.group(1))


def test_time_c_compiles_warning_free_with_the_library_flags(tmp_path: Path) -> None:
    """The acceptance gate: src/sky/time.c alone, -std=c99 -Wall -Wextra -Werror -O2."""
    assert TIME_C.is_file(), "src/sky/time.c does not exist"
    _compile(tmp_path, TIME_C, tmp_path / "time.o")


def test_time_c_reaches_only_math_and_the_public_header() -> None:
    """No libc time functions and no platform header: the calendar is arithmetic."""
    text = TIME_C.read_text(encoding="utf-8")
    includes = [line for line in text.splitlines() if line.startswith("#include")]
    allowed = sorted(['#include <math.h>', '#include "sky.h"'])
    assert sorted(includes) == allowed, includes
    for forbidden in ("time.h", "gmtime", "mktime", "time(", "localtime", "dragon.h"):
        assert forbidden not in text, f"src/sky/time.c uses {forbidden}"


def test_epoch_jd_from_the_calendar_components_is_exact(time_vectors: str) -> None:
    """skytime_jd_from_utc(2000, 1, 1, 12, 0, 0) is the same double as 2451545.0."""
    assert "epoch jd exact 2451545.000000" in time_vectors


def test_committed_jd_matches_every_calendar_component(time_vectors: str) -> None:
    """The 20 committed (year, month, day, hour, minute, second) tuples give the
    committed Julian dates within the committed 1e-6 day band."""
    worst = _worst(time_vectors, "jd")
    assert worst <= _tolerances()["jd"], f"worst jd delta {worst:g} days"


def test_committed_gmst_matches_every_instant(time_vectors: str) -> None:
    """GMST of all 20 instants inside the committed 1e-5 hour band."""
    worst = _worst(time_vectors, "gmst")
    assert worst <= _tolerances()["gmst_hours"], f"worst gmst delta {worst:g} hours"


def test_committed_lst_matches_every_instant(time_vectors: str) -> None:
    """LST of all 20 instants inside the committed 1e-5 hour band."""
    worst = _worst(time_vectors, "lst")
    assert worst <= _tolerances()["lst_hours"], f"worst lst delta {worst:g} hours"


def test_lst_offset_is_beacons_east_positive_longitude(time_vectors: str) -> None:
    """The LST sign convention: GMST plus east-positive longitude, so Beacon's
    committed lst_offset_hours of -4.931420 h is what every instant must show,
    and the C program separately proves that the east-negative sign misses."""
    observer = json.loads(INSTANTS_JSON.read_text(encoding="utf-8"))["observer"]
    assert observer["lst_offset_hours"] == -4.931420, observer
    assert abs(observer["lst_offset_hours"]) == pytest.approx(
        abs(observer["longitude_degrees"]) / 15.0, abs=1e-6
    )
    worst = _worst(time_vectors, "lst offset")
    assert worst <= _tolerances()["lst_hours"], f"worst lst offset delta {worst:g} hours"


def test_frame_centuries_and_store_deltas_stay_inside_their_bands(time_vectors: str) -> None:
    """sky_time_build's jd and t_centuries, and the float32 store of LST."""
    assert _worst(time_vectors, "t_centuries") <= _tolerances()["jd"] / 36525.0
    assert _worst(time_vectors, "frame lst vs lst_hours") <= _tolerances()["lst_hours"]


# The GMST precession-sign row: tests/c/time_main.c prints the full-precision
# GMST of every committed instant, and the row below judges it against
# skymodel.timeutils.gmst_hours.  The precession-sign fix (the cubic and
# quartic terms added, not subtracted) moves the window endpoints by about
# 7e-11 hours of sidereal time -- three orders below the committed 1e-5 hour
# band the C vectors are judged in, so only a 1e-12 hour row can see it.
GMST_SIGN_TOLERANCE_HOURS = 1e-12
SIGN_FIX_GAP_FLOOR_HOURS = 5e-11

GMST_FULL_ROW = re.compile(
    r"^gmst full (?P<instant>\S+) jd (?P<jd>[0-9.eE+-]+) gmst (?P<gmst>[0-9.eE+-]+)$",
    re.MULTILINE,
)


def _pre_fix_gmst_hours(jd: float) -> float:
    """The GMST chain as the pre-fix port ran it: the cubic and quartic
    precession terms subtracted instead of added.  Both sides are host doubles
    fed the same Julian date and the same Horner-nested series -- the constants
    this rebuilds from are the ones test_time_c_constants_are_the_timeutils_doubles
    holds equal to src/sky/time.c's -- so the two chains differ in nothing but
    those two signs."""
    from skymodel import timeutils

    jd_ut1 = jd + timeutils.dut1_seconds() / timeutils.SECONDS_PER_DAY
    days = jd_ut1 - timeutils.J2000_JD
    era_hours = (
        timeutils._ERA_TURNS_AT_J2000 + timeutils._ERA_TURNS_PER_DAY * days
    ) % 1.0 * timeutils.HOURS_PER_DAY
    t = days / timeutils.JULIAN_CENTURY_DAYS
    total = timeutils._PRECESSION_ARCSEC_QUINTIC * t - timeutils._PRECESSION_ARCSEC_QUARTIC
    total = total * t - timeutils._PRECESSION_ARCSEC_CUBIC
    total = total * t + timeutils._PRECESSION_ARCSEC_QUAD
    total = total * t + timeutils._PRECESSION_ARCSEC_LINEAR
    total = total * t + timeutils._PRECESSION_ARCSEC_CONST
    return timeutils.normalize_hours(era_hours + total / timeutils._ARCSEC_PER_HOUR)


def test_gmst_full_rows_carry_the_fixed_precession_series(time_vectors: str) -> None:
    """Every committed instant's full-precision GMST is the corrected series.

    The tolerance has to be tighter than the gap it is looking for, or the check
    would pass either way: 1e-12 hours is 3.6 ns of sidereal time, while the
    pre-fix signs leave at least SIGN_FIX_GAP_FLOOR_HOURS (5e-11 hours, 180 ns)
    at the window endpoints.  The endpoint rows below pin that the measured GMST
    really is that far from the pre-fix chain, so neither side of the comparison
    can pass by accident.
    """
    from skymodel import timeutils

    instants = json.loads(INSTANTS_JSON.read_text(encoding="utf-8"))["instants"]
    assert instants[0].startswith("1950-01-01"), instants
    assert instants[-1].startswith("2049-12-31"), instants
    rows = GMST_FULL_ROW.findall(time_vectors)
    assert [instant for instant, _jd, _gmst in rows] == instants, (
        "the time test printed no full-precision GMST row per committed instant"
    )
    assert GMST_SIGN_TOLERANCE_HOURS * 10 < SIGN_FIX_GAP_FLOOR_HOURS
    endpoints = {instants[0], instants[-1]}
    for instant, jd_text, gmst_text in rows:
        jd = float(jd_text)
        gmst = float(gmst_text)
        reference = timeutils.gmst_hours(jd)
        # Tolerance: 1e-12 hours (3.6 ns of sidereal time).  Both sides are host
        # doubles fed the same Julian date and the same published series, so a
        # real transcription slip -- a sign, a coefficient, a nesting step -- is
        # orders of magnitude larger.
        assert abs(gmst - reference) < GMST_SIGN_TOLERANCE_HOURS, (instant, gmst, reference)
        if instant in endpoints:
            wrong = _pre_fix_gmst_hours(jd)
            # Sensitivity: the pre-fix chain is at least the gap floor away, so
            # the 1e-12 band above is demonstrably the tighter of the two.
            assert abs(gmst - wrong) > SIGN_FIX_GAP_FLOOR_HOURS, (instant, gmst, wrong)


def test_time_c_constants_are_the_timeutils_doubles() -> None:
    """Every transcribed macro parses to the same double the Python module holds.

    Exact comparison: the C literal and the Python literal are the same text, so
    the doubles are the same, and no rounding or recomputation is allowed here.
    """
    from skymodel import timeutils

    text = TIME_C.read_text(encoding="utf-8")
    defined = dict(re.findall(r"^#define\s+(\w+)\s+([-0-9.eE+]+)\s*$", text, re.MULTILINE))
    accounted = dict(TRANSCRIBED_CONSTANTS)
    for macro, python_name in TRANSCRIBED_CONSTANTS:
        assert macro in defined, f"src/sky/time.c does not define {macro}"
        expected = getattr(timeutils, python_name)
        assert float(defined[macro]) == expected, (
            f"{macro} is {defined[macro]}, timeutils.{python_name} is {expected!r}"
        )
    extra = sorted(set(defined) - set(accounted))
    assert not extra, f"src/sky/time.c defines unaccounted constants: {extra}"


def test_vector_header_declares_the_time_arrays_the_test_reads() -> None:
    """The C test compares against committed arrays, not literals it restates."""
    header = VECTORS_HEADER.read_text(encoding="utf-8")
    for array in ("SKY_INSTANTS[20]", "SKY_GMST_HOURS[20]", "SKY_LST_HOURS[20]"):
        assert array in header, array
    assert "SKY_OBSERVER_LST_OFFSET_HOURS" in header
    for field in ("gmst_hours", "lst_hours", "jd"):
        assert re.search(rf'\{{"{field}", [0-9.e-]+\}}', header), field


def test_every_double_declaration_names_its_reason() -> None:
    """The porting contract, line by line: each double says why it is a double."""
    declarations = 0
    for line in TIME_C.read_text(encoding="utf-8").splitlines():
        code, comment = _split_comment(line)
        if not DOUBLE_DECLARATION.match(code):
            continue
        declarations += 1
        assert comment, f"no inline reason on: {line}"
        assert DOUBLE_REASONS.search(comment), f"the comment names no allowed reason: {line}"
    assert declarations >= 12, f"only {declarations} double declarations found"


def _split_comment(line: str) -> tuple[str, str]:
    """A source line as (code with comments removed, the comments it carried)."""
    code: list[str] = []
    comments: list[str] = []
    rest = line
    while rest:
        start = rest.find("/*")
        if start < 0:
            code.append(rest)
            break
        code.append(rest[:start])
        end = rest.find("*/", start + 2)
        if end < 0:
            comments.append(rest[start:])
            break
        comments.append(rest[start:end])
        rest = rest[end + 2 :]
    return "".join(code), " ".join(comments)


@pytest.fixture(scope="session")
def speed_harness(tmp_path_factory: pytest.TempPathFactory) -> str:
    """Build and run the whole-library harness once per session.

    tests/c/main.c linked against every src/sky/ unit, exactly how `make test-c`
    builds it, because the N64P-8 speed rows live in that harness; the returned
    stdout carries those rows for the tests below to parse.
    """
    build = tmp_path_factory.mktemp("sky_speed")
    objects = []
    for source in (*SKY_SOURCES, HARNESS_MAIN_C):
        obj = build / f"{source.stem}.o"
        _compile(build, source, obj)
        objects.append(obj)
    executable = build / "sky_harness"
    link = subprocess.run(
        [_compiler(), *HOST_CFLAGS, "-o", str(executable),
         *(str(obj) for obj in objects), "-lm"],
        capture_output=True, text=True, check=False,
    )
    assert link.returncode == 0, (
        f"linking the whole-library harness failed:\n{link.stdout}{link.stderr}"
    )
    # The harness writes its worst-error report to build/worst_errors.txt under
    # its working directory; run it from a temp directory with a build/ inside
    # so a pytest-only run never rewrites the repository-root artifact that
    # `make test-c` records.
    run_dir = build / "run"
    (run_dir / "build").mkdir(parents=True)
    run = subprocess.run(
        [str(executable)], capture_output=True, text=True, check=False, cwd=run_dir
    )
    assert run.returncode == 0, (
        f"the whole-library harness failed:\n{run.stdout}\n{run.stderr}"
    )
    return run.stdout


def _speed_rows(stdout: str, pattern: str) -> list[tuple[str, ...]]:
    """The capture groups of every `speed ...` row matching `pattern`."""
    return re.findall(rf"^speed {pattern}$", stdout, re.MULTILINE)


def test_sky_h_declares_the_ladder_and_the_advance_with_their_ranges() -> None:
    """The three N64P-8 entry points are public surface, and their doc comments
    name the DE421 1900-2050 RANGE and the forward-only rule."""
    text = SKY_H.read_text(encoding="utf-8")
    for name in ("skytime_speed_steps", "skytime_speed_index_step", "skytime_advance_jd"):
        assert re.search(rf"\b{name}\b", text), f"src/sky/sky.h does not declare {name}"
    flat = " ".join(text.replace(" * ", " ").split())
    assert "DE421" in flat and "1900" in flat and "2050" in flat
    assert "magnitude" in flat and "never runs backward" in flat


def test_speed_ladder_rows_hold_the_four_rungs(speed_harness: str) -> None:
    """The ladder is {1, 60, 600, 3600}, in index order, and nothing else."""
    assert "speed ladder count 4" in speed_harness
    rows = _speed_rows(speed_harness, r"ladder rung (\d+) ([0-9.eE+-]+)")
    assert len(rows) == len(SPEED_LADDER_VALUES)
    for index, (rung, value) in enumerate(rows):
        assert int(rung) == index
        assert float(value) == SPEED_LADDER_VALUES[index]


def test_speed_index_stepping_clamps_at_both_ends(speed_harness: str) -> None:
    """Up from 3600x stays 3600x, down from 1x stays 1x, direction 0 is a no-op,
    and the swept inputs never leave 0..3."""
    steps = {
        (int(first), int(direction)): int(to)
        for first, direction, to in _speed_rows(
            speed_harness, r"step from (-?\d+) dir (-?\d+) to (-?\d+)"
        )
    }
    assert steps[(0, 1)] == 1
    assert steps[(2, 1)] == 3
    assert steps[(3, 1)] == 3
    assert steps[(3, -1)] == 2
    assert steps[(1, -1)] == 0
    assert steps[(0, -1)] == 0
    assert steps[(0, 0)] == 0
    assert "speed step sweep violations 0" in speed_harness


def test_speed_advance_over_one_frame_matches_plain_arithmetic(speed_harness: str) -> None:
    """Each rung over a 1/60 s frame adds speed * (1/60) / 86400 days, within
    1e-9 days, and only ever forward."""
    rows = _speed_rows(speed_harness, r"advance rung (\d+) delta ([0-9.eE+-]+)")
    assert len(rows) == len(SPEED_LADDER_VALUES)
    for rung, delta in rows:
        expected = SPEED_LADDER_VALUES[int(rung)] * SPEED_FRAME_SECONDS / 86400.0
        assert float(delta) == pytest.approx(expected, abs=SPEED_TOLERANCE_DAYS)
        assert float(delta) > 0.0


def test_speed_advance_clamps_at_the_de421_bounds(speed_harness: str) -> None:
    """An advance that would pass a bound returns the bound exactly, and no
    swept call ever returns outside [DE421_MIN_JD, DE421_MAX_JD]."""
    clamps = {
        key: (float(returned), float(bound))
        for key, returned, bound in _speed_rows(
            speed_harness,
            r"clamp (at max|past max|past min) returned ([0-9.eE+-]+) bound ([0-9.eE+-]+)",
        )
    }
    assert clamps["at max"] == (DE421_MAX_JD, DE421_MAX_JD)
    assert clamps["past max"] == (DE421_MAX_JD, DE421_MAX_JD)
    assert clamps["past min"] == (DE421_MIN_JD, DE421_MIN_JD)
    sweeps = _speed_rows(speed_harness, r"range sweep rung (\d+) violations (\d+)")
    assert len(sweeps) == len(SPEED_LADDER_VALUES)
    for rung, violations in sweeps:
        assert violations == "0", f"rung {rung} left the DE421 window"


def test_repeated_3600x_advance_from_near_2050_stays_clamped_at_the_max(
    speed_harness: str,
) -> None:
    """The running clock's own shape near the upper bound: the repeated 3600x
    advances a frame at the top rung makes -- one minute of simulated time per
    1/60 s frame, 3600 x (1/60) / 86400 days -- from a few days below the 2050
    bound never leave the DE421 window and stick at the max bound exactly, the
    stuck instant the ROM keeps displaying (docs/specs/N64P-8-prd.yaml's
    reliability constraint: the clock sticks, the ladder stays selectable, no
    out-of-range ephemeris call)."""
    rows = _speed_rows(
        speed_harness,
        r"3600x from near 2050 violations (\d+) stuck ([0-9.eE+-]+) bound ([0-9.eE+-]+)",
    )
    assert len(rows) == 1, "the harness ran the near-2050 clamp row zero or many times"
    violations, stuck, bound = rows[0]
    assert violations == "0", "the repeated 3600x advance left the DE421 window"
    assert float(stuck) == DE421_MAX_JD, "the stuck instant is not the max bound"
    assert float(bound) == DE421_MAX_JD


# ---------------------------------------------------------------------------
# The folded N64P-8 DE421-bounded advance: the clamped JD advance's bulk sweep,
# judged against the rows the `make test-c` harness's folded advance mode prints.
# ---------------------------------------------------------------------------

_BOUNDS_ROW = re.compile(
    r"^bounds min=([0-9.eE+-]+) max=([0-9.eE+-]+)$", re.MULTILINE
)
_ADV_ROW = re.compile(r"^adv i=(\d+) out=([0-9.eE+-]+)$", re.MULTILINE)


@pytest.fixture(scope="session")
def sky_modes_harness(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Build tests/c/main.c against every src/sky/ unit exactly how `make test-c`
    builds it and return the executable, for the folded N64P-8 emitter modes.  A
    pytest-only run never depends on a prior `make test-c`, and a mode run writes
    no report, so nothing here touches the repository-root build/ artifact."""
    build = tmp_path_factory.mktemp("sky_time_modes")
    objects = []
    for source in (*SKY_SOURCES, HARNESS_MAIN_C):
        obj = build / f"{source.stem}.o"
        _compile(build, source, obj)
        objects.append(obj)
    executable = build / "sky_harness"
    link = subprocess.run(
        [_compiler(), *HOST_CFLAGS, "-o", str(executable),
         *(str(obj) for obj in objects), "-lm"],
        capture_output=True, text=True, check=False,
    )
    assert link.returncode == 0, (
        f"linking the whole-library harness failed:\n{link.stdout}{link.stderr}"
    )
    return executable


def _run_sky_mode(executable: Path, *args: str) -> str:
    """Run one folded emitter mode and return its stdout, asserting the run
    passed: the mode prints its rows, then the checks tally and `result PASS`."""
    run = subprocess.run(
        [str(executable), *args], capture_output=True, text=True, check=False,
        cwd=executable.parent,
    )
    assert run.returncode == 0, f"the mode failed:\n{run.stdout}\n{run.stderr}"
    assert not run.stderr, run.stderr
    assert run.stdout.rstrip().endswith("result PASS"), run.stdout
    return run.stdout


def _advance_cases() -> list[tuple[float, float, float]]:
    """Every rung over a 1/60 s frame from mid-range, from at and past both
    bounds, and from the bounds inward: the clamp arithmetic and the
    no-out-of-range rule on every side."""
    from datetime import UTC, datetime

    from skymodel import timeutils

    mid_jd = timeutils.julian_date_from_utc(datetime(2026, 11, 29, 3, 0, 0, tzinfo=UTC))
    cases: list[tuple[float, float, float]] = []
    for speed in SPEED_LADDER_VALUES:
        cases.append((mid_jd, speed, SPEED_FRAME_SECONDS))
        cases.append((DE421_MIN_JD - 1.0, speed, SPEED_FRAME_SECONDS))
        cases.append((DE421_MIN_JD, speed, SPEED_FRAME_SECONDS))
        cases.append((DE421_MAX_JD, speed, SPEED_FRAME_SECONDS))
        cases.append((DE421_MAX_JD + 1.0, speed, SPEED_FRAME_SECONDS))
    return cases


def _advance_reference(jd: float, speed: float, delta: float,
                       min_jd: float, max_jd: float) -> float:
    """The clamped advance re-derived in plain arithmetic: the speed
    magnitude times the frame delta over the day, clamped into the window,
    never wrapping."""
    return min(max(jd + speed * delta / 86400.0, min_jd), max_jd)


def test_the_folded_advance_sweep_matches_the_clamped_arithmetic_and_the_de421_bounds(
    sky_modes_harness: Path,
) -> None:
    """Every swept row lands where the clamped arithmetic says inside a
    1e-9-day band, never leaves the DE421 window, sticks exactly at a bound
    when asked past it, and the harness's own bounds are the committed
    1900-2050 window.  The pinned row: 3600x over a 1/60 s frame adds 0.6
    days.  The rows are the folded advance mode's, read from the `make test-c`
    harness."""
    cases = _advance_cases()
    out = _run_sky_mode(sky_modes_harness, "advance", str(len(cases)),
                        *(repr(value) for case in cases for value in case))

    bounds = _BOUNDS_ROW.search(out)
    assert bounds is not None, f"the advance walk printed no bounds line:\n{out}"
    got_min = float(bounds.group(1))
    got_max = float(bounds.group(2))
    jd_band = _tolerances()["jd"]
    assert abs(got_min - DE421_MIN_JD) <= jd_band, (
        f"the harness's min bound {got_min}, the committed window says {DE421_MIN_JD}"
    )
    assert abs(got_max - DE421_MAX_JD) <= jd_band, (
        f"the harness's max bound {got_max}, the committed window says {DE421_MAX_JD}"
    )

    rows = list(_ADV_ROW.finditer(out))
    assert len(rows) == len(cases), f"{len(rows)} of {len(cases)} rows parsed"
    advance_band = SPEED_TOLERANCE_DAYS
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

    mid_jd = cases[0][0]
    pinned_added = 3600.0 * SPEED_FRAME_SECONDS / 86400.0
    pinned = _advance_reference(mid_jd, 3600.0, SPEED_FRAME_SECONDS, got_min, got_max)
    assert abs(pinned - mid_jd - pinned_added) <= advance_band, (
        f"3600x over 1/60 s adds {pinned - mid_jd} days, not the arithmetic's "
        f"{pinned_added}"
    )
