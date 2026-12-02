"""Pack the BSC5 catalog into the ROM's compact star binary (docs/PLAN.md step 3).

What this writes
----------------

``<out-dir>/stars.bin`` — a 16-byte header followed by fixed 16-byte records, the
layout docs/specs/N64P-3-prd.yaml records as the ticket's data model:

=====  =====  =============================================================
bytes  type   field
=====  =====  =============================================================
0-3    char*  magic ``N64P``
4-5    u16    format version, 1
6-7    u16    record size, 16
8-11   u32    record count
12-15  u32    magnitude cutoff as IEEE-754 binary32 bits (6.5 -> 0x40D00000)
=====  =====  =============================================================

Then ``record_count`` records of 16 bytes, all little-endian:

=====  =====  =============================================================
bytes  type   field
=====  =====  =============================================================
0-3    f32    J2000 right ascension, hours
4-7    f32    J2000 declination, degrees
8-11   f32    visual magnitude
12-15  f32    B-V colour index, or the quiet NaN 0x7FC00000 when blank
=====  =====  =============================================================

Every integer and float is little-endian, i.e. the VR4300's own byte order under
``n64.mk``, so the ROM's ``struct star_entry { float ra_hours, dec_degrees, vmag,
bv; }`` reads a record with one ``dfs_read`` and no field conversion.  There are
no timestamps, no source paths and no host-dependent values in the file: the same
catalog always gives the same bytes, which is what ``--check`` compares.

What gets packed
----------------

The selection is the catalog module's, not a re-parse of the BSC5 bytes:
:func:`skymodel.catalog.read_catalog` already returns :class:`StarRecord` objects
and already drops the entries with no J2000 position or Vmag (the 14 novae and
extragalactic objects the file keeps only to preserve the HR numbering).  On top
of that this tool keeps only records with ``vmag < --limit-mag`` (6.5) and orders
them by ``(vmag, hr)``, the same total order :func:`skymodel.catalog.brightest`
commits in the vectors, so the record order does not depend on the order the file
was read in.  The record count is counted from the data, never written by hand.

B-V is packed and left unread in part 1 (docs/specs/N64P-3-prd.yaml,
"Pack B-V now but leave it unused by the ROM").  A blank B-V column is a *value*
in this format, not a missing field: it becomes the quiet NaN 0x7FC00000, which
the ROM never reads and a later tinting step can detect.

Precision
---------

Every packed number is a float32 written with :mod:`skymodel.precision` and
asserted finite here, so a catalog value that cannot be a console number is a
hard failure naming its HR rather than a NaN position on screen.  The rounding
error of a binary32 RA or Dec is under 1e-5 degrees, i.e. four orders inside
docs/ACCURACY.md's 0.05 degree star tolerance.  The cutoff in the header is the
float32 of the magnitude the cut actually applied, so a reader can tell which cut
produced the file it is holding.

Run it with ``python3 tools/pack_catalog.py --out-dir DIR`` (writes DIR/stars.bin,
creating DIR), ``--limit-mag`` to state the cutoff, and ``--check`` to regenerate
in memory and fail on any drift against the file already there.
"""

from __future__ import annotations

import argparse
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

from skymodel import catalog, precision  # noqa: E402

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence

__all__ = [
    "BV_NAN_BITS",
    "CATALOG_PATH",
    "DEFAULT_LIMIT_MAG",
    "DEFAULT_OUT_DIR",
    "FORMAT_VERSION",
    "HEADER_SIZE",
    "MAGIC",
    "PACKED_NAME",
    "RECORD_SIZE",
    "CatalogFormatError",
    "CatalogHeader",
    "CatalogPackError",
    "PackedStar",
    "check",
    "main",
    "pack_catalog",
    "read_header",
    "select_records",
    "summarise",
    "unpack_catalog",
]

CATALOG_PATH = ROOT / "data" / "bsc5.dat.gz"

#: The directory the ``--out-dir`` default writes into.  ``build/`` is gitignored,
#: so the packed binary stays out of git exactly as a ROM does.
DEFAULT_OUT_DIR = ROOT / "build"

#: The file name the packer writes, i.e. the path the ROM opens in its DragonFS image.
PACKED_NAME = "stars.bin"

#: The magnitude cut: strictly brighter than this is packed (docs/PLAN.md step 3).
DEFAULT_LIMIT_MAG = 6.5

#: The four magic bytes a reader checks before it believes anything else in the file.
MAGIC = b"N64P"

#: The format revision.  A reader refuses any version it does not implement.
FORMAT_VERSION = 1

#: Bytes per record: four float32 fields.  Repeated in the header so the ROM can
#: check its own ``sizeof(struct star_entry)`` against the file it opened.
RECORD_SIZE = 16

#: Bytes per header: magic(4) + version(2) + record_size(2) + count(4) + cutoff(4).
HEADER_SIZE = 16

#: The quiet NaN a blank B-V column is written as (IEEE-754 binary32).
BV_NAN_BITS = 0x7FC00000

_HEADER = struct.Struct("<4sHHII")
_POSITION = struct.Struct("<fff")
_RECORD = struct.Struct("<ffff")
_UINT32 = struct.Struct("<I")
_F32 = struct.Struct("<f")

if _HEADER.size != HEADER_SIZE or _RECORD.size != RECORD_SIZE:  # pragma: no cover
    raise RuntimeError(
        f"pack_catalog: struct sizes {(_HEADER.size, _RECORD.size)} do not give "
        f"a {HEADER_SIZE}-byte header and {RECORD_SIZE}-byte records"
    )


class CatalogPackError(ValueError):
    """A catalog value that cannot become a console float32, naming its HR."""


class CatalogFormatError(ValueError):
    """A stars.bin blob whose header or body is not what this format says."""


@dataclass(frozen=True)
class CatalogHeader:
    """The 16 header bytes, decoded and validated."""

    version: int
    record_size: int
    record_count: int
    cutoff_mag: float
    cutoff_bits: int


@dataclass(frozen=True)
class PackedStar:
    """One packed record, read back.

    ``bv`` is :data:`None` exactly where the file holds the :data:`BV_NAN_BITS`
    sentinel, i.e. where the catalog's B-V column was blank, so a round trip
    reproduces the catalog's own three-valued B-V rather than flattening blank to
    some magnitude-looking number.
    """

    ra_hours: float
    dec_degrees: float
    vmag: float
    bv: float | None


def select_records(
    records: Iterable[catalog.StarRecord],
    limit_mag: float = DEFAULT_LIMIT_MAG,
) -> tuple[catalog.StarRecord, ...]:
    """Return the records brighter than *limit_mag*, ordered by ``(vmag, hr)``.

    The strict comparison is the cut the ROM's star field is built for: a star at
    exactly the cutoff is out.  The sort key is the ``(vmag, hr)`` pair rather than
    Vmag alone, i.e. the key :func:`skymodel.catalog.brightest` commits, so the
    order is total, unique per HR, and identical for two runs over the same catalog
    whatever order the file's lines came in.

    Every record is validated as float32 *before* the cut, because the cut is not a
    safe filter: a NaN Vmag compares false against every cutoff and a Vmag outside
    the float32 range compares false as well, so cutting first would drop those
    records silently and leave the packer -- which does refuse them -- never seeing
    them.  A broken field is therefore an error naming its HR, whatever its
    magnitude looks like.
    """
    cutoff = _limit_mag_f32(limit_mag)
    kept = [record for record in records if _record_vmag_f32(record) < cutoff]
    return tuple(sorted(kept, key=lambda record: (record.vmag, record.hr)))


def _record_vmag_f32(record: catalog.StarRecord) -> float:
    """Return *record*'s Vmag as a float32, having refused any field that is not one.

    :raises CatalogPackError: when any of the four fields -- RA, Dec, Vmag or the
    optional B-V -- is NaN, infinite or outside the float32 range, naming the HR
    and the field.
    """
    _finite_f32(record.ra_hours, f"HR {record.hr} ra_hours")
    _finite_f32(record.dec_degrees, f"HR {record.hr} dec_degrees")
    vmag, _ = _finite_f32(record.vmag, f"HR {record.hr} vmag")
    if record.bv is not None:
        _finite_f32(record.bv, f"HR {record.hr} bv")
    return vmag


def _finite_f32(value: float, what: str) -> tuple[float, int]:
    """Return *value* as a float32 and its binary32 bits, refusing a non-finite one.

    :raises CatalogPackError: when *value* is NaN, infinite, or outside the float32
    range.  The failure names *what* (an HR and field, or the cutoff) rather than
    leaving a NaN to travel into the record and become an off-screen star.
    """
    try:
        converted = precision.f32(value)
    except OverflowError as exc:
        raise CatalogPackError(f"pack_catalog: {what} = {value!r} is not a float32: {exc}") from exc
    if not math.isfinite(converted) or not precision.is_f32(converted):
        raise CatalogPackError(f"pack_catalog: {what} = {value!r} is not a finite float32")
    return converted, int.from_bytes(_F32.pack(converted), "little")


def _limit_mag_f32(limit_mag: float) -> float:
    """Return *limit_mag* as a float32, refusing a cutoff the header cannot hold."""
    return _finite_f32(limit_mag, f"limit_mag {limit_mag!r}")[0]


def _record_bytes(record: catalog.StarRecord) -> bytes:
    """Return the 16 bytes of one record, or raise :class:`CatalogPackError`."""
    ra_hours, _ = _finite_f32(record.ra_hours, f"HR {record.hr} ra_hours")
    dec_degrees, _ = _finite_f32(record.dec_degrees, f"HR {record.hr} dec_degrees")
    vmag, _ = _finite_f32(record.vmag, f"HR {record.hr} vmag")
    position = _POSITION.pack(ra_hours, dec_degrees, vmag)
    if record.bv is None:
        return position + _UINT32.pack(BV_NAN_BITS)
    _, bv_bits = _finite_f32(record.bv, f"HR {record.hr} bv")
    return position + _UINT32.pack(bv_bits)


def pack_catalog(
    records: Iterable[catalog.StarRecord],
    limit_mag: float = DEFAULT_LIMIT_MAG,
) -> bytes:
    """Return the whole stars.bin blob for *records*: header plus 16-byte records.

    Pure and deterministic: no clock, no source paths, no host anything, so two
    calls over the same catalog give byte-identical output, which is what
    ``--check`` and the ROM build rely on.

    :raises CatalogPackError: when a record's position, magnitude or colour cannot
    be a finite float32.
    """
    cutoff, cutoff_bits = _finite_f32(limit_mag, f"limit_mag {limit_mag!r}")
    selected = select_records(records, cutoff)
    header = _HEADER.pack(MAGIC, FORMAT_VERSION, RECORD_SIZE, len(selected), cutoff_bits)
    body = b"".join(_record_bytes(record) for record in selected)
    if len(header) != HEADER_SIZE or len(body) != len(selected) * RECORD_SIZE:
        raise CatalogPackError(
            f"pack_catalog: built a {len(header)}-byte header and a {len(body)}-byte "
            f"body for {len(selected)} records"
        )
    return header + body


def _bits_to_f32(bits: int) -> float:
    """Return the float32 value the binary32 bits *bits* denote."""
    return float(_F32.unpack(_UINT32.pack(bits & 0xFFFFFFFF))[0])


def read_header(data: bytes) -> CatalogHeader:
    """Return the validated header of *data*.

    :raises CatalogFormatError: on a short blob, a wrong magic, a version this
    reader does not implement, a record size other than :data:`RECORD_SIZE`, or a
    cutoff that is not a finite float32 magnitude.
    """
    if len(data) < HEADER_SIZE:
        raise CatalogFormatError(
            f"unpack_catalog: {len(data)} bytes is shorter than the {HEADER_SIZE}-byte header"
        )
    magic, version, record_size, record_count, cutoff_bits = _HEADER.unpack(data[:HEADER_SIZE])
    if magic != MAGIC:
        raise CatalogFormatError(
            f"unpack_catalog: magic {magic!r} is not {MAGIC!r}; this is not a packed catalog"
        )
    if version != FORMAT_VERSION:
        raise CatalogFormatError(
            f"unpack_catalog: version {version} is not supported (this reader has {FORMAT_VERSION})"
        )
    if record_size != RECORD_SIZE:
        raise CatalogFormatError(
            f"unpack_catalog: record_size {record_size} in the header is not {RECORD_SIZE}"
        )
    cutoff_mag = _bits_to_f32(cutoff_bits)
    if not math.isfinite(cutoff_mag):
        raise CatalogFormatError(
            f"unpack_catalog: cutoff bits 0x{cutoff_bits:08X} are not a finite magnitude"
        )
    return CatalogHeader(
        version=version,
        record_size=record_size,
        record_count=record_count,
        cutoff_mag=cutoff_mag,
        cutoff_bits=cutoff_bits,
    )


def unpack_catalog(data: bytes) -> tuple[PackedStar, ...]:
    """Return the records of the packed blob *data*, read back as float32 values.

    The header is validated before any record is decoded, and the body length has
    to be exactly ``record_count * record_size``, so a truncated or padded file, a
    foreign magic, a version this reader does not implement or a record size that
    does not match the ROM's struct all raise rather than yielding a tail of
    garbage records.

    :raises CatalogFormatError: on any header or body-length problem.
    """
    header = read_header(data)
    body = data[HEADER_SIZE:]
    expected = header.record_count * header.record_size
    if len(body) != expected:
        raise CatalogFormatError(
            f"unpack_catalog: body is {len(body)} bytes, the header says "
            f"{header.record_count} records x {header.record_size} bytes = {expected}"
        )
    records: list[PackedStar] = []
    for index in range(header.record_count):
        start = index * header.record_size
        ra_hours, dec_degrees, vmag, bv_value = _RECORD.unpack(body[start : start + RECORD_SIZE])
        bv = None if math.isnan(bv_value) else bv_value
        records.append(PackedStar(ra_hours=ra_hours, dec_degrees=dec_degrees, vmag=vmag, bv=bv))
    return tuple(records)


def summarise(data: bytes) -> str:
    """Return the one-line report of what the packed blob *data* holds."""
    header = read_header(data)
    records = unpack_catalog(data)
    blank = sum(1 for record in records if record.bv is None)
    if records:
        magnitudes = f"V {records[0].vmag}..{records[-1].vmag}"
    else:
        magnitudes = "no records above the cutoff"
    return (
        f"version {header.version}, record_size {header.record_size}, "
        f"{header.record_count} records, cutoff {header.cutoff_mag} "
        f"(0x{header.cutoff_bits:08X}), {blank} blank B-V, {magnitudes}, {len(data)} bytes"
    )


def check(packed: bytes, target: Path) -> int:
    """Compare the freshly packed bytes with *target*; 0 when they are identical."""
    if not target.is_file():
        print(f"MISSING {target}: run 'python3 tools/pack_catalog.py --out-dir {target.parent}'")
        return 1
    committed = target.read_bytes()
    if committed == packed:
        print(f"OK {target}: {len(committed)} bytes unchanged")
        return 0
    shared = min(len(committed), len(packed))
    offset = next((index for index in range(shared) if committed[index] != packed[index]), shared)
    print(f"DRIFT {target}: {len(committed)} committed bytes vs {len(packed)} regenerated")
    if offset == shared:
        print("DRIFT one blob is a prefix of the other, so the record counts differ")
        return 1
    print(
        f"DRIFT first difference at byte {offset}: "
        f"committed 0x{committed[offset]:02X} vs regenerated 0x{packed[offset]:02X}"
    )
    return 1


def main(argv: Sequence[str] | None = None) -> int:
    """Pack the committed BSC5 catalog into stars.bin, or check it with --check."""
    parser = argparse.ArgumentParser(
        description=(
            "Pack the stars of data/bsc5.dat.gz brighter than --limit-mag into the "
            "compact binary the ROM ships in its DragonFS image: a 16-byte header "
            "(magic 'N64P', version, record size, record count, float32 cutoff) and "
            "16-byte little-endian float32 records (ra_hours, dec_degrees, vmag, bv), "
            "ordered by (vmag, hr).  Writes <out-dir>/stars.bin; with --check it "
            "regenerates the bytes in memory and exits 1 if the file already there "
            "is not exactly what the catalog gives."
        )
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=DEFAULT_OUT_DIR,
        help=f"directory to write {PACKED_NAME} into, created when missing (default build/)",
    )
    parser.add_argument(
        "--limit-mag",
        type=float,
        default=DEFAULT_LIMIT_MAG,
        help=(
            "visual magnitude cutoff: only strictly brighter stars are packed "
            f"(default {DEFAULT_LIMIT_MAG})"
        ),
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="write nothing; exit 1 if the packed file is not exactly what the catalog gives",
    )
    arguments = parser.parse_args(argv)

    read = catalog.read_catalog(CATALOG_PATH)
    packed = pack_catalog(read.records, limit_mag=arguments.limit_mag)
    target = arguments.out_dir / PACKED_NAME
    if arguments.check:
        return check(packed, target)

    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(packed)
    print(f"wrote {target}: {len(packed)} bytes")
    print(summarise(packed))
    kept = read_header(packed).record_count
    print(
        f"catalog {read.stats.valid_records} records read, "
        f"{read.stats.skipped_records} skipped for no position or Vmag, "
        f"{read.stats.valid_records - kept} fainter than {arguments.limit_mag}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())

