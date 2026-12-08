"""End-to-end gate wiring for the emulator smoke test (docs/specs/N64P-4-prd.yaml).

The per-bead tests each check one file in isolation: the checker thresholds
(test_screenshot_checker.py), the Makefile smoke recipe (test_make_gate_smoke.py), and the
ROM source (test_rom_source.py).  This file ties them together so a change that keeps each
one green while breaking the gate as a whole fails here:

* the four places the emulated picture size is written down -- the checker's
  ``PICTURE_WIDTH``/``PICTURE_HEIGHT``, the Makefile's ``-resize 320x240!``, the ROM's
  ``STARS_SCREEN_WIDTH``/``HEIGHT`` and starfield.c's ``STARFIELD_SCREEN_WIDTH``/``HEIGHT``
  -- are asserted to be the same number, so shrinking the checker's target or moving the
  ROM's screen cannot quietly drift apart;
* the ``convert`` crop-then-point-rescale chain the smoke recipe wires is replayed here on
  synthetic captures (no emulator, no window, no network), proving that a lit star field
  inside the cropped render surface survives the rescale and the checker PASSes it, while a
  black frame survives the same chain and the checker FAILs it -- exactly the two verdicts
  ``make smoke`` must be able to distinguish;
* the checker's ``0``/``1``/``2`` exit codes are asserted through that real scaled chain,
  which is what the smoke recipe's ``exit $rc`` turns into make's own result, so a black
  ROM is a ticket failure (1), not an environment failure (2);
* the reference comparison the smoke recipe wires -- ``compare`` under the Makefile's own
  metric and fuzz -- is replayed here on synthetic fixture pairs (no emulator): an
  identical pair passes at AE 0, and a pair differing beyond the fuzz fails and writes
  the diff image the gate keeps only on failure;
* the checker's ``TEXT_REGION_EXCLUDE`` box is asserted to cover the coordinates every
  ``rdpq_text_printf`` call in rom/main.c draws at, and to be a strict subset of the
  picture, so the frame-time text is excluded from the count yet a real star field still
  has black sky left to be counted -- the US-5 rule that text alone cannot pass.

Run with `python3 -m pytest -q tests/test_smoke_gate_integration.py` or as part of
`make test`.  The pipeline tests skip cleanly when ImageMagick's ``convert`` or
``compare`` is absent.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
TOOLS = ROOT / "tools"
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

import check_screenshot as checker  # noqa: E402

# Generated captures live under the already-ignored build/ tree, so the run leaves nothing
# in git (docs/specs/N64P-4-prd.yaml data_model: fixtures are build output, never input).
FIXTURE_ROOT = ROOT / "build" / "smoke_gate_fixtures"

CONVERT = shutil.which("convert")
_NEEDS_CONVERT = CONVERT is None

COMPARE = shutil.which("compare")
_NEEDS_COMPARE = COMPARE is None

# Small synthetic reference/scene pair fixtures for the compare replay below.  The patched
# frame covers over a third of the pixels in maximum-contrast white on black, so its AE
# count cannot be absorbed by the recipe's fuzz under any plausible calibration.
COMPARE_W, COMPARE_H = 64, 48

# The chrome-free render-surface geometry a real `make smoke` run measures with xwininfo and
# crops with `convert -crop`.  These are the operator's observed values, standing in for
# whatever xwininfo reports at run time: what the tests below check is not the exact offset
# but that the crop-then-point-rescale chain the smoke recipe wires carries a lit field to a
# PASS and a black frame to a FAIL.
CAPTURE_W, CAPTURE_H = 1280, 960
SURFACE_W, SURFACE_H = 768, 576
SURFACE_X, SURFACE_Y = 236, 177
BLOCK_SPACING, BLOCK_SIZE = 32, 8

# The synthetic field's colours: the two hue ends of the tint src/render/starfield.c
# compiles, put on a grey near the top of rom/main.c's STARS_GREY_MIN..STARS_GREY_MAX ramp,
# through the double restatement tests/test_render_harness_c.py pins to that mapping.  At the
# very top of the ramp a blue tint clamps its blue channel at 255 and stops clearing the
# checker's blue-white margin, which is why the block grey is 240 and not 255.
TESTS = ROOT / "tests"
if str(TESTS) not in sys.path:
    sys.path.insert(0, str(TESTS))

import test_render_harness_c as tintgate  # noqa: E402

HUE_BLUEWHITE_BV = -0.4
HUE_ORANGERED_BV = 2.0
HUE_BLOCK_GREY = 240


def _tinted(bv: float, grey: int) -> tuple[int, int, int]:
    red, green, blue = tintgate._tint_reference(bv, grey)
    return int(red), int(green), int(blue)


def _hex(colour: tuple[int, int, int]) -> str:
    return "#{:02x}{:02x}{:02x}".format(*colour)


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _resize_size_from_makefile() -> tuple[int, int]:
    match = re.search(r"-resize\s+(\d+)x(\d+)!", _read("Makefile"))
    assert match is not None, "the smoke recipe has no -resize WxH! step"
    return int(match.group(1)), int(match.group(2))


def _screen_size(text: str, macro: str) -> tuple[int, int]:
    pattern = rf"#define\s+{macro}_SCREEN_WIDTH\s+(\d+)(?:\.0f)?\s*\n"
    pattern += rf"#define\s+{macro}_SCREEN_HEIGHT\s+(\d+)(?:\.0f)?\s*\n"
    match = re.search(pattern, text)
    assert match is not None, f"no {macro}_SCREEN_WIDTH/HEIGHT defines found"
    return int(match.group(1)), int(match.group(2))


def _text_origins(text: str) -> list[tuple[int, int]]:
    pattern = r"rdpq_text_printf\([^,]+,\s*[A-Z_]+,\s*(\d+),\s*(\d+),"
    return [(int(a), int(b)) for a, b in re.findall(pattern, text)]


def _without_set_time_screen(text: str) -> str:
    """rom/main.c with the set-time screen's own text removed: the screen is
    modal text (docs/specs/N64P-7-prd.yaml EPIC-2 / US-3) -- drawn only while
    the screen is open, never in the frame the smoke capture takes, after the
    labels, and below the reserved readout rectangle that the set-time gate in
    tests/test_rom_source.py holds it to -- so the smoke text box does not
    cover it and the origin scan drops the screen's text alone."""
    start = text.index("static void draw_set_time_screen(void)")
    brace = text.index("{", start)
    depth = 0
    for end in range(brace, len(text)):
        if text[end] == "{":
            depth += 1
        elif text[end] == "}":
            depth -= 1
            if depth == 0:
                return text[:start] + text[end + 1 :]
    raise AssertionError("draw_set_time_screen has no balanced body")


def test_picture_size_is_one_contract_across_all_files() -> None:
    """The checker, the smoke crop, the ROM and starfield must all agree on the size."""
    checker_size = (checker.PICTURE_WIDTH, checker.PICTURE_HEIGHT)
    makefile_size = _resize_size_from_makefile()
    rom_size = _screen_size(_read("rom/main.c"), "STARS")
    starfield_size = _screen_size(_read("src/render/starfield.c"), "STARFIELD")
    assert checker_size == (320, 240)
    assert makefile_size == checker_size
    assert rom_size == checker_size
    assert starfield_size == checker_size


def _draw_star_field() -> list[str]:
    """convert arguments drawing the synthetic field, alternating the two hue-end fills.

    The blocks are painted with the blue-white and orange-red ends of the render layer's own
    tint instead of white, because a grey-scale field lights the picture yet carries neither
    hue, and the checker now requires both hue counts to clear their minima.
    """
    fills = (
        _hex(_tinted(HUE_BLUEWHITE_BV, HUE_BLOCK_GREY)),
        _hex(_tinted(HUE_ORANGERED_BV, HUE_BLOCK_GREY)),
    )
    parts: list[str] = []
    index = 0
    row = BLOCK_SIZE
    while row <= SURFACE_H - 2 * BLOCK_SIZE:
        column = BLOCK_SIZE
        while column <= SURFACE_W - 2 * BLOCK_SIZE:
            x0 = SURFACE_X + column
            y0 = SURFACE_Y + row
            x1 = x0 + BLOCK_SIZE
            y1 = y0 + BLOCK_SIZE
            parts += ["-fill", fills[index % 2], "-draw", f"rectangle {x0},{y0} {x1},{y1}"]
            index += 1
            column += BLOCK_SPACING
        row += BLOCK_SPACING
    return parts


def _run_convert(*args: str) -> None:
    assert CONVERT is not None
    subprocess.run([CONVERT, *args], check=True)


def _build_scaled_capture(name: str, *, lit: bool) -> Path:
    """Replay the smoke recipe's convert chain on a synthetic capture and return the PNG."""
    FIXTURE_ROOT.mkdir(parents=True, exist_ok=True)
    capture = FIXTURE_ROOT / f"{name}_capture.png"
    cropped = FIXTURE_ROOT / f"{name}_crop.png"
    scaled = FIXTURE_ROOT / f"{name}_240.png"
    if lit:
        _run_convert(
            "-size",
            f"{CAPTURE_W}x{CAPTURE_H}",
            "xc:black",
            *_draw_star_field(),
            str(capture),
        )
    else:
        _run_convert("-size", f"{CAPTURE_W}x{CAPTURE_H}", "xc:black", str(capture))
    _run_convert(str(capture), "-crop", f"{SURFACE_W}x{SURFACE_H}+{SURFACE_X}+{SURFACE_Y}",
                 "+repage", str(cropped))
    _run_convert(str(cropped), "-filter", "point",
                 "-resize", f"{checker.PICTURE_WIDTH}x{checker.PICTURE_HEIGHT}!", str(scaled))
    return scaled


@pytest.mark.skipif(_NEEDS_CONVERT, reason="ImageMagick convert is not installed")
def test_crop_and_rescale_chain_passes_a_lit_field() -> None:
    scaled = _build_scaled_capture("lit", lit=True)
    result = checker.check_image(scaled)
    assert (result.width, result.height) == (checker.PICTURE_WIDTH, checker.PICTURE_HEIGHT)
    assert result.counts.lit_pixels >= checker.MIN_LIT_PIXELS
    assert result.counts.nonblack_fraction <= checker.MAX_NONBLACK_FRACTION
    assert result.counts.bluewhite_pixels >= checker.MIN_BLUEWHITE_PIXELS
    assert result.counts.orangered_pixels >= checker.MIN_ORANGERED_PIXELS
    assert result.passed, checker.summarise(result)


@pytest.mark.skipif(_NEEDS_CONVERT, reason="ImageMagick convert is not installed")
def test_crop_and_rescale_chain_fails_a_black_frame() -> None:
    scaled = _build_scaled_capture("black", lit=False)
    result = checker.check_image(scaled)
    assert (result.width, result.height) == (checker.PICTURE_WIDTH, checker.PICTURE_HEIGHT)
    assert result.counts.lit_pixels == 0
    assert not result.passed


@pytest.mark.skipif(_NEEDS_CONVERT, reason="ImageMagick convert is not installed")
def test_checker_exit_codes_survive_the_real_scaling_chain() -> None:
    """The smoke recipe forwards the checker's exit code, so its meaning must hold here."""
    good = _build_scaled_capture("exit_good", lit=True)
    black = _build_scaled_capture("exit_black", lit=False)
    missing = FIXTURE_ROOT / "exit_missing.png"
    assert checker.main(["--image", str(good)]) == 0
    assert checker.main(["--image", str(black)]) == 1
    assert checker.main(["--image", str(missing)]) == 2


def _compare_metric_and_fuzz() -> tuple[str, str]:
    """The recipe's own compare flags: ``-metric M -fuzz $(VAR)%``, with VAR resolved.

    Reading the flags out of the Makefile is what ties these behavioural runs to the
    gate's real configuration: if the recipe changes metric or fuzz, the fixtures are
    replayed under the new pair and the verdicts below must still hold.
    """
    text = _read("Makefile")
    match = re.search(r"compare -metric (\S+) -fuzz \$\((\w+)\)%", text)
    assert match is not None, "the smoke recipe has no `compare -metric M -fuzz $(VAR)%` step"
    assignment = re.search(rf"^{match.group(2)}\s*:=\s*(\S+)\s*$", text, re.M)
    assert assignment is not None, f"{match.group(2)} is not assigned in the Makefile"
    return match.group(1), assignment.group(1)


def _build_compare_pair(name: str) -> tuple[Path, Path]:
    """A black reference frame and the same frame patched white over a third of it."""
    FIXTURE_ROOT.mkdir(parents=True, exist_ok=True)
    reference = FIXTURE_ROOT / f"{name}_reference.png"
    scene = FIXTURE_ROOT / f"{name}_scene.png"
    _run_convert("-size", f"{COMPARE_W}x{COMPARE_H}", "xc:black", str(reference))
    _run_convert("-size", f"{COMPARE_W}x{COMPARE_H}", "xc:black",
                 "-fill", "#ffffff",
                 "-draw", f"rectangle {COMPARE_W // 8},{COMPARE_H // 8} "
                          f"{COMPARE_W * 3 // 4},{COMPARE_H * 3 // 4}",
                 str(scene))
    return reference, scene


def _run_compare(reference: Path, scene: Path, diff: Path) -> subprocess.CompletedProcess:
    """The recipe's compare invocation against the fixtures, diff path included."""
    assert COMPARE is not None
    metric, fuzz = _compare_metric_and_fuzz()
    return subprocess.run(
        [COMPARE, "-metric", metric, "-fuzz", f"{fuzz}%",
         str(reference), str(scene), str(diff)],
        capture_output=True, text=True,
    )


@pytest.mark.skipif(_NEEDS_CONVERT or _NEEDS_COMPARE,
                    reason="ImageMagick convert or compare is not installed")
def test_reference_compare_passes_an_identical_pair() -> None:
    """The gate's pass path: AE 0 under the recipe's fuzz.

    The recipe deletes the diff image on this path itself (`rm -f` on pass); whether
    compare happens to write one for identical input is an ImageMagick detail, so only
    the exit code and the count are asserted here.
    """
    reference, _scene = _build_compare_pair("cmp_identical")
    copy = FIXTURE_ROOT / "cmp_identical_scene_copy.png"
    shutil.copyfile(reference, copy)
    diff = FIXTURE_ROOT / "cmp_identical_diff.png"
    diff.unlink(missing_ok=True)
    proc = _run_compare(reference, copy, diff)
    output = f"stdout:\n{proc.stdout}\nstderr:\n{proc.stderr}"
    assert proc.returncode == 0, f"an identical pair did not pass: {output}"
    assert proc.stderr.strip() == "0", f"the AE count is not 0: {output}"


@pytest.mark.skipif(_NEEDS_CONVERT or _NEEDS_COMPARE,
                    reason="ImageMagick convert or compare is not installed")
def test_reference_compare_fails_a_pair_beyond_the_fuzz_and_writes_its_diff() -> None:
    """The gate's fail path: the mismatch exit, a positive AE count, and the kept diff."""
    reference, scene = _build_compare_pair("cmp_drift")
    diff = FIXTURE_ROOT / "cmp_drift_diff.png"
    diff.unlink(missing_ok=True)
    proc = _run_compare(reference, scene, diff)
    output = f"stdout:\n{proc.stdout}\nstderr:\n{proc.stderr}"
    assert proc.returncode == 1, (
        f"a pair beyond the fuzz did not fail with compare's mismatch exit: {output}"
    )
    count = proc.stderr.strip()
    assert count.isdigit() and int(count) > 0, f"the AE count is not a positive number: {output}"
    assert diff.exists(), f"the failing comparison did not write its diff image: {output}"


def test_text_region_excludes_rom_text_but_keeps_star_sky() -> None:
    """US-5: the always-on text sits in or beside the excluded box, yet the box
    leaves star sky.  docs/specs/N64P-11-prd.yaml US-6 moved the two readout
    lines to the panel font at their derived title-safe baselines, so the frame-
    time line's baseline (52 at the committed margins) sits below the box's
    bottom (48) and the box no longer covers every origin: the reserved readout
    rectangle src/render/starfield.h declares -- which moved with the readouts
    -- covers it instead, and the lit-pixel shift the move causes is recorded in
    the README as a Decision rather than by widening the box.  The set-time
    screen's modal text is the other exception: it is drawn only while the
    screen is open -- never in the frame the smoke capture takes -- and below
    the reserved readout rectangle, so neither region covers it."""
    box_x0, box_y0, box_x1, box_y1 = checker.TEXT_REGION_EXCLUDE
    header = _read("src/render/starfield.h")
    reserved_x = re.search(r"#define\s+STARFIELD_LABEL_RESERVED_MAX_X\s+([0-9.]+)f", header)
    reserved_y = re.search(r"#define\s+STARFIELD_LABEL_RESERVED_MAX_Y\s+([0-9.]+)f", header)
    assert reserved_x is not None and reserved_y is not None, (
        "src/render/starfield.h declares no reserved readout rectangle"
    )
    origins = _text_origins(_without_set_time_screen(_read("rom/main.c")))
    assert origins, "no rdpq_text_printf call found in rom/main.c"
    assert (8, 12) in origins and (8, 28) in origins
    for x, y in origins:
        in_box = box_x0 <= x < box_x1 and box_y0 <= y < box_y1
        in_reserved = x < float(reserved_x.group(1)) and y < float(reserved_y.group(1))
        assert in_box or in_reserved, (
            f"the text origin ({x}, {y}) is neither inside the excluded box "
            f"{checker.TEXT_REGION_EXCLUDE} nor inside the reserved readout "
            f"rectangle, so the smoke picture counts it as star sky"
        )
    assert box_x0 >= 0 and box_y0 >= 0
    assert box_x1 < checker.PICTURE_WIDTH and box_y1 < checker.PICTURE_HEIGHT
