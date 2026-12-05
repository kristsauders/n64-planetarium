"""Checks for the committed 25-row bright-star name table (docs/specs/N64P-6-prd.yaml US-3).

The table is the HR-to-proper-name bridge the label pass reads, and it is
committed source: the rows live between the generated-block markers of
``src/render/starfield.c``, written by ``tools/generate_star_names.py`` from
``data/bsc5.dat.gz`` through ``src/skymodel/catalog.py``.  What is asserted
here is everything the ROM and the generator both rely on and cannot check
themselves:

*   the table holds exactly 25 rows, with no duplicate HR, and the row count
    ``src/render/starfield.h`` states for it is the same 25;
*   every HR resolves through :func:`skymodel.catalog.by_hr`, its record's
    Vmag is below the 2.5 filter the generator applies (and therefore inside
    the packer's 6.5 cut, so the star is in ``stars.bin`` and drawn), and the
    row's RA/Dec is the catalog record's J2000 place within 1e-3 degrees;
*   the rows are in ``(vmag, hr)`` order, the total order the packed catalog
    commits, and carry the curated proper names;
*   the curated anchor set -- ``tests/test_oracle_stars.py`` STAR_SAMPLE plus
    ``tests/test_vectors.py`` MANDATORY_HRS -- is in the table, with the one
    anchor the magnitude filter drops (HR 1325, Vmag 4.43) documented as
    excluded rather than forgotten;
*   the committed block is exactly what the generator gives for the shipped
    catalog: the drift gate, in the convention ``tools/pack_catalog.py``'s
    ``--check`` uses, so a hand-edited row fails here instead of on screen.

Run with: ``python3 -m pytest -q tests/test_star_names.py``.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
TOOLS = ROOT / "tools"

if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

import generate_star_names as gen  # noqa: E402
from skymodel import catalog as catalog_module  # noqa: E402
from test_oracle_stars import STAR_SAMPLE  # noqa: E402
from test_vectors import MANDATORY_HRS  # noqa: E402

STARFIELD_C = ROOT / "src" / "render" / "starfield.c"
STARFIELD_H = ROOT / "src" / "render" / "starfield.h"

#: The tolerance the PRD states for a row against its catalog record: the
#: float32 rounding of a J2000 RA or Dec is under 1e-5 degrees, so 1e-3
#: degrees is four orders of slack and a mis-sliced column or a hand-typed
#: coordinate is what actually trips it.
TOL_ROW_DEGREES = 1e-3

#: Hours of RA per degree of angle, for comparing an RA-hours field against a
#: Dec field in one unit.
DEGREES_PER_HOUR = 15.0

#: The magnitude cut every row must pass, and the packer's cut that makes the
#: row's star guaranteed-present in stars.bin.
ROW_MAG_CUT = 2.5
PACKED_MAG_CUT = 6.5

#: One table row as the committed C source states it: HR, proper name, RA hours
#: and Dec degrees, the two coordinates as float32 literals.
ROW_RE = re.compile(r'\{\s*(\d+),\s*"([^"]*)",\s*(-?[0-9.]+)f,\s*(-?[0-9.]+)f\s*\}')

#: The row count src/render/starfield.h states for the table.
COUNT_RE = re.compile(r"#define\s+STARFIELD_STAR_NAME_COUNT\s+(\d+)")

#: The anchor the magnitude filter drops: HR 1325 (40 Omi2 Eri, "Bekda") carries
#: Vmag 4.43 in the shipped catalog, outside the 2.5 filter every row passes.
DROPPED_ANCHOR_HR = 1325


def _committed_source() -> str:
    assert STARFIELD_C.is_file(), "src/render/starfield.c does not exist"
    return STARFIELD_C.read_text(encoding="utf-8")


def _committed_block() -> str:
    """The generated block of the committed source, markers included."""
    return gen.committed_block(_committed_source())


def _parsed_rows() -> list[tuple[int, str, float, float]]:
    """The committed table's rows as ``(hr, name, ra_hours, dec_degrees)``."""
    block = _committed_block()
    parsed = [
        (int(hr), name, float(ra), float(dec))
        for hr, name, ra, dec in ROW_RE.findall(block)
    ]
    # Every row the block holds is a parsed row: a line that does not match the
    # row shape is a malformed table, not a row this parser may skip.
    assert block.count("},") == len(parsed), (
        f"the committed block holds {block.count('},')} row endings but {len(parsed)} "
        "rows match the row shape"
    )
    return parsed


@pytest.fixture(scope="module")
def rows() -> list[tuple[int, str, float, float]]:
    return _parsed_rows()


def test_table_holds_exactly_25_rows(rows):
    assert len(rows) == 25, f"the committed table holds {len(rows)} rows, not 25"
    assert gen.TABLE_COUNT == 25, "the generator does not state the 25-row table"
    header = STARFIELD_H.read_text(encoding="utf-8")
    match = COUNT_RE.search(header)
    assert match is not None, "src/render/starfield.h states no STARFIELD_STAR_NAME_COUNT"
    assert int(match.group(1)) == 25, (
        f"src/render/starfield.h states {match.group(1)} rows, not 25"
    )
    assert "starfield_star_names[STARFIELD_STAR_NAME_COUNT]" in header, (
        "src/render/starfield.h does not expose the table with its row count"
    )
    assert "extern const struct star_name_entry starfield_star_names" in header, (
        "src/render/starfield.h does not declare the committed table"
    )
    assert "const struct star_name_entry\n" in _committed_source() and (
        "starfield_star_names[STARFIELD_STAR_NAME_COUNT] = {" in _committed_source()
    ), "src/render/starfield.c does not define the table with the header's row count"


def test_no_duplicate_hr(rows):
    hrs = [hr for hr, _, _, _ in rows]
    duplicates = sorted({hr for hr in hrs if hrs.count(hr) > 1})
    assert not duplicates, f"the committed table repeats HR {duplicates}"


def test_every_hr_resolves_and_is_below_the_magnitude_cut(rows, catalog):
    for hr, _name, _ra, _dec in rows:
        record = catalog_module.by_hr(catalog, hr)
        assert record is not None, f"HR {hr} is not in the shipped catalog"
        assert record.vmag < ROW_MAG_CUT, (
            f"HR {hr} ({record.name}) has Vmag {record.vmag}, not below {ROW_MAG_CUT}"
        )
        # The PRD's guarantee: inside the packer's cut, so the star is in
        # stars.bin and drawn (tools/pack_catalog.py DEFAULT_LIMIT_MAG).
        assert record.vmag < PACKED_MAG_CUT, (
            f"HR {hr} is outside the {PACKED_MAG_CUT} packed cut and cannot be drawn"
        )


def test_coordinates_match_the_catalog_within_one_milli_degree(rows, catalog):
    for hr, _name, ra_hours, dec_degrees in rows:
        record = catalog_module.by_hr(catalog, hr)
        assert record is not None, f"HR {hr} is not in the shipped catalog"
        ra_error = abs(ra_hours - record.ra_hours) * DEGREES_PER_HOUR
        dec_error = abs(dec_degrees - record.dec_degrees)
        assert ra_error <= TOL_ROW_DEGREES, (
            f"HR {hr} RA {ra_hours} h is {ra_error} degrees from the catalog's "
            f"{record.ra_hours} h"
        )
        assert dec_error <= TOL_ROW_DEGREES, (
            f"HR {hr} Dec {dec_degrees} deg is {dec_error} degrees from the catalog's "
            f"{record.dec_degrees} deg"
        )


def test_rows_are_in_vmag_hr_order(rows, catalog):
    keys = []
    for hr, _name, _ra, _dec in rows:
        record = catalog_module.by_hr(catalog, hr)
        assert record is not None, f"HR {hr} is not in the shipped catalog"
        keys.append((record.vmag, hr))
    assert keys == sorted(keys), f"the committed rows are not in (vmag, hr) order: {keys}"


def test_rows_carry_the_curated_proper_names(rows):
    for hr, name, _ra, _dec in rows:
        assert name, f"HR {hr} carries an empty proper name"
        assert name == gen.PROPER_NAMES[hr], (
            f"HR {hr} is committed as {name!r}, the curated mapping names "
            f"{gen.PROPER_NAMES[hr]!r}"
        )
    assert set(gen.PROPER_NAMES) >= gen.SEED_HRS, (
        "the curated mapping does not name every anchor HR"
    )


def test_the_seed_mapping_is_the_committed_test_anchors():
    sample_hrs = {hr for hr, _name in STAR_SAMPLE}
    assert sample_hrs | set(MANDATORY_HRS) == gen.SEED_HRS, (
        f"the generator's anchor set is {sorted(gen.SEED_HRS)}, the committed test "
        f"anchors are {sorted(sample_hrs | set(MANDATORY_HRS))}"
    )
    assert 424 in gen.SEED_HRS and 424 in MANDATORY_HRS, "Polaris is not an anchor"


def test_anchor_stars_are_in_the_table_and_the_dropped_one_is_not(rows, catalog):
    table_hrs = {hr for hr, _, _, _ in rows}
    sample_hrs = {hr for hr, _name in STAR_SAMPLE}
    expected = (sample_hrs | set(MANDATORY_HRS)) - {DROPPED_ANCHOR_HR}
    missing = sorted(expected - table_hrs)
    assert not missing, f"anchor stars missing from the committed table: HR {missing}"
    dropped = catalog_module.by_hr(catalog, DROPPED_ANCHOR_HR)
    assert dropped is not None, f"HR {DROPPED_ANCHOR_HR} is not in the shipped catalog"
    assert DROPPED_ANCHOR_HR not in table_hrs, (
        f"HR {DROPPED_ANCHOR_HR} is in the table despite Vmag {dropped.vmag}"
    )
    assert dropped.vmag >= ROW_MAG_CUT, (
        f"HR {DROPPED_ANCHOR_HR} has Vmag {dropped.vmag}, below the {ROW_MAG_CUT} cut: "
        "the documented exclusion no longer holds"
    )


def test_committed_table_matches_the_generator(rows, catalog):
    regenerated = gen.render_block(gen.select_rows(catalog))
    committed = _committed_block()
    assert committed == regenerated, (
        "the committed table in src/render/starfield.c is not what "
        "tools/generate_star_names.py gives for data/bsc5.dat.gz; rerun the generator"
    )
    # Determinism: the same catalog gives the same rows and the same block, twice.
    again = gen.select_rows(catalog)
    assert gen.render_block(again) == regenerated
    assert [record.hr for record in again] == [hr for hr, _, _, _ in rows]


def test_generator_selection_is_a_pure_function_of_the_catalog(catalog):
    forwards = gen.select_rows(catalog)
    backwards = gen.select_rows(list(reversed(catalog)))
    assert [record.hr for record in forwards] == [record.hr for record in backwards], (
        "the selection depends on the order the catalog was read in"
    )
