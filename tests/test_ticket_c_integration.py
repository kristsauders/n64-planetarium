"""End-to-end gate for the C-port ticket (N64P-2, docs/PLAN.md step 2).

The per-area files each check one ``src/sky/`` module and the Makefile files each
check one target's recipe text.  This file checks the three things the ticket
delivers that no single-module test checks together:

1. **The published accuracy numbers are the numbers the host C gate measured.**
   ``make test-c`` is run for real, every band the generated header commits shows
   up in its worst-error table with 0 failures at all three sites, and every row
   of the C table in ``docs/ACCURACY.md`` -- and every quantity of the README
   summary of it -- is re-read against that run.  ``tests/test_accuracy_doc.py``
   compares the table with the committed bands; nothing else compares it with a
   live measurement, so a documentation edit that restates a number is caught here.
2. **The cross gate yields a linkable MIPS binary, not only a plausible recipe.**
   ``make cross`` is run for real and its artifacts are inspected: every
   ``src/sky/`` unit has a MIPS object, the linked ELF is big-endian MIPS under
   the o64 ABI the VR4300 needs, no symbol is left undefined, the float32 trig the
   library calls is defined text (so it came from the linked ``libm``), and one
   entry point per library area is in it.  A stub that reached for libdragon, or a
   link that only looked right because the check was textual, fails here.
3. **The step-0 sign fix reached the ported time layer.**  The committed GMST band
   is 1e-5 hours (36 ms) while the precession sign fix moves the window endpoints
   by 2.4e-7 s of sidereal time, so the vector bands cannot see it.  This compiles
   ``src/sky/time.c`` into a probe, feeds it the committed endpoint Julian dates and
   compares them with :func:`skymodel.timeutils.gmst_hours` to 1e-12 hours -- about
   50 times tighter than the gap the pre-fix signs leave -- and reads the Horner
   nesting in the source itself.

Everything is offline and deterministic: the committed vectors and ``data/``, fixed
instants, and one shared run of each gate target per session.  ``make test`` is never
invoked here, because that would start a pytest run inside this one.

Run with: ``python3 -m pytest -q tests/test_ticket_c_integration.py``.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
SKY_DIR = ROOT / "src" / "sky"
ACCURACY_PATH = ROOT / "docs" / "ACCURACY.md"
README_PATH = ROOT / "README.md"
VECTOR_DIR = ROOT / "tests" / "vectors"
INSTANTS_JSON = VECTOR_DIR / "instants.json"
MODEL_OUTPUTS_JSON = VECTOR_DIR / "model_outputs.json"
WORST_REPORT = ROOT / "build" / "worst_errors.txt"
CROSS_BUILD_DIR = ROOT / "build" / "mips"
CROSS_ELF = CROSS_BUILD_DIR / "mips_stub.elf"

if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from skymodel import timeutils  # noqa: E402

HOST_CFLAGS = ("-std=c99", "-Wall", "-Wextra", "-Werror", "-O2")

#: The checks ``make test-c`` runs: 20 instants at 3 sites, every committed
#: field, plus the N64P-8 identity rows (the speed ladder, its repeated
#: 3600x near-2050 clamp run and the JD-to-local readout) that carry no
#: published band.
CHECK_TOTAL = 16787

#: The checks the harness runs outside the worst-error table: the categorical
#: string comparisons (the twilight class at all 3 sites and the Moon's phase
#: name at Beacon) and the N64P-8 identity rows, whose expectations are
#: arithmetic or reference-derived rather than committed vectors.
UNBANDED_CHECKS = 467

#: The sites the harness compares at: Beacon and both cross-check sites.
SITES = ("beacon", "arctic", "antarctic")

#: The cross-compiled units the cross gate must produce objects for.
CROSS_UNITS = (
    "time",
    "localtime",
    "coords",
    "observer",
    "sun",
    "moon",
    "planets",
    "twilight",
    "mips_stub",
)

#: The float32 trig ``src/sky/`` calls, all of which the linked libm must define.
TRIG_SYMBOLS = ("sinf", "cosf", "atan2f", "asinf", "sqrtf")

#: One entry point per area of the library, as the linked ELF exports them.
AREA_SYMBOLS = (
    "sky_time_build",
    "sky_altaz_from_equatorial",
    "sky_observer_horizon_basis",
    "sky_sun_apparent_position",
    "sky_moon_geocentric_position",
    "sky_planet_altaz",
    "sky_twilight_class",
)

#: ELF identity of the VR4300 target: EM_MIPS, ELFCLASS32 (the o64 ABI), big endian.
ELF_MAGIC = b"\x7fELF"
EM_MIPS = 8
ELFCLASS32 = 1
ELF_BIG_ENDIAN = 2

#: Header of the C worst-error table in docs/ACCURACY.md.
C_WORST_HEADER = ("c field", "worst error", "band", "worst at")

#: The README summary rows, as (row label as written, the C field its number quotes).
README_C_ROWS: tuple[tuple[str, str], ...] = (
    ("sidereal time", "lst_hours"),
    ("Julian date", "jd"),
    ("stars", "stars.azimuth_degrees"),
    ("Sun", "sun.azimuth_degrees"),
    ("Moon", "moon.phase_angle_degrees"),
    ("planets", "planets.azimuth_degrees"),
    ("twilight", "twilight.sun_altitude_degrees"),
)

#: Tolerance between the C GMST and the Python reference GMST, in hours of sidereal
# time.  Both sides are host doubles fed the same Julian date, and the ported series
# is transcribed term for term, so they agree bit for bit at the endpoints; 1e-12
# hours is 3.6 ns of sidereal time and leaves 4 orders of magnitude for a real
# transcription slip, which is what this check is for.
GMST_TOLERANCE_HOURS = 1e-12

#: A worst-case lower bound on the sidereal-time gap the pre-fix signs leave at the
# window endpoints, in hours.  Closed form from the ported coefficients below.
SIGN_FIX_GAP_FLOOR_HOURS = 5e-11

WORST_ROW = re.compile(
    r"worst field (?P<field>\S+) kind (?P<kind>absolute|relative) error (?P<error>\S+) "
    r"band (?P<band>\S+) band_used (?P<band_used>\S+) checks (?P<checks>\d+) "
    r"failures (?P<failures>\d+) worst_at instant (?P<instant>\S*) site (?P<site>\S*) "
    r"body (?P<body>.*)$"
)
CELL = re.compile(r"^\|(?P<body>.*)\|$")
NUMBER = re.compile(r"[-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?")
DEFINE = re.compile(r"^#define\s+(?P<name>SKYTIME_PRECESSION_ARCSEC_[A-Z]+)\s+(?P<value>\S+)", re.M)
HORNER_STEP = re.compile(
    r"(?P<sign>[+-])\s*SKYTIME_PRECESSION_ARCSEC_"
    r"(?P<term>QUINTIC|QUARTIC|CUBIC|QUAD|LINEAR|CONST)"
)


def _base_env() -> dict[str, str]:
    env = dict(os.environ)
    env.pop("PYTHONPATH", None)
    return env


def _require_make() -> None:
    probe = subprocess.run(["make", "--version"], cwd=ROOT, capture_output=True, text=True)
    if probe.returncode != 0:
        pytest.skip("make is not available")


def _run_make(*args: str) -> subprocess.CompletedProcess[str]:
    _require_make()
    return subprocess.run(
        ["make", *args], cwd=ROOT, capture_output=True, text=True, env=_base_env()
    )


def _cells(line: str) -> list[str] | None:
    match = CELL.match(line.strip())
    if match is None:
        return None
    return [cell.strip() for cell in match.group("body").split("|")]


def _table(text: str, header_first_cell: str) -> list[list[str]]:
    """The rows of the markdown table whose first header cell is *header_first_cell*."""
    lines = text.splitlines()
    for index, line in enumerate(lines):
        cells = _cells(line)
        if cells is None or cells[0].lower() != header_first_cell:
            continue
        rows: list[list[str]] = []
        for following in lines[index + 2 :]:
            following_cells = _cells(following)
            if following_cells is None:
                break
            rows.append(following_cells)
        return rows
    raise AssertionError(f"no table headed {header_first_cell!r} in the document")


def _numbers(cell: str) -> list[float]:
    return [float(match) for match in NUMBER.findall(cell)]


def _collapsed(text: str) -> str:
    """*text* with every run of whitespace replaced by one space, so a sentence that the
    documents wrap across lines can be compared with a measured phrase."""
    return " ".join(text.split())


def _worst_rows(output: str) -> dict[str, dict[str, str]]:
    """The harness's worst-error rows, keyed by field."""
    rows: dict[str, dict[str, str]] = {}
    for line in output.splitlines():
        match = WORST_ROW.match(line.strip())
        if match is not None:
            rows[match.group("field")] = match.groupdict()
    return rows


def _committed_bands() -> dict[str, float]:
    document = json.loads(MODEL_OUTPUTS_JSON.read_text(encoding="utf-8"))
    bands: dict[str, float] = {}
    for table in (
        "tolerances_days",
        "tolerances_degrees",
        "tolerances_hours",
        "tolerances_relative",
        "tolerances_unitless",
    ):
        bands.update(document[table])
    return bands


def _endpoint_instants() -> tuple[str, str]:
    """The first and last instant of the committed vector window: 1950 and 2049."""
    instants = json.loads(INSTANTS_JSON.read_text(encoding="utf-8"))["instants"]
    endpoints = (instants[0], instants[-1])
    assert endpoints[0].startswith("1950-01-01"), endpoints
    assert endpoints[1].startswith("2049-12-31"), endpoints
    return endpoints


def _endpoint_jds() -> list[float]:
    """The committed Julian dates of the two window endpoints, as the C port reads them."""
    endpoints = _endpoint_instants()
    document = json.loads(MODEL_OUTPUTS_JSON.read_text(encoding="utf-8"))
    by_instant = {record["instant"]: record["jd"] for record in document["records"]}
    band = document["tolerances_days"]["jd"]
    jds: list[float] = []
    for instant in endpoints:
        jd = by_instant[instant]
        moment = datetime.strptime(instant, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
        built = timeutils.julian_date_from_utc(moment)
        # Tolerance: the committed jd band, 1e-6 day (86 ms) -- the same margin
        # make test-c compares the ported JD chain against.
        assert abs(built - jd) < band, (instant, built, jd, band)
        jds.append(jd)
    return jds


def _port_coefficients() -> dict[str, float]:
    """The precession-in-RA coefficients src/sky/time.c declares, as written."""
    return {
        match.group("name"): float(match.group("value"))
        for match in DEFINE.finditer((SKY_DIR / "time.c").read_text(encoding="utf-8"))
    }


def _pre_fix_coefficients(coefficients: dict[str, float]) -> dict[str, float]:
    """*coefficients* as the pre-fix model read them: cubic and quartic terms subtracted."""
    broken = dict(coefficients)
    broken["SKYTIME_PRECESSION_ARCSEC_CUBIC"] = -broken["SKYTIME_PRECESSION_ARCSEC_CUBIC"]
    broken["SKYTIME_PRECESSION_ARCSEC_QUARTIC"] = -broken["SKYTIME_PRECESSION_ARCSEC_QUARTIC"]
    return broken


def _port_gmst_hours(jd: float, coefficients: dict[str, float]) -> float:
    """The ported GMST chain recomposed in Python from *coefficients*.

    The ERO term, the ``/ 54000`` conversion and the hour wrap are applied in the order
    :func:`skymodel.timeutils.gmst_hours` applies them; only the precession series comes
    from ``src/sky/time.c``, which is what lets the same chain be built with the pre-fix
    signs for the sensitivity comparison.
    """
    jd_ut1 = jd + timeutils.dut1_seconds() / timeutils.SECONDS_PER_DAY
    days = jd_ut1 - timeutils.J2000_JD
    era_hours = (
        timeutils._ERA_TURNS_AT_J2000 + timeutils._ERA_TURNS_PER_DAY * days
    ) % 1.0 * timeutils.HOURS_PER_DAY
    t_centuries = days / timeutils.JULIAN_CENTURY_DAYS
    arcseconds = (
        coefficients["SKYTIME_PRECESSION_ARCSEC_CONST"]
        + coefficients["SKYTIME_PRECESSION_ARCSEC_LINEAR"] * t_centuries
        + coefficients["SKYTIME_PRECESSION_ARCSEC_QUAD"] * t_centuries**2
        + coefficients["SKYTIME_PRECESSION_ARCSEC_CUBIC"] * t_centuries**3
        + coefficients["SKYTIME_PRECESSION_ARCSEC_QUARTIC"] * t_centuries**4
        + coefficients["SKYTIME_PRECESSION_ARCSEC_QUINTIC"] * t_centuries**5
    )
    return timeutils.normalize_hours(era_hours + arcseconds / timeutils._ARCSEC_PER_HOUR)


@pytest.fixture(scope="session")
def host_gate_run() -> str:
    """One real ``make test-c``, shared by the tests that read its measurement."""
    run = _run_make("test-c")
    assert run.returncode == 0, f"make test-c failed:\n{run.stdout}\n{run.stderr}"
    return run.stdout


@pytest.fixture(scope="session")
def cross_gate_run() -> subprocess.CompletedProcess[str]:
    """One real ``make cross``, shared by the tests that inspect its artifacts."""
    run = _run_make("cross")
    if run.returncode != 0 and "cross compiler" in run.stderr:
        pytest.skip(f"no MIPS cross compiler here, so make cross built nothing: {run.stderr}")
    assert run.returncode == 0, f"make cross failed:\n{run.stdout}\n{run.stderr}"
    return run


def _nm_path() -> str:
    """The cross gate's symbol checker, as the Makefile resolves CROSS_NM."""
    toolchain = os.environ.get("CROSS_NM") or os.environ.get("N64_INST", "/opt/libdragon")
    if not toolchain.endswith("mips64-elf-nm"):
        toolchain = f"{toolchain}/bin/mips64-elf-nm"
    assert Path(toolchain).is_file(), f"{toolchain} does not exist"
    return toolchain


def _symbols(output: str) -> dict[str, str]:
    """nm output as {symbol name: symbol type}, for the lines that name a symbol."""
    table: dict[str, str] = {}
    for line in output.splitlines():
        parts = line.split()
        if len(parts) >= 3 and len(parts[-2]) == 1 and parts[-2].isalpha():
            table[parts[-1]] = parts[-2]
    return table


@pytest.fixture(scope="session")
def cross_symbols(cross_gate_run: subprocess.CompletedProcess[str]) -> str:
    """The full symbol table of the linked MIPS ELF, as the cross gate's nm reports it."""
    nm = _nm_path()
    listed = subprocess.run(
        [nm, str(CROSS_ELF)], cwd=ROOT, capture_output=True, text=True, check=False
    )
    assert listed.returncode == 0, f"{nm} {CROSS_ELF} failed: {listed.stderr}"
    return listed.stdout


def _totals(output: str) -> tuple[int, int]:
    """The harness's own (checks, failures) totals line."""
    matches = re.findall(r"^checks (\d+) failures (\d+)$", output, re.M)
    assert matches, f"no checks/failures total line in:\n{output}"
    totals = {(int(checks), int(failures)) for checks, failures in matches}
    assert len(totals) == 1, totals
    return next(iter(totals))


# ---------------------------------------------------------------------------
# 1. The host C gate ran on the committed vectors, and the docs quote its numbers
# ---------------------------------------------------------------------------


def test_host_gate_measures_every_committed_field_with_zero_failures(
    host_gate_run: str,
) -> None:
    """make test-c compares every committed band, at 20 instants and at each of 3 sites."""
    checks, failures = _totals(host_gate_run)
    assert failures == 0, host_gate_run
    assert checks == CHECK_TOTAL, f"the harness ran {checks} checks, not {CHECK_TOTAL}"
    rows = _worst_rows(host_gate_run)
    bands = _committed_bands()
    assert set(rows) == set(bands), (
        f"harness fields {sorted(rows)} are not the committed fields {sorted(bands)}"
    )
    for field, row in sorted(rows.items()):
        error = float(row["error"])
        band = float(row["band"])
        assert band == bands[field], (field, band, bands[field])
        assert int(row["failures"]) == 0, (field, row)
        assert int(row["checks"]) > 0, (field, row["checks"])
        # Beacon-only fields (the catalogue vmag copy, the Moon's phase quantities,
        # the twilight class) report no site; every other worst came from a named site.
        assert row["site"] in SITES or row["site"] == "-", (field, row["site"])
        # Tolerance: the worst error sits strictly inside the band it is judged by, and
        # no field may reach 90% of its band, so a band cannot be loosened to hide a
        # drift without a test noticing.
        assert 0.0 <= error < band, (field, error, band)
        assert float(row["band_used"]) < 0.9, (field, row["band_used"])
    measured = sum(int(row["checks"]) for row in rows.values())
    # Tolerance: the worst-error table accounts for every numeric field's checks, and the
    # run's total falls short of it only by the comparisons that carry no published band:
    # the categorical string comparisons and the N64P-8 identity rows, UNBANDED_CHECKS of
    # them in all.
    assert measured <= checks, (measured, checks)
    assert 0 <= checks - measured <= UNBANDED_CHECKS, (measured, checks)


def test_accuracy_doc_c_table_is_the_table_the_run_printed(host_gate_run: str) -> None:
    """Each C worst-error row in docs/ACCURACY.md equals the live make test-c row for that field."""
    rows = _worst_rows(host_gate_run)
    checks, failures = _totals(host_gate_run)
    text = ACCURACY_PATH.read_text(encoding="utf-8")
    table = _table(text, "c field")
    assert len(table) == len(rows), f"the C table has {len(table)} rows for {len(rows)} fields"
    for cells in table:
        field = cells[0].strip("`")
        assert field in rows, f"the C table names {field}, which the harness does not measure"
        row = rows[field]
        doc_kind = "absolute" if cells[1].startswith("abs") else "relative"
        assert doc_kind == row["kind"], (field, cells[1], row["kind"])
        # Tolerance: exact float equality on the printed value.  Both sides carry the
        # harness's own 4-significant-digit rendering, so a restated number differs.
        assert _numbers(cells[1])[0] == float(row["error"]), (field, cells[1], row["error"])
        assert _numbers(cells[2])[0] == float(row["band"]), (field, cells[2], row["band"])
        if row["site"] in SITES:
            assert row["instant"] in cells[3] and row["site"] in cells[3], (field, cells[3], row)
        else:
            assert str(row["checks"]) in cells[3], (field, cells[3], row)
    quoted = f"{checks // 1000} {checks % 1000:03d} checks, {failures} failures"
    assert quoted in _collapsed(text), f"docs/ACCURACY.md does not quote the totals as {quoted!r}"


def test_worst_error_report_on_disk_agrees_with_the_console_run(host_gate_run: str) -> None:
    """The file the accuracy doc cites is the same measurement the console printed."""
    assert WORST_REPORT.is_file(), f"make test-c wrote no {WORST_REPORT}"
    written = WORST_REPORT.read_text(encoding="utf-8")
    assert _totals(written) == _totals(host_gate_run), (
        "build/worst_errors.txt and the console disagree on the run totals"
    )
    assert _worst_rows(written) == _worst_rows(host_gate_run), (
        "build/worst_errors.txt and the console disagree on a worst-error row"
    )


def test_readme_c_summary_quotes_the_live_run(host_gate_run: str) -> None:
    """README's grouped C summary is the live run's numbers, per the field it names."""
    rows = _worst_rows(host_gate_run)
    checks, failures = _totals(host_gate_run)
    readme = README_PATH.read_text(encoding="utf-8")
    table = _table(readme, "quantity")
    assert len(table) == len(README_C_ROWS), [cells[0] for cells in table]
    for cells, (label, field) in zip(table, README_C_ROWS, strict=True):
        assert cells[0].startswith(label), (cells[0], label)
        assert field in rows, f"README row {label!r} names no measured field {field}"
        row = rows[field]
        assert _numbers(cells[1])[0] == float(row["error"]), (label, cells[1], row["error"])
        assert _numbers(cells[2])[0] == float(row["band"]), (label, cells[2], row["band"])
    quoted = f"{checks // 1000} {checks % 1000:03d} checks with {failures} failures"
    assert quoted in _collapsed(readme), quoted


# ---------------------------------------------------------------------------
# 2. The cross gate yields a linkable MIPS binary, not only a plausible recipe
# ---------------------------------------------------------------------------


def test_cross_gate_compiles_every_library_unit_without_diagnostics(
    cross_gate_run: subprocess.CompletedProcess[str],
) -> None:
    """Every src/sky/ unit and the stub main have a MIPS object from the real cross run."""
    units = sorted(path.stem for path in SKY_DIR.glob("*.c"))
    assert units == sorted(unit for unit in CROSS_UNITS if unit != "mips_stub"), units
    missing = [unit for unit in CROSS_UNITS if not (CROSS_BUILD_DIR / f"{unit}.o").is_file()]
    assert not missing, f"make cross wrote no MIPS object for {missing}\n{cross_gate_run.stdout}"
    assert not cross_gate_run.stderr.strip(), (
        f"make cross compiled with diagnostics:\n{cross_gate_run.stderr}"
    )
    assert "reports no undefined symbol" in cross_gate_run.stdout, cross_gate_run.stdout


def test_cross_gate_elf_is_a_big_endian_mips_binary_of_the_o64_abi(
    cross_gate_run: subprocess.CompletedProcess[str],
) -> None:
    """The linked artifact is a 32-bit big-endian MIPS ELF: what the VR4300 can run."""
    assert CROSS_ELF.is_file(), f"make cross produced no {CROSS_ELF}: {cross_gate_run.stderr}"
    header = CROSS_ELF.read_bytes()[:20]
    assert header[:4] == ELF_MAGIC, header
    endianness = "little" if header[5] == 1 else "big"
    machine = int.from_bytes(header[18:20], endianness)
    assert machine == EM_MIPS, f"{CROSS_ELF} is ELF machine {machine}, not EM_MIPS ({EM_MIPS})"
    assert header[4] == ELFCLASS32, (
        f"{CROSS_ELF} is ELF class {header[4]}, not ELFCLASS32 ({ELFCLASS32}): "
        "the o64 ABI the cross gate compiles for is 32-bit"
    )
    assert header[5] == ELF_BIG_ENDIAN, (
        f"{CROSS_ELF} is {endianness}-endian, and the N64's VR4300 is big-endian"
    )


def test_cross_gate_elf_leaves_no_symbol_undefined() -> None:
    """The cross gate's own symbol checker, run again on the artifact it linked."""
    undefined = subprocess.run(
        [_nm_path(), "-u", str(CROSS_ELF)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert undefined.returncode == 0, undefined.stderr
    assert not undefined.stdout.strip(), (
        f"{CROSS_ELF} has undefined symbols, so it would not run on the console:\n"
        f"{undefined.stdout}"
    )


def test_cross_gate_elf_defines_the_trig_and_one_entry_point_per_area(
    cross_symbols: str,
) -> None:
    """The float32 trig and every area's entry point are defined text in the linked ELF."""
    defined = {name for name, kind in _symbols(cross_symbols).items() if kind == "T"}
    missing_trig = [symbol for symbol in TRIG_SYMBOLS if symbol not in defined]
    assert not missing_trig, (
        f"{CROSS_ELF} does not define the trig the library calls: {missing_trig}"
    )
    missing_area = [symbol for symbol in AREA_SYMBOLS if symbol not in defined]
    assert not missing_area, f"{CROSS_ELF} does not define one entry point per area: {missing_area}"
    assert "main" in defined, f"{CROSS_ELF} has no main, so the stub main was not linked in"
    rom_only = sorted(
        name for name in defined if "dragon" in name.lower() or "n64" in name.lower()
    )
    assert not rom_only, f"{CROSS_ELF} reached for ROM-only symbols: {rom_only}"


# ---------------------------------------------------------------------------
# 3. The step-0 sign fix is inside the ported time layer
# ---------------------------------------------------------------------------

#: A probe that reads GMST out of ``src/sky/time.c`` alone.  The time layer needs nothing
# but ``<math.h>`` and ``src/sky/sky.h``, so it is the one unit that can be linked without
# the rest of the library, which is what keeps this check about sidereal time only.
PROBE_C = """#include <stdio.h>
#include <stdlib.h>

#include "src/sky/sky.h"

int main(int argc, char **argv) {
    for (int index = 1; index < argc; ++index) {
        printf("%.17g\\n", skytime_gmst_hours(strtod(argv[index], NULL)));
    }
    return 0;
}
"""


def _compiler() -> str:
    compiler = shutil.which("gcc") or shutil.which("cc")
    assert compiler is not None, (
        "no host C compiler on PATH: install gcc or run the C gate with make test-c "
        "CC=/path/to/cc"
    )
    return compiler


def _compile(source: Path, output: Path) -> None:
    """Compile one C file with the library's own flags and fail on any diagnostic."""
    completed = subprocess.run(
        [_compiler(), *HOST_CFLAGS, "-I", str(ROOT), "-c", str(source), "-o", str(output)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 0, (
        f"{source} does not compile:\n{completed.stdout}{completed.stderr}"
    )
    assert not completed.stderr.strip(), f"{source} compiles with diagnostics:\n{completed.stderr}"


def _link(objects: list[Path], executable: Path) -> None:
    completed = subprocess.run(
        [_compiler(), *[str(object_file) for object_file in objects], "-o", str(executable), "-lm"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 0, f"linking {executable} failed:\n{completed.stderr}"


def _precession_body() -> str:
    """The body of precession_in_ra_arcseconds in src/sky/time.c, braces included."""
    text = (SKY_DIR / "time.c").read_text(encoding="utf-8")
    signature = "precession_in_ra_arcseconds(double t_centuries)"
    assert signature in text, "src/sky/time.c has no precession_in_ra_arcseconds"
    opening = text.index("{", text.index(signature))
    depth = 0
    for index in range(opening, len(text)):
        if text[index] == "{":
            depth += 1
        elif text[index] == "}":
            depth -= 1
            if depth == 0:
                return text[opening : index + 1]
    raise AssertionError("precession_in_ra_arcseconds has no closing brace")


@pytest.fixture(scope="session")
def ported_gmst_hours(tmp_path_factory: pytest.TempPathFactory) -> list[float]:
    """``skytime_gmst_hours`` of each committed endpoint Julian date, from a probe binary."""
    build = tmp_path_factory.mktemp("ticket_c_gmst")
    source = build / "gmst_probe.c"
    source.write_text(PROBE_C, encoding="utf-8")
    probe_object = build / "gmst_probe.o"
    time_object = build / "time.o"
    executable = build / "gmst_probe"
    _compile(source, probe_object)
    _compile(SKY_DIR / "time.c", time_object)
    jds = _endpoint_jds()
    _link([probe_object, time_object], executable)
    run = subprocess.run(
        [str(executable), *[f"{jd!r}" for jd in jds]],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert run.returncode == 0, f"{run.stdout}{run.stderr}"
    printed = run.stdout.split()
    assert len(printed) == len(jds), run.stdout
    return [float(value) for value in printed]


def test_ported_horner_nesting_keeps_every_precession_term_added() -> None:
    """The corrected sign convention is what the ported Horner nesting writes."""
    body = _precession_body()
    steps = HORNER_STEP.findall(body)
    nested = sorted(term for _sign, term in steps)
    assert nested == sorted(["QUARTIC", "CUBIC", "QUAD", "LINEAR", "CONST"]), steps
    subtracted = [term for sign, term in steps if sign == "-"]
    assert not subtracted, f"src/sky/time.c subtracts the {subtracted} precession term(s)"
    assert re.search(r"=\s*SKYTIME_PRECESSION_ARCSEC_QUINTIC\s*\*", body), body
    offenders = [
        path.name
        for path in sorted(SKY_DIR.glob("*.c"))
        if re.search(r"-\s*SKYTIME_PRECESSION_ARCSEC_(QUARTIC|CUBIC)", path.read_text("utf-8"))
    ]
    assert not offenders, f"{offenders} subtract a precession term"


def test_c_gmst_at_the_window_endpoints_carries_the_fixed_series(
    ported_gmst_hours: list[float],
) -> None:
    """The ported GMST is the corrected series, at a tolerance the pre-fix signs break."""
    jds = _endpoint_jds()
    coefficients = _port_coefficients()
    pre_fix = _pre_fix_coefficients(coefficients)
    # The tolerance has to be tighter than the gap it is looking for, or the check would
    # pass either way: 10x GMST_TOLERANCE_HOURS is 36 ns, and the sign fix is worth at
    # least SIGN_FIX_GAP_FLOOR_HOURS (5e-11 hours, 180 ns) at these endpoints.
    assert GMST_TOLERANCE_HOURS * 10 < SIGN_FIX_GAP_FLOOR_HOURS
    for instant, jd, measured in zip(_endpoint_instants(), jds, ported_gmst_hours, strict=True):
        reference = timeutils.gmst_hours(jd)
        # Tolerance: 1e-12 hours (3.6 ns of sidereal time).  Both sides are host doubles
        # fed the same Julian date and the same published series, so a real transcription
        # slip -- a sign, a coefficient, a nesting step -- is orders of magnitude larger.
        assert abs(measured - reference) < GMST_TOLERANCE_HOURS, (instant, measured, reference)
        rebuilt = _port_gmst_hours(jd, coefficients)
        # Tolerance: 1e-12 hours against the chain recomposed from the coefficients the C
        # file declares, which is what makes the pre-fix comparison below meaningful.
        assert abs(measured - rebuilt) < GMST_TOLERANCE_HOURS, (instant, measured, rebuilt)
        wrong = _port_gmst_hours(jd, pre_fix)
        assert abs(measured - wrong) > SIGN_FIX_GAP_FLOOR_HOURS, (instant, measured, wrong)
