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
  around the transitions.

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
