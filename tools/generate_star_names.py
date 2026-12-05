"""Generate the committed 25-row bright-star name table (docs/specs/N64P-6-prd.yaml US-3).

What this writes
----------------

The table is committed source, not a build product: the rows live in
``src/render/starfield.c`` between the ``BEGIN``/``END GENERATED STAR NAME
TABLE`` markers, and this tool is the only thing that writes that block.  Run
with ``python3 tools/generate_star_names.py`` it regenerates the block from the
shipped catalog and splices it into ``src/render/starfield.c``; with
``--check`` it writes nothing and exits 1 when the committed block is not
exactly what the catalog gives -- the drift gate convention
``tools/pack_catalog.py`` and ``tools/generate_vectors.py`` use.

Every number in the block comes from ``data/bsc5.dat.gz`` through
:mod:`skymodel.catalog`, never from memory: the HR, the J2000 RA hours and Dec
degrees are the catalog record's own, and the coordinates are written as the
nearest float32 (nine significant digits, so the C literal reads back bit for
bit as the same binary32).  The proper names are the curated mapping below --
they are curation, not catalog data: BSC5 names stars by Bayer/Flamsteed
designation, and the table is the HR-to-proper-name bridge the label pass
reads.

What gets selected
------------------

The candidates are the catalog records with ``vmag < 2.5`` whose HR the curated
mapping names.  The curated anchor set is the HRs the repo already commits in
tests -- ``tests/test_oracle_stars.py`` STAR_SAMPLE (20 HRs) plus
``tests/test_vectors.py`` MANDATORY_HRS (424 Polaris) -- and the selection
starts from those anchors and completes the set to exactly 25 rows by
``(vmag, hr)`` order, the total order the packed catalog commits.  Every row is
then inside the packer's 6.5 magnitude cut (``tools/pack_catalog.py``
DEFAULT_LIMIT_MAG), so every named star is guaranteed to be in ``stars.bin``
and drawn.

One anchor is deliberately not a row: HR 1325 (40 Omi2 Eri, "Bekda") carries
Vmag 4.43 in the shipped catalog, outside the ``vmag < 2.5`` filter every row
must pass, so the filter drops it and the completion takes the next five
brightest named stars instead.  The mapping keeps its name so the exclusion is
a documented decision rather than a forgotten anchor.

Run with ``python3 tools/generate_star_names.py --check`` to gate the committed
table without writing anything.
"""

from __future__ import annotations

import argparse
import math
import struct
import sys
from pathlib import Path
from typing import TYPE_CHECKING

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"

if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from skymodel import catalog as catalog_module  # noqa: E402
from skymodel import precision  # noqa: E402

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence

    from skymodel.catalog import StarRecord

__all__ = [
    "BEGIN_MARKER",
    "CATALOG_PATH",
    "END_MARKER",
    "MAG_CUT",
    "PROPER_NAMES",
    "SEED_HRS",
    "STARFIELD_C",
    "TABLE_COUNT",
    "StarNameError",
    "check",
    "committed_block",
    "main",
    "render_block",
    "select_rows",
    "splice_block",
]

CATALOG_PATH = ROOT / "data" / "bsc5.dat.gz"

#: The committed table's home: the generated block is spliced into this file.
STARFIELD_C = ROOT / "src" / "render" / "starfield.c"

#: The number of rows the table holds, and the number
#: ``STARFIELD_STAR_NAME_COUNT`` in ``src/render/starfield.h`` states.  The
#: generator refuses to emit a table of any other size, and the host test
#: refuses a committed table that disagrees with it.
TABLE_COUNT = 25

#: The magnitude filter every row must pass: strictly brighter than this.  It
#: sits far inside the packer's 6.5 cut (``tools/pack_catalog.py``
#: DEFAULT_LIMIT_MAG), so every selected star is guaranteed to be packed into
#: ``stars.bin`` and drawn (docs/specs/N64P-6-prd.yaml US-3).
MAG_CUT = 2.5

#: The markers that bound the generated block inside ``src/render/starfield.c``.
#: The block runs from the BEGIN marker line through the END marker line.
BEGIN_MARKER = "/* BEGIN GENERATED STAR NAME TABLE */"
END_MARKER = "/* END GENERATED STAR NAME TABLE */"

#: The curated HR-to-proper-name mapping: HR number to the widely known proper
#: name the label pass draws.  Seeded from the HRs the repo already commits in
#: tests -- ``tests/test_oracle_stars.py`` STAR_SAMPLE and
#: ``tests/test_vectors.py`` MANDATORY_HRS -- plus the five brightest named
#: stars the ``(vmag, hr)`` completion then selects, so the candidate set is
#: exactly ``TABLE_COUNT + 1`` rows and the completion has no freedom left in
#: it.  HR 1325 is the seed the magnitude filter drops (see the module
#: docstring); the other 25 all have ``vmag < 2.5``.
PROPER_NAMES: dict[int, str] = {
    # The curated anchor set: STAR_SAMPLE's 20 HRs ...
    472: "Achernar",
    1017: "Mirfak",
    1325: "Bekda",  # Vmag 4.43: kept as an anchor, dropped by the MAG_CUT filter
    1457: "Aldebaran",
    1708: "Capella",
    1713: "Rigel",
    2061: "Betelgeuse",
    2326: "Canopus",
    2491: "Sirius",
    2943: "Procyon",
    2990: "Pollux",
    3982: "Regulus",
    4905: "Alkaid",
    5056: "Spica",
    5340: "Arcturus",
    5459: "Rigil Kentaurus",
    6134: "Antares",
    6527: "Shaula",
    7001: "Vega",
    7557: "Altair",
    # ... and MANDATORY_HRS' Polaris, which STAR_SAMPLE does not carry.
    424: "Polaris",
    # The five brightest named stars the completion selects, in (vmag, hr) order.
    5267: "Hadar",  # Beta Centauri, Vmag 0.61
    8728: "Fomalhaut",  # Alpha PsA, Vmag 1.16
    4853: "Mimosa",  # Beta Crucis, Vmag 1.25
    7924: "Deneb",  # Alpha Cyg, Vmag 1.25
    4730: "Acrux",  # Alpha Crucis, Vmag 1.33
}

#: The curated anchor HRs: the seed the selection starts from, i.e. the union of
#: ``tests/test_oracle_stars.py`` STAR_SAMPLE's HRs and
#: ``tests/test_vectors.py`` MANDATORY_HRS.  ``tests/test_star_names.py`` pins
#: this set against the two test modules, so the seed cannot drift from them.
SEED_HRS: frozenset[int] = frozenset(
    {472, 1017, 1325, 1457, 1708, 1713, 2061, 2326, 2491, 2943, 2990, 3982, 4905,
     5056, 5340, 5459, 6134, 6527, 7001, 7557, 424}
)


class StarNameError(ValueError):
    """A selection or render step that cannot produce the committed table."""


def _f32_literal(value: float, what: str) -> str:
    """Return *value* as a C float32 literal, refusing anything that is not one.

    The value is rounded to the nearest binary32 first (the way the console and
    the host harness store it) and printed with nine significant digits, which
    is enough to read back bit for bit; the round trip through ``struct`` is
    checked here so a literal that would not survive the C compiler is a hard
    failure naming its star, not a coordinate that drifts on screen.
    """
    try:
        rounded = precision.f32(value)
    except OverflowError as exc:
        raise StarNameError(
            f"generate_star_names: {what} = {value!r} is not a float32: {exc}"
        ) from exc
    if not math.isfinite(rounded):
        raise StarNameError(f"generate_star_names: {what} = {value!r} is not finite")
    literal = f"{rounded:.9g}"
    if struct.unpack("<f", struct.pack("<f", float(literal)))[0] != rounded:
        raise StarNameError(
            f"generate_star_names: {what} = {value!r} does not read back as the float32 "
            f"{rounded!r} through the literal {literal!r}"
        )
    return literal + "f"


def select_rows(records: Iterable[StarRecord]) -> tuple[StarRecord, ...]:
    """Return the 25 table rows, resolved from *records*, in ``(vmag, hr)`` order.

    The candidates are the records with ``vmag < MAG_CUT`` whose HR
    :data:`PROPER_NAMES` names.  The selection starts from the curated anchor
    set :data:`SEED_HRS` and completes it to :data:`TABLE_COUNT` rows with the
    brightest remaining candidates in ``(vmag, hr)`` order -- the total order
    :func:`skymodel.catalog.brightest` and ``tools/pack_catalog.py`` commit --
    so two runs over the same catalog give the same rows in the same order.

    Every anchor HR must resolve through :func:`skymodel.catalog.by_hr`; an
    anchor that does not, or one inside the magnitude cut that the mapping does
    not name, or a final selection whose size is not :data:`TABLE_COUNT`, is a
    :class:`StarNameError` naming the HR rather than a silent drop.

    :raises StarNameError: on any of the failures above, or on a selected row
    whose position or magnitude cannot be a finite float32.
    """
    all_records = list(records)
    anchors: list[StarRecord] = []
    for hr in sorted(SEED_HRS):
        record = catalog_module.by_hr(all_records, hr)
        if record is None:
            raise StarNameError(f"generate_star_names: anchor HR {hr} is not in the catalog")
        if record.vmag < MAG_CUT and hr not in PROPER_NAMES:
            raise StarNameError(
                f"generate_star_names: anchor HR {hr} (Vmag {record.vmag}) is inside the "
                f"{MAG_CUT} cut but the curated mapping does not name it"
            )
        if record.vmag < MAG_CUT:
            anchors.append(record)

    candidates = [
        record for record in all_records
        if record.vmag < MAG_CUT and record.hr in PROPER_NAMES
    ]
    chosen = {record.hr: record for record in anchors}
    completion = sorted(
        (record for record in candidates if record.hr not in chosen),
        key=lambda record: (record.vmag, record.hr),
    )
    needed = TABLE_COUNT - len(chosen)
    if needed < 0:
        raise StarNameError(
            f"generate_star_names: the anchor set holds {len(chosen)} rows under "
            f"Vmag {MAG_CUT}, more than the {TABLE_COUNT}-row table"
        )
    for record in completion[:needed]:
        chosen[record.hr] = record

    rows = sorted(chosen.values(), key=lambda record: (record.vmag, record.hr))
    if len(rows) != TABLE_COUNT:
        raise StarNameError(
            f"generate_star_names: the selection holds {len(rows)} rows, not {TABLE_COUNT}"
        )
    for record in rows:
        # The literals are checked at render time too; this is the same refusal
        # at selection time, so a broken record is named before any block exists.
        _f32_literal(record.ra_hours, f"HR {record.hr} ra_hours")
        _f32_literal(record.dec_degrees, f"HR {record.hr} dec_degrees")
        _f32_literal(record.vmag, f"HR {record.hr} vmag")
    return tuple(rows)


def render_block(rows: Sequence[StarRecord]) -> str:
    """Return the generated C block for *rows*, markers included.

    Pure and deterministic: no clock, no paths, no host anything, so two calls
    over the same rows give byte-identical text, which is what ``--check``
    compares against the committed block.
    """
    if len(rows) != TABLE_COUNT:
        raise StarNameError(
            f"generate_star_names: cannot render a block for {len(rows)} rows, "
            f"the table holds {TABLE_COUNT}"
        )
    lines = [
        BEGIN_MARKER,
        "/* The 25 committed bright-star name rows of docs/specs/N64P-6-prd.yaml",
        " * US-3, generated by tools/generate_star_names.py from data/bsc5.dat.gz",
        " * through src/skymodel/catalog.py: every HR resolves by catalog lookup, every",
        " * row carries a curated proper name, and the J2000 RA hours and Dec degrees",
        " * are the catalog record's own rounded to the nearest float32 (nine",
        " * significant digits, so each literal reads back bit for bit).  Ordered by",
        " * (vmag, hr), the total order the packed catalog commits.  Every row is",
        " * inside the packer's 6.5 magnitude cut, so every named star is in",
        " * stars.bin and drawn.  Do not edit this block by hand: rerun the",
        " * generator. */",
        "const struct star_name_entry",
        "starfield_star_names[STARFIELD_STAR_NAME_COUNT] = {",
    ]
    for record in rows:
        name = PROPER_NAMES[record.hr]
        ra = _f32_literal(record.ra_hours, f"HR {record.hr} ra_hours")
        dec = _f32_literal(record.dec_degrees, f"HR {record.hr} dec_degrees")
        lines.append(f'    {{ {record.hr}, "{name}", {ra}, {dec} }},')
    lines.append("};")
    lines.append(END_MARKER)
    return "\n".join(lines) + "\n"


def committed_block(source: str) -> str:
    """Return the generated block committed in *source*, markers included.

    :raises StarNameError: when the markers are missing or not exactly one of
    each, i.e. when the file is not the shape the generator splices into.
    """
    begins = [index for index in range(len(source)) if source.startswith(BEGIN_MARKER, index)]
    ends = [index for index in range(len(source)) if source.startswith(END_MARKER, index)]
    if len(begins) != 1 or len(ends) != 1:
        raise StarNameError(
            f"generate_star_names: expected exactly one {BEGIN_MARKER} and one {END_MARKER} "
            f"in the committed source, found {len(begins)} and {len(ends)}"
        )
    if ends[0] < begins[0]:
        raise StarNameError("generate_star_names: the END marker precedes the BEGIN marker")
    start = source.rfind("\n", 0, begins[0]) + 1
    finish = source.find("\n", ends[0])
    if finish < 0:
        finish = len(source)
    else:
        finish += 1
    return source[start:finish]


def splice_block(source: str, block: str) -> str:
    """Return *source* with its committed generated block replaced by *block*."""
    old = committed_block(source)
    if old == block:
        return source
    return source.replace(old, block, 1)


def check(block: str, target: Path) -> int:
    """Compare *block* with the generated block committed in *target*; 0 when equal."""
    if not target.is_file():
        print(f"MISSING {target}: the generated star name table is not committed there")
        return 1
    committed = committed_block(target.read_text(encoding="utf-8"))
    if committed == block:
        print(f"OK {target}: the committed star name table is unchanged")
        return 0
    print(f"DRIFT {target}: the committed star name table is not what the catalog gives")
    print("DRIFT rerun 'python3 tools/generate_star_names.py' to regenerate the block")
    return 1


def main(argv: Sequence[str] | None = None) -> int:
    """Regenerate the committed table, or gate it with --check."""
    parser = argparse.ArgumentParser(
        description=(
            "Regenerate the 25-row bright-star name table committed between the "
            "generated-block markers of src/render/starfield.c: the candidates are "
            "the BSC5 records with vmag < 2.5 that the curated proper-name mapping "
            "names, the curated anchor HRs seed the selection, and the set is "
            "completed to exactly 25 rows by (vmag, hr) order.  With --check it "
            "writes nothing and exits 1 on any drift against the committed block."
        )
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="write nothing; exit 1 if the committed block is not what the catalog gives",
    )
    arguments = parser.parse_args(argv)

    records = catalog_module.load_catalog(CATALOG_PATH)
    rows = select_rows(records)
    block = render_block(rows)

    if arguments.check:
        return check(block, STARFIELD_C)

    source = STARFIELD_C.read_text(encoding="utf-8")
    updated = splice_block(source, block)
    if updated == source:
        print(f"unchanged {STARFIELD_C}: the committed block already is what the catalog gives")
        return 0
    STARFIELD_C.write_text(updated, encoding="utf-8")
    print(f"wrote {STARFIELD_C}: {TABLE_COUNT} star name rows regenerated")
    return 0


if __name__ == "__main__":
    sys.exit(main())
