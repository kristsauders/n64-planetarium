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
RECORDED_TICKETS = (
    "N64P-3", "N64P-4", "N64P-9", "N64P-5", "N64P-13", "N64P-10", "N64P-6", "N64P-7",
    "N64P-8", "N64P-11", "N64P-12", "N64P-17"
)

# The one-sentence summary each index row carries, as approved for that ticket.
EXPECTED_SUMMARY = {
    "N64P-4": (
        "Adds an automated ares/Xvfb/ImageMagick screenshot smoke gate and fixes "
        "the all-black first ROM picture."
    ),
    "N64P-9": (
        "Measures per-stage frame cost (projection, star drawing, text, total) in "
        "emulated CPU ticks with RDP sync, then cuts projection and draw cost via "
        "precomputed star vectors, a cull before division, cached redraws when the "
        "view is idle, and conditional brightness batching toward 60 fps."
    ),
    "N64P-5": (
        "Packs d3-celestial constellation stick figures into a documented compact "
        "constellations.bin shipped in DragonFS, projects both segment ends through "
        "N64P-9's cached view projection, draws thin dim rdpq line quads that skip "
        "segments with a culled or below-horizon endpoint, toggles them with C-down, "
        "and reports frame time with lines on and off."
    ),
    "N64P-13": (
        "Single reviewer-hy4 call over src/render/, verdict triage, confirmed fixes "
        "with host regression tests, and gate verification."
    ),
    "N64P-10": (
        "Tints every star from its packed B-V index with a documented, moderately "
        "saturated B-V to RGB tint scaled onto the existing grey luma ramp, and draws "
        "stars larger than about 2 px as small filled round discs while single-pixel "
        "stars stay single pixels, preserving brightness ordering."
    ),
    "N64P-6": (
        "Places the Sun, Moon and five visible planets from the N64P-2 C core once at "
        "startup with a distinct marker per body, and draws text labels for all seven "
        "bodies, 25 proper-named stars and the constellations, culled when off-screen "
        "or over the readout and cycled with C-up."
    ),
    "N64P-7": (
        "Adds a real clock source - the cartridge RTC when present, the fixed "
        "2026-11-29 instant otherwise - with a Start set-time screen, and a Z-button "
        "tonight list of the Moon, five planets and 10 brightest stars above 10 degrees "
        "with compass direction and altitude, aimed with A and recomputed only when the "
        "applied time changes."
    ),
    "N64P-8": (
        "Adds a shoulder-button time-speed ladder (1x/60x/600x/3600x) with an on-screen "
        "time and speed readout, drives the background from the sun's altitude through "
        "the twilight gradient with magnitude-ordered star fading, and draws the moon "
        "with its illuminated fraction and correct bright limb."
    ),
    "N64P-11": (
        "Adds a flat altitude-0 horizon with a dark ground fill, the eight compass "
        "labels at their projected horizon positions, and a hidden-by-default D-down "
        "info panel showing frame time and the view direction and altitude in a "
        "readable font, with all on-screen text kept inside the title-safe area."
    ),
    "N64P-12": (
        "Turns the fixed 90 x 67.5 degree view into a five-rung FOV ladder (90 down "
        "to 10 deg horizontal), drives every cached table and the pan rate from the "
        "selected rung, and documents and measures the result."
    ),
    "N64P-17": (
        "Adds a SMOKE_SCENE build-time knob selecting four fixed scenes (star field, "
        "constellation lines and labels, Sun/Moon/planets, horizon/compass), makes "
        "make smoke boot each in ares and compare the capture against a committed "
        "320x240 reference PNG at a stated tolerance with a diff image on failure, "
        "and records the reference set and its regeneration discipline."
    ),
}

# The title each index row carries for its ticket.
EXPECTED_TITLE = {
    "N64P-3": "First ROM: packed star catalog and a pannable star field",
    "N64P-4": "Emulator smoke test (ares screenshot) and hardware fixes",
    "N64P-9": "60 fps star field: measure and cut per-frame cost",
    "N64P-5": "Coloured stars and constellation lines (build order step 4, part 1)",
    "N64P-13": "Code review: render layer (hy4 review test)",
    "N64P-10": "Round, gently coloured stars",
    "N64P-6": "Sun, Moon, planets and labels (build order step 4, part 2)",
    "N64P-7": "Real time and a 'what's up tonight' mode (build order step 4, part 3)",
    "N64P-8": "Time flow, twilight and moon phases",
    "N64P-11": "Horizon and compass markers",
    "N64P-12": "Zoom",
    "N64P-17": "Emulator gate: reference screenshots for fixed scenes",
}

# SHA-256 of every committed spec copy, taken from the `.ticket/` artifacts at
# copy time.  They are the fallback byte-identity check once `.ticket/` is gone.
RECORDED_SHA256 = {
    "N64P-3-prd.yaml": "5951c335b15e446fceccd83a9c3109cbb711a548100dd2a0ceef63e84eff6b54",
    "N64P-3-interview.yaml": "9c16776536d08a3758e5eea93ee15c60c068c3593983501b2cd9b949445f589a",
    "N64P-4-prd.yaml": "11e2b6dff3ef8a27bda091d4db9029bd112ba62a184de7f1b5f99ad38bf50019",
    "N64P-4-interview.yaml": "04e55df48d2cdb7d833da0d1a04d99012549317cac28dd652e57fdffeadd3254",
    "N64P-9-prd.yaml": "b92bbe9c26d13c69e16421dc3b91995af2af45c2f730b92c158702f5addcd1fc",
    "N64P-9-interview.yaml": "86b837881960b6d2384f93d181a6f44b5d0c00021ecd238a0c2b739f00f459aa",
    "N64P-5-prd.yaml": "4c400d1e94f821a1d5e492f705e283042b60d1170c2f5b11948c7c46bbc2e4c4",
    "N64P-5-interview.yaml": "6b8e57278dc4afee946a49fcb00a5fe72d329f492dcde95d982e21bcfe900417",
    "N64P-13-prd.yaml": "599fde4828377371c30586c248954042a73a7baeff150874bcbd97f309f1b31e",
    "N64P-13-interview.yaml": "515111d83c8598cd99cdfdd0fb2a5207871676c3c9009afdcc08ee61c82298df",
    "N64P-10-prd.yaml": "9f70c488eba1db7bcc2ad9853e227335d502f77a7c02fef83c940109ed656696",
    "N64P-10-interview.yaml": "3d408d949ec5362655ed1371df84d66d0d762aac5d4c5bcf68c39571f0a4a137",
    "N64P-6-prd.yaml": "0033486952dbba24f31bcd8705ec9a8fa3fccaf5e246811dbbde1dde9a065b98",
    "N64P-6-interview.yaml": "8de795be83c58eb789facc95c0ae7202e2f0e176d8edb82a81779c47579d2e9d",
    "N64P-7-prd.yaml": "40651b88c1ab61f3eed843ffddc8311e7ba017929669edda3ec44d6b5cb17fe4",
    "N64P-7-interview.yaml": "8cb6fa371d472f5c95b5a0a10b22be0e5bebaa3aed50279306b0932afdec2ad5",
    "N64P-8-prd.yaml": "f0bacfcf54795819e2909bfa77bbeca6fedae23f5c5f71bc27e061c9fefc8bf5",
    "N64P-8-interview.yaml": "9c73e1b9e2f0b93a30a1e0bb1386abd13c67c2020330d6c297a9f7c2360aa25a",
    "N64P-11-prd.yaml": "bdbd76636e63e9708240af2f917026f8b7cee6c14c804a4bf4c71d2eb1aed245",
    "N64P-11-interview.yaml": "cbf646ce2b6562ba11e19d068b5a3bea939961136554dbe2ada63a9b251d2aa2",
    "N64P-12-prd.yaml": "8c0604e5ccd0b9e7f311d28cc241a2e575f1455a442e37b3afdedb3ae918b1c2",
    "N64P-12-interview.yaml": "4a19b49b1dad78df5f5dc34d58cd87c6b8ac5ebc590add37b8c4279cd842eb12",
    "N64P-17-prd.yaml": "885a5d16d806f2eda89e21db9baa5e7682a677d7b4d9890959c8cfbcee55f1ab",
    "N64P-17-interview.yaml": "587ad484c81e002c45d9a261c99b28a2f08eb523ded7db24274a11e021cd3a71",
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


def test_specs_readme_n64p9_row_is_present_and_approved() -> None:
    """The acceptance criterion itself: grep -q '^| N64P-9 |' docs/specs/README.md."""
    text = SPECS_README.read_text(encoding="utf-8")
    assert any(line.startswith("| N64P-9 |") for line in text.splitlines()), text
    cells = _index_rows()["N64P-9"]
    assert cells[1] == EXPECTED_TITLE["N64P-9"], cells
    assert cells[2] == EXPECTED_SUMMARY["N64P-9"], cells


def test_specs_readme_n64p5_row_is_present_and_approved() -> None:
    """The acceptance criterion itself: grep -q '^| N64P-5 |' docs/specs/README.md."""
    text = SPECS_README.read_text(encoding="utf-8")
    assert any(line.startswith("| N64P-5 |") for line in text.splitlines()), text
    cells = _index_rows()["N64P-5"]
    assert cells[1] == EXPECTED_TITLE["N64P-5"], cells
    assert cells[2] == EXPECTED_SUMMARY["N64P-5"], cells


def test_specs_readme_n64p13_row_is_present_and_approved() -> None:
    """The acceptance criterion itself: grep -q '^| N64P-13 |' docs/specs/README.md."""
    text = SPECS_README.read_text(encoding="utf-8")
    assert any(line.startswith("| N64P-13 |") for line in text.splitlines()), text
    cells = _index_rows()["N64P-13"]
    assert cells[1] == EXPECTED_TITLE["N64P-13"], cells
    assert cells[2] == EXPECTED_SUMMARY["N64P-13"], cells


def test_specs_readme_n64p10_row_is_present_and_approved() -> None:
    """The acceptance criterion itself: grep -q '^| N64P-10 |' docs/specs/README.md."""
    text = SPECS_README.read_text(encoding="utf-8")
    assert any(line.startswith("| N64P-10 |") for line in text.splitlines()), text
    cells = _index_rows()["N64P-10"]
    assert cells[1] == EXPECTED_TITLE["N64P-10"], cells
    assert cells[2] == EXPECTED_SUMMARY["N64P-10"], cells


def test_adding_a_row_leaves_the_earlier_rows_untouched() -> None:
    rows = _index_rows()
    for ticket, title in EXPECTED_TITLE.items():
        assert rows[ticket][1] == title, rows[ticket]
    for ticket, summary in EXPECTED_SUMMARY.items():
        assert rows[ticket][2] == summary, rows[ticket]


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


def _artifact_ticket(source: Path) -> str | None:
    """The ticket a `.ticket/` artifact declares, so a present artifact is never
    byte-compared against another ticket's copy."""
    for line in source.read_text(encoding="utf-8").splitlines():
        match = re.match(r"^ticket_id:\s*(\S+)\s*$", line)
        if match:
            return match.group(1)
    return None


def test_spec_copies_are_identical_to_the_ticket_artifacts_while_present() -> None:
    """The acceptance criterion itself: cmp .ticket/<artifact> docs/specs/<copy>."""
    checked = 0
    for ticket in RECORDED_TICKETS:
        for artifact, copy_name in (
            ("prd.yaml", f"{ticket}-prd.yaml"),
            ("interview.yaml", f"{ticket}-interview.yaml"),
        ):
            source = TICKET_ARTIFACTS / artifact
            if not source.is_file() or _artifact_ticket(source) != ticket:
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
