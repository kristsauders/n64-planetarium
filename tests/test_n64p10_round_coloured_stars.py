"""Ticket gate for N64P-10: round, gently coloured stars, over the shipped catalog.

The per-layer gates of this ticket (`tests/test_render_harness_c.py`,
`tests/test_render_starfield_c.py`, `tests/test_rom_source.py`, `tests/test_readme.py`) each
hold one layer to its own contract, mostly over hand-written cases.  This gate asks the
ticket's question instead, over the 8,355 records `tools/pack_catalog.py` commits: does the
draw table the ROM actually caches, tinted by `starfield_bv_to_rgb`, ordered by
`starfield_luma_order_pass` and drawn by `draw_stars`, give every packed star a round dot of
its size in a colour its B-V says, without any brighter star coming out smaller or dimmer?

It runs `tests/c/star_colour_main.c`, which mirrors `rom/main.c`'s `catalog_load` ->
`draw_precompute` -> `draw_luma_order` -> `draw_stars` chain over every packed record at
positions spread over the 320x240 surface, and then re-derives the same table from Python:

* every tint against the double-precision `_tint_reference` of
  `tests/test_render_harness_c.py` (the same reference the render gate uses), to
  `TINT_BYTE_TOL` = 1 byte per channel on all 8,355 records;
* every repaired triple against the double `starfield_luma_order_pass` replayed over the
  array the harness says it was handed, at the same tolerance;
* the PRD's ordering promise measured on the shipped channels: for every pair of records,
  the brighter one's Rec. 601 luma is within `STARFIELD_LUMA_ORDER_TOLERANCE` of the
  brightest luma of any fainter record, and its point size and grey are never below a
  fainter record's;
* the PRD's colour acceptance criteria on the catalog rather than on chosen cases: blue-white
  stars with B > R + 48, orange-red stars with R > B + 48, the blank-B-V records at their own
  grey, and both ends of the clamped B-V range reaching the end's colour;
* the shapes: every record above 2 px stacks a disc whose lit pixels are fewer than its
  bounding box (round corners, not a square), whose height meets its diameter, and whose
  every strip is wider and taller than `rdpq_rect.h` drops; every record at or under 2 px is
  one rectangle; and the whole primitive replay stays inside 320x240 -- measured against
  `g_star_disc_geometry` parsed out of `rom/main.c` rather than against the harness's copy;
* the hue counts on the checker's own classifier: the table drawn at those positions is
  handed to `tools/check_screenshot.py`'s `classify_pixels`, and its `bluewhite_pixels` and
  `orangered_pixels` must clear `MIN_BLUEWHITE_PIXELS` and `MIN_ORANGERED_PIXELS` before a
  screenshot is asked the same question;
* the recorded review verdicts: the mapping's two sources are the two the render layer
  names, no test, README or source cites the unverifiable cubic of docs/specs/N64P-10-prd.yaml
  EPIC-2 as an implementation source, and the spec copy still carries that Decision
  unchanged while docs/reviews/N64P-10-final-review.md records why it was not followed.

Run with `python3 -m pytest -q tests/test_n64p10_round_coloured_stars.py` or as part of
`make test`.  Only the host compiler is used; no emulator, no libdragon header.
"""

import itertools
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

STAR_COLOUR_MAIN_C = ROOT / "tests" / "c" / "star_colour_main.c"
STARFIELD_C = ROOT / "src" / "render" / "starfield.c"
STARFIELD_H = ROOT / "src" / "render" / "starfield.h"
ROM_MAIN_C = ROOT / "rom" / "main.c"
CHECKER_PY = ROOT / "tools" / "check_screenshot.py"
PRD_SPEC = ROOT / "docs" / "specs" / "N64P-10-prd.yaml"
REVIEW_FILE = ROOT / "docs" / "reviews" / "N64P-10-final-review.md"
README_MD = ROOT / "README.md"
BUILD_DIR = ROOT / "build" / "c" / "star_colour"

TOOLS = ROOT / "tools"
TESTS = ROOT / "tests"
for extra in (TOOLS, TESTS):
    if str(extra) not in sys.path:
        sys.path.insert(0, str(extra))

import check_screenshot as checker  # noqa: E402
import pack_catalog as pack  # noqa: E402
from test_render_harness_c import (  # noqa: E402
    TINT_BV_MAX,
    TINT_BV_MIN,
    TINT_CHANNEL_MAX,
    TINT_CHANNEL_MIN,
    _byte_diff,
    _tint_luma,
    _tint_reference,
)
from test_render_starfield_c import (  # noqa: E402
    LUMA_ORDER_TOLERANCE,
    _function_body,
    _luma_order_reference,
)
from test_rom_source import RDPQ_RECT_HEADER, _rdpq_subpixel_drop_rule  # noqa: E402

HOST_CFLAGS = ("-std=c99", "-Wall", "-Wextra", "-Werror", "-O2")

# The tolerances this gate states, next to the numbers they are for.
TINT_BYTE_TOL = 1  # per channel: C float32 rounding against the double reference
ORDER_BYTE_TOL = 1  # per channel: the C pass against the double pass over the same array
SIZE_EPSILON_PX = 1e-4  # a point size the two orderings must agree to

SCREEN_WIDTH = 320.0
SCREEN_HEIGHT = 240.0

ROW_RE = re.compile(
    r"^sc row rec=(\d+) vmag=(\S+) bv=(\S+) size=(\S+) grey=(\d+) "
    r"before=(\d+),(\d+),(\d+) after=(\d+),(\d+),(\d+) "
    r"disc=(\d+) strips=(\d+) lit=(\d+) repaired=(\d+)$",
    re.MULTILINE,
)
CHECK_RE = re.compile(r"^sc check (PASS|FAIL) (\S+)(?: (.*))?$", re.MULTILINE)
AGG_RE = re.compile(r"^sc agg (\w+)=(\S+)$", re.MULTILINE)

# Every check tests/c/star_colour_main.c must state and pass: a check that disappears is a
# gate failure, not a passing run.
REQUIRED_CHECKS = (
    "records_are_the_packed_catalog",
    "sizes_are_inside_the_render_band",
    "point_size_order_follows_magnitude",
    "catalog_shows_a_cross_colour_inversion_before_the_pass",
    "luma_order_holds_for_every_pair",
    "tint_luma_stays_at_its_grey",
    "clamped_stars_stay_inside_their_luma_budget",
    "packed_blank_bv_draws_untinted",
    "repaired_records_only_move_toward_their_grey",
    "bigger_stars_stack_a_disc_not_a_square",
    "smaller_stars_keep_one_rectangle",
    "disc_table_covers_every_bigger_star",
    "no_primitive_is_thinner_than_the_rdp_drops",
    "every_primitive_stays_on_the_screen",
    "primitive_count_stays_bounded",
    "tint_reaches_both_hue_classes",
)

# The draw positions the harness replays at, restated so the Python side of this gate can
# rebuild the same picture rather than trusting the C side's counts.
POSITION_X_STRIDE = 37
POSITION_Y_STRIDE = 53


def _source(path: Path) -> str:
    text = path.read_text(encoding="utf-8")
    assert text, path
    return text


def _define(text: str, name: str) -> str:
    """The literal on a `#define NAME <literal>` line of a C file."""
    match = re.search(rf"^#define {re.escape(name)}\s+(\S+)", text, re.MULTILINE)
    assert match is not None, f"{name} is not a #define in the source"
    return match.group(1)


def _int_define(text: str, name: str) -> int:
    literal = _define(text, name)
    match = re.fullmatch(r"-?\d+", literal)
    assert match is not None, f"{name} is not an integer literal: {literal}"
    return int(match.group(0))


def _float_literal(literal: str) -> float:
    match = re.fullmatch(r"-?(\d+\.\d*|\.\d+|\d+)f", literal)
    assert match is not None, f"{literal} is not a float32 literal"
    return float(match.group(1))


def _float_define(text: str, name: str) -> float:
    return _float_literal(_define(text, name))


def _compiler() -> str:
    compiler = shutil.which("gcc") or shutil.which("cc")
    assert compiler is not None, (
        "no host C compiler on PATH: install gcc or run the C gate with make test-c CC=/path/to/cc"
    )
    return compiler


def _compile(build: Path, source: Path, output: Path) -> None:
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


def _stage_catalog(directory: Path) -> Path:
    """The packed catalog, staged through tools/pack_catalog.py rather than read out of a
    ROM build, so this gate does not depend on `make rom`."""
    assert pack.main(["--out-dir", str(directory)]) == 0, "pack_catalog failed to stage stars.bin"
    catalog = directory / "stars.bin"
    assert catalog.is_file(), catalog
    return catalog


@pytest.fixture(scope="session")
def colour_run(tmp_path_factory: pytest.TempPathFactory) -> dict[str, object]:
    """Build and run tests/c/star_colour_main.c once per session over the packed catalog.

    The objects land under the names `make test-c` already uses for the render layer
    (starfield.o, coords.o, time.o, observer.o, sun.o, moon.o, planets.o) so the gate
    compiles the same translation units the console render layer is made of, with the
    same flags; the three body units are there because starfield.c now gathers the
    bodies into the tonight list.
    """
    BUILD_DIR.mkdir(parents=True, exist_ok=True)
    catalog = _stage_catalog(BUILD_DIR)
    units = (
        (STARFIELD_C, BUILD_DIR / "starfield.o"),
        (ROOT / "src" / "sky" / "coords.c", BUILD_DIR / "coords.o"),
        (ROOT / "src" / "sky" / "time.c", BUILD_DIR / "time.o"),
        (ROOT / "src" / "sky" / "observer.c", BUILD_DIR / "observer.o"),
        (ROOT / "src" / "sky" / "sun.c", BUILD_DIR / "sun.o"),
        (ROOT / "src" / "sky" / "moon.c", BUILD_DIR / "moon.o"),
        (ROOT / "src" / "sky" / "planets.c", BUILD_DIR / "planets.o"),
        (STAR_COLOUR_MAIN_C, BUILD_DIR / "star_colour_main.o"),
    )
    for source, object_file in units:
        _compile(BUILD_DIR, source, object_file)

    executable = BUILD_DIR / "star_colour_main"
    link = subprocess.run(
        [
            _compiler(),
            *HOST_CFLAGS,
            "-o",
            str(executable),
            *[str(object_file) for _, object_file in units],
            "-lm",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert link.returncode == 0, f"linking the colour harness failed:\n{link.stdout}{link.stderr}"

    run = subprocess.run(
        [str(executable), str(catalog)], capture_output=True, text=True, check=False, cwd=ROOT
    )
    assert run.stderr == "", f"the colour harness wrote to stderr:\n{run.stderr}"
    assert run.returncode == 0, (
        f"the colour harness failed with exit {run.returncode}:\n"
        f"{_failed_checks(run.stdout)}\n{run.stdout[-4000:]}"
    )
    rows = _rows(run.stdout)
    assert rows, f"the colour harness printed no record rows:\n{run.stdout[-2000:]}"
    return {
        "stdout": run.stdout,
        "rows": rows,
        "aggs": _aggs(run.stdout),
        "checks": _checks(run.stdout),
        "catalog_bytes": catalog.read_bytes(),
    }


def _rows(stdout: str) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for match in ROW_RE.finditer(stdout):
        (
            rec,
            vmag,
            bv,
            size,
            grey,
            before_red,
            before_green,
            before_blue,
            after_red,
            after_green,
            after_blue,
            disc,
            strips,
            lit,
            repaired,
        ) = match.groups()
        rows.append(
            {
                "rec": int(rec),
                "vmag": float(vmag),
                "bv": None if bv == "nan" else float(bv),
                "size": float(size),
                "grey": int(grey),
                "before": (int(before_red), int(before_green), int(before_blue)),
                "after": (int(after_red), int(after_green), int(after_blue)),
                "disc": int(disc),
                "strips": int(strips),
                "lit": int(lit),
                "repaired": int(repaired),
            }
        )
    return rows


def _aggs(stdout: str) -> dict[str, float]:
    values: dict[str, float] = {}
    for name, value in AGG_RE.findall(stdout):
        try:
            values[name] = float(value)
        except ValueError:
            values[name] = value  # type: ignore[assignment]
    return values


def _checks(stdout: str) -> dict[str, str]:
    return {name: state for state, name, _detail in CHECK_RE.findall(stdout)}


def _failed_checks(stdout: str) -> str:
    return "\n".join(
        f"FAIL {name} {detail or ''}"
        for state, name, detail in CHECK_RE.findall(stdout)
        if state == "FAIL"
    )


def _harness_define(name: str) -> str:
    return _define(_source(STAR_COLOUR_MAIN_C), name)


def _harness_int_define(name: str) -> int:
    return _int_define(_source(STAR_COLOUR_MAIN_C), name)


def _harness_float_define(name: str) -> float:
    """A float32 constant of the harness, written either as a #define or as a file-scope
    `static const float`, which is how the harness restates the size band of starfield.c."""
    text = _source(STAR_COLOUR_MAIN_C)
    match = re.search(rf"^static const float {re.escape(name)} = (\S+);", text, re.MULTILINE)
    if match is not None:
        return _float_literal(match.group(1))
    return _float_define(text, name)


def _rom_disc_table() -> list[dict[str, object]]:
    """g_star_disc_geometry in rom/main.c, parsed out of the source rather than mirrored."""
    text = _source(ROM_MAIN_C)
    table = re.search(r"g_star_disc_geometry\[[A-Z_]+\]\s*=\s*\{(.*?)\n\};", text, re.DOTALL)
    assert table is not None, "rom/main.c defines no g_star_disc_geometry table"
    entries: list[dict[str, object]] = []
    for diameter, row_count, widths in re.findall(
        r"\{\s*(\d+),\s*(\d+),\s*\{\s*([0-9,\s]+)\}\s*\}", table.group(1)
    ):
        entries.append(
            {
                "diameter": int(diameter),
                "row_count": int(row_count),
                "widths": [int(value) for value in widths.split(",")],
            }
        )
    assert entries, "g_star_disc_geometry holds no entry"
    return entries


def _position(index: int) -> tuple[float, float]:
    """The position tests/c/star_colour_main.c replays record `index` at."""
    return (
        float(index * POSITION_X_STRIDE % int(SCREEN_WIDTH)),
        float(index * POSITION_Y_STRIDE % int(SCREEN_HEIGHT)),
    )


def _ordered_rows(rows: list[dict[str, object]]) -> list[dict[str, object]]:
    """The array rom/main.c's draw_luma_order hands the pass: grey buckets from the top down,
    catalog order inside a bucket, rebuilt from the rows' own greys."""
    grey_min = _int_define(_source(ROM_MAIN_C), "STARS_GREY_MIN")
    grey_max = _int_define(_source(ROM_MAIN_C), "STARS_GREY_MAX")
    buckets = grey_max - grey_min + 1
    counts = [0] * buckets
    for row in rows:
        counts[_grey_bucket(int(row["grey"]), grey_min, grey_max)] += 1
    cursors = [0] * buckets
    running = 0
    for slot in range(buckets - 1, -1, -1):
        cursors[slot] = running
        running += counts[slot]
    ordered: list[dict[str, object]] = [None] * len(rows)  # type: ignore[list-item]
    for row in rows:
        slot = cursors[_grey_bucket(int(row["grey"]), grey_min, grey_max)]
        cursors[_grey_bucket(int(row["grey"]), grey_min, grey_max)] += 1
        ordered[slot] = row
    assert all(entry is not None for entry in ordered), ordered
    return ordered


def _grey_bucket(grey: int, grey_min: int, grey_max: int) -> int:
    return max(0, min(grey_max - grey_min, grey - grey_min))


def test_harness_states_every_ticket_check_and_passes_it(colour_run: dict[str, object]) -> None:
    """tests/c/star_colour_main.c states each invariant this ticket is about, on the packed
    catalog, and every one of them holds: a check that disappears or fails is a gate failure."""
    checks = colour_run["checks"]  # type: ignore[index]
    missing = [name for name in REQUIRED_CHECKS if name not in checks]
    assert not missing, f"the colour harness states no check for: {missing}"
    failed = sorted(name for name, state in checks.items() if state != "PASS")
    assert not failed, (
        f"the colour harness failed its own checks:\n{_failed_checks(colour_run['stdout'])}"  # type: ignore[index]
    )
    assert len(checks) == len(REQUIRED_CHECKS), (
        f"the harness states {sorted(checks)} instead of the {len(REQUIRED_CHECKS)} "
        "ticket invariants this gate requires"
    )
    assert colour_run["stdout"].rstrip().endswith("result PASS"), colour_run["stdout"][-400:]  # type: ignore[index]


def test_harness_follows_the_rom_and_checker_constants() -> None:
    """Every number the mirror restates is the number of the layer it mirrors, so the catalog
    gate measures the ROM's own rules rather than a second copy of them."""
    rom = _source(ROM_MAIN_C)
    checker_text = _source(CHECKER_PY)

    assert _harness_int_define("SC_GREY_MIN") == _int_define(rom, "STARS_GREY_MIN")
    assert _harness_int_define("SC_GREY_MAX") == _int_define(rom, "STARS_GREY_MAX")
    assert _harness_float_define("SC_DISC_MIN_SIZE") == _float_define(rom, "STARS_DISC_MIN_SIZE")
    assert _harness_int_define("SC_DISC_DIAMETER_MIN") == _int_define(
        rom, "STARS_DISC_DIAMETER_MIN"
    )
    assert _harness_int_define("SC_DISC_DIAMETER_MAX") == _int_define(
        rom, "STARS_DISC_DIAMETER_MAX"
    )
    assert _harness_int_define("SC_DISC_ROW_HEIGHT") == _int_define(rom, "STARS_DISC_ROW_HEIGHT")
    assert _harness_int_define("SC_DISC_MAX_ROWS") == _int_define(rom, "STARS_DISC_MAX_ROWS")
    assert _harness_int_define("SC_MAX_RECORDS") == _int_define(rom, "STARS_MAX_RECORDS")

    assert _harness_float_define("SC_SIZE_MIN") == _float_define(
        _source(STARFIELD_C), "STARFIELD_SIZE_MIN"
    )
    assert _harness_float_define("SC_SIZE_MAX") == _float_define(
        _source(STARFIELD_C), "STARFIELD_SIZE_MAX"
    )
    assert _harness_define("SC_MAGIC") == '"N64P"'
    assert _harness_int_define("SC_FORMAT_VERSION") == pack.FORMAT_VERSION
    assert _harness_int_define("SC_RECORD_BYTES") == pack.RECORD_SIZE
    assert _harness_int_define("SC_HEADER_BYTES") == pack.HEADER_SIZE

    subpixels, thin = _rdpq_subpixel_drop_rule()
    assert _harness_int_define("SC_SUBPIXELS") == subpixels, RDPQ_RECT_HEADER
    assert _harness_int_define("SC_THIN") == thin, RDPQ_RECT_HEADER

    assert _harness_float_define("SC_SCREEN_WIDTH") == SCREEN_WIDTH
    assert _harness_float_define("SC_SCREEN_HEIGHT") == SCREEN_HEIGHT
    assert _harness_int_define("SC_HUE_MARGIN") == checker.BLUEWHITE_BLUE_OVER_RED_MARGIN
    assert _harness_int_define("SC_HUE_MARGIN") == checker.ORANGERED_RED_OVER_BLUE_MARGIN
    assert _harness_int_define("SC_LIT_LUMA_MIN") == checker.LIT_LUMINANCE_MIN

    budget = _harness_float_define("SC_CLAMP_LUMA_BUDGET")
    assert 10.0 <= budget < 100.0, budget
    lit_min = _harness_int_define("SC_LIT_LUMA_MIN")
    margin = _harness_int_define("SC_HUE_MARGIN")
    assert f"LIT_LUMINANCE_MIN = {lit_min}" in checker_text
    assert f"BLUEWHITE_BLUE_OVER_RED_MARGIN = {margin}" in checker_text
    assert "tens of units" in _source(STARFIELD_H), (
        "src/render/starfield.h no longer sizes the luma a clamp takes off, so the budget "
        "this gate holds it to is unverified"
    )

    harness_rows = re.findall(
        r"\{\s*(\d+),\s*(\d+),\s*\{\s*([0-9,\s]+)\}\s*\}",
        re.search(
            r"struct sc_disc discs\[\] = \{(.*?)\n\};", _source(STAR_COLOUR_MAIN_C), re.DOTALL
        ).group(1),
    )
    mirror = [
        {
            "diameter": int(diameter),
            "row_count": int(row_count),
            "widths": [int(value) for value in widths.split(",")],
        }
        for diameter, row_count, widths in harness_rows
    ]
    assert mirror == _rom_disc_table(), (
        "the harness's disc table is no longer g_star_disc_geometry in rom/main.c"
    )


def test_every_packed_record_is_tinted_as_the_double_reference_says(
    colour_run: dict[str, object],
) -> None:
    """All 8,355 packed records, not chosen cases: the channels starfield_bv_to_rgb wrote from
    each record's own B-V and grey match tests/test_render_harness_c.py's double reference.

    Tolerance: TINT_BYTE_TOL = 1 byte per channel, the float32/double rounding band the render
    gate states for the same pair.
    """
    worst = 0
    worst_row: dict[str, object] | None = None
    for row in colour_run["rows"]:  # type: ignore[index]
        bv = float("nan") if row["bv"] is None else float(row["bv"])
        want = _tint_reference(bv, float(row["grey"]))  # type: ignore[arg-type]
        diff = _byte_diff(want, row["before"])  # type: ignore[arg-type]
        if diff > worst:
            worst, worst_row = diff, row
    assert worst <= TINT_BYTE_TOL, (
        f"the widest channel gap against the double reference is {worst} bytes on {worst_row}"
    )


def test_the_luma_order_pass_is_the_double_pass_on_the_same_array(
    colour_run: dict[str, object],
) -> None:
    """Replaying the pass in double over the array the ROM's counting sort builds gives the
    channels the harness reports, record for record, and repairs the same records.

    Tolerance: ORDER_BYTE_TOL = 1 byte per channel.
    """
    rows = colour_run["rows"]  # type: ignore[index]
    ordered = _ordered_rows(rows)
    want = _luma_order_reference(ordered)
    worst = 0
    worst_row: dict[str, object] | None = None
    for row, triple in zip(ordered, want, strict=True):
        diff = _byte_diff(triple, row["after"])  # type: ignore[arg-type]
        if diff > worst:
            worst, worst_row = diff, row
    assert worst <= ORDER_BYTE_TOL, (
        f"the widest gap between the C pass and the double pass is {worst} bytes on {worst_row}"
    )
    moved_by_reference = sum(
        1 for row, triple in zip(ordered, want, strict=True) if triple != row["before"]
    )
    moved_by_c = sum(1 for row in rows if int(row["repaired"]))
    assert moved_by_reference == moved_by_c, (
        f"the double pass moves {moved_by_reference} records of the array and the C pass "
        f"moves {moved_by_c}"
    )


def test_luma_order_holds_for_every_pair_of_the_draw_table(
    colour_run: dict[str, object],
) -> None:
    """The PRD's brightness promise, measured on the channels the ROM will fill with: for every
    record of the draw table, its Rec. 601 luma plus STARFIELD_LUMA_ORDER_TOLERANCE reaches the
    brightest luma of every fainter record -- any fainter record, not only its neighbour.

    Tolerance: LUMA_ORDER_TOLERANCE = 1.0 luma unit, the band src/render/starfield.h names.
    """
    rows = colour_run["rows"]  # type: ignore[index]
    aggs = colour_run["aggs"]  # type: ignore[index]
    ordered = _ordered_rows(rows)
    settled = 0.0
    worst = 0.0
    for row in reversed(ordered):
        luma = _tint_luma(row["after"])  # type: ignore[arg-type]
        if luma < settled:
            worst = max(worst, settled - luma)
        settled = max(settled, luma)
    assert worst <= LUMA_ORDER_TOLERANCE, (
        f"the widest inversion left in the draw table is {worst:.3f} luma units"
    )
    measured = float(aggs["worst_after_dip"])
    assert abs(measured - worst) <= 1e-3, (
        f"the harness measures the widest dip as {measured} and this gate measures {worst}"
    )


def test_the_luma_guard_has_real_work_on_the_shipped_catalog(
    colour_run: dict[str, object],
) -> None:
    """The ordering guard is not vacuous on the catalog the ROM ships: untinted-by-clamping
    records really do invert pairs before the pass runs, and the pass leaves none inverted."""
    aggs = colour_run["aggs"]  # type: ignore[index]
    rows = colour_run["rows"]  # type: ignore[index]
    repaired = sum(1 for row in rows if int(row["repaired"]))
    assert repaired > 0, "no record of the shipped catalog needed a repair"
    assert repaired == int(float(aggs["repaired"])), (
        f"the rows carry {repaired} repairs and the aggregates say {aggs['repaired']}"
    )
    assert int(float(aggs["inversions_before"])) > 0, aggs
    assert float(aggs["worst_before_dip"]) > LUMA_ORDER_TOLERANCE, (
        f"the widest pre-pass dip {aggs['worst_before_dip']} is inside the tolerance, so "
        "the catalog exercises no inversion at all"
    )
    assert float(aggs["worst_after_dip"]) <= LUMA_ORDER_TOLERANCE, aggs


def test_point_size_and_grey_follow_magnitude(colour_run: dict[str, object]) -> None:
    """No brighter packed star draws a smaller or dimmer dot than a fainter one: sorting the
    packed records by magnitude gives a non-increasing point size and a non-increasing grey."""
    rows = sorted(colour_run["rows"], key=lambda row: (float(row["vmag"]), int(row["rec"])))  # type: ignore[index]
    for fainter, brighter in itertools.pairwise(rows):
        if float(fainter["vmag"]) == float(brighter["vmag"]):
            continue
        assert float(fainter["size"]) >= float(brighter["size"]) - SIZE_EPSILON_PX, (
            f"vmag {brighter['vmag']} draws {brighter['size']} px while the fainter "
            f"{fainter['vmag']} draws {fainter['size']} px"
        )
        assert int(fainter["grey"]) >= int(brighter["grey"]), (
            f"vmag {brighter['vmag']} draws grey {brighter['grey']} while the fainter "
            f"{fainter['vmag']} draws grey {brighter['grey']}"
        )
    size_min = _float_define(_source(STARFIELD_C), "STARFIELD_SIZE_MIN")
    size_max = _float_define(_source(STARFIELD_C), "STARFIELD_SIZE_MAX")
    for row in rows:
        assert size_min <= float(row["size"]) <= size_max, row


def test_the_blank_bv_records_draw_their_own_grey(colour_run: dict[str, object]) -> None:
    """The packed NaN sentinel of a star BSC5 leaves no B-V for draws untinted -- three equal
    channels at the grey the magnitude layer gave it -- and the count of them is the count of
    NaN colour fields in the packed bytes."""
    rows = colour_run["rows"]  # type: ignore[index]
    blank = [row for row in rows if row["bv"] is None]
    assert blank, "no packed record carries the blank-B-V sentinel"
    packed_blank = 0
    body = colour_run["catalog_bytes"][pack.HEADER_SIZE :]  # type: ignore[index]
    for offset in range(0, len(body), pack.RECORD_SIZE):
        bits = int.from_bytes(body[offset + 12 : offset + 16], "little")
        if (bits & 0x7F800000) == 0x7F800000 and (bits & 0x007FFFFF) != 0:
            packed_blank += 1
    assert len(blank) == packed_blank, f"{len(blank)} rows and {packed_blank} packed NaN fields"

    for row in blank:
        red, green, blue = row["after"]  # type: ignore[assignment]
        assert red == green == blue == int(row["grey"]), (
            f"the blank-B-V record {row['rec']} draws {row['after']} at grey {row['grey']}"
        )


def test_the_tint_never_brightens_a_star_past_its_grey(
    colour_run: dict[str, object],
) -> None:
    """A tint trades luma between channels rather than adding any: no drawn channel triple has
    a luma above the grey its magnitude gave it, and a star whose channel was clamped loses at
    most the clamp budget -- which is what the ordering guard then pays back as tint."""
    budget = _harness_float_define("SC_CLAMP_LUMA_BUDGET")
    worst_over = 0.0
    worst_under = 0.0
    for row in colour_run["rows"]:  # type: ignore[index]
        luma = _tint_luma(row["after"])  # type: ignore[arg-type]
        grey = float(row["grey"])  # type: ignore[arg-type]
        worst_over = max(worst_over, luma - grey)
        worst_under = max(worst_under, grey - luma)
        clamped = any(
            int(channel) in (int(TINT_CHANNEL_MIN), int(TINT_CHANNEL_MAX))
            for channels in (row["before"], row["after"])  # type: ignore[union-attr]
            for channel in channels  # type: ignore[union-attr]
        )
        assert luma <= grey + LUMA_ORDER_TOLERANCE, (
            f"record {row['rec']} has luma {luma:.3f} on grey {grey}: a tint brightened it"
        )
        if clamped:
            assert grey - luma <= budget, (
                f"record {row['rec']} lost {grey - luma:.3f} luma to clamping, past the "
                f"{budget} the render layer documents"
            )
    assert worst_over <= LUMA_ORDER_TOLERANCE, worst_over
    assert worst_under <= budget, worst_under


def test_the_packed_bv_ends_reach_their_own_end_colour(
    colour_run: dict[str, object],
) -> None:
    """The PRD's out-of-range rule, on the packed catalog rather than on chosen cases: the
    coolest packed B-V values tint blue-over-red and the warmest tint red-over-blue, and the
    hue each record's own B-V says is the hue its channels carry."""
    margin = checker.BLUEWHITE_BLUE_OVER_RED_MARGIN
    rows = colour_run["rows"]  # type: ignore[index]
    cool = [row for row in rows if row["bv"] is not None and float(row["bv"]) <= -0.2]
    warm = [row for row in rows if row["bv"] is not None and float(row["bv"]) >= 2.0]
    assert cool and warm, (cool, warm)
    assert min(float(row["bv"]) for row in cool) <= TINT_BV_MIN + 0.15, (
        "the packed catalog does not reach the low end of the mapped B-V range"
    )
    assert max(float(row["bv"]) for row in warm) >= TINT_BV_MAX - 1.9, (
        "the packed catalog does not reach the warm end of the mapped B-V range"
    )
    for row in cool:
        red, _green, blue = row["before"]  # type: ignore[assignment]
        assert blue - red >= margin, (
            f"the cool record {row['rec']} (B-V {row['bv']}) is not blue-over-red: {row['before']}"
        )
    for row in warm:
        red, _green, blue = row["before"]  # type: ignore[assignment]
        assert red - blue >= margin, (
            f"the warm record {row['rec']} (B-V {row['bv']}) is not red-over-blue: {row['before']}"
        )


def test_the_two_hue_classes_are_separated_by_bv(colour_run: dict[str, object]) -> None:
    """Both acceptance hues really occur in the shipped draw table, in comparable numbers, and
    the two groups' B-V ranges do not overlap: the colour follows the colour index."""
    margin = checker.BLUEWHITE_BLUE_OVER_RED_MARGIN
    rows = colour_run["rows"]  # type: ignore[index]
    bluewhite: list[dict[str, object]] = []
    orangered: list[dict[str, object]] = []
    for row in rows:
        red, _green, blue = row["after"]  # type: ignore[assignment]
        if int(blue) - int(red) > margin:
            bluewhite.append(row)
        elif int(red) - int(blue) > margin:
            orangered.append(row)
    assert bluewhite, "no drawn star is bluer than red by the checker's margin"
    assert orangered, "no drawn star is redder than blue by the checker's margin"
    ratio = len(bluewhite) / len(orangered)
    assert 0.1 <= ratio <= 10.0, (
        f"the hue classes are unbalanced: {len(bluewhite)} blue-white vs "
        f"{len(orangered)} orange-red"
    )
    blue_bv = [float(row["bv"]) for row in bluewhite if row["bv"] is not None]
    orange_bv = [float(row["bv"]) for row in orangered if row["bv"] is not None]
    assert blue_bv and orange_bv, (blue_bv, orange_bv)
    assert max(blue_bv) < min(orange_bv), (
        f"blue-white stars reach B-V {max(blue_bv)} and orange-red stars start at "
        f"{min(orange_bv)}: the two hues are not separated by the colour index"
    )


def _expected_diameter(size: float) -> int:
    """`disc_geometry_for_size`: the cached size rounded up to a whole pixel, clamped onto the
    diameters g_star_disc_geometry carries, and no disc at all at or under the size bound."""
    min_size = _float_define(_source(ROM_MAIN_C), "STARS_DISC_MIN_SIZE")
    diameter_min = _int_define(_source(ROM_MAIN_C), "STARS_DISC_DIAMETER_MIN")
    diameter_max = _int_define(_source(ROM_MAIN_C), "STARS_DISC_DIAMETER_MAX")
    if size <= min_size:
        return 0
    diameter = int(size)
    if float(diameter) < size:
        diameter += 1
    return max(diameter_min, min(diameter_max, diameter))


def _disc_entry(diameter: int) -> dict[str, object]:
    for entry in _rom_disc_table():
        if int(entry["diameter"]) == diameter:
            return entry
    raise AssertionError(f"g_star_disc_geometry carries no {diameter} px entry")


def _star_rectangles(row: dict[str, object]) -> list[tuple[float, float, float, float]]:
    """draw_stars' primitives for one record at the position the harness replays it at: the one
    clamped rectangle at or under the size bound, else one inset strip per row of the ROM's
    table entry, with the diameter box moved in rather than a strip dropped."""
    cx, cy = _position(int(row["rec"]))
    size = float(row["size"])
    diameter = _expected_diameter(size)
    if diameter == 0:
        return [(cx, cy, min(cx + size, SCREEN_WIDTH), min(cy + size, SCREEN_HEIGHT))]

    entry = _disc_entry(diameter)
    row_count = int(entry["row_count"])
    widths = [int(width) for width in entry["widths"][:row_count]]  # type: ignore[union-attr]
    row_height = _int_define(_source(ROM_MAIN_C), "STARS_DISC_ROW_HEIGHT")
    disc_x = cx - diameter * 0.5
    disc_y = cy - diameter * 0.5
    if disc_x + diameter > SCREEN_WIDTH:
        disc_x = SCREEN_WIDTH - diameter
    disc_x = max(0.0, disc_x)
    if disc_y + diameter > SCREEN_HEIGHT:
        disc_y = SCREEN_HEIGHT - diameter
    disc_y = max(0.0, disc_y)

    rectangles: list[tuple[float, float, float, float]] = []
    for index, width in enumerate(widths):
        inset = (diameter - width) * 0.5
        y0 = disc_y + index * row_height
        rectangles.append((disc_x + inset, y0, disc_x + inset + width, y0 + row_height))
    return rectangles


def test_stars_above_two_pixels_stack_a_round_disc_of_their_size(
    colour_run: dict[str, object],
) -> None:
    """Every packed record above STARS_DISC_MIN_SIZE is drawn as the ROM's disc table says, and
    each of those dots is round rather than square: its lit pixels are fewer than its bounding
    box, its height meets its diameter, its widths peak at the centre row, and its diameter
    meets the size the magnitude map gave it."""
    rows = [row for row in colour_run["rows"] if _expected_diameter(float(row["size"])) > 0]  # type: ignore[index]
    aggs = colour_run["aggs"]  # type: ignore[index]
    assert rows, "no packed record reaches a disc"
    assert len(rows) == int(float(aggs["disc_stars"])), (
        f"{len(rows)} records reach a disc and the harness counts {aggs['disc_stars']}"
    )
    reached: set[int] = set()
    for row in colour_run["rows"]:  # type: ignore[index]
        diameter = _expected_diameter(float(row["size"]))
        if diameter == 0:
            continue
        entry = _disc_entry(diameter)
        row_count = int(entry["row_count"])
        widths = [int(width) for width in entry["widths"][:row_count]]  # type: ignore[union-attr]
        row_height = _int_define(_source(ROM_MAIN_C), "STARS_DISC_ROW_HEIGHT")

        assert int(row["disc"]) == diameter, (
            f"record {row['rec']} draws a {row['disc']} px disc, not {diameter}"
        )
        assert int(row["strips"]) == row_count, (
            f"record {row['rec']} stacks {row['strips']} strips, not {row_count}"
        )
        assert int(row["lit"]) == sum(widths), (
            f"record {row['rec']} lights {row['lit']} px, not {sum(widths)}"
        )

        assert row_count * row_height == diameter, (
            f"the {diameter} px disc is {row_count} rows of {row_height} px"
        )
        assert 0 < sum(widths) < diameter * diameter, (
            f"the {diameter} px disc lights {sum(widths)} px: a square, not a round dot"
        )
        assert min(widths) >= 1 and max(widths) <= diameter, widths
        assert widths == widths[::-1], f"the {diameter} px disc leans: {widths}"
        centre = row_count // 2
        assert max(widths) == widths[centre], (
            f"the {diameter} px disc does not peak at its centre row: {widths}"
        )
        assert diameter >= int(float(row["size"])), (
            f"record {row['rec']} is {row['size']} px wide but its disc is {diameter} px"
        )
        reached.add(diameter)
    assert 3 in reached, f"the shipped catalog reaches no 3 px disc: {sorted(reached)}"


def test_stars_at_or_below_two_pixels_keep_one_rectangle(
    colour_run: dict[str, object],
) -> None:
    """A star at or under the size bound is still the single clamped rectangle it has been since
    part 1: one primitive, no disc, and the width the clamped bounding box leaves it."""
    rows = colour_run["rows"]  # type: ignore[index]
    singles = [row for row in rows if _expected_diameter(float(row["size"])) == 0]
    aggs = colour_run["aggs"]  # type: ignore[index]
    assert singles, "no packed record stays a single rectangle"
    assert len(singles) == int(float(aggs["single_stars"])), (aggs["single_stars"], len(singles))
    for row in singles:
        rectangles = _star_rectangles(row)
        assert int(row["disc"]) == 0, f"record {row['rec']} got a disc at size {row['size']}"
        assert int(row["strips"]) == 1, f"record {row['rec']} queues {row['strips']} primitives"
        assert len(rectangles) == 1, rectangles
        x0, _y0, x1, _y1 = rectangles[0]
        assert abs((x1 - x0) - int(row["lit"])) < 1.0, (rectangles, row["lit"])


def test_no_primitive_is_thinner_than_the_rdp_drops_or_leaves_the_screen(
    colour_run: dict[str, object],
) -> None:
    """Replaying every record's primitives at the harness positions over the ROM's own table
    keeps each one inside the 320x240 surface and above the extent rdpq_rect.h silently drops.

    Tolerance: none -- the drop rule and the surface bounds are exact, read out of
    rdpq_rect.h and out of the render layer's screen bounds.
    """
    subpixels, thin = _rdpq_subpixel_drop_rule()
    total = 0
    for row in colour_run["rows"]:  # type: ignore[index]
        for x0, y0, x1, y1 in _star_rectangles(row):
            total += 1
            assert (x1 - x0) * subpixels > thin, (
                f"record {row['rec']} queues a {x1 - x0:.3f} px wide strip, which "
                f"rdpq_rect.h drops at {thin} subpixels"
            )
            assert (y1 - y0) * subpixels > thin, (
                f"record {row['rec']} queues a {y1 - y0:.3f} px tall strip, which "
                f"rdpq_rect.h drops at {thin} subpixels"
            )
            assert 0.0 <= x0 < x1 <= SCREEN_WIDTH, (row["rec"], x0, x1)
            assert 0.0 <= y0 < y1 <= SCREEN_HEIGHT, (row["rec"], y0, y1)
    assert total == int(float(colour_run["aggs"]["primitives"])), (  # type: ignore[index]
        f"the ROM's table gives {total} primitives and the harness queues "
        f"{colour_run['aggs']['primitives']}"  # type: ignore[index]
    )
    max_rows = _int_define(_source(ROM_MAIN_C), "STARS_DISC_MAX_ROWS")
    assert int(float(colour_run["aggs"]["max_strips"])) <= max_rows, colour_run["aggs"]  # type: ignore[index]


def test_the_drawn_catalog_clears_the_screenshot_checker_minima(
    colour_run: dict[str, object],
) -> None:
    """Before a screenshot is asked: the whole packed draw table, stacked at the harness
    positions with the ROM's own geometry and the channels the order pass left, already clears
    the lit-pixel and hue-count floors `make smoke` gates a screenshot on.

    The counts are the same classifier's own numbers -- tools/check_screenshot.py's
    classify_pixels, its LIT_LUMINANCE_MIN and its two hue margins -- so the ROM screenshot is
    not the first place the tint is measured on them.
    """
    image = bytearray(int(SCREEN_WIDTH) * int(SCREEN_HEIGHT) * 3)
    for row in colour_run["rows"]:  # type: ignore[index]
        red, green, blue = (int(value) for value in row["after"])  # type: ignore[assignment]
        for x0, y0, x1, y1 in _star_rectangles(row):
            for y in range(int(y0), int(y1)):
                for x in range(int(x0), int(x1)):
                    offset = (y * int(SCREEN_WIDTH) + x) * 3
                    image[offset] = red
                    image[offset + 1] = green
                    image[offset + 2] = blue

    counts = checker.classify_pixels(bytes(image), int(SCREEN_WIDTH), int(SCREEN_HEIGHT))
    assert counts.lit_pixels >= checker.MIN_LIT_PIXELS, (
        f"the draw table lights {counts.lit_pixels} px, under MIN_LIT_PIXELS "
        f"{checker.MIN_LIT_PIXELS}"
    )
    assert counts.bluewhite_pixels >= checker.MIN_BLUEWHITE_PIXELS, (
        f"{counts.bluewhite_pixels} blue-white px, under MIN_BLUEWHITE_PIXELS "
        f"{checker.MIN_BLUEWHITE_PIXELS}"
    )
    assert counts.orangered_pixels >= checker.MIN_ORANGERED_PIXELS, (
        f"{counts.orangered_pixels} orange-red px, under MIN_ORANGERED_PIXELS "
        f"{checker.MIN_ORANGERED_PIXELS}"
    )
    assert counts.lit_pixels >= counts.bluewhite_pixels + counts.orangered_pixels


def test_rom_startup_tints_and_orders_the_table_draw_stars_uses() -> None:
    """The chain the harness mirrors is the chain rom/main.c actually runs: the magnitude size
    and grey, the tint of that grey from the packed B-V, the luma-order pass over the finished
    table, and a draw stage that fills each star from that table's cached triple."""
    rom = _source(ROM_MAIN_C)
    precompute = _function_body(rom, "draw_precompute")
    order = _function_body(rom, "draw_luma_order")
    draw = _function_body(rom, "draw_stars")

    assert "starfield_magnitude_scale(" in precompute, precompute[:400]
    assert "grey_level(" in precompute, precompute[:400]
    assert "starfield_bv_to_rgb(" in precompute, "draw_precompute does not tint the draw table"
    assert "draw_luma_order(" in precompute, "draw_precompute never orders the tinted table"
    assert "starfield_luma_order_pass(" in order, "draw_luma_order does not run the guard"
    assert "grey_bucket(" in order, "draw_luma_order does not sort the records by grey"
    assert "disc_geometry_for_size(" in draw, "draw_stars does not look the disc up"
    assert "disc == NULL" in draw, "draw_stars does not split the two shapes on the table"
    assert "STARS_DISC_MIN_SIZE" in _function_body(rom, "disc_geometry_for_size"), (
        "disc_geometry_for_size no longer splits the two shapes on STARS_DISC_MIN_SIZE"
    )
    assert draw.count("rdpq_set_fill_color(") == 1, (
        "draw_stars sets the primitive colour "
        f"{draw.count('rdpq_set_fill_color(')} times for one star"
    )
    assert ".rgb" in draw, "draw_stars does not fill from the tinted record"


def test_the_mapping_sources_are_the_two_the_render_layer_names() -> None:
    """The mapping this ticket ships is the Ballesteros temperature fit and the Helland
    temperature-to-RGB fit, and README names the same two the source quotes."""
    readme = _source(README_MD)
    render = _source(STARFIELD_C) + _source(STARFIELD_H)
    for source in ("Ballesteros", "Helland"):
        assert source in render, f"src/render/starfield.c or .h quotes no {source}"
        assert source in readme, f"README names no {source} as a mapping source"
    assert "Ballesteros 2012" in readme and "Helland 2012" in readme
    assert "docs/reviews/N64P-10-final-review.md" in readme, (
        "README records no pointer to the review the departure is recorded in"
    )


def test_the_unverifiable_cubic_is_recorded_but_never_implemented() -> None:
    """docs/reviews/N64P-10-final-review.md finding 1 was rejected because no Mitchell &
    Charbonneau 2015 cubic is published to quote.  The Decision stays word-for-word in the spec
    copy, the rejection is recorded, and nothing that ships -- source, ROM, tests, README --
    cites or implements that name as a mapping source."""
    prd = _source(PRD_SPEC)
    review = _source(REVIEW_FILE)
    assert (
        "Decision: use the Mitchell Charbonneau 2015 cubic B-V to RGB approximation as the "
        "documented base mapping" in prd
    ), "docs/specs/N64P-10-prd.yaml no longer carries EPIC-2's Decision unchanged"
    assert "Finding 1" in review and "REJECTED" in review, (
        "docs/reviews/N64P-10-final-review.md records no verdict on the cubic finding"
    )

    scanned = [README_MD, ROOT / "docs" / "specs" / "README.md"]
    scanned += sorted((ROOT / "tests").glob("*.py"))
    scanned += sorted((ROOT / "tests" / "c").glob("*.c"))
    scanned += sorted((ROOT / "src").rglob("*.c")) + sorted((ROOT / "src").rglob("*.h"))
    scanned += sorted((ROOT / "rom").glob("*.c"))
    for path in scanned:
        if path == Path(__file__):
            continue
        text = path.read_text(encoding="utf-8")
        for name in ("Mitchell", "Charbonneau"):
            assert name not in text, f"{path.relative_to(ROOT)} cites {name} as a mapping source"
