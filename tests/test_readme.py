"""Checks for README.md: commands, layout map, accuracy link, documented omissions.

The README is the entry point later tickets (the C port in particular) read, so the
things it promises are asserted here rather than eyeballed: every `make` target it names
exists in the Makefile, every target the Makefile has (the `test-c` and `cross` C gates
included) is named, every module under `src/skymodel/` and every unit under `src/sky/`
appears in the layout table with the `tests/c/` harnesses, the `## Running the ROM` section
documents the console side on both gates — `make rom` for the build and the `### Emulator
smoke test` gate `make smoke` for the screen, with its prerequisites, its fixed wait and its
deliberate separation from `make test` — and no longer claims that the ROM is unchecked here,
the `## stars.bin format` section exists and carries the loader paths and the format numbers
`tools/pack_catalog.py` and `struct star_entry` actually use, the C API section names entry
points `src/sky/sky.h` actually declares and states the ranges it binds, and every number
in its Accuracy summary is a number docs/ACCURACY.md records as measured.
"""

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
README_PATH = ROOT / "README.md"
MAKEFILE_PATH = ROOT / "Makefile"
ACCURACY_PATH = ROOT / "docs" / "ACCURACY.md"
PLAN_PATH = ROOT / "docs" / "PLAN.md"

MAKE_TARGET_RE = re.compile(r"^([A-Za-z][A-Za-z0-9_-]*):", re.MULTILINE)
README_MAKE_REF_RE = re.compile(r"`make ([a-z][a-z0-9-]*)`")
PYTEST_REF_RE = re.compile(r"python3 -m pytest -q (tests/[A-Za-z0-9_/]+\.py)(?:::(\w+))?")
TOL_NAME_RE = re.compile(r"\bTOL_[A-Z_]+[A-Z]\b")
NUMBER_RE = re.compile(r"\d+\.\d+")

MODEL_MODULES = sorted(p.name for p in (ROOT / "src" / "skymodel").glob("*.py"))

# The target names the README is expected to document, C gates included: the Makefile
# and this list have to move together, which is what pins a new gate into the README.
EXPECTED_MAKE_TARGETS = (
    "lint",
    "lint-python",
    "typecheck",
    "vectors",
    "vectors-check",
    "test",
    "test-c",
    "cross",
    "rom",
    "smoke",
    "clean",
)

REQUIRED_PATHS = (
    "conftest.py",
    "tools/generate_vectors.py",
    "tools/pack_catalog.py",
    "tools/check_screenshot.py",
    "tests/",
    "tests/oracle.py",
    "tests/vectors/",
    "tests/c/",
    "tests/test_screenshot_checker.py",
    "src/sky/",
    "src/render/",
    "rom/",
    "data/",
    "docs/PLAN.md",
    "docs/ACCURACY.md",
)

REQUIRED_SECTIONS = (
    "## Commands",
    "## Running the ROM",
    "## stars.bin format",
    "## Layout",
    "## C API",
    "## Accuracy",
    "## Ignored effects",
)

SKY_SOURCE = ROOT / "src" / "sky" / "sky.h"
C_SUBSECTION_HEADING = "### The C port's worst error, per quantity"
ACCURACY_C_HEADING = "### The worst error the host C harness measures, per quantity"
DOUBLES_HEADING = "### The doubles used, one row per double declaration"
DOUBLES_LINK = "docs/ACCURACY.md#the-doubles-used-one-row-per-double-declaration"

# Entry points the C API section must name, and which `src/sky/sky.h` must declare, so
# the README cannot advertise an API the header does not have.
C_API_ENTRIES = (
    "sky_time_build",
    "skytime_jd_from_utc",
    "skytime_julian_centuries",
    "skytime_gmst_hours",
    "skytime_lst_hours",
    "sky_precession_matrix",
    "sky_precess",
    "sky_altaz_from_equatorial",
    "sky_observer_horizon_basis",
    "sky_sun_apparent_position",
    "sky_sun_altitude",
    "sky_moon_geocentric_position",
    "sky_moon_phase_name",
    "sky_heliocentric_state_vector",
    "sky_geocentric_state_vector",
    "sky_planet_geocentric_radec",
    "sky_planet_altaz",
    "sky_twilight_class",
    "sky_twilight_class_at",
)

C_API_RANGES = (
    "1900-01-01",
    "2050-01-01",
    "east-positive",
    "latitude_degrees",
    "longitude_degrees",
    "finite",
    "mercury",
    "venus",
    "mars",
    "jupiter",
    "saturn",
    "uranus",
    "neptune",
    "pluto",
)

REQUIRED_OMISSIONS = (
    "refraction",
    "nutation",
    "light time",
    "parallax",
    "DUT1 = 0.0",
    "Proper motion",
    "-0.8333",
    "float32",
    "double",
)

REQUIRED_SOURCES = ("Meeus", "Standish", "IAU 2006", "Circular 179", "DE421")

RUNNING_SECTION = "## Running the ROM"
STARS_BIN_SECTION = "## stars.bin format"
PACK_SOURCE = ROOT / "tools" / "pack_catalog.py"
STARFIELD_SOURCE = ROOT / "src" / "render" / "starfield.h"

PACK_CONST_RE = re.compile(r"^([A-Z][A-Z_]*) = (.+)$", re.MULTILINE)

# What the running section has to name, so a person can actually take the build to a
# console or an emulator from the README alone.  `make smoke` and its capture file are
# named here too: the screen gate is part of what the running section documents.
RUNNING_CLAIMS = (
    "make rom",
    "rom/rom.z64",
    "EverDrive 64",
    "ares",
    "stars.bin",
    "make smoke",
    "build/smoke.png",
)

# The `### Emulator smoke test` subsection: the prerequisites the gate shells out to, the
# named wait, the picture it checks, and the planned-vs-current line the PRD (US-7) asks
# for so reference-image comparison is not read as an existing gate.
SMOKE_SUBSECTION = "### Emulator smoke test"
SMOKE_CLAIMS = (
    "ares",
    "Xvfb",
    "ImageMagick",
    "xwininfo",
    "timeout",
    "SMOKE_WAIT_SECONDS",
    "build/smoke.png",
    "Planned, not current",
)

# What the format section has to state, per the data model
# docs/specs/N64P-3-prd.yaml records for stars.bin.
STARS_BIN_CLAIMS = (
    "N64P",
    "16-byte header",
    "ra_hours",
    "dec_degrees",
    "vmag",
    "bv",
    "0x7FC00000",
    "(vmag, hr)",
    "little-endian",
    "unused in part 1",
)

STARS_BIN_FIELDS = ("ra_hours", "dec_degrees", "vmag", "bv")

# The `### Frame time with the lines on and off (N64P-5)` subsection: the measured
# `LINES=1` / `LINES=0` frame costs.  Rows are copied from the ROM's own
# `stage: frame timing:` lines, so the gate reads them as numbers and re-derives the
# milliseconds the way rom/main.c does (TICKS_TO_MS: ticks / (TICKS_PER_SECOND / 1000)).
LINES_SUBSECTION = "### Frame time with the lines on and off (N64P-5)"
LINES_TABLE_HEADER = "| stage | lines on ticks | lines on ms | lines off ticks | lines off ms |"
MEASUREMENTS_PATH = ROOT / "docs" / "specs" / "N64P-9-measurements.md"
TICKS_PER_MS = 46875
BUDGET_60FPS = 781250
BUDGET_30FPS = 1562500
LINES_STAGES = ("cpu", "proj", "draw-queue", "rdp", "text", "total")


@pytest.fixture(scope="module")
def readme() -> str:
    return README_PATH.read_text(encoding="utf-8")


def _make_targets() -> set[str]:
    return set(MAKE_TARGET_RE.findall(MAKEFILE_PATH.read_text(encoding="utf-8")))


def _section(readme: str, heading: str) -> str:
    start = readme.index(heading)
    rest = readme[start + len(heading) :]
    end = rest.find("\n## ")
    return rest if end < 0 else rest[:end]


def _subsection(text: str, heading: str) -> str:
    """A `###` section: it ends at the next heading of either level."""
    start = text.index(heading)
    rest = text[start + len(heading) :]
    ends = [pos for pos in (rest.find("\n## "), rest.find("\n### ")) if pos >= 0]
    return rest if not ends else rest[: min(ends)]


def test_readme_documents_every_make_target(readme):
    targets = _make_targets()
    assert targets, "the Makefile exposes no target"
    for target in sorted(targets):
        assert f"make {target}" in readme, f"README does not document: make {target}"


def test_readme_expected_target_names_are_the_makefile_targets(readme):
    """The expected list carries the C gates, and the Makefile has exactly those."""
    assert "test-c" in EXPECTED_MAKE_TARGETS
    assert "cross" in EXPECTED_MAKE_TARGETS
    assert set(EXPECTED_MAKE_TARGETS) == _make_targets()


def test_readme_names_no_make_target_that_does_not_exist(readme):
    targets = _make_targets()
    for ref in README_MAKE_REF_RE.findall(readme):
        assert ref in targets, f"README documents a target the Makefile does not have: {ref}"


def test_readme_links_the_plan_and_the_accuracy_doc(readme):
    assert "docs/PLAN.md" in readme
    assert "docs/ACCURACY.md" in readme
    assert "[docs/ACCURACY.md](docs/ACCURACY.md)" in readme


def test_readme_has_the_sections_a_later_ticket_needs(readme):
    for heading in REQUIRED_SECTIONS:
        assert heading in readme, f"README has no {heading!r} section"


def test_readme_maps_every_model_module(readme):
    assert MODEL_MODULES, "src/skymodel has no modules"
    for name in MODEL_MODULES:
        assert f"src/skymodel/{name}" in readme, f"layout table misses src/skymodel/{name}"


def test_readme_maps_the_supporting_directories(readme):
    layout = _section(readme, "## Layout")
    for rel in REQUIRED_PATHS:
        assert rel in layout, f"layout table misses {rel}"


def _pack_constants() -> dict[str, str]:
    return dict(PACK_CONST_RE.findall(PACK_SOURCE.read_text(encoding="utf-8")))


def _test_prerequisites() -> str:
    """The prerequisite list of the Makefile's `test` target, as written."""
    makefile = MAKEFILE_PATH.read_text(encoding="utf-8")
    match = re.search(r"^test:[ \t]*(.*)$", makefile, re.MULTILINE)
    assert match, "the Makefile declares no test target"
    return match.group(1)


def test_readme_documents_running_the_rom(readme):
    """The ROM is documented on both sides: it builds, and its screen has an emulator gate."""
    running = _section(readme, RUNNING_SECTION)
    for phrase in RUNNING_CLAIMS:
        assert phrase in running, f"running section does not name {phrase!r}"
    smoke = _subsection(running, SMOKE_SUBSECTION)
    for phrase in SMOKE_CLAIMS:
        assert phrase in smoke, f"{SMOKE_SUBSECTION} does not name {phrase!r}"
    assert "deliberately separate from `make test`" in running
    assert "not a prerequisite of `test`" in running
    assert "smoke" not in _test_prerequisites(), "the Makefile made smoke a prerequisite of test"


def test_readme_no_longer_claims_that_no_emulator_runs_here(readme):
    """N64P-3 said the ROM screen was unverified here. N64P-4 made that untrue: the emulator
    gate `make smoke` boots this ROM in ares on this machine, so the running section states
    the gate instead of the absence, and the Makefile keeps it out of `test`."""
    running = _section(readme, RUNNING_SECTION).lower()
    for stale in ("no emulator", "not yet installed", "expected to fail on a black screen"):
        assert stale not in running, f"running section still claims {stale!r}"
    assert "make smoke" in running, "running section names no emulator gate"


def _bullet(text: str, prefix: str) -> str:
    """One `- ` bullet and its indented continuation lines, joined into one string."""
    lines = text.splitlines()
    start = next((i for i, line in enumerate(lines) if line.startswith(prefix)), None)
    assert start is not None, f"no {prefix!r} bullet"
    block = [lines[start]]
    for line in lines[start + 1 :]:
        if not line.strip() or line.startswith(("- ", "# ")):
            break
        block.append(line.strip())
    return " ".join(block)


def test_plan_doc_makes_the_emulator_gate_a_done_gate():
    """docs/PLAN.md is what a later ticket reads for its done-gate: ares is installed and
    driven by make smoke, every ROM-touching ticket has to pass make smoke, and the
    reference-image comparison the old Done-means line promised is recorded as planned."""
    plan = PLAN_PATH.read_text(encoding="utf-8")
    ares_rows = [line for line in plan.splitlines() if line.startswith("| ares |")]
    assert ares_rows, "docs/PLAN.md has no ares toolchain row"
    assert "not yet installed" not in ares_rows[0].lower(), "PLAN.md still calls ares uninstalled"
    assert "make smoke" in ares_rows[0], "PLAN.md's ares row names no smoke gate"
    done = _bullet(plan, "- Done means:")
    assert "make smoke" in done, "Done-means does not require make smoke"
    assert "matches a reference image" not in done
    assert "planned" in done.lower(), "Done-means does not mark reference images as planned"
    assert "make smoke" in _section(plan, "## Host-side gates inherited by every step")


def test_readme_documents_the_stars_bin_format(readme):
    fmt = _section(readme, STARS_BIN_SECTION)
    for phrase in STARS_BIN_CLAIMS:
        assert phrase in fmt, f"stars.bin format section does not state {phrase!r}"


def test_readme_stars_bin_numbers_are_the_packer_constants(readme):
    fmt = _section(readme, STARS_BIN_SECTION)
    constants = _pack_constants()
    assert constants["MAGIC"].strip("b\"'") in fmt
    assert f"version, `{constants['FORMAT_VERSION']}`" in fmt
    assert f"record size, `{constants['RECORD_SIZE']}`" in fmt
    assert f"{constants['HEADER_SIZE']}-byte header" in fmt
    assert f"`{constants['DEFAULT_LIMIT_MAG']}`" in fmt
    assert constants["BV_NAN_BITS"] in fmt


def test_readme_stars_bin_fields_are_the_rom_record_fields(readme):
    fmt = _section(readme, STARS_BIN_SECTION)
    struct_fields = re.findall(
        r"struct star_entry \{([^}]*)\}", STARFIELD_SOURCE.read_text(encoding="utf-8"), re.S
    )
    assert struct_fields, "src/render/starfield.h declares no struct star_entry"
    for field in STARS_BIN_FIELDS:
        assert field in fmt, f"format section names no {field}"
        assert field in struct_fields[0], f"struct star_entry has no {field} field"


def test_readme_maps_every_c_unit_and_harness(readme):
    layout = _section(readme, "## Layout")
    for path in sorted((ROOT / "src" / "sky").iterdir()):
        assert path.name in layout, f"layout table misses src/sky/{path.name}"
    for path in sorted((ROOT / "tests" / "c").iterdir()):
        assert path.name in layout, f"layout table misses tests/c/{path.name}"


def test_readme_documents_the_c_api_and_its_ranges(readme):
    api = _section(readme, "## C API")
    assert "src/sky/sky.h" in api
    for name in C_API_ENTRIES:
        assert name in api, f"C API section does not name {name}"
    for phrase in C_API_RANGES:
        assert phrase in api, f"C API section states no {phrase!r} range"


def test_readme_c_api_names_no_entry_point_the_header_lacks():
    header = SKY_SOURCE.read_text(encoding="utf-8")
    for name in C_API_ENTRIES:
        assert name in header, f"src/sky/sky.h declares no {name}"


def test_readme_links_the_doubles_used_table_instead_of_repeating_it(readme):
    accuracy = _section(readme, "## Accuracy")
    assert DOUBLES_LINK in accuracy, "Accuracy section does not link the doubles table"
    assert DOUBLES_HEADING in ACCURACY_PATH.read_text(encoding="utf-8")
    assert "| `src/sky/" not in accuracy, "Accuracy section duplicates the doubles table"


def test_readme_c_worst_errors_quote_the_measured_c_table(readme):
    measured = _subsection(ACCURACY_PATH.read_text(encoding="utf-8"), ACCURACY_C_HEADING)
    summary = _subsection(readme, C_SUBSECTION_HEADING)
    numbers = NUMBER_RE.findall(summary)
    assert len(numbers) >= 6, numbers
    missing = [n for n in numbers if n not in measured]
    assert not missing, f"C worst errors not in the ACCURACY.md C table: {missing}"


def test_readme_documents_a_single_file_pytest_invocation(readme):
    refs = PYTEST_REF_RE.findall(readme)
    assert refs, "README documents no single-file pytest invocation"
    files = [ref[0] for ref in refs]
    assert any("tests/test_" in f for f in files), files
    for rel, test_name in refs:
        assert (ROOT / rel).is_file(), f"README points at a missing file: {rel}"
        if test_name:
            source = (ROOT / rel).read_text(encoding="utf-8")
            assert f"def {test_name}(" in source, f"{rel} has no {test_name}"


def test_readme_accuracy_summary_quotes_measured_numbers_only(readme):
    measured = ACCURACY_PATH.read_text(encoding="utf-8")
    numbers = NUMBER_RE.findall(_section(readme, "## Accuracy"))
    assert len(numbers) >= 10, numbers
    missing = [n for n in numbers if n not in measured]
    assert not missing, f"numbers not recorded in docs/ACCURACY.md: {missing}"


def test_readme_tolerance_names_exist_in_the_tests(readme):
    sources = "\n".join(
        p.read_text(encoding="utf-8") for p in sorted((ROOT / "tests").glob("*.py"))
    )
    names = set(TOL_NAME_RE.findall(readme))
    assert names, "README quotes no tolerance constant"
    for name in sorted(names):
        assert name in sources, f"{name} is not a constant in any test file"


def test_readme_states_the_ignored_effects(readme):
    omissions = _section(readme, "## Ignored effects")
    for phrase in REQUIRED_OMISSIONS:
        assert phrase in omissions, f"ignored-effects section omits {phrase!r}"


def test_readme_states_the_formula_sources(readme):
    sources = _section(readme, "### Formula sources")
    for phrase in REQUIRED_SOURCES:
        assert phrase in sources, f"formula sources omit {phrase!r}"


def _lines_section(readme: str) -> str:
    """The body of the `### Frame time with the lines on and off (N64P-5)` heading itself.
    `_subsection` cannot be used here: README names that heading in prose before it is
    written, so the heading is anchored on its own line."""
    start = readme.index(f"\n{LINES_SUBSECTION}\n")
    rest = readme[start + len(LINES_SUBSECTION) + 2 :]
    ends = [pos for pos in (rest.find("\n## "), rest.find("\n### ")) if pos >= 0]
    return rest if not ends else rest[: min(ends)]


def _lines_tables(text: str) -> list[list[list[str]]]:
    """Each lines-on/lines-off stage table as its rows of stripped cells (the `**` of a
    bold total label stripped too), in the order the file prints them."""
    lines = text.splitlines()
    tables: list[list[list[str]]] = []
    index = 0
    while index < len(lines):
        if lines[index].strip() == LINES_TABLE_HEADER:
            rows: list[list[str]] = []
            index += 2
            while index < len(lines) and lines[index].startswith("|"):
                row_text = lines[index].strip("|")
                rows.append([cell.strip().strip("*").strip() for cell in row_text.split("|")])
                index += 1
            tables.append(rows)
        else:
            index += 1
    return tables


def _lines_totals(text: str) -> list[tuple[str, int, int]]:
    """Each lines-on/lines-off table's total row as (frame kind, on ticks, off ticks)."""
    totals: list[tuple[str, int, int]] = []
    for rows in _lines_tables(text):
        for row in rows:
            if row[0] == "total":
                totals.append(("total", int(row[1]), int(row[3])))
    return totals


def test_readme_reports_frame_time_with_the_lines_on_and_off(readme):
    """The measured LINES=1 / LINES=0 frame costs, in the N64P-9 stage format: each of
    the opening view, the frames whose view moved and the frames at rest after the pan
    carries its projection, draw-queue, RDP drain, text and total, with ticks and ms for
    the lines drawn and for the lines not drawn."""
    section = _lines_section(readme)
    tables = _lines_tables(section)
    assert len(tables) >= 3, (
        "README.md must carry a lines-on/lines-off stage table for the opening view, for "
        "the frames whose view moves and for the frames at rest after the simulated pan"
    )
    for phrase in ("SIMULATED_PAN_FRAMES=120 LINES=0", "make smoke"):
        assert phrase in section, f"the lines section does not name {phrase!r}"
    for rows in tables:
        names = [row[0] for row in rows]
        for stage in LINES_STAGES:
            assert any(stage in name for name in names), (
                f"a lines on/off stage table has no row naming the {stage} stage: {names}"
            )
        for row in rows:
            assert len(row) == 5, f"a lines on/off stage row is not stage/on/off: {row}"
            for ticks, ms in ((row[1], row[2]), (row[3], row[4])):
                assert int(ticks) >= 0 and int(ms) >= 0, f"a stage row has no numbers: {row}"
                assert int(ms) == int(ticks) // TICKS_PER_MS, (
                    f"{row}: {ms} ms is not {ticks} ticks through TICKS_TO_MS "
                    f"({int(ticks) // TICKS_PER_MS})"
                )


def test_readme_lines_on_total_costs_more_ticks_than_lines_off(readme):
    """The line stage is measured, not assumed: every reported frame kind costs more with
    the stick figures queued than without them, in both columns of the same table."""
    totals = _lines_totals(_lines_section(readme))
    assert len(totals) >= 3, totals
    for _kind, on_ticks, off_ticks in totals:
        assert on_ticks > off_ticks, (
            f"a frame kind is not more expensive with the lines on: {on_ticks} vs {off_ticks}"
        )


def test_readme_compares_the_lines_on_total_with_the_60fps_budget(readme):
    """The bead's comparison, in numbers and in plain words: the lines-on totals are read
    against TICKS_PER_SECOND / 60 = 781250 ticks (16.7 ms), any overrun is named with its
    size, and the 30 fps fallback is stated for the frames past 60 fps."""
    section = _lines_section(readme)
    assert "TICKS_PER_SECOND" in section, "the lines section names no tick budget"
    for figure in ("781,250", "1,562,500", "16.7 ms"):
        assert figure in section, f"the lines section states no {figure!r}"
    totals = _lines_totals(section)
    under = [on for _kind, on, _off in totals if on < BUDGET_60FPS]
    over = [on for _kind, on, _off in totals if on > BUDGET_60FPS]
    assert under, "no lines-on frame kind is reported against the 781250-tick budget as under"
    assert over, "no lines-on frame kind is reported against the 781250-tick budget as over"
    assert "**over**" in section, "the lines section hides an overrun instead of stating it"
    for ticks in over:
        overrun = str(ticks - BUDGET_60FPS)
        assert overrun in section.replace(",", ""), (
            f"the section never states the {ticks}-tick frame's {overrun}-tick overrun"
        )
        if ticks > BUDGET_30FPS:
            fallback = str(ticks - BUDGET_30FPS)
            assert fallback in section.replace(",", ""), (
                f"the {ticks}-tick frame is past the 1562500-tick 30 fps fallback and the "
                f"section never states its {fallback}-tick overrun of that fallback"
            )
    assert "limiting stage" in section.lower(), "the lines section names no limiting stage"
    assert "projection" in section.lower(), "the lines section does not name the stage it blames"


def test_readme_lines_rows_are_mirrored_in_the_measurements_file(readme):
    """README says these tables are copies of docs/specs/N64P-9-measurements.md, so the
    rows have to be there row for row: the raw log evidence sits in that file, not here."""
    rows = [row for table in _lines_tables(_lines_section(readme)) for row in table]
    assert rows, "README carries no lines on/off stage row"
    spec_rows = [row for table in _lines_tables(MEASUREMENTS_PATH.read_text(encoding="utf-8"))
                 for row in table]
    assert spec_rows, f"{MEASUREMENTS_PATH} carries no lines on/off stage row"
    missing = [row for row in rows if row not in spec_rows]
    assert not missing, f"README lines rows not in the measurements file: {missing}"
