"""Final regression tests for ticket N64P-13 (render-layer review, hy4 review test).

The ticket is a review-only ticket whose deliverables are documents plus, at
most, host fixes for confirmed findings.  These tests lock in what the ticket
was required to produce and that no review-only guarantee was broken:

1. The raw reviewer-hy4 record exists, is a single call with a measured wall
   time, and ends with a verdict or a "no verdict" record (EPIC-1 / US-1).
2. The review record covers every finding the reviewer returned with a checked
   verdict, and its triage counts agree with the number of findings
   (EPIC-2 / US-2).
3. The review did not change any spec constant it was briefed on: the render
   FOV, size, cull and guard-band values and the ROM line constants still hold
   their N64P-3 / N64P-5 / N64P-9 spec values (EPIC-2 / US-3).
4. The one confirmed medium finding (``tests/test_spec_records.py`` omitting
   ``N64P-13``) is actually fixed: the ticket is registered in the spec-record
   gate and its committed copies match the recorded digests.  This assertion
   fails on the pre-fix tree and passes after the fix (EPIC-3 / US-4 / EPIC-4).

Expected values here come from the governing specs and the ticket artifacts,
never restated from the implementation's own formulas.
"""

from __future__ import annotations

import hashlib
import math
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REVIEW_DIR = ROOT / "docs" / "reviews"
REVIEW_DOC = REVIEW_DIR / "N64P-13-render.md"
REVIEW_RAW = REVIEW_DIR / "N64P-13-reviewer-raw.md"

RENDER_C = ROOT / "src" / "render" / "starfield.c"
RENDER_H = ROOT / "src" / "render" / "starfield.h"
ROM_MAIN = ROOT / "rom" / "main.c"
SPECS_DIR = ROOT / "docs" / "specs"

# Governing spec values the reviewer was briefed to check (docs/specs/N64P-3,
# N64P-5, N64P-9; see the constant-by-constant table in the review record).
RENDER_C_SPEC_CONSTANTS = {
    "STARFIELD_FOV_X_DEGREES": 90.0,
    "STARFIELD_FOV_Y_DEGREES": 67.5,
    "STARFIELD_CULL_DEGREES": 90.0,
    "STARFIELD_SIZE_MIN": 1.0,
    "STARFIELD_SIZE_MAX": 3.0,
    "STARFIELD_CULL_FORWARD_EPSILON": 1e-6,
}
RENDER_H_SPEC_CONSTANTS = {
    "STARFIELD_GUARD_BAND_MIN_X": -1000.0,
    "STARFIELD_GUARD_BAND_MAX_X": 1320.0,
    "STARFIELD_GUARD_BAND_MIN_Y": -1000.0,
    "STARFIELD_GUARD_BAND_MAX_Y": 1240.0,
}
ROM_SPEC_CONSTANTS = {
    "STARS_LINE_R": 56.0,
    "STARS_LINE_G": 68.0,
    "STARS_LINE_B": 96.0,
    "STARS_LINE_HALF_WIDTH": 0.5,
}

VERDICT_TOKEN_RE = re.compile(r"APPROVE|REQUEST_CHANGES|no verdict")
VERDICT_KEYWORD_RE = re.compile(r"confirmed|rejected|open|unsure")


def _define_value(text: str, name: str) -> float:
    match = re.search(
        rf"^#define\s+{re.escape(name)}\s+\(?\s*(-?[\d.]+(?:e-?\d+)?[fF]?)\s*\)?\s*$",
        text,
        re.MULTILINE,
    )
    assert match, f"#define {name} not found"
    return float(match.group(1).rstrip("fF"))


# --- EPIC-1 / US-1: single reviewer call captured with a wall time -----------


def test_reviewer_raw_record_is_a_single_timed_call() -> None:
    assert REVIEW_RAW.is_file(), f"missing reviewer raw record: {REVIEW_RAW}"
    text = REVIEW_RAW.read_text(encoding="utf-8")
    assert text.strip(), "reviewer raw record is empty"
    assert "reviewer-hy4" in text, "raw record does not name the reviewer-hy4 subagent"

    start = re.search(r"Start epoch:\s*(\d+)", text)
    end = re.search(r"End epoch:\s*(\d+)", text)
    elapsed = re.search(r"Elapsed:\s*(\d+)\s*seconds", text)
    assert start and end and elapsed, "raw record lacks start/end epoch and elapsed seconds"
    start_s, end_s, elapsed_s = int(start.group(1)), int(end.group(1)), int(elapsed.group(1))
    assert start_s > 0 and end_s > 0 and elapsed_s > 0, "wall time must be positive"
    assert end_s - start_s == elapsed_s, (
        f"elapsed {elapsed_s}s disagrees with end-start {end_s - start_s}s"
    )


def test_reviewer_raw_record_ends_with_a_verdict() -> None:
    text = REVIEW_RAW.read_text(encoding="utf-8")
    verdict_lines = [line for line in text.splitlines() if line.strip().startswith("VERDICT:")]
    assert verdict_lines, "raw record has no reviewer VERDICT line"
    assert VERDICT_TOKEN_RE.search(" ".join(verdict_lines)), (
        f"reviewer verdict is not APPROVE / REQUEST_CHANGES / no verdict: {verdict_lines}"
    )


def test_reviewer_raw_record_briefs_the_three_specs_and_make_test() -> None:
    text = REVIEW_RAW.read_text(encoding="utf-8")
    for spec in ("N64P-3-prd.yaml", "N64P-5-prd.yaml", "N64P-9-prd.yaml"):
        assert spec in text, f"raw brief omits governing spec {spec}"
    assert "make test" in text, "raw brief omits the make test command"


# --- EPIC-2 / US-2, US-3: review record with per-finding verdicts ------------


def test_review_record_exists_with_wall_time_and_verdict() -> None:
    assert REVIEW_DOC.is_file(), f"missing review record: {REVIEW_DOC}"
    text = REVIEW_DOC.read_text(encoding="utf-8")
    assert text.strip(), "review record is empty"
    assert re.search(r"\b\d+\s+seconds", text), "review record carries no wall time in seconds"
    verdict_lines = [line for line in text.splitlines() if "Reviewer verdict" in line]
    assert verdict_lines, "review record has no reviewer verdict line"
    assert VERDICT_TOKEN_RE.search(" ".join(verdict_lines)), (
        f"review verdict is not APPROVE / REQUEST_CHANGES / no verdict: {verdict_lines}"
    )


def test_review_record_pairs_every_finding_with_a_checked_verdict() -> None:
    text = REVIEW_DOC.read_text(encoding="utf-8")

    # The Findings section carries plain "### Finding N" headings; the Verdicts
    # section re-uses the number in a "### Finding N — verdict: ..." heading.
    plain_findings: set[str] = set()
    verdict_by_finding: dict[str, str] = {}
    for line in text.splitlines():
        verdict = re.match(r"^### Finding (\d+) — verdict:\s*(.+)$", line)
        if verdict:
            keyword = VERDICT_KEYWORD_RE.search(verdict.group(2))
            assert keyword, f"finding {verdict.group(1)} verdict has no keyword: {line!r}"
            verdict_by_finding[verdict.group(1)] = keyword.group(0)
            continue
        finding = re.match(r"^### Finding (\d+)\b", line)
        if finding:
            plain_findings.add(finding.group(1))

    assert plain_findings, "review record lists no findings"
    for number in plain_findings:
        assert number in verdict_by_finding, f"finding {number} has no verdict entry"

    # The triage tally must agree with the number of findings recorded.
    tally = re.search(
        r"(\d+)\s+confirmed,\s*(\d+)\s+rejected,\s*(\d+)\s+open,\s*(\d+)\s+unsure",
        text,
    )
    assert tally, "review record has no triage tally"
    counts = [int(x) for x in tally.groups()]
    assert sum(counts) == len(plain_findings), (
        f"triage counts {counts} sum to {sum(counts)} but there are "
        f"{len(plain_findings)} findings"
    )


def test_review_record_parks_no_constant_conflict_without_evidence() -> None:
    # US-3: any finding that needs a constant/threshold change must be parked as
    # "open" with evidence.  This ticket recorded none; the Open section must
    # then say so rather than silently leave findings unhandled.
    text = REVIEW_DOC.read_text(encoding="utf-8")
    open_section = re.search(r"## Open.*?(?=\n## |\Z)", text, re.DOTALL)
    assert open_section, "review record has no Open section"
    body = open_section.group(0)
    parked = re.findall(r"needs owner decision", body)
    confirmed_open = re.search(r"confirmed.*open", body, re.IGNORECASE)
    assert not confirmed_open or parked, (
        "Open section fixes a constant conflict without an 'needs owner decision' entry"
    )


# --- US-3: the review left every briefed constant at its spec value ----------


def test_review_left_render_c_constants_at_spec_values() -> None:
    text = RENDER_C.read_text(encoding="utf-8")
    for name, expected in RENDER_C_SPEC_CONSTANTS.items():
        assert math.isclose(_define_value(text, name), expected, rel_tol=1e-9), (
            f"{name} in src/render/starfield.c no longer holds the spec value {expected}"
        )


def test_review_left_guard_band_constants_at_spec_values() -> None:
    text = RENDER_H.read_text(encoding="utf-8")
    for name, expected in RENDER_H_SPEC_CONSTANTS.items():
        assert math.isclose(_define_value(text, name), expected, rel_tol=1e-9), (
            f"{name} in src/render/starfield.h no longer holds the guard-band value {expected}"
        )


def test_review_left_rom_line_constants_at_spec_values() -> None:
    text = ROM_MAIN.read_text(encoding="utf-8")
    for name, expected in ROM_SPEC_CONSTANTS.items():
        assert math.isclose(_define_value(text, name), expected, rel_tol=1e-9, abs_tol=1e-9), (
            f"{name} in rom/main.c no longer holds its spec value {expected}"
        )


# --- EPIC-3 / EPIC-4: the confirmed finding's gate fix landed ----------------


def test_confirmed_finding_registered_ticket_in_spec_record_gate() -> None:
    # This fails on the pre-fix tree, where RECORDED_TICKETS omitted N64P-13 and
    # left make test red at tests/test_spec_records.py:191.
    import test_spec_records

    assert "N64P-13" in test_spec_records.RECORDED_TICKETS, (
        "N64P-13 is not registered in RECORDED_TICKETS: the confirmed Finding 1 "
        "fix (registering the ticket so make test passes) is missing"
    )


def test_confirmed_finding_copies_match_recorded_digests() -> None:
    import test_spec_records

    recorded = test_spec_records.RECORDED_SHA256
    for name in ("N64P-13-prd.yaml", "N64P-13-interview.yaml"):
        assert name in recorded, f"{name} has no recorded digest after the fix"
        copy = SPECS_DIR / name
        assert copy.is_file(), f"missing committed spec copy: {copy}"
        digest = hashlib.sha256(copy.read_bytes()).hexdigest()
        assert digest == recorded[name], f"{copy} digest {digest} != recorded {recorded[name]}"


def test_review_record_reports_gates_and_rejects_no_render_defect() -> None:
    text = REVIEW_DOC.read_text(encoding="utf-8")
    assert "no render-layer functional defect" in text, (
        "review record does not state the reviewer's render-layer finding status"
    )
    for gate in ("make test", "make rom", "make smoke"):
        assert gate in text, f"review record does not report the {gate} gate"
