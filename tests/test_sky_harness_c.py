"""Host gate for the whole-library C harness, tests/c/main.c (docs/PLAN.md step 7).

`make test-c` builds tests/c/main.c against every src/sky/ unit with the library's
own flags and runs it; this file is the pytest side of the same gate and checks
what the Makefile cannot see:

- the harness compiles warning-free with -std=c99 -Wall -Wextra -Werror -O2 against
  every src/sky/ translation unit, links, and exits zero on the committed vectors.
- every band the generated header publishes appears in the harness's worst-error
  table, with its worst error inside the band, so no committed field is skipped;
  the comparison holds for the live run's printed table and for the
  build/worst_errors.txt the real `make test-c` writes.
- the checks run at Beacon and at both cross-check sites, and the categorical
  fields are compared as exact strings (a perturbed committed class or phase name
  makes the harness fail).
- the bands come from the generated header, not from numbers typed into main.c: a
  scratch header with one band tightened fails exactly that field, and a loosened
  band is reported as the loosened number.
- the worst-error table is printed on a pass and on a failure alike, and the same
  rows land in build/worst_errors.txt.
- the Kepler diagnostics match the Python model's iteration counts.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
MAIN_C = ROOT / "tests" / "c" / "main.c"
VECTOR_HEADER = ROOT / "tests" / "vectors" / "sky_vectors.h"
MODEL_OUTPUTS_JSON = ROOT / "tests" / "vectors" / "model_outputs.json"
REPORT = ROOT / "build" / "worst_errors.txt"

HOST_CFLAGS = ("-std=c99", "-Wall", "-Wextra", "-Werror", "-O2")
LIB_SRCS = tuple(sorted((ROOT / "src" / "sky").glob("*.c")))
TOLERANCE_TABLES = (
    "SKY_TOLERANCES_DEGREES",
    "SKY_TOLERANCES_HOURS",
    "SKY_TOLERANCES_DAYS",
    "SKY_TOLERANCES_RELATIVE",
    "SKY_TOLERANCES_UNITLESS",
)
SITES = ("beacon", "arctic", "antarctic")

WORST_ROW = re.compile(
    r"worst field (?P<field>\S+) kind (?P<kind>absolute|relative) error (?P<error>\S+) "
    r"band (?P<band>\S+) band_used (?P<usage>\S+) checks (?P<checks>\d+) "
    r"failures (?P<failures>\d+) worst_at instant (?P<instant>\S*) site (?P<site>\S*) "
    r"body (?P<body>.*)$"
)
FAIL_ROW = re.compile(
    r"FAIL field (?P<field>\S+) instant (?P<instant>\S+) body (?P<body>.*?) site (?P<site>\S+)"
)
KEPLER_ROW = re.compile(
    r"kepler (?P<name>\w+) solves (?P<solves>\d+) max_iterations (?P<iterations>\d+) "
    r"final_residual (?P<residual>\S+)"
)


def _compiler() -> str:
    compiler = shutil.which("gcc") or shutil.which("cc")
    assert compiler is not None, (
        "no host C compiler on PATH: install gcc or run the harness gate with "
        "make test-c CC=/path/to/cc"
    )
    return compiler


def _compile(build: Path, source: Path, output: Path, include_paths: tuple[Path, ...]) -> None:
    """Compile one C file with the library's own flags and fail on any diagnostic."""
    flags = [str(flag) for path in include_paths for flag in ("-I", str(path))]
    completed = subprocess.run(
        [_compiler(), *HOST_CFLAGS, *flags, "-c", str(source), "-o", str(output)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 0, (
        f"{source} does not compile:\n{completed.stdout}{completed.stderr}"
    )
    assert not completed.stderr.strip(), f"{source} compiles with diagnostics:\n{completed.stderr}"


def _objects(build: Path) -> list[Path]:
    """Every src/sky/ unit plus tests/c/main.c, compiled into this build directory."""
    objects = []
    for source in (*LIB_SRCS, MAIN_C):
        object_file = build / f"{source.stem}.o"
        _compile(build, source, object_file, (ROOT,))
        objects.append(object_file)
    return objects


def _link(build: Path, objects: list[Path]) -> Path:
    executable = build / "sky_harness"
    link = subprocess.run(
        [_compiler(), *HOST_CFLAGS, "-o", str(executable), *[str(o) for o in objects], "-lm"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert link.returncode == 0, f"linking the harness failed:\n{link.stdout}{link.stderr}"
    return executable


def _run(executable: Path, cwd: Path) -> subprocess.CompletedProcess[str]:
    """Run the harness.  It writes build/worst_errors.txt relative to its cwd."""
    (cwd / "build").mkdir(exist_ok=True)
    return subprocess.run([str(executable)], capture_output=True, text=True, check=False, cwd=cwd)


def _bands() -> dict[str, float]:
    """Every band the generated header publishes, keyed by field name."""
    text = VECTOR_HEADER.read_text(encoding="utf-8")
    bands: dict[str, float] = {}
    for table in TOLERANCE_TABLES:
        block = re.search(rf"{table}\[\d+\] = \{{(.*?)\}};", text, re.DOTALL)
        assert block is not None, f"{table} is not in {VECTOR_HEADER.relative_to(ROOT)}"
        bands.update({field: float(value) for field, value in re.findall(
            r'\{\s*"([^"]+)"\s*,\s*([0-9.eE+-]+)\s*\}', block.group(1))})
    return bands


def _rows(stdout: str, pattern: re.Pattern[str]) -> list[dict[str, str]]:
    """Every line a pattern matches, as its named groups."""
    names = pattern.groupindex
    return [
        {name: match.group(name) for name in names}
        for match in (pattern.match(line) for line in stdout.splitlines())
        if match is not None
    ]


def _scratch_header(tmp_path: Path, replacements: list[tuple[str, str, str]]) -> Path:
    """A copy of the generated header with `old` replaced by `new` inside one block.

    Compiling tests/c/main.c against this copy with `-I tmp_path -I ROOT` changes only
    the vector data the harness compares against, which is what a band or a committed
    value is supposed to be able to do.
    """
    text = VECTOR_HEADER.read_text(encoding="utf-8")
    for block_start, old, new in replacements:
        start = text.index(block_start)
        end = text.index("};", start)
        assert old in text[start:end], f"{old} is not inside {block_start}"
        text = text[:start] + text[start:end].replace(old, new, 1) + text[end:]
    scratch = tmp_path / "tests" / "vectors" / "sky_vectors.h"
    scratch.parent.mkdir(parents=True, exist_ok=True)
    scratch.write_text(text, encoding="utf-8")
    return scratch


def _harness_on_scratch_header(
    tmp_path: Path,
    replacements: list[tuple[str, str, str]],
    mode: str | None = None,
) -> str:
    """Build main.c against a scratch header (library objects reused) and run it,
    argument-free or with one mode argv."""
    _scratch_header(tmp_path, replacements)
    scratch_objects = [tmp_path / f"{source.stem}.o" for source in LIB_SRCS]
    for source, object_file in zip(LIB_SRCS, scratch_objects, strict=True):
        _compile(tmp_path, source, object_file, (ROOT,))
    _compile(tmp_path, MAIN_C, tmp_path / "main.o", (tmp_path, ROOT))
    executable = _link(tmp_path, [*scratch_objects, tmp_path / "main.o"])
    if mode is None:
        run = _run(executable, tmp_path)
    else:
        run = subprocess.run([str(executable), mode], capture_output=True, text=True,
                             check=False, cwd=tmp_path)
    return f"{run.returncode}\n{run.stdout}{run.stderr}"


# How many times each field must be compared for the harness to have covered the
# committed vectors: 20 instants, 3 sites (Beacon plus the two cross-check sites),
# 50 stars and 8 planets.  Stars carry vmag only at Beacon, the Moon's phase
# quantities and the twilight Sun altitude are Beacon-only, and every other
# quantity is committed at all three sites.
INSTANTS = 20
STAR_COUNT = 50
PLANET_COUNT = 8
EXPECTED_CHECKS = {
    "jd": 3 * INSTANTS,
    "gmst_hours": 3 * INSTANTS,
    "lst_hours": 3 * INSTANTS,
    "stars.ra_hours": 3 * INSTANTS * STAR_COUNT,
    "stars.dec_degrees": 3 * INSTANTS * STAR_COUNT,
    "stars.altitude_degrees": 3 * INSTANTS * STAR_COUNT,
    "stars.azimuth_degrees": 3 * INSTANTS * STAR_COUNT,
    "stars.vmag": INSTANTS * STAR_COUNT,
    "sun.ra_hours": 3 * INSTANTS,
    "sun.dec_degrees": 3 * INSTANTS,
    "sun.altitude_degrees": 3 * INSTANTS,
    "sun.azimuth_degrees": 3 * INSTANTS,
    "sun.distance_au": 3 * INSTANTS,
    "twilight.sun_altitude_degrees": INSTANTS,
    "moon.ra_hours": 3 * INSTANTS,
    "moon.dec_degrees": 3 * INSTANTS,
    "moon.altitude_degrees": 3 * INSTANTS,
    "moon.azimuth_degrees": 3 * INSTANTS,
    "moon.distance_km": 3 * INSTANTS,
    "moon.parallax_degrees": 3 * INSTANTS,
    "moon.phase_angle_degrees": INSTANTS,
    "moon.illuminated_fraction": INSTANTS,
    "moon.age_days": INSTANTS,
}
for _name in ("ra_hours", "dec_degrees", "altitude_degrees", "azimuth_degrees", "distance_au"):
    EXPECTED_CHECKS[f"planets.{_name}"] = 3 * INSTANTS * PLANET_COUNT


@pytest.fixture(scope="session")
def harness_build(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, Path]:
    """Build tests/c/main.c against the whole library once per session.

    It is linked against every src/sky/ unit, so it is the same set of translation
    units the console ROM will contain.  Returns (executable, build directory);
    the build directory is the working directory a run needs, so its
    build/worst_errors.txt is the run's own copy rather than the one `make test-c`
    writes.
    """
    build = tmp_path_factory.mktemp("sky_harness")
    return _link(build, _objects(build)), build


@pytest.fixture(scope="session")
def harness_run(harness_build: tuple[Path, Path]) -> tuple[str, str, int, Path]:
    """Run the session build argument-free and return (stdout, report text, exit
    code, report path).  The assertion carries both streams, so a band miss prints
    its instant, body, site, committed value, computed value and band.
    """
    executable, build = harness_build
    run = _run(executable, build)
    assert run.returncode == 0, f"the whole-library harness failed:\n{run.stdout}\n{run.stderr}"
    report = build / "build" / "worst_errors.txt"
    return run.stdout, report.read_text(encoding="utf-8"), run.returncode, report


def test_harness_is_self_contained_portable_c() -> None:
    """No JSON, no network, no test framework: only the library header and the vectors."""
    text = MAIN_C.read_text(encoding="utf-8")
    includes = re.findall(r'^\s*#include\s+[<"]([^">]+)[">]', text, re.MULTILINE)
    assert '"src/sky/sky.h"' in text or "src/sky/sky.h" in includes, includes
    assert "tests/vectors/sky_vectors.h" in includes, includes
    for forbidden in ("json", "curl", "urllib", "socket", "popen", "system(", "TODO",
                      "FIXME", "placeholder", "skyfield"):
        assert forbidden not in text, f"tests/c/main.c reaches {forbidden}"
    for table in TOLERANCE_TABLES:
        assert table in text, f"tests/c/main.c never reads {table}, so its bands are not the header"


def test_harness_builds_every_committed_instant_through_the_time_module() -> None:
    """No pre-computed Julian date seeds a comparison: sky_time_build gets calendar parts."""
    text = MAIN_C.read_text(encoding="utf-8")
    assert "sky_time_build" in text, "the harness must build each sky_time from calendar parts"
    assert re.search(r"SKY_INSTANTS\[[^\]]*\]\.(year|month|day)", text), (
        "the instants must come from the SKY_INSTANTS calendar components"
    )


def test_harness_compiles_warning_free_against_every_library_unit(tmp_path: Path) -> None:
    """The acceptance gate: every src/sky/ unit plus main.c under the library's flags."""
    objects = _objects(tmp_path)
    assert len(objects) == len(LIB_SRCS) + 1, objects
    assert _link(tmp_path, objects).is_file()


def test_harness_exits_zero_on_the_committed_vectors(
    harness_run: tuple[str, str, int, Path],
) -> None:
    stdout, _, exit_code, _ = harness_run
    assert exit_code == 0
    assert "result PASS" in stdout, stdout
    counts = re.search(r"^checks (\d+) failures (\d+)$", stdout, re.MULTILINE)
    assert counts is not None and int(counts.group(2)) == 0, stdout


def _band_problems(rows: list[dict[str, str]]) -> list[str]:
    """Every way a worst-error table misses the committed bands: a published
    field without a row or a row without a band, a printed band that is not the
    published one, a worst error outside the band, a wrong error kind, a wrong
    check count, or a reported failure on a passing run."""
    bands = _bands()
    document = json.loads(MODEL_OUTPUTS_JSON.read_text(encoding="utf-8"))
    relative = set(document["tolerances_relative"])
    seen = {row["field"] for row in rows}
    problems = []
    if seen != set(bands):
        problems.append(f"bands without a table row: {sorted(set(bands) - seen)}")
        problems.append(f"table rows without a published band: {sorted(seen - set(bands))}")
    for row in rows:
        field = row["field"]
        if field not in bands:
            continue
        worst, band = float(row["error"]), float(row["band"])
        if abs(band - bands[field]) > 1e-12 * max(1.0, band):
            problems.append(f"{field}: the band printed is not the published one")
        elif worst > band:
            problems.append(f"{field}: the worst error {worst} is outside the band {band}")
        elif row["kind"] != ("relative" if field in relative else "absolute"):
            problems.append(f"{field}: wrong error kind {row['kind']}")
        elif int(row["checks"]) != EXPECTED_CHECKS[field]:
            problems.append(f"{field}: wrong check count {row['checks']}")
        elif int(row["failures"]) != 0:
            problems.append(f"{field}: reported failures {row['failures']} on a passing run")
    return problems


def test_worst_table_covers_every_published_band_inside_its_band(
    harness_run: tuple[str, str, int, Path],
) -> None:
    """One row per banded committed field, each worst error inside the published band."""
    stdout, _, _, _ = harness_run
    problems = _band_problems(_rows(stdout, WORST_ROW))
    assert not problems, f"worst-error table problems: {problems}"


def test_the_band_comparison_reports_a_perturbed_row(
    harness_run: tuple[str, str, int, Path],
) -> None:
    """The committed-band comparison cannot go vacuous: fed the live worst-error
    table with one row's band moved off the published value, with one row's worst
    error pushed outside its band, or with a published field's row removed, it
    names the affected field.  This is the data comparison the deleted
    accuracy-doc gate used to hold, judged on its own inputs."""
    stdout, _, _, _ = harness_run
    rows = _rows(stdout, WORST_ROW)
    assert not _band_problems(rows), "the live table should be clean"

    bands = _bands()
    field = rows[0]["field"]
    perturbed = [dict(row) for row in rows]
    perturbed[0]["band"] = repr(bands[field] * 2.0)
    problems = _band_problems(perturbed)
    assert any(field in problem and "not the published one" in problem for problem in problems), (
        f"a band moved off the published value was not reported: {problems}"
    )

    perturbed = [dict(row) for row in rows]
    perturbed[0]["error"] = repr(float(perturbed[0]["band"]) * 2.0)
    problems = _band_problems(perturbed)
    assert any(field in problem and "outside the band" in problem for problem in problems), (
        f"a worst error outside its band was not reported: {problems}"
    )

    perturbed = [row for row in rows if row["field"] != field]
    problems = _band_problems(perturbed)
    assert any(field in problem and "without a table row" in problem for problem in problems), (
        f"a published field missing from the table was not reported: {problems}"
    )


def test_worst_table_is_sorted_by_fraction_of_band_used(
    harness_run: tuple[str, str, int, Path],
) -> None:
    stdout, _, _, _ = harness_run
    usage = [float(row["usage"]) for row in _rows(stdout, WORST_ROW)]
    assert usage == sorted(usage, reverse=True), usage


def test_worst_rows_name_the_sites_and_bodies_they_came_from(
    harness_run: tuple[str, str, int, Path],
) -> None:
    stdout, _, _, _ = harness_run
    rows = _rows(stdout, WORST_ROW)
    assert all(row["site"] in (*SITES, "-") for row in rows), [row["site"] for row in rows]
    bodies = {row["body"] for row in rows}
    assert any(row["field"].startswith("planets.") for row in rows), rows
    assert any(row["body"].startswith("hr ") for row in rows), bodies


def test_worst_error_report_matches_the_printed_table(
    harness_run: tuple[str, str, int, Path],
) -> None:
    stdout, report, _, path = harness_run
    assert path.parent.name == "build", path
    assert _rows(report, WORST_ROW) == _rows(stdout, WORST_ROW), report
    assert re.search(r"^checks \d+ failures 0$", report, re.MULTILINE), report


def test_a_tightened_band_fails_only_that_field_and_still_prints_the_table(
    tmp_path: Path,
) -> None:
    """The bands are real limits, and a failure reports the same worst table."""
    output = _harness_on_scratch_header(
        tmp_path, [("SKY_TOLERANCES_DEGREES", '"stars.altitude_degrees", 0.005',
                    '"stars.altitude_degrees", 1e-12')]
    )
    exit_code, _, body = output.partition("\n")
    assert int(exit_code) == 1, body
    failures = _rows(body, FAIL_ROW)
    assert failures, body
    assert {row["field"] for row in failures} == {"stars.altitude_degrees"}, failures
    rows = {row["field"]: row for row in _rows(body, WORST_ROW)}
    assert rows["stars.altitude_degrees"]["band"] == "1.0e-12", rows["stars.altitude_degrees"]
    assert int(rows["stars.altitude_degrees"]["failures"]) == len(failures), rows
    assert len(rows) == len(_bands()), sorted(rows)
    assert "result FAIL" in body, body


def test_a_loosened_band_is_taken_from_the_header_not_from_main_c(tmp_path: Path) -> None:
    """Nothing in main.c hard-codes a tolerance: the printed band follows the header."""
    output = _harness_on_scratch_header(
        tmp_path, [("SKY_TOLERANCES_DEGREES", '"stars.azimuth_degrees", 0.005',
                    '"stars.azimuth_degrees", 1000.0')]
    )
    exit_code, _, body = output.partition("\n")
    assert int(exit_code) == 0, body
    rows = {row["field"]: row for row in _rows(body, WORST_ROW)}
    assert float(rows["stars.azimuth_degrees"]["band"]) == 1000.0, rows["stars.azimuth_degrees"]
    assert float(rows["stars.azimuth_degrees"]["usage"]) < 1.0, rows


@pytest.mark.parametrize(
    ("block", "old", "field"),
    [
        ("SKY_TWILIGHT_CLASS", '"civil"', "twilight.class"),
        ("SKY_MOON_PHASE_NAME", '"waxing gibbous"', "moon.phase_name"),
    ],
)
def test_categorical_comparisons_are_exact_string_equality(
    tmp_path: Path, block: str, old: str, field: str
) -> None:
    """A committed class or phase name changed by one word is a failure, not a soft match."""
    output = _harness_on_scratch_header(tmp_path, [(block, old, f"{old[:-1]}X\"")])
    exit_code, _, body = output.partition("\n")
    assert int(exit_code) == 1, body
    failures = [row for row in _rows(body, FAIL_ROW) if row["field"] == field]
    assert failures, body
    assert re.search(rf"FAIL field {re.escape(field)} .* band exact", body), body


def test_kepler_diagnostics_follow_the_model_iteration_counts(
    harness_run: tuple[str, str, int, Path],
) -> None:
    """The harness's own solve of E - e sin E = M, per body, against the Python model.

    Iteration counts are expected to agree exactly; the residuals are the harness's,
    recovered from the single-precision state the library returns, so they are only
    bounded by the same 1e-6 rad bound the model uses.
    """
    from skymodel import planets

    stdout, _, _, _ = harness_run
    rows = {row["name"]: row for row in _rows(stdout, KEPLER_ROW)}
    model: dict[str, int] = {}
    for record in json.loads(MODEL_OUTPUTS_JSON.read_text(encoding="utf-8"))["records"]:
        jd = float(record["jd"])
        for entry in record["planets"]:
            name = entry["name"]
            _a, eccentricity, _i, mean_longitude, perihelion, _node = planets.elements_at(name, jd)
            anomaly = planets.kepler_eccentric_anomaly(mean_longitude - perihelion, eccentricity)
            model[name] = max(model.get(name, 0), anomaly.iterations)

    assert set(rows) == set(model), sorted(rows)
    assert len({row["solves"] for row in rows.values()}) == 1, rows
    assert int(next(iter(rows.values()))["solves"]) == INSTANTS, rows
    mismatches = [
        (name, int(row["iterations"]), model[name])
        for name, row in rows.items()
        if int(row["iterations"]) != model[name]
    ]
    assert not mismatches, f"harness vs model Kepler iteration counts: {mismatches}"
    over_bound = [
        (name, float(row["residual"]))
        for name, row in rows.items()
        if float(row["residual"]) >= planets.KEPLER_CONVERGENCE_RADIANS
    ]
    assert not over_bound, f"Kepler residuals at or above the bound: {over_bound}"
    assert all(int(row["iterations"]) < planets.KEPLER_MAX_ITERATIONS for row in rows.values())


def test_make_test_c_builds_and_runs_the_harness() -> None:
    """The target the bead promises: `make test-c` passes and writes build/worst_errors.txt,
    and the committed bands in tests/vectors/sky_vectors.h are the bands of that live
    worst-error table, each field's worst error inside its band."""
    make = shutil.which("make")
    assert make is not None, "make is not on PATH"
    run = subprocess.run([make, "test-c"], capture_output=True, text=True, check=False, cwd=ROOT)
    assert run.returncode == 0, f"make test-c failed:\n{run.stdout}\n{run.stderr}"
    assert "result PASS" in run.stdout, run.stdout
    assert REPORT.is_file(), "make test-c did not write build/worst_errors.txt"
    rows = _rows(REPORT.read_text(encoding="utf-8"), WORST_ROW)
    assert rows == _rows(run.stdout, WORST_ROW)
    problems = _band_problems(rows)
    assert not problems, f"the live worst-error table misses a committed band: {problems}"


# The argv modes the harness accepts on top of its fixed sections: the six
# committed-field families of run_instant, plus the three diagnostic and identity
# sections.  The modes are how a folded gate runs one family against the real
# `make test-c` binary instead of scratch-building its own main.
SKY_VECTOR_MODES = ("time", "stars", "sun", "twilight", "moon", "planets")
SKY_SECTION_MODES = ("kepler", "speed", "jdlocal")

# The sub-check tallies the argument-free run declares for its two identity
# sections, as recorded by the baseline-gate snapshot
# (docs/reviews/N64P-18-gardening.md): a mode run must carry the same declared
# count its fixed-section run carries.
SPEED_SECTION_CHECKS = 29
JD_LOCAL_SECTION_CHECKS = 358


def _run_mode(executable: Path, build: Path, mode: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run([str(executable), mode], capture_output=True, text=True,
                          check=False, cwd=build)


def test_unknown_mode_names_itself_on_stderr_and_exits_one(
    harness_build: tuple[Path, Path],
) -> None:
    """The harness's own convention: an unknown mode is named on stderr and exits
    with the failure status, printing nothing on stdout."""
    executable, build = harness_build
    run = _run_mode(executable, build, "nosuchmode")
    assert run.returncode == 1, f"stdout:\n{run.stdout}\nstderr:\n{run.stderr}"
    assert "unknown mode nosuchmode" in run.stderr, run.stderr
    assert run.stdout == "", run.stdout


@pytest.mark.parametrize("mode", SKY_VECTOR_MODES)
def test_a_vector_mode_on_committed_vectors_prints_only_its_summary(
    harness_build: tuple[Path, Path], mode: str
) -> None:
    """A vector mode compares its own family and nothing else: on the committed
    vectors a passing run is the checks tally and the result line, and the tally
    is not zero, so the mode really compared something."""
    executable, build = harness_build
    run = _run_mode(executable, build, mode)
    assert run.returncode == 0, f"stdout:\n{run.stdout}\nstderr:\n{run.stderr}"
    assert not run.stderr, run.stderr
    lines = run.stdout.splitlines()
    assert len(lines) == 2, f"{mode} printed more than its summary:\n{run.stdout}"
    assert re.fullmatch(r"checks [1-9]\d* failures 0", lines[0]), run.stdout
    assert lines[1] == "result PASS", run.stdout


@pytest.mark.parametrize("mode", SKY_SECTION_MODES)
def test_a_section_mode_prints_only_its_own_section(harness_build: tuple[Path, Path],
                                                    mode: str) -> None:
    """A section mode prints exactly its section's rows -- the rows the
    argument-free run prints for that section, in the same order -- then the
    checks tally and the result line, and the tally is the section's declared
    count."""
    executable, build = harness_build
    run = _run_mode(executable, build, mode)
    assert run.returncode == 0, f"stdout:\n{run.stdout}\nstderr:\n{run.stderr}"
    assert not run.stderr, run.stderr
    lines = run.stdout.splitlines()
    assert lines[-1] == "result PASS", run.stdout
    counter = re.fullmatch(r"checks (\d+) failures 0", lines[-2])
    assert counter is not None, run.stdout
    body = lines[:-2]
    assert body, f"{mode} printed no rows of its own:\n{run.stdout}"
    declared = {
        "kepler": None,
        "speed": SPEED_SECTION_CHECKS,
        "jdlocal": JD_LOCAL_SECTION_CHECKS,
    }[mode]
    if declared is not None:
        assert int(counter.group(1)) == declared, (
            f"{mode} ran {counter.group(1)} checks, the declared {declared}"
        )
        section_row = {
            "speed": f"speed ladder checks {declared} failures 0",
            "jdlocal": f"jd-to-local checks {declared} failures 0",
        }[mode]
        assert section_row in body, f"{mode} did not declare its own tally:\n{run.stdout}"


def test_the_modes_partition_the_fixed_runs_checks(
    harness_build: tuple[Path, Path], harness_run: tuple[str, str, int, Path]
) -> None:
    """The nine modes together compare exactly what the argument-free run
    compares: their checks tallies sum to the fixed run's total, so no mode
    silently drops or duplicates a committed comparison."""
    executable, build = harness_build
    fixed_stdout, _, _, _ = harness_run
    fixed = re.search(r"^checks (\d+) failures (\d+)$", fixed_stdout, re.MULTILINE)
    assert fixed is not None, fixed_stdout
    assert fixed.group(2) == "0", fixed_stdout
    total = 0
    for mode in (*SKY_VECTOR_MODES, *SKY_SECTION_MODES):
        run = _run_mode(executable, build, mode)
        assert run.returncode == 0, f"{mode} failed:\n{run.stdout}\n{run.stderr}"
        counter = re.search(r"^checks (\d+) failures (\d+)$", run.stdout, re.MULTILINE)
        assert counter is not None, run.stdout
        assert counter.group(2) == "0", run.stdout
        total += int(counter.group(1))
    assert total == int(fixed.group(1)), (
        f"the modes compared {total} checks, the fixed run {fixed.group(1)}"
    )


def test_a_vector_mode_fails_when_its_committed_field_breaks(tmp_path: Path) -> None:
    """The vector modes are not vacuous: with the `jd` band broken in a scratch
    header, the `time` mode -- the mode that owns jd -- exits 1 with result FAIL
    and names the field, while a mode that does not own it stays green."""
    replacements = [("SKY_TOLERANCES_DAYS", '"jd", 1e-06', '"jd", 1e-12')]
    output = _harness_on_scratch_header(tmp_path, replacements, mode="time")
    exit_code, _, body = output.partition("\n")
    assert int(exit_code) == 1, body
    assert "result FAIL" in body, body
    failures = _rows(body, FAIL_ROW)
    assert failures and {row["field"] for row in failures} == {"jd"}, body

    output = _harness_on_scratch_header(tmp_path, replacements, mode="moon")
    exit_code, _, body = output.partition("\n")
    assert int(exit_code) == 0, body
    assert "result PASS" in body, body
