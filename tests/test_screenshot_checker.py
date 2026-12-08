"""Fixture gate for tools/check_screenshot.py (docs/specs/N64P-4-prd.yaml US-5 and US-6).

The checker's job is to refuse the pre-fix all-black picture and accept a drawn star
field, so the gate feeds it pictures it builds here rather than any committed screenshot:

* ``classify_pixels`` is tested on in-memory RGB byte arrays -- all black, a sparse lit
  field, a mostly-white frame, and a frame whose only lit pixels are text inside the
  excluded box -- so the counting rules are checked without a file at all;
* ``check_image`` and ``main(argv)`` need a real PNG, so every case is written as a PNG
  under ``build/screenshot_fixtures/`` by the stdlib zlib/struct writer below (the
  PRD's data_model records fixtures as build output, never committed input; the
  ``build/`` line of ``.gitignore`` keeps them out of git and
  :func:`test_fixtures_stay_out_of_git` asserts that).  No PNG fixture is committed;
  the only PNGs git tracks are the README's ``docs/screenshot.png`` and the four
  smoke-scene references under ``tests/references/`` (committed test vectors, not
  fixtures -- docs/DECISIONS.md's N64P-17 entry records their regeneration policy),
  and the same test pins that set.
* the passing fixture is the frame the ROM would draw for the stars the host pipeline
  harness reports: the ``pipeline star <x>,<y>,<size>`` lines tests/c/pipeline_main.c
  prints for the fixed instant and the opening view, rasterized with the ROM's own
  rectangle and grey rules.  No star position here is invented.
* the failing fixtures are the four US-6 names -- all black (the pre-fix ROM's actual
  output), too few lit pixels, mostly white, and text confined to TEXT_REGION_EXCLUDE --
  and the exit code of ``main`` is asserted for each of them, plus a missing file and a
  file that is not a PNG.
* ``MIN_LIT_PIXELS`` is pinned to the calibrated fraction of the harness ``drawn`` count
  (docs/specs/N64P-4-prd.yaml Decision, CFU1), so raising or lowering it cannot quietly
  make the gate vacuous.
* the hue fixtures are synthetic fields of tinted dots: dim-only blue-white and orange-red
  at the ROM's dimmest star grey, with one 2x2 tint on a grey under the lit floor that
  stays unlit and carries no hue; one hue end only, which fails the other rule; and a
  grey-only field that holds the size, lit and sky rules while both hue rules read 0.
* the thresholds themselves are pinned as named module constants, and the CLI is asserted
  to carry no threshold-tuning flag (docs/specs/N64P-4-interview.yaml Q04).

Run with `python3 -m pytest -q tests/test_screenshot_checker.py` or as part of `make test`.
"""

from __future__ import annotations

import math
import shutil
import struct
import subprocess
import sys
import zlib
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

ROOT = Path(__file__).resolve().parent.parent
TOOLS = ROOT / "tools"
TESTS = ROOT / "tests"
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))
if str(TESTS) not in sys.path:
    sys.path.insert(0, str(TESTS))

import check_screenshot as checker  # noqa: E402
import test_catalog_render_pipeline as pipeline  # noqa: E402
import test_render_harness_c as tintgate  # noqa: E402

if TYPE_CHECKING:
    from collections.abc import Iterable

_UINT32 = struct.Struct("!I")
_IHDR = struct.Struct("!IIBBBBB")
_PNG = b"\x89PNG\r\n\x1a\n"

# Where the generated PNG fixtures are written: under the already-ignored build/ tree,
# one subdirectory per test, so a run leaves nothing in git and nothing to clean up.
FIXTURE_ROOT = ROOT / "build" / "screenshot_fixtures"

# The calibration the PRD's Decision records: MIN_LIT_PIXELS is calibrated from the
# harness's `pipeline drawn` count at roughly 50% of the lit-pixel count that count
# implies.  The two named numbers below restate that from the harness's own output:
# MIN_LIT_PIXELS per drawn star, and MIN_LIT_PIXELS against the sum of the drawn point
# areas (each star's size x size rectangle, the covered pixels the comment at
# MIN_LIT_PIXELS in tools/check_screenshot.py counts).
CALIBRATED_LIT_PIXELS_PER_DRAWN_STAR = 0.75
CALIBRATION_TOLERANCE_PX = 8
CALIBRATED_AREA_FRACTION = 0.5
CALIBRATED_AREA_FRACTION_TOLERANCE = 0.1

# The hue calibration (docs/specs/N64P-10-prd.yaml US-4): the two counts make smoke
# measured on build/smoke.png at the round-tinted-star HEAD -- `make smoke` printed 218
# blue-white and 415 orange-red of 1,748 lit pixels outside the text box, and the same run
# with the lines off printed 206 and 419, which is what shows the counts are the stars'
# B-V tint rather than the constellation lines' own blue-grey.  The two minima sit at half
# those measurements rounded down to a multiple of 50, the same half-headroom MIN_LIT_PIXELS
# is calibrated with.
SMOKE_BLUEWHITE_PIXELS = 218
SMOKE_ORANGERED_PIXELS = 415
HUE_CALIBRATED_FRACTION = 0.5
HUE_CALIBRATED_FRACTION_TOLERANCE = 0.15

# The colours the fixtures paint their stars with.  Every one is a B-V of the colour sweep
# tests/c/render_main.c measures, put on a grey through the double restatement of
# starfield_bv_to_rgb that tests/test_render_harness_c.py pins to the compiled mapping, so
# no RGB triple here is invented and a tint change moves these fixtures with the tint.
HUE_BLUEWHITE_BV = -0.4
HUE_ORANGERED_BV = 2.0
HUE_NEUTRAL_BV = 0.47
# The B-Vs the known-good field cycles its stars through: the two hue ends, the near-neutral
# colour the Sun has, and the two mid-range colours between them.
HUE_SWEEP_BVS = (HUE_BLUEWHITE_BV, 0.0, HUE_NEUTRAL_BV, 1.0, HUE_ORANGERED_BV)
# The bright fixture grey is STARS_GREY_MAX - 15 = 240 rather than STARS_GREY_MAX, because at
# grey 252 or above a blue tint clamps its blue channel at 255 and its B - R gap falls under
# the checker's margin -- the grey-ramp rows tests/c/render_main.c prints for B-V -0.4 give
# B - R = 55 at grey 240, 43 at 252 and 40 at 255.  The bright fixture is a star one step
# below the top of the ramp, which is what the clamping means for the gate.
HUE_BRIGHT_GREY_BELOW_MAX = 15


def _chunk(kind: bytes, body: bytes) -> bytes:
    head = _UINT32.pack(len(body)) + kind + body
    return head + _UINT32.pack(zlib.crc32(head[4:]) & 0xFFFFFFFF)


def _png(width: int, height: int, rgb: bytes, *, interlace: int = 0) -> bytes:
    """Write *rgb* as an 8-bit truecolour PNG with filter type 0 on every row."""
    stride = width * 3
    raw = bytearray()
    for row in range(height):
        raw.append(0)
        raw += rgb[row * stride : (row + 1) * stride]
    return (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", _IHDR.pack(width, height, 8, 2, 0, 0, interlace))
        + _chunk(b"IDAT", zlib.compress(bytes(raw), 6))
        + _chunk(b"IEND", b"")
    )


def _canvas(width: int = 320, height: int = 240, grey: int = 0) -> bytearray:
    """An RGB buffer filled with one grey level."""
    return bytearray(bytes((grey,)) * width * height * 3)


def _put(rgb: bytearray, width: int, x: int, y: int, grey: int) -> None:
    """Light one pixel of *rgb*."""
    index = (y * width + x) * 3
    rgb[index] = grey
    rgb[index + 1] = grey
    rgb[index + 2] = grey


def _put_colour(rgb: bytearray, width: int, x: int, y: int, colour: tuple[int, int, int]) -> None:
    """Paint one pixel of *rgb* with an RGB triple."""
    index = (y * width + x) * 3
    rgb[index : index + 3] = bytes(colour)


def _tinted(bv: float, grey: int) -> tuple[int, int, int]:
    """starfield_bv_to_rgb's triple for (bv, grey), through the double restatement in
    tests/test_render_harness_c.py that its own gate pins to the compiled mapping."""
    red, green, blue = tintgate._tint_reference(bv, grey)
    return int(red), int(green), int(blue)


def _rom_grey_bounds() -> tuple[int, int]:
    """STARS_GREY_MIN and STARS_GREY_MAX as rom/main.c defines them."""
    source = (ROOT / "rom" / "main.c").read_text()
    return int(_grep_define(source, "STARS_GREY_MIN")), int(_grep_define(source, "STARS_GREY_MAX"))


def _hue_palette() -> tuple[tuple[int, int, int], ...]:
    """The two hue ends at the ROM's own grey ends: dim and bright blue-white, then dim and
    bright orange-red.  Every entry is a tint the render layer produces, not a chosen RGB."""
    grey_min, grey_max = _rom_grey_bounds()
    bright = grey_max - HUE_BRIGHT_GREY_BELOW_MAX
    return (
        _tinted(HUE_BLUEWHITE_BV, grey_min),
        _tinted(HUE_BLUEWHITE_BV, bright),
        _tinted(HUE_ORANGERED_BV, grey_min),
        _tinted(HUE_ORANGERED_BV, bright),
    )


def _dots(
    rgb: bytearray,
    width: int,
    height: int,
    count: int,
    colours: tuple[tuple[int, int, int], ...] | None = None,
) -> int:
    """Light non-overlapping 2x2 dots below the text box until *count* pixels are lit.

    The dots cycle through *colours*, which defaults to :func:`_hue_palette`, so a fixture
    built here carries both hue ends the way the drawn field does.
    """
    palette = _hue_palette() if colours is None else colours
    _box_x0, _box_y0, _box_x1, box_y1 = checker.TEXT_REGION_EXCLUDE
    lit = 0
    dot = 0
    y = box_y1 + 1
    while lit < count and y + 1 < height - 1:
        for x in range(1, width - 2, 2):
            colour = palette[dot % len(palette)]
            dot += 1
            _put_colour(rgb, width, x, y, colour)
            _put_colour(rgb, width, x + 1, y, colour)
            _put_colour(rgb, width, x, y + 1, colour)
            _put_colour(rgb, width, x + 1, y + 1, colour)
            lit += 4
            if lit >= count:
                break
        y += 3
    return lit


def _fill_rect(
    rgb: bytearray,
    width: int,
    height: int,
    x0: int,
    y0: int,
    x1: int,
    y1: int,
    grey: int | tuple[int, int, int],
) -> None:
    """Fill the half-open pixel rectangle [x0, x1) x [y0, y1) with *grey* or one RGB triple."""
    colour = (grey, grey, grey) if isinstance(grey, int) else grey
    for row in range(max(y0, 0), min(y1, height)):
        for column in range(max(x0, 0), min(x1, width)):
            _put_colour(rgb, width, column, row, colour)


def _grey_level(size: float, grey_min: int, grey_max: int) -> int:
    """grey_level() in rom/main.c: the size's fraction of the [1, 3] px band, over the
    STARS_GREY_MIN..STARS_GREY_MAX grey ramp, clamped at both ends as that function does."""
    fraction = min(max((size - 1.0) * 0.5, 0.0), 1.0)
    return int(grey_min + fraction * (grey_max - grey_min))


def _drawn_field(
    stars: Iterable[tuple[float, float, float]], grey_min: int, grey_max: int
) -> bytearray:
    """Rasterize the harness's drawn stars the way draw_stars() in rom/main.c fills them.

    Each star is the half-open rectangle [x, x + size) x [y, y + size) the ROM hands to
    rdpq_fill_rectangle, so the fixture covers every pixel that rectangle touches -- from
    floor(x) to ceil(x + size) -- with the far edge clamped to the screen exactly as
    draw_stars clamps x1 and y1.  Its colour is the tint starfield_bv_to_rgb puts on the
    grey grey_level(size) gives it, at the B-V of :data:`HUE_SWEEP_BVS` the star's index
    lands on: the pipeline harness reports positions and sizes only, so the field's colours
    are the render layer's own measured colour sweep cycled over the harness's own stars
    rather than a per-star colour this gate could not obtain.
    """
    width, height = checker.PICTURE_WIDTH, checker.PICTURE_HEIGHT
    rgb = _canvas(width, height, 0)
    for index, (x, y, size) in enumerate(stars):
        x0 = math.floor(x)
        y0 = math.floor(y)
        x1 = min(math.ceil(x + size), width)
        y1 = min(math.ceil(y + size), height)
        bv = HUE_SWEEP_BVS[index % len(HUE_SWEEP_BVS)]
        colour = _tinted(bv, _grey_level(size, grey_min, grey_max))
        _fill_rect(rgb, width, height, x0, y0, x1, y1, colour)
    # Overlapping stars overwrite rather than add, as a fill does.
    return rgb


@pytest.fixture
def fixture_dir(request: pytest.FixtureRequest) -> Path:
    """The build/ subdirectory one test writes its PNG fixtures into."""
    directory = FIXTURE_ROOT / request.node.name
    directory.mkdir(parents=True, exist_ok=True)
    return directory


@pytest.fixture(scope="session")
def drawn_pipeline(tmp_path_factory: pytest.TempPathFactory) -> dict[str, object]:
    """The host pipeline harness built and run once for this session, through the helpers
    tests/test_catalog_render_pipeline.py already uses to build and parse it.

    Its ``pipeline star <x>,<y>,<size>`` lines and its ``drawn`` count are both inputs
    here: the lines are the star positions the known-good fixture is rasterized from,
    the count is what MIN_LIT_PIXELS is calibrated against.  Reusing that module's
    staging, compile and parse helpers keeps one harness build and one per-star format
    in the repository rather than a second copy that can drift from the first.
    """
    stage = tmp_path_factory.mktemp("checker_pipeline_stage")
    pipeline._stage_catalog(stage)
    executable = pipeline._build(pipeline.BUILD_DIR)
    run = pipeline._run(executable, stage / "stars.bin")
    assert run.returncode == 0, f"the pipeline harness failed:\n{run.stdout}\n{run.stderr}"
    assert not run.stderr.strip(), f"the pipeline harness writes stderr:\n{run.stderr}"
    values = pipeline._values(run.stdout)
    stars = pipeline._stars(run.stdout)
    drawn = int(values["drawn"])
    assert drawn > 0, run.stdout
    assert len(stars) == drawn, f"{len(stars)} star lines for {drawn} drawn"
    return {"values": values, "stars": stars, "drawn": drawn}


def _drawn_stars(drawn_pipeline: dict[str, object]) -> list[tuple[float, float, float]]:
    """The per-star (x, y, size) triples the harness reported, typed for the caller."""
    stars = drawn_pipeline["stars"]
    assert isinstance(stars, list)
    return stars


def _drawn_count(drawn_pipeline: dict[str, object]) -> int:
    """The harness's own `pipeline drawn` count."""
    return int(drawn_pipeline["drawn"])


@pytest.fixture(scope="session")
def rom_greys() -> tuple[int, int]:
    """STARS_GREY_MIN and STARS_GREY_MAX as rom/main.c defines them, read from the source."""
    source = (ROOT / "rom" / "main.c").read_text()
    grey_min = int(_grep_define(source, "STARS_GREY_MIN"))
    grey_max = int(_grep_define(source, "STARS_GREY_MAX"))
    return grey_min, grey_max


@pytest.fixture(scope="session")
def known_good_rgb(drawn_pipeline: dict[str, object], rom_greys: tuple[int, int]) -> bytearray:
    """The frame the ROM would fill for the harness's own drawn stars, pixel for pixel.

    Every position and size comes from a ``pipeline star`` line of the fixed-instant,
    opening-view run; nothing here is invented.
    """
    return _drawn_field(_drawn_stars(drawn_pipeline), *rom_greys)


@pytest.fixture(scope="session")
def known_good_png(known_good_rgb: bytearray) -> Path:
    directory = FIXTURE_ROOT / "known_good"
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "known_good.png"
    path.write_bytes(_png(checker.PICTURE_WIDTH, checker.PICTURE_HEIGHT, bytes(known_good_rgb)))
    return path


@pytest.fixture
def sparse_rgb() -> tuple[bytearray, int, int]:
    """A black 320x240 field with just enough lit 2x2 dots to clear MIN_LIT_PIXELS."""
    rgb = _canvas()
    _dots(rgb, 320, 240, checker.MIN_LIT_PIXELS)
    return rgb, 320, 240


@pytest.fixture
def sparse_png(sparse_rgb: tuple[bytearray, int, int], fixture_dir: Path) -> Path:
    rgb, width, height = sparse_rgb
    path = fixture_dir / "sparse.png"
    path.write_bytes(_png(width, height, bytes(rgb)))
    return path


def test_thresholds_are_named_module_constants() -> None:
    """Every gate value is a module constant with the type its rule needs."""
    assert checker.PICTURE_WIDTH == 320
    assert checker.PICTURE_HEIGHT == 240
    assert isinstance(checker.MIN_LIT_PIXELS, int) and checker.MIN_LIT_PIXELS > 0
    assert isinstance(checker.LIT_LUMINANCE_MIN, int)
    assert isinstance(checker.BLACK_LUMINANCE_MAX, int)
    assert isinstance(checker.MAX_NONBLACK_FRACTION, float)
    assert len(checker.TEXT_REGION_EXCLUDE) == 4
    assert isinstance(checker.BLUEWHITE_BLUE_OVER_RED_MARGIN, int)
    assert isinstance(checker.ORANGERED_RED_OVER_BLUE_MARGIN, int)
    assert isinstance(checker.MIN_BLUEWHITE_PIXELS, int) and checker.MIN_BLUEWHITE_PIXELS > 0
    assert isinstance(checker.MIN_ORANGERED_PIXELS, int) and checker.MIN_ORANGERED_PIXELS > 0


def test_lit_threshold_sits_below_the_roms_dimmest_star_grey() -> None:
    """LIT_LUMINANCE_MIN is below STARS_GREY_MIN in rom/main.c, the reason it exists.

    The comparison is exact integers: 96 is the grey grey_level() fills the dimmest star
    with, and the checker's floor must be under it for capture scaling to be tolerated.
    """
    source = (ROOT / "rom" / "main.c").read_text()
    grey_min = int(_grep_define(source, "STARS_GREY_MIN"))
    assert grey_min > checker.LIT_LUMINANCE_MIN
    assert checker.BLACK_LUMINANCE_MAX < checker.LIT_LUMINANCE_MIN


def test_cli_exposes_no_threshold_tuning() -> None:
    """docs/specs/N64P-4-interview.yaml Q04: thresholds are constants, not flags.

    The only flag beyond ``--image``/``--report`` is ``--scene``, which names a smoke scene
    so the checker can pick a named profile from :data:`SCENE_PROFILES`; it takes no number
    and cannot tune a threshold, so a caller still cannot move any threshold from the command
    line.  Every threshold stays a module constant.
    """
    source = (TOOLS / "check_screenshot.py").read_text()
    flags = [flag for flag in _grep_add_argument(source) if flag.startswith("--")]
    assert sorted(flags) == ["--image", "--report", "--scene"], flags


def _grep_define(source: str, name: str) -> str:
    """The integer value of a ``#define NAME <value>`` line."""
    for line in source.splitlines():
        parts = line.split()
        if len(parts) >= 3 and parts[0] == "#define" and parts[1] == name:
            return parts[2]
    raise AssertionError(f"rom/main.c has no '#define {name} <value>' line")


def _grep_add_argument(source: str) -> Iterable[str]:
    """The option strings tools/check_screenshot.py's parser declares."""
    lines = source.splitlines()
    for index, line in enumerate(lines):
        if line.strip() == "parser.add_argument(":
            yield lines[index + 1].strip().strip(",").strip('"')


def test_all_black_picture_counts_nothing(sparse_rgb: tuple[bytearray, int, int]) -> None:
    """The pre-fix picture: every pixel is the black fill, so nothing is lit or non-black."""
    _, width, height = sparse_rgb
    counts = checker.classify_pixels(bytes(_canvas(width, height, 0)), width, height)
    # Exact integer counts and an exact 0.0 fraction: a black fill is exactly zero lit.
    assert counts.total_pixels == width * height
    assert counts.counted_pixels == width * height - checker.TEXT_REGION_EXCLUDE[2] * (
        checker.TEXT_REGION_EXCLUDE[3] - checker.TEXT_REGION_EXCLUDE[1]
    )
    assert counts.lit_pixels == 0
    assert counts.lit_pixels_in_text_region == 0
    assert counts.nonblack_pixels == 0
    assert counts.nonblack_fraction == 0.0
    assert counts.max_luminance == 0
    assert counts.bluewhite_pixels == 0
    assert counts.orangered_pixels == 0


def test_sparse_field_clears_min_lit_pixels(sparse_rgb: tuple[bytearray, int, int]) -> None:
    """A field with just enough drawn dots is counted as exactly that many lit pixels."""
    rgb, width, height = sparse_rgb
    counts = checker.classify_pixels(bytes(rgb), width, height)
    # Exact: the fixture lights 2x2 dots up to MIN_LIT_PIXELS, all outside the text box.
    assert counts.lit_pixels == checker.MIN_LIT_PIXELS
    assert counts.lit_pixels_in_text_region == 0
    assert counts.nonblack_pixels == checker.MIN_LIT_PIXELS
    assert counts.nonblack_fraction < checker.MAX_NONBLACK_FRACTION
    # Exact integers: the fixture dots cycle through the two hue ends, so half the lit
    # pixels clear each margin.
    assert counts.bluewhite_pixels + counts.orangered_pixels == counts.lit_pixels


def test_mostly_white_picture_is_all_nonblack() -> None:
    """A white frame has a non-black fraction of 1.0, far over the cap."""
    counts = checker.classify_pixels(bytes(_canvas(320, 240, 255)), 320, 240)
    assert counts.lit_pixels == counts.counted_pixels
    # Exact: every pixel of a 255-grey frame is above both floors.
    assert counts.nonblack_pixels == counts.counted_pixels
    assert counts.nonblack_fraction == 1.0
    # Exact: grey pixels have R == B, so a grey-scale frame carries neither hue.  This is
    # what makes the hue rules fail the picture drawn before US-4's tint existed.
    assert counts.bluewhite_pixels == 0
    assert counts.orangered_pixels == 0


def test_text_only_in_the_excluded_box_counts_as_nothing() -> None:
    """Lit pixels inside TEXT_REGION_EXCLUDE are reported but never counted."""
    rgb = _canvas(320, 240, 0)
    box_x0, box_y0, box_x1, box_y1 = checker.TEXT_REGION_EXCLUDE
    for y in range(box_y0, box_y1):
        for x in range(box_x0, box_x1):
            _put(rgb, 320, x, y, 255)
    counts = checker.classify_pixels(bytes(rgb), 320, 240)
    assert counts.lit_pixels == 0
    # Exact: the whole box is lit and nothing outside it is.
    assert counts.lit_pixels_in_text_region == (box_x1 - box_x0) * (box_y1 - box_y0)
    assert counts.excluded_pixels == (box_x1 - box_x0) * (box_y1 - box_y0)
    assert counts.nonblack_fraction == 0.0


def test_grey_ramp_floors_split_a_dim_star_from_black_sky() -> None:
    """The two luma floors put STARS_GREY_MIN on the lit side and black on the sky side."""
    rgb = _canvas(320, 240, 0)
    _put(rgb, 320, 200, 100, 96)
    _put(rgb, 320, 201, 100, 32)
    _put(rgb, 320, 202, 100, 33)
    counts = checker.classify_pixels(bytes(rgb), 320, 240)
    # Exact integers: grey 96 (the ROM's dimmest star) and grey 33 (just over the black
    # ceiling) are lit and non-black, grey 32 is sky.
    assert counts.lit_pixels == 1
    assert counts.nonblack_pixels == 2


def test_dim_and_bright_hue_ends_are_counted_and_the_margin_edge_is_not() -> None:
    """Dim and bright blue-white and orange-red are each counted; a colour exactly at the
    margin, a near-neutral colour and a blue tint below the lit floor are each not."""
    grey_min, grey_max = _rom_grey_bounds()
    bright = grey_max - HUE_BRIGHT_GREY_BELOW_MAX
    bluewhite_dim = _tinted(HUE_BLUEWHITE_BV, grey_min)
    bluewhite_bright = _tinted(HUE_BLUEWHITE_BV, bright)
    orangered_dim = _tinted(HUE_ORANGERED_BV, grey_min)
    orangered_bright = _tinted(HUE_ORANGERED_BV, bright)
    neutral = _tinted(HUE_NEUTRAL_BV, grey_min)
    margin = checker.BLUEWHITE_BLUE_OVER_RED_MARGIN
    assert margin == checker.ORANGERED_RED_OVER_BLUE_MARGIN
    # The four fixture colours really are past the margin the checker uses, at both ends of
    # the ROM's own grey ramp.
    for colour in (bluewhite_dim, bluewhite_bright):
        assert colour[2] - colour[0] > margin, colour
    for colour in (orangered_dim, orangered_bright):
        assert colour[0] - colour[2] > margin, colour
    assert abs(neutral[2] - neutral[0]) <= margin, neutral

    rgb = _canvas(320, 240, 0)
    for index, colour in enumerate(
        (bluewhite_dim, bluewhite_bright, orangered_dim, orangered_bright, neutral)
    ):
        for dy in (0, 1):
            for dx in (0, 1):
                _put_colour(rgb, 320, 200 + 10 * index + dx, 100 + dy, colour)
    # A pixel exactly at the margin is not "distinctly" anything, in either direction.
    _put_colour(rgb, 320, 250, 100, (100, 100, 100 + margin))
    _put_colour(rgb, 320, 251, 100, (100 + margin, 100, 100))
    # A blue tint on a grey below the lit floor is sky-side non-black, and no hue count.
    unlit_grey = (checker.BLACK_LUMINANCE_MAX + checker.LIT_LUMINANCE_MIN) // 2
    unlit_blue = _tinted(HUE_BLUEWHITE_BV, unlit_grey)
    assert unlit_blue[2] - unlit_blue[0] > margin, unlit_blue
    for dy in (0, 1):
        for dx in (0, 1):
            _put_colour(rgb, 320, 280 + dx, 100 + dy, unlit_blue)

    counts = checker.classify_pixels(bytes(rgb), 320, 240)
    # Exact integers: five 2x2 blocks plus two single pixels are 22 lit, the 2x2 unlit block
    # is 4 more non-black; eight pixels clear the blue-white margin and eight the red one.
    assert counts.lit_pixels == 22
    assert counts.nonblack_pixels == 26
    assert counts.bluewhite_pixels == 8
    assert counts.orangered_pixels == 8


def test_hue_is_a_property_of_lit_pixels_only() -> None:
    """Lit pixels inside the text box are not hue-counted, as they are not lit-counted."""
    rgb = _canvas(320, 240, 0)
    box_x0, box_y0, box_x1, box_y1 = checker.TEXT_REGION_EXCLUDE
    palette = _hue_palette()
    painted = 0
    for row in range(box_y0, box_y1):
        for column in range(box_x0, box_x1):
            _put_colour(rgb, 320, column, row, palette[(row + column) % len(palette)])
            painted += 1
    counts = checker.classify_pixels(bytes(rgb), 320, 240)
    # Exact: the whole excluded box is tinted lit pixels, and nothing outside it is lit.
    assert counts.lit_pixels_in_text_region == painted
    assert counts.excluded_pixels == painted
    assert counts.lit_pixels == 0
    assert counts.bluewhite_pixels == 0
    assert counts.orangered_pixels == 0


def test_a_line_coloured_pixel_is_neither_hue() -> None:
    """rom/main.c's constellation-line colour is bluish, and the margin keeps it out."""
    source = (ROOT / "rom" / "main.c").read_text()
    line = (
        int(_grep_define(source, "STARS_LINE_R")),
        int(_grep_define(source, "STARS_LINE_G")),
        int(_grep_define(source, "STARS_LINE_B")),
    )
    # The lines are bluer than red by less than the checker's margin, which is why the margin
    # was set where it was: the constellation lines must not carry the blue-white count.
    assert line[2] - line[0] > 0
    assert line[2] - line[0] < checker.BLUEWHITE_BLUE_OVER_RED_MARGIN, line
    rgb = _canvas(320, 240, 0)
    for dy in (0, 1):
        for dx in (0, 1):
            _put_colour(rgb, 320, 200 + dx, 100 + dy, line)
    counts = checker.classify_pixels(bytes(rgb), 320, 240)
    # Exact: the line colour is lit (it is above LIT_LUMINANCE_MIN by the US-1 calibration)
    # and lands on neither hue.
    assert counts.lit_pixels == 4
    assert counts.bluewhite_pixels == 0
    assert counts.orangered_pixels == 0


def test_hue_minima_are_half_the_counts_make_smoke_measured() -> None:
    """The two minima sit at half the hue counts the ROM run measured, within tolerance."""
    for name, minimum, measured in (
        ("MIN_BLUEWHITE_PIXELS", checker.MIN_BLUEWHITE_PIXELS, SMOKE_BLUEWHITE_PIXELS),
        ("MIN_ORANGERED_PIXELS", checker.MIN_ORANGERED_PIXELS, SMOKE_ORANGERED_PIXELS),
    ):
        assert isinstance(minimum, int) and minimum > 0, name
        assert minimum < checker.MIN_LIT_PIXELS, name
        low = (HUE_CALIBRATED_FRACTION - HUE_CALIBRATED_FRACTION_TOLERANCE) * measured
        high = (HUE_CALIBRATED_FRACTION + HUE_CALIBRATED_FRACTION_TOLERANCE) * measured
        assert low <= minimum <= high, f"{name} = {minimum} is outside [{low:.1f}, {high:.1f}]"


def _sub_floor_tint(bv: float) -> tuple[int, int, int]:
    """A tint on a grey halfway between BLACK_LUMINANCE_MAX and LIT_LUMINANCE_MIN: sky-side
    non-black, and under the lit floor, so it can carry neither hue."""
    grey = (checker.BLACK_LUMINANCE_MAX + checker.LIT_LUMINANCE_MIN) // 2
    return _tinted(bv, grey)


def _free_block(rgb: bytearray, width: int, height: int) -> tuple[int, int]:
    """The top-left corner of the first all-black 2x2 area below TEXT_REGION_EXCLUDE.

    A fixture that adds its own pixels after :func:`_dots` takes its position from the
    canvas rather than from a row number the dots happen to leave free, so a change of the
    dots' start, step or count cannot make the added pixels land on a lit one.
    """
    _box_x0, _box_y0, _box_x1, box_y1 = checker.TEXT_REGION_EXCLUDE
    for row in range(box_y1, height - 1):
        for column in range(1, width - 1):
            black = all(
                rgb[((row + dy) * width + column + dx) * 3 + channel] == 0
                for dy in (0, 1)
                for dx in (0, 1)
                for channel in (0, 1, 2)
            )
            if black:
                return column, row
    raise AssertionError(f"the {width}x{height} fixture has no free 2x2 block")


def test_a_grey_field_passes_the_older_rules_and_fails_both_hue_rules(fixture_dir: Path) -> None:
    """A field lit only by the ROM's own greys is a lit star field on a black sky that drew
    no colour: the size, lit and sky rules hold and each hue rule fails with 0 measured."""
    grey_min, grey_max = _rom_grey_bounds()
    greys = ((grey_min,) * 3, (grey_max - HUE_BRIGHT_GREY_BELOW_MAX,) * 3)
    rgb = _canvas(320, 240, 0)
    _dots(rgb, 320, 240, checker.MIN_LIT_PIXELS, colours=greys)
    path = _write_fixture(fixture_dir, "grey_field", rgb)
    result = checker.check_image(path)
    rules = _rules(result)
    # Exact integers: the fixture lights exactly MIN_LIT_PIXELS grey pixels outside the box,
    # and a grey triple has R == B, so a recount here says what the checker must say.
    assert result.counts.lit_pixels == checker.MIN_LIT_PIXELS
    assert _hue_outside_box(rgb, 320, 240) == (0, 0)
    assert result.counts.bluewhite_pixels == 0
    assert result.counts.orangered_pixels == 0
    assert rules["size"].passed is True
    assert rules["lit_pixels"].passed is True
    assert rules["mostly_black_sky"].passed is True
    assert rules["bluewhite_pixels"].passed is False
    assert rules["bluewhite_pixels"].measured == "0"
    assert rules["orangered_pixels"].passed is False
    assert rules["orangered_pixels"].measured == "0"
    assert result.passed is False
    assert checker.main(["--image", str(path)]) == 1


def test_dim_hue_only_field_is_lit_counted_and_clears_both_minima(fixture_dir: Path) -> None:
    """Every pixel of a field drawn at the ROM's dimmest star grey, and one block under the
    lit floor, so the dim end of the tint is lit and hue-counted while a sub-floor tint is
    neither.

    The fixture's only colours are the two hue ends at STARS_GREY_MIN, so nothing here is
    bright: this is the dim end of the ramp the smoke gate has to see.
    """
    grey_min, _grey_max = _rom_grey_bounds()
    dim_bluewhite = _tinted(HUE_BLUEWHITE_BV, grey_min)
    dim_orangered = _tinted(HUE_ORANGERED_BV, grey_min)
    margin = checker.BLUEWHITE_BLUE_OVER_RED_MARGIN
    assert _luma(bytes(dim_bluewhite), 0) >= checker.LIT_LUMINANCE_MIN, dim_bluewhite
    assert _luma(bytes(dim_orangered), 0) >= checker.LIT_LUMINANCE_MIN, dim_orangered
    assert dim_bluewhite[2] - dim_bluewhite[0] > margin, dim_bluewhite
    assert dim_orangered[0] - dim_orangered[2] > margin, dim_orangered

    rgb = _canvas(320, 240, 0)
    _dots(rgb, 320, 240, checker.MIN_LIT_PIXELS, colours=(dim_bluewhite, dim_orangered))
    # A 2x2 blue-white block on a grey under the lit floor: counted as sky-side non-black
    # only, never lit and never blue-white.
    sub_floor = _sub_floor_tint(HUE_BLUEWHITE_BV)
    assert _luma(bytes(sub_floor), 0) < checker.LIT_LUMINANCE_MIN, sub_floor
    assert _luma(bytes(sub_floor), 0) > checker.BLACK_LUMINANCE_MAX, sub_floor
    assert sub_floor[2] - sub_floor[0] > margin, sub_floor
    block_x, block_y = _free_block(rgb, 320, 240)
    assert block_y >= checker.TEXT_REGION_EXCLUDE[3], (block_x, block_y)
    for dy in (0, 1):
        for dx in (0, 1):
            _put_colour(rgb, 320, block_x + dx, block_y + dy, sub_floor)

    path = _write_fixture(fixture_dir, "dim_hues", rgb)
    result = checker.check_image(path)
    half = checker.MIN_LIT_PIXELS // 2
    # Exact integers: the 600 dim tinted pixels are all lit and split 2:2 between the hue
    # ends; the sub-floor block adds 4 non-black pixels and no lit or hue count.
    assert result.counts.lit_pixels == checker.MIN_LIT_PIXELS
    assert result.counts.nonblack_pixels == checker.MIN_LIT_PIXELS + 4
    assert result.counts.bluewhite_pixels == half
    assert result.counts.orangered_pixels == half
    assert (result.counts.bluewhite_pixels, result.counts.orangered_pixels) == _hue_outside_box(
        rgb, 320, 240
    )
    assert result.counts.bluewhite_pixels >= checker.MIN_BLUEWHITE_PIXELS, result.counts
    assert result.counts.orangered_pixels >= checker.MIN_ORANGERED_PIXELS, result.counts
    assert result.passed is True
    assert checker.main(["--image", str(path)]) == 0


def test_the_horizon_scene_profile_clears_what_the_global_minima_reject(
    fixture_dir: Path,
) -> None:
    """A field drawn between the two profiles: the global hue minima reject it, the scene-3
    horizon profile -- about half the counts the near-horizon view measured -- accepts it.

    This is smoke scene 3's picture in miniature: its altitude-2 view puts about half the
    frame below the horizon, so it draws roughly half the full-sky star field and clears the
    horizon profile while failing the full-sky minima.  A scene with no profile (and no
    --scene at all) keeps the global minima, so the flag only ever widens the horizon scene.
    """
    grey_min, _grey_max = _rom_grey_bounds()
    bluewhite = _tinted(HUE_BLUEWHITE_BV, grey_min)
    orangered = _tinted(HUE_ORANGERED_BV, grey_min)
    neutral = (grey_min, grey_min, grey_min)
    assert _luma(bytes(neutral), 0) >= checker.LIT_LUMINANCE_MIN, neutral
    margin = checker.BLUEWHITE_BLUE_OVER_RED_MARGIN
    assert abs(neutral[2] - neutral[0]) <= margin, neutral

    rgb = _canvas(320, 240, 0)
    cursor = [1, checker.TEXT_REGION_EXCLUDE[3] + 1]

    def place(count: int, colour: tuple[int, int, int]) -> None:
        left = count
        while left > 0:
            x, y = cursor
            if x + 2 >= 320 - 1:
                x = 1
                y += 2
            for dy in (0, 1):
                for dx in (0, 1):
                    _put_colour(rgb, 320, x + dx, y + dy, colour)
            cursor[0] = x + 2
            left -= 4

    place(60, bluewhite)
    place(92, orangered)
    place(452, neutral)

    path = _write_fixture(fixture_dir, "horizon_profile", rgb)
    result = checker.check_image(path)
    assert result.counts.lit_pixels == 604, result.counts
    assert result.counts.bluewhite_pixels == 60, result.counts
    assert result.counts.orangered_pixels == 92, result.counts
    assert result.passed is False, "the global hue minima should reject a between-profiles field"

    horizon = checker.check_image(path, scene=3)
    assert horizon.passed is True, "the scene-3 horizon profile should accept it"
    assert checker.check_image(path, scene=0).passed is False, "scene 0 keeps the global minima"
    assert checker.main(["--image", str(path)]) == 1
    assert checker.main(["--image", str(path), "--scene", "3"]) == 0


def test_a_one_hue_field_fails_the_other_hue_rule(fixture_dir: Path) -> None:
    """Each hue rule can fail on its own while the lit and sky rules still pass."""
    _grey_min, grey_max = _rom_grey_bounds()
    bright = grey_max - HUE_BRIGHT_GREY_BELOW_MAX
    palette = _hue_palette()
    rgb = _canvas(320, 240, 0)
    _dots(
        rgb,
        320,
        240,
        checker.MIN_LIT_PIXELS,
        colours=(palette[0], _tinted(HUE_BLUEWHITE_BV, bright)),
    )
    path = _write_fixture(fixture_dir, "blue-only.png", rgb)
    rules = _rules(checker.check_image(path))
    assert rules["lit_pixels"].passed is True
    assert rules["bluewhite_pixels"].passed is True, checker.summarise(checker.check_image(path))
    assert rules["orangered_pixels"].passed is False
    assert rules["orangered_pixels"].measured == "0"
    assert checker.main(["--image", str(path)]) == 1

    rgb = _canvas(320, 240, 0)
    _dots(
        rgb,
        320,
        240,
        checker.MIN_LIT_PIXELS,
        colours=(palette[2], _tinted(HUE_ORANGERED_BV, bright)),
    )
    path = _write_fixture(fixture_dir, "red-only.png", rgb)
    rules = _rules(checker.check_image(path))
    assert rules["lit_pixels"].passed is True
    assert rules["orangered_pixels"].passed is True
    assert rules["bluewhite_pixels"].passed is False
    assert rules["bluewhite_pixels"].measured == "0"
    assert checker.main(["--image", str(path)]) == 1


def test_hue_counts_are_reported_with_their_minima(sparse_png: Path) -> None:
    """--report names both hue rules, and the summary line prints both counts."""
    result = checker.check_image(sparse_png)
    assert checker.main(["--image", str(sparse_png), "--report"]) == 0
    summary = checker.summarise(result)
    assert f"{result.counts.bluewhite_pixels} blue-white" in summary
    assert f"{result.counts.orangered_pixels} orange-red" in summary
    rules = _rules(result)
    assert rules["bluewhite_pixels"].threshold == f">= {checker.MIN_BLUEWHITE_PIXELS}"
    assert rules["orangered_pixels"].threshold == f">= {checker.MIN_ORANGERED_PIXELS}"


def test_classify_refuses_a_buffer_that_is_not_the_picture() -> None:
    """A byte count that does not match the dimensions is an error, not a partial count."""
    with pytest.raises(checker.ScreenshotError, match="is not the"):
        checker.classify_pixels(bytes(_canvas(8, 4, 255)), 8, 5)
    with pytest.raises(checker.ScreenshotError, match="no picture"):
        checker.classify_pixels(b"", 0, 0)


def _rules(result: checker.ImageCheck) -> dict[str, checker.RuleCheck]:
    return {rule.name: rule for rule in result.rules}


def test_check_image_passes_a_sparse_field(sparse_png: Path) -> None:
    """The known-good shape: the right size, enough lit pixels, a black sky."""
    result = checker.check_image(sparse_png)
    assert result.passed is True
    assert result.width == checker.PICTURE_WIDTH
    assert result.height == checker.PICTURE_HEIGHT
    assert all(rule.passed for rule in result.rules)
    assert result.counts.lit_pixels >= checker.MIN_LIT_PIXELS


def test_check_image_fails_the_all_black_picture(fixture_dir: Path) -> None:
    """The pre-fix picture fails the lit rule while the black-sky rule holds."""
    path = fixture_dir / "black.png"
    path.write_bytes(_png(320, 240, bytes(_canvas(320, 240, 0))))
    result = checker.check_image(path)
    rules = _rules(result)
    assert result.passed is False
    assert rules["lit_pixels"].passed is False
    assert rules["lit_pixels"].measured == "0"
    assert rules["lit_pixels"].threshold == f">= {checker.MIN_LIT_PIXELS}"
    assert rules["mostly_black_sky"].passed is True
    assert rules["size"].passed is True


def test_check_image_fails_a_mostly_white_picture(fixture_dir: Path) -> None:
    """A white frame fails the black-sky rule even though it is full of lit pixels."""
    path = fixture_dir / "white.png"
    path.write_bytes(_png(320, 240, bytes(_canvas(320, 240, 255))))
    result = checker.check_image(path)
    rules = _rules(result)
    assert result.passed is False
    assert rules["mostly_black_sky"].passed is False
    assert rules["mostly_black_sky"].measured == "1.0000"
    assert rules["lit_pixels"].passed is True


def test_check_image_fails_text_only_in_the_box(fixture_dir: Path) -> None:
    """Text alone -- the whole frame-time box lit and no star anywhere -- fails."""
    rgb = _canvas(320, 240, 0)
    box_x0, box_y0, box_x1, box_y1 = checker.TEXT_REGION_EXCLUDE
    for y in range(box_y0, box_y1):
        for x in range(box_x0, box_x1):
            _put(rgb, 320, x, y, 255)
    path = fixture_dir / "text.png"
    path.write_bytes(_png(320, 240, bytes(rgb)))
    result = checker.check_image(path)
    rules = _rules(result)
    assert result.passed is False
    assert rules["lit_pixels"].passed is False
    assert result.counts.lit_pixels_in_text_region > 0


def test_check_image_fails_a_wrongly_sized_capture(fixture_dir: Path) -> None:
    """A crop that is not 320x240 fails the size rule whatever it holds."""
    path = fixture_dir / "small.png"
    path.write_bytes(_png(160, 120, bytes(_canvas(160, 120, 200))))
    result = checker.check_image(path)
    rules = _rules(result)
    assert result.passed is False
    assert rules["size"].passed is False
    assert rules["size"].measured == "160x120"
    assert rules["size"].threshold == "320x240"


def test_load_rgb_round_trips_a_written_png(
    sparse_rgb: tuple[bytearray, int, int], fixture_dir: Path
) -> None:
    """The stdlib decoder reads back exactly the pixels the test writer wrote."""
    rgb, width, height = sparse_rgb
    path = fixture_dir / "round_trip.png"
    path.write_bytes(_png(width, height, bytes(rgb)))
    decoded_width, decoded_height, decoded = checker.load_rgb(path)
    assert (decoded_width, decoded_height) == (width, height)
    # Exact bytes: an unfiltered 8-bit truecolour round trip must not shift a grey.
    assert decoded == bytes(rgb)


def test_load_rgb_expands_greyscale_and_drops_alpha(fixture_dir: Path) -> None:
    """Colour types 0 and 6 become the RGB triples the classifier indexes."""
    grey = _chunk(b"IHDR", _IHDR.pack(3, 1, 8, 0, 0, 0, 0))
    raw = zlib.compress(b"\x00\x00\x10\x20")
    path = fixture_dir / "grey.png"
    path.write_bytes(
        b"\x89PNG\r\n\x1a\n" + grey + _chunk(b"IDAT", raw) + _chunk(b"IEND", b"")
    )
    assert checker.load_rgb(path)[2] == bytes((0, 0, 0, 16, 16, 16, 32, 32, 32))

    rgba = _chunk(b"IHDR", _IHDR.pack(1, 2, 8, 6, 0, 0, 0))
    raw = zlib.compress(b"\x00\x40\x50\x60\xff\x00\x01\x02\x03\xff")
    path = fixture_dir / "rgba.png"
    path.write_bytes(
        b"\x89PNG\r\n\x1a\n" + rgba + _chunk(b"IDAT", raw) + _chunk(b"IEND", b"")
    )
    assert checker.load_rgb(path)[2] == bytes((0x40, 0x50, 0x60, 0x01, 0x02, 0x03))


def test_decode_png_refuses_encodings_this_reader_does_not_have() -> None:
    """An interlaced, palette or 16-bit PNG is named, not decoded into wrong pixels."""
    interlaced = _png(2, 2, bytes(_canvas(2, 2, 0)), interlace=1)
    with pytest.raises(checker.UnsupportedPngError, match="interlace method 1"):
        checker.decode_png(interlaced)

    indexed = (
        _PNG
        + _chunk(b"IHDR", _IHDR.pack(2, 2, 8, 3, 0, 0, 0))
        + _chunk(b"PLTE", bytes((0, 0, 0, 255, 255, 255)))
        + _chunk(b"IDAT", zlib.compress(b"\x00\x00\x03"))
        + _chunk(b"IEND", b"")
    )
    with pytest.raises(checker.UnsupportedPngError, match="colour type 3"):
        checker.decode_png(indexed)

    deep = (
        _PNG
        + _chunk(b"IHDR", _IHDR.pack(2, 2, 16, 2, 0, 0, 0))
        + _chunk(b"IDAT", zlib.compress(b"\x00" + bytes(12)))
        + _chunk(b"IEND", b"")
    )
    with pytest.raises(checker.UnsupportedPngError, match="16-bit"):
        checker.decode_png(deep)


def test_load_rgb_refuses_a_broken_png_with_no_second_route(fixture_dir: Path) -> None:
    """A damaged file is unusable whatever ImageMagick could make of it."""
    intact = _png(2, 2, bytes(_canvas(2, 2, 0)))

    cut = fixture_dir / "cut.png"
    cut.write_bytes(intact[:-12])
    with pytest.raises(checker.ScreenshotError, match="cut short"):
        checker.load_rgb(cut)

    broken = bytearray(intact)
    broken[broken.index(b"IDAT") + 4] ^= 0xFF
    bad_crc = fixture_dir / "bad-crc.png"
    bad_crc.write_bytes(bytes(broken))
    with pytest.raises(checker.ScreenshotError, match="CRC"):
        checker.load_rgb(bad_crc)

    not_png = fixture_dir / "raw.txt"
    not_png.write_bytes(b"not a png at all")
    with pytest.raises(checker.ScreenshotError, match="not a PNG"):
        checker.load_rgb(not_png)

    with pytest.raises(checker.ScreenshotError, match="could not be read"):
        checker.load_rgb(fixture_dir / "absent.png")


@pytest.mark.skipif(
    shutil.which(checker.CONVERT_TOOL) is None,
    reason=f"{checker.CONVERT_TOOL} is not installed, so the second decode route cannot run",
)
def test_load_rgb_falls_back_to_convert_for_an_optimized_capture(fixture_dir: Path) -> None:
    """An indexed capture ImageMagick squeezed out of a near-uniform frame is still measured.

    This is the smoke-gate semantics: such a frame is a threshold failure (exit 1), not an
    environment failure (exit 2), because the PRD's second decode route can read it.
    """
    source = fixture_dir / "black-indexed.png"
    subprocess.run(
        [checker.CONVERT_TOOL, "-size", "320x240", "xc:black", str(source)], check=True
    )
    header = source.read_bytes()
    assert (header[24], header[25]) != (8, 2), "convert wrote plain 8-bit truecolour here"

    width, height, rgb = checker.load_rgb(source)
    assert (width, height) == (320, 240)
    # Exact bytes: every pixel of an all-black indexed capture decodes to three zero bytes.
    assert rgb == bytes(320 * 240 * 3)
    assert checker.main(["--image", str(source)]) == 1


def test_main_exits_zero_on_a_passing_picture(
    sparse_png: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert checker.main(["--image", str(sparse_png)]) == 0
    assert checker.main(["--image", str(sparse_png), "--report"]) == 0
    printed = capsys.readouterr().out
    assert "PASS" in printed
    # --report prints every rule line; the plain run prints none of them.
    assert printed.count("lit_pixels") == 1


def test_main_exits_one_on_a_threshold_failure(fixture_dir: Path) -> None:
    """The black ROM picture is a readable PNG, so it is exit 1 with the counts printed."""
    path = fixture_dir / "black.png"
    path.write_bytes(_png(320, 240, bytes(_canvas(320, 240, 0))))
    assert checker.main(["--image", str(path)]) == 1


def test_main_exits_two_on_unusable_input(tmp_path: Path) -> None:
    """No file, or not a PNG, is exit 2 rather than a threshold failure."""
    assert checker.main(["--image", str(tmp_path / "absent.png")]) == 2
    foreign = tmp_path / "foreign.png"
    foreign.write_bytes(b"\x00\x01\x02\x03\x04\x05\x06\x07")
    assert checker.main(["--image", str(foreign)]) == 2


def _write_fixture(fixture_dir: Path, name: str, rgb: bytearray) -> Path:
    """Write one 320x240 fixture PNG under build/screenshot_fixtures/<test>/."""
    path = fixture_dir / f"{name}.png"
    path.write_bytes(_png(checker.PICTURE_WIDTH, checker.PICTURE_HEIGHT, bytes(rgb)))
    return path


def _too_few_canvas() -> bytearray:
    """A field with exactly half the lit pixels MIN_LIT_PIXELS demands: a real star field,
    drawn as if only part of the catalog had made it to the screen."""
    width, height = checker.PICTURE_WIDTH, checker.PICTURE_HEIGHT
    rgb = _canvas(width, height, 0)
    _dots(rgb, width, height, checker.MIN_LIT_PIXELS // 2)
    return rgb


def _text_only_canvas() -> bytearray:
    """The frame-time text box lit end to end with no star drawn anywhere."""
    rgb = _canvas(checker.PICTURE_WIDTH, checker.PICTURE_HEIGHT, 0)
    box_x0, box_y0, box_x1, box_y1 = checker.TEXT_REGION_EXCLUDE
    for y in range(box_y0, box_y1):
        for x in range(box_x0, box_x1):
            _put(rgb, checker.PICTURE_WIDTH, x, y, 255)
    return rgb


def _luma(rgb: bytearray, index: int) -> int:
    """The Rec. 601 luma of the RGB triple at *index*, on the checker's own weights."""
    red, green, blue = rgb[index], rgb[index + 1], rgb[index + 2]
    weights = checker.LUMA_WEIGHTS
    return round(red * weights[0] + green * weights[1] + blue * weights[2])


def _lit_outside_box(rgb: bytearray, width: int, height: int) -> int:
    """Pixels whose luma reaches the checker's lit floor outside TEXT_REGION_EXCLUDE."""
    box_x0, box_y0, box_x1, box_y1 = checker.TEXT_REGION_EXCLUDE
    lit = 0
    for row in range(height):
        for column in range(width):
            if box_x0 <= column < box_x1 and box_y0 <= row < box_y1:
                continue
            index = (row * width + column) * 3
            if _luma(rgb, index) >= checker.LIT_LUMINANCE_MIN:
                lit += 1
    return lit


def _hue_outside_box(rgb: bytearray, width: int, height: int) -> tuple[int, int]:
    """The checker's two hue counts, recounted here from the RGB triples."""
    box_x0, box_y0, box_x1, box_y1 = checker.TEXT_REGION_EXCLUDE
    bluewhite = 0
    orangered = 0
    for row in range(height):
        for column in range(width):
            if box_x0 <= column < box_x1 and box_y0 <= row < box_y1:
                continue
            index = (row * width + column) * 3
            red, blue = rgb[index], rgb[index + 2]
            if _luma(rgb, index) < checker.LIT_LUMINANCE_MIN:
                continue
            if blue > red + checker.BLUEWHITE_BLUE_OVER_RED_MARGIN:
                bluewhite += 1
            elif red > blue + checker.ORANGERED_RED_OVER_BLUE_MARGIN:
                orangered += 1
    return bluewhite, orangered


def test_known_good_fixture_is_the_harness_drawn_field(
    known_good_rgb: bytearray, drawn_pipeline: dict[str, object], rom_greys: tuple[int, int]
) -> None:
    """The passing fixture is the harness's own star field, not a plausible-looking one.

    Every anchor pixel of every ``pipeline star`` line reaches the grey the ROM fills its
    dimmest star with -- a position the fixture invented could not satisfy that for all 796
    stars -- the field is sparse enough for the black-sky rule, and it lights both hue ends
    the checker counts.
    """
    width, height = checker.PICTURE_WIDTH, checker.PICTURE_HEIGHT
    grey_min, _grey_max = rom_greys
    stars = _drawn_stars(drawn_pipeline)

    anchors_lit = 0
    for x, y, _size in stars:
        column, row = math.floor(x), math.floor(y)
        index = (row * width + column) * 3
        if _luma(known_good_rgb, index) >= grey_min:
            anchors_lit += 1
    assert anchors_lit == len(stars), f"{anchors_lit} of {len(stars)} harness stars are drawn"

    lit = _lit_outside_box(known_good_rgb, width, height)
    # Exact integer: a grey fill is not additive, so the count is the union of the dots.
    assert lit > 0
    assert lit >= 2 * checker.MIN_LIT_PIXELS, f"the drawn field lights only {lit} pixels"
    counts = checker.classify_pixels(bytes(known_good_rgb), width, height)
    assert counts.nonblack_fraction < checker.MAX_NONBLACK_FRACTION, counts
    assert counts.lit_pixels == lit
    assert (counts.bluewhite_pixels, counts.orangered_pixels) == _hue_outside_box(
        known_good_rgb, width, height
    )
    assert counts.bluewhite_pixels >= checker.MIN_BLUEWHITE_PIXELS, counts
    assert counts.orangered_pixels >= checker.MIN_ORANGERED_PIXELS, counts


def test_known_good_fixture_passes_the_checker(known_good_png: Path) -> None:
    """The harness-derived frame is the known-good case: exit 0, every rule held."""
    result = checker.check_image(known_good_png)
    rules = _rules(result)
    assert result.passed is True
    assert all(rule.passed for rule in result.rules), [rules[name].measured for name in rules]
    assert checker.main(["--image", str(known_good_png)]) == 0


def test_too_few_lit_pixels_fixture_fails(fixture_dir: Path) -> None:
    """A frame with half the demanded lit pixels is a threshold failure, not a pass."""
    path = _write_fixture(fixture_dir, "too_few", _too_few_canvas())
    result = checker.check_image(path)
    rules = _rules(result)
    assert result.passed is False
    assert rules["lit_pixels"].passed is False
    assert rules["lit_pixels"].measured == str(checker.MIN_LIT_PIXELS // 2)
    assert rules["mostly_black_sky"].passed is True
    assert checker.main(["--image", str(path)]) == 1


def test_exit_code_per_fixture(fixture_dir: Path, known_good_png: Path) -> None:
    """US-6's five cases, each with the exit code the checker owes it.

    The known-good drawn field passes; the pre-fix all-black frame, the too-few frame,
    the mostly-white frame and the text-only-in-the-box frame each exit 1 for the rule
    named beside them.
    """
    cases = {
        "known_good": (known_good_png, None),
        "black": (_write_fixture(fixture_dir, "black", _canvas(320, 240, 0)), "lit_pixels"),
        "too_few": (_write_fixture(fixture_dir, "too_few", _too_few_canvas()), "lit_pixels"),
        "mostly_white": (_write_fixture(fixture_dir, "white", _canvas(320, 240, 255)),
                         "mostly_black_sky"),
        "text_only": (_write_fixture(fixture_dir, "text", _text_only_canvas()), "lit_pixels"),
    }
    for name, (path, expected_failure) in cases.items():
        result = checker.check_image(path)
        exit_code = 0 if result.passed else 1
        assert exit_code == checker.main(["--image", str(path)]), name
        if expected_failure is None:
            assert result.passed is True, name
            continue
        assert result.passed is False, name
        assert _rules(result)[expected_failure].passed is False, name


def test_min_lit_pixels_is_pinned_to_the_harness_drawn_count(
    drawn_pipeline: dict[str, object]
) -> None:
    """MIN_LIT_PIXELS is the calibrated fraction of the harness's own drawn count.

    docs/specs/N64P-4-prd.yaml records the calibration source as tests/c/pipeline_main.c's
    ``pipeline drawn`` for the fixed instant and the opening view; the constant is
    CALIBRATED_LIT_PIXELS_PER_DRAWN_STAR lit pixels per drawn star, which is what
    600 for 796 drawn stars is, rounded up to the nearest 25 pixels -- hence the
    tolerance.  A threshold edit that changed the constant away from that fraction
    fails here rather than quietly weakening the smoke gate.
    """
    drawn = _drawn_count(drawn_pipeline)
    pinned = CALIBRATED_LIT_PIXELS_PER_DRAWN_STAR * drawn
    assert abs(checker.MIN_LIT_PIXELS - pinned) <= CALIBRATION_TOLERANCE_PX, (
        f"MIN_LIT_PIXELS {checker.MIN_LIT_PIXELS} is not "
        f"{CALIBRATED_LIT_PIXELS_PER_DRAWN_STAR} per {drawn} drawn stars ({pinned}) "
        f"within {CALIBRATION_TOLERANCE_PX} px"
    )


def test_min_lit_pixels_is_half_the_lit_area_the_harness_implies(
    drawn_pipeline: dict[str, object]
) -> None:
    """The same calibration read the other way: half the covered pixels implied.

    Each drawn star covers a size x size rectangle, so the harness's own per-star sizes
    imply the covered-pixel count the PRD's Decision takes 50% of (1,368 for this run,
    which is the 1,200-1,400 range the comment at MIN_LIT_PIXELS states).  MIN_LIT_PIXELS
    must sit at that fraction within CALIBRATED_AREA_FRACTION_TOLERANCE.
    """
    area = sum(size * size for _x, _y, size in _drawn_stars(drawn_pipeline))
    low, high = _calibration_band(area)
    assert low <= checker.MIN_LIT_PIXELS <= high, (
        f"MIN_LIT_PIXELS {checker.MIN_LIT_PIXELS} leaves the "
        f"{CALIBRATED_AREA_FRACTION} +/- {CALIBRATED_AREA_FRACTION_TOLERANCE} band "
        f"[{low:.1f}, {high:.1f}] of the {area:.1f} covered pixels the harness implies"
    )


def _calibration_band(area: float) -> tuple[float, float]:
    low = (CALIBRATED_AREA_FRACTION - CALIBRATED_AREA_FRACTION_TOLERANCE) * area
    high = (CALIBRATED_AREA_FRACTION + CALIBRATED_AREA_FRACTION_TOLERANCE) * area
    return low, high


def test_calibration_band_keeps_the_gate_non_vacuous(
    drawn_pipeline: dict[str, object], known_good_rgb: bytearray
) -> None:
    """The band the two calibration tests impose cannot be slid into a vacuous gate.

    Its low end stays above the too-few fixture's count, so the gate still refuses a
    half-drawn field, and its high end stays below the count the real drawn field
    produces, so the gate stays satisfiable by the ROM's own picture.
    """
    width, height = checker.PICTURE_WIDTH, checker.PICTURE_HEIGHT
    area = sum(size * size for _x, _y, size in _drawn_stars(drawn_pipeline))
    low, high = _calibration_band(area)
    too_few = _lit_outside_box(_too_few_canvas(), width, height)
    drawn_field = _lit_outside_box(known_good_rgb, width, height)

    assert too_few < low, f"the too-few fixture lights {too_few} px, at or over the band low end"
    assert high < drawn_field, (
        f"the band's high end {high:.1f} exceeds the {drawn_field} px the drawn field lights"
    )
    assert low > 0, "the calibration band permits a threshold that no frame can fail"


def test_fixtures_stay_out_of_git(fixture_dir: Path, known_good_png: Path) -> None:
    """Every fixture PNG the gate writes is build output the .gitignore already ignores.

    The PRD's data_model records fixtures as generated, never committed: none of the
    files written here can be committed without a .gitignore change.  The PNGs the
    repository may track are the README's hand-picked docs/screenshot.png and the four
    committed 320x240 smoke-scene references under tests/references/ -- committed test
    vectors, not fixtures, whose regeneration policy docs/DECISIONS.md records; every
    other tracked PNG is a violation of this rule.
    """
    probe = fixture_dir / "probe.png"
    probe.write_bytes(_png(2, 2, bytes(_canvas(2, 2, 0))))
    for path in (probe, known_good_png):
        relative = path.relative_to(ROOT)
        assert str(relative).startswith("build/"), relative
        ignored = subprocess.run(
            ["git", "check-ignore", str(relative)],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        assert ignored.returncode == 0, f"{relative} is not git-ignored: {ignored.stdout}"

    tracked = subprocess.run(
        ["git", "ls-files", "*.png"], cwd=ROOT, capture_output=True, text=True, check=False
    )
    assert tracked.returncode == 0, tracked.stderr
    # The PNGs this repository may track: the README's hand-picked screenshot of the
    # current ROM (docs/screenshot.png, documentation, not a fixture) and the four
    # committed smoke-scene references (test vectors the N64P-17 gate compares against,
    # docs/DECISIONS.md's N64P-17 entry).  Every PNG the gates write is still build
    # output and must stay untracked.
    allowed = {"docs/screenshot.png", *(f"tests/references/scene{n}.png" for n in range(4))}
    assert set(tracked.stdout.split()) == allowed, (
        "the tracked PNGs are not the README screenshot plus the four committed smoke "
        f"references: {tracked.stdout}"
    )

