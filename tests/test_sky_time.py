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
* every double declaration in it carries an inline comment naming why it stays
  double (docs/ACCURACY.md "The float32 / double porting contract").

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

HOST_CFLAGS = ("-std=c99", "-Wall", "-Wextra", "-Werror", "-O2")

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
