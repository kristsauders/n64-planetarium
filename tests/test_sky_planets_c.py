"""Checks for the C planets layer in src/sky/planets.c.

The planets are the table-driven half of the library: a committed Keplerian element
table, one float32 Kepler solve and one orbital-plane rotation per body, a geocentric
subtraction of the Earth, the J2000-obliquity turn and precession to the place of date.
What has to hold is the committed vector contract and the porting contract, not
anything new:

* src/sky/planets.c compiles warning-free with the library's own flags
  (`-std=c99 -Wall -Wextra -Werror -O2`) against nothing but <assert.h> and
  src/sky/sky.h, and calls no libc trig of its own: every sine, cosine, arctangent,
  arcsine and square root is a coords.c sky_ wrapper;
* the eight constants and the nine-body element table it transcribes are the ones
  skymodel.planets writes, in BODY_NAMES / ELEMENT_ORDER, and every double says why
  it stays double (docs/ACCURACY.md "The float32 / double porting contract");
* tests/c/planets_main.c puts every body at every instant at Beacon and at the
  arctic and antarctic cross-check sites inside the bands tests/vectors/
  model_outputs.json commits (4e-3 h of RA, 5e-2 degrees of dec/altitude/azimuth,
  1e-4 relative of distance), comparing each body against the column SKY_PLANET_INDEX
  points at so an index mix-up fails against a real number;
* the Kepler solve converges inside the iteration cap at the convergence bound for
  all 20 instants x 8 bodies, with the worst iteration count and residual reported as
  labelled diagnostics rather than passed silently;
* an instant outside ELEMENT_WINDOW_JD is refused: the harness only ever compares
  instants inside the window, and the library aborts on an out-of-window call.

Run with `python3 -m pytest -q tests/test_sky_planets_c.py` or as part of `make test`.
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

PLANETS_C = ROOT / "src" / "sky" / "planets.c"
TEST_MAIN_C = ROOT / "tests" / "c" / "planets_main.c"
VECTORS_HEADER = ROOT / "tests" / "vectors" / "sky_vectors.h"
MODEL_OUTPUTS_JSON = ROOT / "tests" / "vectors" / "model_outputs.json"

HOST_CFLAGS = ("-std=c99", "-Wall", "-Wextra", "-Werror", "-O2")

REFERENCE_INSTANT = "2000-01-01T12:00:00Z"

# The bodies the eight public planet names cover, and the table bodies including Earth.
PLANET_NAMES = ("mercury", "venus", "mars", "jupiter", "saturn", "uranus", "neptune", "pluto")
BODY_NAMES = (
    "mercury",
    "venus",
    "earth",
    "mars",
    "jupiter",
    "saturn",
    "uranus",
    "neptune",
    "pluto",
)
ELEMENT_ORDER = (
    "semi_major_axis_au",
    "eccentricity",
    "inclination_degrees",
    "mean_longitude_degrees",
    "longitude_of_perihelion_degrees",
    "longitude_of_ascending_node_degrees",
)

# The scalar constants src/sky/planets.c transcribes, as (C macro, (module, name)).
TRANSCRIBED_CONSTANTS: tuple[tuple[str, tuple[str, str]], ...] = (
    ("SKY_PLANET_MU_SUN_AU3_PER_DAY2", ("planets", "MU_SUN_AU3_PER_DAY2")),
    ("SKY_PLANET_KEPLER_CONVERGENCE_RADIANS", ("planets", "KEPLER_CONVERGENCE_RADIANS")),
    ("SKY_PLANET_OBLIQUITY_AT_J2000_DEGREES", ("coordinates", "OBLIQUITY_AT_J2000_DEGREES")),
    ("SKY_PLANET_DEGREES_PER_HOUR", ("coordinates", "DEGREES_PER_HOUR")),
)

# The element-line macros, checked against the window bounds and the ELEMENT_ORDER slots.
ELEMENT_LINE_MACROS: tuple[tuple[str, int], ...] = (
    ("SKY_PLANET_SEMI_MAJOR_AXIS", 0),
    ("SKY_PLANET_ECCENTRICITY", 1),
    ("SKY_PLANET_INCLINATION", 2),
    ("SKY_PLANET_MEAN_LONGITUDE", 3),
    ("SKY_PLANET_LONGITUDE_OF_PERIHELION", 4),
    ("SKY_PLANET_LONGITUDE_OF_NODE", 5),
)

# The bookkeeping macros the file is allowed to define on top of the constants.
BOOKKEEPING_MACROS = frozenset(
    {
        "SKY_PLANET_BODY_COUNT",
        "SKY_PLANET_ELEMENT_COUNT",
        "SKY_PLANET_ELEMENT_WINDOW_START_JD",
        "SKY_PLANET_ELEMENT_WINDOW_END_JD",
        "SKY_PLANET_KEPLER_MAX_ITERATIONS",
        *(macro for macro, _ in ELEMENT_LINE_MACROS),
    }
)

# The worst lines tests/c/planets_main.c prints, as (printed field, banded field name).
WORST_FIELDS: tuple[tuple[str, str], ...] = (
    ("ra", "planets.ra_hours"),
    ("dec", "planets.dec_degrees"),
    ("altitude", "planets.altitude_degrees"),
    ("azimuth", "planets.azimuth_degrees"),
    ("distance", "planets.distance_au"),
)

SITES = ("beacon", "arctic", "antarctic")

TRIG_CALL = re.compile(
    r"\b(sinf|cosf|atan2f|asinf|acosf|tanf|sqrtf|sin|cos|atan2|asin|acos|tan|sqrt)\("
)
SKY_WRAPPER_CALL = re.compile(r"\bsky_(sinf|cosf|atan2f|asinf|sqrtf)\(")

# The reasons docs/ACCURACY.md allows a double for here: T and the element lines it
# carries, the Julian date spacing, and the wrap of a value before the float32 store.
DOUBLE_REASONS = re.compile(r"1e-12|\bT\b|centuries|JD spacing|Julian|wrap")
DOUBLE_DECLARATION = re.compile(r"^\s*(?:static\s+)?(?:const\s+)?double\s")

# The lines tests/c/planets_main.c prints for the Python gate to pin.
WORST_LINE = re.compile(r"^worst (\w+) planets (\w+) delta (-?[0-9.eE+-]+) ", re.MULTILINE)
WINDOW_LINE = re.compile(r"^element window guard: (\d+) committed instants inside", re.MULTILINE)
REFERENCE_LINE = re.compile(
    r"^reference (\S+) (\w+) ra (-?[0-9.]+) dec (-?[0-9.]+) altitude (-?[0-9.]+) "
    r"azimuth (-?[0-9.]+) distance (-?[0-9.]+)$",
    re.MULTILINE,
)

# A frame outside ELEMENT_WINDOW_JD must abort the library, not extrapolate a fitted line.
WINDOW_PROBE_C = """
#include "src/sky/sky.h"

int main(void) {
    struct sky_time frame;
    frame.jd = 2470807.5; /* past ELEMENT_WINDOW_END_JD: outside the fitted window */
    frame.t_centuries = 0.5;
    frame.gmst_hours = 0.0f;
    frame.lst_hours = 0.0f;
    struct sky_radec place = sky_planet_geocentric_radec("mars", &frame);
    (void)place;
    return 0; /* the window invariant aborts before this is reached */
}
"""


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


def _link(build: Path, name: str, objects: list[Path]) -> Path:
    executable = build / name
    link = subprocess.run(
        [_compiler(), *HOST_CFLAGS, "-o", str(executable), *[str(o) for o in objects], "-lm"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert link.returncode == 0, f"linking {name} failed:\n{link.stdout}{link.stderr}"
    return executable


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


def _element_table(text: str) -> dict[str, list[tuple[float, float]]]:
    """The SKY_PLANET_ELEMENTS rows as {body: [(value, rate) x 6]}, declaration order."""
    pattern = re.compile(r"\{\s*/\*\s*(\w+)\s*\*/((?:\s*\{[^{}]*\},?)+)\s*\}")
    pair = re.compile(r"\{\s*([0-9.eE+-]+)\s*,\s*([0-9.eE+-]+)\s*\}")
    rows: dict[str, list[tuple[float, float]]] = {}
    for name, body in pattern.findall(text):
        rows[name] = [(float(a), float(b)) for a, b in pair.findall(body)]
    return rows


@pytest.fixture(scope="session")
def planets_vectors(tmp_path_factory: pytest.TempPathFactory) -> str:
    """Build and run tests/c/planets_main.c once per session.

    It is linked against src/sky/planets.c and the three files the planets sit on
    (coords.c for the orbital rotation, the J2000 obliquity turn, precession and the
    horizon; time.c for the frame; observer.c for Beacon), so the check is the whole
    library path the renderer takes.  Returns the program's stdout; the assertion
    carries both streams, so a vector miss prints the instant, body, field, committed
    value, computed value and band instead of only a nonzero exit code.
    """
    build = tmp_path_factory.mktemp("sky_planets")
    objects = [build / f"{n}.o" for n in ("planets", "coords", "time", "observer", "main")]
    for source, object_file in zip(
        (PLANETS_C, ROOT / "src" / "sky" / "coords.c", ROOT / "src" / "sky" / "time.c",
         ROOT / "src" / "sky" / "observer.c", TEST_MAIN_C),
        objects,
        strict=True,
    ):
        _compile(build, source, object_file)

    executable = _link(build, "planets_main", objects)
    run = subprocess.run([str(executable)], capture_output=True, text=True, check=False, cwd=ROOT)
    assert run.returncode == 0, f"the planets vectors failed:\n{run.stdout}\n{run.stderr}"
    return run.stdout


def _worst_lines(stdout: str) -> list[tuple[str, str, float]]:
    found = []
    for line in stdout.splitlines():
        match = WORST_LINE.match(line)
        if match is not None:
            found.append((match.group(1), match.group(2), float(match.group(3))))
    return found


def _reference_lines(stdout: str) -> dict[str, tuple[float, float, float, float, float]]:
    found: dict[str, tuple[float, float, float, float, float]] = {}
    for line in stdout.splitlines():
        match = REFERENCE_LINE.match(line)
        if match is not None and match.group(1) == REFERENCE_INSTANT:
            found[match.group(2)] = tuple(float(match.group(i)) for i in range(3, 8))
    return found


def test_planets_c_compiles_warning_free_with_the_library_flags(tmp_path: Path) -> None:
    """The acceptance gate: src/sky/planets.c alone, -std=c99 -Wall -Wextra -Werror -O2."""
    assert PLANETS_C.is_file(), "src/sky/planets.c does not exist"
    _compile(tmp_path, PLANETS_C, tmp_path / "planets.o")


def test_planets_c_reaches_only_the_public_header_and_assert() -> None:
    """Portable C on the library's own primitives: no allocator, no ROM API, no printf."""
    text = PLANETS_C.read_text(encoding="utf-8")
    includes = re.findall(r'^\s*#include\s+[<"]([^">]+)[">]', text, re.MULTILINE)
    assert includes == ["assert.h", "sky.h"], includes
    code = _strip_comments(text)
    for forbidden in ("malloc", "calloc", "realloc", "free(", "alloca", "stdlib", "string.h",
                      "stdio", "printf", "dragon.h", "n64", "time.h", "math.h"):
        assert forbidden not in code, f"src/sky/planets.c uses {forbidden}"


def test_planets_c_calls_no_libc_trig_of_its_own() -> None:
    """Every trig and square root in the planets path is a coords.c wrapper, so the
    single-precision promise (docs/ACCURACY.md) stays reviewable in one file."""
    code = _strip_comments(PLANETS_C.read_text(encoding="utf-8"))
    direct = sorted(set(TRIG_CALL.findall(code)))
    assert not direct, f"src/sky/planets.c calls libm directly: {direct}"
    used = set(SKY_WRAPPER_CALL.findall(code))
    assert {"sinf", "cosf", "atan2f", "asinf", "sqrtf"} <= used, (
        f"src/sky/planets.c is missing a sky_ wrapper it needs: {sorted(used)}"
    )


def test_planets_c_constants_are_the_planets_module_values() -> None:
    """No constant is invented or re-derived: each is the number skymodel writes."""
    from skymodel import coordinates, planets

    text = PLANETS_C.read_text(encoding="utf-8")
    defined = _defines(text)
    modules = {"planets": planets, "coordinates": coordinates}

    for macro, (module_name, python_name) in TRANSCRIBED_CONSTANTS:
        assert macro in defined, f"src/sky/planets.c does not define {macro}"
        expected = getattr(modules[module_name], python_name)
        assert float(defined[macro].rstrip("fF")) == expected, (
            f"{macro} is {defined[macro]}, {module_name}.{python_name} is {expected!r}"
        )

    start, stop = planets.ELEMENT_WINDOW_JD
    assert float(defined["SKY_PLANET_ELEMENT_WINDOW_START_JD"]) == start, defined[
        "SKY_PLANET_ELEMENT_WINDOW_START_JD"
    ]
    assert float(defined["SKY_PLANET_ELEMENT_WINDOW_END_JD"]) == stop, defined[
        "SKY_PLANET_ELEMENT_WINDOW_END_JD"
    ]
    assert int(defined["SKY_PLANET_KEPLER_MAX_ITERATIONS"]) == planets.KEPLER_MAX_ITERATIONS

    assert int(defined["SKY_PLANET_BODY_COUNT"]) == len(BODY_NAMES)
    assert int(defined["SKY_PLANET_ELEMENT_COUNT"]) == len(ELEMENT_ORDER)
    for macro, index in ELEMENT_LINE_MACROS:
        assert int(defined[macro]) == index, f"{macro} is not ELEMENT_ORDER[{index}]"

    accounted = {macro for macro, _ in TRANSCRIBED_CONSTANTS} | BOOKKEEPING_MACROS
    extra = sorted(set(defined) - accounted)
    assert not extra, f"src/sky/planets.c defines unaccounted constants: {extra}"


def test_planets_c_element_table_is_the_planets_module_table() -> None:
    """The nine-body element table is KEPLERIAN_ELEMENTS verbatim, in BODY_NAMES order."""
    from skymodel import planets

    rows = _element_table(PLANETS_C.read_text(encoding="utf-8"))
    assert set(rows) == set(BODY_NAMES), f"table bodies: {sorted(rows)}"

    for name in planets.BODY_NAMES:
        assert name in rows, f"src/sky/planets.c has no element row for {name}"
        assert len(rows[name]) == len(ELEMENT_ORDER), f"{name} has {len(rows[name])} slots"
        assert rows[name] == [tuple(pair) for pair in planets.KEPLERIAN_ELEMENTS[name]], (
            f"{name} is {rows[name]}, planets.KEPLERIAN_ELEMENTS[{name}] is "
            f"{list(planets.KEPLERIAN_ELEMENTS[name])}"
        )


def test_every_double_declaration_names_its_reason() -> None:
    """The porting contract, line by line: each double says why it is a double."""
    declarations = 0
    for line in PLANETS_C.read_text(encoding="utf-8").splitlines():
        code, comment = _split_comment(line)
        if not DOUBLE_DECLARATION.match(code):
            continue
        declarations += 1
        assert comment, f"no inline reason on: {line}"
        assert DOUBLE_REASONS.search(comment), f"the comment names no allowed reason: {line}"
    assert declarations >= 6, f"only {declarations} double declarations found"


def test_vector_header_declares_the_planet_arrays_the_test_reads() -> None:
    """The C test compares against committed arrays, not literals it restates."""
    header = VECTORS_HEADER.read_text(encoding="utf-8")
    for array in (
        "SKY_PLANETS_RA_HOURS[160]",
        "SKY_PLANETS_DEC_DEGREES[160]",
        "SKY_PLANETS_DISTANCE_AU[160]",
        "SKY_PLANETS_ALTITUDE_DEGREES[160]",
        "SKY_SITE_XCHECK_ARCTIC_PLANETS_AZIMUTH_DEGREES[160]",
        "SKY_SITE_XCHECK_ANTARCTIC_PLANETS_ALTITUDE_DEGREES[160]",
    ):
        assert array in header, array


def test_planets_vectors_match_the_committed_bands(planets_vectors: str) -> None:
    """All 20 instants x 8 bodies at Beacon, the arctic and the antarctic site.

    Each body is compared against the column SKY_PLANET_INDEX points at, so the
    worst line for a site is the worst over all eight bodies, not an average: a body
    in the wrong table row misses against a real committed number.  Distance is
    compared relatively, as the band's unit says.
    """
    bands = _bands()
    field_band = dict(WORST_FIELDS)
    worst = _worst_lines(planets_vectors)
    assert len(worst) == len(SITES) * len(WORST_FIELDS), (
        f"the planets test compared {len(worst)} field families, not "
        f"{len(SITES) * len(WORST_FIELDS)}: {worst}"
    )
    for site, field, delta in worst:
        assert site in SITES, f"unknown site in the planets test output: {site}"
        band = bands[field_band[field]]
        assert delta <= band, f"{site} planets {field} delta {delta} is outside the band {band}"


def test_every_public_body_is_exercised(planets_vectors: str) -> None:
    """All eight planet names are computed and pinned at the reference instant.

    The reference block prints one line per body, so a skipped or duplicated body
    shows up as a missing or unknown name rather than as an average that hid it.
    """
    reference = _reference_lines(planets_vectors)
    assert set(reference) == set(PLANET_NAMES), (
        f"the planets reference block covers {sorted(reference)}, not {sorted(PLANET_NAMES)}"
    )


def test_the_reference_instant_matches_the_committed_model_output(planets_vectors: str) -> None:
    """Each body's reference place, checked against tests/vectors/model_outputs.json."""
    bands = _bands()
    record = next(r for r in _records() if r["instant"] == REFERENCE_INSTANT)
    committed = {entry["name"]: entry for entry in record["planets"]}
    reference = _reference_lines(planets_vectors)

    for name in PLANET_NAMES:
        ra, dec, altitude, azimuth, distance = reference[name]
        wanted = committed[name]
        assert ra == pytest.approx(wanted["ra_hours"], abs=bands["planets.ra_hours"])
        assert dec == pytest.approx(wanted["dec_degrees"], abs=bands["planets.dec_degrees"])
        assert altitude == pytest.approx(
            wanted["altitude_degrees"], abs=bands["planets.altitude_degrees"]
        )
        assert azimuth == pytest.approx(
            wanted["azimuth_degrees"], abs=bands["planets.azimuth_degrees"]
        )
        assert abs(distance - wanted["distance_au"]) <= (
            wanted["distance_au"] * bands["planets.distance_au"]
        )


def test_element_window_guard_runs_over_every_committed_instant(planets_vectors: str) -> None:
    """The harness only compares instants inside the window the lines were fitted to."""
    from skymodel import planets

    guard = WINDOW_LINE.search(planets_vectors)
    assert guard is not None, f"the planets test ran no window guard:\n{planets_vectors}"
    checked = int(guard.group(1))
    assert checked == len(_records()), f"the window guard checked {checked} instants"
    start, stop = planets.ELEMENT_WINDOW_JD
    for record in _records():
        assert start <= record["jd"] <= stop, record["instant"]


def test_the_library_refuses_an_instant_outside_the_element_window(tmp_path: Path) -> None:
    """The window is an invariant, not an extrapolation: out of it, the library aborts.

    A frame past ELEMENT_WINDOW_END_JD is built directly (the struct is public) and
    handed to sky_planet_geocentric_radec; the window guard is a live assert (the probe
    is compiled without -DNDEBUG), so the probe is killed by the abort rather than
    returning a place from a fitted line it was never fitted for.
    """
    from skymodel import planets

    probe_source = tmp_path / "window_probe.c"
    probe_source.write_text(WINDOW_PROBE_C, encoding="utf-8")
    probe_obj = tmp_path / "window_probe.o"
    _compile(tmp_path, probe_source, probe_obj)

    objects = []
    for name in ("planets", "coords", "time", "observer"):
        source = ROOT / "src" / "sky" / f"{name}.c"
        object_file = tmp_path / f"{name}.o"
        _compile(tmp_path, source, object_file)
        objects.append(object_file)

    executable = _link(tmp_path, "window_probe", [*objects, probe_obj])
    run = subprocess.run([str(executable)], capture_output=True, text=True, check=False, cwd=ROOT)

    assert run.returncode != 0, (
        f"a jd past {planets.ELEMENT_WINDOW_JD[1]} did not abort the library:\n"
        f"{run.stdout}\n{run.stderr}"
    )


def test_kepler_solve_converges_within_the_iteration_cap() -> None:
    """Every body at every committed instant reaches the bound inside the cap.

    The diagnostics (worst iteration count and worst |residual| over all 20 instants x
    8 bodies) are printed as labelled lines and asserted against the table's own
    bound and cap -- they are what the file reports, not pass/fail branches the C
    library takes (the library guards them as internal invariants instead).
    """
    from skymodel import planets

    worst_iterations = 0
    worst_residual = 0.0
    misses: list[tuple[str, str, int, float]] = []

    for record in _records():
        jd = float(record["jd"])
        for entry in record["planets"]:
            name = entry["name"]
            _a, eccentricity, _i, mean_longitude, perihelion, _node = planets.elements_at(name, jd)
            anomaly = planets.kepler_eccentric_anomaly(mean_longitude - perihelion, eccentricity)
            worst_iterations = max(worst_iterations, anomaly.iterations)
            worst_residual = max(worst_residual, abs(anomaly.residual_radians))
            if anomaly.iterations >= planets.KEPLER_MAX_ITERATIONS or abs(
                anomaly.residual_radians
            ) >= planets.KEPLER_CONVERGENCE_RADIANS:
                misses.append((record["instant"], name, anomaly.iterations,
                               anomaly.residual_radians))

    cap = planets.KEPLER_MAX_ITERATIONS
    bound = planets.KEPLER_CONVERGENCE_RADIANS
    print(
        f"kepler diagnostics: worst iterations {worst_iterations} of {cap}, "
        f"worst |residual| {worst_residual:.3e} rad of {bound:.1e}"
    )
    assert worst_iterations < planets.KEPLER_MAX_ITERATIONS, (
        f"a Kepler solve hit the {planets.KEPLER_MAX_ITERATIONS}-iteration cap"
    )
    assert worst_residual < planets.KEPLER_CONVERGENCE_RADIANS, (
        f"a Kepler solve ended with |residual| {worst_residual:.3e} above the "
        f"{planets.KEPLER_CONVERGENCE_RADIANS} rad bound"
    )
    assert not misses, f"Kepler misses over the 20 instants x 8 bodies: {misses}"
