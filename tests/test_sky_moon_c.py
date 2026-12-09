"""Checks for the C Moon in src/sky/moon.c.

The Moon is the second body the library computes from a series, and the first with a
phase, so what has to hold is the committed vector contract and the porting contract:

* src/sky/moon.c compiles warning-free with the library's own flags
  (`-std=c99 -Wall -Wextra -Werror -O2`) against nothing but <math.h> and
  src/sky/sky.h, and calls no libc trig of its own: every sine, cosine, atan2 and
  square root it uses is a coords.c sky_ wrapper;
* tests/c/moon_main.c puts the truncated Meeus ch. 47 series (the 34-row LUNAR_TERMS
  table) on the committed frame at Beacon and on the arctic and antarctic cross-check
  sites, inside the bands tests/vectors/model_outputs.json commits (7e-4 h of RA,
  1e-2 degrees of dec/altitude/azimuth/parallax/phase angle, 3e-3 day of age,
  1e-3 of illuminated fraction, 1e-5 relative of distance);
* the distance is the horizontal parallax inverted against the Earth's equatorial
  radius, and the phase is the Sun-Moon elongation read as a difference of longitudes,
  so the committed phase angle, illuminated fraction, age and the categorical phase
  name are this file's;
* every constant, every coefficient list and every term row src/sky/moon.c transcribes
  is the one skymodel.moon writes, in declaration order, and every double declaration
  says why it stays double (docs/ACCURACY.md "The float32 / double porting contract").

Run with `python3 -m pytest -q tests/test_sky_moon_c.py` or as part of `make test`.
Only the host compiler is used: `make test` stays host-only, and `make cross` is where
the MIPS toolchain is proven.
"""

import json
import math
import re
import shutil
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"

if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from skymodel import coordinates, moon, sun, timeutils  # noqa: E402

TESTS = ROOT / "tests"
if str(TESTS) not in sys.path:
    sys.path.insert(0, str(TESTS))
# The folded N64P-8 phase mode lives in tests/c/render_main.c; its builder,
# runner, the committed phase instants and the bright-limb side derivation are
# the render gate's, imported here so the harness is built once, the instants
# cannot drift between the two gates, and the side derivation is not restated.
# Specific names only, so importing the gate does not re-collect its tests.
from test_render_starfield_c import (  # noqa: E402, F401
    MOON_INSTANT_ORDER,
    MOON_PHASE_INSTANTS,
    _moon_phase_side,
    _run_render_mode,
    render_modes_harness,
)

MOON_C = ROOT / "src" / "sky" / "moon.c"
TEST_MAIN_C = ROOT / "tests" / "c" / "moon_main.c"
VECTORS_HEADER = ROOT / "tests" / "vectors" / "sky_vectors.h"
MODEL_OUTPUTS_JSON = ROOT / "tests" / "vectors" / "model_outputs.json"

HOST_CFLAGS = ("-std=c99", "-Wall", "-Wextra", "-Werror", "-O2")

REFERENCE_INSTANT = "2026-11-29T03:00:00Z"

# The scalar constants src/sky/moon.c transcribes, as (C macro, skymodel.moon name).
TRANSCRIBED_CONSTANTS: tuple[tuple[str, str], ...] = (
    ("SKY_MOON_EARTH_EQUATORIAL_RADIUS_KM", "EARTH_EQUATORIAL_RADIUS_KM"),
    ("SKY_MOON_MEAN_PARALLAX_DEGREES", "MEAN_PARALLAX_DEGREES"),
    ("SKY_MOON_SYNODIC_MONTH_DAYS", "SYNODIC_MONTH_DAYS"),
    ("SKY_MOON_SECTOR_DEGREES", "_SECTOR_DEGREES"),
)

# The coefficient lists, as (C array name, skymodel.moon tuple name).
COEFFICIENT_ARRAYS: tuple[tuple[str, str], ...] = (
    ("SKY_MOON_MEAN_LONGITUDE_DEGREES", "_MEAN_LONGITUDE"),
    ("SKY_MOON_MEAN_ELONGATION_DEGREES", "_MEAN_ELONGATION"),
    ("SKY_MOON_ARGUMENT_OF_LATITUDE_DEGREES", "_ARGUMENT_OF_LATITUDE"),
    ("SKY_MOON_SUN_MEAN_ANOMALY_DEGREES", "_SUN_MEAN_ANOMALY"),
    ("SKY_MOON_MOON_MEAN_ANOMALY_DEGREES", "_MOON_MEAN_ANOMALY"),
)

# The worst lines tests/c/moon_main.c prints, as (printed field, banded field name).
WORST_FIELDS: dict[str, str] = {
    "ra": "moon.ra_hours",
    "dec": "moon.dec_degrees",
    "altitude": "moon.altitude_degrees",
    "azimuth": "moon.azimuth_degrees",
    "parallax": "moon.parallax_degrees",
    "distance": "moon.distance_km",
    "phase_angle": "moon.phase_angle_degrees",
    "illuminated": "moon.illuminated_fraction",
    "age": "moon.age_days",
}

# The phase fields are site-independent, so only Beacon commits them.
BEACON_FIELDS = set(WORST_FIELDS)
CROSS_CHECK_FIELDS = BEACON_FIELDS - {"phase_angle", "illuminated", "age"}
SITE_FIELD_COUNTS = {"beacon": len(BEACON_FIELDS), "arctic": len(CROSS_CHECK_FIELDS),
                     "antarctic": len(CROSS_CHECK_FIELDS)}

# The trig the library keeps inside coords.c's wrappers: moon.c must not call any of
# them, which is what keeps the single-precision promise reviewable in one place.
TRIG_CALL = re.compile(
    r"\b(sinf|cosf|atan2f|asinf|acosf|tanf|sqrtf|sin|cos|atan2|asin|acos|tan|sqrt)\("
)
SKY_WRAPPER_CALL = re.compile(r"\bsky_(sinf|cosf|atan2f|asinf|sqrtf)\(")

# The reasons docs/ACCURACY.md allows a double for here: the centuries the T series
# are evaluated in, the 2.4e5-degree series values they fold, and the wrap of a series
# value before the float32 store.
DOUBLE_REASONS = re.compile(r"1e-12|\bT\b|centuries|series value|wrap")
DOUBLE_DECLARATION = re.compile(r"^\s*(?:static\s+)?(?:const\s+)?double\s")

# The lines tests/c/moon_main.c prints for the Python gate to pin.
WORST_LINE = re.compile(r"^worst (\w+) moon (\w+) delta (-?[0-9.eE+-]+) ", re.MULTILINE)
REFERENCE_LINE = re.compile(
    r"^reference (\S+) ra (-?[0-9.]+) dec (-?[0-9.]+) altitude (-?[0-9.]+) azimuth (-?[0-9.]+) "
    r"distance (-?[0-9.]+) illuminated (-?[0-9.]+) phase (-?[0-9.]+) age (-?[0-9.]+) "
    r"parallax (-?[0-9.]+) phase_name (.+)$",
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
    bands.update(document["tolerances_days"])
    bands.update(document["tolerances_unitless"])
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
        # Each value is a number or a Meeus reciprocal expression like 1.0 / 538841.0,
        # so it is evaluated, not read as a bare float.
        tables[name] = [float(eval(value.strip())) for value in body.split(",") if value.strip()]
    return tables


def _lunar_terms(text: str) -> list[tuple[int, ...]]:
    """The SKY_LUNAR_TERMS table, as ordered (D, M, M', F, longitude, latitude,
    parallax) rows, in declaration order."""
    body = _strip_comments(text)
    match = re.search(
        r"static const struct lunar_term (\w+)\[\d+\] = \{(.*?)\};", body, re.DOTALL
    )
    assert match is not None, "src/sky/moon.c has no SKY_LUNAR_TERMS table"
    rows = re.findall(
        r"\{\s*(-?\d+)\s*,\s*(-?\d+)\s*,\s*(-?\d+)\s*,\s*(-?\d+)\s*,\s*(-?\d+)\s*,\s*(-?\d+)\s*,"
        r"\s*(-?\d+)\s*\}",
        match.group(2),
    )
    return [tuple(int(value) for value in row) for row in rows]


def _phase_names(text: str) -> list[str]:
    """The SKY_MOON_PHASE_NAMES table, as ordered strings."""
    match = re.search(r"SKY_MOON_PHASE_NAMES\[\d+\] = \{(.*?)\};", _strip_comments(text), re.DOTALL)
    assert match is not None, "src/sky/moon.c has no SKY_MOON_PHASE_NAMES table"
    return re.findall(r'"([^"]+)"', match.group(1))


@pytest.fixture(scope="session")
def moon_vectors(tmp_path_factory: pytest.TempPathFactory) -> str:
    """Build and run tests/c/moon_main.c once per session.

    It is linked against src/sky/moon.c and the four files the Moon sits on (sun.c,
    whose apparent place moon.c recovers a longitude from for the phase angle;
    coords.c for the ecliptic rotation and the horizon; time.c for the frame;
    observer.c for Beacon), so the check is the whole library path the renderer takes.
    Returns the program's stdout; the assertion carries both streams, so a vector miss
    prints the instant, field, committed value, computed value and band rather than
    only a nonzero exit code.
    """
    build = tmp_path_factory.mktemp("sky_moon")
    object_names = ("moon", "sun", "coords", "time", "observer", "main")
    objects = [build / f"{name}.o" for name in object_names]
    for source, object_file in zip(
        (MOON_C, ROOT / "src" / "sky" / "sun.c", ROOT / "src" / "sky" / "coords.c",
         ROOT / "src" / "sky" / "time.c", ROOT / "src" / "sky" / "observer.c", TEST_MAIN_C),
        objects,
        strict=True,
    ):
        _compile(build, source, object_file)

    executable = build / "moon_main"
    link = subprocess.run(
        [_compiler(), *HOST_CFLAGS, "-o", str(executable), *[str(o) for o in objects], "-lm"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert link.returncode == 0, f"linking the moon test failed:\n{link.stdout}{link.stderr}"
    run = subprocess.run([str(executable)], capture_output=True, text=True, check=False, cwd=ROOT)
    assert run.returncode == 0, f"the moon vectors failed:\n{run.stdout}\n{run.stderr}"
    return run.stdout


def _worst_lines(stdout: str) -> list[tuple[str, str, float]]:
    """Every `worst <site> moon <field> delta <value>` line as (site, field, value)."""
    found = []
    for line in stdout.splitlines():
        match = WORST_LINE.match(line)
        if match is not None:
            found.append((match.group(1), match.group(2), float(match.group(3))))
    return found


def test_moon_c_compiles_warning_free_with_the_library_flags(tmp_path: Path) -> None:
    """The acceptance gate: src/sky/moon.c alone, -std=c99 -Wall -Wextra -Werror -O2."""
    assert MOON_C.is_file(), "src/sky/moon.c does not exist"
    _compile(tmp_path, MOON_C, tmp_path / "moon.o")


def test_moon_c_reaches_only_math_and_the_public_header() -> None:
    """The Moon is portable C on the library's own primitives: no allocator, no ROM API."""
    text = MOON_C.read_text(encoding="utf-8")
    includes = re.findall(r'^\s*#include\s+[<"]([^">]+)[">]', text, re.MULTILINE)
    assert includes == ["math.h", "sky.h"], includes
    code = _strip_comments(text)
    for forbidden in ("malloc", "calloc", "realloc", "free(", "alloca", "stdlib", "string.h",
                      "stdio", "printf", "dragon.h", "n64", "time.h"):
        assert forbidden not in code, f"src/sky/moon.c uses {forbidden}"


def test_moon_c_calls_no_libc_trig_of_its_own() -> None:
    """Every sine, cosine and atan2 in the Moon series is a coords.c wrapper, so the
    single-precision promise (docs/ACCURACY.md) stays reviewable in one file."""
    code = _strip_comments(MOON_C.read_text(encoding="utf-8"))
    direct = sorted(set(TRIG_CALL.findall(code)))
    assert not direct, f"src/sky/moon.c calls libm directly: {direct}"
    used = set(SKY_WRAPPER_CALL.findall(code))
    assert {"sinf", "cosf", "atan2f"} <= used, (
        f"the Moon series uses no sky_ wrapper: {sorted(used)}"
    )


def test_moon_c_constants_are_the_moon_module_values() -> None:
    """No constant is invented or re-derived: each is the number skymodel.moon writes.

    Exact comparison for the scalars and the coefficient tables; the synodic month is
    the module's own expression (a derived value, not a remembered one), so it is
    evaluated rather than read as a literal.
    """
    text = MOON_C.read_text(encoding="utf-8")
    defined = _defines(text)
    for macro, python_name in TRANSCRIBED_CONSTANTS:
        assert macro in defined, f"src/sky/moon.c does not define {macro}"
        expected = getattr(moon, python_name)
        assert float(eval(defined[macro].rstrip("fF"))) == pytest.approx(expected), (
            f"{macro} is {defined[macro]}, moon.{python_name} is {expected!r}"
        )

    turn = defined["SKY_MOON_DEGREES_PER_TURN"]
    assert float(turn) == 360.0, turn

    tables = _arrays(text)
    for name, tuple_name in COEFFICIENT_ARRAYS:
        assert name in tables, f"src/sky/moon.c has no coefficient table {name}"
        expected = list(getattr(moon, tuple_name))
        assert tables[name] == expected, (
            f"{name} is {tables[name]}, moon.{tuple_name} is {expected}"
        )

    accounted = {macro for macro, _ in TRANSCRIBED_CONSTANTS} | {"SKY_MOON_DEGREES_PER_TURN"}
    extra = sorted(set(defined) - accounted)
    assert not extra, f"src/sky/moon.c defines unaccounted constants: {extra}"


def test_moon_c_lunar_term_table_is_the_moon_module_table() -> None:
    """The 34 Meeus ch. 47 rows are transcribed in order, every coefficient exact.

    skymodel.moon.LUNAR_TERMS is the committed table; a dropped, reordered or retyped
    term is a different sky, so the whole table is compared as ordered rows.
    """
    rows = _lunar_terms(MOON_C.read_text(encoding="utf-8"))
    assert len(rows) == 34, f"src/sky/moon.c transcribes {len(rows)} lunar rows, not 34"
    assert rows == [tuple(row) for row in moon.LUNAR_TERMS], "the SKY_LUNAR_TERMS table differs"


def test_moon_c_phase_names_are_the_moon_module_names() -> None:
    """The eight phase strings are skymodel.moon.PHASE_NAMES, in sector order."""
    names = _phase_names(MOON_C.read_text(encoding="utf-8"))
    assert names == list(moon.PHASE_NAMES), f"SKY_MOON_PHASE_NAMES is {names}"


def test_every_double_declaration_names_its_reason() -> None:
    """The porting contract, line by line: each double says why it is a double."""
    declarations = 0
    for line in MOON_C.read_text(encoding="utf-8").splitlines():
        code, comment = _split_comment(line)
        if not DOUBLE_DECLARATION.match(code):
            continue
        declarations += 1
        assert comment, f"no inline reason on: {line}"
        assert DOUBLE_REASONS.search(comment), f"the comment names no allowed reason: {line}"
    assert declarations >= 8, f"only {declarations} double declarations found"


def test_vector_header_declares_the_moon_arrays_the_test_reads() -> None:
    """The C test compares against committed arrays, not literals it restates."""
    header = VECTORS_HEADER.read_text(encoding="utf-8")
    for array in (
        "SKY_MOON_RA_HOURS[20]",
        "SKY_MOON_DEC_DEGREES[20]",
        "SKY_MOON_DISTANCE_KM[20]",
        "SKY_MOON_PHASE_ANGLE_DEGREES[20]",
        "SKY_MOON_ILLUMINATED_FRACTION[20]",
        "SKY_MOON_AGE_DAYS[20]",
        "SKY_MOON_PARALLAX_DEGREES[20]",
        "SKY_SITE_XCHECK_ARCTIC_MOON_AZIMUTH_DEGREES[20]",
        "SKY_SITE_XCHECK_ANTARCTIC_MOON_ALTITUDE_DEGREES[20]",
    ):
        assert array in header, array


def test_moon_vectors_match_the_committed_bands(moon_vectors: str) -> None:
    """All 20 instants at Beacon, the arctic and the antarctic site, inside the bands.

    Beacon carries the phase family (phase angle, illuminated fraction, age); the
    cross-check sites carry only place, distance and parallax, since the phase is
    site-independent.  The bands are the ones tests/vectors/model_outputs.json commits,
    read from that file rather than restated here, so tightening or loosening one is a
    single-source change.  Distance is compared relatively, as the band's unit says.
    """
    bands = _bands()
    worst = _worst_lines(moon_vectors)

    per_site: dict[str, list[tuple[str, float]]] = {}
    for site, field, delta in worst:
        assert site in SITE_FIELD_COUNTS, f"unknown site in the moon test output: {site}"
        assert field in WORST_FIELDS, f"unknown moon field in the moon test output: {field}"
        per_site.setdefault(site, []).append((field, delta))

    assert sum(len(rows) for rows in per_site.values()) == sum(SITE_FIELD_COUNTS.values()), (
        f"the moon test compared {len(worst)} field families, not "
        f"{sum(SITE_FIELD_COUNTS.values())}: {worst}"
    )
    for site, rows in per_site.items():
        allowed = BEACON_FIELDS if site == "beacon" else CROSS_CHECK_FIELDS
        assert {field for field, _ in rows} == allowed, f"{site} reports {sorted(rows)}"
        for field, delta in rows:
            band = bands[WORST_FIELDS[field]]
            assert delta <= band, f"{site} moon {field} delta {delta} is outside the band {band}"


def test_the_reference_instant_matches_the_committed_model_output(moon_vectors: str) -> None:
    """The instant the tickets render at, checked against model_outputs.json.

    tests/vectors/model_outputs.json is the record Skyfield produced, so this is the
    Moon the whole library is calibrated to rather than a restatement of what
    src/sky/moon.c computed.  The categorical phase name is compared exactly, the
    distance relatively, the rest against their bands.
    """
    bands = _bands()
    printed = REFERENCE_LINE.search(moon_vectors)
    assert printed is not None, f"the moon test printed no reference line:\n{moon_vectors}"

    instant = printed.group(1)
    assert instant == REFERENCE_INSTANT, (instant, REFERENCE_INSTANT)

    record = next(r for r in _records() if r["instant"] == REFERENCE_INSTANT)["moon"]
    ra, dec, altitude, azimuth, distance, illuminated, phase, age, parallax, name = (
        printed.group(i) for i in range(2, 12)
    )

    assert float(ra) == pytest.approx(record["ra_hours"], abs=bands["moon.ra_hours"])
    assert float(dec) == pytest.approx(record["dec_degrees"], abs=bands["moon.dec_degrees"])
    assert float(altitude) == pytest.approx(
        record["altitude_degrees"], abs=bands["moon.altitude_degrees"]
    )
    assert float(azimuth) == pytest.approx(
        record["azimuth_degrees"], abs=bands["moon.azimuth_degrees"]
    )
    assert float(parallax) == pytest.approx(
        record["parallax_degrees"], abs=bands["moon.parallax_degrees"]
    )
    assert float(phase) == pytest.approx(
        record["phase_angle_degrees"], abs=bands["moon.phase_angle_degrees"]
    )
    assert float(age) == pytest.approx(record["age_days"], abs=bands["moon.age_days"])
    assert float(illuminated) == pytest.approx(
        record["illuminated_fraction"], abs=bands["moon.illuminated_fraction"]
    )
    relative_band = record["distance_km"] * bands["moon.distance_km"]
    assert abs(float(distance) - record["distance_km"]) <= relative_band
    assert name == record["phase_name"], (name, record["phase_name"])


# ---------------------------------------------------------------------------
# The folded N64P-8 phase mode: the moon phase chain at the committed instants
# ---------------------------------------------------------------------------
#
# tests/c/render_main.c carries the moon half of the N64P-8 final acceptance
# fold as an argv emitter mode beside its 24 fixed section modes: phase takes
# the committed instants on the command line, builds each through the C sky
# chain and prints the fraction and the Sun and Moon places in the format the
# folded acceptance gate used, a malformed workload exiting 2 with the problem
# named on stderr.  The rows are held here against the Python sky model inside
# the bands tests/vectors/model_outputs.json commits, so the deleted
# tests/c/n64p8_final_main.c gate's EPIC-4 phase check has a home in the
# feature file that owns the moon phase code under test.

# The committed instants (MOON_PHASE_INSTANTS, MOON_INSTANT_ORDER) and the
# bright-limb side derivation (_moon_phase_side) are imported above: the three
# instants are the ROM's fixed instant and the two committed principal-phase
# instants, a half phase apart, so the right/left pair witnesses the side
# derivation against the position angle, not against itself.

#: The folded phase mode's row shape, as the gate pins it.
_PHASE_ROW_RE = re.compile(
    r"^ph i=(\d+) f=([0-9.eE+-]+) sun_ra=([0-9.eE+-]+) sun_dec=([0-9.eE+-]+) "
    r"moon_ra=([0-9.eE+-]+) moon_dec=([0-9.eE+-]+)$",
    re.MULTILINE,
)


def _python_jd(instant: tuple[int, int, int, int, int, int]) -> float:
    return timeutils.julian_date_from_utc(datetime(*instant, tzinfo=UTC))


def _moon_phase_side_from_places(sun_ra: float, sun_dec: float,
                                 moon_ra: float, moon_dec: float) -> int:
    """The same side derivation from places a caller already holds."""
    sun_vector = coordinates.unit_vector(sun_ra, sun_dec)
    moon_vector = coordinates.unit_vector(moon_ra, moon_dec)
    east = (moon_vector[0] * sun_vector[1] - moon_vector[1] * sun_vector[0]) / math.cos(
        math.radians(moon_dec)
    )
    return 1 if east < 0.0 else 0


def test_the_phase_chain_matches_the_python_moon_at_the_committed_instants(
    render_modes_harness: Path,  # noqa: F811
) -> None:
    """At the three committed instants the C sky chain's Moon state matches
    the Python moon model inside the committed bands -- the illuminated
    fraction within moon.illuminated_fraction (1e-3), the Sun place within
    sun.ra_hours/sun.dec_degrees and the Moon place within
    moon.ra_hours/moon.dec_degrees -- and the bright-limb side derived from
    the position angle agrees whether it is derived from the Python places
    or from the C ones: the waxing quarter lights the right limb, the waning
    quarter the left, and the pair witnesses the derivation against the
    position angle, not against itself.  The folded acceptance gate's EPIC-4
    phase check."""
    bands = {
        "f": 0.001,
        "sun_ra": 0.0004,
        "sun_dec": 0.005,
        "moon_ra": 0.0007,
        "moon_dec": 0.01,
    }
    instants = [MOON_PHASE_INSTANTS[name] for name in MOON_INSTANT_ORDER]
    args: list[str] = [str(len(instants))]
    for instant in instants:
        args.extend(str(value) for value in instant)
    out = _run_render_mode(render_modes_harness, "phase", *args)
    rows = list(_PHASE_ROW_RE.finditer(out))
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

        side_from_python = _moon_phase_side(jd)
        side_from_c = _moon_phase_side_from_places(*got_sun, *got_moon)
        assert side_from_python == side_from_c, (
            f"{instant}: the side from the Python places {side_from_python} "
            f"differs from the side from the C places {side_from_c}"
        )
        sides[name] = side_from_python

    assert sides["waxquarter"] == 1, "the waxing quarter does not light the right limb"
    assert sides["wanquarter"] == 0, "the waning quarter does not light the left limb"


def test_the_phase_mode_refuses_a_malformed_row_and_a_size_mismatch(
    render_modes_harness: Path,  # noqa: F811
) -> None:
    """The phase mode fails loudly instead of printing a plausible walk: a
    field that is not a number and a workload whose size does not match its
    count each exit 2 and name the problem on stderr, so the sweep above
    cannot pass on a harness that silently dropped its input."""
    malformed = subprocess.run(
        [str(render_modes_harness), "phase", "1", "2026", "not-a-number", "29",
         "3", "0", "0"],
        capture_output=True, text=True, check=False,
    )
    assert malformed.returncode == 2, malformed.stdout + malformed.stderr
    assert "malformed" in malformed.stderr

    short = subprocess.run(
        [str(render_modes_harness), "phase", "2", "2026", "11", "29", "3", "0", "0"],
        capture_output=True, text=True, check=False,
    )
    assert short.returncode == 2, short.stdout + short.stderr
    assert "mismatch" in short.stderr
