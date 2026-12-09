"""The post-gardening suite contract: the shape N64P-18's outcome must keep.

The gardening ticket (recorded in docs/reviews/N64P-18-gardening.md) replaced
source- and doc-grepping gates with behavioural ones and folded the per-ticket
files into feature-named homes.  This file is the regression guard on that
outcome.  It checks the filesystem and subprocess state the ticket's acceptance
criteria name:

* every per-ticket pytest gate and per-ticket C main on the ticket's delete
  list stays deleted, and every feature-named replacement stays present;
* the reduced spec-record gate keeps none of its hand-maintained tables;
* the renamed frame-cost gate keeps its two named tick budgets;
* the two make test-c harness mains keep their argv-mode contract -- an
  unknown mode exits 1 naming itself on stderr, a folded mode still runs to
  ``result PASS`` -- and their argument-free stdout still reproduces the
  baseline digests the gardening record quotes, byte for byte;
* the tests/ line count stays materially below the recorded 73,113-line
  baseline, and rom/Makefile no longer names the deleted ROM-source gate while
  its retained -DNDEBUG comment names a check that exists;
* the gardening record exists with its required sections and its measured
  before/after counts.

No check here validates a live gate result by reading product source or
documentation as text.  The few structural reads it does perform (the
spec-record file's table names, the gardening record's own sections, the
tests/ line count, rom/Makefile's stale comment) are each the only way to
observe the property the PRD names, and each carries its reason inline.

The harness checks skip cleanly when ``build/c`` holds no binary yet: the
argument-free baseline is a frozen contract of the built mains, and a worktree
that never ran ``make test-c`` has nothing to judge (the same environment-gap
rule the frame-cost and startup gates follow).

Run with `python3 -m pytest -q tests/test_suite_contract.py` or as part of
`make test`.
"""

from __future__ import annotations

import hashlib
import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
TESTS = ROOT / "tests"

#: The gardening record: the ticket's deliverable, and the source of the
#: baseline line count and the harness digests pinned below.
GARDENING_RECORD = ROOT / "docs" / "reviews" / "N64P-18-gardening.md"

#: The two harness mains ``make test-c`` links and runs (Makefile's
#: C_HARNESS_SOURCES and RENDER_HARNESS_SOURCES).
SKY_HARNESS = ROOT / "build" / "c" / "sky_harness"
RENDER_HARNESS = ROOT / "build" / "c" / "render_harness"

#: The argument-free stdout digests of the two harness mains, recorded in the
#: gardening record's baseline and gate-parity sections.  The ticket changed no
#: product behaviour, so the frozen contract is byte identity, not just PASS.
SKY_HARNESS_BASELINE_SHA256 = "9bf51ce5b8a8fdbd9904a598b3f9dffaffcca3c7465a48745070749cdd95cc08"
RENDER_HARNESS_BASELINE_SHA256 = "048692a11c08da023cc5b281bf5af1740adb450379a2e8e33fcfe2d8143fcb93"

#: The tests/ line count measured at BASE with the command the gardening record
#: quotes (`find tests -name "*.py" -o -name "*.c" | xargs wc -l | tail -1`).
BEFORE_TOTAL_LINES = 73113

#: The per-ticket pytest gates and per-ticket C mains the ticket deleted
#: outright.  Re-adding any of them would undo the fold.
DELETED_FILES = (
    # EPIC-1: the source- and doc-grepping gates, deleted after triage.
    "tests/test_rom_source.py",
    "tests/test_readme.py",
    "tests/test_c_source_rules.py",
    "tests/test_accuracy_doc.py",
    "tests/test_n64p13_review_record.py",
    # EPIC-2: the per-ticket end-to-end and final-acceptance gates.
    "tests/test_n64p5_end_to_end.py",
    "tests/test_n64p6_end_to_end.py",
    "tests/test_n64p7_end_to_end.py",
    "tests/test_n64p7_final_acceptance.py",
    "tests/test_n64p8_final_acceptance.py",
    "tests/test_n64p11_final_acceptance.py",
    "tests/test_n64p10_round_coloured_stars.py",
    "tests/test_ticket_integration.py",
    "tests/test_ticket_c_integration.py",
    # EPIC-3: the frame-cost gate, renamed to tests/test_frame_cost.py.
    "tests/test_n64p9_frame_cost.py",
    # EPIC-4: the make-gate halves, merged into tests/test_make_gate.py.
    "tests/test_make_gate_c.py",
    "tests/test_make_gate_cross.py",
    "tests/test_make_gate_smoke.py",
    # The per-ticket C mains, folded into the shared or feature harness mains.
    "tests/c/n64p8_final_main.c",
    "tests/c/n64p11_final_main.c",
    "tests/c/n64p9_cost_main.c",
)

#: The files the ticket's replacements and kept decisions require to exist.
REQUIRED_FILES = (
    # EPIC-3 / EPIC-1: the renamed frame-cost gate and the startup log gate.
    "tests/test_frame_cost.py",
    "tests/test_startup_stage_log.py",
    # EPIC-4: the merged make gate and the reduced spec-record gate.
    "tests/test_make_gate.py",
    "tests/test_spec_records.py",
    # EPIC-2: the shared oracle entry points and the shared harness mains the
    # folded modes landed in, plus the two per-ticket mains the PRD keeps.
    "tests/oracle.py",
    "tests/c/render_main.c",
    "tests/c/pipeline_main.c",
    "tests/c/final_acceptance_main.c",
    "tests/c/star_colour_main.c",
    # EPIC-5 / US-9: the gardening record itself.
    "docs/reviews/N64P-18-gardening.md",
)

#: The record's sections US-9 requires: the measured line counts, the
#: removed/replaced table and the kept structural checks with their reasons.
REQUIRED_RECORD_SECTIONS = (
    "## Line counts",
    "## Removed or replaced tests",
    "## Kept structural checks",
)


def _tests_line_count() -> int:
    """The tests/ line count the gardening record's command measures.

    Mirrors `find tests -name "*.py" -o -name "*.c" | xargs wc -l`: every
    ``.py`` and ``.c`` under ``tests/``, counted in newline characters, which
    is what ``wc -l`` counts.
    """
    paths = sorted(TESTS.rglob("*.py")) + sorted(TESTS.rglob("*.c"))
    return sum(path.read_bytes().count(b"\n") for path in paths)


def _run(argv: list[str], timeout: int = 120) -> subprocess.CompletedProcess[bytes]:
    """Run one harness invocation, capturing both streams as bytes."""
    return subprocess.run(argv, capture_output=True, timeout=timeout, check=False)


# --- The delete list and the replacement list stay as the ticket left them. ---


@pytest.mark.parametrize("rel", DELETED_FILES)
def test_deleted_per_ticket_file_stays_deleted(rel: str) -> None:
    # Reason: the fold is the ticket's deliverable; a resurrected per-ticket
    # gate is only observable by the file reappearing.
    assert not (ROOT / rel).exists(), (
        f"{rel} is back: the gardening ticket deleted it outright, and its "
        "coverage lives in the feature-named files"
    )


@pytest.mark.parametrize("rel", REQUIRED_FILES)
def test_feature_named_replacement_exists(rel: str) -> None:
    # Reason: each file is a named replacement the PRD requires; losing one
    # would orphan the coverage the deleted files' table promises.
    assert (ROOT / rel).exists(), f"{rel} is missing: the ticket requires it to exist"


# --- The reduced spec-record gate and the renamed frame-cost gate. ---


def test_spec_records_gate_keeps_no_hand_maintained_tables() -> None:
    # Reason: US-8 names the three tables by name; their absence is observable
    # only by looking at the file that once carried them.
    text = (TESTS / "test_spec_records.py").read_text(encoding="utf-8")
    for table in ("RECORDED_TICKETS", "EXPECTED_TITLE", "EXPECTED_SUMMARY"):
        assert table not in text, (
            f"tests/test_spec_records.py carries {table} again: the reduced "
            "gate discovers tickets from the directory, never from a table"
        )


def test_frame_cost_gate_keeps_its_named_tick_budgets() -> None:
    # Reason: US-6 requires the budgets as the renamed gate's own named
    # constants; importing the module reads the real values, not a copy.
    import test_frame_cost

    assert test_frame_cost.BUDGET_60FPS == 781250
    assert test_frame_cost.BUDGET_30FPS == 1562500


# --- The two make test-c harness mains keep their argv-mode contract. ---


@pytest.mark.parametrize(
    "harness", (SKY_HARNESS, RENDER_HARNESS), ids=["sky_harness", "render_harness"]
)
def test_harness_unknown_mode_exits_one_naming_it(harness: Path) -> None:
    if not harness.is_file():
        pytest.skip(f"{harness} is not built: run make test-c first")
    mode = "no-such-mode"
    proc = _run([str(harness), mode])
    assert proc.returncode == 1, f"unknown mode exited {proc.returncode}, not 1"
    stderr = proc.stderr.decode("utf-8", "replace")
    assert "unknown mode" in stderr and mode in stderr, (
        f"stderr does not name the unknown mode: {stderr!r}"
    )


@pytest.mark.parametrize(
    ("harness", "mode"),
    ((SKY_HARNESS, "speed"), (RENDER_HARNESS, "rotation")),
    ids=["sky_harness-speed", "render_harness-rotation"],
)
def test_harness_folded_mode_still_runs_to_pass(harness: Path, mode: str) -> None:
    # One folded mode from each main: the argv dispatch the fold bead added
    # must still build, run and report its rows.
    if not harness.is_file():
        pytest.skip(f"{harness} is not built: run make test-c first")
    proc = _run([str(harness), mode])
    assert proc.returncode == 0, f"mode {mode} exited {proc.returncode}"
    assert b"result PASS" in proc.stdout, f"mode {mode} did not end in result PASS"


@pytest.mark.parametrize(
    ("harness", "digest"),
    (
        (SKY_HARNESS, SKY_HARNESS_BASELINE_SHA256),
        (RENDER_HARNESS, RENDER_HARNESS_BASELINE_SHA256),
    ),
    ids=["sky_harness", "render_harness"],
)
def test_argument_free_harness_output_matches_its_baseline_digest(
    harness: Path, digest: str
) -> None:
    # Reason: the ticket changed no behaviour, so the argument-free contract is
    # byte identity with the baseline the gardening record captured; only a
    # real run can witness it.
    if not harness.is_file():
        pytest.skip(f"{harness} is not built: run make test-c first")
    proc = _run([str(harness)])
    assert proc.returncode == 0, f"argument-free run exited {proc.returncode}"
    actual = hashlib.sha256(proc.stdout).hexdigest()
    assert actual == digest, (
        f"{harness.name} argument-free stdout changed: {actual} != {digest}; "
        "the gardening ticket's no-behaviour-change contract is broken"
    )


# --- The tests/ tree stays materially smaller than the baseline. ---


def test_tests_line_count_is_materially_below_the_baseline() -> None:
    # Reason: the ticket's done-criterion is a materially smaller tests/; the
    # count is observable only by measuring the tree.
    count = _tests_line_count()
    assert count * 10 < BEFORE_TOTAL_LINES * 9, (
        f"tests/ holds {count} lines, not at least 10% below the "
        f"{BEFORE_TOTAL_LINES}-line baseline the gardening record measured"
    )


# --- rom/Makefile's stale comment is gone, and its replacement names a check. ---


def test_rom_makefile_no_longer_names_the_deleted_rom_source_gate() -> None:
    # Reason: the PRD's in-scope comment update at rom/Makefile:142 is only
    # observable in the file itself.
    text = (ROOT / "rom" / "Makefile").read_text(encoding="utf-8")
    assert "test_rom_source" not in text, (
        "rom/Makefile names tests/test_rom_source.py again; the comment must "
        "name the retained make -n -C rom structural check instead"
    )


def test_rom_makefile_ndebug_comment_names_a_check_that_exists() -> None:
    # Reason: the retained comment points at a named test in the merged make
    # gate; a dangling name is only observable by resolving it.
    import test_make_gate

    assert hasattr(test_make_gate, "test_rom_dry_run_never_defines_ndebug"), (
        "rom/Makefile's -DNDEBUG comment names a check that no longer exists"
    )


# --- The gardening record carries its required sections and counts. ---


@pytest.mark.parametrize("section", REQUIRED_RECORD_SECTIONS)
def test_gardening_record_has_required_section(section: str) -> None:
    # Reason: US-9 requires the record to carry these sections; the record is
    # the ticket's deliverable, so reading it is the check itself.
    assert GARDENING_RECORD.is_file(), "docs/reviews/N64P-18-gardening.md is missing"
    assert section in GARDENING_RECORD.read_text(encoding="utf-8"), (
        f"the gardening record no longer carries its {section!r} section"
    )


def test_gardening_record_quotes_the_measured_before_and_after_counts() -> None:
    # Reason: US-9 requires both counts from the same command; the regexes pin
    # the record's own lines without pinning the commit ids beside them.
    text = GARDENING_RECORD.read_text(encoding="utf-8")
    before = re.search(r"Before \(BASE[^)]*\): `(\d+) total`", text)
    after = re.search(r"After \(this HEAD\): `(\d+) total`", text)
    assert before is not None and after is not None, (
        "the record no longer quotes a Before/After `N total` pair"
    )
    assert int(before.group(1)) == BEFORE_TOTAL_LINES, (
        f"the record's before count drifted from the measured {BEFORE_TOTAL_LINES}"
    )
    assert int(after.group(1)) < int(before.group(1)), (
        "the record's after count is not below its before count"
    )
