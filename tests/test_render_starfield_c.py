"""Checks for the gnomonic projection and the magnitude map in src/render/starfield.c.

The projection is the render layer's screen maths: a packed star's alt/az place, the
fixed 90 x 67.5 degree view, the 320x240 screen, and the look direction the analog
stick pans (PRD "Gnomonic projection" and "Analog-stick panning").  The magnitude map
is its sizing: the packed vmag range onto 1..3 px (PRD "Magnitude mapping").  Neither
has a committed vector column yet -- tests/vectors/ describes the sky, not the screen --
so this gate is its own oracle: it re-derives every printed screen position from a
double-precision tangent-plane formula written a different way from the C one
(spherical separation plus the two standard horizontal-coordinate components,
rather than the C file's north/east/up basis dot products), and re-derives every
printed size from a double-precision linear interpolation, and compares in float32
terms.

What is asserted:

* src/render/starfield.c compiles warning-free with the library's own flags
  (`-std=c99 -Wall -Wextra -Werror -O2 -I .`), reaching only <stddef.h>, <math.h>,
  <assert.h>, src/sky/sky.h and src/render/starfield.h -- no libdragon or ROM
  header, no allocation, no logging, and no `double` anywhere in the file;
* the trig goes through the src/sky/coords.c wrappers (sky_sinf, sky_cosf,
  sky_sqrtf, sky_deg_to_rad, sky_rad_to_deg), with tanf and atan2f as the only
  bare <math.h> calls, and azimuth wrapping goes through skytime_normalize_deg;
* a star at exactly the look direction lands at (160, 120);
* every printed case's x, y and visible match the independent oracle inside the
  tolerances named below;
* a star at or beyond 90 degrees of separation is invisible and comes back with
  finite, small coordinates -- the tangent is never taken past the asymptote;
 * a star that projects past column 319 or past a row bound (row 0 above or row
   239 below) is invisible, and one that lands inside them is visible;
 * the rows run downward: along the vertical run through the look azimuth, a
   higher altitude gives a smaller row, so row 0 is the high-altitude edge of
   the field rather than the low one;
* starfield_apply_view wraps azimuth into [0, 360) and clamps altitude into
  [0, 90] for every delta run, including whole turns and both bounds;
* starfield_magnitude_scale returns 3.0 px at vmag 0.0 and 1.0 px at vmag 6.5,
  clamps every magnitude outside that packed range onto the end it is past, is
  strictly decreasing across the packed range, and never leaves [1, 3] px;
* the magnitude map's breakpoints and size bounds are the named STARFIELD_*
  constants of the PRD, written as float32 literals, and the map never reads the
  packed B-V colour field.

Run with `python3 -m pytest -q tests/test_render_starfield_c.py` or as part of
`make test`.  Only the host compiler is used.
"""

import itertools
import math
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

STARFIELD_C = ROOT / "src" / "render" / "starfield.c"
TEST_MAIN_C = ROOT / "tests" / "c" / "starfield_main.c"

HOST_CFLAGS = ("-std=c99", "-Wall", "-Wextra", "-Werror", "-O2")

# The fixed view and screen the PRD names, restated here so the gate checks the C
# file uses them rather than trusting it to.
FOV_X_DEGREES = 90.0
FOV_Y_DEGREES = 67.5
SCREEN_WIDTH = 320.0
SCREEN_HEIGHT = 240.0
SCREEN_MAX_X = 319.0
SCREEN_MAX_Y = 239.0

# The centre criterion, in pixels.  The float32 basis dot products of a star that
# sits exactly on the look direction leave ~1e-7 of a unit vector, which is ~1.6e-5
# px at the 160 px half-extent; a centre that is wrong (a swapped axis, an off-by-one
# extent) is off by tens of px, so 1e-3 px separates the two by four orders.
TOL_CENTRE_PX = 1e-3

# The oracle-to-float32 band for a position inside the screen: the biggest error
# measured here is 4e-4 px, from the float32 tangent ratio of the 75-degree case.
TOL_ON_SCREEN_PX = 1e-3

# A position off the screen is a tangent ratio near the 90-degree asymptote, where
# the float32 forward component (~1e-2 of a unit vector at 89.5 degrees) carries a
# relative error of ~1e-5, so the band is relative here: 0.1 % of the value.
TOL_OFF_SCREEN_REL = 1e-3

# A visible/invisible comparison is only meaningful when the oracle's position is
# clear of the bound by more than a pixel; every case the harness runs is, and this
# is asserted rather than assumed.
TOL_VISIBLE_BOUND_MARGIN_PX = 1.0

# The tolerance on a wrapped or clamped look angle, in degrees: float32 adds 180 + 200
# exactly, and the wrap and the clamp are comparisons, so the band only has to cover
# the float32 spacing of an angle near 360 (3e-5 deg).
TOL_VIEW_DEGREES = 1e-3

# The magnitude map and its packed range, restated here so the gate checks the C file
# uses these breakpoints rather than trusting it to (PRD "Magnitude mapping": the
# packer keeps vmag < 6.5, and the map sizes 1..3 px).
MAG_BRIGHT_LIMIT = 6.5
MAG_DIM_LIMIT = 0.0
SIZE_MIN_PX = 1.0
SIZE_MAX_PX = 3.0

# The band on a printed size, in pixels: the printed value carries 1e-6 of print
# rounding and the float32 map carries the ulp of a size near 3 px (2.4e-7), so 1e-5
# covers both and is still three orders below the 0.015 px a 0.05 magnitude step is
# worth -- a map with the wrong slope or the wrong endpoints cannot hide in it.
TOL_MAGNITUDE_PX = 1e-5

ALLOWED_INCLUDES = ("stddef.h", "math.h", "assert.h", "src/sky/sky.h", "src/render/starfield.h")

PROJ_RE = re.compile(
    r"^proj index=(\d+) kind=([a-z-]+) view_az=(-?[0-9.]+) view_alt=(-?[0-9.]+)"
    r" star_az=(-?[0-9.]+) star_alt=(-?[0-9.]+) x=(-?[0-9.]+) y=(-?[0-9.]+)"
    r" visible=(\d+)$",
    re.MULTILINE,
)
VIEW_RE = re.compile(
    r"^view index=(\d+) az=(-?[0-9.]+) alt=(-?[0-9.]+) daz=(-?[0-9.]+) dalt=(-?[0-9.]+)"
    r" got_az=(-?[0-9.]+) got_alt=(-?[0-9.]+)$",
    re.MULTILINE,
)
MAG_RE = re.compile(
    r"^mag index=(\d+) kind=([a-z-]+) vmag=(-?[0-9.]+) size=(-?[0-9.]+)$",
    re.MULTILINE,
)
COUNTER_RE = re.compile(
    r"^(projection|view|magnitude) mismatches (\d+) of (\d+)$", re.MULTILINE
)
TOTAL_RE = re.compile(r"^starfield mismatches (\d+)$", re.MULTILINE)

# A libc trig call that is not one of the sky.h wrappers: the wrappers are named
# sky_sinf & co., so a bare call is one not preceded by a letter or an underscore.
BARE_TRIG_CALL = re.compile(r"(?<![A-Za-z0-9_])(sinf|cosf|sqrtf|asinf|acosf|atanf)\s*\(")
DOUBLE_TOKEN = re.compile(r"(?<![A-Za-z0-9_.])double\b")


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


def _source_code() -> str:
    return _strip_comments(STARFIELD_C.read_text(encoding="utf-8"))


def _function_body(code: str, name: str) -> str:
    """The body of one function in `code`, braces matched, so a check can be scoped
    to that function rather than to the whole file."""
    header = re.search(rf"\b{re.escape(name)}\s*\([^()]*\)\s*\{{", code)
    assert header is not None, f"src/render/starfield.c does not define {name}"
    depth = 0
    for offset in range(header.end() - 1, len(code)):
        if code[offset] == "{":
            depth += 1
        elif code[offset] == "}":
            depth -= 1
            if depth == 0:
                return code[header.end() - 1 : offset + 1]
    raise AssertionError(f"the body of {name} in src/render/starfield.c is unbalanced")


@pytest.fixture(scope="session")
def starfield_run(tmp_path_factory: pytest.TempPathFactory) -> str:
    """Build and run tests/c/starfield_main.c once per session; return its stdout.

    starfield.c needs the src/sky/ files its maths reaches rather than the whole
    library: coords.c for the sky_sinf/sky_cosf/sky_sqrtf/sky_deg_to_rad wrappers,
    time.c for the skytime_normalize_deg the look delta wraps through, and observer.c
    because coords.c calls sky_observer_horizon_basis and the link must resolve.
    """
    build = tmp_path_factory.mktemp("render_starfield")
    objects = [
        build / f"{name}.o" for name in ("starfield", "coords", "time", "observer", "main")
    ]
    for source, object_file in zip(
        (STARFIELD_C, ROOT / "src" / "sky" / "coords.c", ROOT / "src" / "sky" / "time.c",
         ROOT / "src" / "sky" / "observer.c", TEST_MAIN_C),
        objects,
        strict=True,
    ):
        _compile(build, source, object_file)

    executable = build / "starfield_main"
    link = subprocess.run(
        [_compiler(), *HOST_CFLAGS, "-o", str(executable), *[str(o) for o in objects], "-lm"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert link.returncode == 0, f"linking the starfield test failed:\n{link.stdout}{link.stderr}"
    run = subprocess.run([str(executable)], capture_output=True, text=True, check=False, cwd=ROOT)
    assert run.returncode == 0, (
        f"the starfield projection checks failed:\n{run.stdout}\n{run.stderr}"
    )
    return run.stdout


def _projections(run: str) -> list[dict[str, object]]:
    rows = [
        {
            "index": int(index),
            "kind": kind,
            "view_azimuth": float(view_az),
            "view_altitude": float(view_alt),
            "star_azimuth": float(star_az),
            "star_altitude": float(star_alt),
            "x": float(x),
            "y": float(y),
            "visible": int(visible),
        }
        for index, kind, view_az, view_alt, star_az, star_alt, x, y, visible in PROJ_RE.findall(run)
    ]
    assert rows, f"the starfield harness printed no projection case:\n{run}"
    return rows


def _views(run: str) -> list[dict[str, object]]:
    rows = [
        {
            "index": int(index),
            "azimuth": float(azimuth),
            "altitude": float(altitude),
            "delta_azimuth": float(delta_azimuth),
            "delta_altitude": float(delta_altitude),
            "got_azimuth": float(got_azimuth),
            "got_altitude": float(got_altitude),
        }
        for index, azimuth, altitude, delta_azimuth, delta_altitude, got_azimuth, got_altitude in (
            VIEW_RE.findall(run)
        )
    ]
    assert rows, f"the starfield harness printed no view case:\n{run}"
    return rows


def _magnitudes(run: str) -> list[dict[str, object]]:
    rows = [
        {
            "index": int(index),
            "kind": kind,
            "vmag": float(vmag),
            "size": float(size),
        }
        for index, kind, vmag, size in MAG_RE.findall(run)
    ]
    assert rows, f"the starfield harness printed no magnitude case:\n{run}"
    return rows


def _sweep(rows: list[dict[str, object]]) -> list[dict[str, object]]:
    """The magnitude rows the harness walked in ascending vmag order."""
    sweep = [row for row in rows if row["kind"] == "sweep"]
    assert len(sweep) >= 20, f"the harness sweeps only {len(sweep)} packed magnitudes"
    assert all(
        earlier["vmag"] <= later["vmag"] for earlier, later in itertools.pairwise(sweep)
    ), "the magnitude sweep is not in ascending vmag order"
    return sweep


def _counter(run: str, name: str) -> tuple[int, int]:
    for label, misses, walked in COUNTER_RE.findall(run):
        if label == name:
            return int(misses), int(walked)
    raise AssertionError(f"the starfield harness printed no {name} counter:\n{run}")


def _total_mismatches(run: str) -> int:
    total = TOTAL_RE.search(run)
    assert total is not None, f"the starfield harness printed no total:\n{run}"
    return int(total.group(1))


def _oracle_projection(
    view_azimuth: float,
    view_altitude: float,
    star_azimuth: float,
    star_altitude: float,
) -> tuple[float, float, int, float]:
    """The screen position of a star, computed in double and written differently.

    No basis vectors and no dot products: the standard horizontal-coordinate
    relations give the forward, right and up components of the star relative to the
    look direction directly, and the separation comes from the spherical cosine
    rule hidden inside atan2 of the transverse magnitude.  This is the oracle the
    float32 C file is compared against, so it is deliberately not the same algebra.
    """
    view_alt = math.radians(view_altitude)
    star_alt = math.radians(star_altitude)
    delta = math.radians(star_azimuth - view_azimuth)

    forward = (
        math.sin(view_alt) * math.sin(star_alt)
        + math.cos(view_alt) * math.cos(star_alt) * math.cos(delta)
    )
    right = math.cos(star_alt) * math.sin(delta)
    up = (
        math.sin(star_alt) * math.cos(view_alt)
        - math.cos(star_alt) * math.sin(view_alt) * math.cos(delta)
    )
    separation = math.degrees(math.atan2(math.hypot(right, up), forward))

    if separation >= 90.0:
        return 0.0, 0.0, 0, separation

    half_width = SCREEN_WIDTH / 2.0
    half_height = SCREEN_HEIGHT / 2.0
    x = half_width + (right / forward) * half_width / math.tan(math.radians(FOV_X_DEGREES / 2.0))
    # Screen rows grow downward from row 0 at the top of the screen, so the up
    # component is subtracted from the centre row: the high altitudes are the
    # small rows.  A `+` here is the vertically mirrored sky.
    y = half_height - (up / forward) * half_height / math.tan(math.radians(FOV_Y_DEGREES / 2.0))
    visible = 1 if 0.0 <= x <= SCREEN_MAX_X and 0.0 <= y <= SCREEN_MAX_Y else 0
    return x, y, visible, separation


def _oracle_view(azimuth: float, altitude: float, daz: float, dalt: float) -> tuple[float, float]:
    """What starfield_apply_view must return: a wrapped azimuth, a clamped altitude."""
    wrapped = math.fmod(azimuth + daz, 360.0)
    if wrapped < 0.0:
        wrapped += 360.0
    clamped = min(max(altitude + dalt, 0.0), 90.0)
    return wrapped, clamped


def _oracle_magnitude_size(vmag: float) -> float:
    """What starfield_magnitude_scale must return, in double and written differently.

    A straight two-point interpolation between (MAG_DIM_LIMIT, SIZE_MAX_PX) and
    (MAG_BRIGHT_LIMIT, SIZE_MIN_PX) rather than the C file's clamped fraction times
    the size span.
    """
    clamped = min(max(vmag, MAG_DIM_LIMIT), MAG_BRIGHT_LIMIT)
    span = MAG_BRIGHT_LIMIT - MAG_DIM_LIMIT
    return SIZE_MAX_PX + (clamped - MAG_DIM_LIMIT) * (SIZE_MIN_PX - SIZE_MAX_PX) / span


def _inside_bounds(x: float, y: float) -> bool:
    return 0.0 <= x <= SCREEN_MAX_X and 0.0 <= y <= SCREEN_MAX_Y


def _bound_margin(x: float, y: float) -> float:
    """How far a position is from the nearest screen bound, in pixels.

    Positive inside the screen, negative outside, so one comparison states both.
    """
    return max(min(x, SCREEN_MAX_X - x), min(y, SCREEN_MAX_Y - y))


def test_starfield_c_compiles_warning_free_with_the_library_flags(tmp_path: Path) -> None:
    """Acceptance criterion: -std=c99 -Wall -Wextra -Werror -O2 -I . is clean."""
    _compile(tmp_path, STARFIELD_C, tmp_path / "starfield.o")


def test_starfield_c_reaches_only_its_own_headers() -> None:
    includes = re.findall(
        r'^\s*#\s*include\s*[<"]([^">]+)[>"]',
        STARFIELD_C.read_text(encoding="utf-8"),
        re.MULTILINE,
    )
    assert sorted(includes) == sorted(ALLOWED_INCLUDES), (
        "src/render/starfield.c must reach exactly <stddef.h>, <math.h>, <assert.h>, "
        f'"src/sky/sky.h" and "src/render/starfield.h", got {sorted(includes)}'
    )

    code = _source_code()
    for forbidden in ("libdragon", "n64", "vi_", "printf", "stdio", "stdlib", "malloc"):
        assert forbidden not in code, f"src/render/starfield.c reaches {forbidden}"
    assert DOUBLE_TOKEN.search(code) is None, (
        "src/render/starfield.c is single precision (docs/ACCURACY.md), so no double"
    )


def test_the_projection_and_view_functions_are_defined() -> None:
    code = _source_code()
    for signature in ("starfield_project(", "starfield_apply_view("):
        assert re.search(rf"\bvoid\s+{re.escape(signature)}", code), (
            f"src/render/starfield.c does not define {signature[:-1]}"
        )


def test_the_view_and_screen_constants_are_the_ones_the_prd_names() -> None:
    """90 x 67.5 degrees on 320x240, stated as float32 literals."""
    code = _source_code()
    for value in ("90.0", "67.5", "320.0", "240.0", "319.0", "239.0"):
        assert value in code, f"src/render/starfield.c never states the {value} constant"
        unsuffixed = re.search(rf"(?<![0-9]){re.escape(value)}(?!f)", code)
        assert unsuffixed is None, (
            f"{value} appears without an f suffix, which is a double literal"
        )


def test_the_maths_goes_through_the_sky_wrappers() -> None:
    code = _source_code()
    for wrapper in ("sky_sinf", "sky_cosf", "sky_sqrtf", "sky_deg_to_rad", "sky_rad_to_deg"):
        assert re.search(rf"\b{wrapper}\s*\(", code), (
            f"src/render/starfield.c never calls the src/sky/coords.c wrapper {wrapper}()"
        )
    bare = BARE_TRIG_CALL.search(code)
    assert bare is None, (
        "src/render/starfield.c calls bare libc single-precision trig "
        f"({bare.group(0) if bare else ''}); the trig goes through the sky.h wrappers"
    )
    for call in ("tanf(", "atan2f("):
        assert call in code, f"src/render/starfield.c never uses <math.h>'s {call[:-1]}"
    for double_call in ("sin(", "cos(", "tan(", "sqrt(", "asin(", "acos(", "atan(", "atan2("):
        assert re.search(rf"(?<![A-Za-z0-9_]){re.escape(double_call)}", code) is None, (
            f"src/render/starfield.c calls the double-precision {double_call[:-1]}"
        )
    assert "skytime_normalize_deg(" in code, (
        "src/render/starfield.c must wrap the look azimuth through "
        "skytime_normalize_deg rather than writing its own modulo"
    )


def test_the_harness_walks_every_case_it_declares(starfield_run: str) -> None:
    rows = _projections(starfield_run)
    assert [row["index"] for row in rows] == list(range(len(rows))), (
        "the projection cases are not printed in one unbroken run"
    )
    projection_misses, projection_walked = _counter(starfield_run, "projection")
    assert projection_walked == len(rows), (
        f"the harness walked {projection_walked} projection cases but printed {len(rows)}"
    )
    view_misses, view_walked = _counter(starfield_run, "view")
    assert view_walked == len(_views(starfield_run)), "the view cases printed and walked differ"
    magnitude_misses, magnitude_walked = _counter(starfield_run, "magnitude")
    assert magnitude_walked == len(_magnitudes(starfield_run)), (
        "the magnitude cases printed and walked differ"
    )
    assert projection_misses == 0 and view_misses == 0 and magnitude_misses == 0, (
        f"the C harness failed its own checks:\n{starfield_run}"
    )
    assert _total_mismatches(starfield_run) == 0, f"the C harness failed:\n{starfield_run}"


def test_a_star_at_the_look_direction_lands_at_the_screen_centre(starfield_run: str) -> None:
    centre = [row for row in _projections(starfield_run) if row["kind"] == "centre"]
    assert len(centre) == 1, "the harness must run exactly one look-direction case"
    row = centre[0]
    assert row["view_azimuth"] == 180.0 and row["view_altitude"] == 30.0
    assert row["star_azimuth"] == 180.0 and row["star_altitude"] == 30.0
    assert row["visible"] == 1, f"the look-direction star is not visible: {row}"
    assert abs(row["x"] - SCREEN_WIDTH / 2.0) <= TOL_CENTRE_PX, (
        f"the look-direction star is at x={row['x']}, want {SCREEN_WIDTH / 2} "
        f"+/- {TOL_CENTRE_PX}"
    )
    assert abs(row["y"] - SCREEN_HEIGHT / 2.0) <= TOL_CENTRE_PX, (
        f"the look-direction star is at y={row['y']}, want {SCREEN_HEIGHT / 2} "
        f"+/- {TOL_CENTRE_PX}"
    )


def test_every_projection_case_matches_the_double_oracle(starfield_run: str) -> None:
    for row in _projections(starfield_run):
        want_x, want_y, want_visible, separation = _oracle_projection(
            row["view_azimuth"], row["view_altitude"],
            row["star_azimuth"], row["star_altitude"],
        )
        if row["kind"] in ("culled", "edge"):
            continue
        assert row["visible"] == want_visible, (
            f"case {row['index']} at {separation:.3f} deg separation: visible is "
            f"{row['visible']}, the oracle says {want_visible}"
        )
        scale = (
            TOL_ON_SCREEN_PX
            if abs(want_x) <= SCREEN_WIDTH and abs(want_y) <= SCREEN_HEIGHT
            else max(abs(want_x), abs(want_y)) * TOL_OFF_SCREEN_REL
        )
        assert abs(row["x"] - want_x) <= scale, (
            f"case {row['index']} ({row['kind']}) at {separation:.3f} deg: x is "
            f"{row['x']}, the oracle says {want_x}, tolerance {scale}"
        )
        assert abs(row["y"] - want_y) <= scale, (
            f"case {row['index']} ({row['kind']}) at {separation:.3f} deg: y is "
            f"{row['y']}, the oracle says {want_y}, tolerance {scale}"
        )
        assert abs(_bound_margin(want_x, want_y)) >= TOL_VISIBLE_BOUND_MARGIN_PX, (
            f"case {row['index']} sits {want_x}, {want_y} within a pixel of a screen "
            "bound, where a float32 rounding decides visibility"
        )


def test_the_cull_past_ninety_degrees_leaves_no_huge_coordinate(starfield_run: str) -> None:
    culled = [row for row in _projections(starfield_run) if row["kind"] == "culled"]
    assert culled, "the harness runs no case past the 90 degree asymptote"
    for row in culled:
        *_, separation = _oracle_projection(
            row["view_azimuth"], row["view_altitude"],
            row["star_azimuth"], row["star_altitude"],
        )
        assert separation > 90.0 + TOL_VIEW_DEGREES, (
            f"case {row['index']} is only {separation} deg apart, not culled distance"
        )
        assert row["visible"] == 0, f"case {row['index']} at {separation} deg is visible"
        assert abs(row["x"]) <= SCREEN_WIDTH and abs(row["y"]) <= SCREEN_HEIGHT, (
            f"case {row['index']} at {separation} deg kept a tangent-plane coordinate: "
            f"{row['x']}, {row['y']}"
        )
        assert math.isfinite(row["x"]) and math.isfinite(row["y"]), (
            f"case {row['index']} returned a non-finite coordinate: {row['x']}, {row['y']}"
        )


def test_the_exactly_ninety_degree_cases_are_invisible_and_finite(starfield_run: str) -> None:
    edges = [row for row in _projections(starfield_run) if row["kind"] == "edge"]
    assert edges, "the harness runs no case exactly at the 90 degree asymptote"
    for row in edges:
        *_, separation = _oracle_projection(
            row["view_azimuth"], row["view_altitude"],
            row["star_azimuth"], row["star_altitude"],
        )
        assert abs(separation - 90.0) <= 1e-6, f"case {row['index']} is {separation} deg apart"
        assert row["visible"] == 0, f"case {row['index']} at exactly 90 deg is visible"
        assert math.isfinite(row["x"]) and math.isfinite(row["y"]), (
            f"case {row['index']} at exactly 90 deg returned {row['x']}, {row['y']}"
        )


def test_a_star_past_the_screen_bounds_is_not_visible(starfield_run: str) -> None:
    off_screen = [row for row in _projections(starfield_run) if row["kind"] == "off-screen"]
    assert len(off_screen) >= 4, (
        f"the harness runs only {len(off_screen)} off-screen cases; the bounds need "
        "both columns and both rows, and the near-asymptote case"
    )
    for row in off_screen:
        want_x, want_y, want_visible, separation = _oracle_projection(
            row["view_azimuth"], row["view_altitude"],
            row["star_azimuth"], row["star_altitude"],
        )
        assert separation < 90.0, f"case {row['index']} is at {separation} deg, not projected"
        assert want_visible == 0, f"the oracle puts case {row['index']} inside the screen"
        assert not _inside_bounds(want_x, want_y), (
            f"the oracle projects case {row['index']} to {want_x}, {want_y}, inside "
            "the 320x240 screen"
        )
        assert row["visible"] == 0, f"case {row['index']} at {want_x}, {want_y} is visible"
        assert not _inside_bounds(row["x"], row["y"]), (
            f"case {row['index']} is invisible but reports the in-screen position "
            f"{row['x']}, {row['y']}"
        )


def test_the_visible_cases_are_inside_the_screen(starfield_run: str) -> None:
    drawn = [row for row in _projections(starfield_run) if row["kind"] in ("centre", "on-screen")]
    assert len(drawn) >= 8, f"the harness runs only {len(drawn)} on-screen cases"
    for row in drawn:
        assert row["visible"] == 1, f"case {row['index']} at {row['x']}, {row['y']} is invisible"
        assert _inside_bounds(row["x"], row["y"]), (
            f"case {row['index']} is visible at {row['x']}, {row['y']}, outside the "
            "320x240 screen"
        )
        assert _bound_margin(row["x"], row["y"]) >= TOL_VISIBLE_BOUND_MARGIN_PX, (
            f"case {row['index']} sits at {row['x']}, {row['y']} within a pixel of a bound"
        )


def test_a_higher_altitude_is_drawn_at_a_smaller_row(starfield_run: str) -> None:
    """Rows grow downward, so the high altitudes are the small rows.

    The vertical run through the look azimuth (altitudes 0, 5, 30 and 60 at
    azimuth 180, looking at azimuth 180 altitude 30) must come out as strictly
    decreasing screen rows, with the look-direction star between the two ends.
    A vertically mirrored sky matches every x, y and visible of the oracle once
    the oracle is mirrored too, so this is the assertion that pins which end of
    the field of view row 0 is.
    """
    vertical = [
        row
        for row in _projections(starfield_run)
        if row["view_azimuth"] == 180.0
        and row["view_altitude"] == 30.0
        and row["star_azimuth"] == 180.0
        and row["kind"] in ("centre", "on-screen")
    ]
    assert len(vertical) >= 4, f"the harness runs only {len(vertical)} vertical on-screen cases"

    ordered = sorted(vertical, key=lambda row: row["star_altitude"])
    altitudes = [row["star_altitude"] for row in ordered]
    rows_y = [row["y"] for row in ordered]
    assert all(altitudes[i] < altitudes[i + 1] for i in range(len(altitudes) - 1)), altitudes
    assert all(rows_y[i] > rows_y[i + 1] for i in range(len(rows_y) - 1)), (
        f"altitudes {altitudes} gave rows {rows_y}: a higher altitude must give a "
        "smaller row, because row 0 is the top of the screen"
    )
    assert min(altitudes) < 30.0 < max(altitudes), altitudes
    centre_rows = [row["y"] for row in ordered if row["kind"] == "centre"]
    assert len(centre_rows) == 1, ordered
    assert rows_y[0] > centre_rows[0] > rows_y[-1], (rows_y[0], centre_rows[0], rows_y[-1])


def test_the_look_delta_wraps_azimuth_and_clamps_altitude(starfield_run: str) -> None:
    rows = _views(starfield_run)
    assert len(rows) >= 8, f"the harness runs only {len(rows)} view cases"
    for row in rows:
        want_azimuth, want_altitude = _oracle_view(
            row["azimuth"], row["altitude"], row["delta_azimuth"], row["delta_altitude"]
        )
        assert abs(row["got_azimuth"] - want_azimuth) <= TOL_VIEW_DEGREES, (
            f"view case {row['index']}: {row['azimuth']} + {row['delta_azimuth']} deg gives "
            f"azimuth {row['got_azimuth']}, want {want_azimuth}"
        )
        assert abs(row["got_altitude"] - want_altitude) <= TOL_VIEW_DEGREES, (
            f"view case {row['index']}: {row['altitude']} + {row['delta_altitude']} deg gives "
            f"altitude {row['got_altitude']}, want {want_altitude}"
        )
        assert 0.0 <= row["got_azimuth"] < 360.0, (
            f"view case {row['index']} left azimuth {row['got_azimuth']} outside [0, 360)"
        )
        assert 0.0 <= row["got_altitude"] <= 90.0, (
            f"view case {row['index']} left altitude {row['got_altitude']} outside [0, 90]"
        )


def test_the_magnitude_map_is_defined_with_the_named_float32_breakpoints() -> None:
    code = _source_code()
    assert re.search(r"\bfloat\s+starfield_magnitude_scale\s*\(\s*float\s+vmag\s*\)", code), (
        "src/render/starfield.c does not define float starfield_magnitude_scale(float vmag)"
    )
    for name, value in (
        ("STARFIELD_MAG_BRIGHT", "6.5"),
        ("STARFIELD_MAG_DIM", "0.0"),
        ("STARFIELD_SIZE_MIN", "1.0"),
        ("STARFIELD_SIZE_MAX", "3.0"),
    ):
        assert re.search(rf"#define\s+{name}\s+{re.escape(value)}f\s*$", code, re.MULTILINE), (
            f"src/render/starfield.c does not state {name} as the float32 literal {value}f"
        )


def test_the_magnitude_map_never_reads_the_bv_colour_field() -> None:
    body = _function_body(_source_code(), "starfield_magnitude_scale")
    for token in ("bv", "bminusv", "colour", "color", "star_entry"):
        assert re.search(rf"(?<![A-Za-z0-9_]){token}\b", body) is None, (
            f"starfield_magnitude_scale reaches {token}: part 1 sizes dots and does not tint them"
        )


def test_the_packed_range_endpoints_give_the_two_size_bounds(starfield_run: str) -> None:
    rows = [row for row in _magnitudes(starfield_run) if row["kind"] != "sweep"]
    at_size_max_end = [row for row in rows if row["vmag"] == MAG_DIM_LIMIT]
    at_size_min_end = [row for row in rows if row["vmag"] == MAG_BRIGHT_LIMIT]
    assert at_size_max_end and at_size_min_end, (
        f"the harness runs no case at a packed breakpoint:\n{at_size_max_end} {at_size_min_end}"
    )
    for row in at_size_max_end:
        assert row["size"] == SIZE_MAX_PX, (
            f"vmag {row['vmag']} gives size {row['size']}, want the {SIZE_MAX_PX} px bound "
            "exactly (the acceptance criterion starfield_magnitude_scale(0.0) == 3.0f)"
        )
    for row in at_size_min_end:
        assert row["size"] == SIZE_MIN_PX, (
            f"vmag {row['vmag']} gives size {row['size']}, want the {SIZE_MIN_PX} px bound "
            "exactly (the acceptance criterion starfield_magnitude_scale(6.5) == 1.0f)"
        )


def test_magnitudes_outside_the_packed_range_clamp_onto_the_endpoints(starfield_run: str) -> None:
    clamped = [
        row
        for row in _magnitudes(starfield_run)
        if row["vmag"] < MAG_DIM_LIMIT or row["vmag"] > MAG_BRIGHT_LIMIT
    ]
    assert len(clamped) >= 4, (
        f"the harness probes only {len(clamped)} magnitudes outside [0, 6.5]; it needs both "
        "ends, a near miss at each and a far one at each"
    )
    for row in clamped:
        want = SIZE_MAX_PX if row["vmag"] < MAG_DIM_LIMIT else SIZE_MIN_PX
        assert abs(row["size"] - want) <= TOL_MAGNITUDE_PX, (
            f"vmag {row['vmag']} is outside the packed range and gives size {row['size']}, "
            f"want the {want} px bound of the end it is past"
        )


def test_the_size_is_monotonic_across_the_packed_sweep(starfield_run: str) -> None:
    sweep = _sweep(_magnitudes(starfield_run))
    assert sweep[0]["vmag"] <= MAG_DIM_LIMIT and sweep[-1]["vmag"] >= MAG_BRIGHT_LIMIT, (
        f"the magnitude sweep runs {sweep[0]['vmag']} .. {sweep[-1]['vmag']}, not the "
        "packed 0.0 .. 6.5 range"
    )
    for earlier, later in itertools.pairwise(sweep):
        assert earlier["size"] >= later["size"], (
            f"size grew from {earlier['size']} at vmag {earlier['vmag']} to {later['size']} "
            f"at vmag {later['vmag']}: the map must be non-increasing in vmag"
        )
        if later["vmag"] - earlier["vmag"] >= 0.005:
            assert earlier["size"] > later["size"], (
                f"size is flat at {earlier['size']} px across the "
                f"{later['vmag'] - earlier['vmag']} magnitude step: the map must be strictly "
                "monotonic over the packed range"
            )


def test_every_printed_size_is_inside_the_band_and_matches_the_oracle(starfield_run: str) -> None:
    rows = _magnitudes(starfield_run)
    assert [row["index"] for row in rows] == list(range(len(rows))), (
        "the magnitude cases are not printed in one unbroken run"
    )
    for row in rows:
        assert math.isfinite(row["size"]), f"vmag {row['vmag']} gave size {row['size']}"
        assert SIZE_MIN_PX <= row["size"] <= SIZE_MAX_PX, (
            f"vmag {row['vmag']} gave size {row['size']}, outside the "
            f"[{SIZE_MIN_PX}, {SIZE_MAX_PX}] px band"
        )
        want = _oracle_magnitude_size(row["vmag"])
        assert abs(row["size"] - want) <= TOL_MAGNITUDE_PX, (
            f"vmag {row['vmag']} gives size {row['size']}, the double oracle says {want}, "
            f"tolerance {TOL_MAGNITUDE_PX}"
        )
