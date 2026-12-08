"""Checks for README.md: commands, layout map, accuracy link, documented omissions.

The README is the entry point later tickets (the C port in particular) read, so the
things it promises are asserted here rather than eyeballed: every `make` target it names
exists in the Makefile, every target the Makefile has (the `test-c` and `cross` C gates
included) is named, every module under `src/skymodel/` and every unit under `src/sky/`
appears in the layout table with the `tests/c/` harnesses, the `## Running the ROM` section
documents the console side on both gates — `make rom` for the build and the `### Emulator
smoke test` gate `make smoke` for the screen, with its prerequisites, its fixed wait, its
deliberate separation from `make test` and the four scenes' committed references, tolerance
and diff image — and no longer claims that the ROM is unchecked here,
the `## stars.bin format` section exists and carries the loader paths and the format numbers
`tools/pack_catalog.py` and `struct star_entry` actually use, the C API section names entry
points `src/sky/sky.h` actually declares and states the ranges it binds, and every number
in its Accuracy summary is a number docs/ACCURACY.md records as measured.
"""

import math
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
README_PATH = ROOT / "README.md"
MAKEFILE_PATH = ROOT / "Makefile"
ACCURACY_PATH = ROOT / "docs" / "ACCURACY.md"
PLAN_PATH = ROOT / "docs" / "PLAN.md"

# test_readme_star_section_names_the_blank_bv_records_the_packer_makes re-runs the packer
# over data/bsc5.dat.gz, so tools/ is importable here the way tests/test_catalog_pack.py
# makes it importable there (src/ already comes from conftest.py).
if str(ROOT / "tools") not in sys.path:
    sys.path.insert(0, str(ROOT / "tools"))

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
# named wait, the picture it checks, and the N64P-17 reference-comparison phrases — the
# committed reference directory, the pixel-budget tolerance ceiling and the diff image a
# failing scene keeps — so the rewritten subsection cannot drop the current gate's claims.
SMOKE_SUBSECTION = "### Emulator smoke test"
SMOKE_CLAIMS = (
    "ares",
    "Xvfb",
    "ImageMagick",
    "xwininfo",
    "timeout",
    "SMOKE_WAIT_SECONDS",
    "build/smoke.png",
    "tests/references",
    "SMOKE_MAX_DIFF_PIXELS",
    "diff image",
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
    driven by make smoke, any change under rom/ or src/render/ has to pass make smoke, and
    the reference comparison the gate now runs is stated as current, not planned."""
    plan = PLAN_PATH.read_text(encoding="utf-8")
    ares_rows = [line for line in plan.splitlines() if line.startswith("| ares |")]
    assert ares_rows, "docs/PLAN.md has no ares toolchain row"
    assert "not yet installed" not in ares_rows[0].lower(), "PLAN.md still calls ares uninstalled"
    assert "make smoke" in ares_rows[0], "PLAN.md's ares row names no smoke gate"
    done = _bullet(plan, "- Done means:")
    assert "make smoke" in done, "Done-means does not require make smoke"
    assert "rom/" in done and "src/render/" in done, (
        "Done-means does not name rom/ and src/render/ as the changes that require the gate"
    )
    assert "tests/references" in done, (
        "Done-means does not name the committed references the gate compares against"
    )
    assert "planned" not in done.lower(), (
        "Done-means still marks the reference comparison as a planned addition"
    )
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


# The `## Star colour and star shapes (N64P-10)` section (N64P-10): the mapping the render
# layer implements, its sources, its boost, the disc shapes the ROM draws, and the ticks and
# hue counts `make smoke` measures with them on.  Every number here is re-read from a source
# file or from a table in README and re-derived, so the section cannot state a constant the
# code does not have or a measurement its own table contradicts.
STAR_SECTION = "## Star colour and star shapes (N64P-10)"
STAR_MAPPING_SUBSECTION = "### The B-V to RGB mapping and its sources"
STAR_BOOST_SUBSECTION = "### The saturation boost"
STAR_DISC_SUBSECTION = "### The disc primitive and its per-size strips"
STAR_MEASURED_SUBSECTION = "### Measured ticks and hue counts (N64P-10)"
STAR_TICKS_TABLE_HEADER = (
    "| frame kind | lines measured | total_ticks min .. max | median | "
    "60 fps (781,250) | 30 fps (1,562,500) |"
)
STAR_HUE_TABLE_HEADER = "| run | lit pixels outside the text box | blue-white | orange-red |"
STAR_DISC_TABLE_HEADER = (
    "| disc diameter | rows (`row_count`) | strip widths, top row down (`row_width`) |"
)
STAR_AT_REST_ROWS = ("opening view at rest", "at rest again after the simulated pan")
STAR_MOVING_ROW = "view moving, projection rebuilt"
STARFIELD_SOURCE_PATH = ROOT / "src" / "render" / "starfield.c"
STARFIELD_HEADER_PATH = ROOT / "src" / "render" / "starfield.h"
ROM_MAIN_PATH = ROOT / "rom" / "main.c"
CHECKER_PATH = ROOT / "tools" / "check_screenshot.py"
HUE_CALIBRATION_PATH = ROOT / "tests" / "test_screenshot_checker.py"
# The mapping README names, and the two it must name as its published sources.
STAR_MAPPING_FUNCTIONS = ("starfield_bv_to_rgb", "draw_precompute", "draw_stars")
STAR_MAPPING_SOURCES = ("Ballesteros 2012", "Helland 2012")
# The float32 defines README quotes a value for, and the README phrase that has to carry it.
STAR_FLOAT_DEFINES = (
    "STARFIELD_BV_MIN",
    "STARFIELD_BV_MAX",
    "STARFIELD_BV_TEMP_SCALE",
    "STARFIELD_BV_TEMP_FACTOR",
    "STARFIELD_BV_TEMP_OFFSET_NEAR",
    "STARFIELD_BV_TEMP_OFFSET_FAR",
    "STARFIELD_BV_TEMP_UNITS",
    "STARFIELD_HELLAND_SPLIT",
    "STARFIELD_HELLAND_BLUE_ZERO",
    "STARFIELD_SIZE_MIN",
    "STARFIELD_SIZE_MAX",
    "STARFIELD_CHROMA_BOOST",
    "STARFIELD_CHROMA_BOOST_MIN",
    "STARFIELD_CHROMA_BOOST_MAX",
    "STARFIELD_REC601_LUMA_RED",
    "STARFIELD_REC601_LUMA_GREEN",
    "STARFIELD_REC601_LUMA_BLUE",
)
REC601_WEIGHT_NAMES = ("STARFIELD_REC601_LUMA_RED", "STARFIELD_REC601_LUMA_GREEN",
                       "STARFIELD_REC601_LUMA_BLUE")
# A "Surname YYYY" source citation, the way README names a published source.
CITED_SOURCE_RE = re.compile(r"\b([A-Z][A-Za-z']+) ((?:19|20)[0-9]{2})\b")


def _source(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _float_define(source: str, name: str) -> float:
    match = re.search(rf"#define {name} \(?(-?[0-9.]+)f\)?", source)
    assert match, f"{name} is not a float32 #define in the source"
    return float(match.group(1))


def _int_define(source: str, name: str) -> int:
    match = re.search(rf"#define {name} \(?(-?[0-9]+)\)?", source)
    assert match, f"{name} is not an integer #define in the source"
    return int(match.group(1))


def _module_constant(source: str, name: str) -> int:
    match = re.search(rf"^{name} = (-?[0-9]+)$", source, re.MULTILINE)
    assert match, f"{name} is not a module constant in the source"
    return int(match.group(1))


def _int(text: str) -> int:
    return int(text.replace(",", "").strip())


def _leading_int(text: str) -> int:
    match = re.match(r"\s*([\d,]+)", text)
    assert match, f"{text!r} names no number"
    return int(match.group(1))


def _star_section(readme: str) -> str:
    """The body of the star section, anchored on its own heading line: README names the
    heading in prose before it is written, so `_section` would find that mention instead."""
    start = readme.index(f"\n{STAR_SECTION}\n")
    rest = readme[start + len(STAR_SECTION) + 2 :]
    end = rest.find("\n## ")
    return rest if end < 0 else rest[:end]


def _star_subsection(readme: str, heading: str) -> str:
    return _subsection(_star_section(readme), heading)


def _star_tables(text: str, header: str) -> list[list[list[str]]]:
    """Tables with this exact header row, as rows of stripped cells (`**` stripped too)."""
    lines = text.splitlines()
    tables: list[list[list[str]]] = []
    index = 0
    while index < len(lines):
        if lines[index].strip() == header:
            rows: list[list[str]] = []
            index += 2
            while index < len(lines) and lines[index].startswith("|"):
                rows.append([cell.strip().strip("*").strip()
                             for cell in lines[index].strip().strip("|").split("|")])
                index += 1
            tables.append(rows)
        else:
            index += 1
    return tables


def _star_ticks_rows(readme: str) -> list[dict[str, object]]:
    """Each measured-ticks row as its frame kind, min/median/max ticks and budget verdicts."""
    rows: list[dict[str, object]] = []
    for table in _star_tables(_subsection(_star_section(readme), STAR_MEASURED_SUBSECTION),
                              STAR_TICKS_TABLE_HEADER):
        for row in table:
            assert len(row) == 6, f"a measured-ticks row is not 6 cells: {row}"
            kind = row[0].lower()
            low, high = row[2].split("..")
            median_match = re.search(r"([\d,]+) \((\d+) ms\)", row[3])
            assert median_match, f"a measured-ticks median is not 'ticks (n ms)': {row[3]}"
            rows.append({
                "kind": kind,
                "lines": _int(row[1]),
                "min": _int(low),
                "max": _int(high),
                "median": _int(median_match.group(1)),
                "median_ms": int(median_match.group(2)),
                "at_60fps": row[4],
                "at_30fps": row[5],
            })
    assert rows, "README carries no measured-ticks row"
    return rows


def _star_hue_rows(readme: str) -> list[dict[str, object]]:
    """Each hue-count row as its run name, lit-pixel count and the two colour counts."""
    rows: list[dict[str, object]] = []
    for table in _star_tables(_subsection(_star_section(readme), STAR_MEASURED_SUBSECTION),
                              STAR_HUE_TABLE_HEADER):
        for row in table:
            assert len(row) == 4, f"a hue-count row is not 4 cells: {row}"
            lit_match = re.match(r"([\d,]+)", row[1])
            assert lit_match, f"a hue-count row names no lit-pixel count: {row[1]}"
            rows.append({
                "run": row[0],
                "lit": _int(lit_match.group(1)),
                "blue_white": _int(row[2]),
                "orange_red": _int(row[3]),
            })
    assert rows, "README carries no hue-count row"
    return rows


def _rom_disc_rows() -> list[tuple[int, int, tuple[int, ...]]]:
    """`g_star_disc_geometry` in rom/main.c as (diameter, row_count, strip widths)."""
    source = _source(ROM_MAIN_PATH)
    start = source.index("g_star_disc_geometry[")
    end = source.index("\n};", start)
    rows = re.findall(r"\{\s*(\d+),\s*(\d+),\s*\{([^}]*)\}\s*\}", source[start:end])
    assert rows, "rom/main.c declares no g_star_disc_geometry entry"
    return [(int(diameter), int(row_count),
             tuple(int(width) for width in widths.split(",") if width.strip()))
            for diameter, row_count, widths in rows]


def _states_define(text: str, name: str, literal: str) -> None:
    """The text names this #define with the literal the source writes for it."""
    pattern = rf"{name}`?\s*\(?{re.escape(literal)}"
    assert re.search(pattern, text), (
        f"README never names {name} with the value src/render/starfield.c gives it ({literal})"
    )


def test_readme_documents_the_star_colour_mapping_and_its_sources(readme):
    """The bead's first requirement: README names the mapping the render layer implements
    (the function, the stage that calls it and the stage that draws with it) and cites both
    published sources by name and year, so a reader can find where a colour comes from."""
    section = _star_section(readme)
    for name in STAR_MAPPING_FUNCTIONS:
        assert name in section, f"the star section does not name {name!r}"
    for source_name in STAR_MAPPING_SOURCES:
        assert source_name in section, f"the star section does not cite {source_name!r}"
    mapping = _subsection(section, STAR_MAPPING_SUBSECTION)
    assert "B-V" in mapping, "the mapping subsection never names the B-V index"
    assert "kelvin" in mapping.lower(), "the mapping subsection does not name the temperature step"
    assert "RGB" in mapping or "red, green and blue" in mapping, (
        "the mapping subsection does not name the RGB output"
    )
    for name in ("STARFIELD_BV_TEMP_SCALE", "STARFIELD_BV_TEMP_FACTOR",
                 "STARFIELD_BV_TEMP_OFFSET_NEAR", "STARFIELD_BV_TEMP_OFFSET_FAR",
                 "STARFIELD_BV_TEMP_UNITS", "STARFIELD_HELLAND_SPLIT",
                 "STARFIELD_HELLAND_BLUE_ZERO", "STARFIELD_BV_MIN", "STARFIELD_BV_MAX"):
        _states_define(mapping, name, f"{_float_define(_source(STARFIELD_SOURCE_PATH), name)}f")
    assert "accuracy" in mapping.lower(), "the mapping subsection says nothing about its accuracy"
    assert "fit" in mapping.lower(), "the mapping subsection does not say these are fits"


def _cited_sources(text: str) -> list[str]:
    """Every "Surname YYYY" citation the text makes: the way README names a published source."""
    return [f"{match[1]} {match[2]}" for match in CITED_SOURCE_RE.finditer(text)]


def test_readme_names_what_it_changed_and_what_it_kept_from_the_prd(readme):
    """The PRD's EPIC-2 Decisions name another mapping and a mean-neutral boost; the code
    uses neither.  README has to say so, and has to name the acceptance criteria the
    existing host gates still hold, instead of pretending the decisions were followed."""
    mapping = _subsection(_star_section(readme), STAR_MAPPING_SUBSECTION)
    assert "docs/specs/N64P-10-prd.yaml" in mapping, "the PRD departure cites no PRD"
    assert "Decision" in mapping, "the departure from the PRD's Decision is not named as one"
    assert "byte-identical" in mapping, (
        "the departure does not say why the spec copy still carries the wording README drops"
    )
    assert "mean" in mapping, "the mean-vs-luma departure from the PRD is not stated"
    assert "tests/test_render_starfield_c.py" in mapping and "tests/c/render_main.c" in mapping, (
        "the PRD's acceptance criteria are stated without naming the gates that hold them"
    )


def test_readme_cites_only_sources_the_render_layer_itself_names(readme):
    """docs/reviews/N64P-10-final-review.md finding 1 was rejected because the cubic base the
    PRD's Decision names has no published source to take coefficients from: a mapping this
    project fitted by hand is not a citation.  So every source the mapping subsection names
    has to be one src/render/starfield.c names in its own documentation, which is what makes
    the shipped mapping's coefficients traceable instead of invented."""
    mapping = _subsection(_star_section(readme), STAR_MAPPING_SUBSECTION)
    source = _source(STARFIELD_SOURCE_PATH)
    cited = _cited_sources(mapping)
    assert sorted(set(cited)) == sorted(STAR_MAPPING_SOURCES), (
        f"the mapping subsection cites {sorted(set(cited))}, expected exactly"
        f" {sorted(STAR_MAPPING_SOURCES)}"
    )
    for name in cited:
        assert name in source, (
            f"README names {name!r} as a source of the shipped mapping, but"
            f" src/render/starfield.c never cites it"
        )


def test_readme_star_boost_limits_and_luma_weights_are_the_render_layers(readme):
    """The boost and the weights README quotes are read out of src/render/starfield.c: the
    section cannot advertise a boost the code does not apply, limits the code does not
    assert, or weights that do not sum to 1 (the property the luma-neutral claim rests on)."""
    boost = _subsection(_star_section(readme), STAR_BOOST_SUBSECTION)
    source = _source(STARFIELD_SOURCE_PATH)
    values = {name: _float_define(source, name) for name in (
        "STARFIELD_CHROMA_BOOST", "STARFIELD_CHROMA_BOOST_MIN", "STARFIELD_CHROMA_BOOST_MAX",
        *REC601_WEIGHT_NAMES)}
    for name, literal in values.items():
        _states_define(boost, name, f"{literal}f")
    assert (values["STARFIELD_CHROMA_BOOST_MIN"] <= values["STARFIELD_CHROMA_BOOST"]
            <= values["STARFIELD_CHROMA_BOOST_MAX"]), (
        "src/render/starfield.c applies a boost outside the limits it names"
    )
    weights = sum(values[name] for name in REC601_WEIGHT_NAMES)
    assert abs(weights - 1.0) < 1e-6, f"the Rec. 601 weights sum to {weights}, not 1"
    for phrase in ("clamped", "luma"):
        assert phrase in boost.lower(), f"the boost section does not mention {phrase!r}"
    assert "255" in boost, "the boost section does not state the channel bound"


def test_readme_star_disc_shapes_are_the_rom_disc_table(readme):
    """Every row of `g_star_disc_geometry` is in README's table with the same diameter, row
    count and strip widths, and the shape constants the lookup uses are named with their
    source values: a reader who copies the table gets the shape the RDP draws."""
    disc = _subsection(_star_section(readme), STAR_DISC_SUBSECTION)
    source = _source(ROM_MAIN_PATH)
    rom_rows = _rom_disc_rows()
    table = _star_tables(disc, STAR_DISC_TABLE_HEADER)
    assert len(table) == 1, f"README carries {len(table)} disc-shape tables, expected one"
    rows = table[0]
    assert len(rows) == len(rom_rows), (
        f"README has {len(rows)} disc rows for {len(rom_rows)} g_star_disc_geometry entries"
    )
    for (diameter, row_count, widths), row in zip(rom_rows, rows, strict=True):
        assert _leading_int(row[0]) == diameter, f"disc row {row} is not the {diameter} px one"
        assert _leading_int(row[1]) == row_count, f"disc row {row} states the wrong row count"
        stated = tuple(int(cell) for cell in row[2].split(","))
        assert stated == widths[:row_count], (
            f"README disc row {row} states {stated}, the ROM draws {widths[:row_count]}"
        )
        assert all(width == 0 for width in widths[row_count:]), (
            f"the {diameter} px entry has a non-zero tail {widths[row_count:]}"
        )
        assert len(stated) == row_count, (
            f"the {diameter} px entry has {len(stated)} widths for {row_count} rows"
        )
        assert sum(stated) <= diameter * row_count, f"the {diameter} px entry overflow its box"
        assert max(stated) == diameter, f"the {diameter} px entry never reaches its diameter"
    assert _float_define(source, "STARS_DISC_MIN_SIZE") == 2.0
    assert _int_define(source, "STARS_DISC_ROW_HEIGHT") == 1
    for name, literal in (("STARS_DISC_MIN_SIZE", "2.0f"), ("STARS_DISC_DIAMETER_MIN", "3"),
                          ("STARS_DISC_DIAMETER_MAX", "5"), ("STARS_DISC_ROW_HEIGHT", "1")):
        _states_define(disc, name, literal)
    minimum = _int_define(source, "STARS_DISC_DIAMETER_MIN")
    maximum = _int_define(source, "STARS_DISC_DIAMETER_MAX")
    assert _int_define(source, "STARS_DISC_MAX_ROWS") == maximum
    assert f"`STARS_DISC_DIAMETERS` ({maximum - minimum + 1})" in disc, (
        "README does not state how many diameters the ROM table covers"
    )
    assert [row[0] for row in rom_rows] == sorted(range(minimum, maximum + 1)), (
        "g_star_disc_geometry does not cover its declared diameter range"
    )


def test_readme_star_disc_reach_is_the_size_cap_the_render_layer_has(readme):
    """The PRD asks README to record which disc sizes are actually reachable.  They follow
    from STARFIELD_SIZE_MAX and the ceil-and-clamp of `disc_geometry_for_size`, so the reach
    README states is computed here and compared, and the stage-line count it quotes has to
    be the same count."""
    disc = _subsection(_star_section(readme), STAR_DISC_SUBSECTION)
    size_max = _float_define(_source(STARFIELD_SOURCE_PATH), "STARFIELD_SIZE_MAX")
    size_min = _float_define(_source(STARFIELD_SOURCE_PATH), "STARFIELD_SIZE_MIN")
    min_size = _float_define(_source(ROM_MAIN_PATH), "STARS_DISC_MIN_SIZE")
    diameters = _rom_disc_rows()
    low = _int_define(_source(ROM_MAIN_PATH), "STARS_DISC_DIAMETER_MIN")
    high = _int_define(_source(ROM_MAIN_PATH), "STARS_DISC_DIAMETER_MAX")
    reachable = sorted({
        min(max(math.ceil(size), low), high)
        for size in (size_min, size_max)
        if size > min_size
    })
    assert reachable, "no disc size is reachable at this STARFIELD_SIZE_MAX"
    assert reachable == [3], f"the reachable disc diameters are {reachable}, not the 3 px row"
    assert f"{reachable[0]} px row" in disc, "README does not name the disc row that is reached"
    stage_match = re.search(r"disc_stars=(\d+)\s+disc_diameters=(\d+)", " ".join(disc.split()))
    assert stage_match, "README quotes no `stage: disc geometry:` counts"
    assert int(stage_match.group(2)) == len(reachable), (
        f"README quotes disc_diameters={stage_match.group(2)} for {len(reachable)} diameters"
    )
    unreachable = [diameter for diameter, _rows, _widths in diameters if diameter not in reachable]
    assert unreachable, "every declared disc size is reachable, so the cap claim is stale"
    assert "headroom" in disc or "never reached" in disc, (
        "README states unreachable disc sizes without saying they are headroom"
    )
    assert "rdpq_fill_rectangle" in disc, "the disc section does not name the primitive it stacks"


def test_readme_star_tick_table_is_measured_and_within_its_own_budgets(readme):
    """The at-rest rows of the measured-ticks table: min <= median <= max, the ms beside each
    median is that many ticks through TICKS_TO_MS, and every at-rest total -- the worst line
    of the run, not just the median -- sits under the 781250-tick 60 fps budget the row is
    judged against, with the headroom README claims stated in the section."""
    section = _subsection(_star_section(readme), STAR_MEASURED_SUBSECTION)
    rows = _star_ticks_rows(readme)
    at_rest = [row for row in rows if any(kind in str(row["kind"]) for kind in STAR_AT_REST_ROWS)]
    assert len(at_rest) >= 2, f"no at-rest tick row pair: {[row['kind'] for row in rows]}"
    for phrase in ("781,250", "1,562,500", "stage: frame timing:"):
        assert phrase in section, f"the measured-ticks section does not name {phrase!r}"
    for row in at_rest:
        assert row["min"] <= row["median"] <= row["max"], f"the ticks do not order: {row}"
        assert row["lines"] > 0, f"a tick row measures no timing lines: {row}"
        assert row["median_ms"] == row["median"] // TICKS_PER_MS, (
            f"{row['kind']}: {row['median_ms']} ms is not {row['median']} ticks through TICKS_TO_MS"
        )
        verdicts = (row["at_60fps"], row["at_30fps"])
        assert verdicts == ("under", "under"), f"an at-rest row is over: {verdicts}"
        assert row["max"] < BUDGET_60FPS, f"an at-rest run's worst line passes 781250 ticks: {row}"
        for figure in (str(BUDGET_60FPS - row["median"]), str(BUDGET_60FPS - row["max"])):
            assert figure in section.replace(",", ""), (
                f"{row['kind']}: the section never states the {figure}-tick headroom it implies"
            )


def test_readme_star_tick_overrun_is_stated_not_hidden(readme):
    """The moving frame is the frame the PRD says this ticket reports rather than fixes: its
    median is past both budgets, its rows say so, and both overrun sizes are stated in the
    section rather than rounded away."""
    section = _subsection(_star_section(readme), STAR_MEASURED_SUBSECTION)
    rows = _star_ticks_rows(readme)
    moving = [row for row in rows if STAR_MOVING_ROW in str(row["kind"])]
    assert moving, f"no row for the frame whose view moves: {[row['kind'] for row in rows]}"
    assert "**over**" in section, "the section hides the moving-frame overrun"
    for row in moving:
        assert row["min"] <= row["median"] <= row["max"], f"the ticks do not order: {row}"
        verdicts = (row["at_60fps"], row["at_30fps"])
        assert verdicts == ("over", "over"), f"a moving row hides its cost: {verdicts}"
        assert row["median"] > BUDGET_30FPS, f"the moving median is not past both budgets: {row}"
        for budget, name in ((BUDGET_60FPS, "60 fps budget"), (BUDGET_30FPS, "30 fps budget")):
            overrun = str(row["median"] - budget)
            assert overrun in section.replace(",", ""), (
                f"the section never states the moving frame's {overrun}-tick overrun of the {name}"
            )
        assert "proj" in section, "the moving frame is reported without the stage that costs it"


def test_readme_star_ticks_are_read_against_the_lines_on_baseline(readme):
    """The bead asks what the tint and the discs cost.  README answers with the opening-view
    median of this section against the lines-on opening median docs/specs/N64P-9-measurements.md
    records at HEAD 1f1436b, so the delta it states has to be that subtraction and both
    numbers have to be in the section."""
    section = _subsection(_star_section(readme), STAR_MEASURED_SUBSECTION)
    opening = next(row for row in _star_ticks_rows(readme)
                   if STAR_AT_REST_ROWS[0] in str(row["kind"]))
    baseline_rows = [row for row in _lines_tables(_source(MEASUREMENTS_PATH))[0]
                     if row[0] == "total"]
    assert baseline_rows, f"{MEASUREMENTS_PATH} carries no opening-view total row"
    baseline = int(baseline_rows[0][1])
    delta = int(opening["median"]) - baseline
    assert str(baseline).replace(",", "") in section.replace(",", ""), (
        f"the star section omits the {baseline}-tick lines-on opening baseline it compares to"
    )
    assert str(delta).replace(",", "") in section.replace(",", ""), (
        f"the star section never states the +{delta}-tick cost its median implies"
    )
    assert delta > 0, f"the tint and discs are no measured cost: {opening['median']} vs {baseline}"
    assert "draw" in section.lower(), "the section names no stage the added cost lands in"


def test_readme_star_hue_counts_clear_the_screenshot_checker_minima(readme):
    """The hue counts README reports are the same measurement `make smoke` gates on: the
    margins and gate minima it quotes are read from tools/check_screenshot.py, its at-rest
    counts are the calibration tests/test_screenshot_checker.py records, and every count is
    inside the lit-pixel count of the same row."""
    section = _subsection(_star_section(readme), STAR_MEASURED_SUBSECTION)
    checker = _source(CHECKER_PATH)
    margins = {name: _module_constant(checker, name) for name in (
        "BLUEWHITE_BLUE_OVER_RED_MARGIN", "ORANGERED_RED_OVER_BLUE_MARGIN",
        "MIN_BLUEWHITE_PIXELS", "MIN_ORANGERED_PIXELS")}
    for name, value in margins.items():
        _states_define(section, name, str(value))
    calibration = _source(HUE_CALIBRATION_PATH)
    calib_blue = _module_constant(calibration, "SMOKE_BLUEWHITE_PIXELS")
    calib_red = _module_constant(calibration, "SMOKE_ORANGERED_PIXELS")
    rows = _star_hue_rows(readme)
    assert len(rows) >= 2, "README reports hue counts for fewer than the two smoke runs"
    assert "`make smoke`" in section and "SIMULATED_PAN_FRAMES=120" in section, (
        "the hue-count rows do not name the two runs they come from"
    )
    for row in rows:
        assert row["blue_white"] >= margins["MIN_BLUEWHITE_PIXELS"], (
            f"blue-white {row['blue_white']} is under the checker minimum"
        )
        assert row["orange_red"] >= margins["MIN_ORANGERED_PIXELS"], (
            f"orange-red {row['orange_red']} is under the checker minimum"
        )
        lit, hues = row["lit"], row["blue_white"] + row["orange_red"]
        assert lit > hues, f"the hue counts {hues} exceed the {lit} lit pixels"
    assert (int(rows[0]["blue_white"]), int(rows[0]["orange_red"])) == (calib_blue, calib_red), (
        f"the at-rest hue counts {rows[0]} are not the calibrated "
        f"{calib_blue}+{calib_red} tests/test_screenshot_checker.py records"
    )
    assert "text box" in section, "the hue counts do not say which pixels are counted"


def test_readme_star_section_names_the_blank_bv_records_the_packer_makes(readme):
    """The untinted-star count README states is the packer's own census over the shipped
    catalog, not a number carried from a run log: it is recomputed here and compared."""
    import pack_catalog as pack
    from skymodel import catalog

    section = _star_section(readme)
    records = catalog.read_catalog(ROOT / "data" / "bsc5.dat.gz").records
    packed = pack.pack_catalog(records, limit_mag=pack.DEFAULT_LIMIT_MAG)
    unpacked = pack.unpack_catalog(packed)
    blank = sum(1 for star in unpacked if star.bv is None)
    flat = section.replace(",", "")
    assert f"{blank} of the {len(unpacked)}" in flat or f"{blank} packed records" in flat, (
        f"README does not state the {blank} blank-B-V records of the {len(unpacked)} packed ones"
    )
    assert str(len(unpacked)) in flat, (
        f"README never names the {len(unpacked)} packed records it counts blanks out of"
    )


def test_readme_no_longer_claims_that_the_rom_leaves_bv_unused(readme):
    """The part 1 claims have to become history rather than stay present tense: the sentence
    that said no part of the star field reads B-V is gone, the stars.bin bullet says what part
    1 packed and names the ticket that reads it, and the section that reads it exists."""
    assert "not consulted by any of that in part 1" not in readme
    assert "no part of the current star field reads it" not in readme
    assert "B-V was packed and unused in part 1" in readme, (
        "the stars.bin bullet no longer says what part 1 packed and who reads it now"
    )
    assert "unused in part 1" in readme, "the part 1 phrase the packer gate relies on is gone"
    assert STAR_SECTION in readme
    mapping = _subsection(_star_section(readme), STAR_MAPPING_SUBSECTION)
    assert "NaN" in mapping, "the untinted-sentinel rule is not stated where the mapping is"


# The N64P-7 README additions: the time-source rules, the UTC-offset build knob, the
# Start / Z / A controls and the measured smoke shift the time-source readout causes.
# The names and numbers the sections quote are re-read from the sources they come from —
# rom/Makefile's knob default, rom/main.c's branches, tools/check_screenshot.py's
# thresholds and the N64P-6 baseline table README itself carries — so the record cannot
# drift from the build and the gates it describes.
N64P7_SUBSECTION = "### Time source, controls and the UTC offset knob (N64P-7)"
N64P7_SMOKE_SUBSECTION = "### Smoke picture with the time readout (N64P-7)"
N64P6_SMOKE_SUBSECTION = "### Smoke picture with the bodies and labels (N64P-6)"
PICTURE_TABLE_HEADER = (
    "| build | lit pixels outside the text box | blue-white | orange-red | "
    "non-black fraction | max luma |"
)
ROM_MAKEFILE_PATH = ROOT / "rom" / "Makefile"


def _anchored_subsection(readme: str, heading: str) -> str:
    """A `###` section of the running section, anchored on its own heading line: README
    names the N64P-6 and N64P-7 headings in prose before or after they are written, so a
    plain `_subsection` would find the mention instead of the section."""
    start = readme.index(f"\n{heading}\n")
    rest = readme[start + len(heading) + 2 :]
    ends = [pos for pos in (rest.find("\n## "), rest.find("\n### ")) if pos >= 0]
    return rest if not ends else rest[: min(ends)]


def _picture_rows(text: str) -> list[dict[str, object]]:
    """Rows of the N64P-6 / N64P-7 smoke-picture tables: the build label, the lit-pixel
    counts outside and inside the text box, the two hue counts, the non-black fraction
    and the max luma, the way the checker's own PASS line reports them."""
    rows: list[dict[str, object]] = []
    for table in _star_tables(text, PICTURE_TABLE_HEADER):
        for row in table:
            assert len(row) == 6, f"a picture row is not 6 cells: {row}"
            lit_match = re.match(r"([\d,]+) \(([\d,]+) lit inside the box\)", row[1])
            assert lit_match, f"a picture row names no lit-pixel counts: {row[1]}"
            rows.append({
                "build": row[0],
                "lit": _int(lit_match.group(1)),
                "lit_in_box": _int(lit_match.group(2)),
                "blue_white": _int(row[2]),
                "orange_red": _int(row[3]),
                "nonblack": float(row[4]),
                "max_luma": _int(row[5]),
            })
    return rows


def _float_module_constant(source: str, name: str) -> float:
    match = re.search(rf"^{name} = (-?[0-9.]+)$", source, re.MULTILINE)
    assert match, f"{name} is not a numeric module constant in the source"
    return float(match.group(1))


def test_readme_names_the_time_source_rules_the_rom_implements(readme):
    """The bead's first requirement, half one: the time-source rules README states are the
    ones rom/main.c implements — the cartridge RTC when a hardware clock answers, the fixed
    instant otherwise, ares always on the fixed path — with the fallback instant, the year
    bound, the readout and the stage log line named, and the part-1 claim that the sky is
    computed once at boot gone from the running section."""
    running = _section(readme, RUNNING_SECTION)
    behaviour = _anchored_subsection(readme, N64P7_SUBSECTION)
    for phrase in ("rtc_init", "rtc_get_source", "RTC_SOURCE_NONE", "1900-2050",
                   "2026-11-29T03:00:00Z", "sky_time_build", "stage: time source",
                   "Clock not available", "joybus", "fixed", "readout"):
        assert phrase in behaviour, f"the time-source subsection does not name {phrase!r}"
    assert "ares emulates no hardware clock" in behaviour, (
        "the subsection does not state that ares always takes the fixed path"
    )
    assert "computed once at boot by `sky_time_build`" not in running, (
        "the running section still claims the sky is computed once at boot"
    )
    main_c = _source(ROM_MAIN_PATH)
    assert "rtc_init()" in main_c, "rom/main.c never calls rtc_init()"
    assert "sky_time_build(SKY_YEAR" in main_c, (
        "rom/main.c has no fixed-source sky_time_build fallback call"
    )


def test_readme_names_the_utc_offset_knob_the_makefile_has(readme):
    """The knob README documents in the Commands table and in the time-source subsection
    is rom/Makefile's real one: the same default, the same CFLAGS define, the build command
    the root Makefile hands down, and the gate the README points at existing."""
    commands = _section(readme, "## Commands")
    behaviour = _anchored_subsection(readme, N64P7_SUBSECTION)
    makefile = _source(ROM_MAKEFILE_PATH)
    assert "UTC_OFFSET ?= -5" in makefile, "rom/Makefile carries no -5 UTC_OFFSET default"
    assert "-DSKY_UTC_OFFSET_DEFAULT=$(UTC_OFFSET)" in makefile, (
        "rom/Makefile does not feed the knob into CFLAGS"
    )
    assert "make rom UTC_OFFSET=-8" in commands, (
        "the Commands table names no UTC_OFFSET build command"
    )
    for phrase in ("UTC_OFFSET", "SKY_UTC_OFFSET_DEFAULT", "-DSKY_UTC_OFFSET_DEFAULT", "-8"):
        assert phrase in commands, f"the Commands table states no {phrase!r} for the knob"
    assert "UTC_OFFSET" in behaviour, "the time-source subsection names no offset knob"
    assert "tests/test_utc_offset_knob.py" in commands, (
        "the Commands table points at no knob gate"
    )
    assert (ROOT / "tests" / "test_utc_offset_knob.py").is_file()
    assert "SKY_UTC_OFFSET_DEFAULT" in _source(ROM_MAIN_PATH), (
        "rom/main.c does not read the knob's define"
    )


def test_readme_documents_the_start_z_a_controls(readme):
    """The bead's first requirement, half two: the three new controls, each with what it
    does, and the pressed-edge branches rom/main.c really has for them."""
    behaviour = _anchored_subsection(readme, N64P7_SUBSECTION)
    for phrase in ("**Start**", "**Z**", "**A**", "set-time screen", "tonight panel",
                   "starfield_view_aim", "2000-2040", "10 degrees",
                   "joypad_get_buttons_pressed"):
        assert phrase in behaviour, f"the controls subsection does not name {phrase!r}"
    main_c = _source(ROM_MAIN_PATH)
    for button in ("pressed.start", "pressed.z", "pressed.a"):
        assert button in main_c, f"rom/main.c has no {button} branch"


def test_readme_records_the_smoke_shift_as_a_measured_decision(readme):
    """The bead's second requirement: the N64P-7 smoke subsection carries the measured
    picture numbers in the N64P-6 table shape, a Decision line naming the shift, its cause
    and the unchanged gates, the delta arithmetic against the N64P-6 baseline row README
    itself carries, and every number inside the checker thresholds read from the checker —
    the record cannot drift from the gates it claims still pass."""
    smoke = _anchored_subsection(readme, N64P7_SMOKE_SUBSECTION)
    assert "Decision:" in smoke, "the smoke subsection records no Decision line"
    assert "recalibrated" in smoke, "the Decision does not say no threshold was recalibrated"
    rows = _picture_rows(smoke)
    assert len(rows) == 2, f"the smoke subsection carries {len(rows)} picture rows, not two"
    current = rows[-1]
    baseline_rows = _picture_rows(_anchored_subsection(readme, N64P6_SMOKE_SUBSECTION))
    baseline = next((row for row in baseline_rows if "52fcba1" in str(row["build"])), None)
    assert baseline is not None, "the N64P-6 subsection carries no 52fcba1 baseline row"
    assert current["lit"] - baseline["lit"] == 70, (
        f"the recorded lit shift is not +70: {baseline['lit']} to {current['lit']}"
    )
    assert current["lit_in_box"] - baseline["lit_in_box"] == 369, (
        f"the recorded inside-box shift is not +369: {baseline['lit_in_box']} to "
        f"{current['lit_in_box']}"
    )
    assert round(current["nonblack"] - baseline["nonblack"], 4) == 0.0022, (
        f"the recorded non-black shift is not +0.0022: {baseline['nonblack']} to "
        f"{current['nonblack']}"
    )
    assert current["blue_white"] == baseline["blue_white"], (
        "the blue-white count moved, so the neutral-colour claim is stale"
    )
    assert current["orange_red"] == baseline["orange_red"], (
        "the orange-red count moved, so the neutral-colour claim is stale"
    )
    assert current["max_luma"] == baseline["max_luma"]
    flat = smoke.replace(",", "")
    for figure in ("2,818", "2,888", "0.0870", "0.0892", "+70", "+369", "+0.0022"):
        assert figure.replace(",", "") in flat, (
            f"the Decision never states the shift figure {figure!r}"
        )
    checker = _source(CHECKER_PATH)
    assert current["lit"] > _module_constant(checker, "MIN_LIT_PIXELS"), (
        "the recorded lit count does not clear the checker's minimum"
    )
    assert current["nonblack"] < _float_module_constant(checker, "MAX_NONBLACK_FRACTION"), (
        "the recorded non-black fraction does not clear the checker's maximum"
    )
    assert current["blue_white"] > _module_constant(checker, "MIN_BLUEWHITE_PIXELS")
    assert current["orange_red"] > _module_constant(checker, "MIN_ORANGERED_PIXELS")
    assert "readout" in smoke.lower(), "the Decision names no cause for the shift"


def test_readme_status_records_real_time_and_the_recompute_departure(readme):
    """The status section says what the ROM now does — real time and the tonight list —
    and carries the recompute departure as a Decision naming the tickets it departs from
    (docs/specs/N64P-7-prd.yaml EPIC-4), because the sky is no longer computed once at
    startup the way N64P-3 and N64P-6 fixed it."""
    status = readme[: readme.index("## Quick start")]
    assert "are the next build step" not in status, (
        "the status section still calls real time and the tonight mode future work"
    )
    assert "cartridge RTC" in status, "the status section names no time source"
    assert "what's up tonight" in status, "the status section names no tonight list"
    assert "Decision:" in status, "the status section records no Decision"
    assert "N64P-3" in status and "N64P-6" in status, (
        "the departure Decision names no tickets it departs from"
    )
    assert "sky stamp" in status and "dirty flag" in status, (
        "the departure Decision does not name the recompute gate"
    )


# The N64P-8 README additions: the R/L speed ladder and the L+R live-time reset, the
# twilight rung colours and the faint-first fade rule, the moon phase drawing rule, the
# TIME_SPEED knob, the per-rung measured frame-time table with its 156,250-tick budget
# result, and the two smoke pixel-shift Decisions.  The names and numbers are re-read
# from the sources they come from — src/sky/time.c's rung table, src/render/starfield.c's
# rung colours, rom/main.c's disc colours and ladder branches, rom/Makefile's knob — and
# the tick table's rows are pinned to the fresh measurement runs' own logged numbers, so
# the record cannot drift from the build and the measurement it describes.
N64P8_SUBSECTION = "### Speed ladder, twilight sky and the moon (N64P-8)"
N64P8_FRAME_SUBSECTION = "### Frame time per speed rung (N64P-8)"
N64P8_TWILIGHT_SMOKE_SUBSECTION = "### Smoke picture with the twilight background (N64P-8)"
N64P8_MOON_SMOKE_SUBSECTION = "### Smoke picture with the phase-shaded moon (N64P-8)"
N64P8_TICKS_TABLE_HEADER = (
    "| speed rung | lines measured | total_ticks min .. max | total median | "
    "added_ticks min .. max | added median | worst added vs 156,250 |"
)
N64P8_RUNGS = ("1x", "60x", "600x", "3600x")
N64P8_ADDED_BUDGET = 156250
SKY_TIME_SOURCE = ROOT / "src" / "sky" / "time.c"
TWILIGHT_RGB_RE = re.compile(
    r"starfield_twilight_(night|astronomical|nautical|civil|day)_rgb\[3\] ="
    r"\s*\{\s*(\d+)u,\s*(\d+)u,\s*(\d+)u\s*\}"
)
# The four per-rung rows the README table must carry, pinned as the numbers the four
# fresh `make smoke` runs at HEAD abd99f0 logged in their `stage: frame timing:` lines
# (lines measured, total_ticks min / median_low / max, added_ticks min / median_low /
# max): the committed-evidence idiom tests/test_screenshot_checker.py's
# SMOKE_BLUEWHITE_PIXELS uses.  The rows are pinned here rather than re-read from
# build/ares_stdout.log because that log is overwritten by later runs and gates --
# `make test` itself ends on the simulated-pan log the test_simulated_pan gate runs --
# so a live-log comparison would fail on a log that moved, not on a README that did.
N64P8_MEASURED_ROWS = (
    {"lines": 15, "total": (767455, 768120, 788443), "added": (81573, 97281, 100393)},
    {"lines": 20, "total": (949613, 1136217, 1144676), "added": (58669, 130497, 140947)},
    {"lines": 20, "total": (952079, 1144084, 1160314), "added": (63658, 128208, 135517)},
    {"lines": 20, "total": (965521, 1154227, 1163485), "added": (64819, 129132, 151527)},
)


def _n64p8_tick_rows(readme: str) -> list[dict[str, object]]:
    """Each per-rung frame-time row as its rung label, line count, total and added tick
    min/median/max with the medians' milliseconds, and the budget verdict."""
    rows: list[dict[str, object]] = []
    for table in _star_tables(_anchored_subsection(readme, N64P8_FRAME_SUBSECTION),
                              N64P8_TICKS_TABLE_HEADER):
        for row in table:
            assert len(row) == 7, f"a per-rung row is not 7 cells: {row}"
            total_median = re.search(r"([\d,]+) \((\d+) ms\)", row[3])
            added_median = re.search(r"([\d,]+) \((\d+) ms\)", row[5])
            assert total_median, f"a total median is not 'ticks (n ms)': {row[3]}"
            assert added_median, f"an added median is not 'ticks (n ms)': {row[5]}"
            total_low, total_high = row[2].split("..")
            added_low, added_high = row[4].split("..")
            rows.append({
                "rung": row[0],
                "lines": _int(row[1]),
                "total_min": _int(total_low),
                "total_max": _int(total_high),
                "total_median": _int(total_median.group(1)),
                "total_median_ms": int(total_median.group(2)),
                "added_min": _int(added_low),
                "added_max": _int(added_high),
                "added_median": _int(added_median.group(1)),
                "added_median_ms": int(added_median.group(2)),
                "verdict": row[6],
            })
    assert rows, "README carries no per-rung frame-time row"
    return rows


def test_readme_documents_the_speed_ladder_and_the_live_time_reset(readme):
    """The bead's first claim: the R/L ladder with its four rungs, the L+R reset to the
    live source, the controls inert in set-time and tonight mode, and the clamp at the
    DE421 1900/2050 bounds — each named phrase backed by the branch or table the code
    really has."""
    section = " ".join(_anchored_subsection(readme, N64P8_SUBSECTION).split())
    for phrase in ("skytime_speed_steps", "1x", "60x", "600x", "3600x", "L+R",
                   "live_time_reset", "live wall-clock", "inert", "set-time", "tonight",
                   "joypad_get_buttons_pressed", "skytime_advance_jd", "1900-01-01",
                   "2050-01-01", "2415020.5", "2469807.5", "sticks", "selectable"):
        assert phrase in section, f"the speed-ladder subsection does not name {phrase!r}"
    assert "never runs backward" in section, (
        "the subsection does not state that time never runs backward (Q01a)"
    )
    time_c = _source(SKY_TIME_SOURCE)
    assert "skytime_speed_steps[4] = {1.0f, 60.0f, 600.0f, 3600.0f}" in time_c, (
        "src/sky/time.c carries no four-rung speed table the way README quotes it"
    )
    main_c = _source(ROM_MAIN_PATH)
    assert "pressed.l || pressed.r" in main_c, "rom/main.c has no R/L pressed branch"
    assert "live_time_reset()" in main_c, "rom/main.c never calls live_time_reset()"
    assert "skytime_speed_index_step(g_time_speed_index, 1)" in main_c
    assert "skytime_speed_index_step(g_time_speed_index, -1)" in main_c
    assert "g_ui_mode == UI_MODE_SKY" in main_c, (
        "rom/main.c gates no UI_MODE_SKY guard over the ladder"
    )


def test_readme_names_the_twilight_rung_colours_and_the_faint_first_fade(readme):
    """The EPIC-3 claim: the five rung colours README lists are the constants
    src/render/starfield.c draws with, at the four limits sky_twilight_class decides at,
    and the fade rule states the faint-first windows the PRD's Decision names."""
    section = " ".join(_anchored_subsection(readme, N64P8_SUBSECTION).split())
    rungs = {
        name: (int(red), int(green), int(blue))
        for name, red, green, blue in TWILIGHT_RGB_RE.findall(_source(STARFIELD_SOURCE_PATH))
    }
    assert len(rungs) == 5, f"src/render/starfield.c declares {len(rungs)} rung colours"
    for name, (red, green, blue) in rungs.items():
        assert f"{name} ({red}, {green}, {blue})" in section, (
            f"the subsection does not state the {name} rung colour ({red}, {green}, {blue})"
        )
    for phrase in ("-0.8333", "-6", "-12", "-18", "piecewise-linear", "clamped",
                   "pure black", "starfield_star_fade", "starfield_twilight_rgb",
                   "rdpq_clear", "faint-first"):
        assert phrase in section, f"the twilight subsection does not name {phrase!r}"
    assert "fully gone by -12 degrees" in section, (
        "the subsection does not state the vmag 6.5 star is fully faded by -12 degrees"
    )
    assert "not touched before -6 degrees" in section, (
        "the subsection does not state the vmag 0 star is not faded before -6 degrees"
    )
    assert "constellation lines do not fade" in section, (
        "the subsection does not state the lines stay unfaded"
    )


def test_readme_names_the_moon_phase_drawing_rule(readme):
    """The EPIC-4 claim: the dark disc plus lit strips, the phase state's two inputs,
    the Sun-facing bright limb from the position angle, and the 1 px strip floor — with
    the disc colour and marker size the README quotes read out of rom/main.c."""
    section = " ".join(_anchored_subsection(readme, N64P8_SUBSECTION).split())
    for phrase in ("starfield_moon_lit_rows", "illuminated fraction", "bright limb",
                   "position angle", "48, 48, 48", "6 px", "1 px", "pi r^2 f",
                   "draw_bodies", "half-ellipse"):
        assert phrase in section, f"the moon subsection does not name {phrase!r}"
    main_c = _source(ROM_MAIN_PATH)
    assert "#define BODY_MOON_DISC_COLOR_R 48" in main_c
    assert "#define BODY_MOON_DISC_COLOR_G 48" in main_c
    assert "#define BODY_MOON_DISC_COLOR_B 48" in main_c
    assert "#define BODY_MOON_MARKER_SIZE 6.0f" in main_c
    assert "starfield_moon_lit_rows(" in main_c


def test_readme_names_the_time_speed_knob_the_makefile_has(readme):
    """The knob README documents is rom/Makefile's real one: the 0 default, the CFLAGS
    define, the rebuild stamp and the gate that pins them."""
    section = " ".join(_anchored_subsection(readme, N64P8_SUBSECTION).split())
    makefile = _source(ROM_MAKEFILE_PATH)
    assert "TIME_SPEED ?= 0" in makefile, "rom/Makefile carries no 0 TIME_SPEED default"
    assert "-DSKY_TIME_SPEED_DEFAULT=$(TIME_SPEED)" in makefile, (
        "rom/Makefile does not feed the knob into CFLAGS"
    )
    assert "time_speed.flags" in makefile, "rom/Makefile has no time-speed rebuild stamp"
    for phrase in ("TIME_SPEED", "make smoke TIME_SPEED=3", "SKY_TIME_SPEED_DEFAULT",
                   "time_speed.flags", "tests/test_time_speed_knob.py"):
        assert phrase in section, f"the subsection states no {phrase!r} for the knob"
    assert (ROOT / "tests" / "test_time_speed_knob.py").is_file()


def test_readme_reports_the_per_rung_frame_times(readme):
    """The bead's table: one row per rung 1x/60x/600x/3600x in ladder order, each with
    its measured line count, total_ticks and added_ticks min .. max and medians, the
    medians' milliseconds re-derived through TICKS_TO_MS, and every rung's worst added
    line inside the 156,250-tick budget the row is judged against."""
    section = _anchored_subsection(readme, N64P8_FRAME_SUBSECTION)
    rows = _n64p8_tick_rows(readme)
    assert len(rows) == 4, f"README reports {len(rows)} rungs, expected four"
    for row, rung in zip(rows, N64P8_RUNGS, strict=True):
        assert rung in str(row["rung"]), f"a row is not the {rung} rung: {row['rung']}"
        assert row["lines"] > 0, f"a rung measured no timing lines: {row}"
        assert row["total_min"] <= row["total_median"] <= row["total_max"], (
            f"the total ticks do not order: {row}"
        )
        assert row["added_min"] <= row["added_median"] <= row["added_max"], (
            f"the added ticks do not order: {row}"
        )
        assert row["total_median_ms"] == int(row["total_median"]) // TICKS_PER_MS, (
            f"{row['rung']}: {row['total_median_ms']} ms is not {row['total_median']} "
            f"ticks through TICKS_TO_MS"
        )
        assert row["added_median_ms"] == int(row["added_median"]) // TICKS_PER_MS, (
            f"{row['rung']}: {row['added_median_ms']} ms is not {row['added_median']} "
            f"ticks through TICKS_TO_MS"
        )
        assert row["verdict"] == "under", f"a rung's worst added line is over: {row}"
        assert int(row["added_max"]) <= N64P8_ADDED_BUDGET, (
            f"the {rung} rung's worst added line passes the 156250-tick budget: {row}"
        )
    for phrase in ("make smoke", "TIME_SPEED=1", "TIME_SPEED=2", "TIME_SPEED=3",
                   "stage: frame timing:", "added_ticks", "TICKS_TO_MS"):
        assert phrase in section, f"the frame-time section does not name {phrase!r}"


def test_readme_states_the_156250_tick_budget_result(readme):
    """The budget result, stated and not implied: the section names the 156,250-tick
    bound, every rung's worst added_ticks line and its headroom under that bound in
    words, and the pre-existing totals overruns it reports rather than hides — the 1x
    run's worst line past 781,250 with its overrun size, and the running rungs marked
    over."""
    section = _anchored_subsection(readme, N64P8_FRAME_SUBSECTION)
    flat = section.replace(",", "")
    assert "156,250" in section, "the section states no 156,250-tick budget"
    assert str(N64P8_ADDED_BUDGET) in flat
    rows = _n64p8_tick_rows(readme)
    for row in rows:
        worst = str(int(row["added_max"]))
        assert worst in flat, f"the section never states the {worst}-tick worst added line"
        headroom = str(N64P8_ADDED_BUDGET - int(row["added_max"]))
        assert headroom in flat, (
            f"the section never states the {headroom}-tick headroom the "
            f"{worst}-tick worst line implies"
        )
    over = [row for row in rows if int(row["total_max"]) > BUDGET_60FPS]
    assert over, "no rung's worst total line is over the 781250 budget, so the claim is stale"
    for row in over:
        overrun = str(int(row["total_max"]) - BUDGET_60FPS)
        assert overrun in flat, (
            f"the section never states the {row['rung']} run's {overrun}-tick overrun "
            f"of the 781250-tick budget"
        )
    assert "**over**" in section, "the section hides the running rungs' overrun"


def test_readme_per_rung_numbers_are_the_measured_stage_timing_rows(readme):
    """The bead's required check: the per-rung table's numbers are the four fresh
    `make smoke` runs' own `stage: frame timing:` rows — every rung's line count, the
    total_ticks and added_ticks min / median_low / max the runs logged, and the
    medians' milliseconds through TICKS_TO_MS — pinned in N64P8_MEASURED_ROWS, so a
    README edited away from the measured run fails here instead of drifting."""
    rows = _n64p8_tick_rows(readme)
    assert len(rows) == len(N64P8_MEASURED_ROWS), (
        f"README reports {len(rows)} rung rows, the measurement pass logged "
        f"{len(N64P8_MEASURED_ROWS)}"
    )
    for row, measured, rung in zip(rows, N64P8_MEASURED_ROWS, N64P8_RUNGS, strict=True):
        assert rung in str(row["rung"]), f"a row is not the {rung} rung: {row['rung']}"
        assert int(row["lines"]) == measured["lines"], (
            f"the {rung} row measures {row['lines']} lines, the run logged "
            f"{measured['lines']}"
        )
        stated_total = (int(row["total_min"]), int(row["total_median"]), int(row["total_max"]))
        assert stated_total == measured["total"], (
            f"the {rung} row's total {stated_total} is not the run's {measured['total']}"
        )
        stated_added = (int(row["added_min"]), int(row["added_median"]), int(row["added_max"]))
        assert stated_added == measured["added"], (
            f"the {rung} row's added {stated_added} is not the run's {measured['added']}"
        )
        assert int(row["total_median_ms"]) == measured["total"][1] // TICKS_PER_MS, (
            f"the {rung} row's total median ms is not its ticks through TICKS_TO_MS"
        )
        assert int(row["added_median_ms"]) == measured["added"][1] // TICKS_PER_MS, (
            f"the {rung} row's added median ms is not its ticks through TICKS_TO_MS"
        )
        for low, median, high in (measured["total"], measured["added"]):
            assert low <= median <= high, f"the pinned {rung} row does not order: {row}"


def test_readme_records_the_n64p8_smoke_pixel_shift_decisions(readme):
    """The smoke Decision the bead asks the README to carry: the twilight clear and the
    phase-shaded moon each have their measured two-build picture table and a Decision
    line — the zero shift at the fixed deep-night instant, the moon's cull and the
    readout-band-only difference, and no recalibrated threshold — and the frame-time
    section points at both instead of leaving them to be found."""
    twilight_raw = _anchored_subsection(readme, N64P8_TWILIGHT_SMOKE_SUBSECTION)
    moon_raw = _anchored_subsection(readme, N64P8_MOON_SMOKE_SUBSECTION)
    twilight = " ".join(twilight_raw.split())
    moon = " ".join(moon_raw.split())
    n64p8_picture_header = (
        "| build | lit pixels outside the text box | lit inside the box | blue-white | "
        "orange-red | non-black fraction | max luma |"
    )
    for name, raw, section in ((N64P8_TWILIGHT_SMOKE_SUBSECTION, twilight_raw, twilight),
                               (N64P8_MOON_SMOKE_SUBSECTION, moon_raw, moon)):
        assert "Decision:" in section, f"{name} records no Decision line"
        assert "recalibrated" in section, (
            f"{name} does not say no threshold was recalibrated"
        )
        tables = _star_tables(raw, n64p8_picture_header)
        assert len(tables) == 1, f"{name} carries {len(tables)} picture tables, expected one"
        assert len(tables[0]) == 2, (
            f"{name} carries {len(tables[0])} picture rows, expected the two-build pair"
        )
    assert "measured shift is zero" in twilight, (
        "the twilight Decision does not state the zero shift"
    )
    assert "0 differing pixels" in twilight, (
        "the twilight Decision does not state the pixel-identical pictures"
    )
    assert "measured shift is zero" in moon, (
        "the moon Decision does not state the zero checker-count shift"
    )
    assert "culled" in moon, "the moon Decision names no cause for the shift"
    frame = _anchored_subsection(readme, N64P8_FRAME_SUBSECTION)
    assert N64P8_TWILIGHT_SMOKE_SUBSECTION in frame, (
        "the frame-time section does not point at the twilight Decision"
    )
    assert N64P8_MOON_SMOKE_SUBSECTION in frame, (
        "the frame-time section does not point at the moon Decision"
    )


N64P11_FRAME_SUBSECTION = "### Frame time with the panel hidden and shown (N64P-11)"
N64P11_TICKS_TABLE_HEADER = (
    "| frame kind | lines measured | total_ticks min .. max | total median | "
    "added_ticks min .. max | added median | worst added vs 156,250 |"
)
N64P11_ADDED_BUDGET = 156250
N64P11_FONT_POINT_SIZE = 16
N64P11_FONT_BYTES = 7888
N64P11_PREEXISTING_RED_GATES = (
    "test_emulator_log_steady_frames_meet_the_60fps_tick_budget",
    "test_emulator_log_pan_sequence_moves_the_view_within_the_30fps_fallback",
)
# The six rows the README table must carry, pinned as the numbers the four fresh
# measurement runs at HEAD 3db6531 logged in their `stage: frame timing:` lines (lines
# measured, total_ticks min / median_low / max, added_ticks min / median_low / max):
# two runs against the shipping tree with the panel hidden (`make smoke` and
# `make smoke SIMULATED_PAN_FRAMES=120`) and the same two against a measurement-only
# copy of the tree with the panel state `g_panel_on` initialised to 1, the D-down
# toggle's own variable, because this headless container gives ares no input path that
# actuates it.  Pinned here rather than re-read from build/ares_stdout.log for the same
# reason N64P8_MEASURED_ROWS is: that log is overwritten by later runs and gates.
N64P11_MEASURED_ROWS = (
    {"kind": "opening view at rest, panel hidden", "lines": 14,
     "total": (749279, 757417, 762997), "added": (90909, 95003, 102251)},
    {"kind": "opening view at rest, panel shown", "lines": 16,
     "total": (768132, 769347, 791562), "added": (85678, 101250, 115933)},
    {"kind": "view moving (projection rebuilt), panel hidden", "lines": 5,
     "total": (1919509, 1928845, 1966972), "added": (84509, 98428, 107405)},
    {"kind": "view moving (projection rebuilt), panel shown", "lines": 5,
     "total": (1929338, 1947761, 1978190), "added": (86927, 102171, 114301)},
    {"kind": "at rest after the simulated pan, panel hidden", "lines": 16,
     "total": (773230, 791783, 797145), "added": (98216, 101321, 105567)},
    {"kind": "at rest after the simulated pan, panel shown", "lines": 19,
     "total": (790998, 799300, 805435), "added": (88869, 103520, 116035)},
)


def _n64p11_tick_rows(readme: str) -> list[dict[str, object]]:
    """Each panel hidden/shown frame-time row as its frame kind, line count, total and
    added tick min/median/max with the medians' milliseconds, and the budget verdict."""
    rows: list[dict[str, object]] = []
    for table in _star_tables(_anchored_subsection(readme, N64P11_FRAME_SUBSECTION),
                              N64P11_TICKS_TABLE_HEADER):
        for row in table:
            assert len(row) == 7, f"a panel frame-time row is not 7 cells: {row}"
            total_median = re.search(r"([\d,]+) \((\d+) ms\)", row[3])
            added_median = re.search(r"([\d,]+) \((\d+) ms\)", row[5])
            assert total_median, f"a total median is not 'ticks (n ms)': {row[3]}"
            assert added_median, f"an added median is not 'ticks (n ms)': {row[5]}"
            total_low, total_high = row[2].split("..")
            added_low, added_high = row[4].split("..")
            rows.append({
                "kind": row[0],
                "lines": _int(row[1]),
                "total_min": _int(total_low),
                "total_max": _int(total_high),
                "total_median": _int(total_median.group(1)),
                "total_median_ms": int(total_median.group(2)),
                "added_min": _int(added_low),
                "added_max": _int(added_high),
                "added_median": _int(added_median.group(1)),
                "added_median_ms": int(added_median.group(2)),
                "verdict": row[6],
            })
    assert rows, "README carries no panel frame-time row"
    return rows


def test_readme_n64p11_frame_rows_are_the_measured_ones(readme):
    """The bead's table: one row per frame kind in measured order, each with its line
    count, total_ticks and added_ticks min .. max and medians, the medians' milliseconds
    re-derived through TICKS_TO_MS, and every row's worst added line inside the
    156,250-tick budget the row is judged against."""
    rows = _n64p11_tick_rows(readme)
    assert len(rows) == len(N64P11_MEASURED_ROWS), (
        f"README reports {len(rows)} panel frame-time rows, the measurement pass logged "
        f"{len(N64P11_MEASURED_ROWS)}"
    )
    for row, measured in zip(rows, N64P11_MEASURED_ROWS, strict=True):
        kind = measured["kind"]
        assert row["kind"] == kind, f"a row is not the {kind} row: {row['kind']}"
        assert int(row["lines"]) == measured["lines"], (
            f"the {kind} row measures {row['lines']} lines, the run logged "
            f"{measured['lines']}"
        )
        stated_total = (int(row["total_min"]), int(row["total_median"]), int(row["total_max"]))
        assert stated_total == measured["total"], (
            f"the {kind} row's total {stated_total} is not the run's {measured['total']}"
        )
        stated_added = (int(row["added_min"]), int(row["added_median"]), int(row["added_max"]))
        assert stated_added == measured["added"], (
            f"the {kind} row's added {stated_added} is not the run's {measured['added']}"
        )
        assert row["total_min"] <= row["total_median"] <= row["total_max"], (
            f"the {kind} row's total ticks do not order: {row}"
        )
        assert row["added_min"] <= row["added_median"] <= row["added_max"], (
            f"the {kind} row's added ticks do not order: {row}"
        )
        assert row["total_median_ms"] == measured["total"][1] // TICKS_PER_MS, (
            f"the {kind} row's total median ms is not its ticks through TICKS_TO_MS"
        )
        assert row["added_median_ms"] == measured["added"][1] // TICKS_PER_MS, (
            f"the {kind} row's added median ms is not its ticks through TICKS_TO_MS"
        )
        assert row["verdict"] == "under", f"a row's worst added line is over: {row}"
        assert int(row["added_max"]) <= N64P11_ADDED_BUDGET, (
            f"the {kind} row's worst added line passes the 156250-tick budget: {row}"
        )


def test_readme_n64p11_panel_shown_costs_more_than_hidden(readme):
    """The comparison the bead exists to make, measured rather than assumed: for each of
    the three frame kinds the panel-shown median total_ticks sits above the panel-hidden
    one, by the stated whole-frame delta the section carries."""
    section = " ".join(_anchored_subsection(readme, N64P11_FRAME_SUBSECTION).split())
    rows = {str(row["kind"]): row for row in _n64p11_tick_rows(readme)}
    kinds = ("opening view at rest", "view moving (projection rebuilt)",
             "at rest after the simulated pan")
    for kind in kinds:
        hidden = rows[f"{kind}, panel hidden"]
        shown = rows[f"{kind}, panel shown"]
        assert int(shown["total_median"]) > int(hidden["total_median"]), (
            f"the panel-shown {kind} frame is not dearer than the hidden one"
        )
        delta = str(int(shown["total_median"]) - int(hidden["total_median"]))
        assert delta in section.replace(",", ""), (
            f"the section never states the {delta}-tick whole-frame delta for {kind}"
        )


def test_readme_n64p11_section_names_the_budget_gates_and_conditions(readme):
    """The section carries the budget result, the two pre-existing red at-rest gates by
    name with the untouched claim, and the conditions of the measurement: the tick source
    and split, the measurement-only build for the shown runs, the D-down control it
    stands in for, and the wall-clock caveat."""
    section = _anchored_subsection(readme, N64P11_FRAME_SUBSECTION)
    flat = section.replace(",", "")
    for phrase in ("156,250", "781,250", "1,562,500", "stage: frame timing:",
                   "added_ticks", "TICKS_TO_MS", "46,875", "median_low",
                   "measurement-only", "g_panel_on", "D-down", "delta_ms",
                   "docs/MEASUREMENTS.md"):
        assert phrase in section, f"the panel frame-time section does not name {phrase!r}"
    assert str(N64P11_ADDED_BUDGET) in flat, "the section states no 156250 budget"
    for gate in N64P11_PREEXISTING_RED_GATES:
        assert gate in section, f"the section does not name the pre-existing gate {gate}"
    assert "pre-existing" in section and "untouched" in section, (
        "the section does not state the two gates are pre-existing and untouched"
    )
    assert "no build knob" in section and "no runtime control" in section, (
        "the section does not state the measurement added no knob or control"
    )
    for phrase in ("make smoke", "SIMULATED_PAN_FRAMES=120"):
        assert phrase in section, f"the section does not name the run command {phrase!r}"


def test_readme_n64p11_font_provenance_is_the_builds(readme):
    """The provenance the bead asks for: the mkfont point size and the loaded .font64
    size in bytes, both cross-checked against the staging recipe and the staged file
    when the build has run."""
    section = _anchored_subsection(readme, N64P11_FRAME_SUBSECTION)
    makefile = _source(MAKEFILE_PATH)
    assert f"-s {N64P11_FONT_POINT_SIZE} --outline 1 --compress 0" in makefile, (
        "the staging recipe does not build the panel font at the stated point size"
    )
    assert "--charset data/fonts/panel-charset.txt" in makefile, (
        "the staging recipe does not gate the font on the panel charset"
    )
    assert f"**{N64P11_FONT_POINT_SIZE}**" in section, (
        "the section does not state the mkfont point size"
    )
    assert f"**{N64P11_FONT_BYTES:,} bytes**" in section, (
        "the section does not state the loaded .font64 size in bytes"
    )
    staged = ROOT / "rom" / "filesystem" / "DejaVuSansMono.font64"
    if staged.is_file():
        assert staged.stat().st_size == N64P11_FONT_BYTES, (
            f"the staged font is {staged.stat().st_size} bytes, not {N64P11_FONT_BYTES}"
        )


def test_readme_n64p11_run_record_is_mirrored_in_the_measurements_file(readme):
    """The run record the bead asks docs/MEASUREMENTS.md to mirror: the same six rows
    under the same header, the tick-versus-wall-clock caveat, and the two Decisions —
    the measurement-only build for the shown column and the panel-ink shift over the
    checker's non-black ceiling."""
    measurements = (ROOT / "docs" / "MEASUREMENTS.md").read_text(encoding="utf-8")
    mirrored = _star_tables(measurements, N64P11_TICKS_TABLE_HEADER)
    assert len(mirrored) == 1, (
        f"docs/MEASUREMENTS.md carries {len(mirrored)} panel frame-time tables, expected one"
    )
    mirrored_rows = [[cell.strip() for cell in row] for row in mirrored[0]]
    readme_rows = _n64p11_tick_rows(readme)
    assert len(mirrored_rows) == len(readme_rows), (
        f"the mirror carries {len(mirrored_rows)} rows, the README {len(readme_rows)}"
    )
    for mirror_row, row in zip(mirrored_rows, readme_rows, strict=True):
        assert int(mirror_row[1]) == int(row["lines"]), (
            f"the mirrored {mirror_row[0]} row measures {mirror_row[1]} lines, the "
            f"README {row['lines']}"
        )
        assert int(mirror_row[2].split("..")[0].replace(",", "")) == int(row["total_min"]), (
            f"the mirrored {mirror_row[0]} row's total low is not the README's"
        )
        assert int(mirror_row[3].split(" ")[0].replace(",", "")) == int(row["total_median"]), (
            f"the mirrored {mirror_row[0]} row's total median is not the README's"
        )
        assert int(mirror_row[4].split("..")[0].replace(",", "")) == int(row["added_min"]), (
            f"the mirrored {mirror_row[0]} row's added low is not the README's"
        )
        assert int(mirror_row[5].split(" ")[0].replace(",", "")) == int(row["added_median"]), (
            f"the mirrored {mirror_row[0]} row's added median is not the README's"
        )
    section = _subsection(measurements, "The panel hidden and shown, as measured at N64P-11")
    assert "wall-clock" in section and "delta_ms" in section, (
        "the mirror does not carry the tick-versus-wall-clock caveat"
    )
    assert section.count("Decision:") >= 2, (
        "the mirror records fewer than the two Decisions the bead asks for"
    )
    assert "measurement-only" in section, (
        "the mirror does not record the measurement-only build Decision"
    )
    assert "MAX_NONBLACK_FRACTION" in section, (
        "the mirror does not record the panel-ink shift over the checker's ceiling"
    )


def test_readme_d_down_control_points_at_the_panel_frame_time(readme):
    """The controls bullet the bead asks to carry: D-down is the shipping toggle, the
    panel state is `g_panel_on`, and the panel's own text is US-8's, measured by the
    N64P-11 frame-time section — the stale 'until that lands' sentence is gone."""
    section = " ".join(_anchored_subsection(readme, N64P7_SUBSECTION).split())
    assert "g_panel_on" in section, "the controls bullet names no panel state variable"
    assert "US-8" in section, "the controls bullet does not name US-8 as the panel text's"
    assert N64P11_FRAME_SUBSECTION in section, (
        "the controls bullet does not point at the panel frame-time section"
    )
    assert "until that lands" not in section, (
        "the controls bullet still says the panel text has not landed"
    )


# The N64P-12 frame-time report: the widest and narrowest zoom rungs measured with the
# ZOOM_STEP knob, reported from the two fresh `make smoke` runs' own `stage: frame
# timing:` lines, with the inherited red at-rest gate named and the rung-4-versus-rung-0
# relation the ticket's performance constraint predicts.  The rows are pinned as the
# numbers the runs logged (the committed-evidence idiom N64P8_MEASURED_ROWS uses), and
# the field-of-view column is cross-checked against src/render/starfield.c's ladder
# table, the one place the rungs are stated.
N64P12_FRAME_SUBSECTION = "### Frame time at the widest and narrowest zoom (N64P-12)"
N64P12_TICKS_TABLE_HEADER = (
    "| zoom rung | field of view | magnitude limit | lines measured | "
    "total_ticks min .. max | total median | added_ticks min .. max | added median |"
)
N64P12_ADDED_BUDGET = 156250
N64P12_ZOOM_LADDER_RE = re.compile(
    r"starfield_zoom_ladder\[STARFIELD_ZOOM_STEP_COUNT\]\s*=\s*\{([^}]*)\}"
)
N64P12_FOV_CELL_RE = re.compile(r"([\d.]+) x ([\d.]+) deg")
N64P12_MAG_CELL = "vmag 6.5"
# The two rows the README table must carry, pinned as the numbers the fresh
# `make smoke ZOOM_STEP=0` and `make smoke ZOOM_STEP=4` runs at HEAD 29b4280 logged in
# their `stage: frame timing:` lines (lines measured, total_ticks min / median_low /
# max, added_ticks min / median_low / max): 22 and 32 lines.  Pinned here rather than
# re-read from build/ares_stdout.log for the reason N64P8_MEASURED_ROWS gives: that log
# is overwritten by later runs and gates.
N64P12_MEASURED_ROWS = (
    {"rung": "ZOOM_STEP=0", "lines": 22,
     "total": (855767, 861985, 872462), "added": (119161, 136296, 148003)},
    {"rung": "ZOOM_STEP=4", "lines": 32,
     "total": (269377, 271058, 279281), "added": (0, 2065, 6181)},
)


def _n64p12_tick_rows(readme: str) -> list[dict[str, object]]:
    """Each zoom-extreme frame-time row as its rung label, field-of-view pair, magnitude
    limit, line count, total and added tick min/median/max with the medians' ms."""
    rows: list[dict[str, object]] = []
    for table in _star_tables(_anchored_subsection(readme, N64P12_FRAME_SUBSECTION),
                              N64P12_TICKS_TABLE_HEADER):
        for row in table:
            assert len(row) == 8, f"a zoom-extreme row is not 8 cells: {row}"
            total_median = re.search(r"([\d,]+) \((\d+) ms\)", row[5])
            added_median = re.search(r"([\d,]+) \((\d+) ms\)", row[7])
            assert total_median, f"a total median is not 'ticks (n ms)': {row[5]}"
            assert added_median, f"an added median is not 'ticks (n ms)': {row[7]}"
            fov = N64P12_FOV_CELL_RE.fullmatch(row[1])
            assert fov, f"a field-of-view cell is not 'h x v deg': {row[1]}"
            total_low, total_high = row[4].split("..")
            added_low, added_high = row[6].split("..")
            rows.append({
                "rung": row[0],
                "fov_x": float(fov.group(1)),
                "fov_y": float(fov.group(2)),
                "mag": row[2],
                "lines": _int(row[3]),
                "total_min": _int(total_low),
                "total_max": _int(total_high),
                "total_median": _int(total_median.group(1)),
                "total_median_ms": int(total_median.group(2)),
                "added_min": _int(added_low),
                "added_max": _int(added_high),
                "added_median": _int(added_median.group(1)),
                "added_median_ms": int(added_median.group(2)),
            })
    assert rows, "README carries no zoom-extreme frame-time row"
    return rows


def _starfield_ladder_fovs() -> list[float]:
    """The horizontal fields of view of src/render/starfield.c's ladder table, in rung
    order: the table's first entry is the STARFIELD_FOV_X_DEGREES macro and the rest are
    float32 literals."""
    source = _source(STARFIELD_SOURCE_PATH)
    match = N64P12_ZOOM_LADDER_RE.search(source)
    assert match, "src/render/starfield.c states no starfield_zoom_ladder table"
    rungs = []
    for entry in match.group(1).split(","):
        entry = entry.strip()
        if not entry:
            continue
        if entry == "STARFIELD_FOV_X_DEGREES":
            rungs.append(_float_define(source, "STARFIELD_FOV_X_DEGREES"))
        else:
            literal = re.fullmatch(r"([0-9.]+)f", entry)
            assert literal, f"the ladder table carries {entry!r}, not a float32 literal"
            rungs.append(float(literal.group(1)))
    assert len(rungs) == 5, f"the ladder table states {len(rungs)} rungs, not five"
    return rungs


def test_readme_zoom_extreme_rows_are_the_measured_ones(readme):
    """The bead's table: one row per measured end of the ladder, widest first, each with
    its line count, total_ticks and added_ticks min .. max and medians, the medians'
    milliseconds re-derived through TICKS_TO_MS, and every rung's worst added line
    inside the 156,250-tick added-work budget."""
    rows = _n64p12_tick_rows(readme)
    assert len(rows) == len(N64P12_MEASURED_ROWS), (
        f"README reports {len(rows)} zoom-extreme rows, the measurement pass logged "
        f"{len(N64P12_MEASURED_ROWS)}"
    )
    for row, measured in zip(rows, N64P12_MEASURED_ROWS, strict=True):
        assert measured["rung"] in str(row["rung"]), (
            f"a row is not the {measured['rung']} rung: {row['rung']}"
        )
        assert int(row["lines"]) == measured["lines"], (
            f"the {measured['rung']} row measures {row['lines']} lines, the run logged "
            f"{measured['lines']}"
        )
        stated_total = (int(row["total_min"]), int(row["total_median"]),
                        int(row["total_max"]))
        assert stated_total == measured["total"], (
            f"the {measured['rung']} row's total {stated_total} is not the run's "
            f"{measured['total']}"
        )
        stated_added = (int(row["added_min"]), int(row["added_median"]),
                        int(row["added_max"]))
        assert stated_added == measured["added"], (
            f"the {measured['rung']} row's added {stated_added} is not the run's "
            f"{measured['added']}"
        )
        assert row["total_min"] <= row["total_median"] <= row["total_max"], (
            f"the {measured['rung']} row's total ticks do not order: {row}"
        )
        assert row["added_min"] <= row["added_median"] <= row["added_max"], (
            f"the {measured['rung']} row's added ticks do not order: {row}"
        )
        assert row["total_median_ms"] == measured["total"][1] // TICKS_PER_MS, (
            f"the {measured['rung']} row's total median ms is not its ticks through "
            f"TICKS_TO_MS"
        )
        assert row["added_median_ms"] == measured["added"][1] // TICKS_PER_MS, (
            f"the {measured['rung']} row's added median ms is not its ticks through "
            f"TICKS_TO_MS"
        )
        assert row["mag"] == N64P12_MAG_CELL, (
            f"the {measured['rung']} row's magnitude limit is not {N64P12_MAG_CELL}: "
            f"{row['mag']}"
        )
        assert int(row["added_max"]) <= N64P12_ADDED_BUDGET, (
            f"the {measured['rung']} rung's worst added line passes the 156250-tick "
            f"budget: {row}"
        )


def test_readme_zoom_fov_column_is_the_ladder(readme):
    """The field-of-view column is src/render/starfield.c's ladder at the two measured
    rungs -- the horizontal value the table states for rung 0 and rung 4 -- with the
    vertical 0.75x of it the STARFIELD_FOV_Y_RATIO states, so the column cannot drift
    from the render layer's one ladder table."""
    ladder = _starfield_ladder_fovs()
    source = _source(STARFIELD_SOURCE_PATH)
    ratio = (_float_define(source, "STARFIELD_FOV_Y_DEGREES")
             / _float_define(source, "STARFIELD_FOV_X_DEGREES"))
    rows = _n64p12_tick_rows(readme)
    for rung_index, label in ((0, "ZOOM_STEP=0"), (4, "ZOOM_STEP=4")):
        row = next(r for r in rows if label in str(r["rung"]))
        assert row["fov_x"] == ladder[rung_index], (
            f"the row for rung {rung_index} states {row['fov_x']} degrees across, the "
            f"ladder states {ladder[rung_index]}"
        )
        assert abs(row["fov_y"] - row["fov_x"] * ratio) < 1e-9, (
            f"the row for rung {rung_index} states a vertical field that is not "
            f"{ratio}x its horizontal one: {row}"
        )


def test_readme_zoom_relation_narrow_rung_is_cheaper_and_not_redder(readme):
    """The bead's numeric relation and the honesty clause together: the rung-4 median
    total sits below the rung-0 one and under the 781,250-tick budget, the rung-4 added
    worst sits below the rung-0 one, both worst added lines state their headroom under
    the 156,250-tick budget in the section, and the section names the inherited red
    at-rest gate with its recorded worst and budget and says the zoom numbers are not
    redder on the surfaces this ticket owns."""
    section = _anchored_subsection(readme, N64P12_FRAME_SUBSECTION)
    flat = section.replace(",", "")
    rows = _n64p12_tick_rows(readme)
    widest = next(row for row in rows if "ZOOM_STEP=0" in str(row["rung"]))
    narrowest = next(row for row in rows if "ZOOM_STEP=4" in str(row["rung"]))
    assert int(narrowest["total_median"]) < int(widest["total_median"]), (
        "the narrow rung's median total is not below the widest rung's"
    )
    assert int(narrowest["total_max"]) < BUDGET_60FPS, (
        "the narrow rung's worst total line is not under the 781250-tick budget"
    )
    assert int(narrowest["added_max"]) < int(widest["added_max"]), (
        "the narrow rung's worst added line is not below the widest rung's"
    )
    for row in (widest, narrowest):
        headroom = str(N64P12_ADDED_BUDGET - int(row["added_max"]))
        assert headroom in flat, (
            f"the section never states the {headroom}-tick headroom under the 156250-tick "
            f"budget for a {int(row['added_max'])}-tick worst added line"
        )
    under = str(BUDGET_60FPS - int(narrowest["total_max"]))
    assert under in flat, (
        f"the section never states the {under}-tick margin the narrow rung's worst "
        f"total line leaves under the 781250-tick budget"
    )
    for phrase in ("788,443", "781,250", "tests/test_n64p9_frame_cost.py",
                   "pre-existing", "not redder", "recalibrated", "156,250"):
        assert phrase in section, (
            f"the zoom frame-time section does not name {phrase!r}"
        )


def test_readme_zoom_section_names_the_runs_conditions_and_capture_decision(readme):
    """The measurement record: the two run commands and the knob that carries the rung,
    the tick source and its allow-listed APIs, the median and ms conventions, the
    wall-clock-as-condition-only caveat, the same-session pre-zoom comparison with its
    commit, and the Decision line recording the rung-4 capture's sky-rule failure with
    the checker's own counts and the shipping default's pass."""
    section = _anchored_subsection(readme, N64P12_FRAME_SUBSECTION)
    for phrase in ("make smoke", "ZOOM_STEP=0", "ZOOM_STEP=4", "ZOOM_STEP",
                   "stage: frame timing:", "added_ticks", "TICKS_TO_MS", "median_low",
                   "46,875", "delta_ms", "TICKS_READ", "TICKS_SINCE", "4e78e2d",
                   "757,417", "MIN_LIT_PIXELS", "421", "1,439", "Decision:",
                   "tests/test_zoom_knob.py", "vmag 6.5"):
        assert phrase in section, f"the zoom frame-time section does not name {phrase!r}"
    assert "Decision:" in section, (
        "the zoom frame-time section records no Decision for the rung-4 capture"
    )


def _zoom_ladder_rungs(source: str) -> list[float]:
    """The horizontal fields of view of src/render/starfield.c's starfield_zoom_ladder
    table, in rung order: the entries are float literals or the rung-0 define
    STARFIELD_FOV_X_DEGREES, resolved here so the README's rung list is checked against
    the one place the ladder is stated rather than against a restatement of it."""
    match = re.search(
        r"starfield_zoom_ladder\[\w+\]\s*=\s*\{([^}]*)\}", source)
    assert match, "src/render/starfield.c declares no starfield_zoom_ladder table"
    rungs: list[float] = []
    for item in match.group(1).split(","):
        item = item.strip()
        if not item:
            continue
        if "STARFIELD_FOV_X_DEGREES" in item:
            rungs.append(_float_define(source, "STARFIELD_FOV_X_DEGREES"))
            continue
        literal = re.match(r"(-?[0-9.]+)f$", item)
        assert literal, f"a starfield_zoom_ladder entry is not a float literal: {item!r}"
        rungs.append(float(literal.group(1)))
    return rungs


def test_readme_documents_the_zoom_controls_and_the_per_rung_magnitude_limit(readme):
    """The N64P-12 documentation bead, gated in the N64P-7 controls subsection it
    extends: the C-left/C-right bullets as pressed-edge, one press one rung, clamped at
    the 90 and 10 degree rungs; the statement that C-up (the label tier) and C-down
    (the lines) are untouched with the interview's C-up supersession named; the
    five-rung FOV list with its 0.75x vertical ratio and 4:3 shape; and the vmag 6.5
    per-rung magnitude limit with its catalog-cut reason. The rung list, the vertical
    ratio and the limit are re-read from the sources they come from — starfield.c's
    ladder table and its FOV defines, and pack_catalog.py's DEFAULT_LIMIT_MAG — so the
    record cannot drift from the build it describes."""
    behaviour = _anchored_subsection(readme, N64P7_SUBSECTION)
    for phrase in ("**C-left**", "**C-right**", "zooms the field of view in one rung",
                   "zooms it out one rung", "one press is one rung", "pressed-edge",
                   "joypad_get_buttons_pressed", "clamps", "starfield_zoom",
                   "discrete rungs only", "no held-button", "no continuous zoom",
                   "sky stamp", "dirty flag", "UI_MODE_SKY", "C-up", "C-down",
                   "untouched", "label tier", "superseded", "clash-free",
                   "loader's cap", "fainter", "not packed", "320x240"):
        assert phrase in behaviour, (
            f"the controls subsection does not name {phrase!r} for the zoom record"
        )

    starfield_c = _source(STARFIELD_SOURCE_PATH)
    step_count = _int_define(_source(STARFIELD_HEADER_PATH), "STARFIELD_ZOOM_STEP_COUNT")
    assert step_count == 5, f"the zoom ladder no longer holds five rungs: {step_count}"
    rungs = _zoom_ladder_rungs(starfield_c)
    assert len(rungs) == step_count, (
        f"starfield_zoom_ladder holds {len(rungs)} rungs, not {step_count}"
    )
    listed = ", ".join(f"{value:g}" for value in rungs[:-1]) + f" and {rungs[-1]:g} degrees"
    assert listed in behaviour, (
        f"the controls subsection does not list the ladder rungs as {listed!r}"
    )
    # The clamp endpoints the bullets name are the ladder's own widest and narrowest
    # rung, read back out of the table rather than restated as bare strings.
    for endpoint in (rungs[0], rungs[-1]):
        assert f"{endpoint:g}-degree rung" in behaviour, (
            f"the controls subsection does not name the {endpoint:g}-degree clamp rung "
            f"the ladder's end sits at"
        )

    ratio = (_float_define(starfield_c, "STARFIELD_FOV_Y_DEGREES")
             / _float_define(starfield_c, "STARFIELD_FOV_X_DEGREES"))
    assert f"{ratio:g}x" in behaviour, (
        f"the controls subsection does not state the ladder's {ratio:g}x vertical field"
    )
    assert "4:3" in behaviour, (
        "the controls subsection does not tie the vertical ratio to the screen's 4:3 shape"
    )

    import pack_catalog as pack

    limit = pack.DEFAULT_LIMIT_MAG
    assert f"vmag {limit:g}" in behaviour, (
        f"the controls subsection does not state the vmag {limit:g} per-rung limit"
    )
    assert "DEFAULT_LIMIT_MAG" in behaviour and "tools/pack_catalog.py" in behaviour, (
        "the controls subsection does not name the catalog cut the limit comes from"
    )
