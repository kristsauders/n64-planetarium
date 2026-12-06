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

Run with `python3 -m pytest -q tests/test_sky_utc_c.py` or as part of `make test`.
Only the host compiler is used: `make cross` is where the MIPS toolchain is
proven, and test_the_cross_stub_calls_both_localtime_entry_points pins the
stub half of that gate's text here.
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
