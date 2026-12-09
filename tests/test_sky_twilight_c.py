"""Checks for the C twilight ladder in src/sky/twilight.c.

A twilight class is a categorical quantity: the committed vectors list it among the
fields a C comparison checks exactly rather than within a band
(`SKY_CATEGORICAL_FIELDS`), so this gate compares strings, not numbers:

* src/sky/twilight.c compiles warning-free with the library's own flags
  (`-std=c99 -Wall -Wextra -Werror -O2`) against nothing but src/sky/sky.h -- it needs
  no libc trig and no math at all, because its whole job is four comparisons;
* the four limits are `static const double` with the digits `skymodel.twilight`
  writes, each declaration saying why it stays double (docs/ACCURACY.md "The float32 /
  double porting contract": "float32 moves -0.8333 deg by 1e-7 deg, and a class boundary
  must not move at all"), and no limit is written as a float32 literal;
* tests/c/twilight_main.c returns the committed `twilight.class` string exactly at all
  20 committed instants at Beacon and at the arctic and antarctic cross-check sites --
  60 exact string comparisons -- and the same string when the ladder is fed the
  committed `twilight.sun_altitude_degrees` instead of the Sun the port computed, which
  is what separates a wrong ladder from a wrong Sun;
* the four boundaries are exact: the smallest float32 at or above each limit is the
  brighter class, the largest float32 below it is the dimmer class, and the two sit
  within a couple of float32 ulps of the limit, i.e. the boundary did not move;
* the boundary-crossing solver is not ported: no scan, no bisection, no fifth entry
  point in the file, only the two src/sky/sky.h declares;
* the N64P-7 final acceptance fold's tonight sweep: the Sun altitude the tonight
  list's reason path reads, at the sweep's nine instants, inside the committed
  ``sun.altitude_degrees`` band against ``twilight.sun_altitude`` -- the number
  the empty-build reason branches on, so the two languages must not disagree
  about which side of the horizon the Sun stands at.

Run with `python3 -m pytest -q tests/test_sky_twilight_c.py` or as part of `make test`.
Only the host compiler is used.
"""

import json
import re
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import pytest

from oracle import (  # noqa: F401
    TONIGHT_ROW_RE,
    TONIGHT_SWEEP_DAY_INSTANTS,
    TONIGHT_SWEEP_NIGHT_INSTANTS,
    final_acceptance_harness,
    run_final_acceptance_mode,
)

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"

if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

TWILIGHT_C = ROOT / "src" / "sky" / "twilight.c"
TEST_MAIN_C = ROOT / "tests" / "c" / "twilight_main.c"
VECTORS_HEADER = ROOT / "tests" / "vectors" / "sky_vectors.h"
MODEL_OUTPUTS_JSON = ROOT / "tests" / "vectors" / "model_outputs.json"

HOST_CFLAGS = ("-std=c99", "-Wall", "-Wextra", "-Werror", "-O2")

REFERENCE_INSTANT = "2026-11-29T03:00:00Z"

SITES = ("beacon", "arctic", "antarctic")

# The four limits, as (the name this gate looks for in the C source, the
# skymodel.twilight constant it must equal).  A C declaration whose name ends in one
# of these matches, so the library's sky_-style prefixes are allowed.
THRESHOLDS: tuple[tuple[str, str], ...] = (
    ("HORIZON_DEG", "HORIZON_DEG"),
    ("CIVIL_LIMIT", "CIVIL_LIMIT"),
    ("NAUTICAL_LIMIT", "NAUTICAL_LIMIT"),
    ("ASTRONOMICAL_LIMIT", "ASTRONOMICAL_LIMIT"),
)

# The lines tests/c/twilight_main.c prints for the Python gate to pin.
SITE_CLASS_LINE = re.compile(r"^site (\w+) twilight class mismatches (\d+) of (\d+)$", re.MULTILINE)
SITE_LADDER_LINE = re.compile(r"^site (\w+) ladder mismatches (\d+) of (\d+)$", re.MULTILINE)
TOTAL_LINE = re.compile(r"^twilight class mismatches (\d+) over (\d+) site instants$", re.MULTILINE)
THRESHOLD_LINE = re.compile(
    r"^threshold (\w+) limit (-?[0-9.]+) at_or_above (-?[0-9.]+) class (\w+) "
    r"below (-?[0-9.]+) class (\w+)$",
    re.MULTILINE,
)
REFERENCE_LINE = re.compile(r"^reference (\S+) altitude (-?[0-9.]+) class (\w+)$", re.MULTILINE)

# A double declaration in the C file, and the reason docs/ACCURACY.md allows here.
DOUBLE_DECLARATION = re.compile(r"^\s*static\s+const\s+double\s+(\w+)\s*=\s*([^;]+);", re.MULTILINE)
ACCURACY_CITATION = re.compile(r"docs/ACCURACY\.md")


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


def _strip_comments(text: str) -> str:
    """Source text with every /* ... */ block gone, so a comment cannot read as code."""
    return re.sub(r"/\*.*?\*/", " ", text, flags=re.DOTALL)


def _records() -> list[dict[str, object]]:
    document = json.loads(MODEL_OUTPUTS_JSON.read_text(encoding="utf-8"))
    return list(document["records"])


def _threshold_declarations() -> dict[str, str]:
    """Every `static const double NAME = value;` in src/sky/twilight.c, as written."""
    return dict(DOUBLE_DECLARATION.findall(TWILIGHT_C.read_text(encoding="utf-8")))


@pytest.fixture(scope="session")
def twilight_vectors(tmp_path_factory: pytest.TempPathFactory) -> str:
    """Build and run tests/c/twilight_main.c once per session.

    It is linked against src/sky/twilight.c and the four files the ladder's altitude
    comes from (sun.c for the apparent place and the altitude, coords.c for the
    obliquity rotation and the horizon, time.c for the frame, observer.c for Beacon),
    so the check runs the whole library path the renderer takes.  Returns the program's
    stdout; the assertion carries both streams, so a class mismatch prints the site,
    the instant, the committed string and the returned one.
    """
    build = tmp_path_factory.mktemp("sky_twilight")
    objects = [
        build / f"{name}.o"
        for name in ("twilight", "sun", "coords", "time", "observer", "main")
    ]
    for source, object_file in zip(
        (TWILIGHT_C, ROOT / "src" / "sky" / "sun.c", ROOT / "src" / "sky" / "coords.c",
         ROOT / "src" / "sky" / "time.c", ROOT / "src" / "sky" / "observer.c", TEST_MAIN_C),
        objects,
        strict=True,
    ):
        _compile(build, source, object_file)

    executable = build / "twilight_main"
    link = subprocess.run(
        [_compiler(), *HOST_CFLAGS, "-o", str(executable), *[str(o) for o in objects], "-lm"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert link.returncode == 0, f"linking the twilight test failed:\n{link.stdout}{link.stderr}"
    run = subprocess.run([str(executable)], capture_output=True, text=True, check=False, cwd=ROOT)
    assert run.returncode == 0, f"the twilight vectors failed:\n{run.stdout}\n{run.stderr}"
    return run.stdout


def test_twilight_c_compiles_warning_free_with_the_library_flags(tmp_path: Path) -> None:
    """The acceptance gate: src/sky/twilight.c alone, -std=c99 -Wall -Wextra -Werror -O2."""
    assert TWILIGHT_C.is_file(), "src/sky/twilight.c does not exist"
    _compile(tmp_path, TWILIGHT_C, tmp_path / "twilight.o")


def test_twilight_c_reaches_only_the_public_header() -> None:
    """Four comparisons and a name table: no libc math, no allocator, no ROM API.

    <math.h> is not even needed here, which is the point -- a ladder that started
    calling trig would be computing something the Sun layer already computed.
    """
    text = TWILIGHT_C.read_text(encoding="utf-8")
    includes = re.findall(r'^\s*#include\s+[<"]([^">]+)[">]', text, re.MULTILINE)
    assert includes == ["sky.h"], includes
    code = _strip_comments(text)
    for forbidden in ("malloc", "calloc", "realloc", "free(", "alloca", "stdlib", "string.h",
                      "stdio", "printf", "math.h", "sinf", "cosf", "atan2f", "sqrtf", "fabs",
                      "dragon.h", "n64", "time.h"):
        assert forbidden not in code, f"src/sky/twilight.c uses {forbidden}"


def test_the_four_thresholds_are_static_const_double(tmp_path: Path) -> None:
    """The acceptance criterion, read off the source: four `static const double` limits.

    Each one carries the digits skymodel.twilight commits, is not written with a
    float32 suffix, and cites docs/ACCURACY.md for staying double.  A limit declared as
    `float`, or as a `#define` that the compiler may treat as a float32 constant, fails
    here rather than showing up as a boundary that moved by 1e-7 degrees.
    """
    from skymodel import twilight

    text = TWILIGHT_C.read_text(encoding="utf-8")
    declared = _threshold_declarations()
    assert declared, "src/sky/twilight.c declares no static const double thresholds"

    for c_suffix, python_name in THRESHOLDS:
        matches = {name: value for name, value in declared.items() if name.endswith(c_suffix)}
        assert len(matches) == 1, f"{c_suffix}: expected one declaration, got {matches}"
        name, literal = next(iter(matches.items()))
        expected = getattr(twilight, python_name)
        stripped = literal.strip()
        assert not stripped.endswith(("f", "F")), f"{name} is a float32 literal: {stripped}"
        assert float(stripped) == expected, f"{name} is {stripped}, not twilight.{python_name}"

    declaration_lines = DOUBLE_DECLARATION.findall(text)
    assert len(declaration_lines) == len(THRESHOLDS), declaration_lines

    floats = re.findall(r"^\s*static\s+const\s+float\s+(\w+)", text, re.MULTILINE)
    assert not floats, f"src/sky/twilight.c declares float thresholds: {floats}"


def test_every_threshold_declaration_cites_the_porting_contract() -> None:
    """The reason each limit stays double is written next to it, not left implied."""
    for line in TWILIGHT_C.read_text(encoding="utf-8").splitlines():
        match = DOUBLE_DECLARATION.match(line)
        if match is None:
            continue
        assert ACCURACY_CITATION.search(line), f"no docs/ACCURACY.md citation on: {line}"


def test_the_ladder_names_are_the_model_ladder() -> None:
    """The class strings are the committed ones, in the committed order."""
    from skymodel import twilight

    text = TWILIGHT_C.read_text(encoding="utf-8")
    table = re.search(r"static const char \*const \w+\[\d+\] = \{(.*?)\};", text, re.DOTALL)
    assert table is not None, "src/sky/twilight.c has no static const name table"
    names = [name.strip().strip('"') for name in table.group(1).split(",") if name.strip()]
    assert names == list(twilight.LADDER), (names, list(twilight.LADDER))


def test_the_boundary_solver_is_not_ported() -> None:
    """Only the two entry points sky.h declares, and no scan-and-bisect day walk.

    docs/ACCURACY.md measures twilight_boundaries on the Python side; the console
    interpolates on the altitude it already has each frame instead of paying for a
    1440-step scan on the VR4300.
    """
    code = _strip_comments(TWILIGHT_C.read_text(encoding="utf-8"))
    for forbidden in ("twilight_boundaries", "bisect", "refine", "scan", "step_days"):
        assert forbidden not in code.lower(), f"src/sky/twilight.c ports {forbidden}"
    assert "for (" not in code and "while (" not in code, "a loop means a scan or a bisection"
    entry_points = re.findall(r"^\w[\w \*]*\bsky_\w+\(", code, re.MULTILINE)
    assert len(entry_points) == 2, entry_points
    assert any("sky_twilight_class(" in name for name in entry_points), entry_points
    assert any("sky_twilight_class_at(" in name for name in entry_points), entry_points


def test_vector_header_declares_the_class_arrays_the_test_reads() -> None:
    """The C test compares against committed strings, not literals it restates."""
    header = VECTORS_HEADER.read_text(encoding="utf-8")
    for array in (
        "SKY_TWILIGHT_CLASS[20]",
        "SKY_TWILIGHT_SUN_ALTITUDE_DEGREES[20]",
        "SKY_SITE_XCHECK_ARCTIC_TWILIGHT_CLASS[20]",
        "SKY_SITE_XCHECK_ANTARCTIC_TWILIGHT_CLASS[20]",
        "SKY_SITE_XCHECK_ANTARCTIC_SUN_ALTITUDE_DEGREES[20]",
    ):
        assert array in header, array


def test_twilight_class_matches_the_committed_strings(twilight_vectors: str) -> None:
    """All 20 instants at Beacon, the arctic and the antarctic site, exactly.

    twilight.class is categorical: a class is compared character by character against
    the committed string, with no tolerance, and every site must come back with zero
    misses.  The 2026-11-29 instants are the sharp ones -- two of them sit 2.4e-4 and
    3.7e-5 degrees from the -0.8333 day line -- so the ladder order and the limits are
    both pinned, not just the names.
    """
    from skymodel import twilight

    site_lines = SITE_CLASS_LINE.findall(twilight_vectors)
    assert len(site_lines) == len(SITES), site_lines
    for site, misses, walked in site_lines:
        assert site in SITES, f"unknown site in the twilight test output: {site}"
        assert int(walked) == 20, f"{site} walked {walked} instants, not the committed 20"
        assert int(misses) == 0, f"{site} disagrees with the committed class {misses} times"

    total = TOTAL_LINE.search(twilight_vectors)
    assert total is not None, f"the twilight test printed no total:\n{twilight_vectors}"
    assert int(total.group(1)) == 0, total.group(1)
    assert int(total.group(2)) == len(SITES) * 20, total.group(2)

    ladder_lines = SITE_LADDER_LINE.findall(twilight_vectors)
    assert len(ladder_lines) == len(SITES), ladder_lines
    for site, misses, walked in ladder_lines:
        assert int(misses) == 0, (
            f"{site}: feeding the ladder the committed twilight.sun_altitude_degrees "
            f"disagrees {misses} times with the committed class"
        )
        assert int(walked) == 20, f"{site} walked {walked} instants, not the committed 20"

    for record in _records():
        altitude = record["twilight"]["sun_altitude_degrees"]
        assert twilight.twilight_class(altitude) == record["twilight"]["class"], record["instant"]
        assert twilight.LADDER.index(record["twilight"]["class"]) >= 0, record["instant"]


def test_class_boundaries_are_exact_under_the_double_thresholds(twilight_vectors: str) -> None:
    """The four limits, from both sides, as float32 altitudes.

    The brightest float32 at or above a limit gets the brighter class and the dimmest
    float32 below it gets the dimmer class; both printed altitudes sit within a couple
    of float32 ulps of the limit, which is what a boundary that stayed double looks
    like.  The limits themselves are the committed constants, read from
    skymodel.twilight rather than restated here.
    """
    from skymodel import twilight

    committed_limits = {
        c_suffix: getattr(twilight, python_name) for c_suffix, python_name in THRESHOLDS
    }
    lines = THRESHOLD_LINE.findall(twilight_vectors)
    assert len(lines) == len(THRESHOLDS), lines

    for name, limit, at_or_above, upper_class, below, lower_class in lines:
        c_suffix = next(suffix for suffix, _ in THRESHOLDS if name.endswith(suffix))
        expected_limit = committed_limits[c_suffix]
        assert float(limit) == expected_limit, f"{name} boundary printed at {limit}"

        index = twilight.LADDER.index(upper_class)
        assert twilight.LADDER[index - 1] == lower_class, (
            f"{name}: {lower_class} and {upper_class} are not neighbouring rungs"
        )
        assert expected_limit <= float(at_or_above), f"{name}: {at_or_above} is below the limit"
        assert float(below) < expected_limit, f"{name}: {below} is not below the limit"

        # One float32 ulp is 1.2e-7 of the value; the boundary may sit at most a couple
        # of them away from the limit, and a limit narrowed to float32 sits 1e-7 away
        # from its own value while a misread ladder sits a whole rung away.
        slack = abs(expected_limit) * 3.0e-7
        assert float(at_or_above) - expected_limit <= slack, (
            f"{name}: the brighter side starts {float(at_or_above) - expected_limit} away"
        )
        assert expected_limit - float(below) <= slack, (
            f"{name}: the dimmer side ends at {expected_limit - float(below)} below"
        )


def test_the_reference_instant_class_matches_the_committed_output(twilight_vectors: str) -> None:
    """The instant the ticket's twilight contract is quoted at, against model_outputs.json."""
    from skymodel import twilight

    printed = REFERENCE_LINE.search(twilight_vectors)
    assert printed is not None, f"the twilight test printed no reference line:\n{twilight_vectors}"
    instant, altitude, class_name = (printed.group(i) for i in (1, 2, 3))
    assert instant == REFERENCE_INSTANT, (instant, REFERENCE_INSTANT)

    record = next(r for r in _records() if r["instant"] == REFERENCE_INSTANT)["twilight"]
    assert class_name == record["class"], (class_name, record["class"])
    assert class_name == twilight.twilight_class(float(altitude)), class_name
    assert float(altitude) == pytest.approx(record["sun_altitude_degrees"], abs=1e-3)


# ---------------------------------------------------------------------------
# The N64P-7 final acceptance sweep: the Sun altitude the tonight list's
# reason path reads, at every swept instant
# ---------------------------------------------------------------------------


def _int_args(rows: list[tuple[int, ...]]) -> list[str]:
    """Flatten int rows into command-line arguments."""
    args: list[str] = []
    for row in rows:
        args.extend(str(value) for value in row)
    return args


def test_the_sun_under_the_reason_contract_matches_the_python_model(
    final_acceptance_harness: Path,  # noqa: F811
) -> None:
    """The Sun altitude the reason path reads, at every swept instant: the
    emitter's ``sky_sun_altitude`` lands on the Python model's own
    ``twilight.sun_altitude`` inside the committed ``sun.altitude_degrees``
    band (5e-3 degrees), the band the committed sun vectors judge the C port
    by.  This is the number the empty-build reason branches on, so the two
    languages must not disagree about which side of the horizon it stands at.
    The nine instants are the tonight sweep's: seven Sun-down nights spanning
    both 2026 DST transition days and the seasons, and two Sun-up days."""
    from skymodel import observer, timeutils, twilight

    document = json.loads(MODEL_OUTPUTS_JSON.read_text(encoding="utf-8"))
    tolerances = document["tolerances_degrees"]
    assert isinstance(tolerances, dict)
    band = float(tolerances["sun.altitude_degrees"])  # type: ignore[arg-type]
    instants = [*TONIGHT_SWEEP_NIGHT_INSTANTS, *TONIGHT_SWEEP_DAY_INSTANTS]

    out = run_final_acceptance_mode(
        final_acceptance_harness, "tonight", str(len(instants)), *_int_args(instants)
    )
    headers = list(TONIGHT_ROW_RE.finditer(out))
    assert len(headers) == len(instants)
    for header, instant in zip(headers, instants, strict=True):
        expected = twilight.sun_altitude(
            timeutils.julian_date_from_utc(datetime(*instant)), observer.BEACON
        )
        got = float(header.group(3))
        assert abs(got - expected) <= band, (
            f"instant {instant}: C sun altitude {got}, the Python model says "
            f"{expected}, band {band}"
        )
