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
  :func:`test_fixtures_stay_out_of_git` asserts that).  No PNG fixture exists in this
  repository.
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


def _dots(rgb: bytearray, width: int, height: int, count: int, grey: int = 200) -> int:
    """Light non-overlapping 2x2 dots below the text box until *count* pixels are lit."""
    _box_x0, _box_y0, _box_x1, box_y1 = checker.TEXT_REGION_EXCLUDE
    lit = 0
    y = box_y1 + 1
    while lit < count and y + 1 < height - 1:
        for x in range(1, width - 2, 2):
            _put(rgb, width, x, y, grey)
            _put(rgb, width, x + 1, y, grey)
            _put(rgb, width, x, y + 1, grey)
            _put(rgb, width, x + 1, y + 1, grey)
            lit += 4
            if lit >= count:
                break
        y += 3
    return lit


def _fill_rect(
    rgb: bytearray, width: int, height: int, x0: int, y0: int, x1: int, y1: int, grey: int
) -> None:
    """Fill the half-open pixel rectangle [x0, x1) x [y0, y1) with *grey*."""
    for row in range(max(y0, 0), min(y1, height)):
        for column in range(max(x0, 0), min(x1, width)):
            _put(rgb, width, column, row, grey)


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
    rdpq_fill_rectangle, so the fixture covers every pixel that rectangle touches --
    from floor(x) to ceil(x + size) -- with the far edge clamped to the screen exactly
    as draw_stars clamps x1 and y1, in the grey grey_level(size) gives it.  Overlapping
    dots overwrite rather than add, as a fill does.
    """
    width, height = checker.PICTURE_WIDTH, checker.PICTURE_HEIGHT
    rgb = _canvas(width, height, 0)
    for x, y, size in stars:
        x0 = math.floor(x)
        y0 = math.floor(y)
        x1 = min(math.ceil(x + size), width)
        y1 = min(math.ceil(y + size), height)
        _fill_rect(rgb, width, height, x0, y0, x1, y1, _grey_level(size, grey_min, grey_max))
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
    """docs/specs/N64P-4-interview.yaml Q04: thresholds are constants, not flags."""
    source = (TOOLS / "check_screenshot.py").read_text()
    flags = [flag for flag in _grep_add_argument(source) if flag.startswith("--")]
    assert sorted(flags) == ["--image", "--report"], flags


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


def test_sparse_field_clears_min_lit_pixels(sparse_rgb: tuple[bytearray, int, int]) -> None:
    """A field with just enough drawn dots is counted as exactly that many lit pixels."""
    rgb, width, height = sparse_rgb
    counts = checker.classify_pixels(bytes(rgb), width, height)
    # Exact: the fixture lights 2x2 dots up to MIN_LIT_PIXELS, all outside the text box.
    assert counts.lit_pixels == checker.MIN_LIT_PIXELS
    assert counts.lit_pixels_in_text_region == 0
    assert counts.nonblack_pixels == checker.MIN_LIT_PIXELS
    assert counts.nonblack_fraction < checker.MAX_NONBLACK_FRACTION


def test_mostly_white_picture_is_all_nonblack() -> None:
    """A white frame has a non-black fraction of 1.0, far over the cap."""
    counts = checker.classify_pixels(bytes(_canvas(320, 240, 255)), 320, 240)
    assert counts.lit_pixels == counts.counted_pixels
    # Exact: every pixel of a 255-grey frame is above both floors.
    assert counts.nonblack_pixels == counts.counted_pixels
    assert counts.nonblack_fraction == 1.0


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


def _lit_outside_box(rgb: bytearray, width: int, height: int) -> int:
    """Pixels at or above the checker's lit floor outside TEXT_REGION_EXCLUDE."""
    box_x0, box_y0, box_x1, box_y1 = checker.TEXT_REGION_EXCLUDE
    lit = 0
    for row in range(height):
        for column in range(width):
            if box_x0 <= column < box_x1 and box_y0 <= row < box_y1:
                continue
            index = (row * width + column) * 3
            grey = rgb[index]
            if grey >= checker.LIT_LUMINANCE_MIN:
                lit += 1
    return lit


def test_known_good_fixture_is_the_harness_drawn_field(
    known_good_rgb: bytearray, drawn_pipeline: dict[str, object], rom_greys: tuple[int, int]
) -> None:
    """The passing fixture is the harness's own star field, not a plausible-looking one.

    Every anchor pixel of every ``pipeline star`` line is lit at or above the grey the
    ROM fills its dimmest star with -- a position the fixture invented could not satisfy
    that for all 796 stars -- and the field is sparse enough for the black-sky rule.
    """
    width, height = checker.PICTURE_WIDTH, checker.PICTURE_HEIGHT
    grey_min, _grey_max = rom_greys
    stars = _drawn_stars(drawn_pipeline)

    anchors_lit = 0
    for x, y, _size in stars:
        column, row = math.floor(x), math.floor(y)
        index = (row * width + column) * 3
        if known_good_rgb[index] >= grey_min:
            anchors_lit += 1
    assert anchors_lit == len(stars), f"{anchors_lit} of {len(stars)} harness stars are drawn"

    lit = _lit_outside_box(known_good_rgb, width, height)
    # Exact integer: a grey fill is not additive, so the count is the union of the dots.
    assert lit > 0
    assert lit >= 2 * checker.MIN_LIT_PIXELS, f"the drawn field lights only {lit} pixels"
    counts = checker.classify_pixels(bytes(known_good_rgb), width, height)
    assert counts.nonblack_fraction < checker.MAX_NONBLACK_FRACTION, counts
    assert counts.lit_pixels == lit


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

    The PRD's data_model records fixtures as generated, never committed: no PNG is
    tracked in this repository, and none of the files written here can be committed
    without a .gitignore change.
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
    assert not tracked.stdout.strip(), f"a PNG is tracked in git: {tracked.stdout}"

