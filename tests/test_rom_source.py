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
   which is the font slot rom/main.c registers it in;
 * /opt/libdragon-src/include/joypad.h declares joypad_get_buttons_pressed as the buttons
   pressed since the joypads were last read, which is the edge the C-down line toggle in
   the frame loop is built on.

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
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
ROM_MAIN = ROOT / "rom" / "main.c"
STARFIELD_C = ROOT / "src" / "render" / "starfield.c"
PRD = ROOT / "docs" / "specs" / "N64P-3-prd.yaml"
TOOLS = ROOT / "tools"
CONSTELLATIONS_JSON = ROOT / "data" / "constellations" / "constellations.lines.json"

if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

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
#: The libdragon headers the constellation line stage is written from: rdpq_tri.h
#: declares rdpq_triangle and the TRIFMT_FILL format descriptor, rdpq_mode.h declares
#: rdpq_set_mode_standard, rdpq_mode_combiner and the RDPQ_COMBINER_FLAT formula.
RDPQ_TRI_HEADER = _libdragon_header("rdpq_tri.h")
RDPQ_MODE_HEADER = _libdragon_header("rdpq_mode.h")
#: The header that gives RDPQ_COMBINER_FLAT its combiner formula.
RDPQ_MACROS_HEADER = _libdragon_header("rdpq_macros.h")
#: The header that declares the primitive-colour call the line stage fills with.
RDPQ_HEADER = _libdragon_header("rdpq.h")
#: The header the C-down toggle is written from: it declares joypad_get_buttons_pressed
#: as the buttons pressed since the joypads were last read, and declares the c_down
#: bitfield of joypad_buttons_t.
JOYPAD_HEADER = _libdragon_header("joypad.h")
ROM_MAKEFILE = ROOT / "rom" / "Makefile"

#: The packer whose output the ROM's constellation loader reads, and the smoke screenshot
#: checker whose luminance bounds the line colour is dimmer-than-the-stars against: both
#: are imported so a cap, a count or a dimness rule is checked against the code that
#: actually packs or counts, rather than against numbers repeated from a comment.
import check_screenshot as screenshot_checker  # noqa: E402
import pack_constellations as constellation_packer  # noqa: E402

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
    reports, so a stage that bails out leaves its line unprinted.

    The fourth line allowed here is the N64P-9 per-stage tick timing, which is
    rate-limited to once per second by the gate the tests below pin; every other
    frame stays quiet so the three startup counts are not buried in per-frame spam.
    """
    body = _strip_c_comments(_main_body())
    flat = " ".join(body.split())
    calls = _debugf_calls(flat)
    assert len(calls) == 4, (
        f"rom/main.c logs {len(calls)} stage lines in main(); the only ones allowed are "
        "the three startup counts and the rate-limited per-second stage timing line"
    )
    timing = [call for _, call in calls if "STAGE_LOG_TIMING" in call]
    assert len(timing) == 1, (
        f"rom/main.c has {len(timing)} timing lines: exactly the one the N64P-9 "
        "measurement gate reads out of the ROM is allowed"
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
    frame re-attaches, enters standard mode for the constellation lines, re-enters fill
    mode, draws the star rectangles, then writes the frame time and hands the surface
    over -- in that order, every frame, with each star's colour set immediately before
    its rectangle.  The lines come before the stars so the stars overwrite the
    crossings (docs/specs/N64P-5-prd.yaml's US-4 ordering)."""
    loop = _frame_loop()
    positions = []
    for token in ("rdpq_attach_clear", "rdpq_set_mode_standard", "draw_constellations()",
                  "rdpq_set_mode_fill", "draw_stars()", "rdpq_text_printf",
                  "rdpq_detach_show"):
        assert token in loop, f"the frame loop never calls {token}"
        positions.append(loop.index(token))
    assert positions == sorted(positions), (
        "the frame loop does not attach, enter standard mode, draw the constellation "
        f"lines, enter fill mode, draw the stars, write the text and show the surface in "
        f"that order: {positions}"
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
        f"would be clamped from {max_x + size_min} to the {height} tall screen "
        "rom/main.c names, which is less than a pixel of dot"
    )


# ---------------------------------------------------------------------------
# The per-stage tick timing docs/specs/N64P-9-prd.yaml gates this ticket on: the
# emulated CPU tick total per frame, not ares' wall-clock readout (that spec's
# Decision from interview Q01, because ares stops emulated time while the host is
# busy).  What is pinned here is the shape of the measurement -- which counter the
# numbers come from, that the RDP is only synchronised on the frame that logs, and
# that the log line is rate-limited so it cannot be what makes a frame slow -- and
# the one documented shape of the line the US-2 tabulation reads out of
# build/ares_stdout.log.
# ---------------------------------------------------------------------------

#: The stages the timing line names, in the order the line and STAGE_LOG_TIMING_FORMAT
#: name them.  `proj` is the projection sub-stage of `cpu` that docs/specs/
#: N64P-9-prd.yaml's stage list names: the look direction and the view-cache decision,
#: measured separately because the idle-view cache ticket is judged on whether that
#: stage's ticks fall when the view stops moving.
STAGE_TIMING_STAGES = ("cpu", "proj", "rdp", "text", "total")

#: The stage name the timing line carries, in the same "stage: ..." shape as the
#: three startup lines above.
STAGE_TIMING_NAME = "stage: frame timing"

#: The smoke gate's copy of ares' stdout (Makefile's ``SMOKE_ARES_LOG``), where the
#: timing line is meant to land.
SMOKE_ARES_LOG = ROOT / "build" / "ares_stdout.log"

#: What the timing must not reach for instead: rdpq.h's full sync (the alternative
#: the PRD names, which the installed rspq.h rspq_wait makes unnecessary) and
#: timer.h's TIMER objects, which install a CPU interrupt instead of reading the
#: tick counter the PRD's constraint names.
FORBIDDEN_TIMING_APIS = (
    "rdpq_sync_full",
    "rdpq_full_sync",
    "TIMER_NEW",
    "TIMER_READ",
    "TIMER_CONTINUE",
    "timer_init",
    "timer_now",
    "timer_ms",
)


def _stage_timing_format_literal() -> str:
    """rom/main.c's own ``STAGE_LOG_TIMING_FORMAT`` string, read out of the macro
    (its line continuations joined) rather than restated here: that macro is the
    documented shape of the timing line, and the log test below matches a real
    emulator line against it."""
    match = re.search(r"#define\s+STAGE_LOG_TIMING_FORMAT((?:[^\n]*\\\n\s*)*[^\n]*)", _MAIN_C)
    assert match is not None, "rom/main.c does not define STAGE_LOG_TIMING_FORMAT"
    literals = re.findall(r'"([^"]*)"', match.group(1))
    assert literals, f"STAGE_LOG_TIMING_FORMAT holds no string literal: {match.group(1)!r}"
    return "".join(literals)


def _brace_block(text: str, brace: int) -> str:
    """The ``{ ... }`` block whose ``{`` is at ``brace``, braces matched."""
    depth = 0
    for index in range(brace, len(text)):
        if text[index] == "{":
            depth += 1
        elif text[index] == "}":
            depth -= 1
            if depth == 0:
                return text[brace : index + 1]
    raise AssertionError("the frame loop does not close its braces")


def _measure_branches(text: str) -> list[str]:
    """Every ``if (measure) { ... }`` branch of the frame loop: the only place the
    synchronising rspq_wait and the timing line may sit."""
    return [
        _brace_block(text, text.index("{", match.start()))
        for match in re.finditer(r"if\s*\(\s*measure\s*\)\s*\{", text)
    ]


def _stage_timing_line_pattern() -> re.Pattern[str]:
    """A pattern for one log line in the shape STAGE_LOG_TIMING_FORMAT documents."""
    literal = _stage_timing_format_literal()
    assert literal.endswith("\\n"), "the timing line does not end the line it logs"
    for stage in STAGE_TIMING_STAGES:
        assert f"{stage}_ticks=" in literal, f"the timing format names no {stage}_ticks"
        assert f"{stage}_ms=" in literal, f"the timing format names no {stage}_ms"
    assert "delta_ms=" in literal, "the timing format does not report display_get_delta_time"

    parts: list[str] = []
    rest = literal[: -len("\\n")]
    while rest:
        conversion = re.match(r"%[-+ #0-9.]*[a-zA-Z]+", rest)
        if conversion is None:
            parts.append(re.escape(rest[0]))
            rest = rest[1:]
            continue
        token = conversion.group(0)
        if token == "%s":
            parts.append(re.escape(STAGE_TIMING_NAME))
        elif token in ("%ld", "%d"):
            parts.append(r"-?\d+")
        elif token == "%.3f":
            parts.append(r"-?\d+\.\d{3}")
        else:
            pytest.fail(f"the timing format uses the undocumented conversion {token!r}")
        rest = rest[len(token) :]
    return re.compile("".join(parts))


def test_the_timing_line_is_gated_to_one_second_of_cpu_ticks() -> None:
    """The gate is a tick comparison against the stored last-log tick, made before the
    frame's work, and the measuring frame moves it to its own start tick.  That is what
    keeps the line at one per second: debugf writes over the emulator channel, so a line
    per frame would both bury the startup counts and put its own cost inside the numbers
    the line reports.
    """
    main_at = _MAIN_C.index("int main(void)")
    gate_tick = re.search(r"^static\s+uint32_t\s+g_tick_last_timing_log;", _MAIN_C, re.M)
    assert gate_tick is not None, "rom/main.c keeps no file-scope last-log tick"
    assert gate_tick.start() < main_at, "the last-log tick is a local of main()"

    loop = _frame_loop()
    assert re.search(
        r"measure\s*=\s*TICKS_SINCE\s*\(\s*g_tick_last_timing_log\s*\)\s*>=\s*"
        r"TICKS_PER_SECOND\s*;",
        loop,
    ), (
        "the frame loop does not decide to measure by comparing TICKS_SINCE of the stored "
        "last-log tick with TICKS_PER_SECOND, so the timing line is not rate-limited to "
        "one per second of CPU ticks"
    )
    assert loop.index("measure =") < loop.index("starfield_apply_view"), (
        "the once-per-second decision is made after the frame's work, so the measured "
        "stages cannot be the ones the gate chose to measure"
    )

    logged = [branch for branch in _measure_branches(loop) if "STAGE_LOG_TIMING" in branch]
    assert len(logged) == 1, (
        f"the frame loop logs the timing line in {len(logged)} places; exactly one "
        "rate-limited line per second is allowed"
    )
    branch = logged[0]
    assert re.search(r"debugf\s*\(\s*STAGE_LOG_TIMING_FORMAT\s*,", branch), (
        "the timing debugf is not the documented STAGE_LOG_TIMING_FORMAT line"
    )
    assert re.search(r"g_tick_last_timing_log\s*=\s*frame_tick\s*;", branch), (
        "the measuring frame does not move the gate to its own start tick, so the "
        "one-second window would drift with the log's own cost inside it"
    )
    assert branch.index("debugf(") < branch.index("g_tick_last_timing_log = frame_tick;"), (
        "the gate is moved before the line is logged, so the next window starts before "
        "this line was written"
    )


def test_the_measurement_window_is_anchored_at_the_frame_loop_not_at_boot() -> None:
    """The window starts at the tick main() reads on its way into the frame loop, after
    every startup stage has logged, and not at the tick the reset left the counter at.

    Startup is where the catalog is read and where the sky and every constellation
    endpoint of docs/specs/N64P-5-prd.yaml are precessed, so the startup work is long
    enough that a window counting from boot can expire before the first frame is
    presented -- making the first frame a measurement frame.  Its startup line would then
    sit between the stage timing lines, and the pan lines the measurement gate prints on
    them, that tests/test_simulated_pan.py reads as one consecutive run: the log would
    depend on how long startup happened to take.
    """
    body = _strip_c_comments(_main_body())
    anchor = re.search(r"g_tick_last_timing_log\s*=\s*TICKS_READ\s*\(\s*\)\s*;", body)
    assert anchor is not None, (
        "rom/main.c leaves the timing window counting from boot instead of anchoring it "
        "at a tick it reads itself, so how long startup takes decides whether the first "
        "frame is a measurement frame"
    )
    loop_at = body.index("while (1) {")
    assert anchor.start() < loop_at, (
        "the window is anchored inside the frame loop, where a frame's own work has "
        "already been counted into the tick it anchors to"
    )
    startup = [offset for offset, call in _debugf_calls(body[:loop_at])
               if "STAGE_LOG_CATALOG" in call or "STAGE_LOG_SKY" in call]
    assert len(startup) == 2, (
        f"rom/main.c logs {len(startup)} startup stage lines before the frame loop"
    )
    assert all(offset < anchor.start() for offset in startup), (
        "a startup stage line is logged after the window is anchored, so it can fall "
        "inside a measurement window and interleave with the measurement lines"
    )


def test_the_rdp_stage_is_synchronised_only_on_the_measurement_frame() -> None:
    """rspq_wait drains the RSP queue and waits for the RDP to finish drawing, which is
    the only way to time the RDP stage at all -- and the only way to make the frame loop
    serialise CPU and RDP.  It is therefore called exactly once in the program, inside the
    measurement branch, between the star rectangles and the text.
    """
    body = _strip_c_comments(_main_body())
    loop = _frame_loop()
    calls = re.findall(r"\brspq_wait\s*\(\s*\)", body)
    assert len(calls) == 1, (
        f"rom/main.c calls rspq_wait {len(calls)} times: the steady-state frame path must "
        "not synchronise RSP and RDP at all"
    )

    branches = _measure_branches(loop)
    inside = [branch for branch in branches if "rspq_wait" in branch]
    assert len(inside) == 1, "rspq_wait is not inside an if (measure) branch"
    assert re.search(r"g_ticks_rdp\s*=\s*TICKS_SINCE\s*\(\s*cpu_end_tick\s*\)\s*;", inside[0]), (
        "the measurement frame does not read the rdp stage as the ticks the RDP took after "
        "the CPU stage ended"
    )
    assert loop.index("draw_stars();") < loop.index("rspq_wait") < loop.index("rdpq_text_printf"), (
        "rspq_wait does not sit between the star rectangles and the text, so it does not "
        "bound the star-draw stage"
    )


def test_the_stage_ticks_come_from_the_n64sys_tick_api() -> None:
    """Every stage number is a TICKS_READ / TICKS_SINCE / TICKS_DISTANCE difference and
    every millisecond is TICKS_TO_MS: the tick counter of n64sys.h, not timer.h's TIMER
    objects (which install a CPU interrupt, changing what is being measured) and not
    rdpq_sync_full (the alternative the PRD names, unnecessary because rspq_wait is in
    the installed rspq.h).
    """
    loop = _frame_loop()
    for tick in ("frame_tick", "proj_tick", "cpu_end_tick", "text_tick"):
        assert re.search(rf"\b{tick}\s*=\s*TICKS_READ\s*\(\s*\)\s*;", loop), (
            f"rom/main.c takes no TICKS_READ for the {tick} stage bound"
        )
    for stage in STAGE_TIMING_STAGES:
        assert re.search(rf"g_ticks_{stage}\s*=\s*TICKS_(SINCE|DISTANCE)\s*\(", loop), (
            f"rom/main.c does not measure the {stage} stage as a tick distance"
        )

    flat = " ".join(loop.split())
    timing_call = _debugf_calls(flat)[0][1]
    assert len(re.findall(r"TICKS_TO_MS\s*\(", timing_call)) == len(STAGE_TIMING_STAGES), (
        "the timing line reports a stage in milliseconds without TICKS_TO_MS"
    )

    stripped = _strip_c_comments(_MAIN_C)
    for name in FORBIDDEN_TIMING_APIS:
        assert re.search(rf"\b{re.escape(name)}\b", stripped) is None, (
            f"rom/main.c measures with {name}, which is not the n64sys.h tick API the "
            "N64P-9 PRD's API constraint names"
        )


def test_the_tick_bookkeeping_is_file_scope_static() -> None:
    """The frame loop allocates nothing (docs/specs/N64P-9-prd.yaml's architecture
    constraint), so the gate tick and the last measured stage ticks are statics at file
    scope, declared before main() rather than locals rebuilt every frame."""
    main_at = _MAIN_C.index("int main(void)")
    for name in ("g_tick_last_timing_log", *(f"g_ticks_{stage}" for stage in STAGE_TIMING_STAGES)):
        declaration = re.search(rf"^static\s+(?:uint32_t|int32_t)\s+{name};", _MAIN_C, re.M)
        assert declaration is not None, f"rom/main.c declares no file-scope static {name}"
        assert declaration.start() < main_at, f"{name} is declared inside main()"
        assert re.search(rf"(uint32_t|int32_t)\s+{name};", _MAIN_C[main_at:]) is None, (
            f"{name} is also a local of main(), which would restart the gate every frame"
        )


def test_the_timing_format_documents_every_stage_with_ticks_and_milliseconds() -> None:
    """The line is the only place the measurement surfaces (the PRD's api_contracts:
    stage timing is exposed as debug log lines, not as an API), so its shape is the
    contract the US-2 tabulation reads -- and it is read out of the ROM's own macro."""
    pattern = _stage_timing_line_pattern()
    sample = (
        "stage: frame timing: cpu_ticks=1234 cpu_ms=0 proj_ticks=432 proj_ms=0 "
        "rdp_ticks=4321 rdp_ms=0 text_ticks=567 text_ms=0 total_ticks=6122 total_ms=0 "
        "delta_ms=16.674"
    )
    assert pattern.fullmatch(sample) is not None, (
        f"the documented timing line no longer matches the shape {pattern.pattern!r}"
    )


@pytest.mark.skipif(not SMOKE_ARES_LOG.is_file(),
                    reason=f"{SMOKE_ARES_LOG} is only written by make smoke")
def test_the_smoke_log_carries_the_documented_stage_timing_line() -> None:
    """What make smoke leaves behind is the evidence this ticket gates on: a line per
    second of the five stage tick totals, in the shape STAGE_LOG_TIMING_FORMAT documents.
    A log without the catalog line is a run that never reached the ROM's own stage log,
    so it says nothing about the ROM and this test skips instead of blaming the ROM.
    """
    text = SMOKE_ARES_LOG.read_text(encoding="utf-8", errors="replace")
    if "stage: catalog loaded" not in text:
        pytest.skip(f"{SMOKE_ARES_LOG} carries no ROM stage log line to judge")

    pattern = _stage_timing_line_pattern()
    lines = [line for line in text.splitlines() if pattern.search(line)]
    assert lines, (
        f"make smoke logged no stage timing line in the shape {pattern.pattern!r} to "
        f"{SMOKE_ARES_LOG}"
    )


# ---------------------------------------------------------------------------
# The idle-view redraw cache (docs/specs/N64P-9-prd.yaml's data_model: a star_screen
# cache and the star_view stamp it was built for).
#
# What the ticket's acceptance criteria turn into source rules: the cache holds one
# slot per kept star; it is reused exactly when the look direction did not move (which
# is why the comparison is the stamp rather than a stick reading, and why it can be
# exact float equality -- starfield_apply_view leaves both fields bit-identical for a
# delta of 0.0f inside the ranges it enforces); a look direction that did move, or that
# a wrap or a clamp rewrote, rebuilds the cache in the same frame it moved; and the
# drawing reads positions out of the cache, so a frame that reuses it projects nothing.
# ---------------------------------------------------------------------------

def _view_cache_body() -> str:
    """The body of view_cache_refresh(), comments stripped: the cache decision.

    Sliced by its own braces rather than up to the next drawing stage, because the
    constellation line stage now sits between the two: the rules below are about the
    cache decision alone, not about what the next function happens to be."""
    code = _strip_c_comments(_MAIN_C)
    start = code.index("static void view_cache_refresh(void)")
    return _brace_block(code, code.index("{", start))


def test_the_view_cache_is_a_file_scope_table_and_stamp() -> None:
    """One cached screen slot per catalog record, plus the look direction those slots
    were computed for, all at file scope: the frame loop allocates nothing, so a cache
    that lived in a local of the loop would be rebuilt empty every frame."""
    main_at = _MAIN_C.index("int main(void)")

    table = re.search(
        r"^static\s+struct\s+star_screen\s+g_star_screen\s*\[\s*STARS_MAX_RECORDS\s*\]"
        r"\s*__attribute__\(\(aligned\(8\)\)\);",
        _MAIN_C,
        re.M,
    )
    assert table is not None, (
        "rom/main.c keeps no aligned file-scope star_screen table sized STARS_MAX_RECORDS, "
        "so it has no room for a cached position per kept star"
    )
    assert table.start() < main_at, "the screen cache is a local of main()"
    assert "g_stars[STARS_MAX_RECORDS]" in _MAIN_C, (
        "the cache is not the same size as the catalog table it parallels, so a kept star "
        "can fall outside the cache"
    )

    for name, declaration in (("g_view_stamp", r"struct star_view"),
                              ("g_view_cache_valid", r"int")):
        match = re.search(rf"^static\s+{declaration}\s+{name};", _MAIN_C, re.M)
        assert match is not None, f"rom/main.c declares no file-scope {name}"
        assert match.start() < main_at, f"{name} is declared inside main()"
        assert re.search(rf"{declaration}\s+{name};", _MAIN_C[main_at:]) is None, (
            f"{name} is also a local of main(), which would reset the cache every frame"
        )


def test_the_view_cache_is_reused_only_when_the_stamped_view_is_unchanged() -> None:
    """The decision is the stamp, not a stick reading, and it is exact equality.

    Comparing the view against the stamp is what makes the cases the ticket names land
    on the right side: a stick inside its deadzone reaches starfield_apply_view as
    0.0f and leaves both fields of g_view bit-identical, so the frame reuses the cache;
    a stick outside it, a wrap of azimuth past 360 and a clamp at 0 or 90 each rewrite
    at least one field, so those frames rebuild.  A reading of the stick delta instead
    would reuse the cache for a frame the clamp rewrote and rebuild it for a look
    direction the cache already held.
    """
    body = _view_cache_body()

    assert re.search(r"static\s+void\s+view_cache_refresh\s*\(\s*void\s*\)", _MAIN_C), (
        "view_cache_refresh takes a parameter, so the frame's cache decision is made from "
        "something other than the view and the stamp"
    )
    assert re.search(
        r"if\s*\(\s*g_view_cache_valid\s*&&\s*g_view\.azimuth_degrees\s*==\s*"
        r"g_view_stamp\.azimuth_degrees\s*&&\s*g_view\.altitude_degrees\s*==\s*"
        r"g_view_stamp\.altitude_degrees\s*\)\s*\{\s*return;\s*\}",
        body,
    ), (
        "the cache decision is not exact equality against both fields of the stamped view, "
        "guarded by the validity flag"
    )
    assert re.search(r"starfield_build_basis\s*\(\s*&g_view,\s*&g_basis\s*\)\s*;", body), (
        "a cache miss does not rebuild the frame's basis from the view it looks at"
    )
    assert re.search(
        r"starfield_project_vector\s*\(\s*&g_star_draw\[i\]\.vector,\s*&g_basis,\s*"
        r"&g_star_screen\[i\]\s*\)\s*;",
        body,
    ), (
        "a cache miss does not re-project every kept star's startup unit vector into the "
        "cache slot of the same index"
    )
    assert re.search(r"g_view_stamp\s*=\s*g_view;", body), (
        "a rebuilt cache does not record the view it was rebuilt for"
    )
    assert re.search(r"g_view_cache_valid\s*=\s*1;", body), (
        "a rebuilt cache does not mark itself valid, so the next frame cannot reuse it"
    )

    assert body.index("return;") < body.index("starfield_build_basis"), (
        "the reuse path is not the early exit: a reused cache still rebuilds"
    )
    assert (body.index("starfield_project_vector") < body.index("g_view_stamp = g_view;")
            < body.index("g_view_cache_valid = 1;")), (
        "the stamp is moved before the field is re-projected, so a frame can reuse a cache "
        "of a view it did not project"
    )
    for trig in ("sinf", "cosf", "tanf", "atanf", "atan2f"):
        assert re.search(rf"\b{trig}\s*\(", body) is None, (
            f"view_cache_refresh reaches {trig}: the per-frame trig belongs in "
            "starfield_build_basis, not in the cache decision"
        )
    for allocator in ("malloc", "calloc", "realloc", "free"):
        assert re.search(rf"\b{allocator}\s*\(", body) is None, (
            f"view_cache_refresh allocates with {allocator}; the cache is static storage"
        )


def test_the_frame_loop_projects_through_the_cache_before_it_draws() -> None:
    """The frame asks the cache for its positions and times the projection stage, and it
    still attaches, sets fill mode, draws and shows every frame: the cache changes what
    the projection step costs, not what the frame hands the RDP."""
    loop = _frame_loop()

    assert loop.index("starfield_apply_view") < loop.index("view_cache_refresh();"), (
        "the frame asks the cache for positions before it moved the look direction, so it "
        "draws the previous frame's field"
    )
    assert loop.index("view_cache_refresh();") < loop.index("proj_tick = TICKS_READ();"), (
        "the projection stage is not timed up to and including the cache decision"
    )
    assert re.search(r"proj_tick\s*=\s*TICKS_READ\s*\(\s*\)\s*;", loop), (
        "rom/main.c takes no TICKS_READ for the projection stage bound"
    )
    assert re.search(r"g_ticks_proj\s*=\s*TICKS_DISTANCE\s*\(\s*frame_tick,\s*proj_tick\s*\)\s*;",
                     loop), (
        "the projection stage is not the tick distance from the frame's start to its "
        "projection bound"
    )
    assert loop.index("proj_tick = TICKS_READ();") < loop.index("rdpq_attach_clear"), (
        "the projection stage is measured after the frame was attached to the surface, so "
        "it includes the drawing it is meant to be timed against"
    )
    for order in ("rdpq_attach_clear", "rdpq_set_mode_standard", "draw_constellations()",
                  "rdpq_set_mode_fill", "draw_stars();", "rdpq_text_printf",
                  "rdpq_detach_show"):
        assert order in loop, f"the frame loop no longer reaches {order}"
    for call in ("starfield_project_vector", "starfield_build_basis", "starfield_project",
                 "starfield_project_segment_vector"):
        assert re.search(rf"\b{call}\s*\(", loop) is None, (
            f"the frame loop reaches {call} directly, so the projection no longer goes "
            "through the view cache"
        )


def test_draw_stars_draws_from_the_cache_and_projects_nothing() -> None:
    """The steady-state star loop reads cached positions and the startup size: no
    projection call, no trig, no per-frame maths of its own."""
    body = _draw_stars_body()

    assert re.search(r"const\s+struct\s+star_screen\s+screen\s*=\s*g_star_screen\[i\];", body), (
        "draw_stars no longer reads the screen position out of the view cache"
    )
    assert re.search(r"size\s*=\s*g_star_draw\[i\]\.size;", body), (
        "draw_stars no longer takes the point size from the startup draw table"
    )
    for call in ("starfield_project", "starfield_project_vector", "starfield_build_basis",
                 "starfield_project_segment_vector", "view_cache_refresh"):
        assert re.search(rf"\b{call}\s*\(", body) is None, (
            f"draw_stars reaches {call}, so a frame that reused the cache still projects "
            "the field"
        )


def _packed_segment_count() -> int:
    """The segment count the committed stick figures give the packer.

    Derived from data/constellations/constellations.lines.json through
    tools/pack_constellations.py itself (the same selection it packs with), so a cap
    rule below compares the ROM's table with the file the ROM is shipped with rather
    than with a number copied out of a comment.
    """
    features = constellation_packer.read_constellation_features(CONSTELLATIONS_JSON)
    return len(constellation_packer.select_segments(features))


def _function_body(name: str) -> str:
    """The body of one static function of rom/main.c, comments stripped."""
    code = _strip_c_comments(_MAIN_C)
    start = code.index(f"static void {name}(")
    return _brace_block(code, code.index("{", start))


#: Every header and count check docs/specs/N64P-5-prd.yaml's api_contracts names for
#: constellations.bin, as ``(condition, headline the fail() must carry)``.  The order is
#: the order catalog_load applies the same checks to stars.bin, because a loader that
#: believed a count before it believed the magic would read a wrong number of records
#: out of a file that is not a line set at all.
CONSTELLATION_LOAD_CHECKS: tuple[tuple[str, str], ...] = (
    (r"dfs_open\(\s*CONSTELLATIONS_PATH\s*\)", "constellations.bin missing"),
    (r"size\s*<\s*CONSTELLATIONS_HEADER_BYTES", "constellations.bin too short"),
    (r"memcmp\(\s*header,\s*CONSTELLATIONS_MAGIC", "the magic is not N64C"),
    (r"le_u16\(\s*header \+ 4\s*\)\s*!=\s*CONSTELLATIONS_FORMAT_VERSION",
     "constellations.bin has another version"),
    (r"le_u16\(\s*header \+ 6\s*\)\s*!=\s*CONSTELLATIONS_RECORD_BYTES",
     "constellations.bin has another record size"),
    (r"le_u32\(\s*header \+ 12\s*\)\s*!=\s*CONSTELLATIONS_RESERVED_FLAGS",
     "constellations.bin has reserved flags"),
    (r"body_bytes % CONSTELLATIONS_RECORD_BYTES != 0", "the records do not fill a whole record"),
    (r"record_count != body_bytes / CONSTELLATIONS_RECORD_BYTES",
     "constellations.bin count does not match its size"),
    (r"record_count <= 0", "constellations.bin has no records"),
    (r"record_count > CONSTELLATIONS_MAX_RECORDS", "constellations.bin has too many records"),
)


def test_the_rom_loads_and_validates_constellations_bin() -> None:
    """The second DragonFS asset is loaded the way the first one is: a named loader,
    the packer's own header constants, and every mismatch reported on screen through
    fail() before a single record is trusted.

    A loader that skipped the count-versus-size check would read past the end of a
    truncated file, and one that skipped the cap would write a header's claim straight
    past the end of g_segments; both draw lines between coordinates no one packed.
    """
    assert re.search(r'#define\s+CONSTELLATIONS_PATH\s+"constellations\.bin"', _MAIN_C), (
        "rom/main.c has no constellations.bin DFS path to open"
    )
    for name, value in (("CONSTELLATIONS_MAGIC", '"N64C"'),
                        ("CONSTELLATIONS_FORMAT_VERSION", "1"),
                        ("CONSTELLATIONS_HEADER_BYTES", "16"),
                         ("CONSTELLATIONS_RECORD_BYTES", "16"),
                         ("CONSTELLATIONS_RESERVED_FLAGS", "0u")):
        assert re.search(rf"#define\s+{name}\s+{value}\s*$", _MAIN_C, re.M), (
            f"rom/main.c does not define {name} as the value {CONSTELLATIONS_JSON} "
            f"is packed with: {value}"
        )

    assert re.search(r"static void constellation_load\(void\)", _MAIN_C), (
        "rom/main.c has no void constellation_load() to load the stick figures in"
    )
    body = _function_body("constellation_load")

    for condition, headline in CONSTELLATION_LOAD_CHECKS:
        match = re.search(condition, body)
        assert match is not None, (
            f"constellation_load does not check {condition}, so a constellations.bin "
            "that fails it is loaded anyway"
        )
        following = body[match.start() : match.start() + 400]
        assert re.search(r"fail\s*\(\s*\"[^\"]*\"", following), (
            f"constellation_load's {condition} check does not reach the on-screen fail()"
        )
        assert headline in following, (
            f"constellation_load's {condition} check does not report {headline!r}"
        )

    assert body.count("fail(") == len(CONSTELLATION_LOAD_CHECKS) + 2, (
        f"constellation_load reports {body.count('fail(')} failures: one per check above, "
        "plus the unreadable header and the short record read"
    )

    assert re.search(
        r"dfs_read\(\s*g_segments,\s*CONSTELLATIONS_RECORD_BYTES,\s*record_count,",
        body,
    ), (
        "constellation_load does not read the records into the segment table at the "
        "record size the header declares"
    )
    assert re.search(r"dfs_close\(\s*\(uint32_t\)handle\s*\)", body), (
        "constellation_load leaves its DFS handle open"
    )
    assert re.search(r"constellation_convert\(\s*record_count\s*\)", body) and re.search(
        r"g_segment_count\s*=\s*record_count;", body
    ), (
        "constellation_load does not convert the file-order bytes and publish the count "
        "the startup stages read"
    )

    main = _strip_c_comments(_main_body())
    assert main.count("constellation_load();") == 1, (
        "main() does not call constellation_load() exactly once"
    )
    assert main.index("dfs_init(DFS_DEFAULT_LOCATION)") < main.index("constellation_load();"), (
        "constellation_load runs before DragonFS is mounted"
    )


def test_the_constellation_tables_are_static_with_a_cap_above_the_packed_count() -> None:
    """The segments and their precessed endpoints live in static, aligned tables whose
    named maximum is above the count the committed data packs, so the cap check of
    constellation_load is the only thing standing between a header's claim and the end
    of the table.

    The cap is compared with the count tools/pack_constellations.py derives from
    data/constellations/constellations.lines.json, so the ROM's capacity is checked
    against the file it ships with rather than against docs/PLAN.md's "about 700".
    """
    packed = _packed_segment_count()
    assert packed > 0, f"{CONSTELLATIONS_JSON} packs no segments"
    main_at = _MAIN_C.index("int main(void)")

    cap = re.search(r"#define\s+CONSTELLATIONS_MAX_RECORDS\s+(\d+)", _MAIN_C)
    assert cap is not None, "rom/main.c names no compile-time maximum for constellations.bin"
    capacity = int(cap.group(1))
    assert capacity > packed, (
        f"CONSTELLATIONS_MAX_RECORDS is {capacity}, which does not hold the {packed} "
        f"segments {CONSTELLATIONS_JSON} packs"
    )

    segment_table = re.search(
        r"static\s+struct\s+constellation_segment\s+g_segments"
        r"\s*\[\s*CONSTELLATIONS_MAX_RECORDS\s*\]"
        r"\s*__attribute__\(\(aligned\(8\)\)\)\s*;",
        _MAIN_C,
    )
    assert segment_table is not None, (
        "rom/main.c keeps no aligned file-scope constellation_segment table sized "
        "CONSTELLATIONS_MAX_RECORDS"
    )
    assert segment_table.start() < main_at, "the segment table is a local of main()"

    endpoint_table = re.search(
        r"static\s+struct\s+constellation_endpoint\s+g_segment_endpoints"
        r"\s*\[\s*2\s*\*\s*CONSTELLATIONS_MAX_RECORDS\s*\]"
        r"\s*__attribute__\(\(aligned\(8\)\)\)\s*;",
        _MAIN_C,
    )
    assert endpoint_table is not None, (
        "rom/main.c keeps no aligned file-scope endpoint table sized for two endpoints "
        "per segment, so a full segment table can put an endpoint past its end"
    )
    assert endpoint_table.start() < main_at, "the endpoint table is a local of main()"

    assert re.search(
        r"_Static_assert\(\s*sizeof\(struct constellation_segment\)"
        r"\s*==\s*CONSTELLATIONS_RECORD_BYTES",
        _MAIN_C,
    ), (
        "rom/main.c does not assert that its record type is the record size "
        "constellations.bin declares, so the single dfs_read would not land one record "
        "per struct constellation_segment"
    )

    code = _strip_c_comments(_MAIN_C)
    for allocator in ("malloc", "calloc", "free"):
        assert re.search(rf"\b{allocator}\s*\(", code) is None, (
            f"rom/main.c reaches {allocator} for the segment tables, which the frame loop "
            "allocates nothing in"
        )


def test_the_rom_precesses_each_constellation_endpoint_once_at_startup() -> None:
    """The endpoints are J2000 degrees on disk (docs/specs/N64P-5-prd.yaml's data
    model), so the ROM turns each one into hours, precesses it to the fixed instant,
    classifies it against the horizon and builds its site-frame vector -- once, in a
    startup stage that runs on the instant sky_precompute built, exactly like the stars.

    The anti-pattern here is invisible in the source until it is looked for: the same
    calls in the frame loop would compile, draw the same lines and pay the precession
    and the horizon conversion for every one of the packed endpoints 60 times a second.
    """
    assert re.search(r"static void constellation_precompute\(void\)", _MAIN_C), (
        "rom/main.c has no void constellation_precompute() to precess the endpoints in"
    )
    precompute = _function_body("constellation_precompute")
    assert re.search(r"for\s*\(\s*int i = 0; i < g_segment_count; i\+\+\s*\)", precompute), (
        "constellation_precompute does not walk the segment count constellation_load published"
    )
    assert precompute.count("endpoint_precompute(") == 2, (
        f"constellation_precompute precesses {precompute.count('endpoint_precompute(')} "
        "endpoints per segment instead of the two ends of the segment"
    )
    assert re.search(
        r"endpoint_precompute\(\s*g_segments\[i\]\.ra1_degrees,\s*g_segments\[i\]\.dec1_degrees,"
        r"\s*&g_segment_endpoints\[2 \* i\]\s*\)",
        precompute,
    ), (
        "the first endpoint of segment i is not precessed into the endpoint slot of the "
        "same segment"
    )
    assert re.search(
        r"endpoint_precompute\(\s*g_segments\[i\]\.ra2_degrees,\s*g_segments\[i\]\.dec2_degrees,"
        r"\s*&g_segment_endpoints\[2 \* i \+ 1\]\s*\)",
        precompute,
    ), (
        "the second endpoint of segment i is not precessed into the endpoint slot next to "
        "its pair"
    )

    endpoint = _function_body("endpoint_precompute")
    assert endpoint.count("sky_precess(") == 1, (
        f"endpoint_precompute calls sky_precess {endpoint.count('sky_precess(')} times for "
        "one endpoint"
    )
    assert re.search(
        r"sky_precess\(\s*ra_degrees / 15\.0f,\s*dec_degrees,\s*&g_time,\s*&of_date\s*\)",
        endpoint,
    ), (
        "the packed RA degrees are not converted to hours (degrees/15.0) before the one "
        "sky_precess call, which takes hours"
    )
    assert re.search(
        r"sky_altaz_from_equatorial\(\s*of_date\.ra_hours,\s*of_date\.dec_degrees,"
        r"\s*&g_time,\s*&SKY_OBSERVER_BEACON\s*\)",
        endpoint,
    ), (
        "the precessed of-date position is not put in the Beacon's horizon frame"
    )
    assert re.search(
        r"starfield_unit_vector\(\s*horizon\.altitude_degrees,\s*horizon\.azimuth_degrees,"
        r"\s*&out->vector\s*\)",
        endpoint,
    ), (
        "the endpoint's site-frame direction is not built through starfield_unit_vector, "
        "the star render path a star's vector is built by"
    )
    assert re.search(
        r"out->above_horizon\s*=\s*horizon\.altitude_degrees > 0\.0f;",
        endpoint,
    ), (
        "the endpoint carries no horizon classification computed from its own altitude"
    )

    main = _strip_c_comments(_main_body())
    assert main.count("constellation_precompute();") == 1, (
        "main() does not run constellation_precompute() exactly once"
    )
    assert main.index("sky_precompute();") < main.index("constellation_precompute();"), (
        "the endpoints are precessed before sky_precompute built the instant they precess to"
    )
    assert main.index("constellation_precompute();") < main.index("while (1) {"), (
        "constellation_precompute runs inside the frame loop rather than at startup"
    )

    loop = _frame_loop()
    startup_only = ("sky_precess", "sky_altaz_from_equatorial", "starfield_unit_vector",
                    "endpoint_precompute", "constellation_precompute", "constellation_load")
    for call in startup_only:
        assert re.search(rf"\b{call}\s*\(", loop) is None, (
            f"the frame loop reaches {call}, so the endpoints are precessed or reloaded "
            "every frame"
        )

    code = _strip_c_comments(_MAIN_C)
    assert code.count("sky_precess(") == 2, (
        f"rom/main.c calls sky_precess {code.count('sky_precess(')} times in the whole "
        "program: the stars and the constellation endpoints, one call each, are all of it"
    )


# ---------------------------------------------------------------------------
# The segment half of the idle-view redraw cache (docs/specs/N64P-5-prd.yaml: "Lines
# reuse g_view_stamp/g_view_cache_valid: the segment screen table is rebuilt only when
# the cached view is stale, never per frame while idle").
#
# What that turns into source rules: one cached segment_screen slot per segment, at
# file scope like every other ROM table and sized by the same cap the segment table
# itself is sized by; the rebuild is the same single decision the stars use -- one
# basis, and both tables re-projected inside it, once per moved view; and the drawing
# stages read the cached coordinates, so a frame whose look direction did not move
# re-projects no segment at all.  There is deliberately no second stamp and no second
# validity flag: a second cache decision is a second place where the ROM can disagree
# with itself about whether the view moved.
# ---------------------------------------------------------------------------

#: starfield_project_segment_vector called the way this bead wants it called: the two
#: endpoint vectors of segment i out of the startup table, the frame's cached basis, and
#: the screen slot of the same index.  Naming the arguments is what pins the pairing --
#: (2 * i, 2 * i + 1) is the order constellation_precompute stored the two ends in, and a
#: call that mixed i with another segment's endpoints would draw lines between stars of
#: different stick figures.
_SEGMENT_PROJECTION = re.compile(
    r"starfield_project_segment_vector\s*\(\s*"
    r"&g_segment_endpoints\[2 \* i\]\.vector,\s*"
    r"&g_segment_endpoints\[2 \* i \+ 1\]\.vector,\s*"
    r"&g_basis,\s*&g_segment_screen\[i\]\s*\)\s*;"
)


def test_the_segment_screen_cache_is_a_file_scope_table_of_the_segment_cap() -> None:
    """One cached segment_screen per segment, at file scope, sized by the cap the
    segments themselves are capped at: a stick figure's screen place depends on nothing
    but the look direction it was seen through, so it is cacheable -- but only if the
    frame loop allocates nothing to cache it in."""
    main_at = _MAIN_C.index("int main(void)")

    table = re.search(
        r"^static\s+struct\s+star_segment_screen\s+g_segment_screen\s*\[\s*"
        r"CONSTELLATIONS_MAX_RECORDS\s*\]\s*__attribute__\(\(aligned\(8\)\)\);",
        _MAIN_C,
        re.M,
    )
    assert table is not None, (
        "rom/main.c keeps no aligned file-scope star_segment_screen table sized "
        "CONSTELLATIONS_MAX_RECORDS, so it has no room for a cached segment pair per "
        "segment"
    )
    assert table.start() < main_at, "the segment screen cache is a local of main()"
    assert "g_segments[CONSTELLATIONS_MAX_RECORDS]" in _MAIN_C, (
        "the segment cache is not the same size as the segment table it parallels, so a "
        "loaded segment can fall outside its cache slot"
    )
    for allocator in ("malloc", "calloc", "realloc"):
        assert re.search(rf"\b{allocator}\s*\(", _strip_c_comments(_MAIN_C)) is None, (
            f"rom/main.c allocates the segment cache with {allocator}; every ROM table is "
            "static storage"
        )


def test_the_segment_cache_reuses_the_star_view_stamp_and_validity() -> None:
    """The refresh decision is shared, not duplicated: one stamp, one validity flag, both
    read by the same early exit that already guards the stars.  Two stamps would be two
    answers to whether the view moved, and the segment table could then be re-projected
    on a frame the stars call idle."""
    main_at = _MAIN_C.index("int main(void)")
    code = _strip_c_comments(_MAIN_C)

    stamps = re.findall(r"^static\s+struct\s+star_view\s+\w+;", code, re.M)
    assert len(stamps) == 1, (
        f"rom/main.c declares {len(stamps)} file-scope star_view stamps; the segments "
        "reuse g_view_stamp instead of getting a stamp of their own"
    )
    valid = re.findall(r"^static\s+int\s+g_view_cache_valid;", code, re.M)
    assert len(valid) == 1, "rom/main.c keeps more than one view validity flag"
    assert re.search(r"^static\s+struct\s+star_view\s+g_view_stamp;", code, re.M) is not None
    for name in ("g_view_stamp", "g_view_cache_valid"):
        assert re.search(rf"{name};", code[main_at:]) is None, f"{name} is redeclared in main()"


def test_view_cache_refresh_reprojects_the_whole_segment_table_once_per_moved_view() -> None:
    """The cached refresh builds one basis and re-projects both tables through it: the
    segments need no basis, no trig and no precession of their own, and they are walked
    over the loaded segment count in the same statement sequence the stars are."""
    body = _view_cache_body()

    assert re.search(r"starfield_build_basis\s*\(\s*&g_view,\s*&g_basis\s*\)\s*;", body), (
        "the segment half of the refresh is not built on the frame's own cached basis"
    )

    loop = re.search(r"for\s*\(\s*int i = 0; i < g_segment_count; i\+\+\s*\)\s*\{", body)
    assert loop is not None, (
        "view_cache_refresh does not walk g_segment_count, the segment count "
        "constellation_load published, so a moved view re-projects part of the table"
    )
    loop_body = _brace_block(body, body.index("{", loop.start()))
    assert _SEGMENT_PROJECTION.search(loop_body) is not None, (
        "the segment loop does not project the endpoint pair of segment i through g_basis "
        "into g_segment_screen[i], i.e. the two ends constellation_precompute stored "
        "adjacently are not put in the cache slot of their own segment"
    )
    assert len(_SEGMENT_PROJECTION.findall(body)) == 1, (
        f"view_cache_refresh projects segments {len(_SEGMENT_PROJECTION.findall(body))} "
        "times for one view: the whole table is re-projected exactly once per moved view"
    )

    basis_at = body.index("starfield_build_basis")
    segment_loop_at = body.index("for (int i = 0; i < g_segment_count;")
    assert basis_at < segment_loop_at, (
        "the segment table is projected before the frame's basis exists"
    )
    segment_at = body.index("starfield_project_segment_vector")
    assert segment_at < body.index("g_view_stamp = g_view;"), (
        "the stamp is moved before the segments are re-projected, so a frame can reuse a "
        "segment cache of a view it did not project"
    )
    stars_at = body.index("starfield_project_vector")
    assert stars_at < segment_at, (
        "the refresh re-projects the segments before the stars, so the two halves of one "
        "cache rebuild are not the one statement sequence the rest of the frame assumes"
    )
    for trig in ("sinf", "cosf", "tanf", "atanf", "atan2f"):
        assert re.search(rf"\b{trig}\s*\(", body) is None, (
            f"view_cache_refresh reaches {trig} for the segments: the per-frame trig belongs "
            "in starfield_build_basis, not in the cache decision"
        )
    for startup in ("sky_precess", "starfield_unit_vector", "endpoint_precompute",
                    "constellation_precompute"):
        assert re.search(rf"\b{startup}\s*\(", body) is None, (
            f"view_cache_refresh reaches {startup}: a moved view re-projects the endpoints "
            "constellation_precompute already precessed at startup"
        )


def test_only_the_cached_refresh_projects_segments() -> None:
    """The one place a segment gets projected is the cached refresh, and neither the frame
    loop nor a drawing stage reaches the projection: an idle frame therefore re-projects
    zero segments, and a moved view re-projects the table exactly once."""
    body = _view_cache_body()
    code = _strip_c_comments(_MAIN_C)
    calls = [match.start() for match in re.finditer(r"starfield_project_segment_vector\s*\(", code)]
    assert len(calls) == 1, (
        f"rom/main.c projects segments at {len(calls)} places; the cached refresh is the "
        "only one, so an idle frame can end up projecting the table again"
    )

    view_cache_at = code.index("static void view_cache_refresh(void)")
    draw_stars_at = code.index("static void draw_stars(void)")
    assert view_cache_at < calls[0] < draw_stars_at, (
        "the segment projection is not inside view_cache_refresh"
    )
    assert body.index("return;") < body.index("starfield_project_segment_vector"), (
        "the segment projection is not behind the cache's early exit, so a frame whose "
        "look direction did not move still re-projects the table"
    )

    loop = _frame_loop()
    for call in ("starfield_project_segment_vector", "starfield_segment_in_guard_band"):
        assert re.search(rf"\b{call}\s*\(", loop) is None, (
            f"the frame loop reaches {call} directly, so segment projection no longer goes "
            "through the view cache"
        )
    for stage in ("draw_stars",):
        stage_body = _function_body(stage)
        assert re.search(r"starfield_project_segment_vector\s*\(", stage_body) is None, (
            f"{stage} projects segments itself, so the projection is inside the per-frame "
            "draw stage instead of the cached refresh"
        )
    assert body.count("g_segment_screen[i]") == 1, (
        "view_cache_refresh writes more than one segment cache slot form, so the rebuild "
        "is not the one indexed pass the draw stage reads"
    )


# ---------------------------------------------------------------------------
# The line stage (docs/specs/N64P-5-prd.yaml US-4 "Lines render thin and dim on the
# console" and US-3 "Segments behind the view or under the horizon are never drawn"):
# one thin, dim quad per cached drawable segment, queued in standard mode with the flat
# combiner and one primitive colour, before the fill-mode star pass that overwrites the
# crossings.
#
# What the source can be held to here, because no emulator runs in the host gates:
# * the colour is three named components, blue-heaviest, and its Rec.601 luma -- the
#   luma tools/check_screenshot.py counts with -- sits below STARS_GREY_MIN, so a line is
#   dimmer than the faintest star it crosses, and above BLACK_LUMINANCE_MAX, so the smoke
#   checker still counts it;
# * the half-width the quad is built from is a named 0.5f, so the line is 1 px wide;
# * only a segment the cached projection marked drawable, and whose ends are inside the
#   named guard band rdpq_triangle's fixed-point range needs, reaches the RDP;
# * the mode the triangles need is the one /opt/libdragon-src/include/rdpq_tri.h and
#   rdpq_mode.h declare -- rdpq has no line primitive, and inventing one is the failure
#   mode these rules exist to catch.
# ---------------------------------------------------------------------------

#: The Rec.601 luma weights tools/check_screenshot.py's luminance() uses, restated here
#: only to turn three channel values into the one number the dimness rule compares.
LINE_LUMA_WEIGHTS = (0.299, 0.587, 0.114)


def _draw_constellations_body() -> str:
    """The body of draw_constellations(), comments stripped: the geometry of one line."""
    return _function_body("draw_constellations")


def _line_channels() -> tuple[float, float, float]:
    """The three named line channels, in the order rom/main.c names them."""
    return (
        _define_number(_MAIN_C, "STARS_LINE_R", ROM_MAIN),
        _define_number(_MAIN_C, "STARS_LINE_G", ROM_MAIN),
        _define_number(_MAIN_C, "STARS_LINE_B", ROM_MAIN),
    )


def _line_luma(channels: tuple[float, float, float]) -> float:
    """The Rec.601 luma of the three channels."""
    return sum(value * weight
               for value, weight in zip(channels, LINE_LUMA_WEIGHTS, strict=True))


def test_the_line_colour_is_named_and_dimmer_than_the_faintest_star() -> None:
    """The line colour is three named integers, not a literal in the middle of the draw
    stage, and it is dimmer than the faintest star the ROM draws: STARS_GREY_MIN is the
    grey the faintest star's fill colour is filled with, and the line's luma sits below
    it -- while its channels and its luma stay above the BLACK_LUMINANCE_MAX the smoke
    checker separates black from lit by, so the lines are in the picture the checker
    reads rather than in a corner of it the checker calls background."""
    channels = _line_channels()
    red, green, blue = channels
    grey_min = _define_number(_MAIN_C, "STARS_GREY_MIN", ROM_MAIN)
    black_max = float(screenshot_checker.BLACK_LUMINANCE_MAX)
    lit_min = float(screenshot_checker.LIT_LUMINANCE_MIN)

    assert all(channel == int(channel) for channel in channels), (
        f"the line channels {channels} are not whole 0..255 colour channel values"
    )
    assert red < green < blue, (
        f"the line channels are {channels}: docs/specs/N64P-5-prd.yaml's US-4 Decision "
        "names a muted blue-grey with the blue channel the largest of the three"
    )
    channel_names = ("STARS_LINE_R", "STARS_LINE_G", "STARS_LINE_B")
    for name, channel in zip(channel_names, channels, strict=True):
        assert channel > black_max, (
            f"{name} is {channel}, at or below the {black_max} BLACK_LUMINANCE_MAX the "
            "smoke checker counts as black, so the lines would not be in the picture"
        )
        assert channel <= grey_min, (
            f"{name} is {channel}, above the {grey_min} STARS_GREY_MIN the faintest drawn "
            "star is filled with"
        )
    assert any(channel < grey_min for channel in channels), (
        f"the line channels {channels} are all exactly STARS_GREY_MIN, so no channel of "
        "the line is dimmer than the faintest star"
    )

    luma = _line_luma(channels)
    assert luma < grey_min, (
        f"the line luma {luma:.1f} is not below the {grey_min} luma of the faintest drawn "
        "star, so a line is as bright as the dimmest star it crosses"
    )
    assert luma >= lit_min, (
        f"the line luma {luma:.1f} is below the {lit_min} LIT_LUMINANCE_MIN the smoke "
        "checker counts a lit pixel at, so the lines would not count as drawn"
    )

    body = _draw_constellations_body()
    assert re.search(
        r"rdpq_set_prim_color\s*\(\s*RGBA32\s*\(\s*STARS_LINE_R,\s*STARS_LINE_G,\s*"
        r"STARS_LINE_B,\s*255\s*\)\s*\)\s*;",
        body,
    ), (
        "rom/main.c does not set the line stage's primitive colour from the three named "
        "channels with an opaque alpha"
    )
    assert len(re.findall(r"rdpq_set_prim_color\s*\(", body)) == 1, (
        "rom/main.c sets the line primitive colour more than once per frame: every line "
        "of the frame is the same colour, so it is one per-frame state"
    )


def test_the_line_quad_is_the_half_pixel_wide_quad_the_header_draws() -> None:
    """The line's width is one named half-width, 0.5f, used with both signs to push the
    segment's two long edges half a pixel to either side of itself -- 1 px across in
    total, which is the "about 1 px wide" of US-4 -- and it is drawn with the solid-filled
    triangle format /opt/libdragon-src/include/rdpq_tri.h documents as taking a
    (float){X, Y} pair per vertex, twice per segment to tile the quad."""
    half = _define_number(_MAIN_C, "STARS_LINE_HALF_WIDTH", ROM_MAIN)
    assert re.search(r"#define\s+STARS_LINE_HALF_WIDTH\s+0\.5f\b", _MAIN_C), (
        "rom/main.c does not name the line half-width as the 0.5f float32 literal US-4 "
        "pins"
    )
    assert 2.0 * half == 1.0, (
        f"the line half-width {half} makes a {2.0 * half} px wide quad, not the 1 px "
        "US-4 asks for"
    )

    body = _draw_constellations_body()
    assert body.count("STARS_LINE_HALF_WIDTH") == 2, (
        f"rom/main.c scales the line offset {body.count('STARS_LINE_HALF_WIDTH')} times; "
        "the segment is moved by the half width once in each of the two perpendicular "
        "components"
    )
    assert re.search(r"offset_x\s*=\s*\(\s*dy / length\s*\)\s*\*\s*STARS_LINE_HALF_WIDTH;",
                     body), (
        "rom/main.c does not take the line's x offset from the segment's perpendicular "
        "direction scaled by STARS_LINE_HALF_WIDTH"
    )
    assert re.search(r"offset_y\s*=\s*\(\s*-dx / length\s*\)\s*\*\s*STARS_LINE_HALF_WIDTH;",
                     body), (
        "rom/main.c does not take the line's y offset from the perpendicular direction "
        "on the opposite side of the segment from offset_x"
    )
    for component in ("start_x", "start_y", "end_x", "end_y"):
        assert re.search(rf"segment\.{component}\s*\+\s*offset_", body), (
            f"no corner of the line quad is segment.{component} moved to one side of it"
        )
        assert re.search(rf"segment\.{component}\s*-\s*offset_", body), (
            f"no corner of the line quad is segment.{component} moved to the other side "
            f"of it, so a quad made of {component} alone is not 1 px wide"
        )

    assert len(re.findall(r"rdpq_triangle\s*\(\s*&TRIFMT_FILL\s*,", body)) == 2, (
        "rom/main.c does not queue each drawable segment as two TRIFMT_FILL triangles, "
        "which is the thin quad docs/specs/N64P-5-prd.yaml's constraint names for the "
        "line primitive rdpq does not have"
    )
    assert len(re.findall(r"rdpq_triangle\s*\(", body)) == 2, (
        "rom/main.c queues more than the two triangles of one quad per segment"
    )


@pytest.mark.skipif(not RDPQ_TRI_HEADER.is_file(), reason=f"{RDPQ_TRI_HEADER} not installed")
def test_the_line_stage_only_reaches_the_rdpq_triangle_rdpq_actually_has() -> None:
    """The API the line stage is written from is read out of the headers that declare it
    rather than restated here: rdpq_tri.h declares rdpq_triangle over a format descriptor
    and three vertex arrays and gives TRIFMT_FILL the two-float position format, and
    rdpq_mode.h declares the standard mode, the combiner call and RDPQ_COMBINER_FLAT that
    make that format come out as the primitive colour.  Nothing named rdpq_line exists --
    inventing one is the mistake these rules are written against."""
    tri = RDPQ_TRI_HEADER.read_text(encoding="utf-8")
    assert re.search(
        r"void\s+rdpq_triangle\s*\(\s*const rdpq_trifmt_t\s*\*\s*\w+\s*,\s*"
        r"const float\s*\*\s*\w+\s*,\s*const float\s*\*\s*\w+\s*,"
        r"\s*const float\s*\*\s*\w+\s*\)\s*;",
        tri,
    ), f"{RDPQ_TRI_HEADER} does not declare rdpq_triangle over a format and three vertices"
    assert re.search(r"extern const rdpq_trifmt_t TRIFMT_FILL;", tri), (
        f"{RDPQ_TRI_HEADER} no longer names the TRIFMT_FILL format descriptor"
    )
    assert "(float){X, Y}" in tri, (
        f"{RDPQ_TRI_HEADER} no longer documents the two-float vertex format the line "
        "stage's corner arrays are written to"
    )

    mode = RDPQ_MODE_HEADER.read_text(encoding="utf-8")
    assert re.search(r"void\s+rdpq_set_mode_standard\s*\(\s*void\s*\)\s*;", mode), (
        f"{RDPQ_MODE_HEADER} does not declare rdpq_set_mode_standard"
    )
    assert re.search(r"rdpq_mode_combiner\s*\(\s*rdpq_combiner_t\s+\w+\s*\)", mode), (
        f"{RDPQ_MODE_HEADER} does not declare rdpq_mode_combiner"
    )
    assert re.search(r"inline void rdpq_set_prim_color\s*\(\s*color_t\s+\w+\s*\)",
                     RDPQ_HEADER.read_text(encoding="utf-8")) is not None, (
        f"{RDPQ_HEADER} no longer declares rdpq_set_prim_color, so the line stage's "
        "colour call is unverified"
    )
    assert re.search(r"#define\s+RDPQ_COMBINER_FLAT\s+RDPQ_COMBINER1",
                     RDPQ_MACROS_HEADER.read_text(encoding="utf-8")), (
        f"{RDPQ_MACROS_HEADER} no longer gives RDPQ_COMBINER_FLAT a one-pass PRIM formula"
    )

    body = _draw_constellations_body()
    assert re.search(r"rdpq_mode_combiner\s*\(\s*RDPQ_COMBINER_FLAT\s*\)\s*;", body), (
        "rom/main.c does not set the flat combiner the TRIFMT_FILL triangles need to come "
        "out as the primitive colour"
    )
    assert re.search(r"rdpq_set_mode_standard\s*\(\s*\)\s*;", _frame_loop()), (
        "the frame loop never enters standard mode, so the line triangles are queued in "
        "the fill mode the star rectangles use"
    )
    assert re.search(r"\brdpq_line\b", _strip_c_comments(_MAIN_C)) is None, (
        "rom/main.c reaches an rdpq_line primitive, which no libdragon header declares"
    )


def test_draw_constellations_queues_only_cached_drawable_segments_in_guard_band() -> None:
    """US-3's "never drawn" is a queue rule, and the draw stage is the last place it can
    be enforced: the stage reads the cached screen slots the projection wrote, walks them
    in index order, and lets nothing reach the RDP for a segment the projection marked
    not drawable (culled, or with an end below the horizon), for a segment whose ends
    leave the guard band rdpq_triangle's fixed-point positions can hold, or for a segment
    that projects to a point.  It does not project: a segment the draw stage re-projected
    would be a segment the projection's own skip rule was not the one that decided."""
    body = _draw_constellations_body()

    assert re.search(r"for\s*\(\s*int i = 0; i < g_segment_count; i\+\+\s*\)", body), (
        "draw_constellations does not walk the segment cache in index order"
    )
    assert re.search(r"const struct star_segment_screen segment = g_segment_screen\[i\];",
                     body), (
        "draw_constellations does not read the cached slot the projection wrote"
    )

    drawable = re.search(r"if\s*\(\s*!segment\.drawable\s*\)\s*\{\s*continue;\s*\}", body)
    assert drawable is not None, (
        "draw_constellations queues a segment whatever the cached projection decided about "
        "it, so a culled or below-horizon segment can still be drawn"
    )
    guard = re.search(
        r"if\s*\(\s*!starfield_segment_in_guard_band\(\s*&segment\s*\)\s*\)"
        r"\s*\{\s*continue;\s*\}",
        body,
    )
    assert guard is not None, (
        "draw_constellations queues a segment without the guard-band decision the draw "
        "stage is documented to re-check, so a segment scrolled far off screen reaches "
        "rdpq_triangle's fixed-point positions"
    )
    zero = re.search(r"if\s*\(\s*length <= 0\.0f\s*\)\s*\{\s*continue;\s*\}", body)
    assert zero is not None, (
        "draw_constellations divides the offset by a segment length it never checks, so a "
        "segment that projects to a point is divided by zero"
    )

    triangles = [match.start() for match in re.finditer(r"rdpq_triangle\s*\(", body)]
    assert len(triangles) == 2, (
        f"draw_constellations queues {len(triangles)} triangles rather than the two of "
        "one quad"
    )
    assert max(match.start() for match in (drawable, guard, zero)) < min(triangles), (
        "draw_constellations reaches rdpq_triangle before one of its skip decisions, so "
        "the decision is not a gate on the queue"
    )

    for call in ("starfield_project", "starfield_project_vector",
                 "starfield_project_segment_vector", "starfield_build_basis",
                 "view_cache_refresh", "sinf", "cosf", "tanf", "atan2f", "sqrtf"):
        assert re.search(rf"\b{call}\s*\(", body) is None, (
            f"draw_constellations calls {call}: the line stage re-does projection or "
            "trigonometry the cached projection already did"
        )
    assert re.search(r"\bdouble\b", body) is None, (
        "draw_constellations does line geometry in double precision, which the AGENTS.md "
        "on-console rule and the single-precision vector stage rule out"
    )
    assert re.search(r"\b(malloc|calloc|realloc|alloca)\s*\(", body) is None, (
        "draw_constellations allocates at draw time instead of walking the static cache"
    )


def test_the_line_stage_sits_between_the_cache_and_the_star_fill_stage() -> None:
    """Where the stage is defined and called is part of the design: it reads the cache the
    refresh just wrote and it must be queued before the fill mode the stars set, so the
    stars land on top of the crossings (US-4), and the fill mode that state leaves behind
    is re-set for them rather than inherited from the line stage."""
    code = _strip_c_comments(_MAIN_C)
    assert re.search(r"^static void draw_constellations\(void\)", code, re.M), (
        "draw_constellations is not a file-scope static function of rom/main.c"
    )
    refresh_at = code.index("static void view_cache_refresh(void)")
    line_at = code.index("static void draw_constellations(void)")
    stars_at = code.index("static void draw_stars(void)")
    main_at = code.index("int main(void)")
    assert refresh_at < line_at < stars_at < main_at, (
        "the line stage is not written between the cache refresh and the star stage it "
        f"has to precede: {refresh_at} {line_at} {stars_at} {main_at}"
    )

    loop = _frame_loop()
    positions = [
        loop.index("view_cache_refresh"),
        loop.index("rdpq_attach_clear"),
        loop.index("draw_constellations()"),
        loop.index("rdpq_set_mode_fill"),
        loop.index("draw_stars()"),
    ]
    assert positions == sorted(positions), (
        "the frame loop does not refresh the cache, attach the surface, queue the lines "
        f"and only then set fill mode for the stars: {positions}"
    )
    assert len(re.findall(r"draw_constellations\s*\(\s*\)\s*;", loop)) == 1, (
        "the frame loop queues the line stage more than once per frame"
    )


def _c_down_branch() -> str:
    """The whole ``if (pressed.c_down) { ... }`` branch of the frame loop, comments
    stripped: everything one C-down press does."""
    loop = _frame_loop()
    match = re.search(r"if\s*\(\s*pressed\.c_down\s*\)\s*\{", loop)
    assert match is not None, "the frame loop has no if (pressed.c_down) branch at all"
    return _brace_block(loop, loop.index("{", match.start()))


def _lines_gate() -> str:
    """The whole ``if (g_lines_on) { ... }`` branch of the frame loop, comments stripped:
    everything the toggle decides."""
    loop = _frame_loop()
    match = re.search(r"if\s*\(\s*g_lines_on\s*\)\s*\{", loop)
    assert match is not None, "the frame loop has no if (g_lines_on) branch at all"
    return _brace_block(loop, loop.index("{", match.start()))


def test_the_line_toggle_is_a_file_scope_static_that_opens_on() -> None:
    """The toggle is frame-to-frame state, so it lives at file scope like the stage ticks
    do, and its initialiser is what makes the opening view the line-drawn field: a ROM
    that opened with the flag at 0 would show the stick figures only after a button press
    (docs/specs/N64P-5-prd.yaml's reliability constraint), and a flag declared as a local
    of the frame loop would be back to 1 every frame, which makes C-down a button that
    does nothing.  The initialiser is the measurement knob LINES_DEFAULT, whose own default
    is the on state this test is about: tests/test_lines_knob.py gates the knob value."""
    main_at = _MAIN_C.index("int main(void)")
    declaration = re.search(
        r"^static\s+int\s+g_lines_on\s*=\s*LINES_DEFAULT\s*;", _MAIN_C, re.M
    )
    assert declaration is not None, (
        "rom/main.c declares no file-scope int g_lines_on initialised to LINES_DEFAULT, so "
        "the lines are not on before any button is pressed"
    )
    assert re.search(r"#define\s+LINES_DEFAULT\s+1\b", _MAIN_C), (
        "rom/main.c carries no 1 fallback for LINES_DEFAULT, so a compile that never saw "
        "rom/Makefile opens with the lines off"
    )
    assert declaration.start() < main_at, "g_lines_on is declared inside main()"
    assert re.search(r"\bint\s+g_lines_on\b", _MAIN_C[main_at:]) is None, (
        "g_lines_on is also a local of main(), which resets the toggle every frame"
    )


def test_c_down_flips_the_flag_once_per_press_through_the_transition_api() -> None:
    """One press is one toggle because the button read is the transition one: joypad.h's
    joypad_get_buttons_pressed reports the buttons that went from released to pressed
    since joypad_poll, so a held button reports pressed on one frame only.  A hand-rolled
    previous-button state would be a second copy of that edge detection to keep in step
    with the poll -- docs/specs/N64P-5-prd.yaml's Decision against it -- and reading the
    held or released variants instead of the transition one is what makes a held button
    toggle every frame."""
    loop = _frame_loop()

    assert re.search(r"pressed\s*=\s*joypad_get_buttons_pressed\s*\(\s*JOYPAD_PORT_1\s*\)\s*;",
                     loop), (
        "the frame loop does not read the transition buttons of JOYPAD_PORT_1, so it has "
        "no per-frame edge to toggle on"
    )
    assert loop.index("joypad_poll();") < loop.index("joypad_get_buttons_pressed"), (
        "the transition read comes before joypad_poll, so it reports the previous frame's "
        "edge rather than this frame's"
    )
    assert loop.index("joypad_get_buttons_pressed") < loop.index("starfield_apply_view"), (
        "the button read is not with the frame's input handling, before the look direction "
        "and the drawing"
    )

    branch = _c_down_branch()
    assert re.fullmatch(
        r"\{\s*g_lines_on\s*=\s*!\s*g_lines_on\s*;\s*g_view_cache_valid\s*=\s*0\s*;\s*\}",
        branch,
        re.S,
    ), (
        f"the C-down branch is {branch!r} rather than the flip of g_lines_on plus the view "
        "cache invalidation the guarded segment projection needs, so one press does more "
        "than toggle the lines"
    )
    assert len(re.findall(r"joypad_get_buttons_pressed\s*\(", loop)) == 1, (
        "the frame loop reads the transition buttons more than once per frame"
    )
    assert len(re.findall(r"g_lines_on\s*=[^=]", loop)) == 1, (
        "the frame loop assigns g_lines_on more than once per frame, so one press is more "
        "than one toggle"
    )

    code = _strip_c_comments(_MAIN_C)
    assert re.search(r"\bjoypad_get_buttons_held\s*\(", code) is None, (
        "rom/main.c toggles on the held buttons, which a button held across frames reports "
        "every frame -- the repeated-toggle the acceptance criteria rule out"
    )
    assert re.search(r"\bjoypad_get_buttons_released\s*\(", code) is None, (
        "rom/main.c toggles on the released buttons instead of the pressed transition"
    )
    assert re.search(r"\bjoypad_get_buttons\s*\(", code) is None, (
        "rom/main.c reads the absolute button state, which cannot tell a new press from a "
        "held button without a previous state of its own"
    )
    assert re.search(r"static\s+joypad_buttons_t", code) is None, (
        "rom/main.c keeps a file-scope previous-button state, which duplicates the edge "
        "detection joypad_get_buttons_pressed already does"
    )
    assert re.search(r"\b(prev|previous|last|was)_\w*(button|btn|down)\w*", code, re.I) is None, (
        "rom/main.c names a previous-button variable, i.e. hand-rolled edge tracking"
    )


def test_the_toggle_is_not_part_of_the_stick_pan() -> None:
    """Panning the sky is not a way to hide the stick figures: the toggle sits in a button
    branch of its own, the stick axes are read the way they were before this ticket, and no
    amount of stick movement changes g_lines_on (docs/specs/N64P-5-prd.yaml's constraint
    that the existing joypad calls cover stick panning only)."""
    loop = _frame_loop()
    assert re.search(r"inputs\s*=\s*joypad_get_inputs\s*\(\s*JOYPAD_PORT_1\s*\)\s*;", loop), (
        "the frame loop no longer reads the stick inputs it pans with"
    )
    for token in ("inputs.stick_x", "inputs.stick_y"):
        assert token in loop, f"the frame loop no longer pans with {token}"

    branch = _c_down_branch()
    assert "stick" not in branch, f"the C-down branch touches the stick pan: {branch!r}"
    assert "stick" not in _brace_block(loop, loop.index("{", re.search(
        r"if\s*\(\s*g_lines_on\s*\)\s*\{", loop).start())), (
        "the line gate contains stick panning, so panning and toggling are the same control"
    )
    code = _strip_c_comments(_MAIN_C)
    pan_start = code.index("static float stick_delta_degrees(")
    pan = _brace_block(code, code.index("{", pan_start))
    assert "g_lines_on" not in pan, (
        "stick_delta_degrees touches g_lines_on, so panning the sky toggles the lines"
    )
    assert "c_down" not in pan, (
        "stick_delta_degrees reads the C-down button, so the pan and the toggle are the "
        "same control"
    )
    assert "stick" not in _c_down_branch(), (
        "the C-down branch reads the stick, so the toggle is part of the panning path"
    )


def test_only_the_line_stage_is_gated_on_the_toggle() -> None:
    """The gate is the line stage and the segment half of the cached refresh, and nothing
    else: with the flag at 0 the frame queues no triangle and projects no segment, but it
    still projects the stars, still draws every star, still writes the frame time and still
    measures its stages -- so the lines-off frame is the pre-ticket frame and the toggle
    never takes away stars, text, timing or panning.  The segment projection is gated
    because nothing reads those coordinates while the lines are hidden, which is what makes
    the LINES=0 measurement ROM pay no line maths at all; the C-down branch's cache
    invalidation (tests/test_lines_knob.py) is what keeps that gate from leaving the table
    stale on the frame the lines come back."""
    loop = _frame_loop()
    gate = _lines_gate()
    assert re.fullmatch(r"\{\s*draw_constellations\s*\(\s*\)\s*;\s*\}", gate, re.S), (
        f"the g_lines_on branch is {gate!r} rather than the line stage alone, so the "
        "toggle decides something other than the lines"
    )
    assert len(re.findall(r"draw_constellations\s*\(\s*\)\s*;", loop)) == 1, (
        "the frame loop queues the line stage more than once, so the gate is not the only "
        "way it reaches the RDP"
    )

    gate_at = loop.index("if (g_lines_on)")
    positions = [loop.index("rdpq_attach_clear"), loop.index("rdpq_set_mode_standard"),
                 gate_at, loop.index("rdpq_set_mode_fill"), loop.index("draw_stars();"),
                 loop.index("rdpq_text_printf"), loop.index("rdpq_detach_show")]
    assert positions == sorted(positions), (
        "the gated line stage is not between the standard mode it needs and the fill mode "
        f"the stars need: {positions}"
    )

    for token in ("view_cache_refresh();", "starfield_apply_view", "rdpq_attach_clear",
                  "draw_stars();", "rdpq_text_printf", "rspq_wait", "TICKS_READ"):
        assert token in loop, f"the frame loop no longer reaches {token} when lines are off"

    code = _strip_c_comments(_MAIN_C)
    names = re.findall(r"\bg_lines_on\b", code)
    assert len(names) == 5, (
        f"rom/main.c names g_lines_on {len(names)} times: the declaration, both sides of "
        "the one flip, the line-stage gate and the gated segment projection -- anything more "
        "gates something else"
    )
    refresh = _view_cache_body()
    assert re.search(r"if\s*\(\s*g_lines_on\s*\)\s*\{", refresh), (
        "view_cache_refresh projects segments without consulting the toggle, so a lines-off "
        "frame pays for the projection of lines it never draws"
    )
    stars_at = refresh.index("starfield_project_vector")
    gate_at = refresh.index("if (g_lines_on)")
    assert refresh.index("starfield_build_basis") < stars_at < gate_at, (
        "the gate is not the segment half of the refresh alone: the stars are gated too, so "
        "a lines-off frame loses the star field it still draws"
    )
    for name in ("draw_stars", "draw_precompute"):
        assert "g_lines_on" not in _function_body(name), (
            f"{name} consults g_lines_on, so toggling the lines also changes the "
            "projection or the stars"
        )


@pytest.mark.skipif(not JOYPAD_HEADER.is_file(), reason=f"{JOYPAD_HEADER} not installed")
def test_the_toggle_is_written_from_the_button_api_joypad_h_declares() -> None:
    """The single-press-one-toggle behaviour is a property of the header's API, not of a
    convention this test asserts: joypad.h declares joypad_get_buttons_pressed as the
    buttons pressed since the joypads were last read, and declares c_down as a bitfield of
    the joypad_buttons_t that call returns.  If either changes, the frame loop's
    no-previous-state reasoning stops holding."""
    header = JOYPAD_HEADER.read_text(encoding="utf-8")
    assert re.search(r"joypad_buttons_t\s+joypad_get_buttons_pressed\s*\(\s*"
                     r"joypad_port_t\s+\w+\s*\)\s*;", header), (
        f"{JOYPAD_HEADER} does not declare joypad_get_buttons_pressed returning "
        "joypad_buttons_t"
    )
    assert "buttons that were pressed since the last" in header, (
        f"{JOYPAD_HEADER} no longer documents joypad_get_buttons_pressed as the transition "
        "read, which is what makes a held button toggle once"
    )
    buttons = header[header.index("typedef union joypad_buttons_u"):]
    buttons = buttons[:buttons.index("joypad_buttons_t;")]
    assert re.search(r"unsigned\s+c_down\s*:\s*1\s*;", buttons), (
        f"{JOYPAD_HEADER} no longer declares the c_down bit of joypad_buttons_t"
    )
    assert re.search(r"#include\s+<libdragon\.h>", _MAIN_C), (
        "rom/main.c no longer includes the umbrella header joypad.h comes through"
    )
