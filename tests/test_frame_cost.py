"""The frame-cost gate: per-frame tick budgets parsed from the ares smoke log.

The ROM measures its own frames and prints one ``stage: frame timing:`` line per
measured second into ``build/ares_stdout.log``, the log ``make smoke`` leaves
behind.  This gate reads that log -- the N64P-18 Decision: ``make test`` grows no
emulator boot of its own, so the gate parses what a previous ``make smoke`` ran
-- and holds every logged frame to the N64P-9 acceptance budgets, restated here
as this file's own named constants:

* ``BUDGET_60FPS`` (781250 ticks, TICKS_PER_SECOND / 60, 16.7 ms): what a steady
  frame costs.  A run with no ``stage: simulated pan:`` line is an idle run --
  every frame is a cache-hit redraw -- so every frame must sit under it.
* ``BUDGET_30FPS`` (1562500 ticks): the 30 fps fallback a frame whose view moved
  may take.  A run that logged pan lines rebuilt the projection on its pan
  frames, so every frame must still sit under the fallback, and at least one
  frame must show the 60 fps budget is reachable again.

Environment gaps stay environment gaps: the gate skips -- never fails the ROM --
when the log is absent (no ``make smoke`` ran in this worktree), when the log
records an ares RDP/Vulkan failure (the Makefile's SMOKE_RDP_FAILURE_PATTERN
lines, which mean a black picture whatever the ROM draws), or when the log never
reached the ROM's own stage log.  ``make rom && make smoke`` before this file
makes it live.

The log parser and the skip rule are ported in behaviour from the N64P-9 ticket
gate (``tests/test_n64p9_frame_cost.py``, which the gardening bead deletes
together with this file); the parsing itself lives in ``tests/oracle.py``,
shared per the PRD, so no gate grows its own regexes.

Run with `python3 -m pytest -q tests/test_frame_cost.py` or as part of `make test`.
"""

from __future__ import annotations

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent

#: The emulator log ``make smoke`` writes: ares' stdout from the last scene's run.
ARES_LOG = ROOT / "build" / "ares_stdout.log"

#: The 60 fps frame budget in raw COP0 COUNT ticks: TICKS_PER_SECOND (46875000)
#: over 60, i.e. 16.7 ms of emulated CPU per frame -- the N64P-9 acceptance
#: number for a steady frame, and what an idle run's cache-hit redraws cost.
BUDGET_60FPS = 781250

#: The 30 fps fallback in the same ticks: TICKS_PER_SECOND over 30, i.e. 33.3 ms.
#: A frame whose view moved re-projects the star field and may take this much;
#: nothing may take more.
BUDGET_30FPS = 1562500

#: The stage-line prefixes the skip rule and the idle/pan distinction read.
CATALOG_STAGE_PREFIX = "stage: catalog loaded"
PAN_STAGE_PREFIX = "stage: simulated pan"

#: One real timing line, used to check the parser reads every field of the
#: documented shape (rom/main.c's STAGE_LOG_TIMING_FORMAT) into numbers.
_REAL_TIMING_LINE = (
    "stage: frame timing:"
    " cpu_ticks=637835 cpu_ms=13 proj_ticks=1061 proj_ms=0"
    " rdp_ticks=15055 rdp_ms=0 text_ticks=111149 text_ms=2"
    " total_ticks=764947 total_ms=16 delta_ms=16.715"
    " added_ticks=141084 added_ms=3"
)

#: The same line without the optional ``added_ticks``/``added_ms`` pair the
#: format appends: a log written by a ROM without that pair still parses.
_LEGACY_TIMING_LINE = (
    "stage: frame timing:"
    " cpu_ticks=100 cpu_ms=0 proj_ticks=50 proj_ms=0"
    " rdp_ticks=10 rdp_ms=0 text_ticks=5 text_ms=0"
    " total_ticks=150 total_ms=0 delta_ms=16.715"
)

_CATALOG_LINE = "stage: catalog loaded: records=8355"
_PAN_LINE = (
    "stage: simulated pan: frames=21 az_delta_deg=10.500 alt_delta_deg=2.100"
    " az_deg=190.500 alt_deg=4.100"
)


def _timing_line(total_ticks: int) -> str:
    """A well-formed timing line whose frame total is *total_ticks*.

    The stage fields are consistent with the total (the CPU window contains the
    projection, the total is the whole frame), so the synthetic log is shaped
    like a real one and only the gated number varies.
    """
    cpu_ticks = total_ticks - 127112
    return (
        f"stage: frame timing: cpu_ticks={cpu_ticks} cpu_ms={cpu_ticks // 46875}"
        f" proj_ticks=1061 proj_ms=0 rdp_ticks=15055 rdp_ms=0"
        f" text_ticks=111149 text_ms=2 total_ticks={total_ticks}"
        f" total_ms={total_ticks // 46875} delta_ms=16.715"
        f" added_ticks=141084 added_ms=3"
    )


def _idle_log(totals: list[int]) -> str:
    """A synthetic idle run's log: the catalog line plus one timing line per total."""
    body = [_CATALOG_LINE, *(_timing_line(total) for total in totals)]
    return "\n".join(body) + "\n"


def _pan_log(totals: list[int]) -> str:
    """A synthetic pan run's log: each timing line followed by its pan line, as
    rom/main.c prints them (the measurement branch logs the timing line and then
    the simulated-pan position the frame reached)."""
    body = [_CATALOG_LINE]
    for total in totals:
        body.append(_timing_line(total))
        body.append(_PAN_LINE)
    return "\n".join(body) + "\n"


def _load_judgeable_log(oracle, path: Path) -> str:
    """Return the log text at *path*, skipping cleanly when there is nothing to
    judge with.

    The three skips are the ported N64P-9 rule plus the environment-gap rule the
    PRD adds: an absent log means no emulator ran here; a log naming an RDP or
    Vulkan failure means the emulator could not render at all; a log without the
    ROM's own ``stage: catalog loaded`` marker never reached the ROM's stage log.
    None of the three says anything about the ROM, so none of them may fail it.
    """
    if not path.exists():
        pytest.skip(f"{path} does not exist: no make smoke ran in this worktree")
    text = oracle.read_ares_log(path)
    gap = oracle.ares_environment_gap(text)
    if gap is not None:
        pytest.skip(
            f"{path} records an emulator environment gap ({gap!r});"
            " a missing Vulkan driver is never a ROM verdict"
        )
    if not any(line.startswith(CATALOG_STAGE_PREFIX) for line in oracle.parse_stage_lines(text)):
        pytest.skip(f"{path} carries no ROM stage log line to judge")
    return text


def _assert_frame_budgets(oracle, text: str, source: str) -> None:
    """Hold every ``stage: frame timing:`` line in *text* to its tick budget.

    An idle run (no pan line) is held to the 60 fps budget on every frame; a pan
    run is held to the 30 fps fallback on every frame, and must also show at
    least one frame back inside the 60 fps budget -- the cache hit after the
    stick comes to rest.  *source* names the log in the failure message.
    """
    timings = oracle.parse_frame_timing(text)
    assert timings, f"{source} logged no 'stage: frame timing:' line to judge"
    pan_run = any(
        line.startswith(PAN_STAGE_PREFIX) for line in oracle.parse_stage_lines(text)
    )
    if pan_run:
        assert any(timing.total_ticks <= BUDGET_60FPS for timing in timings), (
            f"{source}: a pan run logged no frame within the {BUDGET_60FPS}-tick"
            " 60 fps budget, so the view cache was never reached again"
        )
    ceiling, budget_name = (
        (BUDGET_30FPS, "30 fps") if pan_run else (BUDGET_60FPS, "60 fps")
    )
    over = [timing.total_ticks for timing in timings if timing.total_ticks > ceiling]
    assert not over, (
        f"{source}: frame totals over the {ceiling}-tick {budget_name} budget: {over}"
    )


# --- The parser and the budget rule, over synthetic log strings. ---

def test_parser_reads_every_field_of_a_timing_line(oracle) -> None:
    parsed = oracle.parse_frame_timing(f"{_CATALOG_LINE}\n{_REAL_TIMING_LINE}\n")
    assert len(parsed) == 1, "the catalog line is not a timing line"
    timing = parsed[0]
    assert timing.cpu_ticks == 637835 and timing.cpu_ms == 13
    assert timing.proj_ticks == 1061 and timing.proj_ms == 0
    assert timing.rdp_ticks == 15055 and timing.rdp_ms == 0
    assert timing.text_ticks == 111149 and timing.text_ms == 2
    assert timing.total_ticks == 764947 and timing.total_ms == 16
    assert timing.delta_ms == 16.715
    assert timing.added_ticks == 141084 and timing.added_ms == 3

    legacy = oracle.parse_frame_timing(_LEGACY_TIMING_LINE)
    assert len(legacy) == 1, "a line without the added pair still parses"
    assert legacy[0].total_ticks == 150
    assert legacy[0].added_ticks is None and legacy[0].added_ms is None

    stage_lines = oracle.parse_stage_lines(f"{_CATALOG_LINE}\n{_REAL_TIMING_LINE}\nnoise\n")
    assert stage_lines == [_CATALOG_LINE, _REAL_TIMING_LINE], (
        "the stage lines come back whole and in log order, and non-stage lines are left out"
    )

    assert oracle.ares_environment_gap(f"{_CATALOG_LINE}\n{_REAL_TIMING_LINE}\n") is None
    assert oracle.ares_environment_gap(
        "Loaded rom\nVulkan init failed: No RDP rendering support\n"
    ) == "Vulkan init failed"


def test_in_budget_lines_pass_the_frame_budget_gate(oracle) -> None:
    _assert_frame_budgets(oracle, _idle_log([BUDGET_60FPS, 750000]), "synthetic idle log")
    _assert_frame_budgets(
        oracle,
        _pan_log([760000, 1100000, BUDGET_30FPS]),
        "synthetic pan log",
    )


def test_over_budget_lines_fail_the_frame_budget_gate(oracle) -> None:
    with pytest.raises(AssertionError, match=str(BUDGET_60FPS)):
        _assert_frame_budgets(oracle, _idle_log([BUDGET_60FPS + 1]), "synthetic idle log")
    with pytest.raises(AssertionError, match=str(BUDGET_60FPS)):
        _assert_frame_budgets(
            oracle, _idle_log([1500000]), "synthetic idle log within the 30 fps fallback"
        )
    with pytest.raises(AssertionError, match=str(BUDGET_30FPS)):
        _assert_frame_budgets(
            oracle, _pan_log([760000, BUDGET_30FPS + 1]), "synthetic pan log"
        )
    with pytest.raises(AssertionError, match="60 fps"):
        _assert_frame_budgets(
            oracle, _pan_log([900000, 1000000]), "synthetic pan log with no cache hit"
        )
    with pytest.raises(AssertionError, match="no 'stage: frame timing:'"):
        _assert_frame_budgets(oracle, f"{_CATALOG_LINE}\n", "log without timing lines")


# --- The skip rule: an unusable log skips, it never fails the ROM. ---

def test_absent_emulator_log_skips_not_fails(oracle, tmp_path: Path) -> None:
    absent = tmp_path / "ares_stdout.log"
    with pytest.raises(pytest.skip.Exception):
        _load_judgeable_log(oracle, absent)


def test_environment_gap_log_skips_not_fails(oracle, tmp_path: Path) -> None:
    gap_log = tmp_path / "ares_stdout.log"
    gap_log.write_text(
        "Loaded rom\nVulkan init failed: No RDP rendering support\n", encoding="utf-8"
    )
    with pytest.raises(pytest.skip.Exception):
        _load_judgeable_log(oracle, gap_log)

    silent_log = tmp_path / "silent.log"
    silent_log.write_text("Loaded rom\n", encoding="utf-8")
    with pytest.raises(pytest.skip.Exception):
        _load_judgeable_log(oracle, silent_log)


# --- The live gate: the log `make smoke` left in this worktree. ---

def test_smoke_log_frame_totals_stay_inside_the_tick_budgets(oracle) -> None:
    text = _load_judgeable_log(oracle, ARES_LOG)
    _assert_frame_budgets(oracle, text, str(ARES_LOG))
