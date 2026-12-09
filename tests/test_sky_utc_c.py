"""Checks for the C local-to-UTC conversion in src/sky/localtime.c.

The unit converts a local wall-clock reading at the observing site into the
UTC Julian date the sky model works on, with the US Eastern offsets and the
2026-2030 DST rule.  What has to hold is the committed vector contract and
the shape of the port:

* src/sky/localtime.c compiles warning-free with the library's own flags
  (`-std=c99 -Wall -Wextra -Werror -O2`) against nothing but <math.h> and
  src/sky/sky.h -- no libc time function, no zone database, no allocation;
* tests/c/utc_main.c compares sky_us_eastern_offset_hours against the
  committed offset_hours of all 45 readings exactly (the offsets and the DST
  flag are categorical: SKY_CATEGORICAL_FIELDS), with zero mismatches on both
  counts, and skytime_jd_from_local against the committed jd of every reading
  within the band the header commits next to the family;
* the harness reads its rows, its base offset and its band out of the generated
  header by field name: a loosened band is reported as the loosened number, a
  tightened band or a tampered row makes it exit nonzero, and a header without
  the family does not build at all -- the gate cannot pass vacuously;
* the Python reference answers the same: skymodel.localtime's offset is -4.0
  inside each committed DST window and -5.0 outside, and its jd_from_local
  lands on the committed jd inside the same band.
* the whole-library harness tests/c/main.c also carries the N64P-8 JD-to-local
  readout rows -- nine local readings that round-trip through
  skytime_jd_from_local and sky_local_time_from_jd, the instants one hour and
  one second to either side of every 2026-2030 DST transition, and the clamped
  DE421 bound JDs -- and the tests below re-derive every one of those rows from
  skymodel.localtime's rule at a 1 s tolerance, so the readout cannot drift
  around the transitions;
* the N64P-7 fixed-source fallback trace: the reference instant
  tests/vectors/instants.json and sky_vectors.h's SKY_REFERENCE_INSTANT name
  (2026-11-29T03:00:00Z, the instant the ROM keeps as its fallback) traced as
  a Beacon wall reading at the committed base offset is a committed row of the
  local-time family the utc harness walks, on the standard side at the base
  offset itself, and that row's JD is the N64P-3 reference JD the committed
  vectors carry -- both at the data level and through a tracer built from the
  committed row's literals, so the two src/sky/sky.h entry points reproduce
  the reference JD inside the committed band.
* the N64P-7 final acceptance emitter tests/c/final_acceptance_main.c, built
  once per session through tests/oracle.py, also answers here: its localtime
  mode's chain line ties the fallback instant through skytime_jd_from_local,
  skytime_jd_from_utc and sky_time_build to the N64P-3 reference JD, and its
  offsetstep mode clamps the session-offset step to UTC-12..UTC+14 in whole
  hours.
* the N64P-8 final acceptance emitter modes folded into the `make test-c`
  harness tests/c/main.c are held here too: its fromjd mode's readout sweep is
  judged against skymodel.localtime's rule over every hour of every rule year's
  DST transitions and flanks, a fixed-seed sample of the whole range and the
  two DE421 bounds, its fromjd mode carries the noon round trip through
  skytime_jd_from_local, and its offsetstep mode clamps the same session-offset
  cases to UTC-12..UTC+14 -- so the emitters `make test-c` compiles and runs are
  witnessed beside the final-acceptance emitter's own.

Run with `python3 -m pytest -q tests/test_sky_utc_c.py` or as part of `make test`.
Only the host compiler is used: `make cross` is where the MIPS toolchain is
proven, and test_the_cross_stub_calls_both_localtime_entry_points pins the
stub half of that gate's text here.
"""

import json
import math
import re
import shutil
import subprocess
import sys
from calendar import monthrange
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

from oracle import (  # noqa: F401
    final_acceptance_harness,
    run_final_acceptance_mode,
)

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"

if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from skymodel import localtime, timeutils  # noqa: E402

LOCALTIME_C = ROOT / "src" / "sky" / "localtime.c"
TEST_MAIN_C = ROOT / "tests" / "c" / "utc_main.c"
VECTORS_HEADER = ROOT / "tests" / "vectors" / "sky_vectors.h"
MODEL_OUTPUTS_JSON = ROOT / "tests" / "vectors" / "model_outputs.json"
MAKEFILE = ROOT / "Makefile"

HOST_CFLAGS = ("-std=c99", "-Wall", "-Wextra", "-Werror", "-O2")

# The lines tests/c/utc_main.c prints for the gate to pin.
WORST_OFFSET_LINE = re.compile(
    r"^worst offset delta ([0-9.eE+-]+) hours \(exact, the committed offsets\)$", re.MULTILINE
)
WORST_JD_LINE = re.compile(
    r"^worst local jd delta ([0-9.eE+-]+) days \(band ([0-9.eE+-]+)\)$", re.MULTILINE
)
MISMATCH_LINE = re.compile(
    r"^offset mismatches (\d+) of (\d+), dst mismatches (\d+) of (\d+)$", re.MULTILINE
)
WRAP_LINE = re.compile(
    r"^wrap mismatches (\d+) of (\d+), offset step mismatches (\d+) of (\d+)$", re.MULTILINE
)
OK_LINE = re.compile(r"^utc vectors OK$", re.MULTILINE)


def _compiler() -> str:
    compiler = shutil.which("gcc") or shutil.which("cc")
    assert compiler is not None, (
        "no host C compiler on PATH: install gcc or run the C gate with "
        "make test-c CC=/path/to/cc"
    )
    return compiler


def _compile(
    build: Path, source: Path, output: Path, include_paths: tuple[Path, ...] = ()
) -> subprocess.CompletedProcess[str]:
    """Compile one C file with the library's own flags; the caller decides what
    a diagnostic means (a warning-free build asserts on it, the refusal test
    expects the failure)."""
    flags = [str(flag) for path in include_paths for flag in ("-I", str(path))]
    return subprocess.run(
        [_compiler(), *HOST_CFLAGS, *flags, "-c", str(source), "-o", str(output)],
        capture_output=True,
        text=True,
        check=False,
    )


def _compile_clean(
    build: Path, source: Path, output: Path, include_paths: tuple[Path, ...]
) -> None:
    """Compile one C file and fail on any diagnostic, the shape every gate
    except the refusal test uses."""
    completed = _compile(build, source, output, include_paths)
    assert completed.returncode == 0, (
        f"{source.relative_to(ROOT)} does not compile:\n{completed.stdout}{completed.stderr}"
    )
    assert not completed.stderr.strip(), (
        f"{source.relative_to(ROOT)} compiles with diagnostics:\n{completed.stderr}"
    )


def _localtime_block() -> dict[str, object]:
    """The committed local-time family out of tests/vectors/model_outputs.json."""
    document = json.loads(MODEL_OUTPUTS_JSON.read_text(encoding="utf-8"))
    return document["localtime"]


def _scratch_header(tmp_path: Path, old: str, new: str) -> Path:
    """A copy of the generated header with one `old` replaced by `new`.

    Compiling tests/c/utc_main.c against this copy with `-I tmp_path -I ROOT`
    changes only the vector data the harness compares against, which is what a
    band or a committed value is supposed to be able to do.
    """
    text = VECTORS_HEADER.read_text(encoding="utf-8")
    assert text.count(old) == 1, f"{old!r} is not exactly one place in the header"
    scratch = tmp_path / "tests" / "vectors" / "sky_vectors.h"
    scratch.parent.mkdir(parents=True, exist_ok=True)
    scratch.write_text(text.replace(old, new, 1), encoding="utf-8")
    return scratch


def _harness_on_scratch_header(
    tmp_path: Path, old: str, new: str
) -> subprocess.CompletedProcess[str] | None:
    """Build utc_main.c against a scratch header and run it; None when the
    build itself refuses (the header-less-family case)."""
    _scratch_header(tmp_path, old, new)
    object_file = tmp_path / "utc_main.o"
    localtime_object = tmp_path / "localtime.o"
    executable = tmp_path / "utc_main"
    _compile_clean(tmp_path, LOCALTIME_C, localtime_object, (ROOT,))
    built = _compile(tmp_path, TEST_MAIN_C, object_file, (tmp_path, ROOT))
    if built.returncode != 0:
        return None
    assert not built.stderr.strip(), f"utc_main.c compiles with diagnostics:\n{built.stderr}"
    link = subprocess.run(
        [_compiler(), *HOST_CFLAGS, "-o", str(executable), str(localtime_object),
         str(object_file), "-lm"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert link.returncode == 0, f"linking the utc test failed:\n{link.stdout}{link.stderr}"
    return subprocess.run(
        [str(executable)], capture_output=True, text=True, check=False, cwd=ROOT
    )


@pytest.fixture(scope="session")
def utc_vectors(tmp_path_factory: pytest.TempPathFactory) -> str:
    """Build and run tests/c/utc_main.c once per session.

    It is linked against src/sky/localtime.c and nothing else: the unit is
    self-contained, so the check runs exactly the port, not the rest of the
    library.  Returns the program's stdout; the assertion carries both
    streams, so a mismatch prints the reading, the field, the committed value
    and the computed one.
    """
    build = tmp_path_factory.mktemp("sky_utc")
    localtime_object = build / "localtime.o"
    main_object = build / "utc_main.o"
    executable = build / "utc_main"
    _compile_clean(build, LOCALTIME_C, localtime_object, (ROOT,))
    _compile_clean(build, TEST_MAIN_C, main_object, (ROOT,))
    link = subprocess.run(
        [_compiler(), *HOST_CFLAGS, "-o", str(executable), str(localtime_object),
         str(main_object), "-lm"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert link.returncode == 0, f"linking the utc test failed:\n{link.stdout}{link.stderr}"
    run = subprocess.run(
        [str(executable)], capture_output=True, text=True, check=False, cwd=ROOT
    )
    assert run.returncode == 0, f"the utc vectors failed:\n{run.stdout}\n{run.stderr}"
    return run.stdout


def test_localtime_c_compiles_warning_free_with_the_library_flags(tmp_path: Path) -> None:
    """The acceptance gate: src/sky/localtime.c alone, -std=c99 -Wall -Wextra -Werror -O2."""
    assert LOCALTIME_C.is_file(), "src/sky/localtime.c does not exist"
    _compile_clean(tmp_path, LOCALTIME_C, tmp_path / "localtime.o", (ROOT,))


def test_localtime_c_reaches_only_math_and_the_public_header() -> None:
    """No libc time function and no platform header: the calendar is arithmetic."""
    text = LOCALTIME_C.read_text(encoding="utf-8")
    includes = [line for line in text.splitlines() if line.startswith("#include")]
    allowed = sorted(['#include <math.h>', '#include "sky.h"'])
    assert sorted(includes) == allowed, includes
    for forbidden in ("time.h", "gmtime", "mktime", "tzset", "zoneinfo", "dragon.h"):
        assert forbidden not in text, f"src/sky/localtime.c uses {forbidden}"


def test_vector_header_declares_the_localtime_family() -> None:
    """The C test compares against committed rows, not literals it restates."""
    header = VECTORS_HEADER.read_text(encoding="utf-8")
    block = _localtime_block()
    count = int(block["record_count"])
    for array in (
        f"SKY_LOCALTIMES[{count}]",
        f"SKY_LOCALTIME_LABELS[{count}]",
    ):
        assert array in header, array
    for symbol in (
        "SKY_LOCALTIME_COUNT",
        "SKY_LOCALTIME_BASE_OFFSET_HOURS",
        "SKY_LOCALTIME_JD_TOLERANCE_DAYS",
    ):
        assert symbol in header, symbol
    assert f"#define SKY_LOCALTIME_COUNT {count}" in header
    assert f"#define SKY_LOCALTIME_BASE_OFFSET_HOURS {block['base_offset_hours']:.6f}" in header


def test_the_offset_family_is_exact_with_zero_mismatches(utc_vectors: str) -> None:
    """All 45 readings: the applied offset is the committed one exactly, and
    the DST side it implies is the committed dst flag, zero mismatches.

    The offsets are categorical (SKY_CATEGORICAL_FIELDS), so there is no band:
    the worst delta must be 0.0 and both mismatch counts zero over every
    committed row.
    """
    block = _localtime_block()
    records = block["records"]
    assert isinstance(records, list)

    mismatches = MISMATCH_LINE.search(utc_vectors)
    assert mismatches is not None, f"the utc test printed no mismatch line:\n{utc_vectors}"
    offset_misses, walked, dst_misses, dst_walked = (int(g) for g in mismatches.groups())
    assert offset_misses == 0, f"the applied offset disagrees {offset_misses} times"
    assert dst_misses == 0, f"the implied DST flag disagrees {dst_misses} times"
    assert walked == len(records) and dst_walked == len(records), (walked, dst_walked, len(records))

    worst_offset = WORST_OFFSET_LINE.search(utc_vectors)
    assert worst_offset is not None, f"the utc test printed no offset delta:\n{utc_vectors}"
    assert float(worst_offset.group(1)) == 0.0, worst_offset.group(1)

    assert OK_LINE.search(utc_vectors) is not None, utc_vectors


def test_every_committed_local_pair_converts_within_the_band(utc_vectors: str) -> None:
    """The JD family: every committed local/UTC pair converts inside the band
    the header commits next to the family, and the band the harness prints is
    that band, not a number typed into the harness."""
    block = _localtime_block()
    band = float(block["jd_tolerance_days"])

    printed = WORST_JD_LINE.search(utc_vectors)
    assert printed is not None, f"the utc test printed no jd delta:\n{utc_vectors}"
    worst = float(printed.group(1))
    printed_band = float(printed.group(2))
    assert printed_band == band, (printed_band, band)
    # Tolerance: the worst delta sits inside the committed 1e-6 day band; the
    # harness itself compares with <=, so the gate uses the same limit.
    assert worst <= band, f"worst local jd delta {worst:g} days, band {band:g}"


def test_the_wrap_family_is_exact_and_walked_whole(utc_vectors: str) -> None:
    """The set-time editor's wrap rules (docs/specs/N64P-7-prd.yaml EPIC-2 /
    US-3): every wrap row and every offset-step row lands exactly -- zero
    mismatches, no band, because a calendar step and a whole-hour offset step
    are categorical -- and the harness walked every row of both tables it
    holds.  The row counts are read out of tests/c/utc_main.c itself, the same
    way the offset family's count is read out of the committed vectors, so a
    table that shrank would fail here rather than pass vacuously."""
    found = WRAP_LINE.search(utc_vectors)
    assert found is not None, f"the utc test printed no wrap line:\n{utc_vectors}"
    wrap_misses, wrap_walked, offset_misses, offset_walked = (int(g) for g in found.groups())
    assert wrap_misses == 0, f"a wrap step disagrees {wrap_misses} times"
    assert offset_misses == 0, f"an offset step disagrees {offset_misses} times"

    source = TEST_MAIN_C.read_text(encoding="utf-8")
    wrap_rows = len(re.findall(r"\bWRAP_FIELD_(?:YEAR|MONTH|DAY|HOUR|MINUTE)\b,", source))
    offset_rows = len(re.findall(r'\{"offset ', source))
    assert wrap_rows > 0 and offset_rows > 0, (wrap_rows, offset_rows)
    assert wrap_walked == wrap_rows, (wrap_walked, wrap_rows)
    assert offset_walked == offset_rows, (offset_walked, offset_rows)

    assert OK_LINE.search(utc_vectors) is not None, utc_vectors


def test_the_python_reference_answers_the_same_offsets_and_dates() -> None:
    """The committed family is the Python reference's own answer: -4.0 inside
    each committed DST window and -5.0 outside, and jd_from_local on the
    committed jd inside the same band the C harness is judged by."""
    from skymodel import localtime

    block = _localtime_block()
    band = float(block["jd_tolerance_days"])
    base = float(block["base_offset_hours"])
    records = block["records"]
    assert isinstance(records, list)
    dst_count = 0
    for record in records:
        year, month, day = record["year"], record["month"], record["day"]
        hour, minute, second = record["hour"], record["minute"], record["second"]
        offset = localtime.us_eastern_offset_hours(year, month, day, hour)
        assert offset == record["offset_hours"], record["local"]
        assert localtime.is_dst(year, month, day, hour) == record["dst"], record["local"]
        # The acceptance criterion in words: the DST window side is -4.0 and
        # every other reading is -5.0, so the two columns of the family agree
        # with the rule and not just with each other.
        expected_side = (
            localtime.DST_OFFSET_HOURS
            if record["dst"]
            else localtime.US_EASTERN_STANDARD_OFFSET_HOURS
        )
        assert record["offset_hours"] == expected_side, record["local"]
        dst_count += int(record["dst"])
        jd = localtime.jd_from_local(
            (year, month, day, hour, minute, second), base
        )
        # Tolerance: the committed 1e-6 day band, the same one the C harness
        # is judged by.
        assert abs(jd - record["jd"]) <= band, record["local"]
    assert 0 < dst_count < len(records), "the committed family carries both sides of the rule"


def test_a_wrong_band_makes_the_harness_exit_nonzero(tmp_path: Path) -> None:
    """The gate can fail: a band tightened below the committed delta exits 1,
    so the pass above is a real measurement and not a vacuous one."""
    run = _harness_on_scratch_header(
        tmp_path,
        "#define SKY_LOCALTIME_JD_TOLERANCE_DAYS 0.000001",
        "#define SKY_LOCALTIME_JD_TOLERANCE_DAYS 0.000000000001",
    )
    assert run is not None, "the harness built against a merely tightened band"
    assert run.returncode == 1, f"{run.stdout}\n{run.stderr}"
    assert "jd" in run.stderr, run.stderr


def test_a_wrong_row_makes_the_harness_exit_nonzero(tmp_path: Path) -> None:
    """The gate can fail on the rows too: a tampered jd, a tampered offset and
    a flipped dst flag each exit 1, one family at a time."""
    tampering = (
        ("2460691.208333", "2460692.208333", "jd"),
        ("2025, 1, 15, 12, 0, 0, -5.000000, 0, 2460691.208333",
         "2025, 1, 15, 12, 0, 0, -6.000000, 0, 2460691.208333", "offset"),
        ("2026, 3, 8, 2, 1, 0, -4.000000, 1, 2461107.750694",
         "2026, 3, 8, 2, 1, 0, -4.000000, 0, 2461107.750694", "dst"),
    )
    for old, new, family in tampering:
        run = _harness_on_scratch_header(tmp_path / family, old, new)
        assert run is not None, f"the harness built against a tampered {family} row"
        assert run.returncode == 1, f"the tampered {family} row passed:\n{run.stdout}"
        assert family in run.stderr, f"the {family} failure is not named:\n{run.stderr}"


def test_a_loosened_band_is_taken_from_the_header_not_restated(tmp_path: Path) -> None:
    """Nothing in utc_main.c hard-codes the band: the printed band follows the
    header, so a loosened band is reported as the loosened number."""
    run = _harness_on_scratch_header(
        tmp_path,
        "#define SKY_LOCALTIME_JD_TOLERANCE_DAYS 0.000001",
        "#define SKY_LOCALTIME_JD_TOLERANCE_DAYS 1000.0",
    )
    assert run is not None, "the harness built against a loosened band"
    assert run.returncode == 0, f"{run.stdout}\n{run.stderr}"
    printed = WORST_JD_LINE.search(run.stdout)
    assert printed is not None, run.stdout
    assert float(printed.group(2)) == 1000.0, printed.group(2)


def test_the_harness_refuses_a_header_without_the_family(tmp_path: Path) -> None:
    """The anti-vacuity rule: a vector header with no local-time family does
    not build, so the harness cannot pass on an empty walk."""
    text = VECTORS_HEADER.read_text(encoding="utf-8")
    start = text.index("#define SKY_LOCALTIME_COUNT")
    end = text.index("};", text.index("static const SkyLocaltime SKY_LOCALTIMES")) + 2
    scratch = tmp_path / "tests" / "vectors" / "sky_vectors.h"
    scratch.parent.mkdir(parents=True, exist_ok=True)
    scratch.write_text(text[:start] + text[end:], encoding="utf-8")

    built = _compile(tmp_path, TEST_MAIN_C, tmp_path / "utc_main.o", (tmp_path, ROOT))
    assert built.returncode != 0, "the harness built against a header without the family"
    assert "local-time" in built.stderr, built.stderr


def test_the_cross_stub_calls_both_localtime_entry_points() -> None:
    """The Makefile's cross stub calls sky_us_eastern_offset_hours and
    skytime_jd_from_local and keeps their results volatile, so -O2 cannot fold
    the calls away and make cross proves the unit for the console."""
    text = MAKEFILE.read_text(encoding="utf-8")
    start = text.index("/* build/mips_stub.c")
    end = text.index("> $(CROSS_STUB_SOURCE)", start)
    stub = text[start:end]
    assert "sky_us_eastern_offset_hours(" in stub, stub
    assert "skytime_jd_from_local(" in stub, stub
    assert re.search(r"volatile float \w+;", stub), stub
    assert re.search(r"volatile double \w+;", stub), stub


# ---------------------------------------------------------------------------
# The N64P-8 JD-to-local readout rows in tests/c/main.c, judged against the
# skymodel.localtime reference.
# ---------------------------------------------------------------------------

SKY_H = ROOT / "src" / "sky" / "sky.h"
HARNESS_MAIN_C = ROOT / "tests" / "c" / "main.c"

# Every src/sky/ unit `make test-c` links into tests/c/main.c, in the order the
# whole-library build names them.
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

# The row tolerances: the JD pairing band in days and the field comparison the
# bead states in seconds.  The fields are whole numbers, so the 1-second band
# is room for the double's own noise in the JD, not a real slack.
JD_LOCAL_JD_TOLERANCE_DAYS = 1e-6
JD_LOCAL_FIELD_TOLERANCE_SECONDS = 1.0

# The DE421 bounds the clamp rows convert, as sky.h's RANGE calendar names them.
DE421_MIN_JD = 2415020.5
DE421_MAX_JD = 2469807.5

ROUNDTRIP_ROW = re.compile(
    r"^jd-to-local roundtrip (\S+) base (-?[0-9.]+) jd ([0-9.]+) "
    r"fields (\d+)-(\d+)-(\d+) (\d+):(\d+):(\d+)$",
    re.MULTILINE,
)
ADJACENT_ROW = re.compile(
    r"^jd-to-local adjacent year (\d+) kind (spring|fall) side (before|after) "
    r"delta (-?\d+) jd ([0-9.]+) fields (\d+)-(\d+)-(\d+) (\d+):(\d+):(\d+) "
    r"offset (-?[0-9.]+)$",
    re.MULTILINE,
)
CLAMP_ROW = re.compile(
    r"^jd-to-local clamp (edge min|edge max|stuck) jd ([0-9.]+) "
    r"fields (\d+)-(\d+)-(\d+) (\d+):(\d+):(\d+)$",
    re.MULTILINE,
)
JD_LOCAL_CHECKS_ROW = re.compile(r"^jd-to-local checks (\d+) failures (\d+)$", re.MULTILINE)

# The nine round-trip readings tests/c/main.c walks, as
# label -> ((year, month, day, hour, minute, second), base offset).  The
# expectations below are re-derived from skymodel.localtime, never read back
# from the harness.
JD_LOCAL_ROUNDTRIP_READINGS = {
    "summer-evening": ((2026, 7, 15, 21, 30, 0), -5.0),
    "winter-noon": ((2025, 1, 15, 12, 0, 0), -5.0),
    "pre-jump": ((2026, 3, 8, 1, 30, 0), -5.0),
    "post-jump": ((2026, 3, 8, 3, 30, 0), -5.0),
    "fold": ((2026, 11, 1, 1, 30, 0), -5.0),
    "post-fall": ((2026, 11, 1, 2, 30, 0), -5.0),
    "leap-day": ((2028, 2, 29, 12, 0, 0), -5.0),
    "last-rule-year": ((2030, 6, 1, 8, 45, 30), -5.0),
    "session-override": ((2026, 1, 15, 6, 0, 0), -8.0),
}

# The day number datetime's first day carries under the March-origin count the
# C unit splits JDs on: derived from the reference itself, never restated.
_MARCH_ORIGIN_DAY_NUMBER = round(
    timeutils.julian_date_from_utc(datetime(1, 1, 1)) - timeutils.JD_AT_MARCH_ORIGIN
)


@pytest.fixture(scope="session")
def jd_local_harness(tmp_path_factory: pytest.TempPathFactory) -> str:
    """Build and run the whole-library harness once per session.

    tests/c/main.c linked against every src/sky/ unit, exactly how `make
    test-c` builds it, because the N64P-8 JD-to-local readout rows live in that
    harness; the returned stdout carries those rows for the tests below to
    parse.
    """
    build = tmp_path_factory.mktemp("sky_jd_local")
    objects = []
    for source in (*SKY_SOURCES, HARNESS_MAIN_C):
        obj = build / f"{source.stem}.o"
        _compile_clean(build, source, obj, (ROOT,))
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


def _jd_local_expected_fields(jd: float, base: float) -> tuple[int, ...]:
    """The civil reading skymodel.localtime's rule gives a UTC JD, as
    (year, month, day, hour, minute, second).

    The two-candidate resolution src/sky/localtime.c's sky_local_time_from_jd
    owns: split the JD at the base offset and at the DST offset, and take the
    DST side when the rule puts both splits inside the 2026-2030 window, the
    base side otherwise -- which is the civil reading the site's clock shows at
    the instant, the spring-forward gap hour resolving to the real hour before
    the jump and the hour the rule's map skips after the fall-back to the
    clock's second pass through the fold.  The window question is answered by
    localtime.is_dst, the reference the local-to-JD gate is judged by, and the
    civil date by :mod:`datetime` arithmetic: no calendar code of the port's
    own is restated here.
    """

    def split(offset_hours: float) -> tuple[int, ...]:
        day_value = jd + offset_hours / 24.0 - timeutils.JD_AT_MARCH_ORIGIN
        day_number = math.floor(day_value)
        seconds_of_day = (day_value - day_number) * timeutils.SECONDS_PER_DAY
        whole_seconds = math.floor(seconds_of_day + 0.5)
        if whole_seconds >= timeutils.SECONDS_PER_DAY:
            whole_seconds -= timeutils.SECONDS_PER_DAY
            day_number += 1
        civil = date(1, 1, 1) + timedelta(days=day_number - _MARCH_ORIGIN_DAY_NUMBER)
        return (
            civil.year,
            civil.month,
            civil.day,
            whole_seconds // 3600,
            whole_seconds % 3600 // 60,
            whole_seconds % 60,
        )

    standard = split(base)
    dst = split(localtime.DST_OFFSET_HOURS)
    standard_in_window = localtime.is_dst(standard[0], standard[1], standard[2], standard[3])
    dst_in_window = localtime.is_dst(dst[0], dst[1], dst[2], dst[3])
    return dst if standard_in_window and dst_in_window else standard


def _fields_as_datetime(fields: tuple[int, ...]) -> datetime:
    return datetime(fields[0], fields[1], fields[2], fields[3], fields[4], fields[5])


def _field_seconds_delta(got: tuple[int, ...], expected: tuple[int, ...]) -> float:
    """The absolute difference between two civil readings, in seconds."""
    return abs((_fields_as_datetime(got) - _fields_as_datetime(expected)).total_seconds())


def test_sky_h_declares_the_jd_to_local_readout_helper() -> None:
    """The acceptance criterion in words: the helper exists in
    src/sky/localtime.c and is declared beside the localtime family of
    src/sky/sky.h, taking the UTC JD, the base offset and the output reading."""
    header = SKY_H.read_text(encoding="utf-8")
    assert "void sky_local_time_from_jd(double jd, float base_offset_hours," in header, (
        "src/sky/sky.h does not declare sky_local_time_from_jd beside the "
        "localtime family"
    )
    source = LOCALTIME_C.read_text(encoding="utf-8")
    assert "void sky_local_time_from_jd(" in source, (
        "src/sky/localtime.c does not define sky_local_time_from_jd"
    )


def test_jd_to_local_roundtrip_rows_return_the_readings(jd_local_harness: str) -> None:
    """Every round-trip row: a known local instant converts through
    skytime_jd_from_local to a JD and back through sky_local_time_from_jd to
    the same calendar fields, and the row's JD is the reference jd_from_local's
    own for that reading at that base offset."""
    rows = ROUNDTRIP_ROW.findall(jd_local_harness)
    labels = {row[0] for row in rows}
    assert labels == set(JD_LOCAL_ROUNDTRIP_READINGS), labels
    for label, base_text, jd_text, year, month, day, hour, minute, second in rows:
        reading, base = JD_LOCAL_ROUNDTRIP_READINGS[label]
        assert float(base_text) == base, (label, base_text, base)
        got = (int(year), int(month), int(day), int(hour), int(minute), int(second))
        assert got == reading, (label, got, reading)
        expected_jd = localtime.jd_from_local(reading, base)
        # Tolerance: the 1e-6-day pairing band; both sides build the JD from
        # the same whole-second reading, so the delta is the double's noise.
        assert abs(float(jd_text) - expected_jd) <= JD_LOCAL_JD_TOLERANCE_DAYS, label


def test_jd_to_local_adjacent_rows_match_the_python_reference(jd_local_harness: str) -> None:
    """Every 2026-2030 transition, one hour and one second to either side: the
    row's JD and civil fields are the reference's own inside the 1-second
    tolerance, and at a whole hour the offset the fields imply is the side the
    instant sits on -- standard before the spring-forward, DST after it, DST on
    the fold before the fall-back and standard an hour after it."""
    rows = ADJACENT_ROW.findall(jd_local_harness)
    assert len(rows) == 40, f"expected 40 adjacent rows, the harness printed {len(rows)}"
    seen: set[tuple[int, str, str, int]] = set()
    for year_text, kind, side, delta_text, jd_text, y, m, d, h, mi, s, offset_text in rows:
        year = int(year_text)
        delta = int(delta_text)
        spring = kind == "spring"
        assert 2026 <= year <= 2030, year
        assert (side == "before") == (delta < 0), (kind, side, delta)
        transition_day = (
            localtime.second_sunday_of_march(year)
            if spring
            else localtime.first_sunday_of_november(year)
        )
        # Both transitions happen at 02:00 local wall-clock: 07:00 UTC on the
        # spring-forward Sunday (02:00 EST before the jump) and 06:00 UTC on
        # the fall-back Sunday (02:00 EDT before the turn-back).
        transition_utc = datetime(year, transition_day.month, transition_day.day,
                                  7 if spring else 6, 0, 0)
        expected_jd = timeutils.julian_date_from_utc(transition_utc) + delta / 86400.0
        # Tolerance: the 1e-6-day pairing band between the harness's JD and
        # the reference's own for the same instant.
        assert abs(float(jd_text) - expected_jd) <= JD_LOCAL_JD_TOLERANCE_DAYS, (
            year, kind, side, delta, jd_text, expected_jd
        )
        got = (int(y), int(m), int(d), int(h), int(mi), int(s))
        expected = _jd_local_expected_fields(expected_jd, -5.0)
        # Tolerance: the bead's 1 second, the band a whole-second field
        # comparison carries against the double's JD noise.
        assert _field_seconds_delta(got, expected) <= JD_LOCAL_FIELD_TOLERANCE_SECONDS, (
            year, kind, side, delta, got, expected
        )
        if abs(delta) == 3600:
            if spring:
                wanted = (
                    localtime.US_EASTERN_STANDARD_OFFSET_HOURS
                    if delta < 0
                    else localtime.DST_OFFSET_HOURS
                )
            else:
                wanted = (
                    localtime.DST_OFFSET_HOURS
                    if delta < 0
                    else localtime.US_EASTERN_STANDARD_OFFSET_HOURS
                )
            assert float(offset_text) == wanted, (year, kind, side, offset_text, wanted)
        seen.add((year, kind, side, delta))
    # The side names the sign of the delta: "before" carries -3600 and -1,
    # "after" carries 1 and 3600, so the walked set is the four signed deltas
    # over the five rule years and the two transitions.
    expected_keys = {
        (year, kind, side, delta)
        for year in range(2026, 2031)
        for kind in ("spring", "fall")
        for side, delta in (("before", -3600), ("before", -1), ("after", 1), ("after", 3600))
    }
    assert seen == expected_keys, sorted(expected_keys - seen)


def test_jd_to_local_clamp_rows_convert_the_de421_bounds(jd_local_harness: str) -> None:
    """The two clamped bound JDs and the stuck instant the advance returns at
    the upper bound: the fields are the reference's civil reading of the bound
    inside the 1-second tolerance, and no field is garbage -- month 1-12, day a
    real day of that month, hour 0-23, minute and second 0-59."""
    rows = CLAMP_ROW.findall(jd_local_harness)
    assert len(rows) == 3, f"expected 3 clamp rows, the harness printed {len(rows)}"
    by_edge = {row[0]: row for row in rows}
    assert set(by_edge) == {"edge min", "edge max", "stuck"}, sorted(by_edge)
    for edge, jd_text, y, m, d, h, mi, s in rows:
        jd = float(jd_text)
        bound = DE421_MIN_JD if edge == "edge min" else DE421_MAX_JD
        assert abs(jd - bound) <= JD_LOCAL_JD_TOLERANCE_DAYS, (edge, jd, bound)
        got = (int(y), int(m), int(d), int(h), int(mi), int(s))
        expected = _jd_local_expected_fields(jd, -5.0)
        # Tolerance: the bead's 1 second against the reference's reading.
        assert _field_seconds_delta(got, expected) <= JD_LOCAL_FIELD_TOLERANCE_SECONDS, (
            edge, got, expected
        )
        assert 1 <= got[1] <= 12, (edge, got)
        assert 1 <= got[2] <= monthrange(got[0], got[1])[1], (edge, got)
        assert 0 <= got[3] <= 23, (edge, got)
        assert 0 <= got[4] <= 59, (edge, got)
        assert 0 <= got[5] <= 59, (edge, got)


def test_jd_to_local_rows_are_walked_whole(jd_local_harness: str) -> None:
    """The anti-vacuity rule: the harness reports zero failures over a check
    count that covers every row's fields, so a pass above is a measurement and
    not an empty walk."""
    found = JD_LOCAL_CHECKS_ROW.search(jd_local_harness)
    assert found is not None, f"the harness printed no jd-to-local count line:\n{jd_local_harness}"
    checks, failures = int(found.group(1)), int(found.group(2))
    assert failures == 0, found.group(0)
    assert checks >= 9 * 6 + 40 * 6 + 3 * 6, (
        f"the harness ran {checks} jd-to-local checks, fewer than the rows' "
        "fields alone account for"
    )
    assert len(ROUNDTRIP_ROW.findall(jd_local_harness)) == len(JD_LOCAL_ROUNDTRIP_READINGS)
    assert len(ADJACENT_ROW.findall(jd_local_harness)) == 40
    assert len(CLAMP_ROW.findall(jd_local_harness)) == 3


# ---------------------------------------------------------------------------
# The N64P-7 fixed-source fallback trace: the reference instant, the committed
# local-time row of its Beacon reading and the N64P-3 reference JD, through the
# committed vectors and the utc harness's own family walk.
# ---------------------------------------------------------------------------

INSTANTS_JSON = ROOT / "tests" / "vectors" / "instants.json"

# The committed anchors of the trace, read out of the generated header by name:
# the reference instant it names, and the family's own base offset and band.
_REFERENCE_INSTANT_LINE = re.compile(r'#define\s+SKY_REFERENCE_INSTANT\s+"([^"]+)"')
_BASE_OFFSET_LINE = re.compile(r"#define\s+SKY_LOCALTIME_BASE_OFFSET_HOURS\s+(-?[0-9.]+)")
_JD_BAND_LINE = re.compile(r"#define\s+SKY_LOCALTIME_JD_TOLERANCE_DAYS\s+(-?[0-9.]+)")
_INSTANT_ROW = re.compile(
    r"\{\s*(\d+),\s*(\d+),\s*(\d+),\s*(\d+),\s*(\d+),\s*(\d+),\s*(-?[0-9.]+)\s*\}"
)


def _instant_iso(instant: tuple[int, int, int, int, int, int]) -> str:
    year, month, day, hour, minute, second = instant
    return f"{year:04d}-{month:02d}-{day:02d}T{hour:02d}:{minute:02d}:{second:02d}Z"


def _reference_instant() -> tuple[int, int, int, int, int, int]:
    """The N64P-7 fixed-source fallback instant, as the committed vectors name
    it: tests/vectors/instants.json's reference_instant and sky_vectors.h's
    SKY_REFERENCE_INSTANT are the same number, and that instant is the one the
    ROM keeps as its fallback.  Both committed sources must agree, or the trace
    below has no fixed instant to start from."""
    document = json.loads(INSTANTS_JSON.read_text(encoding="utf-8"))
    iso = document["reference_instant"]
    header = VECTORS_HEADER.read_text(encoding="utf-8")
    named = _REFERENCE_INSTANT_LINE.search(header)
    assert named is not None, "sky_vectors.h names no SKY_REFERENCE_INSTANT"
    assert named.group(1) == iso, (
        f"instants.json's reference_instant is {iso}, sky_vectors.h's "
        f"SKY_REFERENCE_INSTANT is {named.group(1)}"
    )
    match = re.match(r"^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})Z$", iso)
    assert match is not None, f"{iso} is not a UTC instant"
    return tuple(int(value) for value in match.groups())


def _traced_local_reading(
    instant: tuple[int, int, int, int, int, int], offset_hours: float
) -> tuple[int, int, int, int, int, int]:
    """The instant as a Beacon wall-clock reading at the session offset:
    local = UTC + offset, the direction src/sky/sky.h's skytime_jd_from_local
    contract reads (UTC = local - offset)."""
    utc = datetime(*instant)
    local = utc + timedelta(hours=offset_hours)
    return (local.year, local.month, local.day, local.hour, local.minute, local.second)


def _committed_fallback_row(
    reading: tuple[int, int, int, int, int, int],
) -> dict[str, object]:
    """The committed local-time family row of the traced reading, as
    tests/vectors/model_outputs.json carries it: the family the utc harness
    walks out of the generated header, in its JSON form."""
    records = _localtime_block()["records"]
    assert isinstance(records, list)
    matches = [
        record
        for record in records
        if (
            record["year"],
            record["month"],
            record["day"],
            record["hour"],
            record["minute"],
            record["second"],
        )
        == reading
    ]
    assert len(matches) == 1, (
        f"the committed local-time family carries {len(matches)} rows for the "
        f"traced fallback reading {reading}, not one"
    )
    return matches[0]


def _reference_jd(instant: tuple[int, int, int, int, int, int]) -> float:
    """The N64P-3 reference JD as tests/vectors/model_outputs.json -- the
    committed reference's authority -- carries it for the instant."""
    document = json.loads(MODEL_OUTPUTS_JSON.read_text(encoding="utf-8"))
    iso = _instant_iso(instant)
    matches = [record for record in document["records"] if record["instant"] == iso]
    assert len(matches) == 1, (
        f"model_outputs.json carries {len(matches)} records for {iso}, not one"
    )
    return float(matches[0]["jd"])


def _header_reference_jd(instant: tuple[int, int, int, int, int, int]) -> float:
    """The N64P-3 reference JD as sky_vectors.h's own SKY_INSTANTS row carries
    it for the reference instant: the header and the JSON are the two committed
    copies of the reference, and the trace holds them to each other."""
    text = VECTORS_HEADER.read_text(encoding="utf-8")
    start = text.index("static const SkyInstant SKY_INSTANTS")
    block = text[start : text.index("\n};", start)]
    rows = [
        match
        for match in _INSTANT_ROW.finditer(block)
        if tuple(int(match.group(index)) for index in range(1, 7)) == instant
    ]
    assert len(rows) == 1, (
        f"sky_vectors.h carries {len(rows)} SKY_INSTANTS rows for the reference "
        "instant, not one"
    )
    return float(rows[0].group(7))


def test_the_fallback_instant_traces_to_the_committed_localtime_row_whose_jd_is_the_n64p3_reference() -> (  # noqa: E501
    None
):
    """The N64P-7 fixed-source fallback, held at the committed data level: the
    reference instant instants.json and sky_vectors.h's SKY_REFERENCE_INSTANT
    name -- 2026-11-29T03:00:00Z, the instant the ROM keeps as its fallback --
    traced as a Beacon wall reading at the committed base offset is a committed
    row of the local-time family the utc harness walks, on the standard side at
    the base offset itself, and that row's JD is the N64P-3 reference JD: the
    model_outputs.json record of the instant and the header's own SKY_INSTANTS
    row agree inside the band the header commits next to the family.  A family
    row that moved, a base offset that drifted from the session default, or a
    reference JD that left the band breaks the fallback chain here, before any
    C unit runs."""
    instant = _reference_instant()
    block = _localtime_block()
    band = float(block["jd_tolerance_days"])
    base = float(block["base_offset_hours"])

    header = VECTORS_HEADER.read_text(encoding="utf-8")
    base_define = _BASE_OFFSET_LINE.search(header)
    band_define = _JD_BAND_LINE.search(header)
    assert base_define is not None and band_define is not None, (
        "sky_vectors.h states no local-time base offset or JD band"
    )
    assert float(base_define.group(1)) == base, (
        f"the committed family was converted at base offset {base}, the header "
        f"defines {base_define.group(1)}"
    )
    assert float(band_define.group(1)) == band, (
        f"the committed family is banded at {band} days, the header defines "
        f"{band_define.group(1)}"
    )

    reading = _traced_local_reading(instant, base)
    row = _committed_fallback_row(reading)
    assert row["offset_hours"] == base, (
        f"the traced row's offset is {row['offset_hours']}, the committed base "
        f"offset is {base}"
    )
    assert row["dst"] is False, (
        "the traced row sits on the DST side, but the fallback instant's local "
        "reading is after the first Sunday of November, where the rule is "
        "standard"
    )

    header_jd = _header_reference_jd(instant)
    model_jd = _reference_jd(instant)
    assert abs(header_jd - model_jd) <= band, (
        f"sky_vectors.h's reference JD {header_jd} and model_outputs.json's "
        f"{model_jd} disagree by more than the committed {band} band"
    )
    assert abs(float(row["jd"]) - header_jd) <= band, (
        f"the traced row's JD {row['jd']} is not the N64P-3 reference JD "
        f"{header_jd} inside the committed {band} band"
    )


#: The tracer the fallback-trace fixture builds: its literals are the committed
#: row's own -- the fallback instant as a Beacon local reading at the committed
#: base offset -- written here by the gate that read them out of the committed
#: vectors, so the run exercises the two src/sky/sky.h entry points on exactly
#: the values the family carries.  Nothing in this file restates a rule.
_TRACER_SOURCE = """\
/* Generated by tests/test_sky_utc_c.py from the committed local-time row of
 * the N64P-7 fallback instant: the fixed instant as a Beacon local wall
 * reading at the committed base offset, converted by the two src/sky/sky.h
 * entry points the ROM's boot resolution uses. */
#include <stdio.h>

#include "src/sky/sky.h"

int main(void) {{
    const struct sky_local_time local = {{ {reading} }};
    const float base_offset_hours = {offset}f;
    const float applied_offset_hours = sky_us_eastern_offset_hours(&local);
    const double jd = skytime_jd_from_local(&local, base_offset_hours);
    printf("traced applied offset %.6f\\n", (double)applied_offset_hours);
    printf("traced jd %.9f\\n", jd);
    return 0;
}}
"""

_TRACED_OFFSET_LINE = re.compile(r"^traced applied offset (-?[0-9.]+)$", re.MULTILINE)
_TRACED_JD_LINE = re.compile(r"^traced jd (-?[0-9.]+)$", re.MULTILINE)


@pytest.fixture(scope="session")
def fallback_trace(tmp_path_factory: pytest.TempPathFactory) -> dict[str, float]:
    """The computed half of the fallback trace: a tracer built from the
    committed local-time row of the fallback instant -- the fixed instant as a
    Beacon local reading at the committed base offset -- linked against
    src/sky/localtime.c and run, so the two src/sky/sky.h entry points answer
    on exactly the values the committed vectors carry."""
    block = _localtime_block()
    base = float(block["base_offset_hours"])
    instant = _reference_instant()
    reading = _traced_local_reading(instant, base)
    _committed_fallback_row(reading)

    build = tmp_path_factory.mktemp("sky_utc_trace")
    source = build / "tracer.c"
    source.write_text(
        _TRACER_SOURCE.format(
            reading=", ".join(str(value) for value in reading), offset=base
        ),
        encoding="utf-8",
    )
    localtime_object = build / "localtime.o"
    tracer_object = build / "tracer.o"
    _compile_clean(build, LOCALTIME_C, localtime_object, (ROOT,))
    _compile_clean(build, source, tracer_object, (ROOT,))
    executable = build / "tracer"
    link = subprocess.run(
        [_compiler(), *HOST_CFLAGS, "-o", str(executable), str(localtime_object),
         str(tracer_object), "-lm"],
        capture_output=True, text=True, check=False,
    )
    assert link.returncode == 0, (
        f"linking the fallback tracer failed:\n{link.stdout}{link.stderr}"
    )
    run = subprocess.run(
        [str(executable)], capture_output=True, text=True, check=False, cwd=ROOT
    )
    assert run.returncode == 0, f"the fallback tracer failed:\n{run.stdout}\n{run.stderr}"
    offset_match = _TRACED_OFFSET_LINE.search(run.stdout)
    jd_match = _TRACED_JD_LINE.search(run.stdout)
    assert offset_match is not None and jd_match is not None, (
        f"the tracer printed no traced values:\n{run.stdout}"
    )
    return {
        "applied_offset_hours": float(offset_match.group(1)),
        "jd": float(jd_match.group(1)),
    }


def test_the_two_entry_points_reproduce_the_n64p3_reference_jd_from_the_committed_fallback_row(
    fallback_trace: dict[str, float],
) -> None:
    """The computed half of the fallback trace: a tracer built from the
    committed local-time row of the fallback instant runs the two src/sky/sky.h
    entry points on exactly those values, and they answer as the committed data
    says they must: the applied offset is the committed base offset to the last
    bit (the offsets are categorical, and the traced reading sits outside the
    DST window) and the JD lands on the N64P-3 reference JD inside the band the
    header commits.  A library rule that drifted -- a DST window widened, a
    sign flipped, an offset ignored -- would move the fallback instant off the
    N64P-3 reference here, in the numbers the ROM actually boots on."""
    block = _localtime_block()
    band = float(block["jd_tolerance_days"])
    base = float(block["base_offset_hours"])
    instant = _reference_instant()
    reading = _traced_local_reading(instant, base)
    row = _committed_fallback_row(reading)

    assert fallback_trace["applied_offset_hours"] == base, (
        f"sky_us_eastern_offset_hours answers {fallback_trace['applied_offset_hours']} "
        f"on the traced reading, the committed base offset is {base}"
    )
    reference = _reference_jd(instant)
    assert abs(fallback_trace["jd"] - reference) <= band, (
        f"skytime_jd_from_local answers {fallback_trace['jd']} on the traced "
        f"fallback instant, the N64P-3 reference JD is {reference}, band {band}"
    )
    assert abs(fallback_trace["jd"] - float(row["jd"])) <= band, (
        f"the traced JD {fallback_trace['jd']} is not the committed row's JD "
        f"{row['jd']} inside the band {band}"
    )


# ---------------------------------------------------------------------------
# The N64P-7 final acceptance emitter: the fallback chain line and the
# session-offset clamp, through tests/c/final_acceptance_main.c
# ---------------------------------------------------------------------------

#: One `chain` row of the emitter's localtime mode: the fallback instant three
#: ways -- the JD the library builds from the UTC fields, the same instant
#: converted from its Beacon local reading through the local entry points, and
#: the JD sky_time_build itself carries.
_CHAIN_ROW_RE = re.compile(
    r"^chain jd_utc=([0-9.eE+-]+) jd_local=([0-9.eE+-]+) jd_built=([0-9.eE+-]+)$",
    re.MULTILINE,
)

#: One `offs` row of the emitter's offset-step mode: the input hours, the step
#: count and the clamped output.
_OFFSET_ROW_RE = re.compile(
    r"^offs i=(\d+) in=([0-9.eE+-]+) steps=(-?\d+) out=([0-9.eE+-]+)$",
    re.MULTILINE,
)

#: The session-offset step cases the clamp sweep walks: whole hours in and out,
#: both clamp ends, and steps that fold across them.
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


def _offset_reference(hours: float, steps: int) -> float:
    """The offset step re-derived: whole hours added, clamped to the civil
    offset range UTC-12 to UTC+14, never wrapped."""
    return min(max(hours + steps, -12.0), 14.0)


def test_the_fallback_chain_links_the_local_conversion_to_the_built_instant(
    final_acceptance_harness: Path,  # noqa: F811
) -> None:
    """The chain the ROM's fixed-source branch walks, in one place: the
    emitter's localtime mode prints the fallback instant -- the reference
    instant the committed vectors name -- three ways: built from the UTC
    fields, converted from its Beacon local reading at the session offset
    through the local entry points, and as the JD sky_time_build itself
    carries.  All one instant inside the committed ``localtime.jd_tolerance_days``
    band (1e-6 days), on the N64P-3 reference JD the committed records carry
    for it, and with the reading on the standard side of the 2026 rule in the
    Python model too.  A sign flip, a widened window or a moved origin would
    break the instant here, in the numbers the ROM actually boots on."""
    block = _localtime_block()
    band = float(block["jd_tolerance_days"])  # type: ignore[arg-type]
    base = float(block["base_offset_hours"])
    instant = _reference_instant()
    reference = _reference_jd(instant)

    out = run_final_acceptance_mode(final_acceptance_harness, "localtime", "0")
    chain = _CHAIN_ROW_RE.search(out)
    assert chain is not None, f"the localtime walk printed no chain line:\n{out}"
    jd_utc = float(chain.group(1))
    jd_local = float(chain.group(2))
    jd_built = float(chain.group(3))

    assert abs(jd_local - jd_utc) <= band, (
        f"the local reading converts to {jd_local}, the UTC instant is {jd_utc}"
    )
    assert abs(jd_built - jd_utc) <= band, (
        f"sky_time_build carries {jd_built}, the instant is {jd_utc}"
    )
    assert abs(jd_utc - reference) <= band, (
        f"the library's JD {jd_utc} is not the N64P-3 reference {reference}"
    )

    reading = _traced_local_reading(instant, base)
    assert not localtime.is_dst(*reading[:4]), (
        "the fallback reading sits on the DST side, but the instant's Beacon "
        "reading is after the first Sunday of November"
    )
    py_jd = localtime.jd_from_local(reading, base)
    assert abs(py_jd - jd_utc) <= band, (
        f"the Python reference converts the reading to {py_jd}, the chain says {jd_utc}"
    )
    utc_jd = timeutils.julian_date_from_utc(datetime(*instant))
    assert abs(utc_jd - jd_utc) <= band, (
        f"the Python instant {utc_jd} is not the chain's {jd_utc}"
    )


def test_the_offset_step_sweep_clamps_in_whole_hours_to_the_civil_range(
    final_acceptance_harness: Path,  # noqa: F811
) -> None:
    """The session-offset field steps by whole hours and clamps to UTC-12 to
    UTC+14, never wrapping, and whole hours stay whole: every row equals the
    clamp of ``hours + steps`` exactly (the arithmetic is small-integer
    float32, so there is no band), and both clamp ends are witnessed."""
    args: list[str] = []
    for hours, steps in _OFFSET_CASES:
        args.append(repr(hours))
        args.append(str(steps))
    out = run_final_acceptance_mode(
        final_acceptance_harness, "offsetstep", str(len(_OFFSET_CASES)), *args
    )
    rows = list(_OFFSET_ROW_RE.finditer(out))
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


def test_the_offsetstep_mode_refuses_a_malformed_row_and_a_size_mismatch(
    final_acceptance_harness: Path,  # noqa: F811
) -> None:
    """The offsetstep mode fails loudly instead of printing a plausible walk:
    an hours field that is not a number and a workload whose size does not
    match its count each exit 2 and name the problem on stderr, so the clamp
    sweep cannot pass on a harness that silently dropped its input.  The
    localtime and wrap refusals live in tests/test_localtime.py and the
    tonight refusals in tests/test_render_harness_c.py."""
    malformed = subprocess.run(
        [str(final_acceptance_harness), "offsetstep", "1", "not-a-number", "1"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert malformed.returncode == 2, malformed.stdout + malformed.stderr
    assert "malformed" in malformed.stderr

    short = subprocess.run(
        [str(final_acceptance_harness), "offsetstep", "2", "-5.0", "1"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert short.returncode == 2, short.stdout + short.stderr
    assert "mismatch" in short.stderr


# ---------------------------------------------------------------------------
# The folded N64P-8 readout and offsetstep sweeps: the JD-to-local readout and
# the session-offset step, judged against the rows the `make test-c` harness's
# folded fromjd and offsetstep modes print.  These witness the folded modes --
# the emitters `make test-c` actually compiles and runs -- beside the
# final-acceptance emitter's own offsetstep sweep above, which witnesses
# tests/c/final_acceptance_main.c.
# ---------------------------------------------------------------------------

_FJD_ROW = re.compile(
    r"^fjd i=(\d+) y=(-?\d+) mo=(\d+) d=(\d+) h=(\d+) mi=(\d+) s=(\d+)$",
    re.MULTILINE,
)

#: The session offset the readout converts at, the ROM's
#: SKY_UTC_OFFSET_DEFAULT default.
FOLDED_SESSION_OFFSET_HOURS = -5.0


@pytest.fixture(scope="session")
def sky_modes_harness(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Build tests/c/main.c against every src/sky/ unit exactly how `make test-c`
    builds it and return the executable, for the folded N64P-8 emitter modes.  A
    pytest-only run never depends on a prior `make test-c`, and a mode run writes
    no report, so nothing here touches the repository-root build/ artifact."""
    build = tmp_path_factory.mktemp("sky_utc_modes")
    objects = []
    for source in (*SKY_SOURCES, HARNESS_MAIN_C):
        obj = build / f"{source.stem}.o"
        _compile_clean(build, source, obj, (ROOT,))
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


def _folded_readout_rows() -> list[tuple[float, float]]:
    """Every hour of the DST transition days of every rule year and their
    flanks, a fixed-seed sample over the whole 1900-2050 range, four
    non-default session offsets and the two DE421 bound JDs: the JD-to-local
    rule on both sides of every window edge, in bulk.  Each row is
    (jd, base_offset_hours)."""
    import random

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
                instant = datetime(day.year, day.month, day.day, hour, 0, 0)
                rows.append((timeutils.julian_date_from_utc(instant),
                             FOLDED_SESSION_OFFSET_HOURS))
    rng = random.Random(20261206)
    for _ in range(120):
        year = rng.randint(1900, 2050)
        month = rng.randint(1, 12)
        day = rng.randint(1, monthrange(year, month)[1])
        instant = datetime(year, month, day, rng.randint(0, 23), rng.randint(0, 59),
                           rng.randint(0, 59))
        rows.append((timeutils.julian_date_from_utc(instant), FOLDED_SESSION_OFFSET_HOURS))
    # A few non-default session offsets on fixed instants: the base offset is
    # the caller's everywhere the rule is off.
    for offset in (-8.0, 0.0, 2.0, 14.0):
        instant = datetime(2026, 1, 15, 18, 30, 0)
        rows.append((timeutils.julian_date_from_utc(instant), offset))
    # The two clamped bounds: the stuck instant converts as given.
    rows.append((timeutils.julian_date_from_utc(datetime(1900, 1, 1)),
                 FOLDED_SESSION_OFFSET_HOURS))
    rows.append((timeutils.julian_date_from_utc(datetime(2050, 1, 1)),
                 FOLDED_SESSION_OFFSET_HOURS))
    return rows


def test_the_folded_readout_sweep_matches_the_independent_rule(
    sky_modes_harness: Path,
) -> None:
    """Every swept JD converts to the fields the independently written rule
    says -- split the UTC instant at the base offset and at the DST offset,
    take the DST reading when both land inside the 2026-2030 window and the
    base reading otherwise -- exactly, field for field: the conversion is
    civil arithmetic, and the sweep walks every hour of every rule year's
    transition days and flanks, a fixed-seed sample of the whole range, four
    non-default session offsets and the two clamped bound JDs, which come back
    as real civil readings of their own.  The rows are the folded fromjd
    mode's, read from the `make test-c` harness."""
    rows_in = _folded_readout_rows()
    out = _run_sky_mode(sky_modes_harness, "fromjd", str(len(rows_in)),
                        *(repr(value) for row in rows_in for value in row))
    rows = list(_FJD_ROW.finditer(out))
    assert len(rows) == len(rows_in), f"{len(rows)} of {len(rows_in)} rows parsed"

    dst_side = 0
    for row, (jd, offset) in zip(rows, rows_in, strict=True):
        got = tuple(int(row.group(k)) for k in range(2, 8))
        expected = _jd_local_expected_fields(jd, offset)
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


def test_the_folded_noon_round_trip_survives_the_chain(sky_modes_harness: Path) -> None:
    """Noon readings -- never ambiguous, never gapped -- convert to a JD
    through skytime_jd_from_local and back through the folded fromjd mode to
    the same fields, on the standard and the DST side of every rule year and
    in a non-rule year: the readout is the true inverse of the conversion the
    boot and set-time paths run."""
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

    base = FOLDED_SESSION_OFFSET_HOURS
    jds = [localtime.jd_from_local(reading, base) for reading in readings]
    out = _run_sky_mode(sky_modes_harness, "fromjd", str(len(jds)),
                        *(repr(value) for jd in jds for value in (jd, base)))
    rows = list(_FJD_ROW.finditer(out))
    assert len(rows) == len(readings), f"{len(rows)} of {len(readings)} rows parsed"
    for row, reading in zip(rows, readings, strict=True):
        got = tuple(int(row.group(k)) for k in range(2, 8))
        assert got == reading, (
            f"reading {reading} round-tripped to {got} through the JD chain"
        )


def test_the_folded_offsetstep_sweep_clamps_to_the_civil_range(
    sky_modes_harness: Path,
) -> None:
    """The folded offsetstep mode clamps the session-offset step to UTC-12 to
    UTC+14 in whole hours, never wrapping: every row equals the clamp of
    ``hours + steps`` exactly (the arithmetic is small-integer float32, so
    there is no band), and both clamp ends are witnessed.  The rows are read
    from the `make test-c` harness over the same cases the final-acceptance
    offsetstep sweep walks, so the folded mode is held to the same contract."""
    args: list[str] = []
    for hours, steps in _OFFSET_CASES:
        args.append(repr(hours))
        args.append(str(steps))
    out = _run_sky_mode(sky_modes_harness, "offsetstep", str(len(_OFFSET_CASES)), *args)
    rows = list(_OFFSET_ROW_RE.finditer(out))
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
