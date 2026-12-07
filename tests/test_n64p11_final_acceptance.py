"""Final acceptance gate for N64P-11: horizon, compass labels, panel readout.

This module is the ticket's end-to-end host proof.  It builds
tests/c/n64p11_final_main.c against the same portable units `make test-c`
links into its render harness -- the Makefile's RENDER_HARNESS_SOURCES minus
the per-bead render_main.c -- feeds it one deterministic workload: a sweep of
93 views, every view run through the whole chain the ROM's cached frame path
walks (starfield_build_basis, then starfield_horizon_line, then the eight
starfield_compass_place placements over their starfield_project_vector
anchors, then starfield_view_readout), and judges every printed row against
an independently written double oracle and against the cross-stage invariants
no per-bead gate holds:

* the sweep's horizon rows match the oracle's clipped level line within
  1e-2 px wherever the decision is unambiguous, are level, span the frame and
  zero out when not visible;
* every compass placement matches the oracle's projected anchor plus glyph
  offset, reserved-rectangle and title-safe culls within 1e-2 px, the
  asymptote rows cull to the zeroed record, and every visible placement sits
  on the very horizon line the fin rows print -- the two stages computing one
  geometry two ways;
* a not-visible horizon leaves no compass label visible anywhere (the rule
  the ROM's pass gate mirrors);
* every visible label's text rectangle lies inside the 32..288 x 24..216
  title-safe box and clear of the reserved readout rectangle;
* every readout row equals the oracle's "S 180 / 30"-form string exactly,
  azimuth wrapped and altitude clamped, and the ticket's example view
  (az 180 alt 30) prints exactly that line with S the one visible label;
* the witness views -- the PRD's four, the guard-band near-zenith, the two
  degenerate poles and the reserved-rectangle witness -- hold their exact
  visible sets, and the readout buffer guard leaves a too-small buffer
  untouched.

Rows the double oracle cannot decide unambiguously (a projection within
0.05 px of a cull bound, or a direction within 1e-4 of the 90-degree
asymptote) are held to the weaker rule that still applies -- finite
coordinates, the zeroed record when the harness says not visible -- and the
gate counts them, with minimum counts asserted so no test can pass by
skipping everything.  The console-only behaviour the PRD adds on top -- the
draw stages, the joypad toggle, the font registration and the readout move
-- is held by the source gates in tests/test_rom_source.py, the asset and
staging gates by tests/test_font_data.py and tests/test_rom_dfs_assets.py,
the frame-time report by tests/test_readme.py and the picture gate by
`make smoke`; none of those are restated here.

Run with `python3 -m pytest -q tests/test_n64p11_final_acceptance.py` or as
part of `make test`.  Only the host compiler is used.
"""

import math
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

FINAL_MAIN_C = ROOT / "tests" / "c" / "n64p11_final_main.c"
STARFIELD_C = ROOT / "src" / "render" / "starfield.c"
STARFIELD_H = ROOT / "src" / "render" / "starfield.h"
MAKEFILE = ROOT / "Makefile"

HOST_CFLAGS = ("-std=c99", "-Wall", "-Wextra", "-Werror", "-O2")

# ---------------------------------------------------------------------------
# The workloads: deterministic, generated here, never random at run time
# ---------------------------------------------------------------------------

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
# line.  Views absent from the table are judged by the oracle alone.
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
SCREEN_WIDTH = _compiled_float_define(STARFIELD_C, "STARFIELD_SCREEN_WIDTH")
SCREEN_HEIGHT = _compiled_float_define(STARFIELD_C, "STARFIELD_SCREEN_HEIGHT")
SCREEN_MAX_X = _compiled_float_define(STARFIELD_C, "STARFIELD_SCREEN_MAX_X")
SCREEN_MAX_Y = _compiled_float_define(STARFIELD_C, "STARFIELD_SCREEN_MAX_Y")
CULL_FORWARD_EPSILON = _compiled_float_define(
    STARFIELD_C, "STARFIELD_CULL_FORWARD_EPSILON"
)
HORIZON_EPSILON = _compiled_float_define(STARFIELD_C, "STARFIELD_HORIZON_EPSILON")
COMPASS_BUCKET_DEGREES = _compiled_float_define(
    STARFIELD_C, "STARFIELD_COMPASS_BUCKET_DEGREES"
)
COMPASS_FIRST_BOUNDARY_DEGREES = _compiled_float_define(
    STARFIELD_C, "STARFIELD_COMPASS_FIRST_BOUNDARY_DEGREES"
)
COMPASS_POINT_COUNT = _compiled_int_define(STARFIELD_C, "STARFIELD_COMPASS_POINT_COUNT")

GUARD_BAND_MIN_Y = _compiled_float_define(STARFIELD_H, "STARFIELD_GUARD_BAND_MIN_Y")
GUARD_BAND_MAX_Y = _compiled_float_define(STARFIELD_H, "STARFIELD_GUARD_BAND_MAX_Y")
GLYPH_ADVANCE_PX = _compiled_float_define(STARFIELD_H, "STARFIELD_GLYPH_ADVANCE_PX")
GLYPH_HEIGHT_PX = _compiled_float_define(STARFIELD_H, "STARFIELD_GLYPH_HEIGHT_PX")
RESERVED_MAX_X = _compiled_float_define(STARFIELD_H, "STARFIELD_LABEL_RESERVED_MAX_X")
RESERVED_MAX_Y = _compiled_float_define(STARFIELD_H, "STARFIELD_LABEL_RESERVED_MAX_Y")
TITLE_SAFE_MARGIN_X = _compiled_float_define(STARFIELD_H, "STARFIELD_TITLE_SAFE_MARGIN_X")
TITLE_SAFE_MARGIN_Y = _compiled_float_define(STARFIELD_H, "STARFIELD_TITLE_SAFE_MARGIN_Y")
READOUT_MAX_BYTES = _compiled_int_define(STARFIELD_H, "STARFIELD_READOUT_MAX_BYTES")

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

# ---------------------------------------------------------------------------
# The tolerances, stated next to the comparisons they govern
# ---------------------------------------------------------------------------

# 1e-2 px on the printed %.6f values: the rows are float32 chains judged
# against a double oracle, and the margin rule below only compares rows whose
# decision the float32 rounding cannot move.  The per-bead oracles hold their
# curated rows at 1e-3 px; the sweep's wider conditioning needs the looser
# band, still three orders below the error a wrong basis or skipped cull costs.
TOL_POS_PX = 1e-2

# The level and on-line invariants: the C line's own endpoints agree to the
# source's 0.001f deduplication band, so 1e-2 px holds the level rule with
# room for the float32 division.
TOL_LEVEL_PX = 1e-2

# The ambiguity margin: a projected coordinate within this many px of a cull
# bound, or a forward component within this many px of the cull threshold's
# own scale, is a decision the float32 chain could land on either side of;
# the gate skips the strict comparison there and holds the weaker rules.
AMBIGUITY_MARGIN_PX = 0.05

# The asymptote band on the forward component: at or below it the direction
# is at or past the 90-degree asymptote in both precisions (the band is a
# hundred times the cull threshold's float32 rounding and far below the
# sweep's smallest well-conditioned component), so both paths must cull to
# the zeroed record.
ASYMPTOTE_FORWARD = 1e-4

# ---------------------------------------------------------------------------
# The independent double oracle, written from the documented conventions
# ---------------------------------------------------------------------------

TAN_HALF_FOV_X = math.tan(math.radians(FOV_X_DEGREES / 2.0))
TAN_HALF_FOV_Y = math.tan(math.radians(FOV_Y_DEGREES / 2.0))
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


def _horizon_reference(altitude_degrees: float, azimuth_degrees: float):
    """The clipped altitude-0 horizon line in double: the site-up direction's
    basis coordinates give the horizon equation, the line meets the frame's
    x edges at the two rows, the guard band rejects rows it cannot hold and
    the frame clip rejects rows off the screen.  Returns
    (x0, y0, x1, y1, visible)."""
    site_up = _unit_vector(90.0, 0.0)
    forward, right, up = _look_basis(altitude_degrees, azimuth_degrees)
    su_f = _dot(site_up, forward)
    su_r = _dot(site_up, right)
    su_u = _dot(site_up, up)

    # The right vector is horizontal by construction, so every real view's
    # su_r is zero to within the epsilon band and the source's level-line
    # path is the only path the sweep can take; a view that broke that would
    # be one within a hair of the poles, whose line the guard band rejects
    # either way.
    assert abs(su_r) <= HORIZON_EPSILON, (
        f"view alt {altitude_degrees} az {azimuth_degrees} has a tilted "
        f"right component {su_r}, the oracle's level path would not hold"
    )

    if abs(su_r) <= HORIZON_EPSILON and abs(su_u) <= HORIZON_EPSILON:
        return (0.0, 0.0, 0.0, 0.0, 0)

    kx = su_r * TAN_HALF_FOV_X / SCREEN_HALF_WIDTH
    ky = -su_u * TAN_HALF_FOV_Y / SCREEN_HALF_HEIGHT
    k0 = su_f - SCREEN_HALF_WIDTH * kx - SCREEN_HALF_HEIGHT * ky

    y_left = -k0 / ky
    y_right = -(k0 + kx * SCREEN_WIDTH) / ky
    if not (GUARD_BAND_MIN_Y <= y_left <= GUARD_BAND_MAX_Y
            and GUARD_BAND_MIN_Y <= y_right <= GUARD_BAND_MAX_Y):
        return (0.0, 0.0, 0.0, 0.0, 0)
    kept = sum(1 for y in (y_left, y_right) if 0.0 <= y <= SCREEN_HEIGHT)
    if kept < 2:
        return (0.0, 0.0, 0.0, 0.0, 0)
    return (0.0, y_left, SCREEN_WIDTH, y_right, 1)


def _compass_reference(altitude_degrees: float, azimuth_degrees: float,
                       bucket: int, chars: int):
    """The compass placement in double: the bucket's horizon direction
    projected through the look basis, the behind-view and screen culls, the
    glyph-height anchor offset, the reserved readout rectangle and the
    title-safe rectangle.  Returns a dict with the anchor (ax, ay, av) and
    the placement (x, y, visible); `asymptote` when the forward component is
    inside the band both precisions cull at, `forward_cull` when the
    direction is unambiguously behind the view and the star path zeroes the
    record."""
    point_azimuth = COMPASS_BUCKET_DEGREES * bucket
    direction = _unit_vector(0.0, point_azimuth)
    forward, right, up = _look_basis(altitude_degrees, azimuth_degrees)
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

    ax = SCREEN_HALF_WIDTH + (b / a) * (SCREEN_HALF_WIDTH / TAN_HALF_FOV_X)
    ay = SCREEN_HALF_HEIGHT - (c / a) * (SCREEN_HALF_HEIGHT / TAN_HALF_FOV_Y)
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


def _normalize_deg(angle: float) -> float:
    """The wrap skytime_normalize_deg states: fmod into [0, 360)."""
    wrapped = math.fmod(angle, 360.0)
    if wrapped < 0.0:
        wrapped += 360.0
    if wrapped >= 360.0:
        wrapped = 0.0
    return wrapped


def _readout_reference(azimuth_degrees: float, altitude_degrees: float) -> str:
    """The panel's direction line in double: the bucket name, the wrapped
    three-digit azimuth, the clamped integer altitude in the %02d forms the
    formatter's own branches state -- exact string, no tolerance."""
    normalised = _normalize_deg(azimuth_degrees)
    bucket = int((normalised + COMPASS_FIRST_BOUNDARY_DEGREES)
                 / COMPASS_BUCKET_DEGREES)
    if bucket >= COMPASS_POINT_COUNT:
        bucket -= COMPASS_POINT_COUNT
    name = COMPASS_NAMES[bucket]
    az_digits = int(normalised)  # truncation towards zero, [0, 359]
    altitude = min(max(altitude_degrees, -90.0), 90.0)
    alt_digits = int(altitude)  # truncation towards zero, [-90, 90]
    if alt_digits < 0:
        alt_field = f"-{-alt_digits}"
    elif alt_digits < 10:
        alt_field = f"0{alt_digits}"
    else:
        alt_field = f"{alt_digits}"
    return f"{name} {az_digits:03d} / {alt_field}"


def _is_ambiguous_compass(ref: dict, chars: int) -> bool:
    """True when any cull decision the placement made sits within the
    ambiguity margin of its bound, so the float32 chain could land on the
    other side and the strict comparison would not be about the rule.  A
    behind-view record is decided: the component is unambiguously under the
    threshold in both precisions."""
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


def _is_ambiguous_horizon(ref) -> bool:
    """True when the horizon verdict sits within the ambiguity margin of the
    frame or guard-band bound that decides it."""
    y = ref[1]
    bounds = (0.0, SCREEN_HEIGHT, GUARD_BAND_MIN_Y, GUARD_BAND_MAX_Y)
    return any(abs(y - bound) <= AMBIGUITY_MARGIN_PX for bound in bounds)


# ---------------------------------------------------------------------------
# The harness: built once per session, run once per workload
# ---------------------------------------------------------------------------

# The render harness's source list, read out of the Makefile's
# RENDER_HARNESS_SOURCES rather than restated, so the gate builds the same
# units `make test-c` does -- minus that gate's own render_main.c, which this
# workload replaces.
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
    """Build tests/c/n64p11_final_main.c against the portable units once per
    session, with the library's own flags, and return the executable."""
    build = tmp_path_factory.mktemp("n64p11_final_acceptance")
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
    executable = build / "n64p11_final"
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
# slipped past the harness's own self-check fails the row count first rather
# than parsing.
_OK_RE = re.compile(r"^n64p11 final OK$", re.MULTILINE)
_FIN_RE = re.compile(
    r"^fin view=(?P<view>\d+) az=(?P<az>-?[0-9.]+) alt=(?P<alt>-?[0-9.]+) "
    r"x0=(?P<x0>-?[0-9.]+) y0=(?P<y0>-?[0-9.]+) x1=(?P<x1>-?[0-9.]+) "
    r"y1=(?P<y1>-?[0-9.]+) visible=(?P<visible>[01])$",
    re.MULTILINE,
)
_CMP_RE = re.compile(
    r"^cmp view=(?P<view>\d+) az=(?P<az>-?[0-9.]+) alt=(?P<alt>-?[0-9.]+) "
    r"b=(?P<b>\d+) chars=(?P<chars>\d+) ax=(?P<ax>-?[0-9.]+) "
    r"ay=(?P<ay>-?[0-9.]+) av=(?P<av>[01]) x=(?P<x>-?[0-9.]+) "
    r"y=(?P<y>-?[0-9.]+) visible=(?P<visible>[01])$",
    re.MULTILINE,
)
_RDO_RE = re.compile(
    r"^rdo view=(?P<view>\d+) az=(?P<az>-?[0-9.]+) alt=(?P<alt>-?[0-9.]+) "
    r"text=(?P<text>.*)$",
    re.MULTILINE,
)
_GUARD_RE = re.compile(
    r"^guard small_untouched=(?P<untouched>[01]) exact=(?P<exact>.*)$",
    re.MULTILINE,
)


@pytest.fixture(scope="module")
def sweep(harness: Path) -> dict:
    """One sweep run over every workload view, parsed into per-view rows."""
    args: list[str] = ["sweep", str(len(FINAL_VIEWS))]
    for azimuth, altitude in FINAL_VIEWS:
        args.append(repr(azimuth))
        args.append(repr(altitude))
    out = _run(harness, *args)

    fin_rows = list(_FIN_RE.finditer(out))
    cmp_rows = list(_CMP_RE.finditer(out))
    rdo_rows = list(_RDO_RE.finditer(out))
    assert len(fin_rows) == len(FINAL_VIEWS), (
        f"{len(fin_rows)} of {len(FINAL_VIEWS)} fin rows parsed"
    )
    assert len(cmp_rows) == len(FINAL_VIEWS) * COMPASS_POINT_COUNT, (
        f"{len(cmp_rows)} of {len(FINAL_VIEWS) * COMPASS_POINT_COUNT} cmp rows "
        "parsed"
    )
    assert len(rdo_rows) == len(FINAL_VIEWS), (
        f"{len(rdo_rows)} of {len(FINAL_VIEWS)} rdo rows parsed"
    )

    fins = {}
    for row in fin_rows:
        view = int(row["view"])
        assert view not in fins, f"view {view} printed twice"
        fins[view] = row
    comps: dict[int, list] = {view: [] for view in range(len(FINAL_VIEWS))}
    for row in cmp_rows:
        view = int(row["view"])
        bucket = int(row["b"])
        assert 0 <= bucket < COMPASS_POINT_COUNT, f"cmp row carries bucket {bucket}"
        assert not any(entry["b"] == bucket for entry in comps[view]), (
            f"view {view} printed bucket {bucket} twice"
        )
        comps[view].append(row)
    for view, entries in comps.items():
        entries.sort(key=lambda row: int(row["b"]))
        assert [int(entry["b"]) for entry in entries] == list(range(COMPASS_POINT_COUNT)), (
            f"view {view} carries buckets {[int(e['b']) for e in entries]}"
        )
    rdos = {}
    for row in rdo_rows:
        view = int(row["view"])
        assert view not in rdos, f"view {view} printed twice"
        rdos[view] = row
    return {"fins": fins, "comps": comps, "rdos": rdos}


# ---------------------------------------------------------------------------
# The sweep: every row against the oracle, every invariant across the stages
# ---------------------------------------------------------------------------


def test_the_sweep_rows_match_the_double_oracle(harness: Path, sweep: dict) -> None:
    """Every horizon, compass and readout row of the 93-view sweep lands
    where the independent double oracle says: the clipped level line within
    1e-2 px, the placements at their anchor plus glyph offset within 1e-2 px
    with the same cull verdicts, the direction lines at exact string
    equality -- rows the float32 chain could decide either way are held to
    the finite/zeroed rules and counted, with minimum counts asserted so the
    sweep cannot pass by skipping."""
    counts = {"fin_strict": 0, "fin_skipped": 0, "cmp_strict": 0, "cmp_skipped": 0,
              "cmp_asymptote": 0, "fin_visible": 0, "fin_invisible": 0,
              "cmp_visible": 0}

    for view, (azimuth, altitude) in enumerate(FINAL_VIEWS):
        fin = sweep["fins"][view]
        assert float(fin["az"]) == pytest.approx(azimuth, abs=5e-7)
        assert float(fin["alt"]) == pytest.approx(altitude, abs=5e-7)
        got_visible = int(fin["visible"])
        got = (float(fin["x0"]), float(fin["y0"]), float(fin["x1"]),
               float(fin["y1"]), got_visible)
        want = _horizon_reference(altitude, azimuth)

        if got_visible == 1:
            counts["fin_visible"] += 1
        else:
            counts["fin_invisible"] += 1
            assert got == (0.0, 0.0, 0.0, 0.0, 0), (
                f"view {view} (az {azimuth} alt {altitude}): the not-visible "
                f"horizon carries {got}, the zeroed record is the contract"
            )

        if _is_ambiguous_horizon(want):
            counts["fin_skipped"] += 1
        else:
            counts["fin_strict"] += 1
            assert got_visible == want[4], (
                f"view {view} (az {azimuth} alt {altitude}): harness says "
                f"visible {got_visible}, the oracle says {want[4]}"
            )
            if want[4] == 1:
                # Tolerance: 1e-2 px on the printed %.6f values, the band the
                # module docstring states for the sweep's float32 rows.
                for got_value, want_value in zip(got[:4], want[:4], strict=True):
                    assert abs(got_value - want_value) <= TOL_POS_PX, (
                        f"view {view} (az {azimuth} alt {altitude}): endpoint "
                        f"{got_value}, the oracle says {want_value}, band "
                        f"{TOL_POS_PX}"
                    )

        for entry in sweep["comps"][view]:
            bucket = int(entry["b"])
            chars = int(entry["chars"])
            assert chars == len(COMPASS_NAMES[bucket]), (
                f"view {view} bucket {bucket}: {chars} characters, the bucket "
                f"name {COMPASS_NAMES[bucket]!r} carries {len(COMPASS_NAMES[bucket])}"
            )
            ref = _compass_reference(altitude, azimuth, bucket, chars)
            got_place_visible = int(entry["visible"])
            if got_place_visible == 1:
                counts["cmp_visible"] += 1
            else:
                assert float(entry["x"]) == 0.0 and float(entry["y"]) == 0.0, (
                    f"view {view} bucket {bucket}: the not-visible placement "
                    f"carries ({entry['x']}, {entry['y']}), the zeroed record "
                    "is the contract"
                )

            if ref["asymptote"]:
                counts["cmp_asymptote"] += 1
                assert got_place_visible == 0 and int(entry["av"]) == 0, (
                    f"view {view} bucket {bucket}: the asymptote direction is "
                    "not culled to the zeroed record"
                )
                assert float(entry["ax"]) == 0.0 and float(entry["ay"]) == 0.0, (
                    f"view {view} bucket {bucket}: the culled anchor carries "
                    "coordinates, the star path zeroes them"
                )
                continue
            if _is_ambiguous_compass(ref, chars):
                counts["cmp_skipped"] += 1
                continue

            counts["cmp_strict"] += 1
            assert int(entry["av"]) == ref["av"], (
                f"view {view} bucket {bucket} (az {azimuth} alt {altitude}): "
                f"anchor visible {entry['av']}, the oracle says {ref['av']}"
            )
            if ref["av"] == 1:
                # Tolerance: 1e-2 px on the printed %.6f anchor values.
                assert abs(float(entry["ax"]) - ref["ax"]) <= TOL_POS_PX, (
                    f"view {view} bucket {bucket}: anchor x {entry['ax']}, the "
                    f"oracle says {ref['ax']}, band {TOL_POS_PX}"
                )
                assert abs(float(entry["ay"]) - ref["ay"]) <= TOL_POS_PX, (
                    f"view {view} bucket {bucket}: anchor y {entry['ay']}, the "
                    f"oracle says {ref['ay']}, band {TOL_POS_PX}"
                )
            assert got_place_visible == ref["visible"], (
                f"view {view} bucket {bucket} (az {azimuth} alt {altitude}): "
                f"harness says visible {got_place_visible}, the oracle says "
                f"{ref['visible']}"
            )
            if ref["visible"] == 1:
                # Tolerance: 1e-2 px on the placement's own coordinates.
                assert abs(float(entry["x"]) - ref["x"]) <= TOL_POS_PX, (
                    f"view {view} bucket {bucket}: placement x {entry['x']}, "
                    f"the oracle says {ref['x']}, band {TOL_POS_PX}"
                )
                assert abs(float(entry["y"]) - ref["y"]) <= TOL_POS_PX, (
                    f"view {view} bucket {bucket}: placement y {entry['y']}, "
                    f"the oracle says {ref['y']}, band {TOL_POS_PX}"
                )

        rdo = sweep["rdos"][view]
        want_text = _readout_reference(azimuth, altitude)
        assert rdo["text"] == want_text, (
            f"view {view} (az {azimuth} alt {altitude}): harness prints "
            f"{rdo['text']!r}, the oracle says {want_text!r} -- exact string "
            "equality, the panel's two-line contract"
        )

    # The anti-vacuity counts: the sweep must actually decide most rows.
    assert counts["fin_strict"] >= 60, f"only {counts} fin rows strictly compared"
    assert counts["fin_visible"] >= 50, f"only {counts['fin_visible']} visible horizons"
    assert counts["fin_invisible"] >= 10, (
        f"only {counts['fin_invisible']} not-visible horizons"
    )
    assert counts["cmp_strict"] >= 400, (
        f"only {counts['cmp_strict']} compass rows strictly compared"
    )
    assert counts["cmp_asymptote"] >= 10, (
        f"only {counts['cmp_asymptote']} asymptote rows witnessed"
    )
    assert counts["cmp_visible"] >= 20, (
        f"only {counts['cmp_visible']} visible compass placements"
    )


def test_the_cross_stage_invariants_hold_for_every_view(sweep: dict) -> None:
    """The invariants no single stage owns: the horizon line is level and
    spans the frame whenever visible; a not-visible horizon leaves no compass
    label visible anywhere -- the rule the ROM's pass gate mirrors; every
    visible label sits one glyph height above the very line the fin rows
    print, at the line's own columns, its text rectangle inside the title-safe
    box and clear of the reserved readout rectangle."""
    safe_min_x = TITLE_SAFE_MARGIN_X
    safe_max_x = SCREEN_WIDTH - TITLE_SAFE_MARGIN_X
    safe_min_y = TITLE_SAFE_MARGIN_Y
    safe_max_y = SCREEN_HEIGHT - TITLE_SAFE_MARGIN_Y

    for view in range(len(FINAL_VIEWS)):
        fin = sweep["fins"][view]
        comps = sweep["comps"][view]

        if int(fin["visible"]) == 1:
            y0, y1 = float(fin["y0"]), float(fin["y1"])
            assert abs(y0 - y1) <= TOL_LEVEL_PX, (
                f"view {view}: the horizon line is not level, rows {y0} and {y1}"
            )
            xs = sorted((float(fin["x0"]), float(fin["x1"])))
            assert (abs(xs[0]) <= TOL_LEVEL_PX
                    and abs(xs[1] - SCREEN_WIDTH) <= TOL_LEVEL_PX), (
                f"view {view}: the visible line's endpoints {xs} do not span "
                "the frame's x edges"
            )
            assert 0.0 <= y0 <= SCREEN_HEIGHT, (
                f"view {view}: the visible line's row {y0} is off the frame"
            )
            horizon_y = (y0 + y1) / 2.0
        else:
            horizon_y = None

        for entry in comps:
            bucket = int(entry["b"])
            chars = int(entry["chars"])
            place_visible = int(entry["visible"])
            if horizon_y is None:
                assert place_visible == 0, (
                    f"view {view} bucket {bucket}: the horizon is not visible "
                    "but the label is -- the compass pass gates on the horizon"
                )
                continue
            if place_visible == 0:
                continue
            # Tolerance: 1e-2 px, the sweep band.
            assert abs(float(entry["y"]) + GLYPH_HEIGHT_PX - horizon_y) <= TOL_POS_PX, (
                f"view {view} bucket {bucket}: the label's baseline row "
                f"{entry['y']} plus one glyph height does not land on the "
                f"horizon row {horizon_y} -- the two stages compute one "
                "geometry"
            )
            assert abs(float(entry["y"])
                       - (float(entry["ay"]) - GLYPH_HEIGHT_PX)) <= TOL_POS_PX, (
                f"view {view} bucket {bucket}: the placement is not one glyph "
                "height above its own anchor"
            )
            assert abs(float(entry["x"]) - float(entry["ax"])) <= TOL_POS_PX, (
                f"view {view} bucket {bucket}: the placement's column is not "
                "its anchor's own"
            )
            x, y = float(entry["x"]), float(entry["y"])
            assert x >= min(float(fin["x0"]), float(fin["x1"])) - TOL_POS_PX, (
                f"view {view} bucket {bucket}: the label's column {x} is left "
                "of the horizon line's span"
            )
            assert x <= max(float(fin["x0"]), float(fin["x1"])) + TOL_POS_PX, (
                f"view {view} bucket {bucket}: the label's column {x} is right "
                "of the horizon line's span"
            )
            # The title-safe and reserved rules, recomputed from the printed
            # rectangle: the label the draw stage would print lies inside the
            # safe box and clear of the readout band.
            assert x >= safe_min_x and x + chars * GLYPH_ADVANCE_PX <= safe_max_x, (
                f"view {view} bucket {bucket}: the visible label's text column "
                f"span [{x}, {x + chars * GLYPH_ADVANCE_PX}] leaves the "
                f"title-safe columns [{safe_min_x}, {safe_max_x}]"
            )
            assert y - GLYPH_HEIGHT_PX >= safe_min_y and y <= safe_max_y, (
                f"view {view} bucket {bucket}: the visible label's text row "
                f"span [{y - GLYPH_HEIGHT_PX}, {y}] leaves the title-safe rows "
                f"[{safe_min_y}, {safe_max_y}]"
            )
            assert not (x < RESERVED_MAX_X and y < RESERVED_MAX_Y), (
                f"view {view} bucket {bucket}: the visible label lands inside "
                "the reserved readout rectangle"
            )


def test_the_ticket_example_and_the_witness_views_hold(sweep: dict) -> None:
    """The views the ticket and the PRD name, held to their exact verdicts:
    the example view az 180 alt 30 prints "S 180 / 30" with S the one visible
    label one glyph height above the horizon; the PRD's four views show
    exactly S, E, none and W; the near-zenith view is rejected by the guard
    band with every label culled; the two poles are degenerate; and the
    reserved-rectangle witness's NW label is culled by the reserved rule
    alone -- its anchor on screen, in front of the view and title-safe
    inside."""
    for (azimuth, altitude), want in EXPLICIT_VIEW_TABLE.items():
        view = FINAL_VIEWS.index((azimuth, altitude))
        fin = sweep["fins"][view]
        assert int(fin["visible"]) == want["fin_visible"], (
            f"view (az {azimuth} alt {altitude}): horizon visible "
            f"{fin['visible']}, the table says {want['fin_visible']}"
        )
        visible_buckets = tuple(
            int(entry["b"]) for entry in sweep["comps"][view]
            if int(entry["visible"]) == 1
        )
        assert visible_buckets == want["visible_buckets"], (
            f"view (az {azimuth} alt {altitude}): visible buckets "
            f"{visible_buckets}, the table says {want['visible_buckets']}"
        )
        assert sweep["rdos"][view]["text"] == want["readout"], (
            f"view (az {azimuth} alt {altitude}): readout "
            f"{sweep['rdos'][view]['text']!r}, the table says "
            f"{want['readout']!r}"
        )

    # The example view's S label sits at the view's own column, one glyph
    # height above the horizon line the same view prints.
    view = FINAL_VIEWS.index((180.0, 30.0))
    fin = sweep["fins"][view]
    s_row = next(entry for entry in sweep["comps"][view] if int(entry["b"]) == 4)
    want_line = _horizon_reference(30.0, 180.0)
    assert int(fin["visible"]) == 1 and want_line[4] == 1
    # Tolerance: 1e-2 px on the printed values.
    assert abs(float(s_row["x"]) - SCREEN_HALF_WIDTH) <= TOL_POS_PX, (
        f"the S label's column {s_row['x']} is not the view's own centre"
    )
    assert abs(float(s_row["y"]) - (want_line[1] - GLYPH_HEIGHT_PX)) <= TOL_POS_PX, (
        f"the S label's baseline {s_row['y']} is not one glyph height above "
        f"the oracle's horizon row {want_line[1]}"
    )
    assert abs(float(fin["y0"]) - want_line[1]) <= TOL_POS_PX, (
        f"the example view's horizon row {fin['y0']} is not the oracle's "
        f"{want_line[1]}"
    )

    # The reserved-rectangle witness: view az 345 alt -21 puts the NW point's
    # horizon inside the reserved rectangle, on screen, in front of the view
    # and title-safe inside -- so the reserved rule is the only one left that
    # can cull it, and a build that dropped the rule shows the label here.
    view = FINAL_VIEWS.index((345.0, -21.0))
    nw = next(entry for entry in sweep["comps"][view] if int(entry["b"]) == 7)
    assert int(nw["av"]) == 1, (
        f"the witness anchor is not on screen and in front (av={nw['av']}), "
        "so the reserved rule is not the deciding one"
    )
    ax, ay = float(nw["ax"]), float(nw["ay"])
    assert 0.0 <= ax <= SCREEN_MAX_X and 0.0 <= ay <= SCREEN_MAX_Y
    assert ax >= TITLE_SAFE_MARGIN_X and ax < RESERVED_MAX_X, (
        f"the witness anchor's column {ax} is not inside the reserved band"
    )
    assert ay - GLYPH_HEIGHT_PX >= TITLE_SAFE_MARGIN_Y and ay - GLYPH_HEIGHT_PX < RESERVED_MAX_Y, (
        f"the witness anchor's offset row {ay - GLYPH_HEIGHT_PX} is not inside "
        "the reserved band and title-safe"
    )
    assert int(nw["visible"]) == 0 and float(nw["x"]) == 0.0 and float(nw["y"]) == 0.0, (
        "the witness label is not culled to the zeroed record"
    )


def test_the_readout_buffer_guard_holds(harness: Path) -> None:
    """The formatter's error state: a buffer one byte short of
    STARFIELD_READOUT_MAX_BYTES is left untouched -- not one byte written --
    and a buffer of exactly the maximum receives the full line, on the
    longest line the formatter can build and on a short one."""
    for azimuth, altitude in ((135.0, -95.0), (0.0, 0.0)):
        out = _run(harness, "guard", repr(azimuth), repr(altitude))
        match = _GUARD_RE.search(out)
        assert match is not None, f"the guard run printed no row:\n{out}"
        assert match["untouched"] == "1", (
            f"the too-small buffer was written for (az {azimuth} alt "
            f"{altitude}): the guard must leave it untouched"
        )
        want = _readout_reference(azimuth, altitude)
        assert match["exact"] == want, (
            f"(az {azimuth} alt {altitude}): the exact-size buffer carries "
            f"{match['exact']!r}, the oracle says {want!r}"
        )
        assert len(match["exact"]) + 1 <= READOUT_MAX_BYTES, (
            f"the line {match['exact']!r} plus its terminator does not fit the "
            f"{READOUT_MAX_BYTES}-byte maximum"
        )
