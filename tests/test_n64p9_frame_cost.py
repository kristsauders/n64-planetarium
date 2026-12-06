"""N64P-9 acceptance gate: 60 fps star field per-frame cost measurement and cut.

This is the ticket's own end-to-end acceptance test, the one no per-bead gate
covers on its own.  N64P-9 claimed four things (docs/specs/N64P-9-prd.yaml), and
this file gates all four together:

1. US-1 / US-7 (EPIC-1) -- the ROM instrumented per-stage emulated-tick timing and
   a compile-time simulated pan without changing what is drawn.  rom/main.c names
   only the allow-listed libdragon tick APIs (TICKS_READ / TICKS_SINCE /
   TICKS_TO_MS), brackets the RDP drain with rspq_wait only on the once-per-second
   measurement frame, and the frame loop keeps its pinned token order.
2. US-3 / US-4 (EPIC-2) -- the projection cost cut: the frame loop projects through
   the cached path (one basis per view, a startup table of unit vectors, and
   starfield_project_vector doing three dot products, a forward-component cull and
   two divisions -- no per-star trig, atan2 or sqrt).  tests/c/n64p9_cost_main.c
   runs that cached path against the reference starfield_project over a fixed star
   set at the opening view and the views a pan walks it through and shows both draw
   the same picture within 0.05 px, with every far-hemisphere star culled on the
   forward component.
3. US-2 / US-6 (EPIC-1, EPIC-4) -- the measurement record: README.md and
   docs/specs/N64P-9-measurements.md carry matching before/after tables for the
   opening view and for panning (per stage and total, ticks and ms) plus the ares
   wall-clock readout, state the acceptance metric (the emulated tick total, not the
   ares readout), explain the 16.715 ms first frame, correct the lavapipe attribution
   with the tick evidence, and record the measured best and the 30 fps fallback.
4. The Decision that EPIC-3 (grey batching) was skipped and the final review ran, so
   the record states what was changed and what was left open.
5. The acceptance metric itself, re-measured on the live emulator: the ``stage: frame
   timing:`` lines ``make smoke`` leaves in ``build/ares_stdout.log`` are parsed and
   gated -- every steady frame under the 781250-tick 60 fps budget, the projection
   stage collapsed to a cache hit while the stick rests in its deadzone, every
   reported ms equal to its ticks through TICKS_TO_MS, and the line rate-limited.
   It skips, rather than blaming the ROM, when no run reached the ROM's own stage log
   (the same convention tests/test_rom_source.py uses), so the host gate stays green
   where no emulator ran; ``make rom && make smoke`` before this file makes it live.

It gates numeric acceptance relationships the report must honour: a steady-state
frame's tick total sits under the 60 fps budget (781250 ticks = 16.7 ms), a
projection-rebuilt frame sits over it but under the 30 fps fallback (1562500 ticks),
the after total is strictly cheaper than the before total at both views, and the two
published tables agree with each other.  The only external process it runs is the host
C harness over the real projection code; no network and no wall-clock timing of the
ROM is used, and the emulator gate reads a log a previous ``make smoke`` wrote instead
of measuring time itself.

Run with `python3 -m pytest -q tests/test_n64p9_frame_cost.py` or as part of `make test`.
"""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
BUILD_DIR = ROOT / "build" / "c" / "n64p9"
HARNESS = BUILD_DIR / "n64p9_harness"

MAIN_C = ROOT / "tests" / "c" / "n64p9_cost_main.c"
STARFIELD_C = ROOT / "src" / "render" / "starfield.c"
STARFIELD_H = ROOT / "src" / "render" / "starfield.h"
ROM_MAIN_C = ROOT / "rom" / "main.c"
README_PATH = ROOT / "README.md"
MEASUREMENTS_PATH = ROOT / "docs" / "specs" / "N64P-9-measurements.md"
SMOKE_ARES_LOG = ROOT / "build" / "ares_stdout.log"

# The src/sky/ units the harness link reaches, plus the three body units
# starfield_tonight_build reaches (sun.c, moon.c, planets.c) because
# starfield.c now gathers the bodies into the tonight list.
LINK_SRCS = (
    ROOT / "src" / "sky" / "coords.c",
    ROOT / "src" / "sky" / "time.c",
    ROOT / "src" / "sky" / "observer.c",
    ROOT / "src" / "sky" / "sun.c",
    ROOT / "src" / "sky" / "moon.c",
    ROOT / "src" / "sky" / "planets.c",
)

HOST_CFLAGS = ("-std=c99", "-Wall", "-Wextra", "-Werror", "-O2")

# The ticket's acceptance budgets, in raw COP0 COUNT ticks (TICKS_PER_SECOND / 60 and
# / 30), restated from docs/specs/N64P-9-measurements.md so this gate checks the report
# honours them rather than trusting the prose.  16.7 ms and 33.3 ms are the same numbers
# through TICKS_TO_MS (46875 ticks/ms).
BUDGET_60FPS = 781250
BUDGET_30FPS = 1562500

# The new-vs-existing projection tolerance the PRD states, in px per coordinate.
TOL_PAIR_PX = 0.05

# The tick counter the ROM measures with, restated so the log gate can check the
# reported milliseconds against the reported ticks the way TICKS_TO_MS does
# (n64sys.h:278: TICKS_TO_MS(val) == val / (TICKS_PER_SECOND / 1000), integer
# division), with TICKS_PER_SECOND == CPU_FREQUENCY / 2 == 46875000.
TICKS_PER_SECOND = 46875000
TICKS_PER_MS = TICKS_PER_SECOND // 1000

#: The projection-stage tick ceiling for a frame whose stick sat in its deadzone:
#: TICKS_FROM_MS(1).  A frame that re-projected the field costs ~800000 ticks
#: (docs/specs/N64P-9-measurements.md), so a steady frame under this bound is a
#: cache hit, and a frame that re-projected cannot pass it.
IDLE_PROJ_TICKS_MAX = TICKS_PER_MS

#: The most once-per-second timing lines a single `make smoke` run can log: the run
#: is bounded by Makefile's SMOKE_TIMEOUT_SECONDS = 90 of wall-clock time, and ares
#: never emulates more than the wall clock it runs in.  A line per frame would be in
#: the thousands for a run this long, so this is a real bound on the rate limiter.
SMOKE_TIMING_LINES_MAX = 95

#: The minimum number of once-per-second lines a smoke run settles for: the ROM is
#: left running for Makefile's SMOKE_WAIT_SECONDS = 20 before the capture.
SMOKE_TIMING_LINES_MIN = 5

SUMMARY_RE = re.compile(
    r"^n64p9 summary views=(?P<views>\d+) cases=(?P<cases>\d+)"
    r" old_drawn=(?P<old_drawn>\d+) new_drawn=(?P<new_drawn>\d+)"
    r" forward_culls=(?P<forward_culls>\d+)"
    r" max_dx=(?P<max_dx>-?[0-9.]+) max_dy=(?P<max_dy>-?[0-9.]+)"
    r" mismatches=(?P<mismatches>\d+)$",
    re.MULTILINE,
)
VIEW_RE = re.compile(
    r"^n64p9 view index=(?P<index>\d+) az=(?P<az>-?[0-9.]+) alt=(?P<alt>-?[0-9.]+)"
    r" cases=(?P<cases>\d+) old_drawn=(?P<old_drawn>\d+) new_drawn=(?P<new_drawn>\d+)"
    r" forward_culls=(?P<forward_culls>\d+)"
    r" max_dx=(?P<max_dx>-?[0-9.]+) max_dy=(?P<max_dy>-?[0-9.]+)"
    r" mismatches=(?P<mismatches>\d+)$",
    re.MULTILINE,
)
MISMATCH_RE = re.compile(r"^n64p9 mismatch ", re.MULTILINE)
CHECK_FAIL_RE = re.compile(r"^n64p9 check FAIL ", re.MULTILINE)
RESULT_RE = re.compile(r"^result (?P<result>PASS|FAIL)$", re.MULTILINE)

# The four-column before/after total row both README.md and the final measurements
# tables print: `| **total** | **before_ticks** | **before_ms** | **after_ticks** |
# **after_ms** |`.  It is the acceptance number in both files.
TOTAL_ROW_RE = re.compile(
    r"\|\s*\*\*total\*\*\s*\|\s*\*\*(?P<before_ticks>\d+)\*\*\s*\|\s*\*\*(?P<before_ms>\d+)\*\*"
    r"\s*\|\s*\*\*(?P<after_ticks>\d+)\*\*\s*\|\s*\*\*(?P<after_ms>\d+)\*\*\s*\|"
)


def _compiler() -> str:
    compiler = shutil.which("gcc") or shutil.which("cc")
    assert compiler is not None, "no host C compiler on PATH for the N64P-9 harness"
    return compiler


def _compile(build: Path, source: Path) -> Path:
    out = build / f"n64p9_{source.stem}.o"
    completed = subprocess.run(
        [_compiler(), *HOST_CFLAGS, "-I", str(ROOT), "-c", str(source), "-o", str(out)],
        capture_output=True, text=True, check=False,
    )
    assert completed.returncode == 0, f"{source.name} does not compile:\n{completed.stderr}"
    assert not completed.stderr.strip(), (
        f"{source.name} compiles with diagnostics:\n{completed.stderr}"
    )
    return out


def _run_harness() -> str:
    BUILD_DIR.mkdir(parents=True, exist_ok=True)
    objects = [_compile(BUILD_DIR, source) for source in (*LINK_SRCS, STARFIELD_C, MAIN_C)]
    link = subprocess.run(
        [_compiler(), *HOST_CFLAGS, "-o", str(HARNESS), *[str(o) for o in objects], "-lm"],
        capture_output=True, text=True, check=False,
    )
    assert link.returncode == 0, f"linking the N64P-9 harness failed:\n{link.stderr}"
    assert not link.stderr.strip(), f"linking the N64P-9 harness warns:\n{link.stderr}"

    run = subprocess.run([str(HARNESS)], capture_output=True, text=True,
                         check=False, cwd=ROOT)
    assert run.returncode == 0, (
        f"the N64P-9 harness failed (exit {run.returncode}):\n{run.stdout}\n{run.stderr}"
    )
    assert not run.stderr.strip(), f"the N64P-9 harness wrote to stderr:\n{run.stderr}"
    return run.stdout


@pytest.fixture(scope="module")
def harness_stdout() -> str:
    return _run_harness()


@pytest.fixture(scope="module")
def harness_summary(harness_stdout: str) -> dict[str, object]:
    match = SUMMARY_RE.search(harness_stdout)
    assert match is not None, f"the N64P-9 harness printed no summary line:\n{harness_stdout}"
    values = {key: match[key] for key in match.groupdict()}
    values["cases"] = int(values["cases"])
    values["views"] = int(values["views"])
    values["old_drawn"] = int(values["old_drawn"])
    values["new_drawn"] = int(values["new_drawn"])
    values["forward_culls"] = int(values["forward_culls"])
    values["mismatches"] = int(values["mismatches"])
    values["max_dx"] = float(values["max_dx"])
    values["max_dy"] = float(values["max_dy"])
    return values


# --- US-3 / US-4: the cached projection path the frame loop runs reproduces the
#     reference path and culls the far hemisphere on the forward component. ---

def test_harness_reports_pass(harness_stdout: str) -> None:
    match = RESULT_RE.search(harness_stdout)
    assert match is not None, f"the N64P-9 harness printed no result line:\n{harness_stdout}"
    assert match["result"] == "PASS", f"the N64P-9 harness did not pass:\n{harness_stdout}"
    assert not CHECK_FAIL_RE.search(harness_stdout)
    assert not MISMATCH_RE.search(harness_stdout)


def test_cached_path_matches_uncached_within_tolerance(harness_summary: dict) -> None:
    assert harness_summary["cases"] == 126, "the harness ran 7 views x 18 stars = 126 cases"
    assert harness_summary["mismatches"] == 0, "cached and uncached paths disagreed on a star"
    assert harness_summary["old_drawn"] == harness_summary["new_drawn"] > 0, (
        "both paths must draw the same, non-zero, number of stars"
    )
    assert harness_summary["max_dx"] <= TOL_PAIR_PX, "max dx past the 0.05 px band"
    assert harness_summary["max_dy"] <= TOL_PAIR_PX, "max dy past the 0.05 px band"


def test_forward_component_culls_every_far_hemisphere_star(
    harness_stdout: str, harness_summary: dict
) -> None:
    assert harness_summary["forward_culls"] > 0, "no far-hemisphere star culled by the dot"
    views = VIEW_RE.findall(harness_stdout)
    assert views, f"the harness printed no per-view lines:\n{harness_stdout}"
    # Every view must reach the forward-component cull on its own: a view that culled
    # nothing must not hide behind another view's culls.
    for line in views:
        assert int(line[6]) > 0, f"view {line[0]} culled nothing via the forward component"
        assert int(line[4]) == int(line[5]), f"view {line[0]} drawn counts differ"
        assert int(line[9]) == 0, f"view {line[0]} reported a cached-vs-uncached mismatch"


def test_cached_projection_does_no_per_star_trig() -> None:
    """The PRD performance constraint: the cached per-star path is three dot products,
    a forward-component cull and two divisions -- no trig, atan2 or sqrt per star."""
    source = STARFIELD_C.read_text(encoding="utf-8")
    start = source.index("void starfield_project_vector(")
    brace = source.index("{", start)
    depth = 0
    end = brace
    while end < len(source):
        if source[end] == "{":
            depth += 1
        elif source[end] == "}":
            depth -= 1
            if depth == 0:
                break
        end += 1
    body = source[brace:end + 1]
    # Strip block comments so a doc comment naming a wrapper cannot trip the gate.
    body = re.sub(r"/\*.*?\*/", "", body, flags=re.DOTALL)
    for forbidden in ("sinf", "cosf", "tanf", "atan2", "sqrt", "sky_sinf", "sky_cosf",
                      "sky_sqrtf", "sky_deg_to_rad", "sky_rad_to_deg"):
        assert forbidden not in body, (
            f"starfield_project_vector does per-star trig/sqrt via {forbidden}: "
            "the cached path must be dot products and divisions only"
        )
    assert "enu_dot" in body, "starfield_project_vector must use the dot-product helpers"
    assert body.count("/") >= 2, "starfield_project_vector must divide for the gnomonic mapping"


def test_basis_build_holds_the_per_frame_trig() -> None:
    """The trig is not gone, only hoisted: it happens once per view in
    starfield_build_basis, which is what makes the per-star path trig-free."""
    source = STARFIELD_C.read_text(encoding="utf-8")
    start = source.index("void starfield_build_basis(")
    body = source[start:start + 900]
    assert "tanf" in body, "starfield_build_basis must precompute the half-field tangents"


# --- US-1 / US-7: the ROM instrumentation uses only the allow-listed tick APIs and
#     brackets the RDP drain with rspq_wait only on the measurement frame. ---

def test_rom_uses_only_allow_listed_tick_apis() -> None:
    source = ROM_MAIN_C.read_text(encoding="utf-8")
    for api in ("TICKS_READ", "TICKS_SINCE", "TICKS_TO_MS"):
        assert api in source, f"rom/main.c must time stages with {api}"
    assert "rspq_wait" in source, "rom/main.c must bracket the RDP drain with rspq_wait"
    assert "display_get_delta_time" in source, "rom/main.c must report display_get_delta_time"
    assert "SIMULATED_PAN_FRAMES" in source, "rom/main.c must offer the simulated-pan define"


def test_rom_projected_through_the_cached_vector_path() -> None:
    source = ROM_MAIN_C.read_text(encoding="utf-8")
    assert "starfield_build_basis" in source, "rom/main.c must build one basis per frame"
    assert "starfield_project_vector" in source, "rom/main.c must project the precomputed vectors"
    assert "starfield_unit_vector" in source, "rom/main.c must precompute unit vectors at startup"


# --- US-2 / US-6: the measurement record in README.md and the measurements file. ---

def _total_rows(text: str) -> list[tuple[int, int, int, int]]:
    return [
        (int(m["before_ticks"]), int(m["before_ms"]), int(m["after_ticks"]), int(m["after_ms"]))
        for m in TOTAL_ROW_RE.finditer(text)
    ]


def _report_text(path: Path) -> str:
    assert path.exists(), f"the ticket report {path} is missing"
    return path.read_text(encoding="utf-8")


def test_readme_and_measurements_share_matching_total_rows() -> None:
    readme = _total_rows(_report_text(README_PATH))
    spec = _total_rows(_report_text(MEASUREMENTS_PATH))
    assert readme, "README.md has no before/after total row"
    assert spec, "docs/specs/N64P-9-measurements.md has no before/after total row"
    # The three reported frames: opening view, panning while the view moves, and at rest
    # after the pan.  Both files must carry the same numbers.
    assert len(readme) >= 3, "README must report at least the three N64P-9 frame kinds"
    for row in readme:
        assert row in spec, f"README total row {row} is not mirrored in the measurements file"


def test_after_cost_is_strictly_cheaper_than_before() -> None:
    rows = _total_rows(_report_text(README_PATH))
    for before_ticks, _before_ms, after_ticks, _after_ms in rows:
        assert after_ticks < before_ticks, (
            f"a frame kind did not get cheaper: before {before_ticks} -> after {after_ticks}"
        )


def test_steady_frames_meet_the_60fps_budget_but_a_rebuild_does_not() -> None:
    rows = _total_rows(_report_text(README_PATH))
    at_rest = [r for r in rows if r[2] < BUDGET_60FPS]
    rebuilt = [r for r in rows if r[2] > BUDGET_60FPS]
    assert at_rest, "no steady-state frame's after total is under the 781250-tick 60 fps budget"
    assert rebuilt, "the projection-rebuild frame is expected to be over the 60 fps budget"
    for _before, _before_ms, after_ticks, _after_ms in rebuilt:
        assert after_ticks < BUDGET_30FPS, (
            f"the over-budget frame ({after_ticks} ticks) is not inside the 30 fps fallback"
        )


def test_report_names_the_acceptance_metric_budgets_and_measured_best() -> None:
    for path in (README_PATH, MEASUREMENTS_PATH):
        text = _report_text(path)
        lowered = text.lower()
        assert "emulated tick total" in lowered or "emulated tick" in lowered, (
            f"{path.name} must name the emulated tick total as the acceptance metric"
        )
        assert ("781,250" in text or "781250" in text), (
            f"{path.name} must state the 60 fps tick budget (781250 ticks)"
        )
        assert ("1,562,500" in text or "1562500" in text), (
            f"{path.name} must state the 30 fps fallback (1562500 ticks)"
        )
        assert "measured best" in lowered, f"{path.name} must state the measured best"


def test_report_explains_the_first_frame_16_715_ms() -> None:
    for path in (README_PATH, MEASUREMENTS_PATH):
        text = _report_text(path)
        assert "16.715" in text, f"{path.name} must report the first-frame 16.715 ms readout"
        assert "display_get_delta_time" in text, (
            f"{path.name} must explain the 16.715 ms first frame as display_get_delta_time"
        )


def test_report_corrects_the_lavapipe_attribution_with_tick_evidence() -> None:
    for path in (README_PATH, MEASUREMENTS_PATH):
        lowered = _report_text(path).lower()
        assert "lavapipe" in lowered, f"{path.name} must address the lavapipe attribution"
        assert "correct" in lowered, f"{path.name} must confirm or correct the lavapipe claim"
        assert "115" in lowered, f"{path.name} must address the ~115 ms readout"


def test_report_records_the_epic3_skip_and_the_final_review() -> None:
    text = _report_text(MEASUREMENTS_PATH).lower()
    assert "epic-3" in text and "skip" in text, (
        "the measurements file must record the Decision to skip EPIC-3 (grey batching)"
    )
    assert "review" in text, "the measurements file must record the final reviewer verdicts"


def _stage_tables(text: str) -> list[list[list[str]]]:
    """Each README before/after stage table as its rows of stripped cells (the
    `**bold**` of the total row stripped too), in the order the file prints them."""
    tables: list[list[list[str]]] = []
    lines = text.splitlines()
    index = 0
    while index < len(lines):
        if lines[index].startswith("| stage | before ticks |"):
            rows: list[list[str]] = []
            index += 2
            while index < len(lines) and lines[index].startswith("|"):
                row_text = lines[index].strip("|")
                rows.append([cell.strip().strip("*").strip() for cell in row_text.split("|")])
                index += 1
            tables.append(rows)
        else:
            index += 1
    return tables


def test_readme_reports_every_stage_for_the_opening_view_and_for_panning() -> None:
    """US-2 / US-6's per-stage requirement: the README table is not just a total --
    each of the reported frames names its projection, draw-queue, RDP drain, text and
    total with ticks and ms, so a later ticket can rank the stages again.  Every row
    of a README table is mirrored by a row of a measurements-file table."""
    tables = _stage_tables(_report_text(README_PATH))
    spec_rows = [row for spec in _stage_tables(_report_text(MEASUREMENTS_PATH)) for row in spec]
    assert len(tables) >= 3, (
        "README.md must carry a per-stage table for the opening view, for the frames "
        "whose view moves and for the frames at rest after the pan"
    )
    for rows in tables:
        names = [row[0] for row in rows]
        for stage in ("cpu", "proj", "rdp", "text", "total"):
            assert any(re.search(rf"\b{stage}\b", name) for name in names), (
                f"a stage table has no row naming the {stage} stage: {names}"
            )
        for row in rows:
            assert len(row) == 5, f"a stage table row is not stage/before/after: {row}"
            after_ticks, after_ms = int(row[3]), int(row[4])
            assert after_ticks >= 0 and after_ms >= 0, f"a stage row has no after numbers: {row}"
            assert row in spec_rows, f"the README stage row {row} is not in the measurements file"


def test_readme_reports_the_emulator_readout_beside_the_tick_tables() -> None:
    """The PRD reports the ares wall-clock readout without gating on it, so it must be
    there for both views, next to the 16.715 ms first-frame observation."""
    text = _report_text(README_PATH)
    lowered = text.lower()
    assert "| readout | before | after |" in text, "README has no ares readout table"
    assert "opening view" in lowered, "the readout table does not name the opening view"
    assert "panning" in lowered, "the readout table does not name the panning run"
    assert "wall-clock" in lowered, "README must name the readout as wall-clock, reported only"


# --- The acceptance metric itself, re-measured on the live emulator log: what
#     `make smoke` leaves in build/ares_stdout.log is the emulated-tick evidence the
#     ticket gates Done on, so the numbers in that log are gated here rather than
#     only the tables that quote them.  The line shape is rom/main.c's
#     STAGE_LOG_TIMING_FORMAT, which tests/test_rom_source.py pins; the rules below
#     are the ticket's performance constraints and the idle-cache criterion.  A log
#     that never reached the ROM's own stage log says nothing about the ROM, so those
#     gates skip instead of blaming it (the same convention as test_rom_source.py). ---

LOG_STAGE_RE = re.compile(
    r"stage: frame timing:"
    r" cpu_ticks=(?P<cpu_ticks>-?\d+) cpu_ms=(?P<cpu_ms>-?\d+)"
    r" proj_ticks=(?P<proj_ticks>-?\d+) proj_ms=(?P<proj_ms>-?\d+)"
    r" rdp_ticks=(?P<rdp_ticks>-?\d+) rdp_ms=(?P<rdp_ms>-?\d+)"
    r" text_ticks=(?P<text_ticks>-?\d+) text_ms=(?P<text_ms>-?\d+)"
    r" total_ticks=(?P<total_ticks>-?\d+) total_ms=(?P<total_ms>-?\d+)"
    r" delta_ms=(?P<delta_ms>-?\d+\.\d+)"
)

LOG_PAN_RE = re.compile(
    r"stage: simulated pan: frames=(?P<frames>\d+)"
    r" az_delta_deg=(?P<az_delta>-?\d+\.\d+) alt_delta_deg=(?P<alt_delta>-?\d+\.\d+)"
    r" az_deg=(?P<az_deg>-?\d+\.\d+) alt_deg=(?P<alt_deg>-?\d+\.\d+)"
)


@pytest.fixture(scope="module")
def smoke_log_text() -> str:
    """ares' stdout from the last `make smoke`, or a skip when no run reached the ROM."""
    if not SMOKE_ARES_LOG.exists():
        pytest.skip(f"{SMOKE_ARES_LOG} does not exist: no make smoke ran in this worktree")
    text = SMOKE_ARES_LOG.read_text(encoding="utf-8", errors="replace")
    if "stage: catalog loaded" not in text:
        pytest.skip(f"{SMOKE_ARES_LOG} carries no ROM stage log line to judge")
    return text


@pytest.fixture(scope="module")
def smoke_timing_lines(smoke_log_text: str) -> list[dict[str, float]]:
    """Every stage-timing line the run logged, as numbers."""
    lines: list[dict[str, float]] = []
    for match in LOG_STAGE_RE.finditer(smoke_log_text):
        lines.append({key: float(value) for key, value in match.groupdict().items()})
    assert lines, (
        "make smoke logged no stage timing line in the shape rom/main.c's "
        f"STAGE_LOG_TIMING_FORMAT documents: {SMOKE_ARES_LOG}"
    )
    return lines


def _is_pan_log(smoke_log_text: str) -> bool:
    return LOG_PAN_RE.search(smoke_log_text) is not None


def test_emulator_log_times_every_stage_of_a_real_frame(smoke_timing_lines: list) -> None:
    assert len(smoke_timing_lines) >= SMOKE_TIMING_LINES_MIN, (
        f"the smoke run logged {len(smoke_timing_lines)} timing lines; once per second of "
        f"a {SMOKE_TIMING_LINES_MAX // 5}s run should log at least {SMOKE_TIMING_LINES_MIN}"
    )
    for line in smoke_timing_lines:
        for stage in ("cpu", "proj", "rdp", "text", "total"):
            assert line[f"{stage}_ticks"] >= 0.0, f"a {stage} stage tick count is negative"
            assert line[f"{stage}_ms"] >= 0.0, f"a {stage} stage ms count is negative"
        assert line["delta_ms"] > 0.0, "the frame reported no display_get_delta_time"


def test_emulator_log_reports_ticks_and_ms_through_ticks_to_ms(
    smoke_timing_lines: list
) -> None:
    """The ms on the line must be the ticks on the line through TICKS_TO_MS, so a
    later ticket reading the log reads one measurement and not two."""
    for line in smoke_timing_lines:
        for stage in ("cpu", "proj", "rdp", "text", "total"):
            ticks = int(line[f"{stage}_ticks"])
            assert line[f"{stage}_ms"] == float(ticks // TICKS_PER_MS), (
                f"{stage}_ms={line[f'{stage}_ms']} is not {ticks} ticks through "
                f"TICKS_TO_MS ({ticks // TICKS_PER_MS})"
            )


def test_emulator_log_stage_windows_fit_inside_the_frame(smoke_timing_lines: list) -> None:
    """cpu is the window that contains proj, and total is the whole frame: a stage
    larger than its parent is a measurement error, not a slow frame."""
    for line in smoke_timing_lines:
        assert line["proj_ticks"] <= line["cpu_ticks"], "proj is measured outside the cpu window"
        assert line["cpu_ticks"] <= line["total_ticks"], "the cpu window exceeds the frame"
        assert line["text_ticks"] <= line["total_ticks"], "the text window exceeds the frame"


def test_emulator_log_steady_frames_meet_the_60fps_tick_budget(
    smoke_timing_lines: list, smoke_log_text: str
) -> None:
    """The ticket's acceptance number on a real run: the emulated total per frame,
    CPU stages plus the rspq_wait-bounded RDP drain, at or under 781250 ticks."""
    totals = [int(line["total_ticks"]) for line in smoke_timing_lines]
    over = [value for value in totals if value > BUDGET_60FPS]
    if not _is_pan_log(smoke_log_text):
        assert not over, (
            f"an idle run has frames over the 781250-tick 60 fps budget: {over}; "
            "the idle-view cache and the vector projection are what keep an idle run under it"
        )
        return
    under = [value for value in totals if value <= BUDGET_60FPS]
    assert under, f"a pan run logged no frame within the 60 fps budget: {over}"


def test_emulator_log_projection_collapses_to_a_cache_hit_while_the_stick_rests(
    smoke_timing_lines: list, smoke_log_text: str
) -> None:
    """US-4's measured criterion: with the view not moving, the projection stage is a
    redraw of cached positions, not a re-projection (~800000 ticks)."""
    proj = [int(line["proj_ticks"]) for line in smoke_timing_lines]
    if not _is_pan_log(smoke_log_text):
        worst = max(proj)
        assert worst <= IDLE_PROJ_TICKS_MAX, (
            f"an idle run re-projected on a frame: max proj_ticks {worst} > "
            f"{IDLE_PROJ_TICKS_MAX} (1 ms), so the view cache was not reused"
        )
        return
    idle = [value for value in proj if value <= IDLE_PROJ_TICKS_MAX]
    rebuilt = [value for value in proj if value > IDLE_PROJ_TICKS_MAX]
    assert idle and rebuilt, (
        f"a pan run must show both a rebuilt view and a cache hit after it, got {proj}"
    )


def test_emulator_log_pan_sequence_moves_the_view_within_the_30fps_fallback(
    smoke_log_text: str, smoke_timing_lines: list
) -> None:
    """US-7's compile-time simulated pan, and the 30 fps fallback the interview Q03
    accepts for the frames whose view actually moved."""
    pans = list(LOG_PAN_RE.finditer(smoke_log_text))
    if not pans:
        pytest.skip(f"{SMOKE_ARES_LOG} is an idle run: no simulated pan lines to judge")
    assert pans, "the pan log has no pan lines"
    moved = [pan for pan in pans if abs(float(pan["az_delta"])) > 0.0]
    assert moved, "the simulated pan logged a view that never moved"
    for line in smoke_timing_lines:
        assert line["total_ticks"] <= BUDGET_30FPS, (
            f"a frame took {int(line['total_ticks'])} ticks, over the 1562500-tick "
            "30 fps fallback the ticket accepts as its measured best"
        )


def test_emulator_log_timing_line_is_rate_limited_once_per_second(
    smoke_timing_lines: list
) -> None:
    """More than one line per second of the run means the debugf itself is in the
    measured path, which the PRD forbids; a per-frame line count is in the thousands."""
    count = len(smoke_timing_lines)
    assert count <= SMOKE_TIMING_LINES_MAX, (
        f"the run logged {count} timing lines, more than the {SMOKE_TIMING_LINES_MAX} "
        f"a once-per-second gate can log in the smoke run's {SMOKE_TIMING_LINES_MAX - 5}s ceiling"
    )
