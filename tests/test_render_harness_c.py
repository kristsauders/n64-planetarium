"""Host gate for the render harness, tests/c/render_main.c (docs/PLAN.md step 3 part 1).

`make test-c` compiles src/render/starfield.c with the src/sky/ units its link reaches
(coords.c for the trig wrappers, time.c for the angle normalization the look control
wraps through, observer.c for the horizon basis) plus the sun.c, moon.c and planets.c
units the body placement rows call, and tests/c/render_main.c, into
build/c/render_harness and runs it.  This file is the pytest side of the same gate, and
it builds the identical set of translation units itself, so the render unit is checked
without paying for the whole sky library:

* every unit compiles warning-free under the library's own flags
  (`-std=c99 -Wall -Wextra -Werror -O2 -I .`), the link is clean, the binary exits 0,
  and stderr stays empty on the run -- nothing reaches stderr when -Werror is on;
* the harness prints one row per documented check, every row is a PASS, the printed
  counter says zero failures and the run ends in `result PASS`;
* the projection, the look control and the magnitude map each contribute the number of
  rows their harness declares, so a check that stopped being called is a gate failure
  rather than a shorter list nobody notices;
* the numbers the harness compares are real, not decorative: moving the harness's
  expected screen centre to (161, 121) makes exactly the centre row fail and prints the
  float32 position it measured, which is the screen centre to within the print precision
  named below; and recompiling the harness against a starfield.c whose size bounds are
  perturbed makes the magnitude rows fail with the perturbed sizes printed, in the
  direction and at the values the linear map says -- which is what proves the
  monotonicity and 1..3 px band rows on the normal build are load-bearing.

* the tint (starfield_bv_to_rgb) prints one `tint case=... bv=... grey=... r=... g=...
  b=...` data row per case it measures, and every byte of every row is compared with the
  same mapping restated in double below -- the Ballesteros 2012 colour temperature and the
  Helland 2012 fit of it onto RGB, with the constants read back out of
  src/render/starfield.c so the two cannot drift apart.  Its ordering, chroma, luma,
  black-floor and NaN rows are load-bearing, which scratch builds prove: lowering the
  chroma boost to its documented minimum fails the blue-white chroma gap row, raising it
  past the saturation the bounds row documents fails that row, removing the cap that keeps
  a channel at grey out of the bottom of the 8-bit range fails the grey-0 row and the rows
  that hold luma at the grey it was given, moving the packed B-V clamp fails the
  out-of-range row, and removing the NaN test fails the run at the assert that documents
  why a NaN may never reach the fits.  Each scratch build also prints rows the double
  reference reproduces with the perturbation applied to it, which is what proves the
  reference models the compiled mapping rather than being tuned to one build.

* the seven body places (the Sun, the Moon and the five visible planets at the one
  instant rom/main.c fixes) print one `body name=... alt=... az=...` data row each,
  the harness holds every row to its altitude and azimuth band itself, and this file
  recomputes the same places from Skyfield over the committed data/de421.bsp and
  holds every printed number to the tolerance it states next to the test: 0.05 deg
  for the Sun, 0.3 deg for the Moon and 0.5 deg for each planet.

* the label placement and culling rows (docs/specs/N64P-6-prd.yaml US-5) are held
  here only as the check set the harness declares; the oracle that recomputes their
  `label` and `labelstar` data rows from the committed name table, with the scratch
  builds that prove each culling rule load-bearing, lives in
  tests/test_label_harness_c.py.

Run with `python3 -m pytest -q tests/test_render_harness_c.py` or as part of `make test`.
The harness itself is built and run with only the host C compiler; the body placement
oracle additionally asks Skyfield, with the committed ephemeris and no network.
"""

import itertools
import math
import re
import shutil
import subprocess
from datetime import UTC, datetime
from pathlib import Path

import pytest

from skymodel import coordinates, timeutils

ROOT = Path(__file__).resolve().parents[1]
BUILD_DIR = ROOT / "build" / "c"
HARNESS = BUILD_DIR / "render_harness"

STARFIELD_C = ROOT / "src" / "render" / "starfield.c"
STARFIELD_H = ROOT / "src" / "render" / "starfield.h"
MAIN_C = ROOT / "tests" / "c" / "render_main.c"
# The src/sky/ units the render link reaches, the same list the Makefile's
# RENDER_HARNESS_SOURCES names: the trig wrappers, the angle normalization, the
# horizon basis coords.c calls, and the sun, moon and planets units the body
# placement rows call.
SKY_LINK_SRCS = (
    ROOT / "src" / "sky" / "coords.c",
    ROOT / "src" / "sky" / "time.c",
    ROOT / "src" / "sky" / "observer.c",
    ROOT / "src" / "sky" / "sun.c",
    ROOT / "src" / "sky" / "moon.c",
    ROOT / "src" / "sky" / "planets.c",
)

HOST_CFLAGS = ("-std=c99", "-Wall", "-Wextra", "-Werror", "-O2")

# The screen centre and the magnitude map's size bounds, restated here so the gate can
# compare the harness's printed numbers against them rather than trusting the harness.
CENTRE_X = 160.0
CENTRE_Y = 120.0
MAG_DIM = 0.0
MAG_BRIGHT = 6.5
SIZE_MIN_PX = 1.0
SIZE_MAX_PX = 3.0

# The harness prints positions and sizes with `%.6f`, so half a printed ulp is 5e-7 of
# a pixel; 1e-6 px covers the print rounding and the float32 value under it while
# staying three orders below the 1e-3 px a wrong half-extent or a swapped axis costs.
TOL_PRINT_PX = 1e-6

# The smallest size step the magnitude sweep prints: the map walks the packed range
# linearly, so a 0.1 magnitude step is worth `size span / 6.5 * 0.1` px.  Printed
# neighbours must differ by that much (less two print roundings) for a monotonicity
# verdict to be observable at all.
def _step_px(size_min: float, size_max: float) -> float:
    return abs(size_max - size_min) / (MAG_BRIGHT - MAG_DIM) * 0.1


# The tint, restated in double: the Ballesteros 2012 effective temperature of a B-V index
# and the Helland 2012 fit of that temperature onto RGB, exactly as src/render/starfield.c
# compiles them.  test_tint_gate_constants_match_the_compiled_source fails if the two sets
# of numbers drift apart, so the reference below stays the compiled mapping's and not a
# description of it.
TINT_BV_MIN = -0.4
TINT_BV_MAX = 4.0
TINT_TEMP_SCALE = 4600.0
TINT_TEMP_FACTOR = 0.92
TINT_TEMP_OFFSET_NEAR = 1.7
TINT_TEMP_OFFSET_FAR = 0.62
TINT_TEMP_UNITS = 100.0
TINT_HELLAND_SPLIT = 66.0
TINT_HELLAND_BLUE_ZERO = 19.0
TINT_HELLAND_RED_WARM = 329.698727446
TINT_HELLAND_RED_WARM_EXPONENT = -0.1332047592
TINT_HELLAND_GREEN_COOL = 99.4708025861
TINT_HELLAND_GREEN_COOL_OFFSET = 161.1195681661
TINT_HELLAND_GREEN_WARM = 288.1221695283
TINT_HELLAND_GREEN_WARM_EXPONENT = -0.0755148492
TINT_HELLAND_BLUE_COOL = 138.5177312231
TINT_HELLAND_BLUE_COOL_OFFSET = 305.0447927307
TINT_HELLAND_BLUE_SHIFT = 10.0
TINT_HELLAND_TEMP_SHIFT = 60.0
TINT_CHANNEL_MIN = 0.0
TINT_CHANNEL_MAX = 255.0
TINT_BOOST = 1.5
TINT_BOOST_MIN = 1.0
TINT_BOOST_MAX = 1.5
TINT_REC601 = (0.299, 0.587, 0.114)

# The bands the tint is held to, and the byte tolerance the printed bytes are compared
# with.  The tolerance is one byte: the float32 of the compiled mapping (its powf and
# logf, its rounding to nearest) against the double reference.  On the committed source
# the two agree on every printed byte, so the slack is for the compiler rather than for
# the mapping -- and a chroma boost moved by a third, which changes the mid-range blues by
# tens of bytes, is nowhere near it.
TINT_BYTE_TOL = 1
TINT_LUMA_EPS = 1.0
TINT_LUMA_DROP_MAX = 50.0
TINT_CHROMA_GAP_MIN = 100.0
TINT_NEUTRAL_SPREAD_MAX = 8.0
TINT_NEUTRAL_BV = 0.47
# Helland's fit joins its cool and warm branches at 6600 K, a B-V index of about 0.455;
# the hue ordering of the sweep is what the fit does on each side of that join.
TINT_BRANCH_BV = 0.455

ROW_RE = re.compile(r"^(?P<state>PASS|FAIL) (?P<rest>.*)$")
COUNTER_RE = re.compile(
    r"^render harness checks (?P<checks>\d+) failures (?P<failures>\d+)$", re.MULTILINE
)
RESULT_RE = re.compile(r"^result (?P<result>PASS|FAIL)$", re.MULTILINE)

POSITION_DETAIL_RE = re.compile(
    r"got x=(?P<x>-?[0-9.]+) y=(?P<y>-?[0-9.]+) visible=(?P<visible>\d+)$"
)
BAND_DETAIL_RE = re.compile(r"vmag=(?P<vmag>-?[0-9.]+) size=(?P<size>-?[0-9.]+) out of \[1,3\]$")
STEP_DETAIL_RE = re.compile(
    r"vmag=(?P<vmag>-?[0-9.]+) size=(?P<size>-?[0-9.]+) > prev vmag=(?P<prev_vmag>-?[0-9.]+) "
    r"size=(?P<prev_size>-?[0-9.]+)$"
)
SIZE_DETAIL_RE = re.compile(r"vmag=(?P<vmag>-?[0-9.]+) size=(?P<size>-?[0-9.]+)$")

# A tint case the harness measured, printed as a data row rather than as a check row so
# the gate can compare the bytes themselves: `bv=nan` for the NaN colour index, because a
# NaN is not a number the gate could read back out of `%.6f`.
TINT_ROW_RE = re.compile(
    r"^tint case=(?P<case>\d+) bv=(?P<bv>nan|-?[0-9.]+) grey=(?P<grey>-?[0-9.]+) "
    r"r=(?P<r>\d+) g=(?P<g>\d+) b=(?P<b>\d+)$",
    re.MULTILINE,
)

# A body place the harness computed, printed as a data row next to the check rows:
# `body name=sun alt=... az=...`, the alt/az the body placement oracle below compares
# against its Skyfield reference.
BODY_ROW_RE = re.compile(
    r"^body name=(?P<name>[a-z]+) alt=(?P<alt>-?[0-9.]+) az=(?P<az>-?[0-9.]+)$",
    re.MULTILINE,
)

# A title-safe placement the harness measured, printed as a data row next to
# the check rows: `titlesafe case=... x=... y=... chars=... advance=...
# height=... inside=...`, the verdict the title-safe oracle below recomputes
# from the row's own rectangle against the header's margins.
TITLE_SAFE_ROW_RE = re.compile(
    r"^titlesafe case=(?P<case>\d+) x=(?P<x>-?[0-9.]+) y=(?P<y>-?[0-9.]+) "
    r"chars=(?P<chars>\d+) advance=(?P<advance>-?[0-9.]+) "
    r"height=(?P<height>-?[0-9.]+) inside=(?P<inside>[01])$",
    re.MULTILINE,
)

# An altitude-0 horizon line the harness computed, printed as a data row next
# to the check rows: `horizon case=... alt=... az=... x0=... y0=... x1=...
# y1=... visible=...`.  The row regex only matches finite decimal numbers, so
# a NaN or an infinity in an endpoint fails the row-count check below rather
# than parsing; the clip contract itself is held by test_horizon_rows_follow_the_clip_contract.
HORIZON_ROW_RE = re.compile(
    r"^horizon case=(?P<case>\d+) alt=(?P<alt>-?[0-9.]+) az=(?P<az>-?[0-9.]+) "
    r"x0=(?P<x0>-?[0-9.]+) y0=(?P<y0>-?[0-9.]+) x1=(?P<x1>-?[0-9.]+) "
    r"y1=(?P<y1>-?[0-9.]+) visible=(?P<visible>[01])$",
    re.MULTILINE,
)

# A compass-point placement the harness computed, printed as a data row next
# to the check rows: `compass case=... az=... alt=... x=... y=...
# visible=...`.  The row's az and alt name the VIEW (the same sense the
# horizon rows use); the compass point is the case's bucket -- cases 0..31
# are the four view groups of eight, case 8*g + b is view g's bucket b (the
# azimuth 45*b, in the bucket order starfield_compass_direction names), and
# cases 32..36 are the witness placements tests/c/render_main.c's case table
# documents.  The Python oracle that recomputes the rows' visible flags and
# x/y from the gnomonic projection, with the perturbation builds that prove
# each cull load-bearing, is the companion gate docs/specs/N64P-11-prd.yaml
# EPIC-2 names beside these check rows.
COMPASS_ROW_RE = re.compile(
    r"^compass case=(?P<case>\d+) az=(?P<az>-?[0-9.]+) alt=(?P<alt>-?[0-9.]+) "
    r"x=(?P<x>-?[0-9.]+) y=(?P<y>-?[0-9.]+) visible=(?P<visible>[01])$",
    re.MULTILINE,
)

# A panel direction line the harness formatted, printed as a data row next to
# the check rows: `readout case=... az=... alt=... text=...`.  The row's az
# and alt are the view the formatter was fed -- as fed, so a wrap or a clamp
# case carries its out-of-range input -- and text is the line starfield_view_readout
# wrote into the caller's buffer.  The oracle that recomputes the lines at
# exact string equality is tests/test_label_harness_c.py, the companion gate
# docs/specs/N64P-11-prd.yaml EPIC-4 / US-8 names.
READOUT_ROW_RE = re.compile(
    r"^readout case=(?P<case>\d+) az=(?P<az>-?[0-9.]+) alt=(?P<alt>-?[0-9.]+) "
    r"text=(?P<text>.*)$",
    re.MULTILINE,
)

CENTRE_CHECKS = ("centre: look direction projects to (160, 120)",)
FOV_CHECKS = (
    "fov span: az +45 at alt 30 lands on the right half, visible",
    "fov span: az -45 at alt 30 lands on the left half, visible",
    "fov span: horizontal span is symmetric about column 160",
    "fov edge: +45 deg tangent-plane horizontal edge lands near x=319/320",
    "fov edge: -45 deg tangent-plane horizontal edge lands near x=0",
    "fov edge: az 233 at alt 30 is the last visible column (x <= 319)",
    "fov edge: az 234 at alt 30 projects past column 319, invisible",
    "fov edge: az 126 at alt 30 projects past column 0, invisible",
    "fov edge: alt +33.75 vertical edge lands near y=0, visible",
    "fov edge: alt -33.75 vertical edge lands near y=239/240",
    "fov direction: alt 45 at az 180 is drawn above the centre row",
    "fov direction: alt 15 at az 180 is drawn below the centre row",
    "fov direction: higher altitude means a smaller screen row",
)
CULL_CHECKS = (
    "cull: 91 deg from look direction is culled (visible 0)",
    "cull: 91 deg across the horizon is culled (visible 0)",
)
OFF_SCREEN_CHECKS = ("off-screen: az 0 alt 0 against look az 180 alt 30 is invisible",)
MAGNITUDE_CHECKS = (
    "magnitude: sweep stays within [1, 3] px",
    "magnitude: sweep is non-increasing in vmag",
    "magnitude: vmag 0.0 clamps to 3 px",
    "magnitude: vmag 6.5 clamps to 1 px",
    "magnitude: vmag below 0 clamps to 3 px",
    "magnitude: vmag above 6.5 clamps to 1 px",
)
VIEW_CHECKS = (
    "apply_view: azimuth wraps past 360",
    "apply_view: azimuth wraps below 0",
    "apply_view: a whole turn wraps back to the same azimuth",
    "apply_view: altitude clamps above 90",
    "apply_view: altitude clamps below 0",
    "apply_view: wraps azimuth and clamps altitude together",
    "apply_view: result azimuth in [0, 360) and altitude in [0, 90]",
)
TINT_CHECKS = (
    "tint: near-neutral colour B-V 0.47 keeps its channels within 8 of each other",
    "tint: blue-white colour has blue above red at grey 160",
    "tint: chroma gap at the blue-white end of the colour sweep is at least 100 channels",
    "tint: cool colour has red above blue at grey 160",
    "tint: chroma gap at the cool end of the colour sweep is at least 100 channels",
    "tint: red is non-decreasing and blue non-increasing along each side of the colour sweep",
    "tint: colours up to B-V 2.0 at grey 160 keep every channel off the 0 and 255 bounds",
    "tint: a star at grey 0 is black at every colour",
    "tint: luma never rises more than 1 above the grey the star is drawn at",
    "tint: a tint that fits its grey keeps luma within 1 of grey",
    "tint: a tint clamped at 255 stays at most 50 under its grey",
    "tint: luma is non-decreasing along the grey ramp at a fixed colour",
    "tint: a colour index below the packed range gives the colour of the low end",
    "tint: a colour index above the packed range gives the colour of the high end",
    "tint: a NaN colour index gives three channels equal to grey",
    "tint: a grey below the 8-bit range is clamped to black",
    "tint: a grey above the 8-bit range is clamped to the colour of grey 255",
)
LUMA_ORDER_CHECKS = (
    "luma order: luma never rises from a brighter record to its fainter neighbour",
    "luma order: the point sizes of the sweep never rise along it",
    "luma order: a clamped blue-white record is nudged up to its neighbour's luma",
    "luma order: a repaired record keeps its grey and only moves its channels toward it",
    "luma order: records that need no repair come out byte for byte unchanged",
    "luma order: a run of neighbour-band dips at one grey is a witness to accumulation",
    "luma order: no brighter record is dimmer than any fainter record by a LSB or more",
)
# The seven bodies in the draw order rom/main.c's g_bodies table and the harness's
# BODY_NAMES hold them: the Sun, the Moon and the five visible planets.
BODY_NAMES = ("sun", "moon", "mercury", "venus", "mars", "jupiter", "saturn")
BODY_CHECKS = tuple(f"bodies: {name} alt/az in range" for name in BODY_NAMES)
# The label placement and culling checks of docs/specs/N64P-6-prd.yaml US-5: the
# seven hand-picked anchor places and the committed name table's anchor frame.
# The oracle that recomputes their data rows lives in tests/test_label_harness_c.py.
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


def _tonight_group_checks(prefix: str, sun_row: str, empty_reason_row: str) -> tuple[str, ...]:
    """The eleven tonight rows of one instant group: the Sun's side of the
    horizon at the instant, the capacity and non-empty rows, and the gathered
    list's gate, order, star cap, compass directions, body uniqueness, committed
    names and reason contract."""
    return (
        f"{prefix}: the Sun is {sun_row} the horizon",
        f"{prefix}: the count fits the fixed capacity",
        f"{prefix}: the list is non-empty",
        f"{prefix}: every entry clears the 10 degree gate",
        f"{prefix}: altitudes are non-increasing",
        f"{prefix}: at most 10 entries carry a committed star name",
        f"{prefix}: every compass direction matches its azimuth",
        f"{prefix}: no body is listed twice",
        f"{prefix}: every name is a committed body or star name",
        f"{prefix}: a non-empty build carries no reason",
        f"{prefix}: an empty build would carry the {empty_reason_row} reason",
    )


# The tonight-list rows of docs/specs/N64P-7-prd.yaml US-4: three committed
# instants over Beacon -- the fixed instant, a 2026 DST-window night instant
# and a daytime instant that witnesses the absence of any daytime filter.
# With the committed sixteen-body set the list is never empty (a 2026 scan over
# every whole-degree latitude and every ten-minute instant finds the highest
# body never below 24.09 degrees), so the "an empty build would carry ..." rows
# are the defensive reason contract held conditionally, as the harness documents.
TONIGHT_CHECKS = (
    *_tonight_group_checks("tonight fixed", "below", "below-horizon"),
    *_tonight_group_checks("tonight dst", "below", "below-horizon"),
    *_tonight_group_checks("tonight day", "above", "Sun-up"),
)

# The sidereal rotation rows of docs/specs/N64P-8-prd.yaml EPIC-2: the pole axis
# the harness builds from the observer latitude (unit length, north and up), the
# identity row, the vector-on-the-axis row, the two "the rotation moved the
# vector" rows that keep a do-nothing rotation from passing, the two "turns with
# the sky" rows that pin the sense of the rotation in the left-handed storage
# frame (a flipped cross product would mirror both outputs and fail them), and
# the four length rows.  The per-component comparison against the Rodrigues
# formula itself lives in tests/test_render_starfield_c.py's rotation oracle over
# the same rows.
ROTATION_CHECKS = (
    "rotation: the pole axis is a unit vector north and up",
    "rotation: angle 0 reproduces the input vector",
    "rotation: the identity rotation keeps unit length",
    "rotation: a vector on the axis is unchanged",
    "rotation: the axis rotation keeps unit length",
    "rotation: the 15 degree rotation moves the vector",
    "rotation: the 15 degree pole rotation turns with the sky",
    "rotation: the 15 degree rotation keeps unit length",
    "rotation: the 90 degree rotation moves the vector",
    "rotation: the 90 degree pole rotation turns with the sky",
    "rotation: the 90 degree rotation keeps unit length",
)

# The sidereal projection parity rows of docs/specs/N64P-8-prd.yaml EPIC-2 /
# US-2: the per-frame rotation fused into the projection must land the frozen
# star vector, turned by the sidereal angle accrued since the freeze, on the
# same pixel the place recomputed directly at the later instant gives (within
# the 0.05 px pairing band), and the accrued delta must move each place well
# off where the frozen vector projects, so a missing or sign-flipped rotation
# cannot pass.  The parity is measured over three J2000 places near the opening
# view at the two committed instants 2026-11-29 03:00 UTC and 04:00 UTC.
SIDEREAL_PARITY_CHECKS = (
    "sidereal parity: the rotated vector projects onto the place the later"
    " instant computes",
    "sidereal parity: the accrued delta moves each place off the vector the"
    " freeze holds",
)

# The twilight background ramp rows of docs/specs/N64P-8-prd.yaml EPIC-3 /
# US-3: the ramp
# starfield_twilight_rgb walks for the clear-sky background must be pure black
# at and below the night limit -18 (the deep-night smoke frame's background,
# the PRD's Decision), flat at the day colour above the day limit -0.8333,
# strictly inside the band between the night colour and the day colour (so a
# ramp collapsed onto one end cannot pass), non-decreasing channel by channel
# as the altitude climbs (so a flipped rung cannot pass), and the night branch
# for a NaN altitude, which the header's finite-angle rule lets through to the
# render layer only because the ramp must never paint a sky it cannot classify.
# The per-row byte comparison against the ramp restated in double lives in
# tests/test_render_starfield_c.py's twilight oracle over the same rows.
TWILIGHT_CHECKS = (
    "twilight: -18 degrees and below are exactly the night colour",
    "twilight: the day clamp is flat above the day limit",
    "twilight: the ramp leaves the night colour inside the band",
    "twilight: every channel is non-decreasing as the altitude climbs",
    "twilight: a NaN altitude takes the night branch",
)

# The per-star fade factor rows of docs/specs/N64P-8-prd.yaml EPIC-3 /
# US-3: the fade curve starfield_star_fade walks must stay within [0, 1],
# never grow as vmag grows at a fixed altitude (faint stars vanish first,
# the PRD's Decision), fade the vmag 6.5 star at -14 degrees while leaving
# the vmag 0 star undimmed there, hit the four window-endpoint rows the
# Decision names exactly (vmag 6.5: 1 at -18 and 0 at -12; vmag 0: 1 at -6
# and 0 at -0.8333), clamp the band flat (below -18 every vmag undimmed, at
# or above -0.8333 every vmag gone), take the endpoint's window for a vmag
# outside the packed range, and take the undimmed side for a NaN altitude so
# no NaN can reach a drawn channel.  The per-row factor comparison against
# the window walk restated in double lives in
# tests/test_render_starfield_c.py's fade oracle over the same rows.
FADE_CHECKS = (
    "fade: every factor is within [0, 1]",
    "fade: the factor is non-increasing in vmag at every altitude",
    "fade: at -14 degrees the faint star is faded and the bright one is not",
    "fade: vmag 6.5 is 1 at -18 and 0 at -12",
    "fade: vmag 0 is 1 at -6 and 0 at -0.8333",
    "fade: below -18 every vmag is undimmed and at or above -0.8333 every "
    "vmag is gone",
    "fade: vmags outside the packed range take the endpoint's window",
    "fade: a NaN altitude takes the undimmed side",
)

# The moon phase lit-row rows of docs/specs/N64P-8-prd.yaml EPIC-4: the
# half-ellipse terminator pixelisation starfield_moon_lit_rows walks must
# hold the summed lit area to the analytic pi*r^2*f within 5 percent at the
# five area fractions (the dark end emitting no span at all), clamp a
# fraction outside [0, 1] to the end it is past and a NaN fraction to the
# dark end so no NaN can reach a fill rectangle, keep every emitted span at
# least 1 px wide and inside the disc's box over a 0.05-step fraction sweep,
# mirror the two bright sides about the centre column exactly, light the waxing
# quarter on the right limb and the waning quarter and the fixed waning gibbous
# on the left, hold the lit area at the three committed phase instants to the
# same analytic band, and keep the full chord on the 320x240 screen at the
# marker placement.  The phase state at those instants and the per-row span
# comparison against skymodel.moon live in tests/test_render_starfield_c.py's
# moon oracle over the same rows.
MOON_CHECKS = (
    "moon phase: the lit area matches pi r^2 f at the five area fractions",
    "moon phase: every span is at least 1 px wide and inside the disc box",
    "moon phase: the two bright sides mirror each other",
    "moon phase: a fraction outside [0, 1] clamps to the end it is past",
    "moon phase: a NaN fraction takes the dark end",
    "moon phase: the waxing quarter lights the right limb, the waning quarter "
    "and the fixed instant the left",
    "moon phase: the lit area at the three committed instants matches pi r^2 f",
    "moon phase: the disc stays on the 320x240 screen at the marker placement",
)
# The 320x240 screen the render layer projects onto, restated here so the
# title-safe oracle can derive the safe rectangle's far bounds from the
# header's margins the way src/render/starfield.c does.
SCREEN_WIDTH_PX = 320.0
SCREEN_HEIGHT_PX = 240.0

# The PRD's Decision margins and the debug font's glyph metrics, restated so
# the gate holds src/render/starfield.h to the numbers the ticket fixed rather
# than to whatever the header happens to say.
TITLE_SAFE_MARGIN_X_PX = 32.0
TITLE_SAFE_MARGIN_Y_PX = 24.0
GLYPH_ADVANCE_PX = 6.0
GLYPH_HEIGHT_PX = 8.0

# The number of `titlesafe` data rows the harness prints: two inside, two
# flush against the bounds and four one pixel past a bound, the eight cases
# the checks below name one apiece.
TITLE_SAFE_ROW_COUNT = 8

# The title-safe text bounds of docs/specs/N64P-11-prd.yaml EPIC-2 US-3 and
# EPIC-3 US-6: the 32..288 x 24..216 rectangle the header's two margins name,
# held by starfield_text_inside_bounds at inside, boundary and one-pixel-past
# cases for single-char and multi-char labels at the debug font's own glyph
# metrics.  The `titlesafe` data rows below are compared against the same
# rectangle restated in double from the header's margins.
TITLE_SAFE_CHECKS = (
    "title-safe: a single-char label inside the rectangle is inside",
    "title-safe: a multi-char label inside the rectangle is inside",
    "title-safe: a single-char label flush against the left and bottom bounds "
    "is inside",
    "title-safe: a multi-char label flush against the right and top bounds is "
    "inside",
    "title-safe: a single-char label one pixel past the left bound is outside",
    "title-safe: a multi-char label one pixel past the right bound is outside",
    "title-safe: a single-char label one pixel past the bottom bound is "
    "outside",
    "title-safe: a multi-char label one pixel past the top bound is outside",
)

# The number of `horizon` data rows the harness prints: the seven fixed views
# the horizon checks below witness one group apiece -- three crossing views
# (alt -20, 0 and 30), the alt 70 view whose horizon falls wholly below the
# screen, the near-zenith alt 85 view whose line passes the guard band, and
# the two degenerate views straight up and straight down.
HORIZON_ROW_COUNT = 7

# The altitude-0 horizon rows of docs/specs/N64P-11-prd.yaml EPIC-1 / US-1:
# the gnomonic image of the altitude-0 great circle through starfield_horizon_line
# must be a straight line clipped to the 320x240 frame, with visible 0 and
# zeroed coordinates for a straight-up or straight-down view, a horizon wholly
# off the screen, or endpoints past the guard band, and never a NaN or an
# infinity.  The crossing rows are held in the harness to the row the nearest
# horizon point projects to through the same basis; the clip contract on the
# printed numbers is held here by test_horizon_rows_follow_the_clip_contract.
HORIZON_CHECKS = (
    "horizon: a below-horizon view (alt -20) shows the level line above the "
    "centre, inside the frame",
    "horizon: a level view (alt 0) puts the line at the centre row",
    "horizon: a 30 degree view at az 90 shows the line below the centre, "
    "inside the frame",
    "horizon: a 70 degree view leaves the horizon wholly below the screen "
    "(visible 0, zeroed)",
    "horizon: a near-zenith view whose line passes the guard band reports "
    "visible 0 with zeroed coordinates",
    "horizon: straight up and straight down report visible 0 with zeroed "
    "coordinates",
    "horizon: every visible line is level and its endpoints lie inside "
    "0..320 x 0..240",
    "horizon: no printed endpoint is a NaN or an infinity",
)

# The number of `compass` data rows the harness prints: the four named views
# of docs/specs/N64P-11-prd.yaml EPIC-2 / US-3 -- az 180 alt 30, az 90 alt 0,
# az 0 alt 60 and az 270 alt -15 -- each with all eight 45-degree compass
# points at altitude 0 (32 rows), plus the five witness placements the cull
# rules need that the four views do not reach: one in the reserved readout
# rectangle and one past each of the four title-safe bounds.
COMPASS_ROW_COUNT = 37

# The compass-point placement rows of docs/specs/N64P-11-prd.yaml EPIC-2 /
# US-3: the eight compass points at altitude 0 through the four named views
# carry the visible verdicts the view geometry gives -- S at the az 180 alt 30
# view, E at the level az 90 alt 0 view, nothing at the az 0 alt 60 view whose
# horizon falls below the screen, and W at the az 270 alt -15 view -- with the
# visible placements held to their horizon point's column and one glyph height
# above its row (the anchor offset), the four title-safe-bound witnesses and
# the reserved-rectangle witness held to visible 0 with x and y at 0 while
# their horizon points are on screen and clear of the other rules, and no
# record ever carrying a NaN or an infinity or a not-visible record carrying
# a coordinate.  The row-level oracle over the printed `compass` data rows is
# the companion gate EPIC-2 names.
COMPASS_CHECKS = (
    "compass: view az 180 alt 30 shows S one glyph height above the horizon",
    "compass: view az 90 alt 0 shows E one glyph height above the horizon",
    "compass: view az 0 alt 60 culls all eight compass points",
    "compass: view az 270 alt -15 shows W one glyph height above the horizon",
    "compass: a label rectangle crossing a title-safe bound reports visible 0",
    "compass: a label in the reserved readout rectangle reports visible 0",
    "compass: visible 0 implies x and y at 0",
    "compass: no printed compass placement is a NaN or an infinity",
)

# The panel direction-line rows of docs/specs/N64P-11-prd.yaml EPIC-4 / US-8:
# the formatter starfield_view_readout prints the ticket's 'S 180 / 30' form
# for the ten named views of the committed case table -- the panel's own
# example, the two axis views, the high east, the compass gate's west view,
# the two azimuth-wrap witnesses, the S/SW bucket boundary and the two
# altitude-clamp rows -- held here to the case table's own expectation, with
# the wrap held independently (the three-digit field of an out-of-range
# azimuth is the wrapped azimuth's own) and the buffer guard held at both
# sides of the maximum: a buffer one byte short is left untouched, and a
# buffer of exactly STARFIELD_READOUT_MAX_BYTES receives the full line.  The
# per-row exact-string oracle over the printed `readout` data rows is
# tests/test_label_harness_c.py's companion gate.
READOUT_CHECKS = (
    "readout: the named views print the panel's direction line",
    "readout: an azimuth outside [0, 360) wraps into the three-digit field",
    "readout: a buffer too small for the direction line is left untouched",
    "readout: a buffer of exactly the maximum size receives the full line",
)

# The number of `readout` data rows the harness prints: one per named view of
# the committed case table of tests/c/render_main.c.
READOUT_ROW_COUNT = 10
CHECK_GROUPS = (
    ("centre", CENTRE_CHECKS),
    ("fov", FOV_CHECKS),
    ("cull", CULL_CHECKS),
    ("off-screen", OFF_SCREEN_CHECKS),
    ("magnitude", MAGNITUDE_CHECKS),
    ("apply_view", VIEW_CHECKS),
    ("tint", TINT_CHECKS),
    ("luma order", LUMA_ORDER_CHECKS),
    ("bodies", BODY_CHECKS),
    ("label", LABEL_CHECKS),
    ("tonight", TONIGHT_CHECKS),
    ("rotation", ROTATION_CHECKS),
    ("sidereal parity", SIDEREAL_PARITY_CHECKS),
    ("twilight", TWILIGHT_CHECKS),
    ("fade", FADE_CHECKS),
    ("moon phase", MOON_CHECKS),
    ("title-safe", TITLE_SAFE_CHECKS),
    ("horizon", HORIZON_CHECKS),
    ("compass", COMPASS_CHECKS),
    ("readout", READOUT_CHECKS),
)
ALL_CHECKS = tuple(name for _group, names in CHECK_GROUPS for name in names)

# Longest names first, so a name that is a prefix of another cannot steal its row.
_NAMES_BY_LENGTH = sorted(ALL_CHECKS, key=len, reverse=True)


def _compiler() -> str:
    compiler = shutil.which("gcc") or shutil.which("cc")
    assert compiler is not None, (
        "no host C compiler on PATH: install gcc or run the render gate with "
        "make test-c CC=/path/to/cc"
    )
    return compiler


def _compile(build: Path, source: Path, object_file: Path) -> Path:
    """Compile one C file with the library's own flags and fail on any diagnostic."""
    completed = subprocess.run(
        [_compiler(), *HOST_CFLAGS, "-I", str(ROOT), "-c", str(source), "-o", str(object_file)],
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


def _build(
    build: Path,
    *,
    starfield_source: Path = STARFIELD_C,
    main_source: Path = MAIN_C,
) -> Path:
    """Compile the render unit, the src/sky/ units it links against and the harness
    main into one build directory, then link them into build/render_harness."""
    build.mkdir(parents=True, exist_ok=True)
    objects = [
        _compile(build, source, build / f"{source.stem}.o")
        for source in (*SKY_LINK_SRCS, starfield_source, main_source)
    ]
    executable = build / "render_harness"
    link = subprocess.run(
        [_compiler(), *HOST_CFLAGS, "-o", str(executable), *[str(o) for o in objects], "-lm"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert link.returncode == 0, f"linking the render harness failed:\n{link.stdout}{link.stderr}"
    assert not link.stderr.strip(), f"linking the render harness warns:\n{link.stderr}"
    return executable


def _run(executable: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run([str(executable)], capture_output=True, text=True, check=False, cwd=ROOT)


def _check_name(rest: str) -> str:
    """The documented check name a row's text starts with, or "" when it starts with
    none of them."""
    return next((n for n in _NAMES_BY_LENGTH if rest == n or rest.startswith(f"{n} ")), "")


def _rows(stdout: str) -> list[dict[str, str]]:
    """Every PASS/FAIL row as (state, name, detail, line), the name matched against the
    set the harness documents so an unexpected row has an empty name."""
    rows = []
    for line in stdout.splitlines():
        match = ROW_RE.match(line)
        if match is None:
            continue
        rest = match["rest"]
        name = _check_name(rest)
        rows.append({
            "state": match["state"],
            "name": name,
            "detail": rest[len(name):].strip(),
            "line": line,
        })
    return rows


def _counters(stdout: str) -> tuple[int, int, str]:
    counter = COUNTER_RE.search(stdout)
    result = RESULT_RE.search(stdout)
    assert counter is not None, f"the render harness printed no counter row:\n{stdout}"
    assert result is not None, f"the render harness printed no result line:\n{stdout}"
    return int(counter["checks"]), int(counter["failures"]), result["result"]


def _scratch(build: Path, source: Path, replacements: tuple[tuple[str, str], ...]) -> Path:
    """A copy of one C source with each `old` replaced by `new`, written into `build`.

    Each replacement is asserted to have applied, so a scratch build can never silently
    fall back to the committed source it was meant to perturb.
    """
    text = source.read_text(encoding="utf-8")
    for old, new in replacements:
        assert old in text, f"{old!r} is not in {source.name}, so the scratch build is a no-op"
        text = text.replace(old, new, 1)
    scratch = build / f"scratch_{source.stem}.c"
    scratch.parent.mkdir(parents=True, exist_ok=True)
    scratch.write_text(text, encoding="utf-8")
    return scratch


def _run_scratch(
    tmp_path: Path,
    starfield_edits: tuple[tuple[str, str], ...] = (),
    main_edits: tuple[tuple[str, str], ...] = (),
) -> subprocess.CompletedProcess[str]:
    """Build the harness with one of its two sources perturbed, and run it."""
    build = tmp_path / "scratch"
    starfield = _scratch(build, STARFIELD_C, starfield_edits) if starfield_edits else STARFIELD_C
    main = _scratch(build, MAIN_C, main_edits) if main_edits else MAIN_C
    executable = _build(build, starfield_source=starfield, main_source=main)
    return _run(executable)


def _oracle_size(vmag: float, size_min: float, size_max: float) -> float:
    """The linear map starfield_magnitude_scale documents, in double, with the bounds a
    scratch build moved."""
    clamped = min(max(vmag, MAG_DIM), MAG_BRIGHT)
    fraction = (clamped - MAG_DIM) / (MAG_BRIGHT - MAG_DIM)
    return size_max - fraction * (size_max - size_min)


def _tint_rows(stdout: str) -> list[dict[str, object]]:
    """Every `tint case=...` data row the harness printed, with the NaN colour index as
    `nan=True` and its bytes as an (r, g, b) triple."""
    rows = []
    for match in TINT_ROW_RE.finditer(stdout):
        rows.append({
            "case": int(match["case"]),
            "nan": match["bv"] == "nan",
            "bv": float("nan") if match["bv"] == "nan" else float(match["bv"]),
            "grey": float(match["grey"]),
            "rgb": (int(match["r"]), int(match["g"]), int(match["b"])),
        })
    return rows


def _compiled_tint_define(name: str) -> float:
    """One `#define NAME <value>f` of src/render/starfield.c, read back as a float."""
    text = STARFIELD_C.read_text(encoding="utf-8")
    match = re.search(rf"^#define {name} \(?(-?[0-9.eE+-]+)f\)?$", text, re.MULTILINE)
    assert match is not None, f"{name} is not a plain float #define of src/render/starfield.c"
    return float(match[1])


def _header_define(name: str) -> float:
    """One `#define NAME <value>f` of src/render/starfield.h, read back as a float."""
    text = STARFIELD_H.read_text(encoding="utf-8")
    match = re.search(rf"^#define {name} \(?(-?[0-9.eE+-]+)f\)?$", text, re.MULTILINE)
    assert match is not None, f"{name} is not a plain float #define of src/render/starfield.h"
    return float(match[1])


def _tint_luma(rgb: tuple[int, int, int],
               weights: tuple[float, float, float] = TINT_REC601) -> float:
    return weights[0] * rgb[0] + weights[1] * rgb[1] + weights[2] * rgb[2]


def _byte_diff(want: tuple[int, int, int], got: tuple[int, int, int]) -> int:
    """How far apart two RGB triples are, in bytes -- the largest single-channel gap."""
    return max(abs(w - g) for w, g in zip(want, got, strict=True))


def _byte(value: float) -> int:
    return int(min(max(value, TINT_CHANNEL_MIN), TINT_CHANNEL_MAX) + 0.5)


def _tint_reference(
    bv: float,
    grey: float,
    *,
    boost: float = TINT_BOOST,
    cap: bool = True,
    weights: tuple[float, float, float] = TINT_REC601,
    bv_max: float = TINT_BV_MAX,
) -> tuple[int, int, int]:
    """starfield_bv_to_rgb in double: the grey clamp onto the 8-bit range, the packed
    B-V range clamp, the Ballesteros colour temperature, the Helland fit of it, and the
    chroma boost applied to each channel's deviation from the luma, capped so no channel
    is pushed below the bottom of the 8-bit range.  `nan` in gives three bytes at grey."""
    grey_level = min(max(grey, TINT_CHANNEL_MIN), TINT_CHANNEL_MAX)
    if bv != bv:
        return (_byte(grey_level), _byte(grey_level), _byte(grey_level))
    clamped = min(max(bv, TINT_BV_MIN), bv_max)
    temperature = TINT_TEMP_SCALE * (
        1.0 / (TINT_TEMP_FACTOR * clamped + TINT_TEMP_OFFSET_NEAR)
        + 1.0 / (TINT_TEMP_FACTOR * clamped + TINT_TEMP_OFFSET_FAR)
    ) / TINT_TEMP_UNITS
    assert temperature > TINT_HELLAND_BLUE_SHIFT, (bv, temperature)
    if temperature <= TINT_HELLAND_SPLIT:
        red = TINT_CHANNEL_MAX
        green = TINT_HELLAND_GREEN_COOL * math.log(temperature) - TINT_HELLAND_GREEN_COOL_OFFSET
    else:
        red = TINT_HELLAND_RED_WARM * (
            temperature - TINT_HELLAND_TEMP_SHIFT) ** TINT_HELLAND_RED_WARM_EXPONENT
        green = TINT_HELLAND_GREEN_WARM * (
            temperature - TINT_HELLAND_TEMP_SHIFT) ** TINT_HELLAND_GREEN_WARM_EXPONENT
    if temperature >= TINT_HELLAND_SPLIT:
        blue = TINT_CHANNEL_MAX
    elif temperature <= TINT_HELLAND_BLUE_ZERO:
        blue = TINT_CHANNEL_MIN
    else:
        blue = TINT_HELLAND_BLUE_COOL * math.log(
            temperature - TINT_HELLAND_BLUE_SHIFT) - TINT_HELLAND_BLUE_COOL_OFFSET
    red = min(max(red, TINT_CHANNEL_MIN), TINT_CHANNEL_MAX)
    green = min(max(green, TINT_CHANNEL_MIN), TINT_CHANNEL_MAX)
    blue = min(max(blue, TINT_CHANNEL_MIN), TINT_CHANNEL_MAX)
    luma = _tint_luma((red, green, blue), weights)
    scale = boost
    if cap:
        for deviation in (red - luma, green - luma, blue - luma):
            if deviation < 0.0:
                scale = min(scale, grey_level / -deviation)
    return (
        _byte(grey_level + scale * (red - luma)),
        _byte(grey_level + scale * (green - luma)),
        _byte(grey_level + scale * (blue - luma)),
    )


@pytest.fixture(scope="session")
def harness_output() -> str:
    """Build and run tests/c/render_main.c once per session, into build/c/.

    The objects and the binary land in the same directory and under the same names
    `make test-c` uses -- coords.o, time.o, observer.o, sun.o, moon.o, planets.o,
    starfield.o, render_main.o and render_harness -- so the gate compiles exactly the
    translation units the console render layer is made of, with the same flags.  The
    assertion carries both streams, so a failing check prints its own measured numbers.
    """
    BUILD_DIR.mkdir(parents=True, exist_ok=True)
    executable = _build(BUILD_DIR)
    assert executable == HARNESS, executable
    run = _run(executable)
    assert run.returncode == 0, f"the render harness failed:\n{run.stdout}\n{run.stderr}"
    assert not run.stderr.strip(), f"the render harness writes stderr:\n{run.stderr}"
    return run.stdout


def test_render_harness_compiles_and_runs(tmp_path: Path) -> None:
    """The acceptance gate: every unit compiles warning-free, the link is clean, the
    binary runs and exits 0, and nothing reaches stderr on the way."""
    executable = _build(tmp_path)
    assert executable.is_file(), executable
    run = _run(executable)
    assert run.returncode == 0, f"the render harness failed:\n{run.stdout}\n{run.stderr}"
    assert not run.stderr.strip(), f"the render harness writes stderr:\n{run.stderr}"
    checks, failures, result = _counters(run.stdout)
    assert failures == 0, f"the render harness failed its own checks:\n{run.stdout}"
    assert result == "PASS", run.stdout
    assert checks == len(ALL_CHECKS), f"the harness walked {checks} checks, {ALL_CHECKS} expected"
    assert all(row["state"] == "PASS" for row in _rows(run.stdout)), run.stdout


def test_render_harness_is_self_contained_portable_c() -> None:
    """No test framework, no JSON, no network: the harness reaches the render header,
    the sky header and libc math, stdio and string only."""
    text = MAIN_C.read_text(encoding="utf-8")
    includes = re.findall(r'^\s*#\s*include\s+[<"]([^">]+)[">]', text, re.MULTILINE)
    assert "src/render/starfield.h" in includes, includes
    assert "src/sky/sky.h" in includes, includes
    for forbidden in ("json", "curl", "socket", "popen", "system(", "TODO", "FIXME",
                      "placeholder", "skyfield", "libdragon", "dragon.h"):
        assert forbidden not in text, f"tests/c/render_main.c reaches {forbidden}"
    for entry_point in ("starfield_project(", "starfield_apply_view(",
                        "starfield_magnitude_scale(", "starfield_bv_to_rgb(",
                        "starfield_luma_order_pass(", "starfield_tonight_build(",
                        "starfield_twilight_rgb(", "starfield_star_fade(",
                        "starfield_view_readout("):
        assert entry_point in text, f"the harness never calls {entry_point[:-1]}"


@pytest.mark.parametrize("name", ALL_CHECKS)
def test_harness_prints_exactly_the_documented_check_set(harness_output: str, name: str) -> None:
    """One row per documented check, and no row this gate does not know about."""
    rows = _rows(harness_output)
    assert sum(1 for row in rows if row["name"] == name) == 1, (
        f"{name!r} printed {sum(1 for row in rows if row['name'] == name)} rows, "
        "exactly one expected"
    )


def test_projection_harness_reports_all_cases_pass(harness_output: str) -> None:
    """Every row of the projection, cull and off-screen groups is a PASS, and the run
    ends with zero failures."""
    rows = _rows(harness_output)
    checks, failures, result = _counters(harness_output)
    assert (checks, failures, result) == (len(ALL_CHECKS), 0, "PASS"), harness_output

    unknown = [row["line"] for row in rows if row["name"] == ""]
    assert not unknown, f"the harness printed rows this gate does not know: {unknown}"

    for group, names in CHECK_GROUPS:
        group_rows = [row for row in rows if row["name"] in names]
        assert len(group_rows) == len(names), (
            f"the {group} group printed {len(group_rows)} rows, {len(names)} expected: "
            f"{[row['line'] for row in group_rows]}"
        )
        missed = [row["line"] for row in group_rows if row["state"] != "PASS"]
        assert not missed, f"the {group} group has failing rows: {missed}"


def test_magnitude_mapping_harness_within_bounds(harness_output: str) -> None:
    """The magnitude group -- the [1, 3] px band, the non-increasing sweep and the four
    packed-range endpoint clamps -- is all PASS on the committed map."""
    rows = {row["name"]: row for row in _rows(harness_output) if row["name"] in MAGNITUDE_CHECKS}
    assert set(rows) == set(MAGNITUDE_CHECKS), sorted(set(MAGNITUDE_CHECKS) - set(rows))
    missed = [row["line"] for row in rows.values() if row["state"] != "PASS"]
    assert not missed, f"failing magnitude rows: {missed}"


@pytest.mark.parametrize(
    ("expectation", "moved"),
    [
        ("float_close(screen.x, 160.0f, CENTRE_EPS)", "float_close(screen.x, 161.0f, CENTRE_EPS)"),
        ("float_close(screen.y, 120.0f, CENTRE_EPS)", "float_close(screen.y, 121.0f, CENTRE_EPS)"),
    ],
)
def test_centre_projection_prints_the_screen_centre(
    tmp_path: Path, expectation: str, moved: str
) -> None:
    """The centre row's numbers, read off a harness whose own expectation was moved one
    pixel off the centre so it prints what it measured.

    Moving one of the two centre expectations is the perturbation: exactly the centre
    row fails, and the position it prints is the float32 projection of a star at the
    look direction -- the screen centre to within the print rounding.
    """
    run = _run_scratch(tmp_path, main_edits=((expectation, moved),))
    assert run.returncode == 1, f"a moved centre expectation still passed:\n{run.stdout}"
    assert not run.stderr.strip(), run.stderr

    centre = [row for row in _rows(run.stdout) if row["name"] == CENTRE_CHECKS[0]]
    assert len(centre) == 1, run.stdout
    assert centre[0]["state"] == "FAIL", centre[0]["line"]
    failed = [row["name"] for row in _rows(run.stdout) if row["state"] == "FAIL"]
    assert failed == list(CENTRE_CHECKS), failed

    detail = POSITION_DETAIL_RE.search(centre[0]["detail"])
    assert detail is not None, centre[0]["line"]
    x, y, visible = float(detail["x"]), float(detail["y"]), int(detail["visible"])
    assert visible == 1, centre[0]["line"]
    assert abs(x - CENTRE_X) <= TOL_PRINT_PX, (
        f"the look direction projects to x={x}, want the {CENTRE_X} screen centre "
        f"within {TOL_PRINT_PX} px"
    )
    assert abs(y - CENTRE_Y) <= TOL_PRINT_PX, (
        f"the look direction projects to y={y}, want the {CENTRE_Y} screen centre "
        f"within {TOL_PRINT_PX} px"
    )


@pytest.mark.parametrize("vmag", (0.1, 3.0, 6.5))
def test_sweep_sizes_are_the_linear_map_of_the_compiled_bounds(tmp_path: Path, vmag: float) -> None:
    """The magnitude rows compare real numbers: recompiling src/render/starfield.c with
    STARFIELD_SIZE_MIN moved to 4 px turns the sweep into an increasing one and prints
    the size at every sample, which is the linear map of the perturbed bounds.

    The band and monotonicity rows that PASS on the committed map are the same rows this
    perturbation makes fail, with printed neighbours one map step apart -- so their
    verdict on the committed build is a numeric one, not a name the harness prints.
    """
    size_min = 4.0
    bound_edit = (
        "#define STARFIELD_SIZE_MIN 1.0f",
        f"#define STARFIELD_SIZE_MIN {size_min}f",
    )
    run = _run_scratch(tmp_path, starfield_edits=(bound_edit,))
    assert run.returncode == 1, f"an increasing magnitude map still passed:\n{run.stdout}"
    assert not run.stderr.strip(), run.stderr

    rows = _rows(run.stdout)
    band = [
        BAND_DETAIL_RE.match(row["detail"])
        for row in rows
        if row["name"] == "magnitude: sweep stays within [1, 3] px" and row["state"] == "FAIL"
    ]
    step = [
        STEP_DETAIL_RE.match(row["detail"])
        for row in rows
        if row["name"] == "magnitude: sweep is non-increasing in vmag" and row["state"] == "FAIL"
    ]
    assert all(match is not None for match in band), [row["line"] for row in rows][:8]
    assert all(match is not None for match in step), [row["line"] for row in rows][:8]

    want = _oracle_size(vmag, size_min, SIZE_MAX_PX)
    printed = [m for m in band if m is not None and abs(float(m["vmag"]) - vmag) <= 1e-4]
    assert printed, f"the harness printed no band failure at vmag {vmag}"
    assert abs(float(printed[0]["size"]) - want) <= TOL_PRINT_PX, (
        f"vmag {vmag} printed size {printed[0]['size']}, the map of the perturbed bounds "
        f"says {want}, tolerance {TOL_PRINT_PX}"
    )

    pairs = [m for m in step if m is not None and abs(float(m["vmag"]) - vmag) <= 1e-4]
    assert pairs, f"the harness printed no monotonicity failure at vmag {vmag}"
    got, previous = float(pairs[0]["size"]), float(pairs[0]["prev_size"])
    assert got > previous, f"vmag {vmag}: {got} is not above the previous {previous}"
    assert got - previous >= _step_px(size_min, SIZE_MAX_PX) - 2 * TOL_PRINT_PX, (
        f"vmag {vmag}: {previous} -> {got} is a smaller step than the linear map's "
        f"{_step_px(size_min, SIZE_MAX_PX)} px per 0.1 magnitude"
    )


@pytest.mark.parametrize(("vmag", "name"), [(0.0, "magnitude: vmag 0.0 clamps to 3 px"),
                                            (-1.46, "magnitude: vmag below 0 clamps to 3 px")])
def test_endpoint_clamps_follow_the_compiled_size_bound(
    tmp_path: Path, vmag: float, name: str
) -> None:
    """The packed-range clamps read the compiled bound, not a number typed into the
    harness: moving STARFIELD_SIZE_MAX to 2.5 px moves every printed size at the dim end
    onto the bound it is clamped to, and leaves the bright end's 1 px clamps passing."""
    size_max = 2.5
    bound_edit = (
        "#define STARFIELD_SIZE_MAX 3.0f",
        f"#define STARFIELD_SIZE_MAX {size_max}f",
    )
    run = _run_scratch(tmp_path, starfield_edits=(bound_edit,))
    assert run.returncode == 1, f"a moved size bound still passed:\n{run.stdout}"
    assert not run.stderr.strip(), run.stderr

    rows = {row["name"]: row for row in _rows(run.stdout) if row["name"] in MAGNITUDE_CHECKS}
    assert set(rows) == set(MAGNITUDE_CHECKS), sorted(rows)
    moved_end = [row for row in rows.values() if row["state"] == "FAIL"]
    assert {row["name"] for row in moved_end} == {
        "magnitude: vmag 0.0 clamps to 3 px",
        "magnitude: vmag below 0 clamps to 3 px",
    }, [row["line"] for row in moved_end]

    row = rows[name]
    detail = SIZE_DETAIL_RE.search(row["detail"])
    assert detail is not None, row["line"]
    assert abs(float(detail["vmag"]) - vmag) <= 1e-4, row["line"]
    want = _oracle_size(vmag, SIZE_MIN_PX, size_max)
    assert abs(float(detail["size"]) - want) <= TOL_PRINT_PX, (
        f"vmag {vmag} printed size {detail['size']}, the map of the {size_max} px bound "
        f"says {want}, tolerance {TOL_PRINT_PX}"
    )
    for other in ("magnitude: vmag 6.5 clamps to 1 px", "magnitude: vmag above 6.5 clamps to 1 px"):
        assert rows[other]["state"] == "PASS", rows[other]["line"]


# ---- the tint (starfield_bv_to_rgb) --------------------------------------------------

# Every gate constant the compiled mapping also names, so the reference cannot be tuned
# to a build while the build moves on underneath it.
TINT_SOURCE_DEFINES = {
    TINT_BV_MIN: "STARFIELD_BV_MIN",
    TINT_BV_MAX: "STARFIELD_BV_MAX",
    TINT_TEMP_SCALE: "STARFIELD_BV_TEMP_SCALE",
    TINT_TEMP_FACTOR: "STARFIELD_BV_TEMP_FACTOR",
    TINT_TEMP_OFFSET_NEAR: "STARFIELD_BV_TEMP_OFFSET_NEAR",
    TINT_TEMP_OFFSET_FAR: "STARFIELD_BV_TEMP_OFFSET_FAR",
    TINT_TEMP_UNITS: "STARFIELD_BV_TEMP_UNITS",
    TINT_HELLAND_SPLIT: "STARFIELD_HELLAND_SPLIT",
    TINT_HELLAND_BLUE_ZERO: "STARFIELD_HELLAND_BLUE_ZERO",
    TINT_HELLAND_RED_WARM: "STARFIELD_HELLAND_RED_WARM",
    TINT_HELLAND_RED_WARM_EXPONENT: "STARFIELD_HELLAND_RED_WARM_EXPONENT",
    TINT_HELLAND_GREEN_COOL: "STARFIELD_HELLAND_GREEN_COOL",
    TINT_HELLAND_GREEN_COOL_OFFSET: "STARFIELD_HELLAND_GREEN_COOL_OFFSET",
    TINT_HELLAND_GREEN_WARM: "STARFIELD_HELLAND_GREEN_WARM",
    TINT_HELLAND_GREEN_WARM_EXPONENT: "STARFIELD_HELLAND_GREEN_WARM_EXPONENT",
    TINT_HELLAND_BLUE_COOL: "STARFIELD_HELLAND_BLUE_COOL",
    TINT_HELLAND_BLUE_COOL_OFFSET: "STARFIELD_HELLAND_BLUE_COOL_OFFSET",
    TINT_HELLAND_BLUE_SHIFT: "STARFIELD_HELLAND_BLUE_SHIFT",
    TINT_HELLAND_TEMP_SHIFT: "STARFIELD_HELLAND_TEMP_SHIFT",
    TINT_CHANNEL_MIN: "STARFIELD_CHANNEL_MIN",
    TINT_CHANNEL_MAX: "STARFIELD_CHANNEL_MAX",
    TINT_BOOST: "STARFIELD_CHROMA_BOOST",
    TINT_BOOST_MIN: "STARFIELD_CHROMA_BOOST_MIN",
    TINT_BOOST_MAX: "STARFIELD_CHROMA_BOOST_MAX",
}

BOOST_MIN_EDIT = (
    "#define STARFIELD_CHROMA_BOOST 1.5f",
    "#define STARFIELD_CHROMA_BOOST 1.0f",
)
BOOST_MAX_EDITS = (
    BOOST_MIN_EDIT[0],
    "#define STARFIELD_CHROMA_BOOST 2.0f",
)
BOOST_MAX_BOUND_EDITS = (
    "#define STARFIELD_CHROMA_BOOST_MAX 1.5f",
    "#define STARFIELD_CHROMA_BOOST_MAX 2.0f",
)
CAP_OFF_EDIT = (
    "    limit = grey / -deviation;",
    "    limit = scale + grey * 0.0f;",
)
BV_MAX_MOVED_EDIT = (
    "#define STARFIELD_BV_MAX 4.0f",
    "#define STARFIELD_BV_MAX 5.0f",
)
NAN_GUARD_OFF_EDIT = (
    """    if ((bv_bits & STARFIELD_FLOAT32_EXPONENT_BITS) == STARFIELD_FLOAT32_EXPONENT_BITS &&
        (bv_bits & STARFIELD_FLOAT32_MANTISSA_BITS) != 0u) {""",
    "    if (bv_bits != 0u && grey < 0.0f) {",
)
GREY_CLAMP_OFF_EDIT = (
    """    grey_level = grey;
    if (grey_level < STARFIELD_CHANNEL_MIN) {
        grey_level = STARFIELD_CHANNEL_MIN;
    }
    if (grey_level > STARFIELD_CHANNEL_MAX) {
        grey_level = STARFIELD_CHANNEL_MAX;
    }""",
    "    grey_level = grey;",
)

# The cases the harness prints: the three single colours it names, 21 sweep samples, the
# grey ramp of 12 levels at 5 colours, two colour indices past the packed range, the NaN
# colour index, and two greys past the 8-bit range.
TINT_ROW_COUNT = 3 + 21 + 12 * 5 + 2 + 1 + 2


def _tint_rows_at(rows: list[dict[str, object]], grey: float) -> list[dict[str, object]]:
    return [row for row in rows if row["grey"] == grey]


def test_tint_gate_constants_match_the_compiled_source() -> None:
    """The double reference and src/render/starfield.c name the same numbers."""
    for value, define in TINT_SOURCE_DEFINES.items():
        compiled = _compiled_tint_define(define)
        assert compiled == value, f"{define} compiles as {compiled}, the gate says {value}"
    weights = sum(_compiled_tint_define(name) for name in (
        "STARFIELD_REC601_LUMA_RED", "STARFIELD_REC601_LUMA_GREEN", "STARFIELD_REC601_LUMA_BLUE",
    ))
    assert abs(weights - 1.0) <= 1e-9, (
        f"the luma weights compile to {weights}, and only weights summing to 1 let a tint "
        "keep the grey it was given"
    )
    assert TINT_BOOST_MIN <= TINT_BOOST <= TINT_BOOST_MAX, (TINT_BOOST_MIN, TINT_BOOST,
                                                             TINT_BOOST_MAX)


def test_tint_rows_are_the_double_mapping(harness_output: str) -> None:
    """Every printed byte, against the same mapping restated in double."""
    rows = _tint_rows(harness_output)
    assert len(rows) == TINT_ROW_COUNT, f"{len(rows)} tint rows, {TINT_ROW_COUNT} expected"
    assert [row["case"] for row in rows] == list(range(TINT_ROW_COUNT)), rows
    worst = 0
    for row in rows:
        want = _tint_reference(row["bv"], row["grey"])
        diff = _byte_diff(want, row["rgb"])
        worst = max(worst, diff)
        assert diff <= TINT_BYTE_TOL, (
            f"case {row['case']} bv={row['bv']} grey={row['grey']} printed {row['rgb']}, "
            f"the double mapping says {want}, tolerance {TINT_BYTE_TOL} byte"
        )
    assert worst == 0, f"the float32 mapping drifted {worst} bytes from the double one"


def test_tint_hue_ordering_and_chroma_gap(harness_output: str) -> None:
    """Blue-white at one end, red at the other, saturation at both, and a hue that only
    warms as the colour index warms -- on each side of the branch the fit joins at
    6600 K."""
    rows = _tint_rows_at(_tint_rows(harness_output), 160.0)
    by_bv: dict[float, tuple[int, int, int]] = {}
    for row in rows:
        by_bv.setdefault(row["bv"], row["rgb"])

    cold = by_bv[-0.4]
    assert cold[2] > cold[0] and cold[2] > cold[1], cold
    assert cold[2] - cold[0] >= TINT_CHROMA_GAP_MIN, cold
    warm = by_bv[2.0]
    assert warm[0] > warm[2] and warm[0] > warm[1], warm
    assert warm[0] - warm[2] >= TINT_CHROMA_GAP_MIN, warm
    neutral = by_bv[TINT_NEUTRAL_BV]
    spread = max(neutral) - min(neutral)
    assert spread <= TINT_NEUTRAL_SPREAD_MAX, (neutral, spread)

    for bv in sorted(by_bv):
        if bv <= 2.0:
            assert all(0 < byte < 255 for byte in by_bv[bv]), (bv, by_bv[bv])

    for side in (lambda bv: bv <= TINT_BRANCH_BV, lambda bv: bv >= TINT_BRANCH_BV):
        ordered = [by_bv[bv] for bv in sorted(by_bv) if side(bv)]
        assert len(ordered) > 2, ordered
        for earlier, later in itertools.pairwise(ordered):
            assert later[0] >= earlier[0], (earlier, later)
            assert later[2] <= earlier[2], (earlier, later)


def test_tint_luma_stays_at_the_grey_it_was_given(harness_output: str) -> None:
    """The rule the magnitude layer depends on: a tint costs brightness rather than
    buying it.  Luma never exceeds the grey it was given (past byte rounding), it equals
    it whenever no channel had to be clamped at 255, and where one was, the loss is
    bounded."""
    for row in _tint_rows(harness_output):
        luma = _tint_luma(row["rgb"])
        grey = min(max(row["grey"], TINT_CHANNEL_MIN), TINT_CHANNEL_MAX)
        assert luma <= grey + TINT_LUMA_EPS, (row, luma)
        if 255 in row["rgb"]:
            assert grey - luma <= TINT_LUMA_DROP_MAX, (row, luma)
        else:
            assert abs(luma - grey) <= TINT_LUMA_EPS, (row, luma)


def test_tint_grey_ramp_luma_is_monotonic(harness_output: str) -> None:
    """Along the grey ramp of the magnitude layer, at a fixed colour, the tinted luma
    never goes backwards: a bigger, brighter star is never dimmer than a smaller one."""
    rows = _tint_rows(harness_output)
    greys = (0.0, 96.0, 112.0, 128.0, 144.0, 160.0, 176.0, 192.0, 208.0, 224.0, 240.0, 255.0)
    colours = sorted({row["bv"] for row in rows
                      if row["grey"] == 0.0 and not row["nan"]})
    assert len(colours) >= 5, colours
    for bv in colours:
        by_grey: dict[float, dict[str, object]] = {}
        for row in rows:
            if row["bv"] == bv and row["grey"] in greys:
                by_grey.setdefault(row["grey"], row)
        ramp = [by_grey[grey] for grey in greys]
        assert sorted(by_grey) == list(greys), (bv, sorted(by_grey))
        lumas = [_tint_luma(row["rgb"]) for row in ramp]
        for earlier, later in itertools.pairwise(lumas):
            assert later >= earlier, (bv, earlier, later)


def test_tint_nan_and_out_of_range_rows(harness_output: str) -> None:
    """The NaN colour index is drawn untinted at its grey, and a colour index past either
    end of the packed range takes the colour of the end it is past -- the same rule
    starfield_magnitude_scale applies to magnitudes."""
    rows = _tint_rows(harness_output)
    nan_rows = [row for row in rows if row["nan"]]
    assert len(nan_rows) == 1, rows
    assert nan_rows[0]["rgb"] == (160, 160, 160), nan_rows[0]

    def at(bv: float) -> tuple[int, int, int]:
        matches = [row["rgb"] for row in rows if row["grey"] == 255.0 and row["bv"] == bv]
        assert len(matches) == 1, (bv, rows)
        return matches[0]

    assert at(-5.0) == at(TINT_BV_MIN), (at(-5.0), at(TINT_BV_MIN))
    assert at(9.0) == at(TINT_BV_MAX), (at(9.0), at(TINT_BV_MAX))
    assert at(TINT_BV_MIN)[2] > at(TINT_BV_MIN)[0], at(TINT_BV_MIN)
    assert at(TINT_BV_MAX)[0] > at(TINT_BV_MAX)[2], at(TINT_BV_MAX)


@pytest.mark.parametrize("boost, edits", (
    (1.0, (BOOST_MIN_EDIT,)),
    (2.0, (BOOST_MAX_EDITS, BOOST_MAX_BOUND_EDITS)),
))
def test_tint_chroma_boost_is_load_bearing(tmp_path: Path, boost: float,
                                           edits: tuple[tuple[str, str], ...]) -> None:
    """The boost is what the saturation is, and its documented bounds are what keeps it
    from being too much or too little: at its minimum the blue-white chroma gap row fails,
    above its maximum the mid-range colours saturate and the bounds row fails.  Every
    printed row of both scratch builds is the double mapping with that boost, which is
    what proves the reference models the compiled mapping rather than one build."""
    run = _run_scratch(tmp_path, starfield_edits=tuple(edits))
    assert run.returncode == 1, f"a moved chroma boost still passed:\n{run.stdout}"
    assert not run.stderr.strip(), run.stderr

    failed = {row["name"] for row in _rows(run.stdout) if row["state"] == "FAIL"}
    if boost < TINT_BOOST:
        gap_row = ("tint: chroma gap at the blue-white end of the colour sweep "
                   "is at least 100 channels")
        assert gap_row in failed, run.stdout
    else:
        bounds_row = ("tint: colours up to B-V 2.0 at grey 160 keep every channel "
                      "off the 0 and 255 bounds")
        assert bounds_row in failed, run.stdout

    moved = 0
    for row in _tint_rows(run.stdout):
        want = _tint_reference(row["bv"], row["grey"], boost=boost)
        diff = _byte_diff(want, row["rgb"])
        assert diff <= TINT_BYTE_TOL, (row, want, boost)
        committed = _tint_reference(row["bv"], row["grey"])
        moved = max(moved, _byte_diff(committed, row["rgb"]))
    assert moved > TINT_BYTE_TOL, f"boost {boost} did not change any printed byte"


def test_tint_black_floor_cap_is_load_bearing(tmp_path: Path) -> None:
    """Removing the cap that keeps a channel at grey out of the bottom of the 8-bit range
    makes a star at grey 0 coloured and its luma 12 to 45 above the black it was drawn at,
    and a star at grey 96 brighter than its grey: the rows that hold luma at the grey they
    were given fail, and every printed byte is the double mapping without the cap."""
    run = _run_scratch(tmp_path, starfield_edits=(CAP_OFF_EDIT,))
    assert run.returncode == 1, f"an uncapped tint still passed:\n{run.stdout}"
    assert not run.stderr.strip(), run.stderr

    failed = {row["name"] for row in _rows(run.stdout) if row["state"] == "FAIL"}
    assert "tint: a star at grey 0 is black at every colour" in failed, run.stdout
    luma_row = "tint: luma never rises more than 1 above the grey the star is drawn at"
    assert luma_row in failed, run.stdout
    for row in _tint_rows(run.stdout):
        want = _tint_reference(row["bv"], row["grey"], cap=False)
        diff = _byte_diff(want, row["rgb"])
        assert diff <= TINT_BYTE_TOL, (row, want)


def test_tint_packed_range_clamp_is_load_bearing(tmp_path: Path) -> None:
    """Moving the high end of the packed B-V range moves the colour a star past it is
    drawn in: the out-of-range row fails because the clamped colour no longer is the one
    at the end of the range the harness names, and every printed byte follows the moved
    clamp."""
    moved = 5.0
    run = _run_scratch(tmp_path, starfield_edits=(BV_MAX_MOVED_EDIT,))
    assert run.returncode == 1, f"a moved B-V clamp still passed:\n{run.stdout}"
    assert not run.stderr.strip(), run.stderr

    failed = {row["name"] for row in _rows(run.stdout) if row["state"] == "FAIL"}
    high_row = "tint: a colour index above the packed range gives the colour of the high end"
    low_row = "tint: a colour index below the packed range gives the colour of the low end"
    assert high_row in failed, run.stdout
    assert low_row not in failed, run.stdout
    for row in _tint_rows(run.stdout):
        want = _tint_reference(row["bv"], row["grey"], bv_max=moved)
        diff = _byte_diff(want, row["rgb"])
        assert diff <= TINT_BYTE_TOL, (row, want, moved)


def test_tint_nan_guard_is_load_bearing(tmp_path: Path) -> None:
    """Without the NaN test the colour index of a star BSC5 gives none for reaches the
    fits: the guard's bit test is replaced by one no harness case can satisfy (the sentinel's
    bits are never seen with a negative grey), so the run stops at the assertion that
    documents why a temperature below the point where the fit runs out of blue light may
    never get there, and no tinted star is drawn from a NaN at all."""
    run = _run_scratch(tmp_path, starfield_edits=(NAN_GUARD_OFF_EDIT,))
    assert run.returncode != 0, f"a tint built without its NaN test finished:\n{run.stdout}"
    assert "Assertion" in run.stderr and "STARFIELD_HELLAND_BLUE_SHIFT" in run.stderr, run.stderr
    assert not re.search(r"^result PASS$", run.stdout, re.MULTILINE), run.stdout


def test_tint_grey_clamp_is_load_bearing(tmp_path: Path) -> None:
    """Without the grey clamp the black-floor cap divides by a channel deviation to find
    the scale at which that channel reaches 0 with a negative grey, which is a negative
    scale: the star ends up tinted about a black it was never given, and a grey above 255
    tints about a white the frame buffer cannot hold.  Both printed bytes move."""
    run = _run_scratch(tmp_path, starfield_edits=(GREY_CLAMP_OFF_EDIT,))
    assert run.returncode == 1, f"a tint built without its grey clamp passed:\n{run.stdout}"
    assert not run.stderr.strip(), run.stderr

    failed = {row["name"] for row in _rows(run.stdout) if row["state"] == "FAIL"}
    black_row = "tint: a grey below the 8-bit range is clamped to black"
    white_row = "tint: a grey above the 8-bit range is clamped to the colour of grey 255"
    assert black_row in failed, run.stdout
    assert white_row in failed, run.stdout

    moved = 0
    for row in _tint_rows(run.stdout):
        if row["grey"] < 0.0 or row["grey"] > TINT_CHANNEL_MAX:
            want = _tint_reference(row["bv"], row["grey"])
            moved = max(moved, _byte_diff(want, row["rgb"]))
    assert moved > TINT_BYTE_TOL, "the removed grey clamp changed no printed byte"


# ---- the body placement oracle -------------------------------------------------

# The instant the harness computes the bodies at: the one rom/main.c fixes
# (docs/specs/N64P-3-prd.yaml), read as UT1 under the same DUT1 = 0 policy
# src/sky/time.c uses, so the reference and the rows are asked at one date.
BODY_INSTANT = datetime(2026, 11, 29, 3, 0, 0, tzinfo=UTC)

# The bands the body rows are held to, each the measured budget its body already
# carries in the sky oracle tests: the Sun's 0.05 deg (TOL_SUN_DEG of
# tests/test_oracle_sun_moon.py -- the row is the geocentric apparent place, and
# the topocentric parallax it omits is 8.8 arcsec), the Moon's 0.3 deg
# (TOL_MOON_DEG there -- the row is the geocentric place sky_moon_altaz reports,
# and the topocentric gap that test measures reaches 1.1 deg and is not this row's
# to absorb), and the planets' 0.5 deg (TOL_PLANET_ALT_AZ_DEG of
# tests/test_oracle_planets.py -- the rows are the geometric places the Keplerian
# table gives, and the light time and aberration they omit are the 0.025 deg and
# 22 arcsec residuals recorded there).
TOL_BODY_SUN_DEG = 0.05
TOL_BODY_MOON_DEG = 0.3
TOL_BODY_PLANET_DEG = 0.5

# The names Skyfield's DE421 kernel holds the bodies under, the same rule
# tests/test_oracle_planets.py's _kernel_name applies: the outer bodies are
# barycenters in the kernel.
BODY_KERNEL_BARYCENTRAL = frozenset({"jupiter", "saturn", "uranus", "neptune", "pluto"})


def _kernel_name(name: str) -> str:
    """Return the name the DE421 kernel holds *name* under."""
    return f"{name} barycenter" if name in BODY_KERNEL_BARYCENTRAL else name


def _azimuth_gap_degrees(first: float, second: float) -> float:
    """Return the smallest angle between two azimuths, wrapping at 360 degrees."""
    gap = abs(first - second) % 360.0
    return min(gap, 360.0 - gap)


def _body_reference(name: str, jd: float, oracle, beacon) -> tuple[float, float]:
    """Return the Skyfield altitude and azimuth the harness row for *name* is held to.

    The Sun and the five planets come from ``oracle.skyfield_altaz`` -- the
    unrefracted topocentric apparent place, the reference the sun and planet
    oracle tests already hold the model to.  The Moon's row is the **geocentric**
    place, because sky_moon_altaz reports the geocentre's, so its reference is
    Skyfield's geocentric apparent place of date put through the same sidereal
    time and horizon conversion tests/test_oracle_sun_moon.py uses for the same
    comparison.
    """
    if name == "moon":
        ephemeris = oracle.ephemeris()
        moment = oracle.time_at(jd)
        geocentric = ephemeris["earth"].at(moment).observe(ephemeris["moon"]).apparent()
        ra, dec, _distance = geocentric.radec(epoch="date")
        sidereal_hours = timeutils.lst_hours(timeutils.gmst_hours(jd), beacon.longitude_degrees)
        altitude, azimuth = coordinates.altaz_from_equatorial(
            float(ra.hours), float(dec.degrees), sidereal_hours, beacon.latitude_degrees
        )
        return altitude, azimuth
    reading = oracle.skyfield_altaz(_kernel_name(name), jd)
    return reading.altitude_degrees, reading.azimuth_degrees


def test_body_placement_rows_match_skyfield(oracle, beacon, harness_output: str) -> None:
    """The seven body rows are the places Skyfield says, within each body's band.

    Tolerances: ``TOL_BODY_SUN_DEG`` (0.05 deg) on the Sun, ``TOL_BODY_MOON_DEG``
    (0.3 deg) on the Moon and ``TOL_BODY_PLANET_DEG`` (0.5 deg) on each of the five
    planets, altitude and azimuth alike, azimuth taken the short way round.  The
    harness computed the rows at ``BODY_INSTANT`` over Beacon through the same
    three entry points rom/main.c's bodies_precompute uses; this gate asks Skyfield
    over data/de421.bsp at the same instant and holds every printed number to the
    band above, so a body whose place drifts -- a swapped name, a wrong entry
    point, an instant that moved -- fails here and not only on screen.
    """
    rows = {match["name"]: match for match in BODY_ROW_RE.finditer(harness_output)}
    assert set(rows) == set(BODY_NAMES), sorted(set(BODY_NAMES) - set(rows))
    jd = timeutils.julian_date_from_utc(BODY_INSTANT)
    for name in BODY_NAMES:
        want_altitude, want_azimuth = _body_reference(name, jd, oracle, beacon)
        tolerance = (
            TOL_BODY_SUN_DEG if name == "sun"
            else TOL_BODY_MOON_DEG if name == "moon"
            else TOL_BODY_PLANET_DEG
        )
        altitude = float(rows[name]["alt"])
        azimuth = float(rows[name]["az"])
        assert abs(altitude - want_altitude) <= tolerance, (
            f"{name}: harness altitude {altitude:.6f} deg is more than {tolerance} deg "
            f"from the Skyfield reference {want_altitude:.6f} deg at {BODY_INSTANT}"
        )
        assert _azimuth_gap_degrees(azimuth, want_azimuth) <= tolerance, (
            f"{name}: harness azimuth {azimuth:.6f} deg is more than {tolerance} deg "
            f"from the Skyfield reference {want_azimuth:.6f} deg at {BODY_INSTANT}"
        )


def test_title_safe_rows_are_the_double_rectangle(harness_output: str) -> None:
    """Every printed title-safe verdict, against the same rectangle restated in
    double from the header's margins -- and the header, the glyph metrics and the
    row set held to the numbers the PRD and the harness's own case table fix."""
    margin_x = _header_define("STARFIELD_TITLE_SAFE_MARGIN_X")
    margin_y = _header_define("STARFIELD_TITLE_SAFE_MARGIN_Y")
    assert margin_x == TITLE_SAFE_MARGIN_X_PX, (
        f"STARFIELD_TITLE_SAFE_MARGIN_X is {margin_x}, the PRD's Decision says "
        f"{TITLE_SAFE_MARGIN_X_PX}"
    )
    assert margin_y == TITLE_SAFE_MARGIN_Y_PX, (
        f"STARFIELD_TITLE_SAFE_MARGIN_Y is {margin_y}, the PRD's Decision says "
        f"{TITLE_SAFE_MARGIN_Y_PX}"
    )
    advance = _header_define("STARFIELD_GLYPH_ADVANCE_PX")
    height = _header_define("STARFIELD_GLYPH_HEIGHT_PX")
    assert (advance, height) == (GLYPH_ADVANCE_PX, GLYPH_HEIGHT_PX), (
        f"the glyph metrics are {(advance, height)}, the debug font's are "
        f"{(GLYPH_ADVANCE_PX, GLYPH_HEIGHT_PX)}"
    )

    rows = [match.groupdict() for match in TITLE_SAFE_ROW_RE.finditer(harness_output)]
    assert len(rows) == TITLE_SAFE_ROW_COUNT, (
        f"{len(rows)} titlesafe rows, {TITLE_SAFE_ROW_COUNT} expected"
    )
    assert [int(row["case"]) for row in rows] == list(range(TITLE_SAFE_ROW_COUNT)), rows
    assert {row["inside"] for row in rows} == {"0", "1"}, (
        "the title-safe cases are all inside="
        f"{rows[0]['inside'] if rows else 'none'}: the set must witness both the safe "
        "side and the past-a-bound side of the rectangle"
    )
    for row in rows:
        x = float(row["x"])
        y = float(row["y"])
        chars = int(row["chars"])
        row_advance = float(row["advance"])
        row_height = float(row["height"])
        assert (row_advance, row_height) == (advance, height), (
            f"case {row['case']} was measured at advance={row_advance} "
            f"height={row_height}, not the header's glyph metrics "
            f"{(advance, height)}"
        )
        want = int(
            x >= margin_x
            and x + chars * row_advance <= SCREEN_WIDTH_PX - margin_x
            and y - row_height >= margin_y
            and y <= SCREEN_HEIGHT_PX - margin_y
        )
        assert int(row["inside"]) == want, (
            f"case {row['case']} x={x} y={y} chars={chars} printed "
            f"inside={row['inside']}, the rectangle against the {margin_x} px / "
            f"{margin_y} px margins says {want}"
        )


def test_horizon_rows_follow_the_clip_contract(harness_output: str) -> None:
    """Every printed horizon row against the clip contract
    docs/specs/N64P-11-prd.yaml EPIC-1 states: the seven fixed views in order,
    both verdicts witnessed, every coordinate finite, a visible row's two
    endpoints inside the 0..320 x 0..240 frame and level with each other, and
    a not-visible row's four coordinates zeroed.  The frame bounds are the
    screen the row regex and the title-safe rectangle above already use; a
    NaN or an infinity endpoint fails the row count above first, because the
    regex only matches finite decimals, and this test holds the contract on
    every number that does parse."""
    rows = [match.groupdict() for match in HORIZON_ROW_RE.finditer(harness_output)]
    assert len(rows) == HORIZON_ROW_COUNT, (
        f"{len(rows)} horizon rows, {HORIZON_ROW_COUNT} expected"
    )
    assert [int(row["case"]) for row in rows] == list(range(HORIZON_ROW_COUNT)), rows
    assert {row["visible"] for row in rows} == {"0", "1"}, (
        "the horizon cases are all visible="
        f"{rows[0]['visible'] if rows else 'none'}: the set must witness both "
        "the crossing views and the rejected ones"
    )
    for row in rows:
        coords = {name: float(row[name]) for name in ("x0", "y0", "x1", "y1")}
        assert all(math.isfinite(value) for value in coords.values()), (
            f"case {row['case']} printed a non-finite endpoint: {coords}"
        )
        if row["visible"] == "1":
            assert (
                0.0 <= coords["x0"] <= SCREEN_WIDTH_PX
                and 0.0 <= coords["y0"] <= SCREEN_HEIGHT_PX
                and 0.0 <= coords["x1"] <= SCREEN_WIDTH_PX
                and 0.0 <= coords["y1"] <= SCREEN_HEIGHT_PX
            ), f"case {row['case']} visible endpoint outside the frame: {coords}"
            assert abs(coords["y0"] - coords["y1"]) <= 1e-3, (
                f"case {row['case']} visible line is not level: {coords}"
            )
        else:
            assert all(value == 0.0 for value in coords.values()), (
                f"case {row['case']} not visible but carries coordinates: {coords}"
            )


def test_compass_rows_cover_the_four_views_and_the_witnesses(
    harness_output: str,
) -> None:
    """Every printed compass row: the 37 fixed placements in order -- the
    four named views of eight azimuths each plus the five witness placements
    tests/c/render_main.c's case table documents -- both verdicts witnessed,
    no non-finite coordinate (the regex only matches finite decimals, so one
    fails the row count first), a visible row's baseline inside the 320x240
    screen, and a not-visible row's x and y at 0, the zeroed record the
    placement contract leaves.  The row-level oracle that recomputes the
    visible flags and x/y from the gnomonic projection is the companion gate
    EPIC-2 names; this test holds the row set and the contract that needs no
    projection to restate."""
    rows = [match.groupdict() for match in COMPASS_ROW_RE.finditer(harness_output)]
    assert len(rows) == COMPASS_ROW_COUNT, (
        f"{len(rows)} compass rows, {COMPASS_ROW_COUNT} expected"
    )
    assert [int(row["case"]) for row in rows] == list(range(COMPASS_ROW_COUNT)), rows
    assert {row["visible"] for row in rows} == {"0", "1"}, (
        "the compass cases are all visible="
        f"{rows[0]['visible'] if rows else 'none'}: the set must witness both "
        "the placed points and the culled ones"
    )
    for row in rows:
        x = float(row["x"])
        y = float(row["y"])
        assert math.isfinite(x) and math.isfinite(y), (
            f"case {row['case']} printed a non-finite placement: x={x} y={y}"
        )
        if row["visible"] == "1":
            assert (
                0.0 <= x <= SCREEN_WIDTH_PX - 1.0
                and 0.0 <= y <= SCREEN_HEIGHT_PX - 1.0
            ), f"case {row['case']} visible baseline outside the screen: x={x} y={y}"
        else:
            assert x == 0.0 and y == 0.0, (
                f"case {row['case']} not visible but carries coordinates: "
                f"x={x} y={y}"
            )


def test_the_general_horizon_path_computes_the_same_line(
    harness_output: str, tmp_path: Path
) -> None:
    """The general four-edge path of starfield_horizon_line, exercised by
    zeroing its near-zero band.  The band's su_r test is the level shortcut's
    entry condition, and the basis' right vector is horizontal by
    construction, so every view starfield_build_basis produces takes the
    shortcut: su_r is the float32 rounding of zero for the az 0 cases and of
    a nonzero product for the az 90 case.  Replacing STARFIELD_HORIZON_EPSILON
    with 0.0f removes the shortcut for the az 90 case -- its su_r is above
    zero -- so that case runs the general path, collecting the line from all
    four frame borders instead of the two x edges, and the run must hold:
    every check still passes and all seven horizon rows are byte for byte
    what the committed build prints.  The general path is the same line the
    shortcut solves, computed the long way, which is what makes the shortcut
    an optimisation and not a second model.  (The corner double-count the
    kept-list deduplication also guards -- a line meeting two edges at one
    frame corner -- needs a tilted line, which no basis starfield_build_basis
    produces, so it is unreachable from a documented-contract input and no
    printed row can witness it; the deduplication is held by the source, not
    by a row.)"""
    run = _run_scratch(
        tmp_path,
        starfield_edits=(
            ("#define STARFIELD_HORIZON_EPSILON 1e-6f",
             "#define STARFIELD_HORIZON_EPSILON 0.0f"),
        ),
    )
    assert run.returncode == 0, f"the perturbed render harness failed:\n{run.stdout}\n{run.stderr}"
    assert not run.stderr.strip(), f"the perturbed render harness writes stderr:\n{run.stderr}"
    checks, failures, result = _counters(run.stdout)
    assert (checks, failures, result) == (len(ALL_CHECKS), 0, "PASS"), run.stdout
    committed_rows = [match.group(0) for match in HORIZON_ROW_RE.finditer(harness_output)]
    perturbed_rows = [match.group(0) for match in HORIZON_ROW_RE.finditer(run.stdout)]
    assert perturbed_rows == committed_rows, (
        "the general horizon path printed different rows from the level "
        f"shortcut:\ncommitted: {committed_rows}\nperturbed: {perturbed_rows}"
    )


def test_readout_rows_cover_the_named_views(harness_output: str) -> None:
    """The harness prints one `readout` row per named view, in table order.

    The row regex only matches finite decimal numbers, so a row whose az or
    alt cannot be read back fails the count check below.  The exact-string
    oracle over the text column is tests/test_label_harness_c.py's companion
    gate; this test holds the row set's shape: READOUT_ROW_COUNT rows, cases
    numbered 0..READOUT_ROW_COUNT - 1 in order, every view
    docs/specs/N64P-11-prd.yaml EPIC-4 / US-8 names expressly present -- the
    panel's example az 180 alt 30, the two axis views, the high east and the
    compass gate's west view -- and no row's text empty, which a formatter
    that wrote nothing at all would print.
    """
    rows = {
        int(match["case"]): match
        for match in READOUT_ROW_RE.finditer(harness_output)
    }
    assert len(rows) == READOUT_ROW_COUNT, (
        f"the harness printed {len(rows)} readout rows, {READOUT_ROW_COUNT} "
        f"expected:\n{harness_output}"
    )
    assert sorted(rows) == list(range(READOUT_ROW_COUNT)), (
        f"the readout rows are misordered or carry gaps: {sorted(rows)}"
    )
    views = {(float(row["az"]), float(row["alt"])) for row in rows.values()}
    for view in ((180.0, 30.0), (0.0, 0.0), (359.0, -1.0), (100.0, 89.0),
                 (270.0, -15.0)):
        assert view in views, (
            f"the readout rows do not carry the named view az={view[0]} "
            f"alt={view[1]}"
        )
    for row in rows.values():
        assert row["text"], (
            f"case {row['case']} (az={row['az']} alt={row['alt']}) printed an "
            "empty direction line, as a formatter that wrote nothing would"
        )
