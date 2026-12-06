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
  (`-std=c99 -Wall -Wextra -Werror -O2 -I .`), reaching only <stddef.h>, <stdint.h>,
  <math.h>, <assert.h>, src/sky/sky.h and src/render/starfield.h -- no libdragon or ROM
  header, no allocation, no logging, and no `double` anywhere in the file; the tint's
  `uint8_t out[3]` is why <stdint.h> is there;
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
  packed B-V colour field;
* the cached path -- starfield_unit_vector, starfield_build_basis and
  starfield_project_vector -- reproduces starfield_project on every case the harness
  runs: |dx| <= 0.05 px and |dy| <= 0.05 px on the 320x240 screen, the same visible
  flag and the same point size (PRD "Tolerance for new-vs-existing projection
   comparison", the tolerance restated as PAIR_TOL_PX below);
 * the same pairing over the opening view and the views a pan walks it through -- the
   simulated-pan steps and one push that wraps azimuth and clamps altitude -- over the
   projection cases' star places, at the same 0.05 px band, including the far-hemisphere
   stars the forward component is not positive for, which both paths must report as
   invisible with x and y exactly 0 (the signature of a cull on the dot product instead
   of a division);
* the cached path reproduces starfield_project over the packed catalog the ROM ships
  too, not just over the hand-written cases: the harness reads a staged stars.bin the
  way rom/main.c reads it, keeps the stars above the horizon at the fixed instant, and
  projects them at the opening view both ways, with the same visible flag, the same
  magnitude-scaled dot and the same 0.05 px band;
* starfield_unit_vector returns the site-frame unit vector of its alt/az pair, and
  starfield_build_basis returns a mutually perpendicular triad of unit vectors whose
  forward is that same vector of the look alt/az, together with the two half-field
  tangents of the fixed view stored in the basis;
* starfield_project_vector does no trig: its body holds no sine, cosine, tangent,
  atan2, square root or double, only dot products, one forward-component cull and the
  two tangent-plane divisions.

Run with `python3 -m pytest -q tests/test_render_starfield_c.py` or as part of
`make test`.  Only the host compiler is used.
"""

import itertools
import math
import re
import shutil
import struct
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

STARFIELD_C = ROOT / "src" / "render" / "starfield.c"
STARFIELD_H = ROOT / "src" / "render" / "starfield.h"
TEST_MAIN_C = ROOT / "tests" / "c" / "starfield_main.c"

TOOLS = ROOT / "tools"
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))
import pack_catalog as pack  # noqa: E402

# The host oracle for the B-V tint is the double reference tests/test_render_harness_c.py
# already implements and holds against src/render/starfield.c's own constants.  Importing
# it here (rather than restating the mapping) keeps a second, independent Python reference
# from drifting away from the first: the same C bytes are checked against the same reference
# by both gates.  Specific names only, so importing the gate does not re-collect its tests.
TESTS = ROOT / "tests"
if str(TESTS) not in sys.path:
    sys.path.insert(0, str(TESTS))
from test_render_harness_c import (  # noqa: E402
    TINT_BOOST,
    TINT_BOOST_MAX,
    TINT_BOOST_MIN,
    TINT_BV_MAX,
    TINT_BV_MIN,
    TINT_CHANNEL_MAX,
    TINT_CHANNEL_MIN,
    TINT_REC601,
    _byte_diff,
    _compiled_tint_define,
    _tint_luma,
    _tint_reference,
)

HOST_CFLAGS = ("-std=c99", "-Wall", "-Wextra", "-Werror", "-O2")

# The fixed view and screen the PRD names, restated here so the gate checks the C
# file uses them rather than trusting it to.
FOV_X_DEGREES = 90.0
FOV_Y_DEGREES = 67.5
SCREEN_WIDTH = 320.0
SCREEN_HEIGHT = 240.0
SCREEN_MAX_X = 319.0
SCREEN_MAX_Y = 239.0

# The guard band a drawable segment's projected endpoints must lie in (PRD N64P-5
# "Whole-segment skipping"): the screen rectangle grown by 1000 px on every side, so
# the drawn screen is inside it, an endpoint just past the edge is inside it, and a
# tangent coordinate near the 90-degree asymptote is far outside it.  The header names
# these four numbers; the tests below say the header states them.
GUARD_BAND_MIN_X = -1000.0
GUARD_BAND_MAX_X = 1320.0
GUARD_BAND_MIN_Y = -1000.0
GUARD_BAND_MAX_Y = 1240.0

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

# The band on the cached projection path against starfield_project, in pixels:
# PRD "Tolerance for new-vs-existing projection comparison" -- |dx| <= 0.05 px and
# |dy| <= 0.05 px on 320x240, identical visible flags and identical size.  The C
# harness states the same band as its PAIR_TOLERANCE_PX.  What the harness measures
# here is 0.0 px on every case, because starfield_project_vector divides by the
# basis' stored tangents with the same float32 expressions starfield_project
# evaluates per star; 0.05 px is the slack the ticket allows, and the gate asserts
# the allowed band rather than the accident of bit equality.
PAIR_TOL_PX = 0.05

# The forward-component band the cached path culls inside, restated here as the Python
# side of STARFIELD_CULL_FORWARD_EPSILON in src/render/starfield.c and of
# PAIR_CULL_FORWARD_EPSILON in the harness.  A pan pair at or below it is a star at or
# past the 90 degree asymptote of that view, so the cached path must have stopped on the
# dot product -- x and y exactly 0, no division attempted -- rather than divided.
PAIR_CULL_FORWARD_EPSILON = 1e-6

# The look direction the pan pairing starts from: the opening view of rom/main.c, which the
# projection cases and the catalog section project at too.
OPENING_VIEW_AZIMUTH_DEGREES = 180.0
OPENING_VIEW_ALTITUDE_DEGREES = 30.0

# How far the pan star set is kept from the 90 degree asymptote, in degrees.  The harness
# chooses its pan stars so that every (view, star) pair of the pan walk is at least this far
# from the asymptote: at the asymptote the tangent-plane coordinate diverges, and which side
# a float32 lands on is the rounding of the one component that decides it.  The widest
# near-asymptote distance the chosen set gives is 0.085 deg, so 0.01 deg leaves the pairs the
# oracle is asked about on one side of the asymptote with room to spare.
FAR_HEMISPHERE_MARGIN_DEGREES = 0.01

# The band on one printed component of a unit vector or of a basis, in units of one
# vector.  The harness prints 6 decimals (5e-7 of print rounding), sky_deg_to_rad
# multiplies a float32 angle by the float32 nearest of pi/180 (a few 1e-7 rad at the
# 360 degree end of the azimuth range, worth the same in a component), and sky_sinf /
# sky_cosf are a few ulp of float32.  2e-6 covers all three and stays three orders
# below the 1e-3 of a unit a wrong triad -- a swapped axis or a mirrored up -- costs.
TOL_VECTOR_COMPONENT = 2e-6

# The band on the three-term dot product of two printed vectors whose components are
# each inside TOL_VECTOR_COMPONENT: three products of numbers near 1, so three times
# that band.  It is still far below the 1e-1 a triad that is not perpendicular gives.
TOL_VECTOR_DOT = 1e-5

# The band on a stored half-field tangent, printed to 6 decimals and computed as
# tanf of a float32 half-angle: the float32 ulp of a number near 1 is 1.2e-7, so 1e-6
# covers the value and its print rounding.
TOL_TAN_HALF_FOV = 1e-6

# The band on the point size of the cached path against starfield_project's: the size
# is the same STARFIELD_SIZE_MIN in both paths, so exact equality is what is asserted;
# the band only covers the 1e-6 a printed float32 1.0 can round to.
TOL_PAIR_SIZE_PX = 1e-6

# The headers src/render/starfield.c may reach.  <string.h> is on the list because the
# NaN guard of starfield_bv_to_rgb copies the sentinel's bits with memcpy: the console
# build compiles this file with -ffast-math, whose -ffinite-math-only makes a self
# comparison of a NaN answer false, so the one NaN test that survives both builds is a
# test on the bits (see the masks in src/render/starfield.c).
ALLOWED_INCLUDES = ("stddef.h", "stdint.h", "math.h", "assert.h", "string.h",
                    "src/sky/sky.h", "src/render/starfield.h")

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
PAIR_RE = re.compile(
    r"^pair index=(\d+) kind=([a-z-]+) view_az=(-?[0-9.]+) view_alt=(-?[0-9.]+)"
    r" star_az=(-?[0-9.]+) star_alt=(-?[0-9.]+) old_x=(-?[0-9.]+) old_y=(-?[0-9.]+)"
    r" new_x=(-?[0-9.]+) new_y=(-?[0-9.]+) dx=(-?[0-9.]+) dy=(-?[0-9.]+)"
    r" old_visible=(\d+) new_visible=(\d+) old_size=(-?[0-9.]+) new_size=(-?[0-9.]+)$",
    re.MULTILINE,
)
# The pan-view pairing: one header line per look direction the pan reaches, one row per
# star of the pan star set at that look direction, and the summary the harness states.
PANVIEW_RE = re.compile(
    r"^panview index=(\d+) az=(-?[0-9.]+) alt=(-?[0-9.]+) fwd_n=(-?[0-9.]+)"
    r" fwd_e=(-?[0-9.]+) fwd_u=(-?[0-9.]+) tan_x=(-?[0-9.]+) tan_y=(-?[0-9.]+)$",
    re.MULTILINE,
)
PANPAIR_RE = re.compile(
    r"^panpair index=(\d+) view_index=(\d+) view_az=(-?[0-9.]+) view_alt=(-?[0-9.]+)"
    r" star_az=(-?[0-9.]+) star_alt=(-?[0-9.]+) forward=(-?[0-9.]+) old_x=(-?[0-9.]+)"
    r" old_y=(-?[0-9.]+) new_x=(-?[0-9.]+) new_y=(-?[0-9.]+) dx=(-?[0-9.]+)"
    r" dy=(-?[0-9.]+) old_visible=(\d+) new_visible=(\d+) old_size=(-?[0-9.]+)"
    r" new_size=(-?[0-9.]+)$",
    re.MULTILINE,
)
PAN_SUMMARY_RE = re.compile(
    r"^panpair summary views=(?P<views>\d+) stars=(?P<stars>\d+) cases=(?P<cases>\d+)"
    r" forward_culls=(?P<forward_culls>\d+) max_dx=(?P<max_dx>-?[0-9.]+)"
    r" max_dy=(?P<max_dy>-?[0-9.]+)$",
    re.MULTILINE,
)
UNIT_RE = re.compile(
    r"^unit index=(\d+) alt=(-?[0-9.]+) az=(-?[0-9.]+) north=(-?[0-9.]+)"
    r" east=(-?[0-9.]+) up=(-?[0-9.]+) norm=(-?[0-9.]+)$",
    re.MULTILINE,
)
BASIS_RE = re.compile(
    r"^basis index=(\d+) view_az=(-?[0-9.]+) view_alt=(-?[0-9.]+)"
    r" fwd_n=(-?[0-9.]+) fwd_e=(-?[0-9.]+) fwd_u=(-?[0-9.]+)"
    r" right_n=(-?[0-9.]+) right_e=(-?[0-9.]+) right_u=(-?[0-9.]+)"
    r" up_n=(-?[0-9.]+) up_e=(-?[0-9.]+) up_u=(-?[0-9.]+)"
    r" tan_x=(-?[0-9.]+) tan_y=(-?[0-9.]+) look_diff=(-?[0-9.]+)$",
    re.MULTILINE,
)
COUNTER_RE = re.compile(
    r"^(panpair|projection|view|magnitude|pair|unit|basis|catalog|segment)"
    r" mismatches (\d+) of (\d+)$",
    re.MULTILINE,
)
TOTAL_RE = re.compile(r"^starfield mismatches (\d+)$", re.MULTILINE)

# The catalog parity lines of the harness: one per star the packed catalog keeps
# above the horizon and drawable at the opening view, plus the summary it states.
CATALOG_STAR_RE = re.compile(
    r"^catalog star index=(\d+) alt=(-?[0-9.]+) az=(-?[0-9.]+) old_x=(-?[0-9.]+)"
    r" old_y=(-?[0-9.]+) new_x=(-?[0-9.]+) new_y=(-?[0-9.]+) dx=(-?[0-9.]+)"
    r" dy=(-?[0-9.]+) old_visible=(\d) new_visible=(\d) old_size=(-?[0-9.]+)"
    r" new_size=(-?[0-9.]+) draw_size=(-?[0-9.]+)$",
    re.MULTILINE,
)
CATALOG_SUMMARY_RE = re.compile(
    r"^catalog summary packed=(?P<packed>\d+) above_horizon=(?P<above_horizon>\d+)"
    r" drawn_rows=(?P<drawn_rows>\d+) old_drawn=(?P<old_drawn>\d+)"
    r" new_drawn=(?P<new_drawn>\d+) max_dx=(?P<max_dx>-?[0-9.]+)"
    r" max_dy=(?P<max_dy>-?[0-9.]+)$",
    re.MULTILINE,
)

# The whole-segment lines of the harness: the two endpoint places, the rule inputs the
# harness read off the endpoint vectors and the basis (the forward component and the
# site-frame up of each endpoint) and the raw projected pair, then the harness's own
# answer, what starfield_project_segment_vector answered, and the coordinates it
# answered with.  s_/e_ are the start and the end of the segment; band0/band1 say
# whether each raw projected pair lies inside the guard band.
SEGMENT_RE = re.compile(
    r"^segment index=(?P<index>\d+) kind=(?P<kind>\w+)"
    r" view_az=(?P<view_az>-?[0-9.]+) view_alt=(?P<view_alt>-?[0-9.]+)"
    r" s_alt=(?P<s_alt>-?[0-9.]+) s_az=(?P<s_az>-?[0-9.]+)"
    r" s_fwd=(?P<s_fwd>-?[0-9.]+) s_up=(?P<s_up>-?[0-9.]+)"
    r" s_x=(?P<s_x>-?[0-9.]+) s_y=(?P<s_y>-?[0-9.]+)"
    r" e_alt=(?P<e_alt>-?[0-9.]+) e_az=(?P<e_az>-?[0-9.]+)"
    r" e_fwd=(?P<e_fwd>-?[0-9.]+) e_up=(?P<e_up>-?[0-9.]+)"
    r" e_x=(?P<e_x>-?[0-9.]+) e_y=(?P<e_y>-?[0-9.]+)"
    r" band0=(?P<band0>\d) band1=(?P<band1>\d) want=(?P<want>\d) got=(?P<got>\d)"
    r" got_sx=(?P<got_sx>-?[0-9.]+) got_sy=(?P<got_sy>-?[0-9.]+)"
    r" got_ex=(?P<got_ex>-?[0-9.]+) got_ey=(?P<got_ey>-?[0-9.]+)$",
    re.MULTILINE,
)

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


def _stage_catalog(directory: Path) -> bytes:
    """The packed catalog, staged with tools/pack_catalog.py rather than read out of a
    ROM build, so this gate is independent of `make rom`."""
    out = directory / "stars.bin"
    assert pack.main(["--out-dir", str(directory)]) == 0, "pack_catalog failed to stage stars.bin"
    assert out.is_file(), out
    return out.read_bytes()


@pytest.fixture(scope="session")
def starfield_run(tmp_path_factory: pytest.TempPathFactory) -> str:
    """Build and run tests/c/starfield_main.c once per session; return its stdout.

    starfield.c needs the src/sky/ files its maths reaches rather than the whole
    library: coords.c for the sky_sinf/sky_cosf/sky_sqrtf/sky_deg_to_rad wrappers,
    time.c for the skytime_normalize_deg the look delta wraps azimuth through,
    observer.c because coords.c calls sky_observer_horizon_basis and the link must
    resolve, and the three body units the tonight-list builder reaches -- sun.c,
    moon.c and planets.c -- because starfield_tonight_build gathers the Moon, the
    five committed planets and the Sun altitude through them.

    The catalog parity section needs the packed bytes the ROM ships, so the fixture
    stages stars.bin with tools/pack_catalog.py and hands its path as argv[1].
    Staging through the packer keeps this gate independent of `make rom`: the harness
    reads the same bytes the packer commits, not a stars.bin a ROM build left behind.
    """
    build = tmp_path_factory.mktemp("render_starfield")
    _stage_catalog(build)
    catalog = build / "stars.bin"
    objects = [
        build / f"{name}.o"
        for name in ("starfield", "coords", "time", "observer", "sun", "moon", "planets", "main")
    ]
    for source, object_file in zip(
        (STARFIELD_C, ROOT / "src" / "sky" / "coords.c", ROOT / "src" / "sky" / "time.c",
         ROOT / "src" / "sky" / "observer.c", ROOT / "src" / "sky" / "sun.c",
         ROOT / "src" / "sky" / "moon.c", ROOT / "src" / "sky" / "planets.c", TEST_MAIN_C),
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
    run = subprocess.run([str(executable), str(catalog)], capture_output=True, text=True,
                         check=False, cwd=ROOT)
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


def _pairs(run: str) -> list[dict[str, object]]:
    """One row per projection case, with the reference result and the cached-path
    result side by side."""
    rows = [
        {
            "index": int(index),
            "kind": kind,
            "view_azimuth": float(view_az),
            "view_altitude": float(view_alt),
            "star_azimuth": float(star_az),
            "star_altitude": float(star_alt),
            "old_x": float(old_x),
            "old_y": float(old_y),
            "new_x": float(new_x),
            "new_y": float(new_y),
            "dx": float(dx),
            "dy": float(dy),
            "old_visible": int(old_visible),
            "new_visible": int(new_visible),
            "old_size": float(old_size),
            "new_size": float(new_size),
        }
        for (
            index,
            kind,
            view_az,
            view_alt,
            star_az,
            star_alt,
            old_x,
            old_y,
            new_x,
            new_y,
            dx,
            dy,
            old_visible,
            new_visible,
            old_size,
            new_size,
        ) in PAIR_RE.findall(run)
    ]
    assert rows, f"the starfield harness printed no paired case:\n{run}"
    return rows


def _pan_views(run: str) -> list[dict[str, float]]:
    """One row per look direction the pan pairing runs at, in the order the harness
    reached them through starfield_apply_view."""
    rows = [
        {
            "index": int(index),
            "azimuth": float(azimuth),
            "altitude": float(altitude),
            "forward_north": float(forward_north),
            "forward_east": float(forward_east),
            "forward_up": float(forward_up),
            "tan_half_fov_x": float(tan_x),
            "tan_half_fov_y": float(tan_y),
        }
        for (
            index,
            azimuth,
            altitude,
            forward_north,
            forward_east,
            forward_up,
            tan_x,
            tan_y,
        ) in PANVIEW_RE.findall(run)
    ]
    assert rows, f"the starfield harness printed no pan view:\n{run}"
    return rows


def _pan_pairs(run: str) -> list[dict[str, object]]:
    """One row per (pan view, pan star) pair, with the two paths' star_screen records
    side by side and the forward component the cached path culled on."""
    rows = [
        {
            "index": int(index),
            "view_index": int(view_index),
            "view_azimuth": float(view_az),
            "view_altitude": float(view_alt),
            "star_azimuth": float(star_az),
            "star_altitude": float(star_alt),
            "forward": float(forward),
            "old_x": float(old_x),
            "old_y": float(old_y),
            "new_x": float(new_x),
            "new_y": float(new_y),
            "dx": float(dx),
            "dy": float(dy),
            "old_visible": int(old_visible),
            "new_visible": int(new_visible),
            "old_size": float(old_size),
            "new_size": float(new_size),
        }
        for (
            index,
            view_index,
            view_az,
            view_alt,
            star_az,
            star_alt,
            forward,
            old_x,
            old_y,
            new_x,
            new_y,
            dx,
            dy,
            old_visible,
            new_visible,
            old_size,
            new_size,
        ) in PANPAIR_RE.findall(run)
    ]
    assert rows, f"the starfield harness printed no pan-pair case:\n{run}"
    return rows


def _pan_summary(run: str) -> dict[str, float]:
    match = PAN_SUMMARY_RE.search(run)
    assert match is not None, f"the starfield harness printed no pan-pair summary:\n{run}"
    return {
        "views": int(match["views"]),
        "stars": int(match["stars"]),
        "cases": int(match["cases"]),
        "forward_culls": int(match["forward_culls"]),
        "max_dx": float(match["max_dx"]),
        "max_dy": float(match["max_dy"]),
    }


def _units(run: str) -> list[dict[str, object]]:
    rows = [
        {
            "index": int(index),
            "altitude": float(altitude),
            "azimuth": float(azimuth),
            "north": float(north),
            "east": float(east),
            "up": float(up),
            "norm": float(norm),
        }
        for index, altitude, azimuth, north, east, up, norm in UNIT_RE.findall(run)
    ]
    assert rows, f"the starfield harness printed no unit-vector case:\n{run}"
    return rows


def _basis_rows(run: str) -> list[dict[str, object]]:
    rows = [
        {
            "index": int(index),
            "view_azimuth": float(view_az),
            "view_altitude": float(view_alt),
            "forward": (float(fwd_n), float(fwd_e), float(fwd_u)),
            "right": (float(right_n), float(right_e), float(right_u)),
            "up": (float(up_n), float(up_e), float(up_u)),
            "tan_half_fov_x": float(tan_x),
            "tan_half_fov_y": float(tan_y),
            "look_diff": float(look_diff),
        }
        for (
            index,
            view_az,
            view_alt,
            fwd_n,
            fwd_e,
            fwd_u,
            right_n,
            right_e,
            right_u,
            up_n,
            up_e,
            up_u,
            tan_x,
            tan_y,
            look_diff,
        ) in BASIS_RE.findall(run)
    ]
    assert rows, f"the starfield harness printed no basis case:\n{run}"
    return rows


def _catalog_rows(run: str) -> list[dict[str, object]]:
    rows = [
        {
            "index": int(index),
            "dx": float(dx),
            "dy": float(dy),
            "old_visible": int(old_visible),
            "new_visible": int(new_visible),
            "old_size": float(old_size),
            "new_size": float(new_size),
            "draw_size": float(draw_size),
        }
        for (
            index,
            _alt,
            _az,
            _old_x,
            _old_y,
            _new_x,
            _new_y,
            dx,
            dy,
            old_visible,
            new_visible,
            old_size,
            new_size,
            draw_size,
        ) in CATALOG_STAR_RE.findall(run)
    ]
    assert rows, f"the starfield harness printed no catalog parity case:\n{run}"
    return rows


def _catalog_summary(run: str) -> dict[str, float]:
    match = CATALOG_SUMMARY_RE.search(run)
    assert match is not None, f"the starfield harness printed no catalog summary:\n{run}"
    return {
        "packed": int(match["packed"]),
        "above_horizon": int(match["above_horizon"]),
        "drawn_rows": int(match["drawn_rows"]),
        "old_drawn": int(match["old_drawn"]),
        "new_drawn": int(match["new_drawn"]),
        "max_dx": float(match["max_dx"]),
        "max_dy": float(match["max_dy"]),
    }


def _segments(run: str) -> list[dict[str, object]]:
    """One row per endpoint pair the harness projected as a segment."""
    rows: list[dict[str, object]] = []
    for match in SEGMENT_RE.finditer(run):
        rows.append(
            {
                "index": int(match["index"]),
                "kind": match["kind"],
                "view_azimuth": float(match["view_az"]),
                "view_altitude": float(match["view_alt"]),
                "start_altitude": float(match["s_alt"]),
                "start_azimuth": float(match["s_az"]),
                "start_forward": float(match["s_fwd"]),
                "start_up": float(match["s_up"]),
                "start_x": float(match["s_x"]),
                "start_y": float(match["s_y"]),
                "end_altitude": float(match["e_alt"]),
                "end_azimuth": float(match["e_az"]),
                "end_forward": float(match["e_fwd"]),
                "end_up": float(match["e_up"]),
                "end_x": float(match["e_x"]),
                "end_y": float(match["e_y"]),
                "band_start": int(match["band0"]),
                "band_end": int(match["band1"]),
                "want": int(match["want"]),
                "drawable": int(match["got"]),
                "drawn_start_x": float(match["got_sx"]),
                "drawn_start_y": float(match["got_sy"]),
                "drawn_end_x": float(match["got_ex"]),
                "drawn_end_y": float(match["got_ey"]),
            }
        )
    assert rows, f"the starfield harness printed no segment rows:\n{run}"
    return rows


def _f32(value: float) -> float:
    """The float32 nearest of `value`: the number the C harness actually handed its
    entry points, so the double oracle is asked about the same angle the C file saw."""
    return struct.unpack("f", struct.pack("f", value))[0]


def _oracle_unit_vector(altitude_degrees: float, azimuth_degrees: float) -> tuple[float, ...]:
    """The site-frame unit vector of an alt/az pair, in double and written from the
    definition rather than from the C file's product grouping."""
    altitude = math.radians(altitude_degrees)
    azimuth = math.radians(azimuth_degrees)
    return (
        math.cos(altitude) * math.cos(azimuth),
        math.cos(altitude) * math.sin(azimuth),
        math.sin(altitude),
    )


def _oracle_basis(view_azimuth: float, view_altitude: float) -> tuple[tuple[float, ...], ...]:
    """The forward/right/up triad starfield_build_basis must return, in double.

    Written as rotations of the site frame rather than as the C file's expanded
    products: forward is the look direction itself, right is forward rotated 90
    degrees of azimuth about the up axis, and up is forward rotated 90 degrees back
    along the vertical great circle.
    """
    forward = _oracle_unit_vector(view_altitude, view_azimuth)
    azimuth = math.radians(view_azimuth)
    altitude = math.radians(view_altitude)
    right = (-math.sin(azimuth), math.cos(azimuth), 0.0)
    up = (
        -math.sin(altitude) * math.cos(azimuth),
        -math.sin(altitude) * math.sin(azimuth),
        math.cos(altitude),
    )
    return forward, right, up


def _dot(a: tuple[float, ...], b: tuple[float, ...]) -> float:
    return sum(x * y for x, y in zip(a, b, strict=True))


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
        "src/render/starfield.c must reach exactly <stddef.h>, <stdint.h>, <math.h>, "
        "<assert.h>, \"src/sky/sky.h\" and \"src/render/starfield.h\", got "
        f"{sorted(includes)}"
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
    pair_misses, pair_walked = _counter(starfield_run, "pair")
    assert pair_walked == len(_pairs(starfield_run)), "the paired cases printed and walked differ"
    pan_misses, pan_walked = _counter(starfield_run, "panpair")
    pan_summary = _pan_summary(starfield_run)
    assert pan_walked == len(_pan_pairs(starfield_run)), (
        f"the harness walked {pan_walked} pan-pair cases but printed"
        f" {len(_pan_pairs(starfield_run))}"
    )
    assert pan_summary["cases"] == pan_walked == len(_pan_pairs(starfield_run)), (
        f"the pan-pair summary counts {pan_summary['cases']} cases while the harness"
        f" printed {len(_pan_pairs(starfield_run))} rows and walked {pan_walked}"
    )
    assert pan_summary["views"] == len(_pan_views(starfield_run)), (
        f"the pan-pair summary names {pan_summary['views']} views while the harness"
        f" printed {len(_pan_views(starfield_run))}"
    )
    assert pan_walked == pan_summary["views"] * pan_summary["stars"], (
        f"the pan pairing walked {pan_walked} cases, not {pan_summary['views']} views x"
        f" {pan_summary['stars']} stars"
    )
    unit_misses, unit_walked = _counter(starfield_run, "unit")
    assert unit_walked == len(_units(starfield_run)), (
        "the unit-vector cases printed and walked differ"
    )
    basis_misses, basis_walked = _counter(starfield_run, "basis")
    assert basis_walked == len(_basis_rows(starfield_run)), (
        "the basis cases printed and walked differ"
    )
    catalog_misses, catalog_walked = _counter(starfield_run, "catalog")
    summary = _catalog_summary(starfield_run)
    assert catalog_walked == summary["above_horizon"], (
        f"the catalog counter says {catalog_walked} stars compared while the harness"
        f" found {summary['above_horizon']} above the horizon"
    )
    assert summary["drawn_rows"] == len(_catalog_rows(starfield_run)), (
        f"the harness drew {summary['drawn_rows']} catalog stars but printed"
        f" {len(_catalog_rows(starfield_run))} parity rows"
    )
    segment_misses, segment_walked = _counter(starfield_run, "segment")
    segments = _segments(starfield_run)
    assert len(segments) >= 6, f"the harness runs only {len(segments)} segment cases"
    assert [row["index"] for row in segments] == list(range(len(segments))), (
        "the segment cases are not printed in one unbroken run"
    )
    assert segment_walked == len(segments), (
        f"the harness walked {segment_walked} segment cases but printed {len(segments)}"
    )
    all_misses = (projection_misses, view_misses, magnitude_misses, pair_misses, pan_misses,
                  unit_misses, basis_misses, catalog_misses, segment_misses)
    assert all(misses == 0 for misses in all_misses), (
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


def test_the_cached_projection_entry_points_are_declared_and_defined() -> None:
    """Acceptance criterion: starfield.h exposes the basis types and the three new
    entry points, and src/render/starfield.c defines each of them."""
    header = STARFIELD_H.read_text(encoding="utf-8")
    for name in (
        "struct star_unit_vector",
        "struct star_basis",
        "starfield_unit_vector",
        "starfield_build_basis",
        "starfield_project_vector",
    ):
        assert name in header, f"src/render/starfield.h declares no {name}"

    for field in ("north", "east", "up"):
        assert field in re.search(
            r"struct star_unit_vector \{([^}]*)\}", header, re.S
        ).group(1), f"struct star_unit_vector has no {field} field"
    for field in ("forward", "right", "up", "tan_half_fov_x", "tan_half_fov_y"):
        assert field in re.search(r"struct star_basis \{([^}]*)\}", header, re.S).group(1), (
            f"struct star_basis has no {field} field"
        )

    code = _source_code()
    for signature in (
        "void starfield_unit_vector(float altitude_degrees, float azimuth_degrees,",
        "void starfield_build_basis(const struct star_view *view,",
        "void starfield_project_vector(const struct star_unit_vector *vec,",
    ):
        assert signature in code, f"src/render/starfield.c does not define {signature}"


def test_the_basis_and_unit_vector_maths_use_only_the_sky_wrappers() -> None:
    """The trig of the new path lives in the two build entry points, through
    sky_sinf / sky_cosf / sky_deg_to_rad and the stored tanf, and starfield_build_basis
    fills its triad from the existing look_basis rather than rewriting it."""
    unit_body = _function_body(_source_code(), "starfield_unit_vector")
    basis_body = _function_body(_source_code(), "starfield_build_basis")

    for wrapper in ("sky_sinf", "sky_cosf", "sky_deg_to_rad"):
        assert re.search(rf"\b{wrapper}\s*\(", unit_body), (
            f"starfield_unit_vector never calls the src/sky/coords.c wrapper {wrapper}()"
        )
    assert "look_basis(" in basis_body, (
        "starfield_build_basis does not populate its triad through the existing "
        "look_basis internals"
    )
    assert basis_body.count("tanf(") == 2, (
        "starfield_build_basis must store exactly the two half-field tangents, got "
        f"{basis_body.count('tanf(')}"
    )
    for forbidden in ("sinf(", "cosf(", "atan2f(", "sqrtf("):
        assert forbidden not in basis_body, f"starfield_build_basis calls {forbidden[:-1]}"


def test_the_cached_projection_function_body_is_trig_free() -> None:
    """The per-star path the ROM loop runs: three dot products, one forward-component
    cull and two divisions -- no trig, no atan2, no sqrt and no double (PRD
    "Steady-state per-star work")."""
    body = _function_body(_source_code(), "starfield_project_vector")

    for forbidden in (
        "sky_sinf",
        "sky_cosf",
        "sky_sqrtf",
        "sky_atan2f",
        "sky_deg_to_rad",
        "sky_rad_to_deg",
        "sinf(",
        "cosf(",
        "tanf(",
        "atan2f(",
        "atan2(",
        "sqrtf(",
        "sqrt(",
    ):
        assert forbidden not in body, f"starfield_project_vector does per-star trig: {forbidden}"
    assert DOUBLE_TOKEN.search(body) is None, "starfield_project_vector reaches double precision"
    assert body.count("enu_dot(") == 3, (
        f"starfield_project_vector takes {body.count('enu_dot(')} dot products, want the "
        "three of forward, right and up"
    )
    assert "basis->tan_half_fov_x" in body and "basis->tan_half_fov_y" in body, (
        "starfield_project_vector must divide by the tangents stored in the basis, "
        "not recompute them"
    )


def test_the_reference_projection_path_still_does_the_full_projection_math() -> None:
    """starfield_project is untouched: it stays the reference the paired cases and the
    double oracle compare the cached path against, so it still separates with a sqrt
    and an atan2 and still takes its own tangents."""
    body = _function_body(_source_code(), "starfield_project")
    for call in ("sky_sqrtf(", "atan2f(", "tanf(", "sky_rad_to_deg("):
        assert call in body, f"starfield_project no longer does the reference maths {call}"
    assert "STARFIELD_CULL_DEGREES" in body, (
        "starfield_project no longer culls on the 90 degree separation"
    )


def test_the_cached_path_matches_starfield_project_within_the_prd_band(starfield_run: str) -> None:
    """Acceptance criterion: identical star_screen for every case exercised, inside
    |dx| <= 0.05 px and |dy| <= 0.05 px, with the same visible flag and the same size
    (PRD "Tolerance for new-vs-existing projection comparison")."""
    rows = _pairs(starfield_run)
    assert [row["index"] for row in rows] == list(range(len(rows))), (
        "the paired cases are not printed in one unbroken run"
    )
    assert len(rows) == len(_projections(starfield_run)), (
        "the harness pairs a different case set than the one it projects: "
        f"{len(rows)} paired, {len(_projections(starfield_run))} projected"
    )
    for row in rows:
        assert abs(row["dx"]) <= PAIR_TOL_PX, (
            f"case {row['index']} ({row['kind']}) moves x by {row['dx']} px between "
            f"starfield_project ({row['old_x']}) and starfield_project_vector "
            f"({row['new_x']}); the band is {PAIR_TOL_PX} px"
        )
        assert abs(row["dy"]) <= PAIR_TOL_PX, (
            f"case {row['index']} ({row['kind']}) moves y by {row['dy']} px between "
            f"starfield_project ({row['old_y']}) and starfield_project_vector "
            f"({row['new_y']}); the band is {PAIR_TOL_PX} px"
        )
        assert row["new_visible"] == row["old_visible"], (
            f"case {row['index']} ({row['kind']}): starfield_project says visible "
            f"{row['old_visible']}, the cached path says {row['new_visible']}"
        )
        assert abs(row["new_size"] - row["old_size"]) <= TOL_PAIR_SIZE_PX, (
            f"case {row['index']}: size is {row['old_size']} px through "
            f"starfield_project and {row['new_size']} px through the cached path"
        )
        assert math.isfinite(row["new_x"]) and math.isfinite(row["new_y"]), (
            f"case {row['index']} left a non-finite cached coordinate: "
            f"{row['new_x']}, {row['new_y']}"
        )


def test_the_pan_views_are_the_opening_view_and_the_views_a_pan_reaches(starfield_run: str) -> None:
    """The pairing is repeated over the look directions a frame loop walks: the printed
    pan views start at the opening view, move by starfield_apply_view deltas, stay inside
    the struct star_view ranges, reach both the azimuth wrap and the altitude clamp, and
    carry the forward direction and the stored half-field tangents the oracle gives them."""
    views = _pan_views(starfield_run)
    assert [row["index"] for row in views] == list(range(len(views))), (
        "the pan views are not printed in one unbroken run"
    )
    assert len(views) >= 3, f"the pan pairing walks only {len(views)} look directions"
    assert abs(views[0]["azimuth"] - OPENING_VIEW_AZIMUTH_DEGREES) <= TOL_VIEW_DEGREES and abs(
        views[0]["altitude"] - OPENING_VIEW_ALTITUDE_DEGREES
    ) <= TOL_VIEW_DEGREES, (
        f"the pan pairing starts at ({views[0]['azimuth']}, {views[0]['altitude']}) instead of"
        f" the opening view ({OPENING_VIEW_AZIMUTH_DEGREES}, {OPENING_VIEW_ALTITUDE_DEGREES})"
    )
    want_tan_x = math.tan(math.radians(FOV_X_DEGREES / 2.0))
    want_tan_y = math.tan(math.radians(FOV_Y_DEGREES / 2.0))
    for row in views:
        assert 0.0 <= row["azimuth"] < 360.0, f"pan view {row['index']} left [0, 360) azimuth"
        assert 0.0 <= row["altitude"] <= 90.0, f"pan view {row['index']} left [0, 90] altitude"
        want_forward, _right, _up = _oracle_basis(_f32(row["azimuth"]), _f32(row["altitude"]))
        got_forward = (row["forward_north"], row["forward_east"], row["forward_up"])
        for name, got_value, want_value in zip(
            ("north", "east", "up"), got_forward, want_forward, strict=True
        ):
            assert abs(got_value - want_value) <= TOL_VECTOR_COMPONENT, (
                f"pan view {row['index']} (az {row['azimuth']}, alt {row['altitude']}) gives"
                f" forward.{name}={got_value}, the double oracle says {want_value}, tolerance"
                f" {TOL_VECTOR_COMPONENT}"
            )
        want_tan_x = math.tan(math.radians(FOV_X_DEGREES / 2.0))
        want_tan_y = math.tan(math.radians(FOV_Y_DEGREES / 2.0))
        assert abs(row["tan_half_fov_x"] - want_tan_x) <= TOL_TAN_HALF_FOV, (
            f"pan view {row['index']} stores tan_half_fov_x {row['tan_half_fov_x']}, not the"
            f" fixed view's {want_tan_x}"
        )
        assert abs(row["tan_half_fov_y"] - want_tan_y) <= TOL_TAN_HALF_FOV, (
            f"pan view {row['index']} stores tan_half_fov_y {row['tan_half_fov_y']}, not the"
            f" fixed view's {want_tan_y}"
        )
    assert any(row["azimuth"] < views[i - 1]["azimuth"] for i, row in enumerate(views) if i > 0), (
        "no pan view wraps azimuth past 360: the pairing covers no look direction a long"
        " push can pan into"
    )
    assert any(row["altitude"] >= 90.0 - TOL_VIEW_DEGREES for row in views), (
        "no pan view reaches the altitude clamp at 90"
    )


def test_the_pan_views_pair_the_two_paths_within_the_prd_band(starfield_run: str) -> None:
    """Acceptance criterion, over a moving look direction rather than a fixed one: at every
    pan view and every star of the pan set, starfield_project_vector reports the same
    star_screen starfield_project does -- |dx| <= 0.05 px and |dy| <= 0.05 px, the same
    visible flag and the same point size."""
    rows = _pan_pairs(starfield_run)
    views = _pan_views(starfield_run)
    summary = _pan_summary(starfield_run)
    misses, _walked = _counter(starfield_run, "panpair")
    assert misses == 0, f"the pan-pair check failed its own band:\n{starfield_run}"
    assert [row["index"] for row in rows] == list(range(len(rows))), (
        "the pan-pair cases are not printed in one unbroken run"
    )
    assert len(rows) == len(views) * summary["stars"], (
        f"the pan pairing covers {len(rows)} cases, not {len(views)} views x"
        f" {summary['stars']} stars"
    )
    assert summary["max_dx"] <= PAIR_TOL_PX and summary["max_dy"] <= PAIR_TOL_PX, (
        f"the cached path moves a panned star by up to ({summary['max_dx']},"
        f" {summary['max_dy']}) px; the band is {PAIR_TOL_PX} px"
    )
    for row in rows:
        view = views[row["view_index"]]
        assert abs(view["azimuth"] - row["view_azimuth"]) <= TOL_VIEW_DEGREES and abs(
            view["altitude"] - row["view_altitude"]
        ) <= TOL_VIEW_DEGREES, (
            f"pan pair {row['index']} names view {row['view_index']} as"
            f" ({row['view_azimuth']}, {row['view_altitude']}), the pan view line says"
            f" ({view['azimuth']}, {view['altitude']})"
        )
        assert abs(row["dx"]) <= PAIR_TOL_PX, (
            f"pan pair {row['index']} (view {row['view_index']}, star"
            f" {row['star_azimuth']}, {row['star_altitude']}) moves x by {row['dx']} px between"
            f" starfield_project ({row['old_x']}) and starfield_project_vector"
            f" ({row['new_x']}); the band is {PAIR_TOL_PX} px"
        )
        assert abs(row["dy"]) <= PAIR_TOL_PX, (
            f"pan pair {row['index']} (view {row['view_index']}, star"
            f" {row['star_azimuth']}, {row['star_altitude']}) moves y by {row['dy']} px between"
            f" starfield_project ({row['old_y']}) and starfield_project_vector"
            f" ({row['new_y']}); the band is {PAIR_TOL_PX} px"
        )
        assert row["new_visible"] == row["old_visible"], (
            f"pan pair {row['index']}: starfield_project says visible {row['old_visible']},"
            f" the cached path says {row['new_visible']}"
        )
        assert abs(row["new_size"] - row["old_size"]) <= TOL_PAIR_SIZE_PX, (
            f"pan pair {row['index']}: size is {row['old_size']} px through starfield_project"
            f" and {row['new_size']} px through the cached path"
        )
        assert math.isfinite(row["new_x"]) and math.isfinite(row["new_y"]), (
            f"pan pair {row['index']} left a non-finite cached coordinate:"
            f" {row['new_x']}, {row['new_y']}"
        )
    visible_by_view: dict[int, int] = {}
    for row in rows:
        if row["new_visible"] == 1:
            visible_by_view[row["view_index"]] = visible_by_view.get(row["view_index"], 0) + 1
    assert all(
        visible_by_view.get(row["index"], 0) > 0 for row in views
    ), f"some pan view pairs no drawable star: {visible_by_view}"


def test_a_panned_far_star_is_culled_on_the_forward_component(starfield_run: str) -> None:
    """Acceptance criterion, on the far-hemisphere half of the pan set: a star whose
    forward component is not positive is reported invisible with x and y exactly 0 -- the
    signature of starfield_project_vector stopping on the sign of one dot product
    (STARFIELD_CULL_FORWARD_EPSILON) instead of dividing by that component, which is what a
    star on the tangent plane's asymptote has no finite value for."""
    rows = _pan_pairs(starfield_run)
    views = _pan_views(starfield_run)
    summary = _pan_summary(starfield_run)
    culled = [row for row in rows if row["forward"] <= PAIR_CULL_FORWARD_EPSILON]
    assert culled, "the pan pairing covers no star at or past the 90 degree asymptote"
    assert summary["forward_culls"] == len(culled), (
        f"the harness says {summary['forward_culls']} pan pairs were culled on the forward"
        f" component, {len(culled)} printed a component at or below"
        f" {PAIR_CULL_FORWARD_EPSILON}"
    )
    assert len(culled) >= len(views), (
        f"only {len(culled)} of {len(views)} pan views culled a far-hemisphere star"
    )
    culled_by_view = {row["view_index"] for row in culled}
    assert culled_by_view == {row["index"] for row in views}, (
        f"the pan views that culled on the forward component are {sorted(culled_by_view)},"
        f" not all {len(views)} of them"
    )
    for row in culled:
        assert row["new_visible"] == 0, (
            f"pan pair {row['index']} (star {row['star_azimuth']}, {row['star_altitude']}) has"
            f" forward component {row['forward']} and is still drawable"
        )
        assert row["new_x"] == 0.0 and row["new_y"] == 0.0, (
            f"pan pair {row['index']} with forward component {row['forward']} kept cached"
            f" coordinates {row['new_x']}, {row['new_y']}: a division by the forward component"
            " happened, or the cull wrote a coordinate instead of leaving the record zeroed"
        )
        assert row["old_visible"] == 0, (
            f"pan pair {row['index']}: starfield_project still draws a star the cached path"
            f" culled at forward component {row['forward']}"
        )
        assert row["old_x"] == 0.0 and row["old_y"] == 0.0, (
            f"pan pair {row['index']}: the reference path stopped zeroing its culled record"
        )


def test_the_panned_pairs_match_the_double_oracle_too(starfield_run: str) -> None:
    """The panned pairing is checked against the independent oracle as well as against
    starfield_project: two paths that drifted together would hold the 0.05 px band and fail
    here.  Cases within FAR_HEMISPHERE_MARGIN_DEGREES of the 90 degree asymptote are skipped
    for the same reason the harness keeps them out of the pan star set -- which side of the
    asymptote a float32 lands on is the rounding of one component there, not a fact about the
    projection."""
    rows = _pan_pairs(starfield_run)
    compared = 0
    for row in rows:
        want_x, want_y, want_visible, separation = _oracle_projection(
            row["view_azimuth"], row["view_altitude"],
            row["star_azimuth"], row["star_altitude"],
        )
        if abs(separation - 90.0) <= FAR_HEMISPHERE_MARGIN_DEGREES:
            continue
        compared += 1
        scale = (
            max(TOL_ON_SCREEN_PX, PAIR_TOL_PX)
            if abs(want_x) <= SCREEN_WIDTH and abs(want_y) <= SCREEN_HEIGHT
            else max(abs(want_x), abs(want_y)) * TOL_OFF_SCREEN_REL
        )
        assert row["new_visible"] == want_visible, (
            f"pan pair {row['index']} at {separation:.3f} deg: the cached path says visible"
            f" {row['new_visible']}, the oracle says {want_visible}"
        )
        assert abs(row["new_x"] - want_x) <= scale, (
            f"pan pair {row['index']} at {separation:.3f} deg: cached x is {row['new_x']}, the"
            f" oracle says {want_x}, tolerance {scale}"
        )
        assert abs(row["new_y"] - want_y) <= scale, (
            f"pan pair {row['index']} at {separation:.3f} deg: cached y is {row['new_y']}, the"
            f" oracle says {want_y}, tolerance {scale}"
        )
    assert compared >= len(rows) - 1, (
        f"only {compared} of {len(rows)} pan pairs were far enough from the asymptote to"
        " compare with the oracle"
    )


def test_the_cached_catalog_path_matches_the_reference_within_the_prd_band(
    starfield_run: str, tmp_path: Path
) -> None:
    """Acceptance criterion, over the packed catalog rather than the hand-written cases:
    the way rom/main.c now projects a star -- its startup unit vector through the frame
    basis -- reports the same star_screen and the same magnitude-scaled dot as the way it
    used to, for every star the catalog keeps above the horizon at the fixed instant and
    the opening view."""
    rows = _catalog_rows(starfield_run)
    summary = _catalog_summary(starfield_run)
    misses, walked = _counter(starfield_run, "catalog")
    assert misses == 0, f"the catalog parity check failed its own band:\n{starfield_run}"
    assert summary["packed"] == len(pack.unpack_catalog(_stage_catalog(tmp_path))), (
        f"the harness read {summary['packed']} catalog records, not the count"
        " tools/pack_catalog.py packs"
    )
    assert walked >= 1000, (
        f"the catalog parity section compared only {walked} stars; the packed catalog"
        " keeps thousands above the horizon"
    )
    assert summary["old_drawn"] == summary["new_drawn"] == summary["drawn_rows"] == len(rows), (
        f"the two paths draw different numbers of catalog stars: {summary}"
    )
    assert summary["max_dx"] <= PAIR_TOL_PX and summary["max_dy"] <= PAIR_TOL_PX, (
        f"the cached path moves a catalog star by up to ({summary['max_dx']},"
        f" {summary['max_dy']}) px; the band is {PAIR_TOL_PX} px"
    )
    for row in rows:
        assert row["old_visible"] == row["new_visible"] == 1, (
            f"catalog star {row['index']} is drawable in only one path: "
            f"{row['old_visible']} vs {row['new_visible']}"
        )
        assert row["old_size"] == row["new_size"], (
            f"catalog star {row['index']}: the projection reports size {row['old_size']}"
            f" px on the reference path and {row['new_size']} px on the cached path"
        )
        assert 1.0 <= row["draw_size"] <= 3.0, (
            f"catalog star {row['index']} would be drawn {row['draw_size']} px wide,"
            " outside the [1, 3] px the PRD states"
        )
        assert abs(row["dx"]) <= PAIR_TOL_PX and abs(row["dy"]) <= PAIR_TOL_PX, (
            f"catalog star {row['index']} moves ({row['dx']}, {row['dy']}) px between"
            f" the two paths; the band is {PAIR_TOL_PX} px"
        )


def test_the_cached_path_reports_a_culled_star_as_the_reference_does(starfield_run: str) -> None:
    """The 90 degree cull of the cached path is the cull on the forward component, and
    it zeroes x and y exactly as starfield_project does: a star on the tangent plane's
    asymptote has no finite coordinate to report."""
    culled = [row for row in _pairs(starfield_run) if row["kind"] in ("culled", "edge")]
    assert culled, "the harness pairs no case at or past the 90 degree asymptote"
    for row in culled:
        assert row["new_visible"] == 0, f"case {row['index']} at >= 90 deg is still drawable"
        assert row["new_x"] == 0.0 and row["new_y"] == 0.0, (
            f"case {row['index']} at >= 90 deg kept a cached coordinate: "
            f"{row['new_x']}, {row['new_y']}"
        )
        assert row["old_x"] == 0.0 and row["old_y"] == 0.0, (
            f"case {row['index']}: the reference path stopped zeroing its culled record"
        )


def test_the_cached_path_also_matches_the_double_oracle(starfield_run: str) -> None:
    """The new path is compared against the independent oracle too, not only against
    the reference path it is meant to reproduce: a pair of paths that drifted together
    would pass the band above and fail here."""
    for row in _pairs(starfield_run):
        want_x, want_y, want_visible, separation = _oracle_projection(
            row["view_azimuth"], row["view_altitude"],
            row["star_azimuth"], row["star_altitude"],
        )
        if row["kind"] in ("culled", "edge"):
            continue
        scale = (
            max(TOL_ON_SCREEN_PX, PAIR_TOL_PX)
            if abs(want_x) <= SCREEN_WIDTH and abs(want_y) <= SCREEN_HEIGHT
            else max(abs(want_x), abs(want_y)) * TOL_OFF_SCREEN_REL
        )
        assert row["new_visible"] == want_visible, (
            f"case {row['index']} at {separation:.3f} deg: the cached path says visible "
            f"{row['new_visible']}, the oracle says {want_visible}"
        )
        assert abs(row["new_x"] - want_x) <= scale, (
            f"case {row['index']} ({row['kind']}) at {separation:.3f} deg: cached x is "
            f"{row['new_x']}, the oracle says {want_x}, tolerance {scale}"
        )
        assert abs(row["new_y"] - want_y) <= scale, (
            f"case {row['index']} ({row['kind']}) at {separation:.3f} deg: cached y is "
            f"{row['new_y']}, the oracle says {want_y}, tolerance {scale}"
        )


def test_starfield_unit_vector_returns_the_site_frame_direction_of_its_altaz(
    starfield_run: str,
) -> None:
    rows = _units(starfield_run)
    assert [row["index"] for row in rows] == list(range(len(rows))), (
        "the unit-vector cases are not printed in one unbroken run"
    )
    assert len(rows) >= 8, f"the harness runs only {len(rows)} unit-vector cases"
    for row in rows:
        want = _oracle_unit_vector(_f32(row["altitude"]), _f32(row["azimuth"]))
        for got, expected, name in zip(
            (row["north"], row["east"], row["up"]), want, ("north", "east", "up"), strict=True
        ):
            assert abs(got - expected) <= TOL_VECTOR_COMPONENT, (
                f"unit case {row['index']} (alt {row['altitude']}, az {row['azimuth']}) gives "
                f"{name}={got}, the double oracle says {expected}, tolerance "
                f"{TOL_VECTOR_COMPONENT}"
            )
        assert abs(row["norm"] - 1.0) <= TOL_VECTOR_COMPONENT, (
            f"unit case {row['index']} is {row['norm']} long, not a unit vector"
        )


def test_starfield_build_basis_returns_a_perpendicular_unit_triad(starfield_run: str) -> None:
    rows = _basis_rows(starfield_run)
    assert [row["index"] for row in rows] == list(range(len(rows))), (
        "the basis cases are not printed in one unbroken run"
    )
    assert len(rows) >= 4, f"the harness builds only {len(rows)} bases"
    for row in rows:
        want_forward, want_right, want_up = _oracle_basis(
            _f32(row["view_azimuth"]), _f32(row["view_altitude"])
        )
        for got, want, name in zip(
            (row["forward"], row["right"], row["up"]),
            (want_forward, want_right, want_up),
            ("forward", "right", "up"),
            strict=True,
        ):
            for component, (got_value, want_value) in enumerate(zip(got, want, strict=True)):
                assert abs(got_value - want_value) <= TOL_VECTOR_COMPONENT, (
                    f"basis case {row['index']} (az {row['view_azimuth']}, "
                    f"alt {row['view_altitude']}) gives {name}[{component}]="
                    f"{got_value}, the double oracle says {want_value}, tolerance "
                    f"{TOL_VECTOR_COMPONENT}"
                )
            assert abs(_dot(got, got) - 1.0) <= TOL_VECTOR_DOT, (
                f"basis case {row['index']}: {name} is not unit length "
                f"(squared length {_dot(got, got)})"
            )
        for pair, names in (
            ((row["forward"], row["right"]), "forward.right"),
            ((row["forward"], row["up"]), "forward.up"),
            ((row["right"], row["up"]), "right.up"),
        ):
            assert abs(_dot(*pair)) <= TOL_VECTOR_DOT, (
                f"basis case {row['index']}: {names} = {_dot(*pair)}, the triad must be "
                f"mutually perpendicular (tolerance {TOL_VECTOR_DOT})"
            )
        assert abs(row["right"][2]) <= TOL_VECTOR_COMPONENT, (
            f"basis case {row['index']}: right has an up component of {row['right'][2]}, "
            "so the horizon would not be level"
        )
        assert abs(row["look_diff"]) <= TOL_VECTOR_COMPONENT, (
            f"basis case {row['index']}: forward differs from starfield_unit_vector of the "
            f"same look alt/az by {row['look_diff']}"
        )


def test_the_basis_stores_the_two_fixed_half_field_tangents(starfield_run: str) -> None:
    """The whole point of the basis struct: the two numbers the tangent-plane divisions
    use are computed once per view and stored, and they are the fixed view's."""
    want_x = math.tan(math.radians(FOV_X_DEGREES / 2.0))
    want_y = math.tan(math.radians(FOV_Y_DEGREES / 2.0))
    rows = _basis_rows(starfield_run)
    for row in rows:
        assert abs(row["tan_half_fov_x"] - want_x) <= TOL_TAN_HALF_FOV, (
            f"basis case {row['index']} stores tan_half_fov_x={row['tan_half_fov_x']}, "
            f"the {FOV_X_DEGREES} degree field of view says {want_x}"
        )
        assert abs(row["tan_half_fov_y"] - want_y) <= TOL_TAN_HALF_FOV, (
            f"basis case {row['index']} stores tan_half_fov_y={row['tan_half_fov_y']}, "
            f"the {FOV_Y_DEGREES} degree field of view says {want_y}"
        )
        assert row["tan_half_fov_x"] > 0.0 and row["tan_half_fov_y"] > 0.0, (
            f"basis case {row['index']} stored a non-positive half-field tangent"
        )


def _header_float_define(text: str, name: str) -> float:
    """One float32 literal the header names, read from the define rather than from here."""
    match = re.search(
        rf"^#define\s+{re.escape(name)}\s+\(?\s*(-?[0-9.]+f)\s*\)?\s*$", text, re.MULTILINE
    )
    assert match is not None, f"src/render/starfield.h names no float32 {name}"
    return float(match.group(1)[:-1])


def _inside_guard_band(x: float, y: float) -> bool:
    return (
        GUARD_BAND_MIN_X <= x <= GUARD_BAND_MAX_X and GUARD_BAND_MIN_Y <= y <= GUARD_BAND_MAX_Y
    )


def _band_margin(x: float, y: float) -> float:
    """How far a position is from the nearest guard-band edge, in pixels: positive
    inside the band, negative outside, so one comparison states both."""
    return max(
        min(x - GUARD_BAND_MIN_X, GUARD_BAND_MAX_X - x),
        min(y - GUARD_BAND_MIN_Y, GUARD_BAND_MAX_Y - y),
    )


def test_the_segment_types_and_guard_band_are_declared_in_the_header() -> None:
    """Acceptance criterion: src/render/starfield.h declares the segment struct, both
    segment entry points and the four named guard-band bounds as float32 literals, and
    those bounds are the drawn screen grown by 1000 px on every side."""
    header = STARFIELD_H.read_text(encoding="utf-8")

    for name in (
        "struct star_segment_screen",
        "starfield_project_segment_vector",
        "starfield_segment_in_guard_band",
    ):
        assert name in header, f"src/render/starfield.h declares no {name}"

    for field in ("start_x", "start_y", "end_x", "end_y", "drawable"):
        struct = re.search(r"struct star_segment_screen \{([^}]*)\}", header, re.S)
        assert struct is not None, "src/render/starfield.h has no struct star_segment_screen body"
        assert field in struct.group(1), f"struct star_segment_screen has no {field} field"

    bounds = {
        "STARFIELD_GUARD_BAND_MIN_X": _header_float_define(
            header, "STARFIELD_GUARD_BAND_MIN_X"
        ),
        "STARFIELD_GUARD_BAND_MAX_X": _header_float_define(
            header, "STARFIELD_GUARD_BAND_MAX_X"
        ),
        "STARFIELD_GUARD_BAND_MIN_Y": _header_float_define(
            header, "STARFIELD_GUARD_BAND_MIN_Y"
        ),
        "STARFIELD_GUARD_BAND_MAX_Y": _header_float_define(
            header, "STARFIELD_GUARD_BAND_MAX_Y"
        ),
    }
    assert bounds == {
        "STARFIELD_GUARD_BAND_MIN_X": GUARD_BAND_MIN_X,
        "STARFIELD_GUARD_BAND_MAX_X": GUARD_BAND_MAX_X,
        "STARFIELD_GUARD_BAND_MIN_Y": GUARD_BAND_MIN_Y,
        "STARFIELD_GUARD_BAND_MAX_Y": GUARD_BAND_MAX_Y,
    }, f"the header's guard band is {bounds}, want the screen grown by 1000 px per side"

    assert bounds["STARFIELD_GUARD_BAND_MIN_X"] < 0.0
    assert bounds["STARFIELD_GUARD_BAND_MIN_Y"] < 0.0
    assert bounds["STARFIELD_GUARD_BAND_MAX_X"] - SCREEN_MAX_X >= 1000.0, (
        "the guard band must reach at least 1000 px past the right screen edge"
    )
    assert bounds["STARFIELD_GUARD_BAND_MAX_Y"] - SCREEN_MAX_Y >= 1000.0, (
        "the guard band must reach at least 1000 px past the bottom screen edge"
    )
    assert 0.0 - bounds["STARFIELD_GUARD_BAND_MIN_X"] >= 1000.0, (
        "the guard band must reach at least 1000 px past the left screen edge"
    )
    assert 0.0 - bounds["STARFIELD_GUARD_BAND_MIN_Y"] >= 1000.0, (
        "the guard band must reach at least 1000 px past the top screen edge"
    )


def test_the_segment_entry_points_are_defined_on_the_cached_projection() -> None:
    """Acceptance criterion: src/render/starfield.c defines both segment entry points,
    and the projection one builds on starfield_project_vector rather than redoing the
    tangent-plane maths of its own."""
    code = _source_code()
    for signature in (
        "void starfield_project_segment_vector(const struct star_unit_vector *start,",
        "int starfield_segment_in_guard_band(const struct star_segment_screen *segment)",
    ):
        assert signature in code, f"src/render/starfield.c does not define {signature}"

    body = _function_body(code, "starfield_project_segment_vector")
    assert body.count("starfield_project_vector(") == 2, (
        f"starfield_project_segment_vector calls starfield_project_vector "
        f"{body.count('starfield_project_vector(')} times, want once per endpoint"
    )
    assert "starfield_segment_in_guard_band(" in body, (
        "starfield_project_segment_vector does not consult the guard-band predicate"
    )
    assert "tan_half_fov" not in body, (
        "starfield_project_segment_vector redoes the tangent divisions instead of "
        "taking them from starfield_project_vector"
    )


def test_the_segment_rule_needs_no_trig_and_no_second_basis_maths() -> None:
    """The whole-segment decision is three comparisons per endpoint -- a forward dot,
    the sign of the site-frame up component and the band -- so it stays in the
    dot-product and division pass the stars already use (PRD N64P-5)."""
    code = _source_code()
    for name in (
        "starfield_project_segment_vector",
        "starfield_segment_in_guard_band",
        "endpoint_in_front",
        "endpoint_above_horizon",
    ):
        body = _function_body(code, name)
        for forbidden in (
            "sky_sinf",
            "sky_cosf",
            "sky_sqrtf",
            "sky_atan2f",
            "sky_deg_to_rad",
            "sky_rad_to_deg",
            "sinf(",
            "cosf(",
            "tanf(",
            "atan2f(",
            "sqrtf(",
        ):
            assert forbidden not in body, f"{name} does trig of its own: {forbidden}"
        assert DOUBLE_TOKEN.search(body) is None, f"{name} reaches double precision"

    front = _function_body(code, "endpoint_in_front")
    assert "enu_dot(" in front, "endpoint_in_front does not take the forward dot product"
    assert "STARFIELD_CULL_FORWARD_EPSILON" in front, (
        "endpoint_in_front must cull on the same named band starfield_project_vector does"
    )
    horizon = _function_body(code, "endpoint_above_horizon")
    assert "->up" in horizon, "endpoint_above_horizon does not read the site-frame up component"


SEGMENT_KINDS = (
    "clean",
    "edge",
    "cull_start",
    "cull_end",
    "horizon_start",
    "horizon_end",
    "band_start",
    "band_end",
)

# Every segment case must sit clear of the two boundaries its rules compare against, so
# a comparison decides rather than a coin toss of float32 rounding: half a degree of
# separation from the 90-degree asymptote, half a degree of altitude from the horizon,
# and ten pixels from a guard-band edge.
SEG_SEPARATION_MARGIN_DEGREES = 0.4
SEG_ALTITUDE_MARGIN_DEGREES = 0.5
SEG_BAND_MARGIN_PX = 10.0


def _segment_endpoint_oracle(row: dict[str, object], which: str) -> tuple[float, float, float]:
    """The double-precision position and separation of one endpoint of a segment row."""
    x, y, _, separation = _oracle_projection(
        row["view_azimuth"],
        row["view_altitude"],
        row[f"{which}_azimuth"],
        row[f"{which}_altitude"],
    )
    return float(x), float(y), float(separation)


def test_the_segment_cases_cover_every_rule_at_both_endpoints(starfield_run: str) -> None:
    """The harness set is not vacuous: every rule of the whole-segment decision appears
    once at each endpoint, and every case is far enough from the boundary it tests."""
    rows = _segments(starfield_run)
    kinds = [row["kind"] for row in rows]
    for kind in SEGMENT_KINDS:
        assert kind in kinds, f"the harness runs no segment case of kind {kind}"

    for row in rows:
        for which in ("start", "end"):
            _, _, separation = _segment_endpoint_oracle(row, which)
            assert abs(separation - 90.0) >= SEG_SEPARATION_MARGIN_DEGREES, (
                f"segment case {row['index']} ({row['kind']}): the {which} endpoint is "
                f"{separation} degrees from the look direction, within "
                f"{SEG_SEPARATION_MARGIN_DEGREES} degrees of the cull boundary"
            )
            altitude = row[f"{which}_altitude"]
            assert altitude != 0.0 or row[f"{which}_up"] == 0.0, (
                f"segment case {row['index']} ({row['kind']}): the {which} endpoint is on the"
                f" horizon but starfield_unit_vector gave up={row[f'{which}_up']}"
            )
            if altitude != 0.0:
                assert abs(altitude) >= SEG_ALTITUDE_MARGIN_DEGREES, (
                    f"segment case {row['index']} ({row['kind']}): the {which} endpoint is at"
                    f" altitude {altitude}, within {SEG_ALTITUDE_MARGIN_DEGREES} degrees of"
                    " the horizon"
                )


def test_a_segment_is_drawable_only_when_both_endpoints_pass_the_rule(starfield_run: str) -> None:
    """Acceptance criterion, checked against the double oracle rather than against the
    C file: drawable exactly when both endpoints are in front of the view, both above the
    horizon, and both projected pairs inside the guard band."""
    rows = _segments(starfield_run)
    for row in rows:
        want = 1
        for which, band_key in (("start", "band_start"), ("end", "band_end")):
            x, y, separation = _segment_endpoint_oracle(row, which)
            in_front = separation < 90.0
            above_horizon = row[f"{which}_altitude"] > 0.0
            inside_band = _inside_guard_band(x, y)
            assert abs(_band_margin(x, y)) >= SEG_BAND_MARGIN_PX, (
                f"segment case {row['index']} ({row['kind']}): the {which} endpoint is at"
                f" ({x}, {y}), within {SEG_BAND_MARGIN_PX} px of a guard-band edge"
            )
            assert row[band_key] == int(inside_band), (
                f"segment case {row['index']} ({row['kind']}): the harness says the {which}"
                f" endpoint at ({row[f'{which}_x']}, {row[f'{which}_y']}) is"
                f" {'inside' if row[band_key] else 'outside'} the guard band, the oracle"
                f" position ({x}, {y}) is {'inside' if inside_band else 'outside'} it"
            )
            want = want and int(in_front and above_horizon and inside_band)

        assert row["want"] == want, (
            f"segment case {row['index']} ({row['kind']}): the harness reads the rule as"
            f" {row['want']}, the oracle positions and separations give {want}"
        )
        assert row["drawable"] == want, (
            f"segment case {row['index']} ({row['kind']}): starfield_project_segment_vector"
            f" answered drawable={row['drawable']}, the whole-segment rule gives"
            f" drawable={want}"
        )


def test_a_drawable_segment_keeps_the_pixels_of_its_two_endpoint_projections(
    starfield_run: str,
) -> None:
    """A drawable segment carries exactly what starfield_project_vector gave the two
    endpoints -- the same pixel a star at that direction is drawn on -- and those pixels
    are the oracle's within the band the cached path is already held to."""
    rows = [row for row in _segments(starfield_run) if row["drawable"]]
    assert rows, "no segment case came back drawable, so nothing was checked here"
    for row in rows:
        for which in ("start", "end"):
            oracle_x, oracle_y, _ = _segment_endpoint_oracle(row, which)
            printed_x = row[f"{which}_x"]
            printed_y = row[f"{which}_y"]
            drawn_x = row[f"drawn_{which}_x"]
            drawn_y = row[f"drawn_{which}_y"]
            for name, printed, oracle in (
                ("x", printed_x, oracle_x),
                ("y", printed_y, oracle_y),
            ):
                assert abs(printed - oracle) <= max(
                    PAIR_TOL_PX, TOL_OFF_SCREEN_REL * abs(oracle)
                ), (
                    f"segment case {row['index']} ({row['kind']}): the {which} endpoint's {name}"
                    f" is {printed}, the double oracle gives {oracle}"
                )
            assert abs(drawn_x - printed_x) <= 1e-5 and abs(drawn_y - printed_y) <= 1e-5, (
                f"segment case {row['index']} ({row['kind']}): the drawable segment carries"
                f" ({drawn_x}, {drawn_y}) for the {which} endpoint instead of the"
                f" ({printed_x}, {printed_y}) its projection gave it"
            )


def test_an_endpoint_past_the_screen_edge_keeps_the_segment_drawable(starfield_run: str) -> None:
    """The one thing that separates a segment from a star here: the 320x240 bounds are
    not part of the rule, so a stick figure runs off the edge instead of vanishing when
    one of its stars nears it (PRD N64P-5 "Whole-segment skipping")."""
    edge = [row for row in _segments(starfield_run) if row["kind"] == "edge"]
    assert edge, "the harness runs no segment case with an endpoint past the screen edge"
    for row in edge:
        off_screen = (
            row["start_x"] < 0.0
            or row["start_x"] > SCREEN_MAX_X
            or row["start_y"] < 0.0
            or row["start_y"] > SCREEN_MAX_Y
            or row["end_x"] < 0.0
            or row["end_x"] > SCREEN_MAX_X
            or row["end_y"] < 0.0
            or row["end_y"] > SCREEN_MAX_Y
        )
        assert off_screen, (
            f"segment case {row['index']}: both endpoints are inside the screen, so this case"
            " tests nothing about the edge"
        )
        assert row["drawable"] == 1, (
            f"segment case {row['index']}: an endpoint at ({row['start_x']}, {row['start_y']})"
            " is past the screen edge and the segment came back not drawable; the scissor"
            " clips the line, so this must stay drawable"
        )
        assert row["band_start"] == 1 and row["band_end"] == 1, (
            f"segment case {row['index']}: an endpoint past the edge also left the guard band"
            f" ({row['start_x']}, {row['start_y']}) / ({row['end_x']}, {row['end_y']})"
        )

    clean = [row for row in _segments(starfield_run) if row["kind"] == "clean"]
    assert clean, "the harness runs no clean segment case"
    for row in clean:
        assert row["drawable"] == 1, f"segment case {row['index']}: a clean segment is not drawable"
        for which in ("start", "end"):
            assert _inside_bounds(row[f"{which}_x"], row[f"{which}_y"]), (
                f"segment case {row['index']}: the clean case's {which} endpoint left the"
                f" screen at ({row[f'{which}_x']}, {row[f'{which}_y']})"
            )


def test_a_skipped_segment_leaves_no_coordinate_for_the_rasteriser(starfield_run: str) -> None:
    """Every rejected case names the endpoint and the rule that rejected it, and the
    rejected segment carries 0 in all four coordinates rather than the asymptote-sized
    number its projection produced (PRD N64P-5 "Whole-segment skipping")."""
    rows = [row for row in _segments(starfield_run) if row["drawable"] == 0]
    assert len(rows) >= 6, f"only {len(rows)} segment cases came back not drawable"
    for row in rows:
        kind = str(row["kind"])
        assert kind.endswith(("_start", "_end")), (
            f"segment case {row['index']}: the kind {kind} does not say which endpoint failed"
        )
        which = "start" if kind.endswith("_start") else "end"
        if kind.startswith("cull"):
            assert row[f"{which}_forward"] <= PAIR_CULL_FORWARD_EPSILON, (
                f"segment case {row['index']} ({kind}): the {which} endpoint's forward"
                f" component is {row[f'{which}_forward']}, so it is not the cull that skipped"
                " the segment"
            )
        elif kind.startswith("horizon"):
            assert row[f"{which}_up"] <= 0.0, (
                f"segment case {row['index']} ({kind}): the {which} endpoint's site-frame up"
                f" component is {row[f'{which}_up']}, so it is above the horizon"
            )
        elif kind.startswith("band"):
            band_key = "band_start" if which == "start" else "band_end"
            assert row[band_key] == 0, (
                f"segment case {row['index']} ({kind}): the {which} endpoint at"
                f" ({row[f'{which}_x']}, {row[f'{which}_y']}) is inside the guard band, so it"
                " is not the band that skipped the segment"
            )
        else:
            raise AssertionError(f"segment case {row['index']}: unknown rejection kind {kind}")

        for name in ("drawn_start_x", "drawn_start_y", "drawn_end_x", "drawn_end_y"):
            assert row[name] == 0.0, (
                f"segment case {row['index']} ({kind}): the skipped segment left"
                f" {row[name]} in {name}, where a caller could turn it into a fixed-point"
                " coordinate and draw it"
            )


# ---- the fixed B-V colour host oracle (starfield_bv_to_rgb) -----------------------------
#
# tests/c/render_main.c prints a fixed set of B-V colour cases as `bvcase` data rows.  The
# checks below compare those bytes against the double reference tests/test_render_harness_c.py
# already holds against src/render/starfield.c -- imported above rather than restated here, so
# a second Python oracle cannot drift from the first.  A change to the mapping fails both
# gates against the same reference.

RENDER_MAIN_C = ROOT / "tests" / "c" / "render_main.c"
# The src/sky/ units the render_main.c link reaches, the same list the Makefile's
# RENDER_HARNESS_SOURCES names: the projection's three plus the sun, moon and
# planets units the body placement rows call.
RENDER_LINK_SRCS = (
    ROOT / "src" / "sky" / "coords.c",
    ROOT / "src" / "sky" / "time.c",
    ROOT / "src" / "sky" / "observer.c",
    ROOT / "src" / "sky" / "sun.c",
    ROOT / "src" / "sky" / "moon.c",
    ROOT / "src" / "sky" / "planets.c",
)

# The fixed case names tests/c/render_main.c prints as bvcase rows.
BV_CASE_NAMES = ("blue_white", "orange_red", "bv_low", "bv_high", "clamp_low", "clamp_high",
                 "nan")
# The byte band a printed channel may sit from the double reference: the float32 of the
# compiled mapping (its powf and logf, its round-to-nearest) against the double reference.
# test_bv_oracle_channels_match_the_double_mapping also asserts the committed build agrees on
# every byte exactly (worst diff 0), so this is slack for the compiler, not slack for a mapping
# that is off -- moving the chroma boost a third of the way shifts the mid-range blues by
# tens of bytes, far outside it.
BV_ORACLE_BYTE_TOL = 1
# The channel ordering the fixed colour cases must clear, in bytes: a blue-white's blue above
# its red and green, an orange-red's red above its blue and green.
BV_HUE_ORDER_MIN = 1

BV_CASE_RE = re.compile(
    r"^bvcase name=(?P<name>[a-z_]+) bv=(?P<bv>nan|-?[0-9.]+) grey=(?P<grey>-?[0-9.]+)"
    r" r=(?P<r>\d+) g=(?P<g>\d+) b=(?P<b>\d+)$",
    re.MULTILINE,
)


def _bv_case_rows(run: str) -> dict[str, dict[str, object]]:
    """One entry per `bvcase name=...` data row, keyed by name: the colour index as a float
    (the NaN sentinel as float NaN), the grey it was asked for, and its channels as an
    (r, g, b) triple."""
    rows: dict[str, dict[str, object]] = {}
    for match in BV_CASE_RE.finditer(run):
        bv_text = match["bv"]
        rows[match["name"]] = {
            "name": match["name"],
            "bv": float("nan") if bv_text == "nan" else float(bv_text),
            "grey": float(match["grey"]),
            "rgb": (int(match["r"]), int(match["g"]), int(match["b"])),
        }
    assert sorted(rows) == sorted(BV_CASE_NAMES), (
        f"the render harness printed the B-V cases {sorted(rows)}, not the fixed set"
        f" {sorted(BV_CASE_NAMES)}"
    )
    return rows


@pytest.fixture(scope="session")
def bvcase_run(tmp_path_factory: pytest.TempPathFactory) -> str:
    """Build and run tests/c/render_main.c once per session in its own build directory and
    return its stdout.

    The fixture compiles the units `make test-c` links into build/c/render_harness --
    src/render/starfield.c, the src/sky/ units it reaches, and tests/c/render_main.c -- with
    the same flags, but into a binary named render_bv_oracle under a temporary directory, so
    it neither clobbers nor depends on the render gate's build/c/render_harness.  render_main.c
    takes no argv: it prints its fixed B-V cases (and its own PASS/FAIL checks) on stdout, and
    only exits 0 once those checks pass.

    The imported oracle is anchored to the compiled source here -- the packed B-V range and the
    chroma boost read back out of src/render/starfield.c -- so the byte comparison below is
    honest even when only this gate runs rather than the whole `make test`.
    """
    assert TINT_BOOST_MIN <= TINT_BOOST <= TINT_BOOST_MAX, (TINT_BOOST_MIN, TINT_BOOST,
                                                             TINT_BOOST_MAX)
    for value, define in ((TINT_BV_MIN, "STARFIELD_BV_MIN"), (TINT_BV_MAX, "STARFIELD_BV_MAX"),
                          (TINT_BOOST, "STARFIELD_CHROMA_BOOST"),
                          (TINT_BOOST_MIN, "STARFIELD_CHROMA_BOOST_MIN"),
                          (TINT_BOOST_MAX, "STARFIELD_CHROMA_BOOST_MAX")):
        compiled = _compiled_tint_define(define)
        assert compiled == value, f"{define} compiles as {compiled}, this gate says {value}"

    build = tmp_path_factory.mktemp("render_bv_oracle")
    objects = [build / f"{name}.o"
               for name in ("starfield", "coords", "time", "observer",
                            "sun", "moon", "planets", "render_main")]
    for source, object_file in zip((STARFIELD_C, *RENDER_LINK_SRCS, RENDER_MAIN_C), objects,
                                   strict=True):
        _compile(build, source, object_file)

    executable = build / "render_bv_oracle"
    link = subprocess.run(
        [_compiler(), *HOST_CFLAGS, "-o", str(executable), *[str(o) for o in objects], "-lm"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert link.returncode == 0, f"linking the B-V oracle harness failed:\n{link.stderr}"
    run = subprocess.run([str(executable)], capture_output=True, text=True, check=False,
                         cwd=ROOT)
    assert run.returncode == 0, (
        "the render harness's own checks failed, so its B-V rows cannot be trusted:"
        f"\n{run.stdout}\n{run.stderr}"
    )
    return run.stdout


def test_bv_oracle_channels_match_the_double_mapping(bvcase_run: str) -> None:
    """Every printed channel of every fixed B-V case, against the same mapping
    tests/test_render_harness_c.py holds against src/render/starfield.c.  Tolerance: each
    channel within BV_ORACLE_BYTE_TOL byte; the committed build is additionally asserted to
    agree on every byte exactly (worst diff 0), so the band is only float-vs-double slack."""
    rows = _bv_case_rows(bvcase_run)
    worst = 0
    for name in BV_CASE_NAMES:
        row = rows[name]
        want = _tint_reference(row["bv"], row["grey"])
        diff = _byte_diff(want, row["rgb"])  # tolerance BV_ORACLE_BYTE_TOL byte per channel
        worst = max(worst, diff)
        assert diff <= BV_ORACLE_BYTE_TOL, (
            f"{name} (bv={row['bv']}, grey={row['grey']}) printed {row['rgb']}, the double"
            f" mapping says {want}, tolerance {BV_ORACLE_BYTE_TOL} byte"
        )
    assert worst == 0, f"the compiled float mapping drifted {worst} byte from the double one"


def test_bv_oracle_nan_maps_to_white_with_no_nan_channel(bvcase_run: str) -> None:
    """The NaN colour index -- the packed sentinel for a star BSC5 gives no B-V for -- maps to
    grey at grey 255, i.e. white: three equal channels, none NaN and none outside [0, 255].
    Tolerance: exact byte equality (0)."""
    row = _bv_case_rows(bvcase_run)["nan"]
    grey, rgb = row["grey"], row["rgb"]
    assert row["bv"] != row["bv"], f"the nan case is not a NaN colour index: {row['bv']}"
    assert grey == TINT_CHANNEL_MAX, grey
    assert rgb == (255, 255, 255), rgb  # tolerance 0 byte: NaN at grey 255 gives white
    for byte in rgb:  # tolerance 0: a plain 8-bit byte, never a NaN channel
        assert TINT_CHANNEL_MIN <= byte <= TINT_CHANNEL_MAX, rgb


def test_bv_oracle_blue_white_and_orange_red_hue_order(bvcase_run: str) -> None:
    """A finite blue-white (B-V -0.4) has its blue channel above its red and green; a finite
    orange-red (B-V 2.0) has its red above its blue and green -- the two colours the tint is
    there to make.  Tolerance: each ordering must clear by at least BV_HUE_ORDER_MIN byte."""
    rows = _bv_case_rows(bvcase_run)
    cold = rows["blue_white"]["rgb"]
    assert cold[2] - cold[0] >= BV_HUE_ORDER_MIN, cold  # blue above red
    assert cold[2] - cold[1] >= BV_HUE_ORDER_MIN, cold  # blue above green
    warm = rows["orange_red"]["rgb"]
    assert warm[0] - warm[2] >= BV_HUE_ORDER_MIN, warm  # red above blue
    assert warm[0] - warm[1] >= BV_HUE_ORDER_MIN, warm  # red above green


def test_bv_oracle_out_of_range_clamps_to_the_nearest_end(bvcase_run: str) -> None:
    """A colour index past either end of the packed B-V range takes the colour of the end it is
    past, byte for byte -- the clamp rule the magnitude scale already follows.  Tolerance:
    exact byte equality (0), against the in-range endpoint row and against the double reference
    evaluated at the endpoint."""
    rows = _bv_case_rows(bvcase_run)
    grey = rows["clamp_low"]["grey"]
    assert rows["clamp_low"]["rgb"] == rows["bv_low"]["rgb"], (rows["clamp_low"],
                                                                rows["bv_low"])
    assert rows["clamp_high"]["rgb"] == rows["bv_high"]["rgb"], (rows["clamp_high"],
                                                                  rows["bv_high"])
    assert rows["clamp_low"]["rgb"] == _tint_reference(TINT_BV_MIN, grey), rows["clamp_low"]
    assert rows["clamp_high"]["rgb"] == _tint_reference(TINT_BV_MAX, grey), rows["clamp_high"]


def test_bv_oracle_boost_is_monotonic_and_in_range_at_both_limits(bvcase_run: str) -> None:
    """The saturation boost swept across its documented limits in the double reference, at each
    fixed colour the harness printed (the compiled entry point holds its boost to the single
    STARFIELD_CHROMA_BOOST the fixture read back).  At every boost, including both limits,
    every channel sits within [0, 255] (tolerance 0), and the colour's chroma spread never
    shrinks as the boost grows -- monotonic in boost strength within BV_ORACLE_BYTE_TOL byte.
    The sweep is anchored to the build: at the compiled boost the reference must reproduce the
    printed row exactly (tolerance 0 byte)."""
    rows = _bv_case_rows(bvcase_run)
    for name in ("blue_white", "orange_red"):
        bv, grey, printed = rows[name]["bv"], rows[name]["grey"], rows[name]["rgb"]
        assert _tint_reference(bv, grey, boost=TINT_BOOST) == printed, (name, printed)
        previous_spread = -1.0
        for boost in (TINT_BOOST_MIN, 1.1, 1.2, 1.3, 1.4, TINT_BOOST_MAX):
            rgb = _tint_reference(bv, grey, boost=boost)
            for byte in rgb:  # tolerance 0: within [0, 255] at each boost, incl. both limits
                assert TINT_CHANNEL_MIN <= byte <= TINT_CHANNEL_MAX, (name, boost, rgb)
            spread = max(rgb) - min(rgb)
            assert spread >= previous_spread - BV_ORACLE_BYTE_TOL, (name, boost, spread,
                                                                    previous_spread)
            previous_spread = spread


# ---- cross-colour luma order (starfield_luma_order_pass) --------------------------------
#
# tests/c/render_main.c builds a draw array the way rom/main.c builds its draw table --
# magnitudes over the packed range, each star coloured by a cycle over the packed B-V range
# at the grey the magnitude layer gave it -- and prints every record as a `lumaorder` data
# row with the channels starfield_bv_to_rgb wrote and the channels the pass left.  The
# checks below replay the pass in double over the same records, with the tint itself read
# from the reference tests/test_render_harness_c.py already holds (imported above, not
# restated), so the ordering guarantee is measured against an independent implementation and
# against the same tint the render gate measures.

LUMA_ORDER_SWEEP_COUNT = 27
LUMA_ORDER_SWEEP_STEP = 0.25
# The colour cycle tests/c/render_main.c walks the magnitude sweep with: both ends of the
# packed B-V range, the near-neutral point, both saturating warm colours and two in-between
# colours, so that adjacent records are almost always different colours.
LUMA_ORDER_SWEEP_BVS = (-0.4, 0.47, 1.5, 2.0, 4.0, -0.2, 0.1, 1.0, 2.5, 3.86)
# The grey ramp of the magnitude layer, restated from rom/main.c's grey_level and
# STARS_GREY_MIN / STARS_GREY_MAX.
LUMA_ORDER_GREY_MIN = 96
LUMA_ORDER_GREY_MAX = 255
LUMA_ORDER_ORDERED_GREYS = (132, 126, 120, 114, 108, 102)
LUMA_ORDER_ORDERED_BVS = (-0.4, 0.47, 1.5, 2.0, 4.0, -0.2)
LUMA_ORDER_SINGLE_GREY = 240
LUMA_ORDER_SINGLE_BV = 2.5
LUMA_ORDER_BLUE_GREY = 255
LUMA_ORDER_BLUE_BV = -0.4
LUMA_ORDER_NEIGHBOUR_GREY = 248
LUMA_ORDER_NEIGHBOUR_BV = 0.47
# Three records of one grey, at B-V values a twentieth of a colour index apart: each neighbour
# pair sits inside the rounding band, so the outer pair is the one that shows what a
# neighbour-only repair misses (finding 2 of docs/reviews/N64P-10-final-review.md).
LUMA_ORDER_CHAIN_GREY = 250
LUMA_ORDER_CHAIN_BVS = (1.65, 1.6, 1.55)
# The pass's own bounds, asserted against the source below rather than trusted: the rounding
# band a pair of lumas may sit in, the factor each repair step after the first shrinks the
# chroma by, and how many such steps the pass spends.
LUMA_ORDER_TOLERANCE = 1.0
LUMA_ORDER_SCALE_STEP = 0.5
LUMA_ORDER_SCALE_STEPS = 9
# The byte band a printed repaired channel may sit from the double reference: the float32
# ladder of the compiled pass against the double one, and the rounding of a channel whose
# repaired value sits near a half.  The gate additionally asserts the committed build agrees
# on every byte of every row exactly (worst diff 0), so this is slack for the compiler.
LUMA_ORDER_BYTE_TOL = 1
# The band two printed lumas may differ by before this gate calls it a rise: they are
# float32 values printed to six decimals, so 1e-3 is far above the print and float32 error
# and far below the half-channel a byte rounding move costs.
LUMA_ORDER_LUMA_TOL = 1e-3
# How many records of the committed sweep the pass has to nudge for the sweep to be a
# witness at all: below this the ordering checks would be passing on a sweep with nothing to
# order.  The committed build nudges 6 of 27.
LUMA_ORDER_NUDGED_MIN = 3

LUMA_ORDER_RE = re.compile(
    r"^lumaorder kind=(?P<kind>[a-z_]+) case=(?P<case>\d+) vmag=(?P<vmag>-?[0-9.]+)"
    r" bv=(?P<bv>-?[0-9.]+) size=(?P<size>-?[0-9.]+) grey=(?P<grey>\d+)"
    r" before=(?P<before_r>\d+),(?P<before_g>\d+),(?P<before_b>\d+)"
    r" after=(?P<after_r>\d+),(?P<after_g>\d+),(?P<after_b>\d+)"
    r" luma_before=(?P<luma_before>-?[0-9.]+) luma_after=(?P<luma_after>-?[0-9.]+)$",
    re.MULTILINE,
)


def _luma_order_rows(run: str) -> dict[str, list[dict[str, object]]]:
    """Every `lumaorder` data row, grouped by kind and in printed order: the magnitude, the
    colour index and the point size that record was built from, its grey, the channels it was
    handed, the channels the pass left, and the Rec. 601 luma of each as the harness printed
    it."""
    rows: dict[str, list[dict[str, object]]] = {}
    for match in LUMA_ORDER_RE.finditer(run):
        rows.setdefault(match["kind"], []).append({
            "case": int(match["case"]),
            "vmag": float(match["vmag"]),
            "bv": float(match["bv"]),
            "size": float(match["size"]),
            "grey": int(match["grey"]),
            "before": (int(match["before_r"]), int(match["before_g"]), int(match["before_b"])),
            "after": (int(match["after_r"]), int(match["after_g"]), int(match["after_b"])),
            "luma_before": float(match["luma_before"]),
            "luma_after": float(match["luma_after"]),
        })
    for kind, count in (("sweep", LUMA_ORDER_SWEEP_COUNT), ("ordered", 6), ("single", 1),
                        ("blue", 1), ("neighbour", 1), ("chain", len(LUMA_ORDER_CHAIN_BVS))):
        assert len(rows.get(kind, [])) == count, (
            f"the render harness printed {len(rows.get(kind, []))} lumaorder rows of kind"
            f" {kind!r}, {count} expected"
        )
    return rows


def _luma_order_groups(
    rows: dict[str, list[dict[str, object]]],
) -> dict[str, list[dict[str, object]]]:
    """The arrays the harness ran the pass over, keyed by array.  The clamped-blue array is two
    records printed under the kinds `blue` and `neighbour` -- labelled by the role each one
    plays in the required case, not by the array they were passed to the pass in -- so they are
    re-joined here before the pass is replayed over them."""
    return {
        "sweep": rows["sweep"],
        "ordered": rows["ordered"],
        "single": rows["single"],
        "blue_pair": [*rows["blue"], *rows["neighbour"]],
        "chain": rows["chain"],
    }


def _luma_order_grey(size: float) -> int:
    """rom/main.c's grey_level of a point size: the fraction of the [1, 3] px range the size
    sits at, taken as a fraction of the [96, 255] grey ramp and truncated to a byte."""
    fraction = min(max((size - SIZE_MIN_PX) * 0.5, 0.0), 1.0)
    return int(LUMA_ORDER_GREY_MIN + fraction * float(LUMA_ORDER_GREY_MAX - LUMA_ORDER_GREY_MIN))


def _luma_order_channel(value: float) -> int:
    """The byte a channel value lands on: clamped onto [0, 255] and rounded to nearest, the
    way src/render/starfield.c's starfield_channel_byte rounds one."""
    return int(min(max(value, 0.0), 255.0) + 0.5)


def _luma_order_repair(grey: int, rgb: tuple[int, int, int],
                       settled_luma: float) -> tuple[int, int, int]:
    """One record, repaired against the brightest luma already settled among its fainter
    records, in double: the chroma deviation of each channel scaled toward the grey until the
    record reaches that luma, the chroma scale solved for it first and then halved, and the
    untinted grey as the ceiling a repair can reach.  A record inside LUMA_ORDER_TOLERANCE of
    that luma, or one already at or above its own grey, is returned untouched."""
    ceiling = float(grey)
    luma = _tint_luma(rgb)
    if luma + LUMA_ORDER_TOLERANCE >= settled_luma or luma >= ceiling:
        return rgb

    scale = (settled_luma - ceiling) / (luma - ceiling)
    if scale <= 0.0:
        return (grey, grey, grey)
    scale = min(scale, 1.0)

    for _ in range(LUMA_ORDER_SCALE_STEPS):
        tinted = tuple(_luma_order_channel(ceiling + scale * (float(c) - ceiling)) for c in rgb)
        if _tint_luma(tinted) >= settled_luma:
            return tinted
        scale *= LUMA_ORDER_SCALE_STEP
    return (grey, grey, grey)


def _luma_order_reference(records: list[dict[str, object]]) -> list[tuple[int, int, int]]:
    """The whole array, repaired the way starfield_luma_order_pass repairs it: walked from its
    faintest record back to its brightest, each record against the brightest luma of the records
    the walk has already settled -- the fainter ones, which is what makes the guarantee hold for
    every pair of the array rather than for neighbours only.  In double, from the same tint
    reference the render gate compares the tint against."""
    repaired = [tuple(int(c) for c in record["before"]) for record in records]  # type: ignore[arg-type]
    lumas = [_tint_luma(rgb) for rgb in repaired]
    settled = lumas[-1]
    for i in range(len(records) - 2, -1, -1):
        repaired[i] = _luma_order_repair(int(records[i]["grey"]), repaired[i], settled)
        lumas[i] = _tint_luma(repaired[i])
        settled = max(settled, lumas[i])
    return repaired


def _luma_order_chroma(grey: int, rgb: tuple[int, int, int]) -> int:
    """The size of a record's chroma: how far its furthest channel sits from its grey."""
    return max(abs(int(c) - grey) for c in rgb)


def test_luma_order_rows_match_the_double_pass(bvcase_run: str) -> None:
    """Every repaired channel of every `lumaorder` row, against the double pass replayed over
    the records the harness says it was handed.  Tolerance: LUMA_ORDER_BYTE_TOL byte per
    channel -- the float32 ladder of the compiled repair against the double one; the committed
    build is additionally asserted to agree on every byte of every row exactly (worst diff 0),
    so the band is slack for the compiler, not for a pass that is off."""
    rows = _luma_order_rows(bvcase_run)
    worst = 0
    for name, group in _luma_order_groups(rows).items():
        want = _luma_order_reference(group)
        for record, expected in zip(group, want, strict=True):
            diff = _byte_diff(expected, record["after"])  # tolerance LUMA_ORDER_BYTE_TOL byte
            worst = max(worst, diff)
            assert diff <= LUMA_ORDER_BYTE_TOL, (
                f"array={name} case={record['case']} (grey={record['grey']},"
                f" before={record['before']}) came out {record['after']}, the double pass says"
                f" {expected}, tolerance {LUMA_ORDER_BYTE_TOL} byte"
            )
    assert worst == 0, f"the compiled pass drifted {worst} byte from the double one"


def test_luma_order_luma_never_rises_from_a_brighter_record_to_its_fainter_neighbour(
    bvcase_run: str,
) -> None:
    """Acceptance criterion, on the committed sweep: walking the array from its brightest
    record to its faintest, no record's Rec. 601 luma sits above the luma of the fainter
    neighbour it was handed (tolerance LUMA_ORDER_LUMA_TOL).  The sweep must also show a real
    inversion before the pass -- the same pairs measured on the channels starfield_bv_to_rgb
    wrote -- or these rows would be a sweep with nothing to order."""
    sweep = _luma_order_rows(bvcase_run)["sweep"]
    inversions = [
        (a["case"], b["case"], a["luma_before"], b["luma_before"])
        for a, b in itertools.pairwise(sweep)
        if b["luma_before"] > a["luma_before"] + LUMA_ORDER_LUMA_TOL
    ]
    assert len(inversions) >= 1, (
        f"the sweep {[(r['case'], r['luma_before']) for r in sweep]} crossed no pair before"
        " the pass, so the pass is not being measured on it"
    )
    for brighter, fainter in itertools.pairwise(sweep):
        assert fainter["luma_after"] <= brighter["luma_after"] + LUMA_ORDER_LUMA_TOL, (
            f"case={brighter['case']} (luma {brighter['luma_after']}) is followed by"
            f" case={fainter['case']} (luma {fainter['luma_after']}): luma rose from a brighter"
            f" record to its fainter neighbour, tolerance {LUMA_ORDER_LUMA_TOL}"
        )


def test_luma_order_size_order_and_luma_order_agree_along_the_sweep(
    bvcase_run: str,
) -> None:
    """Acceptance criterion, the ordering half of it: the point sizes the magnitude layer
    handed the sweep never rise along it (tolerance 0 -- the pass must not touch them), and
    every pair the sweep holds has the brighter record -- the one with the larger point size
    and the larger grey -- at the larger luma, so ordering by luma and ordering by point size
    say the same thing about the array."""
    sweep = _luma_order_rows(bvcase_run)["sweep"]
    for record in sweep:
        assert record["grey"] == _luma_order_grey(record["size"]), (
            f"case={record['case']} carries grey {record['grey']} at size {record['size']},"
            f" the magnitude layer's ramp says {_luma_order_grey(record['size'])}"
        )
    for brighter, fainter in itertools.pairwise(sweep):
        assert brighter["size"] >= fainter["size"], (
            f"case={brighter['case']} (size {brighter['size']}) is followed by case"
            f"={fainter['case']} (size {fainter['size']}): the pass moved a point size"
        )
        assert brighter["grey"] >= fainter["grey"], (
            f"case={brighter['case']} (grey {brighter['grey']}) is followed by case"
            f"={fainter['case']} (grey {fainter['grey']}): the array is not sorted by"
            " brightness"
        )
        assert brighter["luma_after"] >= fainter["luma_after"] - LUMA_ORDER_LUMA_TOL, (
            f"case={brighter['case']} (size {brighter['size']}, luma {brighter['luma_after']})"
            f" and case={fainter['case']} (size {fainter['size']}, luma"
            f" {fainter['luma_after']}) order differently by size and by luma, tolerance"
            f" {LUMA_ORDER_LUMA_TOL}"
        )


def test_luma_order_clamped_blue_white_record_is_nudged_over_its_fainter_neighbour(
    bvcase_run: str,
) -> None:
    """The required case: a blue-white record whose channels starfield_bv_to_rgb clamped at
    255, in front of a fainter neighbour with a higher luma than its own.  Before the pass the
    pair is inverted by more than LUMA_ORDER_LUMA_TOL; after it the blue record's luma is not
    below the neighbour's (tolerance LUMA_ORDER_LUMA_TOL), the blue record moved, its channels
    only ever moved up toward its grey, its chroma shrank, and the neighbour is byte for byte
    untouched.  The double reference must reproduce the bytes the build printed exactly."""
    rows = _luma_order_rows(bvcase_run)
    blue, neighbour = rows["blue"][0], rows["neighbour"][0]
    grey = int(blue["grey"])
    assert grey == LUMA_ORDER_BLUE_GREY, blue
    assert max(blue["before"]) == LUMA_ORDER_GREY_MAX, (
        f"the record this test is about is not clamped: {blue['before']} at grey {grey}"
    )
    assert blue["luma_before"] < neighbour["luma_before"] - LUMA_ORDER_LUMA_TOL, (
        f"blue {blue['before']} (luma {blue['luma_before']}) is not under neighbour"
        f" {neighbour['before']} (luma {neighbour['luma_before']}), so nothing had to be"
        " nudged"
    )
    assert blue["after"] != blue["before"], (
        f"the clamped blue record {blue['before']} came out unchanged at grey {grey}"
    )
    assert blue["luma_after"] >= neighbour["luma_after"] - LUMA_ORDER_LUMA_TOL, (
        f"blue {blue['after']} (luma {blue['luma_after']}) still sits under neighbour"
        f" {neighbour['after']} (luma {neighbour['luma_after']}),"
        f" tolerance {LUMA_ORDER_LUMA_TOL}"
    )
    for start, moved in zip(blue["before"], blue["after"], strict=True):
        assert start <= moved <= grey, (
            f"channel {start} moved to {moved}, away from or past its grey {grey}"
        )
    assert _luma_order_chroma(grey, blue["after"]) < _luma_order_chroma(grey, blue["before"])
    assert blue["luma_after"] <= float(grey) + LUMA_ORDER_LUMA_TOL, blue
    assert neighbour["after"] == neighbour["before"], neighbour
    assert _luma_order_reference([blue, neighbour]) == [blue["after"], neighbour["after"]]


def test_luma_order_one_grey_chain_is_a_pair_of_neighbour_dips_that_accumulates(
    bvcase_run: str,
) -> None:
    """The witness finding 2 of docs/reviews/N64P-10-final-review.md is about, held to its
    shape: three records of one grey, each neighbour pair of them dipping by less than
    LUMA_ORDER_TOLERANCE (so a repair that looks only at the immediate fainter neighbour is
    never asked to run), while the brightest and faintest of the three are more than
    LUMA_ORDER_TOLERANCE the wrong way round.  The star section of README and
    docs/specs/N64P-10-prd.yaml "Brightness ordering" both speak about *any* two stars, so an
    array like this one is the case the guarantee has to cover."""
    chain = _luma_order_groups(_luma_order_rows(bvcase_run))["chain"]
    assert [round(record["bv"], 2) for record in chain] == list(LUMA_ORDER_CHAIN_BVS), chain
    for record in chain:
        assert record["grey"] == LUMA_ORDER_CHAIN_GREY, record
    for brighter, fainter in itertools.pairwise(chain):
        rise = fainter["luma_before"] - brighter["luma_before"]
        assert LUMA_ORDER_LUMA_TOL < rise < LUMA_ORDER_TOLERANCE, (
            f"chain pair case={brighter['case']} (luma {brighter['luma_before']}) -> case"
            f"={fainter['case']} (luma {fainter['luma_before']}) rises {rise}, which is not a"
            f" dip inside the {LUMA_ORDER_TOLERANCE} neighbour band"
        )
    outer = chain[-1]["luma_before"] - chain[0]["luma_before"]
    assert outer > LUMA_ORDER_TOLERANCE, (
        f"the chain's outer pair (case={chain[0]['case']} luma {chain[0]['luma_before']},"
        f" case={chain[-1]['case']} luma {chain[-1]['luma_before']}) rises only {outer}, so the"
        " array says nothing about accumulation"
    )


def test_luma_order_no_brighter_record_is_dimmer_than_any_fainter_record_by_a_lsb_or_more(
    bvcase_run: str,
) -> None:
    """docs/specs/N64P-10-prd.yaml "Brightness ordering" is a statement about any two stars,
    not only about neighbours, and the pass's guarantee has to be strong enough to hold for
    every pair of an array: for each array the harness walks and every pair (i, j) with i before
    j, the brighter record's Rec. 601 luma after the pass sits within LUMA_ORDER_TOLERANCE of
    the fainter one's (plus LUMA_ORDER_LUMA_TOL, the slack of a float32 print).  A repair
    measured only against the immediate neighbour lets a run of neighbour-band dips add up
    along the array, which is what the one-grey chain is here to catch."""
    groups = _luma_order_groups(_luma_order_rows(bvcase_run))
    for name, group in groups.items():
        for i, brighter in enumerate(group):
            for fainter in group[i + 1:]:
                assert fainter["luma_after"] <= brighter["luma_after"] + (
                    LUMA_ORDER_TOLERANCE + LUMA_ORDER_LUMA_TOL
                ), (
                    f"array={name}: case={brighter['case']} (grey {brighter['grey']}, luma"
                    f" {brighter['luma_after']}) is the brighter of the pair case={fainter['case']}"
                    f" (grey {fainter['grey']}, luma {fainter['luma_after']}), which is dimmer by"
                    f" {round(fainter['luma_after'] - brighter['luma_after'], 6)} -- more than"
                    f" the {LUMA_ORDER_TOLERANCE} rounding band the PRD allows"
                )


def test_luma_order_a_repaired_record_keeps_its_grey_and_only_moves_its_channels_toward_it(
    bvcase_run: str,
) -> None:
    """Acceptance criterion, the repair half of it: across the sweep, the clamped-blue pair and
    the one-grey chain, every record the pass moved kept its grey, moved each channel only
    between where it was and the grey (never past it, never away from it), shrank its chroma by
    at least one byte, raised its luma by more than LUMA_ORDER_LUMA_TOL, and stayed at or under
    its grey in luma (tolerance LUMA_ORDER_LUMA_TOL).  At least LUMA_ORDER_NUDGED_MIN records
    must move, or the sweep is not a witness to the repair."""
    rows = _luma_order_rows(bvcase_run)
    nudged = 0
    for kind in ("sweep", "ordered", "single", "blue", "neighbour", "chain"):
        for record in rows[kind]:
            grey = int(record["grey"])
            before, after = record["before"], record["after"]  # type: ignore[assignment]
            if before == after:
                continue
            nudged += 1
            for start, moved in zip(before, after, strict=True):
                assert min(start, grey) <= moved <= max(start, grey), (
                    f"kind={kind} case={record['case']}: channel {start} moved to {moved},"
                    f" away from or past its grey {grey}"
                )
                assert 0 <= moved <= 255, (kind, record["case"], before, after)
            shrunk = _luma_order_chroma(grey, before) - _luma_order_chroma(grey, after)
            assert shrunk >= 1, (
                f"kind={kind} case={record['case']}: chroma {before} -> {after} at grey {grey}"
                f" shrank by {shrunk} byte, at least 1 required"
            )
            assert record["luma_after"] > record["luma_before"] + LUMA_ORDER_LUMA_TOL, (
                kind, record["case"], before, after, record["luma_before"], record["luma_after"]
            )
            assert record["luma_after"] <= float(grey) + LUMA_ORDER_LUMA_TOL, (
                kind, record["case"], after, grey, record["luma_after"]
            )
    assert nudged >= LUMA_ORDER_NUDGED_MIN, (
        f"the committed arrays moved {nudged} record(s); the ordering checks would be passing"
        f" on {LUMA_ORDER_SWEEP_COUNT} records with nothing to repair"
    )


def test_luma_order_records_that_need_no_repair_come_out_byte_for_byte_unchanged(
    bvcase_run: str,
) -> None:
    """The already-ordered arrays -- the six-record tail of the sweep and the single record --
    and every sweep record whose pair was already ordered: each comes out byte for byte as it
    went in (tolerance 0), the double pass leaves them where it found them, and each
    already-ordered array's lumas were already non-rising before the pass, so the pass is not
    being credited with work there."""
    rows = _luma_order_rows(bvcase_run)
    for kind in ("ordered", "single"):
        group = rows[kind]
        want = _luma_order_reference(group)
        for record, expected in zip(group, want, strict=True):
            assert record["before"] == record["after"] == expected, (kind, record)
        for brighter, fainter in itertools.pairwise(group):
            assert fainter["luma_before"] <= brighter["luma_before"] + LUMA_ORDER_LUMA_TOL, (
                f"kind={kind} is not an already-ordered array: case={brighter['case']}"
                f" (luma {brighter['luma_before']}) is followed by case={fainter['case']}"
                f" (luma {fainter['luma_before']})"
            )
    sweep = rows["sweep"]
    want = _luma_order_reference(sweep)
    untouched = 0
    for record, expected in zip(sweep, want, strict=True):
        if record["before"] == record["after"]:
            untouched += 1
            assert expected == record["before"], (record["case"], record["before"], expected)
    assert untouched >= 1, "every record of the sweep moved, so nothing shows an untouched one"


def test_luma_order_record_type_and_bounds_are_the_ones_the_render_layer_declares() -> None:
    """Acceptance criterion, the API half of it: src/render/starfield.h declares the record the
    pass is handed (grey plus the three channels), the pass itself, and the rounding band it
    works in as a float32 literal; src/render/starfield.c holds the chroma ladder the repair
    walks.  Every bound is read back out of the source and compared with the constants this
    gate's double reference runs on, so the reference cannot be checking a pass the build does
    not implement."""
    header = STARFIELD_H.read_text(encoding="utf-8")
    source = STARFIELD_C.read_text(encoding="utf-8")

    for name in ("struct star_colour_record", "starfield_luma_order_pass",
                 "STARFIELD_LUMA_ORDER_TOLERANCE"):
        assert name in header, f"src/render/starfield.h declares no {name}"
    struct = re.search(r"struct star_colour_record \{([^}]*)\}", header, re.S)
    assert struct is not None, "src/render/starfield.h has no struct star_colour_record body"
    for field in ("grey", "rgb"):
        assert field in struct.group(1), f"struct star_colour_record has no {field} field"
    assert "rgb[3]" in struct.group(1), "struct star_colour_record's rgb is not three channels"

    declaration = re.sub(r"\s+", " ", header)
    assert "void starfield_luma_order_pass(size_t count, struct star_colour_record *records);" in (
        declaration
    ), "src/render/starfield.h does not declare starfield_luma_order_pass(size_t, records)"

    tolerance = re.search(r"^#define STARFIELD_LUMA_ORDER_TOLERANCE \((-?[0-9.]+)f\)$",
                          header, re.MULTILINE)
    assert tolerance is not None, (
        "STARFIELD_LUMA_ORDER_TOLERANCE is not a float literal in src/render/starfield.h"
    )
    assert float(tolerance[1]) == LUMA_ORDER_TOLERANCE, (
        f"STARFIELD_LUMA_ORDER_TOLERANCE is {tolerance[1]}, this gate runs on"
        f" {LUMA_ORDER_TOLERANCE}"
    )
    assert _compiled_tint_define("STARFIELD_LUMA_ORDER_SCALE_STEP") == LUMA_ORDER_SCALE_STEP, (
        "STARFIELD_LUMA_ORDER_SCALE_STEP is not the chroma shrink this reference halves by"
    )
    steps = re.search(r"^#define STARFIELD_LUMA_ORDER_SCALE_STEPS (\d+)$", source, re.MULTILINE)
    assert steps is not None, "STARFIELD_LUMA_ORDER_SCALE_STEPS is not an integer #define"
    assert int(steps[1]) == LUMA_ORDER_SCALE_STEPS, (
        f"STARFIELD_LUMA_ORDER_SCALE_STEPS is {steps[1]}, this reference walks"
        f" {LUMA_ORDER_SCALE_STEPS} steps"
    )


# ---- the tint under the flags the console build compiles it with --------------------
#
# rom/Makefile states that n64.mk compiles every ROM object with -ffast-math, whose
# -ffinite-math-only tells the compiler that no NaN and no infinity exists anywhere in
# the program.  A NaN guard written as the self comparison `bv != bv` is then answered
# "no": the packed blank-B-V sentinel of docs/specs/N64P-10-prd.yaml's data_model runs
# the colour fits, the byte conversion is handed a NaN, and the ROM takes a floating
# point exception inside its first draw_precompute -- a black, garbage-filled screen,
# which is exactly the failure that PRD's error_handling_rules ("NaN or missing bv: emit
# white (no crash, no garbage channel)") exists to prevent.
#
# The host harness of `make test-c` is compiled with HOST_CFLAGS and cannot see this: it
# is the ROM's flags that break the guard.  So the gate below compiles the very file the
# ROM compiles with those flags and holds its answers to the same double reference the
# default-flags harness is held to.

FAST_MATH_CFLAGS = (*HOST_CFLAGS, "-ffast-math")

#: The band on a fast-math channel against the double reference, in bytes per channel:
#: the same float-vs-double slack BV_ORACLE_BYTE_TOL gives the default-flags build, which
#: is what the sweep of the whole packed B-V range against the compiled mapping measures
#: on both builds (worst byte 0, so this is slack for the compiler rather than for the
#: mapping).  -ffast-math is also allowed to reassociate the polynomial of the colour fit;
#: the sweep says the float32 answer of that polynomial does not move at all on this range.
FAST_TINT_BYTE_TOL = BV_ORACLE_BYTE_TOL

#: The grey levels the fast-math build is asked for: the two ends of rom/main.c's grey
#: ramp and a level in the middle of it.
FAST_TINT_GREYS = (96.0, 200.0, 255.0)

#: The colour indices asked for: the NaN sentinel, the two infinities the packer does not
#: emit but the header documents as taking the end it is past, both ends of the packed
#: B-V range, a near-neutral index, and an index past the far end.
FAST_TINT_BVS = (float("nan"), float("inf"), float("-inf"), -0.4, 0.0, 0.47, 1.5, 3.86, 4.0,
                 10.0)

FAST_TINT_RE = re.compile(
    r"^fast case=(\d+) bv=(\S+) grey=([0-9.]+) r=(\d+) g=(\d+) b=(\d+)$", re.MULTILINE
)

FAST_TINT_MAIN_C = """
#include <math.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>

#include "src/render/starfield.h"

int main(void)
{
    static const float bvs[] = {NAN, INFINITY, -INFINITY, -0.4f, 0.0f, 0.47f, 1.5f, 3.86f,
                                4.0f, 10.0f};
    static const float greys[] = {96.0f, 200.0f, 255.0f};
    uint8_t rgb[3];

    for (size_t i = 0; i < sizeof(bvs) / sizeof(bvs[0]); ++i) {
        for (size_t g = 0; g < sizeof(greys) / sizeof(greys[0]); ++g) {
            starfield_bv_to_rgb(bvs[i], greys[g], rgb);
            printf("fast case=%zu bv=%.6f grey=%.1f r=%u g=%u b=%u\\n", i, bvs[i], greys[g],
                   (unsigned)rgb[0], (unsigned)rgb[1], (unsigned)rgb[2]);
        }
    }

    return 0;
}
"""


def _fast_math_tint_run(build: Path) -> str:
    """src/render/starfield.c compiled with the ROM's own -ffast-math and run on the
    fixed colour set above: the stdout of the harness, or an assertion naming the crash."""
    build.mkdir(parents=True, exist_ok=True)
    main_c = build / "fast_tint_main.c"
    main_c.write_text(FAST_TINT_MAIN_C, encoding="utf-8")

    objects = []
    for source in (STARFIELD_C, *RENDER_LINK_SRCS, main_c):
        object_path = build / f"{source.stem}.o"
        completed = subprocess.run(
            [_compiler(), *FAST_MATH_CFLAGS, "-I", str(ROOT), "-c", str(source),
             "-o", str(object_path)],
            capture_output=True,
            text=True,
            check=False,
        )
        assert completed.returncode == 0, (
            f"{source.relative_to(ROOT)} does not compile with the console's -ffast-math:"
            f"\n{completed.stdout}{completed.stderr}"
        )
        objects.append(object_path)

    executable = build / "fast_tint_harness"
    link = subprocess.run(
        [_compiler(), *FAST_MATH_CFLAGS, "-o", str(executable), *[str(o) for o in objects],
         "-lm"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert link.returncode == 0, f"linking the fast-math tint harness failed:\n{link.stderr}"

    run = subprocess.run([str(executable)], capture_output=True, text=True, check=False,
                         cwd=ROOT)
    assert run.returncode == 0, (
        f"the tint crashed when it is compiled the way the ROM compiles it (exit "
        f"{run.returncode}), which is what a NaN B-V does when the NaN guard is compiled "
        f"away:\n{run.stdout}\n{run.stderr}"
    )
    return run.stdout


def _fast_math_tint_rows(run: str) -> list[dict[str, object]]:
    """Every `fast` row of the harness as ``{bv, grey, rgb}``."""
    rows = []
    for match in FAST_TINT_RE.finditer(run):
        rows.append({
            "case": int(match.group(1)),
            "bv": float(match.group(2)),
            "grey": float(match.group(3)),
            "rgb": (int(match.group(4)), int(match.group(5)), int(match.group(6))),
        })
    assert len(rows) == len(FAST_TINT_BVS) * len(FAST_TINT_GREYS), (
        f"the fast-math harness printed {len(rows)} rows, not one per colour and grey"
    )
    return rows


@pytest.fixture(scope="module")
def fast_math_tint_rows(tmp_path_factory: pytest.TempPathFactory) -> list[dict[str, object]]:
    """The fast-math build is compiled once for the two gates below."""
    stage = tmp_path_factory.mktemp("fast_math_tint")
    return _fast_math_tint_rows(_fast_math_tint_run(stage))


def test_the_blank_bv_sentinel_is_untinted_under_the_console_flags(
    fast_math_tint_rows: list[dict[str, object]]
) -> None:
    """The crash gate: a NaN B-V gives three channels at its own grey and nothing else --
    no NaN in a channel, no exception, and no colour fitted out of a NaN."""
    nan_rows = [row for row in fast_math_tint_rows if math.isnan(row["bv"])]
    assert nan_rows, "the fast-math harness asked for no NaN colour index"

    for row in nan_rows:
        grey = int(row["grey"])
        assert row["rgb"] == (grey, grey, grey), (
            f"a NaN B-V at grey {grey} drew {row['rgb']} on the console's flags instead of "
            "the untinted grey docs/specs/N64P-10-prd.yaml's error_handling_rules states"
        )


def test_the_tint_survives_the_console_flags_within_the_byte_band(
    fast_math_tint_rows: list[dict[str, object]]
) -> None:
    """The same colour set on the same flags must still be the mapping the double
    reference computes: an infinities-and-extremes set that comes out of the fast-math
    build as something else is a mapping the ROM does not draw."""
    worst = 0
    for row in fast_math_tint_rows:
        want = _tint_reference(row["bv"], row["grey"])
        diff = _byte_diff(want, row["rgb"])  # tolerance FAST_TINT_BYTE_TOL bytes per channel
        worst = max(worst, diff)
        assert diff <= FAST_TINT_BYTE_TOL, (
            f"bv={row['bv']} at grey={row['grey']} gives {row['rgb']} on the console's "
            f"flags and {want} in double: {diff} bytes apart, over the "
            f"{FAST_TINT_BYTE_TOL} this gate allows"
        )
    assert worst <= FAST_TINT_BYTE_TOL, f"worst fast-math channel diff measured: {worst}"


def test_an_infinite_bv_is_an_end_of_the_range_and_not_the_blank_sentinel(
    fast_math_tint_rows: list[dict[str, object]]
) -> None:
    """src/render/starfield.h documents the two answers apart: a NaN B-V is untinted, an
    infinity is the colour of the end of the packed range it is past.  -ffast-math is the
    flag that can merge them, because it is the flag under which an infinity is no longer a
    number the fits refuse -- it clamps quietly, and a guard written to catch one would
    catch the other.  Passing both infinities through the byte band does not tell them
    apart: a guard that classified +inf as the blank sentinel would print grey at grey and
    stay inside the band, which is the crash fixed, the tint lost, and no test left holding
    the difference the header states.  This is the half that says an infinity is still a
    colour."""
    inf_rows = [row for row in fast_math_tint_rows if math.isinf(row["bv"])]
    assert len(inf_rows) == 2 * len(FAST_TINT_GREYS), (
        f"the fast-math harness produced {len(inf_rows)} infinity rows, not one per infinity "
        f"and grey of the {len(FAST_TINT_GREYS)} greys"
    )

    grey_rows = [row for row in fast_math_tint_rows if row["rgb"] == (
        int(row["grey"]), int(row["grey"]), int(row["grey"]))]
    assert all(math.isnan(row["bv"]) for row in grey_rows), (
        f"an infinity drew the untinted grey {grey_rows[0]['rgb']}, i.e. the guard that "
        "catches the blank B-V sentinel now also swallows a colour index past the end of "
        "the range and draws it as a blank"
    )

    for row in inf_rows:
        grey = int(row["grey"])
        assert row["rgb"] != (grey, grey, grey), (
            f"bv={row['bv']} at grey={grey} drew {row['rgb']} on the console's flags: an "
            "infinity must take the colour of the end it is past, not the grey it is drawn at"
        )
        want = _tint_reference(row["bv"], row["grey"])
        assert _byte_diff(want, row["rgb"]) <= FAST_TINT_BYTE_TOL, (
            f"bv={row['bv']} at grey={grey} gives {row['rgb']} on the console's flags and "
            f"{want} in double: the end it took is not the end the reference clamps to"
        )


# ---------------------------------------------------------------------------
# The public luma (starfield_luma in src/render/starfield.h): the weighting a caller
# holding tinted records uses to hold each record's channels against the grey that record
# was tinted from, so that a check of the pairing cannot restate the weights and drift
# from the tint it checks.  rom/main.c's draw_tint_pairing_violations is that caller.
# ---------------------------------------------------------------------------

#: The slack on a starfield_luma answer against the double weighting, in luma units:
#: float32 arithmetic on channels that are exact integers up to 255, so the error is the
#: rounding of three products and two additions, not a different weighting.
STARFIELD_LUMA_TOL = 1e-3

STARFIELD_LUMA_TRIPLES = (
    (0, 0, 0),
    (255, 255, 255),
    (96, 96, 96),
    (200, 200, 200),
    (255, 0, 0),
    (0, 255, 0),
    (0, 0, 255),
    (210, 152, 140),
    (140, 152, 210),
)

STARFIELD_LUMA_RE = re.compile(
    r"^luma case=(\d+) r=(\d+) g=(\d+) b=(\d+) luma=(-?\d+\.\d+)$", re.MULTILINE
)

STARFIELD_LUMA_MAIN_C = """
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>

#include "src/render/starfield.h"

int main(void)
{
    static const uint8_t triples[][3] = {
        {0u, 0u, 0u},     {255u, 255u, 255u}, {96u, 96u, 96u},
        {200u, 200u, 200u}, {255u, 0u, 0u},   {0u, 255u, 0u},
        {0u, 0u, 255u},   {210u, 152u, 140u}, {140u, 152u, 210u},
    };

    for (size_t i = 0; i < sizeof(triples) / sizeof(triples[0]); ++i) {
        printf("luma case=%zu r=%u g=%u b=%u luma=%.6f\\n", i, (unsigned)triples[i][0],
               (unsigned)triples[i][1], (unsigned)triples[i][2],
               (double)starfield_luma(triples[i][0], triples[i][1], triples[i][2]));
    }

    return 0;
}
"""


def _starfield_luma_rows(build: Path) -> list[dict[str, object]]:
    """src/render/starfield.c built with the host flags and run over the fixed triples
    above, as ``{rgb, luma}`` rows."""
    build.mkdir(parents=True, exist_ok=True)
    main_c = build / "luma_main.c"
    main_c.write_text(STARFIELD_LUMA_MAIN_C, encoding="utf-8")

    objects = []
    for source in (STARFIELD_C, *RENDER_LINK_SRCS, main_c):
        object_path = build / f"luma_{source.stem}.o"
        completed = subprocess.run(
            [_compiler(), *HOST_CFLAGS, "-I", str(ROOT), "-c", str(source),
             "-o", str(object_path)],
            capture_output=True,
            text=True,
            check=False,
        )
        assert completed.returncode == 0, (
            f"{source.relative_to(ROOT)} does not compile with the luma harness:"
            f"\n{completed.stdout}{completed.stderr}"
        )
        objects.append(object_path)

    executable = build / "luma_harness"
    link = subprocess.run(
        [_compiler(), *HOST_CFLAGS, "-o", str(executable), *[str(o) for o in objects], "-lm"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert link.returncode == 0, (
        f"linking the luma harness failed, i.e. starfield_luma is not defined where the "
        f"header declares it:\n{link.stderr}"
    )

    run = subprocess.run([str(executable)], capture_output=True, text=True, check=False,
                         cwd=ROOT)
    assert run.returncode == 0, f"the luma harness exited {run.returncode}:\n{run.stderr}"

    rows = []
    for match in STARFIELD_LUMA_RE.finditer(run.stdout):
        rows.append({
            "rgb": (int(match.group(2)), int(match.group(3)), int(match.group(4))),
            "luma": float(match.group(5)),
        })
    assert len(rows) == len(STARFIELD_LUMA_TRIPLES), (
        f"the luma harness printed {len(rows)} rows, not one per triple"
    )
    return rows


def test_starfield_luma_is_the_weighting_the_tint_keeps_at_grey(
    tmp_path_factory: pytest.TempPathFactory
) -> None:
    """The pairing a tinted table is checked against is stated in luma units, so the
    luma has to be the same number on both sides of the check: the weighting
    starfield_bv_to_rgb holds its channels at grey with and the weighting
    tools/check_screenshot.py scores a screenshot on.  A grey triple is the case where the
    pairing is exact by construction -- chroma 0 -- so its luma is its grey, and a
    saturated primary is where the weights show themselves apart."""
    stage = tmp_path_factory.mktemp("starfield_luma")
    rows = _starfield_luma_rows(stage)
    assert [row["rgb"] for row in rows] == list(STARFIELD_LUMA_TRIPLES), (
        "the luma harness did not answer the triples it was given, in order"
    )

    worst = 0.0
    for row in rows:
        want = _tint_luma(row["rgb"], TINT_REC601)
        error = abs(want - row["luma"])
        worst = max(worst, error)
        assert error <= STARFIELD_LUMA_TOL, (
            f"starfield_luma{row['rgb']} = {row['luma']} but the reference weighting gives "
            f"{want}: {error} apart, over the {STARFIELD_LUMA_TOL} single precision allows"
        )
    assert worst <= STARFIELD_LUMA_TOL, f"worst luma error measured: {worst}"

    for rgb, luma in zip(STARFIELD_LUMA_TRIPLES, [row["luma"] for row in rows], strict=True):
        if rgb[0] == rgb[1] == rgb[2]:
            assert abs(luma - rgb[0]) <= STARFIELD_LUMA_TOL, (
                f"the luma of the untinted triple {rgb} is {luma}, not its grey {rgb[0]}: "
                "the weights do not sum to 1, so an untinted star is not at the grey the "
                "magnitude layer gave it"
            )


