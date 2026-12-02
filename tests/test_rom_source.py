"""Source-level gates on rom/main.c: the view the ROM opens with, the DragonFS mount
it must not ignore, the emulator-visible stage log it reports through, and the display,
rectangle and text setup the N64P-4 black-screen diagnosis settled -- including the
screen size the ROM draws to agreeing with the one src/render/starfield.c projects onto.

No emulator is installed in the host gates, so what this gate can hold the ROM to
is what its source states against the contracts it is written from:

* docs/specs/N64P-3-prd.yaml names the opening view of the stick-panned field
  (start azimuth 180, altitude 30) and the on-screen reporting of a DFS failure;
* /opt/libdragon-src/include/dragonfs.h declares dfs_init as returning an int
  status with DFS_ESUCCESS == 0 and negative errors;
* /opt/libdragon-src/include/debug.h declares debug_init_emulog (and only aliases
  the deprecated debug_init_isviewer to it), and defines debugf as a real function
  unless NDEBUG is defined -- so the stage counters the N64P-4 spec keeps in the
  ROM permanently must survive the console build's flags;
* /opt/libdragon-src/include/display.h declares display_init's five options, gives
  RESOLUTION_320x240 the 320 x 240 its name states, and keeps ANTIALIAS_RESAMPLE as
  the deprecated alias of the FILTERS_RESAMPLE the ROM is called with;
* /opt/libdragon-src/include/rdpq_rect.h defines rdpq_fill_rectangle as the RDP
  FILL_RECTANGLE command fed int32 subpixel coordinates (every float argument times
  four), documents exclusive bottom-right bounds, and silently drops a rectangle that
  is under four subpixels -- one pixel -- wide or tall;
* /opt/libdragon-src/include/rdpq_font.h gives FONT_BUILTIN_DEBUG_MONO the value 1,
  which is the font slot rom/main.c registers it in.

These are the kind of change no other gate here would notice: a start altitude
typed differently still compiles, a discarded dfs_init status still compiles, and
replacing debug_init_emulog with its deprecated alias, a dropped stage counter or
a -DNDEBUG in the ROM flags all compile too -- they just take away the log that
tells an implementer how far startup got.
The view test also reads the field of view out of src/render/starfield.c, so the
opening altitude is checked against the geometry it is supposed to show rather
than against a second copy of the number.

The display, rectangle and text rules are the N64P-4 black-screen fix pinned at source
level.  That diagnosis (docs/specs/N64P-4-prd.yaml's Decision that only a proven cause
may change DEPTH_16_BPP, the buffer count or the FILTERS options, and the cause README
records for make smoke) ruled the display setup, the attach-and-fill pattern and the
star geometry in or out and found ares running with no RDP renderer for want of a
Vulkan driver, so rom/main.c was left as it stood.  What is pinned here is therefore
the setup the diagnosis settled -- display_init's five options, fill mode and colour
re-established before each frame's rectangles, the clamps that keep a star dot inside
the surface, and the guarantee that no dot is thinner than the pixel rdpq_fill_rectangle
would drop without a word -- not a rounding of the star origin that the diagnosis found
no need of.  A star dot is still drawn as a fill rectangle rather than a point because
libdragon has no rdpq_point (the same spec constraint).

Run with `python3 -m pytest -q tests/test_rom_source.py` or as part of `make test`.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
ROM_MAIN = ROOT / "rom" / "main.c"
STARFIELD_C = ROOT / "src" / "render" / "starfield.c"
PRD = ROOT / "docs" / "specs" / "N64P-3-prd.yaml"

_INST = Path(os.environ.get("N64_INST", "/opt/libdragon"))
#: The libdragon header the dfs_init contract is read from: the source tree the
#: toolchain was built from (AGENTS.md), or the installed copy under N64_INST.
DRAGONFS_HEADER_CANDIDATES = (
    Path("/opt/libdragon-src/include/dragonfs.h"),
    _INST / "mips64-elf" / "include" / "dragonfs.h",
    _INST / "include" / "dragonfs.h",
)
DRAGONFS_HEADER = next((path for path in DRAGONFS_HEADER_CANDIDATES if path.is_file()),
                       DRAGONFS_HEADER_CANDIDATES[0])
#: The libdragon header the debugf / debug_init_emulog contract is read from, on
#: the same source-or-installed candidate rule as the DragonFS header above.
DEBUG_HEADER_CANDIDATES = (
    Path("/opt/libdragon-src/include/debug.h"),
    _INST / "mips64-elf" / "include" / "debug.h",
    _INST / "include" / "debug.h",
)
DEBUG_HEADER = next((path for path in DEBUG_HEADER_CANDIDATES if path.is_file()),
                    DEBUG_HEADER_CANDIDATES[0])


def _libdragon_header(name: str) -> Path:
    """One libdragon header, on the source-or-installed candidate rule the DragonFS
    and debug headers above are resolved by: the tree the toolchain was built from
    (AGENTS.md) first, then the copies installed under N64_INST."""
    source = Path("/opt/libdragon-src/include") / name
    for candidate in (source,
                      _INST / "mips64-elf" / "include" / name,
                      _INST / "include" / name):
        if candidate.is_file():
            return candidate
    return source


DISPLAY_HEADER = _libdragon_header("display.h")
RDPQ_RECT_HEADER = _libdragon_header("rdpq_rect.h")
RDPQ_FONT_HEADER = _libdragon_header("rdpq_font.h")
ROM_MAKEFILE = ROOT / "rom" / "Makefile"

_MAIN_C = ROM_MAIN.read_text(encoding="utf-8")


def _prd_opening_view() -> tuple[float, float]:
    """The ``(azimuth, altitude)`` the PRD names for the start of the panned view."""
    text = PRD.read_text(encoding="utf-8")
    match = re.search(
        r"start azimuth ([0-9.]+), altitude ([0-9.]+)",
        text,
    )
    assert match is not None, "the PRD does not state a start azimuth and altitude"
    return float(match.group(1)), float(match.group(2))


def _rom_opening_view() -> tuple[float, float]:
    """The float32 initialiser of the ROM's ``g_view``, as written in rom/main.c."""
    match = re.search(
        r"struct star_view g_view = \{\s*"
        r"\.azimuth_degrees = ([0-9.]+)f,\s*"
        r"\.altitude_degrees = ([0-9.]+)f,?\s*\};",
        _MAIN_C,
    )
    assert match is not None, (
        "rom/main.c does not initialise g_view with float32 azimuth_degrees and "
        "altitude_degrees literals"
    )
    return float(match.group(1)), float(match.group(2))


def _fov_half_height() -> float:
    """Half of the vertical field of view, read from src/render/starfield.c."""
    match = re.search(r"#define STARFIELD_FOV_Y_DEGREES ([0-9.]+)f", STARFIELD_C.read_text())
    assert match is not None, "src/render/starfield.c does not define STARFIELD_FOV_Y_DEGREES"
    return float(match.group(1)) / 2.0


def test_the_rom_opens_on_the_view_the_prd_names() -> None:
    """The start view is the PRD's azimuth 180, altitude 30, not a rounded guess."""
    want_azimuth, want_altitude = _prd_opening_view()
    got_azimuth, got_altitude = _rom_opening_view()
    assert got_azimuth == want_azimuth, (
        f"rom/main.c starts at azimuth {got_azimuth}; the PRD says {want_azimuth}"
    )
    assert got_altitude == want_altitude, (
        f"rom/main.c starts at altitude {got_altitude}; the PRD says {want_altitude}"
    )


def test_the_opening_view_comment_states_the_same_numbers() -> None:
    """The comment above g_view is the reader's only statement of the opening view,
    so it carries the two numbers rather than prose that can drift off them."""
    declaration = _MAIN_C.index("struct star_view g_view")
    block = _MAIN_C[_MAIN_C.rindex("/*", 0, declaration) : declaration]
    got_azimuth, got_altitude = _rom_opening_view()
    stated = f"azimuth {got_azimuth:g}, altitude {got_altitude:g}"
    assert stated in block, f"the comment above g_view does not state {stated}"


def test_the_opening_view_is_inside_the_view_ranges_and_shows_the_horizon() -> None:
    """Altitude 30 is what makes the bottom half of the field a sky above the
    horizon: the field reaches 33.75 degrees below the look direction, so at 30
    the bottom edge is 3.75 degrees under the horizon and horizon stars land in
    the lower half, while at 45 the whole field would sit above the horizon."""
    azimuth, altitude = _rom_opening_view()
    half_height = _fov_half_height()
    assert 0.0 <= azimuth < 360.0, azimuth
    assert 0.0 <= altitude <= 90.0, altitude
    assert altitude <= half_height, (
        f"the opening altitude {altitude} is above half the {2 * half_height} degree field, "
        "which puts the whole view above the horizon"
    )
    assert half_height - altitude > 0.0, (
        "the opening view does not reach below the horizon, so no horizon star is drawn"
    )


def test_every_dfs_init_call_checks_its_status_against_dfs_esuccess() -> None:
    """dfs_init is not a void mount: each call's status is compared and a failure
    is reported on screen through fail() rather than falling through."""
    calls = [match.start() for match in re.finditer(r"\bdfs_init\s*\(", _MAIN_C)]
    assert calls, "rom/main.c never calls dfs_init"
    for start in calls:
        line = _MAIN_C[start : _MAIN_C.index("\n", start)]
        assert re.match(r"dfs_init\s*\([^)]*\)\s*!=\s*DFS_ESUCCESS", line), (
            "rom/main.c calls dfs_init without comparing the status to "
            f"DFS_ESUCCESS: {line.strip()}"
        )
        following = _MAIN_C[start : start + 400]
        assert re.search(r"fail\s*\(", following), (
            "a dfs_init failure does not reach the on-screen fail() reporter"
        )


@pytest.mark.skipif(not DRAGONFS_HEADER.is_file(), reason=f"{DRAGONFS_HEADER} is not installed")
def test_the_dfs_status_check_matches_the_header_that_declares_it() -> None:
    """The status names come from dragonfs.h: dfs_init returns int, DFS_ESUCCESS is
    0, and the errors are negative, so `!= DFS_ESUCCESS` is the failure test."""
    header = DRAGONFS_HEADER.read_text(encoding="utf-8")
    assert re.search(r"int\s+dfs_init\s*\(", header), "dragonfs.h does not declare dfs_init as int"
    success = re.search(r"#define\s+DFS_ESUCCESS\s+([0-9-]+)", header)
    assert success is not None, "dragonfs.h does not define DFS_ESUCCESS"
    assert int(success.group(1)) == 0, f"DFS_ESUCCESS is {success.group(1)} in {DRAGONFS_HEADER}"
    errors = re.findall(r"#define\s+DFS_E[A-Z]+\s+(-[0-9]+)", header)
    assert errors, "dragonfs.h states no negative DFS_E status, so != DFS_ESUCCESS is unverified"
    assert "DFS_DEFAULT_LOCATION" in _MAIN_C, "rom/main.c does not mount DFS_DEFAULT_LOCATION"
    bare_zero = re.search(r"dfs_init\s*\([^)]*\)\s*!=\s*0", _MAIN_C)
    assert bare_zero is None, (
        "rom/main.c compares dfs_init against a bare 0 instead of the header's DFS_ESUCCESS"
    )


def _main_body() -> str:
    """The body of main(): where the debug channels are opened and the stages run."""
    start = _MAIN_C.index("int main(void)")
    return _MAIN_C[start:]


def _strip_c_comments(text: str) -> str:
    """The code with the block comments gone, for rules about what the code says.

    rom/main.c documents its reasoning in comments that name the very things a rule
    forbids (the deprecated debug_init_isviewer, for instance), so a rule over the
    raw file would read the explanation as if it were the code.
    """
    return re.sub(r"/\*.*?\*/", " ", text, flags=re.S)


def _strip_make_comments(text: str) -> str:
    """The Makefile without its comment text, for rules about its variables and flags."""
    return re.sub(r"#[^\n]*", "", text)


def _debugf_calls(body: str) -> list[tuple[int, str]]:
    """Every debugf call in ``body`` as ``(offset, call text)``."""
    return [
        (match.start(), match.group(0))
        for match in re.finditer(r"debugf\((?:[^()]|\([^()]*\))*\)", body)
    ]


def _n64_mk() -> Path:
    """The n64.mk rom/Makefile includes, resolved from its own include line."""
    include = re.search(r"^include\s+\$\(N64_INST\)/(\S+)/n64\.mk$", ROM_MAKEFILE.read_text(), re.M)
    assert include is not None, "rom/Makefile does not include $(N64_INST)/<dir>/n64.mk"
    return _INST / include.group(1) / "n64.mk"


@pytest.mark.skipif(not DEBUG_HEADER.is_file(), reason=f"{DEBUG_HEADER} is not installed")
def test_the_rom_opens_the_emulator_debug_channel_the_header_declares() -> None:
    """ares provides no USB device, so debug_init_usblog alone prints nothing here:
    the emulator channel debug_init_emulog has to be opened too, under the name
    debug.h declares rather than under the debug_init_isviewer alias of it."""
    header = DEBUG_HEADER.read_text(encoding="utf-8")
    assert re.search(r"bool\s+debug_init_emulog\s*\(\s*void\s*\)\s*;", header), (
        f"{DEBUG_HEADER} does not declare debug_init_emulog(void)"
    )
    assert re.search(r"#define\s+debug_init_isviewer\s+debug_init_emulog", header), (
        f"{DEBUG_HEADER} does not alias debug_init_isviewer to debug_init_emulog, "
        "so this test's rule against the alias is unverified"
    )

    body = _strip_c_comments(_main_body())
    assert re.search(r"debug_init_emulog\s*\(\s*\)\s*;", body), (
        "rom/main.c does not call debug_init_emulog() in main()"
    )
    assert re.search(r"debug_init_usblog\s*\(\s*\)\s*;", body), (
        "rom/main.c no longer calls debug_init_usblog() alongside it"
    )
    assert "debug_init_isviewer" not in body, (
        "rom/main.c calls the deprecated debug_init_isviewer instead of debug_init_emulog"
    )
    assert body.index("debug_init_emulog") < body.index("display_init"), (
        "rom/main.c opens the emulator log after display_init, so a failure inside "
        "display setup is logged on no channel"
    )


@pytest.mark.skipif(not DEBUG_HEADER.is_file(), reason=f"{DEBUG_HEADER} is not installed")
def test_the_stage_debugf_lines_report_the_three_startup_counts() -> None:
    """The three counters the N64P-4 spec keeps in the ROM permanently: how many
    records the catalog held, how many of them were above the horizon, and what the
    first presented frame was worth.  Each debugf must sit directly on the stage it
    reports, so a stage that bails out leaves its line unprinted."""
    body = _strip_c_comments(_main_body())
    flat = " ".join(body.split())
    calls = _debugf_calls(flat)
    assert len(calls) == 3, (
        f"rom/main.c logs {len(calls)} stage lines in main(); the frame loop must stay "
        "quiet so the three startup counts are not buried in per-frame spam"
    )

    def stage_call(stage: str, macro: str, counter: str, before: str) -> None:
        found = [(offset, call) for offset, call in calls if macro in call]
        assert len(found) == 1, (
            f"rom/main.c has {len(found)} debugf lines naming {macro} for the {stage} stage"
        )
        offset, call = found[0]
        assert counter in call, f"rom/main.c's {stage} log line does not report {counter}"
        assert flat[:offset].rstrip().endswith(before), (
            f"rom/main.c's {stage} log line does not directly follow {before}, so it "
            "does not report that stage's outcome"
        )

    stage_call("catalog_load", "STAGE_LOG_CATALOG", "g_star_count", "catalog_load();")
    stage_call("sky_precompute", "STAGE_LOG_SKY", "g_sky_star_count", "sky_precompute();")
    stage_call(
        "first frame",
        "STAGE_LOG_FIRST_FRAME",
        "delta_time",
        "if (first_frame) { first_frame = 0;",
    )

    for name in ("STAGE_LOG_CATALOG", "STAGE_LOG_SKY", "STAGE_LOG_FIRST_FRAME"):
        assert re.search(rf"#define\s+{name}\s+\"", _MAIN_C), (
            f"rom/main.c uses {name} without defining it as a stage name"
        )


def test_the_rom_build_does_not_define_ndebug() -> None:
    """debug.h turns debugf (and every debug_init_*) into a no-op macro under NDEBUG,
    which would silence the stage log without changing a single line of rom/main.c."""
    makefile = _strip_make_comments(ROM_MAKEFILE.read_text(encoding="utf-8"))
    assert re.search(r"^include\s+\$\(N64_INST\)/\S+/n64\.mk$", makefile, re.M), (
        "rom/Makefile no longer includes n64.mk, so the console flags this rule is "
        "about are no longer the flags the ROM is built with"
    )
    assert not re.search(r"-DNDEBUG|#\s*define\s+NDEBUG", makefile), (
        "rom/Makefile defines NDEBUG, which makes debug.h turn the stage debugf "
        "lines into the no-op macro"
    )


@pytest.mark.skipif(
    not (_n64_mk().is_file() and DEBUG_HEADER.is_file()),
    reason=f"{_n64_mk()} or {DEBUG_HEADER} is not installed",
)
def test_n64_mk_console_flags_keep_debugf_live() -> None:
    """n64.mk's own console flags are -DN64 -O2 -Wall -Werror and carry no -DNDEBUG,
    so the ROM build that includes it keeps debugf as the real function debug.h
    declares inside its #ifndef NDEBUG branch."""
    path = _n64_mk()
    n64_mk = path.read_text(encoding="utf-8")
    assert re.search(r"-DN64\b", n64_mk), f"{path} no longer defines -DN64 on the console flags"
    assert not re.search(r"-DNDEBUG|#\s*define\s+NDEBUG", n64_mk), (
        f"{path} defines NDEBUG, which compiles the stage debugf lines out of every ROM"
    )
    header = DEBUG_HEADER.read_text(encoding="utf-8")
    noop = header.find("#define debugf(msg, ...)")
    declaration = header.find("void debugf(const char *msg, ...);")
    assert declaration != -1, f"{DEBUG_HEADER} does not declare debugf"
    guard = header.find("#ifndef NDEBUG")
    assert guard != -1 and guard < declaration, (
        f"{DEBUG_HEADER} does not declare debugf inside its #ifndef NDEBUG branch"
    )
    assert noop == -1 or noop > declaration, (
        f"{DEBUG_HEADER} defines the no-op debugf before the real declaration"
    )


# ---------------------------------------------------------------------------
# The display, rectangle and text setup the N64P-4 black-screen diagnosis settled.
# ---------------------------------------------------------------------------


def _define_number(text: str, name: str, path: Path) -> float:
    """The number one ``#define`` names, whether it is written as an integer (the
    ROM's STARS_SCREEN_WIDTH) or as a float32 literal (starfield.c's
    STARFIELD_SCREEN_WIDTH): both are screen geometry, and comparing them as floats
    is what lets one rule cover the integer and the float spelling."""
    match = re.search(rf"#define\s+{name}\s+([0-9.]+)\s*f?", text)
    assert match is not None, f"{path} does not define {name} as a number"
    return float(match.group(1))


def _display_init_arguments() -> tuple[str, str, int, str, str]:
    """display_init's five arguments as rom/main.c writes them."""
    match = re.search(
        r"display_init\s*\(\s*(RESOLUTION_[0-9x]+)\s*,\s*(DEPTH_[0-9A-Z_]+)\s*,\s*"
        r"([0-9]+)\s*,\s*(GAMMA_[A-Z_]+)\s*,\s*(FILTERS_[A-Z_]+)\s*\)",
        _MAIN_C,
        re.S,
    )
    assert match is not None, (
        "rom/main.c does not call display_init with a resolution, a bit depth, a "
        "buffer count, a gamma option and a filter option"
    )
    return match.group(1), match.group(2), int(match.group(3)), match.group(4), match.group(5)


def _draw_stars_body() -> str:
    """The body of draw_stars(), comments stripped: the geometry of one star dot."""
    start = _MAIN_C.index("static void draw_stars(void)")
    stop = _MAIN_C.index("int main(void)")
    return _strip_c_comments(_MAIN_C[start:stop])


def _frame_loop() -> str:
    """main()'s frame loop, comments stripped: the per-frame RDP setup."""
    body = _strip_c_comments(_main_body())
    start = body.index("while (1) {")
    return body[start:]


def test_the_rom_draws_to_the_screen_the_projection_maps_onto() -> None:
    """STARS_SCREEN_WIDTH/HEIGHT (the resolution display_init is called with, and the
    edge the star rectangles are clamped to) and STARFIELD_SCREEN_WIDTH/HEIGHT (the
    size starfield_project scales its [-1, 1] view box onto) are the same screen.
    Split them and the field is drawn at the size the projection does not think the
    screen is: the clamp and the projection disagree about which stars are on screen
    and where the last column is, and nothing but the screen they both name here
    would notice."""
    rom_width = _define_number(_MAIN_C, "STARS_SCREEN_WIDTH", ROM_MAIN)
    rom_height = _define_number(_MAIN_C, "STARS_SCREEN_HEIGHT", ROM_MAIN)
    field_width = _define_number(STARFIELD_C.read_text(encoding="utf-8"),
                                 "STARFIELD_SCREEN_WIDTH", STARFIELD_C)
    field_height = _define_number(STARFIELD_C.read_text(encoding="utf-8"),
                                  "STARFIELD_SCREEN_HEIGHT", STARFIELD_C)

    assert rom_width == field_width, (
        f"rom/main.c draws to a {rom_width} wide screen while src/render/starfield.c "
        f"projects onto {field_width}"
    )
    assert rom_height == field_height, (
        f"rom/main.c draws to a {rom_height} tall screen while src/render/starfield.c "
        f"projects onto {field_height}"
    )
    assert rom_width > 0.0 and rom_height > 0.0, (rom_width, rom_height)


@pytest.mark.skipif(not DISPLAY_HEADER.is_file(), reason=f"{DISPLAY_HEADER} is not installed")
def test_the_display_setup_is_the_one_the_diagnosis_left_settled() -> None:
    """The N64P-4 diagnosis ruled the display setup out as the cause of the all-black
    frame (ares had no RDP renderer for want of a Vulkan driver) and left it as
    N64P-3 had it: the spec's Decision allows a change to DEPTH_16_BPP, the buffer
    count or the FILTERS options only if a diagnosis proves them the cause, and this
    test is what such a change has to depart from.  The names it pins are read out of
    display.h, which declares them, rather than restated here."""
    header = DISPLAY_HEADER.read_text(encoding="utf-8")
    assert re.search(
        r"void\s+display_init\s*\(\s*resolution_t\s+\w+\s*,\s*bitdepth_t\s+\w+\s*,\s*"
        r"uint32_t\s+\w+\s*,\s*gamma_t\s+\w+\s*,\s*filter_options_t\s+\w+\s*\)\s*;",
        header,
    ), f"{DISPLAY_HEADER} does not declare display_init with five options"

    resolution = re.search(
        r"RESOLUTION_320x240\s*=\s*\{\s*\.width\s*=\s*([0-9]+)\s*,\s*\.height\s*=\s*([0-9]+)",
        header,
    )
    assert resolution is not None, f"{DISPLAY_HEADER} does not define RESOLUTION_320x240"
    header_width, header_height = int(resolution.group(1)), int(resolution.group(2))
    assert (header_width, header_height) == (
        _define_number(_MAIN_C, "STARS_SCREEN_WIDTH", ROM_MAIN),
        _define_number(_MAIN_C, "STARS_SCREEN_HEIGHT", ROM_MAIN),
    ), (
        f"{DISPLAY_HEADER} says RESOLUTION_320x240 is {header_width} x {header_height}, "
        "which is no longer the screen rom/main.c names in STARS_SCREEN_WIDTH/HEIGHT"
    )

    deprecated = re.search(r"#define\s+ANTIALIAS_RESAMPLE\s+FILTERS_RESAMPLE", header)
    assert deprecated is not None, (
        f"{DISPLAY_HEADER} no longer aliases ANTIALIAS_RESAMPLE to FILTERS_RESAMPLE, "
        "so this test's rule against the deprecated name is unverified"
    )

    resolution_name, bit_depth, buffers, gamma, filters = _display_init_arguments()
    assert resolution_name == "RESOLUTION_320x240", (
        f"rom/main.c opens {resolution_name}; the settled setup is RESOLUTION_320x240"
    )
    assert bit_depth == "DEPTH_16_BPP", (
        f"rom/main.c asks for {bit_depth}; the settled setup is DEPTH_16_BPP, and the "
        "spec only allows changing it on a diagnosis that proves it the cause"
    )
    assert buffers == 2, (
        f"rom/main.c asks for {buffers} buffers; the settled setup is the two the frame "
        "loop needs to show one frame while drawing the next"
    )
    assert gamma == "GAMMA_NONE", f"rom/main.c asks for {gamma}; the settled setup is GAMMA_NONE"
    assert filters == "FILTERS_RESAMPLE", (
        f"rom/main.c asks for {filters}; the settled setup is the FILTERS_RESAMPLE "
        f"display.h declares, not another filter option"
    )
    assert re.search(r"\bANTIALIAS_RESAMPLE\b", _strip_c_comments(_MAIN_C)) is None, (
        "rom/main.c asks for the deprecated ANTIALIAS_RESAMPLE alias of FILTERS_RESAMPLE"
    )
    assert len(re.findall(r"\bdisplay_init\s*\(", _strip_c_comments(_MAIN_C))) == 1, (
        "rom/main.c calls display_init more than once, so which of the two setups the "
        "frame draws to is no longer settled"
    )


def test_each_frame_reestablishes_fill_mode_before_the_star_rectangles() -> None:
    """rdpq_text_printf draws through its own render pass, so the frame that ran it
    does not leave fill mode and a star colour set up for the next one: the settled
    frame re-attaches, re-enters fill mode, draws the star rectangles, then writes the
    frame time and hands the surface over -- in that order, every frame, with each
    star's colour set immediately before its rectangle."""
    loop = _frame_loop()
    positions = []
    for token in ("rdpq_attach_clear", "rdpq_set_mode_fill", "draw_stars()",
                  "rdpq_text_printf", "rdpq_detach_show"):
        assert token in loop, f"the frame loop never calls {token}"
        positions.append(loop.index(token))
    assert positions == sorted(positions), (
        "the frame loop does not attach, set fill mode, draw the stars, write the text "
        f"and show the surface in that order: {positions}"
    )

    body = _draw_stars_body()
    assert body.index("rdpq_set_fill_color") < body.index("rdpq_fill_rectangle"), (
        "rom/main.c sets the fill colour after the star rectangles, so every star is "
        "filled with the colour the previous one asked for"
    )
    assert len(re.findall(r"rdpq_set_fill_color\s*\(", body)) == 1, (
        "rom/main.c sets the fill colour outside the per-star loop, so the stars do not "
        "each get the grey their magnitude gives them"
    )


@pytest.mark.skipif(not RDPQ_FONT_HEADER.is_file(), reason=f"{RDPQ_FONT_HEADER} is not installed")
def test_the_text_layer_registers_the_builtin_font_in_the_slot_that_font_names() -> None:
    """The frame-time text and every fail() line are drawn with the built-in debug
    font: rdpq_font.h gives FONT_BUILTIN_DEBUG_MONO the value 1, and rom/main.c
    registers the font it loads in a slot of its own choosing, so the two numbers have
    to agree -- a font registered in slot 1 and asked for by another name draws no
    text at all, which is how a black frame can also be a frame with no report on it."""
    header = RDPQ_FONT_HEADER.read_text(encoding="utf-8")
    font = re.search(r"FONT_BUILTIN_DEBUG_MONO\s*=\s*([0-9]+)", header)
    assert font is not None, f"{RDPQ_FONT_HEADER} does not give FONT_BUILTIN_DEBUG_MONO a value"
    assert re.search(r"rdpq_font_t\s*\*\s*rdpq_font_load_builtin\s*\(", header), (
        f"{RDPQ_FONT_HEADER} does not declare rdpq_font_load_builtin"
    )

    body = _strip_c_comments(_main_body())
    slot = _define_number(_MAIN_C, "STARS_FONT_ID", ROM_MAIN)
    assert re.search(
        r"rdpq_text_register_font\s*\(\s*STARS_FONT_ID\s*,\s*"
        r"rdpq_font_load_builtin\s*\(\s*FONT_BUILTIN_DEBUG_MONO\s*\)\s*\)\s*;",
        body,
    ), "rom/main.c does not register the builtin debug font as STARS_FONT_ID"
    assert slot == float(font.group(1)), (
        f"rom/main.c registers its font in slot {slot} while {RDPQ_FONT_HEADER} gives "
        f"FONT_BUILTIN_DEBUG_MONO the value {font.group(1)}"
    )
    assert body.index("rdpq_text_register_font") < body.index("rdpq_text_printf"), (
        "rom/main.c prints text before registering the font it prints with"
    )


@pytest.mark.skipif(not RDPQ_RECT_HEADER.is_file(), reason=f"{RDPQ_RECT_HEADER} is not installed")
def test_no_star_rectangle_is_thinner_than_the_pixel_the_rdp_would_drop() -> None:
    """rdpq_fill_rectangle takes float coordinates, scales them by four into the
    int32 subpixel coordinates of the RDP's FILL_RECTANGLE command, and returns without
    drawing when the result is under four subpixels (one pixel) wide or tall -- a star
    dot that thin simply does not appear, which is the failure mode the black-screen
    diagnosis had to rule the star geometry in or out over.

    rom/main.c keeps every dot a whole pixel or wider without rounding the origin: the
    dot is x0..x0+size with size at least STARFIELD_SIZE_MIN, so it is at least a pixel
    wide before the clamp, and the clamp can only bring x1 down to STARS_SCREEN_WIDTH,
    which is past x0 + 1 because starfield_project reports a visible star no further
    right than STARFIELD_SCREEN_MAX_X.  The numbers that hold that guarantee are read
    from the two sources rather than assumed, so a sub-pixel STARFIELD_SIZE_MIN, a
    projection that reports an off-screen column as visible, or a clamp that pulls x1
    back to the origin all fail here -- and the whole-pixel rounding the spec's US-2
    steps offered as one way to get the same guarantee is free to be introduced later,
    because nothing here depends on the origin being whole."""
    header = RDPQ_RECT_HEADER.read_text(encoding="utf-8")
    assert re.search(r"#define\s+rdpq_fill_rectangle\s*\(x0,\s*y0,\s*x1,\s*y1\)", header), (
        f"{RDPQ_RECT_HEADER} no longer defines rdpq_fill_rectangle over four coordinates"
    )
    assert re.search(
        r"__rdpq_fill_rectangle_fx\(\(x0\)\*4,\s*\(y0\)\*4,\s*\(x1\)\*4,\s*\(y1\)\*4\)",
        header,
    ), (
        f"{RDPQ_RECT_HEADER} no longer feeds rdpq_fill_rectangle's coordinates to the "
        "FILL_RECTANGLE command times four, so the subpixel arithmetic below is unverified"
    )
    drop = re.search(
        r"if\s*\(__UNLIKELY\(\s*x0\+3\s*>=\s*x1\s*\|\|\s*y0\+3\s*>=\s*y1\s*\)\)\s*return;",
        header,
    )
    assert drop is not None, (
        f"{RDPQ_RECT_HEADER} no longer drops a rectangle under four subpixels wide or "
        "tall, so this test's rule that a star dot is never that thin is unverified"
    )
    assert "exclusive bottom-right bounds" in header, (
        f"{RDPQ_RECT_HEADER} no longer documents the exclusive bottom-right bounds the "
        "x1 = x0 + size shape of draw_stars is written from"
    )

    body = _draw_stars_body()
    assert re.search(r"\bx1\s*=\s*x0\s*\+\s*size;", body), (
        "rom/main.c no longer builds a star's far edge as x0 + size"
    )
    assert re.search(r"\by1\s*=\s*y0\s*\+\s*size;", body), (
        "rom/main.c no longer builds a star's far edge as y0 + size"
    )
    assert re.search(
        r"if\s*\(\s*x1\s*>\s*\(float\)STARS_SCREEN_WIDTH\s*\)\s*\{\s*"
        r"x1\s*=\s*\(float\)STARS_SCREEN_WIDTH;",
        body,
    ), "rom/main.c no longer clamps a star's right edge to STARS_SCREEN_WIDTH"
    assert re.search(
        r"if\s*\(\s*y1\s*>\s*\(float\)STARS_SCREEN_HEIGHT\s*\)\s*\{\s*"
        r"y1\s*=\s*\(float\)STARS_SCREEN_HEIGHT;",
        body,
    ), "rom/main.c no longer clamps a star's bottom edge to STARS_SCREEN_HEIGHT"
    assert re.search(r"rdpq_fill_rectangle\s*\(\s*x0,\s*y0,\s*x1,\s*y1\s*\)\s*;", body), (
        "rom/main.c does not hand draw_stars' clamped corners to rdpq_fill_rectangle"
    )
    assert re.search(r"if\s*\(\s*!screen\.visible\s*\)\s*\{", body), (
        "rom/main.c draws stars starfield_project did not report visible, so their "
        "origins are outside the range this guarantee is computed over"
    )

    starfield = STARFIELD_C.read_text(encoding="utf-8")
    size_min = _define_number(starfield, "STARFIELD_SIZE_MIN", STARFIELD_C)
    max_x = _define_number(starfield, "STARFIELD_SCREEN_MAX_X", STARFIELD_C)
    max_y = _define_number(starfield, "STARFIELD_SCREEN_MAX_Y", STARFIELD_C)
    width = _define_number(_MAIN_C, "STARS_SCREEN_WIDTH", ROM_MAIN)
    height = _define_number(_MAIN_C, "STARS_SCREEN_HEIGHT", ROM_MAIN)

    assert size_min >= 1.0, (
        f"src/render/starfield.c sizes a star no larger than {size_min} px at the dimmest "
        "magnitude, which is under the one pixel rdpq_fill_rectangle draws at all"
    )
    assert width >= max_x + size_min, (
        f"a star at the last visible column {max_x} with the smallest size {size_min} "
        f"would be clamped from {max_x + size_min} to the {width} wide screen rom/main.c "
        "names, which is less than a pixel of dot"
    )
    assert height >= max_y + size_min, (
        f"a star at the last visible row {max_y} with the smallest size {size_min} "
        f"would be clamped from {max_y + size_min} to the {height} tall screen "
        "rom/main.c names, which is less than a pixel of dot"
    )
