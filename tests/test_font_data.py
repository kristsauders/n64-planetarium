"""The committed panel-font data: the TTF, its licence and the printed charset.

docs/specs/N64P-11-prd.yaml (EPIC "Readable font built from a committed DejaVu Sans
Mono") requires the font asset to be committed with its licence and provenance: the
TTF is copied byte for byte from the machine's local DejaVu Sans Mono install (no
download, no new network reach), its licence text is committed next to it, and a
charset file names exactly the glyphs the ROM prints, so ``mkfont --charset`` keeps
the generated ``.font64`` to the printed set.  The generated ``.font64`` itself is a
staged build output and is never committed.  What this gate pins:

* ``data/fonts/DejaVuSansMono.ttf``, ``data/fonts/LICENSE`` and
  ``data/fonts/panel-charset.txt`` exist and are non-empty, the TTF carries a TrueType
  sfnt header, and no ``.font64`` is committed anywhere under ``data/``;
* the licence names the DejaVu Font License (Bitstream Vera derived) and records that
  its text was transcribed, because the local font install ships no licence file;
* the charset covers the printed glyphs -- A-Z compass and label letters, digits 0-9,
  space, colon, slash, period, hyphen/minus (the one ASCII ``-``), plus, percent and
  degree sign -- and carries no glyph beyond them;
* every committed file under ``data/fonts/`` has a File/What/Source/Licence row in
  ``data/README.md`` naming its source and licence, in the style of the
  ``constellations/LICENSE`` row;
* no build target downloads the font: the root Makefile and ``rom/Makefile`` carry no
  network token (the token list the Makefile gate tests use), so the TTF can only ever
  reach the repo by a local copy.

Run with `python3 -m pytest -q tests/test_font_data.py` or as part of `make test`.
"""

from __future__ import annotations

import re
import string
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
FONT_DIR = ROOT / "data" / "fonts"
DATA_DIR = ROOT / "data"
DATA_README = ROOT / "data" / "README.md"
MAKEFILE = ROOT / "Makefile"
ROM_MAKEFILE = ROOT / "rom" / "Makefile"

TTF = FONT_DIR / "DejaVuSansMono.ttf"
LICENSE = FONT_DIR / "LICENSE"
CHARSET = FONT_DIR / "panel-charset.txt"

#: The sfnt header a TrueType font starts with: the version tag 0x00010000, or one of
#: the other tag forms a valid sfnt file may use.  DejaVuSansMono.ttf carries the
#: classic 0x00010000; the alternatives keep the check about "is a font file", not
#: about one encoder's choice.
SFNT_MAGICS = (b"\x00\x01\x00\x00", b"true", b"ttcf", b"OTTO")

#: Exactly the glyphs the ROM prints in the panel font: the A-Z compass and label
#: letters, the digits of the azimuth and altitude readouts, and the punctuation and
#: signs the panel strings use.  The hyphen and the minus are the one ASCII "-" the
#: ROM prints for both (a negative altitude comes out of "%02d"); DejaVu's U+2212
#: MINUS SIGN is never printed, so it is not in the charset.
PRINTED_GLYPHS = (
    set(string.ascii_uppercase)
    | set(string.digits)
    | set(" :/.-+%")  # space, colon, slash, period, hyphen/minus, plus, percent
    | {"\u00b0"}  # degree sign
)

#: Commands that would make a build target reach the network or install things -- the
#: same list tests/test_make_gate.py holds the Makefile recipes to.
NETWORK_TOKENS = (
    "pip",
    "curl",
    "wget",
    "http://",
    "https://",
    "urllib",
    "git clone",
    "conda",
    "apt",
)


def _readme_text() -> str:
    return DATA_README.read_text(encoding="utf-8")


def _readme_row(rel: str) -> str:
    """Return the data/README.md table row whose File cell names ``rel`` (a path like
    ``fonts/LICENSE``), in the ``| `rel` | ... |`` style of the table."""
    needle = f"`{rel}`"
    for line in _readme_text().splitlines():
        if line.startswith("|") and needle in line:
            return line
    raise AssertionError(f"data/README.md has no table row naming {needle}")


def _unquoted(line: str) -> str:
    """Blank out shell and make string literals so prose is not read as code."""
    return re.sub(r'"(?:[^"\\]|\\.)*"', '""', line)


def _network_pattern(token: str) -> str:
    """A bare command name is matched as a word, so `capture` is not `apt` and
    `lavapipe` is not `pip`."""
    if re.fullmatch(r"[A-Za-z]+", token):
        return rf"\b{re.escape(token)}\b"
    return re.escape(token)


def _scanned_line(line: str) -> str:
    """The part of a Makefile line that could be a command: string literals blanked
    out as prose, and -- outside recipe lines, where make hands the ``#`` to the
    shell -- make comments removed."""
    if line.startswith("\t"):
        return _unquoted(line)
    return _unquoted(re.sub(r"#.*$", "", line))


@pytest.mark.parametrize("path", (TTF, LICENSE, CHARSET), ids=lambda p: p.name)
def test_font_file_exists_and_is_non_empty(path: Path) -> None:
    """The acceptance criterion: the TTF, its licence and the charset file are all
    committed under data/fonts/ and none of them is an empty placeholder."""
    assert path.is_file(), f"{path.relative_to(ROOT)} is not committed"
    assert path.stat().st_size > 0, f"{path.relative_to(ROOT)} is empty"


def test_ttf_carries_a_truetype_sfnt_header() -> None:
    """The committed TTF is a real font file, not a copy of something else: its first
    four bytes are an sfnt header."""
    head = TTF.read_bytes()[:4]
    assert head in SFNT_MAGICS, (
        f"{TTF.relative_to(ROOT)} does not start with an sfnt header: {head!r}"
    )


def test_no_generated_font64_is_committed() -> None:
    """The .font64 mkfont generates is a staged build output (rom/filesystem/), never
    committed data: nothing under data/ may carry one."""
    committed = sorted(p.relative_to(DATA_DIR) for p in DATA_DIR.rglob("*.font64"))
    assert not committed, f"generated .font64 files are committed under data/: {committed}"


def test_licence_names_the_dejavu_font_license() -> None:
    """The licence file states which licence the font carries: the DejaVu Font
    License, derived from Bitstream Vera -- the two names a shipper has to see."""
    text = LICENSE.read_text(encoding="utf-8")
    assert "DejaVu Font License" in text, (
        "data/fonts/LICENSE does not name the DejaVu Font License"
    )
    assert "Bitstream Vera" in text, (
        "data/fonts/LICENSE does not name Bitstream Vera, the font it is derived from"
    )


def test_licence_records_that_its_text_was_transcribed() -> None:
    """The local font install ships no licence file, so the licence text was
    transcribed; the file says so and names where the text came from, instead of
    passing the text off as shipped."""
    text = LICENSE.read_text(encoding="utf-8").lower()
    assert "transcribed" in text, "data/fonts/LICENSE does not record that it was transcribed"
    assert "fonts-dejavu-core/copyright" in text, (
        "data/fonts/LICENSE does not name the local file its text was transcribed from"
    )


def test_charset_covers_the_printed_glyphs() -> None:
    """Every glyph the ROM prints in the panel font is in the charset file, so
    `mkfont --charset` builds a font that can print all of them."""
    glyphs = {char for char in CHARSET.read_text(encoding="utf-8") if char != "\n"}
    missing = PRINTED_GLYPHS - glyphs
    assert not missing, f"data/fonts/panel-charset.txt is missing glyphs: {sorted(missing)}"


def test_charset_carries_no_glyph_beyond_the_printed_set() -> None:
    """The charset lists exactly the glyphs the ROM prints and no others: every extra
    codepoint would grow the generated .font64 for a glyph nothing draws."""
    glyphs = {char for char in CHARSET.read_text(encoding="utf-8") if char != "\n"}
    extra = glyphs - PRINTED_GLYPHS
    assert not extra, f"data/fonts/panel-charset.txt carries glyphs nothing prints: {sorted(extra)}"


@pytest.mark.parametrize(
    "rel",
    ("fonts/DejaVuSansMono.ttf", "fonts/LICENSE", "fonts/panel-charset.txt"),
)
def test_every_committed_font_file_has_a_provenance_row(rel: str) -> None:
    """Each committed file under data/fonts/ carries a File/What/Source/Licence row in
    data/README.md in the style of the constellations rows, and the row names both the
    source and the licence -- no empty cells."""
    row = _readme_row(rel)
    cells = [cell.strip() for cell in row.split("|")[1:-1]]
    assert len(cells) == 4, f"the {rel} row is not a four-column row: {row}"
    assert cells[2], f"the {rel} row names no source: {row}"
    assert cells[3], f"the {rel} row names no licence: {row}"


def test_every_file_under_data_fonts_has_a_readme_row() -> None:
    """The provenance table covers the whole directory, not just the three files this
    ticket names: a fourth file committed under data/fonts/ without a row fails."""
    committed = sorted(
        path.relative_to(FONT_DIR).as_posix() for path in FONT_DIR.rglob("*") if path.is_file()
    )
    assert committed, "data/fonts/ holds no files to check"
    for rel in committed:
        _readme_row(f"fonts/{rel}")


def test_readme_names_the_font_licence() -> None:
    """data/README.md itself names the licence the TTF carries, the way the
    constellations rows name BSD-3-Clause."""
    assert "DejaVu Font License" in _readme_text(), (
        "data/README.md does not name the licence the font carries"
    )


@pytest.mark.parametrize("makefile", (MAKEFILE, ROM_MAKEFILE), ids=lambda p: p.name)
def test_no_build_target_downloads_the_font(makefile: Path) -> None:
    """The TTF reaches the repo only by a local copy: no build target in the root
    Makefile or rom/Makefile carries a fetch or package-manager token, in the same
    network-token style the Makefile gate tests hold the recipes to."""
    text = makefile.read_text(encoding="utf-8")
    offenders: list[str] = []
    for line in text.splitlines():
        scanned = _scanned_line(line)
        offenders.extend(
            token
            for token in NETWORK_TOKENS
            if re.search(_network_pattern(token), scanned)
        )
    assert not offenders, f"{makefile.relative_to(ROOT)} would reach the network via {offenders}"
