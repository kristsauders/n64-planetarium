"""Yale Bright Star Catalogue (BSC5) reader for the sky model (docs/PLAN.md step 1).

``data/bsc5.dat.gz`` holds 9,110 fixed-width records of 197 bytes each, described
byte by byte in ``data/bsc5-readme.txt``.  This module is the only place that
knows those byte offsets: every other module gets :class:`StarRecord` objects and
never sees a column number again.  The readme's 1-based byte ranges are the single
source of truth for the column table below, so each slice comment repeats the
range it came from.

Two quirks of the shipped file are handled here rather than in the callers:

*   14 of the 9,110 entries (1908 novae and extragalactic objects kept only to
    preserve the Harvard Revised numbering) have their position, magnitude and
    proper-motion columns blank.  ``load_catalog`` returns 9,096 records, not
    9,110: the skip rule is one explicit check, "J2000 position and Vmag present",
    and everything else parses to :data:`None`.
*   The gzip stores the records with their trailing blanks trimmed, so most lines
    are shorter than the declared Lrecl of 197.  Fixed-width parsing needs the
    columns at their declared absolute offsets, so short lines are right-padded
    with blanks back to 197 characters.  A line *longer* than 197 characters would
    mean a real format break; those lines are counted and reported in
    :class:`CatalogStats` (and warned about by :func:`load_catalog`) instead of
    being truncated quietly or crashing the load.  The shipped file has none.

Blank and populated are the two states that matter.  A blank optional column is
normal catalog data and becomes ``0.0`` (proper motion) or :data:`None` (B-V).  A
column that is populated but not a number is corrupted input and raises
:class:`ValueError` naming the label and the bytes, so the damage is visible at
the record that has it rather than surfacing as a NaN position later on.

Two helpers on top of the records are the selection step's building blocks:
:func:`by_hr` finds a star by the catalog's own number (the HR/Bright Star number
is the primary key of the file), and :func:`brightest` takes the N lowest-Vmag
records in the deterministic ``(vmag, hr)`` order the C port copies.  Labelling
also has one fallback: only 3,143 of the 9,096 records have a populated Name
column, so the other 5,953 take their Durchmusterung designation (bytes 15-25),
which means no record the model draws is left nameless.
"""

from __future__ import annotations

import gzip
import math
import warnings
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:  # annotations only: the helpers take any iterable of records
    from collections.abc import Iterable

__all__ = [
    "CATALOG_RECORDS",
    "EXPECTED_SKIPPED_RECORDS",
    "EXPECTED_VALID_RECORDS",
    "NON_STELLAR_RECORDS",
    "RECORD_LENGTH",
    "CatalogRead",
    "CatalogStats",
    "StarRecord",
    "brightest",
    "by_hr",
    "load_catalog",
    "parse_line",
    "read_catalog",
]

# data/bsc5-readme.txt, File Summary: "catalog  Lrecl 197  Records 9110".
RECORD_LENGTH = 197
CATALOG_RECORDS = 9110

# The readme's Description: "9110 objects, of which 9096 are stars (14 objects
# catalogued in the original compilation of 1908 are novae or extragalactic
# objects ... but most of their data are omitted)".
NON_STELLAR_RECORDS = 14
EXPECTED_VALID_RECORDS = CATALOG_RECORDS - NON_STELLAR_RECORDS
EXPECTED_SKIPPED_RECORDS = CATALOG_RECORDS - EXPECTED_VALID_RECORDS

SECONDS_PER_HOUR = 3600.0
MINUTES_PER_HOUR = 60.0
HOURS_PER_DAY = 24.0
DEGREES_PER_POLE = 90.0

# Column table: 0-based [start, end) slices derived from the 1-based byte ranges in
# data/bsc5-readme.txt, which stays the source of truth.  Only the columns the
# model needs are cut out; the readme documents the rest.
_HR = (0, 4)  # 1-  4  I4     HR       Harvard Revised = Bright Star number
_NAME = (4, 14)  # 5- 14  A10    Name     Bayer and/or Flamsteed name
_DM = (14, 25)  # 15- 25 A11    DM       Durchmusterung identification
_RAH = (75, 77)  # 76- 77 I2     h        RAh    hours RA, J2000
_RAM = (77, 79)  # 78- 79 I2     min      RAm    minutes RA, J2000
_RAS = (79, 83)  # 80- 83 F4.1   s        RAs    seconds RA, J2000
_DE_SIGN = (83, 84)  #     84  A1     DE-      sign Dec, J2000
_DED = (84, 86)  # 85- 86 I2     deg      DEd    degrees Dec, J2000
_DEM = (86, 88)  # 87- 88 I2     arcmin   DEm    minutes Dec, J2000
_DES = (88, 90)  # 89- 90 I2     arcsec   DEs    seconds Dec, J2000
_VMAG = (102, 107)  # 103-107 F5.2   mag      Vmag   visual magnitude
_BV = (109, 114)  # 110-114 F5.2   mag      B-V    UBV color
_PM_RA = (148, 154)  # 149-154 F6.3   as/yr    pmRA   proper motion in RA, FK5
_PM_DE = (154, 160)  # 155-160 F6.3   as/yr    pmDE   proper motion in Dec

# The J2000 position block, i.e. the columns whose blanks decide a record is one of
# the 14 non-stellar entries (readme Note (1): "These fields are all blanks for
# stars removed from the Bright Star Catalogue").
_POSITION_FIELDS = (_RAH, _RAM, _RAS, _DE_SIGN, _DED, _DEM, _DES)


@dataclass(frozen=True)
class StarRecord:
    """One BSC5 entry, already turned into numbers the model can use.

    ``ra_hours`` and ``dec_degrees`` are the J2000 equatorial position (the
    B1900.0 columns at bytes 61-75 are ignored: the model works in J2000 like
    Skyfield and the ``.bsp`` kernels do).  ``name`` is the Name column, or the DM
    column when Name is blank, so it is never empty (see :func:`_name`).
    ``pm_ra`` is the *projected* proper
    motion, ``cos(dec) dRA/dt``, as the readme's Note on pmRA spells out, in
    arcsec/yr; a blank proper-motion column becomes ``0.0`` rather than being
    dropped, so downstream code always has a number to add.

    Values stay plain Python doubles here.  Single precision is applied by
    :mod:`skymodel.precision` when a position becomes render math, which keeps
    the catalog itself exact enough to compare against Skyfield.
    """

    hr: int
    name: str
    ra_hours: float
    dec_degrees: float
    vmag: float
    bv: float | None
    pm_ra: float
    pm_dec: float


def _raw(record: str, span: tuple[int, int]) -> str:
    """Return the bytes of *record* in the half-open slice *span*."""
    return record[span[0]:span[1]]


def _blank(record: str, span: tuple[int, int]) -> bool:
    """True when the column *span* holds nothing but blanks."""
    return _raw(record, span).strip() == ""


def _corrupt(label: str, span: tuple[int, int], raw: str, why: str) -> ValueError:
    """Build the error naming the label, the 1-based bytes and the offending text."""
    return ValueError(
        f"BSC5 {label} (bytes {span[0] + 1}-{span[1]}): {raw!r} {why}"
    )


def _integer(record: str, span: tuple[int, int], label: str) -> int:
    """Read a populated integer column; a blank or malformed one raises."""
    raw = _raw(record, span)
    try:
        return int(raw)
    except ValueError as exc:
        raise _corrupt(label, span, raw, "is not an integer") from exc


def _decimal(record: str, span: tuple[int, int], label: str) -> float | None:
    """Read a decimal column: blank means :data:`None`, garbage raises.

    ``nan`` and ``inf`` spellings count as garbage too: they parse as floats but
    no catalog column can hold them, and a NaN magnitude propagates into every
    brightness sort that reads it.
    """
    raw = _raw(record, span)
    if raw.strip() == "":
        return None
    try:
        value = float(raw)
    except ValueError as exc:
        raise _corrupt(label, span, raw, "is not a number") from exc
    if math.isnan(value) or math.isinf(value):
        raise _corrupt(label, span, raw, "is not finite")
    return value


def _position_and_vmag_present(record: str) -> bool:
    """The single skip rule for the whole catalog.

    A record is usable when every J2000 position column is populated, the
    declination sign is ``+`` or ``-``, and Vmag is populated.  Anything else
    parses to :data:`None`: that is exactly the 14 novae and extragalactic
    objects the readme says had their data omitted, and it is also any future
    entry that arrived without a position, without guessing at one.
    """
    if any(_blank(record, span) for span in _POSITION_FIELDS):
        return False
    if _raw(record, _DE_SIGN) not in ("+", "-"):
        return False
    return not _blank(record, _VMAG)


def _ra_hours(record: str) -> float:
    """J2000 right ascension from RAh/RAm/RAs, in [0, 24) hours.

    The three columns are combined as a total number of seconds before the
    divide, which is one rounding rather than three and matches what the C port
    does with ``ra = (h * 3600 + m * 60 + s) / 3600.0f``.
    """
    hours = _integer(record, _RAH, "RAh")
    minutes = _integer(record, _RAM, "RAm")
    seconds = _decimal(record, _RAS, "RAs")
    if seconds is None:  # unreachable through parse_line; a column is never skipped twice
        raise _corrupt("RAs", _RAS, _raw(record, _RAS), "is blank")
    if not 0 <= hours < HOURS_PER_DAY:
        raise _corrupt("RAh", _RAH, _raw(record, _RAH), f"is outside [0, {HOURS_PER_DAY})")
    if not 0 <= minutes < MINUTES_PER_HOUR:
        raise _corrupt("RAm", _RAM, _raw(record, _RAM), f"is outside [0, {MINUTES_PER_HOUR})")
    if not 0.0 <= seconds < MINUTES_PER_HOUR:
        raise _corrupt("RAs", _RAS, _raw(record, _RAS), f"is outside [0, {MINUTES_PER_HOUR})")
    total = hours * SECONDS_PER_HOUR + minutes * MINUTES_PER_HOUR + seconds
    return total / SECONDS_PER_HOUR


def _dec_degrees(record: str) -> float:
    """J2000 declination from DE-/DEd/DEm/DEs, in [-90, 90] degrees."""
    sign_character = _raw(record, _DE_SIGN)
    degrees = _integer(record, _DED, "DEd")
    minutes = _integer(record, _DEM, "DEm")
    seconds = _decimal(record, _DES, "DEs")
    if seconds is None:  # unreachable through parse_line; see _ra_hours
        raise _corrupt("DEs", _DES, _raw(record, _DES), "is blank")
    if not 0 <= degrees <= DEGREES_PER_POLE:
        raise _corrupt("DEd", _DED, _raw(record, _DED), f"is outside [0, {DEGREES_PER_POLE}]")
    if not 0 <= minutes < MINUTES_PER_HOUR:
        raise _corrupt("DEm", _DEM, _raw(record, _DEM), f"is outside [0, {MINUTES_PER_HOUR})")
    if not 0.0 <= seconds < MINUTES_PER_HOUR:
        raise _corrupt("DEs", _DES, _raw(record, _DES), f"is outside [0, {MINUTES_PER_HOUR})")
    sign = 1.0 if sign_character == "+" else -1.0
    magnitude = (
        degrees * SECONDS_PER_HOUR + minutes * MINUTES_PER_HOUR + seconds
    ) / SECONDS_PER_HOUR
    if magnitude > DEGREES_PER_POLE:
        raise _corrupt(
            "DEd/DEm/DEs",
            _DED,
            _raw(record, _DED) + _raw(record, _DEM) + _raw(record, _DES),
            f"is more than {DEGREES_PER_POLE} degrees from the equator",
        )
    return sign * magnitude


def _name(record: str) -> str:
    """The Name column, falling back to the DM column when Name is blank.

    Name (bytes 5-14) holds a Bayer and/or Flamsteed designation and is blank for
    5,953 of the 9,096 kept records; DM (bytes 15-25) holds the Durchmusterung
    identification and is populated in all of them, so a record never ends up
    without something to label it with.  Neither column gets reflowed: the text is
    stripped at the ends and kept as printed, which is why a zone designation such
    as Polaris' ``BD+88    8`` keeps the blanks the catalog put inside it.
    """
    return _raw(record, _NAME).strip() or _raw(record, _DM).strip()


def parse_line(line: str) -> StarRecord | None:
    """Return the :class:`StarRecord` for one catalog line, or :data:`None`.

    *line* may be shorter than 197 characters (the shipped gzip trims trailing
    blanks) and is padded back to the declared length; a longer line is cut at
    197 characters, which is what the fixed-width format says the record is,
    while :func:`read_catalog` counts it as a format break so it is not lost.

    :data:`None` means the skip rule fired: blank J2000 position or blank Vmag.
    A populated-but-unusable number raises :class:`ValueError` instead.
    """
    if line.strip() == "":
        return None
    record = line[:RECORD_LENGTH].ljust(RECORD_LENGTH)
    if not _position_and_vmag_present(record):
        return None
    return StarRecord(
        hr=_integer(record, _HR, "HR"),
        name=_name(record),
        ra_hours=_ra_hours(record),
        dec_degrees=_dec_degrees(record),
        vmag=_required_decimal(record, _VMAG, "Vmag"),
        bv=_decimal(record, _BV, "B-V"),
        pm_ra=_zero_if_blank(_decimal(record, _PM_RA, "pmRA")),
        pm_dec=_zero_if_blank(_decimal(record, _PM_DE, "pmDE")),
    )


def _zero_if_blank(value: float | None) -> float:
    """Proper motion column missing means no measured motion, i.e. 0.0."""
    return 0.0 if value is None else value


def _required_decimal(record: str, span: tuple[int, int], label: str) -> float:
    """Read a decimal column the skip rule already guaranteed is populated."""
    value = _decimal(record, span, label)
    if value is None:
        raise _corrupt(label, span, _raw(record, span), "is blank")
    return value


@dataclass(frozen=True)
class CatalogStats:
    """What one read of the catalog file found, line by line.

    ``malformed_lines`` is the count of lines that are *not* 197 characters long
    once the shipped file's trimmed trailing blanks are padded back: i.e. lines
    longer than the declared Lrecl.  It is reported rather than dropped, and the
    tests pin it to zero for ``data/bsc5.dat.gz``.  ``padded_lines`` is the
    innocent side of the same measurement (lines the gzip stored short) and
    ``skipped_records`` is the skip-rule count, i.e. the non-stellar entries.
    """

    source: str
    lines: int
    empty_lines: int
    padded_lines: int
    malformed_lines: int
    malformed_line_numbers: tuple[int, ...]
    skipped_records: int
    valid_records: int

    def describe(self) -> str:
        """One line of report text naming every count in this census."""
        return (
            f"{self.source}: {self.lines} lines read, {self.empty_lines} blank, "
            f"{self.padded_lines} padded to {RECORD_LENGTH} characters, "
            f"{self.malformed_lines} longer than {RECORD_LENGTH} characters, "
            f"{self.skipped_records} records skipped, "
            f"{self.valid_records} records kept"
        )


@dataclass(frozen=True)
class CatalogRead:
    """The records and the census of a single :func:`read_catalog` call."""

    records: tuple[StarRecord, ...]
    stats: CatalogStats


def _read_lines(source: Path) -> list[str]:
    """Decompress the catalog and split it into lines.

    Latin-1 is deliberate: it maps all 256 byte values, so decoding cannot raise
    and a stray control character (the readme mentions an octal 032 left in the
    spectral type of HR 6397) survives in a column the model does not read
    instead of crashing the load or the record next to it.
    """
    payload = gzip.decompress(source.read_bytes())
    return payload.decode("latin-1", errors="replace").splitlines()


def read_catalog(path: str | Path) -> CatalogRead:
    """Read the whole BSC5 file once, returning the records and a line census.

    Blank lines are dropped, short lines are padded to 197 characters, lines
    longer than 197 characters are counted (and their 1-based line numbers kept)
    without stopping the read, and every line then goes through :func:`parse_line`.
    """
    source = Path(path)
    lines = _read_lines(source)
    records: list[StarRecord] = []
    empty_lines = 0
    padded_lines = 0
    malformed_line_numbers: list[int] = []
    skipped_records = 0

    for number, line in enumerate(lines, start=1):
        if line.strip() == "":
            empty_lines += 1
            continue
        if len(line) > RECORD_LENGTH:
            malformed_line_numbers.append(number)
        elif len(line) < RECORD_LENGTH:
            padded_lines += 1
        record = parse_line(line)
        if record is None:
            skipped_records += 1
            continue
        records.append(record)

    stats = CatalogStats(
        source=str(source),
        lines=len(lines),
        empty_lines=empty_lines,
        padded_lines=padded_lines,
        malformed_lines=len(malformed_line_numbers),
        malformed_line_numbers=tuple(malformed_line_numbers),
        skipped_records=skipped_records,
        valid_records=len(records),
    )
    return CatalogRead(records=tuple(records), stats=stats)


def load_catalog(path: str | Path) -> list[StarRecord]:
    """Return every valid BSC5 record in *path* as a list of :class:`StarRecord`.

    9,096 records for ``data/bsc5.dat.gz``, not 9,110: the 14 entries without a
    J2000 position or magnitude are skipped by the one rule in
    :func:`_position_and_vmag_present`.  A line longer than the declared record
    length makes :func:`read_catalog` report a non-zero census count, which is
    echoed here as a warning: the load still returns the records it could parse,
    so a catalog problem is loud instead of silent, and it is not a crash.
    """
    read = read_catalog(path)
    if read.stats.malformed_lines:
        warnings.warn(read.stats.describe(), RuntimeWarning, stacklevel=2)
    return list(read.records)


def by_hr(records: Iterable[StarRecord], hr: int) -> StarRecord | None:
    """Return the record whose Harvard Revised number is *hr*, else :data:`None`.

    HR is the file's own primary key and it is unique among the kept records, so
    this is a lookup rather than a filter: at most one answer, and :data:`None`
    for a number the catalog only reserved (one of the 14 skipped entries) or for
    a number past the last one.  It scans, which is the right cost for the handful
    of named stars the tests and the sanity checks ask for; a caller that needs
    thousands of lookups builds its own dict over *records* once.

    The known-star tests use this instead of picking records out of the list by
    position: a HR column sliced at the wrong bytes changes the number, so the
    lookup stops finding the star it is named for.
    """
    for record in records:
        if record.hr == hr:
            return record
    return None


def brightest(records: Iterable[StarRecord], count: int) -> tuple[StarRecord, ...]:
    """Return the *count* lowest-Vmag records, ordered by ``(vmag, hr)``.

    Smallest Vmag first, i.e. the brightest stars the catalog holds.  The sort key
    is the ``(vmag, hr)`` pair rather than Vmag alone: HR is unique, so the order
    is total, two calls over the same catalog give the same tuple, and the C port
    can repeat the selection with one comparator instead of depending on the
    stability of the input order.  Vmag therefore never increases along the result.

    *count* is clamped at both ends: zero or less gives the empty tuple, more than
    the catalog holds gives all of it sorted.  *records* is not modified.
    """
    if count <= 0:
        return ()
    ordered = sorted(records, key=lambda record: (record.vmag, record.hr))
    return tuple(ordered[:count])
