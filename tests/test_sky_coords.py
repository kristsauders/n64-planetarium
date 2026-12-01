"""Checks for the C frame spine in src/sky/coords.c and src/sky/observer.c.

What has to hold is the committed vector contract and the porting contract, not
anything new:

* src/sky/coords.c and src/sky/observer.c compile warning-free with the library's
  own flags (`-std=c99 -Wall -Wextra -Werror -O2`) against nothing but <math.h>
  and src/sky/sky.h;
* the only libc trig calls in src/sky/ are the five wrapper return lines at the
  bottom of coords.c, so the sky_ wrappers really are the library's single door to
  <math.h>;
* tests/c/coords_main.c precesses the 50 committed star inputs to each of the 20
  committed instants and puts them on the horizon at Beacon and at the arctic and
  antarctic cross-check sites, inside the bands tests/vectors/sky_vectors.h
  commits (4e-4 h, 5e-3 degrees);
* the conventions those vectors are written in are shown to be conventions: a
  flipped azimuth misses every one of the 1000 Beacon records, and moving the
  observer's latitude or longitude moves the star field while moving its elevation
  leaves it bit-for-bit the same;
* every constant coords.c transcribes is the number skymodel.coordinates writes,
  and every double declaration says why it stays double (docs/ACCURACY.md
  "The float32 / double porting contract");
* the precession matrices and the mean obliquity coords.c prints match
  skymodel.coordinates on the model's own T range and on the endpoint centuries,
  within float32 rounding.

Run with `python3 -m pytest -q tests/test_sky_coords.py` or as part of `make test`.
Only the host compiler is used: `make test` stays host-only, and `make cross` is
where the MIPS toolchain is proven.
"""

import json
import math
import re
import shutil
import struct
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"

if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

COORDS_C = ROOT / "src" / "sky" / "coords.c"
OBSERVER_C = ROOT / "src" / "sky" / "observer.c"
TIME_C = ROOT / "src" / "sky" / "time.c"
TEST_MAIN_C = ROOT / "tests" / "c" / "coords_main.c"
VECTORS_HEADER = ROOT / "tests" / "vectors" / "sky_vectors.h"
INSTANTS_JSON = ROOT / "tests" / "vectors" / "instants.json"
MODEL_OUTPUTS_JSON = ROOT / "tests" / "vectors" / "model_outputs.json"

HOST_CFLAGS = ("-std=c99", "-Wall", "-Wextra", "-Werror", "-O2")

# The size of the committed star contract: SKY_VECTORS_INSTANT_COUNT x
# SKY_VECTORS_STAR_COUNT, i.e. the 20 x 50 the acceptance criterion counts.
SKY_RECORDS = 20 * 50

# The double constants src/sky/coords.c transcribes, as (C macro, skymodel name).
TRANSCRIBED_CONSTANTS: tuple[tuple[str, str], ...] = (
    ("SKY_DEGREES_PER_HOUR", "DEGREES_PER_HOUR"),
    ("SKY_ARCSEC_PER_DEGREE", "ARCSEC_PER_DEGREE"),
    ("SKY_OBLIQUITY_AT_J2000_DEGREES", "OBLIQUITY_AT_J2000_DEGREES"),
    ("SKY_OBLIQUITY_RATE_DEGREES_PER_CENTURY", "OBLIQUITY_RATE_DEGREES_PER_CENTURY"),
    ("SKY_PRECESSION_EPS0_ARCSEC", "_PRECESSION_EPS0_ARCSEC"),
)

# The Capitaine coefficient rows, as (C macro, skymodel tuple name, index into it).
COEFFICIENT_CONSTANTS: tuple[tuple[str, str, int], ...] = tuple(
    (f"SKY_PRECESSION_{row}_A_C{index}", f"_PRECESSION_{row}_A", index)
    for row in ("PSI", "OMEGA", "CHI")
    for index in range(5)
)

# The float32 degree/radian factors, checked as the float32 nearest the exact
# value rather than as literals (precision.F32_RAD_PER_DEG and F32_DEG_PER_RAD).
FLOAT32_CONSTANTS: tuple[tuple[str, str, float], ...] = (
    ("SKY_RADIANS_PER_DEGREE", "F32_RAD_PER_DEG", math.pi / 180.0),
    ("SKY_DEGREES_PER_RADIAN", "F32_DEG_PER_RAD", 180.0 / math.pi),
)

# The one derived constant, written as the same expression the module writes.
ARCSEC_TO_RADIANS_DERIVATION = "(SKY_PI / (180.0 * SKY_ARCSEC_PER_DEGREE))"

# The five wrappers coords.c is allowed to hand libc trig to, and the line shape
# each one has to keep: a definition whose body is the bare call and nothing else.
TRIG_WRAPPERS = ("sinf", "cosf", "atan2f", "asinf", "sqrtf")
WRAPPER_LINE = re.compile(
    r"^float sky_(sinf|cosf|atan2f|asinf|sqrtf)\([^)]*\) \{ return \1\([^)]*\); \}$"
)
TRIG_CALL = re.compile(
    r"\b(sinf|cosf|atan2f|asinf|acosf|tanf|sqrtf|sin|cos|atan2|asin|acos|tan|sqrt)\("
)

# The reasons docs/ACCURACY.md allows a double for in the frame spine: the Julian
# centuries the precession-rate series are evaluated in.
DOUBLE_REASONS = re.compile(r"1e-12|\bT\b|centuries")
DOUBLE_DECLARATION = re.compile(r"^\s*(?:static\s+)?(?:const\s+)?double\s")

# A printed precession matrix, and a printed obliquity, as coords_main.c writes them.
PRECMAT_LINE = re.compile(r"^precmat (\w+) (-?[0-9.eE+-]+)((?: -?[0-9.eE+-]+){9})$", re.MULTILINE)

# The C matrix against skymodel.coordinates.precession_matrix, which is itself
# float32 and folds its products and sums in the same order: the residual is the
# last-bit difference between libm's float32 trig and numpy's, measured at
# 4e-10 over the printed T range (the largest entry is 1.2e-2 off the identity at
# T = 0.5, whose float32 ulp is 6e-10).
MATRIX_TOLERANCE = 1e-8

# The C matrix at T = 0 against the exact identity: the diagonal is written as
# cos^2 + sin^2 in float32, which lands 1.2e-7 under 1.0.
IDENTITY_TOLERANCE = 2e-6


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
    bands = dict(document["tolerances_degrees"])
    bands.update(document["tolerances_hours"])
    return bands


def _f32(value: float) -> float:
    """The float32 nearest a double, the way a C float store rounds it."""
    return struct.unpack("f", struct.pack("f", value))[0]


def _strip_comments(text: str) -> str:
    """Source text with every /* ... */ block gone, so a comment cannot read as a call."""
    return re.sub(r"/\*.*?\*/", " ", text, flags=re.DOTALL)


def _defines(text: str) -> dict[str, str]:
    """Every `#define NAME value` in a file, numeric or expression, as written."""
    return dict(re.findall(r"^#define\s+(\w+)\s+(.+?)\s*$", text, re.MULTILINE))


@pytest.fixture(scope="session")
def coords_vectors(tmp_path_factory: pytest.TempPathFactory) -> str:
    """Build and run tests/c/coords_main.c once per session.

    It is linked against src/sky/coords.c, src/sky/observer.c and src/sky/time.c,
    which is how the library itself is assembled: the frame comes from time.c, the
    frame math from coords.c, the site from observer.c.  The assertion carries both
    streams, so a vector miss prints the instant, star, field, committed value,
    computed value and band instead of only a nonzero exit code.
    """
    build = tmp_path_factory.mktemp("sky_coords")
    objects = {}
    for source in (COORDS_C, OBSERVER_C, TIME_C, TEST_MAIN_C):
        objects[source.name] = build / (source.stem + ".o")
        _compile(build, source, objects[source.name])

    executable = build / "coords_main"
    link = subprocess.run(
        [_compiler(), *HOST_CFLAGS, "-o", str(executable), *objects.values(), "-lm"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert link.returncode == 0, f"linking the coords test failed:\n{link.stdout}{link.stderr}"
    run = subprocess.run(
        [str(executable)], capture_output=True, text=True, check=False, cwd=ROOT
    )
    assert run.returncode == 0, f"the coords vectors failed:\n{run.stdout}\n{run.stderr}"
    return run.stdout


def _worst(stdout: str, label: str) -> float:
    """The worst delta the C program reported for one comparison family."""
    match = re.search(rf"^worst {re.escape(label)} delta ([0-9.eE+-]+)", stdout, re.MULTILINE)
    assert match is not None, f"the coords test reported no {label} delta:\n{stdout}"
    return float(match.group(1))


def _count(stdout: str, label: str) -> tuple[int, int]:
    """One counted convention check, as `... matches N of M ...`."""
    match = re.search(rf"^{label} (\d+) of (\d+)", stdout, re.MULTILINE)
    assert match is not None, f"the coords test reported no {label} count:\n{stdout}"
    return int(match.group(1)), int(match.group(2))


def _values(stdout: str, prefix: str) -> list[float]:
    """The numbers on the line of stdout that starts with `prefix`, after its words."""
    skip = len(prefix.split())
    for line in stdout.splitlines():
        if line.startswith(prefix):
            return [float(token) for token in line.split()[skip:]]
    raise AssertionError(f"the coords test printed no {prefix} line:\n{stdout}")


def _scalar(stdout: str, prefix: str) -> float:
    """The last number on the line of stdout that starts with `prefix`."""
    for line in stdout.splitlines():
        if line.startswith(prefix):
            return float(line.split()[-1])
    raise AssertionError(f"the coords test printed no {prefix} line:\n{stdout}")


def _check_worst(stdout: str, label: str, field: str, bands: dict[str, float]) -> float:
    """One comparison family's worst delta, against the band its field commits."""
    worst = _worst(stdout, label)
    band = bands[field]
    assert worst <= band, f"worst {label} delta {worst:g} over band {band:g}"
    return worst


def _matrices(stdout: str) -> dict[str, tuple[float, tuple[float, ...]]]:
    """The printed precession matrices as {label: (T, the nine entries row-major)}."""
    matrices = {}
    for match in PRECMAT_LINE.finditer(stdout):
        label = match.group(1)
        t_centuries = float(match.group(2))
        entries = tuple(float(token) for token in match.group(3).split())
        matrices[label] = (t_centuries, entries)
    assert matrices, f"the coords test printed no precession matrix:\n{stdout}"
    return matrices


def test_coords_and_observer_compile_warning_free_with_the_library_flags(tmp_path: Path) -> None:
    """The acceptance gate: each file alone, -std=c99 -Wall -Wextra -Werror -O2."""
    assert COORDS_C.is_file(), "src/sky/coords.c does not exist"
    assert OBSERVER_C.is_file(), "src/sky/observer.c does not exist"
    _compile(tmp_path, COORDS_C, tmp_path / "coords.o")
    _compile(tmp_path, OBSERVER_C, tmp_path / "observer.o")


def test_both_files_reach_only_math_and_the_public_header() -> None:
    """No platform header, no allocator, no console header: the frames are arithmetic."""
    allowed = {
        COORDS_C: sorted(['#include <math.h>', '#include "sky.h"']),
        OBSERVER_C: sorted(['#include "sky.h"']),
    }
    for source, expected in allowed.items():
        includes = [line for line in source.read_text(encoding="utf-8").splitlines()
                    if line.startswith("#include")]
        assert sorted(includes) == expected, includes
    for source in (COORDS_C, OBSERVER_C):
        code = _strip_comments(source.read_text(encoding="utf-8"))
        for forbidden in ("malloc", "calloc", "realloc", "free(", "alloca", "stdlib", "string.h",
                          "dragon.h", "n64", "time.h", "printf"):
            assert forbidden not in code, f"{source.relative_to(ROOT)} uses {forbidden}"


def test_only_the_wrapper_lines_call_libc_trig() -> None:
    """The library's single door to <math.h>.

    coords.c may call sinf/cosf/atan2f/asinf/sqrtf only on the five wrapper return
    lines, each of which is a definition whose whole body is the bare call.  No
    other src/sky/ file calls libc trig at all: everything else goes through the
    wrappers, which is what keeps the single-precision promise in one reviewable
    place.
    """
    wrapper_lines = [
        line for line in COORDS_C.read_text(encoding="utf-8").splitlines()
        if WRAPPER_LINE.match(line.strip())
    ]
    assert len(wrapper_lines) == len(TRIG_WRAPPERS), wrapper_lines
    assert sorted(re.match(WRAPPER_LINE, line).group(1) for line in wrapper_lines) == sorted(
        TRIG_WRAPPERS
    )

    coords_code = _strip_comments(COORDS_C.read_text(encoding="utf-8")).splitlines()
    coords_calls = [
        (number, line)
        for number, line in enumerate(coords_code, 1)
        if TRIG_CALL.search(line)
    ]
    for number, line in coords_calls:
        assert WRAPPER_LINE.match(line.strip()), f"coords.c:{number} calls libc trig"
    assert len(coords_calls) == len(TRIG_WRAPPERS), coords_calls

    for source in sorted((ROOT / "src" / "sky").glob("*.c")):
        if source == COORDS_C:
            continue
        stray = [
            line.strip()
            for line in _strip_comments(source.read_text(encoding="utf-8")).splitlines()
            if TRIG_CALL.search(line)
        ]
        assert not stray, f"{source.relative_to(ROOT)} calls libc trig: {stray}"


def test_neither_file_allocates() -> None:
    """The 3x3 matrix and the vector intermediates are stack locals of the caller.

    No allocator call and no file-scope buffer: the library's frames are values the
    caller owns, which is what lets a render loop build one struct sky_time per
    frame and reuse the same matrix storage every star.
    """
    for source in (COORDS_C, OBSERVER_C):
        code = _strip_comments(source.read_text(encoding="utf-8"))
        for allocator in ("malloc", "calloc", "realloc", "free(", "alloca", "new "):
            assert allocator not in code, f"{source.relative_to(ROOT)} allocates with {allocator}"
        assert not re.search(r"\bstatic\s+(?!const)[A-Za-z_][A-Za-z0-9_ ]*\[", code), (
            f"{source.relative_to(ROOT)} keeps a file-scope buffer"
        )


def test_beacon_star_fields_match_the_committed_vectors(coords_vectors: str) -> None:
    """20 instants x 50 stars: precession and horizon at Beacon inside the bands."""
    bands = _tolerances()
    for label, field in (("beacon ra", "stars.ra_hours"), ("beacon dec", "stars.dec_degrees"),
                         ("beacon altitude", "stars.altitude_degrees"),
                         ("beacon azimuth", "stars.azimuth_degrees")):
        _check_worst(coords_vectors, label, field, bands)
    _check_worst(coords_vectors, "beacon lst", "lst_hours", bands)


def test_polar_cross_check_star_fields_match_the_committed_vectors(coords_vectors: str) -> None:
    """The same 20 instants and 50 stars at 78 N and 78 S, in the same bands."""
    bands = _tolerances()
    for site in ("arctic", "antarctic"):
        for suffix, field in (("ra", "stars.ra_hours"), ("dec", "stars.dec_degrees"),
                              ("altitude", "stars.altitude_degrees"),
                              ("azimuth", "stars.azimuth_degrees")):
            _check_worst(coords_vectors, f"{site} {suffix}", field, bands)


def test_a_flipped_azimuth_misses_every_committed_azimuth(coords_vectors: str) -> None:
    """Azimuth is north through east, and the other reading is not nearly right.

    The flipped azimuth is azimuth + 180 wrapped: the south-through-east reading a
    sign slip in the horizon rotation would produce.  None of Beacon's 1000
    committed azimuths sits near 0 or 180, so a flip has to miss all of them --
    which is what makes the azimuth comparison a convention test and not a
    coincidence.
    """
    matches, total = _count(coords_vectors, "azimuth flip matches")
    assert total == SKY_RECORDS, total
    assert matches == 0, f"{matches} of {total} committed azimuths match a flipped azimuth"


def test_the_star_field_follows_the_observer_record(coords_vectors: str) -> None:
    """Latitude reaches the horizon through the observer, and nothing is baked in.

    Moving the latitude 10 degrees north and the longitude 15 degrees east has to
    move every one of Beacon's 1000 committed altitude/azimuth pairs out of its
    band: latitude reaches the horizon rotation through sky_observer_horizon_basis,
    longitude through the frame's LST.  Moving the elevation 5 km has to leave both
    angles bit-for-bit identical -- a distant direction does not depend on how high
    the observer stands, so a file that used elevation in the horizon rotation
    would be caught by that equality.
    """
    for label in ("observer latitude change matches", "observer longitude change matches"):
        matches, total = _count(coords_vectors, label)
        assert total == SKY_RECORDS, total
        assert matches == 0, f"{matches} of {total} committed pairs survive {label}"
    identical, total = _count(coords_vectors, "observer elevation change identical")
    assert (identical, total) == (SKY_RECORDS, SKY_RECORDS)


def test_beacon_record_is_the_committed_observer(coords_vectors: str) -> None:
    """sky_observer_beacon holds the committed Beacon numbers as their float32."""
    from skymodel import observer

    latitude, longitude, elevation = _values(coords_vectors, "beacon")
    assert latitude == _f32(observer.BEACON_LATITUDE_DEGREES), latitude
    assert longitude == _f32(observer.BEACON_LONGITUDE_DEGREES), longitude
    assert elevation == _f32(observer.BEACON_ELEVATION_M), elevation

    committed = json.loads(INSTANTS_JSON.read_text(encoding="utf-8"))["observer"]
    assert (latitude, longitude, elevation) == (
        _f32(committed["latitude_degrees"]),
        _f32(committed["longitude_degrees"]),
        _f32(committed["elevation_m"]),
    )


def test_the_horizon_basis_is_the_site_latitude_trig(coords_vectors: str) -> None:
    """sky_observer_horizon_basis gives the latitude sine and cosine the site uses."""
    from skymodel import observer, precision

    sin_beacon, cos_beacon = _values(coords_vectors, "basis beacon")
    lat_moved_sin, lat_moved_cos = _values(coords_vectors, "basis lat_moved")

    latitude = math.radians(observer.BEACON_LATITUDE_DEGREES)
    assert sin_beacon == pytest.approx(precision.sinf(latitude), abs=1e-6), sin_beacon
    assert cos_beacon == pytest.approx(precision.cosf(latitude), abs=1e-6), cos_beacon

    moved = math.radians(observer.BEACON_LATITUDE_DEGREES + 10.0)
    assert lat_moved_sin == pytest.approx(precision.sinf(moved), abs=1e-6), lat_moved_sin
    assert lat_moved_cos == pytest.approx(precision.cosf(moved), abs=1e-6), lat_moved_cos


def test_precession_matrices_match_the_python_module(coords_vectors: str) -> None:
    """Every printed matrix against skymodel.coordinates.precession_matrix.

    The endpoint centuries (-1, -0.5, +0.5) and the two ends of the committed model
    range are all printed, so the series are compared where they are largest as
    well as where the model actually works.  The tolerance is float32 rounding of
    the matrix entries plus the difference between libm's float32 trig and numpy's
    float64 trig: at T = 0.5 an entry is 1.2e-2 away from the identity and float32
    resolves that to about 1e-7, so 2e-6 is rounding and nothing else.
    """
    from skymodel import coordinates

    matrices = _matrices(coords_vectors)
    for label in ("epoch", "far_past", "half_past", "half_future", "first_instant", "last_instant"):
        assert label in matrices, f"the coords test printed no {label} matrix"

    for label, (t_centuries, entries) in sorted(matrices.items()):
        want = coordinates.precession_matrix(t_centuries)
        flat = [value for row in want for value in row]
        assert len(flat) == 9 == len(entries), (label, flat)
        for index, (got, expected) in enumerate(zip(entries, flat, strict=True)):
            assert abs(got - expected) <= MATRIX_TOLERANCE, (
                f"{label} at T = {t_centuries}: entry {index} is {got!r}, Python gives {expected!r}"
            )

    epoch_t, epoch_entries = matrices["epoch"]
    assert epoch_t == 0.0, epoch_t
    identity = (1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0)
    for index, (got, expected) in enumerate(zip(epoch_entries, identity, strict=True)):
        assert abs(got - expected) <= IDENTITY_TOLERANCE, f"epoch matrix entry {index} is {got!r}"


def test_mean_obliquity_matches_the_python_module(coords_vectors: str) -> None:
    """The printed obliquity is skymodel.coordinates.mean_obliquity_degrees of the
    same Julian date, and the epoch value is the constant the module writes."""
    from skymodel import coordinates

    records = json.loads(MODEL_OUTPUTS_JSON.read_text(encoding="utf-8"))["records"]
    last = len(records) - 1
    for index in (0, last):
        line = next(line for line in coords_vectors.splitlines()
                    if line.startswith(f"obliquity {index} "))
        printed_instant = line.split()[2]
        record = records[index]
        assert printed_instant == record["instant"], (printed_instant, record["instant"])
        got = float(line.split()[-1])
        expected = coordinates.mean_obliquity_degrees(record["jd"])
        assert got == pytest.approx(expected, abs=1e-6), (index, got, expected)

    epoch = _scalar(coords_vectors, "obliquity epoch")
    assert epoch == _f32(coordinates.OBLIQUITY_AT_J2000_DEGREES), epoch


def test_coords_c_constants_are_the_coordinates_module_values() -> None:
    """Every transcribed macro is the number skymodel.coordinates writes.

    Exact comparison for the doubles (the C literal and the Python literal are the
    same text, so no rounding or recomputation is allowed) and nearest-float32
    comparison for the two degree/radian factors, which the module holds as float32.
    """
    from skymodel import coordinates, precision

    text = COORDS_C.read_text(encoding="utf-8")
    defined = _defines(text)

    for macro, python_name in TRANSCRIBED_CONSTANTS:
        assert macro in defined, f"src/sky/coords.c does not define {macro}"
        expected = getattr(coordinates, python_name)
        assert float(defined[macro]) == expected, (
            f"{macro} is {defined[macro]}, coordinates.{python_name} is {expected!r}"
        )

    for macro, tuple_name, index in COEFFICIENT_CONSTANTS:
        assert macro in defined, f"src/sky/coords.c does not define {macro}"
        expected = getattr(coordinates, tuple_name)[index]
        assert float(defined[macro]) == expected, (
            f"{macro} is {defined[macro]}, coordinates.{tuple_name}[{index}] is {expected!r}"
        )

    for macro, precision_name, exact in FLOAT32_CONSTANTS:
        assert macro in defined, f"src/sky/coords.c does not define {macro}"
        literal = defined[macro].rstrip("fF")
        assert _f32(float(literal)) == getattr(precision, precision_name), (
            f"{macro} is {defined[macro]}, precision.{precision_name} is "
            f"{getattr(precision, precision_name)!r}"
        )
        assert _f32(float(literal)) == _f32(exact), f"{macro} is not the float32 nearest {exact!r}"

    assert float(defined["SKY_PI"]) == math.pi, defined.get("SKY_PI")
    assert defined["SKY_ARCSEC_TO_RADIANS"] == ARCSEC_TO_RADIANS_DERIVATION, (
        defined.get("SKY_ARCSEC_TO_RADIANS")
    )
    derived = math.pi / (180.0 * coordinates.ARCSEC_PER_DEGREE)
    assert derived == coordinates.ARCSEC_TO_RADIANS, coordinates.ARCSEC_TO_RADIANS

    accounted = (
        {macro for macro, _ in TRANSCRIBED_CONSTANTS}
        | {macro for macro, _, _ in COEFFICIENT_CONSTANTS}
        | {macro for macro, _, _ in FLOAT32_CONSTANTS}
        | {"SKY_PI", "SKY_ARCSEC_TO_RADIANS"}
    )
    extra = sorted(set(defined) - accounted)
    assert not extra, f"src/sky/coords.c defines unaccounted constants: {extra}"


def test_coords_c_holds_no_site_of_its_own() -> None:
    """Beacon's latitude belongs to observer.c; coords.c takes it as a parameter."""
    text = COORDS_C.read_text(encoding="utf-8")
    for site in ("41.4897", "73.9713", "Beacon"):
        assert site not in text, f"src/sky/coords.c mentions {site}"
    assert "SKY_OBSERVER_LATITUDE_DEGREES" not in text
    assert "sky_observer_horizon_basis" in text, "coords.c never asks the observer for its latitude"


def test_vector_header_declares_the_star_arrays_the_test_reads() -> None:
    """The C test compares against committed arrays, not literals it restates."""
    header = VECTORS_HEADER.read_text(encoding="utf-8")
    for array in (
        "SKY_STARS_RA_HOURS[1000]",
        "SKY_STARS_ALTITUDE_DEGREES[1000]",
        "SKY_SITE_XCHECK_ARCTIC_STARS_AZIMUTH_DEGREES[1000]",
        "SKY_SITE_XCHECK_ANTARCTIC_STARS_DEC_DEGREES[1000]",
        "SKY_STAR_INPUT_RA_HOURS[50]",
        "SKY_SITE_XCHECK_SITES[2]",
    ):
        assert array in header, array
    for field in ("stars.ra_hours", "stars.dec_degrees", "stars.altitude_degrees",
                  "stars.azimuth_degrees"):
        assert re.search(rf'\{{"{field}", [0-9.e-]+\}}', header), field


def test_every_double_declaration_names_its_reason() -> None:
    """The porting contract, line by line: each double says why it is a double."""
    declarations = 0
    for line in COORDS_C.read_text(encoding="utf-8").splitlines():
        code, comment = _split_comment(line)
        if not DOUBLE_DECLARATION.match(code):
            continue
        declarations += 1
        assert comment, f"no inline reason on: {line}"
        assert DOUBLE_REASONS.search(comment), f"the comment names no allowed reason: {line}"
    assert declarations >= 5, f"only {declarations} double declarations found"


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
