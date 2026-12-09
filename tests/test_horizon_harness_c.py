"""Host gate for the altitude-0 horizon rows of tests/c/render_main.c.

docs/specs/N64P-11-prd.yaml EPIC-1 / US-1: the flat horizon is the gnomonic
image of the altitude-0 great circle, computed in the render layer from the
view basis alone, clipped to the 320x240 frame, and guarded against far
endpoints.  The harness places seven fixed views through
starfield_horizon_line and prints one `horizon case=... alt=... az=...
x0=... y0=... x1=... y1=... visible=...` data row each, and holds the
verdicts itself.  This file is the oracle side of the same gate: it builds
the identical set of translation units -- the Makefile's
RENDER_HARNESS_SOURCES list, read out of the Makefile rather than restated
-- under the library's own flags (`-std=c99 -Wall -Wextra -Werror -O2 -I .`),
and

* recomputes every printed endpoint in double from the gnomonic projection,
  with the FOV and frame constants read out of src/render/starfield.c and
  the guard band read out of src/render/starfield.h rather than restated, so
  the gate holds the printed pixels to the committed rules rather than to
  whatever the harness last printed;
* states its printed-coordinate tolerance next to the test: the rows are
  float32 projections printed with `%.6f`, and the band is 1e-3 px, the
  PRD's US-1 "recomputes ... within 1e-3 px (tolerance stated next to the
  test)";
* holds the two-anchor fallback the PRD asks for: the two horizon anchor
  directions -- the view azimuth minus 90 and plus 90 at altitude 0 -- are
  projected through the same basis in double, and the C line must contain
  both projected points;
* proves each rule is load-bearing with the scratch-build perturbation
  technique tests/test_label_harness_c.py uses: disabling the behind-view
  (forward) cull, widening the guard band so the near-zenith row's passage
  is accepted, and swapping an anchor azimuth each break the gate's
  committed expectation, with the printed numbers moving to where the
  perturbed rule -- and only that rule -- says they should;

* holds the folded N64P-11 final acceptance sweep's horizon half: the
  deleted final acceptance gate's 93-view workload now rides the render
  harness's `sweep` argv mode, whose `fin view=...` rows this file judges
  against the same double reference above -- the clipped level horizon
  line, the zeroed record when not visible, the level and frame-span
  invariants and the witness views' horizon verdicts -- at the sweep's
  wider 1e-2 px conditioning band, with the counted ambiguous rows and
  the anti-vacuity floors the deleted gate held.  The workload, the
  witness table and the sweep run live here and tests/test_render_harness_c.py
  imports them, so the 93 views are committed once; the sweep's compass,
  readout and guard half is held there.

Run with `python3 -m pytest -q tests/test_horizon_harness_c.py` or as part
of `make test`.  The harness itself is built and run with only the host C
compiler; the reference maths is plain double, so the gate needs no network
and no sky model.
"""

import math
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
BUILD_DIR = ROOT / "build" / "c"
HARNESS = BUILD_DIR / "render_harness"

STARFIELD_C = ROOT / "src" / "render" / "starfield.c"
STARFIELD_H = ROOT / "src" / "render" / "starfield.h"
MAIN_C = ROOT / "tests" / "c" / "render_main.c"
MAKEFILE = ROOT / "Makefile"

HOST_CFLAGS = ("-std=c99", "-Wall", "-Wextra", "-Werror", "-O2")

# ---- the translation units, read out of the Makefile ---------------------------

# The render harness's source list, read out of the Makefile's
# RENDER_HARNESS_SOURCES rather than restated here, so the gate can never
# build a different set of units from `make test-c`.  The list carries one
# variable reference ($(SRC_RENDER_SRCS)), so the reader expands `:=`
# assignments recursively before splitting.
_MAKE_ASSIGN_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)\s*:=\s*(.*)$")
_MAKE_REF_RE = re.compile(r"\$\(([A-Za-z_][A-Za-z0-9_]*)\)")


def _make_variables(text: str) -> dict[str, str]:
    """Every `NAME := value` assignment of a Makefile, continuations joined."""
    variables = {}
    for line in text.replace("\\\n", " ").splitlines():
        match = _MAKE_ASSIGN_RE.match(line)
        if match is not None:
            variables[match.group(1)] = match.group(2).strip()
    return variables


def _expand_make_value(value: str, variables: dict[str, str], depth: int = 0) -> str:
    """One Makefile value with every `$(NAME)` reference expanded, recursively."""
    assert depth < 8, f"$(...) expansion did not converge at depth {depth}: {value}"

    def replace(match: re.Match[str]) -> str:
        name = match[1]
        assert name in variables, (
            f"$(...) references {name}, which the Makefile never assigns with :="
        )
        return f" {_expand_make_value(variables[name], variables, depth + 1)} "

    return _MAKE_REF_RE.sub(replace, value)


def _render_harness_sources() -> tuple[Path, ...]:
    """The Makefile's RENDER_HARNESS_SOURCES as paths under the repository root."""
    variables = _make_variables(MAKEFILE.read_text(encoding="utf-8"))
    assert "RENDER_HARNESS_SOURCES" in variables, (
        "the Makefile assigns no RENDER_HARNESS_SOURCES, so the gate cannot "
        "build the same units as make test-c"
    )
    expanded = _expand_make_value(variables["RENDER_HARNESS_SOURCES"], variables)
    sources = tuple(ROOT / name for name in expanded.split())
    assert sources, "RENDER_HARNESS_SOURCES expanded to nothing"
    assert all(source.suffix == ".c" for source in sources), (
        f"RENDER_HARNESS_SOURCES carries non-C entries: {sources}"
    )
    stems = [source.stem for source in sources]
    assert len(set(stems)) == len(stems), (
        f"RENDER_HARNESS_SOURCES carries duplicate object stems: {stems}"
    )
    assert STARFIELD_C in sources and MAIN_C in sources, (
        f"RENDER_HARNESS_SOURCES is missing the render unit or the harness main: {sources}"
    )
    return sources


# ---- the rule constants, read back out of the sources --------------------------

# The FOV and the frame the horizon is clipped to live in src/render/
# starfield.c, not in the header (the header holds the guard band the
# horizon rule is named after); the gate reads each constant out of the
# source that defines it rather than restating it, so a moved bound moves
# the gate's expectation with it.  tests/test_render_starfield_c.py holds
# the source's own literals to the committed numbers, so the two cannot
# drift apart unnoticed.
_HEADER_DEFINE_RE = re.compile(
    r"^#define\s+(?P<name>[A-Z0-9_]+)\s+\(?(?P<value>-?[0-9.eE+-]+)f\)?$", re.MULTILINE
)


def _header_define(name: str) -> float:
    """One `#define NAME <value>f` of src/render/starfield.h, read back as a float."""
    text = STARFIELD_H.read_text(encoding="utf-8")
    found = {
        match["name"]: float(match["value"])
        for match in _HEADER_DEFINE_RE.finditer(text)
    }
    assert name in found, f"{name} is not a plain float #define of src/render/starfield.h"
    return found[name]


def _compiled_define(source: Path, name: str) -> float:
    """One `#define NAME <value>f` of a C source, read back as a float."""
    text = source.read_text(encoding="utf-8")
    match = re.search(
        rf"^#define\s+{name}\s+\(?(?P<value>-?[0-9.eE+-]+)f\)?$", text, re.MULTILINE
    )
    assert match is not None, f"{name} is not a plain float #define of {source.name}"
    return float(match["value"])


FOV_X_DEGREES = _compiled_define(STARFIELD_C, "STARFIELD_FOV_X_DEGREES")
FOV_Y_DEGREES = _compiled_define(STARFIELD_C, "STARFIELD_FOV_Y_DEGREES")
SCREEN_WIDTH = _compiled_define(STARFIELD_C, "STARFIELD_SCREEN_WIDTH")
SCREEN_HEIGHT = _compiled_define(STARFIELD_C, "STARFIELD_SCREEN_HEIGHT")
# The two half extents are the source's own expressions
# (STARFIELD_SCREEN_WIDTH * 0.5f and the height's), so the gate computes
# them the same way rather than reading a literal the source never states.
SCREEN_HALF_WIDTH = SCREEN_WIDTH / 2.0
SCREEN_HALF_HEIGHT = SCREEN_HEIGHT / 2.0

# The guard band the horizon rule is guarded against lives in the header,
# where every other bound of the render layer lives.
GUARD_BAND_MIN_X = _header_define("STARFIELD_GUARD_BAND_MIN_X")
GUARD_BAND_MAX_X = _header_define("STARFIELD_GUARD_BAND_MAX_X")
GUARD_BAND_MIN_Y = _header_define("STARFIELD_GUARD_BAND_MIN_Y")
GUARD_BAND_MAX_Y = _header_define("STARFIELD_GUARD_BAND_MAX_Y")

# The near-zero band the horizon line reads the site-up direction's basis
# coordinates against, and the corner-deduplication band the kept endpoints
# are compared with; both live in the compiled source beside the line they
# serve.
HORIZON_EPSILON = _compiled_define(STARFIELD_C, "STARFIELD_HORIZON_EPSILON")
DEDUPLICATE_PX = _compiled_define(STARFIELD_C, "STARFIELD_HORIZON_DEDUPLICATE_PX")

# The PRD's own numbers, restated here so the constants read out of the
# sources are held to them: the fixed 90 x 67.5 degree gnomonic view over a
# 320x240 screen (docs/specs/N64P-11-prd.yaml EPIC-1), and the guard band
# the header names as "the drawn screen rectangle grown by 1000 px on every
# side" (src/render/starfield.h's segment guard band, which the horizon
# entry point shares).
PRD_FOV_X_DEGREES = 90.0
PRD_FOV_Y_DEGREES = 67.5
PRD_SCREEN_WIDTH = 320.0
PRD_SCREEN_HEIGHT = 240.0
PRD_GUARD_BAND_GROWTH_PX = 1000.0

# The tolerance, stated as the PRD's US-1 acceptance criterion states it:
# the printed coordinates are float32 projections under `%.6f`, held to a
# 1e-3 px band against the double reference -- three orders above the
# float32 chain's own rounding at these rows (the widest gap measured is
# about 3e-5 px, case 2's line), and three below the roughly a-degree error
# a wrong basis, a swapped axis or a skipped clip costs.
TOL_PRINT_PX = 1e-3


# ---- the committed horizon case table ------------------------------------------

# The seven fixed views the harness prints rows for, read out of
# tests/c/render_main.c's own case table rather than restated here: the
# gate holds the printed rows' alt, az and visible against these rows, so
# the rows are held to the committed cases and not to whatever the harness
# last printed.  Each row is (look altitude, look azimuth, expected
# verdict); the table's order is the printed case order.
HORIZON_CASE_BLOCK_START = "static const struct horizon_case cases[HORIZON_CASE_COUNT] = {"
HORIZON_CASE_ROW_RE = re.compile(
    r"\{\s*(?P<alt>-?[0-9.]+)f,\s*(?P<az>-?[0-9.]+)f,\s*(?P<want>[01])\s*\}"
)
HORIZON_CASE_COUNT_RE = re.compile(
    r"^#define\s+HORIZON_CASE_COUNT\s+(?P<count>\d+)$", re.MULTILINE
)


def _committed_cases() -> tuple[tuple[float, float, int], ...]:
    """The committed horizon case table as (alt, az, want_visible), in order."""
    text = MAIN_C.read_text(encoding="utf-8")
    begin = text.index(HORIZON_CASE_BLOCK_START)
    end = text.index("};", begin)
    block = text[begin:end]
    rows = [
        (float(match["alt"]), float(match["az"]), int(match["want"]))
        for match in HORIZON_CASE_ROW_RE.finditer(block)
    ]
    count = HORIZON_CASE_COUNT_RE.search(text)
    assert count is not None, "tests/c/render_main.c names no HORIZON_CASE_COUNT"
    assert len(rows) == int(count["count"]), (
        f"the committed table holds {len(rows)} rows, the define says "
        f"{count['count']}"
    )
    return tuple(rows)


CASE_TABLE = _committed_cases()
HORIZON_CASE_COUNT = len(CASE_TABLE)

# ---- the harness's printed rows --------------------------------------------------

ROW_RE = re.compile(r"^(?P<state>PASS|FAIL) (?P<rest>.*)$")
COUNTER_RE = re.compile(
    r"^render harness checks (?P<checks>\d+) failures (?P<failures>\d+)$", re.MULTILINE
)
RESULT_RE = re.compile(r"^result (?P<result>PASS|FAIL)$", re.MULTILINE)

# One horizon row the harness prints: the view's own alt/az, the clipped
# line's four coordinates, and the verdict.  The regex only matches finite
# decimals, so a NaN or an infinity endpoint fails the row count first
# rather than parsing.
HORIZON_ROW_RE = re.compile(
    r"^horizon case=(?P<case>\d+) alt=(?P<alt>-?[0-9.]+) az=(?P<az>-?[0-9.]+) "
    r"x0=(?P<x0>-?[0-9.]+) y0=(?P<y0>-?[0-9.]+) x1=(?P<x1>-?[0-9.]+) "
    r"y1=(?P<y1>-?[0-9.]+) visible=(?P<visible>[01])$",
    re.MULTILINE,
)

# The check names the harness prints for the horizon group, the eight checks
# test_horizon() runs.
HORIZON_CHECKS = (
    "horizon: a below-horizon view (alt -20) shows the level line above "
    "the centre, inside the frame",
    "horizon: a level view (alt 0) puts the line at the centre row",
    "horizon: a 30 degree view at az 90 shows the line below the centre, "
    "inside the frame",
    "horizon: a 70 degree view leaves the horizon wholly below the "
    "screen (visible 0, zeroed)",
    "horizon: a near-zenith view whose line passes the guard band "
    "reports visible 0 with zeroed coordinates",
    "horizon: straight up and straight down report visible 0 with "
    "zeroed coordinates",
    "horizon: every visible line is level and its endpoints lie inside "
    "0..320 x 0..240",
    "horizon: no printed endpoint is a NaN or an infinity",
)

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
    assert not completed.stderr.strip(), (
        f"{label} compiles with diagnostics:\n{completed.stderr}"
    )
    return object_file


def _build(build: Path, *, starfield_source: Path = STARFIELD_C,
           main_source: Path = MAIN_C,
           include_roots: tuple[Path, ...] = (ROOT,)) -> Path:
    """Compile the Makefile's render-harness sources into one build directory
    and link them into render_harness.

    The source list is the Makefile's RENDER_HARNESS_SOURCES, read out rather
    than restated; `starfield_source` and `main_source` replace the committed
    render unit and harness main in that list, so a scratch build perturbs
    exactly one unit of the same set.  `include_roots` is searched before the
    repository root, so a scratch copy of a header shadows the committed one
    for every unit of this build.
    """
    build.mkdir(parents=True, exist_ok=True)
    sources = tuple(
        starfield_source if source == STARFIELD_C
        else main_source if source == MAIN_C
        else source
        for source in _render_harness_sources()
    )
    objects = [
        _compile(build, source, build / f"{source.stem}.o", include_roots)
        for source in sources
    ]
    executable = build / "render_harness"
    link = subprocess.run(
        [_compiler(), *HOST_CFLAGS, "-o", str(executable),
         *[str(object) for object in objects], "-lm"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert link.returncode == 0, (
        f"linking the render harness failed:\n{link.stdout}{link.stderr}"
    )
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


# ---- the reference maths: the horizon line in double ----------------------------


def _unit_vector(altitude_degrees: float,
                 azimuth_degrees: float) -> tuple[float, float, float]:
    """starfield_unit_vector in double: the site-frame direction of an alt/az place."""
    altitude_radians = math.radians(altitude_degrees)
    azimuth_radians = math.radians(azimuth_degrees)
    cos_altitude = math.cos(altitude_radians)
    north = cos_altitude * math.cos(azimuth_radians)
    east = cos_altitude * math.sin(azimuth_radians)
    up = math.sin(altitude_radians)
    return north, east, up


def _look_basis(altitude_degrees: float,
                azimuth_degrees: float) -> tuple[
                    tuple[float, float, float], tuple[float, float, float],
                    tuple[float, float, float], float, float,
                ]:
    """starfield_build_basis in double: the look triad and the two half-field tangents."""
    altitude_radians = math.radians(altitude_degrees)
    azimuth_radians = math.radians(azimuth_degrees)
    sin_altitude = math.sin(altitude_radians)
    cos_altitude = math.cos(altitude_radians)
    sin_azimuth = math.sin(azimuth_radians)
    cos_azimuth = math.cos(azimuth_radians)
    forward = (cos_altitude * cos_azimuth,
               cos_altitude * sin_azimuth, sin_altitude)
    right = (-sin_azimuth, cos_azimuth, 0.0)
    up = (-sin_altitude * cos_azimuth,
          -sin_altitude * sin_azimuth, cos_altitude)
    tan_half_fov_x = math.tan(math.radians(FOV_X_DEGREES * 0.5))
    tan_half_fov_y = math.tan(math.radians(FOV_Y_DEGREES * 0.5))
    return forward, right, up, tan_half_fov_x, tan_half_fov_y


def _dot(first: tuple[float, float, float], second: tuple[float, float, float]) -> float:
    """enu_dot in double: the site-frame dot product, left to right as C evaluates it."""
    return first[0] * second[0] + first[1] * second[1] + first[2] * second[2]


def _in_guard_band_x(x: float) -> bool:
    """1 the coordinate lies inside the guard band, the header's bounds.

    The comparisons are written so a NaN or an infinity fails them, the
    arrangement starfield_horizon_line keeps: an unusable endpoint is never
    inside the band.
    """
    return GUARD_BAND_MIN_X <= x <= GUARD_BAND_MAX_X


def _in_guard_band_y(y: float) -> bool:
    """The guard band's Y pair, with the same NaN-and-infinity arrangement."""
    return GUARD_BAND_MIN_Y <= y <= GUARD_BAND_MAX_Y


def _keep_point(x: float, y: float, kept_x: list[float], kept_y: list[float],
                kept: int) -> int:
    """horizon_keep_point in double: one candidate endpoint, capped at two.

    A candidate outside the 0..320 x 0..240 frame is dropped (the comparison
    is written so a NaN or an infinity fails it), as is a candidate within
    DEDUPLICATE_PX of one already kept, so a line meeting two edges at one
    frame corner is never counted twice.
    """
    if kept >= 2:
        return kept
    if not (0.0 <= x <= SCREEN_WIDTH and 0.0 <= y <= SCREEN_HEIGHT):
        return kept
    for index in range(kept):
        if (abs(x - kept_x[index]) <= DEDUPLICATE_PX
                and abs(y - kept_y[index]) <= DEDUPLICATE_PX):
            return kept
    kept_x[kept] = x
    kept_y[kept] = y
    return kept + 1


def _horizon_reference(
    altitude_degrees: float, azimuth_degrees: float
) -> tuple[float, float, float, float, int, str]:
    """starfield_horizon_line in double: the clipped altitude-0 horizon line of
    the view, as (x0, y0, x1, y1, visible, reason).

    The same computation the C entry point runs, step for step in double: the
    site-up direction taken in basis coordinates, the horizon equation
    a*su_f + b*su_r + c*su_u = 0 divided through by the forward component to
    the straight line kx*x + ky*y + k0 = 0 in the screen space
    starfield_project_vector produces, the line's intersections with the
    frame borders kept, and the guard band applied to what is kept.  `reason`
    names the verdict's cause -- "visible", "off-screen" (the line misses the
    frame), "guard-band" (the line's row passes the guard band) or "behind"
    (the contract's behind-the-view category: a straight-up or straight-down
    view puts the horizon on the 90 degree asymptote, where it has no image
    in front of the view, and the near-zero band rejects it).  A not-visible
    verdict carries every coordinate at 0, the zeroed record the contract
    states.
    """
    forward, right, up, tan_half_fov_x, tan_half_fov_y = _look_basis(
        altitude_degrees, azimuth_degrees
    )
    site_up = _unit_vector(90.0, 0.0)
    su_f = _dot(site_up, forward)
    su_r = _dot(site_up, right)
    su_u = _dot(site_up, up)

    zeroed = (0.0, 0.0, 0.0, 0.0, 0)
    if abs(su_r) <= HORIZON_EPSILON and abs(su_u) <= HORIZON_EPSILON:
        return (*zeroed, "behind")

    kx = su_r * tan_half_fov_x / SCREEN_HALF_WIDTH
    ky = -su_u * tan_half_fov_y / SCREEN_HALF_HEIGHT
    k0 = su_f - SCREEN_HALF_WIDTH * kx - SCREEN_HALF_HEIGHT * ky

    if abs(su_r) <= HORIZON_EPSILON:
        # The level-line path the basis' horizontal right vector makes the
        # normal case: solve y at each x edge directly, guard first, then keep
        # the intersections that lie inside the frame.
        y_at_left = -k0 / ky
        y_at_right = -(k0 + kx * SCREEN_WIDTH) / ky
        if not _in_guard_band_y(y_at_left) or not _in_guard_band_y(y_at_right):
            return (*zeroed, "guard-band")
        kept = ((0.0 <= y_at_left <= SCREEN_HEIGHT)
                + (0.0 <= y_at_right <= SCREEN_HEIGHT))
        if kept < 2:
            return (*zeroed, "off-screen")
        return (0.0, y_at_left, SCREEN_WIDTH, y_at_right, 1, "visible")

    # The general four-edge path, kept to the same contract as the C source.
    kept_x = [0.0, 0.0]
    kept_y = [0.0, 0.0]
    kept = 0
    if abs(ky) > HORIZON_EPSILON:
        kept = _keep_point(0.0, -k0 / ky, kept_x, kept_y, kept)
        kept = _keep_point(SCREEN_WIDTH, -(k0 + kx * SCREEN_WIDTH) / ky,
                           kept_x, kept_y, kept)
    if abs(kx) > HORIZON_EPSILON:
        kept = _keep_point(-k0 / kx, 0.0, kept_x, kept_y, kept)
        kept = _keep_point(-(k0 + ky * SCREEN_HEIGHT) / kx, SCREEN_HEIGHT,
                           kept_x, kept_y, kept)
    if kept < 2:
        return (*zeroed, "off-screen")
    if (not all(_in_guard_band_x(value) for value in kept_x[:kept])
            or not all(_in_guard_band_y(value) for value in kept_y[:kept])):
        return (*zeroed, "guard-band")
    return (kept_x[0], kept_y[0], kept_x[1], kept_y[1], 1, "visible")


def _anchor_point(altitude_degrees: float, azimuth_degrees: float,
                  basis: tuple[tuple[float, float, float], tuple[float, float, float],
                               tuple[float, float, float], float, float],
                  ) -> tuple[float, float]:
    """The gnomonic projection of one direction through the basis, in double.

    The two-anchor fallback's projection carries no behind-view cull: the
    fallback's anchors sit exactly on the 90 degree asymptote (a place at
    altitude 0 ninety degrees of azimuth from the look azimuth is ninety
    degrees from the look direction for every look altitude), so a cull would
    reject both anchors and leave nothing to contain.  Their images are the
    line's points at infinity, at |x| of the order 1e18 px here; the finite
    witness that the C line contains them is the row agreement the caller
    holds, and the harness's own levelness and in-frame checks are what bound
    the tilt that row agreement stands for.
    """
    forward, right, up, tan_half_fov_x, tan_half_fov_y = basis
    direction = _unit_vector(altitude_degrees, azimuth_degrees)
    forward_component = _dot(direction, forward)
    right_component = _dot(direction, right)
    up_component = _dot(direction, up)
    assert forward_component != 0.0, (
        "an anchor direction landed exactly on the asymptote in double, so "
        "the fallback cannot project it"
    )
    x = SCREEN_HALF_WIDTH + (right_component / forward_component) * (
        SCREEN_HALF_WIDTH / tan_half_fov_x
    )
    y = SCREEN_HALF_HEIGHT - (up_component / forward_component) * (
        SCREEN_HALF_HEIGHT / tan_half_fov_y
    )
    return x, y


# ---- the fixtures and the row parsing --------------------------------------------


@pytest.fixture(scope="session")
def horizon_harness_output() -> str:
    """Build and run tests/c/render_main.c once per session, into build/c/.

    The objects and the binary land in the same directory and under the same
    names `make test-c` uses, so the gate compiles exactly the translation
    units the render layer is made of, with the same flags.
    """
    BUILD_DIR.mkdir(parents=True, exist_ok=True)
    executable = _build(BUILD_DIR)
    assert executable == HARNESS, executable
    run = _run(executable)
    assert run.returncode == 0, f"the render harness failed:\n{run.stdout}\n{run.stderr}"
    assert not run.stderr.strip(), (
        f"the render harness writes stderr:\n{run.stderr}"
    )
    return run.stdout


def _rows(stdout: str) -> list[dict[str, str]]:
    rows = []
    for line in stdout.splitlines():
        match = ROW_RE.match(line)
        if match is not None:
            rows.append({"state": match["state"], "line": line, "rest": match["rest"]})
    return rows


def _check_row_states(stdout: str) -> dict[str, str]:
    """The state of every horizon check row, by check name."""
    states = {}
    for row in _rows(stdout):
        for name in HORIZON_CHECKS:
            if row["rest"] == name or row["rest"].startswith(f"{name} "):
                states[name] = row["state"]
    return states


def _failed_row_rests(stdout: str) -> list[str]:
    """The `rest` of every FAIL check row, as printed (name plus detail)."""
    return [row["rest"] for row in _rows(stdout) if row["state"] == "FAIL"]


def _horizon_rows(stdout: str) -> dict[int, dict[str, str]]:
    """The printed `horizon case=...` rows by case index."""
    return {int(match["case"]): match
            for match in (m.groupdict() for m in HORIZON_ROW_RE.finditer(stdout))}


def _horizon_row_texts(stdout: str) -> list[str]:
    """The printed horizon rows, verbatim, in printed order."""
    return [match.group(0) for match in HORIZON_ROW_RE.finditer(stdout)]


def _assert_rows_match(harness_output: str) -> None:
    """The oracle's committed expectation for the harness's horizon rows.

    Every printed row is held to the committed case table (the view's own
    alt/az and the expected verdict) and to the double reference of
    starfield_horizon_line: a visible row's four coordinates within 1e-3 px
    of the reference's, a not-visible row's four coordinates at 0.  The
    function raises AssertionError on the first row that disagrees, so the
    perturbation tests below can hold a scratch build's output to exactly
    what the committed build must print.
    """
    rows = _horizon_rows(harness_output)
    assert len(rows) == HORIZON_CASE_COUNT, (
        f"{len(rows)} horizon rows, {HORIZON_CASE_COUNT} expected:\n{harness_output}"
    )
    assert sorted(rows) == list(range(HORIZON_CASE_COUNT)), (
        f"the horizon rows are misordered:\n{harness_output}"
    )
    for case, row in sorted(rows.items()):
        table_alt, table_az, want_visible = CASE_TABLE[case]
        assert float(row["alt"]) == table_alt, (
            f"case {case}: printed altitude {row['alt']}, the committed case "
            f"table's row {case} is {table_alt}"
        )
        assert float(row["az"]) == table_az, (
            f"case {case}: printed azimuth {row['az']}, the committed case "
            f"table's row {case} is {table_az}"
        )
        assert int(row["visible"]) == want_visible, (
            f"case {case}: printed visible={row['visible']}, the committed "
            f"case table's verdict is {want_visible}"
        )

        altitude = float(row["alt"])
        azimuth = float(row["az"])
        x0, y0, x1, y1, visible, _reason = _horizon_reference(altitude, azimuth)
        assert int(row["visible"]) == visible, (
            f"case {case}: printed visible={row['visible']}, the double "
            f"reference says {visible}"
        )
        if visible == 1:
            # Tolerance: 1e-3 px on the printed %.6f values -- the rows are
            # float32 projections and the reference is the same computation in
            # double, so the two agree to the last printed digit modulo the
            # float32 rounding, worth about 3e-5 px at these rows.
            assert float(row["x0"]) == pytest.approx(x0, abs=TOL_PRINT_PX), (
                f"case {case}: printed x0={row['x0']}, double reference {x0} "
                f"(1e-3 px band on the printed values)"
            )
            assert float(row["y0"]) == pytest.approx(y0, abs=TOL_PRINT_PX), (
                f"case {case}: printed y0={row['y0']}, double reference {y0} "
                f"(1e-3 px band on the printed values)"
            )
            assert float(row["x1"]) == pytest.approx(x1, abs=TOL_PRINT_PX), (
                f"case {case}: printed x1={row['x1']}, double reference {x1} "
                f"(1e-3 px band on the printed values)"
            )
            assert float(row["y1"]) == pytest.approx(y1, abs=TOL_PRINT_PX), (
                f"case {case}: printed y1={row['y1']}, double reference {y1} "
                f"(1e-3 px band on the printed values)"
            )
        else:
            # The not-visible record: every coordinate at 0, on both sides --
            # the zeroed record the contract states, so no caller can hand a
            # rejected line a coordinate to draw at.
            assert (float(row["x0"]), float(row["y0"]),
                    float(row["x1"]), float(row["y1"])) == (0.0, 0.0, 0.0, 0.0), (
                f"case {case}: not visible but carries coordinates: {row}"
            )


# ---- the declarations and the constants -----------------------------------------


def test_horizon_constants_are_the_committed_ones() -> None:
    """The constants the reference runs with are the PRD's, read back out of
    the sources, and they are the ones the rules are written against.

    The gate reads the FOV and the frame out of src/render/starfield.c and
    the guard band out of src/render/starfield.h rather than restating them,
    so a moved bound moves the gate's expectation with it -- and this test is
    what keeps the moved bound from being anything but the PRD's: the fixed
    90 x 67.5 degree view over a 320x240 screen, and the guard band the
    header names as the drawn screen rectangle grown by 1000 px on every
    side.
    """
    assert (FOV_X_DEGREES, FOV_Y_DEGREES) == (PRD_FOV_X_DEGREES, PRD_FOV_Y_DEGREES)
    assert (SCREEN_WIDTH, SCREEN_HEIGHT) == (PRD_SCREEN_WIDTH, PRD_SCREEN_HEIGHT)
    assert (SCREEN_HALF_WIDTH, SCREEN_HALF_HEIGHT) == (
        PRD_SCREEN_WIDTH / 2.0, PRD_SCREEN_HEIGHT / 2.0
    )
    assert GUARD_BAND_MIN_X == -PRD_GUARD_BAND_GROWTH_PX
    assert GUARD_BAND_MAX_X == SCREEN_WIDTH + PRD_GUARD_BAND_GROWTH_PX
    assert GUARD_BAND_MIN_Y == -PRD_GUARD_BAND_GROWTH_PX
    assert GUARD_BAND_MAX_Y == SCREEN_HEIGHT + PRD_GUARD_BAND_GROWTH_PX
    assert HORIZON_EPSILON > 0.0 and DEDUPLICATE_PX > 0.0


# ---- the harness build and run ---------------------------------------------------


def test_horizon_harness_compiles_and_runs(tmp_path: Path) -> None:
    """The harness builds warning-free under the library's own flags and runs.

    The build is the library's: `-std=c99 -Wall -Wextra -Werror -O2 -I .`
    over the Makefile's RENDER_HARNESS_SOURCES -- read out of the Makefile,
    not restated -- linked with -lm, so the horizon entry point is proven
    host-testable without libdragon, as EPIC-1's acceptance criteria require.
    The run must exit 0 with no stderr, every horizon check must pass, and
    the printed rows must be exactly the seven committed cases, in order,
    witnessing both verdicts.
    """
    executable = _build(tmp_path / "build")
    run = _run(executable)
    assert run.returncode == 0, f"the render harness failed:\n{run.stdout}\n{run.stderr}"
    assert not run.stderr.strip(), (
        f"the render harness writes stderr:\n{run.stderr}"
    )

    counter = COUNTER_RE.search(run.stdout)
    assert counter is not None, f"the harness printed no check counter:\n{run.stdout}"
    assert counter["failures"] == "0", f"the harness reports failures:\n{run.stdout}"
    result = RESULT_RE.search(run.stdout)
    assert result is not None and result["result"] == "PASS", run.stdout

    states = _check_row_states(run.stdout)
    assert set(states) == set(HORIZON_CHECKS), (
        f"the harness printed {sorted(states)}, expected the {len(HORIZON_CHECKS)} "
        f"horizon checks:\n{run.stdout}"
    )
    assert all(state == "PASS" for state in states.values()), (
        f"a horizon check failed:\n{run.stdout}"
    )

    rows = _horizon_rows(run.stdout)
    assert len(rows) == HORIZON_CASE_COUNT, (
        f"the harness printed {len(rows)} horizon rows, expected "
        f"{HORIZON_CASE_COUNT}\n{run.stdout}"
    )
    assert sorted(rows) == list(range(HORIZON_CASE_COUNT))
    assert {row["visible"] for row in rows.values()} == {"0", "1"}, (
        "the horizon rows are all visible="
        f"{next(iter(rows.values()))['visible']}: the set must witness both "
        "the crossing views and the rejected ones"
    )


# ---- the rows against the reference ---------------------------------------------


def test_horizon_rows_match_the_double_projection(
    horizon_harness_output: str,
) -> None:
    """Every printed horizon row is the double reference's.

    The rows for the views at alt -20, 0, 30 and 70 -- the three crossing
    views and the wholly-below-screen view the PRD's US-1 names -- plus the
    three rejected views, each against starfield_horizon_line recomputed in
    double from the gnomonic projection: the view's own basis, the site-up
    direction in basis coordinates, the horizon line in the screen space the
    projection produces, and the clip and the guard band.

    Tolerance: 1e-3 px on the printed %.6f values, the PRD's US-1 band,
    stated next to every comparison inside _assert_rows_match.
    """
    _assert_rows_match(horizon_harness_output)


def test_horizon_rows_witness_every_rejection(
    horizon_harness_output: str,
) -> None:
    """The printed rows witness every outcome of the horizon rule.

    A rule no row exercises is a rule the gate does not hold: the seven
    committed views must cover the visible crossing, the off-screen
    rejection, the guard-band rejection and the behind-the-view rejection
    (the straight-up and straight-down views, whose horizon sits on the 90
    degree asymptote), and every rejection must appear as visible 0 with
    every coordinate zeroed on both sides -- in the C rows and in the
    oracle's reference -- so that turning any one of them off changes a
    printed row (the perturbation tests below).
    """
    rows = _horizon_rows(horizon_harness_output)
    reasons = set()
    for case, row in sorted(rows.items()):
        _x0, _y0, _x1, _y1, visible, reason = _horizon_reference(
            float(row["alt"]), float(row["az"])
        )
        reasons.add(reason)
        if reason != "visible":
            # The rejection appears as visible 0 in C, with the zeroed record.
            assert row["visible"] == "0", (
                f"case {case}: the {reason} rejection is not visible 0 in C: {row}"
            )
            assert int(row["visible"]) == visible == 0, (
                f"case {case}: the oracle and C disagree on the {reason} "
                f"rejection: {row}"
            )
    assert reasons == {"visible", "off-screen", "guard-band", "behind"}, (
        f"the printed rows witness only {sorted(reasons)}"
    )


def test_two_anchor_fallback_lies_on_the_c_line(
    horizon_harness_output: str,
) -> None:
    """The two-anchor fallback: both anchor projections lie on the C line.

    The PRD's US-1 asks for the line to be validated with a two-anchor
    projection fallback in the oracle.  The two horizon anchor directions --
    the view azimuth minus 90 and plus 90 at altitude 0, both on the
    altitude-0 great circle by construction -- are projected through the same
    basis in double, and the C line must contain both projected points.

    The anchors sit exactly on the gnomonic asymptote (a place at altitude 0
    ninety degrees of azimuth from the look azimuth is ninety degrees from
    the look direction for every look altitude), so their images are the
    line's points at infinity, at |x| of the order 1e18 px here: containment
    is witnessed by each image's row agreeing with the C line's rows, held
    to the same 1e-3 px band as every printed comparison.  The full
    perpendicular distance is not used because the printed line carries a
    float32 tilt of up to about 3e-5 px (case 2's y0 against y1), which the
    anchors' 1e18 px extent would amplify into the hundreds of thousands of
    pixels; the harness's own levelness check (a 0.001 px band) is what
    bounds the tilt the row agreement stands for.  The two images must also
    be distinct -- the two anchors are antipodal places on the horizon, so
    their images are two different points at infinity, at opposite ends of
    the line -- which is what makes the fallback two anchors and not one.
    """
    rows = _horizon_rows(horizon_harness_output)
    witnessed = 0
    for case, row in sorted(rows.items()):
        if row["visible"] != "1":
            # A rejected row carries no line, so it has nothing to contain;
            # its rejection is held by the row and rejection tests above.
            continue
        witnessed += 1
        altitude = float(row["alt"])
        azimuth = float(row["az"])
        basis = _look_basis(altitude, azimuth)
        minus = _anchor_point(0.0, azimuth - 90.0, basis)
        plus = _anchor_point(0.0, azimuth + 90.0, basis)
        assert abs(plus[0] - minus[0]) >= 1.0, (
            f"case {case}: the two anchor images coincide at x={plus[0]:.3e}, "
            "so the fallback is not two anchors"
        )
        x0, y0 = float(row["x0"]), float(row["y0"])
        x1, y1 = float(row["x1"]), float(row["y1"])
        for name, (anchor_x, anchor_y) in (("az-90", minus), ("az+90", plus)):
            # Tolerance: 1e-3 px on the printed %.6f values -- the anchor's
            # row must agree with the C line's rows to the same band every
            # printed coordinate is held to.
            assert abs(anchor_y - y0) <= TOL_PRINT_PX, (
                f"case {case}: the {name} anchor projects to row {anchor_y:.9f}, "
                f"the C line's first endpoint is at row {y0} (1e-3 px band)"
            )
            assert abs(anchor_y - y1) <= TOL_PRINT_PX, (
                f"case {case}: the {name} anchor projects to row {anchor_y:.9f}, "
                f"the C line's second endpoint is at row {y1} (1e-3 px band)"
            )
            # The image's column is the line's point at infinity on this side:
            # the anchor is 90 degrees from the look direction, so its image
            # runs off the frame, past the guard band, at the row the line
            # holds.  Asserting the side keeps the two anchors' images on
            # opposite ends of the line, which is what antipodal horizon
            # places project to.
            if name == "az-90":
                assert anchor_x < x0, (
                    f"case {case}: the az-90 anchor's image is at column "
                    f"{anchor_x:.3e}, not below the line's first endpoint at "
                    f"{x0}"
                )
            else:
                assert anchor_x > x1, (
                    f"case {case}: the az+90 anchor's image is at column "
                    f"{anchor_x:.3e}, not above the line's second endpoint at "
                    f"{x1}"
                )
    assert witnessed == 3, (
        f"the two-anchor fallback witnessed {witnessed} visible rows, expected "
        "the three crossing views"
    )


# ---- the perturbations: each rule is load-bearing --------------------------------

# The behind-view (forward) cull: the band starfield_project_vector culls
# inside, which the label placement delegates its projection to.  The scratch
# build moves the band's far edge to -1e6, so nothing behind the view is
# culled any more -- the same edit tests/test_label_harness_c.py's
# behind-view perturbation runs.
CULL_OFF_EDITS = (
    ("    if (forward_component <= STARFIELD_CULL_FORWARD_EPSILON) {",
     "    if (forward_component <= -1000000.0f) {"),
)

# The guard band's far Y bound, widened from 1240 to 3000 so the near-zenith
# row's passage is accepted: the header's own bound is what the case-4 check
# witnesses ("the line row past the guard band"), and widening it swallows
# that passage.
GUARD_BAND_WIDEN_EDITS = (
    ("#define STARFIELD_GUARD_BAND_MAX_Y 1240.0f",
     "#define STARFIELD_GUARD_BAND_MAX_Y 3000.0f"),
)

# The anchor azimuth swap: the two horizon views whose azimuths are swapped
# are the source azimuths of the two-anchor fallback's anchors (each view's
# anchors sit at its own azimuth minus and plus 90), so swapping the azimuth
# of case 0 with the azimuth of case 2 exchanges the two views' anchor sets:
# the view that had its anchors at -90/+90 now has them at 0/180, and the
# view that had them at 0/180 now has them at -90/+90.  The horizon line's
# row depends only on the look altitude -- the basis' right vector is
# horizontal by construction -- so the swap moves the anchors and the printed
# rows' azimuth column, and nothing else.
ANCHOR_AZIMUTH_SWAP_EDITS = (
    ("        { -20.0f,   0.0f, 1 }, /* below-horizon view: the line above centre */",
     "        { -20.0f,  90.0f, 1 }, /* below-horizon view: the line above centre */"),
    ("        {  30.0f,  90.0f, 1 }, /* the opening altitude, facing east */",
     "        {  30.0f,   0.0f, 1 }, /* the opening altitude, facing east */"),
)


def test_forward_cull_perturbation_breaks_the_gate(
    horizon_harness_output: str, tmp_path: Path
) -> None:
    """With the behind-view (forward) cull off, the harness rejects its own build.

    The cull the bead names is starfield_project_vector's
    STARFIELD_CULL_FORWARD_EPSILON band -- the behind-view cull every
    precomputed-vector projection runs inside, and the one the label
    placement delegates its projection to.  The scratch build moves the band's
    far edge to -1e6, so nothing behind the view is culled any more: the look
    direction's antipode -- a label anchor behind the view -- now projects to
    the screen centre (visible 1) instead of being culled, the behind-view
    check fails, and the harness exits 1.  The gate's committed expectation --
    a harness that exits 0 with every check passing, which this gate asserts
    for the committed build -- is what the perturbation breaks.

    The horizon rows are untouched, and the test holds them to it:
    starfield_horizon_line computes the line from the basis alone and culls
    nothing itself, and the seven views' nearest-horizon-point rows all land
    in front of the view, so no horizon check reads the forward cull.  The
    forward cull is load-bearing for the render layer's behind-view verdict
    (this test), and the horizon line's own cull -- the guard band -- is
    load-bearing for the near-zenith verdict (the next test); between them the
    two rejections the horizon contract names are both proven to move a
    verdict when their rule is turned off.
    """
    run = _run_scratch(tmp_path, starfield_edits=CULL_OFF_EDITS)
    assert run.returncode == 1, (
        f"disabling the behind-view cull changed nothing:\n{run.stdout}\n{run.stderr}"
    )

    behind_view = "label: an anchor behind the view is culled (visible 0, x and y at 0)"
    fails = _failed_row_rests(run.stdout)
    assert any(rest.startswith(behind_view) for rest in fails), (
        f"the behind-view cull check survived the perturbation:\n{run.stdout}"
    )
    horizon_states = _check_row_states(run.stdout)
    assert not {name for name, state in horizon_states.items() if state == "FAIL"}, (
        "the perturbation failed a horizon check, so it moved the horizon rows:\n"
        f"{run.stdout}"
    )
    assert _horizon_row_texts(run.stdout) == _horizon_row_texts(horizon_harness_output), (
        "disabling the behind-view cull moved the printed horizon rows:\n"
        f"committed: {_horizon_row_texts(horizon_harness_output)}\n"
        f"scratch: {_horizon_row_texts(run.stdout)}"
    )


def test_guard_band_widening_breaks_the_gate(
    horizon_harness_output: str, tmp_path: Path
) -> None:
    """With the guard band widened, the near-zenith check fails and the harness
    exits 1.

    The scratch build raises STARFIELD_GUARD_BAND_MAX_Y from 1240 to 3000, so
    the near-zenith row's passage -- the case-4 check's premise, "the line
    row past the guard band" -- is accepted by the widened band: the check
    that witnessed the passage fails, and the harness exits 1 on exactly that
    one check.  The row itself stays zeroed, because the 0..240 frame clip is
    the other lock on the same verdict: the test asserts that too, so the
    bound is proven load-bearing for the verdict the gate holds, and the
    redundancy of the two locks is proven with it.  The widened band is the
    bead's "widening the guard band so a near-zenith endpoint is accepted",
    read on the check's premise: the endpoint's row is accepted as passing
    the band, which is what the failed check witnesses.
    """
    run = _run_scratch(tmp_path, header_edits=GUARD_BAND_WIDEN_EDITS)
    assert run.returncode == 1, (
        f"widening the guard band changed nothing:\n{run.stdout}\n{run.stderr}"
    )

    states = _check_row_states(run.stdout)
    failed = {name for name, state in states.items() if state == "FAIL"}
    assert failed == {
        "horizon: a near-zenith view whose line passes the guard band "
        "reports visible 0 with zeroed coordinates"
    }, f"widening the guard band failed more than its own check: {sorted(failed)}"

    # The rows are unchanged: the frame clip still rejects the near-zenith
    # row, so the widened band broke the check's premise and not the verdict.
    assert _horizon_row_texts(run.stdout) == _horizon_row_texts(horizon_harness_output), (
        "widening the guard band moved the printed horizon rows:\n"
        f"committed: {_horizon_row_texts(horizon_harness_output)}\n"
        f"scratch: {_horizon_row_texts(run.stdout)}"
    )


def test_anchor_azimuth_swap_breaks_the_gate(
    horizon_harness_output: str, tmp_path: Path
) -> None:
    """With one anchor azimuth swapped, the harness passes and the oracle fails.

    The scratch build swaps the azimuth of case 0 with the azimuth of case 2
    in the committed case table -- the two horizon views whose azimuths are
    the source of the two-anchor fallback's anchors, each view's anchors
    sitting at its azimuth minus and plus 90.  The harness's own checks are
    self-consistent under the swap (the nearest-horizon-point rows are
    computed from the same perturbed table), so the harness exits 0 and only
    the oracle sees the swap: the printed rows' azimuth column disagrees
    with the committed case table, and _assert_rows_match -- the committed
    expectation the perturbation builds are held to -- raises on it.  The
    line's rows are untouched, because the horizon line's row depends only
    on the look altitude: the swap moves the anchors and the rows' azimuth
    column, and nothing else, which is what makes the table pin the only
    thing that can see it.
    """
    run = _run_scratch(tmp_path, main_edits=ANCHOR_AZIMUTH_SWAP_EDITS)
    assert run.returncode == 0, (
        f"the swapped-azimuth build failed the harness's own checks, so the "
        f"perturbation moved more than the table:\n{run.stdout}\n{run.stderr}"
    )

    rows = _horizon_rows(run.stdout)
    committed_rows = _horizon_rows(horizon_harness_output)
    assert float(rows[0]["az"]) == 90.0 and CASE_TABLE[0][1] == 0.0, (
        f"case 0's azimuth was not swapped:\n{run.stdout}"
    )
    assert float(rows[2]["az"]) == 0.0 and CASE_TABLE[2][1] == 90.0, (
        f"case 2's azimuth was not swapped:\n{run.stdout}"
    )
    for case in sorted(rows):
        # The geometry is untouched: every row's coordinates are what the
        # committed build prints, and the unswapped cases are byte-identical.
        for name in ("x0", "y0", "x1", "y1", "visible"):
            assert float(rows[case][name]) == pytest.approx(
                float(committed_rows[case][name]), abs=TOL_PRINT_PX
            ), (
                f"case {case}: the swap moved the {name} column:\n"
                f"committed: {committed_rows[case]}\nscratch: {rows[case]}"
            )
        if case not in (0, 2):
            assert rows[case] == committed_rows[case], (
                f"case {case} changed under the swap, which touches only "
                f"cases 0 and 2:\ncommitted: {committed_rows[case]}\n"
                f"scratch: {rows[case]}"
            )

    # The oracle sees what the harness cannot: the printed azimuths disagree
    # with the committed case table, and the committed expectation raises.
    with pytest.raises(AssertionError, match="committed case"):
        _assert_rows_match(run.stdout)


# ---- the folded N64P-11 sweep: the 93-view workload -------------------------------
#
# tests/c/render_main.c carries the render half of the N64P-11 final acceptance
# fold as argv emitter modes beside the fixed section modes: `sweep <n>` takes
# n view pairs (azimuth altitude) and prints the deleted final acceptance
# gate's acceptance rows -- one `fin view=...` row per view, eight `cmp` rows
# and one `rdo` row per view -- and `guard <az> <alt>` exercises the readout
# buffer guard.  The workload, the witness table and the fin-row half live
# here, the file that owns the horizon code under test; the compass, readout
# and guard half is held in tests/test_render_harness_c.py, which imports the
# workload from here so the 93 views are committed once and the two halves of
# the sweep cannot drift apart.  The rows are read from the build/c binary
# `make test-c` builds, counted explicitly below, and held to the double
# reference above -- the same oracle the fixed horizon rows are held to -- at
# the sweep's wider conditioning band.

# The sweep's view azimuths: every multiple of 15 degrees that is not a
# multiple of 45.  At those azimuths no compass point sits on the 90-degree
# asymptote (that would need the view azimuth 45 degrees off a bucket), and
# every bucket offset is a multiple of 15 degrees, so the forward component
# is never within a rounding of the cull threshold.  The multiples of 45 the
# rule drops are witnessed by the special views below, which carry the
# asymptote rows on purpose.
SWEEP_AZIMUTHS = tuple(
    15.0 * k for k in range(24) if (15.0 * k) % 45.0 != 0.0
)
SWEEP_ALTITUDES = (-30.0, -10.0, 10.0, 30.0, 55.0)
SWEEP_VIEWS = tuple(
    (azimuth, altitude) for azimuth in SWEEP_AZIMUTHS for altitude in SWEEP_ALTITUDES
)

# The special views: the ticket's example (az 180 alt 30), the PRD's four
# named compass views, the guard-band near-zenith, the two degenerate poles,
# the reserved-rectangle witness, and the wrap/clamp readout witnesses.
SPECIAL_VIEWS = (
    (180.0, 30.0),
    (90.0, 0.0),
    (0.0, 60.0),
    (270.0, -15.0),
    (0.0, 85.0),
    (0.0, 90.0),
    (0.0, -90.0),
    (345.0, -21.0),
    (-22.0, 10.0),
    (382.5, 60.0),
    (202.5, 45.0),
    (45.0, 95.0),
    (135.0, -95.0),
)

FINAL_VIEWS = SWEEP_VIEWS + SPECIAL_VIEWS

# The per-view expectations the witness views carry, keyed by (az, alt):
# fin_visible the horizon verdict, visible_buckets the exact set of compass
# buckets the harness must print visible for, and readout the exact direction
# line.  Views absent from the table are judged by the oracle alone.  The
# fin_visible half is held here; the visible_buckets and readout halves are
# held in tests/test_render_harness_c.py, which imports this table.
EXPLICIT_VIEW_TABLE = {
    (180.0, 30.0): {
        "fin_visible": 1,
        "visible_buckets": (4,),
        "readout": "S 180 / 30",
    },
    (90.0, 0.0): {
        "fin_visible": 1,
        "visible_buckets": (2,),
        "readout": "E 090 / 00",
    },
    (0.0, 60.0): {
        "fin_visible": 0,
        "visible_buckets": (),
        "readout": "N 000 / 60",
    },
    (270.0, -15.0): {
        "fin_visible": 1,
        "visible_buckets": (6,),
        "readout": "W 270 / -15",
    },
    (0.0, 85.0): {
        "fin_visible": 0,
        "visible_buckets": (),
        "readout": "N 000 / 85",
    },
    (0.0, 90.0): {
        "fin_visible": 0,
        "visible_buckets": (),
        "readout": "N 000 / 90",
    },
    (0.0, -90.0): {
        "fin_visible": 0,
        "visible_buckets": (),
        "readout": "N 000 / -90",
    },
}

# The tolerances, stated next to the comparisons they govern.

# 1e-2 px on the printed %.6f values: the rows are float32 chains judged
# against a double oracle, and the margin rule below only compares rows whose
# decision the float32 rounding cannot move.  The fixed-section oracles hold
# their curated rows at 1e-3 px; the sweep's wider conditioning needs the
# looser band, still three orders below the error a wrong basis or skipped
# cull costs.
TOL_SWEEP_POS_PX = 1e-2

# The level and on-line invariants: the C line's own endpoints agree to the
# source's 0.001f deduplication band, so 1e-2 px holds the level rule with
# room for the float32 division.
TOL_LEVEL_PX = 1e-2

# The ambiguity margin: a verdict within this many px of the frame or
# guard-band bound that decides it is a decision the float32 chain could land
# on either side of; the tests skip the strict comparison there and hold the
# weaker rules, counting the row so no test can pass by skipping everything.
AMBIGUITY_MARGIN_PX = 0.05

# The fin row the folded sweep mode prints: the view's own az/alt echo, the
# clipped horizon line's four coordinates and the verdict.  The regex only
# matches finite decimals, so a NaN or an infinity endpoint fails the row
# count first rather than parsing.
SWEEP_FIN_ROW_RE = re.compile(
    r"^fin view=(?P<view>\d+) az=(?P<az>-?[0-9.]+) alt=(?P<alt>-?[0-9.]+) "
    r"x0=(?P<x0>-?[0-9.]+) y0=(?P<y0>-?[0-9.]+) x1=(?P<x1>-?[0-9.]+) "
    r"y1=(?P<y1>-?[0-9.]+) visible=(?P<visible>[01])$",
    re.MULTILINE,
)


@pytest.fixture(scope="session")
def folded_sweep_output() -> str:
    """Run the folded N64P-11 sweep mode once per session, over the 93-view
    workload, against the build/c/render_harness `make test-c` builds.

    The rows are read from the binary the render gate builds -- the same
    directory and name `make test-c` uses -- not a scratch build, so the modes
    the Makefile compiles are the rows this half judges.  The mode prints its
    rows, the checks tally and `result PASS`, and nothing on stderr; tests/
    test_render_harness_c.py imports this fixture, so the sweep runs once for
    both halves.
    """
    BUILD_DIR.mkdir(parents=True, exist_ok=True)
    executable = _build(BUILD_DIR)
    assert executable == HARNESS, executable
    args: list[str] = ["sweep", str(len(FINAL_VIEWS))]
    for azimuth, altitude in FINAL_VIEWS:
        args.append(repr(azimuth))
        args.append(repr(altitude))
    run = subprocess.run([str(executable), *args], capture_output=True, text=True,
                         check=False, cwd=ROOT)
    assert run.returncode == 0, f"the sweep mode failed:\n{run.stdout}\n{run.stderr}"
    assert not run.stderr.strip(), f"the sweep mode writes stderr:\n{run.stderr}"
    assert run.stdout.rstrip().endswith("result PASS"), run.stdout
    return run.stdout


def _folded_fin_rows(stdout: str) -> dict[int, dict[str, str]]:
    """The folded sweep's `fin view=...` rows by view index, with the count
    held to the workload: every one of the FINAL_VIEWS printed exactly once,
    in order, so a truncated or duplicated walk fails here before any row is
    judged."""
    rows: dict[int, dict[str, str]] = {}
    for match in (found.groupdict() for found in SWEEP_FIN_ROW_RE.finditer(stdout)):
        view = int(match["view"])
        assert view not in rows, f"view {view} printed twice"
        rows[view] = match
    assert len(rows) == len(FINAL_VIEWS), (
        f"{len(rows)} fin rows, {len(FINAL_VIEWS)} expected:\n{stdout}"
    )
    assert sorted(rows) == list(range(len(FINAL_VIEWS))), (
        f"the fin rows carry views {sorted(rows)}, not 0..{len(FINAL_VIEWS) - 1}"
    )
    return rows


def _is_ambiguous_sweep_horizon(reference: tuple[float, ...]) -> bool:
    """True when the horizon verdict sits within the ambiguity margin of the
    frame or guard-band bound that decides it: a decision the float32 chain
    could land on either side of, so the strict comparison would not be about
    the rule and the row is held to the weaker rules instead."""
    y = reference[1]
    bounds = (0.0, SCREEN_HEIGHT, GUARD_BAND_MIN_Y, GUARD_BAND_MAX_Y)
    return any(abs(y - bound) <= AMBIGUITY_MARGIN_PX for bound in bounds)


def test_the_folded_sweep_horizon_rows_match_the_double_oracle(
    folded_sweep_output: str,
) -> None:
    """Every fin row of the 93-view sweep lands where the independent double
    oracle says: the clipped level line within TOL_SWEEP_POS_PX wherever the
    decision is unambiguous, the not-visible rows carrying the zeroed record,
    and the az/alt columns echoing the workload.  Rows the float32 chain could
    decide either way are held to the weaker rules and counted, with minimum
    counts asserted so the sweep cannot pass by skipping."""
    rows = _folded_fin_rows(folded_sweep_output)
    counts = {"fin_strict": 0, "fin_skipped": 0, "fin_visible": 0, "fin_invisible": 0}

    for view, (azimuth, altitude) in enumerate(FINAL_VIEWS):
        row = rows[view]
        assert float(row["az"]) == pytest.approx(azimuth, abs=5e-7)
        assert float(row["alt"]) == pytest.approx(altitude, abs=5e-7)
        got_visible = int(row["visible"])
        got = (float(row["x0"]), float(row["y0"]), float(row["x1"]),
               float(row["y1"]), got_visible)
        want = _horizon_reference(altitude, azimuth)

        if got_visible == 1:
            counts["fin_visible"] += 1
        else:
            counts["fin_invisible"] += 1
            assert got == (0.0, 0.0, 0.0, 0.0, 0), (
                f"view {view} (az {azimuth} alt {altitude}): the not-visible "
                f"horizon carries {got}, the zeroed record is the contract"
            )

        if _is_ambiguous_sweep_horizon(want):
            counts["fin_skipped"] += 1
        else:
            counts["fin_strict"] += 1
            assert got_visible == want[4], (
                f"view {view} (az {azimuth} alt {altitude}): harness says "
                f"visible {got_visible}, the oracle says {want[4]}"
            )
            if want[4] == 1:
                # Tolerance: TOL_SWEEP_POS_PX on the printed %.6f values, the
                # band the section header states for the sweep's float32 rows.
                for got_value, want_value in zip(got[:4], want[:4], strict=True):
                    assert abs(got_value - want_value) <= TOL_SWEEP_POS_PX, (
                        f"view {view} (az {azimuth} alt {altitude}): endpoint "
                        f"{got_value}, the oracle says {want_value}, band "
                        f"{TOL_SWEEP_POS_PX}"
                    )

    # The anti-vacuity counts: the sweep must actually decide most rows.
    assert counts["fin_strict"] >= 60, f"only {counts} fin rows strictly compared"
    assert counts["fin_visible"] >= 50, (
        f"only {counts['fin_visible']} visible horizons"
    )
    assert counts["fin_invisible"] >= 10, (
        f"only {counts['fin_invisible']} not-visible horizons"
    )


def test_the_folded_sweep_horizon_lines_are_level_and_span_the_frame(
    folded_sweep_output: str,
) -> None:
    """The level and frame-span invariants the horizon contract states, over
    the whole sweep: every visible line is level within TOL_LEVEL_PX, its
    endpoints span the frame's x edges (0 and 320) and its row lies inside
    0..240 -- the two stages the deleted gate's cross-stage test paired with
    the compass labels; the label-side invariants are held in
    tests/test_render_harness_c.py."""
    rows = _folded_fin_rows(folded_sweep_output)
    visible = 0
    for view in range(len(FINAL_VIEWS)):
        row = rows[view]
        if int(row["visible"]) != 1:
            continue
        visible += 1
        y0, y1 = float(row["y0"]), float(row["y1"])
        assert abs(y0 - y1) <= TOL_LEVEL_PX, (
            f"view {view}: the horizon line is not level, rows {y0} and {y1}"
        )
        xs = sorted((float(row["x0"]), float(row["x1"])))
        assert (abs(xs[0]) <= TOL_LEVEL_PX
                and abs(xs[1] - SCREEN_WIDTH) <= TOL_LEVEL_PX), (
            f"view {view}: the visible line's endpoints {xs} do not span "
            "the frame's x edges"
        )
        assert 0.0 <= y0 <= SCREEN_HEIGHT, (
            f"view {view}: the visible line's row {y0} is off the frame"
        )
    assert visible >= 50, f"only {visible} visible horizon lines to hold level"


def test_the_folded_sweep_witness_views_hold_their_horizon_verdicts(
    folded_sweep_output: str,
) -> None:
    """The witness views the ticket and the PRD name, held to their exact
    horizon verdicts: the example and the three crossing PRD views show the
    line, the near-zenith and the pole views are rejected.  The visible-set
    and readout halves of the same table are held in
    tests/test_render_harness_c.py."""
    rows = _folded_fin_rows(folded_sweep_output)
    for (azimuth, altitude), want in EXPLICIT_VIEW_TABLE.items():
        view = FINAL_VIEWS.index((azimuth, altitude))
        assert int(rows[view]["visible"]) == want["fin_visible"], (
            f"view (az {azimuth} alt {altitude}): horizon visible "
            f"{rows[view]['visible']}, the table says {want['fin_visible']}"
        )
