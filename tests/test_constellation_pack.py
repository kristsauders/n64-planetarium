"""Checks for tools/pack_constellations.py: the constellations.bin layout and its reader.

The packer is the boundary between the staged d3-celestial stick figures on the host and
the bytes the ROM reads, so what is asserted here is what the ROM depends on and cannot
check itself:

*   the bytes are a pure function of the GeoJSON: repeated reads and repeated packs of
    ``data/constellations/constellations.lines.json`` give byte-identical blobs, which is
    what ``--check`` compares and what a ROM build re-derives;
*   the record order is the file's own order — feature, line, point — and every packed
    quadruple is the float32 of the coordinate the file gives, nothing snapped to a
    catalog star and nothing re-sorted;
*   the header states what the body is: magic ``N64C``, version 1, record size 16,
    reserved flags 0, and a record count that equals ``len(body) // 16``;
*   the round trip is exact at binary32: :func:`pack_constellations.unpack_constellations`
    gives back the float32 the packer wrote, bit for bit, and that value stays inside
    ``TOL_CONSTELLATION_DEG`` of the coordinate in the GeoJSON;
*   a blob that is not this format is refused by name — a foreign magic, a version this
    reader does not implement, a record size that is not the ROM's struct size, a nonzero
    reserved flag, a record count that lies about the body, a truncated or padded body —
    instead of decoding into a tail of garbage records;
*   degenerate data is skipped and counted, malformed data is refused: a NaN, an
    out-of-range angle, a zero-length pair, a line of one point or a ``geometry: null``
    feature drop out and are reported, while a file that is not a ``FeatureCollection`` of
    ``MultiLineString``s of number pairs is a ``ConstellationFormatError`` and exit 2;
*   ``make rom`` ships exactly these bytes: the staged ``rom/filesystem/constellations.bin``
    is the packed blob itself and ``rom/build/rom.dfs`` carries it byte for byte exactly
    once — the bytes ``dfs_open("constellations.bin")`` will hand the loader; this build
    gate skips when the N64 toolchain (``N64_INST``) is not installed;
*   docs/DEVELOPING.md's format section states the same counts this file derives from the
    GeoJSON, so the documented numbers and the packed blob cannot drift apart silently.

Counts are never written by hand: every expected feature, line, point and segment count
here is counted from ``data/constellations/constellations.lines.json`` through this file's
own :func:`_census`, so a source file that changes size moves the assertions instead of
breaking them.

Run with: ``python3 -m pytest -q tests/test_constellation_pack.py``, and the packer's own
drift gate with ``python3 tools/pack_constellations.py --check --out-dir rom/filesystem``.
"""

from __future__ import annotations

import json
import math
import struct
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
TOOLS = ROOT / "tools"
CONSTELLATIONS_PATH = ROOT / "data" / "constellations" / "constellations.lines.json"
DEVELOPING_PATH = ROOT / "docs" / "DEVELOPING.md"

if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

import pack_constellations as pack  # noqa: E402
from skymodel import precision  # noqa: E402
from test_rom_dfs_assets import NEEDS_TOOLCHAIN, _make  # noqa: E402

if TYPE_CHECKING:
    from collections.abc import Sequence

#: The binary32 rounding margin of an angle inside RA [-180, 180]: the spacing of a
#: float32 near 180 is 2^-16 deg, so the nearest-float32 step is under 1e-5 deg, far
#: inside docs/ACCURACY.md's TOL_STARS_DEG of 0.05 deg.
TOL_CONSTELLATION_DEG = 1e-5

_HEADER = struct.Struct("<4sHHII")
_RECORD = struct.Struct("<ffff")


@pytest.fixture(scope="module")
def document() -> dict[str, object]:
    """The committed GeoJSON as this test reads it, i.e. without the packer."""
    return json.loads(CONSTELLATIONS_PATH.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def census(document: dict[str, object]) -> Census:
    """The committed file's own counts and its expected segments, counted here."""
    return _census(document)


@pytest.fixture(scope="module")
def features() -> tuple[pack.ConstellationFeature, ...]:
    """The stick figures the packer reads out of the committed file."""
    return pack.read_constellation_features(CONSTELLATIONS_PATH)


@pytest.fixture(scope="module")
def segments(features: tuple[pack.ConstellationFeature, ...]):
    """What selecting says is packable."""
    return pack.select_segments(features)


@pytest.fixture(scope="module")
def packed(segments) -> bytes:
    """constellations.bin for the committed GeoJSON."""
    return pack.pack_constellations(segments)


@pytest.fixture(scope="module")
def unpacked(packed: bytes):
    """The same blob read back through the format's own reader."""
    return pack.unpack_constellations(packed)


@dataclass(frozen=True)
class Census:
    """What this test file computes out of the GeoJSON itself.

    ``quadruples`` holds the segments the packer is expected to write, in file order, each
    as the float32 of the four coordinates; ``raw`` holds the same four coordinates as the
    JSON gives them, so the round trip can be measured against the source rather than
    against the packer's own output.
    """

    features: int
    lines: int
    points: int
    candidates: int
    skipped_non_finite: int
    skipped_out_of_range: int
    skipped_zero_length: int
    kept: int
    raw: tuple[tuple[float, float, float, float], ...]
    quadruples: tuple[tuple[float, float, float, float], ...]


def _refusal(ra1: float, dec1: float, ra2: float, dec2: float) -> str | None:
    """Why this consecutive pair cannot become a record, following the documented rules.

    Written from the rules docs/DEVELOPING.md's format section states, not by calling the
    packer, so a packer that changed its skip rules shows up as a disagreement here.
    """
    for value in (ra1, dec1, ra2, dec2):
        if not math.isfinite(value):
            return "non-finite"
    if not -180.0 <= ra1 <= 180.0 or not -180.0 <= ra2 <= 180.0:
        return "out-of-range"
    if not -90.0 <= dec1 <= 90.0 or not -90.0 <= dec2 <= 90.0:
        return "out-of-range"
    if (ra1, dec1) == (ra2, dec2):
        return "zero-length"
    if precision.f32(ra1) == precision.f32(ra2) and precision.f32(dec1) == precision.f32(dec2):
        return "zero-length"
    return None


def _census(document: dict[str, object]) -> Census:
    """Count features, lines, points and segments straight out of the GeoJSON mapping."""
    features_read = lines_read = points_read = candidates = 0
    skipped = {"non-finite": 0, "out-of-range": 0, "zero-length": 0}
    raw: list[tuple[float, float, float, float]] = []
    kept: list[tuple[float, float, float, float]] = []
    for feature in document["features"]:  # type: ignore[index]
        features_read += 1
        geometry = feature.get("geometry")
        lines = () if geometry is None else geometry["coordinates"]
        for line in lines:
            lines_read += 1
            points_read += len(line)
            for index in range(len(line) - 1):
                candidates += 1
                (ra1, dec1) = line[index]
                (ra2, dec2) = line[index + 1]
                reason = _refusal(ra1, dec1, ra2, dec2)
                if reason is not None:
                    skipped[reason] += 1
                    continue
                values = (ra1, dec1, ra2, dec2)
                raw.append(values)
                kept.append(tuple(precision.f32(value) for value in values))
    return Census(
        features=features_read,
        lines=lines_read,
        points=points_read,
        candidates=candidates,
        skipped_non_finite=skipped["non-finite"],
        skipped_out_of_range=skipped["out-of-range"],
        skipped_zero_length=skipped["zero-length"],
        kept=len(kept),
        raw=tuple(raw),
        quadruples=tuple(kept),
    )


def _quadruples(entries) -> tuple[tuple[float, float, float, float], ...]:
    """The four angles of each packed segment, in the order they were read."""
    return tuple(
        (entry.ra1_degrees, entry.dec1_degrees, entry.ra2_degrees, entry.dec2_degrees)
        for entry in entries
    )


def _fixture_feature(
    feature_id: str | None,
    lines: Sequence[Sequence[tuple[float, float]]],
) -> pack.ConstellationFeature:
    """A :class:`pack.ConstellationFeature` built from raw coordinate pairs."""
    return pack.ConstellationFeature(
        feature_id=feature_id,
        rank=None,
        lines=tuple(
            tuple(pack.ConstellationPoint(ra_degrees=ra, dec_degrees=dec) for ra, dec in line)
            for line in lines
        ),
    )


# ---------------------------------------------------------------------------
# The census is the committed file's own census
# ---------------------------------------------------------------------------


def test_census_counts_the_committed_file(document, census) -> None:
    """Every geometry in the committed file is a MultiLineString, so the census is total."""
    assert document["type"] == "FeatureCollection"
    features = document["features"]
    assert census.features == len(features)
    assert census.features > 0, "the committed GeoJSON has no features to pack"
    geometries = [feature["geometry"] for feature in features]
    assert all(geometry["type"] == "MultiLineString" for geometry in geometries)
    assert census.lines == sum(len(geometry["coordinates"]) for geometry in geometries)
    assert census.points == sum(
        len(line) for geometry in geometries for line in geometry["coordinates"]
    )
    assert census.candidates == sum(
        max(0, len(line) - 1) for geometry in geometries for line in geometry["coordinates"]
    )
    assert census.candidates > 0, "the committed GeoJSON has no consecutive point pairs"


def test_census_keeps_and_skips_add_up_to_the_candidates(census) -> None:
    """No segment vanished: kept plus the three skip reasons is the candidate count."""
    skipped = census.skipped_non_finite + census.skipped_out_of_range + census.skipped_zero_length
    assert census.kept + skipped == census.candidates
    assert census.kept == len(census.quadruples) == len(census.raw)
    assert census.kept > 0, "the census keeps no segments, so nothing would be tested"


def test_census_segments_are_float32_angles_inside_the_ranges(census) -> None:
    """The expected records are console numbers before the packer ever sees them."""
    for ra1, dec1, ra2, dec2 in census.quadruples:
        for value in (ra1, dec1, ra2, dec2):
            assert math.isfinite(value)
            assert precision.is_f32(value)
        for ra in (ra1, ra2):
            assert pack.RA_MIN <= ra <= pack.RA_MAX
        for dec in (dec1, dec2):
            assert pack.DEC_MIN <= dec <= pack.DEC_MAX


# ---------------------------------------------------------------------------
# The bytes are a pure function of the GeoJSON
# ---------------------------------------------------------------------------


def test_packed_constellations_is_deterministic(segments) -> None:
    """Two calls over the same segments give byte-identical blobs, not similar ones."""
    first = pack.pack_constellations(segments)
    second = pack.pack_constellations(segments)
    assert first == second, "two pack_constellations calls over one segment list differ"


def test_packing_the_committed_geojson_twice_gives_identical_bytes(census) -> None:
    """A second read and a second pack reproduce the file byte for byte."""
    first = pack.pack_constellations(pack.select_segments(pack.read_constellation_features()))
    second = pack.pack_constellations(pack.select_segments(pack.read_constellation_features()))
    assert first == second, "packing the committed GeoJSON twice gives different bytes"
    assert len(first) == pack.HEADER_SIZE + len(census.quadruples) * pack.RECORD_SIZE


def test_select_segments_is_deterministic(features, segments) -> None:
    """Selection over the same features, as a tuple or as a generator, gives the same order."""
    assert pack.select_segments(features) == segments
    assert pack.select_segments(feature for feature in features) == segments
    assert len(segments) > 0, "the committed GeoJSON selects no segments at all"


def test_packed_constellations_has_no_names_or_source_paths(packed, census) -> None:
    """Nothing host-dependent is in the blob: it is header plus fixed-size records only."""
    for fragment in (b".json", b"MultiLineString", b"d3-celestial", b"properties", b"Feature"):
        assert fragment not in packed
    assert len(packed) == pack.HEADER_SIZE + len(census.quadruples) * pack.RECORD_SIZE


# ---------------------------------------------------------------------------
# What gets packed: the segments of the file, in the file's own order
# ---------------------------------------------------------------------------


def test_packed_constellations_count_is_derived_from_the_file(features, segments, unpacked, census):
    """The record count is the committed file's own segment count, not a number in a test."""
    assert len(features) == census.features
    assert sum(len(feature.lines) for feature in features) == census.lines
    assert sum(len(line) for feature in features for line in feature.lines) == census.points
    assert len(segments) == census.kept
    assert len(unpacked) == census.kept
    skipped = census.skipped_non_finite + census.skipped_out_of_range + census.skipped_zero_length
    assert len(unpacked) + skipped == census.candidates


def test_packed_constellations_records_are_the_files_segments_in_file_order(unpacked, census):
    """Every packed quadruple is the float32 of the file's next coordinate pair, in order."""
    assert _quadruples(unpacked) == census.quadruples, (
        "the packed body is not the committed GeoJSON's segments in the order the file gives"
    )


def test_packed_constellations_do_not_snap_to_catalog_stars(unpacked, census) -> None:
    """An endpoint is the coordinate the GeoJSON states, never a catalog star's place."""
    for (ra1, dec1, ra2, dec2), entry in zip(census.raw, unpacked, strict=True):
        for source, packed_value in zip(
            (ra1, dec1, ra2, dec2),
            (entry.ra1_degrees, entry.dec1_degrees, entry.ra2_degrees, entry.dec2_degrees),
            strict=True,
        ):
            assert packed_value == precision.f32(source)
            assert abs(packed_value - source) < TOL_CONSTELLATION_DEG


def test_packed_constellations_endpoints_are_console_numbers(unpacked, census) -> None:
    """Every value in the body is a finite float32 inside the ranges a segment can have."""
    worst_degrees = 0.0
    for (ra1, dec1, ra2, dec2), entry in zip(census.raw, unpacked, strict=True):
        values = (entry.ra1_degrees, entry.dec1_degrees, entry.ra2_degrees, entry.dec2_degrees)
        for value in values:
            assert math.isfinite(value)
            assert precision.is_f32(value)
        for ra in (entry.ra1_degrees, entry.ra2_degrees):
            assert pack.RA_MIN <= ra <= pack.RA_MAX
        for dec in (entry.dec1_degrees, entry.dec2_degrees):
            assert pack.DEC_MIN <= dec <= pack.DEC_MAX
        differences = (
            abs(source - value)
            for source, value in zip((ra1, dec1, ra2, dec2), values, strict=True)
        )
        worst_degrees = max(worst_degrees, *differences)
    assert worst_degrees < TOL_CONSTELLATION_DEG, (
        f"float32 rounding moves a segment end {worst_degrees} deg, "
        f"outside TOL_CONSTELLATION_DEG {TOL_CONSTELLATION_DEG}"
    )


# ---------------------------------------------------------------------------
# The header states what the body is
# ---------------------------------------------------------------------------


def test_packed_constellations_header_fields(packed, census) -> None:
    """magic 'N64C', version 1, record_size 16, count from the body, reserved flags 0."""
    magic, version, record_size, record_count, reserved = _HEADER.unpack(packed[: pack.HEADER_SIZE])
    body = packed[pack.HEADER_SIZE :]
    assert packed[:4] == pack.MAGIC == b"N64C"
    assert magic == pack.MAGIC
    assert version == pack.FORMAT_VERSION == 1
    assert record_size == pack.RECORD_SIZE == 16
    assert reserved == pack.RESERVED_FLAGS == 0
    assert record_count == len(body) // pack.RECORD_SIZE
    assert record_count == census.kept
    header = pack.read_header(packed)
    assert header.version == 1
    assert header.record_size == 16
    assert header.record_count == record_count
    assert header.reserved_flags == 0


def test_packed_constellations_size_matches_record_count(packed) -> None:
    """len(file) == 16 + record_count * 16, with the count read from the header."""
    header = pack.read_header(packed)
    body = packed[pack.HEADER_SIZE :]
    assert len(packed) == pack.HEADER_SIZE + header.record_count * pack.RECORD_SIZE
    assert len(body) == header.record_count * pack.RECORD_SIZE
    assert header.record_count == len(body) // pack.RECORD_SIZE
    assert len(body) % pack.RECORD_SIZE == 0, "the body is not a whole number of records"


# ---------------------------------------------------------------------------
# The round trip: unpack gives back exactly what pack wrote
# ---------------------------------------------------------------------------


def test_constellation_round_trip_is_exact_at_binary32(packed, unpacked, census) -> None:
    """Each record reads back as the float32 of the source coordinate, bit for bit."""
    assert len(unpacked) == len(census.quadruples)
    for (ra1, dec1, ra2, dec2), entry in zip(census.quadruples, unpacked, strict=True):
        for source, value in zip(
            (ra1, dec1, ra2, dec2),
            (entry.ra1_degrees, entry.dec1_degrees, entry.ra2_degrees, entry.dec2_degrees),
            strict=True,
        ):
            assert struct.pack("<f", value) == struct.pack("<f", source)
            assert value == source == precision.f32(source)


def test_constellation_round_trip_is_stable(packed, unpacked) -> None:
    """Repacking what the reader read gives the same bytes back, record for record."""
    again = pack.pack_constellations(unpacked)
    assert again == packed, "repacking an unpacked blob changes its bytes"
    assert pack.unpack_constellations(again) == unpacked


def test_unpack_then_pack_of_a_single_segment_round_trips() -> None:
    """A one-segment blob survives pack -> unpack -> pack unchanged."""
    segment = pack.ConstellationSegment(
        ra1_degrees=precision.f32(30.9748),
        dec1_degrees=precision.f32(42.3297),
        ra2_degrees=precision.f32(17.433),
        dec2_degrees=precision.f32(35.6206),
    )
    blob = pack.pack_constellations([segment])
    assert len(blob) == pack.HEADER_SIZE + pack.RECORD_SIZE
    assert pack.unpack_constellations(blob) == (segment,)
    assert pack.pack_constellations(pack.unpack_constellations(blob)) == blob


def test_summarise_reports_the_blob_it_is_given(packed, census) -> None:
    """The one-line report names the header fields and the segment count of the blob."""
    report = pack.summarise(packed)
    assert f"{census.kept} segments" in report
    assert "version 1" in report
    assert "reserved 0" in report


# ---------------------------------------------------------------------------
# A blob that is not this format is refused by name
# ---------------------------------------------------------------------------


def _tamper(blob: bytes, index: int, replacement: int) -> bytes:
    """Return *blob* with byte *index* replaced by *replacement*."""
    return blob[:index] + bytes((replacement,)) + blob[index + 1 :]


def test_unpack_constellations_rejects_bad_magic(packed) -> None:
    """A foreign magic raises the named format error, naming the magic it found."""
    broken = _tamper(packed, 0, ord("X"))
    with pytest.raises(pack.ConstellationFormatError, match="magic"):
        pack.unpack_constellations(broken)
    with pytest.raises(pack.ConstellationFormatError, match="magic"):
        pack.unpack_constellations(b"N64P" + packed[4:])
    with pytest.raises(pack.ConstellationFormatError, match="not packed constellations"):
        pack.read_header(b"AAAA" + packed[4:])


def test_unpack_constellations_rejects_unsupported_version(packed) -> None:
    """A version this reader does not implement raises rather than guessing."""
    for version in (0, 2, 65535):
        broken = packed[:4] + struct.pack("<H", version) + packed[6:]
        with pytest.raises(pack.ConstellationFormatError, match="version"):
            pack.unpack_constellations(broken)
    assert pack.FORMAT_VERSION == 1


def test_unpack_constellations_rejects_a_foreign_record_size(packed) -> None:
    """A record size that is not the ROM's struct size raises before any record is read."""
    for record_size in (0, 8, 32, 65535):
        broken = packed[:6] + struct.pack("<H", record_size) + packed[8:]
        with pytest.raises(pack.ConstellationFormatError, match="record_size"):
            pack.unpack_constellations(broken)


def test_unpack_constellations_rejects_reserved_flags_that_are_not_zero(packed) -> None:
    """A flag this reader does not implement is refused instead of being ignored."""
    broken = packed[:12] + struct.pack("<I", 1) + packed[16:]
    with pytest.raises(pack.ConstellationFormatError, match="reserved flags"):
        pack.unpack_constellations(broken)
    with pytest.raises(pack.ConstellationFormatError, match="reserved flags"):
        pack.read_header(broken)


def test_unpack_constellations_rejects_trailing_bytes(packed) -> None:
    """Padding the body is drift, even when the padding is a whole extra record."""
    header = pack.read_header(packed)
    for padding in (b"\x00", b"\x00" * 15, b"\x00" * pack.RECORD_SIZE):
        with pytest.raises(pack.ConstellationFormatError, match="header says"):
            pack.unpack_constellations(packed + padding)
    with pytest.raises(pack.ConstellationFormatError):
        pack.unpack_constellations(packed + _RECORD.pack(0.0, 0.0, 0.0, 0.0))
    assert pack.read_header(packed + b"\x00" * pack.RECORD_SIZE).record_count == header.record_count


def test_unpack_constellations_rejects_a_truncated_body(packed) -> None:
    """A body shorter than the header promises raises instead of yielding a short tail --
    however the promise comes to be too long: a cut body, or a header whose record count
    lies about a body that never grew to meet it."""
    for cut in (1, 7, pack.RECORD_SIZE):
        with pytest.raises(pack.ConstellationFormatError, match="bytes"):
            pack.unpack_constellations(packed[:-cut])
    with pytest.raises(pack.ConstellationFormatError):
        pack.unpack_constellations(packed[: pack.HEADER_SIZE])
    lying_count = bytearray(packed)
    struct.pack_into("<I", lying_count, 8, 999_999)
    with pytest.raises(pack.ConstellationFormatError, match="bytes"):
        pack.unpack_constellations(bytes(lying_count))


def test_unpack_constellations_rejects_a_short_or_empty_blob() -> None:
    """Less than a header is refused before anything is decoded."""
    for blob in (b"", b"N", b"N64C", b"N64C" + b"\x01\x00\x10\x00\x01\x00\x00\x00"):
        with pytest.raises(pack.ConstellationFormatError, match="shorter than"):
            pack.unpack_constellations(blob)


def test_unpack_constellations_validates_the_header_before_reading_records(packed) -> None:
    """A bad header fails even when the body underneath it is perfectly well formed."""
    good_body = packed[pack.HEADER_SIZE :]
    with pytest.raises(pack.ConstellationFormatError, match="magic"):
        pack.unpack_constellations(b"XXXX" + good_body)
    assert pack.unpack_constellations(packed)


def test_pack_constellations_refuses_a_value_that_is_not_a_console_float32() -> None:
    """A NaN or infinite end is a named pack error, not a NaN the console would draw to."""
    angles = {"ra1_degrees": 30.0, "dec1_degrees": 42.0, "ra2_degrees": 17.0, "dec2_degrees": 35.0}
    for field in ("ra1_degrees", "dec1_degrees", "ra2_degrees", "dec2_degrees"):
        values = dict(angles)
        values[field] = math.nan
        with pytest.raises(pack.ConstellationPackError, match=field):
            pack.pack_constellations([pack.ConstellationSegment(**values)])
    with pytest.raises(pack.ConstellationPackError, match="ra2_degrees"):
        pack.pack_constellations(
            [pack.ConstellationSegment(30.0, 42.0, 1e300, 35.0)],
        )
    with pytest.raises(pack.ConstellationPackError, match="dec1_degrees"):
        pack.pack_constellations(
            [pack.ConstellationSegment(30.0, -math.inf, 17.0, 35.0)],
        )


# ---------------------------------------------------------------------------
# Degenerate and positionless data is skipped, deterministically, and counted
# ---------------------------------------------------------------------------


def _degenerate_fixture() -> tuple[pack.ConstellationFeature, ...]:
    """One good figure plus every documented degenerate shape, in a fixed order."""
    return (
        _fixture_feature("good", [[(10.0, 20.0), (11.0, 21.0), (12.0, 22.0)]]),
        _fixture_feature("nan", [[(10.0, 20.0), (math.nan, 21.0), (13.0, 23.0)]]),
        _fixture_feature("infinity", [[(10.0, 20.0), (11.0, math.inf)]]),
        _fixture_feature("ra-out", [[(10.0, 20.0), (190.0, 21.0)]]),
        _fixture_feature("ra-under", [[(10.0, 20.0), (-181.0, 21.0)]]),
        _fixture_feature("dec-out", [[(10.0, 20.0), (11.0, 90.5)]]),
        _fixture_feature("same-point", [[(10.0, 20.0), (10.0, 20.0)]]),
        _fixture_feature("same-after-f32", [[(10.0, 20.0), (10.0 + 1e-9, 20.0 + 1e-9)]]),
        _fixture_feature("one-point-line", [[(10.0, 20.0)]]),
        _fixture_feature("empty-line", [[]]),
        _fixture_feature("no-lines", []),
    )


def test_select_skips_every_degenerate_segment_it_is_given() -> None:
    """Only the good figure's two segments survive; each degenerate shape drops its own."""
    kept = pack.select_segments(_degenerate_fixture())
    assert kept == (
        pack.ConstellationSegment(10.0, 20.0, 11.0, 21.0),
        pack.ConstellationSegment(11.0, 21.0, 12.0, 22.0),
    ), "the degenerate segments are not the ones the documented rules drop"
    for segment in kept:
        assert segment.ra1_degrees != segment.ra2_degrees or segment.dec1_degrees != (
            segment.dec2_degrees
        )


def test_degenerate_skipping_is_deterministic() -> None:
    """Skipping is a rule, not an accident: the same fixture always loses the same records."""
    first = pack.select_segments(_degenerate_fixture())
    second = pack.select_segments(_degenerate_fixture())
    assert first == second
    assert pack.pack_constellations(first) == pack.pack_constellations(second)


def test_positionless_features_contribute_no_records_and_are_not_an_error() -> None:
    """A null geometry, an empty MultiLineString or a one-point line pack to an empty body."""
    positionless = (
        pack.ConstellationFeature(feature_id=None, rank=None, lines=()),
        _fixture_feature("no-lines", []),
        _fixture_feature("empty-line", [[]]),
        _fixture_feature("one-point-line", [[(10.0, 20.0)]]),
    )
    assert pack.select_segments(positionless) == ()
    blob = pack.pack_constellations(pack.select_segments(positionless))
    assert len(blob) == pack.HEADER_SIZE
    assert pack.read_header(blob).record_count == 0
    assert pack.unpack_constellations(blob) == ()
    assert "no segments" in pack.summarise(blob)


def test_read_features_keeps_a_null_geometry_feature_as_a_feature_with_no_lines(tmp_path) -> None:
    """Legal GeoJSON (``geometry: null``) reads cleanly and packs to nothing."""
    source = tmp_path / "null-geometry.json"
    geometry = _multi_line([[[1.0, 2.0], [3.0, 4.0]]])
    source.write_text(
        json.dumps(
            {
                "type": "FeatureCollection",
                "features": [
                    {"type": "Feature", "id": "nul", "geometry": None},
                    {"type": "Feature", "id": "ok", "geometry": geometry},
                ],
            }
        ),
        encoding="utf-8",
    )
    features = pack.read_constellation_features(source)
    assert len(features) == 2
    assert features[0].lines == ()
    assert pack.select_segments(features) == (pack.ConstellationSegment(1.0, 2.0, 3.0, 4.0),)


def _multi_line(lines: Sequence[Sequence[list[float]]]) -> dict[str, object]:
    """A ``MultiLineString`` geometry over these coordinate lines."""
    return {"type": "MultiLineString", "coordinates": [list(line) for line in lines]}


def test_main_reports_the_counts_the_fixture_gives(tmp_path, capsys) -> None:
    """The skip counts on the report line are the fixture's own census counts."""
    source = tmp_path / "degenerate.json"
    document = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "id": "nan",
                "geometry": _multi_line([[[10.0, 20.0], [float("nan"), 21.0]]]),
            },
            {
                "type": "Feature",
                "id": "out",
                "geometry": _multi_line([[[10.0, 20.0], [11.0, 91.0]]]),
            },
            {
                "type": "Feature",
                "id": "zero",
                "geometry": _multi_line([[[10.0, 20.0], [10.0, 20.0]]]),
            },
            {
                "type": "Feature",
                "id": "good",
                "geometry": _multi_line([[[10.0, 20.0], [11.0, 21.0], [12.0, 22.0]]]),
            },
        ],
    }
    source.write_text(json.dumps(document), encoding="utf-8")
    expected = _census(document)
    assert (expected.skipped_non_finite, expected.skipped_out_of_range) == (1, 1)
    assert expected.skipped_zero_length == 1
    assert expected.kept == 2
    code = pack.main(["--out-dir", str(tmp_path / "out")], input_path=source)
    assert code == 0
    report = capsys.readouterr().out
    assert f"{expected.features} features" in report
    assert f"{expected.lines} lines" in report
    assert f"{expected.points} points" in report
    assert f"{expected.candidates} consecutive pairs -> {expected.kept} segments" in report
    assert f"skipped {expected.skipped_non_finite} non-finite" in report
    assert f"{expected.skipped_out_of_range} out of range" in report
    assert f"{expected.skipped_zero_length} zero length" in report
    written = (tmp_path / "out" / pack.PACKED_NAME).read_bytes()
    assert pack.unpack_constellations(written) == pack.select_segments(
        pack.read_constellation_features(source)
    )


def test_a_nan_coordinate_is_skipped_not_refused(tmp_path, capsys) -> None:
    """A NaN in the GeoJSON is degenerate data: the packer reports it and keeps packing."""
    source = tmp_path / "nan.json"
    source.write_text(
        '{"type": "FeatureCollection", "features": [{"type": "Feature", "id": "n", '
        '"geometry": {"type": "MultiLineString", "coordinates": ['
        "[[10.0, 20.0], [NaN, 21.0]], [[30.0, 40.0], [31.0, 41.0]]]}}]}",
        encoding="utf-8",
    )
    assert pack.main(["--out-dir", str(tmp_path / "out")], input_path=source) == 0
    report = capsys.readouterr().out
    assert "skipped 1 non-finite" in report
    blob = (tmp_path / "out" / pack.PACKED_NAME).read_bytes()
    assert pack.unpack_constellations(blob) == (pack.ConstellationSegment(30.0, 40.0, 31.0, 41.0),)


def test_a_non_utf8_file_is_refused_not_crashed(tmp_path, capsys) -> None:
    """A file that is not UTF-8 text gets the named exit 2, not a UnicodeDecodeError."""
    source = tmp_path / "utf16.json"
    source.write_bytes(
        '{"type": "FeatureCollection", "features": []}'.encode("utf-16")
    )
    code = pack.main(["--out-dir", str(tmp_path / "out")], input_path=source)
    assert code == 2, f"a non-UTF-8 file exited {code} instead of 2"
    assert "not UTF-8" in capsys.readouterr().err


def test_a_huge_integer_coordinate_is_refused_not_crashed(tmp_path, capsys) -> None:
    """A JSON integer too large for a float is malformed input, not a non-finite
    coordinate: the packer names it and exits 2 rather than raising OverflowError."""
    source = tmp_path / "huge.json"
    source.write_text(
        '{"type": "FeatureCollection", "features": [{"type": "Feature", "id": "h", '
        '"geometry": {"type": "MultiLineString", "coordinates": ['
        "[[10.0, 20.0], [" + "9" * 400 + ", 21.0]], [[30.0, 40.0], [31.0, 41.0]]]}}]}",
        encoding="utf-8",
    )
    assert pack.main(["--out-dir", str(tmp_path / "out")], input_path=source) == 2
    assert "too large for a coordinate" in capsys.readouterr().err
    assert not (tmp_path / "out" / pack.PACKED_NAME).exists()


def test_a_pack_stage_failure_exits_with_a_message(tmp_path, monkeypatch, capsys) -> None:
    """A failure in the pack stage is reported on stderr with its exit code, not a traceback."""
    source = tmp_path / "good.json"
    source.write_text(
        json.dumps(
            {
                "type": "FeatureCollection",
                "features": [
                    {
                        "type": "Feature",
                        "id": "ok",
                        "geometry": _multi_line([[[10.0, 20.0], [11.0, 21.0]]]),
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    def explode(segments: object) -> bytes:
        raise pack.struct.error("simulated pack-stage failure")

    monkeypatch.setattr(pack, "pack_constellations", explode)
    assert pack.main(["--out-dir", str(tmp_path / "out")], input_path=source) == 3
    assert "packing failed" in capsys.readouterr().err


# ---------------------------------------------------------------------------
# Malformed GeoJSON is refused, not packed
# ---------------------------------------------------------------------------


_BAD_DOCUMENTS = [
    ("not JSON", '{"type": "FeatureCollect', "not JSON"),
    ("not an object", "[1, 2, 3]", "not a GeoJSON FeatureCollection object"),
    ("wrong type", '{"type": "Feature", "features": []}', "not 'FeatureCollection'"),
    ("no features list", '{"type": "FeatureCollection"}', "no 'features' list"),
    ("features not a list", '{"type": "FeatureCollection", "features": {}}', "no 'features' list"),
    (
        "feature not an object",
        '{"type": "FeatureCollection", "features": [7]}',
        "not a GeoJSON feature",
    ),
    (
        "properties not an object",
        '{"type": "FeatureCollection", "features": [{"type": "Feature", "properties": "rank 1",'
        ' "geometry": {"type": "MultiLineString", "coordinates": [[[1.0, 2.0], [3.0, 4.0]]]}}]}',
        "properties of type",
    ),
    (
        "id not a string or number",
        '{"type": "FeatureCollection", "features": [{"type": "Feature", "id": {"a": 1},'
        ' "geometry": {"type": "MultiLineString", "coordinates": [[[1.0, 2.0], [3.0, 4.0]]]}}]}',
        "has an id of type",
    ),
    (
        "geometry not an object",
        '{"type": "FeatureCollection", "features": [{"type": "Feature",'
        ' "geometry": "MultiLineString"}]}',
        "not a MultiLineString object",
    ),
    (
        "geometry not a MultiLineString",
        '{"type": "FeatureCollection", "features": [{"type": "Feature",'
        ' "geometry": {"type": "Point", "coordinates": [1.0, 2.0]}}]}',
        "not 'MultiLineString'",
    ),
    (
        "coordinates not a list",
        '{"type": "FeatureCollection", "features": [{"type": "Feature",'
        ' "geometry": {"type": "MultiLineString", "coordinates": {}}}]}',
        "not a list of lines",
    ),
    (
        "line not a list",
        '{"type": "FeatureCollection", "features": [{"type": "Feature",'
        ' "geometry": {"type": "MultiLineString", "coordinates": [{"a": 1}]}}]}',
        "not a list of positions",
    ),
    (
        "line of numbers, not positions",
        '{"type": "FeatureCollection", "features": [{"type": "Feature",'
        ' "geometry": {"type": "MultiLineString", "coordinates": [[1.0, 2.0]]}}]}',
        "not a",
    ),
    (
        "position with three numbers",
        '{"type": "FeatureCollection", "features": [{"type": "Feature",'
        ' "geometry": {"type": "MultiLineString", "coordinates": ['
        "[[1.0, 2.0, 3.0], [4.0, 5.0, 6.0]]]}}]}",
        "not a",
    ),
    (
        "position with one number",
        '{"type": "FeatureCollection", "features": [{"type": "Feature",'
        ' "geometry": {"type": "MultiLineString", "coordinates": [[[1.0], [2.0]]]}}]}',
        "not a",
    ),
    (
        "position with a string",
        '{"type": "FeatureCollection", "features": [{"type": "Feature",'
        ' "geometry": {"type": "MultiLineString", "coordinates": ['
        '[[10.0, "20.0"], [1.0, 2.0]]]}}]}',
        "which is not a JSON number",
    ),
    (
        "position with a boolean",
        '{"type": "FeatureCollection", "features": [{"type": "Feature",'
        ' "geometry": {"type": "MultiLineString", "coordinates": [[[true, 20.0], [1.0, 2.0]]]}}]}',
        "which is not a JSON number",
    ),
    (
        "position with a number no float can hold",
        '{"type": "FeatureCollection", "features": [{"type": "Feature",'
        ' "geometry": {"type": "MultiLineString", "coordinates": ['
        '[[1' + "0" * 400 + ', 20.0], [1.0, 2.0]]]}}]}',
        "too large for a coordinate",
    ),
    (
        "feature that is not a Feature",
        '{"type": "FeatureCollection", "features": [{"type": "Point",'
        ' "geometry": {"type": "MultiLineString", "coordinates": [[[1.0, 2.0], [3.0, 4.0]]]}}]}',
        "not 'Feature'",
    ),
    (
        "id that is a boolean",
        '{"type": "FeatureCollection", "features": [{"type": "Feature", "id": true,'
        ' "geometry": {"type": "MultiLineString", "coordinates": [[[1.0, 2.0], [3.0, 4.0]]]}}]}',
        "an id of type bool",
    ),
]


@pytest.mark.parametrize(("name", "text", "match"), _BAD_DOCUMENTS)
def test_read_features_refuses_a_malformed_document(tmp_path, name, text, match) -> None:
    """Each structural violation names itself in the error, rather than packing garbage."""
    source = tmp_path / f"{name}.json"
    source.write_text(text, encoding="utf-8")
    with pytest.raises(pack.ConstellationFormatError, match=match):
        pack.read_constellation_features(source)


@pytest.mark.parametrize(("name", "text", "match"), _BAD_DOCUMENTS)
def test_main_exits_two_on_a_malformed_document(tmp_path, capsys, name, text, match) -> None:
    """A malformed GeoJSON is exit 2 on stderr, like tools/check_screenshot.py's unusable input."""
    source = tmp_path / f"{name}.json"
    source.write_text(text, encoding="utf-8")
    out_dir = tmp_path / "out"
    assert pack.main(["--out-dir", str(out_dir)], input_path=source) == 2
    captured = capsys.readouterr()
    assert match in captured.err
    assert not captured.out
    assert not (out_dir / pack.PACKED_NAME).exists()


def test_read_constellation_features_refuses_a_missing_file(tmp_path) -> None:
    """A path that is not there is a named format error, not a crash or an empty blob."""
    with pytest.raises(pack.ConstellationFormatError, match="cannot read"):
        pack.read_constellation_features(tmp_path / "absent.json")
    assert pack.main(["--out-dir", str(tmp_path / "out")], input_path=tmp_path / "absent.json") == 2


# ---------------------------------------------------------------------------
# --check: the file on disk is exactly what the GeoJSON gives
# ---------------------------------------------------------------------------


def test_check_accepts_a_freshly_packed_file(tmp_path, packed, capsys) -> None:
    """--check on a freshly packed file reports OK and exits 0."""
    out_dir = tmp_path / "rom"
    assert pack.main(["--out-dir", str(out_dir)]) == 0
    target = out_dir / pack.PACKED_NAME
    assert target.is_file()
    assert target.read_bytes() == packed
    assert pack.check(packed, target) == 0
    assert "OK" in capsys.readouterr().out


def test_check_detects_drift(tmp_path, packed, capsys) -> None:
    """A one-byte change in the committed file is drift: --check exits 1 and says DRIFT.

    The byte is flipped rather than written as 0x00, because a record byte that already
    happens to be 0x00 would make the tampering a no-op and the gate would compare the
    file with itself."""
    out_dir = tmp_path / "rom"
    out_dir.mkdir(parents=True)
    target = out_dir / pack.PACKED_NAME
    index = pack.HEADER_SIZE + 20
    target.write_bytes(_tamper(packed, index, packed[index] ^ 0xFF))
    assert pack.check(packed, target) == 1
    assert pack.main(["--check", "--out-dir", str(out_dir)]) == 1
    report = capsys.readouterr().out
    assert "DRIFT" in report
    assert "first difference at byte" in report


def test_check_detects_a_wrong_record_count(tmp_path, packed, capsys) -> None:
    """Dropping a whole record is drift too, even though the header still looks valid."""
    out_dir = tmp_path / "rom"
    out_dir.mkdir(parents=True)
    target = out_dir / pack.PACKED_NAME
    target.write_bytes(packed[: -pack.RECORD_SIZE])
    assert pack.check(packed, target) == 1
    report = capsys.readouterr().out
    assert "DRIFT" in report
    assert "the segment counts differ" in report


def test_check_reports_a_missing_file(tmp_path, packed, capsys) -> None:
    """--check with nothing packed yet fails with the command that would pack it."""
    out_dir = tmp_path / "rom"
    assert pack.check(packed, out_dir / pack.PACKED_NAME) == 1
    assert pack.main(["--check", "--out-dir", str(out_dir)]) == 1
    report = capsys.readouterr().out
    assert "MISSING" in report
    assert "pack_constellations.py --out-dir" in report
    assert not (out_dir / pack.PACKED_NAME).exists()


def test_check_passes_over_a_freshly_packed_blob(tmp_path, capsys) -> None:
    """The round-trip gate that never skips: pack the committed GeoJSON into a directory
    of its own and let ``--check`` compare against what was just written, so the acceptance
    criterion is decided by bytes this test made, in a checkout that never ran ``make rom``
    as well as in one that did."""
    out_dir = tmp_path / "fresh"
    assert pack.main(["--out-dir", str(out_dir)]) == 0
    capsys.readouterr()
    assert pack.check(pack.pack_constellations(
        pack.select_segments(pack.read_constellation_features())), out_dir / pack.PACKED_NAME) == 0
    assert pack.main(["--check", "--out-dir", str(out_dir)]) == 0
    assert "OK" in capsys.readouterr().out


def test_check_passes_over_the_staged_rom_blob() -> None:
    """The same comparison over the build output: ``rom/filesystem/`` is not committed, so
    a checkout that has never run ``make rom`` skips this one -- the freshly packed blob
    above is the gate that always runs -- while a checkout that has it must not keep a
    stale blob in it.
    """
    target = ROOT / "rom" / "filesystem" / pack.PACKED_NAME
    if not target.is_file():
        pytest.skip(f"{target} is staged by 'make rom' and is not present in this checkout")
    segments = pack.select_segments(pack.read_constellation_features())
    assert pack.check(pack.pack_constellations(segments), target) == 0
    assert pack.main(["--check", "--out-dir", str(target.parent)]) == 0


# ---------------------------------------------------------------------------
# The ROM build ships exactly these bytes inside its DragonFS image
# ---------------------------------------------------------------------------


@pytest.mark.skipif(NEEDS_TOOLCHAIN, reason="needs the N64 toolchain (N64_INST)")
def test_make_rom_ships_the_packed_bytes_inside_the_filesystem_image(packed) -> None:
    """The ROM half of the promise, folded in from the deleted N64P-5 end-to-end gate:
    the file ``dfs_open("constellations.bin")`` will read is the blob the packer wrote,
    byte for byte, inside the DragonFS image the ROM carries -- and the image carries no
    second constellation asset beside it.  ``_make`` and the toolchain skip are the DFS
    assets gate's own build helpers, reused rather than copied."""
    _make("rom")
    staged = (ROOT / "rom" / "filesystem" / pack.PACKED_NAME).read_bytes()
    assert staged == packed, "make rom staged bytes other than the committed GeoJSON gives"
    image = (ROOT / "rom" / "build" / "rom.dfs").read_bytes()
    assert pack.PACKED_NAME.encode() in image, (
        f"the DragonFS image carries no {pack.PACKED_NAME} entry"
    )
    assert image.count(staged) == 1, (
        "the packed stick figures are not in the DragonFS image exactly once"
    )
    assert image.count(pack.MAGIC) == 1, "the image holds more than one constellation asset"
    assert (ROOT / "rom" / "rom.z64").is_file(), "make rom produced no ROM"


# ---------------------------------------------------------------------------
# docs/DEVELOPING.md's format section quotes the file's own counts
# ---------------------------------------------------------------------------


def test_developing_constellations_counts_are_the_committed_files_counts(census) -> None:
    """The counts docs/DEVELOPING.md states for the stick figures are the census's.

    They are counted from the committed GeoJSON, never hand-written.
    """
    developing = DEVELOPING_PATH.read_text(encoding="utf-8")
    _, _, rest = developing.partition("## constellations.bin format")
    section, _, _ = rest.partition("\n## ")
    flat = " ".join(section.split())
    skipped = census.skipped_non_finite + census.skipped_out_of_range + census.skipped_zero_length
    expected = (
        f"gives {census.features} features, {census.lines} lines, {census.points} points "
        f"and {census.kept} segments ({skipped} skipped), i.e. an "
        f"{pack.HEADER_SIZE + census.kept * pack.RECORD_SIZE}-byte file"
    )
    assert expected in flat, (
        "docs/DEVELOPING.md's constellations counts are not the committed file's"
    )
    assert pack.MAGIC.decode("ascii") in flat
    assert f"{pack.HEADER_SIZE}-byte header" in flat
    assert f"{pack.RECORD_SIZE}-byte records" in flat
