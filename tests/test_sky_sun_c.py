"""Checks for the C Sun in src/sky/sun.c.

The Sun is the one body the library computes from a series rather than a table,
so what has to hold is the committed vector contract and the porting contract,
not anything new:

* src/sky/sun.c compiles warning-free with the library's own flags
  (`-std=c99 -Wall -Wextra -Werror -O2`) against nothing but <math.h> and
  src/sky/sky.h, and calls no libc trig of its own: every sine and cosine it uses
  is a coords.c sky_ wrapper;
* tests/c/sun_main.c puts the truncated Meeus ch. 25 series, the folded
  -(0.00569 + 0.00479 sin Omega) correction and the a (1 - e^2) / (1 + e cos nu)
  distance on the committed frame at Beacon and at the arctic and antarctic
  cross-check sites, inside the bands tests/vectors/model_outputs.json commits
  (4e-4 h of RA, 5e-3 degrees of dec/altitude/azimuth, 1e-5 relative of distance);
* the twilight sun altitude the same program computes is the committed
  twilight.sun_altitude_degrees, so the number the twilight ladder reads is this
  file's;
* the correction is shown to be a decision the port carries: the same 20 committed
  records are compared with the model's *uncorrected* geocentric Sun, and a Sun
  without it misses a seventh of them outright;
* every constant and every coefficient list sun.c transcribes is the one
  skymodel.sun writes, in declaration order, and every double declaration says why
  it stays double (docs/ACCURACY.md "The float32 / double porting contract").

Run with `python3 -m pytest -q tests/test_sky_sun_c.py` or as part of `make test`.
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

SUN_C = ROOT / "src" / "sky" / "sun.c"
TEST_MAIN_C = ROOT / "tests" / "c" / "sun_main.c"
VECTORS_HEADER = ROOT / "tests" / "vectors" / "sky_vectors.h"
MODEL_OUTPUTS_JSON = ROOT / "tests" / "vectors" / "model_outputs.json"

HOST_CFLAGS = ("-std=c99", "-Wall", "-Wextra", "-Werror", "-O2")

REFERENCE_INSTANT = "2026-11-29T03:00:00Z"

# The scalar constants src/sky/sun.c transcribes, as (C macro, skymodel.sun name).
TRANSCRIBED_CONSTANTS: tuple[tuple[str, str], ...] = (
    ("SKY_SUN_SEMI_MAJOR_AXIS_AU", "SUN_SEMI_MAJOR_AXIS_AU"),
    ("SKY_ABERRATION_CONSTANT_DEGREES", "ABERRATION_CONSTANT_DEGREES"),
    ("SKY_NUTATION_AMPLITUDE_DEGREES", "NUTATION_AMPLITUDE_DEGREES"),
    ("SKY_SUN_CENTRE_THIRD_DEGREES", "_CENTRE_THIRD_DEGREES"),
    ("SKY_SUN_ANOMALY_DOUBLE", "_TWO"),
    ("SKY_SUN_ANOMALY_TRIPLE", "_THREE"),
)

# The coefficient lists, as (C array name, skymodel.sun tuple name).
COEFFICIENT_ARRAYS: tuple[tuple[str, str], ...] = (
    ("SKY_SUN_MEAN_LONGITUDE_DEGREES", "_MEAN_LONGITUDE_DEGREES"),
    ("SKY_SUN_MEAN_ANOMALY_DEGREES", "_MEAN_ANOMALY_DEGREES"),
    ("SKY_SUN_ECCENTRICITY", "_ECCENTRICITY"),
    ("SKY_SUN_CENTRE_FIRST_DEGREES", "_CENTRE_FIRST_DEGREES"),
    ("SKY_SUN_CENTRE_SECOND_DEGREES", "_CENTRE_SECOND_DEGREES"),
    ("SKY_SUN_NODE_LONGITUDE_DEGREES", "_NODE_LONGITUDE_DEGREES"),
)

# The worst lines tests/c/sun_main.c prints, as (printed field, banded field name).
WORST_FIELDS: tuple[tuple[str, str], ...] = (
    ("ra", "sun.ra_hours"),
    ("dec", "sun.dec_degrees"),
    ("altitude", "sun.altitude_degrees"),
    ("azimuth", "sun.azimuth_degrees"),
    ("distance", "sun.distance_au"),
)

SITES = ("beacon", "arctic", "antarctic")

# The trig the library keeps inside coords.c's wrappers: sun.c must not call any
# of them, which is what keeps the single-precision promise in one reviewable place.
TRIG_CALL = re.compile(
    r"\b(sinf|cosf|atan2f|asinf|acosf|tanf|sqrtf|sin|cos|atan2|asin|acos|tan|sqrt)\("
)
SKY_WRAPPER_CALL = re.compile(r"\bsky_(sinf|cosf|atan2f|asinf|sqrtf)\(")

# The reasons docs/ACCURACY.md allows a double for here: the centuries the T
# series are evaluated in, and the wrap of a series value before the float32 store.
DOUBLE_REASONS = re.compile(r"1e-12|\bT\b|centuries|series value|wrap")
DOUBLE_DECLARATION = re.compile(r"^\s*(?:static\s+)?(?:const\s+)?double\s")

# The lines tests/c/sun_main.c prints for the Python gate to pin.
WORST_LINE = re.compile(r"^worst (\w+) sun (\w+) delta (-?[0-9.eE+-]+) ", re.MULTILINE)
TWILIGHT_LINE = re.compile(r"^twilight worst sun altitude delta (-?[0-9.eE+-]+) ", re.MULTILINE)
REFERENCE_LINE = re.compile(
    r"^reference (\S+) ra (-?[0-9.]+) dec (-?[0-9.]+) altitude (-?[0-9.]+) "
    r"azimuth (-?[0-9.]+) distance (-?[0-9.]+)$",
    re.MULTILINE,
)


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


def _bands() -> dict[str, float]:
    """The committed bands, keyed by field, from tests/vectors/model_outputs.json."""
    document = json.loads(MODEL_OUTPUTS_JSON.read_text(encoding="utf-8"))
    bands = dict(document["tolerances_degrees"])
    bands.update(document["tolerances_hours"])
    bands.update(document["tolerances_relative"])
    return bands


def _records() -> list[dict[str, object]]:
    document = json.loads(MODEL_OUTPUTS_JSON.read_text(encoding="utf-8"))
    return list(document["records"])


def _strip_comments(text: str) -> str:
    """Source text with every /* ... */ block gone, so a comment cannot read as a call."""
    return re.sub(r"/\*.*?\*/", " ", text, flags=re.DOTALL)


def _split_comment(line: str) -> tuple[str, str]:
    """A source line as (code with comments removed, the comments it carried)."""
    index = line.find("/*")
    if index < 0:
        return line, ""
    return line[:index], line[index:]


def _defines(text: str) -> dict[str, str]:
    """Every `#define NAME value` in a file, numeric or expression, as written."""
    return dict(re.findall(r"^#define\s+(\w+)\s+(.+?)\s*$", text, re.MULTILINE))


def _arrays(text: str) -> dict[str, list[float]]:
    """Every `static const double NAME[n] = { ... };` table, values in declaration order."""
    pattern = re.compile(r"static const double (\w+)\[\d+\] = \{(.*?)\};", re.DOTALL)
    tables = {}
    for name, body in pattern.findall(_strip_comments(text)):
        values = [value.strip() for value in body.split(",") if value.strip()]
        tables[name] = [float(value) for value in values]
    return tables


@pytest.fixture(scope="session")
def sun_vectors(tmp_path_factory: pytest.TempPathFactory) -> str:
    """Build and run tests/c/sun_main.c once per session.

    It is linked against src/sky/sun.c and the three files the Sun sits on
    (coords.c for the obliquity rotation and the horizon, time.c for the frame,
    observer.c for Beacon), so the check is the whole library path the renderer
    takes.  Returns the program's stdout; the assertion carries both streams, so a
    vector miss prints the instant, field, committed value, computed value and band
    instead of only a nonzero exit code.
    """
    build = tmp_path_factory.mktemp("sky_sun")
    objects = [build / f"{name}.o" for name in ("sun", "coords", "time", "observer", "main")]
    for source, object_file in zip(
        (SUN_C, ROOT / "src" / "sky" / "coords.c", ROOT / "src" / "sky" / "time.c",
         ROOT / "src" / "sky" / "observer.c", TEST_MAIN_C),
        objects,
        strict=True,
    ):
        _compile(build, source, object_file)

    executable = build / "sun_main"
    link = subprocess.run(
        [_compiler(), *HOST_CFLAGS, "-o", str(executable), *[str(o) for o in objects], "-lm"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert link.returncode == 0, f"linking the sun test failed:\n{link.stdout}{link.stderr}"
    run = subprocess.run([str(executable)], capture_output=True, text=True, check=False, cwd=ROOT)
    assert run.returncode == 0, f"the sun vectors failed:\n{run.stdout}\n{run.stderr}"
    return run.stdout


def _worst_lines(stdout: str) -> list[tuple[str, str, float]]:
    """Every `worst <site> sun <field> delta <value>` line as (site, field, value)."""
    found = []
    for line in stdout.splitlines():
        match = WORST_LINE.match(line)
        if match is not None:
            found.append((match.group(1), match.group(2), float(match.group(3))))
    return found


def test_sun_c_compiles_warning_free_with_the_library_flags(tmp_path: Path) -> None:
    """The acceptance gate: src/sky/sun.c alone, -std=c99 -Wall -Wextra -Werror -O2."""
    assert SUN_C.is_file(), "src/sky/sun.c does not exist"
    _compile(tmp_path, SUN_C, tmp_path / "sun.o")


def test_sun_c_reaches_only_math_and_the_public_header() -> None:
    """The Sun is portable C on the library's own primitives: no allocator, no ROM API."""
    text = SUN_C.read_text(encoding="utf-8")
    includes = re.findall(r'^\s*#include\s+[<"]([^">]+)[">]', text, re.MULTILINE)
    assert includes == ["math.h", "sky.h"], includes
    code = _strip_comments(text)
    for forbidden in ("malloc", "calloc", "realloc", "free(", "alloca", "stdlib", "string.h",
                      "stdio", "printf", "dragon.h", "n64", "time.h"):
        assert forbidden not in code, f"src/sky/sun.c uses {forbidden}"


def test_sun_c_calls_no_libc_trig_of_its_own() -> None:
    """Every sine and cosine in the Sun series is a coords.c wrapper, so the
    single-precision promise (docs/ACCURACY.md) stays reviewable in one file."""
    code = _strip_comments(SUN_C.read_text(encoding="utf-8"))
    direct = sorted(set(TRIG_CALL.findall(code)))
    assert not direct, f"src/sky/sun.c calls libm directly: {direct}"
    used = set(SKY_WRAPPER_CALL.findall(code))
    assert {"sinf", "cosf"} <= used, f"the Sun series uses no sky_ wrapper: {sorted(used)}"


def test_sun_c_constants_are_the_sun_module_values() -> None:
    """No constant is invented or re-derived: each is the number skymodel.sun writes.

    Exact comparison, because the C literal and the Python literal are the same text,
    and the coefficient tables are compared as ordered lists so a reordered Horner
    chain is caught rather than averaged away.
    """
    from skymodel import sun

    text = SUN_C.read_text(encoding="utf-8")
    defined = _defines(text)
    for macro, python_name in TRANSCRIBED_CONSTANTS:
        assert macro in defined, f"src/sky/sun.c does not define {macro}"
        expected = getattr(sun, python_name)
        assert float(defined[macro].rstrip("fF")) == expected, (
            f"{macro} is {defined[macro]}, sun.{python_name} is {expected!r}"
        )

    assert float(defined["SKY_SUN_DEGREES_PER_TURN"]) == 360.0, defined["SKY_SUN_DEGREES_PER_TURN"]

    tables = _arrays(text)
    for name, tuple_name in COEFFICIENT_ARRAYS:
        assert name in tables, f"src/sky/sun.c has no coefficient table {name}"
        expected = list(getattr(sun, tuple_name))
        assert tables[name] == expected, f"{name} is {tables[name]}, sun.{tuple_name} is {expected}"

    accounted = {macro for macro, _ in TRANSCRIBED_CONSTANTS} | {"SKY_SUN_DEGREES_PER_TURN"}
    extra = sorted(set(defined) - accounted)
    assert not extra, f"src/sky/sun.c defines unaccounted constants: {extra}"


def test_sun_c_applies_the_folded_correction_it_declares() -> None:
    """The -(0.00569 + 0.00479 sin Omega) term is arithmetic in the file, not a comment."""
    code = _strip_comments(SUN_C.read_text(encoding="utf-8"))
    for macro in ("SKY_ABERRATION_CONSTANT_DEGREES", "SKY_NUTATION_AMPLITUDE_DEGREES"):
        assert code.count(macro) >= 2, f"{macro} is declared but never used"
    assert re.search(r"SKY_NUTATION_AMPLITUDE_DEGREES\s*\*\s*sky_sinf", code), (
        "the correction is not 0.00479 * sin(Omega)"
    )


def test_every_double_declaration_names_its_reason() -> None:
    """The porting contract, line by line: each double says why it is a double."""
    declarations = 0
    for line in SUN_C.read_text(encoding="utf-8").splitlines():
        code, comment = _split_comment(line)
        if not DOUBLE_DECLARATION.match(code):
            continue
        declarations += 1
        assert comment, f"no inline reason on: {line}"
        assert DOUBLE_REASONS.search(comment), f"the comment names no allowed reason: {line}"
    assert declarations >= 8, f"only {declarations} double declarations found"


def test_vector_header_declares_the_sun_arrays_the_test_reads() -> None:
    """The C test compares against committed arrays, not literals it restates."""
    header = VECTORS_HEADER.read_text(encoding="utf-8")
    for array in (
        "SKY_SUN_RA_HOURS[20]",
        "SKY_SUN_DEC_DEGREES[20]",
        "SKY_SUN_DISTANCE_AU[20]",
        "SKY_TWILIGHT_SUN_ALTITUDE_DEGREES[20]",
        "SKY_SITE_XCHECK_ARCTIC_SUN_AZIMUTH_DEGREES[20]",
        "SKY_SITE_XCHECK_ANTARCTIC_SUN_ALTITUDE_DEGREES[20]",
    ):
        assert array in header, array


def test_sun_vectors_match_the_committed_bands(sun_vectors: str) -> None:
    """All 20 instants at Beacon, the arctic and the antarctic site, inside the bands.

    The bands are the ones tests/vectors/model_outputs.json commits, read from that
    file rather than restated here, so tightening or loosening one is a single-source
    change.  Distance is compared relatively, as the band's unit says.
    """
    bands = _bands()
    field_band = dict(WORST_FIELDS)
    worst = _worst_lines(sun_vectors)
    assert len(worst) == len(SITES) * len(WORST_FIELDS), (
        f"the sun test compared {len(worst)} field families, not "
        f"{len(SITES) * len(WORST_FIELDS)}: {worst}"
    )
    for site, field, delta in worst:
        assert site in SITES, f"unknown site in the sun test output: {site}"
        band = bands[field_band[field]]
        assert delta <= band, f"{site} sun {field} delta {delta} is outside the band {band}"

    twilight = TWILIGHT_LINE.search(sun_vectors)
    assert twilight is not None, f"the sun test reported no twilight altitude:\n{sun_vectors}"
    band = bands["twilight.sun_altitude_degrees"]
    assert float(twilight.group(1)) <= band, (
        f"twilight sun altitude delta {twilight.group(1)} is outside the band {band}"
    )


def test_the_reference_instant_matches_the_committed_model_output(sun_vectors: str) -> None:
    """The instant the beads 2 and 9 render at, checked against model_outputs.json.

    tests/vectors/model_outputs.json is the record Skyfield's own topocentric Sun
    produced, so this is the Sun the whole library is calibrated to rather than a
    restatement of what src/sky/sun.c computed.
    """
    bands = _bands()
    printed = REFERENCE_LINE.search(sun_vectors)
    assert printed is not None, f"the sun test printed no reference line:\n{sun_vectors}"
    instant, ra, dec, altitude, azimuth, distance = (printed.group(i) for i in range(1, 7))
    assert instant == REFERENCE_INSTANT, (instant, REFERENCE_INSTANT)

    record = next(r for r in _records() if r["instant"] == REFERENCE_INSTANT)["sun"]
    assert float(ra) == pytest.approx(record["ra_hours"], abs=bands["sun.ra_hours"])
    assert float(dec) == pytest.approx(record["dec_degrees"], abs=bands["sun.dec_degrees"])
    assert float(altitude) == pytest.approx(
        record["altitude_degrees"], abs=bands["sun.altitude_degrees"]
    )
    assert float(azimuth) == pytest.approx(
        record["azimuth_degrees"], abs=bands["sun.azimuth_degrees"]
    )
    assert abs(float(distance) - record["distance_au"]) <= (
        record["distance_au"] * bands["sun.distance_au"]
    )


def test_the_folded_correction_is_a_decision_the_port_carries() -> None:
    """Proof by omission: a Sun without the correction fails the committed contract.

    skymodel.sun.sun_geocentric_position is the same ch. 25 series before the
    nutation-and-aberration shift, so counting how far it sits from the committed
    apparent places measures what the fold in src/sky/sun.c is worth.  It is worth
    several of the 20 records outright, which is why the acceptance criteria name the
    correction instead of leaving it to the series' own accuracy.
    """
    from skymodel import sun

    bands = _bands()
    misses = []
    for record in _records():
        geocentric_ra, geocentric_dec = sun.sun_geocentric_position(record["jd"])
        wanted = record["sun"]
        if (
            abs(geocentric_ra - wanted["ra_hours"]) > bands["sun.ra_hours"]
            or abs(geocentric_dec - wanted["dec_degrees"]) > bands["sun.dec_degrees"]
        ):
            misses.append(record["instant"])
    assert len(misses) >= 5, f"the correction separates only {len(misses)} of 20 records: {misses}"
