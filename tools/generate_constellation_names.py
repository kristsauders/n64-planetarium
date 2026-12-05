"""Generate the committed constellation full-name table (docs/specs/N64P-6-prd.yaml US-4).

What this writes
----------------

The table is committed source, not a build product: the rows live in
``src/render/starfield.c`` between the ``BEGIN``/``END GENERATED CONSTELLATION
NAME TABLE`` markers, and this tool is the only thing that writes that block.
Run with ``python3 tools/generate_constellation_names.py`` it regenerates the
block from the committed stick-figure GeoJSON and splices it into
``src/render/starfield.c``; with ``--check`` it writes nothing and exits 1
when the committed block is not exactly what the JSON gives -- the drift gate
convention ``tools/pack_catalog.py``, ``tools/pack_constellations.py`` and
``tools/generate_star_names.py`` use.

Where the numbers come from
---------------------------

Every anchor comes from ``data/constellations/constellations.lines.json``
through :func:`pack_constellations.read_constellation_features`, never from
memory: the anchor of a feature id is the normalised spherical mean of every
committed endpoint direction of that id's feature(s) -- each
``[RA degrees, Dec degrees]`` position of every line of every feature carrying
the id, in file order.  A position shared by two lines is counted once per
line it sits on, because each is a committed endpoint direction of a committed
segment.  The mean direction is written as the nearest float32 right
ascension in hours ``[0, 24)`` and declination in degrees ``[-90, +90]`` --
the frame ``src/sky/sky.h`` states for an equatorial place -- with nine
significant digits, so each C literal reads back bit for bit.

The full names are the curated mapping below: they are curation, not file
data.  The GeoJSON carries only the three-letter feature ids, and the
displayed constellation text is the full IAU name (docs/specs/N64P-6-interview.yaml
Q04), so this mapping is the id-to-name bridge the label pass reads.  ``Boo``
is written ``Bootes`` in ASCII: the IAU spelling carries an umlaut the
console's text glyphs do not have.  The IAU names are genitive forms where
the id suggests none: ``PsA`` is ``Piscis Austrinus`` -- "the southern fish"
-- not "Pisces Austrinus", Pisces being the neighbouring constellation and
not a genitive of it; tests/test_constellation_names.py pins the spelling
traps of the mapping.  The tool refuses a JSON whose ids and
mapping do not match exactly, in either direction, and a feature with no
committed position to average.

One row per id, not per feature
-------------------------------

The committed file's features carry fewer distinct ids than features:
``Ser`` (Serpens) appears twice, as the head and the tail line groups.  The
table holds one row per feature id -- the PRD's gate is "every feature id has
exactly one full-name row" -- so the points of every feature carrying an id
are averaged into that id's single anchor, and the row count the block states
is derived from the JSON's own distinct ids, never hard-coded here.  Rows are
in first-appearance order of the ids in the JSON, the file's own order.

Run with ``python3 tools/generate_constellation_names.py --check`` to gate the
committed table without writing anything.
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
TOOLS = ROOT / "tools"

if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

import pack_constellations as constellation_packer  # noqa: E402
from skymodel import (  # noqa: E402
    precision,
    timeutils,
)

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence

    from pack_constellations import ConstellationFeature

__all__ = [
    "BEGIN_MARKER",
    "CONSTELLATIONS_PATH",
    "END_MARKER",
    "FULL_NAMES",
    "STARFIELD_C",
    "ConstellationNameError",
    "check",
    "committed_block",
    "main",
    "render_block",
    "rows_from_features",
    "spherical_mean_anchor",
    "splice_block",
]

CONSTELLATIONS_PATH = ROOT / "data" / "constellations" / "constellations.lines.json"

#: The committed table's home: the generated block is spliced into this file.
STARFIELD_C = ROOT / "src" / "render" / "starfield.c"

#: The markers that bound the generated block inside ``src/render/starfield.c``.
#: The block runs from the BEGIN marker line through the END marker line.
BEGIN_MARKER = "/* BEGIN GENERATED CONSTELLATION NAME TABLE */"
END_MARKER = "/* END GENERATED CONSTELLATION NAME TABLE */"

#: The curated three-letter-id-to-full-name mapping: the IAU constellation
#: name the label pass draws for each stick-figure feature id in
#: ``data/constellations/constellations.lines.json``.  The GeoJSON carries no
#: names, so this is curation in the same sense as
#: :data:`generate_star_names.PROPER_NAMES`; the tool refuses a JSON whose id
#: set and this mapping's key set differ, in either direction, so neither a
#: missing name nor an orphan name can be committed.  ``Boo`` is the ASCII
#: spelling of Boötes, the IAU name with the umlaut the console glyphs lack.
FULL_NAMES: dict[str, str] = {
    "And": "Andromeda",
    "Ant": "Antlia",
    "Aps": "Apus",
    "Aqr": "Aquarius",
    "Aql": "Aquila",
    "Ara": "Ara",
    "Ari": "Aries",
    "Aur": "Auriga",
    "Boo": "Bootes",
    "Cae": "Caelum",
    "Cam": "Camelopardalis",
    "Cnc": "Cancer",
    "CVn": "Canes Venatici",
    "CMa": "Canis Major",
    "CMi": "Canis Minor",
    "Cap": "Capricornus",
    "Car": "Carina",
    "Cas": "Cassiopeia",
    "Cen": "Centaurus",
    "Cep": "Cepheus",
    "Cet": "Cetus",
    "Cha": "Chamaeleon",
    "Cir": "Circinus",
    "Col": "Columba",
    "Com": "Coma Berenices",
    "CrA": "Corona Australis",
    "CrB": "Corona Borealis",
    "Crv": "Corvus",
    "Crt": "Crater",
    "Cru": "Crux",
    "Cyg": "Cygnus",
    "Del": "Delphinus",
    "Dor": "Dorado",
    "Dra": "Draco",
    "Equ": "Equuleus",
    "Eri": "Eridanus",
    "For": "Fornax",
    "Gem": "Gemini",
    "Gru": "Grus",
    "Her": "Hercules",
    "Hor": "Horologium",
    "Hya": "Hydra",
    "Hyi": "Hydrus",
    "Ind": "Indus",
    "Lac": "Lacerta",
    "Leo": "Leo",
    "LMi": "Leo Minor",
    "Lep": "Lepus",
    "Lib": "Libra",
    "Lup": "Lupus",
    "Lyn": "Lynx",
    "Lyr": "Lyra",
    "Men": "Mensa",
    "Mic": "Microscopium",
    "Mon": "Monoceros",
    "Mus": "Musca",
    "Nor": "Norma",
    "Oct": "Octans",
    "Oph": "Ophiuchus",
    "Ori": "Orion",
    "Pav": "Pavo",
    "Peg": "Pegasus",
    "Per": "Perseus",
    "Phe": "Phoenix",
    "Pic": "Pictor",
    "Psc": "Pisces",
    "PsA": "Piscis Austrinus",
    "Pup": "Puppis",
    "Pyx": "Pyxis",
    "Ret": "Reticulum",
    "Sge": "Sagitta",
    "Sgr": "Sagittarius",
    "Sco": "Scorpius",
    "Scl": "Sculptor",
    "Sct": "Scutum",
    "Ser": "Serpens",
    "Sex": "Sextans",
    "Tau": "Taurus",
    "Tel": "Telescopium",
    "Tri": "Triangulum",
    "TrA": "Triangulum Australe",
    "Tuc": "Tucana",
    "UMa": "Ursa Major",
    "UMi": "Ursa Minor",
    "Vel": "Vela",
    "Vir": "Virgo",
    "Vol": "Volans",
    "Vul": "Vulpecula",
}


class ConstellationNameError(ValueError):
    """A row-building step that cannot produce the committed table."""


def _f32_literal(value: float, what: str) -> str:
    """Return *value* as a C float32 literal, refusing anything that is not one.

    The value is rounded to the nearest binary32 first (the way the console and
    the host harness store it) and printed with nine significant digits, which
    is enough to read back bit for bit; the round trip through ``struct`` is
    checked here so a literal that would not survive the C compiler is a hard
    failure naming its feature, not a coordinate that drifts on screen.
    """
    try:
        rounded = precision.f32(value)
    except OverflowError as exc:
        raise ConstellationNameError(
            f"generate_constellation_names: {what} = {value!r} is not a float32: {exc}"
        ) from exc
    if not math.isfinite(rounded):
        raise ConstellationNameError(
            f"generate_constellation_names: {what} = {value!r} is not finite"
        )
    literal = f"{rounded:.9g}"
    if struct.unpack("<f", struct.pack("<f", float(literal)))[0] != rounded:
        raise ConstellationNameError(
            f"generate_constellation_names: {what} = {value!r} does not read back as the "
            f"float32 {rounded!r} through the literal {literal!r}"
        )
    return literal + "f"


def spherical_mean_anchor(
    feature_id: str,
    points: Sequence[tuple[float, float]],
) -> tuple[float, float]:
    """Return the ``(ra_hours, dec_degrees)`` anchor of one feature id's endpoints.

    The anchor is the normalised spherical mean of the committed endpoint
    directions: every ``(ra_degrees, dec_degrees)`` position turned into a
    unit vector in the equatorial frame ``src/skymodel/coordinates.py`` uses
    (x toward RA 0h Dec 0, y toward RA 6h Dec 0, z toward the north pole), the
    vectors summed, and the sum normalised.  The mean direction comes back as
    right ascension in hours ``[0, 24)`` and declination in degrees
    ``[-90, +90]``, the wrap done in doubles by :mod:`skymodel.timeutils` the
    way the model wraps every RA.  The arithmetic is double precision on the
    host; the caller rounds the result to the nearest float32 for the C
    literal, which is orders of magnitude inside the gate's tolerance.

    :raises ConstellationNameError: when *points* is empty (the feature
    commits no endpoint direction to average), when any coordinate is
    non-finite or outside ``[-180, 180]`` / ``[-90, 90]``, or when the mean
    cancels to the zero vector -- which would leave the anchor undefined.
    """
    if not points:
        raise ConstellationNameError(
            f"generate_constellation_names: feature {feature_id} commits no endpoint "
            "direction, so it has no spherical-mean anchor"
        )
    for ra_degrees, dec_degrees in points:
        if not math.isfinite(ra_degrees) or not math.isfinite(dec_degrees):
            raise ConstellationNameError(
                f"generate_constellation_names: feature {feature_id} has a non-finite "
                f"endpoint ({ra_degrees!r}, {dec_degrees!r})"
            )
        if not -180.0 <= ra_degrees <= 180.0 or not -90.0 <= dec_degrees <= 90.0:
            raise ConstellationNameError(
                f"generate_constellation_names: feature {feature_id} has an endpoint "
                f"({ra_degrees!r}, {dec_degrees!r}) outside the RA/Dec ranges"
            )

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
    if length == 0.0:
        raise ConstellationNameError(
            f"generate_constellation_names: feature {feature_id}'s endpoint directions "
            "cancel to the zero vector, so their spherical mean has no direction"
        )
    unit_x = sum_x / length
    unit_y = sum_y / length
    unit_z = sum_z / length

    # atan2 of the z component over the horizontal magnitude stays accurate at
    # the poles, the same form _radec_from_equatorial_vector in
    # src/skymodel/coordinates.py takes and the reason for it.
    dec_degrees = math.degrees(math.atan2(unit_z, math.hypot(unit_x, unit_y)))
    ra_degrees = math.degrees(math.atan2(unit_y, unit_x))
    ra_hours = timeutils.normalize_hours(timeutils.normalize_deg(ra_degrees) / 15.0)
    return (ra_hours, dec_degrees)


def rows_from_features(
    features: Iterable[ConstellationFeature],
) -> tuple[tuple[str, str, float, float], ...]:
    """Return the table rows, resolved from *features*, in first-appearance id order.

    One row per distinct feature id -- ``(id, full name, anchor ra_hours,
    anchor dec_degrees)`` -- where the features sharing an id contribute all
    of their committed endpoint directions to that id's one spherical-mean
    anchor.  The curated :data:`FULL_NAMES` mapping must name every id in the
    JSON and name nothing else, and every feature must carry an id and at
    least one committed position.

    :raises ConstellationNameError: on any of the failures above.
    """
    order: list[str] = []
    points: dict[str, list[tuple[float, float]]] = {}
    for feature in features:
        feature_id = feature.feature_id
        if feature_id is None:
            raise ConstellationNameError(
                "generate_constellation_names: a committed feature carries no id, "
                "so it cannot have a name row"
            )
        if feature_id not in FULL_NAMES:
            raise ConstellationNameError(
                f"generate_constellation_names: feature id {feature_id!r} is in the JSON "
                "but the curated mapping does not name it"
            )
        if feature_id not in points:
            order.append(feature_id)
            points[feature_id] = []
        points[feature_id].extend(
            (point.ra_degrees, point.dec_degrees) for line in feature.lines for point in line
        )

    orphans = sorted(set(FULL_NAMES) - set(order))
    if orphans:
        raise ConstellationNameError(
            f"generate_constellation_names: the curated mapping names {orphans}, which "
            "the committed JSON does not carry"
        )

    rows: list[tuple[str, str, float, float]] = []
    for feature_id in order:
        ra_hours, dec_degrees = spherical_mean_anchor(feature_id, points[feature_id])
        rows.append((feature_id, FULL_NAMES[feature_id], ra_hours, dec_degrees))
    return tuple(rows)


def render_block(rows: Sequence[tuple[str, str, float, float]]) -> str:
    """Return the generated C block for *rows*, markers included.

    Pure and deterministic: no clock, no paths, no host anything, so two calls
    over the same rows give byte-identical text, which is what ``--check``
    compares against the committed block.
    """
    lines = [
        BEGIN_MARKER,
        f"/* The {len(rows)} committed constellation full-name rows of",
        " * docs/specs/N64P-6-prd.yaml US-4, generated by",
        " * tools/generate_constellation_names.py from",
        " * data/constellations/constellations.lines.json: one row per distinct",
        " * feature id in the file -- where an id is carried by more than one",
        " * feature, the file's Serpens head and tail groups, every committed",
        " * endpoint direction of all of them is averaged into that id's one",
        " * anchor.  Each anchor is the normalised spherical mean of those",
        " * directions, written as the nearest float32 right ascension in hours",
        " * [0, 24) and declination in degrees [-90, +90] (nine significant",
        " * digits, so each literal reads back bit for bit); the full names are",
        " * the generator's curated mapping and the ids are the file's own, in",
        " * first-appearance order.  Do not edit this block by hand: rerun the",
        " * generator. */",
        "const struct constellation_name_entry",
        "starfield_constellation_names[STARFIELD_CONSTELLATION_NAME_COUNT] = {",
    ]
    for feature_id, name, ra_hours, dec_degrees in rows:
        ra = _f32_literal(ra_hours, f"feature {feature_id} anchor ra_hours")
        dec = _f32_literal(dec_degrees, f"feature {feature_id} anchor dec_degrees")
        lines.append(f'    {{ "{feature_id}", "{name}", {ra}, {dec} }},')
    lines.append("};")
    lines.append(END_MARKER)
    return "\n".join(lines) + "\n"


def committed_block(source: str) -> str:
    """Return the generated block committed in *source*, markers included.

    :raises ConstellationNameError: when the markers are missing or not exactly
    one of each, i.e. when the file is not the shape the generator splices into.
    """
    begins = [index for index in range(len(source)) if source.startswith(BEGIN_MARKER, index)]
    ends = [index for index in range(len(source)) if source.startswith(END_MARKER, index)]
    if len(begins) != 1 or len(ends) != 1:
        raise ConstellationNameError(
            f"generate_constellation_names: expected exactly one {BEGIN_MARKER} and one "
            f"{END_MARKER} in the committed source, found {len(begins)} and {len(ends)}"
        )
    if ends[0] < begins[0]:
        raise ConstellationNameError(
            "generate_constellation_names: the END marker precedes the BEGIN marker"
        )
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
        print(f"MISSING {target}: the generated constellation name table is not committed there")
        return 1
    committed = committed_block(target.read_text(encoding="utf-8"))
    if committed == block:
        print(f"OK {target}: the committed constellation name table is unchanged")
        return 0
    print(f"DRIFT {target}: the committed constellation name table is not what the JSON gives")
    print("DRIFT rerun 'python3 tools/generate_constellation_names.py' to regenerate the block")
    return 1


def main(argv: Sequence[str] | None = None) -> int:
    """Regenerate the committed table, or gate it with --check."""
    parser = argparse.ArgumentParser(
        description=(
            "Regenerate the constellation full-name table committed between the "
            "generated-block markers of src/render/starfield.c: one row per "
            "distinct feature id in data/constellations/constellations.lines.json, "
            "the curated full name, and the anchor at the normalised spherical "
            "mean of that id's committed endpoint directions.  With --check it "
            "writes nothing and exits 1 on any drift against the committed block."
        )
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="write nothing; exit 1 if the committed block is not what the JSON gives",
    )
    arguments = parser.parse_args(argv)

    features = constellation_packer.read_constellation_features(CONSTELLATIONS_PATH)
    rows = rows_from_features(features)
    block = render_block(rows)

    if arguments.check:
        return check(block, STARFIELD_C)

    source = STARFIELD_C.read_text(encoding="utf-8")
    updated = splice_block(source, block)
    if updated == source:
        print(f"unchanged {STARFIELD_C}: the committed block already is what the JSON gives")
        return 0
    STARFIELD_C.write_text(updated, encoding="utf-8")
    print(f"wrote {STARFIELD_C}: {len(rows)} constellation name rows regenerated")
    return 0


if __name__ == "__main__":
    sys.exit(main())
