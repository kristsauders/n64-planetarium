"""Checks for docs/ACCURACY.md: the tolerance table, its measured-worst column, and
the omissions it records.

The oracle test files each re-measure the worst values their own rows quote, so a
number that goes stale already fails a test.  What those files cannot check is the
shape of the document: that a tolerance table with the columns a reader needs exists,
that no measured-worst cell is blank or guessed, that every quantity the ticket names
has a row, that every measured worst sits inside its own tolerance, that a number in
the summary table also appears in the section row it summarises, and that the
ignored-effects, porting-contract and formula-source sections name the same things the
code and the tests do.  That is what this file asserts.

Run with: ``python3 -m pytest -q tests/test_accuracy_doc.py``.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ACCURACY_PATH = ROOT / "docs" / "ACCURACY.md"
TESTS_DIR = ROOT / "tests"
MODEL_DIR = ROOT / "src" / "skymodel"

#: The columns the tolerance table has to have, in order.
TABLE_HEADER: tuple[str, ...] = ("quantity", "tolerance", "measured worst", "oracle", "notes")

#: The header of the ignored-effects table, which records the size of each omission.
OMISSION_HEADER: tuple[str, ...] = (
    "effect",
    "quantity it would change",
    "measured size",
    "measured by",
)

#: The header of the formula-sources table.
SOURCE_HEADER: tuple[str, ...] = ("module", "source", "what was taken from it")

CELL_RE = re.compile(r"^\|(?P<body>.*)\|$")
KEY_IN_PARENS_RE = re.compile(r"\(([a-z0-9]+(?:-[a-z0-9]+)*)\)")
SECTION_ROW_RE = re.compile(r"^\|\s*`(?P<key>[a-z0-9-]+)`\s*\|")
NUMBER_RE = re.compile(r"[-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?")
TOL_NAME_RE = re.compile(r"\bTOL_[A-Z0-9_]+[A-Z]\b")
CONSTANT_DEF_RE = re.compile(
    r"^(?P<name>[A-Z][A-Z0-9_]+)\s*=\s*(?P<value>[-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)\s*$",
    re.MULTILINE,
)
QUOTED_TOLERANCE_RE = re.compile(r"`(?P<name>TOL_[A-Z0-9_]+[A-Z])`\s*=\s*(?P<value>[-+0-9.eE]+)")

#: A measured cell that is one of these is a hole in the table rather than a number.
PLACEHOLDER_WORDS: tuple[str, ...] = ("tbd", "todo", "n/a", "unknown", "guessed", "unmeasured")

#: Every quantity the ticket's accuracy claim covers, as it must appear in the table.
REQUIRED_QUANTITIES: tuple[str, ...] = (
    "local sidereal time",
    "star ra/dec",
    "star altitude",
    "star azimuth",
    "sun apparent ra/dec",
    "sun altitude",
    "sun azimuth",
    "sun distance",
    "sun apparent ecliptic longitude",
    "sunrise and sunset",
    "twilight class",
    "twilight boundary",
    "moon geocentric ra/dec",
    "moon altitude",
    "moon azimuth",
    "moon geocentric distance",
    "illuminated fraction",
    "phase angle",
    "mean lunar age",
    "mercury ra/dec",
    "venus ra/dec",
    "mars ra/dec",
    "jupiter ra/dec",
    "saturn ra/dec",
    "uranus ra/dec",
    "neptune ra/dec",
    "pluto ra/dec",
    "planet horizon place",
    "kepler eccentric anomaly",
    "light time",
    "aberration",
    "horizontal parallax",
)

#: Every effect the model leaves out, as the ignored-effects section must name it.
REQUIRED_OMISSIONS: tuple[str, ...] = (
    "refraction",
    "nutation",
    "aberration",
    "light time",
    "lunar topocentric parallax",
    "solar topocentric parallax",
    "planetary topocentric parallax",
    "ut1 - utc",
    "proper motion",
    "semidiameter",
    "mutual perturbations",
)

#: Terms the formula-sources table names that the model code itself must carry.
REQUIRED_SOURCE_TERMS: tuple[str, ...] = (
    "Meeus",
    "ch. 25",
    "ch. 47",
    "Standish",
    "IAU 2000",
    "IAU 2006",
    "Capitaine",
    "Circular 179",
    "DE421",
    "Bright Star",
    "0.8333",
)

#: The words a porting contract has to contain for the C port to be able to follow it.
REQUIRED_CONTRACT_TERMS: tuple[str, ...] = (
    "float32",
    "double",
    "Julian date",
    "Julian centuries",
    "sinf",
    "cosf",
    "atan2f",
    "sqrtf",
    "tests/vectors",
    "0.8333",
    "1e-12",
)


def _text() -> str:
    return ACCURACY_PATH.read_text(encoding="utf-8")


def _cells(line: str) -> list[str] | None:
    match = CELL_RE.match(line.strip())
    if match is None:
        return None
    return [cell.strip() for cell in match.group("body").split("|")]


def _is_header(cells: list[str] | None, header: tuple[str, ...]) -> bool:
    return cells is not None and tuple(cell.lower() for cell in cells) == header


def _table(header: tuple[str, ...]) -> list[list[str]]:
    """The rows of the table whose header is *header*, as lists of cells."""
    lines = _text().splitlines()
    for index, line in enumerate(lines):
        if not _is_header(_cells(line), header):
            continue
        rows: list[list[str]] = []
        for following in lines[index + 2 :]:
            cells = _cells(following)
            if cells is None:
                break
            rows.append(cells)
        return rows
    raise AssertionError(f"docs/ACCURACY.md has no table headed {' | '.join(header)}")


def _numbers(cell: str) -> list[float]:
    return [float(match) for match in NUMBER_RE.findall(cell)]


def _first_number(cell: str) -> float:
    numbers = _numbers(cell)
    assert numbers, f"no number in the cell {cell!r}"
    return numbers[0]


def _section_rows() -> dict[str, tuple[str, str]]:
    """``{key: (measured cell, tolerance cell)}`` for every backticked section row."""
    rows: dict[str, tuple[str, str]] = {}
    for line in _text().splitlines():
        match = SECTION_ROW_RE.match(line.strip())
        if match is None:
            continue
        cells = _cells(line)
        assert cells is not None and len(cells) >= 3, line
        rows[match.group("key")] = (cells[1], cells[2])
    return rows


def _tolerance_rows() -> dict[str, list[str]]:
    """The tolerance-table rows, keyed by the row key written in parentheses."""
    rows: dict[str, list[str]] = {}
    for cells in _table(TABLE_HEADER):
        key = KEY_IN_PARENS_RE.search(cells[0])
        if key is not None:
            rows[key.group(1)] = cells
    return rows


def _constants() -> dict[str, set[float]]:
    """``{NAME: {values}}`` for every numeric constant in tests/ and src/skymodel/."""
    found: dict[str, set[float]] = {}
    for path in sorted(TESTS_DIR.glob("*.py")) + sorted(MODEL_DIR.glob("*.py")):
        for match in CONSTANT_DEF_RE.finditer(path.read_text(encoding="utf-8")):
            found.setdefault(match.group("name"), set()).add(float(match.group("value")))
    return found


def _defined_names() -> set[str]:
    """Every constant name assigned in a test or model module, numeric or not."""
    names: set[str] = set()
    for path in sorted(TESTS_DIR.glob("*.py")) + sorted(MODEL_DIR.glob("*.py")):
        for match in re.finditer(r"^(?P<name>[A-Z][A-Z0-9_]+)\s*=", path.read_text("utf-8"), re.M):
            names.add(match.group("name"))
    return names


def _section(name: str) -> str:
    start = _text().index(name)
    rest = _text()[start + len(name) :]
    end = rest.find("\n## ")
    return rest if end < 0 else rest[:end]


# ---------------------------------------------------------------------------
# The table exists and has the columns a reader needs
# ---------------------------------------------------------------------------


def test_accuracy_doc_exists_and_reports_measured_numbers() -> None:
    assert ACCURACY_PATH.is_file(), "docs/ACCURACY.md does not exist"
    text = _text()
    assert text.startswith("# "), "docs/ACCURACY.md has no title"
    assert "measured" in text, "docs/ACCURACY.md never says measured"
    assert "refraction" in text.lower(), "docs/ACCURACY.md never names refraction"


def test_tolerance_table_has_the_documented_columns() -> None:
    rows = _table(TABLE_HEADER)
    assert len(rows) >= 40, f"the tolerance table has only {len(rows)} rows"
    for cells in rows:
        assert len(cells) == len(TABLE_HEADER), cells
        assert all(cell for cell in cells), cells


def test_tolerance_table_covers_every_quantity_the_ticket_names() -> None:
    quantities = " \n ".join(cells[0].lower() for cells in _table(TABLE_HEADER))
    missing = [name for name in REQUIRED_QUANTITIES if name not in quantities]
    assert not missing, f"no tolerance-table row for: {missing}"


def test_measured_worst_column_is_filled_from_runs_not_guesses() -> None:
    for cells in _table(TABLE_HEADER):
        measured = cells[2].lower()
        assert measured, f"empty measured-worst cell in row {cells[0]!r}"
        for word in PLACEHOLDER_WORDS:
            assert word not in measured, f"{cells[0]!r} records {word!r}, not a measurement"
        assert _numbers(cells[2]), f"no number in the measured-worst cell of row {cells[0]!r}"


def test_no_placeholder_survives_anywhere_in_the_doc() -> None:
    lowered = _text().lower()
    for word in ("tbd", "todo", "to be measured", "not yet measured", "approximately 0"):
        assert word not in lowered, f"docs/ACCURACY.md contains {word!r}"


def test_every_measured_worst_sits_inside_its_own_tolerance() -> None:
    over = [
        (cells[0], _first_number(cells[2]), _first_number(cells[1]))
        for cells in _table(TABLE_HEADER)
        if _first_number(cells[2]) > _first_number(cells[1])
    ]
    assert not over, f"measured worst over tolerance: {over}"


def test_table_rows_match_the_detailed_section_rows() -> None:
    sections = _section_rows()
    for key, cells in _tolerance_rows().items():
        assert key in sections, f"tolerance-table row {key!r} has no section row"
        measured_cell, tolerance_cell = sections[key]
        measured = _numbers(cells[2])
        tolerance = _numbers(cells[1])
        assert any(
            abs(value - candidate) <= 1e-9
            for value in measured
            for candidate in _numbers(measured_cell)
        ), (key, measured, measured_cell)
        assert any(
            abs(value - candidate) <= 1e-9
            for value in tolerance
            for candidate in _numbers(tolerance_cell)
        ), (key, tolerance, tolerance_cell)


def test_every_tolerance_constant_named_by_the_table_exists_in_the_tests() -> None:
    constants = _constants()
    defined = _defined_names()
    names = set(TOL_NAME_RE.findall(_text()))
    assert names, "docs/ACCURACY.md names no tolerance constant"
    for name in sorted(names):
        assert name in defined, f"{name} is not a constant in tests/ or src/skymodel/"
    for match in QUOTED_TOLERANCE_RE.finditer(_text()):
        name, value = match.group("name"), float(match.group("value"))
        if name in constants:
            assert value in constants[name], (name, value, constants[name])


def test_tolerance_table_tolerances_match_the_constants_they_quote() -> None:
    constants = _constants()
    for cells in _table(TABLE_HEADER):
        for name in TOL_NAME_RE.findall(cells[1]):
            if name not in constants:
                continue
            assert _first_number(cells[1]) in constants[name], (cells[0], name, constants[name])


# ---------------------------------------------------------------------------
# The table against the tests that produced it
# ---------------------------------------------------------------------------


def test_planet_rows_match_the_recorded_per_body_worsts() -> None:
    import test_oracle_planets

    recorded = test_oracle_planets.RECORDED_WORST_DEG
    rows = {cells[0].split()[0].lower(): cells for cells in _table(TABLE_HEADER)}
    for name in test_oracle_planets.PLANET_NAMES:
        assert name in rows, f"no tolerance-table row for {name}"
        cells = rows[name]
        assert abs(_first_number(cells[2]) - recorded[name]["radec"]) <= 1e-9, (name, cells[2])
        assert _first_number(cells[1]) == test_oracle_planets.TOL_PLANET_DEG, (name, cells[1])

    aggregate = {cells[0].lower(): cells for cells in _table(TABLE_HEADER)}
    horizon = aggregate["planet horizon place, all bodies"]
    worst_azimuth = max(row["azimuth"] for row in recorded.values())
    worst_geometric = max(row["geometric"] for row in recorded.values())
    assert abs(_first_number(horizon[2]) - worst_azimuth) <= 1e-9, horizon[2]
    geometric = aggregate["planet place against the geometric table"]
    assert abs(_first_number(geometric[2]) - worst_geometric) <= 1e-9, geometric[2]
    assert _first_number(geometric[1]) == test_oracle_planets.TOL_PLANET_GEOMETRIC_DEG


def test_every_oracle_record_has_a_row_in_the_tolerance_table() -> None:
    import test_oracle_planets
    import test_oracle_stars
    import test_oracle_sun_moon

    rows = _tolerance_rows()
    records = (
        test_oracle_stars.ACCURACY_RECORDS
        + test_oracle_sun_moon.ACCURACY_RECORDS
        + test_oracle_sun_moon.MOON_ACCURACY_RECORDS
    )
    assert records
    for record in records:
        assert record.key in rows, f"the tolerance table has no row for {record.key}"
        assert _first_number(rows[record.key][1]) == record.tolerance, (
            record.key,
            rows[record.key][1],
            record.tolerance,
        )
    for name in test_oracle_planets.PLANET_NAMES:
        assert any(name in cells[0].lower() for cells in _table(TABLE_HEADER)), name


# ---------------------------------------------------------------------------
# The omissions, the porting contract and the formula sources
# ---------------------------------------------------------------------------


def test_ignored_effects_section_records_every_omission() -> None:
    section = _section("## Ignored effects, each with the size of the omission").lower()
    missing = [name for name in REQUIRED_OMISSIONS if name not in section]
    assert not missing, f"ignored-effects section does not record: {missing}"


def test_every_ignored_effect_records_the_size_of_the_omission() -> None:
    rows = _table(OMISSION_HEADER)
    assert len(rows) >= len(REQUIRED_OMISSIONS), rows
    for cells in rows:
        assert len(cells) == len(OMISSION_HEADER), cells
        assert _numbers(cells[2]), f"no measured size for the omission {cells[0]!r}"
        assert _numbers(cells[2])[0] > 0.0, f"{cells[0]!r} has a size of zero"


def test_near_horizon_gaps_are_stated_rather_than_hidden() -> None:
    section = _section("### The near-horizon gaps, stated plainly")
    assert "0.57 deg" in section, "the omitted refraction at the horizon is not stated"
    assert "0.999952 deg" in section, "the near-horizon Moon gap is not stated"
    assert "MIN_ALTITUDE_DEG" in section, "the planet altitude cut is not stated"
    assert "near-horizon band" in section, "the star near-horizon band is not stated"


def test_porting_contract_records_the_float32_double_split() -> None:
    section = _section("## The float32 / double porting contract")
    missing = [term for term in REQUIRED_CONTRACT_TERMS if term not in section]
    assert not missing, f"porting contract does not name: {missing}"
    assert "Stays double." in section and "Comes back float32." in section


def test_formula_sources_name_the_sources_the_code_carries() -> None:
    sources = "\n".join(
        path.read_text(encoding="utf-8") for path in sorted(MODEL_DIR.glob("*.py"))
    )
    doc = _text()
    missing = [term for term in REQUIRED_SOURCE_TERMS if term not in doc or term not in sources]
    assert not missing, f"source term not in both docs/ACCURACY.md and src/skymodel: {missing}"


def test_formula_source_rows_point_at_real_files() -> None:
    for cells in _table(SOURCE_HEADER):
        module = cells[0].strip("`")
        if module.startswith("skymodel."):
            path = MODEL_DIR / f"{module.split('.')[-1]}.py"
        else:
            path = ROOT / module
        assert path.is_file(), f"formula-source row names a file that does not exist: {module}"


def test_the_doc_says_which_tests_keep_it_honest() -> None:
    section = _section("## How this table stays true")
    for name in (
        "tests/test_oracle_stars.py",
        "tests/test_oracle_sun_moon.py",
        "tests/test_oracle_planets.py",
        "tests/test_sun.py",
        "tests/test_moon.py",
        "tests/test_planets.py",
        "tests/test_twilight.py",
        "tests/test_accuracy_doc.py",
    ):
        assert name in section, f"{name} is not named as a guard on the table"

