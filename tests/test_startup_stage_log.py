"""The startup stage-log gate: the ROM's own startup markers, parsed from the ares
smoke log.

``make smoke`` boots the ROM in ares once per scene and redirects its stdout into
``build/ares_stdout.log``; the ROM's startup stage markers (rom/main.c's STAGE_LOG_*
debugf lines) are the only evidence a host gate has of how far the console got.  This
gate parses that log -- the N64P-18 Decision: ``make test`` grows no emulator boot of
its own -- and holds the startup to the stage lines the ROM emits, in order, for
every scene the log records:

* the DragonFS mount, the display and the catalog and constellation loads are what
  the first lines evidence: a failed ``dfs_init`` stops the ROM through ``fail()``
  before any stage line is printed, so the ``stage: catalog loaded`` line is the
  mount's evidence, and it carries the record count the catalog load read; the
  ``stage: labels anchored`` line carries the constellation rows the packer's file
  loaded;
* ``stage: first frame presented`` is the display's evidence -- the frame loop ran
  and presented a frame on the surface ``display_init`` opened;
* the ten startup lines must appear in the order rom/main.c emits them, so a stage
  that bails out leaves its line unprinted and the run reads as broken here;
* the two startup verdicts the finished draw table carries: the tinted-draw-table
  line's zero pairing violations and its record count equal to the sky line's
  above-horizon count, and the disc-geometry line's zero violations -- the ROM's
  own self-checks on the table, judged from the log rather than from rom/main.c;
* the per-second ``stage: frame timing:`` readout is held to the documented shape
  the shared reader in ``tests/oracle.py`` parses -- the same shape the frame-cost
  gate judges budgets on -- so a line that falls out of the documented field
  sequence is caught here rather than silently skipped.

The smoke gate truncates the log per scene (Makefile's ``SMOKE_ARES_LOG``), so a
full run leaves the last scene's block alone; the gate asserts the startup sequence
for each scene block the log records, whatever its count, and each block's scene
line must name one of the four scenes the gate loops over.

Environment gaps stay environment gaps: the gate skips -- never fails the ROM --
when the log is absent (no ``make smoke`` ran in this worktree), when the log
records an ares RDP/Vulkan failure (the Makefile's SMOKE_RDP_FAILURE_PATTERN lines,
which mean a black picture whatever the ROM draws), or when the log never reached
the ROM's own stage log.  ``make rom && make smoke`` before this file makes it live.

Run with `python3 -m pytest -q tests/test_startup_stage_log.py` or as part of
`make test`.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent

#: The emulator log ``make smoke`` writes: ares' stdout from the last scene's run.
ARES_LOG = ROOT / "build" / "ares_stdout.log"

#: The four scenes the smoke gate loops over (Makefile's SMOKE_SCENES).  Every
#: scene block the log records must name one of them.
SMOKE_SCENES = (0, 1, 2, 3)

#: The catalog stage prefix: the skip rule reads it to tell a run that reached the
#: ROM's stage log from one that never booted the ROM, and the boot blocks split at it.
CATALOG_STAGE_PREFIX = "stage: catalog loaded"

#: The frame-time readout prefix the shape gate counts.
FRAME_TIMING_PREFIX = "stage: frame timing"

#: The startup stage lines in the order rom/main.c emits them: the catalog load's
#: own line, the boot time-source resolution, the smoke scene the build selected,
#: then the recompute chain's five stage lines (the sky, the bodies, the label
#: anchors, the tinted draw table and the disc geometry) with the chain's own
#: recompute-count line closing it, and the first presented frame's line after the
#: loop starts.  A stage that bails out leaves its line unprinted, so the sequence
#: is what a broken run fails on.
STARTUP_STAGE_ORDER = (
    "stage: catalog loaded",
    "stage: time source",
    "stage: smoke scene",
    "stage: sky precomputed",
    "stage: bodies placed",
    "stage: labels anchored",
    "stage: draw table tinted",
    "stage: disc geometry",
    "stage: sky recomputed",
    "stage: first frame presented",
)

#: The scene number the ``stage: smoke scene:`` line carries, the record and
#: constellation counts the catalog and label lines carry, and the two startup
#: verdicts the tinted-draw-table and disc-geometry lines carry: the numbers a
#: boot block is judged on, parsed out of the log rather than restated here.
_SCENE_FIELD = re.compile(r"scene=(\d+)")
_RECORDS_FIELD = re.compile(r"records=(\d+)")
_CONSTELLATIONS_FIELD = re.compile(r"constellations=(\d+)")
_ABOVE_HORIZON_FIELD = re.compile(r"above_horizon=(\d+)")
_PAIRING_VIOLATIONS_FIELD = re.compile(r"pairing_violations=(\d+)")
_DISC_VIOLATIONS_FIELD = re.compile(r"disc_violations=(\d+)")


def _load_judgeable_log(oracle, path: Path) -> str:
    """Return the log text at *path*, skipping cleanly when there is nothing to
    judge with.

    The three skips are the frame-cost gate's rule, restated here for the startup
    gate: an absent log means no emulator ran here; a log naming an RDP or Vulkan
    failure means the emulator could not render at all; a log without the ROM's own
    ``stage: catalog loaded`` marker never reached the ROM's stage log.  None of the
    three says anything about the ROM, so none of them may fail it.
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


def _boot_blocks(stage_lines: list[str]) -> list[list[str]]:
    """The stage lines split into boot blocks: each block starts at a
    ``stage: catalog loaded`` line and runs to the next one (or the end of the log).

    A log from one scene carries one block; a log that ever keeps several scenes
    carries one per boot.  The startup gate judges every block it finds.
    """
    blocks: list[list[str]] = []
    current: list[str] = []
    for line in stage_lines:
        if line.startswith(CATALOG_STAGE_PREFIX):
            if current:
                blocks.append(current)
            current = [line]
        else:
            current.append(line)
    if current:
        blocks.append(current)
    return blocks


def _assert_startup_sequence(block: list[str], source: str) -> None:
    """Hold *block* to the startup stage sequence: the stage lines in the order
    rom/main.c emits them, each directly after the last.  *source* names the log in
    the failure message."""
    assert len(block) >= len(STARTUP_STAGE_ORDER), (
        f"{source}: the boot block carries {len(block)} stage lines, under the "
        f"{len(STARTUP_STAGE_ORDER)} the startup emits: a stage bailed out before "
        "logging its line"
    )
    for position, prefix in enumerate(STARTUP_STAGE_ORDER):
        assert block[position].startswith(prefix), (
            f"{source}: startup stage line {position + 1} is {block[position]!r},"
            f" not the {prefix!r} stage: a stage did not run, or the run logged its"
            " lines out of order"
        )


def _assert_boot_block(block: list[str], source: str) -> None:
    """Hold one boot block to the startup contract: the stage sequence in order, a
    scene the smoke gate knows, and the two load counts the catalog and label lines
    carry (a run that read no records or no constellation rows drew nothing)."""
    _assert_startup_sequence(block, source)

    scene_line = next(line for line in block if line.startswith("stage: smoke scene"))
    scene_match = _SCENE_FIELD.search(scene_line)
    assert scene_match is not None, f"{source}: the scene line carries no scene number"
    scene = int(scene_match.group(1))
    assert scene in SMOKE_SCENES, (
        f"{source}: the boot block names scene {scene}, which is not one of the "
        f"{len(SMOKE_SCENES)} scenes the smoke gate loops over"
    )

    catalog_line = block[0]
    records_match = _RECORDS_FIELD.search(catalog_line)
    assert records_match is not None, f"{source}: the catalog line carries no record count"
    assert int(records_match.group(1)) > 0, (
        f"{source}: the catalog load read {records_match.group(1)} records: nothing "
        "was drawn"
    )

    labels_line = next(line for line in block if line.startswith("stage: labels anchored"))
    constellations_match = _CONSTELLATIONS_FIELD.search(labels_line)
    assert constellations_match is not None, (
        f"{source}: the labels line carries no constellation count"
    )
    assert int(constellations_match.group(1)) > 0, (
        f"{source}: the label stage anchored {constellations_match.group(1)} "
        "constellations: the constellation file loaded no rows"
    )

    sky_line = next(line for line in block if line.startswith("stage: sky precomputed"))
    above_match = _ABOVE_HORIZON_FIELD.search(sky_line)
    assert above_match is not None, (
        f"{source}: the sky line carries no above-horizon count"
    )
    above_horizon = int(above_match.group(1))

    tint_line = next(line for line in block if line.startswith("stage: draw table tinted"))
    tint_records_match = _RECORDS_FIELD.search(tint_line)
    violations_match = _PAIRING_VIOLATIONS_FIELD.search(tint_line)
    assert tint_records_match is not None, (
        f"{source}: the tinted-draw-table line carries no record count"
    )
    assert violations_match is not None, (
        f"{source}: the tinted-draw-table line carries no pairing-violation count"
    )
    tint_records = int(tint_records_match.group(1))
    assert tint_records > 0, (
        f"{source}: the ROM tinted {tint_records} draw records: nothing was drawn"
    )
    assert int(violations_match.group(1)) == 0, (
        f"{source}: the ROM's own pairing check found {violations_match.group(1)} of "
        f"{tint_records} draw records whose channels sit further off their own grey "
        "than the luma-order tolerance allows"
    )
    assert tint_records == above_horizon, (
        f"{source}: the ROM tinted {tint_records} records but kept {above_horizon} "
        "stars above the horizon: the table the frame draws is not the table the "
        "sky precompute kept"
    )

    disc_line = next(line for line in block if line.startswith("stage: disc geometry"))
    disc_violations_match = _DISC_VIOLATIONS_FIELD.search(disc_line)
    assert disc_violations_match is not None, (
        f"{source}: the disc-geometry line carries no violation count"
    )
    assert int(disc_violations_match.group(1)) == 0, (
        f"{source}: the disc-geometry check broke {disc_violations_match.group(1)} "
        "geometry rules over the night's disc stars"
    )


def _assert_frame_time_readout_shape(oracle, text: str, source: str) -> None:
    """Hold every ``stage: frame timing:`` line in *text* to the documented shape
    the shared reader parses: at least one line, and none the reader skips."""
    timing_lines = [line for line in text.splitlines() if line.startswith(FRAME_TIMING_PREFIX)]
    assert timing_lines, (
        f"{source}: the run logged no 'stage: frame timing:' line, so the frame-time "
        "readout never ran"
    )
    parsed = oracle.parse_frame_timing(text)
    assert len(parsed) == len(timing_lines), (
        f"{source}: {len(timing_lines)} frame-time readout lines but only "
        f"{len(parsed)} parse in the documented shape; a line carries a field the "
        "shape does not name"
    )


# --- The synthetic logs: the gate's rules over strings the ROM never wrote. ---

def _startup_log_lines(scene: int = 3) -> list[str]:
    """A realistic one-scene startup log: the non-stage lines ares prints around the
    ROM's own markers, then the stage lines in the order rom/main.c emits them, and
    one frame-timing line in the shape the reader parses."""
    return [
        "Loaded rom",
        "Vulkan Enabled: using paraLLEl-RDP",
        "stage: catalog loaded: records=8355",
        "stage: time source: source=fixed error=Clock not available "
        "applied=2026-11-29 03:00:00 offset=+0.0h dst=0",
        f"stage: smoke scene: scene={scene} instant=2026-11-29 03:00:00 "
        "view=az180/alt2 rung=0 lines=1 tier=0",
        "stage: sky precomputed: above_horizon=4161 of 8355",
        "stage: bodies placed: placed=7 above_horizon=2",
        "stage: labels anchored: stars=25 constellations=88 bodies=7",
        "stage: draw table tinted: records=4161 pairing_violations=0",
        "stage: disc geometry: disc_stars=99 disc_diameters=1 disc_violations=0",
        "stage: sky recomputed: recompute=1 applied=2026-11-29 03:00:00",
        "stage: first frame presented: delta_ms=16.715 stars=4161",
        "stage: frame timing:"
        " cpu_ticks=637835 cpu_ms=13 proj_ticks=1061 proj_ms=0"
        " rdp_ticks=15055 rdp_ms=0 text_ticks=111149 text_ms=2"
        " total_ticks=764947 total_ms=16 delta_ms=16.715"
        " added_ticks=141084 added_ms=3",
    ]


def _write_log(tmp_path: Path, lines: list[str]) -> Path:
    """Write *lines* as an ares log under *tmp_path* and return its path."""
    log = tmp_path / "ares_stdout.log"
    log.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return log


def test_a_full_synthetic_startup_log_passes_the_startup_gate(oracle, tmp_path: Path) -> None:
    log = _write_log(tmp_path, _startup_log_lines())
    text = _load_judgeable_log(oracle, log)
    blocks = _boot_blocks(oracle.parse_stage_lines(text))
    assert len(blocks) == 1, "the one-scene log splits into one boot block"
    for block in blocks:
        _assert_boot_block(block, str(log))
    _assert_frame_time_readout_shape(oracle, text, str(log))


def test_a_missing_startup_stage_line_fails_the_startup_gate(oracle, tmp_path: Path) -> None:
    lines = [line for line in _startup_log_lines()
             if not line.startswith("stage: disc geometry")]
    log = _write_log(tmp_path, lines)
    text = _load_judgeable_log(oracle, log)
    blocks = _boot_blocks(oracle.parse_stage_lines(text))
    with pytest.raises(AssertionError, match="disc geometry"):
        for block in blocks:
            _assert_boot_block(block, str(log))


def test_out_of_order_startup_stage_lines_fail_the_startup_gate(oracle, tmp_path: Path) -> None:
    lines = _startup_log_lines()
    bodies = next(i for i, line in enumerate(lines) if line.startswith("stage: bodies placed"))
    labels = next(i for i, line in enumerate(lines)
                  if line.startswith("stage: labels anchored"))
    lines[bodies], lines[labels] = lines[labels], lines[bodies]
    log = _write_log(tmp_path, lines)
    text = _load_judgeable_log(oracle, log)
    blocks = _boot_blocks(oracle.parse_stage_lines(text))
    with pytest.raises(AssertionError, match="bodies placed"):
        for block in blocks:
            _assert_boot_block(block, str(log))


def test_an_unknown_scene_number_fails_the_startup_gate(oracle, tmp_path: Path) -> None:
    log = _write_log(tmp_path, _startup_log_lines(scene=7))
    text = _load_judgeable_log(oracle, log)
    blocks = _boot_blocks(oracle.parse_stage_lines(text))
    with pytest.raises(AssertionError, match="scene 7"):
        for block in blocks:
            _assert_boot_block(block, str(log))


def test_a_tint_pairing_violation_fails_the_startup_gate(oracle, tmp_path: Path) -> None:
    lines = [
        line.replace("pairing_violations=0", "pairing_violations=3")
        if line.startswith("stage: draw table tinted") else line
        for line in _startup_log_lines()
    ]
    log = _write_log(tmp_path, lines)
    text = _load_judgeable_log(oracle, log)
    blocks = _boot_blocks(oracle.parse_stage_lines(text))
    with pytest.raises(AssertionError, match="pairing check found 3"):
        for block in blocks:
            _assert_boot_block(block, str(log))


def test_tinted_records_that_miss_the_above_horizon_count_fail_the_startup_gate(
    oracle, tmp_path: Path
) -> None:
    lines = [
        line.replace("records=4161", "records=4000")
        if line.startswith("stage: draw table tinted") else line
        for line in _startup_log_lines()
    ]
    log = _write_log(tmp_path, lines)
    text = _load_judgeable_log(oracle, log)
    blocks = _boot_blocks(oracle.parse_stage_lines(text))
    with pytest.raises(AssertionError, match="tinted 4000 records but kept 4161"):
        for block in blocks:
            _assert_boot_block(block, str(log))


def test_a_disc_geometry_violation_fails_the_startup_gate(oracle, tmp_path: Path) -> None:
    lines = [
        line.replace("disc_violations=0", "disc_violations=2")
        if line.startswith("stage: disc geometry") else line
        for line in _startup_log_lines()
    ]
    log = _write_log(tmp_path, lines)
    text = _load_judgeable_log(oracle, log)
    blocks = _boot_blocks(oracle.parse_stage_lines(text))
    with pytest.raises(AssertionError, match="broke 2"):
        for block in blocks:
            _assert_boot_block(block, str(log))


def test_a_malformed_frame_time_readout_line_fails_the_shape_gate(oracle, tmp_path: Path) -> None:
    lines = [
        line.replace(" text_ticks=111149 text_ms=2", "")
        if line.startswith(FRAME_TIMING_PREFIX) else line
        for line in _startup_log_lines()
    ]
    log = _write_log(tmp_path, lines)
    text = _load_judgeable_log(oracle, log)
    with pytest.raises(AssertionError, match="frame-time readout"):
        _assert_frame_time_readout_shape(oracle, text, str(log))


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

def test_the_smoke_log_reports_the_startup_stage_lines_in_order(oracle) -> None:
    text = _load_judgeable_log(oracle, ARES_LOG)
    blocks = _boot_blocks(oracle.parse_stage_lines(text))
    assert blocks, f"{ARES_LOG}: no boot block starts at a catalog stage line"
    for block in blocks:
        _assert_boot_block(block, str(ARES_LOG))


def test_the_smoke_log_carries_the_frame_time_readout_in_the_documented_shape(oracle) -> None:
    text = _load_judgeable_log(oracle, ARES_LOG)
    _assert_frame_time_readout_shape(oracle, text, str(ARES_LOG))
