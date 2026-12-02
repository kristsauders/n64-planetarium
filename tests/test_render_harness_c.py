"""Host gate for the render harness, tests/c/render_main.c (docs/PLAN.md step 3 part 1).

`make test-c` compiles src/render/starfield.c with the src/sky/ units its link reaches
(coords.c for the trig wrappers, time.c for the angle normalization the look control
wraps through, observer.c for the horizon basis) plus tests/c/render_main.c into
build/c/render_harness and runs it.  This file is the pytest side of the same gate, and
it builds the identical set of translation units itself, so the render unit is checked
without paying for the whole sky library:

* every unit compiles warning-free under the library's own flags
  (`-std=c99 -Wall -Wextra -Werror -O2 -I .`), the link is clean, the binary exits 0,
  and stderr stays empty on the run -- nothing reaches stderr when -Werror is on;
* the harness prints one row per documented check, every row is a PASS, the printed
  counter says zero failures and the run ends in `result PASS`;
* the projection, the look control and the magnitude map each contribute the number of
  rows their harness declares, so a check that stopped being called is a gate failure
  rather than a shorter list nobody notices;
* the numbers the harness compares are real, not decorative: moving the harness's
  expected screen centre to (161, 121) makes exactly the centre row fail and prints the
  float32 position it measured, which is the screen centre to within the print precision
  named below; and recompiling the harness against a starfield.c whose size bounds are
  perturbed makes the magnitude rows fail with the perturbed sizes printed, in the
  direction and at the values the linear map says -- which is what proves the
  monotonicity and 1..3 px band rows on the normal build are load-bearing.

Run with `python3 -m pytest -q tests/test_render_harness_c.py` or as part of `make test`.
Only the host C compiler is used.
"""

import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
BUILD_DIR = ROOT / "build" / "c"
HARNESS = BUILD_DIR / "render_harness"

STARFIELD_C = ROOT / "src" / "render" / "starfield.c"
MAIN_C = ROOT / "tests" / "c" / "render_main.c"
# The src/sky/ units the render link reaches, the same three the Makefile names: the
# trig wrappers, the angle normalization, and the horizon basis coords.c calls.
SKY_LINK_SRCS = (
    ROOT / "src" / "sky" / "coords.c",
    ROOT / "src" / "sky" / "time.c",
    ROOT / "src" / "sky" / "observer.c",
)

HOST_CFLAGS = ("-std=c99", "-Wall", "-Wextra", "-Werror", "-O2")

# The screen centre and the magnitude map's size bounds, restated here so the gate can
# compare the harness's printed numbers against them rather than trusting the harness.
CENTRE_X = 160.0
CENTRE_Y = 120.0
MAG_DIM = 0.0
MAG_BRIGHT = 6.5
SIZE_MIN_PX = 1.0
SIZE_MAX_PX = 3.0

# The harness prints positions and sizes with `%.6f`, so half a printed ulp is 5e-7 of
# a pixel; 1e-6 px covers the print rounding and the float32 value under it while
# staying three orders below the 1e-3 px a wrong half-extent or a swapped axis costs.
TOL_PRINT_PX = 1e-6

# The smallest size step the magnitude sweep prints: the map walks the packed range
# linearly, so a 0.1 magnitude step is worth `size span / 6.5 * 0.1` px.  Printed
# neighbours must differ by that much (less two print roundings) for a monotonicity
# verdict to be observable at all.
def _step_px(size_min: float, size_max: float) -> float:
    return abs(size_max - size_min) / (MAG_BRIGHT - MAG_DIM) * 0.1


ROW_RE = re.compile(r"^(?P<state>PASS|FAIL) (?P<rest>.*)$")
COUNTER_RE = re.compile(
    r"^render harness checks (?P<checks>\d+) failures (?P<failures>\d+)$", re.MULTILINE
)
RESULT_RE = re.compile(r"^result (?P<result>PASS|FAIL)$", re.MULTILINE)

POSITION_DETAIL_RE = re.compile(
    r"got x=(?P<x>-?[0-9.]+) y=(?P<y>-?[0-9.]+) visible=(?P<visible>\d+)$"
)
BAND_DETAIL_RE = re.compile(r"vmag=(?P<vmag>-?[0-9.]+) size=(?P<size>-?[0-9.]+) out of \[1,3\]$")
STEP_DETAIL_RE = re.compile(
    r"vmag=(?P<vmag>-?[0-9.]+) size=(?P<size>-?[0-9.]+) > prev vmag=(?P<prev_vmag>-?[0-9.]+) "
    r"size=(?P<prev_size>-?[0-9.]+)$"
)
SIZE_DETAIL_RE = re.compile(r"vmag=(?P<vmag>-?[0-9.]+) size=(?P<size>-?[0-9.]+)$")

CENTRE_CHECKS = ("centre: look direction projects to (160, 120)",)
FOV_CHECKS = (
    "fov span: az +45 at alt 30 lands on the right half, visible",
    "fov span: az -45 at alt 30 lands on the left half, visible",
    "fov span: horizontal span is symmetric about column 160",
    "fov edge: +45 deg tangent-plane horizontal edge lands near x=319/320",
    "fov edge: -45 deg tangent-plane horizontal edge lands near x=0",
    "fov edge: az 233 at alt 30 is the last visible column (x <= 319)",
    "fov edge: az 234 at alt 30 projects past column 319, invisible",
    "fov edge: az 126 at alt 30 projects past column 0, invisible",
    "fov edge: alt +33.75 vertical edge lands near y=0, visible",
    "fov edge: alt -33.75 vertical edge lands near y=239/240",
    "fov direction: alt 45 at az 180 is drawn above the centre row",
    "fov direction: alt 15 at az 180 is drawn below the centre row",
    "fov direction: higher altitude means a smaller screen row",
)
CULL_CHECKS = (
    "cull: 91 deg from look direction is culled (visible 0)",
    "cull: 91 deg across the horizon is culled (visible 0)",
)
OFF_SCREEN_CHECKS = ("off-screen: az 0 alt 0 against look az 180 alt 30 is invisible",)
MAGNITUDE_CHECKS = (
    "magnitude: sweep stays within [1, 3] px",
    "magnitude: sweep is non-increasing in vmag",
    "magnitude: vmag 0.0 clamps to 3 px",
    "magnitude: vmag 6.5 clamps to 1 px",
    "magnitude: vmag below 0 clamps to 3 px",
    "magnitude: vmag above 6.5 clamps to 1 px",
)
VIEW_CHECKS = (
    "apply_view: azimuth wraps past 360",
    "apply_view: azimuth wraps below 0",
    "apply_view: a whole turn wraps back to the same azimuth",
    "apply_view: altitude clamps above 90",
    "apply_view: altitude clamps below 0",
    "apply_view: wraps azimuth and clamps altitude together",
    "apply_view: result azimuth in [0, 360) and altitude in [0, 90]",
)
CHECK_GROUPS = (
    ("centre", CENTRE_CHECKS),
    ("fov", FOV_CHECKS),
    ("cull", CULL_CHECKS),
    ("off-screen", OFF_SCREEN_CHECKS),
    ("magnitude", MAGNITUDE_CHECKS),
    ("apply_view", VIEW_CHECKS),
)
ALL_CHECKS = tuple(name for _group, names in CHECK_GROUPS for name in names)

# Longest names first, so a name that is a prefix of another cannot steal its row.
_NAMES_BY_LENGTH = sorted(ALL_CHECKS, key=len, reverse=True)


def _compiler() -> str:
    compiler = shutil.which("gcc") or shutil.which("cc")
    assert compiler is not None, (
        "no host C compiler on PATH: install gcc or run the render gate with "
        "make test-c CC=/path/to/cc"
    )
    return compiler


def _compile(build: Path, source: Path, object_file: Path) -> Path:
    """Compile one C file with the library's own flags and fail on any diagnostic."""
    completed = subprocess.run(
        [_compiler(), *HOST_CFLAGS, "-I", str(ROOT), "-c", str(source), "-o", str(object_file)],
        capture_output=True,
        text=True,
        check=False,
    )
    label = source if source.is_relative_to(ROOT) else source.name
    assert completed.returncode == 0, (
        f"{label} does not compile:\n{completed.stdout}{completed.stderr}"
    )
    assert not completed.stderr.strip(), f"{label} compiles with diagnostics:\n{completed.stderr}"
    return object_file


def _build(
    build: Path,
    *,
    starfield_source: Path = STARFIELD_C,
    main_source: Path = MAIN_C,
) -> Path:
    """Compile the render unit, the src/sky/ units it links against and the harness
    main into one build directory, then link them into build/render_harness."""
    build.mkdir(parents=True, exist_ok=True)
    objects = [
        _compile(build, source, build / f"{source.stem}.o")
        for source in (*SKY_LINK_SRCS, starfield_source, main_source)
    ]
    executable = build / "render_harness"
    link = subprocess.run(
        [_compiler(), *HOST_CFLAGS, "-o", str(executable), *[str(o) for o in objects], "-lm"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert link.returncode == 0, f"linking the render harness failed:\n{link.stdout}{link.stderr}"
    assert not link.stderr.strip(), f"linking the render harness warns:\n{link.stderr}"
    return executable


def _run(executable: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run([str(executable)], capture_output=True, text=True, check=False, cwd=ROOT)


def _check_name(rest: str) -> str:
    """The documented check name a row's text starts with, or "" when it starts with
    none of them."""
    return next((n for n in _NAMES_BY_LENGTH if rest == n or rest.startswith(f"{n} ")), "")


def _rows(stdout: str) -> list[dict[str, str]]:
    """Every PASS/FAIL row as (state, name, detail, line), the name matched against the
    set the harness documents so an unexpected row has an empty name."""
    rows = []
    for line in stdout.splitlines():
        match = ROW_RE.match(line)
        if match is None:
            continue
        rest = match["rest"]
        name = _check_name(rest)
        rows.append({
            "state": match["state"],
            "name": name,
            "detail": rest[len(name):].strip(),
            "line": line,
        })
    return rows


def _counters(stdout: str) -> tuple[int, int, str]:
    counter = COUNTER_RE.search(stdout)
    result = RESULT_RE.search(stdout)
    assert counter is not None, f"the render harness printed no counter row:\n{stdout}"
    assert result is not None, f"the render harness printed no result line:\n{stdout}"
    return int(counter["checks"]), int(counter["failures"]), result["result"]


def _scratch(build: Path, source: Path, replacements: tuple[tuple[str, str], ...]) -> Path:
    """A copy of one C source with each `old` replaced by `new`, written into `build`.

    Each replacement is asserted to have applied, so a scratch build can never silently
    fall back to the committed source it was meant to perturb.
    """
    text = source.read_text(encoding="utf-8")
    for old, new in replacements:
        assert old in text, f"{old!r} is not in {source.name}, so the scratch build is a no-op"
        text = text.replace(old, new, 1)
    scratch = build / f"scratch_{source.stem}.c"
    scratch.parent.mkdir(parents=True, exist_ok=True)
    scratch.write_text(text, encoding="utf-8")
    return scratch


def _run_scratch(
    tmp_path: Path,
    starfield_edits: tuple[tuple[str, str], ...] = (),
    main_edits: tuple[tuple[str, str], ...] = (),
) -> subprocess.CompletedProcess[str]:
    """Build the harness with one of its two sources perturbed, and run it."""
    build = tmp_path / "scratch"
    starfield = _scratch(build, STARFIELD_C, starfield_edits) if starfield_edits else STARFIELD_C
    main = _scratch(build, MAIN_C, main_edits) if main_edits else MAIN_C
    executable = _build(build, starfield_source=starfield, main_source=main)
    return _run(executable)


def _oracle_size(vmag: float, size_min: float, size_max: float) -> float:
    """The linear map starfield_magnitude_scale documents, in double, with the bounds a
    scratch build moved."""
    clamped = min(max(vmag, MAG_DIM), MAG_BRIGHT)
    fraction = (clamped - MAG_DIM) / (MAG_BRIGHT - MAG_DIM)
    return size_max - fraction * (size_max - size_min)


@pytest.fixture(scope="session")
def harness_output() -> str:
    """Build and run tests/c/render_main.c once per session, into build/c/.

    The objects and the binary land in the same directory and under the same names
    `make test-c` uses -- coords.o, time.o, observer.o, starfield.o, render_main.o and
    render_harness -- so the gate compiles exactly the translation units the console
    render layer is made of, with the same flags.  The assertion carries both streams,
    so a failing check prints its own measured numbers.
    """
    BUILD_DIR.mkdir(parents=True, exist_ok=True)
    executable = _build(BUILD_DIR)
    assert executable == HARNESS, executable
    run = _run(executable)
    assert run.returncode == 0, f"the render harness failed:\n{run.stdout}\n{run.stderr}"
    assert not run.stderr.strip(), f"the render harness writes stderr:\n{run.stderr}"
    return run.stdout


def test_render_harness_compiles_and_runs(tmp_path: Path) -> None:
    """The acceptance gate: every unit compiles warning-free, the link is clean, the
    binary runs and exits 0, and nothing reaches stderr on the way."""
    executable = _build(tmp_path)
    assert executable.is_file(), executable
    run = _run(executable)
    assert run.returncode == 0, f"the render harness failed:\n{run.stdout}\n{run.stderr}"
    assert not run.stderr.strip(), f"the render harness writes stderr:\n{run.stderr}"
    checks, failures, result = _counters(run.stdout)
    assert failures == 0, f"the render harness failed its own checks:\n{run.stdout}"
    assert result == "PASS", run.stdout
    assert checks == len(ALL_CHECKS), f"the harness walked {checks} checks, {ALL_CHECKS} expected"
    assert all(row["state"] == "PASS" for row in _rows(run.stdout)), run.stdout


def test_render_harness_is_self_contained_portable_c() -> None:
    """No test framework, no JSON, no network: the harness reaches the render header,
    the sky header and libc math and stdio only."""
    text = MAIN_C.read_text(encoding="utf-8")
    includes = re.findall(r'^\s*#\s*include\s+[<"]([^">]+)[">]', text, re.MULTILINE)
    assert "src/render/starfield.h" in includes, includes
    assert "src/sky/sky.h" in includes, includes
    for forbidden in ("json", "curl", "socket", "popen", "system(", "TODO", "FIXME",
                      "placeholder", "skyfield", "libdragon", "dragon.h"):
        assert forbidden not in text, f"tests/c/render_main.c reaches {forbidden}"
    for entry_point in ("starfield_project(", "starfield_apply_view(",
                        "starfield_magnitude_scale("):
        assert entry_point in text, f"the harness never calls {entry_point[:-1]}"


@pytest.mark.parametrize("name", ALL_CHECKS)
def test_harness_prints_exactly_the_documented_check_set(harness_output: str, name: str) -> None:
    """One row per documented check, and no row this gate does not know about."""
    rows = _rows(harness_output)
    assert sum(1 for row in rows if row["name"] == name) == 1, (
        f"{name!r} printed {sum(1 for row in rows if row['name'] == name)} rows, "
        "exactly one expected"
    )


def test_projection_harness_reports_all_cases_pass(harness_output: str) -> None:
    """Every row of the projection, cull and off-screen groups is a PASS, and the run
    ends with zero failures."""
    rows = _rows(harness_output)
    checks, failures, result = _counters(harness_output)
    assert (checks, failures, result) == (len(ALL_CHECKS), 0, "PASS"), harness_output

    unknown = [row["line"] for row in rows if row["name"] == ""]
    assert not unknown, f"the harness printed rows this gate does not know: {unknown}"

    for group, names in CHECK_GROUPS:
        group_rows = [row for row in rows if row["name"] in names]
        assert len(group_rows) == len(names), (
            f"the {group} group printed {len(group_rows)} rows, {len(names)} expected: "
            f"{[row['line'] for row in group_rows]}"
        )
        missed = [row["line"] for row in group_rows if row["state"] != "PASS"]
        assert not missed, f"the {group} group has failing rows: {missed}"


def test_magnitude_mapping_harness_within_bounds(harness_output: str) -> None:
    """The magnitude group -- the [1, 3] px band, the non-increasing sweep and the four
    packed-range endpoint clamps -- is all PASS on the committed map."""
    rows = {row["name"]: row for row in _rows(harness_output) if row["name"] in MAGNITUDE_CHECKS}
    assert set(rows) == set(MAGNITUDE_CHECKS), sorted(set(MAGNITUDE_CHECKS) - set(rows))
    missed = [row["line"] for row in rows.values() if row["state"] != "PASS"]
    assert not missed, f"failing magnitude rows: {missed}"


@pytest.mark.parametrize(
    ("expectation", "moved"),
    [
        ("float_close(screen.x, 160.0f, CENTRE_EPS)", "float_close(screen.x, 161.0f, CENTRE_EPS)"),
        ("float_close(screen.y, 120.0f, CENTRE_EPS)", "float_close(screen.y, 121.0f, CENTRE_EPS)"),
    ],
)
def test_centre_projection_prints_the_screen_centre(
    tmp_path: Path, expectation: str, moved: str
) -> None:
    """The centre row's numbers, read off a harness whose own expectation was moved one
    pixel off the centre so it prints what it measured.

    Moving one of the two centre expectations is the perturbation: exactly the centre
    row fails, and the position it prints is the float32 projection of a star at the
    look direction -- the screen centre to within the print rounding.
    """
    run = _run_scratch(tmp_path, main_edits=((expectation, moved),))
    assert run.returncode == 1, f"a moved centre expectation still passed:\n{run.stdout}"
    assert not run.stderr.strip(), run.stderr

    centre = [row for row in _rows(run.stdout) if row["name"] == CENTRE_CHECKS[0]]
    assert len(centre) == 1, run.stdout
    assert centre[0]["state"] == "FAIL", centre[0]["line"]
    failed = [row["name"] for row in _rows(run.stdout) if row["state"] == "FAIL"]
    assert failed == list(CENTRE_CHECKS), failed

    detail = POSITION_DETAIL_RE.search(centre[0]["detail"])
    assert detail is not None, centre[0]["line"]
    x, y, visible = float(detail["x"]), float(detail["y"]), int(detail["visible"])
    assert visible == 1, centre[0]["line"]
    assert abs(x - CENTRE_X) <= TOL_PRINT_PX, (
        f"the look direction projects to x={x}, want the {CENTRE_X} screen centre "
        f"within {TOL_PRINT_PX} px"
    )
    assert abs(y - CENTRE_Y) <= TOL_PRINT_PX, (
        f"the look direction projects to y={y}, want the {CENTRE_Y} screen centre "
        f"within {TOL_PRINT_PX} px"
    )


@pytest.mark.parametrize("vmag", (0.1, 3.0, 6.5))
def test_sweep_sizes_are_the_linear_map_of_the_compiled_bounds(tmp_path: Path, vmag: float) -> None:
    """The magnitude rows compare real numbers: recompiling src/render/starfield.c with
    STARFIELD_SIZE_MIN moved to 4 px turns the sweep into an increasing one and prints
    the size at every sample, which is the linear map of the perturbed bounds.

    The band and monotonicity rows that PASS on the committed map are the same rows this
    perturbation makes fail, with printed neighbours one map step apart -- so their
    verdict on the committed build is a numeric one, not a name the harness prints.
    """
    size_min = 4.0
    bound_edit = (
        "#define STARFIELD_SIZE_MIN 1.0f",
        f"#define STARFIELD_SIZE_MIN {size_min}f",
    )
    run = _run_scratch(tmp_path, starfield_edits=(bound_edit,))
    assert run.returncode == 1, f"an increasing magnitude map still passed:\n{run.stdout}"
    assert not run.stderr.strip(), run.stderr

    rows = _rows(run.stdout)
    band = [
        BAND_DETAIL_RE.match(row["detail"])
        for row in rows
        if row["name"] == "magnitude: sweep stays within [1, 3] px" and row["state"] == "FAIL"
    ]
    step = [
        STEP_DETAIL_RE.match(row["detail"])
        for row in rows
        if row["name"] == "magnitude: sweep is non-increasing in vmag" and row["state"] == "FAIL"
    ]
    assert all(match is not None for match in band), [row["line"] for row in rows][:8]
    assert all(match is not None for match in step), [row["line"] for row in rows][:8]

    want = _oracle_size(vmag, size_min, SIZE_MAX_PX)
    printed = [m for m in band if m is not None and abs(float(m["vmag"]) - vmag) <= 1e-4]
    assert printed, f"the harness printed no band failure at vmag {vmag}"
    assert abs(float(printed[0]["size"]) - want) <= TOL_PRINT_PX, (
        f"vmag {vmag} printed size {printed[0]['size']}, the map of the perturbed bounds "
        f"says {want}, tolerance {TOL_PRINT_PX}"
    )

    pairs = [m for m in step if m is not None and abs(float(m["vmag"]) - vmag) <= 1e-4]
    assert pairs, f"the harness printed no monotonicity failure at vmag {vmag}"
    got, previous = float(pairs[0]["size"]), float(pairs[0]["prev_size"])
    assert got > previous, f"vmag {vmag}: {got} is not above the previous {previous}"
    assert got - previous >= _step_px(size_min, SIZE_MAX_PX) - 2 * TOL_PRINT_PX, (
        f"vmag {vmag}: {previous} -> {got} is a smaller step than the linear map's "
        f"{_step_px(size_min, SIZE_MAX_PX)} px per 0.1 magnitude"
    )


@pytest.mark.parametrize(("vmag", "name"), [(0.0, "magnitude: vmag 0.0 clamps to 3 px"),
                                            (-1.46, "magnitude: vmag below 0 clamps to 3 px")])
def test_endpoint_clamps_follow_the_compiled_size_bound(
    tmp_path: Path, vmag: float, name: str
) -> None:
    """The packed-range clamps read the compiled bound, not a number typed into the
    harness: moving STARFIELD_SIZE_MAX to 2.5 px moves every printed size at the dim end
    onto the bound it is clamped to, and leaves the bright end's 1 px clamps passing."""
    size_max = 2.5
    bound_edit = (
        "#define STARFIELD_SIZE_MAX 3.0f",
        f"#define STARFIELD_SIZE_MAX {size_max}f",
    )
    run = _run_scratch(tmp_path, starfield_edits=(bound_edit,))
    assert run.returncode == 1, f"a moved size bound still passed:\n{run.stdout}"
    assert not run.stderr.strip(), run.stderr

    rows = {row["name"]: row for row in _rows(run.stdout) if row["name"] in MAGNITUDE_CHECKS}
    assert set(rows) == set(MAGNITUDE_CHECKS), sorted(rows)
    moved_end = [row for row in rows.values() if row["state"] == "FAIL"]
    assert {row["name"] for row in moved_end} == {
        "magnitude: vmag 0.0 clamps to 3 px",
        "magnitude: vmag below 0 clamps to 3 px",
    }, [row["line"] for row in moved_end]

    row = rows[name]
    detail = SIZE_DETAIL_RE.search(row["detail"])
    assert detail is not None, row["line"]
    assert abs(float(detail["vmag"]) - vmag) <= 1e-4, row["line"]
    want = _oracle_size(vmag, SIZE_MIN_PX, size_max)
    assert abs(float(detail["size"]) - want) <= TOL_PRINT_PX, (
        f"vmag {vmag} printed size {detail['size']}, the map of the {size_max} px bound "
        f"says {want}, tolerance {TOL_PRINT_PX}"
    )
    for other in ("magnitude: vmag 6.5 clamps to 1 px", "magnitude: vmag above 6.5 clamps to 1 px"):
        assert rows[other]["state"] == "PASS", rows[other]["line"]
