"""N64P-7 end-to-end gate: the fallback defines, the two new time entry
points, the tonight list and the committed vector rows as one chain.

The per-bead gates each hold one link of this ticket's chain: the local-time
unit against the Python reference, the utc harness against the committed
local-time family, the render harness against the tonight builder's contract,
the rom/main.c source gates against the new frame-loop structure.  This gate
walks the chain the ticket promises and asks whether the links line up with
each other:

    rom/main.c's SKY_* fallback defines and its one #ifndef-guarded
    SKY_UTC_OFFSET_DEFAULT
      -> src/sky/sky.h's skytime_jd_from_local and sky_us_eastern_offset_hours
         declarations and their documented offset contract (-4.0f inside the
         DST window, -5.0f everywhere else)
      -> the fallback instant traced as a Beacon local wall reading at the
         session offset onto tests/vectors/sky_vectors.h's committed
         local-time row, and that row's JD against the N64P-3 reference
         instant's own JD in the same header and in model_outputs.json
      -> tests/c/utc_main.c, which walks that same committed family through
         the same two entry points, and a tracer this gate generates from the
         traced literals, which reproduces the N64P-3 reference JD through
         the C units
      -> src/render/starfield.h's tonight structs and helpers -- the fixed
         capacity, the strict ten-degree gate, the ten-row star cap, the
         compass naming and the aim-to-view -- and the names rom/main.c's
         body table, the harness's tonight labels and the library's planet
         order carry
      -> tests/c/render_main.c's tonight rows, built at the ROM's own
         fallback instant, held to the header's contract row by row

Deterministic: the committed data, one fixed instant and the traced literals,
no network, no emulator, no Skyfield -- the two harness binaries and the
tracer supply the computed half.  Run with ``python3 -m pytest -q
tests/test_n64p7_end_to_end.py``.

Decision (docs/specs/N64P-7-prd.yaml's "Departure from N64P-3/N64P-6"): the
frozen N64P-3/N64P-6 constraint -- the sky computed once at the fixed instant
-- is deliberately relaxed to recompute-on-time-change, and the fixed instant
remains only as the fallback.  This gate holds the fallback half of that
departure: the SKY_* defines still trace to the N64P-3 reference JD through
the new entry points, and tests/test_n64p6_end_to_end.py restates its
fixed-instant and single-sky_time_build assertions for the fallback branch
(see the Decision comment there, naming N64P-3 and N64P-6).
"""

from __future__ import annotations

import datetime
import itertools
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent

ROM_MAIN = ROOT / "rom" / "main.c"
ROOT_MAKEFILE = ROOT / "Makefile"
SKY_H = ROOT / "src" / "sky" / "sky.h"
STARFIELD_H = ROOT / "src" / "render" / "starfield.h"
STARFIELD_C = ROOT / "src" / "render" / "starfield.c"
LOCALTIME_C = ROOT / "src" / "sky" / "localtime.c"
UTC_MAIN = ROOT / "tests" / "c" / "utc_main.c"
RENDER_MAIN = ROOT / "tests" / "c" / "render_main.c"
VECTORS_HEADER = ROOT / "tests" / "vectors" / "sky_vectors.h"
MODEL_OUTPUTS = ROOT / "tests" / "vectors" / "model_outputs.json"
INSTANTS_JSON = ROOT / "tests" / "vectors" / "instants.json"
PRD = ROOT / "docs" / "specs" / "N64P-7-prd.yaml"

#: The six SKY_* defines of the fixed fallback instant, in the order
#: rom/main.c states them and sky_time_build takes them.
_SKY_INSTANT_DEFINES = (
    "SKY_YEAR",
    "SKY_MONTH",
    "SKY_DAY",
    "SKY_HOUR",
    "SKY_MINUTE",
    "SKY_SECOND",
)

#: The eight compass points docs/specs/N64P-7-prd.yaml names for the tonight
#: entries, in the PRD's own order.
COMPASS_POINTS = ("N", "NE", "E", "SE", "S", "SW", "W", "NW")

#: The three tonight instants the render harness builds at, as its data rows
#: tag them: the ROM's fallback instant, a 2026 DST-window night and a
#: daytime instant.
TONIGHT_INSTANCES = ("fixed", "dst", "day")

_GUARDED_SESSION_OFFSET = re.compile(
    r"#ifndef\s+SKY_UTC_OFFSET_DEFAULT\s*\n"
    r"\s*#define\s+SKY_UTC_OFFSET_DEFAULT\s+\((-?[0-9.]+)f\)"
)

_LOCALTIME_ROW = re.compile(
    r"\{\s*(?P<year>\d+),\s*(?P<month>\d+),\s*(?P<day>\d+),\s*(?P<hour>\d+),"
    r"\s*(?P<minute>\d+),\s*(?P<second>\d+),\s*(?P<offset>-?[0-9.]+),"
    r"\s*(?P<dst>\d+),\s*(?P<jd>-?[0-9.]+)\s*\}"
)

_INSTANT_ROW = re.compile(
    r"\{\s*(?P<year>\d+),\s*(?P<month>\d+),\s*(?P<day>\d+),\s*(?P<hour>\d+),"
    r"\s*(?P<minute>\d+),\s*(?P<second>\d+),\s*(?P<jd>-?[0-9.]+)\s*\}"
)

_REFERENCE_INSTANT_DEFINE = re.compile(r'#define\s+SKY_REFERENCE_INSTANT\s+"([^"]+)"')

_TONIGHT_ROW = re.compile(
    r"^tonight inst=(?P<inst>[a-z]+) entry=(?P<entry>\d+) alt=(?P<alt>-?[0-9.]+) "
    r"az=(?P<az>-?[0-9.]+) dir=(?P<dir>[A-Z]+) name=(?P<name>.+)$",
    re.M,
)

_HARNESS_TONIGHT_FIXED_INSTANT = re.compile(
    r'tonight_check_build\("tonight fixed",\s*"fixed",\s*\d+,\s*'
    r"(\d+),\s*(\d+),\s*(\d+),\s*(\d+),\s*(\d+)\)"
)

_TONIGHT_BODY_LABELS = re.compile(r"TONIGHT_BODY_LABELS\[\d+\]\s*=\s*\{([^}]*)\}")

_TONIGHT_PLANET_ROW = re.compile(r'\{\s*"([a-z]+)",\s*"([^"]+)"\s*\}')

_STAR_ROW = re.compile(
    r'\{\s*(?P<hr>\d+),\s*"(?P<name>[^"]*)",\s*(?P<ra>-?[0-9.]+)f,\s*'
    r'(?P<dec>-?[0-9.]+)f\s*\}'
)

_BODY_TABLE_ROW = re.compile(
    r'\{\s*"([a-z]+)",\s*"([^"]+)",\s*(BODY_[A-Z]+_MARKER_SIZE),\s*'
    r'(BODY_[A-Z]+_MARKER_COLOR)\s*\}'
)

_UTC_OK_LINE = re.compile(r"^utc vectors OK$", re.M)
_UTC_MISMATCH_LINE = re.compile(
    r"^offset mismatches (\d+) of (\d+), dst mismatches (\d+) of (\d+)$", re.M
)
_UTC_WORST_JD_LINE = re.compile(r"^worst local jd delta ([0-9.eE+-]+) days", re.M)

_TRACED_OFFSET_LINE = re.compile(r"^traced applied offset (-?[0-9.]+)$", re.M)
_TRACED_JD_LINE = re.compile(r"^traced jd (-?[0-9.]+)$", re.M)


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _strip_c_comments(text: str) -> str:
    text = re.sub(r"/\*.*?\*/", " ", text, flags=re.S)
    return re.sub(r"//[^\n]*", " ", text)


def _prose(text: str) -> str:
    """A C file's text with block-comment line prefixes joined, so a contract
    sentence wrapped across comment lines reads as one line."""
    return re.sub(r"\n\s*\*\s*", " ", text)


def _int_define(text: str, name: str) -> int:
    match = re.search(rf"#define\s+{re.escape(name)}\s+(\d+)u?\b", text)
    assert match is not None, f"no integer #define {name}"
    return int(match.group(1))


def _float_define(text: str, name: str) -> float:
    match = re.search(rf"#define\s+{re.escape(name)}\s+\(?\s*(-?[0-9][0-9.eE+-]*)f\s*\)?", text)
    assert match is not None, f"no float32 #define {name}"
    return float(match.group(1))


def _bare_float_define(text: str, name: str) -> float:
    """A ``#define`` whose value carries no ``f`` suffix, the vector header's
    own convention for its committed doubles."""
    match = re.search(rf"#define\s+{re.escape(name)}\s+(-?[0-9][0-9.eE+-]*)\b", text)
    assert match is not None, f"no numeric #define {name}"
    return float(match.group(1))


def _function_body(text: str, signature: str) -> str:
    """The body of the C function whose definition starts with *signature*, up
    to the next top-level definition or section comment."""
    start = text.index(signature)
    ends = [
        at
        for at in (
            text.find("\nstatic ", start + len(signature)),
            text.find("\n/* ----", start + len(signature)),
        )
        if at != -1
    ]
    return text[start:] if not ends else text[start : min(ends)]


def _make_variables(text: str) -> dict[str, str]:
    """The ``NAME := value`` variables of a Makefile, line continuations joined."""
    variables: dict[str, str] = {}
    lines = text.splitlines()
    index = 0
    while index < len(lines):
        match = re.match(r"^([A-Z_][A-Z0-9_]*) := (.*)$", lines[index])
        if match is not None:
            value = match.group(2)
            while value.endswith("\\"):
                index += 1
                assert index < len(lines), f"dangling line continuation in {match.group(1)}"
                value = value[:-1].rstrip() + " " + lines[index].strip()
            variables[match.group(1)] = value
        index += 1
    return variables


def _resolve(value: str, variables: dict[str, str]) -> str:
    return re.sub(r"\$\((\w+)\)", lambda m: variables.get(m.group(1), ""), value)


def _host_cflags() -> list[str]:
    """The root Makefile's HOST_CFLAGS: the flags both harness gates compile
    with, the library's own single-precision build flags."""
    variables = _make_variables(_read(ROOT_MAKEFILE))
    assert "HOST_CFLAGS" in variables, "the root Makefile names no HOST_CFLAGS variable"
    return _resolve(variables["HOST_CFLAGS"], variables).split()


def _render_harness_sources() -> list[str]:
    """The root Makefile's RENDER_HARNESS_SOURCES list, variables resolved: the
    exact sources the test-c gate builds the render harness from."""
    variables = _make_variables(_read(ROOT_MAKEFILE))
    assert "RENDER_HARNESS_SOURCES" in variables, (
        "the root Makefile names no RENDER_HARNESS_SOURCES variable"
    )
    return _resolve(variables["RENDER_HARNESS_SOURCES"], variables).split()


def _compiler() -> str:
    compiler = shutil.which("gcc") or shutil.which("cc")
    assert compiler is not None, "no host C compiler on PATH"
    return compiler


def _rom_fallback_instant() -> tuple[int, int, int, int, int, int]:
    """The SKY_* fallback defines rom/main.c states: the fixed instant
    docs/specs/N64P-3-prd.yaml fixed, which the ROM keeps as its fallback."""
    code = _read(ROM_MAIN)
    return tuple(_int_define(code, name) for name in _SKY_INSTANT_DEFINES)


def _session_offset_hours() -> float:
    """The one default-offset source every later time step reads from: the
    #ifndef-guarded SKY_UTC_OFFSET_DEFAULT fallback in rom/main.c, the value a
    compile that never saw rom/Makefile carries."""
    match = _GUARDED_SESSION_OFFSET.search(_read(ROM_MAIN))
    assert match is not None, (
        "rom/main.c's SKY_UTC_OFFSET_DEFAULT is not an #ifndef-guarded fallback "
        "define, so the default-offset source the chain reads is not one"
    )
    return float(match.group(1))


def _instant_iso(instant: tuple[int, int, int, int, int, int]) -> str:
    year, month, day, hour, minute, second = instant
    return f"{year:04d}-{month:02d}-{day:02d}T{hour:02d}:{minute:02d}:{second:02d}Z"


def _traced_local_reading(
    instant: tuple[int, int, int, int, int, int], offset_hours: float
) -> tuple[int, int, int, int, int, int]:
    """The fallback instant as a Beacon wall-clock reading at the session
    offset: local = UTC + offset, the direction src/sky/sky.h's
    skytime_jd_from_local contract reads (UTC = local - offset)."""
    utc = datetime.datetime(*instant)
    local = utc + datetime.timedelta(hours=offset_hours)
    return (local.year, local.month, local.day, local.hour, local.minute, local.second)


def _localtime_rows() -> list[dict[str, object]]:
    """The committed local-time family of tests/vectors/sky_vectors.h as
    (fields, offset, dst, jd) rows, held to the header's own count."""
    text = _read(VECTORS_HEADER)
    start = text.index("static const SkyLocaltime SKY_LOCALTIMES")
    block = text[start : text.index("\n};", start)]
    rows = []
    for match in _LOCALTIME_ROW.finditer(block):
        groups = match.groupdict()
        rows.append(
            {
                "fields": (
                    int(groups["year"]),
                    int(groups["month"]),
                    int(groups["day"]),
                    int(groups["hour"]),
                    int(groups["minute"]),
                    int(groups["second"]),
                ),
                "offset_hours": float(groups["offset"]),
                "dst": int(groups["dst"]),
                "jd": float(groups["jd"]),
            }
        )
    count = _int_define(text, "SKY_LOCALTIME_COUNT")
    assert len(rows) == count, (
        f"sky_vectors.h states SKY_LOCALTIME_COUNT {count} but carries {len(rows)} rows"
    )
    return rows


def _reference_jd_from_header(instant: tuple[int, int, int, int, int, int]) -> float:
    """The N64P-3 reference JD as tests/vectors/sky_vectors.h itself carries
    it: the SKY_REFERENCE_INSTANT define names the fallback instant, and the
    SKY_INSTANTS row of that very instant holds its JD."""
    text = _read(VECTORS_HEADER)
    reference = _REFERENCE_INSTANT_DEFINE.search(text)
    assert reference is not None, "sky_vectors.h names no SKY_REFERENCE_INSTANT"
    assert reference.group(1) == _instant_iso(instant), (
        f"sky_vectors.h's SKY_REFERENCE_INSTANT is {reference.group(1)}, the ROM's "
        f"fallback instant is {_instant_iso(instant)}"
    )
    start = text.index("static const SkyInstant SKY_INSTANTS")
    block = text[start : text.index("\n};", start)]
    rows = [
        match
        for match in _INSTANT_ROW.finditer(block)
        if tuple(int(match.group(name)) for name in
                  ("year", "month", "day", "hour", "minute", "second")) == instant
    ]
    assert len(rows) == 1, (
        f"sky_vectors.h carries {len(rows)} SKY_INSTANTS rows for the fallback "
        "instant, not one"
    )
    return float(rows[0].group("jd"))


def _reference_jd_from_model_outputs(
    instant: tuple[int, int, int, int, int, int]
) -> float:
    """The N64P-3 reference JD as tests/vectors/model_outputs.json -- the
    committed reference's authority -- carries it for the fallback instant."""
    document = json.loads(_read(MODEL_OUTPUTS))
    iso = _instant_iso(instant)
    matches = [
        record for record in document["records"] if record["instant"] == iso
    ]
    assert len(matches) == 1, (
        f"model_outputs.json carries {len(matches)} records for {iso}, not one"
    )
    return float(matches[0]["jd"])


def _rom_body_rows() -> list[tuple[str, str]]:
    """rom/main.c's g_bodies rows as (catalog name, label text), in draw order."""
    text = _read(ROM_MAIN)
    start = text.index("static struct body_start g_bodies[BODY_COUNT]")
    block = text[text.index("{", start) : text.index("\n};", start)]
    return [(catalog, label) for catalog, label, _size, _colour in _BODY_TABLE_ROW.findall(block)]


def _committed_star_names() -> list[str]:
    """The proper names of the committed star table of src/render/starfield.c,
    in the table's own (brightest-first) order."""
    text = _read(STARFIELD_C)
    block = text[
        text.index("/* BEGIN GENERATED STAR NAME TABLE */") :
        text.index("/* END GENERATED STAR NAME TABLE */")
    ]
    return [match["name"] for match in _STAR_ROW.finditer(block)]


def _tonight_planet_table() -> list[tuple[str, str]]:
    """src/render/starfield.c's tonight planet table as (catalog name, label),
    in the order the builder gathers them."""
    text = _read(STARFIELD_C)
    start = text.index("starfield_tonight_planets[STARFIELD_TONIGHT_PLANET_COUNT]")
    block = text[start : text.index("\n};", start)]
    return _TONIGHT_PLANET_ROW.findall(block)


def _sky_h_planet_names() -> list[str]:
    """The eight planet names src/sky/sky.h's RANGE planet-names rule lists,
    in the committed BODY_NAMES order."""
    match = re.search(
        r"committed BODY_NAMES order: ([a-z]+(?:, [a-z]+)+)\.", _prose(_read(SKY_H))
    )
    assert match is not None, "src/sky/sky.h states no BODY_NAMES planet order"
    return match.group(1).split(", ")


def _harness_tonight_body_labels() -> list[str]:
    """The body labels tests/c/render_main.c's tonight rows may name outside
    the star table."""
    match = _TONIGHT_BODY_LABELS.search(_read(RENDER_MAIN))
    assert match is not None, "tests/c/render_main.c names no TONIGHT_BODY_LABELS array"
    return re.findall(r'"([^"]+)"', match.group(1))


def _harness_tonight_fixed_instant() -> tuple[int, int, int, int, int]:
    """The instant tests/c/render_main.c builds its "tonight fixed" rows at."""
    match = _HARNESS_TONIGHT_FIXED_INSTANT.search(_read(RENDER_MAIN))
    assert match is not None, (
        "tests/c/render_main.c builds no tonight list at a literal instant"
    )
    return tuple(int(value) for value in match.groups())


def _prd_tonight_contract() -> dict[str, object]:
    """The three numbers docs/specs/N64P-7-prd.yaml bounds the tonight list
    with, read out of the PRD rather than restated here: the capacity and its
    own Moon/planet/star breakdown, the altitude gate and the star cap."""
    text = _read(PRD)
    capacity = re.search(
        r"Capacity is bounded at (\d+) entries "
        r"\((\d+) Moon \+ (\d+) planets \+ (\d+) stars\)",
        text,
    )
    gate = re.search(r"altitude gate above (\d+) degrees", text)
    star_cap = re.search(r"the (\d+) brightest stars are the first (\d+) rows", text)
    compass = re.search(r"Compass direction \((N, NE, E, SE, S, SW, W, NW)\)", text)
    assert capacity is not None and gate is not None and star_cap is not None, (
        "docs/specs/N64P-7-prd.yaml states no tonight capacity, gate or star cap"
    )
    assert compass is not None, "docs/specs/N64P-7-prd.yaml names no compass points"
    moons, planets, stars = (int(value) for value in capacity.group(2, 3, 4))
    return {
        "capacity": int(capacity.group(1)),
        "moons": moons,
        "planets": planets,
        "stars": stars,
        "gate": int(gate.group(1)),
        "star_cap": int(star_cap.group(1)),
        "first_rows": int(star_cap.group(2)),
        "compass": compass.group(1).split(", "),
    }


@pytest.fixture(scope="module")
def render_harness(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, str]:
    """The render harness the root Makefile's list builds, built with the
    library's own flags and run once: its stdout carries the tonight rows the
    chain's computed half is read from."""
    compiler = _compiler()
    sources = _render_harness_sources()
    for required in (
        "src/render/starfield.c",
        "tests/c/render_main.c",
        "src/sky/coords.c",
        "src/sky/time.c",
        "src/sky/observer.c",
        "src/sky/sun.c",
        "src/sky/moon.c",
        "src/sky/planets.c",
    ):
        assert required in sources, (
            f"the root Makefile's render harness list has no {required}, so this "
            "gate would not build the units the tonight rows reach"
        )
    build = tmp_path_factory.mktemp("n64p7-render")
    flags = _host_cflags()
    objects = []
    for source in sources:
        object_path = build / f"{Path(source).stem}.o"
        compiled = subprocess.run(
            [compiler, *flags, "-I", str(ROOT), "-c", str(ROOT / source), "-o", str(object_path)],
            capture_output=True,
            text=True,
            check=False,
        )
        assert compiled.returncode == 0, f"{source} does not compile:\n{compiled.stderr}"
        assert not compiled.stderr.strip(), f"{source} warns:\n{compiled.stderr}"
        objects.append(object_path)
    executable = build / "render_harness"
    linked = subprocess.run(
        [compiler, *flags, "-o", str(executable), *[str(o) for o in objects], "-lm"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert linked.returncode == 0, f"linking the render harness failed:\n{linked.stderr}"
    run = subprocess.run(
        [str(executable)], capture_output=True, text=True, check=False, cwd=ROOT, timeout=600
    )
    assert run.returncode == 0, f"the render harness failed:\n{run.stdout}\n{run.stderr}"
    assert not run.stderr.strip(), f"the render harness writes stderr:\n{run.stderr}"
    assert "result PASS" in run.stdout, f"the render harness did not report PASS:\n{run.stdout}"
    counter = re.search(r"^render harness checks \d+ failures 0$", run.stdout, re.M)
    assert counter is not None, f"the render harness reports failures:\n{run.stdout}"
    return executable, run.stdout


@pytest.fixture(scope="module")
def utc_harness(tmp_path_factory: pytest.TempPathFactory) -> str:
    """tests/c/utc_main.c built against src/sky/localtime.c and run once: it
    walks the committed local-time family through the two new entry points,
    the family the fallback trace lands on."""
    compiler = _compiler()
    build = tmp_path_factory.mktemp("n64p7-utc")
    flags = _host_cflags()
    localtime_object = build / "localtime.o"
    main_object = build / "utc_main.o"
    for source, object_path in ((LOCALTIME_C, localtime_object), (UTC_MAIN, main_object)):
        compiled = subprocess.run(
            [compiler, *flags, "-I", str(ROOT), "-c", str(source), "-o", str(object_path)],
            capture_output=True,
            text=True,
            check=False,
        )
        assert compiled.returncode == 0, f"{source} does not compile:\n{compiled.stderr}"
        assert not compiled.stderr.strip(), f"{source} warns:\n{compiled.stderr}"
    executable = build / "utc_harness"
    linked = subprocess.run(
        [compiler, *flags, "-o", str(executable), str(localtime_object), str(main_object), "-lm"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert linked.returncode == 0, f"linking the utc harness failed:\n{linked.stderr}"
    run = subprocess.run(
        [str(executable)], capture_output=True, text=True, check=False, cwd=ROOT
    )
    assert run.returncode == 0, f"the utc harness failed:\n{run.stdout}\n{run.stderr}"
    return run.stdout


#: The tracer the fallback-trace fixture builds: its literals are the traced
#: values, written here by the gate that read them out of rom/main.c, so the
#: run exercises the two new entry points on exactly the fallback instant.
_TRACER_SOURCE = """\
/* Generated by tests/test_n64p7_end_to_end.py from rom/main.c's SKY_*
 * fallback defines and SKY_UTC_OFFSET_DEFAULT: the fallback instant as a
 * Beacon local wall reading at the session offset, converted by the two new
 * src/sky/sky.h entry points.  Nothing in this file restates a rule. */
#include <stdio.h>

#include "src/sky/sky.h"

int main(void) {{
    const struct sky_local_time local = {{ {reading} }};
    const float session_offset_hours = {offset}f;
    const float applied_offset_hours = sky_us_eastern_offset_hours(&local);
    const double jd = skytime_jd_from_local(&local, session_offset_hours);
    printf("traced applied offset %.6f\\n", (double)applied_offset_hours);
    printf("traced jd %.9f\\n", jd);
    return 0;
}}
"""


@pytest.fixture(scope="module")
def fallback_trace(tmp_path_factory: pytest.TempPathFactory) -> dict[str, float]:
    """The computed half of the time chain: a tracer generated from the traced
    fallback literals -- the SKY_* instant as a Beacon local reading at the
    session offset -- built against src/sky/localtime.c and run, so the two
    new entry points answer on exactly the values rom/main.c's defines give."""
    compiler = _compiler()
    instant = _rom_fallback_instant()
    offset = _session_offset_hours()
    reading = _traced_local_reading(instant, offset)
    build = tmp_path_factory.mktemp("n64p7-trace")
    source = build / "tracer.c"
    source.write_text(
        _TRACER_SOURCE.format(
            reading=", ".join(str(value) for value in reading), offset=offset
        ),
        encoding="utf-8",
    )
    flags = _host_cflags()
    objects = []
    for unit in (LOCALTIME_C, source):
        object_path = build / f"{unit.stem}.o"
        compiled = subprocess.run(
            [compiler, *flags, "-I", str(ROOT), "-c", str(unit), "-o", str(object_path)],
            capture_output=True,
            text=True,
            check=False,
        )
        assert compiled.returncode == 0, f"{unit} does not compile:\n{compiled.stderr}"
        assert not compiled.stderr.strip(), f"{unit} warns:\n{compiled.stderr}"
        objects.append(object_path)
    executable = build / "tracer"
    linked = subprocess.run(
        [compiler, *flags, "-o", str(executable), *[str(o) for o in objects], "-lm"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert linked.returncode == 0, f"linking the tracer failed:\n{linked.stderr}"
    run = subprocess.run(
        [str(executable)], capture_output=True, text=True, check=False, cwd=ROOT
    )
    assert run.returncode == 0, f"the tracer failed:\n{run.stdout}\n{run.stderr}"
    offset_match = _TRACED_OFFSET_LINE.search(run.stdout)
    jd_match = _TRACED_JD_LINE.search(run.stdout)
    assert offset_match is not None and jd_match is not None, (
        f"the tracer printed no traced values:\n{run.stdout}"
    )
    return {
        "applied_offset_hours": float(offset_match.group(1)),
        "jd": float(jd_match.group(1)),
    }


# ---------------------------------------------------------------------------
# The fallback defines, the two new entry points and the N64P-3 reference JD
# ---------------------------------------------------------------------------


def test_the_fallback_defines_and_the_session_offset_are_the_inputs_the_library_contract_states() -> (  # noqa: E501
    None
):
    """The chain's two inputs and the contract they must match: rom/main.c's
    SKY_* fallback defines and its one #ifndef-guarded SKY_UTC_OFFSET_DEFAULT
    are what the session offset opens on and what the fixed-source branch
    builds g_time from, and src/sky/sky.h's two new entry-point declarations
    state exactly the offsets the ROM names: -4.0f inside the DST window
    whatever the base offset says (rom/main.c's SKY_DST_OFFSET_HOURS) and
    -5.0f everywhere else (the session default).  A contract that drifted from
    either define would convert the fallback reading to a different instant
    while every per-file gate stayed green."""
    offset = _session_offset_hours()
    dst = _float_define(_read(ROM_MAIN), "SKY_DST_OFFSET_HOURS")

    sky = _prose(_read(SKY_H))
    assert re.search(
        r"float\s+sky_us_eastern_offset_hours\(\s*const struct sky_local_time \*local\s*\);",
        sky,
    ) is not None, "src/sky/sky.h does not declare sky_us_eastern_offset_hours"
    assert re.search(
        r"double\s+skytime_jd_from_local\(\s*const struct sky_local_time \*local,\s*"
        r"float base_offset_hours\s*\);",
        sky,
    ) is not None, "src/sky/sky.h does not declare skytime_jd_from_local"

    contract = re.search(
        r"The applied offset is (-?[0-9.]+)f inside the DST window whatever "
        r"base_offset_hours says",
        sky,
    )
    assert contract is not None, (
        "src/sky/sky.h's skytime_jd_from_local states no DST-window offset contract"
    )
    assert float(contract.group(1)) == dst, (
        f"sky.h's skytime_jd_from_local applies {contract.group(1)}f inside the DST "
        f"window, rom/main.c's SKY_DST_OFFSET_HOURS is {dst}f"
    )
    sides = re.search(
        r"(-?[0-9.]+)f inside the DST window and (-?[0-9.]+)f everywhere else", sky
    )
    assert sides is not None, (
        "src/sky/sky.h's sky_us_eastern_offset_hours states no two-sided offset rule"
    )
    assert float(sides.group(1)) == dst and float(sides.group(2)) == offset, (
        f"sky.h's offset rule is {sides.group(1)}f/{sides.group(2)}f, the ROM names "
        f"{dst}f inside the window and {offset}f as its session default"
    )

    code = _strip_c_comments(_read(ROM_MAIN))
    assert "static float g_session_offset_hours = SKY_UTC_OFFSET_DEFAULT;" in code, (
        "rom/main.c's session offset does not open on SKY_UTC_OFFSET_DEFAULT, so the "
        "default-offset source the chain read is not the one the boot resolution "
        "starts from"
    )
    boot = _function_body(code, "static void time_source_boot(void)")
    assert "skytime_jd_from_local(&local, g_session_offset_hours)" in boot, (
        "rom/main.c's time_source_boot does not convert the wall reading with "
        "skytime_jd_from_local at the session offset"
    )
    assert "sky_us_eastern_offset_hours(&local)" in boot, (
        "rom/main.c's time_source_boot does not read the DST side through "
        "sky_us_eastern_offset_hours"
    )


def test_the_fallback_instant_traces_to_the_committed_localtime_row_whose_jd_is_the_n64p3_reference() -> (  # noqa: E501
    None
):
    """The fallback instant as the chain's first step, held at the committed
    data level: the SKY_* defines are the N64P-3 reference instant --
    instants.json's reference_instant and sky_vectors.h's SKY_REFERENCE_INSTANT
    are that same number -- and the instant traced as a Beacon wall reading at
    the session offset is a committed row of the local-time family, on the
    standard side at the session offset itself.  The family was converted at
    the header's own base offset, which is the ROM's session default, and the
    row's JD is the N64P-3 reference JD: the SKY_INSTANTS row of the reference
    instant in the same header and the model_outputs.json record of it agree
    inside the band the header commits next to the family."""
    instant = _rom_fallback_instant()
    offset = _session_offset_hours()
    iso = _instant_iso(instant)

    document = json.loads(_read(INSTANTS_JSON))
    assert document["reference_instant"] == iso, (
        f"tests/vectors/instants.json's reference_instant is "
        f"{document['reference_instant']}, rom/main.c's fallback instant is {iso}"
    )

    reading = _traced_local_reading(instant, offset)
    rows = [row for row in _localtime_rows() if row["fields"] == reading]
    assert len(rows) == 1, (
        f"sky_vectors.h's local-time family carries {len(rows)} rows for the "
        f"fallback instant traced as a Beacon local reading {reading}, not one"
    )
    row = rows[0]
    assert row["offset_hours"] == offset, (
        f"the traced row's offset is {row['offset_hours']}, the ROM's session "
        f"default is {offset}"
    )
    assert row["dst"] == 0, (
        "the traced row sits on the DST side, but the fallback instant's local "
        "reading is after the first Sunday of November, where the library's own "
        "rule is standard"
    )

    text = _read(VECTORS_HEADER)
    band = _bare_float_define(text, "SKY_LOCALTIME_JD_TOLERANCE_DAYS")
    base = _bare_float_define(text, "SKY_LOCALTIME_BASE_OFFSET_HOURS")
    assert base == offset, (
        f"the committed family was converted at base offset {base}, the ROM's "
        f"session default is {offset}"
    )

    header_jd = _reference_jd_from_header(instant)
    model_jd = _reference_jd_from_model_outputs(instant)
    assert abs(header_jd - model_jd) <= band, (
        f"sky_vectors.h's reference JD {header_jd} and model_outputs.json's "
        f"{model_jd} disagree by more than the committed {band} band"
    )
    assert abs(row["jd"] - header_jd) <= band, (
        f"the traced row's JD {row['jd']} is not the N64P-3 reference JD "
        f"{header_jd} inside the committed {band} band"
    )


def test_the_two_new_entry_points_reproduce_the_n64p3_reference_jd_from_the_fallback_defines(
    fallback_trace: dict[str, float],
) -> None:
    """The chain's computed half: a tracer built from the traced literals --
    the fallback instant as a Beacon local reading at the session offset --
    runs the two new src/sky/sky.h entry points on exactly those values, and
    they answer as the committed data says they must: the applied offset is
    the session offset to the last bit (the offsets are categorical, and the
    traced reading sits outside the DST window) and the JD lands on the N64P-3
    reference JD inside the band the header commits.  A library rule that
    drifted -- a DST window widened, a sign flipped, an offset ignored --
    would move the fallback instant off the N64P-3 reference here."""
    instant = _rom_fallback_instant()
    offset = _session_offset_hours()
    band = _bare_float_define(_read(VECTORS_HEADER), "SKY_LOCALTIME_JD_TOLERANCE_DAYS")

    assert fallback_trace["applied_offset_hours"] == offset, (
        f"sky_us_eastern_offset_hours answers {fallback_trace['applied_offset_hours']} "
        f"on the traced reading, the ROM's session default is {offset}"
    )
    reference = _reference_jd_from_model_outputs(instant)
    assert abs(fallback_trace["jd"] - reference) <= band, (
        f"skytime_jd_from_local answers {fallback_trace['jd']} on the traced "
        f"fallback instant, the N64P-3 reference JD is {reference}, band {band}"
    )
    reading = _traced_local_reading(instant, offset)
    rows = [row for row in _localtime_rows() if row["fields"] == reading]
    assert len(rows) == 1, "the traced reading is not a committed row of the family"
    assert abs(fallback_trace["jd"] - rows[0]["jd"]) <= band, (
        f"the traced JD {fallback_trace['jd']} is not the committed row's JD "
        f"{rows[0]['jd']} inside the band {band}"
    )


def test_the_utc_harness_walks_the_same_family_through_the_same_two_entry_points(
    utc_harness: str,
) -> None:
    """The utc harness's half of the chain: tests/c/utc_main.c reads the
    committed local-time family out of tests/vectors/sky_vectors.h -- the
    family the fallback trace lands on -- and walks every row through
    sky_us_eastern_offset_hours and skytime_jd_from_local, which it calls by
    name: zero offset and DST mismatches over the whole family, the worst JD
    delta inside the band the header commits, every row walked, and the
    family's base offset is the ROM's session default.  A rename in the
    harness or a family that shrank fails here, not only at build time."""
    text = _read(VECTORS_HEADER)
    count = _int_define(text, "SKY_LOCALTIME_COUNT")
    band = _bare_float_define(text, "SKY_LOCALTIME_JD_TOLERANCE_DAYS")

    source = _read(UTC_MAIN)
    for helper in ("sky_us_eastern_offset_hours", "skytime_jd_from_local"):
        assert f"{helper}(" in source, (
            f"tests/c/utc_main.c does not call {helper}, so the harness does not "
            "walk the family through the entry point the ROM's boot resolution "
            "uses"
        )

    assert _UTC_OK_LINE.search(utc_harness) is not None, (
        f"the utc harness did not report OK:\n{utc_harness}"
    )
    mismatches = _UTC_MISMATCH_LINE.search(utc_harness)
    assert mismatches is not None, (
        f"the utc harness printed no mismatch line:\n{utc_harness}"
    )
    offset_misses, walked, dst_misses, dst_walked = (int(g) for g in mismatches.groups())
    assert offset_misses == 0 and dst_misses == 0, (
        f"the utc harness reports {offset_misses} offset and {dst_misses} dst "
        "mismatches"
    )
    assert walked == count and dst_walked == count, (
        f"the utc harness walked {walked}/{dst_walked} rows, the header commits "
        f"{count}"
    )
    worst = _UTC_WORST_JD_LINE.search(utc_harness)
    assert worst is not None, f"the utc harness printed no worst JD:\n{utc_harness}"
    assert float(worst.group(1)) <= band, (
        f"the utc harness's worst JD delta {worst.group(1)} days is outside the "
        f"committed {band} band"
    )


# ---------------------------------------------------------------------------
# The tonight chain: capacity, gate and star cap, helper names, the rows
# ---------------------------------------------------------------------------


def test_the_tonight_capacity_gate_and_star_cap_are_one_contract_across_the_chain_files() -> (
    None
):
    """The three numbers docs/specs/N64P-7-prd.yaml bounds the tonight list
    with, stated once as the number each file owns and restated nowhere with a
    different value: the fixed capacity STARFIELD_TONIGHT_CAPACITY 16 in
    src/render/starfield.h -- the PRD's "Capacity is bounded at 16 entries (1
    Moon + 5 planets + 10 stars)", whose own breakdown the builder's Moon,
    STARFIELD_TONIGHT_PLANET_COUNT and star rows fill -- named by rom/main.c
    and checked against the macro, never a restated literal, by the render
    harness; the strict ten-degree gate as
    STARFIELD_TONIGHT_MIN_ALTITUDE_DEGREES 10.0f in src/render/starfield.c,
    restated as "> 10.0f" by the harness, as "strictly above ten degrees" by
    the header and as "above ten degrees" by the ROM; and the ten-row star cap
    as STARFIELD_TONIGHT_STAR_ROWS 10, restated as "<= 10" by the harness and
    as "the 10 brightest stars are the first 10 rows" by the PRD.  A
    restatement that drifted from its source would gather a different list
    than the panel draws while every per-file gate stayed green."""
    prd = _prd_tonight_contract()
    header = _read(STARFIELD_H)
    builder = _read(STARFIELD_C)
    harness = _read(RENDER_MAIN)
    rom = _prose(_read(ROM_MAIN))

    capacity = _int_define(header, "STARFIELD_TONIGHT_CAPACITY")
    assert capacity == prd["capacity"], (
        f"starfield.h's STARFIELD_TONIGHT_CAPACITY is {capacity}, the PRD bounds "
        f"the list at {prd['capacity']} entries"
    )
    assert prd["moons"] + prd["planets"] + prd["stars"] == capacity, (
        f"the PRD's own breakdown {prd['moons']} Moon + {prd['planets']} planets + "
        f"{prd['stars']} stars does not fill the capacity {capacity}"
    )
    assert _int_define(builder, "STARFIELD_TONIGHT_PLANET_COUNT") == prd["planets"], (
        "starfield.c gathers a planet count that is not the PRD's five"
    )
    assert "STARFIELD_TONIGHT_CAPACITY" in rom, (
        "rom/main.c does not name STARFIELD_TONIGHT_CAPACITY, so the panel's list "
        "size is not the header's fixed capacity"
    )
    assert re.search(r"list\.count <= STARFIELD_TONIGHT_CAPACITY", harness) is not None, (
        "tests/c/render_main.c does not check the count against "
        "STARFIELD_TONIGHT_CAPACITY"
    )
    assert re.search(r"list\.count <= \d", harness) is None, (
        "tests/c/render_main.c restates the capacity as a numeric literal beside "
        "the macro it checks"
    )

    gate = _float_define(builder, "STARFIELD_TONIGHT_MIN_ALTITUDE_DEGREES")
    assert gate == float(prd["gate"]), (
        f"starfield.c's gate is {gate} degrees, the PRD's gate is {prd['gate']} "
        "degrees"
    )
    restated = re.search(r"entry->altitude_degrees > ([0-9.]+)f", harness)
    assert restated is not None, "tests/c/render_main.c restates no altitude gate"
    assert float(restated.group(1)) == gate, (
        f"tests/c/render_main.c restates the gate as > {restated.group(1)}f, "
        f"starfield.c's gate is {gate}f"
    )
    assert "strictly above ten degrees" in _prose(header), (
        "src/render/starfield.h does not state the uniform ten-degree gate"
    )
    assert "above ten degrees" in rom, (
        "rom/main.c does not state the ten-degree gate its panel draws"
    )
    assert '"nothing above 10 deg"' in builder, (
        "src/render/starfield.c's empty-build reason does not name the ten-degree "
        "gate"
    )

    star_cap = _int_define(builder, "STARFIELD_TONIGHT_STAR_ROWS")
    assert star_cap == prd["star_cap"] == prd["first_rows"], (
        f"starfield.c gathers {star_cap} star rows, the PRD's cap is "
        f"{prd['star_cap']} and its first-rows clause names {prd['first_rows']}"
    )
    harness_cap = re.search(r"star_entries <= (\d+)", harness)
    assert harness_cap is not None, "tests/c/render_main.c restates no star cap"
    assert int(harness_cap.group(1)) == star_cap, (
        f"tests/c/render_main.c caps the star entries at {harness_cap.group(1)}, "
        f"starfield.c gathers {star_cap}"
    )
    assert "at most ten star entries" in _prose(header), (
        "src/render/starfield.h does not state the ten-row star cap"
    )
    assert "ten brightest stars" in rom, (
        "rom/main.c does not state the ten-brightest star set its panel draws"
    )


def test_the_helper_names_are_one_contract_across_the_rom_the_two_headers_and_the_utc_harness() -> (
    None
):
    """The names the chain walks through are one set in every file that states
    them: skytime_jd_from_local and sky_us_eastern_offset_hours are declared
    in src/sky/sky.h, called in rom/main.c's boot resolution and called in
    tests/c/utc_main.c; starfield_tonight_build is declared in
    src/render/starfield.h, called in rom/main.c's tonight_open and called in
    tests/c/render_main.c; the two presentation helpers starfield_compass_direction
    and starfield_view_aim are declared in the same header, the compass one
    called by the builder and the harness, the aim one by the ROM's A branch.
    The sweep reads every identifier of the five shapes out of all of them: a
    rename in one file and not the others fails here, and so does a helper
    called nowhere it should be."""
    files = {
        "rom/main.c": _strip_c_comments(_read(ROM_MAIN)),
        "src/sky/sky.h": _read(SKY_H),
        "src/render/starfield.h": _read(STARFIELD_H),
        "src/render/starfield.c": _read(STARFIELD_C),
        "tests/c/utc_main.c": _read(UTC_MAIN),
        "tests/c/render_main.c": _read(RENDER_MAIN),
    }

    shapes = {
        r"\b(\w*jd_from_local)\b": {"skytime_jd_from_local"},
        r"\b(\w*eastern_offset_hours)\b": {"sky_us_eastern_offset_hours"},
        r"\b(\w*tonight_build)\b": {"starfield_tonight_build"},
        r"\b(\w*view_aim)\b": {"starfield_view_aim"},
        r"\b(\w*compass_direction)\b": {"starfield_compass_direction"},
    }
    for pattern, expected in shapes.items():
        found: set[str] = set()
        for text in files.values():
            found.update(re.findall(pattern, text))
        assert found == expected, (
            f"the chain's identifiers of shape {pattern} are {sorted(found)} across "
            f"the chain files, not {sorted(expected)}"
        )

    sky = files["src/sky/sky.h"]
    for helper in ("skytime_jd_from_local(", "sky_us_eastern_offset_hours("):
        assert helper in sky, f"src/sky/sky.h does not declare {helper[:-1]}"

    starfield_header = files["src/render/starfield.h"]
    for helper in ("starfield_tonight_build(", "starfield_compass_direction(",
                   "starfield_view_aim("):
        assert helper in starfield_header, (
            f"src/render/starfield.h does not declare {helper[:-1]}"
        )

    rom = files["rom/main.c"]
    for helper in ("skytime_jd_from_local(", "sky_us_eastern_offset_hours(",
                   "starfield_tonight_build(", "starfield_view_aim("):
        assert helper in rom, f"rom/main.c does not call {helper[:-1]}"
    assert "starfield_tonight_build(&g_time, &SKY_OBSERVER_BEACON, &g_tonight_list);" in rom, (
        "rom/main.c does not build the tonight list at g_time over the Beacon "
        "observer"
    )

    utc = files["tests/c/utc_main.c"]
    for helper in ("skytime_jd_from_local(", "sky_us_eastern_offset_hours("):
        assert helper in utc, f"tests/c/utc_main.c does not call {helper[:-1]}"

    harness = files["tests/c/render_main.c"]
    for helper in ("starfield_tonight_build(", "starfield_compass_direction("):
        assert helper in harness, (
            f"tests/c/render_main.c does not call {helper[:-1]}, so the harness "
            "does not hold the rows to the helper the panel draws with"
        )
    builder = files["src/render/starfield.c"]
    assert "starfield_compass_direction(" in builder, (
        "src/render/starfield.c's builder does not name the entries' compass "
        "points through starfield_compass_direction"
    )


def test_the_render_harness_tonight_rows_hold_the_header_contract_at_the_rom_fallback_instant(
    render_harness: tuple[Path, str],
) -> None:
    """The computed half of the render chain: the harness's "tonight fixed"
    rows are built at the ROM's own fallback instant -- its literals are
    rom/main.c's SKY_* defines -- and at all three of its instants every row
    clears the strict ten-degree gate, the altitudes never rise, no body is
    listed twice, every name is a committed body or star name, every compass
    point is one of the eight the PRD names, and the count fits the header's
    fixed capacity; at the fixed instant at most ten rows carry a committed
    star name.  The harness's body labels are the ROM's own: "Moon" plus the
    five committed planets in the library's planet-name order, the same five
    rom/main.c's body table draws after the Sun and the Moon."""
    _executable, output = render_harness

    instant = _rom_fallback_instant()
    assert instant[5] == 0, (
        "the ROM's fallback instant carries seconds, which the harness's tonight "
        "build cannot take"
    )
    harness_instant = _harness_tonight_fixed_instant()
    assert harness_instant == instant[:5], (
        f"tests/c/render_main.c builds its tonight rows at {harness_instant}, "
        f"rom/main.c's fallback instant is {instant[:5]}"
    )

    gate = _float_define(_read(STARFIELD_C), "STARFIELD_TONIGHT_MIN_ALTITUDE_DEGREES")
    capacity = _int_define(_read(STARFIELD_H), "STARFIELD_TONIGHT_CAPACITY")
    star_cap = _int_define(_read(STARFIELD_C), "STARFIELD_TONIGHT_STAR_ROWS")
    star_names = set(_committed_star_names())
    committed = set(_harness_tonight_body_labels()) | star_names
    prd = _prd_tonight_contract()
    assert tuple(prd["compass"]) == COMPASS_POINTS, (
        f"the PRD's compass points {prd['compass']} are not the eight this gate "
        "holds the rows to"
    )

    rows = _TONIGHT_ROW.findall(output)
    seen = {row[0] for row in rows}
    assert seen == set(TONIGHT_INSTANCES), (
        f"the harness prints tonight rows for {sorted(seen)}, not the three "
        f"committed instants {list(TONIGHT_INSTANCES)}"
    )
    for inst in TONIGHT_INSTANCES:
        entries = [row for row in rows if row[0] == inst]
        assert entries, f"the harness prints no tonight rows for {inst}"
        assert [int(row[1]) for row in entries] == list(range(len(entries))), (
            f"the {inst} tonight rows are not numbered 0..n-1 in order"
        )
        alts = [float(row[2]) for row in entries]
        assert all(alt > gate for alt in alts), (
            f"the {inst} tonight rows carry an altitude not above the {gate} "
            "degree gate"
        )
        assert all(above >= below for above, below in itertools.pairwise(alts)), (
            f"the {inst} tonight rows rise in altitude along the list"
        )
        names = [row[5] for row in entries]
        assert len(set(names)) == len(names), (
            f"the {inst} tonight rows list a body twice"
        )
        assert all(name in committed for name in names), (
            f"the {inst} tonight rows carry a name outside the committed body "
            "labels and star table"
        )
        assert all(row[4] in COMPASS_POINTS for row in entries), (
            f"the {inst} tonight rows carry a compass point outside the eight "
            "the PRD names"
        )
        assert len(entries) <= capacity, (
            f"the {inst} tonight list holds {len(entries)} rows, over the fixed "
            f"capacity {capacity}"
        )
        if inst == "fixed":
            stars = sum(1 for name in names if name in star_names)
            assert stars <= star_cap, (
                f"the fixed-instant tonight list carries {stars} star rows, over "
                f"the {star_cap} row cap"
            )

    planets = _tonight_planet_table()
    assert _harness_tonight_body_labels() == ["Moon"] + [
        label for _catalog, label in planets
    ], (
        "the harness's tonight body labels are not 'Moon' plus the builder's "
        "planet labels"
    )
    assert [catalog for catalog, _label in planets] == _sky_h_planet_names()[:5], (
        "the builder's planet names are not the first five of src/sky/sky.h's "
        "BODY_NAMES order"
    )
    rom_planets = [catalog for catalog, _label in _rom_body_rows()[2:]]
    assert [catalog for catalog, _label in planets] == rom_planets, (
        "the builder's planet names are not the five rom/main.c's body table "
        "draws after the Sun and the Moon"
    )


def test_the_rom_holds_the_tonight_list_the_header_declares_and_builds_it_at_g_time() -> (
    None
):
    """The ROM side of the tonight chain: rom/main.c's g_tonight_list is the
    header's struct star_tonight_list -- the fixed-capacity entries array, the
    count and the empty-build reason -- the entry carries the four fields the
    header declares (name, altitude, azimuth, compass direction), tonight_open
    builds the list through starfield_tonight_build at the applied instant
    g_time over the Beacon observer, and the draw stage reads the cached rows
    and computes no place of its own."""
    code = _strip_c_comments(_read(ROM_MAIN))
    header = _read(STARFIELD_H)

    assert "static struct star_tonight_list g_tonight_list;" in code, (
        "rom/main.c does not hold the tonight list as the header's struct "
        "star_tonight_list"
    )

    start = header.index("struct star_tonight_entry {")
    block = header[start : header.index("};", start)]
    fields = [first or second for first, second in
              re.findall(r"const char\s+\*(\w+);|float\s+(\w+);", block)]
    assert fields == ["name", "altitude_degrees", "azimuth_degrees", "direction"], (
        f"struct star_tonight_entry declares {fields}, not the four fields the "
        "panel reads"
    )

    start = header.index("struct star_tonight_list {")
    block = header[start : header.index("};", start)]
    assert "entries[STARFIELD_TONIGHT_CAPACITY]" in block, (
        "struct star_tonight_list does not hold the fixed-capacity entries array"
    )
    assert "int count;" in block and "reason;" in block, (
        "struct star_tonight_list does not carry the count and the empty-build "
        "reason"
    )

    open_body = _function_body(code, "static void tonight_open(void)")
    assert "starfield_tonight_build(&g_time, &SKY_OBSERVER_BEACON, &g_tonight_list);" in open_body, (  # noqa: E501
        "rom/main.c's tonight_open does not build the list at g_time over the "
        "Beacon observer"
    )

    draw_body = _function_body(code, "static void draw_tonight_panel(void)")
    assert "g_tonight_list" in draw_body, (
        "rom/main.c's draw stage does not read the cached tonight list"
    )
    assert "starfield_tonight_build" not in draw_body, (
        "rom/main.c's draw stage computes a place of its own instead of drawing "
        "the cached rows"
    )
