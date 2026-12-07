"""N64P-6 end-to-end gate: the bodies, the names and the labels as one chain.

The per-bead gates each hold one link of this ticket's chain: the star-name and
constellation-name tables against the catalog and the stick-figure JSON, the
render harness rows against Skyfield and the float32 projection reference, the
ROM source against the PRD's stage order, marker decisions and tier cycle, the
spec records and the README format.  This gate walks the chain the ticket
promises and asks whether the links line up with each other:

    src/sky/planets.c's accepted planet names
      -> rom/main.c's g_bodies catalog names, label texts and marker constants
      -> tests/c/render_main.c's BODY_NAMES, its sky_time_build literal and
         the rows its binary prints: the seven body places at the one fixed
         instant, the 25 labelstar rows in committed-table order, the seven
         placement cases covering every culling outcome
    the fixed fallback instant 2026-11-29 03:00 UTC
      -> rom/main.c's SKY_* defines and sky_precompute's one fallback
         sky_time_build call (restated for N64P-7; see the Decision in
         test_the_fixed_instant_is_one_contract_across_the_rom_the_harness_and_the_spec)
      -> tests/c/render_main.c's sky_time_build literals
      -> docs/specs/N64P-6-prd.yaml's recorded instant
    the reserved readout rectangle src/render/starfield.h declares
      -> the literal rdpq_text_printf positions rom/main.c prints the readout
         and the fail() lines at, and the label stage's cached placements
      -> the label-rectangle collision rule, recomputed here from the header's
         own glyph constants against those very positions
    the recorded smoke measurement
      -> README's N64P-6 table and the shift Decision
      -> the N64P-10 record the control build reproduces
      -> tools/check_screenshot.py's thresholds the Decision quotes
    the startup stage lines
      -> rom/main.c's STAGE_LOG_* macros, debugf formats and count macros
      -> the committed tables' own row counts and the stick-figure JSON's
         distinct feature ids
      -> the harness's own above-horizon body count

Deterministic: the fixed instant and the committed data, no network, no
emulator, no Skyfield -- the harness binary supplies the computed places.  Run
with ``python3 -m pytest -q tests/test_n64p6_end_to_end.py``.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent

ROM_MAIN = ROOT / "rom" / "main.c"
ROM_MAKEFILE = ROOT / "rom" / "Makefile"
ROOT_MAKEFILE = ROOT / "Makefile"
STARFIELD_H = ROOT / "src" / "render" / "starfield.h"
STARFIELD_C = ROOT / "src" / "render" / "starfield.c"
PLANETS_C = ROOT / "src" / "sky" / "planets.c"
RENDER_MAIN = ROOT / "tests" / "c" / "render_main.c"
GEOJSON = ROOT / "data" / "constellations" / "constellations.lines.json"
README = ROOT / "README.md"
PRD = ROOT / "docs" / "specs" / "N64P-6-prd.yaml"
TOOLS = ROOT / "tools"

if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

import check_screenshot  # noqa: E402

#: The seven solar-system bodies the ticket names, in the order rom/main.c's
#: g_bodies table holds them and the PRD's EPIC-1 lists them.
BODY_ORDER = ("sun", "moon", "mercury", "venus", "mars", "jupiter", "saturn")

#: The bodies docs/specs/N64P-6-prd.yaml rules out of scope: no Uranus, Neptune
#: or Pluto marker or label, and no Earth row in the body table.
OUT_OF_SCOPE_BODIES = frozenset({"uranus", "neptune", "pluto", "earth"})

#: The entry points EPIC-1 names for the seven places, and the one sky_* call
#: tests/c/render_main.c adds to build the fixed instant itself.
BODY_ENTRY_POINTS = frozenset({
    "sky_sun_apparent_position",
    "sky_altaz_from_equatorial",
    "sky_moon_altaz",
    "sky_planet_altaz",
})

_HARNESS_INSTANT = re.compile(
    r"sky_time_build\(\s*(\d+),\s*(\d+),\s*(\d+),\s*(\d+),\s*(\d+),\s*(\d+),"
)
_PRD_INSTANT = re.compile(r"(\d{4})-(\d{2})-(\d{2}) (\d{2}):(\d{2})")

_BODY_TABLE_ROW = re.compile(
    r'\{\s*"([a-z]+)",\s*"([^"]+)",\s*(BODY_[A-Z]+_MARKER_SIZE),\s*'
    r'(BODY_[A-Z]+_MARKER_COLOR)\s*\}'
)
_BODY_SIZE_DEFINE = re.compile(
    r"^#\s*define\s+BODY_([A-Z]+)_MARKER_SIZE\s+([0-9]+(?:\.[0-9]+)?)f\b", re.M
)
_BODY_COLOR_DEFINE = re.compile(
    r"^#\s*define\s+BODY_([A-Z]+)_MARKER_COLOR\s+\{\s*(\d+),\s*(\d+),\s*(\d+),\s*(\d+)\s*\}",
    re.M,
)
_HARNESS_BODY_NAMES = re.compile(r"BODY_NAMES\[(?:\d+|\w+)\]\s*=\s*\{([^}]*)\}")
_LIBRARY_PLANET_NAMES = re.compile(r"BODY_NAMES\[\w+\]\s*=\s*\{([^}]*)\}")

_LITERAL_TEXT_POSITION = re.compile(
    r"rdpq_text_printf\(\s*NULL,\s*STARS_FONT_ID,\s*(\d+),\s*(\d+),"
)
_CACHED_TEXT_POSITION = re.compile(
    r"rdpq_text_printf\(\s*NULL,\s*STARS_FONT_ID,\s*screen\.x,\s*screen\.y,"
)

_STAR_ROW = re.compile(
    r'\{\s*(?P<hr>\d+),\s*"(?P<name>[^"]*)",\s*(?P<ra>-?[0-9.]+)f,\s*'
    r'(?P<dec>-?[0-9.]+)f\s*\}'
)
_CONSTELLATION_ROW = re.compile(
    r'\{\s*"(?P<id>[A-Za-z]{3})",\s*"(?P<name>[^"]+)",\s*(?P<ra>-?[0-9.]+)f,\s*'
    r'(?P<dec>-?[0-9.]+)f\s*\}'
)

_BODY_DATA_ROW = re.compile(
    r"^body name=(?P<name>[a-z]+) alt=(?P<alt>-?[0-9.]+) az=(?P<az>-?[0-9.]+)$",
    re.M,
)
_LABELSTAR_ROW = re.compile(
    r"^labelstar index=(?P<index>\d+) hr=(?P<hr>\d+) .*visible=(?P<visible>\d+)$",
    re.M,
)
_LABEL_CASE_ROW = re.compile(
    r"^label case=(?P<case>\d+) .*visible=(?P<visible>\d+)$", re.M
)

_SMOKE_ROW = re.compile(
    r"\|\s*`[0-9a-f]{7}`[^|]*\|\s*(?P<lit>[\d,]+)\s*\((?P<inside>[\d,]+) lit inside the box\)\s*"
    r"\|\s*(?P<bw>[\d,]+)\s*\|\s*(?P<or>[\d,]+)\s*\|\s*(?P<frac>0\.\d+)\s*"
    r"\|\s*(?P<luma>\d+)\s*\|"
)
_DECISION = re.compile(
    r"Decision: the shift — \+(?P<dlit>[\d,]+) lit pixels \((?P<from>[\d,]+) to (?P<to>[\d,]+)\)"
    r"\s+and \+(?P<dfrac>0\.\d+) non-black fraction\s+"
    r"\((?P<ffrom>0\.\d+) to (?P<fto>0\.\d+)\)"
)
_HUE_ROW = re.compile(
    r"\|\s*`make smoke`\s*\|\s*(?P<lit>[\d,]+)\s*\((?P<inside>[\d,]+) lit inside the box, "
    r"not counted\)\s*\|\s*(?P<bw>[\d,]+)\s*\|\s*(?P<or>[\d,]+)\s*\|"
)
_BODIES_QUOTE = re.compile(r"`(stage: bodies placed: placed=(\d+) above_horizon=(\d+))`")
_LABELS_QUOTE = re.compile(
    r"`(stage: labels anchored: stars=(\d+) constellations=(\d+) bodies=(\d+))`"
)
_INSIDE_BOX_CLAIM = re.compile(r"lit-inside-the-text-box count is unchanged at\s+([\d,]+)")
_QUOTED_THRESHOLD = {
    name: re.compile(rf"`{name}` \(([\d.]+)\)")
    for name in ("MIN_LIT_PIXELS", "MAX_NONBLACK_FRACTION",
                 "MIN_BLUEWHITE_PIXELS", "MIN_ORANGERED_PIXELS")
}


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _number(text: str) -> int:
    return int(text.replace(",", ""))


def _strip_c_comments(text: str) -> str:
    text = re.sub(r"/\*.*?\*/", " ", text, flags=re.S)
    return re.sub(r"//[^\n]*", " ", text)


def _int_define(text: str, name: str) -> int:
    match = re.search(rf"#define\s+{re.escape(name)}\s+(\d+)u?\b", text)
    assert match is not None, f"no integer #define {name}"
    return int(match.group(1))


def _float_define(text: str, name: str) -> float:
    match = re.search(rf"#define\s+{re.escape(name)}\s+\(?\s*(-?[0-9][0-9.eE+-]*)f\s*\)?", text)
    assert match is not None, f"no float32 #define {name}"
    return float(match.group(1))


def _section(title: str) -> str:
    """A README ``###`` section, up to the next heading of either level: a ``###``
    subsection that follows it is its own section, not part of it (the same rule
    ``tests/test_readme.py``'s ``_subsection`` uses)."""
    text = _read(README)
    start = text.index("\n### " + title) + 1
    ends = [pos for pos in (text.find("\n## ", start), text.find("\n### ", start))
            if pos != -1]
    end = min(ends) if ends else -1
    return text[start:] if end == -1 else text[start:end]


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


def _rom_body_rows() -> list[tuple[str, str]]:
    """rom/main.c's g_bodies rows as (catalog name, label text), in draw order."""
    text = _read(ROM_MAIN)
    start = text.index("static struct body_start g_bodies[BODY_COUNT]")
    block = text[text.index("{", start) : text.index("\n};", start)]
    return [(catalog, label) for catalog, label, _size, _colour in _BODY_TABLE_ROW.findall(block)]


def _rom_marker_constants() -> dict[str, tuple[float, tuple[int, int, int, int]]]:
    """The BODY_<NAME>_MARKER_SIZE/COLOR constants rom/main.c names."""
    code = _read(ROM_MAIN)
    sizes = {name: float(value) for name, value in _BODY_SIZE_DEFINE.findall(code)}
    colours = {
        name: (int(r), int(g), int(b), int(a))
        for name, r, g, b, a in _BODY_COLOR_DEFINE.findall(code)
    }
    assert set(sizes) == set(colours), (
        f"rom/main.c names marker sizes for {sorted(sizes)} but colours for "
        f"{sorted(colours)}"
    )
    return {name: (sizes[name], colours[name]) for name in sizes}


def _rom_instant() -> tuple[int, int, int, int, int, int]:
    """The SKY_* defines rom/main.c builds the fixed instant from."""
    code = _read(ROM_MAIN)
    names = ("SKY_YEAR", "SKY_MONTH", "SKY_DAY", "SKY_HOUR", "SKY_MINUTE", "SKY_SECOND")
    return tuple(_int_define(code, name) for name in names)


def _harness_instants() -> list[tuple[int, int, int, int, int, int]]:
    """Every sky_time_build literal tests/c/render_main.c builds an instant at."""
    matches = _HARNESS_INSTANT.findall(_read(RENDER_MAIN))
    assert matches, "tests/c/render_main.c builds no instant with a literal date"
    return [tuple(int(value) for value in match) for match in matches]


def _harness_body_names() -> list[str]:
    """The BODY_NAMES array tests/c/render_main.c places the bodies under."""
    match = _HARNESS_BODY_NAMES.search(_read(RENDER_MAIN))
    assert match is not None, "tests/c/render_main.c names no BODY_NAMES array"
    return re.findall(r'"([a-z]+)"', match.group(1))


def _library_planet_names() -> list[str]:
    """The planet names src/sky/planets.c accepts, from its own body table."""
    match = _LIBRARY_PLANET_NAMES.search(_read(PLANETS_C))
    assert match is not None, "src/sky/planets.c names no BODY_NAMES array"
    return re.findall(r'"([a-z]+)"', match.group(1))


def _committed_star_table() -> list[tuple[int, str]]:
    """The committed star-name block of src/render/starfield.c as (hr, name)."""
    text = _read(STARFIELD_C)
    block = text[
        text.index("/* BEGIN GENERATED STAR NAME TABLE */") :
        text.index("/* END GENERATED STAR NAME TABLE */")
    ]
    return [(int(match["hr"]), match["name"]) for match in _STAR_ROW.finditer(block)]


def _committed_constellation_table() -> list[tuple[str, str]]:
    """The committed constellation-name block of src/render/starfield.c as (id, name)."""
    text = _read(STARFIELD_C)
    block = text[
        text.index("/* BEGIN GENERATED CONSTELLATION NAME TABLE */") :
        text.index("/* END GENERATED CONSTELLATION NAME TABLE */")
    ]
    return [
        (match["id"], match["name"])
        for match in _CONSTELLATION_ROW.finditer(block)
    ]


def _json_feature_ids() -> list[str]:
    """The distinct feature ids of the committed stick-figure JSON, in
    first-appearance order: the count one constellation-name row answers to."""
    document = json.loads(_read(GEOJSON))
    ids: list[str] = []
    for feature in document["features"]:
        if feature["id"] not in ids:
            ids.append(feature["id"])
    return ids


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


def _render_harness_sources() -> list[str]:
    """The root Makefile's RENDER_HARNESS_SOURCES list, variables resolved: the
    exact sources the test-c gate builds the render harness from."""
    variables = _make_variables(_read(ROOT_MAKEFILE))
    assert "RENDER_HARNESS_SOURCES" in variables, (
        "the root Makefile names no RENDER_HARNESS_SOURCES variable"
    )
    return _resolve(variables["RENDER_HARNESS_SOURCES"], variables).split()


def _host_cflags() -> list[str]:
    """The root Makefile's HOST_CFLAGS: the flags the harness gate compiles with."""
    variables = _make_variables(_read(ROOT_MAKEFILE))
    assert "HOST_CFLAGS" in variables, "the root Makefile names no HOST_CFLAGS variable"
    return _resolve(variables["HOST_CFLAGS"], variables).split()


@pytest.fixture(scope="module")
def render_harness(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, str]:
    """The render harness the root Makefile's list builds, built with the gate's
    own flags and run once: its stdout is the chain's computed half."""
    compiler = shutil.which("gcc") or shutil.which("cc")
    if compiler is None:
        pytest.skip("no host C compiler on PATH")
    sources = _render_harness_sources()
    for required in (
        "src/render/starfield.c",
        "tests/c/render_main.c",
        "src/sky/sun.c",
        "src/sky/moon.c",
        "src/sky/planets.c",
    ):
        assert required in sources, (
            f"the root Makefile's render harness list has no {required}, so this "
            "gate would not build the units the ROM's body and label paths reach"
        )
    build = tmp_path_factory.mktemp("n64p6-harness")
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


# ---------------------------------------------------------------------------
# The fixed instant: one night across the ROM, the harness and the spec
# ---------------------------------------------------------------------------


def test_the_fixed_instant_is_one_contract_across_the_rom_the_harness_and_the_spec() -> None:
    """The instant every place on this chain is computed at is one number
    stated in three places: the SKY_* defines rom/main.c builds g_time from
    on the fixed-source path -- and its one sky_time_build call reads exactly
    those defines -- the literal tests/c/render_main.c builds the body,
    labelstar and tonight rows at, and the instant
    docs/specs/N64P-6-prd.yaml records.  A harness that moved its clock, a
    ROM that redefined the fallback night or a spec that recorded another
    instant would place the same bodies in a different sky while every
    per-file gate stayed green.

    Restated for N64P-7's fallback branch, not dropped (Decision below): the
    ROM may now boot on the cartridge RTC and build g_time from that reading
    through src/sky/sky.h's JD entry points instead, so the one
    sky_time_build call is sky_precompute's fixed-source fallback branch and
    the SKY_* instant is the fallback instant N64P-3 fixed.  The call is
    still the ROM's only one, still reads the six SKY_* defines, and now sits
    inside the g_fixed_source branch: a run that applied a clock reading
    never rebuilds the night from the fallback defines.  The RTC path's own
    chain is tests/test_n64p7_end_to_end.py's."""
    # Decision (N64P-7 restating this N64P-6 gate, naming N64P-3 and N64P-6):
    # N64P-3 fixed the night at 2026-11-29T03:00:00Z and this gate pinned the
    # ROM to it with its single unconditional sky_time_build call; N64P-7
    # deliberately relaxed that frozen constraint (docs/specs/N64P-7-prd.yaml's
    # "Departure from N64P-3/N64P-6": the fixed instant remains only as the
    # fallback), so the assertion is restated for the fallback branch rather
    # than dropped: the one sky_time_build call is pinned to sky_precompute's
    # g_fixed_source branch, still reading the six SKY_* defines, and the
    # fallback instant remains N64P-3's fixed instant -- still the instant the
    # render harness builds its rows at and the N64P-6 spec records.
    # Decision (N64P-8 restating this gate's harness side, on top of the
    # N64P-7 restatement above): N64P-8 fuses the sidereal rotation into the
    # per-frame star projection, and its render-harness parity section builds
    # two instants -- the fixed instant the ROM's table is frozen at, and the
    # later instant one sidereal hour on that the rotation turns the frozen
    # vectors to.  The fixed-instant contract is unchanged, so the harness side
    # of the gate now pins the harness's two committed instants: the ROM's
    # fixed instant and the parity section's later instant.  A harness that
    # moved its fixed clock, a ROM that redefined the fallback night or a spec
    # that recorded another instant would still place the same bodies in a
    # different sky and fail here.
    rom = _rom_instant()
    harness = _harness_instants()
    # The sidereal parity section's later instant: the fixed instant advanced
    # one solar hour, the instant tests/c/render_main.c's parity rows turn the
    # frozen star vectors to.
    parity_later = (2026, 11, 29, 4, 0, 0)
    assert rom in harness, (
        f"tests/c/render_main.c builds no instant at the ROM's SKY_* defines "
        f"{rom}; it builds {sorted(set(harness))}"
    )
    assert all(instant in (rom, parity_later) for instant in harness), (
        f"tests/c/render_main.c builds {sorted(set(harness))}, which is neither "
        f"the ROM's fixed instant {rom} nor the sidereal parity's later instant "
        f"{parity_later}"
    )

    code = _strip_c_comments(_read(ROM_MAIN))
    assert len(re.findall(r"\bsky_time_build\(", code)) == 1, (
        "rom/main.c calls sky_time_build more than once: the one fixed instant "
        "is built once on the fallback path and every star, body and anchor "
        "reads it from g_time"
    )
    assert re.search(
        r"sky_time_build\(SKY_YEAR, SKY_MONTH, SKY_DAY, SKY_HOUR, SKY_MINUTE,\s*"
        r"SKY_SECOND",
        code,
    ) is not None, (
        "rom/main.c's one sky_time_build call does not read the six SKY_* "
        "defines, so the instant the gate read is not the instant built"
    )
    precompute = _function_body(code, "static void sky_precompute(void)")
    assert re.search(
        r"if \(g_fixed_source\) \{\s*sky_time_build\(SKY_YEAR", precompute
    ) is not None, (
        "rom/main.c's one sky_time_build call is not inside sky_precompute's "
        "g_fixed_source branch: N64P-7 made the fixed instant the fallback, and "
        "a rebuild from the SKY_* defines on the RTC path would compute the "
        "night at an instant no clock reading applied"
    )

    spec_match = _PRD_INSTANT.search(_read(PRD))
    assert spec_match is not None, "docs/specs/N64P-6-prd.yaml records no instant"
    spec = tuple(int(part) for part in spec_match.groups())
    assert spec == rom[:5], (
        f"docs/specs/N64P-6-prd.yaml records {spec}, the ROM's instant is {rom}"
    )


# ---------------------------------------------------------------------------
# The body chain: library names, the ROM's table, the harness's rows
# ---------------------------------------------------------------------------


def test_the_body_names_are_one_chain_from_the_library_through_the_rom_to_the_harness() -> (
    None
):
    """The seven bodies are the same seven, in the same order, at every link:
    the catalog names rom/main.c's g_bodies table holds are the PRD's seven in
    the PRD's order, each row's label text is that body's own capitalised
    name, tests/c/render_main.c places its body rows under exactly those
    names in exactly that order, the five planets are names
    src/sky/planets.c accepts, and the out-of-scope bodies -- Uranus,
    Neptune, Pluto and the Earth row -- appear nowhere in the ROM's table."""
    rows = _rom_body_rows()
    rom_names = [catalog for catalog, _label in rows]
    assert rom_names == list(BODY_ORDER), (
        f"rom/main.c's g_bodies table holds {rom_names}, not the seven bodies "
        f"in the PRD's order {list(BODY_ORDER)}"
    )
    labels = [label for _catalog, label in rows]
    assert labels == [name.capitalize() for name in rom_names], (
        f"rom/main.c's g_bodies label column is {labels}, not each body's own "
        "capitalised name, so a body would be labelled with another's name"
    )

    harness_names = _harness_body_names()
    assert harness_names == rom_names, (
        f"tests/c/render_main.c places its body rows under {harness_names}, "
        f"rom/main.c's table holds {rom_names}"
    )

    library = _library_planet_names()
    planets = rom_names[2:]
    assert all(name in library for name in planets), (
        f"rom/main.c asks sky_planet_altaz for {planets}, which src/sky/"
        f"planets.c's accepted names {library} do not all carry"
    )
    assert not (OUT_OF_SCOPE_BODIES & set(rom_names)), (
        f"rom/main.c's body table carries out-of-scope bodies "
        f"{sorted(OUT_OF_SCOPE_BODIES & set(rom_names))}"
    )


def test_the_body_entry_points_are_the_same_three_in_the_rom_and_the_harness() -> None:
    """EPIC-1's three entry points are the whole placement: rom/main.c's
    bodies_precompute calls exactly sky_sun_apparent_position (through
    sky_altaz_from_equatorial for the Sun), sky_moon_altaz and
    sky_planet_altaz and no other sky_* function, and the harness's body rows
    go through the same set -- plus sky_time_build, which the ROM gets from
    g_time and the harness builds itself.  A harness that placed the bodies
    through another entry point would prove nothing about the ROM's places."""
    rom = _function_body(_strip_c_comments(_read(ROM_MAIN)), "static void bodies_precompute(void)")
    harness = _function_body(
        _strip_c_comments(_read(RENDER_MAIN)), "static void test_body_placement(void)"
    )
    rom_calls = set(re.findall(r"\b(sky_[a-z_]+)\(", rom))
    harness_calls = set(re.findall(r"\b(sky_[a-z_]+)\(", harness))
    assert rom_calls == BODY_ENTRY_POINTS, (
        f"rom/main.c's bodies_precompute calls {sorted(rom_calls)}, not exactly "
        f"the three EPIC-1 entry points {sorted(BODY_ENTRY_POINTS)}"
    )
    assert harness_calls == BODY_ENTRY_POINTS | {"sky_time_build"}, (
        f"tests/c/render_main.c's body rows call {sorted(harness_calls)}, not the "
        "ROM's entry points plus sky_time_build for the instant"
    )


def test_the_marker_sizes_and_colours_follow_the_prd_decision() -> None:
    """US-2's marker decision, held against the constants rom/main.c draws
    with: the Sun the largest and yellow, the Moon second and pale grey,
    Jupiter and Saturn the medium pair in orange and pale gold, Mercury,
    Venus and Mars the smaller three in grey, cream and red-orange -- a
    strictly descending size tier per the PRD's ordering, every marker at
    least the one pixel rdpq_fill_rectangle draws, and each colour the hue
    family the PRD names for that body."""
    constants = _rom_marker_constants()
    assert set(constants) == {name.upper() for name in BODY_ORDER}, (
        f"rom/main.c names marker constants for {sorted(constants)}, not the "
        "seven bodies' own constants"
    )
    sizes = {name: size for name, (size, _colour) in constants.items()}
    for name, size in sizes.items():
        assert size >= 1.0, (
            f"the {name} marker is {size} px, under the one pixel "
            "rdpq_fill_rectangle draws at all"
        )
    assert sizes["SUN"] > sizes["MOON"] > max(sizes["JUPITER"], sizes["SATURN"]), (
        f"the PRD's size tiers do not hold: Sun {sizes['SUN']} px, Moon "
        f"{sizes['MOON']} px, Jupiter/Saturn {sizes['JUPITER']}/{sizes['SATURN']} px"
    )
    assert max(sizes["JUPITER"], sizes["SATURN"]) > max(
        sizes["MERCURY"], sizes["VENUS"], sizes["MARS"]
    ), (
        f"the PRD's size tiers do not hold: the medium pair Jupiter/Saturn "
        f"{sizes['JUPITER']}/{sizes['SATURN']} px is not above the smaller "
        f"three {sizes['MERCURY']}/{sizes['VENUS']}/{sizes['MARS']} px"
    )

    colours = {name: colour[:3] for name, (_size, colour) in constants.items()}
    red, green, blue = colours["SUN"]
    assert (red, green, blue) == (255, 255, 0), (
        f"the Sun is marked RGBA{(*red, green, blue)}, not the yellow the PRD's "
        "decision names"
    )
    red, green, blue = colours["MOON"]
    assert max(red, green, blue) - min(red, green, blue) <= 16 and min(red, green, blue) >= 192, (
        f"the Moon is marked RGBA{(*red, green, blue)}, not the pale grey the "
        "PRD's decision names"
    )
    red, green, blue = colours["JUPITER"]
    assert red > green > blue and red >= 200, (
        f"Jupiter is marked RGBA{(*red, green, blue)}, not the orange the PRD's "
        "decision names"
    )
    red, green, blue = colours["SATURN"]
    assert red >= 200 and green >= 180 and 60 <= blue < green and red - green <= 40, (
        f"Saturn is marked RGBA{(*red, green, blue)}, not the pale gold the PRD's "
        "decision names"
    )
    red, green, blue = colours["MERCURY"]
    assert red == green == blue, (
        f"Mercury is marked RGBA{(*red, green, blue)}, not the grey the PRD's "
        "decision names"
    )
    red, green, blue = colours["VENUS"]
    assert red > green > blue and blue >= 150, (
        f"Venus is marked RGBA{(*red, green, blue)}, not the cream the PRD's "
        "decision names"
    )
    red, green, blue = colours["MARS"]
    assert red > green > blue and red >= 200 and green <= 150, (
        f"Mars is marked RGBA{(*red, green, blue)}, not the red-orange the PRD's "
        "decision names"
    )


# ---------------------------------------------------------------------------
# The harness's run against the ROM's tables
# ---------------------------------------------------------------------------


def test_the_render_harness_rows_are_the_rom_tables_rows(render_harness: tuple[Path, str]) -> (
    None
):
    """The chain's computed half, in one run of the harness the root Makefile
    builds: every body row the binary prints is the ROM's g_bodies catalog
    name in the ROM's table order, the 25 labelstar rows are the committed
    star table's own HRs in its own order -- the same table rom/main.c links
    and walks -- and the seven placement cases cover both outcomes of the
    placement rule, so the culling chain is exercised end to end."""
    _executable, output = render_harness

    body_rows = _BODY_DATA_ROW.findall(output)
    rom_names = [catalog for catalog, _label in _rom_body_rows()]
    assert [name for name, _alt, _az in body_rows] == rom_names, (
        f"the harness prints body rows {[name for name, _alt, _az in body_rows]}, "
        f"rom/main.c's g_bodies table holds {rom_names}"
    )

    star_rows = _LABELSTAR_ROW.findall(output)
    star_count = _int_define(_read(STARFIELD_H), "STARFIELD_STAR_NAME_COUNT")
    table = _committed_star_table()
    assert len(star_rows) == star_count == len(table), (
        f"the harness prints {len(star_rows)} labelstar rows, the header states "
        f"{star_count} and the committed table holds {len(table)}"
    )
    assert [int(row[1]) for row in star_rows] == [hr for hr, _name in table], (
        "the harness's labelstar rows are not the committed star table's HRs in "
        "the table's own order, so the harness and the ROM would label different "
        "stars"
    )

    cases = _LABEL_CASE_ROW.findall(output)
    assert len(cases) == 7, f"the harness prints {len(cases)} placement cases, not seven"
    assert [int(case[0]) for case in cases] == list(range(7))
    assert {int(case[1]) for case in cases} == {0, 1}, (
        "the seven placement cases do not cover both outcomes of the placement "
        "rule, so a culling rule could be off and every row still agree"
    )


# ---------------------------------------------------------------------------
# One render unit, one opening view
# ---------------------------------------------------------------------------


def test_the_rom_and_the_host_harness_compile_the_one_render_unit() -> None:
    """The render layer is one unit compiled into both binaries: rom/Makefile
    lists starfield.c among the ROM's sources and the root Makefile's render
    harness list carries the same src/render/starfield.c, and both programs
    include it through the same header path -- so the label helpers, the
    committed tables and the projection the host gate holds are the ones the
    console build draws with."""
    rom_makefile = _read(ROM_MAKEFILE)
    src_line = re.search(r"^src := .*$", rom_makefile, re.M)
    assert src_line is not None and "starfield.c" in src_line.group(0), (
        "rom/Makefile's src list does not carry starfield.c, so the ROM would "
        "not link the render unit the host harness holds"
    )
    sources = _render_harness_sources()
    assert "src/render/starfield.c" in sources, (
        "the root Makefile's render harness list does not carry "
        "src/render/starfield.c"
    )
    assert '#include "src/render/starfield.h"' in _read(ROM_MAIN), (
        "rom/main.c does not include src/render/starfield.h"
    )
    assert '#include "src/render/starfield.h"' in _read(RENDER_MAIN), (
        "tests/c/render_main.c does not include src/render/starfield.h"
    )


def test_the_harness_places_the_labels_through_the_views_opening_view() -> None:
    """The harness's label rows are placed through the same look direction the
    ROM opens on -- azimuth 180, altitude 30 in both -- so the placements the
    gate holds are the placements of the opening picture the README's smoke
    measurement describes, not of some other view."""
    rom = _read(ROM_MAIN)
    start = rom.index("static struct star_view g_view = {")
    block = rom[start : rom.index("};", start)]
    azimuth = re.search(r"\.azimuth_degrees\s*=\s*([0-9.]+)f", block)
    altitude = re.search(r"\.altitude_degrees\s*=\s*([0-9.]+)f", block)
    assert azimuth is not None and altitude is not None, (
        "rom/main.c's opening g_view names no azimuth and altitude"
    )
    rom_view = (float(azimuth.group(1)), float(altitude.group(1)))

    harness = _read(RENDER_MAIN)
    harness_view = (
        _float_define(harness, "LABEL_VIEW_AZIMUTH_DEGREES"),
        _float_define(harness, "LABEL_VIEW_ALTITUDE_DEGREES"),
    )
    assert harness_view == rom_view, (
        f"the harness places labels at view {harness_view}, the ROM opens on "
        f"{rom_view}"
    )


# ---------------------------------------------------------------------------
# The readout clearance: the header's rectangle over the ROM's own text
# ---------------------------------------------------------------------------


def test_the_readout_and_fail_lines_sit_inside_the_reserved_rectangle_the_header_declares() -> (
    None
):
    """US-6's readout clearance, held across the two files that own it: the
    literal rdpq_text_printf positions rom/main.c prints on the debug font --
    the two fail() lines at (8, 12) and (8, 28), the only literals left now
    docs/specs/N64P-11-prd.yaml US-6 moved the always-on readouts to the panel
    font at the title-safe baselines their gates hold -- are all inside the
    reserved rectangle src/render/starfield.h declares, the label printfs all
    take their position from the cached placement rather than a literal -- the
    label stage's three table printfs and the compass stage's, docs/specs/
    N64P-11-prd.yaml EPIC-2 -- and the collision rule the ROM computes from
    the header's glyph constants would skip a label anchored at any of those
    very positions, for any label width from one character up."""
    header = _read(STARFIELD_H)
    reserved_x = _float_define(header, "STARFIELD_LABEL_RESERVED_MAX_X")
    reserved_y = _float_define(header, "STARFIELD_LABEL_RESERVED_MAX_Y")
    advance = _float_define(header, "STARFIELD_GLYPH_ADVANCE_PX")
    height = _float_define(header, "STARFIELD_GLYPH_HEIGHT_PX")

    code = _strip_c_comments(_read(ROM_MAIN))
    # The set-time screen's own text is modal (docs/specs/N64P-7-prd.yaml
    # EPIC-2 / US-3): drawn only while the screen is open, after the labels,
    # and below the reserved readout rectangle -- a placement the set-time
    # gate in tests/test_rom_source.py holds it to -- so the readout clearance
    # does not cover it and the scan below drops the screen's text alone.
    screen = _function_body(code, "static void draw_set_time_screen(void)")
    assert _LITERAL_TEXT_POSITION.search(screen), (
        "the set-time screen prints no literal text, so the clearance scan's "
        "exclusion of it would cover nothing"
    )
    code = code.replace(screen, "", 1)
    positions = [(int(x), int(y)) for x, y in _LITERAL_TEXT_POSITION.findall(code)]
    assert positions.count((8, 12)) == 1 and positions.count((8, 28)) == 1, (
        f"rom/main.c prints literal text at {positions}, not the fail() lines' "
        "(8, 12) and (8, 28) -- the always-on readouts moved to the panel font's "
        "title-safe baselines docs/specs/N64P-11-prd.yaml US-6 names"
    )
    for x, y in positions:
        assert x < reserved_x and y < reserved_y, (
            f"the reserved rectangle x < {reserved_x}, y < {reserved_y} does not "
            f"cover the text printed at ({x}, {y}), so a label culled by the "
            "rectangle could still land on that line"
        )

    assert len(_CACHED_TEXT_POSITION.findall(code)) == 4, (
        "the label printfs are not all four taken from the cached screen "
        "placement -- the label stage's three table printfs and the compass "
        "stage's -- so a label could print at a fixed position"
    )

    for x, y in positions:
        for chars in range(1, 65):
            overlap = (
                x < reserved_x
                and x + chars * advance > 0.0
                and y - height < reserved_y
                and y > 0.0
            )
            assert overlap, (
                f"a label of {chars} characters anchored at ({x}, {y}) does not "
                "reach into the reserved rectangle under the header's own glyph "
                "constants, so the readout's own position is not protected by the "
                "collision rule"
            )


# ---------------------------------------------------------------------------
# The recorded smoke measurement
# ---------------------------------------------------------------------------


def test_the_smoke_decision_is_the_readme_tables_arithmetic_and_the_checker_constants() -> (
    None
):
    """The PRD's reliability constraint, held arithmetically: the Decision's
    deltas are the two README table rows' own difference, the control row is
    exactly the N64P-10 record the README says it reproduces (the lit,
    inside-the-box, blue-white and orange-red counts of the ``make smoke``
    row, and the non-black fraction and max luma of the same run's prose),
    every threshold the Decision quotes is the constant tools/check_screenshot.py
    holds, the N64P-6 row clears all of them, and the inside-the-box count the
    Decision calls unchanged is the two rows' own."""
    section = _section("Smoke picture with the bodies and labels (N64P-6)")
    decision = _DECISION.search(section)
    assert decision is not None, "the README records no N64P-6 shift Decision"
    recorded = decision.groupdict()

    rows = [match.groupdict() for match in _SMOKE_ROW.finditer(section)]
    assert len(rows) == 2, f"the README's N64P-6 smoke table carries {len(rows)} rows, not two"
    control = next(row for row in rows if _number(row["lit"]) == _number(recorded["from"]))
    drawn = next(row for row in rows if _number(row["lit"]) == _number(recorded["to"]))

    assert _number(recorded["to"]) - _number(recorded["from"]) == _number(recorded["dlit"]), (
        f"the Decision's +{recorded['dlit']} lit pixels is not the table's "
        f"{recorded['from']} to {recorded['to']}"
    )
    assert abs(
        float(recorded["dfrac"]) - (float(recorded["fto"]) - float(recorded["ffrom"]))
    ) < 1e-4, (
        f"the Decision's +{recorded['dfrac']} non-black fraction is not the table's "
        f"{recorded['ffrom']} to {recorded['fto']}"
    )
    assert control["frac"] == recorded["ffrom"] and drawn["frac"] == recorded["fto"], (
        "the Decision's fraction bounds are not the two table rows' own"
    )
    inside_claim = _INSIDE_BOX_CLAIM.search(section)
    assert inside_claim is not None, "the Decision does not state the inside-the-box count"
    assert _number(inside_claim.group(1)) == _number(control["inside"]) == _number(
        drawn["inside"]
    ), (
        f"the inside-the-box count the Decision calls unchanged is {inside_claim.group(1)}, "
        f"the rows hold {control['inside']} and {drawn['inside']}"
    )

    hue_section = _section("Measured ticks and hue counts (N64P-10)")
    hue_row = _HUE_ROW.search(hue_section)
    assert hue_row is not None, "the N64P-10 section records no `make smoke` hue row"
    control_counts = (control["lit"], control["inside"], control["bw"], control["or"])
    hue_counts = (hue_row["lit"], hue_row["inside"], hue_row["bw"], hue_row["or"])
    assert control_counts == hue_counts, (
        f"the control build's row {control_counts} is not the N64P-10 record {hue_counts}"
    )
    fraction = re.search(r"`non-black fraction` (0\.\d+) and", hue_section)
    luma = re.search(r"`max luma` (\d+) and", hue_section)
    assert fraction is not None and luma is not None, (
        "the N64P-10 section records no fraction and max luma for the `make smoke` run"
    )
    assert fraction.group(1) == control["frac"], (
        f"the N64P-10 fraction {fraction.group(1)} is not the control row's {control['frac']}"
    )
    assert luma.group(1) == control["luma"], (
        f"the N64P-10 max luma {luma.group(1)} is not the control row's {control['luma']}"
    )

    thresholds = {
        name: getattr(check_screenshot, name)
        for name in _QUOTED_THRESHOLD
    }
    for name, pattern in _QUOTED_THRESHOLD.items():
        quoted = pattern.search(section)
        assert quoted is not None, f"the Decision does not quote {name}"
        assert float(quoted.group(1)) == float(thresholds[name]), (
            f"the Decision quotes {name} as {quoted.group(1)}, tools/check_screenshot.py "
            f"holds {thresholds[name]}"
        )
    assert _number(drawn["lit"]) >= thresholds["MIN_LIT_PIXELS"], (
        f"the N64P-6 row's {drawn['lit']} lit pixels do not clear MIN_LIT_PIXELS "
        f"({thresholds['MIN_LIT_PIXELS']}), so the Decision's pass claim is false"
    )
    assert float(drawn["frac"]) <= thresholds["MAX_NONBLACK_FRACTION"], (
        f"the N64P-6 row's {drawn['frac']} non-black fraction does not clear "
        f"MAX_NONBLACK_FRACTION ({thresholds['MAX_NONBLACK_FRACTION']})"
    )
    assert _number(drawn["bw"]) >= thresholds["MIN_BLUEWHITE_PIXELS"], (
        f"the N64P-6 row's {drawn['bw']} blue-white pixels do not clear "
        f"MIN_BLUEWHITE_PIXELS ({thresholds['MIN_BLUEWHITE_PIXELS']})"
    )
    assert _number(drawn["or"]) >= thresholds["MIN_ORANGERED_PIXELS"], (
        f"the N64P-6 row's {drawn['or']} orange-red pixels do not clear "
        f"MIN_ORANGERED_PIXELS ({thresholds['MIN_ORANGERED_PIXELS']})"
    )


# ---------------------------------------------------------------------------
# The startup stage lines: the ROM's macros and tables, the README's quote
# ---------------------------------------------------------------------------


def test_the_readme_quotes_the_startup_lines_the_rom_macros_and_tables_produce(
    render_harness: tuple[Path, str],
) -> None:
    """The two startup stage lines the README quotes are the lines rom/main.c
    actually prints: the STAGE_LOG_* macros are the quoted prefixes, the two
    debugf calls carry the quoted count names and read the ROM's own count
    macros, and every quoted count is the number the chain's committed inputs
    give -- placed is BODY_COUNT and the g_bodies row count, stars is the
    header's star-name count and the committed table's own row count,
    constellations is the header's constellation count, the committed
    table's row count and the stick-figure JSON's distinct feature ids, and
    above_horizon is the count of the harness's own body rows above the
    horizon at the fixed instant."""
    _executable, output = render_harness
    readme = _read(README)
    code = _strip_c_comments(_read(ROM_MAIN))
    header = _read(STARFIELD_H)

    bodies_quote = _BODIES_QUOTE.search(readme)
    labels_quote = _LABELS_QUOTE.search(readme)
    assert bodies_quote is not None and labels_quote is not None, (
        "the README quotes neither startup stage line"
    )

    assert '#define STAGE_LOG_BODIES "stage: bodies placed"' in _read(ROM_MAIN), (
        "rom/main.c's STAGE_LOG_BODIES is not the prefix the README quotes"
    )
    assert '#define STAGE_LOG_LABELS "stage: labels anchored"' in _read(ROM_MAIN), (
        "rom/main.c's STAGE_LOG_LABELS is not the prefix the README quotes"
    )
    assert re.search(
        r'debugf\("%s: placed=%d above_horizon=%d\\n", STAGE_LOG_BODIES,\s*'
        r"g_body_placed, g_body_above_horizon\);",
        code,
    ), "rom/main.c's bodies debugf does not report placed and above_horizon"
    assert re.search(
        r'debugf\("%s: stars=%d constellations=%d bodies=%d\\n", STAGE_LOG_LABELS,\s*'
        r"STARFIELD_STAR_NAME_COUNT, STARFIELD_CONSTELLATION_NAME_COUNT,\s*BODY_COUNT\);",
        code,
    ), "rom/main.c's labels debugf does not report the three anchor counts"

    body_count = _int_define(code, "BODY_COUNT")
    placed = int(bodies_quote.group(2))
    above = int(bodies_quote.group(3))
    assert placed == body_count == len(_rom_body_rows()), (
        f"the README quotes placed={placed}, BODY_COUNT is {body_count} and the "
        "g_bodies table holds another row count"
    )
    harness_above = sum(
        1 for _name, alt, _az in _BODY_DATA_ROW.findall(output) if float(alt) > 0.0
    )
    assert above == harness_above, (
        f"the README quotes above_horizon={above}, the harness's body rows at the "
        f"fixed instant stand {harness_above} above the horizon"
    )

    stars = int(labels_quote.group(2))
    constellations = int(labels_quote.group(3))
    bodies = int(labels_quote.group(4))
    star_count = _int_define(header, "STARFIELD_STAR_NAME_COUNT")
    constellation_count = _int_define(header, "STARFIELD_CONSTELLATION_NAME_COUNT")
    json_ids = _json_feature_ids()
    assert stars == star_count == len(_committed_star_table()), (
        f"the README quotes stars={stars}, the header states {star_count} and the "
        "committed star table holds another row count"
    )
    assert constellations == constellation_count == len(_committed_constellation_table()) == (
        len(json_ids)
    ), (
        f"the README quotes constellations={constellations}, the header states "
        f"{constellation_count}, the committed constellation table holds "
        f"{len(_committed_constellation_table())} rows and the JSON's distinct "
        f"feature ids are {len(json_ids)}"
    )
    assert bodies == body_count, (
        f"the README quotes bodies={bodies}, BODY_COUNT is {body_count}"
    )


# ---------------------------------------------------------------------------
# The constellation labels: the full-name field of the committed table
# ---------------------------------------------------------------------------


def test_the_rom_labels_constellations_from_the_full_name_field_of_the_committed_table() -> (
    None
):
    """US-4's "the full name, never the three-letter id" at the field level:
    the header's constellation entry keeps the three-letter id and the full
    IAU name as its first two fields, rom/main.c's label stage prints the
    ``name`` field and never the ``id`` one, and label_precompute anchors the
    labels from the same committed tables -- the star and constellation rows
    through starfield_label_anchor at the one g_time instant, the body anchors
    from the vectors bodies_precompute stored."""
    header = _read(STARFIELD_H)
    start = header.index("struct constellation_name_entry {")
    block = header[start : header.index("};", start)]
    fields = [first or second for first, second in
              re.findall(r"const char\s+\*(\w+);|float\s+(\w+);", block)]
    assert fields == ["id", "name", "ra_hours", "dec_degrees"], (
        f"struct constellation_name_entry declares {fields}, not the id, full "
        "name and anchor order the label stage reads"
    )
    assert "three-letter feature id" in block and "full IAU constellation name" in block, (
        "struct constellation_name_entry does not say which field is the id and "
        "which is the full name"
    )

    code = _strip_c_comments(_read(ROM_MAIN))
    assert "starfield_constellation_names[i].name" in code, (
        "rom/main.c does not print the constellation table's full-name field"
    )
    assert "starfield_constellation_names[i].id" not in code, (
        "rom/main.c prints the three-letter feature id as constellation text"
    )

    precompute = _function_body(code, "static void label_precompute(void)")
    assert re.search(
        r"starfield_label_anchor\(\s*starfield_star_names\[i\]\.ra_hours,\s*"
        r"starfield_star_names\[i\]\.dec_degrees,\s*&g_time,",
        precompute,
    ), "label_precompute does not anchor the star rows through starfield_label_anchor at g_time"
    assert re.search(
        r"starfield_label_anchor\(\s*starfield_constellation_names\[i\]\.ra_hours,\s*"
        r"starfield_constellation_names\[i\]\.dec_degrees,\s*&g_time,",
        precompute,
    ), (
        "label_precompute does not anchor the constellation rows through "
        "starfield_label_anchor at g_time"
    )
    assert "g_body_label_anchor[i] = g_bodies[i].vector;" in precompute, (
        "label_precompute does not take the body anchors from the vectors "
        "bodies_precompute stored"
    )
