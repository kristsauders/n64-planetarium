"""Checks for src/skymodel/catalog.py: the column slices, the skip rule and the census.

The catalog is pinned from three angles: synthetic lines that isolate each rule
(blank position, blank Vmag, blank proper motion, blank colour, a corrupted
number), the shipped ``data/bsc5.dat.gz`` as a whole (its valid-record count, its
skipped-record count, the 197-character record-length invariant and the ra/dec/Vmag
ranges), and a scratch file that breaks the record length so the census has
something to report.

The second half pins the parts the selection step builds on: four well-known stars
(Sirius, Polaris, Vega, Betelgeuse) looked up through ``by_hr`` at the precision
the catalog's own columns carry (0.1 s of RA, 1 arcsec of Dec, 0.01 mag), the
determinism and ``(vmag, hr)`` order of ``brightest``, and the Name-then-DM
fallback that gives the 5,953 unnamed entries their designation.  A mis-sliced
column shows up as a known star that no longer matches, or as a ``by_hr`` lookup
that finds nothing.

The column table below repeats the readme-derived 0-based slices on purpose: a
test that blanks or corrupts a column must say which bytes it means, and if the
module and the test ever disagree the tests fail instead of agreeing on a wrong
offset.
"""

import gzip
import itertools
import math
import warnings
from pathlib import Path

import pytest

from skymodel import catalog as catalog_module

ROOT = Path(__file__).resolve().parent.parent
CATALOG_PATH = ROOT / "data" / "bsc5.dat.gz"

# 0-based [start, end) slices from data/bsc5-readme.txt (1-based ranges in the
# comments), with the exact field width each column must be written at.
_COLUMNS = {
    "hr": (0, 4),  # 1-  4  HR
    "name": (4, 14),  # 5- 14  Name
    "dm": (14, 25),  # 15- 25 DM
    "rah": (75, 77),  # 76- 77 RAh
    "ram": (77, 79),  # 78- 79 RAm
    "ras": (79, 83),  # 80- 83 RAs
    "de_sign": (83, 84),  #     84 DE-
    "ded": (84, 86),  # 85- 86 DEd
    "dem": (86, 88),  # 87- 88 DEm
    "des": (88, 90),  # 89- 90 DEs
    "vmag": (102, 107),  # 103-107 Vmag
    "bv": (109, 114),  # 110-114 B-V
    "pm_ra": (148, 154),  # 149-154 pmRA
    "pm_dec": (154, 160),  # 155-160 pmDE
}
_POSITION_KEYS = ("rah", "ram", "ras", "de_sign", "ded", "dem", "des")

# The readme's labels, i.e. the words src/skymodel/catalog.py names in its errors.
_LABELS = {
    "hr": "HR",
    "rah": "RAh",
    "ram": "RAm",
    "ras": "RAs",
    "de_sign": "DE-",
    "ded": "DEd",
    "dem": "DEm",
    "des": "DEs",
    "vmag": "Vmag",
    "bv": "B-V",
    "pm_ra": "pmRA",
    "pm_dec": "pmDE",
}

# A plausible full record (HR 123, 03h05m12.4s +30d12m30s, V 3.96) that every
# synthetic test starts from and then blanks or corrupts one column of.
_DEFAULTS = {
    "hr": " 123",
    "name": " Alp Per  ",
    "dm": "BD+44 4550 ",
    "rah": "03",
    "ram": "05",
    "ras": "12.4",
    "de_sign": "+",
    "ded": "30",
    "dem": "12",
    "des": "30",
    "vmag": " 3.96",
    "bv": " 0.80",
    "pm_ra": "+0.019",
    "pm_dec": "-0.021",
}

# HR numbers whose shipped lines have no J2000 position and no Vmag: the novae and
# extragalactic objects data/bsc5-readme.txt says were kept only for the numbering.
NON_STELLAR_HR = frozenset(
    {
        92,
        95,
        182,
        1057,
        1841,
        2472,
        2496,
        3515,
        3671,
        6309,
        6515,
        7189,
        7539,
        8296,
    }
)

# Tolerances for the known-star pins, i.e. the step of the columns themselves:
# RAs is quoted to 0.1 s, DEd/DEm/DEs to whole arcseconds, Vmag and B-V to 0.01 mag.
RA_TOLERANCE_HOURS = 0.1 / 3600.0
DEC_TOLERANCE_DEGREES = 1.0 / 3600.0
MAG_TOLERANCE = 0.01

# The four stars the model is sanity-checked against, and the HR numbers the
# shipped file gives them (BSC5 names them by Bayer/Flamsteed, not by name).
SIRIUS_HR = 2491
POLARIS_HR = 424
VEGA_HR = 7001
BETELGEUSE_HR = 2061

# How many of the 9,096 kept records have a blank Name column and so take their
# name from DM instead; counted from data/bsc5.dat.gz, not remembered.
SHIPPED_BLANK_NAME_RECORDS = 5953
SHIPPED_NAMED_RECORDS = 3143


def _record(**overrides: str) -> str:
    """Return a 197-character catalog line with *overrides* written in their columns."""
    columns = dict(_DEFAULTS)
    columns.update(overrides)
    characters = [" "] * catalog_module.RECORD_LENGTH
    for label, value in columns.items():
        start, end = _COLUMNS[label]
        if len(value) != end - start:
            raise AssertionError(
                f"test column {label!r} must be {end - start} characters, got {value!r}"
            )
        characters[start:end] = list(value)
    return "".join(characters)


def _shipped_lines() -> list[str]:
    """The shipped catalog as stored: latin-1 decoded, split on newlines, no padding."""
    payload = gzip.decompress(CATALOG_PATH.read_bytes())
    return payload.decode("latin-1", errors="replace").splitlines()


@pytest.fixture(scope="module")
def read():
    """One read of the shipped catalog, shared by the whole module."""
    return catalog_module.read_catalog(CATALOG_PATH)


@pytest.mark.parametrize("key", _POSITION_KEYS)
def test_parse_line_skips_a_record_with_a_blank_position_column(key):
    """Every blank in the J2000 position block is the skip rule, not a zero to guess."""
    blank = " " * len(_DEFAULTS[key])
    assert catalog_module.parse_line(_record(**{key: blank})) is None


def test_parse_line_skips_a_record_with_a_blank_vmag():
    """No magnitude means the record cannot be drawn, so it is skipped."""
    assert catalog_module.parse_line(_record(vmag="     ")) is None


def test_parse_line_skips_a_record_with_an_unreadable_de_sign():
    """A populated-but-nonsense declination sign counts as a missing position."""
    assert catalog_module.parse_line(_record(de_sign="x")) is None


def test_parse_line_skips_a_blank_line_and_a_line_of_only_blanks():
    """Dropping empties is a parse-level decision too, not just a load-level one."""
    assert catalog_module.parse_line("") is None
    assert catalog_module.parse_line(" " * catalog_module.RECORD_LENGTH) is None


def test_parse_line_keeps_a_record_with_blank_proper_motion_as_zero():
    """Blank proper motion is unmeasured, not unknown: the record stays with 0.0."""
    record = catalog_module.parse_line(_record(pm_ra="      ", pm_dec="      "))
    assert record is not None
    assert record.pm_ra == 0.0
    assert record.pm_dec == 0.0


def test_parse_line_keeps_a_record_with_a_missing_colour_as_none():
    """B-V is optional: the record is kept and the colour is None, not 0.0."""
    record = catalog_module.parse_line(_record(bv="     "))
    assert record is not None
    assert record.bv is None
    assert record.vmag == pytest.approx(3.96)


def test_parse_line_parses_a_full_record():
    record = catalog_module.parse_line(_record())
    assert record is not None
    assert record.hr == 123
    assert record.name == "Alp Per"
    # 03h05m12.4s -> 3 + 5/60 + 12.4/3600 h; tolerance is the column's own 0.1 s step.
    assert record.ra_hours == pytest.approx(3.0867777777777778, abs=1e-9)
    assert record.dec_degrees == pytest.approx(30.208333333333332, abs=1e-9)
    assert record.vmag == pytest.approx(3.96)
    assert record.bv == pytest.approx(0.80)
    assert record.pm_ra == pytest.approx(0.019)
    assert record.pm_dec == pytest.approx(-0.021)


def test_parse_line_parses_a_short_line_as_if_it_were_197_characters():
    """The shipped gzip trims trailing blanks, so short lines must still line up."""
    full = _record(pm_ra="+0.019", pm_dec="-0.021")
    trimmed = full.rstrip(" ")
    assert len(trimmed) < catalog_module.RECORD_LENGTH
    short = catalog_module.parse_line(trimmed[:147])
    assert short is not None
    assert short.hr == 123
    assert short.ra_hours == pytest.approx(3.0867777777777778, abs=1e-9)
    # Cutting off the proper-motion columns is the same as blank ones.
    assert short.pm_ra == 0.0
    assert short.pm_dec == 0.0


def test_parse_line_truncates_a_too_long_line_at_the_record_length():
    """A long line is a format break, but parse_line still reads the declared 197 bytes."""
    long_line = _record() + "trailing junk"
    assert len(long_line) > catalog_module.RECORD_LENGTH
    record = catalog_module.parse_line(long_line)
    assert record is not None
    assert record.hr == 123


def test_parse_line_survives_a_control_character_in_another_column():
    """The readme notes an octal 032 left in HR 6397's spectral type (bytes 128-147).

    It sits in a column the model does not read, so it must not crash the record
    that carries it, let alone a neighbour.
    """
    characters = list(_record())
    characters[127:147] = list("A1V\x1a\x1a type\x1a here".ljust(20))
    record = catalog_module.parse_line("".join(characters))
    assert record is not None
    assert record.hr == 123
    assert record.vmag == pytest.approx(3.96)


@pytest.mark.parametrize(
    ("column", "text"),
    [
        ("hr", " 1x3"),
        ("rah", "ab"),
        ("ram", "5."),
        ("ras", "12.x"),
        ("ded", "9z"),
        ("dem", "6,"),
        ("des", "3o"),
        ("vmag", " 3.9x"),
        ("bv", " 0.x0"),
        ("pm_ra", "+0.0x9"),
        ("pm_dec", "-0.0z1"),
    ],
)
def test_parse_line_raises_when_a_populated_column_is_not_a_number(column, text):
    """Corrupt data has to be visible here, not later as a NaN position."""
    with pytest.raises(ValueError, match=_LABELS[column]):
        catalog_module.parse_line(_record(**{column: text}))


@pytest.mark.parametrize(
    ("column", "text"),
    [
        ("rah", "24"),
        ("ram", "60"),
        ("ras", "60.0"),
        ("ded", "91"),
        ("dem", "60"),
        ("des", "75"),
    ],
)
def test_parse_line_raises_when_a_populated_column_is_out_of_range(column, text):
    """A 25th hour or a 61st minute is corrupt, and it must not wrap into the sky."""
    with pytest.raises(ValueError):
        catalog_module.parse_line(_record(**{column: text}))


def test_parse_line_raises_when_the_de_columns_exceed_a_pole():
    with pytest.raises(ValueError, match="DEd/DEm/DEs"):
        catalog_module.parse_line(_record(ded="90", dem="01", des="00"))


def test_parse_line_raises_on_a_non_finite_number():
    """`nan` and `inf` are numbers to float(), but no catalog column holds them."""
    for text in ("nan", "inf", "-inf"):
        width = _COLUMNS["vmag"][1] - _COLUMNS["vmag"][0]
        padded = text.rjust(width)
        assert len(padded) == width
        with pytest.raises(ValueError, match="not finite"):
            catalog_module.parse_line(_record(vmag=padded))


def test_shipped_blank_position_record_parses_to_none():
    """HR 182 is M 31 in the shipped file: its position columns are blank."""
    lines = _shipped_lines()
    line = next(ln for ln in lines if ln[:4].strip() == "182")
    assert "M 31" in line[:14]
    assert catalog_module.parse_line(line) is None


def test_shipped_skip_is_limited_to_the_non_stellar_entries():
    """Exactly the 14 novae and extragalactic objects the readme describes."""
    skipped = {
        int(ln[:4]) for ln in _shipped_lines() if catalog_module.parse_line(ln) is None
    }
    assert skipped == set(NON_STELLAR_HR)
    assert len(skipped) == catalog_module.NON_STELLAR_RECORDS == 14


def test_valid_record_count_matches_the_pinned_constant(read):
    """9,096 records, i.e. the readme's "9110 objects, of which 9096 are stars"."""
    assert catalog_module.EXPECTED_VALID_RECORDS == 9096
    assert read.stats.valid_records == catalog_module.EXPECTED_VALID_RECORDS
    assert len(read.records) == catalog_module.EXPECTED_VALID_RECORDS


def test_load_catalog_returns_several_thousand_records_not_the_raw_line_count(read):
    """Not 9,110: the 14 skipped entries are gone, and nothing else is."""
    assert len(read.records) > 9000
    assert len(read.records) != catalog_module.CATALOG_RECORDS
    assert len(catalog_module.load_catalog(CATALOG_PATH)) == len(read.records)


def test_counts_add_up_to_the_declared_line_count(read):
    """Blank + skipped + valid covers every line the file holds; none vanish."""
    assert catalog_module.CATALOG_RECORDS == 9110
    assert read.stats.lines == catalog_module.CATALOG_RECORDS
    assert read.stats.empty_lines == 0
    assert read.stats.valid_records + read.stats.skipped_records == read.stats.lines
    assert read.stats.skipped_records == catalog_module.EXPECTED_SKIPPED_RECORDS


def test_non_197_char_line_count_is_zero_and_reported(read):
    """The census exists to say this, and on the shipped file it says zero."""
    assert read.stats.malformed_lines == 0
    assert read.stats.malformed_line_numbers == ()
    assert f"0 longer than {catalog_module.RECORD_LENGTH} characters" in read.stats.describe()


def test_record_length_invariant_holds_for_every_shipped_line(read):
    """Every line is 197 characters once the file's trimmed trailing blanks are back."""
    lines = _shipped_lines()
    assert len(lines) == catalog_module.CATALOG_RECORDS
    for line in lines:
        assert len(line) <= catalog_module.RECORD_LENGTH, f"too long: {len(line)}"
        assert len(line[: catalog_module.RECORD_LENGTH].ljust(catalog_module.RECORD_LENGTH)) == (
            catalog_module.RECORD_LENGTH
        )
    short = sum(1 for line in lines if len(line) < catalog_module.RECORD_LENGTH)
    exact = sum(1 for line in lines if len(line) == catalog_module.RECORD_LENGTH)
    assert short == read.stats.padded_lines
    assert short + exact == read.stats.lines


def test_ra_hours_range_holds_for_every_record(read):
    for record in read.records:
        assert math.isfinite(record.ra_hours)
        assert 0.0 <= record.ra_hours < 24.0, f"HR {record.hr}: ra {record.ra_hours!r}"


def test_dec_degrees_range_holds_for_every_record(read):
    for record in read.records:
        assert math.isfinite(record.dec_degrees)
        assert -90.0 <= record.dec_degrees <= 90.0, f"HR {record.hr}: dec {record.dec_degrees!r}"


def test_vmag_is_finite_for_every_record(read):
    """No record carries a NaN or an infinite magnitude into the brightness sort."""
    for record in read.records:
        assert math.isfinite(record.vmag)
        assert -30.0 < record.vmag < 30.0, f"HR {record.hr}: Vmag {record.vmag!r}"


def test_hr_numbers_are_unique_and_inside_the_readme_range(read):
    numbers = [record.hr for record in read.records]
    assert len(numbers) == len(set(numbers))
    assert min(numbers) >= 1
    assert max(numbers) <= catalog_module.CATALOG_RECORDS


def test_load_catalog_stays_quiet_when_the_length_invariant_holds():
    """Zero malformed lines means no warning; a silent load is only right when clean."""
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        records = catalog_module.load_catalog(CATALOG_PATH)
    assert len(records) == catalog_module.EXPECTED_VALID_RECORDS


def test_non_197_char_lines_are_counted_and_reported(tmp_path):
    """A broken line is counted and its line number kept, not dropped or fatal."""
    broken = tmp_path / "broken.dat.gz"
    text = "\n".join(
        [
            _record(hr=" 123"),
            _record(hr=" 456") + "junk past column 197",
            "   ",
            _record(hr=" 789"),
        ]
    )
    broken.write_bytes(gzip.compress(text.encode("latin-1")))
    read = catalog_module.read_catalog(broken)
    assert read.stats.lines == 4
    assert read.stats.empty_lines == 1
    assert read.stats.malformed_lines == 1
    assert read.stats.malformed_line_numbers == (2,)
    assert read.stats.valid_records == 3
    assert [record.hr for record in read.records] == [123, 456, 789]
    assert "1 longer than 197 characters" in read.stats.describe()


def test_load_catalog_warns_when_the_line_length_invariant_is_broken(tmp_path):
    """The census is reported on the console path too, without crashing the load."""
    broken = tmp_path / "broken.dat.gz"
    text = "\n".join([_record(hr=" 123"), _record(hr=" 456") + "x" * 12])
    broken.write_bytes(gzip.compress(text.encode("latin-1")))
    with pytest.warns(RuntimeWarning, match="longer than 197 characters"):
        records = catalog_module.load_catalog(broken)
    assert [record.hr for record in records] == [123, 456]


def test_read_catalog_reports_a_missing_catalog_file(tmp_path):
    with pytest.raises(FileNotFoundError):
        catalog_module.read_catalog(tmp_path / "no-such-catalog.dat.gz")


def test_read_catalog_reports_a_file_that_is_not_gzip(tmp_path):
    not_gzip = tmp_path / "plain.dat.gz"
    not_gzip.write_bytes(b"not a gzip stream at all\n")
    with pytest.raises(OSError):
        catalog_module.read_catalog(not_gzip)


def test_conftest_catalog_fixture_holds_the_valid_records(catalog):
    """The session fixture every later bead shares is this load, not the raw file."""
    assert len(catalog) == catalog_module.EXPECTED_VALID_RECORDS
    assert all(isinstance(record, catalog_module.StarRecord) for record in catalog)


def _known_star(read, hr: int):
    """The record for *hr* found through :func:`by_hr`, with the lookup asserted too."""
    star = catalog_module.by_hr(read.records, hr)
    assert star is not None, f"by_hr does not find HR {hr}"
    assert star.hr == hr
    return star


def test_by_hr_returns_none_for_a_skipped_or_unknown_hr(read):
    """A skipped HR (182 is M 31) and an HR outside the file both give no record."""
    assert catalog_module.by_hr(read.records, 182) is None
    assert catalog_module.by_hr(read.records, 0) is None
    assert catalog_module.by_hr(read.records, catalog_module.CATALOG_RECORDS + 1) is None


def test_by_hr_finds_sampled_records_by_identity(read):
    """Every sampled HR resolves to the very record the loader produced."""
    for record in read.records[::100]:
        assert catalog_module.by_hr(read.records, record.hr) is record


def test_sirius_hr2491(read):
    """HR 2491 is Sirius: 06h45m08.9s -16d42m58s, V -1.46, B-V 0.00."""
    star = _known_star(read, SIRIUS_HR)
    assert star.name == "9Alp CMa"
    assert star.ra_hours == pytest.approx(6 + 45 / 60 + 8.9 / 3600, abs=RA_TOLERANCE_HOURS)
    assert star.dec_degrees == pytest.approx(
        -(16 + 42 / 60 + 58 / 3600), abs=DEC_TOLERANCE_DEGREES
    )
    assert star.vmag == pytest.approx(-1.46, abs=MAG_TOLERANCE)
    assert star.bv == pytest.approx(0.00, abs=MAG_TOLERANCE)


def test_polaris_hr424(read):
    """HR 424 is Polaris: 02h31m48.7s +89d15m51s, with motion in both components."""
    star = _known_star(read, POLARIS_HR)
    assert star.name == "1Alp UMi"
    assert star.ra_hours == pytest.approx(2 + 31 / 60 + 48.7 / 3600, abs=RA_TOLERANCE_HOURS)
    assert star.dec_degrees == pytest.approx(89 + 15 / 60 + 51 / 3600, abs=DEC_TOLERANCE_DEGREES)
    # pmRA is the projected cos(dec) dRA/dt, so near the pole a small number here
    # is still a real motion; both components are measured for this star.
    assert star.pm_ra == pytest.approx(0.038, abs=0.001)
    assert star.pm_dec == pytest.approx(-0.015, abs=0.001)
    assert star.pm_ra != 0.0
    assert star.pm_dec != 0.0
    # This edition quotes V 2.02 for Polaris where modern sources say 1.98, i.e.
    # 0.04 mag, which is more than the 0.01 step of the Vmag column.  The shipped
    # value is pinned at its own step, the modern one only as a band.
    assert star.vmag == pytest.approx(2.02, abs=MAG_TOLERANCE)
    assert star.vmag == pytest.approx(1.98, abs=0.05)


def test_vega_hr7001(read):
    """HR 7001 is Vega: 18h36m56.3s +38d47m01s, V 0.03, B-V 0.00."""
    star = _known_star(read, VEGA_HR)
    assert star.name == "3Alp Lyr"
    assert star.ra_hours == pytest.approx(18 + 36 / 60 + 56.3 / 3600, abs=RA_TOLERANCE_HOURS)
    assert star.dec_degrees == pytest.approx(38 + 47 / 60 + 1 / 3600, abs=DEC_TOLERANCE_DEGREES)
    assert star.vmag == pytest.approx(0.03, abs=MAG_TOLERANCE)
    assert star.bv == pytest.approx(0.00, abs=MAG_TOLERANCE)


def test_betelgeuse_hr2061(read):
    """HR 2061 is Betelgeuse: 05h55m10.3s +07d24m25s, named, red and variable."""
    star = _known_star(read, BETELGEUSE_HR)
    # The Name column carries Bayer and Flamsteed designations only; the proper
    # name lives in the notes file, so this record must carry its own name here.
    assert star.name == "58Alp Ori"
    assert star.ra_hours == pytest.approx(5 + 55 / 60 + 10.3 / 3600, abs=RA_TOLERANCE_HOURS)
    assert star.dec_degrees == pytest.approx(7 + 24 / 60 + 25 / 3600, abs=DEC_TOLERANCE_DEGREES)
    # A semiregular variable: this edition quotes V 0.50 and B-V +1.85, modern
    # snapshots span V 0.4-1.2 and put B-V near 1.7, so the shipped numbers are
    # pinned at the column step and the modern ones kept as the bands they quote.
    assert star.vmag == pytest.approx(0.50, abs=MAG_TOLERANCE)
    assert 0.4 <= star.vmag <= 1.2
    assert star.bv == pytest.approx(1.85, abs=MAG_TOLERANCE)
    assert 1.6 <= star.bv <= 1.9


def test_brightest_is_non_decreasing_in_vmag_with_hr_tie_break(read):
    top = catalog_module.brightest(read.records, 50)
    assert len(top) == 50
    assert len({record.hr for record in top}) == 50
    for earlier, later in itertools.pairwise(top):
        assert earlier.vmag <= later.vmag, f"HR {earlier.hr} then HR {later.hr}"
        if earlier.vmag == later.vmag:
            assert earlier.hr < later.hr, f"HR tie not broken ascending: {earlier.hr}, {later.hr}"


def test_brightest_is_deterministic_across_two_calls(read, catalog):
    first = catalog_module.brightest(read.records, 50)
    second = catalog_module.brightest(read.records, 50)
    assert first == second
    assert [record.hr for record in first] == [record.hr for record in second]
    # The selection depends on the sort key, not on the order it was given in.
    assert catalog_module.brightest(list(reversed(read.records)), 50) == first
    # The session fixture is a list rather than a tuple; the answer is the same.
    assert catalog_module.brightest(catalog, 50) == first
    assert first[0].hr == SIRIUS_HR


def test_brightest_orders_shipped_magnitude_ties_by_hr(read):
    """The top 50 has real magnitude ties; each one comes out in HR ascending order."""
    keys = [(record.vmag, record.hr) for record in catalog_module.brightest(read.records, 50)]
    assert keys == sorted(keys)
    tied = [index for index in range(1, len(keys)) if keys[index][0] == keys[index - 1][0]]
    assert tied, "the shipped catalog has no magnitude ties to break"
    for index in tied:
        assert keys[index - 1][1] < keys[index][1]


def test_brightest_breaks_a_synthetic_magnitude_tie_on_hr_ascending():
    tied = [
        catalog_module.parse_line(_record(hr=" 300", vmag=" 3.96")),
        catalog_module.parse_line(_record(hr=" 100", vmag=" 3.96")),
        catalog_module.parse_line(_record(hr=" 200", vmag=" 1.50")),
    ]
    picked = catalog_module.brightest(tied, 3)
    assert [(record.hr, record.vmag) for record in picked] == [
        (200, 1.50),
        (100, 3.96),
        (300, 3.96),
    ]


def test_brightest_clamps_count_to_the_records_it_has(read):
    assert catalog_module.brightest(read.records, 0) == ()
    assert catalog_module.brightest(read.records, -1) == ()
    everything = catalog_module.brightest(read.records, len(read.records) + 250)
    assert len(everything) == len(read.records) == catalog_module.EXPECTED_VALID_RECORDS
    assert sorted(record.hr for record in everything) == sorted(r.hr for r in read.records)


def test_brightest_does_not_reorder_the_records_it_is_given(read):
    records = list(read.records)
    before = [record.hr for record in records]
    catalog_module.brightest(records, 50)
    assert [record.hr for record in records] == before


def test_brightest_selection_covers_the_named_bright_stars(read):
    """Sirius, Vega and Betelgeuse are among the 50 brightest; Polaris is not."""
    selected = {record.hr for record in catalog_module.brightest(read.records, 50)}
    assert {SIRIUS_HR, VEGA_HR, BETELGEUSE_HR} <= selected
    # Polaris is V 2.02 in this edition, i.e. just past the 50th star at V 2.00.
    assert POLARIS_HR not in selected


def test_name_fallback_uses_the_dm_column_when_name_is_blank():
    record = catalog_module.parse_line(_record(name=" " * 10))
    assert record is not None
    assert record.name == "BD+44 4550"


def test_name_keeps_the_name_column_when_both_columns_are_populated():
    record = catalog_module.parse_line(_record())
    assert record is not None
    assert record.name == "Alp Per"


def test_name_fallback_is_empty_when_name_and_dm_are_both_blank():
    record = catalog_module.parse_line(_record(name=" " * 10, dm=" " * 11))
    assert record is not None
    assert record.name == ""


def test_name_fallback_reads_the_whole_eleven_character_dm_column():
    """DM is A11 (bytes 15-25): the eleventh character belongs to the name."""
    record = catalog_module.parse_line(_record(name=" " * 10, dm="BD+44 4550X"))
    assert record is not None
    assert record.name == "BD+44 4550X"


def test_shipped_dm_named_records_keep_the_column_blanks(read):
    """A zone designation with blanks inside it is kept as printed, not reflowed."""
    star = catalog_module.by_hr(read.records, 9)
    assert star is not None
    assert star.hr == 9
    assert star.name == "CD-23    4"


def test_shipped_name_fallback_count_is_the_blank_name_lines(read):
    """5,953 shipped lines have a blank Name column, and each of those records is named."""
    blank_hrs = {
        int(line[:4])
        for line in _shipped_lines()
        if line[:4].strip() and line[4:14].strip() == ""
    }
    assert len(blank_hrs) == SHIPPED_BLANK_NAME_RECORDS
    names = {record.hr: record.name for record in read.records}
    assert len(names) == catalog_module.EXPECTED_VALID_RECORDS
    assert all(names[hr] for hr in blank_hrs), "a kept record ended up nameless"
    assert sum(1 for hr in blank_hrs if names[hr].startswith(("BD", "CD", "CP"))) == (
        SHIPPED_BLANK_NAME_RECORDS
    )
    assert len(names) - len(blank_hrs) == SHIPPED_NAMED_RECORDS


def test_shipped_named_records_keep_their_name_column(read):
    """A populated Name column is taken verbatim, stripped at the ends only."""
    named_lines = {
        int(line[:4]): line[4:14].strip()
        for line in _shipped_lines()
        if line[4:14].strip()
    }
    # 3,143 of those lines are kept records; the other 14 are the skipped novae
    # and galaxies (HR 182 is M 31), which do have names but no position.
    assert len(named_lines) == SHIPPED_NAMED_RECORDS + catalog_module.NON_STELLAR_RECORDS
    kept = {record.hr: record.name for record in read.records}
    kept_named = {hr: name for hr, name in kept.items() if hr in named_lines}
    assert len(kept_named) == SHIPPED_NAMED_RECORDS
    for hr, name in kept_named.items():
        assert name == named_lines[hr], f"HR {hr}"
    assert all(name != "" for name in kept.values()), "a kept record ended up nameless"


def test_shipped_record_without_a_name_column_is_named_by_its_dm(read):
    """HR 1 has a blank Name column in the shipped file: its name is its DM."""
    star = catalog_module.by_hr(read.records, 1)
    assert star is not None
    assert star.hr == 1
    assert star.name == "BD+44 4550"
