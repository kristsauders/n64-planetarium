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

* the per-rung projection rows of docs/specs/N64P-12-prd.yaml EPIC-4 print one
  `zoomrow` data row per rung per kind -- centre, rung-edge, beyond-cull,
  horizon and compass -- plus the rung-4-subset-of-rung-0 visibility pair, and
  this file holds the row set, the contract the harness's own checks state, and
  the rung oracle the EPIC-4 Decision extends this file with (not a per-ticket
  copy): the oracle's constants are read out of the sources rather than
  restated, it recomputes every row's x/y in double from the row's own az/alt
  and its rung's gnomonic half-field tangents, holds the visible flags exactly
  -- the beyond-cull row visible 0 at every rung, the rung-4 pair against the
  oracle's recomputed screen-bounds test -- and holds the positions to the
  1e-3 px band stated next to each test, with the perturbation builds (a wrong
   rung tangent, a widened guard band) proving the oracle rejects rows the
   committed rules would not print.

* the narrow-rung edge rows of docs/specs/N64P-12-prd.yaml EPIC-3 / US-4
  print one `segrow` data row per segment kind per rung (four kinds: both
  endpoints inside the field, a below-horizon endpoint, a behind-view
  endpoint, an endpoint the narrowest rung pushes past the unwidened guard
  band), one `labrow` row per label anchor per rung (two anchors that land
  inside the reserved readout rectangle at the narrow rungs) and one
  `cmprow` row per rung (the S compass point through a near-horizon view,
  whose text rectangle crosses the title-safe bottom bound at the narrowest
  rung).  This file holds the row set and the verdict contract, recomputes
  every row with the same double oracle extended with the whole-segment,
  label and compass rules -- the guard band, the reserved rectangle and the
  title-safe bounds read out of the sources, not restated -- and proves the
  skips are the rules they name: the off-band segment's endpoint is in front
  and above the horizon and past the band alone, the skipped label anchor is
  on screen and inside the reserved rectangle alone, the skipped compass
  mark's horizon point is on screen and its text rectangle past the
  title-safe bound alone.  A scratch build that widens the segment guard
  band turns the rung-4 off-band segment drawable, fails exactly the
  off-band check and is reproduced by the widened-band oracle.

* the N64P-7 final acceptance fold's tonight sweep: the list contract at nine
  swept instants through tests/c/final_acceptance_main.c -- built once per
  session through tests/oracle.py, never here -- held to the PRD's list
  numbers restated below as named constants, to the eight-point compass rule
  re-derived from the header, and to the committed Python sky model's own Moon
  and planet places inside the bands tests/vectors/model_outputs.json commits;
  the per-name committed-name check is held C-side by this harness's own
  tonight rows, and the emitter's tonight refusals are asserted here too.

* the N64P-11 final acceptance fold's sweep: the deleted gate's 93-view
  workload now rides tests/c/render_main.c's `sweep` and `guard` argv modes --
  the workload, the witness table and the fin-row half live in
  tests/test_horizon_harness_c.py, imported below -- and this file holds the
  sweep's compass, readout and guard half against the double oracles the fixed
  compass and readout rows are held against -- the same gnomonic chain with
  the anchor and the cull rules named, the same formatter arithmetic -- at the
  sweep's wider conditioning band, with the deleted gate's ambiguity skips,
  cross-stage invariants, witness verdicts and anti-vacuity floors.

Run with `python3 -m pytest -q tests/test_render_harness_c.py` or as part of `make test`.
The harness itself is built and run with only the host C compiler; the body placement
oracle additionally asks Skyfield, with the committed ephemeris and no network.
"""

import itertools
import json
import math
import re
import shutil
import subprocess
from datetime import UTC, datetime
from pathlib import Path

import pytest

from oracle import (  # noqa: F401
    TONIGHT_ENTRY_ROW_RE,
    TONIGHT_ROW_RE,
    TONIGHT_SWEEP_DAY_INSTANTS,
    TONIGHT_SWEEP_NIGHT_INSTANTS,
    final_acceptance_harness,
    run_final_acceptance_mode,
)
from skymodel import coordinates, moon, observer, planets, timeutils, twilight

# The folded N64P-11 sweep's workload, witness table, fin-row parser and
# horizon oracle live in tests/test_horizon_harness_c.py -- the file that owns
# the sweep's fin half -- imported here so the 93 views are committed once and
# the two halves of the sweep cannot drift apart.  Specific names only, so
# importing the gate does not re-collect its tests; folded_sweep_output is a
# fixture, imported so the sweep runs once for both halves -- pytest resolves
# it by name, which is why the import carries F401 and the fixture parameter
# below carries F811, the arrangement tests/test_sky_moon_c.py sets.
from test_horizon_harness_c import (  # noqa: F401
    AMBIGUITY_MARGIN_PX,
    EXPLICIT_VIEW_TABLE,
    FINAL_VIEWS,
    TOL_SWEEP_POS_PX,
    _folded_fin_rows,
    _horizon_reference,
    folded_sweep_output,
)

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

# A per-rung projection row the harness printed, printed as a data row next to
# the check rows: `zoomrow case=... rung=... az=... alt=... x=... y=...
# visible=...`.  The rows are rung-major: cases 0..24 are the five rows of
# each of the five rungs in the order centre, rung-edge, beyond-cull, horizon,
# compass (case 5*rung + kind), and cases 25 and 26 are the subset pair -- the
# same direction projected at rung 0 and at the last rung.  The az and alt
# name the direction the row projected, so the rung oracle can recompute the
# row's x/y from the rung tangents without restating the harness's own case
# table.  The row regex only matches finite decimal numbers, so a non-finite
# coordinate fails the row-count check below rather than parsing.
ZOOMROW_ROW_RE = re.compile(
    r"^zoomrow case=(?P<case>\d+) rung=(?P<rung>\d+) az=(?P<az>-?[0-9.]+) "
    r"alt=(?P<alt>-?[0-9.]+) x=(?P<x>-?[0-9.]+) y=(?P<y>-?[0-9.]+) "
    r"visible=(?P<visible>[01])$",
    re.MULTILINE,
)

# The narrow-rung edge rows of docs/specs/N64P-12-prd.yaml EPIC-3 / US-4,
# printed as data rows next to the check rows.  A `segrow` row carries the
# rung and kind it was projected at, the two endpoint directions as alt/az
# pairs (so the oracle can recompute them without restating the harness's
# case table) and the four endpoint coordinates plus the drawable flag
# starfield_project_segment_vector wrote:
# `segrow rung=... kind=... aaz=... aalt=... baz=... balt=... sx=... sy=...
# ex=... ey=... drawable=...`.  The rows are rung-major, the four kinds of
# each rung in the order tests/c/render_main.c prints them.
SEGROW_ROW_RE = re.compile(
    r"^segrow rung=(?P<rung>\d+) kind=(?P<kind>\d+) aaz=(?P<aaz>-?[0-9.]+) "
    r"aalt=(?P<aalt>-?[0-9.]+) baz=(?P<baz>-?[0-9.]+) balt=(?P<balt>-?[0-9.]+) "
    r"sx=(?P<sx>-?[0-9.]+) sy=(?P<sy>-?[0-9.]+) ex=(?P<ex>-?[0-9.]+) "
    r"ey=(?P<ey>-?[0-9.]+) drawable=(?P<drawable>[01])$",
    re.MULTILINE,
)

# A `labrow` row carries the rung and anchor a starfield_label_place wrote at,
# the anchor direction as an alt/az pair and the placement's x, y and visible
# flag: `labrow rung=... anchor=... az=... alt=... x=... y=... visible=...`,
# rung-major, the two anchors of each rung in print order.
LABROW_ROW_RE = re.compile(
    r"^labrow rung=(?P<rung>\d+) anchor=(?P<anchor>\d+) az=(?P<az>-?[0-9.]+) "
    r"alt=(?P<alt>-?[0-9.]+) x=(?P<x>-?[0-9.]+) y=(?P<y>-?[0-9.]+) "
    r"visible=(?P<visible>[01])$",
    re.MULTILINE,
)

# A `cmprow` row carries the rung a starfield_compass_place wrote at, the
# compass point's azimuth and the placement's x, y and visible flag -- the
# offset baseline the draw stage reads, not the horizon point under it:
# `cmprow rung=... az=... x=... y=... visible=...`, one row per rung.
CMPROW_ROW_RE = re.compile(
    r"^cmprow rung=(?P<rung>\d+) az=(?P<az>-?[0-9.]+) x=(?P<x>-?[0-9.]+) "
    r"y=(?P<y>-?[0-9.]+) visible=(?P<visible>[01])$",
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
# The zoom ladder of docs/specs/N64P-12-prd.yaml EPIC-1: the five rungs, the
# one-rung step with both ends clamped silently, and the pan-rate factor the
# stick rate is scaled by.
ZOOM_CHECKS = (
    "zoom: starfield_fov_degrees returns every ladder value",
    "zoom: a step from rung 0 moves to 60 degrees and reports a change",
    "zoom: a step past rung 0 is a no-op that leaves the field unchanged",
    "zoom: a step past rung 4 clamps and is a no-op",
    "zoom: pan scale is exactly 1.0 at rung 0",
    "zoom: pan scale is about 0.111 at rung 4",
)

# The per-rung projection rows of docs/specs/N64P-12-prd.yaml EPIC-4 / US-5:
# one row set per rung of the zoom ladder -- the centre star, the rung-edge
# star, the beyond-cull star, the horizon row and the compass row -- driven by
# starfield_fov_degrees so the harness never restates the ladder, plus the
# rung-4-subset-of-rung-0 visibility pair.  The rows are the `zoomrow` data
# rows parsed below; the oracle that recomputes their x/y from the rung's own
# tangents is the rung-oracle section at the foot of this file (the EPIC-4
# Decision).
#
# The ladder's rung count and the rows-per-rung count, restated here so the
# row set can be held rung by rung: five rungs, and the five rows each rung
# holds in print order -- centre, rung-edge, beyond-cull, horizon, compass --
# with the two subset-pair rows after them.
ZOOM_STEP_COUNT = 5
ZOOM_ROW_KIND_COUNT = 5
ZOOM_ROW_CHECKS = (
    "zoom rows: the centre star lands at (160, 120) at every rung",
    "zoom rows: the rung-edge star lands on the screen-edge column at every rung",
    "zoom rows: a direction past the 90 degree cull is invisible at every rung",
    "zoom rows: the horizon row moves down and off the screen as the rung narrows",
    "zoom rows: the S compass point is visible at rung 0 and culled at the narrower rungs",
    "zoom rows: a direction inside the 90 degree field but outside the 10 degree "
    "field is visible at rung 0 and culled at rung 4",
)

# The number of `zoomrow` data rows the harness prints: the five rows of each
# of the five rungs and the two subset-pair rows.
ZOOMROW_ROW_COUNT = ZOOM_STEP_COUNT * ZOOM_ROW_KIND_COUNT + 2

# The narrow-rung edge rows of docs/specs/N64P-12-prd.yaml EPIC-3 / US-4:
# the whole-segment skip of the constellation lines, the label and compass
# skips at the bounds and the near-zenith horizon rejection, held at every
# rung.  The segment kinds and label anchors, restated here so the row set
# can be held kind by kind: four segment kinds -- both endpoints inside the
# field, a below-horizon endpoint, a behind-view endpoint, an endpoint the
# narrowest rung pushes past the unwidened guard band -- and two label
# anchors that land inside the reserved readout rectangle at the narrow
# rungs, one at rung 3 and one at rung 4.  The near-zenith horizon rejection
# is a check with no data rows of its own (the fixed-FOV horizon rows and
# their oracle live in tests/test_horizon_harness_c.py); the harness holds
# it at every rung, and the rung-major row sets below carry the rest.
ZOOM_EDGE_SEG_KIND_COUNT = 4
ZOOM_EDGE_ANCHOR_COUNT = 2
ZOOM_EDGE_ROW_CHECKS = (
    "zoom edge rows: a segment with both endpoints inside the field is "
    "drawable at every rung",
    "zoom edge rows: a segment with a below-horizon endpoint is skipped whole "
    "and zeroed at every rung",
    "zoom edge rows: a segment with a behind-view endpoint is skipped whole "
    "and zeroed at every rung",
    "zoom edge rows: a segment endpoint past the guard band skips the whole "
    "segment at the narrow rung and keeps its off-screen endpoints at the "
    "rungs in between",
    "zoom edge rows: an anchor inside the reserved readout rectangle is "
    "skipped with a zeroed record at the narrow rung and placed at rung 0",
    "zoom edge rows: a compass mark past a title-safe bound is skipped at the "
    "narrow rung and placed at the wide rungs",
    "zoom edge rows: the near-zenith horizon rejection holds at every rung",
)

# The number of edge data rows the harness prints: the four segment kinds of
# each of the five rungs, the two label anchors of each of the five rungs and
# one compass row per rung.
SEGROW_ROW_COUNT = ZOOM_STEP_COUNT * ZOOM_EDGE_SEG_KIND_COUNT
LABROW_ROW_COUNT = ZOOM_STEP_COUNT * ZOOM_EDGE_ANCHOR_COUNT
CMPROW_ROW_COUNT = ZOOM_STEP_COUNT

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
    ("zoom", ZOOM_CHECKS),
    ("zoom rows", ZOOM_ROW_CHECKS),
    ("zoom edge rows", ZOOM_EDGE_ROW_CHECKS),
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


def _compile(build: Path, source: Path, object_file: Path,
             include_dir: Path | None = None) -> Path:
    """Compile one C file with the library's own flags and fail on any diagnostic.

    `include_dir`, when given, is searched before the repository root, so a
    scratch copy of a header placed under it shadows the committed one for
    this unit and every unit it links into the build."""
    includes = ["-I", str(include_dir)] if include_dir is not None else []
    completed = subprocess.run(
        [_compiler(), *HOST_CFLAGS, *includes, "-I", str(ROOT), "-c", str(source),
         "-o", str(object_file)],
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
    include_dir: Path | None = None,
) -> Path:
    """Compile the render unit, the src/sky/ units it links against and the harness
    main into one build directory, then link them into build/render_harness."""
    build.mkdir(parents=True, exist_ok=True)
    objects = [
        _compile(build, source, build / f"{source.stem}.o", include_dir=include_dir)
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


def _scratch_header(build: Path, replacements: tuple[tuple[str, str], ...]) -> Path:
    """A copy of src/render/starfield.h with each `old` replaced by `new`,
    written under `build`/include at the path its own includes resolve
    through, so compiling with the returned directory first shadows the
    committed header for every unit of the build.

    Each replacement is asserted to have applied, so a scratch build can
    never silently fall back to the committed header it was meant to
    perturb."""
    text = STARFIELD_H.read_text(encoding="utf-8")
    for old, new in replacements:
        assert old in text, f"{old!r} is not in starfield.h, so the scratch build is a no-op"
        text = text.replace(old, new, 1)
    scratch = build / "include" / "src" / "render" / "starfield.h"
    scratch.parent.mkdir(parents=True, exist_ok=True)
    scratch.write_text(text, encoding="utf-8")
    return build / "include"


def _run_scratch(
    tmp_path: Path,
    starfield_edits: tuple[tuple[str, str], ...] = (),
    main_edits: tuple[tuple[str, str], ...] = (),
    header_edits: tuple[tuple[str, str], ...] = (),
) -> subprocess.CompletedProcess[str]:
    """Build the harness with one of its sources or its header perturbed, and
    run it."""
    build = tmp_path / "scratch"
    starfield = _scratch(build, STARFIELD_C, starfield_edits) if starfield_edits else STARFIELD_C
    main = _scratch(build, MAIN_C, main_edits) if main_edits else MAIN_C
    include_dir = _scratch_header(build, header_edits) if header_edits else None
    executable = _build(build, starfield_source=starfield, main_source=main,
                        include_dir=include_dir)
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
def harness_build() -> Path:
    """Build tests/c/render_main.c once per session, into build/c/, and return the
    harness path.

    The objects and the binary land in the same directory and under the same names
    `make test-c` uses -- coords.o, time.o, observer.o, sun.o, moon.o, planets.o,
    starfield.o, render_main.o and render_harness -- so the gate compiles exactly the
    translation units the console render layer is made of, with the same flags.
    """
    BUILD_DIR.mkdir(parents=True, exist_ok=True)
    executable = _build(BUILD_DIR)
    assert executable == HARNESS, executable
    return executable


@pytest.fixture(scope="session")
def harness_output(harness_build: Path) -> str:
    """Run the session build argument-free and return its stdout.  The assertion
    carries both streams, so a failing check prints its own measured numbers."""
    run = _run(harness_build)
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


def test_body_planet_names_are_accepted_by_planets_c() -> None:
    """The five planet names the harness places are names src/sky/planets.c
    accepts, so a catalog/library drift fails here and not only on screen.

    The harness's BODY_NAMES carry the Sun, the Moon and the five visible
    planets; the five planets (mercury, venus, mars, jupiter, saturn) are the
    names the harness passes to sky_planet_altaz, and src/sky/planets.c's
    BODY_NAMES is the table those entry points validate against.  A planet name
    the harness asks for but the library does not carry would fail the body
    placement rows above, but this check pins the contract explicitly: the five
    planet names are a subset of the library's accepted names.
    """
    planets_c = ROOT / "src" / "sky" / "planets.c"
    text = planets_c.read_text(encoding="utf-8")
    match = re.search(r"BODY_NAMES\[\w+\]\s*=\s*\{([^}]*)\}", text)
    assert match is not None, "src/sky/planets.c names no BODY_NAMES array"
    library_names = set(re.findall(r'"([a-z]+)"', match.group(1)))
    harness_planets = set(BODY_NAMES[2:])
    assert harness_planets.issubset(library_names), (
        f"the harness asks sky_planet_altaz for {sorted(harness_planets)}, "
        f"which src/sky/planets.c's accepted names {sorted(library_names)} "
        f"do not all carry"
    )


def test_body_instant_matches_the_harness_source() -> None:
    """The instant test_body_placement computes the body rows at is BODY_INSTANT.

    The body placement rows are computed at BODY_INSTANT (2026-11-29 03:00 UTC).
    This check extracts the sky_time_build call from test_body_placement's function
    body and asserts it matches BODY_INSTANT, so the instant the gate holds the
    rows to is the instant the body-placement path actually builds.  A harness that
    moved its clock would print body rows at a different instant, and the Skyfield
    comparison above would fail; this check catches the drift at the source.
    """
    text = MAIN_C.read_text(encoding="utf-8")

    # Extract test_body_placement function body
    body_pattern = re.compile(
        r"static void test_body_placement\(void\)\s*\{(.*?)^\}",
        re.DOTALL | re.MULTILINE
    )
    match = body_pattern.search(text)
    assert match is not None, "tests/c/render_main.c has no test_body_placement function"

    body_text = match.group(1)

    # Find the sky_time_build call within this function
    instant_pattern = re.compile(
        r"sky_time_build\(\s*(\d+),\s*(\d+),\s*(\d+),\s*(\d+),\s*(\d+),\s*(\d+),"
    )
    instant_match = instant_pattern.search(body_text)
    assert instant_match is not None, (
        "tests/c/render_main.c's test_body_placement builds no instant with a literal date"
    )

    harness_instant = tuple(int(v) for v in instant_match.groups())
    expected = (
        BODY_INSTANT.year, BODY_INSTANT.month, BODY_INSTANT.day,
        BODY_INSTANT.hour, BODY_INSTANT.minute, BODY_INSTANT.second
    )
    assert harness_instant == expected, (
        f"tests/c/render_main.c's test_body_placement builds an instant at {harness_instant}, "
        f"but the body placement gate holds the rows to {expected}"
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


def test_zoom_rows_carry_the_rung_contract(harness_output: str) -> None:
    """Every printed `zoomrow` data row of docs/specs/N64P-12-prd.yaml
    EPIC-4 / US-5 against the contract the harness's own checks hold: the 27
    rows in order -- the five rows of each of the five rungs (centre,
    rung-edge, beyond-cull, horizon, compass, rung-major in cases 0..24) plus
    the two subset-pair rows as cases 25 and 26 -- both verdicts witnessed, no
    non-finite coordinate (the regex only matches finite decimals, so one
    fails the row count first), the centre star visible at the screen centre
    at every rung (the half-pixel band the harness's centre rows use), the
    rung-edge star invisible on the screen-edge column one past the last drawn
    column (the one-pixel band the fixed-FOV edge rows use), the beyond-cull
    star invisible and zeroed at every rung, the horizon row visible below the
    centre at rung 0 and strictly moving down past the bottom edge at every
    narrower rung, the S compass point visible one glyph height above its
    horizon row at rung 0 and culled and zeroed at the narrower rungs, and the
    subset pair -- one direction projected at both ends of the ladder --
    visible at rung 0 on screen right of centre and invisible past the right
    edge at the last rung.  The x/y recomputation from the rung tangents
    themselves is the rung oracle's job (the EPIC-4 Decision extends this
    file); this test holds the row set and the contract that needs no
    projection to restate."""
    rows = [match.groupdict() for match in ZOOMROW_ROW_RE.finditer(harness_output)]
    assert len(rows) == ZOOMROW_ROW_COUNT, (
        f"{len(rows)} zoomrow rows, {ZOOMROW_ROW_COUNT} expected"
    )
    assert [int(row["case"]) for row in rows] == list(range(ZOOMROW_ROW_COUNT)), rows
    assert {row["visible"] for row in rows} == {"0", "1"}, (
        "the zoomrow cases are all visible="
        f"{rows[0]['visible'] if rows else 'none'}: the set must witness both "
        "the placed directions and the culled ones"
    )
    for row in rows:
        numbers = {name: float(row[name]) for name in ("az", "alt", "x", "y")}
        assert all(math.isfinite(value) for value in numbers.values()), (
            f"case {row['case']} printed a non-finite number: {numbers}"
        )
        assert 0 <= int(row["rung"]) < ZOOM_STEP_COUNT, (
            f"case {row['case']} carries rung {row['rung']}, outside the ladder"
        )

    for case in range(ZOOM_STEP_COUNT * ZOOM_ROW_KIND_COUNT):
        row = rows[case]
        rung = case // ZOOM_ROW_KIND_COUNT
        kind = case % ZOOM_ROW_KIND_COUNT
        assert int(row["rung"]) == rung, (
            f"case {case} carries rung {row['rung']}, want {rung}: the rows "
            "must be rung-major"
        )
        x = float(row["x"])
        y = float(row["y"])
        visible = row["visible"] == "1"
        if kind == 0:  # the centre star
            assert visible, f"case {case}: the centre star is invisible at rung {rung}"
            assert abs(x - CENTRE_X) <= 0.5 and abs(y - CENTRE_Y) <= 0.5, (
                f"case {case}: the centre star is at x={x} y={y}, want the "
                f"({CENTRE_X}, {CENTRE_Y}) screen centre"
            )
        elif kind == 1:  # the rung-edge star
            assert not visible, (
                f"case {case}: the rung-edge star is visible at rung {rung}"
            )
            assert abs(x - SCREEN_WIDTH_PX) <= 1.0, (
                f"case {case}: the rung-edge star is at x={x}, want the "
                f"screen-edge column {SCREEN_WIDTH_PX}"
            )
        elif kind == 2:  # the beyond-cull star
            assert not visible and x == 0.0 and y == 0.0, (
                f"case {case}: a direction past the cull is visible={visible} "
                f"at x={x} y={y}, want the zeroed invisible record"
            )
        elif kind == 3:  # the horizon row
            if rung == 0:
                assert visible and CENTRE_Y < y <= SCREEN_HEIGHT_PX - 1.0, (
                    f"case {case}: the rung-0 horizon row is at y={y} "
                    f"visible={visible}, want it on screen below the centre"
                )
            else:
                assert not visible and y > SCREEN_HEIGHT_PX - 1.0, (
                    f"case {case}: the rung-{rung} horizon row is at y={y} "
                    f"visible={visible}, want it past the bottom edge"
                )
        else:  # kind == 4, the compass row
            if rung == 0:
                horizon_row = rows[case - 1]  # the rung's own horizon row
                assert visible and abs(x - CENTRE_X) <= 0.01, (
                    f"case {case}: the rung-0 S compass point is at x={x} "
                    f"visible={visible}, want it at the centre column"
                )
                assert abs(y - (float(horizon_row["y"]) - GLYPH_HEIGHT_PX)) <= 0.01, (
                    f"case {case}: the S compass point is at y={y}, want one "
                    "glyph height above its horizon row"
                )
            else:
                assert not visible and x == 0.0 and y == 0.0, (
                    f"case {case}: the rung-{rung} S compass point is "
                    f"visible={visible} at x={x} y={y}, want the zeroed "
                    "culled record"
                )

    # The horizon rows move strictly down as the rung narrows.
    horizon_ys = [
        float(rows[case]["y"])
        for case in range(3, ZOOM_STEP_COUNT * ZOOM_ROW_KIND_COUNT, ZOOM_ROW_KIND_COUNT)
    ]
    assert len(horizon_ys) == ZOOM_STEP_COUNT, horizon_ys
    for index in range(1, len(horizon_ys)):
        assert horizon_ys[index - 1] < horizon_ys[index], (
            f"the horizon row does not move down the ladder: {horizon_ys}"
        )

    # The subset pair: one direction at both ends of the ladder, visible at
    # the widest rung and culled at the narrowest -- the rung-4-subset-of-rung-0
    # relation.
    pair_wide = rows[ZOOM_STEP_COUNT * ZOOM_ROW_KIND_COUNT]
    pair_narrow = rows[ZOOM_STEP_COUNT * ZOOM_ROW_KIND_COUNT + 1]
    assert int(pair_wide["rung"]) == 0, pair_wide
    assert int(pair_narrow["rung"]) == ZOOM_STEP_COUNT - 1, pair_narrow
    assert (pair_wide["az"], pair_wide["alt"]) == (pair_narrow["az"], pair_narrow["alt"]), (
        "the subset pair rows do not carry one direction: "
        f"{pair_wide['az']}/{pair_wide['alt']} vs "
        f"{pair_narrow['az']}/{pair_narrow['alt']}"
    )
    assert (
        pair_wide["visible"] == "1"
        and CENTRE_X <= float(pair_wide["x"]) <= SCREEN_WIDTH_PX - 1.0
    ), f"the subset direction is not visible at rung 0: {pair_wide}"
    assert (
        pair_narrow["visible"] == "0" and float(pair_narrow["x"]) > SCREEN_WIDTH_PX - 1.0
    ), f"the subset direction is visible at the last rung: {pair_narrow}"


# ---- the rung oracle for the per-rung projection rows --------------------------

# The rung oracle of docs/specs/N64P-12-prd.yaml EPIC-4 / US-5, modelled on
# tests/test_horizon_harness_c.py: the constants are read out of the sources
# that define them rather than restated -- the zoom ladder and the projection
# bounds out of src/render/starfield.c, the step count, the glyph metrics and
# the title-safe and reserved rectangles out of src/render/starfield.h, and
# the view the rows project through out of tests/c/render_main.c's zoom-row
# case table -- and the oracle recomputes every printed row's x/y in double
# from the row's own az/alt and its rung's gnomonic half-field tangents, so it
# holds the rows to the committed per-rung rules rather than to the fixed
# 90 x 67.5 degree view or to whatever the harness last printed.  The visible
# flags are compared exactly -- they are branch outcomes, not measurements --
# and the positions to the 1e-3 px band stated next to the tests.
# test_zoom_row_constants_are_the_committed_ones holds every read constant to
# the numbers the PRD and the ticket fixed, so a moved constant moves the
# oracle's input with it and the two cannot drift apart.


def _source_define(source: Path, name: str) -> float:
    """One `#define NAME <value>f` of a C source, read back as a float."""
    text = source.read_text(encoding="utf-8")
    match = re.search(
        rf"^#define\s+{name}\s+\(?(?P<value>-?[0-9.eE+-]+)f\)?$", text, re.MULTILINE
    )
    assert match is not None, f"{name} is not a plain float #define of {source.name}"
    return float(match["value"])


def _source_int_define(source: Path, name: str) -> int:
    """One `#define NAME <value>` integer of a C source, read back as an int."""
    text = source.read_text(encoding="utf-8")
    match = re.search(rf"^#define\s+{name}\s+(?P<value>\d+)$", text, re.MULTILINE)
    assert match is not None, f"{name} is not a plain integer #define of {source.name}"
    return int(match["value"])


def _zoom_ladder() -> tuple[float, ...]:
    """The starfield_zoom_ladder table of src/render/starfield.c, rung by rung.

    Each entry is either a float literal or a macro reference -- rung 0 is
    STARFIELD_FOV_X_DEGREES, the rung-0 default the projection path falls back
    to -- so the reader resolves both, and the table it returns is the ladder
    starfield_fov_degrees answers rather than a restated copy of it.
    """
    text = STARFIELD_C.read_text(encoding="utf-8")
    match = re.search(
        r"static const float starfield_zoom_ladder\[[^\]]*\]\s*=\s*\{(?P<body>[^}]*)\}",
        text,
    )
    assert match is not None, (
        "src/render/starfield.c holds no starfield_zoom_ladder table, so the "
        "rung oracle cannot recompute per rung"
    )
    ladder = []
    for entry in match["body"].split(","):
        entry = entry.strip()
        if not entry:
            continue
        if re.fullmatch(r"-?[0-9.eE+-]+f", entry):
            ladder.append(float(entry[:-1]))
        else:
            ladder.append(_source_define(STARFIELD_C, entry))
    return tuple(ladder)


# The ladder and the projection constants, read out of src/render/starfield.c.
ZOOM_LADDER = _zoom_ladder()
FOV_X_DEGREES = _source_define(STARFIELD_C, "STARFIELD_FOV_X_DEGREES")
FOV_Y_DEGREES = _source_define(STARFIELD_C, "STARFIELD_FOV_Y_DEGREES")
# The vertical field is 0.75x the horizontal at every rung -- the 4:3 ratio of
# the 320x240 screen -- which is the source's own STARFIELD_FOV_Y_RATIO
# expression (STARFIELD_FOV_Y_DEGREES / STARFIELD_FOV_X_DEGREES) read back out
# of the two fields it divides, not restated.
FOV_Y_RATIO = FOV_Y_DEGREES / FOV_X_DEGREES
ORACLE_SCREEN_WIDTH = _source_define(STARFIELD_C, "STARFIELD_SCREEN_WIDTH")
ORACLE_SCREEN_HEIGHT = _source_define(STARFIELD_C, "STARFIELD_SCREEN_HEIGHT")
ORACLE_SCREEN_HALF_WIDTH = ORACLE_SCREEN_WIDTH / 2.0
ORACLE_SCREEN_HALF_HEIGHT = ORACLE_SCREEN_HEIGHT / 2.0
# The bounds a visible star's x and y are kept within: the last drawn column
# and row, one inside the screen the half-extents are measured off.  This is
# the band the projection's visible flag is decided by and the band the
# oracle's recomputed screen-bounds test mirrors; the widened-guard-band
# perturbation below moves this band and nothing else.
SCREEN_MAX_X = _source_define(STARFIELD_C, "STARFIELD_SCREEN_MAX_X")
SCREEN_MAX_Y = _source_define(STARFIELD_C, "STARFIELD_SCREEN_MAX_Y")
# The cull bound: a direction at or past this angular separation from the look
# direction is culled, the cull being separation and never the field of view.
CULL_DEGREES = _source_define(STARFIELD_C, "STARFIELD_CULL_DEGREES")
# The forward-component cull the vector path (compass points) uses: the dot
# product at or below this is not in front of the view.
CULL_FORWARD_EPSILON = _source_define(STARFIELD_C, "STARFIELD_CULL_FORWARD_EPSILON")

# The view every rung row projects through, and the directions the rows feed
# it, read out of tests/c/render_main.c's zoom-row case table.
ZOOM_ROW_VIEW_AZIMUTH = _source_define(MAIN_C, "ZOOM_ROW_VIEW_AZIMUTH_DEGREES")
ZOOM_ROW_VIEW_ALTITUDE = _source_define(MAIN_C, "ZOOM_ROW_VIEW_ALTITUDE_DEGREES")
ZOOM_ROW_CULL_SEPARATION = _source_define(MAIN_C, "ZOOM_ROW_CULL_SEPARATION_DEGREES")
ZOOM_ROW_COMPASS_AZIMUTH = _source_define(MAIN_C, "ZOOM_ROW_COMPASS_AZIMUTH_DEGREES")
ZOOM_ROW_COMPASS_CHARS = _source_int_define(MAIN_C, "ZOOM_ROW_COMPASS_CHARS")

# The step count, the glyph metrics and the two label rectangles, read out of
# src/render/starfield.h -- the same header _header_define already reads, so
# the oracle and the label tests name one set.
ZOOM_LADDER_STEPS = _source_int_define(STARFIELD_H, "STARFIELD_ZOOM_STEP_COUNT")
ORACLE_GLYPH_ADVANCE = _header_define("STARFIELD_GLYPH_ADVANCE_PX")
ORACLE_GLYPH_HEIGHT = _header_define("STARFIELD_GLYPH_HEIGHT_PX")
ORACLE_TITLE_SAFE_MARGIN_X = _header_define("STARFIELD_TITLE_SAFE_MARGIN_X")
ORACLE_TITLE_SAFE_MARGIN_Y = _header_define("STARFIELD_TITLE_SAFE_MARGIN_Y")
LABEL_RESERVED_MAX_X = _header_define("STARFIELD_LABEL_RESERVED_MAX_X")
LABEL_RESERVED_MAX_Y = _header_define("STARFIELD_LABEL_RESERVED_MAX_Y")

# The guard band the whole-segment rule and the horizon line's endpoint
# rejection read, out of src/render/starfield.h -- the band the N64P-12 PRD
# holds unwidened for narrow rungs, so the oracle's band test is the
# committed band's and not a restated copy.
GUARD_BAND_MIN_X = _header_define("STARFIELD_GUARD_BAND_MIN_X")
GUARD_BAND_MAX_X = _header_define("STARFIELD_GUARD_BAND_MAX_X")
GUARD_BAND_MIN_Y = _header_define("STARFIELD_GUARD_BAND_MIN_Y")
GUARD_BAND_MAX_Y = _header_define("STARFIELD_GUARD_BAND_MAX_Y")

# The near-horizon view the compass edge rows place through, and the compass
# point they place, out of tests/c/render_main.c's edge-row case table.
ZOOM_EDGE_COMPASS_VIEW_AZIMUTH = _source_define(
    MAIN_C, "ZOOM_EDGE_COMPASS_VIEW_AZIMUTH_DEGREES")
ZOOM_EDGE_COMPASS_VIEW_ALTITUDE = _source_define(
    MAIN_C, "ZOOM_EDGE_COMPASS_VIEW_ALTITUDE_DEGREES")
ZOOM_EDGE_COMPASS_AZIMUTH = _source_define(MAIN_C, "ZOOM_EDGE_COMPASS_AZIMUTH_DEGREES")
ZOOM_EDGE_COMPASS_CHARS = _source_int_define(MAIN_C, "ZOOM_EDGE_COMPASS_CHARS")

# The tolerance, stated as docs/specs/N64P-12-prd.yaml US-5 states it: the rows
# are float32 projections printed with `%.6f` and the reference is the same
# gnomonic chain in double, so the band is 1e-3 px -- about an order above the
# widest float32 chain rounding the committed rows carry (the measured worst
# is about 1.3e-4 px, case 26's rung-4 pair column) and four below the roughly
# 21 px a wrong rung tangent or a swapped axis costs.
TOL_ZOOM_ROW_PX = 1e-3


def _unit_vector(altitude_degrees: float, azimuth_degrees: float) -> tuple[float, float, float]:
    """starfield_unit_vector in double: the local north/east/up unit vector of an
    alt/az place, the inverse of what src/sky/coords.c builds the alt/az out of."""
    alt_radians = math.radians(altitude_degrees)
    az_radians = math.radians(azimuth_degrees)
    cos_alt = math.cos(alt_radians)
    return (cos_alt * math.cos(az_radians), cos_alt * math.sin(az_radians), math.sin(alt_radians))


def _look_basis(altitude_degrees: float,
                azimuth_degrees: float) -> tuple[tuple[float, float, float], ...]:
    """look_basis in double: the forward/right/up screen basis of the view, forward
    into the field, right along the horizon 90 degrees of azimuth further east, up
    the vertical great circle 90 degrees past forward."""
    alt_radians = math.radians(altitude_degrees)
    az_radians = math.radians(azimuth_degrees)
    sin_alt, cos_alt = math.sin(alt_radians), math.cos(alt_radians)
    sin_az, cos_az = math.sin(az_radians), math.cos(az_radians)
    forward = (cos_alt * cos_az, cos_alt * sin_az, sin_alt)
    right = (-sin_az, cos_az, 0.0)
    up = (-sin_alt * cos_az, -sin_alt * sin_az, cos_alt)
    return forward, right, up


def _dot(first: tuple[float, float, float],
         second: tuple[float, float, float]) -> float:
    """enu_dot in double: the north/east/up dot product of two site-frame vectors."""
    return sum(a * b for a, b in zip(first, second, strict=True))


def _zoom_separation_degrees(azimuth: float, altitude: float) -> float:
    """The angular separation of a direction from the view direction, in double, as
    starfield_project computes it: atan2 of the transverse magnitude over the
    forward component, valid across the whole 0..180 degree range."""
    star = _unit_vector(altitude, azimuth)
    forward, right, up = _look_basis(ZOOM_ROW_VIEW_ALTITUDE, ZOOM_ROW_VIEW_AZIMUTH)
    transverse = math.hypot(_dot(star, right), _dot(star, up))
    return math.degrees(math.atan2(transverse, _dot(star, forward)))


def _project_reference(azimuth: float, altitude: float, fov_degrees: float, *,
                       screen_max_x: float = SCREEN_MAX_X,
                       screen_max_y: float = SCREEN_MAX_Y,
                       view_altitude: float = ZOOM_ROW_VIEW_ALTITUDE,
                       view_azimuth: float = ZOOM_ROW_VIEW_AZIMUTH,
                       ) -> tuple[float, float, int, bool]:
    """starfield_project in double: the separation cull, then the gnomonic
    projection through the rung's own two half-field tangents, then the
    screen-bounds test.

    Returns (x, y, visible, zeroed).  A direction at or past CULL_DEGREES
    separation is culled and leaves the zeroed record -- x, y at 0, visible 0,
    as the C path's early return leaves it.  A direction inside the cull keeps
    its projected coordinates even off the screen -- the C path folds only the
    visible flag, not the coordinates, for an off-screen star -- so `zeroed`
    tells the two apart and the matcher holds each to the rule it prints under.
    The view defaults to the opening view the rung rows project through; the
    edge-row witnesses pass the near-horizon compass view instead."""
    star = _unit_vector(altitude, azimuth)
    forward, right, up = _look_basis(view_altitude, view_azimuth)
    forward_component = _dot(star, forward)
    right_component = _dot(star, right)
    up_component = _dot(star, up)
    transverse = math.hypot(right_component, up_component)
    separation_degrees = math.degrees(math.atan2(transverse, forward_component))
    if separation_degrees >= CULL_DEGREES:
        return (0.0, 0.0, 0, True)
    assert forward_component > 0.0
    tan_half_fov_x = math.tan(math.radians(fov_degrees * 0.5))
    tan_half_fov_y = math.tan(math.radians(fov_degrees * FOV_Y_RATIO * 0.5))
    x = ORACLE_SCREEN_HALF_WIDTH + (right_component / forward_component) * (
        ORACLE_SCREEN_HALF_WIDTH / tan_half_fov_x)
    # The vertical term is subtracted: screen rows grow downward, so a star
    # above the look direction is drawn towards row 0.
    y = ORACLE_SCREEN_HALF_HEIGHT - (up_component / forward_component) * (
        ORACLE_SCREEN_HALF_HEIGHT / tan_half_fov_y)
    visible = 1 if (0.0 <= x <= screen_max_x and 0.0 <= y <= screen_max_y) else 0
    return (x, y, visible, False)


def _compass_reference(azimuth: float, fov_degrees: float, *,
                       screen_max_x: float = SCREEN_MAX_X,
                       screen_max_y: float = SCREEN_MAX_Y,
                       view_altitude: float = ZOOM_ROW_VIEW_ALTITUDE,
                       view_azimuth: float = ZOOM_ROW_VIEW_AZIMUTH,
                       chars: int = ZOOM_ROW_COMPASS_CHARS,
                       ) -> tuple[float, float, int, bool]:
    """starfield_compass_place in double: the horizon point at the azimuth
    through the rung's basis, the forward-component cull, the screen-bounds
    test, the one-glyph-height anchor offset, and the two label rules -- the
    reserved readout rectangle and the title-safe text rectangle -- decided on
    the offset placement.  Every rejection leaves the zeroed record, and the
    offset is never applied to a placement that is not drawn, so the returned
    `zeroed` is True on every not-visible branch.  The basis's tangents are
    the rung's own -- the harness builds the basis with view.fov_degrees set
    from starfield_fov_degrees(rung) -- so the caller hands the rung's field
    in, the same field every other row of that rung projects through.  The
    view defaults to the opening view the rung rows project through; the
    edge-row witness passes the near-horizon view and its own character
    count instead."""
    direction = _unit_vector(0.0, azimuth)
    forward, right, up = _look_basis(view_altitude, view_azimuth)
    forward_component = _dot(direction, forward)
    if forward_component <= CULL_FORWARD_EPSILON:
        return (0.0, 0.0, 0, True)
    right_component = _dot(direction, right)
    up_component = _dot(direction, up)
    tan_half_fov_x = math.tan(math.radians(fov_degrees * 0.5))
    tan_half_fov_y = math.tan(math.radians(fov_degrees * FOV_Y_RATIO * 0.5))
    x = ORACLE_SCREEN_HALF_WIDTH + (right_component / forward_component) * (
        ORACLE_SCREEN_HALF_WIDTH / tan_half_fov_x)
    y = ORACLE_SCREEN_HALF_HEIGHT - (up_component / forward_component) * (
        ORACLE_SCREEN_HALF_HEIGHT / tan_half_fov_y)
    if not (0.0 <= x <= screen_max_x and 0.0 <= y <= screen_max_y):
        return (0.0, 0.0, 0, True)
    # The anchor offset: the baseline one glyph height above the horizon point.
    y -= ORACLE_GLYPH_HEIGHT
    in_reserved = x < LABEL_RESERVED_MAX_X and y < LABEL_RESERVED_MAX_Y
    safe_min_x = ORACLE_TITLE_SAFE_MARGIN_X
    safe_max_x = ORACLE_SCREEN_WIDTH - ORACLE_TITLE_SAFE_MARGIN_X
    safe_min_y = ORACLE_TITLE_SAFE_MARGIN_Y
    safe_max_y = ORACLE_SCREEN_HEIGHT - ORACLE_TITLE_SAFE_MARGIN_Y
    in_text = (x >= safe_min_x
               and x + chars * ORACLE_GLYPH_ADVANCE <= safe_max_x
               and y - ORACLE_GLYPH_HEIGHT >= safe_min_y
               and y <= safe_max_y)
    if in_reserved or not in_text:
        return (0.0, 0.0, 0, True)
    return (x, y, 1, False)


def _endpoint_state(azimuth: float, altitude: float, fov_degrees: float, *,
                    view_altitude: float = ZOOM_ROW_VIEW_ALTITUDE,
                    view_azimuth: float = ZOOM_ROW_VIEW_AZIMUTH,
                    ) -> tuple[float, float, bool, bool, bool]:
    """The per-endpoint facts starfield_project_segment_vector's whole-segment
    rule reads, in double: the gnomonic (x, y) of the direction, whether the
    endpoint is in front of the view (its forward component clearly positive,
    the cull band the vector path shares), whether it is above the horizon (its
    site-frame up component positive -- the sine of its altitude), and whether
    its record carries a projection at all.  An endpoint at or behind the
    forward-cull band has no finite image, so the C path zeroes its record:
    `projected` is False and x, y are the zeroed record's."""
    direction = _unit_vector(altitude, azimuth)
    forward, right, up = _look_basis(view_altitude, view_azimuth)
    forward_component = _dot(direction, forward)
    above_horizon = direction[2] > 0.0
    if forward_component <= CULL_FORWARD_EPSILON:
        return (0.0, 0.0, False, above_horizon, False)
    right_component = _dot(direction, right)
    up_component = _dot(direction, up)
    tan_half_fov_x = math.tan(math.radians(fov_degrees * 0.5))
    tan_half_fov_y = math.tan(math.radians(fov_degrees * FOV_Y_RATIO * 0.5))
    x = ORACLE_SCREEN_HALF_WIDTH + (right_component / forward_component) * (
        ORACLE_SCREEN_HALF_WIDTH / tan_half_fov_x)
    # The vertical term is subtracted: screen rows grow downward, so an
    # endpoint above the look direction is drawn towards row 0.
    y = ORACLE_SCREEN_HALF_HEIGHT - (up_component / forward_component) * (
        ORACLE_SCREEN_HALF_HEIGHT / tan_half_fov_y)
    return (x, y, True, above_horizon, True)


def _segment_reference(a_azimuth: float, a_altitude: float,
                       b_azimuth: float, b_altitude: float,
                       fov_degrees: float, *,
                       view_altitude: float = ZOOM_ROW_VIEW_ALTITUDE,
                       view_azimuth: float = ZOOM_ROW_VIEW_AZIMUTH,
                       guard_min_x: float = GUARD_BAND_MIN_X,
                       guard_max_x: float = GUARD_BAND_MAX_X,
                       guard_min_y: float = GUARD_BAND_MIN_Y,
                       guard_max_y: float = GUARD_BAND_MAX_Y,
                       ) -> tuple[float, float, float, float, int]:
    """starfield_project_segment_vector in double: both endpoints through the
    vector projection, then the whole-segment rule -- both endpoints in front
    of the view, both above the horizon, and all four coordinates inside the
    guard band.  Returns (start_x, start_y, end_x, end_y, drawable): the kept
    endpoint projections for a drawable segment, the zeroed record for a
    skipped one, so the matcher holds each to the rule it prints under.  An
    endpoint past the screen bounds but inside the band is kept at its
    projected position -- the RDP scissor clips the line at the screen edge,
    the render layer does not clip it away -- and one endpoint failing any
    rule skips the whole segment: nothing is partially clipped."""
    a_x, a_y, a_front, a_horizon, _ = _endpoint_state(
        a_azimuth, a_altitude, fov_degrees,
        view_altitude=view_altitude, view_azimuth=view_azimuth)
    b_x, b_y, b_front, b_horizon, _ = _endpoint_state(
        b_azimuth, b_altitude, fov_degrees,
        view_altitude=view_altitude, view_azimuth=view_azimuth)
    in_band = (guard_min_x <= a_x <= guard_max_x
               and guard_min_y <= a_y <= guard_max_y
               and guard_min_x <= b_x <= guard_max_x
               and guard_min_y <= b_y <= guard_max_y)
    drawable = a_front and b_front and a_horizon and b_horizon and in_band
    if not drawable:
        return (0.0, 0.0, 0.0, 0.0, 0)
    return (a_x, a_y, b_x, b_y, 1)


def _label_reference(azimuth: float, altitude: float, fov_degrees: float, *,
                     screen_max_x: float = SCREEN_MAX_X,
                     screen_max_y: float = SCREEN_MAX_Y,
                     view_altitude: float = ZOOM_ROW_VIEW_ALTITUDE,
                     view_azimuth: float = ZOOM_ROW_VIEW_AZIMUTH,
                     ) -> tuple[float, float, int, bool]:
    """starfield_label_place in double: the vector projection -- the
    forward-component cull, the gnomonic mapping and the screen-bounds test --
    plus the one rule the labels add, the reserved readout rectangle decided
    on the visible placement.  Every not-visible outcome leaves the zeroed
    record (x, y at 0), so `zeroed` is True on every not-visible branch and a
    skipped label is held to the zeroed record exactly: it is never clipped
    onto a rectangle bound."""
    x, y, in_front, _, projected = _endpoint_state(
        azimuth, altitude, fov_degrees,
        view_altitude=view_altitude, view_azimuth=view_azimuth)
    if not in_front or not projected:
        return (0.0, 0.0, 0, True)
    visible = 1 if (0.0 <= x <= screen_max_x and 0.0 <= y <= screen_max_y) else 0
    if visible and x < LABEL_RESERVED_MAX_X and y < LABEL_RESERVED_MAX_Y:
        visible = 0
    if not visible:
        return (0.0, 0.0, 0, True)
    return (x, y, 1, False)


def _zoom_row_reference(case: int, rung: int, azimuth: float, altitude: float, *,
                        ladder: tuple[float, ...] = ZOOM_LADDER,
                        screen_max_x: float = SCREEN_MAX_X,
                        screen_max_y: float = SCREEN_MAX_Y) -> tuple[float, float, int, bool]:
    """The oracle's placement of one printed row: the rung-major block's
    compass kind goes through the compass rules, and every other row -- the
    centre, the rung-edge, the beyond-cull, the horizon and both subset-pair
    rows -- through the projection rules, each at the field the given ladder
    answers for the row's own rung."""
    assert 0 <= rung < len(ladder), (case, rung)
    fov_degrees = ladder[rung]
    if case < ZOOM_STEP_COUNT * ZOOM_ROW_KIND_COUNT and case % ZOOM_ROW_KIND_COUNT == 4:
        return _compass_reference(azimuth, fov_degrees,
                                  screen_max_x=screen_max_x, screen_max_y=screen_max_y)
    return _project_reference(azimuth, altitude, fov_degrees,
                              screen_max_x=screen_max_x, screen_max_y=screen_max_y)


def _assert_zoom_rows_match(stdout: str, *,
                            ladder: tuple[float, ...] = ZOOM_LADDER,
                            screen_max_x: float = SCREEN_MAX_X,
                            screen_max_y: float = SCREEN_MAX_Y) -> None:
    """Every `zoomrow` row the harness printed against the rung oracle.

    The row set is held rung-major and in order, each row's rung against the
    rung its case names, the visible flags exactly -- they are branch outcomes,
    not measurements -- the zeroed records exactly at x 0 y 0, and the carried
    positions to TOL_ZOOM_ROW_PX.  The first disagreement fails the call with
    the case, the rung, the field, the direction and both placements, so a
    perturbation build's divergence reads off the assertion message."""
    rows = [match.groupdict() for match in ZOOMROW_ROW_RE.finditer(stdout)]
    assert len(rows) == ZOOMROW_ROW_COUNT, (
        f"{len(rows)} zoomrow rows, {ZOOMROW_ROW_COUNT} expected"
    )
    for row in rows:
        case = int(row["case"])
        rung = int(row["rung"])
        if case < ZOOM_STEP_COUNT * ZOOM_ROW_KIND_COUNT:
            want_rung = case // ZOOM_ROW_KIND_COUNT
        elif case == ZOOM_STEP_COUNT * ZOOM_ROW_KIND_COUNT:
            want_rung = 0
        else:
            want_rung = ZOOM_STEP_COUNT - 1
        assert rung == want_rung, (
            f"case {case} carries rung {rung}, want {want_rung} -- the row set "
            "must be rung-major and the pair rows must sit at the two ends of "
            "the ladder"
        )
        azimuth = float(row["az"])
        altitude = float(row["alt"])
        printed_x = float(row["x"])
        printed_y = float(row["y"])
        printed_visible = int(row["visible"])
        want_x, want_y, want_visible, zeroed = _zoom_row_reference(
            case, rung, azimuth, altitude,
            ladder=ladder, screen_max_x=screen_max_x, screen_max_y=screen_max_y)
        assert printed_visible == want_visible, (
            f"case {case}: visible={printed_visible}, the rung oracle computes "
            f"{want_visible} at rung {rung} (field {ladder[rung]} deg) for the "
            f"direction az={azimuth} alt={altitude}: a visible flag is a branch "
            "outcome and is compared exactly"
        )
        if zeroed:
            assert printed_x == 0.0 and printed_y == 0.0, (
                f"case {case}: the oracle's record is the zeroed one, the row "
                f"carries x={printed_x} y={printed_y}"
            )
        else:
            assert printed_x == pytest.approx(want_x, abs=TOL_ZOOM_ROW_PX), (
                f"case {case}: x={printed_x}, the rung oracle computes {want_x} "
                f"at rung {rung} (field {ladder[rung]} deg), tolerance "
                f"{TOL_ZOOM_ROW_PX} px"
            )
            assert printed_y == pytest.approx(want_y, abs=TOL_ZOOM_ROW_PX), (
                f"case {case}: y={printed_y}, the rung oracle computes {want_y} "
                f"at rung {rung} (field {ladder[rung]} deg), tolerance "
                f"{TOL_ZOOM_ROW_PX} px"
            )


def test_zoom_row_constants_are_the_committed_ones() -> None:
    """The oracle's constants are the committed ones: each is read out of the
    source that defines it and held to the number docs/specs/N64P-12-prd.yaml
    and the ticket fixed -- the EPIC-1 ladder, the rung-0 field, the 320x240
    screen and its last drawn column and row, the 90 degree separation cull,
    the opening view, the glyph metrics and the two label rectangles.

    The oracle recomputes from these constants, so this is what keeps it
    honest in both directions: a constant moved in a source moves the oracle's
    input with it, and the rows then fail either here or at the comparison --
    the two cannot silently drift apart."""
    assert ZOOM_LADDER == (90.0, 60.0, 40.0, 25.0, 10.0), ZOOM_LADDER
    assert len(ZOOM_LADDER) == ZOOM_LADDER_STEPS == ZOOM_STEP_COUNT, (
        f"the ladder holds {len(ZOOM_LADDER)} rungs, the header declares "
        f"{ZOOM_LADDER_STEPS}, this gate restates {ZOOM_STEP_COUNT}"
    )
    assert (FOV_X_DEGREES, FOV_Y_DEGREES) == (90.0, 67.5), (
        f"the rung-0 field is {FOV_X_DEGREES} x {FOV_Y_DEGREES}, want 90 x 67.5"
    )
    assert FOV_Y_RATIO == 0.75, f"the vertical field ratio is {FOV_Y_RATIO}, want 0.75"
    assert (ORACLE_SCREEN_WIDTH, ORACLE_SCREEN_HEIGHT) == (320.0, 240.0), (
        f"the screen is {ORACLE_SCREEN_WIDTH} x {ORACLE_SCREEN_HEIGHT}, want 320 x 240"
    )
    assert (SCREEN_MAX_X, SCREEN_MAX_Y) == (319.0, 239.0), (
        f"the last drawn column and row are {SCREEN_MAX_X} and {SCREEN_MAX_Y}, "
        "want 319 and 239"
    )
    assert CULL_DEGREES == 90.0, f"the separation cull is {CULL_DEGREES}, want 90"
    assert CULL_FORWARD_EPSILON == 1e-6, (
        f"the forward cull is {CULL_FORWARD_EPSILON}, want 1e-6"
    )
    assert (ZOOM_ROW_VIEW_AZIMUTH, ZOOM_ROW_VIEW_ALTITUDE) == (180.0, 30.0), (
        f"the row view is az {ZOOM_ROW_VIEW_AZIMUTH} alt {ZOOM_ROW_VIEW_ALTITUDE}, "
        "want az 180 alt 30"
    )
    assert ZOOM_ROW_CULL_SEPARATION == 91.0, (
        f"the beyond-cull separation is {ZOOM_ROW_CULL_SEPARATION}, want 91"
    )
    assert ZOOM_ROW_COMPASS_AZIMUTH == 180.0 and ZOOM_ROW_COMPASS_CHARS == 1, (
        f"the compass row places az {ZOOM_ROW_COMPASS_AZIMUTH} with "
        f"{ZOOM_ROW_COMPASS_CHARS} chars, want az 180 with 1"
    )
    assert (ORACLE_GLYPH_ADVANCE, ORACLE_GLYPH_HEIGHT) == (6.0, 8.0), (
        f"the glyph metrics are {ORACLE_GLYPH_ADVANCE} x {ORACLE_GLYPH_HEIGHT}, "
        "want 6 x 8"
    )
    assert (ORACLE_TITLE_SAFE_MARGIN_X, ORACLE_TITLE_SAFE_MARGIN_Y) == (32.0, 24.0), (
        f"the title-safe margins are {ORACLE_TITLE_SAFE_MARGIN_X} and "
        f"{ORACLE_TITLE_SAFE_MARGIN_Y}, want 32 and 24"
    )
    assert (LABEL_RESERVED_MAX_X, LABEL_RESERVED_MAX_Y) == (122.0, 53.0), (
        f"the reserved readout rectangle is {LABEL_RESERVED_MAX_X} x "
        f"{LABEL_RESERVED_MAX_Y}, want 122 x 53"
    )


def test_zoom_rows_match_the_rung_oracle(harness_output: str) -> None:
    """Every committed `zoomrow` row against the double oracle: the visible
    flags exactly, the zeroed records exactly, the carried positions within
    TOL_ZOOM_ROW_PX = 1e-3 px -- the band docs/specs/N64P-12-prd.yaml US-5
    states, about an order above the widest float32 chain rounding the rows
    carry and four below the cost of a wrong rung tangent or a swapped axis."""
    _assert_zoom_rows_match(harness_output)


def test_zoom_row_beyond_cull_is_invisible_at_every_rung(harness_output: str) -> None:
    """The beyond-cull row is past the cull bound at every rung, and the
    oracle's separation cull -- not the screen bounds -- is the branch that
    zeroes it.

    Each row's separation, recomputed in double from the row's own az/alt, is
    at or past CULL_DEGREES, the printed record is the zeroed one, and the
    oracle's projection branch for the same direction agrees: the cull is
    angular separation and is never reached by the field of view, so the row
    is invisible at all five rungs alike."""
    rows = {int(match["case"]): match.groupdict()
            for match in ZOOMROW_ROW_RE.finditer(harness_output)}
    for rung in range(ZOOM_STEP_COUNT):
        case = rung * ZOOM_ROW_KIND_COUNT + 2
        row = rows[case]
        azimuth = float(row["az"])
        altitude = float(row["alt"])
        separation = _zoom_separation_degrees(azimuth, altitude)
        assert separation >= CULL_DEGREES, (
            f"case {case}: the beyond-cull direction is {separation} deg from "
            f"the look direction, want at or past {CULL_DEGREES}"
        )
        assert row["visible"] == "0" and float(row["x"]) == 0.0 and float(row["y"]) == 0.0, (
            f"case {case}: a direction past the cull is visible={row['visible']} "
            f"at x={row['x']} y={row['y']}, want the zeroed invisible record"
        )
        want_x, want_y, want_visible, zeroed = _project_reference(
            azimuth, altitude, ZOOM_LADDER[rung])
        assert (want_x, want_y, want_visible, zeroed) == (0.0, 0.0, 0, True), (
            f"case {case}: the oracle's projection branch computes "
            f"({want_x}, {want_y}, visible {want_visible}), want the zeroed "
            "culled record"
        )


def test_zoom_row_pair_agrees_with_the_screen_bounds_test(harness_output: str) -> None:
    """The rung-4-subset-of-rung-0 pair through the oracle: one direction a
    quarter of the two end rungs' fields added off the look direction, visible
    at rung 0 and culled at rung 4 by the screen-bounds test -- the x bound
    alone, the row's own row being inside the screen at both rungs.

    The pair's two rows carry one direction and the oracle places it at both
    ends of the ladder: inside the widest rung's field, outside the narrowest
    one's, with the narrow row keeping its projected coordinates exactly as
    the projection path keeps an off-screen star's."""
    rows = {int(match["case"]): match.groupdict()
            for match in ZOOMROW_ROW_RE.finditer(harness_output)}
    wide = rows[ZOOM_STEP_COUNT * ZOOM_ROW_KIND_COUNT]
    narrow = rows[ZOOM_STEP_COUNT * ZOOM_ROW_KIND_COUNT + 1]
    assert (wide["az"], wide["alt"]) == (narrow["az"], narrow["alt"]), (
        "the subset pair rows do not carry one direction"
    )
    azimuth = float(wide["az"])
    altitude = float(wide["alt"])
    wide_x, wide_y, wide_visible, wide_zeroed = _project_reference(
        azimuth, altitude, ZOOM_LADDER[0])
    narrow_x, narrow_y, narrow_visible, narrow_zeroed = _project_reference(
        azimuth, altitude, ZOOM_LADDER[ZOOM_STEP_COUNT - 1])
    assert wide_visible == 1 and not wide_zeroed, (wide_x, wide_y, wide_visible)
    assert int(wide["visible"]) == wide_visible, wide
    assert float(wide["x"]) == pytest.approx(wide_x, abs=TOL_ZOOM_ROW_PX), wide
    assert float(wide["y"]) == pytest.approx(wide_y, abs=TOL_ZOOM_ROW_PX), wide
    # The narrow row: culled by the screen bounds, not by the separation cull
    # (the direction is well inside it at every rung), and the projected
    # coordinates are kept -- the bounds rejection zeroes only the flag.
    assert narrow_visible == 0 and not narrow_zeroed, (narrow_x, narrow_y, narrow_visible)
    assert narrow_x > SCREEN_MAX_X and 0.0 <= narrow_y <= SCREEN_MAX_Y, (
        f"the oracle's narrow placement x={narrow_x} y={narrow_y} is not past "
        f"the x bound {SCREEN_MAX_X} alone"
    )
    assert int(narrow["visible"]) == narrow_visible, narrow
    assert float(narrow["x"]) == pytest.approx(narrow_x, abs=TOL_ZOOM_ROW_PX), narrow
    assert float(narrow["y"]) == pytest.approx(narrow_y, abs=TOL_ZOOM_ROW_PX), narrow


# The wrong-rung-tangent perturbation: rung 2's ladder field moved from 40 to
# 35 degrees.  The edit string carries the rung's neighbours so it can only
# ever match the ladder entry -- a bare `40.0f` also occurs inside
# STARFIELD_SCREEN_HEIGHT's 240.0f, which the scratch builder would replace
# first.  The oracle with the perturbed ladder -- the same rules read with the
# moved tangent -- is what a build of it must reproduce.
WRONG_RUNG_TANGENT_EDITS = (
    ("60.0f, 40.0f, 25.0f, 10.0f,", "60.0f, 35.0f, 25.0f, 10.0f,"),
)
WRONG_RUNG_TANGENT_LADDER = (90.0, 60.0, 35.0, 25.0, 10.0)


def test_wrong_rung_tangent_breaks_the_oracle(tmp_path: Path) -> None:
    """A wrong rung tangent is the oracle's first perturbation: rebuilding the
    harness with rung 2's field moved to 35 degrees fails the committed ladder
    row, and the committed oracle rejects the rung-2 rows it cannot reproduce.

    The moved field changes no other rule -- the rung-edge row is built from
    the same perturbed field, so it still lands on the screen-edge column, and
    the cull, the centre and the other rungs are untouched -- so exactly one
    check fails.  The first row the committed oracle rejects is case 11, the
    rung-2 rung-edge row: the committed 40 degree tangent puts it near column
    299 and visible, the compiled 35 degree one near column 320 and invisible.
    The oracle with the perturbed ladder reproduces every printed row, which
    is what proves the reference models the compiled mapping rather than being
    tuned to one build."""
    run = _run_scratch(tmp_path, starfield_edits=WRONG_RUNG_TANGENT_EDITS)
    assert run.returncode == 1, f"a wrong rung tangent still passed:\n{run.stdout}"
    assert not run.stderr.strip(), run.stderr
    failed = [row["name"] for row in _rows(run.stdout) if row["state"] == "FAIL"]
    assert failed == list(ZOOM_CHECKS[:1]), failed

    with pytest.raises(AssertionError, match=r"case 11\b"):
        _assert_zoom_rows_match(run.stdout)
    _assert_zoom_rows_match(run.stdout, ladder=WRONG_RUNG_TANGENT_LADDER)


# The widened-guard-band perturbation.  The literal STARFIELD_GUARD_BAND_*
# constants of src/render/starfield.c gate the horizon segment path only and
# no zoomrow row -- the horizon guard-band oracle lives in
# tests/test_horizon_harness_c.py -- so the band this perturbation widens is
# the one the projection's visible flag is decided by: STARFIELD_SCREEN_MAX_X,
# the last drawn column, moved past the screen's right edge.  The widened
# band's oracle -- the same rules read with the wider bound -- is what a build
# of it must reproduce.
GUARD_BAND_WIDEN_EDITS = (
    ("#define STARFIELD_SCREEN_MAX_X 319.0f",
     "#define STARFIELD_SCREEN_MAX_X 1024.0f"),
)
GUARD_BAND_WIDEN_MAX_X = 1024.0
WIDENED_BAND_FAILED_CHECKS = (
    "fov edge: +45 deg tangent-plane horizontal edge lands near x=319/320",
    "fov edge: az 234 at alt 30 projects past column 319, invisible",
    "zoom rows: the rung-edge star lands on the screen-edge column at every rung",
    "zoom rows: a direction inside the 90 degree field but outside the 10 degree "
    "field is visible at rung 0 and culled at rung 4",
    "label: an anchor off the 320x240 screen is culled (visible 0, x and y at 0)",
)


def test_widened_guard_band_breaks_the_oracle(tmp_path: Path) -> None:
    """A widened guard band is the oracle's second perturbation: rebuilding the
    harness with the projection's screen-bound band widened to column 1024
    makes every check that reads the band's verdict fail, and the committed
    oracle rejects the rows whose visibility it changes.

    The band decides visibility and nothing else -- no projected coordinate
    moves -- so exactly the five checks that read the band's verdict fail, and
    the first row the committed oracle rejects is case 1, the rung-0 rung-edge
    row: past column 319 the committed band says invisible, the widened one
    says visible at the same x.  The oracle with the widened band reproduces
    every printed row, flags included, which is what proves the recomputed
    screen-bounds test is the committed band's own and not a tuned copy."""
    run = _run_scratch(tmp_path, starfield_edits=GUARD_BAND_WIDEN_EDITS)
    assert run.returncode == 1, f"a widened guard band still passed:\n{run.stdout}"
    assert not run.stderr.strip(), run.stderr
    failed = [row["name"] for row in _rows(run.stdout) if row["state"] == "FAIL"]
    assert failed == list(WIDENED_BAND_FAILED_CHECKS), failed

    with pytest.raises(AssertionError, match=r"case 1\b"):
        _assert_zoom_rows_match(run.stdout)
    _assert_zoom_rows_match(run.stdout, screen_max_x=GUARD_BAND_WIDEN_MAX_X)


# ---- the narrow-rung edge rows for the whole-segment, label and compass rules ---

# The edge-row oracle of docs/specs/N64P-12-prd.yaml EPIC-3 / US-4, extending
# the rung oracle above with the rules the narrow rungs put under test: the
# whole-segment skip (both endpoints in front, both above the horizon, all
# four coordinates inside the guard band the header names and the PRD holds
# unwidened), the label placement's reserved readout rectangle, and the
# compass placement's title-safe text rectangle.  The constants are read out
# of the sources that define them -- the guard band out of
# src/render/starfield.h, the near-horizon view out of tests/c/render_main.c's
# edge-row case table -- and every printed row is recomputed in double from
# the row's own endpoint or anchor directions at its rung's field, so the rows
# are held to the committed rules rather than to whatever the harness printed.


def _assert_zoom_edge_rows_match(stdout: str, *,
                                 ladder: tuple[float, ...] = ZOOM_LADDER,
                                 guard_max_x: float = GUARD_BAND_MAX_X) -> None:
    """Every `segrow`, `labrow` and `cmprow` row against the double oracle.

    The drawable and visible flags are compared exactly -- they are branch
    outcomes, not measurements -- the zeroed records exactly at their zeroed
    coordinates, and the carried positions to TOL_ZOOM_ROW_PX = 1e-3 px, the
    band US-5 states and the rung oracle's rows are held to.  The first
    disagreement fails the call with the case, the rung, the field and both
    placements, so a perturbation build's divergence reads off the assertion
    message."""
    seg_rows = [match.groupdict() for match in SEGROW_ROW_RE.finditer(stdout)]
    lab_rows = [match.groupdict() for match in LABROW_ROW_RE.finditer(stdout)]
    cmp_rows = [match.groupdict() for match in CMPROW_ROW_RE.finditer(stdout)]
    assert len(seg_rows) == SEGROW_ROW_COUNT, (
        f"{len(seg_rows)} segrow rows, {SEGROW_ROW_COUNT} expected"
    )
    assert len(lab_rows) == LABROW_ROW_COUNT, (
        f"{len(lab_rows)} labrow rows, {LABROW_ROW_COUNT} expected"
    )
    assert len(cmp_rows) == CMPROW_ROW_COUNT, (
        f"{len(cmp_rows)} cmprow rows, {CMPROW_ROW_COUNT} expected"
    )
    for row in seg_rows:
        rung = int(row["rung"])
        assert 0 <= rung < ZOOM_STEP_COUNT, f"segrow carries rung {rung}: {row}"
        want = _segment_reference(
            float(row["aaz"]), float(row["aalt"]),
            float(row["baz"]), float(row["balt"]),
            ladder[rung], guard_max_x=guard_max_x)
        got = (float(row["sx"]), float(row["sy"]),
               float(row["ex"]), float(row["ey"]), int(row["drawable"]))
        assert got[4] == want[4], (
            f"segrow rung={rung} kind={row['kind']}: drawable={got[4]}, the "
            f"oracle computes {want[4]} at rung {rung} (field {ladder[rung]} "
            "deg) for the endpoints it carries: a drawable flag is a branch "
            "outcome and is compared exactly"
        )
        if want[4]:
            for index, name in enumerate(("sx", "sy", "ex", "ey")):
                assert got[index] == pytest.approx(want[index], abs=TOL_ZOOM_ROW_PX), (
                    f"segrow rung={rung} kind={row['kind']} {name}={got[index]}, "
                    f"the oracle computes {want[index]} at rung {rung}, tolerance "
                    f"{TOL_ZOOM_ROW_PX} px"
                )
        else:
            assert got[:4] == (0.0, 0.0, 0.0, 0.0), (
                f"segrow rung={rung} kind={row['kind']}: the oracle's record is "
                f"the zeroed one, the row carries {got[:4]}"
            )
    for row in lab_rows:
        rung = int(row["rung"])
        assert 0 <= rung < ZOOM_STEP_COUNT, f"labrow carries rung {rung}: {row}"
        want_x, want_y, want_visible, zeroed = _label_reference(
            float(row["az"]), float(row["alt"]), ladder[rung])
        assert int(row["visible"]) == want_visible, (
            f"labrow rung={rung} anchor={row['anchor']}: "
            f"visible={row['visible']}, the oracle computes {want_visible} at "
            f"rung {rung} (field {ladder[rung]} deg) for the anchor it carries"
        )
        if zeroed:
            assert float(row["x"]) == 0.0 and float(row["y"]) == 0.0, (
                f"labrow rung={rung} anchor={row['anchor']}: the oracle's record "
                f"is the zeroed one, the row carries x={row['x']} y={row['y']}"
            )
        else:
            assert float(row["x"]) == pytest.approx(want_x, abs=TOL_ZOOM_ROW_PX), (
                f"labrow rung={rung} anchor={row['anchor']}: x={row['x']}, the "
                f"oracle computes {want_x} at rung {rung}, tolerance "
                f"{TOL_ZOOM_ROW_PX} px"
            )
            assert float(row["y"]) == pytest.approx(want_y, abs=TOL_ZOOM_ROW_PX), (
                f"labrow rung={rung} anchor={row['anchor']}: y={row['y']}, the "
                f"oracle computes {want_y} at rung {rung}, tolerance "
                f"{TOL_ZOOM_ROW_PX} px"
            )
    for row in cmp_rows:
        rung = int(row["rung"])
        assert 0 <= rung < ZOOM_STEP_COUNT, f"cmprow carries rung {rung}: {row}"
        want_x, want_y, want_visible, zeroed = _compass_reference(
            float(row["az"]), ladder[rung],
            view_altitude=ZOOM_EDGE_COMPASS_VIEW_ALTITUDE,
            view_azimuth=ZOOM_EDGE_COMPASS_VIEW_AZIMUTH,
            chars=ZOOM_EDGE_COMPASS_CHARS)
        assert int(row["visible"]) == want_visible, (
            f"cmprow rung={rung}: visible={row['visible']}, the oracle computes "
            f"{want_visible} at rung {rung} (field {ladder[rung]} deg) through "
            "the near-horizon view"
        )
        if zeroed:
            assert float(row["x"]) == 0.0 and float(row["y"]) == 0.0, (
                f"cmprow rung={rung}: the oracle's record is the zeroed one, "
                f"the row carries x={row['x']} y={row['y']}"
            )
        else:
            assert float(row["x"]) == pytest.approx(want_x, abs=TOL_ZOOM_ROW_PX), (
                f"cmprow rung={rung}: x={row['x']}, the oracle computes "
                f"{want_x} at rung {rung}, tolerance {TOL_ZOOM_ROW_PX} px"
            )
            assert float(row["y"]) == pytest.approx(want_y, abs=TOL_ZOOM_ROW_PX), (
                f"cmprow rung={rung}: y={row['y']}, the oracle computes "
                f"{want_y} at rung {rung}, tolerance {TOL_ZOOM_ROW_PX} px"
            )


def test_zoom_edge_rows_carry_the_edge_contract(harness_output: str) -> None:
    """Every printed edge data row of docs/specs/N64P-12-prd.yaml EPIC-3 /
    US-4 against the contract the harness's own checks hold: the 20 `segrow`
    rows rung-major with the four kinds in print order, the 10 `labrow` rows
    rung-major with the two anchors, and the five `cmprow` rows one per rung;
    both verdicts witnessed in each family; no non-finite coordinate (the row
    regexes only match finite decimals, so one fails the row count first);
    the in-field segment drawable at every rung; the below-horizon and
    behind-view segments skipped whole and zeroed at every rung; the off-band
    segment drawable at rungs 0..3 -- with its off-screen end endpoint kept
    past column 319 at the rungs in between -- and skipped whole and zeroed
    at rung 4; label anchor A placed at rungs 0..3 and skipped zeroed at rung
    4, anchor B placed at rungs 0..2 and skipped zeroed at rungs 3 and 4; and
    the S compass mark placed at rungs 0..3 and skipped zeroed at rung 4.
    The recomputation of every row from the double oracle is
    test_zoom_edge_rows_match_the_oracle's job; this test holds the row set
    and the verdicts that need no projection to restate."""
    seg_rows = [match.groupdict() for match in SEGROW_ROW_RE.finditer(harness_output)]
    lab_rows = [match.groupdict() for match in LABROW_ROW_RE.finditer(harness_output)]
    cmp_rows = [match.groupdict() for match in CMPROW_ROW_RE.finditer(harness_output)]
    assert len(seg_rows) == SEGROW_ROW_COUNT, (
        f"{len(seg_rows)} segrow rows, {SEGROW_ROW_COUNT} expected"
    )
    assert len(lab_rows) == LABROW_ROW_COUNT, (
        f"{len(lab_rows)} labrow rows, {LABROW_ROW_COUNT} expected"
    )
    assert len(cmp_rows) == CMPROW_ROW_COUNT, (
        f"{len(cmp_rows)} cmprow rows, {CMPROW_ROW_COUNT} expected"
    )
    assert [(int(row["rung"]), int(row["kind"])) for row in seg_rows] == [
        (rung, kind)
        for rung in range(ZOOM_STEP_COUNT)
        for kind in range(ZOOM_EDGE_SEG_KIND_COUNT)
    ], "the segrow rows must be rung-major with the four kinds in print order"
    assert [(int(row["rung"]), int(row["anchor"])) for row in lab_rows] == [
        (rung, anchor)
        for rung in range(ZOOM_STEP_COUNT)
        for anchor in range(ZOOM_EDGE_ANCHOR_COUNT)
    ], "the labrow rows must be rung-major with the two anchors in print order"
    assert [int(row["rung"]) for row in cmp_rows] == list(range(ZOOM_STEP_COUNT)), (
        "the cmprow rows must be one per rung, in ladder order"
    )
    for row in (*seg_rows, *lab_rows, *cmp_rows):
        numbers = {name: float(value)
                   for name, value in row.items()
                   if name not in ("rung", "kind", "anchor", "drawable", "visible")}
        assert all(math.isfinite(value) for value in numbers.values()), (
            f"a row printed a non-finite number: {row}"
        )
    assert {row["drawable"] for row in seg_rows} == {"0", "1"}, (
        "the segrow cases are all drawable="
        f"{seg_rows[0]['drawable'] if seg_rows else 'none'}: the set must "
        "witness both the drawable and the skipped segments"
    )
    assert {row["visible"] for row in lab_rows} == {"0", "1"}, (
        "the labrow cases are all visible="
        f"{lab_rows[0]['visible'] if lab_rows else 'none'}"
    )
    assert {row["visible"] for row in cmp_rows} == {"0", "1"}, (
        "the cmprow cases are all visible="
        f"{cmp_rows[0]['visible'] if cmp_rows else 'none'}"
    )

    last = ZOOM_STEP_COUNT - 1
    for row in seg_rows:
        rung = int(row["rung"])
        kind = int(row["kind"])
        drawable = row["drawable"] == "1"
        zeroed = (float(row["sx"]) == 0.0 and float(row["sy"]) == 0.0
                  and float(row["ex"]) == 0.0 and float(row["ey"]) == 0.0)
        if kind == 0:  # both endpoints inside the field
            assert drawable, f"the in-field segment is not drawable at rung {rung}"
        elif kind in (1, 2):  # below-horizon / behind-view endpoint
            assert not drawable and zeroed, (
                f"the kind-{kind} segment is not skipped whole and zeroed at "
                f"rung {rung}: drawable={drawable} zeroed={zeroed}"
            )
        else:  # kind == 3, the off-band endpoint
            if rung == last:
                assert not drawable and zeroed, (
                    f"the off-band segment is not skipped whole and zeroed at "
                    f"the narrowest rung: drawable={drawable} zeroed={zeroed}"
                )
            else:
                assert drawable, (
                    f"the off-band segment is not drawable at rung {rung}"
                )
                if rung > 0:
                    assert float(row["ex"]) > SCREEN_WIDTH_PX - 1.0, (
                        f"the off-band endpoint at rung {rung} is kept at "
                        f"ex={row['ex']}, want its projected column past the "
                        f"screen's right edge (the scissor's work)"
                    )
    for row in lab_rows:
        rung = int(row["rung"])
        anchor = int(row["anchor"])
        visible = row["visible"] == "1"
        zeroed = float(row["x"]) == 0.0 and float(row["y"]) == 0.0
        placed_rungs = range(ZOOM_STEP_COUNT - 1) if anchor == 0 \
            else range(ZOOM_STEP_COUNT - 2)
        if rung in placed_rungs:
            assert visible, f"anchor {anchor} is not placed at rung {rung}"
        else:
            assert not visible and zeroed, (
                f"anchor {anchor} is not skipped with the zeroed record at rung "
                f"{rung}: visible={visible} zeroed={zeroed}"
            )
    for row in cmp_rows:
        rung = int(row["rung"])
        if rung == last:
            assert row["visible"] == "0" and float(row["x"]) == 0.0 \
                and float(row["y"]) == 0.0, (
                f"the S compass mark is not skipped with the zeroed record at "
                f"the narrowest rung: {row}"
            )
        else:
            assert row["visible"] == "1", (
                f"the S compass mark is not placed at rung {rung}: {row}"
            )


def test_zoom_edge_rows_match_the_oracle(harness_output: str) -> None:
    """Every committed edge row against the double oracle: the drawable and
    visible flags exactly, the zeroed records exactly, the carried positions
    within TOL_ZOOM_ROW_PX = 1e-3 px -- the band docs/specs/N64P-12-prd.yaml
    US-5 states and the rung oracle's rows are held to."""
    _assert_zoom_edge_rows_match(harness_output)


def test_zoom_edge_off_band_segment_is_the_guard_band_alone(
        harness_output: str) -> None:
    """The off-band segment's skip at the narrowest rung is the guard band
    alone, and the band is the committed unwidened one.

    The band the PRD holds unwidened for narrow rungs is the committed
    -1000..1320 x -1000..1240 rectangle.  The segment's end endpoint at rung
    4 is in front of the view and above the horizon -- the two other
    whole-segment rules pass -- at a projected column past the band's right
    bound, so the band is the one rule that rejects it and the whole segment
    is skipped with every coordinate zeroed.  At rung 3 the same endpoint is
    inside the band at a column past the screen's right edge: the segment
    stays drawable with the endpoint kept at its projected position -- the
    RDP scissor clips the line, the render layer does not clip it away -- and
    at rungs 1..3 alike the off-screen endpoint is kept, so the skip at rung
    4 is the band's verdict and not an accident of the endpoint's place."""
    assert (GUARD_BAND_MIN_X, GUARD_BAND_MAX_X, GUARD_BAND_MIN_Y, GUARD_BAND_MAX_Y) == (
        -1000.0, 1320.0, -1000.0, 1240.0
    ), "the segment guard band moved; the PRD holds it unwidened for narrow rungs"
    rows = {(int(row["rung"]), int(row["kind"])): row
            for row in (match.groupdict() for match in SEGROW_ROW_RE.finditer(harness_output))}
    last = ZOOM_STEP_COUNT - 1

    row = rows[(last, 3)]
    b_x, b_y, b_front, b_horizon, b_projected = _endpoint_state(
        float(row["baz"]), float(row["balt"]), ZOOM_LADDER[last])
    assert b_front and b_horizon and b_projected, (
        f"the rung-{last} off-band endpoint is not in front of the view and "
        f"above the horizon: front={b_front} horizon={b_horizon}: the band "
        "must be the only rule that rejects it"
    )
    assert b_x > GUARD_BAND_MAX_X and GUARD_BAND_MIN_Y <= b_y <= GUARD_BAND_MAX_Y, (
        f"the oracle's rung-{last} endpoint x={b_x} y={b_y} is not past the "
        f"band's right bound {GUARD_BAND_MAX_X} alone"
    )
    assert row["drawable"] == "0" and float(row["sx"]) == 0.0 \
        and float(row["sy"]) == 0.0 and float(row["ex"]) == 0.0 \
        and float(row["ey"]) == 0.0, (
        f"the rung-{last} off-band segment is not skipped whole and zeroed: {row}"
    )

    for rung in range(1, last):
        row = rows[(rung, 3)]
        b_x, _b_y, b_front, b_horizon, b_projected = _endpoint_state(
            float(row["baz"]), float(row["balt"]), ZOOM_LADDER[rung])
        assert b_front and b_horizon and b_projected
        assert SCREEN_MAX_X < b_x <= GUARD_BAND_MAX_X, (
            f"the oracle's rung-{rung} endpoint x={b_x} is not off the screen "
            f"but inside the band"
        )
        assert row["drawable"] == "1", (
            f"the rung-{rung} off-band segment is not drawable with its "
            f"off-screen endpoint kept: {row}"
        )
        assert float(row["ex"]) == pytest.approx(b_x, abs=TOL_ZOOM_ROW_PX), (
            f"the rung-{rung} end endpoint is kept at ex={row['ex']}, the "
            f"oracle computes {b_x}, tolerance {TOL_ZOOM_ROW_PX} px"
        )


def test_zoom_edge_label_skip_is_the_reserved_rectangle_alone(
        harness_output: str) -> None:
    """The label skips at the narrow rungs are the reserved readout rectangle
    (and, for anchor B at the narrowest rung, the off-screen cull) alone, and
    a skipped label leaves the zeroed record -- never a placement clipped onto
    a rectangle bound.

    Anchor A at rung 4 and anchor B at rung 3 land on screen inside the
    reserved rectangle x < STARFIELD_LABEL_RESERVED_MAX_X,
    y < STARFIELD_LABEL_RESERVED_MAX_Y: the reserved rule is the branch that
    zeroes each placement, and the printed record is x 0 y 0, not a clamped
    coordinate.  Anchor B at rung 4 is off the screen's left edge -- the
    projection's own cull, zeroed like every other not-visible placement.
    Both anchors are placed at rung 0, the wide-rung control the skip is read
    against."""
    rows = {(int(row["rung"]), int(row["anchor"])): row
            for row in (match.groupdict() for match in LABROW_ROW_RE.finditer(harness_output))}
    last = ZOOM_STEP_COUNT - 1

    for rung, anchor in ((last, 0), (last - 1, 1)):
        row = rows[(rung, anchor)]
        x, y, in_front, _, projected = _endpoint_state(
            float(row["az"]), float(row["alt"]), ZOOM_LADDER[rung])
        assert in_front and projected, (
            f"anchor {anchor} at rung {rung} is not in front of the view"
        )
        assert 0.0 <= x <= SCREEN_MAX_X and 0.0 <= y <= SCREEN_MAX_Y, (
            f"anchor {anchor} at rung {rung} is not on screen at x={x} y={y}: "
            "the reserved rule must be the branch that skips it"
        )
        assert x < LABEL_RESERVED_MAX_X and y < LABEL_RESERVED_MAX_Y, (
            f"anchor {anchor} at rung {rung} is not inside the reserved "
            f"rectangle at x={x} y={y}"
        )
        assert row["visible"] == "0" and float(row["x"]) == 0.0 \
            and float(row["y"]) == 0.0, (
            f"anchor {anchor} at rung {rung} is not skipped with the zeroed "
            f"record: {row}"
        )

    row = rows[(last, 1)]
    x, y, _, _, _ = _endpoint_state(float(row["az"]), float(row["alt"]),
                                    ZOOM_LADDER[last])
    assert not (0.0 <= x <= SCREEN_MAX_X and 0.0 <= y <= SCREEN_MAX_Y), (
        f"anchor 1 at rung {last} is on screen at x={x} y={y}, want it off the "
        "screen's left edge so the projection's own cull skips it"
    )
    assert row["visible"] == "0" and float(row["x"]) == 0.0 \
        and float(row["y"]) == 0.0, f"anchor 1 at rung {last} is not zeroed: {row}"

    for anchor in range(ZOOM_EDGE_ANCHOR_COUNT):
        row = rows[(0, anchor)]
        assert row["visible"] == "1", (
            f"anchor {anchor} is not placed at rung 0: {row}"
        )


def test_zoom_edge_compass_skip_is_the_title_safe_bound_alone(
        harness_output: str) -> None:
    """The compass skip at the narrowest rung is the title-safe text bound
    alone, and the skipped mark leaves the zeroed record.

    The S point's horizon point under the near-horizon view is on screen at
    every rung -- the oracle recomputes it through the rung's own field --
    but at rung 4 the text rectangle drawn one glyph height above it crosses
    the title-safe bottom bound (the offset baseline past
    SCREEN_HEIGHT_PX - STARFIELD_TITLE_SAFE_MARGIN_Y), so
    starfield_text_inside_bounds is the branch that zeroes the placement and
    the printed record is x 0 y 0, not a clamped baseline.  At rungs 0..3 the
    mark is placed one glyph height above its horizon point, inside the safe
    rectangle."""
    rows = {int(row["rung"]): row
            for row in (match.groupdict() for match in CMPROW_ROW_RE.finditer(harness_output))}
    safe_max_y = SCREEN_HEIGHT_PX - ORACLE_TITLE_SAFE_MARGIN_Y
    last = ZOOM_STEP_COUNT - 1
    for rung in range(ZOOM_STEP_COUNT):
        horizon_x, horizon_y, horizon_visible, _zeroed = _project_reference(
            ZOOM_EDGE_COMPASS_AZIMUTH, 0.0, ZOOM_LADDER[rung],
            view_altitude=ZOOM_EDGE_COMPASS_VIEW_ALTITUDE,
            view_azimuth=ZOOM_EDGE_COMPASS_VIEW_AZIMUTH)
        assert horizon_visible == 1, (
            f"the rung-{rung} S horizon point is off screen at x={horizon_x} "
            f"y={horizon_y}, want it on screen under the near-horizon view at "
            "every rung"
        )
        row = rows[rung]
        if rung == last:
            assert horizon_y - ORACLE_GLYPH_HEIGHT > safe_max_y, (
                f"the rung-{rung} offset baseline {horizon_y - ORACLE_GLYPH_HEIGHT} "
                f"does not cross the title-safe bottom bound {safe_max_y}: the "
                "title-safe rule must be the branch that skips the mark"
            )
            assert row["visible"] == "0" and float(row["x"]) == 0.0 \
                and float(row["y"]) == 0.0, (
                f"the rung-{rung} compass mark is not skipped with the zeroed "
                f"record: {row}"
            )
        else:
            assert row["visible"] == "1", (
                f"the rung-{rung} compass mark is not placed: {row}"
            )
            assert float(row["x"]) == pytest.approx(horizon_x, abs=TOL_ZOOM_ROW_PX), (
                f"the rung-{rung} mark is at x={row['x']}, the oracle's horizon "
                f"point at {horizon_x}, tolerance {TOL_ZOOM_ROW_PX} px"
            )
            assert float(row["y"]) == pytest.approx(
                horizon_y - ORACLE_GLYPH_HEIGHT, abs=TOL_ZOOM_ROW_PX), (
                f"the rung-{rung} mark is at y={row['y']}, the oracle's offset "
                f"baseline at {horizon_y - ORACLE_GLYPH_HEIGHT}, tolerance "
                f"{TOL_ZOOM_ROW_PX} px"
            )


# The widened segment-guard-band perturbation: STARFIELD_GUARD_BAND_MAX_X moved
# from 1320 to 2048, past the column the narrowest rung's tangent mapping
# pushes the off-band endpoint to.  The band decides the whole-segment skip
# and nothing else in the harness: the below-horizon and behind-view segments
# fail the horizon and forward rules with or without the band, the label and
# compass rules never read it, and the horizon line's own rejection reads the
# band's y bounds and its general path's in-frame endpoints, which the edit
# leaves untouched -- so exactly one check fails, and the widened band's
# oracle -- the same rules read with the wider bound -- is what a build of it
# must reproduce.
SEGMENT_GUARD_BAND_WIDEN_EDITS = (
    ("#define STARFIELD_GUARD_BAND_MAX_X 1320.0f",
     "#define STARFIELD_GUARD_BAND_MAX_X 2048.0f"),
)
SEGMENT_GUARD_BAND_WIDEN_MAX_X = 2048.0


def test_widened_segment_guard_band_breaks_the_harness(tmp_path: Path) -> None:
    """A widened segment guard band is the edge rows' perturbation: rebuilding
    the harness with STARFIELD_GUARD_BAND_MAX_X moved to 2048 turns the
    rung-4 off-band segment drawable at its projected endpoints, fails exactly
    the off-band check -- the one check that reads the band's verdict -- and
    the widened-band oracle reproduces every printed edge row.

    The reproduction is what proves the committed skip is the band's own
    verdict and not a tuned expectation: the same oracle, read with the wider
    bound, computes drawable 1 for the row the committed band skips."""
    run = _run_scratch(tmp_path, header_edits=SEGMENT_GUARD_BAND_WIDEN_EDITS)
    assert run.returncode == 1, (
        f"a widened segment guard band still passed:\n{run.stdout}"
    )
    assert not run.stderr.strip(), run.stderr
    failed = [row["name"] for row in _rows(run.stdout) if row["state"] == "FAIL"]
    assert failed == [ZOOM_EDGE_ROW_CHECKS[3]], failed
    _assert_zoom_edge_rows_match(run.stdout, guard_max_x=SEGMENT_GUARD_BAND_WIDEN_MAX_X)


# The argv modes of tests/c/render_main.c: one per fixed section, named for it.
# The mapping to the check groups above is what makes the mode runs checkable --
# a mode prints exactly its section's rows, so its check rows are exactly the
# group's documented names and the 24 modes partition ALL_CHECKS between them.
MODE_CHECK_GROUPS = {
    "centre": "centre",
    "fov-span": "fov",
    "zoom-ladder": "zoom",
    "zoom-rows": "zoom rows",
    "zoom-edge": "zoom edge rows",
    "cull": "cull",
    "off-screen": "off-screen",
    "magnitude": "magnitude",
    "tint": "tint",
    "bv-oracle": None,  # the B-V cases are data rows, not checks
    "luma-order": "luma order",
    "apply-view": "apply_view",
    "bodies": "bodies",
    "labels": "label",
    "tonight": "tonight",
    "rotation": "rotation",
    "sidereal-parity": "sidereal parity",
    "twilight": "twilight",
    "fade": "fade",
    "moon": "moon phase",
    "title-safe": "title-safe",
    "horizon": "horizon",
    "compass": "compass",
    "readout": "readout",
}

GROUP_CHECK_NAMES = dict(CHECK_GROUPS)


def _run_mode(executable: Path, mode: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run([str(executable), mode], capture_output=True, text=True,
                          check=False, cwd=ROOT)


def test_unknown_render_mode_names_itself_on_stderr_and_exits_one(
    harness_build: Path,
) -> None:
    """The harness's own convention: an unknown mode is named on stderr and exits
    with the failure status, printing nothing on stdout."""
    run = _run_mode(harness_build, "nosuchmode")
    assert run.returncode == 1, f"stdout:\n{run.stdout}\nstderr:\n{run.stderr}"
    assert "unknown mode nosuchmode" in run.stderr, run.stderr
    assert run.stdout == "", run.stdout


@pytest.mark.parametrize("mode", sorted(MODE_CHECK_GROUPS))
def test_each_render_mode_prints_only_its_own_section(
    harness_build: Path, harness_output: str, mode: str
) -> None:
    """A mode run prints exactly its section: its check rows are the group's
    documented names and nothing else, every row it prints occurs in the
    argument-free run's output, and it ends with the result PASS line."""
    run = _run_mode(harness_build, mode)
    assert run.returncode == 0, f"stdout:\n{run.stdout}\nstderr:\n{run.stderr}"
    assert not run.stderr.strip(), run.stderr
    checks, failures, result = _counters(run.stdout)
    assert (failures, result) == (0, "PASS"), run.stdout

    group = MODE_CHECK_GROUPS[mode]
    expected = GROUP_CHECK_NAMES[group] if group is not None else ()
    rows = _rows(run.stdout)
    assert sorted(row["name"] for row in rows) == sorted(expected), (
        f"the {mode} mode printed {[row['name'] for row in rows]}, "
        f"its section documents {list(expected)}"
    )
    assert len(rows) == len(expected), run.stdout
    assert checks == len(expected), run.stdout

    fixed_lines = harness_output.splitlines()
    position = 0
    for line in run.stdout.splitlines():
        if line.startswith(("render harness checks ", "result ")):
            continue
        while position < len(fixed_lines) and fixed_lines[position] != line:
            position += 1
        assert position < len(fixed_lines), (
            f"the {mode} mode printed a row the fixed run does not carry: {line!r}"
        )
        position += 1


def test_the_render_modes_partition_the_documented_check_set(
    harness_build: Path,
) -> None:
    """The 24 modes together run exactly the fixed run's checks: their counters
    sum to the documented check set, so no mode drops or duplicates one."""
    total = 0
    for mode in sorted(MODE_CHECK_GROUPS):
        run = _run_mode(harness_build, mode)
        assert run.returncode == 0, f"stdout:\n{run.stdout}\nstderr:\n{run.stderr}"
        checks, failures, _result = _counters(run.stdout)
        assert failures == 0, run.stdout
        total += checks
    assert total == len(ALL_CHECKS), (total, len(ALL_CHECKS))


# ---- the N64P-7 final acceptance tonight sweep ---------------------------------

MODEL_OUTPUTS_JSON = ROOT / "tests" / "vectors" / "model_outputs.json"

#: The PRD's three tonight numbers, restated here so the gate can hold the
#: swept rows against them rather than trusting the harness -- the way the
#: screen centre and the size bounds above are: one Moon + five planets + ten
#: stars fill the sixteen slots, the uniform gate is strictly above ten
#: degrees, and the star source is the committed table's first ten rows
#: (docs/specs/N64P-7-prd.yaml).
TONIGHT_LIST_CAPACITY = 16
TONIGHT_ALTITUDE_GATE_DEGREES = 10.0
TONIGHT_STAR_ROW_CAP = 10

#: The six committed body labels the tonight list may name outside the star
#: table, the set tests/c/render_main.c's own tonight rows hold: the Moon and
#: the five committed planets, in the order rom/main.c's body table draws them.
#: A swept entry whose name is not one of these carries a star table name,
#: which is how the sweep counts star entries without reading the generated
#: table.
TONIGHT_BODY_LABELS = ("Moon", "Mercury", "Venus", "Mars", "Jupiter", "Saturn")

#: The five committed planets as label-to-catalog pairs: the labels the list
#: carries and the catalog names skymodel.planets' places take.
TONIGHT_PLANET_CATALOGS = {
    "Mercury": "mercury",
    "Venus": "venus",
    "Mars": "mars",
    "Jupiter": "jupiter",
    "Saturn": "saturn",
}

#: The eight compass points, from north through east, and the bucketing the
#: header documents: nearest 45-degree bucket, boundaries at 22.5 + 45*k.
COMPASS_POINTS = ("N", "NE", "E", "SE", "S", "SW", "W", "NW")

#: The Sun-side margin the scenario check keeps: a night instant must sit at
#: least this many degrees below the horizon and a day instant above it, so
#: the reason contract reads a side the horizon maths cannot flip.
TONIGHT_SUN_SIDE_MARGIN_DEGREES = 1.0


def _model_document() -> dict[str, object]:
    return json.loads(MODEL_OUTPUTS_JSON.read_text(encoding="utf-8"))


def _tonight_jd(instant: tuple[int, int, int, int, int, int]) -> float:
    """The UTC Julian date of a swept instant, the way the committed vectors
    build it."""
    return timeutils.julian_date_from_utc(datetime(*instant))


def _python_moon_altaz(jd: float, lst: float) -> tuple[float, float]:
    """The Moon's geocentric altitude and azimuth at Beacon, the chain
    tools/generate_vectors.py's moon block commits: the geocentric place
    through the same horizon conversion everything else uses, no parallax
    applied (docs/ACCURACY.md's Moon section)."""
    ra_hours, dec_degrees, _distance = moon.moon_geocentric_position(jd)
    altitude, azimuth = coordinates.altaz_from_equatorial(
        ra_hours, dec_degrees, lst, observer.BEACON.latitude_degrees
    )
    return altitude, azimuth


def _compass_point(azimuth_degrees: float) -> str:
    """The eight-point compass name re-derived from the header's rule:
    normalise into [0, 360), add half a bucket, divide one bucket out, and
    wrap the top bucket back to north."""
    normalised = azimuth_degrees % 360.0
    bucket = int((normalised + 22.5) / 45.0)
    if bucket >= len(COMPASS_POINTS):
        bucket -= len(COMPASS_POINTS)
    return COMPASS_POINTS[bucket]


def _int_args(rows: list[tuple[int, ...]]) -> list[str]:
    """Flatten int rows into command-line arguments."""
    args: list[str] = []
    for row in rows:
        args.extend(str(value) for value in row)
    return args


def _parse_tonight(out: str) -> tuple[list[re.Match[str]], dict[int, list[re.Match[str]]]]:
    """Split the emitter's tonight output into its per-instant header rows
    and its per-instant entry rows, in print order."""
    headers: list[re.Match[str]] = []
    entries: dict[int, list[re.Match[str]]] = {}
    for line in out.splitlines():
        header = TONIGHT_ROW_RE.match(line)
        if header is not None:
            headers.append(header)
            continue
        entry = TONIGHT_ENTRY_ROW_RE.match(line)
        if entry is not None:
            entries.setdefault(int(entry.group(1)), []).append(entry)
    return headers, entries


def test_the_tonight_sweep_holds_the_list_contract_at_every_instant(
    final_acceptance_harness: Path,  # noqa: F811
) -> None:
    """At every swept instant the gathered list holds the PRD's contract:
    the count inside the fixed capacity, the uniform strictly-above-gate rule,
    the descending-altitude order, no body twice, at most ten star entries,
    and every compass direction equal to the eight-point bucket the header's
    rule names for that azimuth.  A non-empty build carries no reason.  The
    PRD's three numbers are restated above as named constants, so a silently
    changed constant cannot walk through the sweep unchallenged.  Per-name
    membership -- every name a committed body or one of the committed table's
    first ten star rows -- is held C-side by this harness's own tonight rows,
    "every name is a committed body or star name" at its three committed
    instants, the ROM fallback among them; the builder may only draw from the
    committed planet table and the generated star name table, so those three
    instants witness the contract at every instant.  The instants are not
    vacuous: the scenario rows put the Sun a full degree to the side they
    claim, and with the committed sixteen-body set the list is never empty, so
    every property row here is walked on real entries."""
    instants = [*TONIGHT_SWEEP_NIGHT_INSTANTS, *TONIGHT_SWEEP_DAY_INSTANTS]
    out = run_final_acceptance_mode(
        final_acceptance_harness, "tonight", str(len(instants)), *_int_args(instants)
    )
    headers, entries_by_instant = _parse_tonight(out)
    assert len(headers) == len(instants), f"{len(headers)} of {len(instants)} headers"

    total_entries = 0
    for index, (header, instant) in enumerate(zip(headers, instants, strict=True)):
        assert int(header.group(1)) == index
        count = int(header.group(2))
        reason = header.group(4).strip()
        assert 0 <= count <= TONIGHT_LIST_CAPACITY, f"instant {instant}: count {count}"
        entries = entries_by_instant.get(index, [])
        assert len(entries) == count, f"instant {instant}: {len(entries)} of {count} entries"

        altitudes: list[float] = []
        names: list[str] = []
        star_entries = 0
        for position, entry in enumerate(entries):
            assert int(entry.group(2)) == position
            name = entry.group(3)
            altitude = float(entry.group(4))
            azimuth = float(entry.group(5))
            direction = entry.group(6)
            assert altitude > TONIGHT_ALTITUDE_GATE_DEGREES, (
                f"instant {instant} entry {position} {name}: altitude {altitude} "
                f"is not strictly above the {TONIGHT_ALTITUDE_GATE_DEGREES} degree gate"
            )
            if name not in TONIGHT_BODY_LABELS:
                star_entries += 1
            expected_direction = _compass_point(azimuth)
            assert direction == expected_direction, (
                f"instant {instant} entry {position} {name}: azimuth {azimuth} "
                f"names {expected_direction}, the list carries {direction}"
            )
            altitudes.append(altitude)
            names.append(name)
        assert star_entries <= TONIGHT_STAR_ROW_CAP, (
            f"instant {instant}: {star_entries} star entries, cap {TONIGHT_STAR_ROW_CAP}"
        )
        assert len(set(names)) == len(names), f"instant {instant}: a body is listed twice"
        assert altitudes == sorted(altitudes, reverse=True), (
            f"instant {instant}: altitudes are not non-increasing: {altitudes}"
        )
        assert count > 0, (
            f"instant {instant}: the committed sixteen-body set never leaves the "
            "list empty, so an empty build here is a regression"
        )
        assert reason == "-", f"instant {instant}: a non-empty build carries reason {reason!r}"
        total_entries += count

    # The scenario rows: the Sun sits the claimed side of the horizon by a
    # full degree at every instant, in the Python model the reason contract
    # reads.
    for instant in TONIGHT_SWEEP_NIGHT_INSTANTS:
        altitude = twilight.sun_altitude(_tonight_jd(instant), observer.BEACON)
        assert altitude < -TONIGHT_SUN_SIDE_MARGIN_DEGREES, (
            f"night instant {instant}: the Python Sun stands at {altitude} degrees"
        )
    for instant in TONIGHT_SWEEP_DAY_INSTANTS:
        altitude = twilight.sun_altitude(_tonight_jd(instant), observer.BEACON)
        assert altitude > TONIGHT_SUN_SIDE_MARGIN_DEGREES, (
            f"day instant {instant}: the Python Sun stands at {altitude} degrees"
        )

    # The anti-vacuity floor for the sweep as a whole: of the sixteen bodies
    # gathered, an instant with the Sun down still lists several above the
    # gate, so require an average of four entries per instant across the
    # nine -- a harness that printed empty or truncated lists fails here even
    # though every single-instant row above would pass.
    assert total_entries >= 4 * len(instants), (
        f"the sweep gathered only {total_entries} entries across {len(instants)} "
        "instants, under the four-per-instant floor"
    )


def test_the_tonight_entries_sit_where_the_python_sky_model_puts_them(
    final_acceptance_harness: Path,  # noqa: F811
) -> None:
    """Where the list places the bodies it names outside the star table:
    every Moon and planet entry sits at the altitude and azimuth the
    committed Python model computes for that instant, inside the bands
    tests/vectors/model_outputs.json commits for the C port against this
    model -- ``moon.altitude_degrees``/``moon.azimuth_degrees`` (1e-2
    degrees) and ``planets.altitude_degrees``/``planets.azimuth_degrees``
    (5e-2 degrees), the same bands the committed vectors judge the C port by.
    Azimuth is compared as the smaller arc between the two values, through
    the same oracle the body placement rows use.  The sweep is not vacuous:
    the Moon appears, every one of the five committed planets appears at least
    once, and the banded entries number in the dozens."""
    tolerances = _model_document()["tolerances_degrees"]
    assert isinstance(tolerances, dict)
    moon_band = float(tolerances["moon.altitude_degrees"])
    moon_az_band = float(tolerances["moon.azimuth_degrees"])
    planet_band = float(tolerances["planets.altitude_degrees"])
    planet_az_band = float(tolerances["planets.azimuth_degrees"])

    instants = [*TONIGHT_SWEEP_NIGHT_INSTANTS, *TONIGHT_SWEEP_DAY_INSTANTS]
    out = run_final_acceptance_mode(
        final_acceptance_harness, "tonight", str(len(instants)), *_int_args(instants)
    )
    headers, entries_by_instant = _parse_tonight(out)
    assert len(headers) == len(instants)

    moon_entries = 0
    planet_labels_seen: set[str] = set()
    banded = 0
    for index, (header, instant) in enumerate(zip(headers, instants, strict=True)):
        count = int(header.group(2))
        jd = _tonight_jd(instant)
        lst = timeutils.lst_hours(timeutils.gmst_hours(jd), observer.BEACON.longitude_degrees)
        moon_altitude, moon_azimuth = _python_moon_altaz(jd, lst)
        entries = entries_by_instant.get(index, [])
        assert len(entries) == count
        for entry in entries:
            name = entry.group(3)
            altitude = float(entry.group(4))
            azimuth = float(entry.group(5))
            if name == "Moon":
                moon_entries += 1
                banded += 1
                assert abs(altitude - moon_altitude) <= moon_band, (
                    f"instant {instant} Moon altitude {altitude}, the model says "
                    f"{moon_altitude}, band {moon_band}"
                )
                assert _azimuth_gap_degrees(azimuth, moon_azimuth) <= moon_az_band, (
                    f"instant {instant} Moon azimuth {azimuth}, the model says "
                    f"{moon_azimuth}, band {moon_az_band}"
                )
            elif name in TONIGHT_PLANET_CATALOGS:
                planet_labels_seen.add(name)
                banded += 1
                py_altitude, py_azimuth, _distance = planets.planet_altaz(
                    TONIGHT_PLANET_CATALOGS[name], jd, observer.BEACON
                )
                assert abs(altitude - py_altitude) <= planet_band, (
                    f"instant {instant} {name} altitude {altitude}, the model says "
                    f"{py_altitude}, band {planet_band}"
                )
                assert _azimuth_gap_degrees(azimuth, py_azimuth) <= planet_az_band, (
                    f"instant {instant} {name} azimuth {azimuth}, the model says "
                    f"{py_azimuth}, band {planet_az_band}"
                )

    assert moon_entries >= 1, "the sweep never listed the Moon"
    assert planet_labels_seen == set(TONIGHT_PLANET_CATALOGS), (
        f"the sweep never listed every committed planet: {sorted(planet_labels_seen)}"
    )
    assert banded >= 20, f"only {banded} entries were checked against the model"


def test_the_tonight_mode_refuses_a_malformed_row_and_a_size_mismatch(
    final_acceptance_harness: Path,  # noqa: F811
) -> None:
    """The tonight mode fails loudly instead of printing a plausible walk: a
    field that is not an integer and a workload whose size does not match its
    count each exit 2 and name the problem on stderr, so the sweeps above
    cannot pass on a harness that silently dropped their input.  The unknown
    mode and the localtime and wrap refusals are asserted in
    tests/test_localtime.py, the offsetstep refusals in tests/test_sky_utc_c.py."""
    malformed = subprocess.run(
        [
            str(final_acceptance_harness),
            "tonight",
            "1",
            "2026",
            "11",
            "not-a-number",
            "3",
            "0",
            "0",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert malformed.returncode == 2, malformed.stdout + malformed.stderr
    assert "malformed" in malformed.stderr

    short = subprocess.run(
        [
            str(final_acceptance_harness),
            "tonight",
            "2",
            "2026",
            "11",
            "29",
            "3",
            "0",
            "0",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert short.returncode == 2, short.stdout + short.stderr
    assert "mismatch" in short.stderr


# ---- the folded N64P-11 sweep: compass, readout and guard -------------------------
#
# tests/c/render_main.c carries the render half of the N64P-11 final acceptance
# fold as argv emitter modes beside the fixed section modes: `sweep <n>` walks
# the deleted final acceptance gate's 93-view workload -- the workload, the
# witness table and the fin-row half live in tests/test_horizon_harness_c.py,
# imported above -- printing one `cmp` row per compass bucket and one `rdo`
# row per view beside the `fin` rows, and `guard <az> <alt>` exercises the
# readout buffer guard.  The rows are read from the build/c binary `make test-c`
# builds and counted explicitly below, and held against the double oracles the
# fixed compass and readout rows are held against -- the same gnomonic chain
# with the anchor and the cull rules named, the same formatter arithmetic -- at
# the sweep's wider conditioning band, with the deleted gate's ambiguity skips
# and anti-vacuity floors.

#: The folded sweep mode's compass row shape, as the gate pins it: the view's
#: own az/alt echo, the bucket and its character count, the raw projected
#: anchor (ax, ay, av) the placement offsets, the placement itself and the
#: verdict.  The regex only matches finite decimals, so a NaN or an infinity
#: fails the row count first rather than parsing.
SWEEP_CMP_ROW_RE = re.compile(
    r"^cmp view=(?P<view>\d+) az=(?P<az>-?[0-9.]+) alt=(?P<alt>-?[0-9.]+) "
    r"b=(?P<b>\d+) chars=(?P<chars>\d+) ax=(?P<ax>-?[0-9.]+) "
    r"ay=(?P<ay>-?[0-9.]+) av=(?P<av>[01]) x=(?P<x>-?[0-9.]+) "
    r"y=(?P<y>-?[0-9.]+) visible=(?P<visible>[01])$",
    re.MULTILINE,
)

#: The folded sweep mode's readout row shape: the view's own az/alt echo and
#: the direction line starfield_view_readout wrote.
SWEEP_RDO_ROW_RE = re.compile(
    r"^rdo view=(?P<view>\d+) az=(?P<az>-?[0-9.]+) alt=(?P<alt>-?[0-9.]+) "
    r"text=(?P<text>.*)$",
    re.MULTILINE,
)

#: The folded guard mode's row shape: the too-small buffer's untouched verdict
#: and the full line the exact-size buffer received.
GUARD_ROW_RE = re.compile(
    r"^guard small_untouched=(?P<untouched>[01]) exact=(?P<exact>.*)$",
    re.MULTILINE,
)

# The compass bucketing, the point count and the readout buffer's maximum, read
# back out of the sources rather than restated, so the oracles below hold the
# printed rows to the committed rules -- the same way the zoom oracle reads its
# ladder out of the source.
COMPASS_BUCKET_DEGREES = _source_define(STARFIELD_C, "STARFIELD_COMPASS_BUCKET_DEGREES")
COMPASS_FIRST_BOUNDARY_DEGREES = _source_define(
    STARFIELD_C, "STARFIELD_COMPASS_FIRST_BOUNDARY_DEGREES")
COMPASS_POINT_COUNT = _source_int_define(STARFIELD_C, "STARFIELD_COMPASS_POINT_COUNT")
READOUT_MAX_BYTES = _source_int_define(STARFIELD_H, "STARFIELD_READOUT_MAX_BYTES")

# The compass names, read out of the one table the render layer has rather than
# restated here, so the readout oracle's bucket order is the source's own.
_COMPASS_POINTS_RE = re.compile(
    r"static const char \*const starfield_compass_points\[[^\]]+\]\s*=\s*\{(?P<names>[^}]*)\}",
    re.DOTALL,
)


def _compass_point_names() -> tuple[str, ...]:
    """The compass point table of src/render/starfield.c, in bucket order."""
    text = STARFIELD_C.read_text(encoding="utf-8")
    match = _COMPASS_POINTS_RE.search(text)
    assert match is not None, "starfield.c names no starfield_compass_points table"
    names = tuple(re.findall(r'"([^"]+)"', match["names"]))
    assert len(names) == COMPASS_POINT_COUNT, (
        f"the table carries {len(names)} names, the define says {COMPASS_POINT_COUNT}"
    )
    return names


COMPASS_NAMES = _compass_point_names()

# The asymptote band on the forward component: at or below it the direction is
# at or past the 90-degree asymptote in both precisions (the band is a hundred
# times the cull threshold's float32 rounding and far below the sweep's
# smallest well-conditioned component), so both paths must cull to the zeroed
# record.
ASYMPTOTE_FORWARD = 1e-4

# The field every sweep view projects through: the mode builds a
# zero-initialised view, which carries no rung, so starfield_fov_degrees
# answers the rung-0 default field -- the fixed 90 x 67.5 degree view every
# fixed section projects through -- and the sweep's tangents are that field's.
SWEEP_TAN_HALF_FOV_X = math.tan(math.radians(FOV_X_DEGREES / 2.0))
SWEEP_TAN_HALF_FOV_Y = math.tan(math.radians(FOV_Y_DEGREES / 2.0))


def _sweep_compass_reference(altitude_degrees: float, azimuth_degrees: float,
                             bucket: int, chars: int) -> dict[str, object]:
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

    ax = ORACLE_SCREEN_HALF_WIDTH + (b / a) * (
        ORACLE_SCREEN_HALF_WIDTH / SWEEP_TAN_HALF_FOV_X)
    ay = ORACLE_SCREEN_HALF_HEIGHT - (c / a) * (
        ORACLE_SCREEN_HALF_HEIGHT / SWEEP_TAN_HALF_FOV_Y)
    av = 1 if (0.0 <= ax <= SCREEN_MAX_X and 0.0 <= ay <= SCREEN_MAX_Y) else 0
    result = {"asymptote": False, "forward_cull": False, "a": a,
              "ax": ax, "ay": ay, "av": av, "x": 0.0, "y": 0.0, "visible": 0}
    if av == 0:
        return result

    # The anchor offset: the baseline one glyph height above the horizon
    # point, the column the horizon point's own.
    y = ay - ORACLE_GLYPH_HEIGHT
    result["y"] = y
    result["x"] = ax

    # The two label rules, decided on the offset placement, then the zeroed
    # record for anything culled.
    if ax < LABEL_RESERVED_MAX_X and y < LABEL_RESERVED_MAX_Y:
        return result
    safe_max_x = ORACLE_SCREEN_WIDTH - ORACLE_TITLE_SAFE_MARGIN_X
    safe_max_y = ORACLE_SCREEN_HEIGHT - ORACLE_TITLE_SAFE_MARGIN_Y
    if not (ax >= ORACLE_TITLE_SAFE_MARGIN_X
            and ax + chars * ORACLE_GLYPH_ADVANCE <= safe_max_x
            and y - ORACLE_GLYPH_HEIGHT >= ORACLE_TITLE_SAFE_MARGIN_Y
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


def _is_ambiguous_compass(ref: dict[str, object], chars: int) -> bool:
    """True when any cull decision the placement made sits within the
    ambiguity margin of its bound, so the float32 chain could land on the
    other side and the strict comparison would not be about the rule.  A
    behind-view record is decided: the component is unambiguously under the
    threshold in both precisions."""
    if ref["asymptote"] or ref["forward_cull"]:
        return bool(ref["asymptote"])
    ax, ay, y = float(ref["ax"]), float(ref["ay"]), float(ref["y"])
    safe_max_x = ORACLE_SCREEN_WIDTH - ORACLE_TITLE_SAFE_MARGIN_X
    safe_max_y = ORACLE_SCREEN_HEIGHT - ORACLE_TITLE_SAFE_MARGIN_Y
    bounds = (
        (ax, 0.0), (ax, SCREEN_MAX_X),
        (ay, 0.0), (ay, SCREEN_MAX_Y),
        (ax, LABEL_RESERVED_MAX_X), (y, LABEL_RESERVED_MAX_Y),
        (ax, ORACLE_TITLE_SAFE_MARGIN_X),
        (ax + chars * ORACLE_GLYPH_ADVANCE, safe_max_x),
        (y - ORACLE_GLYPH_HEIGHT, ORACLE_TITLE_SAFE_MARGIN_Y),
        (y, safe_max_y),
    )
    return any(abs(value - bound) <= AMBIGUITY_MARGIN_PX for value, bound in bounds)


def _run_emitter_mode(executable: Path, *args: str) -> str:
    """Run one folded emitter mode and return its stdout.  The emitter modes
    print their rows, the checks tally and the result line, and nothing else:
    no stderr on success, exit 1 on an unknown mode, exit 2 on a malformed
    workload."""
    run = subprocess.run([str(executable), *args], capture_output=True, text=True,
                         check=False, cwd=ROOT)
    assert run.returncode == 0, f"the mode failed:\n{run.stdout}\n{run.stderr}"
    assert not run.stderr.strip(), run.stderr
    assert run.stdout.rstrip().endswith("result PASS"), run.stdout
    return run.stdout


@pytest.fixture(scope="session")
def folded_sweep_rows(folded_sweep_output: str) -> dict[str, object]:  # noqa: F811
    """The folded sweep's printed rows, parsed once per session: the fin rows
    by view index through the horizon gate's parser, the cmp rows by view as a
    bucket-ordered list and the rdo rows by view.  Every count is held to the
    workload -- eight cmp rows per view in bucket order 0..7, one rdo row per
    view, no duplicates -- so a truncated or duplicated walk fails here before
    any row is judged."""
    fins = _folded_fin_rows(folded_sweep_output)

    comps: dict[int, list[dict[str, str]]] = {view: [] for view in range(len(FINAL_VIEWS))}
    cmp_rows = [match.groupdict() for match in SWEEP_CMP_ROW_RE.finditer(folded_sweep_output)]
    assert len(cmp_rows) == len(FINAL_VIEWS) * COMPASS_POINT_COUNT, (
        f"{len(cmp_rows)} of {len(FINAL_VIEWS) * COMPASS_POINT_COUNT} cmp rows parsed"
    )
    for row in cmp_rows:
        view = int(row["view"])
        bucket = int(row["b"])
        assert 0 <= bucket < COMPASS_POINT_COUNT, f"cmp row carries bucket {bucket}"
        assert not any(int(entry["b"]) == bucket for entry in comps[view]), (
            f"view {view} printed bucket {bucket} twice"
        )
        comps[view].append(row)
    for entries in comps.values():
        entries.sort(key=lambda row: int(row["b"]))
        assert [int(entry["b"]) for entry in entries] == list(range(COMPASS_POINT_COUNT)), (
            f"view carries buckets {[int(entry['b']) for entry in entries]}"
        )

    rdos: dict[int, dict[str, str]] = {}
    rdo_rows = [match.groupdict() for match in SWEEP_RDO_ROW_RE.finditer(folded_sweep_output)]
    assert len(rdo_rows) == len(FINAL_VIEWS), (
        f"{len(rdo_rows)} of {len(FINAL_VIEWS)} rdo rows parsed"
    )
    for row in rdo_rows:
        view = int(row["view"])
        assert view not in rdos, f"view {view} printed twice"
        rdos[view] = row
    return {"fins": fins, "comps": comps, "rdos": rdos}


def test_the_folded_sweep_compass_rows_match_the_double_oracle(
    folded_sweep_rows: dict[str, object],
) -> None:
    """Every cmp row of the 93-view sweep lands where the independent double
    oracle says: the placement at its anchor plus glyph offset within
    TOL_SWEEP_POS_PX with the same cull verdicts, the asymptote rows culled
    to the zeroed record, the not-visible placements carrying the zeroed
    record -- rows the float32 chain could decide either way are held to the
    finite and zeroed rules and counted, with minimum counts asserted so the
    sweep cannot pass by skipping."""
    comps = folded_sweep_rows["comps"]
    counts = {"cmp_strict": 0, "cmp_skipped": 0, "cmp_asymptote": 0, "cmp_visible": 0}

    for view, (azimuth, altitude) in enumerate(FINAL_VIEWS):
        for entry in comps[view]:
            bucket = int(entry["b"])
            chars = int(entry["chars"])
            assert chars == len(COMPASS_NAMES[bucket]), (
                f"view {view} bucket {bucket}: {chars} characters, the bucket "
                f"name {COMPASS_NAMES[bucket]!r} carries {len(COMPASS_NAMES[bucket])}"
            )
            ref = _sweep_compass_reference(altitude, azimuth, bucket, chars)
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
                # Tolerance: TOL_SWEEP_POS_PX on the printed %.6f anchor values.
                assert abs(float(entry["ax"]) - float(ref["ax"])) <= TOL_SWEEP_POS_PX, (
                    f"view {view} bucket {bucket}: anchor x {entry['ax']}, the "
                    f"oracle says {ref['ax']}, band {TOL_SWEEP_POS_PX}"
                )
                assert abs(float(entry["ay"]) - float(ref["ay"])) <= TOL_SWEEP_POS_PX, (
                    f"view {view} bucket {bucket}: anchor y {entry['ay']}, the "
                    f"oracle says {ref['ay']}, band {TOL_SWEEP_POS_PX}"
                )
            assert got_place_visible == ref["visible"], (
                f"view {view} bucket {bucket} (az {azimuth} alt {altitude}): "
                f"harness says visible {got_place_visible}, the oracle says "
                f"{ref['visible']}"
            )
            if ref["visible"] == 1:
                # Tolerance: TOL_SWEEP_POS_PX on the placement's own coordinates.
                assert abs(float(entry["x"]) - float(ref["x"])) <= TOL_SWEEP_POS_PX, (
                    f"view {view} bucket {bucket}: placement x {entry['x']}, "
                    f"the oracle says {ref['x']}, band {TOL_SWEEP_POS_PX}"
                )
                assert abs(float(entry["y"]) - float(ref["y"])) <= TOL_SWEEP_POS_PX, (
                    f"view {view} bucket {bucket}: placement y {entry['y']}, "
                    f"the oracle says {ref['y']}, band {TOL_SWEEP_POS_PX}"
                )

    # The anti-vacuity counts: the sweep must actually decide most rows.
    assert counts["cmp_strict"] >= 400, (
        f"only {counts['cmp_strict']} compass rows strictly compared"
    )
    assert counts["cmp_asymptote"] >= 10, (
        f"only {counts['cmp_asymptote']} asymptote rows witnessed"
    )
    assert counts["cmp_visible"] >= 20, (
        f"only {counts['cmp_visible']} visible compass placements"
    )


def test_the_folded_sweep_readout_rows_are_the_exact_direction_lines(
    folded_sweep_rows: dict[str, object],
) -> None:
    """Every rdo row of the 93-view sweep is the oracle's direction line at
    exact string equality: the bucket name, the wrapped three-digit azimuth,
    the clamped integer altitude -- the panel's two-line contract, with no
    tolerance to hide a rounding behind."""
    rdos = folded_sweep_rows["rdos"]
    for view, (azimuth, altitude) in enumerate(FINAL_VIEWS):
        want_text = _readout_reference(azimuth, altitude)
        assert rdos[view]["text"] == want_text, (
            f"view {view} (az {azimuth} alt {altitude}): harness prints "
            f"{rdos[view]['text']!r}, the oracle says {want_text!r} -- exact "
            "string equality, the panel's two-line contract"
        )


def test_the_folded_sweep_cross_stage_invariants_hold_for_every_view(
    folded_sweep_rows: dict[str, object],
) -> None:
    """The invariants no single stage owns: a not-visible horizon leaves no
    compass label visible anywhere -- the rule the ROM's pass gate mirrors;
    every visible label sits one glyph height above the very line the fin rows
    print, at the line's own columns, its text rectangle inside the title-safe
    box and clear of the reserved readout rectangle.  The horizon line's own
    levelness and frame span are held in tests/test_horizon_harness_c.py."""
    fins = folded_sweep_rows["fins"]
    comps = folded_sweep_rows["comps"]
    safe_min_x = ORACLE_TITLE_SAFE_MARGIN_X
    safe_max_x = ORACLE_SCREEN_WIDTH - ORACLE_TITLE_SAFE_MARGIN_X
    safe_min_y = ORACLE_TITLE_SAFE_MARGIN_Y
    safe_max_y = ORACLE_SCREEN_HEIGHT - ORACLE_TITLE_SAFE_MARGIN_Y

    for view in range(len(FINAL_VIEWS)):
        fin = fins[view]
        entries = comps[view]

        if int(fin["visible"]) == 1:
            horizon_y = (float(fin["y0"]) + float(fin["y1"])) / 2.0
        else:
            horizon_y = None

        for entry in entries:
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
            # Tolerance: TOL_SWEEP_POS_PX, the sweep band.
            assert (abs(float(entry["y"]) + ORACLE_GLYPH_HEIGHT - horizon_y)
                    <= TOL_SWEEP_POS_PX), (
                f"view {view} bucket {bucket}: the label's baseline row "
                f"{entry['y']} plus one glyph height does not land on the "
                f"horizon row {horizon_y} -- the two stages compute one "
                "geometry"
            )
            assert (abs(float(entry["y"])
                        - (float(entry["ay"]) - ORACLE_GLYPH_HEIGHT))
                    <= TOL_SWEEP_POS_PX), (
                f"view {view} bucket {bucket}: the placement is not one glyph "
                "height above its own anchor"
            )
            assert abs(float(entry["x"]) - float(entry["ax"])) <= TOL_SWEEP_POS_PX, (
                f"view {view} bucket {bucket}: the placement's column is not "
                "its anchor's own"
            )
            x, y = float(entry["x"]), float(entry["y"])
            assert x >= min(float(fin["x0"]), float(fin["x1"])) - TOL_SWEEP_POS_PX, (
                f"view {view} bucket {bucket}: the label's column {x} is left "
                "of the horizon line's span"
            )
            assert x <= max(float(fin["x0"]), float(fin["x1"])) + TOL_SWEEP_POS_PX, (
                f"view {view} bucket {bucket}: the label's column {x} is right "
                "of the horizon line's span"
            )
            # The title-safe and reserved rules, recomputed from the printed
            # rectangle: the label the draw stage would print lies inside the
            # safe box and clear of the readout band.
            assert x >= safe_min_x and x + chars * ORACLE_GLYPH_ADVANCE <= safe_max_x, (
                f"view {view} bucket {bucket}: the visible label's text column "
                f"span [{x}, {x + chars * ORACLE_GLYPH_ADVANCE}] leaves the "
                f"title-safe columns [{safe_min_x}, {safe_max_x}]"
            )
            assert y - ORACLE_GLYPH_HEIGHT >= safe_min_y and y <= safe_max_y, (
                f"view {view} bucket {bucket}: the visible label's text row "
                f"span [{y - ORACLE_GLYPH_HEIGHT}, {y}] leaves the title-safe "
                f"rows [{safe_min_y}, {safe_max_y}]"
            )
            assert not (x < LABEL_RESERVED_MAX_X and y < LABEL_RESERVED_MAX_Y), (
                f"view {view} bucket {bucket}: the visible label lands inside "
                "the reserved readout rectangle"
            )


def test_the_folded_sweep_witness_views_hold_their_compass_verdicts(
    folded_sweep_rows: dict[str, object],
) -> None:
    """The views the ticket and the PRD name, held to their exact verdicts on
    the render side: the PRD's four views show exactly S, E, none and W, and
    the example view's S label sits at the view's own column one glyph height
    above the oracle's horizon line; the reserved-rectangle witness's NW label
    is culled by the reserved rule alone -- its anchor on screen, in front of
    the view and title-safe inside.  The fin_visible half of the table is
    held in tests/test_horizon_harness_c.py."""
    fins = folded_sweep_rows["fins"]
    comps = folded_sweep_rows["comps"]
    rdos = folded_sweep_rows["rdos"]

    for (azimuth, altitude), want in EXPLICIT_VIEW_TABLE.items():
        view = FINAL_VIEWS.index((azimuth, altitude))
        visible_buckets = tuple(
            int(entry["b"]) for entry in comps[view]
            if int(entry["visible"]) == 1
        )
        assert visible_buckets == want["visible_buckets"], (
            f"view (az {azimuth} alt {altitude}): visible buckets "
            f"{visible_buckets}, the table says {want['visible_buckets']}"
        )
        assert rdos[view]["text"] == want["readout"], (
            f"view (az {azimuth} alt {altitude}): readout "
            f"{rdos[view]['text']!r}, the table says {want['readout']!r}"
        )

    # The example view's S label sits at the view's own column, one glyph
    # height above the horizon line the same view prints.
    view = FINAL_VIEWS.index((180.0, 30.0))
    fin = fins[view]
    s_row = next(entry for entry in comps[view] if int(entry["b"]) == 4)
    want_line = _horizon_reference(30.0, 180.0)
    assert int(fin["visible"]) == 1 and want_line[4] == 1
    # Tolerance: TOL_SWEEP_POS_PX on the printed values.
    assert (abs(float(s_row["x"]) - ORACLE_SCREEN_HALF_WIDTH) <= TOL_SWEEP_POS_PX), (
        f"the S label's column {s_row['x']} is not the view's own centre"
    )
    assert (abs(float(s_row["y"]) - (want_line[1] - ORACLE_GLYPH_HEIGHT))
            <= TOL_SWEEP_POS_PX), (
        f"the S label's baseline {s_row['y']} is not one glyph height above "
        f"the oracle's horizon row {want_line[1]}"
    )
    assert abs(float(fin["y0"]) - want_line[1]) <= TOL_SWEEP_POS_PX, (
        f"the example view's horizon row {fin['y0']} is not the oracle's "
        f"{want_line[1]}"
    )

    # The reserved-rectangle witness: view az 345 alt -21 puts the NW point's
    # horizon inside the reserved rectangle, on screen, in front of the view
    # and title-safe inside -- so the reserved rule is the only one left that
    # can cull it, and a build that dropped the rule shows the label here.
    view = FINAL_VIEWS.index((345.0, -21.0))
    nw = next(entry for entry in comps[view] if int(entry["b"]) == 7)
    assert int(nw["av"]) == 1, (
        f"the witness anchor is not on screen and in front (av={nw['av']}), "
        "so the reserved rule is not the deciding one"
    )
    ax, ay = float(nw["ax"]), float(nw["ay"])
    assert 0.0 <= ax <= SCREEN_MAX_X and 0.0 <= ay <= SCREEN_MAX_Y
    assert ax >= ORACLE_TITLE_SAFE_MARGIN_X and ax < LABEL_RESERVED_MAX_X, (
        f"the witness anchor's column {ax} is not inside the reserved band"
    )
    assert (ay - ORACLE_GLYPH_HEIGHT >= ORACLE_TITLE_SAFE_MARGIN_Y
            and ay - ORACLE_GLYPH_HEIGHT < LABEL_RESERVED_MAX_Y), (
        f"the witness anchor's offset row {ay - ORACLE_GLYPH_HEIGHT} is not "
        "inside the reserved band and title-safe"
    )
    assert int(nw["visible"]) == 0 and float(nw["x"]) == 0.0 and float(nw["y"]) == 0.0, (
        "the witness label is not culled to the zeroed record"
    )


def test_the_readout_buffer_guard_holds(harness_build: Path) -> None:
    """The formatter's error state: a buffer one byte short of
    STARFIELD_READOUT_MAX_BYTES is left untouched -- not one byte written --
    and a buffer of exactly the maximum receives the full line, on the
    longest line the formatter can build and on a short one."""
    for azimuth, altitude in ((135.0, -95.0), (0.0, 0.0)):
        out = _run_emitter_mode(harness_build, "guard", repr(azimuth), repr(altitude))
        match = GUARD_ROW_RE.search(out)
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


def test_the_folded_sweep_mode_refuses_a_malformed_row_and_a_size_mismatch(
    harness_build: Path,
) -> None:
    """The sweep mode fails loudly instead of printing a plausible walk: a
    field that is not a number and a workload whose size does not match its
    count each exit 2 and name the problem on stderr, so the sweeps above
    cannot pass on a harness that silently dropped its input."""
    malformed = subprocess.run(
        [str(harness_build), "sweep", "1", "180.0", "not-a-number"],
        capture_output=True, text=True, check=False,
    )
    assert malformed.returncode == 2, malformed.stdout + malformed.stderr
    assert "malformed" in malformed.stderr

    short = subprocess.run(
        [str(harness_build), "sweep", "2", "180.0", "30.0"],
        capture_output=True, text=True, check=False,
    )
    assert short.returncode == 2, short.stdout + short.stderr
    assert "mismatch" in short.stderr


def test_the_folded_guard_mode_refuses_a_missing_or_malformed_pair(
    harness_build: Path,
) -> None:
    """The guard mode fails loudly instead of guessing: a missing altitude and
    an azimuth that is not a number each exit 2 with the problem named on
    stderr."""
    missing = subprocess.run(
        [str(harness_build), "guard", "180.0"],
        capture_output=True, text=True, check=False,
    )
    assert missing.returncode == 2, missing.stdout + missing.stderr
    assert "guard" in missing.stderr

    malformed = subprocess.run(
        [str(harness_build), "guard", "not-a-number", "30.0"],
        capture_output=True, text=True, check=False,
    )
    assert malformed.returncode == 2, malformed.stdout + malformed.stderr
    assert "guard" in malformed.stderr
