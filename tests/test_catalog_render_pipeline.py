"""End-to-end host gate for the catalog -> sky -> projection pipeline.

`tests/c/pipeline_main.c` runs the three steps rom/main.c runs, in order, on the
bytes tools/pack_catalog.py commits: load a little-endian stars.bin (validating the
header the way catalog_load does), compute the fixed night (2026-11-29T03:00:00Z over
SKY_OBSERVER_BEACON) once with the src/sky/ core, keep the stars above the horizon, and
project them through the opening view (azimuth 180, altitude 30) with starfield_project.

This is the layer no other gate here covers.  tests/test_catalog_pack.py checks the
bytes; tests/test_render_harness_c.py checks the projection against synthetic alt/az;
tests/test_rom_source.py reads the ROM's source text.  None of them feeds the packed
bytes through the real C sky core and into the projection.  Because no emulator is
installed, this host mirror is what proves the ROM's pipeline -- the packer's layout,
the fixed-instant horizon filter and the gnomonic projection -- hangs together on real
catalog data:

* the harness compiles warning-free under the library's own flags, links cleanly
  against the same src/sky/ units the render harness links, runs, exits 0 and writes
  nothing to stderr;
* every invariant the harness states about the run passes and it ends in `result PASS`;
* the header the harness read is the header the packer wrote, and the record count it
  followed from the file is the count the packer packed and unpack_catalog reads back;
* above-horizon filtering keeps a plausible part of the catalog and at least one of
  those stars projects into the opening view, on the 320x240 screen, with a point size
  in the [1, 3] px band and a packed magnitude below the 6.5 cutoff;
* the drawn stars' magnitudes sit inside the packed catalog's magnitude range, and at
   least one drawn star lands near the view centre -- together these say the projection
   ran over real packed records, not fabricated positions;
* the harness prints one `pipeline star <x>,<y>,<size>` line per drawn star, as many
   lines as its own `drawn` count, and those lines reproduce the aggregate x/y/size
   bounds it reports -- the per-star list is what the known-good screenshot fixture of
   tests/test_screenshot_checker.py is built from and what MIN_LIT_PIXELS is calibrated
   against;
 * the harness then replays that night through the idle-view cache rom/main.c keeps
    (a startup table of unit vectors, sizes and greys, a look-direction stamp, and a
    rebuild only when the look direction changed), over five frames -- the opening view,
    a frame with the stick in its deadzone, a stick push, a push that wraps azimuth past
    360, and a push that clamps altitude at 90 followed by one more frame against that
    clamp -- and compares every one of them against the uncached pass at the same look
    direction: same drawn count, same visible flags and greys, and every rectangle edge
    within 0.05 px, while the deadzone frame and the clamped frame reuse the cache and
    the three moving frames rebuild it;
 * the catalog-wide colour rules of the deleted N64P-10 gate, folded here:
    tests/c/star_colour_main.c runs the ROM's startup colour chain -- the size, grey and
    tint of draw_precompute, the grey counting sort and starfield_luma_order_pass of
    draw_luma_order, and the disc split of draw_stars -- over every packed record, the
    harness must state and pass every catalog-wide invariant it states (among them the
    disc-versus-single-rectangle shape split), every record's tint is re-measured
    against the double tint reference of tests/test_render_harness_c.py and every
    repaired channel against the double luma-order pass of tests/test_render_starfield_c.py,
    and the four committed scene captures are held to tools/check_screenshot.py's
    blue-white and orange-red pixel minima.

Run with `python3 -m pytest -q tests/test_catalog_render_pipeline.py` or as part of
`make test`.  Only the host C compiler, the committed catalog, the committed scene
captures and the src/ units are used; no emulator, no libdragon and no network.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
BUILD_DIR = ROOT / "build" / "c"
HARNESS = BUILD_DIR / "pipeline_harness"

MAIN_C = ROOT / "tests" / "c" / "pipeline_main.c"
# The src/sky/ units the pipeline link reaches: the horizon conversion and precession
# (coords.c), the one sky_time_build (time.c), the Beacon observer (observer.c) and
# the three body units starfield_tonight_build reaches (sun.c, moon.c, planets.c)
# because starfield.c now gathers the bodies into the tonight list.
SKY_LINK_SRCS = (
    ROOT / "src" / "sky" / "coords.c",
    ROOT / "src" / "sky" / "time.c",
    ROOT / "src" / "sky" / "observer.c",
    ROOT / "src" / "sky" / "sun.c",
    ROOT / "src" / "sky" / "moon.c",
    ROOT / "src" / "sky" / "planets.c",
)
STARFIELD_C = ROOT / "src" / "render" / "starfield.c"

TOOLS = ROOT / "tools"
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))
import check_screenshot as checker  # noqa: E402
import pack_catalog as pack  # noqa: E402

# The catalog-wide colour rules the N64P-10 gate held are measured on the same double
# references the render and starfield gates hold against src/render/starfield.c: importing
# them here rather than restating them keeps one tint model and one luma-order pass in the
# repository.  Specific names only, so importing the gates does not re-collect their tests.
TESTS = ROOT / "tests"
if str(TESTS) not in sys.path:
    sys.path.insert(0, str(TESTS))
from test_render_harness_c import (  # noqa: E402
    TINT_BYTE_TOL,
    _byte_diff,
    _tint_reference,
)
from test_render_starfield_c import (  # noqa: E402
    LUMA_ORDER_BYTE_TOL,
    _luma_order_reference,
)

HOST_CFLAGS = ("-std=c99", "-Wall", "-Wextra", "-Werror", "-O2")

# The opening view and the screen the projection runs on, restated from rom/main.c and
# src/render/starfield.h so this gate compares the harness's numbers against them.
VIEW_AZIMUTH = "180"
VIEW_ALTITUDE = "30"
FIXED_INSTANT = ("2026", "11", "29", "3")
SCREEN_MAX_X = 319.0
SCREEN_MAX_Y = 239.0
SIZE_MIN_PX = 1.0
SIZE_MAX_PX = 3.0
MAG_CUT = 6.5

# The harness prints its measured floats with `%.6f`, so half a printed ulp is 5e-7; 1e-4
# absorbs the print rounding while staying far below the 1 px a wrong bound costs.
TOL_PRINT = 1e-4

# The window the harness counts a star inside the view centre, restated so the gate can
# check the centre claim against the same box rather than a second number.
CENTRE_WINDOW_PX = 20.0

# The above-horizon filter keeps roughly the upper half of an isotropic catalog; a count
# outside a fifth and the whole catalog would mean the horizon test is inverted or dead.
VISIBLE_FLOOR_FRACTION = 0.3

PIPELINE_RE = re.compile(r"^pipeline (?P<key>[a-z_]+) (?P<value>\S+)$", re.MULTILINE)
CHECK_RE = re.compile(r"^pipeline check (?P<state>PASS|FAIL) (?P<detail>.*)$")
RESULT_RE = re.compile(r"^result (?P<result>PASS|FAIL)$", re.MULTILINE)
FAILURES_RE = re.compile(r"^pipeline failures (?P<failures>\d+)$", re.MULTILINE)
# Counts every line the harness started as a per-star line, well-formed or not, so
# STAR_RE cannot quietly drop a malformed one and still report the right count.
STAR_LINE_RE = re.compile(r"^pipeline star ", re.MULTILINE)
# The per-star line the harness prints once for every star it drew: `pipeline star
# <x>,<y>,<size>` with all three printed `%.6f` and comma-joined, so the line still
# matches PIPELINE_RE's single-token value while carrying the fixture's position and
# point size.  Requiring the six printed decimals keeps a malformed line from parsing.
STAR_RE = re.compile(
    r"^pipeline star (?P<x>-?\d+\.\d{6}),(?P<y>-?\d+\.\d{6}),(?P<size>\d+\.\d{6})$",
    re.MULTILINE,
)

# The frames the idle-view cache mirror replays, in the order the harness replays them,
# and the deviation docs/specs/N64P-9-prd.yaml allows a projection path newly added to
# this pipeline from the one it was measured against, per coordinate.
CACHE_PHASES = ("cache_open", "cache_idle", "cache_push", "cache_wrap", "cache_clamp",
                "cache_pin")
CACHE_TOLERANCE_PX = 0.05
# The per-phase counts the harness prints as integers; without listing them here _values
# would parse them as floats and a count could hide a fractional part.
CACHE_INT_KEYS = {f"{phase}_{suffix}" for phase in CACHE_PHASES
                  for suffix in ("cached_drawn", "uncached_drawn", "mismatches")}
CACHE_INT_KEYS |= {"cache_kept", "cache_rebuilds", "cache_reuses", "cache_idle_rebuilds",
                   "cache_idle_reuses", "cache_push_rebuilds", "cache_wrap_rebuilds",
                   "cache_clamp_rebuilds", "cache_pin_reuses", "cache_reuse_identical"}

INT_KEYS = {"version", "record_size", "record_count", "packed", "visible", "drawn",
            "star_lines", "near_centre"} | CACHE_INT_KEYS

# The look directions the paired projection pass walks the packed catalog at: the opening
# view, then the pushed, wrapped and clamped ones the cache mirror replays.  The band it is
# held to is CACHE_TOLERANCE_PX above -- the one the PRD states for new-vs-existing
# projection -- and the same rule about integer counts applies to its keys.
PAIR_PHASES = ("pair_open", "pair_push", "pair_wrap", "pair_clamp")
PAIR_CULLED_PHASES = ("pair_open", "pair_push", "pair_wrap")
# The forward-component band the paired pass culls inside (PIPE_PAIR_CULL_FORWARD_EPSILON
# of tests/c/pipeline_main.c, restated from src/render/starfield.c's
# STARFIELD_CULL_FORWARD_EPSILON): a culled star's forward component sits at or below it,
# and so does the witness the harness names for the phase.
CULL_FORWARD_EPSILON = 1e-6
PAIR_INT_KEYS = {f"{phase}_{suffix}" for phase in PAIR_PHASES
                 for suffix in ("cases", "old_drawn", "new_drawn", "culled", "mismatches",
                                "witness_index")}
PAIR_INT_KEYS |= {"pair_cases", "pair_culled", "pair_mismatches"}

INT_KEYS |= PAIR_INT_KEYS


def _compiler() -> str:
    compiler = shutil.which("gcc") or shutil.which("cc")
    assert compiler is not None, (
        "no host C compiler on PATH: install gcc or run the pipeline gate with CC=/path/to/cc"
    )
    return compiler


def _compile(build: Path, source: Path) -> Path:
    completed = subprocess.run(
        [_compiler(), *HOST_CFLAGS, "-I", str(ROOT), "-c", str(source),
         "-o", str(build / f"{source.stem}.o")],
        capture_output=True, text=True, check=False,
    )
    assert completed.returncode == 0, f"{source.name} does not compile:\n{completed.stderr}"
    compiled_clean = f"{source.name} compiles with diagnostics:\n{completed.stderr}"
    assert not completed.stderr.strip(), compiled_clean
    return build / f"{source.stem}.o"


def _build(build: Path) -> Path:
    build.mkdir(parents=True, exist_ok=True)
    objects = [_compile(build, source) for source in (*SKY_LINK_SRCS, STARFIELD_C, MAIN_C)]
    executable = build / "pipeline_harness"
    link = subprocess.run(
        [_compiler(), *HOST_CFLAGS, "-o", str(executable), *[str(o) for o in objects], "-lm"],
        capture_output=True, text=True, check=False,
    )
    assert link.returncode == 0, f"linking the pipeline harness failed:\n{link.stderr}"
    assert not link.stderr.strip(), f"linking the pipeline harness warns:\n{link.stderr}"
    return executable


def _stage_catalog(directory: Path) -> bytes:
    out = directory / "stars.bin"
    assert pack.main(["--out-dir", str(directory)]) == 0, "pack_catalog failed to stage stars.bin"
    return out.read_bytes()


def _run(executable: Path, catalog_path: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run([str(executable), str(catalog_path)], capture_output=True,
                          text=True, check=False, cwd=ROOT)


def _values(stdout: str) -> dict[str, object]:
    values: dict[str, object] = {}
    for match in PIPELINE_RE.finditer(stdout):
        key = match["key"]
        raw = match["value"]
        if key == "star":
            continue
        if key in INT_KEYS:
            values[key] = int(raw)
        elif key == "magic":
            values[key] = raw
        else:
            values[key] = float(raw)
    return values


def _stars(stdout: str) -> list[tuple[float, float, float]]:
    """The per-star lines as (x, y, size) triples, in the order the harness drew them."""
    return [(float(m["x"]), float(m["y"]), float(m["size"])) for m in STAR_RE.finditer(stdout)]


def _checks(stdout: str) -> list[dict[str, str]]:
    return [{"state": m["state"], "detail": m["detail"]} for m in CHECK_RE.finditer(stdout)]


@pytest.fixture(scope="session")
def pipeline(tmp_path_factory: pytest.TempPathFactory) -> dict[str, object]:
    """Stage stars.bin from the packer, build tests/c/pipeline_main.c once per session
    into build/c/ (the directory `make test-c` and the render harness already use), and
    run it against the staged bytes.

    Staging through pack_catalog keeps this gate independent of `make rom`: it reads the
    same bytes the packer commits, not a stars.bin left behind by a ROM build.
    """
    stage = tmp_path_factory.mktemp("pipeline_stage")
    packed = _stage_catalog(stage)
    executable = _build(BUILD_DIR)
    assert executable == HARNESS, executable
    run = _run(executable, stage / "stars.bin")
    assert run.returncode == 0, f"the pipeline harness failed:\n{run.stdout}\n{run.stderr}"
    assert not run.stderr.strip(), f"the pipeline harness writes stderr:\n{run.stderr}"
    return {"stdout": run.stdout, "values": _values(run.stdout), "stars": _stars(run.stdout),
            "packed": packed}


def test_pipeline_harness_compiles_and_runs(tmp_path: Path) -> None:
    """The acceptance gate: every unit compiles warning-free, the link is clean, the
    binary runs against a staged catalog and exits 0 with an empty stderr and a PASS."""
    executable = _build(tmp_path)
    assert executable.is_file(), executable
    _stage_catalog(tmp_path)
    run = _run(executable, tmp_path / "stars.bin")
    assert run.returncode == 0, f"the pipeline harness failed:\n{run.stdout}\n{run.stderr}"
    assert not run.stderr.strip(), f"the pipeline harness writes stderr:\n{run.stderr}"
    assert RESULT_RE.search(run.stdout) is not None, run.stdout
    assert not FAILURES_RE.search(run.stdout), run.stdout
    assert not [c for c in _checks(run.stdout) if c["state"] == "FAIL"], run.stdout
    values = _values(run.stdout)
    assert len(_stars(run.stdout)) == int(values["drawn"]) == int(values["star_lines"]), (
        run.stdout
    )


def _code_only(text: str) -> str:
    """The C source with its block and line comments removed, so a comment naming an API
    this gate forbids cannot stand in for the code that would reach it."""
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.DOTALL)
    return re.sub(r"//[^\n]*", "", text)


def test_pipeline_harness_is_a_host_mirror_of_the_rom_pipeline() -> None:
    """The harness is a host program, not a ROM stub: its code reaches only the render
    header, the sky header and libc, never libdragon, and it runs the same entry points
    the ROM's frame pipeline uses at the same fixed instant and opening view."""
    text = _code_only(MAIN_C.read_text(encoding="utf-8"))
    includes = re.findall(r'^\s*#\s*include\s+[<"]([^">]+)[">]', text, re.MULTILINE)
    assert "src/render/starfield.h" in includes, includes
    assert "src/sky/sky.h" in includes, includes
    for forbidden in ("dragon.h", "libdragon", "dfs_", "rdpq", "display", "json", "curl",
                      "socket", "popen", "system(", "TODO", "FIXME", "placeholder",
                      "skyfield"):
        assert forbidden not in text, f"tests/c/pipeline_main.c reaches {forbidden}"
    for entry_point in ("sky_time_build(", "sky_precess(", "sky_altaz_from_equatorial(",
                        "starfield_project(", "starfield_magnitude_scale(",
                        "starfield_unit_vector(", "starfield_build_basis(",
                        "starfield_project_vector(", "starfield_apply_view("):
        assert entry_point in text, f"the harness never calls {entry_point[:-1]}"
    for number in FIXED_INSTANT:
        assert re.search(rf"\b{number}\b", text), f"the harness omits the instant {number}"
    assert re.search(r"\.azimuth_degrees = 180\.0f", text), "the harness view azimuth is not 180"
    assert re.search(r"\.altitude_degrees = 30\.0f", text), "the harness view altitude is not 30"
    assert 'report("star", "%.6f,%.6f,%.6f"' in text, (
        "the harness prints no per-star `pipeline star <x>,<y>,<size>` line, so STAR_RE and "
        "the harness's own per-star format have drifted apart"
    )


def test_pipeline_reads_the_packer_bytes(pipeline: dict[str, object]) -> None:
    """The bytes the harness read are the bytes the packer wrote: its header fields are
    pack_catalog's, and the record count it followed from the file is the count
    unpack_catalog reads back from the same bytes.

    This is the end of the packer/ROM contract: the file layout is consumable by the C
    loop with no field conversion, exactly as rom/main.c reads it with one dfs_read.
    """
    values = pipeline["values"]
    packed_bytes = pipeline["packed"]
    header = pack.read_header(packed_bytes)
    records = pack.unpack_catalog(packed_bytes)

    assert values["magic"] == pack.MAGIC.decode("ascii"), values["magic"]
    assert values["version"] == header.version == pack.FORMAT_VERSION
    assert values["record_size"] == header.record_size == pack.RECORD_SIZE
    assert values["packed"] == header.record_count == len(records)
    assert abs(float(values["cutoff_mag"]) - header.cutoff_mag) <= TOL_PRINT


def test_pipeline_horizon_filter_keeps_a_plausible_half(pipeline: dict[str, object]) -> None:
    """Above-horizon filtering keeps a plausible part of the catalog, at least one of
    those stars is drawn into the opening view, and the three counts nest."""
    values = pipeline["values"]
    packed, visible, drawn = (int(values["packed"]), int(values["visible"]), int(values["drawn"]))

    assert drawn > 0, "no above-horizon star projects into the opening view"
    assert visible > 0, "no packed star is above the horizon at the fixed instant"
    assert drawn <= visible <= packed, (drawn, visible, packed)
    assert visible >= VISIBLE_FLOOR_FRACTION * packed, (
        f"the horizon filter kept {visible} of {packed}; a fifth of the catalog is the "
        "floor for an above-the-horizon subset"
    )


def test_pipeline_drawn_stars_land_on_the_screen(pipeline: dict[str, object]) -> None:
    """Every star the pipeline reports as drawn has its centre inside the 320x240 screen
    the projection runs on."""
    values = pipeline["values"]
    x_min, x_max = float(values["x_min"]), float(values["x_max"])
    y_min, y_max = float(values["y_min"]), float(values["y_max"])

    assert -TOL_PRINT <= x_min <= x_max <= SCREEN_MAX_X + TOL_PRINT, (x_min, x_max)
    assert -TOL_PRINT <= y_min <= y_max <= SCREEN_MAX_Y + TOL_PRINT, (y_min, y_max)


def test_pipeline_sizes_and_cutoff_are_end_to_end(pipeline: dict[str, object]) -> None:
    """The drawn point sizes stay in the [1, 3] px band, and the drawn magnitudes sit
    inside the packed catalog's own magnitude range with the dimmest below the 6.5 cutoff.

    The magnitude half is the packer's cut travelling through the pipeline: a drawn star
    fainter than the dimmest packed record, or the whole drawn range crossing 6.5, would
    mean the loop read records the packer never wrote.
    """
    values = pipeline["values"]
    size_min, size_max = float(values["size_min"]), float(values["size_max"])
    vmag_bright, vmag_dim = float(values["vmag_bright"]), float(values["vmag_dim"])
    packed_vmag = [record.vmag for record in pack.unpack_catalog(pipeline["packed"])]
    packed_bright, packed_dim = min(packed_vmag), max(packed_vmag)

    size_band = (SIZE_MIN_PX - TOL_PRINT, SIZE_MAX_PX + TOL_PRINT)
    assert size_band[0] <= size_min <= size_max <= size_band[1], (size_min, size_max)
    assert packed_bright - TOL_PRINT <= vmag_bright <= vmag_dim <= packed_dim + TOL_PRINT, (
        vmag_bright, vmag_dim, packed_bright, packed_dim
    )
    assert vmag_dim < MAG_CUT, f"the drawn range reaches {vmag_dim}, past the {MAG_CUT} cutoff"


def test_pipeline_stars_fill_the_view_centre(pipeline: dict[str, object]) -> None:
    """The projection is centred on real data: at least one packed star lands within the
    harness's central window, and the closest drawn star to the screen centre is inside
    that window rather than on its far edge."""
    values = pipeline["values"]
    near_centre = int(values["near_centre"])
    centre_min_dist = float(values["centre_min_dist"])

    assert near_centre >= 1, "no packed star lands near the view centre"
    assert 0.0 <= centre_min_dist <= CENTRE_WINDOW_PX + TOL_PRINT, (
        f"the closest drawn star is {centre_min_dist} px from the centre, outside the "
        f"{CENTRE_WINDOW_PX} px window the harness counts"
    )


def test_pipeline_reports_one_line_per_drawn_star(pipeline: dict[str, object]) -> None:
    """The per-star output is the fixture source, so it is the drawn set exactly: one
    well-formed `pipeline star <x>,<y>,<size>` line for each star the harness counted as
    drawn, each of them on the screen and inside the point-size band, and their bounds
    are the aggregate bounds the harness reported.

    A count that differs from `drawn` would hand the screenshot fixture a star list that
    is not the pipeline's, and a per-star bound that disagrees with x_min/x_max, y_min/
    y_max or size_min/size_max would mean the lines and the aggregates came from
    different stars.
    """
    stdout = pipeline["stdout"]
    values = pipeline["values"]
    stars = pipeline["stars"]
    drawn = int(values["drawn"])
    star_lines = int(values["star_lines"])

    assert drawn > 0, "no star was drawn, so no per-star line was printed"
    assert len(stars) == drawn, f"{len(stars)} pipeline star lines for {drawn} drawn stars"
    assert star_lines == drawn, f"the harness reported {star_lines} star lines for {drawn} drawn"
    assert len(STAR_LINE_RE.findall(stdout)) == len(stars), (
        "a `pipeline star` line did not parse as <x>,<y>,<size>: "
        f"{len(STAR_LINE_RE.findall(stdout))} lines, {len(stars)} parsed"
    )

    xs = [star[0] for star in stars]
    ys = [star[1] for star in stars]
    sizes = [star[2] for star in stars]

    assert -TOL_PRINT <= min(xs) <= max(xs) <= SCREEN_MAX_X + TOL_PRINT, (min(xs), max(xs))
    assert -TOL_PRINT <= min(ys) <= max(ys) <= SCREEN_MAX_Y + TOL_PRINT, (min(ys), max(ys))
    assert SIZE_MIN_PX - TOL_PRINT <= min(sizes) <= max(sizes) <= SIZE_MAX_PX + TOL_PRINT, (
        min(sizes),
        max(sizes),
    )
    for name, group in (("x", xs), ("y", ys), ("size", sizes)):
        bound = float(values[f"{name}_min"]), float(values[f"{name}_max"])
        assert abs(min(group) - bound[0]) <= TOL_PRINT, (name, min(group), bound)
        assert abs(max(group) - bound[1]) <= TOL_PRINT, (name, max(group), bound)


def test_pipeline_idle_view_cache_replays_the_same_night(pipeline: dict[str, object]) -> None:
    """The cached redraw draws the night the uncached pass draws.

    For every one of the frames the mirror replays, the cached pass and the uncached
    reference pass at the same look direction must draw the same number of stars, agree
    on every visible flag and every grey with no mismatch at all, and put every edge of
    every rectangle within the 0.05 px the ticket allows -- the harness turns each of
    those three into a check of its own, so a merely close cache fails it.  The cache
    holds one slot per kept star, which is the above-horizon count the same run reports.
    """
    values = pipeline["values"]

    assert int(values["cache_kept"]) == int(values["visible"]), (
        values["cache_kept"],
        values["visible"],
    )
    for phase in CACHE_PHASES:
        cached = int(values[f"{phase}_cached_drawn"])
        uncached = int(values[f"{phase}_uncached_drawn"])
        assert cached > 0 and cached == uncached, (phase, cached, uncached)
        assert int(values[f"{phase}_mismatches"]) == 0, phase
        for coordinate in ("max_dx", "max_dy"):
            deviation = float(values[f"{phase}_{coordinate}"])
            assert 0.0 <= deviation <= CACHE_TOLERANCE_PX, (phase, coordinate, deviation)


def test_pipeline_idle_view_cache_rebuilds_only_when_the_view_moved(
    pipeline: dict[str, object],
) -> None:
    """The cache is a look-direction cache, not a frame counter.

    The frame whose stick sat in its deadzone rebuilds nothing and reuses once, and the
    rectangles it draws are bit-identical to the ones the frame that built the cache drew
    (`cache_reuse_identical`).  A stick push, a look direction wrapped past 360 degrees
    and a look direction clamped at 90 degrees each rebuild in the frame they move the
    view, while a frame still pushing against the 90 degree clamp -- a delta that changes
    no field of the view once the clamp has taken it -- reuses.  Over the six frames that
    is four rebuilds and two reuses, with the run ending at azimuth 180 + 3 + 356 - 360 =
    179 degrees and altitude clamped to 90.
    """
    values = pipeline["values"]

    assert int(values["cache_idle_rebuilds"]) == 0, values["cache_idle_rebuilds"]
    assert int(values["cache_idle_reuses"]) == 1, values["cache_idle_reuses"]
    assert int(values["cache_reuse_identical"]) == 1, values["cache_reuse_identical"]
    assert int(values["cache_push_rebuilds"]) == 1, values["cache_push_rebuilds"]
    assert int(values["cache_wrap_rebuilds"]) == 1, values["cache_wrap_rebuilds"]
    assert int(values["cache_clamp_rebuilds"]) == 1, values["cache_clamp_rebuilds"]
    assert int(values["cache_pin_reuses"]) == 1, values["cache_pin_reuses"]
    assert int(values["cache_rebuilds"]) == 4, values["cache_rebuilds"]
    assert int(values["cache_reuses"]) == 2, values["cache_reuses"]
    assert abs(float(values["cache_az_deg"]) - 179.0) <= TOL_PRINT, values["cache_az_deg"]
    assert abs(float(values["cache_alt_deg"]) - 90.0) <= TOL_PRINT, values["cache_alt_deg"]


def test_pipeline_projection_paths_agree_over_the_packed_catalog(
    pipeline: dict[str, object],
) -> None:
    """The ticket's tolerance measured on the catalog bytes rather than on hand-picked
    cases: at the opening view and at the pushed, wrapped and clamped look directions, every
    kept star gets the same star_screen from the startup unit vector through the frame basis
    as from starfield_project -- the same visible flag and the same point size, with |dx| <=
    0.05 px and |dy| <= 0.05 px -- so the drawn and visible counts the rest of this gate
    asserts on are counts both paths report.

    The pass also counts the stars whose forward component against the look direction is not
    positive, which both paths must report invisible with x and y exactly 0: the new path
    stopped on the sign of one dot product instead of dividing by a component whose tangent
    plane has no answer.  A look direction clamped at the zenith has none of them -- every
    kept star is above the horizon and so within 90 degrees of straight up -- so the cull is
    asserted on each of the three look directions that have some, and on the total.

    Each phase's witness rows name the forward-cull witness: the culled star deepest behind
    the tangent plane, whose forward component a cull that never ran could least afford to
    leave zeroed -- dividing by a component at the cull band moves the star the furthest.
    A phase that culls nothing reports index -1 -- the zenith -- and a phase that culls
    names a kept star at or below the forward-component cull band.
    """
    values = pipeline["values"]
    kept = int(values["cache_kept"])
    total_cases = 0
    total_culled = 0

    for phase in PAIR_PHASES:
        cases = int(values[f"{phase}_cases"])
        old_drawn = int(values[f"{phase}_old_drawn"])
        new_drawn = int(values[f"{phase}_new_drawn"])
        culled = int(values[f"{phase}_culled"])
        witness_index = int(values[f"{phase}_witness_index"])
        witness_forward = float(values[f"{phase}_witness_forward"])
        assert cases == kept, (phase, cases, kept)
        assert int(values[f"{phase}_mismatches"]) == 0, phase
        assert 0 < old_drawn == new_drawn <= cases, (phase, old_drawn, new_drawn, cases)
        assert 0 <= culled < cases, (phase, culled, cases)
        if phase in PAIR_CULLED_PHASES:
            assert culled > 0, (phase, culled)
        assert (witness_index >= 0) == (culled > 0), (phase, witness_index, culled)
        if culled > 0:
            assert 0 <= witness_index < kept, (phase, witness_index, kept)
            assert witness_forward <= CULL_FORWARD_EPSILON, (phase, witness_forward)
        else:
            assert witness_index == -1, (phase, witness_index)
        for coordinate in ("max_dx", "max_dy"):
            deviation = float(values[f"{phase}_{coordinate}"])
            assert 0.0 <= deviation <= CACHE_TOLERANCE_PX, (phase, coordinate, deviation)
        total_cases += cases
        total_culled += culled

    assert int(values["pair_cases"]) == total_cases == len(PAIR_PHASES) * kept, values["pair_cases"]
    assert int(values["pair_mismatches"]) == 0, values["pair_mismatches"]
    assert int(values["pair_culled"]) == total_culled > 0, values["pair_culled"]
    for coordinate in ("max_dx", "max_dy"):
        deviation = float(values[f"pair_{coordinate}"])
        assert 0.0 <= deviation <= CACHE_TOLERANCE_PX, (coordinate, deviation)

    assert int(values["pair_open_old_drawn"]) == int(values["drawn"]), (
        values["pair_open_old_drawn"],
        values["drawn"],
    )
    assert int(values["pair_open_new_drawn"]) == int(values["drawn"]), (
        values["pair_open_new_drawn"],
        values["drawn"],
    )


STAR_COLOUR_MAIN_C = ROOT / "tests" / "c" / "star_colour_main.c"
ROM_MAIN_C = ROOT / "rom" / "main.c"
COLOUR_BUILD_DIR = ROOT / "build" / "c" / "star_colour"
SCENE_REFERENCES = tuple(
    ROOT / "tests" / "references" / f"scene{scene}.png" for scene in range(4)
)

# The harness prints one `sc row ...` line per packed record, one `sc check PASS|FAIL
# <name>` line per invariant it states, and a final `result PASS|FAIL`.
ROW_RE = re.compile(
    r"^sc row rec=(?P<rec>\d+) vmag=(?P<vmag>\S+) bv=(?P<bv>\S+) size=(?P<size>\S+) "
    r"grey=(?P<grey>\d+) before=(?P<bred>\d+),(?P<bgre>\d+),(?P<bblu>\d+) "
    r"after=(?P<ared>\d+),(?P<agre>\d+),(?P<ablu>\d+) "
    r"disc=(?P<disc>\d+) strips=(?P<strips>\d+) lit=(?P<lit>\d+) "
    r"repaired=(?P<repaired>\d+)$",
    re.MULTILINE,
)
COLOUR_CHECK_RE = re.compile(
    r"^sc check (?P<state>PASS|FAIL) (?P<name>\S+)(?: (?P<detail>.*))?$", re.MULTILINE
)

# Every check tests/c/star_colour_main.c must state and pass: a check that disappears is
# a gate failure, not a passing run.  These are the catalog-wide invariants the folded
# colour rules are about -- among them the disc-versus-single-rectangle shape split of
# draw_stars and the tint reaching both hue classes, held per record over the whole
# catalog.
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


def _source(path: Path) -> str:
    text = path.read_text(encoding="utf-8")
    assert text, path
    return text


def _define(text: str, name: str) -> str:
    """The literal on a `#define NAME <literal>` line of a C source."""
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


def _harness_float_define(harness: str, name: str) -> float:
    """A float32 constant of the colour harness, written either as a #define or as a
    file-scope `static const float`, which is how the harness restates the size band of
    src/render/starfield.c."""
    match = re.search(rf"^static const float {re.escape(name)} = (\S+);", harness, re.MULTILINE)
    if match is not None:
        return _float_literal(match.group(1))
    return _float_define(harness, name)


def _grey_bucket(grey: int, grey_min: int, grey_max: int) -> int:
    return max(0, min(grey_max - grey_min, grey - grey_min))


def _ordered_rows(rows: list[dict[str, object]]) -> list[dict[str, object]]:
    """The array rom/main.c's draw_luma_order hands the pass: grey buckets from the top
    down, catalog order inside a bucket, rebuilt from the rows' own greys."""
    grey_min = _int_define(_source(ROM_MAIN_C), "STARS_GREY_MIN")
    grey_max = _int_define(_source(ROM_MAIN_C), "STARS_GREY_MAX")
    buckets = grey_max - grey_min + 1
    counts = [0] * buckets
    for row in rows:
        counts[_grey_bucket(int(row["grey"]), grey_min, grey_max)] += 1  # type: ignore[arg-type]
    cursors = [0] * buckets
    running = 0
    for slot in range(buckets - 1, -1, -1):
        cursors[slot] = running
        running += counts[slot]
    ordered: list[dict[str, object]] = [None] * len(rows)  # type: ignore[list-item]
    for row in rows:
        bucket = _grey_bucket(int(row["grey"]), grey_min, grey_max)  # type: ignore[arg-type]
        slot = cursors[bucket]
        cursors[bucket] += 1
        ordered[slot] = row
    assert all(entry is not None for entry in ordered), ordered
    return ordered


def _colour_rows(stdout: str) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for match in ROW_RE.finditer(stdout):
        bv = match["bv"]
        rows.append(
            {
                "rec": int(match["rec"]),
                "vmag": float(match["vmag"]),
                "bv": None if bv == "nan" else float(bv),
                "size": float(match["size"]),
                "grey": int(match["grey"]),
                "before": (int(match["bred"]), int(match["bgre"]), int(match["bblu"])),
                "after": (int(match["ared"]), int(match["agre"]), int(match["ablu"])),
                "disc": int(match["disc"]),
                "strips": int(match["strips"]),
                "lit": int(match["lit"]),
                "repaired": int(match["repaired"]),
            }
        )
    return rows


def _colour_checks(stdout: str) -> dict[str, str]:
    return {match["name"]: match["state"] for match in COLOUR_CHECK_RE.finditer(stdout)}


def _failed_colour_checks(stdout: str) -> str:
    return "\n".join(
        f"FAIL {match['name']} {match['detail'] or ''}"
        for match in COLOUR_CHECK_RE.finditer(stdout)
        if match["state"] == "FAIL"
    )


@pytest.fixture(scope="session")
def colour(tmp_path_factory: pytest.TempPathFactory) -> dict[str, object]:
    """Build tests/c/star_colour_main.c once per session into build/c/star_colour/ and
    run it over the staged packed catalog.

    The units are the same src/ translation units the pipeline link reaches -- the sky
    core plus src/render/starfield.c -- with the same flags, so the folded checks measure
    the same C code the console render layer is made of.  Staging through pack_catalog
    keeps this independent of `make rom`, as the pipeline fixture is: this is the one
    full-catalog pass the deleted gate performed, folded here rather than duplicated.
    """
    COLOUR_BUILD_DIR.mkdir(parents=True, exist_ok=True)
    stage = tmp_path_factory.mktemp("colour_stage")
    packed = _stage_catalog(stage)
    catalog = stage / "stars.bin"
    assert catalog.is_file(), catalog
    objects = [
        _compile(COLOUR_BUILD_DIR, source)
        for source in (*SKY_LINK_SRCS, STARFIELD_C, STAR_COLOUR_MAIN_C)
    ]
    executable = COLOUR_BUILD_DIR / "star_colour_main"
    link = subprocess.run(
        [_compiler(), *HOST_CFLAGS, "-o", str(executable), *[str(o) for o in objects], "-lm"],
        capture_output=True, text=True, check=False,
    )
    assert link.returncode == 0, f"linking the colour harness failed:\n{link.stderr}"
    run = _run(executable, catalog)
    assert run.returncode == 0, (
        f"the colour harness failed with exit {run.returncode}:\n"
        f"{_failed_colour_checks(run.stdout)}\n{run.stdout[-4000:]}"
    )
    assert not run.stderr.strip(), f"the colour harness writes stderr:\n{run.stderr}"
    rows = _colour_rows(run.stdout)
    assert rows, f"the colour harness printed no record rows:\n{run.stdout[-2000:]}"
    record_count = len(pack.unpack_catalog(packed))
    assert len(rows) == record_count, (
        f"the harness printed {len(rows)} rows for the packer's {record_count} records"
    )
    return {"stdout": run.stdout, "rows": rows, "checks": _colour_checks(run.stdout)}


def test_the_colour_harness_states_every_catalog_check_and_passes_it(
    colour: dict[str, object],
) -> None:
    """tests/c/star_colour_main.c states each catalog-wide invariant the N64P-10 colour
    rules are about -- among them the disc-versus-single-rectangle shape split of
    draw_stars, the tint reaching both hue classes, the luma order and the clamp budgets
    -- over every packed record, and every one of them holds: a check that disappears or
    fails is a gate failure, not a passing run."""
    checks: dict[str, str] = colour["checks"]  # type: ignore[assignment]
    stdout: str = colour["stdout"]  # type: ignore[assignment]
    missing = [name for name in REQUIRED_CHECKS if name not in checks]
    assert not missing, f"the colour harness states no check for: {missing}"
    failed = sorted(name for name, state in checks.items() if state != "PASS")
    assert not failed, (
        "the colour harness failed its own checks:\n" + _failed_colour_checks(stdout)
    )
    assert len(checks) == len(REQUIRED_CHECKS), (
        f"the harness states {sorted(checks)} instead of the {len(REQUIRED_CHECKS)} "
        "catalog invariants this gate requires"
    )
    assert stdout.rstrip().endswith("result PASS"), stdout[-400:]


def test_every_packed_record_is_tinted_as_the_double_reference_says(
    colour: dict[str, object],
) -> None:
    """All packed records, not chosen cases: the channels starfield_bv_to_rgb wrote from
    each record's own B-V and grey match the double reference of
    tests/test_render_harness_c.py -- the same reference the render gate holds those
    channels against, imported rather than copied.

    Tolerance: TINT_BYTE_TOL = 1 byte per channel, the float32/double rounding band the
    render gate states for the same pair.
    """
    rows: list[dict[str, object]] = colour["rows"]  # type: ignore[assignment]
    worst = 0
    worst_row: dict[str, object] | None = None
    for row in rows:
        bv = float("nan") if row["bv"] is None else float(row["bv"])  # type: ignore[arg-type]
        want = _tint_reference(bv, float(row["grey"]))  # type: ignore[arg-type]
        diff = _byte_diff(want, row["before"])  # type: ignore[arg-type]
        if diff > worst:
            worst, worst_row = diff, row
    assert worst <= TINT_BYTE_TOL, (
        f"the widest channel gap against the double reference is {worst} bytes on {worst_row}"
    )


def test_the_luma_order_pass_is_the_double_pass_on_the_same_array(
    colour: dict[str, object],
) -> None:
    """Replaying starfield_luma_order_pass in double over the array the ROM's counting
    sort builds gives the channels the harness reports, record for record, and repairs the
    same records: the ordering guard over the shipped catalog is the pass the starfield
    gate's own reference performs, not a second rule.

    Tolerance: LUMA_ORDER_BYTE_TOL = 1 byte per channel, the band the starfield gate
    states for the same pair.
    """
    rows: list[dict[str, object]] = colour["rows"]  # type: ignore[assignment]
    ordered = _ordered_rows(rows)
    want = _luma_order_reference(ordered)
    worst = 0
    worst_row: dict[str, object] | None = None
    for row, triple in zip(ordered, want, strict=True):
        diff = _byte_diff(triple, row["after"])  # type: ignore[arg-type]
        if diff > worst:
            worst, worst_row = diff, row
    assert worst <= LUMA_ORDER_BYTE_TOL, (
        f"the widest gap between the C pass and the double pass is {worst} bytes on {worst_row}"
    )
    moved_by_reference = sum(
        1 for row, triple in zip(ordered, want, strict=True) if triple != row["before"]
    )
    moved_by_c = sum(1 for row in rows if int(row["repaired"]))  # type: ignore[union-attr]
    assert moved_by_reference == moved_by_c, (
        f"the double pass moves {moved_by_reference} records of the array and the C pass "
        f"moves {moved_by_c}"
    )


def test_the_colour_harness_restates_the_rom_and_layer_constants() -> None:
    """Every number the mirror restates is the number of the layer it mirrors, so the
    folded checks measure the ROM's own rules rather than a second copy of them: the grey
    ramp and the disc constants of rom/main.c, the size band of src/render/starfield.c,
    the packed format of tools/pack_catalog.py, and the screen, hue margins and lit floor
    tools/check_screenshot.py measures the shipped pictures on.  A drift here would leave
    the rows above measuring rules the ROM does not run, which nothing else can see."""
    harness = _source(STAR_COLOUR_MAIN_C)
    rom = _source(ROM_MAIN_C)
    starfield = _source(STARFIELD_C)

    assert _int_define(harness, "SC_GREY_MIN") == _int_define(rom, "STARS_GREY_MIN")
    assert _int_define(harness, "SC_GREY_MAX") == _int_define(rom, "STARS_GREY_MAX")
    assert _float_define(harness, "SC_DISC_MIN_SIZE") == _float_define(rom, "STARS_DISC_MIN_SIZE")
    assert _int_define(harness, "SC_DISC_DIAMETER_MIN") == _int_define(
        rom, "STARS_DISC_DIAMETER_MIN"
    )
    assert _int_define(harness, "SC_DISC_DIAMETER_MAX") == _int_define(
        rom, "STARS_DISC_DIAMETER_MAX"
    )
    assert _int_define(harness, "SC_DISC_ROW_HEIGHT") == _int_define(rom, "STARS_DISC_ROW_HEIGHT")
    assert _int_define(harness, "SC_DISC_MAX_ROWS") == _int_define(rom, "STARS_DISC_MAX_ROWS")
    assert _int_define(harness, "SC_MAX_RECORDS") == _int_define(rom, "STARS_MAX_RECORDS")

    assert _harness_float_define(harness, "SC_SIZE_MIN") == _float_define(
        starfield, "STARFIELD_SIZE_MIN"
    )
    assert _harness_float_define(harness, "SC_SIZE_MAX") == _float_define(
        starfield, "STARFIELD_SIZE_MAX"
    )

    assert _define(harness, "SC_MAGIC") == '"N64P"'
    assert _int_define(harness, "SC_FORMAT_VERSION") == pack.FORMAT_VERSION
    assert _int_define(harness, "SC_RECORD_BYTES") == pack.RECORD_SIZE
    assert _int_define(harness, "SC_HEADER_BYTES") == pack.HEADER_SIZE

    assert _harness_float_define(harness, "SC_SCREEN_WIDTH") == float(checker.PICTURE_WIDTH)
    assert _harness_float_define(harness, "SC_SCREEN_HEIGHT") == float(checker.PICTURE_HEIGHT)
    assert _int_define(harness, "SC_HUE_MARGIN") == checker.BLUEWHITE_BLUE_OVER_RED_MARGIN
    assert _int_define(harness, "SC_HUE_MARGIN") == checker.ORANGERED_RED_OVER_BLUE_MARGIN
    assert _int_define(harness, "SC_LIT_LUMA_MIN") == checker.LIT_LUMINANCE_MIN

    budget = _float_define(harness, "SC_CLAMP_LUMA_BUDGET")
    assert 10.0 <= budget < 100.0, budget


def test_the_shipped_scene_captures_clear_the_hue_minima() -> None:
    """The hue-count acceptance on the pictures the ROM ships, not on a re-render: every
    committed scene capture, through tools/check_screenshot.py's own decode and
    classify_pixels, clears the blue-white and orange-red pixel minima the checker gates a
    screenshot on -- the global minima, or scene 3's horizon profile, whose altitude-2 view
    shows only part of the sky.  The lit pixels behind those counts are the drawn dots:
    the discs and single rectangles the harness's shape checks split the catalog into,
    record by record."""
    for scene, path in enumerate(SCENE_REFERENCES):
        result = checker.check_image(path, scene=scene)
        min_bluewhite, min_orangered = (
            checker.SCENE_PROFILES.get(scene)
            or (checker.MIN_BLUEWHITE_PIXELS, checker.MIN_ORANGERED_PIXELS)
        )
        assert result.passed, (
            f"{path.name} fails the checker's rules: {checker.summarise(result)}; failed: "
            f"{[rule.name for rule in result.rules if not rule.passed]}"
        )
        assert result.counts.bluewhite_pixels >= min_bluewhite, (
            f"{path.name} draws {result.counts.bluewhite_pixels} blue-white pixels, under "
            f"the {min_bluewhite} minimum"
        )
        assert result.counts.orangered_pixels >= min_orangered, (
            f"{path.name} draws {result.counts.orangered_pixels} orange-red pixels, under "
            f"the {min_orangered} minimum"
        )
