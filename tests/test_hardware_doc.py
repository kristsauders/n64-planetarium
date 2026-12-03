"""Checks for docs/HARDWARE.md: the operator's hardware reports are recorded verbatim.

Hardware reports are observations, not diagnoses.  What a reader needs from the file is
the report line exactly as the operator wrote it, under a heading that says what it is,
with no cause, remedy or severity invented on their behalf.  A report that is quoted
loosely is a report nobody can compare a later run against.

Run with: ``python3 -m pytest -q tests/test_hardware_doc.py``.
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HARDWARE_PATH = ROOT / "docs" / "HARDWARE.md"

#: The operator's first hardware report, as given in the ticket, character for character.
REPORT_LINE: str = (
    "2026-12-02, N64P-9 preview ROM on an EverDrive 64 on a real N64: boots and runs; "
    "the star field draws; bright stars look square; star colour is not noticeable."
)

#: The heading the reports sit under.
HEADING: str = "# Hardware reports"

#: Words that would turn an observation into a diagnosis or a fix.
INTERPRETATION_WORDS: tuple[str, ...] = (
    "cause",
    "because",
    "likely",
    "fix",
    "recommend",
    "should",
    "instead",
    "however",
    "suggests",
    "expected",
    "severity",
    "conclusion",
)


def _text() -> str:
    return HARDWARE_PATH.read_text(encoding="utf-8")


def _content_lines() -> list[str]:
    return [line for line in _text().splitlines() if line.strip()]


def test_hardware_doc_exists() -> None:
    assert HARDWARE_PATH.is_file(), "docs/HARDWARE.md does not exist"


def test_hardware_doc_has_a_reports_heading() -> None:
    assert HEADING in _text(), f"docs/HARDWARE.md has no {HEADING!r} heading"


def test_hardware_doc_carries_the_report_sentence_unchanged() -> None:
    assert REPORT_LINE in _text(), "the first hardware report is not recorded verbatim"


def test_report_line_is_one_line_and_wholly_present() -> None:
    lines = [line.strip() for line in _text().splitlines()]
    assert REPORT_LINE in lines, "the report line is split across lines"
    assert lines.count(REPORT_LINE) == 1, "the report line is recorded more than once"


def test_no_interpretation_is_added_to_the_report() -> None:
    lowered = _text().lower()
    hits = [word for word in INTERPRETATION_WORDS if word in lowered]
    assert not hits, f"docs/HARDWARE.md adds interpretation: {hits}"


def test_only_the_heading_and_the_report_are_recorded() -> None:
    assert _content_lines() == [HEADING, REPORT_LINE], _content_lines()
