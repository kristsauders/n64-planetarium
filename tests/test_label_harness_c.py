"""Host gate for the label placement and culling rows of tests/c/render_main.c.

docs/specs/N64P-6-prd.yaml EPIC-3 / US-5: a label is drawn only where its anchor
lands.  The harness places seven hand-picked anchor places and the anchors of all
25 committed name-table stars through the opening view's basis at the fixed
instant, prints one `label case=...` / `labelstar index=... hr=... alt=... az=...
x=... y=... visible=...` data row each, and holds every rule itself.  This file is
the oracle side of the same gate: it builds the identical set of translation units
under the library's own flags (`-std=c99 -Wall -Wextra -Werror -O2 -I .`), and

* recomputes every printed row from committed data -- the star table parsed out of
  the generated block of src/render/starfield.c, the one instant rom/main.c fixes,
  the opening view, and the rule constants read back out of src/render/starfield.h
  (the reserved readout rectangle) and src/render/starfield.c (the cull band) --
  so the gate holds the printed pixels to the committed rules rather than to
  whatever the harness last printed;
* states its printed-coordinate tolerance next to the test: the rows are float32
  projections printed with `%.6f`, and the band is 1e-3 px, the PRD's
  "float32 projection, 1e-3 px band on printed values" (US-5);
* proves each check is load-bearing with the scratch-build perturbation
  technique tests/test_render_harness_c.py uses: turning off the reserved
  rectangle rule, widening either of its two bounds, weakening the behind-view
  cull, raising the screen's far x bound, lowering its far y bound, moving the
  centre witness off the look direction and skipping the anchor's precession
  each make exactly the check that rule governs fail, with the printed numbers
  moving to where the perturbed rule -- and only that rule -- says they should.

Run with `python3 -m pytest -q tests/test_label_harness_c.py` or as part of
`make test`.  The harness itself is built and run with only the host C compiler;
the anchor rows are recomputed with skymodel's float32 mirror of src/sky/coords.c
and no network.
"""

import math
import re
import shutil
import subprocess
from datetime import UTC, datetime
from pathlib import Path

import pytest

from skymodel import coordinates, precision, timeutils

ROOT = Path(__file__).resolve().parents[1]
BUILD_DIR = ROOT / "build" / "c"
HARNESS = BUILD_DIR / "render_harness"

STARFIELD_C = ROOT / "src" / "render" / "starfield.c"
STARFIELD_H = ROOT / "src" / "render" / "starfield.h"
MAIN_C = ROOT / "tests" / "c" / "render_main.c"
# The src/sky/ units the render link reaches, the same list the Makefile's
# RENDER_HARNESS_SOURCES names: the trig wrappers, the angle normalization, the
# horizon basis, and the sun, moon and planets units the body rows call.
SKY_LINK_SRCS = (
    ROOT / "src" / "sky" / "coords.c",
    ROOT / "src" / "sky" / "time.c",
    ROOT / "src" / "sky" / "observer.c",
    ROOT / "src" / "sky" / "sun.c",
    ROOT / "src" / "sky" / "moon.c",
    ROOT / "src" / "sky" / "planets.c",
)

HOST_CFLAGS = ("-std=c99", "-Wall", "-Wextra", "-Werror", "-O2")

# ---- the rule constants, read back out of the sources -----------------------

# The reserved readout rectangle and the glyph metrics live in the header so the
# collision check of the draw stage is host-testable without libdragon; the gate
# reads them back rather than restating them, so a moved bound moves the gate's
# expectation with it.
_HEADER_DEFINE_RE = re.compile(
    r"^#define\s+(?P<name>[A-Z0-9_]+)\s+\(?(?P<value>-?[0-9.eE+-]+)f\)?$", re.MULTILINE
)


def _header_define(name: str) -> float:
    """One `#define NAME <value>f` of src/render/starfield.h, read back as a float."""
    text = STARFIELD_H.read_text(encoding="utf-8")
    found = {
        match_["name"]: float(match_["value"])
        for match_ in _HEADER_DEFINE_RE.finditer(text)
    }
    assert name in found, f"{name} is not a plain float #define of src/render/starfield.h"
    return found[name]


RESERVED_MAX_X = _header_define("STARFIELD_LABEL_RESERVED_MAX_X")
RESERVED_MAX_Y = _header_define("STARFIELD_LABEL_RESERVED_MAX_Y")
GLYPH_ADVANCE_PX = _header_define("STARFIELD_GLYPH_ADVANCE_PX")
GLYPH_HEIGHT_PX = _header_define("STARFIELD_GLYPH_HEIGHT_PX")

# The PRD's decision for the reserved rectangle (EPIC-3: "the reserved rectangle
# is x < 120 and y < 42, covering the readout printed at (8, 12) and both fail()
# lines at (8, 12) and (8, 28)"), and the built-in debug monospace font's own
# metrics the glyph constants state: every glyph of the font's data carries a
# 6 px advance and the font bitmap is 8 rows tall.
PRD_RESERVED_MAX_X = 120.0
PRD_RESERVED_MAX_Y = 42.0
PRD_GLYPH_ADVANCE_PX = 6.0
PRD_GLYPH_HEIGHT_PX = 8.0
# The readout and fail() lines the rectangle must cover, as (x, y) positions.
READOUT_POSITIONS = ((8.0, 12.0), (8.0, 12.0), (8.0, 28.0))


def _compiled_define(source: Path, name: str) -> float:
    """One `#define NAME <value>f` of a C source, read back as a float."""
    text = source.read_text(encoding="utf-8")
    match = re.search(rf"^#define\s+{name}\s+\(?(?P<value>-?[0-9.eE+-]+)f\)?$",
                      text, re.MULTILINE)
    assert match is not None, f"{name} is not a plain float #define of {source.name}"
    return float(match["value"])


# The forward-component band starfield_label_place culls behind the view inside,
# read back out of the compiled source: the same band starfield_project_vector
# culls inside, which the label placement delegates its projection to.
CULL_FORWARD_EPSILON = _compiled_define(STARFIELD_C, "STARFIELD_CULL_FORWARD_EPSILON")

# The screen and field-of-view constants of the projection, restated here because
# they live in src/render/starfield.c and not in the header;
# tests/test_render_starfield_c.py holds the source's own literals to these
# numbers, so the two cannot drift apart unnoticed.
SCREEN_WIDTH = 320.0
SCREEN_HEIGHT = 240.0
SCREEN_MAX_X = 319.0
SCREEN_MAX_Y = 239.0
SCREEN_HALF_WIDTH = SCREEN_WIDTH / 2.0
SCREEN_HALF_HEIGHT = SCREEN_HEIGHT / 2.0
FOV_X_DEGREES = 90.0
FOV_Y_DEGREES = 67.5

# ---- the fixed instant and the opening view ----------------------------------

# The one instant rom/main.c fixes -- the same one the body rows of the harness
# and tests/test_render_harness_c.py's BODY_INSTANT use -- over Beacon, the site
# every star, segment endpoint and body vector is computed for.
LABEL_INSTANT = datetime(2026, 11, 29, 3, 0, 0, tzinfo=UTC)

# The opening view rom/main.c fixes (azimuth 180, altitude 30), the view the
# harness's LABEL_VIEW_* defines name and the one the label rows place through.
LABEL_VIEW_AZIMUTH_DEGREES = 180.0
LABEL_VIEW_ALTITUDE_DEGREES = 30.0

# The tolerances, stated here as the PRD's US-5 acceptance criteria state them:
# the printed coordinates are float32 projections under `%.6f`, held to a 1e-3 px
# band -- three orders below the 0.05 px a wrong basis or a swapped axis costs,
# and above the float32 chain the skymodel mirror and the console build run.  The
# anchor's own alt/az is held to 0.01 deg: the precessed place, the sidereal time
# it is turned with and the horizon conversion behind it are float32 on both
# sides, and the largest rounding between them is the sidereal time's downcast,
# worth about 1e-5 deg, so 0.01 deg is three orders of slack and any wrong frame
# -- a skipped precession, a swapped axis, the wrong site -- is degrees away.
TOL_PRINT_PX = 1e-3
TOL_ANCHOR_DEG = 0.01

# ---- the committed star name table -------------------------------------------

# The generated block of src/render/starfield.c, one row per line: HR number,
# curated proper name, and the J2000 RA hours and Dec degrees as float32
# literals.  The same shape tests/test_star_names.py parses; the gate holds every
# labelstar row against these rows, in this order.
TABLE_ROW_RE = re.compile(
    r'\{\s*(?P<hr>\d+),\s*"(?P<name>[^"]*)",\s*(?P<ra>-?[0-9.]+)f,\s*(?P<dec>-?[0-9.]+)f\s*\}'
)
TABLE_COUNT_RE = re.compile(r"^#define\s+STARFIELD_STAR_NAME_COUNT\s+(?P<count>\d+)$",
                            re.MULTILINE)


def _committed_table() -> list[tuple[int, str, float, float]]:
    """The committed name table as (hr, name, ra_hours, dec_degrees), in order."""
    text = STARFIELD_C.read_text(encoding="utf-8")
    begin = text.index("/* BEGIN GENERATED STAR NAME TABLE */")
    end = text.index("/* END GENERATED STAR NAME TABLE */")
    block = text[begin:end]
    rows = [
        (int(match["hr"]), match["name"], float(match["ra"]), float(match["dec"]))
        for match in TABLE_ROW_RE.finditer(block)
    ]
    assert block.count("},") == len(rows), (
        f"the committed block holds {block.count('},')} row endings but {len(rows)} "
        "rows match the row shape"
    )
    count = TABLE_COUNT_RE.search(STARFIELD_H.read_text(encoding="utf-8"))
    assert count is not None, "src/render/starfield.h names no STARFIELD_STAR_NAME_COUNT"
    assert len(rows) == int(count["count"]), (
        f"the committed block holds {len(rows)} rows, the header says {count['count']}"
    )
    return rows


TABLE = _committed_table()

# ---- the harness's printed rows ------------------------------------------------

ROW_RE = re.compile(r"^(?P<state>PASS|FAIL) (?P<rest>.*)$")
COUNTER_RE = re.compile(
    r"^render harness checks (?P<checks>\d+) failures (?P<failures>\d+)$", re.MULTILINE
)
RESULT_RE = re.compile(r"^result (?P<result>PASS|FAIL)$", re.MULTILINE)

# One hand-picked placement case: the anchor's alt/az, the placement it produced.
LABEL_ROW_RE = re.compile(
    r"^label case=(?P<case>\d+) alt=(?P<alt>-?[0-9.]+) az=(?P<az>-?[0-9.]+) "
    r"x=(?P<x>-?[0-9.]+) y=(?P<y>-?[0-9.]+) visible=(?P<visible>\d+)$",
    re.MULTILINE,
)

# One committed star's anchor and placement, in table order.
LABELSTAR_ROW_RE = re.compile(
    r"^labelstar index=(?P<index>\d+) hr=(?P<hr>\d+) alt=(?P<alt>-?[0-9.]+) "
    r"az=(?P<az>-?[0-9.]+) x=(?P<x>-?[0-9.]+) y=(?P<y>-?[0-9.]+) "
    r"visible=(?P<visible>\d+)$",
    re.MULTILINE,
)

# The check names the harness prints for the label group, the same eight
# tests/test_render_harness_c.py's LABEL_CHECKS lists.
LABEL_CHECKS = (
    "label: an anchor at the look direction is visible at the screen centre",
    "label: an anchor behind the view is culled (visible 0, x and y at 0)",
    "label: an anchor off the 320x240 screen is culled (visible 0, x and y at 0)",
    "label: an anchor in the reserved readout rectangle is culled"
    " (visible 0, x and y at 0)",
    "label: an anchor clear of the reserved rectangle in x is visible",
    "label: an anchor clear of the reserved rectangle in y is visible",
    "label: a below-horizon anchor in front of the view is visible",
    "label: every committed star anchor is the unit vector of its"
    " precessed alt/az",
)

# The seven placement cases the harness prints, by their witness: the look
# direction itself, its antipode (behind the view), a place past column 319, a
# place inside the reserved rectangle, one clear of the rectangle's x bound, one
# clear of its y bound, and a below-horizon place in front of the view.
LABEL_CASE_COUNT = 7

# ---- the build and run helpers --------------------------------------------------


def _compiler() -> str:
    compiler = shutil.which("gcc") or shutil.which("cc")
    assert compiler is not None, (
        "no host C compiler on PATH: install gcc or run the render gate with "
        "make test-c CC=/path/to/cc"
    )
    return compiler


def _compile(build: Path, source: Path, object_file: Path,
             include_roots: tuple[Path, ...] = (ROOT,)) -> Path:
    """Compile one C file with the library's own flags and fail on any diagnostic."""
    includes: list[str] = []
    for root in include_roots:
        includes.extend(["-I", str(root)])
    completed = subprocess.run(
        [_compiler(), *HOST_CFLAGS, *includes, "-c", str(source), "-o", str(object_file)],
        capture_output=True,
        text=True,
        check=False,
    )
    label = source if source.is_relative_to(ROOT) else source.name
    assert completed.returncode == 0, (
        f"{label} does not compile:\n{completed.stdout}{completed.stderr}"
    )
    assert not completed.stderr.strip(), f"{label} compiles with diagnostics:\n{completed.stderr}"
    return object_file


def _build(build: Path, *, starfield_source: Path = STARFIELD_C,
           main_source: Path = MAIN_C,
           include_roots: tuple[Path, ...] = (ROOT,)) -> Path:
    """Compile the render unit, the src/sky/ units it links against and the
    harness main into one build directory, then link them into render_harness.

    `include_roots` is searched before the repository root, so a scratch copy of
    a header shadows the committed one for every unit of this build.
    """
    build.mkdir(parents=True, exist_ok=True)
    objects = [
        _compile(build, source, build / f"{source.stem}.o", include_roots)
        for source in (*SKY_LINK_SRCS, starfield_source, main_source)
    ]
    executable = build / "render_harness"
    link = subprocess.run(
        [_compiler(), *HOST_CFLAGS, "-o", str(executable),
         *[str(object) for object in objects], "-lm"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert link.returncode == 0, f"linking the render harness failed:\n{link.stdout}{link.stderr}"
    assert not link.stderr.strip(), f"linking the render harness warns:\n{link.stderr}"
    return executable


def _run(executable: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run([str(executable)], capture_output=True, text=True,
                          check=False, cwd=ROOT)


def _scratch(build: Path, source: Path,
             replacements: tuple[tuple[str, str], ...]) -> Path:
    """A copy of one C source with each `old` replaced by `new`, written into `build`.

    Each replacement is asserted to have applied, so a scratch build can never
    silently fall back to the committed source it was meant to perturb.
    """
    text = source.read_text(encoding="utf-8")
    for old, new in replacements:
        assert old in text, f"{old!r} is not in {source.name}, so the scratch build is a no-op"
        text = text.replace(old, new, 1)
    scratch = build / f"scratch_{source.stem}.c"
    scratch.parent.mkdir(parents=True, exist_ok=True)
    scratch.write_text(text, encoding="utf-8")
    return scratch


def _scratch_header(build: Path,
                    replacements: tuple[tuple[str, str], ...]) -> Path:
    """A scratch root holding a perturbed copy of src/render/starfield.h.

    The root is passed to the build ahead of the repository root, so every unit
    of the scratch build sees the perturbed header and nothing else changes.
    """
    root = build / "scratch_header"
    target = root / "src" / "render" / "starfield.h"
    target.parent.mkdir(parents=True, exist_ok=True)
    text = STARFIELD_H.read_text(encoding="utf-8")
    for old, new in replacements:
        assert old in text, f"{old!r} is not in starfield.h, so the scratch build is a no-op"
        text = text.replace(old, new, 1)
    target.write_text(text, encoding="utf-8")
    return root


def _run_scratch(tmp_path: Path,
                 starfield_edits: tuple[tuple[str, str], ...] = (),
                 header_edits: tuple[tuple[str, str], ...] = (),
                 main_edits: tuple[tuple[str, str], ...] = (),
                 ) -> subprocess.CompletedProcess[str]:
    """Build the harness with one of its three sources perturbed, and run it."""
    build = tmp_path / "scratch"
    starfield = (_scratch(build, STARFIELD_C, starfield_edits)
                 if starfield_edits else STARFIELD_C)
    main = _scratch(build, MAIN_C, main_edits) if main_edits else MAIN_C
    include_roots = (ROOT,)
    if header_edits:
        include_roots = (_scratch_header(build, header_edits), ROOT)
    executable = _build(build, starfield_source=starfield, main_source=main,
                        include_roots=include_roots)
    return _run(executable)


# ---- the reference maths: the projection in float32, mirrored -------------------

RAD_PER_DEGREE = precision.F32_RAD_PER_DEG


def _unit_vector_site(altitude_degrees: float,
                      azimuth_degrees: float) -> tuple[float, float, float]:
    """starfield_unit_vector in float32: the site-frame direction of an alt/az place."""
    altitude_radians = precision.f32(altitude_degrees * RAD_PER_DEGREE)
    azimuth_radians = precision.f32(azimuth_degrees * RAD_PER_DEGREE)
    cos_altitude = precision.cosf(altitude_radians)
    north = precision.f32(cos_altitude * precision.cosf(azimuth_radians))
    east = precision.f32(cos_altitude * precision.sinf(azimuth_radians))
    up = precision.sinf(altitude_radians)
    return north, east, up


def _look_basis(azimuth_degrees: float, altitude_degrees: float) -> tuple[
    tuple[float, float, float], tuple[float, float, float], tuple[float, float, float],
    float, float,
]:
    """starfield_build_basis in float32: the look triad and the two half-field tangents."""
    altitude_radians = precision.f32(altitude_degrees * RAD_PER_DEGREE)
    azimuth_radians = precision.f32(azimuth_degrees * RAD_PER_DEGREE)
    sin_altitude = precision.sinf(altitude_radians)
    cos_altitude = precision.cosf(altitude_radians)
    sin_azimuth = precision.sinf(azimuth_radians)
    cos_azimuth = precision.cosf(azimuth_radians)
    forward = (precision.f32(cos_altitude * cos_azimuth),
               precision.f32(cos_altitude * sin_azimuth), sin_altitude)
    right = (precision.f32(-sin_azimuth), cos_azimuth, 0.0)
    up = (precision.f32(-sin_altitude * cos_azimuth),
          precision.f32(-sin_altitude * sin_azimuth), cos_altitude)
    tan_half_fov_x = precision.f32(math.tan(precision.f32(FOV_X_DEGREES * 0.5 * RAD_PER_DEGREE)))
    tan_half_fov_y = precision.f32(math.tan(precision.f32(FOV_Y_DEGREES * 0.5 * RAD_PER_DEGREE)))
    return forward, right, up, tan_half_fov_x, tan_half_fov_y


BASIS = _look_basis(LABEL_VIEW_AZIMUTH_DEGREES, LABEL_VIEW_ALTITUDE_DEGREES)


def _dot(first: tuple[float, float, float], second: tuple[float, float, float]) -> float:
    """enu_dot in float32, left to right as the C expression evaluates it."""
    total = precision.f32(first[0] * second[0])
    total = precision.f32(total + precision.f32(first[1] * second[1]))
    return precision.f32(total + precision.f32(first[2] * second[2]))


def _project(anchor: tuple[float, float, float],
             basis: tuple[tuple[float, float, float], tuple[float, float, float],
                          tuple[float, float, float], float, float] = BASIS,
             *, reserved_max_x: float = RESERVED_MAX_X,
             reserved_max_y: float = RESERVED_MAX_Y,
             cull_epsilon: float = CULL_FORWARD_EPSILON,
             ) -> tuple[float, float, int, str]:
    """starfield_label_place in float32: the projection plus the label rule.

    Returns (x, y, visible, category), the category one of "behind" (the forward
    component is not clearly positive), "off-screen" (the projection lands off
    the 320x240 screen), "reserved" (it lands in the reserved readout rectangle)
    or "visible"; a culled placement carries x and y at 0, as the helper zeroes
    every record it does not mark visible.
    """
    forward, right, up, tan_half_fov_x, tan_half_fov_y = basis
    forward_component = _dot(anchor, forward)
    right_component = _dot(anchor, right)
    up_component = _dot(anchor, up)

    if forward_component <= cull_epsilon:
        return 0.0, 0.0, 0, "behind"

    x = precision.f32(SCREEN_HALF_WIDTH
                      + precision.f32(precision.f32(right_component / forward_component)
                                      * precision.f32(SCREEN_HALF_WIDTH / tan_half_fov_x)))
    y = precision.f32(SCREEN_HALF_HEIGHT
                      - precision.f32(precision.f32(up_component / forward_component)
                                      * precision.f32(SCREEN_HALF_HEIGHT / tan_half_fov_y)))

    on_screen = 0.0 <= x <= SCREEN_MAX_X and 0.0 <= y <= SCREEN_MAX_Y
    if not on_screen:
        return 0.0, 0.0, 0, "off-screen"
    if x < reserved_max_x and y < reserved_max_y:
        return 0.0, 0.0, 0, "reserved"
    return x, y, 1, "visible"


def _anchor_altaz(ra_hours: float, dec_degrees: float, jd: float, lst_hours: float,
                  latitude_degrees: float) -> tuple[float, float]:
    """The of-date horizon place of a J2000 place: sky_precess then the horizon
    conversion, the anchor chain starfield_label_anchor runs."""
    of_date_ra, of_date_dec = coordinates.precess(ra_hours, dec_degrees, jd)
    return coordinates.altaz_from_equatorial(of_date_ra, of_date_dec, lst_hours,
                                             latitude_degrees)


def _azimuth_gap_degrees(first: float, second: float) -> float:
    """The smallest angle between two azimuths, wrapping at 360 degrees."""
    gap = abs(first - second) % 360.0
    return min(gap, 360.0 - gap)


@pytest.fixture(scope="session")
def instant(beacon) -> tuple[float, float]:
    """The fixed instant's Julian date and Beacon local sidereal time, in double."""
    jd = timeutils.julian_date_from_utc(LABEL_INSTANT)
    return jd, timeutils.lst_hours(timeutils.gmst_hours(jd), beacon.longitude_degrees)


@pytest.fixture(scope="session")
def label_harness_output() -> str:
    """Build and run tests/c/render_main.c once per session, into build/c/.

    The objects and the binary land in the same directory and under the same
    names `make test-c` uses, so the gate compiles exactly the translation units
    the render layer is made of, with the same flags.
    """
    BUILD_DIR.mkdir(parents=True, exist_ok=True)
    executable = _build(BUILD_DIR)
    assert executable == HARNESS, executable
    run = _run(executable)
    assert run.returncode == 0, f"the render harness failed:\n{run.stdout}\n{run.stderr}"
    assert not run.stderr.strip(), f"the render harness writes stderr:\n{run.stderr}"
    return run.stdout


def _rows(stdout: str) -> list[dict[str, str]]:
    rows = []
    for line in stdout.splitlines():
        match = ROW_RE.match(line)
        if match is not None:
            rows.append({"state": match["state"], "line": line, "rest": match["rest"]})
    return rows


def _label_row_states(stdout: str) -> dict[str, str]:
    """The state of every label check row, by check name."""
    states = {}
    for row in _rows(stdout):
        for name in LABEL_CHECKS:
            if row["rest"] == name or row["rest"].startswith(f"{name} "):
                states[name] = row["state"]
    return states


def _label_rows(stdout: str) -> dict[int, dict[str, str]]:
    """The printed `label case=...` rows by case index."""
    return {int(match["case"]): match
            for match in (m.groupdict() for m in LABEL_ROW_RE.finditer(stdout))}


def _labelstar_rows(stdout: str) -> list[dict[str, str]]:
    """The printed `labelstar index=...` rows, in printed order."""
    return [m.groupdict() for m in LABELSTAR_ROW_RE.finditer(stdout)]


# ---- the declarations and the constants -----------------------------------------


def test_label_helpers_are_declared_and_defined() -> None:
    """The two helpers are part of the header's contract, not of one .c file.

    A declaration without a definition, or a definition without a declaration,
    would leave the draw stage (US-5's next bead) compiling against a contract
    that does not exist, so the gate holds both sides of each helper.
    """
    header = STARFIELD_H.read_text(encoding="utf-8")
    source = STARFIELD_C.read_text(encoding="utf-8")

    assert re.search(
        r"void\s+starfield_label_anchor\s*\(\s*float\s+ra_hours\s*,"
        r"\s*float\s+dec_degrees\s*,\s*const\s+struct\s+sky_time\s+\*\s*time\s*,"
        r"\s*struct\s+star_unit_vector\s+\*\s*out\s*\)\s*;",
        header,
    ), "starfield_label_anchor is not declared in src/render/starfield.h"
    assert re.search(
        r"void\s+starfield_label_place\s*\(\s*const\s+struct\s+star_unit_vector\s+\*\s*anchor\s*,"
        r"\s*const\s+struct\s+star_basis\s+\*\s*basis\s*,"
        r"\s*struct\s+star_screen\s+\*\s*out\s*\)\s*;",
        header,
    ), "starfield_label_place is not declared in src/render/starfield.h"

    assert re.search(r"void\s+starfield_label_anchor\s*\([^;{]*\)\s*\{", source), (
        "starfield_label_anchor is not defined in src/render/starfield.c"
    )
    assert re.search(r"void\s+starfield_label_place\s*\([^;{]*\)\s*\{", source), (
        "starfield_label_place is not defined in src/render/starfield.c"
    )


def test_label_constants_are_the_prds_ones() -> None:
    """The rule constants are the PRD's, read back out of the header, and they
    cover what they claim to.

    docs/specs/N64P-6-prd.yaml EPIC-3 fixes the reserved readout rectangle at
    x < 120 and y < 42, covering the readout printed at (8, 12) and both fail()
    lines at (8, 12) and (8, 28); the glyph metrics state the built-in debug
    monospace font's own numbers (6 px advance, 8-row bitmap), which the draw
    stage's text width and height come from.  The gate reads the constants back
    out of the header rather than restating them, so a moved bound moves the
    gate's expectation with it -- and this test is what keeps the moved bound
    from being anything but the PRD's.
    """
    assert RESERVED_MAX_X == PRD_RESERVED_MAX_X
    assert RESERVED_MAX_Y == PRD_RESERVED_MAX_Y
    assert GLYPH_ADVANCE_PX == PRD_GLYPH_ADVANCE_PX > 0.0
    assert GLYPH_HEIGHT_PX == PRD_GLYPH_HEIGHT_PX > 0.0

    for readout_x, readout_y in READOUT_POSITIONS:
        assert readout_x < RESERVED_MAX_X and readout_y < RESERVED_MAX_Y, (
            f"the reserved rectangle does not cover the readout position "
            f"({readout_x}, {readout_y})"
        )


# ---- the harness build and run ---------------------------------------------------


def test_label_harness_compiles_and_runs(tmp_path: Path) -> None:
    """The harness builds warning-free under the library's own flags and runs.

    The build is the library's: `-std=c99 -Wall -Wextra -Werror -O2 -I .` over
    the seven src/sky/ units, src/render/starfield.c and tests/c/render_main.c,
    linked with -lm -- so the label helpers are proven host-testable without
    libdragon, as EPIC-3's acceptance criteria require.  The run must exit 0
    with no stderr, every label check must pass, and the printed rows must be
    exactly the seven placement cases and one row per committed name-table star,
    in table order.
    """
    executable = _build(tmp_path / "build")
    run = _run(executable)
    assert run.returncode == 0, f"the render harness failed:\n{run.stdout}\n{run.stderr}"
    assert not run.stderr.strip(), f"the render harness writes stderr:\n{run.stderr}"

    counter = COUNTER_RE.search(run.stdout)
    assert counter is not None, f"the harness printed no check counter:\n{run.stdout}"
    assert counter["failures"] == "0", f"the harness reports failures:\n{run.stdout}"
    result = RESULT_RE.search(run.stdout)
    assert result is not None and result["result"] == "PASS", run.stdout

    states = _label_row_states(run.stdout)
    assert set(states) == set(LABEL_CHECKS), (
        f"the harness printed {sorted(states)}, expected the {len(LABEL_CHECKS)} "
        f"label checks:\n{run.stdout}"
    )
    assert all(state == "PASS" for state in states.values()), (
        f"a label check failed:\n{run.stdout}"
    )

    label_rows = _label_rows(run.stdout)
    assert len(label_rows) == LABEL_CASE_COUNT, (
        f"the harness printed {len(label_rows)} label rows, expected "
        f"{LABEL_CASE_COUNT}\n{run.stdout}"
    )
    assert sorted(label_rows) == list(range(LABEL_CASE_COUNT))

    star_rows = _labelstar_rows(run.stdout)
    assert len(star_rows) == len(TABLE), (
        f"the harness printed {len(star_rows)} labelstar rows, expected "
        f"{len(TABLE)}\n{run.stdout}"
    )
    for position, row in enumerate(star_rows):
        assert int(row["index"]) == position, f"labelstar row {position} is misordered"
        assert int(row["hr"]) == TABLE[position][0], (
            f"labelstar row {position} carries HR {row['hr']}, the committed "
            f"table's row {position} is HR {TABLE[position][0]}"
        )


# ---- the rows against the reference ---------------------------------------------


def test_label_rows_match_the_projection_reference(label_harness_output: str) -> None:
    """Every printed placement row is the float32 projection reference's.

    Tolerance: the PRD's US-5 band, 1e-3 px on the printed coordinates -- the
    rows are float32 projections under `%.6f`, and the reference mirrors
    starfield_project_vector's arithmetic step for step in float32, so the two
    agree to the last printed digit modulo the mirror's own rounding.
    """
    for case, row in sorted(_label_rows(label_harness_output).items()):
        anchor = _unit_vector_site(float(row["alt"]), float(row["az"]))
        want_x, want_y, want_visible, _category = _project(anchor)
        assert float(row["x"]) == pytest.approx(want_x, abs=TOL_PRINT_PX), (
            f"label case {case}: printed x={row['x']}, reference {want_x}"
        )
        assert float(row["y"]) == pytest.approx(want_y, abs=TOL_PRINT_PX), (
            f"label case {case}: printed y={row['y']}, reference {want_y}"
        )
        assert int(row["visible"]) == want_visible, (
            f"label case {case}: printed visible={row['visible']}, reference "
            f"{want_visible} ({_category})"
        )


def test_label_star_rows_match_the_committed_table(
    label_harness_output: str, instant: tuple[float, float], beacon
) -> None:
    """Every committed star's row is the anchor chain's and the projection's.

    The anchor's own alt/az is held to 0.01 deg against the of-date horizon
    place recomputed from the committed J2000 row -- precess, then the horizon
    conversion at Beacon -- and the printed pixels to 1e-3 px against the
    float32 projection of the printed anchor's own unit vector, the PRD's US-5
    band.  Holding the two apart is what the harness prints the anchor for: a
    wrong frame fails the alt/az half, a wrong projection fails the pixel half,
    and neither hides behind the other.
    """
    jd, lst_hours = instant
    star_rows = _labelstar_rows(label_harness_output)
    assert len(star_rows) == len(TABLE)

    for position, row in enumerate(star_rows):
        hr, _name, ra_hours, dec_degrees = TABLE[position]
        assert int(row["index"]) == position
        assert int(row["hr"]) == hr

        want_alt, want_az = _anchor_altaz(ra_hours, dec_degrees, jd, lst_hours,
                                          beacon.latitude_degrees)
        assert float(row["alt"]) == pytest.approx(want_alt, abs=TOL_ANCHOR_DEG), (
            f"HR {hr}: printed altitude {row['alt']}, reference {want_alt}"
        )
        assert _azimuth_gap_degrees(float(row["az"]), want_az) <= TOL_ANCHOR_DEG, (
            f"HR {hr}: printed azimuth {row['az']}, reference {want_az}"
        )

        anchor = _unit_vector_site(float(row["alt"]), float(row["az"]))
        want_x, want_y, want_visible, _category = _project(anchor)
        assert float(row["x"]) == pytest.approx(want_x, abs=TOL_PRINT_PX), (
            f"HR {hr}: printed x={row['x']}, reference {want_x}"
        )
        assert float(row["y"]) == pytest.approx(want_y, abs=TOL_PRINT_PX), (
            f"HR {hr}: printed y={row['y']}, reference {want_y}"
        )
        assert int(row["visible"]) == want_visible, (
            f"HR {hr}: printed visible={row['visible']}, reference {want_visible} "
            f"({_category})"
        )


def test_label_rows_cover_every_culling_rule(label_harness_output: str) -> None:
    """The printed rows witness all four outcomes of the placement rule.

    A rule no row exercises is a rule the gate does not hold: the seven cases
    and the 25 committed stars together must cover the behind-view cull, the
    off-screen cull, the reserved-rectangle cull and a visible placement, so
    that turning any one of them off changes a printed row (the perturbation
    tests below).
    """
    categories = set()
    for row in _label_rows(label_harness_output).values():
        anchor = _unit_vector_site(float(row["alt"]), float(row["az"]))
        categories.add(_project(anchor)[3])
    for row in _labelstar_rows(label_harness_output):
        anchor = _unit_vector_site(float(row["alt"]), float(row["az"]))
        categories.add(_project(anchor)[3])
    assert categories == {"behind", "off-screen", "reserved", "visible"}, (
        f"the printed rows witness only {sorted(categories)}"
    )


# ---- the perturbations: each rule is load-bearing --------------------------------


def test_reserved_rule_is_load_bearing(tmp_path: Path) -> None:
    """With the reserved-rectangle rule off, case 3 prints its projection.

    The scratch build replaces the rectangle test with one nothing can land in
    (`x < 0 and y < 0`), keeping both parameters used so -Wextra stays quiet.
    Case 3 -- the case the rule exists for -- must then print visible 1 at its
    projected position, inside the committed reserved rectangle, which is the
    proof that only the rule was culling it; the committed expectation for that
    row is visible 0, so the harness exits 1 on exactly that one check.
    """
    run = _run_scratch(tmp_path, starfield_edits=(
        ("    return x < STARFIELD_LABEL_RESERVED_MAX_X\n"
         "           && y < STARFIELD_LABEL_RESERVED_MAX_Y;",
         "    return x < 0.0f && y < 0.0f;"),
    ))
    assert run.returncode == 1, (
        f"disabling the reserved rule changed nothing:\n{run.stdout}\n{run.stderr}"
    )

    states = _label_row_states(run.stdout)
    failed = {name for name, state in states.items() if state == "FAIL"}
    assert failed == {
        "label: an anchor in the reserved readout rectangle is culled"
        " (visible 0, x and y at 0)"
    }, f"disabling the reserved rule failed more than its own check: {sorted(failed)}"

    row = _label_rows(run.stdout)[3]
    assert int(row["visible"]) == 1, f"case 3 is still culled:\n{run.stdout}"
    assert 0.0 <= float(row["x"]) < RESERVED_MAX_X, row
    assert 0.0 <= float(row["y"]) < RESERVED_MAX_Y, row


def test_reserved_x_bound_is_load_bearing(tmp_path: Path) -> None:
    """Widening the reserved rectangle's x bound swallows case 4.

    Case 4 lands at x just past the committed bound (the witness for "clear of
    the rectangle in x"); at a bound of 220 it lands inside the rectangle and
    is culled, so the x-clear check fails and the harness exits 1.  The y bound
    is untouched, so case 3 stays culled and the one committed visible star --
    Rigel, HR 1713, at y past the y bound -- stays visible: the bound read from
    the header is the bound the rule runs with, and only it.
    """
    run = _run_scratch(tmp_path, header_edits=(
        ("#define STARFIELD_LABEL_RESERVED_MAX_X 120.0f",
         "#define STARFIELD_LABEL_RESERVED_MAX_X 220.0f"),
    ))
    assert run.returncode == 1, (
        f"widenening the x bound changed nothing:\n{run.stdout}\n{run.stderr}"
    )

    states = _label_row_states(run.stdout)
    failed = {name for name, state in states.items() if state == "FAIL"}
    assert failed == {"label: an anchor clear of the reserved rectangle in x is visible"}, (
        f"widening the x bound failed more than its own check: {sorted(failed)}"
    )

    rows = _label_rows(run.stdout)
    assert int(rows[4]["visible"]) == 0, f"case 4 is still visible:\n{run.stdout}"
    assert int(rows[3]["visible"]) == 0, f"case 3 is no longer culled:\n{run.stdout}"
    rigel = next(row for row in _labelstar_rows(run.stdout) if int(row["hr"]) == 1713)
    assert int(rigel["visible"]) == 1, f"Rigel is culled by the x bound:\n{run.stdout}"


def test_reserved_y_bound_is_load_bearing(tmp_path: Path) -> None:
    """Widening the reserved rectangle's y bound swallows case 5 and Rigel.

    Case 5 lands at y just past the committed bound (the witness for "clear of
    the rectangle in y"); at a bound of 142 it lands inside the rectangle and is
    culled, so the y-clear check fails.  Rigel -- the one committed visible
    star, at x past neither bound but y past the committed one -- then lands in
    the rectangle too and its row flips to visible 0, disagreeing with the
    committed expectation the oracle holds: the bound is load-bearing for the
    committed data, not only for the hand-picked cases.
    """
    run = _run_scratch(tmp_path, header_edits=(
        ("#define STARFIELD_LABEL_RESERVED_MAX_Y 42.0f",
         "#define STARFIELD_LABEL_RESERVED_MAX_Y 142.0f"),
    ))
    assert run.returncode == 1, (
        f"widenening the y bound changed nothing:\n{run.stdout}\n{run.stderr}"
    )

    states = _label_row_states(run.stdout)
    failed = {name for name, state in states.items() if state == "FAIL"}
    assert failed == {"label: an anchor clear of the reserved rectangle in y is visible"}, (
        f"widening the y bound failed more than its own check: {sorted(failed)}"
    )

    rows = _label_rows(run.stdout)
    assert int(rows[5]["visible"]) == 0, f"case 5 is still visible:\n{run.stdout}"
    rigel = next(row for row in _labelstar_rows(run.stdout) if int(row["hr"]) == 1713)
    assert int(rigel["visible"]) == 0, f"Rigel is still visible under the wide bound:\n{run.stdout}"


def test_behind_view_cull_is_load_bearing(tmp_path: Path) -> None:
    """With the behind-view cull weakened, the antipode projects to the centre.

    The scratch build moves the cull band's far edge to -1e6, so nothing behind
    the view is culled any more: case 1 -- the look direction's antipode --
    must then print visible 1 at the projection its own forward component
    implies, the screen centre (the antipode of the look direction projects to
    the centre of the gnomonic map), and the behind-view check fails.
    """
    run = _run_scratch(tmp_path, starfield_edits=(
        ("    if (forward_component <= STARFIELD_CULL_FORWARD_EPSILON) {",
         "    if (forward_component <= -1000000.0f) {"),
    ))
    assert run.returncode == 1, (
        f"weakening the behind-view cull changed nothing:\n{run.stdout}\n{run.stderr}"
    )

    states = _label_row_states(run.stdout)
    failed = {name for name, state in states.items() if state == "FAIL"}
    assert failed == {
        "label: an anchor behind the view is culled (visible 0, x and y at 0)"
    }, f"weakening the behind-view cull failed more than its own check: {sorted(failed)}"

    row = _label_rows(run.stdout)[1]
    assert int(row["visible"]) == 1, f"case 1 is still culled:\n{run.stdout}"
    assert float(row["x"]) == pytest.approx(SCREEN_HALF_WIDTH, abs=0.5), row
    assert float(row["y"]) == pytest.approx(SCREEN_HALF_HEIGHT, abs=0.5), row


def test_off_screen_rule_is_load_bearing(tmp_path: Path) -> None:
    """With the screen's far x bound raised, case 2 and Fomalhaut print.

    The scratch build raises STARFIELD_SCREEN_MAX_X from 319 to 3000, so the
    projection of case 2 -- which lands just past column 319 -- is no longer
    off-screen: the case prints visible 1 at its projected position, past the
    committed bound, which is the proof that the bound was what culled it.  The
    committed star Fomalhaut (HR 8728, projected at x past 319) flips the same
    way, and the off-screen check fails.
    """
    run = _run_scratch(tmp_path, starfield_edits=(
        ("#define STARFIELD_SCREEN_MAX_X 319.0f",
         "#define STARFIELD_SCREEN_MAX_X 3000.0f"),
    ))
    assert run.returncode == 1, (
        f"raising the screen bound changed nothing:\n{run.stdout}\n{run.stderr}"
    )

    states = _label_row_states(run.stdout)
    failed = {name for name, state in states.items() if state == "FAIL"}
    assert failed == {
        "label: an anchor off the 320x240 screen is culled (visible 0, x and y at 0)"
    }, f"raising the screen bound failed more than its own check: {sorted(failed)}"

    row = _label_rows(run.stdout)[2]
    assert int(row["visible"]) == 1, f"case 2 is still culled:\n{run.stdout}"
    assert float(row["x"]) > SCREEN_MAX_X, (
        f"case 2 prints inside the committed bound, so the bound was not what "
        f"culled it: {row}"
    )
    fomalhaut = next(row for row in _labelstar_rows(run.stdout) if int(row["hr"]) == 8728)
    assert int(fomalhaut["visible"]) == 1, (
        f"Fomalhaut is still culled under the raised bound:\n{run.stdout}"
    )


def test_screen_y_bound_is_load_bearing(tmp_path: Path) -> None:
    """With the screen's far y bound lowered, case 6 is culled off-screen.

    Case 6 -- below the horizon, in front of the view -- lands at y 236.6, past
    the lowered bound of 230: the on-screen test culls it, so the below-horizon
    check fails and the harness exits 1.  The committed bound keeps the case
    visible, so the row disagrees with the committed expectation the oracle
    holds: the bound is the one the on-screen test runs with.
    """
    run = _run_scratch(tmp_path, starfield_edits=(
        ("#define STARFIELD_SCREEN_MAX_Y 239.0f",
         "#define STARFIELD_SCREEN_MAX_Y 230.0f"),
    ))
    assert run.returncode == 1, (
        f"lowering the y bound changed nothing:\n{run.stdout}\n{run.stderr}"
    )

    states = _label_row_states(run.stdout)
    failed = {name for name, state in states.items() if state == "FAIL"}
    assert failed == {
        "label: a below-horizon anchor in front of the view is visible"
    }, f"lowering the y bound failed more than its own check: {sorted(failed)}"

    row = _label_rows(run.stdout)[6]
    assert int(row["visible"]) == 0, f"case 6 is still visible:\n{run.stdout}"
    anchor = _unit_vector_site(float(row["alt"]), float(row["az"]))
    _x, _y, want_visible, want_category = _project(anchor)
    assert (want_visible, want_category) == (1, "visible"), (
        "the committed expectation is not a visible placement, so the row could "
        "not disagree with it"
    )


def test_centre_witness_is_load_bearing(tmp_path: Path) -> None:
    """Moving case 0's witness off the look direction fails the centre check.

    The centre check holds case 0 -- the anchor at the look direction -- to the
    screen centre.  Moving the witness one degree off the look direction keeps
    it visible but off-centre by 2.4 px, past the harness's 0.5 px centre band,
    and the check fails: the check reads its witness and holds it to the
    centre, not to any visible position.
    """
    run = _run_scratch(tmp_path, main_edits=(
        ("    { 30.0f, 180.0f },   /* 0: at the look direction -- the screen centre */",
         "    { 30.0f, 179.0f },   /* 0: perturbed one degree off the look direction */"),
    ))
    assert run.returncode == 1, (
        f"moving the centre witness changed nothing:\n{run.stdout}\n{run.stderr}"
    )

    states = _label_row_states(run.stdout)
    failed = {name for name, state in states.items() if state == "FAIL"}
    assert failed == {
        "label: an anchor at the look direction is visible at the screen centre"
    }, f"moving the centre witness failed more than its own check: {sorted(failed)}"

    row = _label_rows(run.stdout)[0]
    assert int(row["visible"]) == 1, f"the perturbed witness is culled:\n{run.stdout}"
    assert abs(float(row["x"]) - SCREEN_HALF_WIDTH) > 0.5, (
        f"the perturbed witness is still at the centre:\n{row}"
    )


def test_anchor_precession_is_load_bearing(
    tmp_path: Path, instant: tuple[float, float], beacon
) -> None:
    """With the anchor's precession skipped, the frame check fails.

    The scratch build replaces the sky_precess call with a pass-through of the
    J2000 place, so every committed star's anchor is the unit vector of its
    J2000 alt/az instead of its of-date one -- degrees away from the committed
    expectation for all 25 rows at this instant, 26.9 years past J2000.  The
    frame check -- the helper against the composition it must be -- fails, and
    so does the harness.
    """
    run = _run_scratch(tmp_path, starfield_edits=(
        ("    sky_precess(ra_hours, dec_degrees, time, &of_date);",
         "    of_date.ra_hours = ra_hours;\n    of_date.dec_degrees = dec_degrees;"),
    ))
    assert run.returncode == 1, (
        f"skipping the anchor precession changed nothing:\n{run.stdout}\n{run.stderr}"
    )

    states = _label_row_states(run.stdout)
    failed = {name for name, state in states.items() if state == "FAIL"}
    assert failed == {
        "label: every committed star anchor is the unit vector of its"
        " precessed alt/az"
    }, f"skipping the precession failed more than the frame check: {sorted(failed)}"

    jd, lst_hours = instant
    drifted = 0
    for row in _labelstar_rows(run.stdout):
        _hr, _name, ra_hours, dec_degrees = TABLE[int(row["index"])]
        want_alt, want_az = _anchor_altaz(ra_hours, dec_degrees, jd, lst_hours,
                                          beacon.latitude_degrees)
        if (abs(float(row["alt"]) - want_alt) > TOL_ANCHOR_DEG
                or _azimuth_gap_degrees(float(row["az"]), want_az) > TOL_ANCHOR_DEG):
            drifted += 1
    assert drifted > 0, (
        f"no labelstar row drifted from its of-date anchor:\n{run.stdout}"
    )
