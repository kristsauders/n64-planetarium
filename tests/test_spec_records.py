"""Checks for docs/specs/: the byte-identical spec copies and the README index.

Every approved ticket drops a byte-identical copy of its `.ticket/` interview and
PRD into docs/specs/ and adds one row to the docs/specs/README.md index.  This
suite gates three things about those records:

1. **The index names every recorded ticket.**  Each `| <ticket> | ... |` row in
   docs/specs/README.md carries a title and a one-sentence summary, and both
   `<ticket>-prd.yaml` and `<ticket>-interview.yaml` exist beside it.
2. **The copies are the artifacts, not paraphrases of them.**  While the
   `.ticket/` artifacts are still in the tree, the copies are compared with them
   byte for byte.  After LoopTroop removes `.ticket/`, the same copies are
   compared with the SHA-256 digests recorded below, which were taken from the
   `.ticket/` files at copy time -- so a later hand-edit of a spec copy is a
   gate failure rather than a silent rewrite of a decision record.
3. **The copies are text.**  Spec records are documents a reviewer reads and a
   later bead cites; a binary blob, a NUL byte or a prettified re-serialisation
   in their place is what this catches.
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SPECS_DIR = ROOT / "docs" / "specs"
SPECS_README = SPECS_DIR / "README.md"
TICKET_ARTIFACTS = ROOT / ".ticket"

# The recorded tickets: the index rows and the spec copies must move together.
RECORDED_TICKETS = ("N64P-3", "N64P-4")

# The one-sentence summary each index row carries, as approved for that ticket.
EXPECTED_SUMMARY = {
    "N64P-4": (
        "Adds an automated ares/Xvfb/ImageMagick screenshot smoke gate and fixes "
        "the all-black first ROM picture."
    ),
}

# SHA-256 of every committed spec copy, taken from the `.ticket/` artifacts at
# copy time.  They are the fallback byte-identity check once `.ticket/` is gone.
RECORDED_SHA256 = {
    "N64P-3-prd.yaml": "5951c335b15e446fceccd83a9c3109cbb711a548100dd2a0ceef63e84eff6b54",
    "N64P-3-interview.yaml": "9c16776536d08a3758e5eea93ee15c60c068c3593983501b2cd9b949445f589a",
    "N64P-4-prd.yaml": "11e2b6dff3ef8a27bda091d4db9029bd112ba62a184de7f1b5f99ad38bf50019",
    "N64P-4-interview.yaml": "04e55df48d2cdb7d833da0d1a04d99012549317cac28dd652e57fdffeadd3254",
}

TICKET_ID_RE = re.compile(r"N64P-\d+")


def _index_rows() -> dict[str, list[str]]:
    """docs/specs/README.md table rows, keyed by ticket id."""
    rows: dict[str, list[str]] = {}
    for line in SPECS_README.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line.startswith("|"):
            continue
        cells = [cell.strip() for cell in line.strip("|").split("|")]
        if len(cells) != 3 or cells[0] in ("Ticket", "---") or set(cells[0]) == {"-"}:
            continue
        rows[cells[0]] = cells
    return rows


def test_specs_readme_lists_every_recorded_ticket() -> None:
    rows = _index_rows()
    for ticket in RECORDED_TICKETS:
        assert ticket in rows, f"docs/specs/README.md has no {ticket} row: {sorted(rows)}"
        cells = rows[ticket]
        assert cells[1], f"{ticket} row has no title: {cells}"
        assert cells[2], f"{ticket} row has no summary: {cells}"
        assert cells[2].endswith("."), f"{ticket} summary is not a sentence: {cells[2]}"


def test_specs_readme_n64p4_row_carries_the_approved_summary() -> None:
    cells = _index_rows()["N64P-4"]
    assert cells[2] == EXPECTED_SUMMARY["N64P-4"], cells


def test_every_indexed_ticket_has_both_spec_copies() -> None:
    for ticket in _index_rows():
        for suffix in ("prd.yaml", "interview.yaml"):
            copy = SPECS_DIR / f"{ticket}-{suffix}"
            assert copy.is_file(), f"missing spec copy: {copy}"
            assert copy.stat().st_size > 0, f"empty spec copy: {copy}"


@pytest.mark.parametrize("name", sorted(RECORDED_SHA256))
def test_spec_copy_matches_its_recorded_digest(name: str) -> None:
    copy = SPECS_DIR / name
    raw = copy.read_bytes()
    assert hashlib.sha256(raw).hexdigest() == RECORDED_SHA256[name], (
        f"{copy} no longer matches the digest recorded when it was copied from .ticket/: "
        "spec copies are byte-identical records, not editable summaries."
    )


@pytest.mark.parametrize("name", sorted(RECORDED_SHA256))
def test_spec_copy_is_plain_text(name: str) -> None:
    raw = (SPECS_DIR / name).read_bytes()
    assert b"\x00" not in raw, f"{name} contains NUL bytes"
    text = raw.decode("utf-8")
    assert text.endswith("\n"), f"{name} does not end in a newline"
    assert "\r" not in text, f"{name} carries CR line endings"
    assert len(text.splitlines()) > 10, f"{name} is too short to be the {name} record"


def test_spec_copies_are_identical_to_the_ticket_artifacts_while_present() -> None:
    """The acceptance criterion itself: cmp .ticket/<artifact> docs/specs/<copy>."""
    checked = 0
    for artifact, copy_name in (
        ("prd.yaml", "N64P-4-prd.yaml"),
        ("interview.yaml", "N64P-4-interview.yaml"),
    ):
        source = TICKET_ARTIFACTS / artifact
        if not source.is_file():
            continue
        copy = SPECS_DIR / copy_name
        assert copy.read_bytes() == source.read_bytes(), (
            f"{copy} differs from {source}: the copy must be byte-identical."
        )
        checked += 1
    assert checked, (
        "neither .ticket/prd.yaml nor .ticket/interview.yaml is present, so no "
        "byte-comparison ran; the digest gate above is what stands in for it."
    )


def test_ticket_id_inside_the_copied_prd_matches_the_copy_name() -> None:
    """A copy of the wrong artifact under the right name is caught by its own content."""
    for name in sorted(RECORDED_SHA256):
        ticket = name.rsplit("-", 1)[0]
        text = (SPECS_DIR / name).read_text(encoding="utf-8")
        found = TICKET_ID_RE.findall(text)
        assert found, f"{name} records no ticket_id"
        assert ticket in found, f"{name} carries ticket_id(s) {found}, not {ticket}"
