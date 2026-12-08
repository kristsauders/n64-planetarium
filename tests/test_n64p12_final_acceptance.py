"""Final acceptance gate for N64P-12: the zoom ladder, end to end.

This module is the ticket's end-to-end host proof.  It builds
tests/c/n64p12_final_main.c against the same portable units `make test-c`
links into its render harness -- the Makefile's RENDER_HARNESS_SOURCES
minus the per-bead render_main.c -- feeds it deterministic workloads, and
judges every printed row against an independently written rung-aware
double oracle and against the cross-stage and cross-rung invariants no
per-bead gate holds:

* the sweep's star-grid rows match the oracle's gnomonic projection
  through the rung's own tangents within 1e-2 px at every view and every
  rung, the beyond-boundary rows report the screen-bounds verdict, and the
  zeroed-cull contract holds wherever the oracle culls;
* the horizon and compass rows of the same sweep -- plus the near-zenith
  witness's finsweep -- match the oracle's clipped level line and its
  anchor-plus-glyph-offset placement with the reserved-rectangle and
  title-safe culls within 1e-2 px, asymptote rows culling to the zeroed
  record;
* the visible sets narrow monotonically with the rung: a grid direction
  the harness draws at rung r+1 is drawn at rung r too, wherever neither
  rung's decision sits within the ambiguity margin of a bound -- the
  rung-4-subset-of-rung-0 relation of US-4 generalised along the whole
  ladder;
* the cross-stage geometry holds at every rung: a visible horizon is level
  and spans the frame, every visible compass label sits one glyph height
  above the very horizon line the fin rows print at its own column, inside
  the title-safe box and clear of the reserved rectangle, and the
  near-zenith view's rejected horizon leaves no compass label visible
  anywhere at any rung;
* the walk holds the clamp contract end to end: a zero-initialised view --
  the fov_degrees == 0 fallback -- takes a -1 press as a no-op that leaves
  the field untouched, four +1 presses walk the ladder down to the 10
  degree rung with return 1 each, presses past either end return 0 without
  touching the field, and a saturating +10/-10 delta lands on the far end
  with return 1;
* the pan factor holds the constant-rate relation: starfield_pan_scale is
  exactly 1.0 at rung 0, fov/90 at every rung, the out-of-range lookups
  clamp onto the end rungs, and the 60 deg/s baseline rate over the rung's
  field is the same screen-widths-per-second at every rung -- rung 4's
  about 6.7 deg/s;
* the basis tangents are the rung's own half-field tangents at every rung,
  the vertical one 0.75x the horizontal at every rung;
* the ticket's artifacts agree on the ladder: the starfield.c table, the
  README's rung sentence and frame-time table, the PRD's data model, the
  ZOOM_STEP default of rom/Makefile and rom/main.c's fallback, and the
  vmag 6.5 magnitude limit of the README, the packer and the render layer
  all carry the same five rungs and the same limit.

The console-only behaviour the PRD adds on top -- the joypad branches, the
cache stamp, the boot rung and the simulated-pan mirror -- is held by the
source gates in tests/test_rom_source.py and tests/test_simulated_pan.py,
the build knob by tests/test_zoom_knob.py, the README phrasing by
tests/test_readme.py and the picture gate by `make smoke`; none of those
are restated here.

Rows the double oracle cannot decide unambiguously (a projected coordinate
within 0.05 px of a screen bound) are held to the weaker rules that still
apply -- finite coordinates, the zeroed record when the harness says the
row is culled -- and the gate counts them, with minimum counts asserted so
no test can pass by skipping everything.

Run with `python3 -m pytest -q
tests/test_n64p12_final_acceptance.py` or as part of `make test`.  Only
the host compiler is used.
"""

import math
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

FINAL_MAIN_C = ROOT / "tests" / "c" / "n64p12_final_main.c"
STARFIELD_C = ROOT / "src" / "render" / "starfield.c"
STARFIELD_H = ROOT / "src" / "render" / "starfield.h"
MAKEFILE = ROOT / "Makefile"
README = ROOT / "README.md"
PRD = ROOT / "docs" / "specs" / "N64P-12-prd.yaml"
ROM_MAKEFILE = ROOT / "rom" / "Makefile"
ROM_MAIN_C = ROOT / "rom" / "main.c"
PACK_CATALOG = ROOT / "tools" / "pack_catalog.py"

HOST_CFLAGS = ("-std=c99", "-Wall", "-Wextra", "-Werror", "-O2")

# ---------------------------------------------------------------------------
# The workloads: deterministic, generated here, never random at run time
# ---------------------------------------------------------------------------

# The sweep's look directions.  The azimuths are multiples of 15 that are
# not multiples of 45, so no compass point sits on the 90-degree asymptote
# at any of them; the altitudes stay inside the struct star_view's [0, 90]
# range and leave the star grid's +/-12 degree altitude offsets inside the
# documented place range too.
SWEEP_VIEWS = (
    (15.0, 0.0),
    (75.0, 20.0),
    (105.0, 45.0),
    (165.0, 10.0),
    (195.0, 30.0),
    (255.0, 55.0),
    (285.0, 0.0),
)

# The near-zenith witness: its horizon is the guard-band rejection at every
# rung, and its star grid would leave the view altitude's documented range
# once the grid's offsets are added, so it runs through the fin and cmp
# stages only.
FINSWEEP_VIEWS = (
    (0.0, 85.0),
)

# The walk's press sequence against the zero-initialised view: the no-op at
# the zeroed field, four presses down the ladder plus two past the narrow
# end, seven presses back up plus three past the wide end, and the two
# saturating deltas that step past the ladder's whole span from either end.
WALK_DELTAS = (
    -1,
    1, 1, 1, 1, 1, 1,
    -1, -1, -1, -1, -1, -1, -1,
    10, -10,
)

# ---------------------------------------------------------------------------
# The rule constants, read back out of the sources
# ---------------------------------------------------------------------------

_FLOAT_DEFINE_RE = re.compile(
    r"^#define\s+(?P<name>[A-Z0-9_]+)\s+\(?(?P<value>-?[0-9.eE+-]+)f\)?$",
    re.MULTILINE,
)
_INT_DEFINE_RE = re.compile(
    r"^#define\s+(?P<name>[A-Z0-9_]+)\s+(?P<value>\d+)$", re.MULTILINE,
)


def _compiled_float_define(source: Path, name: str) -> float:
    """One `#define NAME <value>f` of a C source, read back as a float."""
    text = source.read_text(encoding="utf-8")
    match = re.search(
        rf"^#define\s+{name}\s+\(?(?P<value>-?[0-9.eE+-]+)f\)?$",
        text,
        re.MULTILINE,
    )
    assert match is not None, f"{name} is not a plain float #define of {source.name}"
    return float(match["value"])


def _compiled_int_define(source: Path, name: str) -> int:
    text = source.read_text(encoding="utf-8")
    match = re.search(rf"^#define\s+{name}\s+(?P<value>\d+)$", text, re.MULTILINE)
    assert match is not None, f"{name} is not a plain integer #define of {source.name}"
    return int(match["value"])


FOV_X_DEGREES = _compiled_float_define(STARFIELD_C, "STARFIELD_FOV_X_DEGREES")
FOV_Y_DEGREES = _compiled_float_define(STARFIELD_C, "STARFIELD_FOV_Y_DEGREES")
Y_RATIO = FOV_Y_DEGREES / FOV_X_DEGREES
SCREEN_WIDTH = _compiled_float_define(STARFIELD_C, "STARFIELD_SCREEN_WIDTH")
SCREEN_HEIGHT = _compiled_float_define(STARFIELD_C, "STARFIELD_SCREEN_HEIGHT")
SCREEN_MAX_X = _compiled_float_define(STARFIELD_C, "STARFIELD_SCREEN_MAX_X")
SCREEN_MAX_Y = _compiled_float_define(STARFIELD_C, "STARFIELD_SCREEN_MAX_Y")
CULL_FORWARD_EPSILON = _compiled_float_define(
    STARFIELD_C, "STARFIELD_CULL_FORWARD_EPSILON"
)
HORIZON_EPSILON = _compiled_float_define(STARFIELD_C, "STARFIELD_HORIZON_EPSILON")
COMPASS_POINT_COUNT = _compiled_int_define(STARFIELD_C, "STARFIELD_COMPASS_POINT_COUNT")
COMPASS_BUCKET_DEGREES = _compiled_float_define(
    STARFIELD_C, "STARFIELD_COMPASS_BUCKET_DEGREES"
)

ZOOM_STEP_COUNT = _compiled_int_define(STARFIELD_H, "STARFIELD_ZOOM_STEP_COUNT")

GUARD_BAND_MIN_Y = _compiled_float_define(STARFIELD_H, "STARFIELD_GUARD_BAND_MIN_Y")
GUARD_BAND_MAX_Y = _compiled_float_define(STARFIELD_H, "STARFIELD_GUARD_BAND_MAX_Y")
GLYPH_ADVANCE_PX = _compiled_float_define(STARFIELD_H, "STARFIELD_GLYPH_ADVANCE_PX")
GLYPH_HEIGHT_PX = _compiled_float_define(STARFIELD_H, "STARFIELD_GLYPH_HEIGHT_PX")
RESERVED_MAX_X = _compiled_float_define(STARFIELD_H, "STARFIELD_LABEL_RESERVED_MAX_X")
RESERVED_MAX_Y = _compiled_float_define(STARFIELD_H, "STARFIELD_LABEL_RESERVED_MAX_Y")
TITLE_SAFE_MARGIN_X = _compiled_float_define(STARFIELD_H, "STARFIELD_TITLE_SAFE_MARGIN_X")
TITLE_SAFE_MARGIN_Y = _compiled_float_define(STARFIELD_H, "STARFIELD_TITLE_SAFE_MARGIN_Y")

# The zoom ladder itself, read out of the one table starfield.c carries
# rather than restated here: the entries are the rung-0 macro and plain
# float literals, and the macro resolves against the compiled define.
_LADDER_RE = re.compile(
    r"static const float starfield_zoom_ladder\[[^\]]+\]\s*=\s*\{(?P<entries>[^}]*)\}",
    re.DOTALL,
)


def _zoom_ladder() -> tuple[float, ...]:
    text = STARFIELD_C.read_text(encoding="utf-8")
    match = _LADDER_RE.search(text)
    assert match is not None, "starfield.c names no starfield_zoom_ladder table"
    rungs: list[float] = []
    for entry in match["entries"].split(","):
        entry = entry.strip()
        if not entry:
            continue
        if entry == "STARFIELD_FOV_X_DEGREES":
            rungs.append(FOV_X_DEGREES)
            continue
        literal = re.fullmatch(r"([0-9.]+)f", entry)
        assert literal is not None, (
            f"ladder entry {entry!r} is neither the rung-0 macro nor a float literal"
        )
        rungs.append(float(literal[1]))
    assert len(rungs) == ZOOM_STEP_COUNT, (
        f"the ladder table carries {len(rungs)} rungs, the define says {ZOOM_STEP_COUNT}"
    )
    return tuple(rungs)


LADDER = _zoom_ladder()

# The compass names, read out of the one table the render layer has rather
# than restated here, so the oracle's bucket order is the source's own.
_COMPASS_POINTS_RE = re.compile(
    r"static const char \*const starfield_compass_points\[[^\]]+\]\s*=\s*\{(?P<names>[^}]*)\}",
    re.DOTALL,
)


def _compass_points() -> tuple[str, ...]:
    text = STARFIELD_C.read_text(encoding="utf-8")
    match = _COMPASS_POINTS_RE.search(text)
    assert match is not None, "starfield.c names no starfield_compass_points table"
    names = tuple(re.findall(r'"([^"]+)"', match["names"]))
    assert len(names) == COMPASS_POINT_COUNT, (
        f"the table carries {len(names)} names, the define says {COMPASS_POINT_COUNT}"
    )
    return names


COMPASS_NAMES = _compass_points()

# The baseline pan rate the console scales: STARS_PAN_DEGREES_PER_SECOND of
# rom/main.c, pinned by tests/test_rom_source.py; the constant-rate relation
# below only needs the number, and the render layer's own contract is the
# factor, which the pan rows carry.
BASE_PAN_RATE_DEGREES_PER_SECOND = 60.0

# ---------------------------------------------------------------------------
# The tolerances, stated next to the comparisons they govern
# ---------------------------------------------------------------------------

# 1e-2 px on the printed %.6f values: the rows are float32 chains judged
# against a double oracle, and the margin rule below only compares rows
# whose decision the float32 rounding cannot move.  The per-bead oracle in
# tests/test_render_harness_c.py holds its curated rows at 1e-3 px; the
# sweep's wider conditioning needs the looser band, still three orders
# below the error a wrong rung tangent or skipped cull costs.
TOL_POS_PX = 1e-2

# The level and on-line invariants: the C line's own endpoints agree to the
# source's 0.001f deduplication band, so 1e-2 px holds the level rule with
# room for the float32 division.
TOL_LEVEL_PX = 1e-2

# The ambiguity margin: a projected coordinate within this many px of a
# screen bound is a decision the float32 chain could land on either side
# of; the gate skips the strict comparison there and holds the weaker
# rules.
AMBIGUITY_MARGIN_PX = 0.05

# The asymptote band on the forward component: at or below it the direction
# is at or past the 90-degree asymptote in both precisions (the band is a
# hundred times the cull threshold's float32 rounding), so both paths must
# cull to the zeroed record.
ASYMPTOTE_FORWARD = 1e-4

# The basis-tangent band: tanf is float32, so the compiled tangent agrees
# with the double tangent of the same angle to a few parts in 1e7; 1e-6
# absolute holds every rung's tangent with room and still fails a wrong
# rung's tangent (the nearest wrong pair differs by 1e-2 at least).
TOL_TANGENT = 1e-6

# The pan-factor band: starfield_pan_scale is one float32 division; 1e-6
# absolute holds every rung and fails a wrong ratio.
TOL_SCALE = 1e-6

# ---------------------------------------------------------------------------
# The independent double oracle, written from the documented conventions
# ---------------------------------------------------------------------------

SCREEN_HALF_WIDTH = SCREEN_WIDTH / 2.0
SCREEN_HALF_HEIGHT = SCREEN_HEIGHT / 2.0


def _unit_vector(altitude_degrees: float, azimuth_degrees: float):
    """The site-frame unit direction, the inverse of the alt/az convention
    src/sky/coords.c builds the places in (src/render/starfield.h)."""
    alt = math.radians(altitude_degrees)
    az = math.radians(azimuth_degrees)
    return (math.cos(alt) * math.cos(az), math.cos(alt) * math.sin(az), math.sin(alt))


def _look_basis(altitude_degrees: float, azimuth_degrees: float):
    """The look basis (forward, right, up), the convention starfield.h's
    struct star_basis documents."""
    alt = math.radians(altitude_degrees)
    az = math.radians(azimuth_degrees)
    sin_alt, cos_alt = math.sin(alt), math.cos(alt)
    sin_az, cos_az = math.sin(az), math.cos(az)
    forward = (cos_alt * cos_az, cos_alt * sin_az, sin_alt)
    right = (-sin_az, cos_az, 0.0)
    up = (-sin_alt * cos_az, -sin_alt * sin_az, cos_alt)
    return forward, right, up


def _dot(first, second) -> float:
    return first[0] * second[0] + first[1] * second[1] + first[2] * second[2]


def _rung_tangents(rung: int) -> tuple[float, float]:
    """The rung's two half-field tangents in double: the horizontal field
    starfield_fov_degrees answers and 0.75x it vertically, the ratio
    STARFIELD_FOV_Y_RATIO states."""
    fov = LADDER[rung]
    tan_x = math.tan(math.radians(fov * 0.5))
    tan_y = math.tan(math.radians(fov * Y_RATIO * 0.5))
    return tan_x, tan_y


def _star_reference(azimuth: float, altitude: float, daz: float, dalt: float,
                    rung: int):
    """The grid star's projection in double: the direction the harness
    builds at (altitude + dalt, azimuth + daz), the three basis dot
    products, the forward-component cull and the two tangent-plane
    divisions through the rung's own tangents.  Returns (x, y, visible,
    culled, ambiguous)."""
    tan_x, tan_y = _rung_tangents(rung)
    direction = _unit_vector(altitude + dalt, azimuth + daz)
    forward, right, up = _look_basis(altitude, azimuth)
    a = _dot(direction, forward)
    b = _dot(direction, right)
    c = _dot(direction, up)

    if a <= ASYMPTOTE_FORWARD:
        return (0.0, 0.0, 0, True, False)
    if a <= CULL_FORWARD_EPSILON + ASYMPTOTE_FORWARD:
        # Within the band both precisions could decide either way.
        return (0.0, 0.0, 0, True, True)

    x = SCREEN_HALF_WIDTH + (b / a) * (SCREEN_HALF_WIDTH / tan_x)
    y = SCREEN_HALF_HEIGHT - (c / a) * (SCREEN_HALF_HEIGHT / tan_y)
    visible = 1 if (0.0 <= x <= SCREEN_MAX_X and 0.0 <= y <= SCREEN_MAX_Y) else 0
    ambiguous = any(
        abs(value - bound) <= AMBIGUITY_MARGIN_PX
        for value, bound in ((x, 0.0), (x, SCREEN_MAX_X),
                             (y, 0.0), (y, SCREEN_MAX_Y))
    )
    return (x, y, visible, False, ambiguous)


def _horizon_reference(altitude: float, azimuth: float, rung: int) -> dict:
    """The clipped altitude-0 horizon line in double at the rung: the
    site-up direction's basis coordinates give the horizon equation, the
    line meets the frame's x edges at the two rows, the guard band rejects
    rows it cannot hold and the frame clip rejects rows off the screen.
    Returns a dict with the record (x0, y0, x1, y1, visible) and the
    `ambiguous` flag: True when either raw edge row sits within the
    ambiguity margin of the frame or guard-band bound that decides it -- a
    decision the float32 chain could land on either side of.  The flag is
    decided on the raw rows, so a line the clip rejects far off the frame
    is a decision, not an ambiguity."""
    tan_x, tan_y = _rung_tangents(rung)
    site_up = _unit_vector(90.0, 0.0)
    forward, right, up = _look_basis(altitude, azimuth)
    su_f = _dot(site_up, forward)
    su_r = _dot(site_up, right)
    su_u = _dot(site_up, up)

    # The right vector is horizontal by construction, so every real view's
    # su_r is zero to within the epsilon band and the source's level-line
    # path is the only path the sweep can take.
    assert abs(su_r) <= HORIZON_EPSILON, (
        f"view alt {altitude} az {azimuth} has a tilted "
        f"right component {su_r}, the oracle's level path would not hold"
    )

    zeroed = {"x0": 0.0, "y0": 0.0, "x1": 0.0, "y1": 0.0, "visible": 0,
              "ambiguous": False}
    if abs(su_r) <= HORIZON_EPSILON and abs(su_u) <= HORIZON_EPSILON:
        # The pole degeneracy: a real view's su_u is cos(altitude), far
        # from the epsilon band at every sweep altitude, so this is a
        # decision whenever it fires -- and it never fires on the workload.
        return zeroed

    kx = su_r * tan_x / SCREEN_HALF_WIDTH
    ky = -su_u * tan_y / SCREEN_HALF_HEIGHT
    k0 = su_f - SCREEN_HALF_WIDTH * kx - SCREEN_HALF_HEIGHT * ky

    y_left = -k0 / ky
    y_right = -(k0 + kx * SCREEN_WIDTH) / ky
    bounds = (0.0, SCREEN_HEIGHT, GUARD_BAND_MIN_Y, GUARD_BAND_MAX_Y)
    ambiguous = any(
        abs(row - bound) <= AMBIGUITY_MARGIN_PX
        for row in (y_left, y_right) for bound in bounds
    )
    if not (GUARD_BAND_MIN_Y <= y_left <= GUARD_BAND_MAX_Y
            and GUARD_BAND_MIN_Y <= y_right <= GUARD_BAND_MAX_Y):
        return {**zeroed, "ambiguous": ambiguous}
    kept = sum(1 for y in (y_left, y_right) if 0.0 <= y <= SCREEN_HEIGHT)
    if kept < 2:
        return {**zeroed, "ambiguous": ambiguous}
    return {"x0": 0.0, "y0": y_left, "x1": SCREEN_WIDTH, "y1": y_right,
            "visible": 1, "ambiguous": ambiguous}


def _compass_reference(altitude: float, azimuth: float, bucket: int,
                       chars: int, rung: int):
    """The compass placement in double at the rung: the bucket's horizon
    direction projected through the look basis, the behind-view and screen
    culls, the glyph-height anchor offset, the reserved readout rectangle
    and the title-safe rectangle.  Returns a dict with the anchor
    (ax, ay, av) and the placement (x, y, visible); `asymptote` when the
    forward component is inside the band both precisions cull at,
    `forward_cull` when the direction is unambiguously behind the view."""
    tan_x, tan_y = _rung_tangents(rung)
    point_azimuth = COMPASS_BUCKET_DEGREES * bucket
    direction = _unit_vector(0.0, point_azimuth)
    forward, right, up = _look_basis(altitude, azimuth)
    a = _dot(direction, forward)
    b = _dot(direction, right)
    c = _dot(direction, up)

    zeroed = {"asymptote": False, "forward_cull": False, "a": a,
              "ax": 0.0, "ay": 0.0, "av": 0, "x": 0.0, "y": 0.0, "visible": 0}
    if abs(a) <= ASYMPTOTE_FORWARD:
        return {"asymptote": True}
    if a <= CULL_FORWARD_EPSILON:
        # Behind the view, unambiguously: the float32 chain's dot product
        # carries at most a few times 1e-7 of rounding, so a component this
        # far under the threshold culls in both precisions and the star path
        # leaves the zeroed record.
        return {**zeroed, "forward_cull": True}

    ax = SCREEN_HALF_WIDTH + (b / a) * (SCREEN_HALF_WIDTH / tan_x)
    ay = SCREEN_HALF_HEIGHT - (c / a) * (SCREEN_HALF_HEIGHT / tan_y)
    av = 1 if (0.0 <= ax <= SCREEN_MAX_X and 0.0 <= ay <= SCREEN_MAX_Y) else 0
    result = {"asymptote": False, "forward_cull": False, "a": a,
              "ax": ax, "ay": ay, "av": av, "x": 0.0, "y": 0.0, "visible": 0}
    if av == 0:
        return result

    # The anchor offset: the baseline one glyph height above the horizon
    # point, the column the horizon point's own.
    y = ay - GLYPH_HEIGHT_PX
    result["y"] = y
    result["x"] = ax

    # The two label rules, decided on the offset placement, then the zeroed
    # record for anything culled.
    if ax < RESERVED_MAX_X and y < RESERVED_MAX_Y:
        return result
    safe_max_x = SCREEN_WIDTH - TITLE_SAFE_MARGIN_X
    safe_max_y = SCREEN_HEIGHT - TITLE_SAFE_MARGIN_Y
    if not (ax >= TITLE_SAFE_MARGIN_X
            and ax + chars * GLYPH_ADVANCE_PX <= safe_max_x
            and y - GLYPH_HEIGHT_PX >= TITLE_SAFE_MARGIN_Y
            and y <= safe_max_y):
        return result
    result["visible"] = 1
    return result


def _is_ambiguous_compass(ref: dict, chars: int) -> bool:
    """True when any cull decision the placement made sits within the
    ambiguity margin of its bound, so the float32 chain could land on the
    other side and the strict comparison would not be about the rule."""
    if ref["asymptote"] or ref["forward_cull"]:
        return ref["asymptote"]
    ax, ay, y = ref["ax"], ref["ay"], ref["y"]
    safe_max_x = SCREEN_WIDTH - TITLE_SAFE_MARGIN_X
    safe_max_y = SCREEN_HEIGHT - TITLE_SAFE_MARGIN_Y
    bounds = (
        (ax, 0.0), (ax, SCREEN_MAX_X),
        (ay, 0.0), (ay, SCREEN_MAX_Y),
        (ax, RESERVED_MAX_X), (y, RESERVED_MAX_Y),
        (ax, TITLE_SAFE_MARGIN_X), (ax + chars * GLYPH_ADVANCE_PX, safe_max_x),
        (y - GLYPH_HEIGHT_PX, TITLE_SAFE_MARGIN_Y), (y, safe_max_y),
    )
    return any(abs(value - bound) <= AMBIGUITY_MARGIN_PX for value, bound in bounds)


def _rung_of_fov(fov_degrees: float) -> int:
    """The rung the walk's clamp reference puts a field at: the zero or
    non-finite fallback at rung 0, else the nearest ladder rung -- the rule
    starfield_view_rung states."""
    if not math.isfinite(fov_degrees) or fov_degrees <= 0.0:
        return 0
    best = 0
    best_distance = abs(fov_degrees - LADDER[0])
    for rung in range(1, ZOOM_STEP_COUNT):
        distance = abs(fov_degrees - LADDER[rung])
        if distance < best_distance:
            best_distance = distance
            best = rung
    return best


def _walk_reference(deltas: tuple[int, ...]) -> list[tuple[int, float]]:
    """The (ret, fov) sequence the clamp contract states for the walk's
    presses against a zero-initialised view: the delta saturates onto the
    ladder's span, the target clamps onto an end rung, a press that lands
    on the rung it is at returns 0 and leaves the field untouched, and a
    real step writes the ladder's own value."""
    fov = 0.0
    rows: list[tuple[int, float]] = []
    for delta in deltas:
        rung = _rung_of_fov(fov)
        saturated = max(-(ZOOM_STEP_COUNT - 1),
                        min(ZOOM_STEP_COUNT - 1, delta))
        target = max(0, min(ZOOM_STEP_COUNT - 1, rung + saturated))
        ret = 0 if target == rung else 1
        if ret == 1:
            fov = LADDER[target]
        rows.append((ret, fov))
    return rows


# ---------------------------------------------------------------------------
# The harness: built once per session, run once per workload
# ---------------------------------------------------------------------------

# The render harness's source list, read out of the Makefile's
# RENDER_HARNESS_SOURCES rather than restated, so the gate builds the same
# units `make test-c` does -- minus that gate's own render_main.c, which
# this workload replaces.
_MAKE_ASSIGN_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)\s*:=\s*(.*)$")
_MAKE_REF_RE = re.compile(r"\$\(([A-Za-z_][A-Za-z0-9_]*)\)")


def _make_variables(text: str) -> dict[str, str]:
    variables = {}
    for line in text.replace("\\\n", " ").splitlines():
        match = _MAKE_ASSIGN_RE.match(line)
        if match is not None:
            variables[match.group(1)] = match.group(2).strip()
    return variables


def _expand_make_value(value: str, variables: dict[str, str], depth: int = 0) -> str:
    assert depth < 8, f"$(...) expansion did not converge at depth {depth}: {value}"

    def replace(match: re.Match[str]) -> str:
        name = match[1]
        assert name in variables, (
            f"$(...) references {name}, which the Makefile never assigns with :="
        )
        return f" {_expand_make_value(variables[name], variables, depth + 1)} "

    return _MAKE_REF_RE.sub(replace, value)


def _harness_sources() -> tuple[Path, ...]:
    variables = _make_variables(MAKEFILE.read_text(encoding="utf-8"))
    assert "RENDER_HARNESS_SOURCES" in variables, (
        "the Makefile assigns no RENDER_HARNESS_SOURCES"
    )
    expanded = _expand_make_value(variables["RENDER_HARNESS_SOURCES"], variables)
    sources = tuple(ROOT / name for name in expanded.split())
    assert STARFIELD_C in sources, (
        f"RENDER_HARNESS_SOURCES is missing the render unit: {sources}"
    )
    return tuple(source for source in sources if source.name != "render_main.c")


def _compiler() -> str:
    compiler = shutil.which("gcc") or shutil.which("cc")
    assert compiler is not None, (
        "no host C compiler on PATH: install gcc or run the gate with "
        "make test-c CC=/path/to/cc"
    )
    return compiler


@pytest.fixture(scope="session")
def harness(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Build tests/c/n64p12_final_main.c against the portable units once per
    session, with the library's own flags, and return the executable."""
    build = tmp_path_factory.mktemp("n64p12_final_acceptance")
    compiler = _compiler()
    objects: list[Path] = []
    for relative in (*_harness_sources(), FINAL_MAIN_C):
        source = relative if relative.is_absolute() else ROOT / relative
        assert source.is_file(), f"{source} does not exist"
        obj = build / f"{source.stem}.o"
        completed = subprocess.run(
            [compiler, *HOST_CFLAGS, "-I", str(ROOT), "-c", str(source), "-o", str(obj)],
            capture_output=True,
            text=True,
            check=False,
        )
        assert completed.returncode == 0, (
            f"{source.name} does not compile:\n{completed.stdout}{completed.stderr}"
        )
        assert not completed.stderr.strip(), (
            f"{source.name} compiles with diagnostics:\n{completed.stderr}"
        )
        objects.append(obj)
    executable = build / "n64p12_final"
    link = subprocess.run(
        [compiler, *HOST_CFLAGS, "-o", str(executable),
         *(str(o) for o in objects), "-lm"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert link.returncode == 0, (
        f"linking the final acceptance harness failed:\n{link.stdout}{link.stderr}"
    )
    return executable


_OK_RE = re.compile(r"^n64p12 final OK$", re.MULTILINE)


def _run(harness: Path, *args: str) -> str:
    completed = subprocess.run(
        [str(harness), *args],
        capture_output=True,
        text=True,
        check=False,
        cwd=ROOT,
    )
    assert completed.returncode == 0, (
        f"the final acceptance harness failed:\n{completed.stdout}\n{completed.stderr}"
    )
    assert _OK_RE.search(completed.stdout) is not None, completed.stdout
    return completed.stdout


# ---------------------------------------------------------------------------
# The harness's printed rows
# ---------------------------------------------------------------------------

# The row regexes only match finite decimals, so a NaN or an infinity that
# slipped past the harness's own self-check fails the row count first
# rather than parsing.
_BASIS_RE = re.compile(
    r"^basis view=(?P<view>\d+) rung=(?P<rung>\d+) tanx=(?P<tanx>-?[0-9.]+) "
    r"tany=(?P<tany>-?[0-9.]+)$",
    re.MULTILINE,
)
_STAR_RE = re.compile(
    r"^star view=(?P<view>\d+) rung=(?P<rung>\d+) daz=(?P<daz>-?[0-9.]+) "
    r"dalt=(?P<dalt>-?[0-9.]+) x=(?P<x>-?[0-9.]+) y=(?P<y>-?[0-9.]+) "
    r"visible=(?P<visible>[01])$",
    re.MULTILINE,
)
_FIN_RE = re.compile(
    r"^fin view=(?P<view>\d+) rung=(?P<rung>\d+) az=(?P<az>-?[0-9.]+) "
    r"alt=(?P<alt>-?[0-9.]+) x0=(?P<x0>-?[0-9.]+) y0=(?P<y0>-?[0-9.]+) "
    r"x1=(?P<x1>-?[0-9.]+) y1=(?P<y1>-?[0-9.]+) visible=(?P<visible>[01])$",
    re.MULTILINE,
)
_CMP_RE = re.compile(
    r"^cmp view=(?P<view>\d+) rung=(?P<rung>\d+) az=(?P<az>-?[0-9.]+) "
    r"alt=(?P<alt>-?[0-9.]+) b=(?P<b>\d+) chars=(?P<chars>\d+) "
    r"ax=(?P<ax>-?[0-9.]+) ay=(?P<ay>-?[0-9.]+) av=(?P<av>[01]) "
    r"x=(?P<x>-?[0-9.]+) y=(?P<y>-?[0-9.]+) visible=(?P<visible>[01])$",
    re.MULTILINE,
)
_WALK_RE = re.compile(
    r"^walk step=(?P<step>\d+) delta=(?P<delta>-?\d+) ret=(?P<ret>[01]) "
    r"fov=(?P<fov>-?[0-9.]+)$",
    re.MULTILINE,
)
_PAN_RE = re.compile(
    r"^pan rung=(?P<rung>-?\d+) fov=(?P<fov>-?[0-9.]+) scale=(?P<scale>-?[0-9.]+)$",
    re.MULTILINE,
)


@pytest.fixture(scope="module")
def sweep(harness: Path) -> dict:
    """One sweep run over every workload view, parsed into per-(view, rung)
    rows.  The star grid is derived from the printed rows themselves -- the
    harness owns the grid -- and held to be the same grid at every view and
    every rung."""
    args: list[str] = ["sweep", str(len(SWEEP_VIEWS))]
    for azimuth, altitude in SWEEP_VIEWS:
        args.append(repr(azimuth))
        args.append(repr(altitude))
    out = _run(harness, *args)

    basis_rows = list(_BASIS_RE.finditer(out))
    star_rows = list(_STAR_RE.finditer(out))
    fin_rows = list(_FIN_RE.finditer(out))
    cmp_rows = list(_CMP_RE.finditer(out))

    view_rungs = [(view, rung) for view in range(len(SWEEP_VIEWS))
                  for rung in range(ZOOM_STEP_COUNT)]
    assert len(basis_rows) == len(view_rungs), (
        f"{len(basis_rows)} of {len(view_rungs)} basis rows parsed"
    )
    assert len(fin_rows) == len(view_rungs), (
        f"{len(fin_rows)} of {len(view_rungs)} fin rows parsed"
    )
    assert len(cmp_rows) == len(view_rungs) * COMPASS_POINT_COUNT, (
        f"{len(cmp_rows)} of {len(view_rungs) * COMPASS_POINT_COUNT} cmp rows parsed"
    )

    grid: set[tuple[float, float]] = set()
    stars: dict[tuple[int, int], dict[tuple[float, float], dict]] = {
        key: {} for key in view_rungs
    }
    for row in star_rows:
        key = (int(row["view"]), int(row["rung"]))
        assert key in stars, f"star row carries unknown view/rung {key}"
        cell = (float(row["daz"]), float(row["dalt"]))
        assert cell not in stars[key], f"view/rung {key} printed {cell} twice"
        stars[key][cell] = row
        grid.add(cell)
    assert len(star_rows) == len(view_rungs) * len(grid), (
        f"{len(star_rows)} star rows over a grid of {len(grid)} cells"
    )
    for key, cells in stars.items():
        assert set(cells) == grid, (
            f"view/rung {key} carries a different grid than the sweep's"
        )

    basis = {}
    for row in basis_rows:
        key = (int(row["view"]), int(row["rung"]))
        assert key not in basis, f"view/rung {key} printed twice"
        basis[key] = row
    fins = {}
    for row in fin_rows:
        key = (int(row["view"]), int(row["rung"]))
        assert key not in fins, f"view/rung {key} printed twice"
        fins[key] = row
    cmps: dict[tuple[int, int], list] = {key: [] for key in view_rungs}
    for row in cmp_rows:
        key = (int(row["view"]), int(row["rung"]))
        bucket = int(row["b"])
        assert 0 <= bucket < COMPASS_POINT_COUNT, f"cmp row carries bucket {bucket}"
        assert not any(entry["b"] == row["b"] for entry in cmps[key]), (
            f"view/rung {key} printed bucket {bucket} twice"
        )
        cmps[key].append(row)
    for entries in cmps.values():
        entries.sort(key=lambda row: int(row["b"]))
        assert [int(entry["b"]) for entry in entries] == list(range(COMPASS_POINT_COUNT))
    return {"basis": basis, "stars": stars, "grid": grid, "fins": fins, "cmps": cmps}


@pytest.fixture(scope="module")
def finsweep(harness: Path) -> dict:
    """The finsweep run over the near-zenith witnesses: fin and cmp rows at
    every rung, no star grid."""
    args: list[str] = ["finsweep", str(len(FINSWEEP_VIEWS))]
    for azimuth, altitude in FINSWEEP_VIEWS:
        args.append(repr(azimuth))
        args.append(repr(altitude))
    out = _run(harness, *args)

    fin_rows = list(_FIN_RE.finditer(out))
    cmp_rows = list(_CMP_RE.finditer(out))
    view_rungs = [(view, rung) for view in range(len(FINSWEEP_VIEWS))
                  for rung in range(ZOOM_STEP_COUNT)]
    assert len(fin_rows) == len(view_rungs), (
        f"{len(fin_rows)} of {len(view_rungs)} finsweep fin rows parsed"
    )
    assert len(cmp_rows) == len(view_rungs) * COMPASS_POINT_COUNT, (
        f"{len(cmp_rows)} of {len(view_rungs) * COMPASS_POINT_COUNT} finsweep cmp "
        "rows parsed"
    )
    fins = {}
    for row in fin_rows:
        key = (int(row["view"]), int(row["rung"]))
        assert key not in fins, f"view/rung {key} printed twice"
        fins[key] = row
    cmps: dict[tuple[int, int], list] = {key: [] for key in view_rungs}
    for row in cmp_rows:
        key = (int(row["view"]), int(row["rung"]))
        cmps[key].append(row)
    for entries in cmps.values():
        entries.sort(key=lambda row: int(row["b"]))
    return {"fins": fins, "cmps": cmps}


@pytest.fixture(scope="module")
def walk(harness: Path) -> list:
    """The walk run over the press sequence, parsed into (delta, ret, fov)
    rows."""
    args: list[str] = ["walk", str(len(WALK_DELTAS))]
    args.extend(str(delta) for delta in WALK_DELTAS)
    out = _run(harness, *args)
    rows = list(_WALK_RE.finditer(out))
    assert len(rows) == len(WALK_DELTAS), (
        f"{len(rows)} of {len(WALK_DELTAS)} walk rows parsed"
    )
    parsed = []
    for index, row in enumerate(rows):
        assert int(row["step"]) == index, f"walk row {index} carries step {row['step']}"
        assert int(row["delta"]) == WALK_DELTAS[index]
        parsed.append((int(row["ret"]), float(row["fov"])))
    return parsed


@pytest.fixture(scope="module")
def pan(harness: Path) -> dict:
    """The pan run, parsed into rung -> (fov, scale)."""
    out = _run(harness, "pan")
    rows = list(_PAN_RE.finditer(out))
    assert len(rows) == ZOOM_STEP_COUNT + 2, (
        f"{len(rows)} pan rows, the {ZOOM_STEP_COUNT} rungs plus the two "
        "out-of-range lookups"
    )
    parsed = {}
    for row in rows:
        rung = int(row["rung"])
        assert rung not in parsed, f"pan rung {rung} printed twice"
        parsed[rung] = (float(row["fov"]), float(row["scale"]))
    return parsed


# ---------------------------------------------------------------------------
# The tests: the sweep against the oracle, the invariants across the stages
# and the rungs, the walk and the pan contract, the artifact agreement
# ---------------------------------------------------------------------------


def test_the_star_grid_rows_match_the_rung_aware_oracle(sweep: dict) -> None:
    """Every star-grid row of the sweep lands where the independent double
    oracle says at that rung: the gnomonic projection through the rung's own
    tangents within 1e-2 px, the same screen-bounds visible verdict, and the
    zeroed record wherever the oracle culls.  Rows whose decision sits within
    the ambiguity margin of a screen bound are held to the finite rule and
    counted, with minimum counts asserted so the sweep cannot pass by
    skipping."""
    counts = {"strict": 0, "skipped": 0, "culled": 0, "visible": 0}

    for view, (azimuth, altitude) in enumerate(SWEEP_VIEWS):
        for rung in range(ZOOM_STEP_COUNT):
            for daz, dalt in sorted(sweep["grid"]):
                row = sweep["stars"][(view, rung)][(daz, dalt)]
                got_x, got_y = float(row["x"]), float(row["y"])
                got_visible = int(row["visible"])
                want_x, want_y, want_visible, culled, ambiguous = _star_reference(
                    azimuth, altitude, daz, dalt, rung
                )

                if culled:
                    counts["culled"] += 1
                    assert got_visible == 0 and got_x == 0.0 and got_y == 0.0, (
                        f"view {view} rung {rung} cell ({daz}, {dalt}): the "
                        f"culled row carries ({got_x}, {got_y}) visible "
                        f"{got_visible}, the zeroed record is the contract"
                    )
                    continue
                if ambiguous:
                    counts["skipped"] += 1
                    continue

                counts["strict"] += 1
                if want_visible == 1:
                    counts["visible"] += 1
                assert got_visible == want_visible, (
                    f"view {view} rung {rung} cell ({daz}, {dalt}): harness "
                    f"visible {got_visible}, the oracle says {want_visible}"
                )
                # Tolerance: 1e-2 px on the printed %.6f values, the band the
                # module docstring states for the sweep's float32 rows.
                assert abs(got_x - want_x) <= TOL_POS_PX, (
                    f"view {view} rung {rung} cell ({daz}, {dalt}): x {got_x}, "
                    f"the oracle says {want_x}, band {TOL_POS_PX}"
                )
                assert abs(got_y - want_y) <= TOL_POS_PX, (
                    f"view {view} rung {rung} cell ({daz}, {dalt}): y {got_y}, "
                    f"the oracle says {want_y}, band {TOL_POS_PX}"
                )

    # The anti-vacuity counts: the grid must actually decide most rows, and
    # both verdicts must appear -- a grid that culled everything or drew
    # everything would prove nothing about the rung's field.  The sweep
    # carries 7 views x 5 rungs x 63 cells = 2205 rows; the bands below sit
    # well under that count and well over the narrow rungs' visible sets.
    assert counts["strict"] >= 1800, f"only {counts} star rows strictly compared"
    assert counts["visible"] >= 1400, f"only {counts['visible']} visible grid stars"
    assert counts["strict"] - counts["visible"] >= 400, (
        f"only {counts['strict'] - counts['visible']} off-screen grid stars"
    )


def test_the_horizon_and_compass_rows_match_the_rung_aware_oracle(
    sweep: dict, finsweep: dict
) -> None:
    """Every fin and cmp row of the sweep and the near-zenith finsweep lands
    where the rung-aware double oracle says: the clipped level line within
    1e-2 px, the placements at their anchor plus glyph offset within 1e-2 px
    with the same cull verdicts, asymptote rows culling to the zeroed record,
    and a not-visible record carrying zeroed coordinates.  Rows the float32
    chain could decide either way are held to the weaker rules and counted."""
    counts = {"fin_strict": 0, "fin_skipped": 0, "cmp_strict": 0, "cmp_skipped": 0,
              "cmp_asymptote": 0, "fin_visible": 0, "cmp_visible": 0}

    for views, run in ((SWEEP_VIEWS, sweep), (FINSWEEP_VIEWS, finsweep)):
        for view, (azimuth, altitude) in enumerate(views):
            for rung in range(ZOOM_STEP_COUNT):
                fin = run["fins"][(view, rung)]
                got_visible = int(fin["visible"])
                got = (float(fin["x0"]), float(fin["y0"]), float(fin["x1"]),
                       float(fin["y1"]), got_visible)
                want = _horizon_reference(altitude, azimuth, rung)

                if got_visible == 1:
                    counts["fin_visible"] += 1
                else:
                    assert got == (0.0, 0.0, 0.0, 0.0, 0), (
                        f"view {view} rung {rung}: the not-visible horizon "
                        f"carries {got}, the zeroed record is the contract"
                    )

                if want["ambiguous"]:
                    counts["fin_skipped"] += 1
                else:
                    counts["fin_strict"] += 1
                    assert got_visible == want["visible"], (
                        f"view {view} rung {rung} (az {azimuth} alt {altitude}): "
                        f"harness says visible {got_visible}, the oracle says "
                        f"{want['visible']}"
                    )
                    if want["visible"] == 1:
                        # Tolerance: 1e-2 px on the printed %.6f values.
                        for got_value, key in zip(got[:4], ("x0", "y0", "x1", "y1"),
                                                  strict=True):
                            assert abs(got_value - want[key]) <= TOL_POS_PX, (
                                f"view {view} rung {rung}: endpoint {got_value}, "
                                f"the oracle says {want[key]}, band {TOL_POS_PX}"
                            )

                for entry in run["cmps"][(view, rung)]:
                    bucket = int(entry["b"])
                    chars = int(entry["chars"])
                    assert chars == len(COMPASS_NAMES[bucket]), (
                        f"view {view} rung {rung} bucket {bucket}: {chars} "
                        f"characters, the bucket name {COMPASS_NAMES[bucket]!r} "
                        f"carries {len(COMPASS_NAMES[bucket])}"
                    )
                    ref = _compass_reference(altitude, azimuth, bucket, chars, rung)
                    got_place_visible = int(entry["visible"])
                    if got_place_visible == 1:
                        counts["cmp_visible"] += 1
                    else:
                        assert float(entry["x"]) == 0.0 and float(entry["y"]) == 0.0, (
                            f"view {view} rung {rung} bucket {bucket}: the "
                            f"not-visible placement carries ({entry['x']}, "
                            f"{entry['y']}), the zeroed record is the contract"
                        )

                    if ref["asymptote"]:
                        counts["cmp_asymptote"] += 1
                        assert got_place_visible == 0 and int(entry["av"]) == 0, (
                            f"view {view} rung {rung} bucket {bucket}: the "
                            "asymptote direction is not culled to the zeroed "
                            "record"
                        )
                        continue
                    if ref["forward_cull"]:
                        assert got_place_visible == 0, (
                            f"view {view} rung {rung} bucket {bucket}: the "
                            "behind-view placement is visible"
                        )
                        continue
                    if _is_ambiguous_compass(ref, chars):
                        counts["cmp_skipped"] += 1
                        continue

                    counts["cmp_strict"] += 1
                    assert int(entry["av"]) == ref["av"], (
                        f"view {view} rung {rung} bucket {bucket}: anchor "
                        f"visible {entry['av']}, the oracle says {ref['av']}"
                    )
                    assert got_place_visible == ref["visible"], (
                        f"view {view} rung {rung} bucket {bucket}: harness says "
                        f"visible {got_place_visible}, the oracle says "
                        f"{ref['visible']}"
                    )
                    if ref["av"] == 1:
                        # Tolerance: 1e-2 px on the printed anchor values.
                        assert abs(float(entry["ax"]) - ref["ax"]) <= TOL_POS_PX, (
                            f"view {view} rung {rung} bucket {bucket}: anchor x "
                            f"{entry['ax']}, the oracle says {ref['ax']}, band "
                            f"{TOL_POS_PX}"
                        )
                        assert abs(float(entry["ay"]) - ref["ay"]) <= TOL_POS_PX, (
                            f"view {view} rung {rung} bucket {bucket}: anchor y "
                            f"{entry['ay']}, the oracle says {ref['ay']}, band "
                            f"{TOL_POS_PX}"
                        )
                    if ref["visible"] == 1:
                        # Tolerance: 1e-2 px on the placement's coordinates.
                        assert abs(float(entry["x"]) - ref["x"]) <= TOL_POS_PX, (
                            f"view {view} rung {rung} bucket {bucket}: placement "
                            f"x {entry['x']}, the oracle says {ref['x']}, band "
                            f"{TOL_POS_PX}"
                        )
                        assert abs(float(entry["y"]) - ref["y"]) <= TOL_POS_PX, (
                            f"view {view} rung {rung} bucket {bucket}: placement "
                            f"y {entry['y']}, the oracle says {ref['y']}, band "
                            f"{TOL_POS_PX}"
                        )

    # The anti-vacuity counts: the run must actually decide most rows, and
    # the near-zenith witness must contribute its rejected horizon and its
    # fully culled compass at every rung.  The workload carries (7 + 1)
    # views x 5 rungs = 40 fin rows and 8 compass rows each; the bands sit
    # under those counts and over the narrow rungs' culled sets.
    assert counts["fin_strict"] >= 30, f"only {counts} fin rows strictly compared"
    assert counts["fin_visible"] >= 10, f"only {counts['fin_visible']} visible horizons"
    assert counts["cmp_strict"] >= 130, (
        f"only {counts['cmp_strict']} compass rows strictly compared"
    )
    assert counts["cmp_visible"] >= 10, (
        f"only {counts['cmp_visible']} visible compass placements"
    )
    assert counts["cmp_asymptote"] >= 5, (
        f"only {counts['cmp_asymptote']} asymptote rows witnessed"
    )


def test_the_basis_tangents_follow_the_ladder_at_every_rung(sweep: dict) -> None:
    """The two half-field tangents the basis carries are the rung's own: the
    horizontal tangent of half starfield_fov_degrees' field and the vertical
    tangent of 0.75x that field, the 4:3 ratio at every rung -- within
    1e-6, the float32 band the tolerance states, still three orders below
    the gap between neighbouring rungs' tangents."""
    for (view, rung), row in sweep["basis"].items():
        want_x, want_y = _rung_tangents(rung)
        got_x, got_y = float(row["tanx"]), float(row["tany"])
        assert abs(got_x - want_x) <= TOL_TANGENT, (
            f"view {view} rung {rung}: tanx {got_x}, the ladder says {want_x}"
        )
        assert abs(got_y - want_y) <= TOL_TANGENT, (
            f"view {view} rung {rung}: tany {got_y}, the 0.75x field says "
            f"{want_y}"
        )
        # The vertical field is the horizontal's 0.75x at every rung, the
        # screen's own ratio: the tangent ratio is not 0.75 (tangents are not
        # linear), but the angle behind it is, which is what the comparison
        # above holds.  The rung-0 pair must be the fixed FOV's own.
        if rung == 0:
            assert abs(got_x - math.tan(math.radians(FOV_X_DEGREES / 2.0))) <= TOL_TANGENT
            assert abs(got_y - math.tan(math.radians(FOV_Y_DEGREES / 2.0))) <= TOL_TANGENT


def test_the_visible_sets_narrow_monotonically_with_the_rung(sweep: dict) -> None:
    """The rung-4-subset-of-rung-0 relation of US-4, generalised: for every
    view, a grid direction the harness draws at rung r+1 is drawn at rung r
    too, wherever neither rung's decision sits within the ambiguity margin
    of a screen bound -- the field only narrows, so a direction inside the
    narrow field is inside the wide one's.  The counts assert the relation
    is actually witnessed at every consecutive pair, rung 4 to rung 0
    included."""
    witnessed = dict.fromkeys(range(ZOOM_STEP_COUNT - 1), 0)
    excluded = 0

    for view in range(len(SWEEP_VIEWS)):
        for rung in range(ZOOM_STEP_COUNT - 1):
            wide_key = (view, rung)
            narrow_key = (view, rung + 1)
            for daz, dalt in sorted(sweep["grid"]):
                narrow_row = sweep["stars"][narrow_key][(daz, dalt)]
                if int(narrow_row["visible"]) != 1:
                    continue
                narrow_ref = _star_reference(
                    *SWEEP_VIEWS[view], daz, dalt, rung + 1
                )
                wide_ref = _star_reference(*SWEEP_VIEWS[view], daz, dalt, rung)
                if narrow_ref[4] or wide_ref[4]:
                    # A decision the float32 chain could land on either side
                    # of at one of the two rungs: the subset claim would not
                    # be about the rule.
                    excluded += 1
                    continue
                wide_row = sweep["stars"][wide_key][(daz, dalt)]
                assert int(wide_row["visible"]) == 1, (
                    f"view {view}: the direction ({daz}, {dalt}) is drawn at "
                    f"rung {rung + 1} but not at rung {rung} -- the visible "
                    "set does not narrow monotonically with the ladder"
                )
                witnessed[rung] += 1

    for rung, count in witnessed.items():
        assert count >= 10, (
            f"only {count} subset witnesses at the rung {rung} -> {rung + 1} pair"
        )
    assert witnessed[ZOOM_STEP_COUNT - 2] >= 10, (
        "the rung-4-subset-of-rung-3 pair witnessed nothing"
    )


def test_the_cross_stage_geometry_holds_at_every_rung(sweep: dict,
                                                      finsweep: dict) -> None:
    """The invariants no single stage owns, at every rung: the horizon line
    is level and spans the frame whenever visible; every visible compass
    label sits one glyph height above the very line the fin rows print, at
    the line's own columns, its text rectangle inside the title-safe box and
    clear of the reserved readout rectangle; and the near-zenith view's
    rejected horizon leaves no compass label visible anywhere -- the rule
    the ROM's pass gate mirrors."""
    safe_min_x = TITLE_SAFE_MARGIN_X
    safe_max_x = SCREEN_WIDTH - TITLE_SAFE_MARGIN_X
    safe_min_y = TITLE_SAFE_MARGIN_Y
    safe_max_y = SCREEN_HEIGHT - TITLE_SAFE_MARGIN_Y

    for run, views in ((sweep, SWEEP_VIEWS), (finsweep, FINSWEEP_VIEWS)):
        for view, (_azimuth, _altitude) in enumerate(views):
            for rung in range(ZOOM_STEP_COUNT):
                fin = run["fins"][(view, rung)]
                if int(fin["visible"]) == 1:
                    y0, y1 = float(fin["y0"]), float(fin["y1"])
                    assert abs(y0 - y1) <= TOL_LEVEL_PX, (
                        f"view {view} rung {rung}: the horizon line is not "
                        f"level, rows {y0} and {y1}"
                    )
                    xs = sorted((float(fin["x0"]), float(fin["x1"])))
                    assert (abs(xs[0]) <= TOL_LEVEL_PX
                            and abs(xs[1] - SCREEN_WIDTH) <= TOL_LEVEL_PX), (
                        f"view {view} rung {rung}: the visible line's endpoints "
                        f"{xs} do not span the frame's x edges"
                    )
                    assert 0.0 <= y0 <= SCREEN_HEIGHT, (
                        f"view {view} rung {rung}: the visible line's row {y0} "
                        "is off the frame"
                    )
                    horizon_y = (y0 + y1) / 2.0
                else:
                    horizon_y = None

                for entry in run["cmps"][(view, rung)]:
                    chars = int(entry["chars"])
                    place_visible = int(entry["visible"])
                    if horizon_y is None:
                        assert place_visible == 0, (
                            f"view {view} rung {rung} bucket {entry['b']}: the "
                            "horizon is not visible but the label is -- the "
                            "compass pass gates on the horizon"
                        )
                        continue
                    if place_visible == 0:
                        continue
                    # Tolerance: 1e-2 px, the sweep band.
                    assert abs(float(entry["y"]) + GLYPH_HEIGHT_PX
                               - horizon_y) <= TOL_POS_PX, (
                        f"view {view} rung {rung} bucket {entry['b']}: the "
                        f"label's baseline row {entry['y']} plus one glyph "
                        f"height does not land on the horizon row {horizon_y}"
                        " -- the two stages compute one geometry"
                    )
                    assert abs(float(entry["y"])
                               - (float(entry["ay"]) - GLYPH_HEIGHT_PX)) <= TOL_POS_PX, (
                        f"view {view} rung {rung} bucket {entry['b']}: the "
                        "placement is not one glyph height above its own anchor"
                    )
                    assert abs(float(entry["x"]) - float(entry["ax"])) <= TOL_POS_PX, (
                        f"view {view} rung {rung} bucket {entry['b']}: the "
                        "placement's column is not its anchor's own"
                    )
                    x, y = float(entry["x"]), float(entry["y"])
                    assert x >= safe_min_x and x + chars * GLYPH_ADVANCE_PX <= safe_max_x, (
                        f"view {view} rung {rung} bucket {entry['b']}: the "
                        "visible label's text column span leaves the title-safe "
                        "columns"
                    )
                    assert y - GLYPH_HEIGHT_PX >= safe_min_y and y <= safe_max_y, (
                        f"view {view} rung {rung} bucket {entry['b']}: the "
                        "visible label's text row span leaves the title-safe "
                        "rows"
                    )
                    assert not (x < RESERVED_MAX_X and y < RESERVED_MAX_Y), (
                        f"view {view} rung {rung} bucket {entry['b']}: the "
                        "visible label lands inside the reserved readout "
                        "rectangle"
                    )


def test_the_walk_holds_the_clamp_contract(walk: list) -> None:
    """The zoom control's semantics end to end against the zero-initialised
    view: the -1 press at the zeroed field is a no-op that leaves fov at 0
    and returns 0 -- the rung-0 fallback at work; four +1 presses walk the
    ladder down to the narrowest rung with return 1 each; the two presses
    past the narrow end return 0 with the field untouched; the seven -1
    presses walk back up and three past the wide end no-op; and the
    saturating +10 and -10 deltas step onto the far end from either end with
    return 1 -- the delta saturation starfield_zoom states."""
    want = _walk_reference(WALK_DELTAS)
    assert len(walk) == len(want), f"{len(walk)} walk rows against {len(want)} steps"
    for index, ((got_ret, got_fov), (want_ret, want_fov)) in enumerate(
        zip(walk, want, strict=True)
    ):
        assert got_ret == want_ret, (
            f"walk step {index} (delta {WALK_DELTAS[index]}): return {got_ret}, "
            f"the clamp contract says {want_ret}"
        )
        assert got_fov == pytest.approx(want_fov, abs=1e-6), (
            f"walk step {index} (delta {WALK_DELTAS[index]}): fov {got_fov}, "
            f"the contract says {want_fov}"
        )

    # The zeroed-field no-op is witnessed exactly: the first press leaves the
    # field at 0, not at a rung value -- the fallback rung is a projection
    # rule, not a written field.
    assert walk[0] == (0, 0.0), f"the zeroed field's first press carries {walk[0]}"
    # Every field the walk ever writes is a ladder value.
    for index, (ret, fov) in enumerate(walk):
        if ret == 1:
            assert any(fov == pytest.approx(rung, abs=1e-6) for rung in LADDER), (
                f"walk step {index} wrote the non-ladder field {fov}"
            )


def test_the_pan_scale_holds_the_constant_rate_relation(pan: dict) -> None:
    """The pan-rate factor of every rung: starfield_pan_scale is exactly 1.0
    at rung 0 -- the pinned 60 deg/s pan behaviour is unchanged -- fov/90 at
    every other rung within 1e-6, the out-of-range lookups clamp onto the end
    rungs, and the baseline rate over the rung's field is the same
    screen-widths-per-second at every rung: 60 deg/s times the factor over
    the field is 60/90 at every rung, about 6.7 deg/s of pan at rung 4."""
    assert pan[0][1] == 1.0, (
        f"the rung-0 pan scale is {pan[0][1]}, the contract is exactly 1.0"
    )
    for rung in range(-1, ZOOM_STEP_COUNT + 1):
        got_fov, got_scale = pan[rung]
        clamped = max(0, min(ZOOM_STEP_COUNT - 1, rung))
        want_fov = LADDER[clamped]
        assert got_fov == pytest.approx(want_fov, abs=1e-6), (
            f"pan rung {rung}: field {got_fov}, the lookup says {want_fov}"
        )
        # Tolerance: 1e-6 on the factor, one float32 division's rounding.
        assert got_scale == pytest.approx(want_fov / FOV_X_DEGREES, abs=TOL_SCALE), (
            f"pan rung {rung}: scale {got_scale}, the field says "
            f"{want_fov / FOV_X_DEGREES}"
        )
        # The constant-rate relation: the baseline rate over the field is the
        # same at every rung -- a full-deflection pan crosses the same number
        # of screen widths per second wherever the ladder sits.
        rate = BASE_PAN_RATE_DEGREES_PER_SECOND * got_scale
        assert rate / got_fov == pytest.approx(
            BASE_PAN_RATE_DEGREES_PER_SECOND / FOV_X_DEGREES, abs=TOL_SCALE
        ), (
            f"pan rung {rung}: {rate} deg/s over a {got_fov} degree field is "
            "not the ladder's constant screen-widths-per-second"
        )
    # The PRD's rung-4 number: about 6.7 deg/s at the narrowest rung.
    rung_4_rate = BASE_PAN_RATE_DEGREES_PER_SECOND * pan[ZOOM_STEP_COUNT - 1][1]
    assert abs(rung_4_rate - 6.7) <= 0.05, (
        f"the rung-4 pan rate is {rung_4_rate} deg/s, the PRD says about 6.7"
    )


def test_the_ticket_artifacts_agree_on_the_ladder() -> None:
    """The cross-artifact consistency the ticket's documentation asks for:
    the ladder table starfield.c carries, the README's rung sentence and
    frame-time table, the PRD's data model, the ZOOM_STEP default of
    rom/Makefile and rom/main.c's fallback, and the vmag 6.5 magnitude limit
    of the README, the packer and the render layer all state the same five
    rungs and the same limit -- and the frame-time table's rung-4 added-tick
    median is no redder than the rung-0 one, the direction the PRD's
    performance constraint predicts."""
    # The compiled ladder is the documented one, rung 0 the fixed FOV.
    assert LADDER == (90.0, 60.0, 40.0, 25.0, 10.0), (
        f"the compiled ladder is {LADDER}"
    )
    assert LADDER[0] == FOV_X_DEGREES, (
        "rung 0 is not STARFIELD_FOV_X_DEGREES, the N64P-13 pin"
    )

    readme = README.read_text(encoding="utf-8")

    # The README's rung sentence carries the same five horizontal fields.
    sentence = re.search(
        r"horizontal fields of view ([0-9, and]+) degrees", readme
    )
    assert sentence is not None, "the README names no rung sentence"
    readme_rungs = tuple(
        float(number) for number in re.findall(r"[0-9]+", sentence[1])
    )
    assert readme_rungs == LADDER, (
        f"the README's rung sentence lists {readme_rungs}, the ladder is {LADDER}"
    )

    # The PRD's data model carries the same rungs, horizontally and
    # vertically, the vertical list the 0.75x ratio says.
    prd = PRD.read_text(encoding="utf-8")
    ladder_line = re.search(
        r"horizontal FOV ([0-9., ]+) deg (?:and|;) vertical ([0-9., ]+) deg",
        prd,
    )
    assert ladder_line is not None, "the PRD names no ladder data model"
    prd_horizontal = tuple(
        float(number) for number in re.findall(r"[0-9.]+", ladder_line[1])
    )
    prd_vertical = tuple(
        float(number) for number in re.findall(r"[0-9.]+", ladder_line[2])
    )
    assert prd_horizontal == LADDER, (
        f"the PRD's horizontal rungs are {prd_horizontal}, the ladder is {LADDER}"
    )
    want_vertical = tuple(rung * Y_RATIO for rung in LADDER)
    assert prd_vertical == want_vertical, (
        f"the PRD's vertical rungs are {prd_vertical}, the 0.75x ratio says "
        f"{want_vertical}"
    )

    # The build knob's default is the widest rung, in both places that state
    # it, and the boot initialiser goes through the ladder lookup.
    rom_makefile = ROM_MAKEFILE.read_text(encoding="utf-8")
    knob = re.search(r"^ZOOM_STEP \?= (\d+)$", rom_makefile, re.MULTILINE)
    assert knob is not None, "rom/Makefile assigns no ZOOM_STEP default"
    assert int(knob[1]) == 0, (
        f"the ZOOM_STEP default is {knob[1]}, the default build is rung 0"
    )
    rom_main = ROM_MAIN_C.read_text(encoding="utf-8")
    fallback = re.search(r"#ifndef ZOOM_STEP\s*\n#define ZOOM_STEP (\d+)", rom_main)
    assert fallback is not None, "rom/main.c carries no ZOOM_STEP fallback"
    assert int(fallback[1]) == int(knob[1]), (
        "rom/main.c's fallback and rom/Makefile's default disagree"
    )
    assert "starfield_fov_degrees(ZOOM_STEP)" in rom_main, (
        "the boot rung does not go through the ladder lookup"
    )

    # The magnitude limit is vmag 6.5 at every rung in all three places that
    # state it: the README, the packer's default cut and the render layer's
    # documentation.
    assert "vmag 6.5 at every one of the five rungs" in readme, (
        "the README does not state the per-rung magnitude limit"
    )
    packer = PACK_CATALOG.read_text(encoding="utf-8")
    limit = re.search(r"^DEFAULT_LIMIT_MAG = ([0-9.]+)$", packer, re.MULTILINE)
    assert limit is not None, "tools/pack_catalog.py assigns no DEFAULT_LIMIT_MAG"
    assert float(limit[1]) == 6.5, f"the packer's cut is {limit[1]}, not 6.5"
    header = STARFIELD_H.read_text(encoding="utf-8")
    assert "magnitude limit is vmag 6.5 at every rung" in header, (
        "the render layer does not document the per-rung magnitude limit"
    )

    # The frame-time table: both extremes present, each row's field of view
    # the ladder's own, the magnitude limit the same at both, and the rung-4
    # added-tick median no redder than the rung-0 one.
    table_rows = {}
    for line in readme.splitlines():
        match = re.match(r"^\| `ZOOM_STEP=(\d+)`.*\|$", line)
        if match is None:
            continue
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        assert len(cells) == 8, f"the frame-time row carries {len(cells)} cells"
        table_rows[int(match[1])] = cells
    assert set(table_rows) == {0, ZOOM_STEP_COUNT - 1}, (
        f"the frame-time table carries rungs {sorted(table_rows)}"
    )
    added_medians = {}
    for rung, cells in table_rows.items():
        fov_numbers = tuple(
            float(number) for number in re.findall(r"[0-9]+(?:\.[0-9]+)?", cells[1])
        )
        assert fov_numbers == (LADDER[rung], LADDER[rung] * Y_RATIO), (
            f"the rung {rung} row's field {cells[1]!r} is not the ladder's"
        )
        assert cells[2] == "vmag 6.5", (
            f"the rung {rung} row's magnitude limit is {cells[2]!r}"
        )
        median = re.fullmatch(r"([0-9,]+) \([0-9]+ ms\)", cells[7])
        assert median is not None, (
            f"the rung {rung} row's added median {cells[7]!r} is not a number"
        )
        added_medians[rung] = int(median[1].replace(",", ""))
    assert added_medians[ZOOM_STEP_COUNT - 1] <= added_medians[0], (
        f"the rung-4 added median {added_medians[ZOOM_STEP_COUNT - 1]} is "
        f"redder than the rung-0 one {added_medians[0]}"
    )
