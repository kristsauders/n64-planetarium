"""Checks for the committed constellation full-name table (docs/specs/N64P-6-prd.yaml US-4).

The table is the feature-id-to-full-name bridge the label pass draws
constellation text from -- the full IAU name, never the three-letter id --
and it is committed source: the rows live between the generated-block markers
of ``src/render/starfield.c``, written by
``tools/generate_constellation_names.py`` from
``data/constellations/constellations.lines.json`` through the same reader
``tests/test_constellation_pack.py`` reuses, whose own ``document`` and
``features`` fixtures this file imports.  What is asserted here is everything
the ROM and the generator both rely on and cannot check themselves:

*   every feature id in the committed GeoJSON has exactly one full-name row,
    no row names an id the JSON does not carry, and the row count is the
    JSON's own distinct-id count -- derived from the file here, never
    hard-coded, and the same number ``src/render/starfield.h`` states for the
    table and the same count the table's C definition is bounded by.  The
    committed file's features carry fewer distinct ids than features:
    ``Ser`` (Serpens) appears twice, as the head and tail line groups, and
    the table holds one row per id, not per feature, so the two groups'
    committed endpoint directions are all averaged into the single Serpens
    anchor;
*   every committed anchor is within 0.01 degrees of the normalised spherical
    mean of that id's committed endpoint directions, recomputed here from the
    JSON rather than from the generator, so a hand-edited or mis-derived
    anchor fails instead of drawing the label in the wrong place;
*   every committed anchor is a finite float32 inside the RA/Dec ranges the
    table states, and every row carries a non-empty curated full name -- the
    generator's mapping's own;
*   the curated mapping and the JSON's ids match exactly, in both directions,
    and the committed block is exactly what the generator gives for the
    committed JSON: the drift gate, in the convention
    ``tools/generate_star_names.py``'s ``--check`` uses, so a hand-edited row
    fails here instead of on screen.

The displayed text itself is the label pass's (EPIC-3); this gate is what
makes it able to draw the full name for every stick figure's id.

Run with: ``python3 -m pytest -q tests/test_constellation_names.py``.
"""

from __future__ import annotations

import math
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

import generate_constellation_names as gen  # noqa: E402
import test_constellation_pack as pack_gate  # noqa: E402
from skymodel import coordinates  # noqa: E402

# The committed JSON and its two readers, reused from the constellation
# packer's own gate rather than restated here: `document` is that file's JSON
# reader (the committed GeoJSON as it reads it), and `features` the stick
# figures the packer's validated reader gives from it.  Bound under their own
# names so this file's tests ask for them as fixtures, and nothing else is
# pulled in, so importing the gate does not re-collect its tests.
document = pack_gate.document
features = pack_gate.features

STARFIELD_C = ROOT / "src" / "render" / "starfield.c"
STARFIELD_H = ROOT / "src" / "render" / "starfield.h"

#: The tolerance the PRD states for an anchor against the spherical mean of
#: its feature's committed endpoints.  The float32 rounding of an anchor
#: literal is under 1e-5 degrees, so 0.01 degrees is slack for the rounding
#: and tight enough that a mis-sliced column, a wrong feature's endpoints or
#: a hand-typed coordinate is what actually trips it.
TOL_ANCHOR_DEGREES = 0.01

#: One table row as the committed C source states it: feature id, full name,
#: anchor RA hours and Dec degrees, the two coordinates as float32 literals.
ROW_RE = re.compile(r'\{\s*"([^"]*)",\s*"([^"]*)",\s*(-?[0-9.]+)f,\s*(-?[0-9.]+)f\s*\}')

#: The row count src/render/starfield.h states for the table.
COUNT_RE = re.compile(r"#define\s+STARFIELD_CONSTELLATION_NAME_COUNT\s+(\d+)")


def _json_feature_ids(document: dict[str, object]) -> list[str]:
    """The committed JSON's feature ids, in first-appearance order.

    The ids the table is keyed by, counted straight out of the file: the
    expected row count is this list's length, never a number written here.
    """
    ids: list[str] = []
    for feature in document["features"]:  # type: ignore[index]
        feature_id = feature["id"]  # type: ignore[index]
        assert isinstance(feature_id, str) and feature_id, (
            "a committed feature carries no string id"
        )
        if feature_id not in ids:
            ids.append(feature_id)
    return ids


def _spherical_mean(points: list[tuple[float, float]]) -> tuple[float, float]:
    """The normalised spherical mean of ``(RA degrees, Dec)`` directions, in doubles.

    The same rule the generator documents -- every committed endpoint
    direction of the id's feature(s) turned into a unit vector, summed and
    normalised -- recomputed here from the JSON, so the committed literals
    are cross-checked against the file and not against the tool that wrote
    them.  The mean direction comes back as ``(ra_hours, dec_degrees)``:
    declination through ``atan2`` of the z component over the horizontal
    magnitude (accurate at the poles), right ascension wrapped into
    ``[0, 360)`` degrees and divided by 15 into ``[0, 24)`` hours.
    """
    sum_x = sum_y = sum_z = 0.0
    for ra_degrees, dec_degrees in points:
        ra_radians = math.radians(ra_degrees)
        dec_radians = math.radians(dec_degrees)
        cos_dec = math.cos(dec_radians)
        sum_x += cos_dec * math.cos(ra_radians)
        sum_y += cos_dec * math.sin(ra_radians)
        sum_z += math.sin(dec_radians)
    total = float(len(points))
    sum_x /= total
    sum_y /= total
    sum_z /= total
    length = math.sqrt(sum_x * sum_x + sum_y * sum_y + sum_z * sum_z)
    assert length > 0.0, "the feature's endpoint directions cancel to the zero vector"
    unit_x = sum_x / length
    unit_y = sum_y / length
    unit_z = sum_z / length
    dec_degrees = math.degrees(math.atan2(unit_z, math.hypot(unit_x, unit_y)))
    ra_hours = (math.degrees(math.atan2(unit_y, unit_x)) % 360.0) / 15.0
    return (ra_hours, dec_degrees)


@pytest.fixture(scope="module")
def rows() -> list[tuple[str, str, float, float]]:
    """The committed table's rows as ``(id, full name, ra_hours, dec_degrees)``."""
    assert STARFIELD_C.is_file(), "src/render/starfield.c does not exist"
    block = gen.committed_block(STARFIELD_C.read_text(encoding="utf-8"))
    parsed = [
        (feature_id, name, float(ra), float(dec))
        for feature_id, name, ra, dec in ROW_RE.findall(block)
    ]
    # Every row the block holds is a parsed row: a line that does not match the
    # row shape is a malformed table, not a row this parser may skip.
    assert block.count("},") == len(parsed), (
        f"the committed block holds {block.count('},')} row endings but {len(parsed)} "
        "rows match the row shape"
    )
    return parsed


@pytest.fixture(scope="module")
def anchors(features: tuple[object, ...]) -> dict[str, tuple[float, float]]:
    """Each feature id's spherical-mean anchor, from the JSON's own endpoints.

    The features sharing an id contribute all of their committed points, in
    file order, to that id's one mean -- the grouping the table's one-row-per-id
    rule forces, and the one the generator documents.
    """
    grouped: dict[str, list[tuple[float, float]]] = {}
    for feature in features:
        feature_id = feature.feature_id
        assert isinstance(feature_id, str) and feature_id, (
            "a committed feature carries no id"
        )
        points = [
            (point.ra_degrees, point.dec_degrees)
            for line in feature.lines
            for point in line
        ]
        grouped.setdefault(feature_id, []).extend(points)
    return {feature_id: _spherical_mean(points) for feature_id, points in grouped.items()}


# ---------------------------------------------------------------------------
# One row per feature id, and no row the JSON does not carry
# ---------------------------------------------------------------------------


def test_every_feature_id_has_exactly_one_row(rows, document) -> None:
    """The table's ids are the JSON's distinct feature ids, each exactly once.

    The expected count is the JSON's own, counted here: the committed file's
    features carry more features than ids -- Serpens appears twice -- and the
    table answers with one row per id.
    """
    json_ids = _json_feature_ids(document)
    row_ids = [feature_id for feature_id, _name, _ra, _dec in rows]
    assert sorted(row_ids) == sorted(json_ids), (
        "the committed table's ids are not the JSON's distinct feature ids"
    )
    duplicates = sorted({fid for fid in row_ids if row_ids.count(fid) > 1})
    assert not duplicates, f"the committed table repeats feature id {duplicates}"
    assert row_ids == json_ids, (
        "the committed rows are not in the JSON's first-appearance id order"
    )


def test_no_row_names_an_id_absent_from_the_json(rows, document) -> None:
    """Every row's id is one the committed JSON carries, by the exact string."""
    json_ids = set(_json_feature_ids(document))
    for feature_id, _name, _ra, _dec in rows:
        assert feature_id in json_ids, (
            f"the committed table names {feature_id!r}, which the JSON does not carry"
        )


def test_row_count_is_derived_from_the_json_and_the_header_states_it(rows, document) -> None:
    """The row count is the JSON's distinct-id count, and the table is exposed with it.

    Nothing here is hard-coded: the count is counted out of the committed
    file, and both the header's ``STARFIELD_CONSTELLATION_NAME_COUNT`` and
    the C definition's array bound must be that same number, so a table that
    grows or shrinks without the macro moving fails to compile and fails
    here.
    """
    json_ids = _json_feature_ids(document)
    assert len(rows) == len(json_ids), (
        f"the committed table holds {len(rows)} rows, the JSON's distinct feature "
        f"ids are {len(json_ids)}"
    )
    header = STARFIELD_H.read_text(encoding="utf-8")
    match = COUNT_RE.search(header)
    assert match is not None, "src/render/starfield.h states no STARFIELD_CONSTELLATION_NAME_COUNT"
    assert int(match.group(1)) == len(json_ids), (
        f"src/render/starfield.h states {match.group(1)} rows, the JSON's distinct "
        f"feature ids are {len(json_ids)}"
    )
    assert "starfield_constellation_names[STARFIELD_CONSTELLATION_NAME_COUNT]" in header, (
        "src/render/starfield.h does not expose the table with its row count"
    )
    assert "extern const struct constellation_name_entry" in header, (
        "src/render/starfield.h does not declare the committed table"
    )
    source = STARFIELD_C.read_text(encoding="utf-8")
    assert "const struct constellation_name_entry\n" in source and (
        "starfield_constellation_names[STARFIELD_CONSTELLATION_NAME_COUNT] = {" in source
    ), "src/render/starfield.c does not define the table with the header's row count"


# ---------------------------------------------------------------------------
# The anchors are the spherical means of the committed endpoints
# ---------------------------------------------------------------------------


def test_anchors_match_the_spherical_mean_within_one_hundredth_of_a_degree(
    rows, anchors
) -> None:
    """Each committed anchor sits on the normalised spherical mean of its endpoints.

    The mean is recomputed here from the JSON's own endpoint directions --
    the cross-check the PRD asks for -- and compared as the angular
    separation between the two directions, which is unit-safe across the
    RA wrap and conditioned at both ends of the angle range.
    """
    for feature_id, _name, ra_hours, dec_degrees in rows:
        mean_ra_hours, mean_dec_degrees = anchors[feature_id]
        separation = coordinates.separation_degrees(
            ra_hours, dec_degrees, mean_ra_hours, mean_dec_degrees
        )
        assert separation <= TOL_ANCHOR_DEGREES, (
            f"{feature_id}'s committed anchor ({ra_hours} h, {dec_degrees} deg) sits "
            f"{separation} degrees from the spherical mean of its committed "
            f"endpoints ({mean_ra_hours} h, {mean_dec_degrees} deg), outside "
            f"{TOL_ANCHOR_DEGREES} degrees"
        )


def test_committed_anchors_are_console_numbers_in_range(rows) -> None:
    """Every committed anchor is finite and inside the ranges the table states.

    The float32 property is not re-checked here on the parsed decimal: the
    literal's nine significant digits are the decimal the C compiler rounds
    to the nearest binary32, not the binary32 value itself, so
    ``precision.is_f32`` is false of them by construction.  The read-back is
    the generator's own checked property -- ``_f32_literal`` refuses any
    literal that does not round-trip through ``struct`` as the anchor's
    float32 -- and the drift gate below holds the committed literals to it.
    """
    for feature_id, _name, ra_hours, dec_degrees in rows:
        assert math.isfinite(ra_hours) and math.isfinite(dec_degrees), (
            f"{feature_id}'s anchor is not finite"
        )
        assert 0.0 <= ra_hours < 24.0, (
            f"{feature_id}'s anchor RA {ra_hours} h is outside [0, 24) hours"
        )
        assert -90.0 <= dec_degrees <= 90.0, (
            f"{feature_id}'s anchor Dec {dec_degrees} deg is outside [-90, +90] degrees"
        )


# ---------------------------------------------------------------------------
# The names are the curated full names, and the block is what the generator gives
# ---------------------------------------------------------------------------


def test_rows_carry_the_curated_full_names(rows) -> None:
    """Every row's text is its id's curated full IAU name, never empty or padded."""
    for feature_id, name, _ra, _dec in rows:
        assert name and name == name.strip(), (
            f"{feature_id} carries an empty or padded name {name!r}"
        )
        assert name == gen.FULL_NAMES[feature_id], (
            f"{feature_id} is committed as {name!r}, the curated mapping names "
            f"{gen.FULL_NAMES[feature_id]!r}"
        )


#: The curated full names whose spelling the three-letter id does not suggest and
#: nothing else in the repository can check: the IAU full name is a genitive form
#: ("the southern fish" is *Piscis Austrinus* -- Pisces is the neighbouring
#: constellation, not a genitive of it), and Boo is the ASCII spelling of Boötes
#: the console's glyphs force.  The drift gate and the curated-name check above
#: hold the committed table to the generator's mapping however wrong the mapping
#: itself is -- they agreed on "Pisces Austrinus" and both were wrong -- so this
#: is the one check that holds the curation to the IAU's own spelling
#: (docs/specs/N64P-6-prd.yaml US-4's "full name").
OFFICIAL_IAU_NAMES: dict[str, str] = {
    "Boo": "Bootes",
    "CVn": "Canes Venatici",
    "CMa": "Canis Major",
    "PsA": "Piscis Austrinus",
    "TrA": "Triangulum Australe",
}


def test_curated_names_are_the_official_iau_spellings(rows) -> None:
    """Every pinned id carries the IAU's own full name, in the generator's mapping
    and in the committed table alike.

    The pinned set is the spelling traps of the mapping -- genitive forms and the
    one ASCII substitution -- not the whole table: the rest of the names are the
    id's own Latin noun, which the drift gate already holds to the mapping.  A
    wrong spelling here is a wrong label on screen that every other gate in this
    file passes, because they compare the table to the mapping and not to the IAU.
    """
    committed = {feature_id: name for feature_id, name, _ra, _dec in rows}
    for feature_id, official in OFFICIAL_IAU_NAMES.items():
        assert feature_id in gen.FULL_NAMES, (
            f"the curated mapping carries no {feature_id} row, so this gate cannot "
            "hold its spelling to the IAU's"
        )
        assert gen.FULL_NAMES[feature_id] == official, (
            f"tools/generate_constellation_names.py names {feature_id} "
            f"{gen.FULL_NAMES[feature_id]!r}; the IAU full name is {official!r}"
        )
        assert committed.get(feature_id) == official, (
            f"src/render/starfield.c commits {feature_id} as "
            f"{committed.get(feature_id)!r}; the IAU full name is {official!r}"
        )


def test_curated_mapping_covers_the_json_ids_exactly(document) -> None:
    """The generator's mapping names every id in the JSON and nothing else."""
    assert set(gen.FULL_NAMES) == set(_json_feature_ids(document)), (
        "the curated full-name mapping and the JSON's feature ids differ"
    )


def test_committed_table_matches_the_generator(features) -> None:
    """The committed block is exactly what the generator gives, and is deterministic."""
    regenerated = gen.render_block(gen.rows_from_features(features))
    committed = gen.committed_block(STARFIELD_C.read_text(encoding="utf-8"))
    assert committed == regenerated, (
        "the committed table in src/render/starfield.c is not what "
        "tools/generate_constellation_names.py gives for "
        "data/constellations/constellations.lines.json; rerun the generator"
    )
    again = gen.rows_from_features(features)
    assert gen.render_block(again) == regenerated
