"""Checks for tools/pack_catalog.py: the stars.bin layout, its cuts and its reader.

The packer is the boundary between the 9,110-line catalog on the host and the
bytes the ROM reads, so the properties asserted here are the ones the ROM depends
on and cannot check itself:

*   the bytes are a pure function of the catalog: two calls, a list or a tuple,
    forwards or backwards, give the same blob, which is what ``--check`` compares
    and what a ROM build re-derives;
*   the selection is the catalog module's: the magnitude cut is strict (a star at
    exactly the cutoff is out), the order is the ``(vmag, hr)`` order
    :func:`skymodel.catalog.brightest` commits, and the position-less entries the
    catalog reader skips never reach the file;
*   the header states what the body is: magic, version, record size, a record
    count that equals ``len(body) // 16``, and the cutoff as float32 bits, so a
    reader can tell which cut produced the blob it is holding;
*   the round trip is exact at float32: :func:`unpack_catalog` gives back the
    float32 the packer wrote, and that value is inside docs/ACCURACY.md's
    ``TOL_STARS_DEG`` of the catalog's own J2000 position;
*   a blob that is not this format is refused by name rather than decoded into a
    tail of garbage records.

Record counts are never written by hand: every expected count here is counted
from ``data/bsc5.dat.gz`` through the catalog module, so a catalog that changes
size moves the assertions instead of breaking them.

Run with: ``python3 -m pytest -q tests/test_catalog_pack.py``.
"""

from __future__ import annotations

import gzip
import math
import struct
import sys
from collections import Counter
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
TOOLS = ROOT / "tools"
CATALOG_PATH = ROOT / "data" / "bsc5.dat.gz"

if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

import pack_catalog as pack  # noqa: E402
from skymodel import catalog, precision  # noqa: E402

#: The magnitude cut the ROM's star field is built for (docs/PLAN.md step 3).
MAG_CUT = 6.5

#: The positional tolerance docs/ACCURACY.md records for a star's RA/Dec.
TOL_STARS_DEG = 0.05

#: The magnitude the header has to state for this cut, as binary32 bits.
CUTOFF_BITS_6_5 = struct.unpack("<I", struct.pack("<f", MAG_CUT))[0]

#: The four bytes a blank B-V column is written as, stated here as the literal
#: quiet-NaN binary32 bit pattern rather than read back out of the packer, so a
#: packer that changed its sentinel shows up as a mismatch instead of following it.
BV_NAN_BITS = 0x7FC00000
BV_NAN_BYTES = struct.pack("<I", BV_NAN_BITS)

_HEADER = struct.Struct("<4sHHII")
_RECORD = struct.Struct("<ffff")


@pytest.fixture(scope="module")
def catalog_read():
    """One read of the shipped catalog: its records and its line census."""
    return catalog.read_catalog(CATALOG_PATH)


@pytest.fixture(scope="module")
def records(catalog_read):
    """The catalog's own records, i.e. what the packer is handed."""
    return catalog_read.records


@pytest.fixture(scope="module")
def packed(records):
    """stars.bin for the shipped catalog at the default cutoff."""
    return pack.pack_catalog(records, limit_mag=MAG_CUT)


@pytest.fixture(scope="module")
def unpacked(packed):
    """The same blob read back through the format's own reader."""
    return pack.unpack_catalog(packed)


def _expected(records, limit_mag=MAG_CUT):
    """The records the cut keeps, in the order the format says they are stored."""
    kept = [record for record in records if record.vmag < limit_mag]
    return sorted(kept, key=lambda record: (record.vmag, record.hr))


def _skipped_hrs():
    """The HR numbers of the catalog lines the reader skips for no position or Vmag.

    Read straight from the shipped file (the HR column is bytes 1-4, the same
    slice src/skymodel/catalog.py slices), so this is the file's own list of the
    novae and extragalactic entries rather than a number written into a test.
    """
    payload = gzip.decompress(CATALOG_PATH.read_bytes())
    lines = payload.decode("latin-1", errors="replace").splitlines()
    skipped = set()
    for line in lines:
        if catalog.parse_line(line) is None:
            number = line[:4].strip()
            if number:
                skipped.add(int(number))
    return skipped


def _star(ra_hours: float, dec_degrees: float, vmag: float, bv=None, hr: int = 1):
    """Build a :class:`skymodel.catalog.StarRecord` with only the packed fields set."""
    return catalog.StarRecord(
        hr=hr,
        name="synthetic",
        ra_hours=ra_hours,
        dec_degrees=dec_degrees,
        vmag=vmag,
        bv=bv,
        pm_ra=0.0,
        pm_dec=0.0,
    )


# ---------------------------------------------------------------------------
# The bytes are a pure function of the catalog
# ---------------------------------------------------------------------------


def test_packed_catalog_is_deterministic(records):
    """Two calls over the same catalog give byte-identical blobs, not similar ones."""
    first = pack.pack_catalog(records, limit_mag=MAG_CUT)
    second = pack.pack_catalog(records, limit_mag=MAG_CUT)
    assert first == second, "two pack_catalog calls over one catalog differ"
    assert len(first) == len(second)


def test_packed_catalog_is_independent_of_input_order(records):
    """Reading order cannot leak into the file: the (vmag, hr) sort fixes the order."""
    forwards = pack.pack_catalog(records, limit_mag=MAG_CUT)
    backwards = pack.pack_catalog(list(reversed(records)), limit_mag=MAG_CUT)
    by_hr = pack.pack_catalog(sorted(records, key=lambda record: record.hr), limit_mag=MAG_CUT)
    assert forwards == backwards, "the packed bytes depend on the order the catalog was read"
    assert forwards == by_hr


def test_packed_catalog_has_no_timestamps_or_paths(packed, records):
    """Nothing host-dependent is in the blob: it is header plus fixed-size records only."""
    assert len(packed) == pack.HEADER_SIZE + len(_expected(records)) * pack.RECORD_SIZE
    assert b"bsc5" not in packed
    assert b"gz" not in packed


# ---------------------------------------------------------------------------
# What gets packed: the cut, the order, the skips
# ---------------------------------------------------------------------------


def test_packed_catalog_applies_magnitude_cut(records, unpacked):
    """Every packed record is strictly brighter than the cutoff, and none are missing."""
    expected = _expected(records)
    assert len(unpacked) == len(expected), "packed count is not the count the cut keeps"
    assert expected, "the cut keeps no records at all"
    worst = max(record.vmag for record in unpacked)
    assert worst < MAG_CUT, f"the faintest packed star is V {worst}, not under {MAG_CUT}"
    dropped = len(records) - len(expected)
    assert dropped > 0, "the cut dropped nothing, so no faint star was tested"
    faintest_kept = min(record.vmag for record in records if record.vmag < MAG_CUT)
    brightest_dropped = min(record.vmag for record in records if record.vmag >= MAG_CUT)
    assert faintest_kept < brightest_dropped
    assert brightest_dropped >= MAG_CUT


def test_packed_catalog_cut_is_strict_at_the_cutoff():
    """A star at exactly the cutoff is out; one 0.01 mag brighter is in."""
    at_cutoff = pack.pack_catalog([_star(3.0, 30.0, MAG_CUT)])
    just_brighter = pack.pack_catalog([_star(3.0, 30.0, MAG_CUT - 0.01)])
    assert pack.read_header(at_cutoff).record_count == 0
    assert pack.unpack_catalog(at_cutoff) == ()
    assert pack.read_header(just_brighter).record_count == 1


def test_packed_catalog_orders_records_by_vmag_then_hr(records, unpacked):
    """The file is in (vmag, hr) order, i.e. Vmag never increases along the body."""
    expected = _expected(records)
    magnitudes = [record.vmag for record in unpacked]
    assert magnitudes == sorted(magnitudes), "the body is not sorted by magnitude"
    source_triples = [
        (
            precision.f32(record.ra_hours),
            precision.f32(record.dec_degrees),
            precision.f32(record.vmag),
        )
        for record in expected
    ]
    packed_triples = [(entry.ra_hours, entry.dec_degrees, entry.vmag) for entry in unpacked]
    assert packed_triples == source_triples, "the record order is not the (vmag, hr) order"


def test_packed_catalog_size_matches_record_count(packed):
    """len(file) == 16 + record_count * 16, with the count read from the header."""
    header = pack.read_header(packed)
    body = packed[pack.HEADER_SIZE :]
    assert len(packed) == pack.HEADER_SIZE + header.record_count * pack.RECORD_SIZE
    assert len(body) == header.record_count * pack.RECORD_SIZE
    assert header.record_count == len(body) // pack.RECORD_SIZE
    assert header.record_size == pack.RECORD_SIZE


def test_packed_catalog_skips_non_position_records(catalog_read, records, unpacked):
    """The position-less entries are absent, and their absence is not an error."""
    assert catalog_read.stats.skipped_records == catalog.EXPECTED_SKIPPED_RECORDS
    assert catalog_read.stats.valid_records == len(records)
    assert len(records) == catalog.EXPECTED_VALID_RECORDS
    assert len(unpacked) == len(_expected(records))
    assert len(unpacked) < len(records)


def test_packed_catalog_holds_no_non_stellar_entries(catalog_read, records, unpacked):
    """The file holds exactly the catalog's cut-applied stars: nothing extra, nothing invented."""
    skipped = _skipped_hrs()
    assert len(skipped) == catalog.EXPECTED_SKIPPED_RECORDS
    assert not skipped & {record.hr for record in records}, "a skipped entry is in the records too"
    expected = _expected(records)
    packed_triples = Counter((entry.ra_hours, entry.dec_degrees, entry.vmag) for entry in unpacked)
    source_triples = Counter(
        (
            precision.f32(record.ra_hours),
            precision.f32(record.dec_degrees),
            precision.f32(record.vmag),
        )
        for record in expected
    )
    assert packed_triples == source_triples, "the packed stars are not the catalog's cut stars"
    census = catalog_read.stats
    lines = census.lines - census.empty_lines
    assert lines == catalog.CATALOG_RECORDS, census.describe()
    assert len(unpacked) + (len(records) - len(expected)) + census.skipped_records == lines
    assert census.valid_records == len(records) == catalog.EXPECTED_VALID_RECORDS
    assert sum(packed_triples.values()) == len(unpacked)
    assert len(packed_triples) <= len(unpacked)


def test_packed_catalog_positions_are_console_numbers(unpacked):
    """Every packed position is a finite float32 inside the ranges a star can have."""
    for entry in unpacked:
        assert 0.0 <= entry.ra_hours < 24.0, entry
        assert -90.0 <= entry.dec_degrees <= 90.0, entry
        assert math.isfinite(entry.vmag)
        assert precision.is_f32(entry.ra_hours)
        assert precision.is_f32(entry.dec_degrees)
        assert precision.is_f32(entry.vmag)


# ---------------------------------------------------------------------------
# The header states what the body is
# ---------------------------------------------------------------------------


def test_packed_catalog_header_fields(packed, records):
    """magic 'N64P', version 1, record_size 16, a count that matches the body, cutoff 6.5."""
    assert packed[:4] == b"N64P"
    header_bytes = packed[: pack.HEADER_SIZE]
    magic, version, record_size, record_count, cutoff_bits = _HEADER.unpack(header_bytes)
    body = packed[pack.HEADER_SIZE :]
    assert magic == pack.MAGIC == b"N64P"
    assert version == pack.FORMAT_VERSION == 1
    assert record_size == pack.RECORD_SIZE == 16
    assert record_count == len(body) // pack.RECORD_SIZE
    assert record_count == len(_expected(records))
    assert cutoff_bits == CUTOFF_BITS_6_5 == 0x40D00000
    header = pack.read_header(packed)
    assert header.version == 1
    assert header.record_size == 16
    assert header.record_count == record_count
    assert header.cutoff_bits == CUTOFF_BITS_6_5
    assert header.cutoff_mag == precision.f32(MAG_CUT) == MAG_CUT


def test_packed_catalog_header_describes_the_cut_it_applied(packed):
    """The cutoff in the header is the float32 magnitude the cut actually used."""
    header = pack.read_header(packed)
    assert struct.pack("<f", header.cutoff_mag) == struct.pack("<I", header.cutoff_bits)
    faintest = max(record.vmag for record in pack.unpack_catalog(packed))
    assert faintest < header.cutoff_mag


# ---------------------------------------------------------------------------
# B-V: packed now, as a value, with a NaN sentinel for blank
# ---------------------------------------------------------------------------


def test_packer_bv_sentinel_is_the_quiet_nan_stated_here():
    """The sentinel compared byte-for-byte above is the packer's and this gate's,
    not one derived from the other: 0x7FC00000, binary32's quiet NaN."""
    assert pack.BV_NAN_BITS == BV_NAN_BITS
    assert struct.pack("<I", pack.BV_NAN_BITS) == BV_NAN_BYTES
    sentinel = struct.unpack("<f", BV_NAN_BYTES)[0]
    assert math.isnan(sentinel)
    assert not math.isfinite(sentinel)


def test_packed_catalog_bv_nan_encoding(packed, unpacked):
    """A blank B-V is the quiet NaN 0x7FC00000 in the file and None when read back."""
    bv_fields = [
        packed[pack.HEADER_SIZE + index * pack.RECORD_SIZE + 12 :][:4]
        for index in range(len(unpacked))
    ]
    blank_positions = [index for index, field in enumerate(bv_fields) if field == BV_NAN_BYTES]
    blank_read = [index for index, entry in enumerate(unpacked) if entry.bv is None]
    assert blank_positions, "no blank B-V in the shipped catalog, so the sentinel went untested"
    assert blank_positions == blank_read, "the NaN sentinel and None are not the same records"
    assert len(blank_read) < len(unpacked), "every record has a blank B-V"
    for index in blank_read:
        start = pack.HEADER_SIZE + index * pack.RECORD_SIZE
        value = struct.unpack("<f", packed[start + 12 : start + 16])[0]
        assert math.isnan(value)
    single = pack.pack_catalog([_star(3.0, 30.0, 3.0, bv=None)])
    assert single[pack.HEADER_SIZE + 12 :][:4] == BV_NAN_BYTES
    assert pack.unpack_catalog(single)[0].bv is None


def test_packed_catalog_bv_keeps_a_populated_colour(unpacked, records):
    """A populated B-V column round-trips as its own float32, not as the sentinel."""
    expected = _expected(records)
    populated = [
        (entry, source)
        for entry, source in zip(unpacked, expected, strict=True)
        if source.bv is not None
    ]
    assert populated, "the catalog has no populated B-V to check"
    for entry, source in populated:
        assert entry.bv == precision.f32(source.bv)
        assert entry.bv is not None


# ---------------------------------------------------------------------------
# The round trip: unpack_catalog gives back what the catalog says
# ---------------------------------------------------------------------------


def test_packed_catalog_round_trip_matches_star_record_fields(records, unpacked):
    """Each record reads back as the float32 of the source field, inside TOL_STARS_DEG."""
    expected = _expected(records)
    assert len(unpacked) == len(expected)
    worst_degrees = 0.0
    for entry, source in zip(unpacked, expected, strict=True):
        assert entry.ra_hours == precision.f32(source.ra_hours)
        assert entry.dec_degrees == precision.f32(source.dec_degrees)
        assert entry.vmag == precision.f32(source.vmag)
        if source.bv is None:
            assert entry.bv is None
        else:
            assert entry.bv == precision.f32(source.bv)
        worst_degrees = max(
            worst_degrees,
            abs(entry.ra_hours - source.ra_hours),
            abs(entry.dec_degrees - source.dec_degrees),
        )
    assert worst_degrees < TOL_STARS_DEG, (
        f"float32 rounding moves a position {worst_degrees} deg, "
        f"outside TOL_STARS_DEG {TOL_STARS_DEG}"
    )


def test_packed_catalog_round_trip_is_stable(packed):
    """Repacking what the reader read gives the same bytes back, field for field."""
    entries = pack.unpack_catalog(packed)
    again = pack.pack_catalog(
        [
            _star(entry.ra_hours, entry.dec_degrees, entry.vmag, bv=entry.bv, hr=index)
            for index, entry in enumerate(entries)
        ],
        limit_mag=MAG_CUT + 1.0,
    )
    assert pack.unpack_catalog(again) == entries
    assert len(again) == len(packed)


# ---------------------------------------------------------------------------
# A blob that is not this format is refused by name
# ---------------------------------------------------------------------------


def _tamper(packed, index, replacement):
    """Return *packed* with byte *index* replaced by *replacement*."""
    return packed[:index] + bytes((replacement,)) + packed[index + 1 :]


def test_unpack_catalog_rejects_bad_magic(packed):
    """A foreign magic raises the named format error, naming the magic it found."""
    broken = _tamper(packed, 0, ord("X"))
    with pytest.raises(pack.CatalogFormatError, match="magic"):
        pack.unpack_catalog(broken)
    with pytest.raises(pack.CatalogFormatError, match="magic"):
        pack.unpack_catalog(b"N64Q" + packed[4:])
    with pytest.raises(pack.CatalogFormatError):
        pack.read_header(b"AAAA" + packed[4:])


def test_unpack_catalog_rejects_unsupported_version(packed):
    """A version this reader does not implement raises rather than guessing."""
    for version in (0, 2, 65535):
        broken = packed[:4] + struct.pack("<H", version) + packed[6:]
        with pytest.raises(pack.CatalogFormatError, match="version"):
            pack.unpack_catalog(broken)
    assert pack.FORMAT_VERSION == 1


def test_unpack_catalog_rejects_length_mismatch(packed):
    """A truncated or padded body raises instead of yielding a tail of garbage."""
    truncated = packed[:-1]
    padded = packed + b"\x00" * 15
    whole_record_extra = packed + b"\x00" * pack.RECORD_SIZE
    for broken in (truncated, padded):
        with pytest.raises(pack.CatalogFormatError, match="bytes"):
            pack.unpack_catalog(broken)
    header = pack.read_header(packed)
    assert pack.read_header(whole_record_extra).record_count == header.record_count
    with pytest.raises(pack.CatalogFormatError, match="header says"):
        pack.unpack_catalog(whole_record_extra)
    with pytest.raises(pack.CatalogFormatError):
        pack.unpack_catalog(b"N64P")
    with pytest.raises(pack.CatalogFormatError):
        pack.unpack_catalog(b"")


def test_unpack_catalog_rejects_a_foreign_record_size(packed):
    """A record size that is not the ROM's struct size raises before any record is read."""
    broken = packed[:6] + struct.pack("<H", 32) + packed[8:]
    with pytest.raises(pack.CatalogFormatError, match="record_size"):
        pack.unpack_catalog(broken)


def test_unpack_catalog_validates_the_header_before_reading_records(packed):
    """A bad header fails even when the body underneath it is perfectly well formed."""
    good_body = packed[pack.HEADER_SIZE :]
    with pytest.raises(pack.CatalogFormatError, match="magic"):
        pack.unpack_catalog(b"XXXX" + good_body)
    assert pack.unpack_catalog(packed)


def test_pack_catalog_refuses_a_value_that_is_not_a_console_float(records):
    """A NaN or infinite field is a named pack error naming its HR, not a NaN on screen."""
    broken = [*records[:2], _star(math.nan, 30.0, 3.0, hr=999999)]
    with pytest.raises(pack.CatalogPackError, match="999999"):
        pack.pack_catalog(broken)
    too_big = [_star(3.0, 1e300, 3.0, hr=999998)]
    with pytest.raises(pack.CatalogPackError, match="999998"):
        pack.pack_catalog(too_big)
    with pytest.raises(pack.CatalogPackError, match="limit_mag"):
        pack.pack_catalog(records, limit_mag=1e300)


@pytest.mark.parametrize("bad_vmag", [math.nan, math.inf, -math.inf, 1e39])
def test_pack_catalog_refuses_a_broken_vmag_before_the_magnitude_cut(bad_vmag):
    """A Vmag the 6.5 cut would have dropped anyway is still an error naming its HR.

    Cutting first is what hides these: `nan < 6.5`, `inf < 6.5` and `1e39 < 6.5`
    are all false, so a packer that filtered on magnitude before validating would
    silently leave the record out of the file and never reach the code that
    refuses a value that is not a console float32.  Only `-inf` would have been
    kept by the cut and noticed later, which is why all four are here.
    """
    broken = [_star(3.0, 30.0, 1.0, hr=1234), _star(3.0, 30.0, bad_vmag, hr=1235)]
    with pytest.raises(pack.CatalogPackError, match="1235"):
        pack.pack_catalog(broken)
    with pytest.raises(pack.CatalogPackError, match=r"HR 1235 vmag"):
        pack.select_records(broken)


def test_select_records_validates_the_fields_it_does_not_cut_on():
    """An out-of-range RA, Dec or B-V is refused by the selection too, not only by
    the byte packer: the record that reaches the packer is already a float32 one."""
    for index, broken in enumerate(
        [
            _star(1e300, 30.0, 1.0, hr=2345),
            _star(3.0, -1e300, 1.0, hr=2346),
            _star(3.0, 30.0, 1.0, bv=math.inf, hr=2347),
            _star(3.0, 30.0, 1.0, bv=1e300, hr=2348),
        ],
        start=0,
    ):
        field = ("ra_hours", "dec_degrees", "bv", "bv")[index]
        with pytest.raises(pack.CatalogPackError, match=f"HR {broken.hr} {field}"):
            pack.select_records([broken])


# ---------------------------------------------------------------------------
# --check: the file on disk is exactly what the catalog gives
# ---------------------------------------------------------------------------


def test_check_accepts_an_unpacked_file(tmp_path, packed, capsys):
    """--check on a freshly packed file reports OK and exits 0."""
    out_dir = tmp_path / "rom"
    assert pack.main(["--out-dir", str(out_dir), "--limit-mag", str(MAG_CUT)]) == 0
    target = out_dir / pack.PACKED_NAME
    assert target.is_file()
    assert target.read_bytes() == packed
    assert pack.check(packed, target) == 0
    report = capsys.readouterr().out
    assert "OK" in report


def test_check_detects_drift(tmp_path, packed, capsys):
    """A one-byte change in the committed file is drift: --check exits 1 and says DRIFT."""
    out_dir = tmp_path / "rom"
    out_dir.mkdir(parents=True)
    target = out_dir / pack.PACKED_NAME
    target.write_bytes(_tamper(packed, pack.HEADER_SIZE + 20, 0x00))
    assert pack.check(packed, target) == 1
    assert pack.main(["--check", "--out-dir", str(out_dir)]) == 1
    report = capsys.readouterr().out
    assert "DRIFT" in report
    assert "first difference at byte" in report


def test_check_detects_a_wrong_record_count(tmp_path, packed, capsys):
    """Dropping a whole record is drift too, even though the header still looks valid."""
    out_dir = tmp_path / "rom"
    out_dir.mkdir(parents=True)
    target = out_dir / pack.PACKED_NAME
    target.write_bytes(packed[: -pack.RECORD_SIZE])
    assert pack.check(packed, target) == 1
    report = capsys.readouterr().out
    assert "DRIFT" in report
    assert "record counts differ" in report


def test_check_reports_a_missing_file(tmp_path, packed, capsys):
    """--check with nothing packed yet fails with the command that would pack it."""
    out_dir = tmp_path / "rom"
    assert pack.check(packed, out_dir / pack.PACKED_NAME) == 1
    assert pack.main(["--check", "--out-dir", str(out_dir)]) == 1
    report = capsys.readouterr().out
    assert "MISSING" in report
    assert not (out_dir / pack.PACKED_NAME).exists()
