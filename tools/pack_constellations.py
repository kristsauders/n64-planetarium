"""Pack the staged d3-celestial stick figures into the ROM's constellation binary.

docs/PLAN.md step 4, part 1.

What this writes
----------------

``<out-dir>/constellations.bin`` — a 16-byte header followed by fixed 16-byte
records, the layout docs/specs/N64P-5-prd.yaml records as the ticket's data model:

=====  =====  =============================================================
bytes  type   field
=====  =====  =============================================================
0-3    char*  magic ``N64C``
4-5    u16    format version, 1
6-7    u16    record size, 16
8-11   u32    record count
12-15  u32    reserved flags, always 0
=====  =====  =============================================================

Then ``record_count`` records of 16 bytes, all little-endian:

=====  =====  =============================================================
bytes  type   field
=====  =====  =============================================================
0-3    f32    J2000 right ascension of the first end, degrees
4-7    f32    J2000 declination of the first end, degrees
8-11   f32    J2000 right ascension of the second end, degrees
12-15  f32    J2000 declination of the second end, degrees
=====  =====  =============================================================

Every integer and float is little-endian, i.e. the VR4300's own byte order under
``n64.mk``, so the ROM reads a record with one ``dfs_read`` and no field
conversion.  There are no timestamps, no source paths, no constellation names and
no host-dependent values in the file: the same GeoJSON always gives the same
bytes, which is what ``--check`` compares.

What gets packed
----------------

The input is ``data/constellations/constellations.lines.json``, the GeoJSON
FeatureCollection staged by docs/specs/N64P-5-prd.yaml EPIC-1: 89 features, each a
``MultiLineString`` of ``[RA degrees, Dec degrees]`` pairs in J2000.  A line of *n*
points is *n-1* segments, so consecutive points become consecutive records, in the
order the file lists features, lines and points — a total order that does not depend
on dict iteration or on the host.

Endpoints are coordinates, not catalog references: docs/specs/N64P-5-prd.yaml
records the decision that no segment end is resolved against ``data/bsc5.dat.gz``,
so a packed record is exactly the pair the GeoJSON gives and nothing else.  RA and
Dec stay degrees on disk; the ROM divides RA by 15.0 and precesses each endpoint
once at startup, exactly as it does for the stars.

A segment is dropped rather than packed when one of its ends is not a number the
console can use — a NaN or infinite coordinate, an RA outside ``[-180, 180]`` or a
Dec outside ``[-90, 90]`` — or when both ends are the same point, which would ask
the RDP to shade a zero-length quad.  A ``MultiLineString`` with no usable points,
or a line with fewer than two of them, contributes no records; a feature that
contributes nothing is skipped rather than making the packer fail.  The skipped
counts are reported, so a source file that goes bad shows up as a changing count
and not as a silently shorter picture.

A *malformed* file is a different thing from a degenerate one and is refused: a
top level that is not a ``FeatureCollection``, a feature or geometry that is not an
object, a geometry that is not a ``MultiLineString``, a coordinate that is not a
pair of JSON numbers.  That is a ``ConstellationFormatError`` and exit 2, matching
the unusable-input exit of ``tools/check_screenshot.py``.

Precision
---------

Every packed number is a float32 written with :mod:`skymodel.precision` and asserted
finite here, so a coordinate that cannot be a console number never reaches the ROM.
The rounding error of a binary32 angle near 180 degrees is under 1e-5 degrees, far
inside docs/ACCURACY.md's 0.05 degree tolerance, and the same rounding happens again
on the console when it loads the record, which is why the round trip
:func:`unpack_constellations` :func:`pack_constellations` reproduces the values
exactly rather than approximately.

Run it with ``python3 tools/pack_constellations.py --out-dir DIR`` (writes
DIR/constellations.bin, creating DIR) and ``--check`` to regenerate in memory and
fail on any drift against the file already there.
"""

from __future__ import annotations

import argparse
import json
import math
import struct
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"

if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from skymodel import precision  # noqa: E402

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence

__all__ = [
    "CONSTELLATIONS_PATH",
    "DEC_MAX",
    "DEC_MIN",
    "DEFAULT_OUT_DIR",
    "FORMAT_VERSION",
    "HEADER_SIZE",
    "MAGIC",
    "PACKED_NAME",
    "RA_MAX",
    "RA_MIN",
    "RECORD_SIZE",
    "RESERVED_FLAGS",
    "ConstellationFeature",
    "ConstellationFormatError",
    "ConstellationHeader",
    "ConstellationPackError",
    "ConstellationSegment",
    "SelectStats",
    "check",
    "main",
    "pack_constellations",
    "read_constellation_features",
    "read_header",
    "select_segments",
    "summarise",
    "unpack_constellations",
]

#: The GeoJSON the packer reads, staged with its licence by docs/specs/N64P-5-prd.yaml EPIC-1.
CONSTELLATIONS_PATH = ROOT / "data" / "constellations" / "constellations.lines.json"

#: The directory the ``--out-dir`` default writes into.  ``build/`` is gitignored, so the
#: packed binary stays out of git exactly as a ROM does.
DEFAULT_OUT_DIR = ROOT / "build"

#: The file name the packer writes, i.e. the path the ROM opens in its DragonFS image.
PACKED_NAME = "constellations.bin"

#: The four magic bytes a reader checks before it believes anything else in the file.
MAGIC = b"N64C"

#: The format revision.  A reader refuses any version it does not implement.
FORMAT_VERSION = 1

#: Bytes per record: four float32 fields, i.e. the two endpoints of one segment.
#: Repeated in the header so the ROM can check its own segment struct against the file.
RECORD_SIZE = 16

#: Bytes per header: magic(4) + version(2) + record_size(2) + count(4) + reserved(4).
HEADER_SIZE = 16

#: The header's last field.  It is zero in every file this format writes, and a reader
#: refuses any other value rather than guessing what a flag it does not know means.
RESERVED_FLAGS = 0

#: The RA range the GeoJSON uses, per docs/specs/N64P-5-prd.yaml's data model.
RA_MIN, RA_MAX = -180.0, 180.0

#: The Dec range a coordinate has to be inside to be packable.
DEC_MIN, DEC_MAX = -90.0, 90.0

_HEADER = struct.Struct("<4sHHII")
_RECORD = struct.Struct("<ffff")


if _HEADER.size != HEADER_SIZE or _RECORD.size != RECORD_SIZE:  # pragma: no cover
    raise RuntimeError(
        f"pack_constellations: struct sizes {(_HEADER.size, _RECORD.size)} do not give "
        f"a {HEADER_SIZE}-byte header and {RECORD_SIZE}-byte records"
    )


class ConstellationPackError(ValueError):
    """A coordinate that cannot become a console float32, naming the feature it came from."""


class ConstellationFormatError(ValueError):
    """A GeoJSON blob that is not the FeatureCollection this packer reads, or a
    constellations.bin blob whose header or body is not what this format says."""


@dataclass(frozen=True)
class ConstellationPoint:
    """One ``[RA degrees, Dec degrees]`` pair as the GeoJSON gives it.

    The values are the raw JSON numbers here, not yet float32 and not yet range
    checked: reading is structure, selecting is what decides usability, so a
    degenerate coordinate is visible to :func:`select_segments` instead of being
    dropped where nobody counts it.
    """

    ra_degrees: float
    dec_degrees: float


@dataclass(frozen=True)
class ConstellationFeature:
    """One stick figure as read: its id, its rank and its lines of points.

    ``feature_id`` is the GeoJSON ``id`` (the three-letter constellation abbreviation,
    or ``None`` when the file carries none) and ``rank`` the ``properties.rank`` line
    weight as the file spells it.  Neither is packed: they name a feature in a report,
    and the ROM only needs its segments.
    """

    feature_id: str | None
    rank: str | None
    lines: tuple[tuple[ConstellationPoint, ...], ...]


@dataclass(frozen=True)
class ConstellationSegment:
    """One packed segment: the two endpoints of one line, as float32 degrees."""

    ra1_degrees: float
    dec1_degrees: float
    ra2_degrees: float
    dec2_degrees: float


@dataclass(frozen=True)
class ConstellationHeader:
    """The 16 header bytes, decoded and validated."""

    version: int
    record_size: int
    record_count: int
    reserved_flags: int


@dataclass(frozen=True)
class SelectStats:
    """What selecting did to the features, so a report can say what was dropped."""

    features: int
    lines: int
    points: int
    candidate_segments: int
    skipped_non_finite: int
    skipped_out_of_range: int
    skipped_zero_length: int
    kept: int


def _document(path: Path) -> dict[str, object]:
    """Return the GeoJSON FeatureCollection at *path* as a mapping.

    :raises ConstellationFormatError: when the file is not readable, is not JSON, is
    not an object, is not a ``FeatureCollection``, or has no ``features`` list.
    """
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ConstellationFormatError(f"pack_constellations: cannot read {path}: {exc}") from exc
    except UnicodeDecodeError as exc:
        raise ConstellationFormatError(
            f"pack_constellations: {path} is not UTF-8 text: {exc}"
        ) from exc
    try:
        document = json.loads(text)
    except ValueError as exc:
        raise ConstellationFormatError(f"pack_constellations: {path} is not JSON: {exc}") from exc
    if not isinstance(document, dict):
        raise ConstellationFormatError(
            f"pack_constellations: {path} is a {type(document).__name__}, "
            "not a GeoJSON FeatureCollection object"
        )
    if document.get("type") != "FeatureCollection":
        raise ConstellationFormatError(
            f"pack_constellations: {path} has type {document.get('type')!r}, "
            "not 'FeatureCollection'"
        )
    if not isinstance(document.get("features"), list):
        raise ConstellationFormatError(
            f"pack_constellations: {path} has no 'features' list to pack"
        )
    return document


def _identifier(raw: object, where: str) -> str | None:
    """Return a GeoJSON ``id`` as text, refusing one that is neither text nor a number."""
    if raw is None or isinstance(raw, str):
        return raw
    if isinstance(raw, bool):
        raise ConstellationFormatError(
            f"pack_constellations: {where} has an id of type bool, "
            "not a string or a number"
        )
    if isinstance(raw, int):
        return str(raw)
    raise ConstellationFormatError(
        f"pack_constellations: {where} has an id of type {type(raw).__name__}, "
        "not a string or a number"
    )


def _point(raw: object, where: str) -> ConstellationPoint:
    """Return one GeoJSON position as a :class:`ConstellationPoint`.

    Only structure is checked here: exactly two JSON numbers, and no ``true``/``false``
    masquerading as a coordinate.  A NaN or an infinity is a *number* to JSON and stays
    a number in the point, because it is a degenerate coordinate to be skipped and
    counted by :func:`select_segments`, not a malformed file to be refused.  A JSON
    integer too large for a float is the one exception: it is refused as malformed,
    because a literal of hundreds of digits is not a coordinate that happens to be
    non-finite (see :func:`_number`).

    :raises ConstellationFormatError: when the position is not a two-element list of
    JSON numbers.
    """
    if not isinstance(raw, list) or len(raw) != 2:
        raise ConstellationFormatError(
            f"pack_constellations: {where} has the position {raw!r}, "
            "not a [RA degrees, Dec degrees] pair"
        )
    numbers: list[float] = []
    for value in raw:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ConstellationFormatError(
                f"pack_constellations: {where} has the position {raw!r} with the "
                f"value {value!r}, which is not a JSON number"
            )
        numbers.append(_number(value, raw, where))
    return ConstellationPoint(ra_degrees=numbers[0], dec_degrees=numbers[1])


def _number(value: int | float, raw: object, where: str) -> float:
    """Return one JSON number as a Python float, refusing one JSON can write but a
    float cannot hold (a coordinate literal with hundreds of digits).

    :raises ConstellationFormatError: when the literal overflows float64.
    """
    try:
        return float(value)
    except OverflowError as exc:
        raise ConstellationFormatError(
            f"pack_constellations: {where} has the position {raw!r} with the "
            f"number {value!r}, which is too large for a coordinate"
        ) from exc


def _lines(geometry: object, where: str) -> tuple[tuple[ConstellationPoint, ...], ...]:
    """Return the lines of a ``MultiLineString`` geometry.

    :raises ConstellationFormatError: when the geometry is not an object, is not a
    ``MultiLineString``, or has coordinates that are not a list of lists of positions.
    """
    if not isinstance(geometry, dict):
        raise ConstellationFormatError(
            f"pack_constellations: {where} has a geometry of type "
            f"{type(geometry).__name__}, not a MultiLineString object"
        )
    if geometry.get("type") != "MultiLineString":
        raise ConstellationFormatError(
            f"pack_constellations: {where} has geometry type {geometry.get('type')!r}, "
            "not 'MultiLineString'"
        )
    coordinates = geometry.get("coordinates")
    if not isinstance(coordinates, list):
        raise ConstellationFormatError(
            f"pack_constellations: {where} has coordinates of type "
            f"{type(coordinates).__name__}, not a list of lines"
        )
    lines: list[tuple[ConstellationPoint, ...]] = []
    for line_index, line in enumerate(coordinates):
        if not isinstance(line, list):
            raise ConstellationFormatError(
                f"pack_constellations: {where} line {line_index} is of type "
                f"{type(line).__name__}, not a list of positions"
            )
        lines.append(
            tuple(_point(point, f"{where} line {line_index}") for point in line)
        )
    return tuple(lines)


def read_constellation_features(
    path: Path = CONSTELLATIONS_PATH,
) -> tuple[ConstellationFeature, ...]:
    """Return the stick figures of the GeoJSON at *path*, in file order.

    Reading is the structural half: the FeatureCollection, its features, their
    ``MultiLineString`` geometries and their positions are checked as data, and what
    comes back is the file's own order — feature order, line order, point order — which
    is what makes the packed output deterministic.  Whether a coordinate is any good is
    decided later, by :func:`select_segments`, so the counts of what was dropped stay
    visible.

    A ``geometry`` of ``null`` is legal GeoJSON and gives a feature with no lines; the
    feature is skipped by the selection rather than refused here.

    :raises ConstellationFormatError: on anything that is not the FeatureCollection this
    packer reads.
    """
    document = _document(Path(path))
    features: list[ConstellationFeature] = []
    for index, raw in enumerate(document["features"]):
        if not isinstance(raw, dict):
            raise ConstellationFormatError(
                f"pack_constellations: feature {index} is of type {type(raw).__name__}, "
                "not a GeoJSON feature object"
            )
        if raw.get("type") != "Feature":
            raise ConstellationFormatError(
                f"pack_constellations: feature {index} has type {raw.get('type')!r}, "
                "not 'Feature'"
            )
        where = f"feature {index}"
        properties = raw.get("properties")
        if properties is not None and not isinstance(properties, dict):
            raise ConstellationFormatError(
                f"pack_constellations: {where} has properties of type "
                f"{type(properties).__name__}, not an object"
            )
        rank_value = (properties or {}).get("rank")
        geometry = raw.get("geometry")
        lines = () if geometry is None else _lines(geometry, where)
        feature_id = _identifier(raw.get("id"), where)
        where = f"{where} {feature_id}" if feature_id else where
        rank = None if rank_value is None else _identifier(rank_value, where)
        features.append(ConstellationFeature(feature_id=feature_id, rank=rank, lines=lines))
    return tuple(features)


def _f32_point(point: ConstellationPoint, where: str) -> tuple[float, float]:
    """Return *point*'s two angles as float32, refusing one that cannot be one.

    :raises ConstellationPackError: when a coordinate is NaN, infinite or outside the
    float32 range.  :func:`select_segments` already drops those, so this is the last
    gate before a number becomes a record rather than a first line of defence.
    """
    return (
        _finite_f32(point.ra_degrees, f"{where} ra_degrees"),
        _finite_f32(point.dec_degrees, f"{where} dec_degrees"),
    )


def _finite_f32(value: float, what: str) -> float:
    """Return *value* as a float32, refusing a non-finite one.

    :raises ConstellationPackError: when *value* is NaN, infinite or outside the float32
    range, naming *what* (a feature and field) rather than letting a NaN travel into a
    record and become a line drawn to nowhere.
    """
    try:
        converted = precision.f32(value)
    except OverflowError as exc:
        raise ConstellationPackError(
            f"pack_constellations: {what} = {value!r} is not a float32: {exc}"
        ) from exc
    if not math.isfinite(converted) or not precision.is_f32(converted):
        raise ConstellationPackError(
            f"pack_constellations: {what} = {value!r} is not a finite float32"
        )
    return converted


def _segment_usability(
    start: ConstellationPoint,
    end: ConstellationPoint,
) -> str | None:
    """Return why this segment cannot be drawn, or ``None`` when it can.

    The reasons are the ones the packer counts: ``"non-finite"`` for a NaN or infinite
    angle, ``"out-of-range"`` for an RA outside :data:`RA_MIN`..:data:`RA_MAX` or a Dec
    outside :data:`DEC_MIN`..:data:`DEC_MAX`, and ``"zero-length"`` for two ends that are
    the same point — as read, or once both are float32, because on the console those two
    ends are the same pixel coordinate and the quad between them has no area.
    """
    for point in (start, end):
        if not (math.isfinite(point.ra_degrees) and math.isfinite(point.dec_degrees)):
            return "non-finite"
    for point in (start, end):
        if not RA_MIN <= point.ra_degrees <= RA_MAX or not DEC_MIN <= point.dec_degrees <= DEC_MAX:
            return "out-of-range"
    if start == end:
        return "zero-length"
    return None


def _select(
    features: Iterable[ConstellationFeature],
) -> tuple[tuple[ConstellationSegment, ...], SelectStats]:
    """Return the packable segments of *features* and the counts of what was dropped.

    A line of *n* points becomes the *n-1* segments joining consecutive points, and the
    iteration order is the order the caller's features came in, then their lines, then
    their points: no sets, no dict order, no host dependence.  A line with 0 or 1 points,
    an empty ``MultiLineString`` and a feature with no geometry simply contribute
    nothing, and every segment dropped for a reason is counted under that reason.
    """
    segments: list[ConstellationSegment] = []
    features_read = lines_read = points_read = candidates = 0
    skipped = {"non-finite": 0, "out-of-range": 0, "zero-length": 0}
    for feature in features:
        features_read += 1
        where = f"feature {feature.feature_id}" if feature.feature_id else "feature"
        for line in feature.lines:
            lines_read += 1
            points_read += len(line)
            for index in range(len(line) - 1):
                candidates += 1
                start, end = line[index], line[index + 1]
                reason = _segment_usability(start, end)
                if reason is not None:
                    skipped[reason] += 1
                    continue
                ra1, dec1 = _f32_point(start, where)
                ra2, dec2 = _f32_point(end, where)
                if (ra1, dec1) == (ra2, dec2):
                    skipped["zero-length"] += 1
                    continue
                segments.append(
                    ConstellationSegment(
                        ra1_degrees=ra1,
                        dec1_degrees=dec1,
                        ra2_degrees=ra2,
                        dec2_degrees=dec2,
                    )
                )
    stats = SelectStats(
        features=features_read,
        lines=lines_read,
        points=points_read,
        candidate_segments=candidates,
        skipped_non_finite=skipped["non-finite"],
        skipped_out_of_range=skipped["out-of-range"],
        skipped_zero_length=skipped["zero-length"],
        kept=len(segments),
    )
    return tuple(segments), stats


def select_segments(
    features: Iterable[ConstellationFeature],
) -> tuple[ConstellationSegment, ...]:
    """Return the packable segments of *features*, in packing order.

    This is what :func:`pack_constellations` is fed: the consecutive point pairs of every
    usable line, with the unusable ones already dropped for the reasons
    :func:`_segment_usability` names.  The order is the file's own order, which is what
    makes two runs over the same GeoJSON byte-identical.
    """
    return _select(features)[0]


def _record_bytes(segment: ConstellationSegment) -> bytes:
    """Return the 16 bytes of one segment, refusing an end that is not a float32."""
    where = "segment"
    return _RECORD.pack(
        _finite_f32(segment.ra1_degrees, f"{where} ra1_degrees"),
        _finite_f32(segment.dec1_degrees, f"{where} dec1_degrees"),
        _finite_f32(segment.ra2_degrees, f"{where} ra2_degrees"),
        _finite_f32(segment.dec2_degrees, f"{where} dec2_degrees"),
    )


def pack_constellations(segments: Iterable[ConstellationSegment]) -> bytes:
    """Return the whole constellations.bin blob for *segments*: header plus records.

    Pure and deterministic: no clock, no source paths, no names, no host anything, so two
    calls over the same GeoJSON give byte-identical output, which is what ``--check`` and
    the ROM build rely on.  The record count is counted from the segments, never written
    by hand, and the reserved flags are the :data:`RESERVED_FLAGS` this format defines.

    :raises ConstellationPackError: when a segment end cannot be a finite float32.
    """
    ordered = tuple(segments)
    header = _HEADER.pack(MAGIC, FORMAT_VERSION, RECORD_SIZE, len(ordered), RESERVED_FLAGS)
    body = b"".join(_record_bytes(segment) for segment in ordered)
    if len(header) != HEADER_SIZE or len(body) != len(ordered) * RECORD_SIZE:
        raise ConstellationPackError(
            f"pack_constellations: built a {len(header)}-byte header and a {len(body)}-byte "
            f"body for {len(ordered)} segments"
        )
    return header + body


def read_header(data: bytes) -> ConstellationHeader:
    """Return the validated header of *data*.

    :raises ConstellationFormatError: on a short blob, a wrong magic, a version this
    reader does not implement, a record size other than :data:`RECORD_SIZE`, or reserved
    flags that are not the :data:`RESERVED_FLAGS` this format writes.
    """
    if len(data) < HEADER_SIZE:
        raise ConstellationFormatError(
            f"unpack_constellations: {len(data)} bytes is shorter than the "
            f"{HEADER_SIZE}-byte header"
        )
    magic, version, record_size, record_count, reserved_flags = _HEADER.unpack(data[:HEADER_SIZE])
    if magic != MAGIC:
        raise ConstellationFormatError(
            f"unpack_constellations: magic {magic!r} is not {MAGIC!r}; "
            "this is not packed constellations"
        )
    if version != FORMAT_VERSION:
        raise ConstellationFormatError(
            f"unpack_constellations: version {version} is not supported "
            f"(this reader has {FORMAT_VERSION})"
        )
    if record_size != RECORD_SIZE:
        raise ConstellationFormatError(
            f"unpack_constellations: record_size {record_size} in the header is not {RECORD_SIZE}"
        )
    if reserved_flags != RESERVED_FLAGS:
        raise ConstellationFormatError(
            f"unpack_constellations: reserved flags {reserved_flags} are not {RESERVED_FLAGS}; "
            "this file sets flags this reader does not implement"
        )
    return ConstellationHeader(
        version=version,
        record_size=record_size,
        record_count=record_count,
        reserved_flags=reserved_flags,
    )


def unpack_constellations(data: bytes) -> tuple[ConstellationSegment, ...]:
    """Return the segments of the packed blob *data*, read back as float32 values.

    The header is validated before any record is decoded, and the body length has to be
    exactly ``record_count * record_size``, so a truncated or padded file, a foreign
    magic, a version this reader does not implement or a record size that does not match
    the ROM's segment struct all raise rather than yielding a tail of garbage records.

    :raises ConstellationFormatError: on any header or body-length problem.
    """
    header = read_header(data)
    body = data[HEADER_SIZE:]
    expected = header.record_count * header.record_size
    if len(body) != expected:
        raise ConstellationFormatError(
            f"unpack_constellations: body is {len(body)} bytes, the header says "
            f"{header.record_count} segments x {header.record_size} bytes = {expected}"
        )
    segments: list[ConstellationSegment] = []
    for index in range(header.record_count):
        start = index * header.record_size
        ra1, dec1, ra2, dec2 = _RECORD.unpack(body[start : start + RECORD_SIZE])
        segments.append(
            ConstellationSegment(
                ra1_degrees=ra1,
                dec1_degrees=dec1,
                ra2_degrees=ra2,
                dec2_degrees=dec2,
            )
        )
    return tuple(segments)


def summarise(data: bytes) -> str:
    """Return the one-line report of what the packed blob *data* holds."""
    header = read_header(data)
    segments = unpack_constellations(data)
    if segments:
        ends = [(segment.ra1_degrees, segment.dec1_degrees) for segment in segments]
        ends += [(segment.ra2_degrees, segment.dec2_degrees) for segment in segments]
        ra_low = min(ra for ra, _ in ends)
        ra_high = max(ra for ra, _ in ends)
        dec_low = min(dec for _, dec in ends)
        dec_high = max(dec for _, dec in ends)
        span = f"RA {ra_low}..{ra_high}, Dec {dec_low}..{dec_high}"
    else:
        span = "no segments"
    return (
        f"version {header.version}, record_size {header.record_size}, "
        f"{header.record_count} segments, reserved {header.reserved_flags}, "
        f"{span}, {len(data)} bytes"
    )


def check(packed: bytes, target: Path) -> int:
    """Compare the freshly packed bytes with *target*; 0 when they are identical."""
    pack_command = f"python3 tools/pack_constellations.py --out-dir {target.parent}"
    if not target.is_file():
        print(f"MISSING {target}: run '{pack_command}'")
        return 1
    committed = target.read_bytes()
    if committed == packed:
        print(f"OK {target}: {len(committed)} bytes unchanged")
        return 0
    shared = min(len(committed), len(packed))
    offset = next((index for index in range(shared) if committed[index] != packed[index]), shared)
    print(f"DRIFT {target}: {len(committed)} committed bytes vs {len(packed)} regenerated")
    if offset == shared:
        print("DRIFT one blob is a prefix of the other, so the segment counts differ")
        return 1
    print(
        f"DRIFT first difference at byte {offset}: "
        f"committed 0x{committed[offset]:02X} vs regenerated 0x{packed[offset]:02X}"
    )
    return 1


def main(argv: Sequence[str] | None = None, *, input_path: Path | None = None) -> int:
    """Pack the committed stick figures into constellations.bin, or check it with --check.

    Exit codes: 0 on success, 1 on a drift found by ``--check``, 2 when the GeoJSON is not
    the FeatureCollection this packer reads (unreadable, not UTF-8, not JSON, not a
    FeatureCollection, a member that is not a ``Feature``, an id that is a bool, or a
    coordinate that is not a pair of numbers or is too large for a float), when the pack
    stage refuses a segment, or when the target file cannot be read or written; 3 when the
    pack stage itself fails.

    *input_path* is the GeoJSON to pack and defaults to :data:`CONSTELLATIONS_PATH`; it is
    a keyword so a test can pack a fixture instead of the committed file.
    """
    parser = argparse.ArgumentParser(
        description=(
            "Pack the MultiLineString stick figures of "
            "data/constellations/constellations.lines.json into the compact binary the "
            "ROM ships in its DragonFS image: a 16-byte header (magic 'N64C', version, "
            "record size, segment count, reserved flags 0) and 16-byte little-endian "
            "float32 records (ra1_deg, dec1_deg, ra2_deg, dec2_deg) for every pair of "
            "consecutive points, in file order.  Coordinates that are not finite or are "
            "outside RA [-180, 180] / Dec [-90, 90], and zero-length pairs, are skipped "
            "and counted.  Writes <out-dir>/constellations.bin; with --check it "
            "regenerates the bytes in memory and exits 1 if the file already there is "
            "not exactly what the GeoJSON gives."
        )
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=DEFAULT_OUT_DIR,
        help=f"directory to write {PACKED_NAME} into, created when missing (default build/)",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="write nothing; exit 1 if the packed file is not exactly what the GeoJSON gives",
    )
    arguments = parser.parse_args(argv)

    source = CONSTELLATIONS_PATH if input_path is None else Path(input_path)
    try:
        features = read_constellation_features(source)
        segments, stats = _select(features)
        packed = pack_constellations(segments)
    except (ConstellationFormatError, ConstellationPackError) as exc:
        print(f"{exc}", file=sys.stderr)
        return 2
    except struct.error as exc:
        print(f"pack_constellations: packing failed: {exc}", file=sys.stderr)
        return 3

    target = arguments.out_dir / PACKED_NAME
    try:
        if arguments.check:
            return check(packed, target)

        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(packed)
    except OSError as exc:
        print(f"pack_constellations: {target} cannot be used: {exc}", file=sys.stderr)
        return 2
    print(f"wrote {target}: {len(packed)} bytes")
    print(summarise(packed))
    print(
        f"{stats.features} features, {stats.lines} lines, {stats.points} points, "
        f"{stats.candidate_segments} consecutive pairs -> {stats.kept} segments "
        f"(skipped {stats.skipped_non_finite} non-finite, "
        f"{stats.skipped_out_of_range} out of range, {stats.skipped_zero_length} zero length)"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())



