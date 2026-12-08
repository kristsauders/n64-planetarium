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
   which is the font slot rom/main.c registers it in, and declares rdpq_font_load
   and rdpq_font_get_glyph_metrics, the two entry points the panel font's slot 2
   registration and its once-at-boot metric read are written from
   (docs/specs/N64P-11-prd.yaml EPIC-3's font loading contract);
 * /opt/libdragon-src/include/joypad.h declares joypad_get_buttons_pressed as the buttons
   pressed since the joypads were last read, which is the edge the C-down line toggle in
   the frame loop is built on.
 * /opt/libdragon-src/include/rtc.h declares rtc_init as the bool the boot time-source
   resolution keeps, rtc_get_source as the hardware source it reads beside it, and
   rtc_error_str as the name of the RTC_E* outcome; docs/specs/N64P-7-prd.yaml's US-1
   names the joybus/dd/bb readout and its error_handling_rules keep the ROM off the
   clock's write side.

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
the setup the diagnosis settled -- display_init's five options, fill mode re-established
before each frame's star stage and the fill colour re-established per drawn star before
any primitive of it -- together with the star geometry that contract now has: a star of
STARS_DISC_MIN_SIZE or under is still the one clamped rectangle that diagnosis checked,
a bigger star is the stack of clamped strips docs/specs/N64P-10-prd.yaml US-2 asks for,
and neither shape queues a primitive thinner than the pixel rdpq_fill_rectangle drops
without a word -- not a rounding of the star origin that the diagnosis found no need of.
Every primitive of either shape is still a fill rectangle rather than a point because
libdragon has no rdpq_point (the same spec constraint).

The N64P-7 structure gates name the frame loop's new stages and branches in order --
the Start, Z and A pressed-edge branches, the mode-guarded clock poll, the dirty-flag
sky_recompute_chain call, the view cache refresh and the time-source readout -- on the
token-order gate the earlier tickets extended, hold those branches to the transition
edge /opt/libdragon-src/include/joypad.h declares so one press is one job, and pin the
clock's read side to rom/main.c: the rtc.h and time.h includes, the boot resolution
that owns them, and SKY_UTC_OFFSET_DEFAULT as the session offset's one default source,
with rtc.h's write side kept out of every source the ROM is built from.

Run with `python3 -m pytest -q tests/test_rom_source.py` or as part of `make test`.
"""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path
from typing import NamedTuple

import pytest

ROOT = Path(__file__).resolve().parent.parent
ROM_MAIN = ROOT / "rom" / "main.c"
STARFIELD_C = ROOT / "src" / "render" / "starfield.c"
STARFIELD_H = ROOT / "src" / "render" / "starfield.h"
SKY_HEADER = ROOT / "src" / "sky" / "sky.h"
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
#: The header the boot time-source resolution is written from: it declares
#: rtc_init and rtc_get_source, the rtc_source_t sources, and rtc_error_str with
#: the RTC_E* codes the resolution reports through.
RTC_HEADER = _libdragon_header("rtc.h")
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
def test_the_stage_debugf_lines_report_the_startup_counts() -> None:
    """The startup counts the ROM keeps in its stage log: how many records the
    catalog held, how many of them were above the horizon, how many of the seven
    solar-system bodies bodies_precompute placed and how many of those stood above
    the horizon, how many label anchors label_precompute filled in each of its
    three tables, what the first presented frame was worth, and -- since the five
    precompute stages ride on sky_recompute_chain, which runs once at startup and
    once per applied time change -- how many times the chain has run and at which
    applied instant (docs/specs/N64P-7-prd.yaml US-6).  Each debugf must sit
    directly on the stage it reports, so a stage that bails out leaves its line
    unprinted.

    The lines split across the two bodies that run them: main() carries the
    catalog line, the first-frame line and the N64P-9 per-stage tick timing line,
    which is rate-limited to once per second by the gate the tests below pin;
    sky_recompute_chain carries the sky, bodies and label lines of the stages it
    calls plus its own recompute-count line.  Every other frame stays quiet so
    the startup counts are not buried in per-frame spam.
    """
    body = _strip_c_comments(_main_body())
    flat = " ".join(body.split())
    calls = _debugf_calls(flat)
    assert len(calls) == 3, (
        f"rom/main.c logs {len(calls)} stage lines in main(); the only ones allowed are "
        "the catalog and first-frame startup counts and the rate-limited per-second "
        "stage timing line -- the sky, bodies and label lines ride on "
        "sky_recompute_chain with the stages they report"
    )
    timing = [call for _, call in calls if "STAGE_LOG_TIMING" in call]
    assert len(timing) == 1, (
        f"rom/main.c has {len(timing)} timing lines: exactly the one the N64P-9 "
        "measurement gate reads out of the ROM is allowed"
    )

    def stage_call(source_calls: list[tuple[int, str]], source: str, stage: str,
                   macro: str, counters: tuple[str, ...], before: str) -> None:
        found = [(offset, call) for offset, call in source_calls if macro in call]
        assert len(found) == 1, (
            f"rom/main.c has {len(found)} debugf lines naming {macro} for the {stage} stage"
        )
        offset, call = found[0]
        for counter in counters:
            assert counter in call, f"rom/main.c's {stage} log line does not report {counter}"
        assert source[:offset].rstrip().endswith(before), (
            f"rom/main.c's {stage} log line does not directly follow {before}, so it "
            "does not report that stage's outcome"
        )

    stage_call(calls, flat, "catalog_load", "STAGE_LOG_CATALOG", ("g_star_count",),
               "catalog_load();")
    stage_call(calls, flat, "first frame", "STAGE_LOG_FIRST_FRAME", ("delta_time",),
               "if (first_frame) { first_frame = 0;")

    chain = " ".join(_function_body("sky_recompute_chain").split())
    chain_calls = _debugf_calls(chain)
    assert len(chain_calls) == 4, (
        f"rom/main.c's sky_recompute_chain logs {len(chain_calls)} stage lines; the only "
        "ones allowed are the sky, bodies and label lines of the stages it calls plus "
        "the recompute-count line US-6 asks for"
    )
    stage_call(chain_calls, chain, "sky_precompute", "STAGE_LOG_SKY", ("g_sky_star_count",),
               "sky_precompute();")
    stage_call(chain_calls, chain, "bodies_precompute", "STAGE_LOG_BODIES",
               ("g_body_placed", "g_body_above_horizon"), "bodies_precompute();")
    stage_call(
        chain_calls, chain, "label_precompute", "STAGE_LOG_LABELS",
        ("STARFIELD_STAR_NAME_COUNT", "STARFIELD_CONSTELLATION_NAME_COUNT", "BODY_COUNT"),
        "label_precompute();",
    )
    recompute = [call for _, call in chain_calls if "STAGE_LOG_RECOMPUTE" in call]
    assert len(recompute) == 1, (
        f"rom/main.c has {len(recompute)} recompute lines: exactly the one that reports "
        "the chain's run count and the applied instant is allowed"
    )
    for field in ("g_sky_recompute_count", "g_applied_local.year", "g_applied_local.minute"):
        assert field in recompute[0], (
            f"rom/main.c's recompute log line does not report {field}, so a run cannot "
            "confirm the chain ran at most once a minute at the instant it applied"
        )

    for name in ("STAGE_LOG_CATALOG", "STAGE_LOG_SKY", "STAGE_LOG_BODIES",
                 "STAGE_LOG_LABELS", "STAGE_LOG_FIRST_FRAME", "STAGE_LOG_RECOMPUTE"):
        assert re.search(rf"#define\s+{name}\s+\"", _MAIN_C), (
            f"rom/main.c uses {name} without defining it as a stage name"
        )


def test_no_body_sky_entry_point_runs_in_the_frame_loop() -> None:
    """The seven bodies are placed by bodies_precompute inside the one recompute
    chain, at the applied instant as the stars are, and a frame only projects the
    unit vectors that stage stored through the cached basis (docs/specs/N64P-6-prd.yaml
    US-1's no-trig-in-the-frame-loop constraint, relaxed by docs/specs/N64P-7-prd.yaml
    EPIC-4 to recompute-on-time-change): none of the three body entry points may
    appear anywhere in main()'s frame loop, the placement call appears exactly once
    in the whole program inside sky_recompute_chain, and the chain is defined ahead
    of the loop, so the first frame never projects an unfilled table and no idle
    frame ever re-fills it.
    """
    loop = _frame_loop()
    for name in ("sky_sun_apparent_position", "sky_moon_altaz", "sky_planet_altaz"):
        assert name not in loop, (
            f"rom/main.c's frame loop calls {name}: body placement belongs to "
            "bodies_precompute in the recompute chain, and a frame may only project "
            "the vectors that stage stored"
        )
    code = _strip_c_comments(_MAIN_C)
    assert code.count("bodies_precompute();") == 1, (
        f"rom/main.c calls bodies_precompute() {code.count('bodies_precompute();')} times "
        "in the whole program: the body table is filled by the one recompute chain, and "
        "a second call -- inside the frame loop or anywhere else -- would put the body "
        "entry points' trig where the sky_* name check above cannot see it"
    )
    chain = _function_body("sky_recompute_chain")
    assert chain.count("bodies_precompute();") == 1, (
        "the one bodies_precompute() call is not inside sky_recompute_chain"
    )
    assert code.index("static void sky_recompute_chain(void)") < code.index("while (1) {"), (
        "rom/main.c defines the recompute chain only after the frame loop starts, "
        "so the first frames would project the never-filled body table"
    )


# ---------------------------------------------------------------------------
# The body marker stage (docs/specs/N64P-6-prd.yaml US-2 "Distinct marker for each
# body"): one filled rectangle per visible body at the body table's own size and
# colour, drawn between the star stage and the text so the markers never cover the
# readout, with the culled bodies of the frame skipped and never clamped onto the
# screen.
#
# What the source can be held to here, because no emulator runs in the host gates:
# * the seven marker rows are named as float/int constants -- BODY_<NAME>_MARKER_SIZE
#   and BODY_<NAME>_MARKER_COLOR -- that are seven distinct sizes and seven distinct
#   RGBA colours, every size at least the one pixel rdpq_fill_rectangle draws at all,
#   and the drawn g_bodies table is held to those constants rather than to a second
#   copy of them restated here;
# * the markers are drawn from the same view cache the stars and the segments use:
#   one aligned file-scope slot per body, projected inside the cached refresh behind
#   its early exit, and no projection of its own in the frame loop or the draw stage;
# * a body the cache reports not visible queues no primitive, and the draw stage
#   clamps nothing onto the screen.
# ---------------------------------------------------------------------------


#: The named marker constants rom/main.c declares per body, on the #define shape the
#: repo's other gate-read constants use: BODY_<NAME>_MARKER_SIZE as a float literal
#: and BODY_<NAME>_MARKER_COLOR as the four RGBA channels of the row's colour.
_BODY_SIZE_DEFINE = re.compile(
    r"^#\s*define\s+BODY_([A-Z]+)_MARKER_SIZE\s+([0-9]+(?:\.[0-9]+)?)f\b", re.M)
_BODY_COLOR_DEFINE = re.compile(
    r"^#\s*define\s+BODY_([A-Z]+)_MARKER_COLOR\s+\{\s*(\d+),\s*(\d+),\s*(\d+),\s*(\d+)\s*\}",
    re.M)


def _body_marker_constants() -> dict[str, tuple[float, tuple[int, int, int, int]]]:
    """The named marker constants of rom/main.c: each body's marker size and RGBA
    colour as the #defines name them, read out of the source rather than restated
    here, keyed by the upper-case body name the constant carries."""
    code = _strip_c_comments(_MAIN_C)
    sizes = {name: float(value) for name, value in _BODY_SIZE_DEFINE.findall(code)}
    colours = {
        name: (int(r), int(g), int(b), int(a))
        for name, r, g, b, a in _BODY_COLOR_DEFINE.findall(code)
    }
    assert set(sizes) == set(colours), (
        f"rom/main.c names marker sizes for {sorted(sizes)} but colours for "
        f"{sorted(colours)}: a body whose size or colour constant is missing or "
        "mis-shaped is a body the gate cannot read"
    )
    return {name: (sizes[name], colours[name]) for name in sizes}


def _body_marker_table_block() -> str:
    """The g_bodies initialiser of rom/main.c, braces matched: the table the frame
    draws from, held to the named constants above."""
    code = _strip_c_comments(_MAIN_C)
    start = code.index("static struct body_start g_bodies[BODY_COUNT]")
    return _brace_block(code, code.index("{", start))


#: One row of rom/main.c's g_bodies initialiser as it draws from the named constants:
#: the catalog name, the label text the label stage prints for it, and the two
#: BODY_<NAME>_MARKER_* macros the row's size and colour are.  Parsing the row instead
#: of searching the block for each macro is what binds a named constant to the body
#: that draws it: a row handed another body's macros carries the right numbers on the
#: wrong body, and only the row's own name against its own macros catches that.
_BODY_TABLE_ROW = re.compile(
    r'\{\s*"([a-z]+)",\s*"([^"]+)",\s*(BODY_[A-Z]+_MARKER_SIZE),\s*'
    r'(BODY_[A-Z]+_MARKER_COLOR)\s*\}'
)


def test_the_seven_body_markers_are_seven_distinct_sizes_and_colours() -> None:
    """docs/specs/N64P-6-prd.yaml US-2's criteria over the named constants: the Sun
    the largest and yellow, the Moon second and pale grey, Jupiter and Saturn medium
    in orange and pale gold, Mercury, Venus and Mars the smaller three in grey, cream
    and red-orange -- seven distinct marker sizes and seven distinct RGBA colours,
    every marker at least one pixel wide and tall so rdpq_fill_rectangle does not
    drop it, and the sizes and colours named as float/int constants readable by the
    source-level gate.  The numbers are read out of rom/main.c's own #defines and the
    drawn g_bodies table is held to them row by row -- each row's macros are the ones
    named for that row's body -- so the gate holds the constants the ROM draws with,
    on the bodies it draws them for, rather than a second copy of them that can drift
    apart from it."""
    count = int(_define_number(_MAIN_C, "BODY_COUNT", ROM_MAIN))
    constants = _body_marker_constants()
    assert len(constants) == count, (
        f"rom/main.c names {len(constants)} bodies' marker constants for the {count} "
        "bodies BODY_COUNT names, so a body would be marked with a value the gate "
        "never reads or go unmarked"
    )

    sizes = [marker[0] for marker in constants.values()]
    colours = [marker[1] for marker in constants.values()]
    assert len(set(sizes)) == count, (
        f"the {count} body markers do not use {count} distinct sizes: {sizes} -- two "
        "bodies would share a marker size, which is the one thing US-2 rules out"
    )
    assert len(set(colours)) == count, (
        f"the {count} body markers do not use {count} distinct RGBA colours: {colours} "
        "-- two bodies would share a marker colour, which is the one thing US-2 rules "
        "out"
    )
    for name, (size, colour) in constants.items():
        assert size >= 1.0, (
            f"rom/main.c marks {name} at {size} px, under the one pixel "
            "rdpq_fill_rectangle scales to four subpixels and draws at all, so the "
            "marker would be dropped without a word"
        )
        assert all(0 <= channel <= 255 for channel in colour), (
            f"rom/main.c marks {name} in RGBA{colour}, a channel outside the byte range "
            "the fill colour is set from"
        )

    block = _body_marker_table_block()
    rows = _BODY_TABLE_ROW.findall(block)
    assert len(rows) == count, (
        f"rom/main.c's g_bodies table carries {len(rows)} well-formed rows for the "
        f"{count} bodies BODY_COUNT names, so the draw stage would walk rows the "
        "table does not have or leave bodies unmarked"
    )
    for name, _label, size_macro, colour_macro in rows:
        assert name.upper() in constants, (
            f"rom/main.c's g_bodies table carries a row for {name}, which has no "
            "named BODY_*_MARKER_SIZE/COLOR constants for the gate to read"
        )
        assert size_macro == f"BODY_{name.upper()}_MARKER_SIZE", (
            f"rom/main.c's g_bodies row for {name} draws {size_macro}, not the "
            "BODY_*_MARKER_SIZE constant named for that body, so the drawn marker "
            "size is not the constant the gate read"
        )
        assert colour_macro == f"BODY_{name.upper()}_MARKER_COLOR", (
            f"rom/main.c's g_bodies row for {name} draws {colour_macro}, not the "
            "BODY_*_MARKER_COLOR constant named for that body, so the drawn marker "
            "colour is not the constant the gate read"
        )


def test_the_body_screen_cache_is_projected_only_in_the_cached_refresh() -> None:
    """The bodies join the stars and the segments in the one cache rebuild: one aligned
    file-scope star_screen slot per body, the projection inside view_cache_refresh
    behind its early exit and before the stamp moves, and neither the frame loop nor a
    drawing stage reaching a projection of its own -- so an idle frame projects no body
    and a moved view projects the table exactly once."""
    main_at = _MAIN_C.index("int main(void)")
    table = re.search(
        r"^static\s+struct\s+star_screen\s+g_body_screen\s*\[\s*BODY_COUNT\s*\]"
        r"\s*__attribute__\(\(aligned\(8\)\)\);",
        _MAIN_C,
        re.M,
    )
    assert table is not None, (
        "rom/main.c keeps no aligned file-scope star_screen table sized BODY_COUNT, so "
        "it has no room for a cached position and visible flag per body"
    )
    assert table.start() < main_at, "the body screen cache is a local of main()"

    body = _view_cache_body()
    projection = re.search(
        r"starfield_project_vector\s*\(\s*&g_bodies\[i\]\.vector,\s*&g_basis,\s*"
        r"&g_body_screen\[i\]\s*\)\s*;",
        body,
    )
    assert projection is not None, (
        "the cached refresh does not project each body's startup unit vector through "
        "the frame's basis into the cache slot of the same index"
    )
    assert body.index("return;") < projection.start(), (
        "the body projection is not behind the cache's early exit, so a frame whose look "
        "direction did not move still re-projects the bodies"
    )
    assert body.index("starfield_build_basis") < projection.start(), (
        "the bodies are projected before the frame's basis exists"
    )
    assert projection.end() < body.index("g_view_stamp = g_view;"), (
        "the stamp is moved before the bodies are re-projected, so a frame can reuse a "
        "body cache of a view it did not project"
    )

    loop = _frame_loop()
    assert re.search(r"\bstarfield_project_vector\s*\(", loop) is None, (
        "the frame loop reaches starfield_project_vector directly, so the body projection "
        "no longer goes through the view cache"
    )
    draw_body = _function_body("draw_bodies")
    for call in ("starfield_project", "starfield_project_vector", "starfield_build_basis",
                 "starfield_project_segment_vector", "view_cache_refresh"):
        assert re.search(rf"\b{call}\s*\(", draw_body) is None, (
            f"draw_bodies reaches {call}, so a frame that reused the cache still projects "
            "the bodies"
        )


def test_the_body_cache_culls_the_bodies_below_the_horizon() -> None:
    """docs/specs/N64P-6-prd.yaml's reliability constraint "Bodies below the horizon
    or more than 90 degrees from the look direction are culled, not clamped onto the
    screen", over the body half of the cached refresh.  The projection alone culls
    only what is behind the view or off the 320x240 screen: a body that stood below
    the horizon at the fixed instant -- Mars and Jupiter at the ticket's instant --
    is inside the field as soon as the view pans toward its azimuth, so the refresh
    folds the above_horizon flag bodies_precompute stored into the body's screen
    record: the not-visible, x-and-y-at-0 record every other cull leaves.  That is
    what makes draw_bodies' visible-flag skip cull the body too -- a below-horizon
    body queues no marker however the view is panned -- without the draw stage
    reaching the flag itself."""
    body = _view_cache_body()

    loop = re.search(r"for\s*\(\s*int i = 0;\s*i < BODY_COUNT;\s*i\+\+\s*\)\s*\{", body)
    assert loop is not None, (
        "view_cache_refresh does not walk the body table, so the horizon rule has no "
        "place to fold the flag the bodies were placed with"
    )
    loop_body = _brace_block(body, body.index("{", loop.start()))

    projection = re.search(
        r"starfield_project_vector\s*\(\s*&g_bodies\[i\]\.vector,\s*&g_basis,\s*"
        r"&g_body_screen\[i\]\s*\)\s*;",
        loop_body,
    )
    assert projection is not None, (
        "the body loop does not project the body's startup vector into its cache slot, "
        "so there is no record for the horizon rule to cull"
    )

    cull = re.search(r"if\s*\(\s*!\s*g_bodies\[i\]\.above_horizon\s*\)\s*\{", loop_body)
    assert cull is not None, (
        "the body loop does not consult the above_horizon flag bodies_precompute "
        "stored, so a body below the horizon stays visible to the cached projection "
        "and draw_bodies marks it as soon as the view pans toward its azimuth"
    )
    assert loop_body.index("starfield_project_vector") < cull.start(), (
        "the horizon fold is not applied after the projection, so it culls a record "
        "the projection has not written yet"
    )

    fold = _brace_block(loop_body, loop_body.index("{", cull.start()))
    for statement in ("g_body_screen[i].visible = 0;",
                      "g_body_screen[i].x = 0.0f;",
                      "g_body_screen[i].y = 0.0f;"):
        assert statement in fold, (
            f"the horizon fold does not leave {statement}, so a below-horizon body "
            "keeps a coordinate or a visible flag the draw stage reads as drawable"
        )


def test_draw_bodies_marks_each_visible_body_once_in_its_own_colour() -> None:
    """docs/specs/N64P-6-prd.yaml US-2's draw rules over the stage's source: one filled
    rectangle per visible body at the body table's own size and colour, the fill colour
    set once per body from that body's own row before its primitive is queued -- exactly
    the rule the star stage follows per star -- the bodies the cache reports not visible
    skipped before any primitive, and nothing clamped onto the screen: a marker pushed
    back on-screen would mark a place the body is not in.  docs/specs/N64P-8-prd.yaml
    EPIC-4 adds the one exception this gate holds: the Moon is dispatched by its catalog
    name to draw_moon_disc before the rectangle path, and the other six bodies keep the
    rectangle unchanged."""
    body = _function_body("draw_bodies")

    assert re.search(r"for\s*\(\s*int i = 0;\s*i < BODY_COUNT;\s*i\+\+\s*\)", body), (
        "draw_bodies does not walk the whole body table, so a body would go unmarked"
    )
    assert re.search(r"const\s+struct\s+star_screen\s+screen\s*=\s*g_body_screen\[i\];", body), (
        "draw_bodies no longer reads the screen position and visible flag out of the "
        "body cache"
    )
    assert re.search(r"if\s*\(\s*!screen\.visible\s*\)\s*\{\s*continue;", body), (
        "draw_bodies draws bodies the projection reported not visible, so a culled or "
        "off-screen body queues a primitive"
    )

    skip = body.index("!screen.visible")
    colour = body.index("rdpq_set_fill_color")
    primitive = body.index("rdpq_fill_rectangle")
    assert skip < colour < primitive, (
        "draw_bodies sets the fill colour before the visibility skip or after the marker "
        "primitive, so every body is filled with the colour the previous one asked for"
    )
    assert len(re.findall(r"rdpq_set_fill_color\s*\(", body)) == 1, (
        "draw_bodies sets the fill colour more than once per body, so the colour is not "
        "the one per body this contract has"
    )
    assert len(re.findall(r"rdpq_fill_rectangle\s*\(", body)) == 1, (
        "draw_bodies queues other than one rectangle per body"
    )

    moon = re.search(
        r"if\s*\(\s*strcmp\(\s*g_bodies\[i\]\.catalog_name,\s*\"moon\"\s*\)\s*==\s*0\s*\)\s*\{"
        r"\s*draw_moon_disc\(\s*screen,\s*&g_bodies\[i\]\s*\)\s*;\s*continue;\s*\}",
        body,
    )
    assert moon is not None, (
        "draw_bodies does not dispatch the Moon by its catalog name to draw_moon_disc "
        "with a continue, so the Moon is drawn as a plain rectangle or another body is "
        "drawn as the disc"
    )
    assert skip < moon.start() < colour, (
        "the Moon dispatch is not between the visibility skip and the rectangle path's "
        "fill colour, so a culled Moon queues disc primitives or the disc changes which "
        "colour the rectangle path fills with"
    )

    assert re.search(
        r"rdpq_set_fill_color\s*\(\s*RGBA32\(\s*g_bodies\[i\]\.color_rgba\[0\],\s*"
        r"g_bodies\[i\]\.color_rgba\[1\],\s*g_bodies\[i\]\.color_rgba\[2\],\s*"
        r"g_bodies\[i\]\.color_rgba\[3\]\s*\)\s*\)\s*;",
        body,
    ), (
        "draw_bodies does not fill from the body table's own RGBA colour, so a marker "
        "would carry another body's colour or a hardcoded one"
    )
    assert re.search(
        r"rdpq_fill_rectangle\(\s*screen\.x,\s*screen\.y,\s*"
        r"screen\.x \+ g_bodies\[i\]\.marker_size_px,\s*"
        r"screen\.y \+ g_bodies\[i\]\.marker_size_px\s*\)\s*;",
        body,
    ), (
        "draw_bodies does not queue the marker at the cached position with the table's "
        "own size as its far edges, i.e. the marker is not the body's table size"
    )
    for screen in ("STARS_SCREEN_WIDTH", "STARS_SCREEN_HEIGHT"):
        assert screen not in body, (
            f"draw_bodies clamps the marker onto {screen}; a body is skipped when the "
            "cache reports it not visible, never moved back onto the screen"
        )


def test_the_moon_marker_is_a_phase_shaded_disc_drawn_from_the_lit_rows_helper() -> None:
    """docs/specs/N64P-8-prd.yaml EPIC-4 / US-4 over the draw stage's source: the Moon
    is a dark disc plus lit strips -- the dark disc queued first so the strips
    overdraw it, the strips built by starfield_moon_lit_rows from the recompute
    chain's phase state (g_moon_illuminated_fraction, g_moon_bright_side) at the
    marker's own table size as the disc's radius, the strips in the Moon's own
    table fill colour -- and every rectangle of the disc, dark or lit, goes
    through queue_moon_rectangle, which clips rows and spans onto the 320x240
    surface and skips a clipped piece under one pixel rather than queueing the
    subpixel rectangle rdpq would drop."""
    disc = _function_body("draw_moon_disc")
    queue = _function_body("queue_moon_rectangle")

    assert re.search(
        r"starfield_moon_lit_rows\(\s*g_moon_illuminated_fraction,\s*"
        r"g_moon_bright_side,\s*\(int\)\s*body->marker_size_px,\s*rows\s*\)\s*;",
        disc,
    ), (
        "draw_moon_disc does not build the lit rows from the recompute chain's phase "
        "state at the marker's own size as the radius, so the disc's lit area or side "
        "is not the phase the recompute recorded"
    )
    assert re.search(r"struct moon_lit_rows \*rows = &g_moon_rows;", disc), (
        "draw_moon_disc does not draw into the file-scope g_moon_rows table, so the "
        "frame loop allocates the disc's rows on the stack"
    )
    assert re.search(
        r"^static struct moon_lit_rows g_moon_rows __attribute__\(\(aligned\(8\)\)\);",
        _strip_c_comments(_MAIN_C),
        re.M,
    ), "rom/main.c keeps no file-scope aligned struct moon_lit_rows table for the disc"

    dark = disc.index("BODY_MOON_DISC_COLOR_R")
    lit = disc.index("body->color_rgba[0]")
    strips = disc.index("rows->count")
    assert dark < lit < strips, (
        "draw_moon_disc does not queue the dark disc before the lit strips in the "
        "Moon's own table fill colour, so the strips do not overdraw the dark side"
    )
    assert re.search(r"rdpq_set_fill_color", disc) is not None, (
        "draw_moon_disc never sets a fill colour"
    )
    assert len(re.findall(r"rdpq_set_fill_color\s*\(", disc)) == 2, (
        "draw_moon_disc does not set exactly the two fills the contract has -- the "
        "dark disc's and the Moon's own table colour for the lit strips"
    )

    assert re.search(
        r"last_column = \(int\)floorf\(\s*chord_half_width - 0\.5f\)\s*;", disc
    ) and re.search(r"chord_half_width = sky_sqrtf\(\s*chord_square\)\s*;", disc), (
        "draw_moon_disc does not sample the dark disc's chord at pixel centres the "
        "way starfield_moon_lit_rows samples them, so the lit strips can hang past "
        "the limb the dark side closes"
    )
    assert re.search(r"radius = rows->radius_px;", disc), (
        "draw_moon_disc does not draw the dark disc at the clamped radius the lit "
        "spans were cut for"
    )

    assert re.search(r"rdpq_fill_rectangle\s*\(", disc) is None, (
        "draw_moon_disc queues a rectangle other than through queue_moon_rectangle, "
        "so that rectangle is neither clipped onto the surface nor held off the "
        "rdpq subpixel rule"
    )
    assert len(re.findall(r"queue_moon_rectangle\s*\(", disc)) == 2, (
        "draw_moon_disc does not route both of its rectangle passes -- the dark "
        "disc's rows and the lit strips -- through queue_moon_rectangle"
    )

    for bound in ("STARS_SCREEN_WIDTH", "STARS_SCREEN_HEIGHT"):
        assert bound in queue, (
            f"queue_moon_rectangle does not clip onto {bound}, so a Moon disc row or "
            "span running off the surface is queued off it"
        )
    assert re.search(
        r"if\s*\(\s*x1 - x0 < 1\.0f \|\| y1 - y0 < 1\.0f\s*\)\s*\{\s*return;\s*\}",
        queue,
    ), (
        "queue_moon_rectangle does not skip a clipped piece under one pixel, so it "
        "queues the subpixel rectangle rdpq_fill_rectangle drops"
    )
    assert queue.index("rdpq_fill_rectangle") > queue.index("x1 - x0 < 1.0f"), (
        "queue_moon_rectangle queues before its subpixel skip, so the drop never "
        "guards the primitive"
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
    """The body of draw_stars(), comments stripped: the geometry of one star dot.

    Stopped at the body-marker stage as well as at main(): draw_bodies() now sits
    between the two -- with the Moon disc's queue_moon_rectangle() and
    draw_moon_disc() ahead of it -- and the rules below are about the star stage
    alone."""
    start = _MAIN_C.index("static void draw_stars(void)")
    stop = _MAIN_C.index("int main(void)")
    for marker in ("static void draw_bodies(void)", "static void queue_moon_rectangle(",
                   "static void draw_moon_disc("):
        at = _MAIN_C.find(marker, start)
        if at != -1 and at < stop:
            stop = at
    return _strip_c_comments(_MAIN_C[start:stop])


def _frame_loop() -> str:
    """main()'s frame loop, comments stripped: the per-frame RDP setup."""
    body = _strip_c_comments(_main_body())
    start = body.index("while (1) {")
    return body[start:]


class _StarGeometry(NamedTuple):
    """One star's drawing inputs, all read out of the sources rather than restated here:
    the size band src/render/starfield.c can report, the disc table's bounds and row height
    as rom/main.c names them, the surface draw_stars clamps onto, the last column/row the
    projection reports visible, and the strip table itself."""

    size_min: float
    size_max: float
    max_x: float
    max_y: float
    disc_min: float
    row_height: float
    diameter_min: int
    diameter_max: int
    screen_width: float
    screen_height: float
    table: dict[int, tuple[int, int, list[int]]]


def _star_geometry() -> _StarGeometry:
    """The numbers the replay below is built from.  Reading them here, once, is what lets
    the two star-geometry gates hold the same ROM geometry instead of two hand-written
    copies of it that can drift apart from each other and from rom/main.c."""
    starfield = STARFIELD_C.read_text(encoding="utf-8")
    return _StarGeometry(
        size_min=_define_number(starfield, "STARFIELD_SIZE_MIN", STARFIELD_C),
        size_max=_define_number(starfield, "STARFIELD_SIZE_MAX", STARFIELD_C),
        max_x=_define_number(starfield, "STARFIELD_SCREEN_MAX_X", STARFIELD_C),
        max_y=_define_number(starfield, "STARFIELD_SCREEN_MAX_Y", STARFIELD_C),
        disc_min=_define_number(_MAIN_C, "STARS_DISC_MIN_SIZE", ROM_MAIN),
        row_height=_define_number(_MAIN_C, "STARS_DISC_ROW_HEIGHT", ROM_MAIN),
        diameter_min=int(_define_number(_MAIN_C, "STARS_DISC_DIAMETER_MIN", ROM_MAIN)),
        diameter_max=int(_define_number(_MAIN_C, "STARS_DISC_DIAMETER_MAX", ROM_MAIN)),
        screen_width=_define_number(_MAIN_C, "STARS_SCREEN_WIDTH", ROM_MAIN),
        screen_height=_define_number(_MAIN_C, "STARS_SCREEN_HEIGHT", ROM_MAIN),
        table={entry[0]: entry for entry in _disc_strip_table()},
    )


def _draw_stars_single_branch() -> str:
    """The branch of draw_stars a star the disc lookup hands no entry takes: its one
    clamped rectangle.  Scoping the small-star clamp assertions to that branch is what
    keeps them honest now that the body has a second primitive queue."""
    body = _draw_stars_body()
    match = re.search(r"disc\s*==\s*NULL", body)
    assert match is not None, (
        "rom/main.c's draw_stars has no disc == NULL branch, so the star at or under "
        "STARS_DISC_MIN_SIZE no longer has its single-rectangle path"
    )
    return _brace_block(body, body.index("{", match.start()))


def _star_disc(geometry: _StarGeometry, size: float) -> tuple[int, int, list[int]]:
    """The disc entry a star of this size gets, i.e. the one row of g_star_disc_geometry
    whose rows draw_stars queues as strips for it."""
    return geometry.table[_disc_diameter_of(size, geometry.diameter_min, geometry.diameter_max)]


def _star_primitives(geometry: _StarGeometry, x: float, y: float,
                     size: float) -> list[tuple[float, float, float, float]]:
    """The primitives draw_stars queues for a visible star at (x, y) of this size, replayed
    from the ROM's own two paths: x0..x0+size with the far edge capped at the surface for a
    star of STARS_DISC_MIN_SIZE or under, and one inset strip per row of the disc entry
    whose diameter box is clamped onto the surface by moving it in for a bigger one."""
    if size <= geometry.disc_min:
        return [(x, y, min(x + size, geometry.screen_width),
                 min(y + size, geometry.screen_height))]

    diameter, row_count, widths = _star_disc(geometry, size)
    left = x - diameter / 2.0
    top = y - diameter / 2.0
    if left + diameter > geometry.screen_width:
        left = geometry.screen_width - diameter
    left = max(left, 0.0)
    if top + diameter > geometry.screen_height:
        top = geometry.screen_height - diameter
    top = max(top, 0.0)

    strips = []
    for row in range(row_count):
        inset = (diameter - widths[row]) * 0.5
        strip_x = left + inset
        strip_y = top + row * geometry.row_height
        strips.append((strip_x, strip_y, strip_x + widths[row], strip_y + geometry.row_height))
    return strips


def _star_surface_samples(geometry: _StarGeometry) -> list[tuple[float, float]]:
    """Positions a visible star can be reported at: a grid over the field the projection
    reports visible, plus a walk along each of its four edges, which is where a star's dot
    hangs off the surface and the clamps are the only thing keeping a strip whole."""
    positions = [(x, y) for x in range(0, int(geometry.max_x) + 1, 7)
                 for y in range(0, int(geometry.max_y) + 1, 7)]
    positions += [(x, 0.0) for x in range(int(geometry.max_x) + 1)]
    positions += [(x, geometry.max_y) for x in range(int(geometry.max_x) + 1)]
    positions += [(0.0, y) for y in range(int(geometry.max_y) + 1)]
    positions += [(geometry.max_x, y) for y in range(int(geometry.max_y) + 1)]
    return positions


def _star_size_band(geometry: _StarGeometry, steps: int = 40) -> list[float]:
    """The whole size band starfield.c states, sampled from STARFIELD_SIZE_MIN to
    STARFIELD_SIZE_MAX inclusive, so both paths of draw_stars are replayed over it."""
    return [geometry.size_min + (geometry.size_max - geometry.size_min) * step / steps
            for step in range(steps + 1)]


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


def test_each_frame_reestablishes_fill_mode_before_the_star_primitives() -> None:
    """rdpq_text_printf draws through its own render pass, so the frame that ran it
    does not leave fill mode and a star colour set up for the next one: the settled
    frame runs the N64P-7 input branches and recompute stages -- the Start, Z and A
    pressed-edge branches, the mode-guarded clock poll, the dirty-flag recompute chain
    and the view cache     refresh -- and then re-attaches, enters standard mode for the
    constellation lines and the horizon stage, re-enters fill mode, draws the stars,
    marks the bodies, prints the labels and the compass labels, writes the
    time-source readout and hands the
    surface over -- in that order, every frame, with each star's fill colour set once,
    inside the per-star loop and before any primitive of that star is queued, so a
    disc's rows all carry its own tint and its neighbour keeps its own.  The branches
    and stages come ahead of the drawing they feed: the poll and the dirty flag run
    before the frame's projection, and the recompute gate's cache invalidation is what
    the refresh acts on (docs/specs/N64P-7-prd.yaml EPIC-4).  The lines come before the
    stars so the stars overwrite the crossings (docs/specs/N64P-5-prd.yaml's US-4
    ordering), the horizon stage follows the lines and precedes fill mode so its ground
    fill covers the frame area below the cached line before the line quad is queued
    over it and no star is ever covered by the ground (docs/specs/N64P-11-prd.yaml
    EPIC-1), the body markers come after the stars and before the readout so the
    text is never covered by a marker (docs/specs/N64P-6-prd.yaml's US-2 decision),
    and the labels come after the bodies and before the readout so the readout wins
    any residual collision with a label (the same spec's US-6 decision); the compass
    labels of docs/specs/N64P-11-prd.yaml EPIC-2 print beside them -- after the
    label stage and before the readouts -- under the same rule."""
    loop = _frame_loop()
    positions = []
    for token in ("if (pressed.start)", "if (pressed.z)", "if (pressed.a)",
                  "if (g_ui_mode != UI_MODE_SET_TIME) {\n            sky_clock_poll();",
                  "if (g_sky_dirty)", "sky_recompute_chain();", "view_cache_refresh();",
                  "rdpq_attach(surface, NULL)", "rdpq_set_mode_standard", "draw_constellations()",
                  "draw_horizon()", "rdpq_set_mode_fill", "draw_stars()", "draw_bodies()",
                  "draw_labels()", "draw_compass_labels()", "rdpq_text_printf",
                  "rdpq_detach_show"):
        assert token in loop, f"the frame loop never reaches {token}"
        positions.append(loop.index(token))
    assert positions == sorted(positions), (
        "the frame loop does not run the Start, Z and A pressed-edge branches, the "
        "mode-guarded clock poll, the dirty-flag recompute chain and the view cache "
        "refresh, then attach, enter standard mode, draw the constellation lines, draw "
        "the horizon, enter fill mode, draw the stars, mark the bodies, print the "
        "labels and the compass labels, write the time-source readout and show the "
        f"surface in that order: {positions}"
    )

    body = _draw_stars_body()
    star_loop = re.search(r"for\s*\(\s*int i = 0;\s*i < g_sky_star_count;\s*i\+\+\s*\)", body)
    assert star_loop is not None, (
        "draw_stars has no per-star loop over g_sky_star_count for a colour to belong to"
    )
    assert len(re.findall(r"rdpq_set_fill_color\s*\(", body)) == 1, (
        "rom/main.c sets the fill colour more than once in the star stage, so the colour "
        "is not the one per drawn star this contract has"
    )
    assert body.index("continue;") < body.index("rdpq_set_fill_color") < (
        body.index("rdpq_fill_rectangle")
    ), (
        "rom/main.c sets the fill colour before the visibility skip or after the star "
        "primitives, so every star is filled with the colour the previous one asked for"
    )
    fill_colour = body.index("rdpq_set_fill_color")
    primitives = body.index("rdpq_fill_rectangle")
    assert star_loop.start() < fill_colour < primitives, (
        f"rom/main.c sets the fill colour at offset {fill_colour}, outside the span of the "
        f"per-star loop (opened at {star_loop.start()}) that ends before its first "
        f"primitive at {primitives}, i.e. the colour is not one per drawn star"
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


@pytest.mark.skipif(not RDPQ_FONT_HEADER.is_file(), reason=f"{RDPQ_FONT_HEADER} is not installed")
def test_the_panel_font_loads_into_its_own_slot_or_stops_the_rom_by_name() -> None:
    """docs/specs/N64P-11-prd.yaml EPIC-3's font loading contract over the boot
    sequence: the glyph-limited DejaVu Sans Mono is loaded with rdpq_font_load off
    the "rom:/DejaVuSansMono.font64" path rdpq_text.h documents and registered in
    STARS_PANEL_FONT_ID 2, beside -- never in place of -- the debug font's
    STARS_FONT_ID 1 slot the test above pins, and a load that returns NULL stops
    the ROM through fail()'s named-message stop before anything is registered or
    drawn with the font: no silent fallback to FONT_BUILTIN_DEBUG_MONO, because
    the readout box and the title-safe bounds are derived from this font's own
    metrics and a fallback would draw text at a size those bounds were not sized
    for.  The load sits behind the dfs_init call that mounts the "rom:/" prefix
    the path resolves through, so it can only run once the filesystem is there.
    Right after the load, the font's glyph advance and height are read once
    through rdpq_font_get_glyph_metrics -- the header's metrics entry point -- into
    two file-scope statics, so the bounds the later steps derive are the real
    font's rather than the 6 x 8 debug-font constants, and the read stays at boot:
    the frame loop re-reads neither the font nor its metrics."""
    header = RDPQ_FONT_HEADER.read_text(encoding="utf-8")
    assert re.search(r"rdpq_font_t\s*\*\s*rdpq_font_load\s*\(\s*const\s+char\s*\*", header), (
        f"{RDPQ_FONT_HEADER} does not declare rdpq_font_load"
    )
    assert re.search(
        r"bool\s+rdpq_font_get_glyph_metrics\s*\(\s*const\s+rdpq_font_t\s*\*\s*\w+\s*,"
        r"\s*uint32_t\s+\w+\s*,\s*rdpq_font_gmetrics_t\s*\*\s*\w+\s*\)",
        header,
    ), f"{RDPQ_FONT_HEADER} does not declare rdpq_font_get_glyph_metrics"
    assert re.search(r"float\s+xadvance\s*;", header), (
        f"{RDPQ_FONT_HEADER}'s glyph metrics carry no float advance to read"
    )
    assert re.search(r"int8_t\s+y0\s*;", header) and re.search(r"int8_t\s+y1\s*;", header), (
        f"{RDPQ_FONT_HEADER}'s glyph metrics carry no bounding-box rows to read a "
        "height from"
    )

    assert _define_number(_MAIN_C, "STARS_PANEL_FONT_ID", ROM_MAIN) == 2, (
        "rom/main.c does not name the panel font's slot as 2, the slot "
        "docs/specs/N64P-11-prd.yaml EPIC-3's font loading contract names"
    )
    assert _define_number(_MAIN_C, "STARS_FONT_ID", ROM_MAIN) == 1, (
        "rom/main.c moved the debug font's slot off 1, the value "
        "FONT_BUILTIN_DEBUG_MONO names, so the set-time and tonight layouts the "
        "earlier tickets pinned would draw with another font"
    )

    code = _strip_c_comments(_MAIN_C)
    assert re.search(r"^static float g_panel_glyph_advance_px;", code, re.M), (
        "rom/main.c keeps no file-scope static for the panel font's glyph advance"
    )
    assert re.search(r"^static float g_panel_glyph_height_px;", code, re.M), (
        "rom/main.c keeps no file-scope static for the panel font's glyph height"
    )

    body = _strip_c_comments(_main_body())
    load_matches = list(re.finditer(r"rdpq_font_load\s*\(\s*\"([^\"]+)\"\s*\)", body))
    assert [match.group(1) for match in load_matches] == ["rom:/DejaVuSansMono.font64"], (
        f"rom/main.c's main() loads {[match.group(1) for match in load_matches]} with "
        "rdpq_font_load, not exactly the one panel font path: a second load or "
        "another path is a font the boot sequence never registered, and the debug "
        "font's own load goes through rdpq_font_load_builtin, not through this one"
    )
    load_at = load_matches[0].start()
    assert body.index("dfs_init") < load_at, (
        "rom/main.c loads the panel font before the dfs_init call that mounts it: "
        "the \"rom:/\" prefix the path resolves through is attached by dfs_init "
        "(/opt/libdragon-src/src/dragonfs.c), so a load ahead of the mount cannot "
        "find the file and the ROM asserts at boot instead of drawing"
    )
    null_check = re.search(
        r"if\s*\(\s*(\w+)\s*==\s*NULL\s*\)\s*\{\s*fail\s*\(\s*\"[^\"]+\"\s*,\s*\"[^\"]+\"\s*\)\s*;\s*\}",
        body[load_at:],
    )
    assert null_check is not None, (
        "rom/main.c does not check the panel font load against NULL and stop through "
        "fail() with a named headline and detail, so a missing or unreadable "
        "DejaVuSansMono.font64 would register NULL and draw nothing"
    )
    register = re.search(
        rf"rdpq_text_register_font\s*\(\s*STARS_PANEL_FONT_ID\s*,\s*{null_check.group(1)}\s*\)\s*;",
        body,
    )
    assert register is not None, (
        "rom/main.c does not register the loaded panel font in the STARS_PANEL_FONT_ID "
        "slot, so the panel's text asks for a font no boot sequence filled"
    )
    assert load_at < load_at + null_check.start() < register.start(), (
        "rom/main.c does not load, then NULL-check, then register the panel font in "
        "that order, so a NULL could be registered or drawn before the stop"
    )
    assert len(re.findall(r"rdpq_font_load_builtin\s*\(", body)) == 1, (
        "rom/main.c loads more than one builtin font, so the debug font is no longer "
        "the only fallback-shaped load and the panel slot's NULL stop is no longer "
        "the only stop a failed panel load meets"
    )

    metrics = re.search(
        r"rdpq_font_get_glyph_metrics\s*\(\s*(\w+)\s*,\s*('(?:[^'\\]|\\.)'|[0-9]+)\s*,"
        r"\s*&(\w+)\s*\)",
        body,
    )
    assert metrics is not None, (
        "rom/main.c never reads the panel font's glyph metrics through "
        "rdpq_font_get_glyph_metrics, so the readout box and the title-safe bounds "
        "the later steps derive would fall back to the 6 x 8 debug-font constants"
    )
    assert metrics.group(1) == null_check.group(1), (
        "rom/main.c reads the metrics of a font other than the one it NULL-checked "
        "and registered"
    )
    assert body.index("rdpq_font_get_glyph_metrics") > register.start(), (
        "rom/main.c reads the panel font's metrics before registering it, so the "
        "read is not the right-after-the-load read the contract names"
    )
    assert re.search(
        rf"{metrics.group(3)}\.xadvance", body
    ), "rom/main.c does not take the glyph advance out of the metrics it read"
    assert re.search(
        rf"{metrics.group(3)}\.y1\s*-\s*{metrics.group(3)}\.y0", body
    ), "rom/main.c does not take the glyph height out of the metrics' bounding box"
    assert re.search(r"g_panel_glyph_advance_px\s*=\s*", body), (
        "rom/main.c does not store the advance it read into the file-scope static"
    )
    assert re.search(r"g_panel_glyph_height_px\s*=\s*", body), (
        "rom/main.c does not store the height it read into the file-scope static"
    )

    loop = _frame_loop()
    for call in ("rdpq_font_load", "rdpq_font_get_glyph_metrics", "rdpq_text_register_font"):
        assert call not in loop, (
            f"rom/main.c's frame loop reaches {call}: the font and its metrics are "
            "read once at boot, and a per-frame read is the work the contract "
            "rules out"
        )
    loop_start = body.index("while (1) {")
    assert body.index("rdpq_font_get_glyph_metrics") < loop_start, (
        "rom/main.c reads the panel font's metrics inside or after the frame loop "
        "rather than once at boot"
    )


@pytest.mark.skipif(not RDPQ_RECT_HEADER.is_file(), reason=f"{RDPQ_RECT_HEADER} is not installed")
def test_no_star_primitive_is_thinner_than_the_pixel_the_rdp_would_drop() -> None:
    """rdpq_fill_rectangle takes float coordinates, scales them by four into the int32
    subpixel coordinates of the RDP's FILL_RECTANGLE command, and returns without drawing
    when the result is under four subpixels (one pixel) wide or tall -- a star primitive
    that thin simply does not appear, which is the failure mode the black-screen diagnosis
    had to rule the star geometry in or out over.

    This is that guarantee over the geometry draw_stars has now: the one clamped rectangle
    of a star at or under STARS_DISC_MIN_SIZE, and the one-strip-per-row stack a bigger star
    queues instead.  A big star is held to drawing *multiple* primitives -- the row count of
    the disc entry its size looks up, and more than one of them -- because a disc that came
    down to a single fill is the square this ticket replaces, and every primitive of either
    shape is replayed over the positions and sizes the render layer can report, so a strip a
    clamp cut below a pixel, a row width typed 0, a diameter box that walks off the surface
    or a queue that drops a row all fail here.

    The clamps are pinned against the branch each of them belongs to, not against the body as
    a whole: since the disc path was added, a body-wide search for `x1 = x0 + size` or for one
    `rdpq_fill_rectangle(x0, y0, x1, y1)` is satisfied by the other path's statements.  The
    visible-skip the guarantee is computed over is pinned with them, and the replay is the
    ROM's own geometry because every number in it is read out of rom/main.c and
    src/render/starfield.c rather than restated here."""
    header = RDPQ_RECT_HEADER.read_text(encoding="utf-8")
    assert re.search(r"#define\s+rdpq_fill_rectangle\s*\(x0,\s*y0,\s*x1,\s*y1\)", header), (
        f"{RDPQ_RECT_HEADER} no longer defines rdpq_fill_rectangle over four coordinates"
    )
    assert "exclusive bottom-right bounds" in header, (
        f"{RDPQ_RECT_HEADER} no longer documents the exclusive bottom-right bounds the "
        "x1 = x0 + size shape of draw_stars is written from"
    )
    subpixels, thin = _rdpq_subpixel_drop_rule()

    body = _draw_stars_body()
    assert re.search(r"if\s*\(\s*!screen\.visible\s*\)\s*\{\s*continue;", body), (
        "draw_stars draws stars starfield_project did not report visible, so their origins "
        "are outside the range this guarantee is computed over"
    )

    single = _draw_stars_single_branch()
    assert re.search(r"\bx1\s*=\s*x0\s*\+\s*size;", single), (
        "rom/main.c no longer builds the small star's far edge as x0 + size"
    )
    assert re.search(r"\by1\s*=\s*y0\s*\+\s*size;", single), (
        "rom/main.c no longer builds the small star's far edge as y0 + size"
    )
    assert re.search(
        r"if\s*\(\s*x1\s*>\s*\(float\)STARS_SCREEN_WIDTH\s*\)\s*\{\s*"
        r"x1\s*=\s*\(float\)STARS_SCREEN_WIDTH;",
        single,
    ), "rom/main.c no longer clamps the small star's right edge to STARS_SCREEN_WIDTH"
    assert re.search(
        r"if\s*\(\s*y1\s*>\s*\(float\)STARS_SCREEN_HEIGHT\s*\)\s*\{\s*"
        r"y1\s*=\s*\(float\)STARS_SCREEN_HEIGHT;",
        single,
    ), "rom/main.c no longer clamps the small star's bottom edge to STARS_SCREEN_HEIGHT"
    assert re.search(r"rdpq_fill_rectangle\s*\(\s*x0,\s*y0,\s*x1,\s*y1\s*\)\s*;", single), (
        "rom/main.c does not hand the small star's clamped corners to rdpq_fill_rectangle"
    )

    for pattern, missing in (
        (r"if\s*\(\s*disc_x\s*\+\s*\(float\)disc->diameter\s*>\s*\(float\)STARS_SCREEN_WIDTH"
         r"\s*\)\s*\{\s*disc_x\s*=\s*\(float\)STARS_SCREEN_WIDTH\s*-\s*\(float\)disc->diameter;",
         "the disc's right edge is not capped at STARS_SCREEN_WIDTH by moving the box in"),
        (r"if\s*\(\s*disc_y\s*\+\s*\(float\)disc->diameter\s*>\s*\(float\)STARS_SCREEN_HEIGHT"
         r"\s*\)\s*\{\s*disc_y\s*=\s*\(float\)STARS_SCREEN_HEIGHT\s*-\s*\(float\)disc->diameter;",
         "the disc's bottom edge is not capped at STARS_SCREEN_HEIGHT by moving the box in"),
        (r"if\s*\(\s*disc_x\s*<\s*0\.0f\s*\)\s*\{\s*disc_x\s*=\s*0\.0f;",
         "the disc's left edge is not floored at 0, although a centred box starts left of "
         "the cached position"),
        (r"if\s*\(\s*disc_y\s*<\s*0\.0f\s*\)\s*\{\s*disc_y\s*=\s*0\.0f;",
         "the disc's top edge is not floored at 0, although a centred box starts above the "
         "cached position"),
    ):
        assert re.search(pattern, body), f"rom/main.c's draw_stars: {missing}"

    fills = len(re.findall(r"rdpq_fill_rectangle\s*\(", body))
    assert fills == 2, (
        f"draw_stars queues {fills} rdpq_fill_rectangle calls; the shapes this contract has "
        "are one fill for a star at or under STARS_DISC_MIN_SIZE and one fill per row of a "
        "bigger star's disc entry, which is two call sites"
    )
    assert re.search(r"for\s*\(\s*int row = 0;\s*row < disc->row_count;\s*row\+\+\s*\)", body), (
        "draw_stars does not queue one fill per row of the disc entry, so a big star is not "
        "the multiple primitives this contract is about"
    )

    geometry = _star_geometry()
    assert geometry.size_min >= 1.0, (
        f"src/render/starfield.c sizes a star no larger than {geometry.size_min} px at the "
        "dimmest magnitude, which is under the one pixel rdpq_fill_rectangle draws at all"
    )
    assert geometry.screen_width >= geometry.max_x + geometry.size_min, (
        f"a star at the last visible column {geometry.max_x} with the smallest size "
        f"{geometry.size_min} would be clamped from {geometry.max_x + geometry.size_min} to "
        f"the {geometry.screen_width} wide screen rom/main.c names, which is less than a "
        "pixel of dot"
    )
    assert geometry.screen_height >= geometry.max_y + geometry.size_min, (
        f"a star at the last visible row {geometry.max_y} with the smallest size "
        f"{geometry.size_min} would be clamped from {geometry.max_y + geometry.size_min} to "
        f"the {geometry.screen_height} tall screen rom/main.c names, which is less than a "
        "pixel of dot"
    )
    assert geometry.screen_width >= geometry.diameter_max and (
        geometry.screen_height >= geometry.diameter_max
    ), (
        f"the screen is {geometry.screen_width} x {geometry.screen_height} while a disc "
        f"reaches diameter {geometry.diameter_max}, so moving a clamped disc inside the "
        "surface is not a bound here"
    )

    rectangles = 0
    discs = 0
    clamped_discs = 0
    for x, y in _star_surface_samples(geometry):
        for size in _star_size_band(geometry):
            queued = _star_primitives(geometry, x, y, size)

            for x0, y0, x1, y1 in queued:
                assert 0.0 <= x0 < x1 <= geometry.screen_width, (
                    f"a star at x={x} of size {size} queues a primitive spanning {x0}..{x1} "
                    f"on a {geometry.screen_width} wide surface"
                )
                assert 0.0 <= y0 < y1 <= geometry.screen_height, (
                    f"a star at y={y} of size {size} queues a primitive spanning {y0}..{y1} "
                    f"on a {geometry.screen_height} tall surface"
                )
                assert (x1 - x0) * subpixels > thin and (y1 - y0) * subpixels > thin, (
                    f"a star at ({x}, {y}) of size {size} queues the "
                    f"{x1 - x0:.3f} x {y1 - y0:.3f} px primitive, which rdpq_rect.h drops at "
                    f"x0+{thin} >= x1"
                )

            if size <= geometry.disc_min:
                rectangles += 1
                assert len(queued) == 1, (
                    f"the one fill a {size} px star draws is {len(queued)} primitives"
                )
                assert queued[0][2] - queued[0][0] <= size + 1e-4, (
                    f"the one fill of a {size} px star is {queued[0][2] - queued[0][0]} px wide"
                )
                continue

            diameter, row_count, widths = _star_disc(geometry, size)
            discs += 1
            assert len(queued) == row_count, (
                f"a star of {size} px queues {len(queued)} primitives for the "
                f"{row_count}-row disc of diameter {diameter}, so a row of the disc is not "
                "queued at all"
            )
            assert row_count > 1, (
                f"the {row_count}-row disc a {size} px star gets is not multiple primitives, "
                "i.e. it is still the single fill the ticket replaces"
            )
            assert min(widths[:row_count]) * subpixels > thin, (
                f"the narrowest strip of the {diameter} px disc a {size} px star gets is "
                f"{min(widths[:row_count])} px, which rdpq_rect.h drops"
            )
            left = x - diameter / 2.0
            top = y - diameter / 2.0
            if left < 0.0 or top < 0.0 or (
                left + diameter > geometry.screen_width
                or top + diameter > geometry.screen_height
            ):
                clamped_discs += 1
                widest = max(rect[2] - rect[0] for rect in queued)
                assert widest == max(widths[:row_count]), (
                    f"the clamped {diameter} px disc of a star at ({x}, {y}) lost width: its "
                    f"widest primitive is {widest} px, not the {max(widths[:row_count])} px "
                    "its table row states, i.e. the box was cut rather than moved in"
                )
                tallest = max(rect[3] - rect[1] for rect in queued)
                assert tallest == geometry.row_height, (
                    f"the clamped {diameter} px disc of a star at ({x}, {y}) has a "
                    f"{tallest} px tall row, which a clamp onto the surface cut below the "
                    "strip rom/main.c queues"
                )

    assert rectangles > 0, "no size starfield.c can report keeps the single-rectangle path"
    assert discs > 0, (
        "no size the render layer can report reaches a disc entry, so the disc path above "
        "replayed over an empty set"
    )
    assert clamped_discs > 0, (
        "no sampled position hangs a disc off the surface, so the disc clamps this guarantee "
        "is about were never replayed"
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
#: stage's ticks fall when the view stops moving.  `added` is the field
#: docs/specs/N64P-8-prd.yaml EPIC-2 / US-2 appends after the N64P-9 fields: the sum
#: of this ticket's four added-work windows, not a window of the frame itself, so it
#: is accumulated from inside the stages that run them rather than assigned once in
#: the frame loop.
STAGE_TIMING_STAGES = ("cpu", "proj", "rdp", "text", "total", "added")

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
               if "STAGE_LOG_CATALOG" in call]
    assert len(startup) == 1, (
        f"rom/main.c logs {len(startup)} startup stage lines before the frame loop; "
        "the sky, bodies and label lines ride on sky_recompute_chain, which main() "
        "calls before the loop"
    )
    assert all(offset < anchor.start() for offset in startup), (
        "a startup stage line is logged after the window is anchored, so it can fall "
        "inside a measurement window and interleave with the measurement lines"
    )
    assert body.index("sky_recompute_chain();") < anchor.start(), (
        "the recompute chain runs after the timing window is anchored, so its "
        "startup stage lines can fall inside a measurement window and interleave "
        "with the measurement lines"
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
        if stage == "added":
            # The added stage is not a window of the frame loop: its four windows
            # are summed into the accumulator from inside the stages that run
            # them, and the loop resets the accumulator once per frame ahead of
            # the first window.  Both halves must be tick-API distances.
            assert re.search(r"g_ticks_added\s*=\s*0\s*;", loop), (
                "the frame loop does not reset the added-work accumulator once "
                "per frame, so the measurement frame would sum the previous "
                "frame's windows into its own"
            )
            assert re.search(
                r"g_ticks_added\s*\+=\s*TICKS_(SINCE|DISTANCE)\s*\(",
                _strip_c_comments(_MAIN_C),
            ), (
                "rom/main.c does not sum the added-work windows into "
                "g_ticks_added as TICKS_SINCE / TICKS_DISTANCE distances"
            )
            continue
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
        "delta_ms=16.674 added_ticks=8901 added_ms=0"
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


def _tint_line_pattern() -> re.Pattern[str]:
    """The tinted-draw-table line as rom/main.c's own debugf literal spells it: the stage
    name read out of STAGE_LOG_TINT and the fields read out of the format string it is
    printed with, so this gate parses the line the ROM prints rather than a shape written
    beside it."""
    name = re.search(r'#define\s+STAGE_LOG_TINT\s+"([^"]+)"', _MAIN_C)
    assert name is not None, "rom/main.c defines no STAGE_LOG_TINT stage name"
    fmt = re.search(r'debugf\s*\(\s*"((?:[^"\\]|\\.)*)"\s*,\s*STAGE_LOG_TINT', _MAIN_C)
    assert fmt is not None, (
        "rom/main.c prints no debugf line carrying STAGE_LOG_TINT with a format literal"
    )

    literal = fmt.group(1).replace("\\n", "")
    name_token = "@STAGE_NAME@"
    number_token = "@NUMBER@"
    shape = literal.replace("%s", name_token).replace("%d", number_token)
    shape = re.escape(shape)
    shape = shape.replace(re.escape(name_token), re.escape(name.group(1)))
    shape = shape.replace(re.escape(number_token), r"(\d+)")
    return re.compile(shape)


@pytest.mark.skipif(not SMOKE_ARES_LOG.is_file(),
                    reason=f"{SMOKE_ARES_LOG} is only written by make smoke")
def test_the_smoke_log_reports_the_tinted_draw_table_as_paired() -> None:
    """The run's own verdict on the finished table: the ROM counted its records and its
    unpaired records and said so on the emulator channel.  The count must be the night the
    ROM drew -- the same above_horizon count the sky stage logged -- and no record of it may
    carry channels further off its own grey than the render layer calls rounding, because a
    repaired tint handed back to the wrong draw record is exactly that.  A log without the
    catalog line is a run that never reached the ROM's stage log, so it skips rather than
    blaming the ROM."""
    text = SMOKE_ARES_LOG.read_text(encoding="utf-8", errors="replace")
    if "stage: catalog loaded" not in text:
        pytest.skip(f"{SMOKE_ARES_LOG} carries no ROM stage log line to judge")

    pattern = _tint_line_pattern()
    found = [pattern.search(line) for line in text.splitlines()]
    found = [match for match in found if match is not None]
    assert found, (
        f"make smoke logged no tinted-draw-table line in the shape {pattern.pattern!r} to "
        f"{SMOKE_ARES_LOG}"
    )
    assert len(found) == 1, (
        f"the ROM logged the tint line {len(found)} times: the pairing check belongs to "
        "startup, so it runs once per run and not once per frame"
    )

    records = int(found[0].group(1))
    violations = int(found[0].group(2))
    assert records > 0, f"the ROM tinted {records} draw records: nothing was drawn"
    assert violations == 0, (
        f"the ROM's own pairing check found {violations} of {records} draw records whose "
        f"channels sit further off their own grey than {SMOKE_ARES_LOG} can explain away"
    )

    sky = re.search(r"stage: sky precomputed: above_horizon=(\d+) of", text)
    assert sky is not None, f"{SMOKE_ARES_LOG} logged no above-horizon count to compare with"
    assert records == int(sky.group(1)), (
        f"the ROM tinted {records} records but kept {int(sky.group(1))} stars above the "
        "horizon: the table the frame draws from and the table the tint filled are not the "
        "same records"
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
    0.0f and leaves both look-direction fields of g_view bit-identical, so the frame
    reuses the cache; a stick outside it, a wrap of azimuth past 360 and a clamp at 0
    or 90 each rewrite at least one field, so those frames rebuild.  The stamp also
    carries the field of view (docs/specs/N64P-12-prd.yaml EPIC-2): a real C-left/
    C-right rung step rewrites g_view.fov_degrees from the ladder table -- a value
    always bit-identical to the rung it steps to -- so the third comparison fails and
    the one rebuild re-projects every cached table through the single stamp, while a
    press at either end of the ladder leaves the field, and the stamp, untouched.  A
    reading of the stick delta instead would reuse the cache for a frame the clamp
    rewrote and rebuild it for a look direction the cache already held.
    """
    body = _view_cache_body()

    assert re.search(r"static\s+void\s+view_cache_refresh\s*\(\s*void\s*\)", _MAIN_C), (
        "view_cache_refresh takes a parameter, so the frame's cache decision is made from "
        "something other than the view and the stamp"
    )
    assert re.search(
        r"if\s*\(\s*g_view_cache_valid\s*&&\s*g_view\.azimuth_degrees\s*==\s*"
        r"g_view_stamp\.azimuth_degrees\s*&&\s*g_view\.altitude_degrees\s*==\s*"
        r"g_view_stamp\.altitude_degrees\s*&&\s*g_view\.fov_degrees\s*==\s*"
        r"g_view_stamp\.fov_degrees\s*\)\s*\{\s*return;\s*\}",
        body,
    ), (
        "the cache decision is not exact equality against all three fields of the stamped "
        "view -- the look direction and the field of view -- guarded by the validity flag"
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
    assert loop.index("proj_tick = TICKS_READ();") < loop.index("rdpq_attach(surface, NULL)"), (
        "the projection stage is measured after the frame was attached to the surface, so "
        "it includes the drawing it is meant to be timed against"
    )
    for order in ("rdpq_attach(surface, NULL)", "rdpq_set_mode_standard", "draw_constellations()",
                  "draw_horizon();", "rdpq_set_mode_fill", "draw_stars();", "draw_bodies();",
                  "rdpq_text_printf", "rdpq_detach_show"):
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

    code = _strip_c_comments(_MAIN_C)
    chain = _function_body("sky_recompute_chain")
    assert code.count("constellation_precompute();") == 1, (
        "the whole program does not run constellation_precompute() exactly once"
    )
    assert chain.count("constellation_precompute();") == 1, (
        "the one constellation_precompute() call is not inside sky_recompute_chain"
    )
    assert chain.index("sky_precompute();") < chain.index("constellation_precompute();"), (
        "the endpoints are precessed before sky_precompute built the instant they precess to"
    )
    assert code.index("static void sky_recompute_chain(void)") < code.index("while (1) {"), (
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
# The label anchors (docs/specs/N64P-6-prd.yaml EPIC-3 / US-6): the three startup
# anchor tables -- the 25 name-table stars, the committed constellation rows and
# the seven bodies -- filled once at the fixed instant, and projected per frame
# through the same cached view basis the stars use, so a stale view is the only
# frame that does the maths and no frame pays trig per anchor.
#
# What the source can be held to here, because no emulator runs in the host gates:
# * the anchors are static aligned arrays sized to the tables they anchor, so a
#   missing name has no runtime path (the tables are compile-time statics) and no
#   allocation fills them;
# * label_precompute is one startup stage that runs exactly once, after the
#   instant and the body vectors it reads exist, and never inside the frame loop;
# * the per-frame projection is starfield_label_place inside view_cache_refresh,
#   behind the early exit and before the stamp moves -- the one cached-view
#   decision the stars, bodies and segments already share -- and neither the
#   frame loop nor a draw stage reaches the anchor or placement entry points.
# ---------------------------------------------------------------------------

#: The three (anchor array, screen array, table count) triples the label stage
#: owns, in the order label_precompute fills them: the star anchors of the
#: committed 25-row name table, the constellation anchors of the committed
#: full-name table, and the seven body anchors copied from the stored body
#: unit vectors.
_LABEL_ANCHOR_TABLES = (
    ("g_star_label_anchor", "g_star_label_screen", "STARFIELD_STAR_NAME_COUNT"),
    ("g_constellation_label_anchor", "g_constellation_label_screen",
     "STARFIELD_CONSTELLATION_NAME_COUNT"),
    ("g_body_label_anchor", "g_body_label_screen", "BODY_COUNT"),
)


def _label_table_declarations(name: str, screen: bool) -> re.Match[str] | None:
    """The file-scope declaration of one label table: the anchor arrays are
    star_unit_vector tables and the screen arrays are star_screen tables, both
    aligned, both sized by the table count they anchor."""
    kind = "star_screen" if screen else "star_unit_vector"
    return re.search(
        rf"^static\s+struct\s+{kind}\s+{name}\s*\[\s*([A-Z0-9_]+)\s*\]"
        rf"\s*__attribute__\(\(aligned\(8\)\)\);",
        _MAIN_C,
        re.M,
    )


def test_the_label_anchors_are_precomputed_once_at_startup() -> None:
    """The three anchor tables exist as static startup arrays sized to the tables
    they anchor, filled once by label_precompute at the fixed instant: the
    star and constellation rows precessed through starfield_label_anchor (the
    same chain endpoint_precompute runs for a segment endpoint), the body anchors
    copied from the unit vectors bodies_precompute stored.  The stage runs exactly
    once per run of sky_recompute_chain, after sky_precompute built the instant and
    after bodies_precompute stored the vectors it copies, and the chain is defined
    ahead of the frame loop -- a frame that re-precessed them would pay the same
    precession and horizon conversion 60 times a second for coordinates the night
    never moves."""
    main_at = _MAIN_C.index("int main(void)")

    for anchor, screen, count in _LABEL_ANCHOR_TABLES:
        for table, is_screen in ((anchor, False), (screen, True)):
            declaration = _label_table_declarations(table, is_screen)
            assert declaration is not None, (
                f"rom/main.c keeps no aligned file-scope {table} table sized to "
                f"{count}, so a label has no room for its anchor or placement"
            )
            assert declaration.group(1) == count, (
                f"rom/main.c sizes {table} by {declaration.group(1)}, not the {count} "
                "the table it anchors holds"
            )
            assert declaration.start() < main_at, f"{table} is a local of main()"

    assert re.search(r"static void label_precompute\(void\)", _MAIN_C), (
        "rom/main.c has no void label_precompute() to fill the anchor tables in"
    )
    precompute = _function_body("label_precompute")
    for anchor, _, count in _LABEL_ANCHOR_TABLES:
        assert re.search(rf"for\s*\(\s*int i = 0;\s*i < {count};\s*i\+\+\s*\)", precompute), (
            f"label_precompute does not walk the {count} rows of {anchor}'s table"
        )

    assert precompute.count("starfield_label_anchor(") == 2, (
        f"label_precompute anchors {precompute.count('starfield_label_anchor(')} rows "
        "through starfield_label_anchor: the 25 star-name rows and the 88 "
        "constellation rows are both precessed, the body rows are not"
    )
    for table, anchor in (("starfield_star_names", "g_star_label_anchor"),
                          ("starfield_constellation_names",
                           "g_constellation_label_anchor")):
        assert re.search(
            rf"starfield_label_anchor\(\s*{table}\[i\]\.ra_hours,\s*"
            rf"{table}\[i\]\.dec_degrees,\s*&g_time,\s*&{anchor}\[i\]\s*\)",
            precompute,
        ), (
            f"label_precompute does not precess every row of {table} into the anchor "
            "array of the same index at the fixed instant"
        )
    assert re.search(r"g_body_label_anchor\[i\]\s*=\s*g_bodies\[i\]\.vector;", precompute), (
        "label_precompute does not take the body anchors from the unit vectors "
        "bodies_precompute stored"
    )
    assert re.search(r"\b(sky_precess|sky_altaz_from_equatorial)\s*\(", precompute) is None, (
        "label_precompute precesses or converts to the horizon itself instead of "
        "going through starfield_label_anchor, the one helper the label anchors "
        "are built by"
    )

    chain = _function_body("sky_recompute_chain")
    code = _strip_c_comments(_MAIN_C)
    assert code.count("label_precompute();") == 1, (
        "the whole program does not run label_precompute() exactly once"
    )
    assert chain.count("label_precompute();") == 1, (
        "the one label_precompute() call is not inside sky_recompute_chain"
    )
    assert chain.index("sky_precompute();") < chain.index("label_precompute();"), (
        "the anchors are precomputed before sky_precompute built the instant they "
        "precess to"
    )
    assert chain.index("bodies_precompute();") < chain.index("label_precompute();"), (
        "the body anchors are copied before bodies_precompute stored the vectors "
        "they copy"
    )
    assert code.index("static void sky_recompute_chain(void)") < code.index("while (1) {"), (
        "label_precompute runs inside the frame loop rather than at startup"
    )


def test_the_label_anchors_are_projected_only_in_the_cached_refresh() -> None:
    """The per-frame projection of the anchors is the one cached-view decision
    they share with the stars, the bodies and the segments: each anchor table is
    walked in order, starfield_label_place puts it through the frame's basis into
    the screen slot of the same index, and the whole pass sits behind view_cache_
    refresh's early exit and before the stamp moves -- so a frame whose look
    direction did not move projects no anchor, and a stale view re-projects every
    anchor exactly once.  The frame loop and the draw stages reach neither the
    anchor entry point nor the placement entry point, so no frame pays trig per
    anchor (docs/specs/N64P-6-prd.yaml's performance constraint)."""
    body = _view_cache_body()

    for anchor, screen, count in _LABEL_ANCHOR_TABLES:
        projection = re.search(
            rf"for\s*\(\s*int i = 0;\s*i < {count};\s*i\+\+\s*\)\s*\{{\s*"
            rf"starfield_label_place\(\s*&{anchor}\[i\],\s*&g_basis,\s*"
            rf"&{screen}\[i\]\s*\)\s*;\s*\}}",
            body,
        )
        assert projection is not None, (
            f"view_cache_refresh does not project every {anchor} row through the "
            f"frame's basis into {screen}[i], i.e. the label pass is not the one "
            "cached-view rebuild the stars and the bodies already join"
        )

    assert body.index("return;") < body.index("starfield_label_place"), (
        "the anchor projection is not behind the cache's early exit, so a frame "
        "whose look direction did not move still re-projects the anchors"
    )
    assert body.index("starfield_label_place") < body.index("g_view_stamp = g_view;"), (
        "the stamp is moved before the anchors are re-projected, so a frame can "
        "reuse an anchor cache of a view it did not project"
    )
    assert re.search(r"starfield_build_basis\s*\(\s*&g_view,\s*&g_basis\s*\)\s*;", body), (
        "the anchors are projected before the frame's basis exists"
    )

    for trig in ("sinf", "cosf", "tanf", "atanf", "atan2f"):
        assert re.search(rf"\b{trig}\s*\(", body) is None, (
            f"view_cache_refresh reaches {trig} for the anchors: the per-frame trig "
            "belongs in starfield_build_basis, not in the cached refresh"
        )

    loop = _frame_loop()
    for call in ("starfield_label_anchor", "starfield_label_place", "label_precompute"):
        assert re.search(rf"\b{call}\s*\(", loop) is None, (
            f"the frame loop reaches {call} directly, so the anchors are precessed "
            "or re-projected every frame instead of through the view cache"
        )

    code = _strip_c_comments(_MAIN_C)
    places = len(re.findall(r"\bstarfield_label_place\s*\(", code))
    assert places == 3, (
        f"rom/main.c places anchors at {places} places; the three label loops of "
        "view_cache_refresh are all of them"
    )
    for stage in ("draw_stars", "draw_bodies", "draw_constellations"):
        assert re.search(r"\bstarfield_label_place\s*\(", _function_body(stage)) is None, (
            f"{stage} projects anchors itself, so the projection is inside a draw "
            "stage instead of the cached refresh"
        )


# ---------------------------------------------------------------------------
# The label draw stage (docs/specs/N64P-6-prd.yaml US-6 "Labels drawn with
# rdpq_text_printf, never over the readout"): one rdpq_text_printf per visible
# anchor of the three label tables -- the 25 star proper names, the 88
# constellation full names and the seven body names -- drawn with the font
# STARS_FONT_ID main() registered, at the cached placement of its anchor, and
# skipped wherever the placement or the label's own rectangle says the text
# would land on the frame-time readout.
#
# What the source can be held to here, because no emulator runs in the host
# gates:
# * the stage walks all three tables in order and prints each row's own name
#   through rdpq_text_printf with STARS_FONT_ID -- the one registration the
#   labels draw with, beside the panel font's own STARS_PANEL_FONT_ID slot that
#   no label reaches (docs/specs/N64P-11-prd.yaml EPIC-3's second slot, pinned
#   by the panel-font gate above), and the g_bodies label column is exactly the
#   seven body names, so a label printf exists for each of them;
# * every printf is reached only after the cached placement's visible-flag skip
#   and the label-rectangle skip, the rectangle computed from the character
#   count times the named glyph advance and height constants of
#   src/render/starfield.h against the reserved readout rectangle, so no label
#   text targets the readout.
# ---------------------------------------------------------------------------

#: The three (table count, cached screen table, printed name) triples the label
#: stage walks, in the order label_precompute fills the anchors: the 25 name-table
#: stars, the committed constellation rows and the seven bodies.
_LABEL_DRAW_TABLES = (
    ("STARFIELD_STAR_NAME_COUNT", "g_star_label_screen", "starfield_star_names[i].name"),
    ("STARFIELD_CONSTELLATION_NAME_COUNT", "g_constellation_label_screen",
     "starfield_constellation_names[i].name"),
    ("BODY_COUNT", "g_body_label_screen", "g_bodies[i].label_text"),
)


def _label_loop_bodies(body: str) -> list[str]:
    """The three per-table loops of draw_labels(), comments stripped: the star,
    constellation and body passes, in the order the stage walks them."""
    loops = []
    for count, _screen, _names in _LABEL_DRAW_TABLES:
        match = re.search(rf"for\s*\(\s*int i = 0;\s*i < {count};\s*i\+\+\s*\)\s*\{{", body)
        assert match is not None, (
            f"draw_labels does not walk the {count} rows its {count} names, so those "
            "labels are never drawn"
        )
        loops.append(_brace_block(body, body.index("{", match.start())))
    return loops


def test_draw_labels_walks_every_label_table_through_the_registered_font() -> None:
    """docs/specs/N64P-6-prd.yaml US-6's criteria over the label stage: every label
    of the fixed night -- the 25 star proper names, the 88 constellation full names
    and the seven body names -- is drawn with the font STARS_FONT_ID main()
    registered, through rdpq_text_printf, at the cached placement of its anchor,
    and the file's font registrations are exactly the two slots the boot sequence
    names -- the debug font's STARS_FONT_ID and the panel font's
    STARS_PANEL_FONT_ID -- so no third registration can steal the slot the labels
    draw with.  The three tables
    are walked in order and each row's own name is the text printed, and the
    g_bodies label column is held to exactly the seven body names, so a label
    printf exists for each of Sun, Moon, Mercury, Venus, Mars, Jupiter and Saturn
    as well as for every star and constellation row."""
    body = _function_body("draw_labels")
    loops = _label_loop_bodies(body)

    for (_count, screen, names), loop_body in zip(_LABEL_DRAW_TABLES, loops, strict=True):
        assert re.search(rf"const struct star_screen screen = {screen}\[i\];", loop_body), (
            f"draw_labels does not read the cached placement of {screen}[i], so the "
            "label is not drawn where view_cache_refresh put its anchor"
        )
        assert re.search(
            rf'rdpq_text_printf\(\s*NULL,\s*STARS_FONT_ID,\s*screen\.x,\s*screen\.y,\s*'
            rf'"%s",\s*{re.escape(names)}\s*\)\s*;',
            loop_body,
        ), (
            f"draw_labels does not print {names} through rdpq_text_printf with "
            "STARS_FONT_ID at the cached placement, so the label is not drawn with "
            "the one registered font"
        )

    code = _strip_c_comments(_MAIN_C)
    registrations = re.findall(r"rdpq_text_register_font\s*\(\s*(\w+)\s*,", code)
    assert registrations == ["STARS_FONT_ID", "STARS_PANEL_FONT_ID"], (
        f"rom/main.c registers the fonts {registrations}, not the debug font's "
        "STARS_FONT_ID slot beside the panel font's STARS_PANEL_FONT_ID slot in "
        "that order: the labels are drawn with the STARS_FONT_ID registration the "
        "readout uses, and a third registration or a swapped order is a slot the "
        "label stage does not draw with"
    )

    rows = _BODY_TABLE_ROW.findall(_body_marker_table_block())
    labels = [label for _name, label, _size, _colour in rows]
    assert labels == ["Sun", "Moon", "Mercury", "Venus", "Mars", "Jupiter", "Saturn"], (
        f"rom/main.c's g_bodies label column is {labels}, not the seven body names "
        "the label stage prints, so a body would go unlabelled or be labelled with "
        "another body's name"
    )


def test_no_label_printf_targets_the_reserved_rectangle() -> None:
    """docs/specs/N64P-6-prd.yaml US-6's readout clearance, pinned at source
    level: every rdpq_text_printf of the label stage is reached only after two
    skips -- the cached placement's visible flag (which folds behind the view,
    off-screen and the anchor inside the reserved readout rectangle) and the
    label's own rectangle, computed from the character count times the named
    glyph advance and the named glyph height of src/render/starfield.h and
    checked against the reserved rectangle -- so no label text is ever drawn
    over the frame-time readout."""
    body = _function_body("draw_labels")
    loops = _label_loop_bodies(body)

    for (_count, _screen, _names), loop_body in zip(_LABEL_DRAW_TABLES, loops, strict=True):
        assert re.search(r"if\s*\(\s*!\s*screen\.visible\s*\)\s*\{\s*continue;\s*\}",
                         loop_body), (
            "draw_labels does not skip a label whose cached placement is not "
            "visible, so an off-screen or reserved-rectangle anchor is printed"
        )
        visible_at = loop_body.index("if (!screen.visible)")
        rectangle_at = loop_body.index("label_rectangle_over_readout")
        printf_at = loop_body.index("rdpq_text_printf")
        assert visible_at < rectangle_at < printf_at, (
            "draw_labels prints a label before the visible-flag skip or before the "
            "label-rectangle skip, so a label can be drawn over the frame-time "
            "readout"
        )
        assert loop_body.index("continue;", rectangle_at) < printf_at, (
            "draw_labels does not skip the label when its rectangle reaches into "
            "the reserved readout rectangle"
        )

    code = _strip_c_comments(_MAIN_C)
    helper_at = code.index("static int label_rectangle_over_readout")
    helper = _brace_block(code, code.index("{", helper_at))
    for constant in ("STARFIELD_GLYPH_ADVANCE_PX", "STARFIELD_GLYPH_HEIGHT_PX",
                     "STARFIELD_LABEL_RESERVED_MAX_X", "STARFIELD_LABEL_RESERVED_MAX_Y"):
        assert constant in helper, (
            f"label_rectangle_over_readout does not use {constant}, so the label "
            "rectangle is not the character-count multiplication against the named "
            "reserved-rectangle bounds docs/specs/N64P-6-prd.yaml US-6 names"
        )


def test_label_rectangle_sits_above_the_baseline_it_is_printed_at() -> None:
    """docs/specs/N64P-6-prd.yaml US-6's "no label text lands in the reserved
    rectangle" over the collision helper's geometry: rdpq_text_printf takes
    (x, y) as the text baseline and the built-in font's glyphs carry negative
    yoff, so a label's glyph rectangle is the band STARFIELD_GLYPH_HEIGHT_PX
    *above* the anchor, y - STARFIELD_GLYPH_HEIGHT_PX .. y -- not the band below
    it.  A label anchored just past the reserved rectangle's bottom bound (y in
    [53, 61) at x < 122) therefore reaches into the readout's band with its glyph
    tops even though its anchor is outside the rectangle the placement rule
    skips; the helper has to test that top edge against
    STARFIELD_LABEL_RESERVED_MAX_Y for the skip to catch it."""
    code = _strip_c_comments(_MAIN_C)
    helper_at = code.index("static int label_rectangle_over_readout")
    helper = _brace_block(code, code.index("{", helper_at))

    top = re.search(r"y\s*-\s*STARFIELD_GLYPH_HEIGHT_PX", helper)
    assert top is not None, (
        "label_rectangle_over_readout does not take the glyph rectangle's top off "
        "the baseline y rdpq_text_printf prints at, so the rectangle it tests "
        "sits below the anchor instead of above it"
    )
    assert re.search(r"\btop\s*<\s*STARFIELD_LABEL_RESERVED_MAX_Y\b", helper), (
        "label_rectangle_over_readout does not compare the glyph rectangle's top "
        "edge against the reserved rectangle's bottom bound, so a label whose "
        "glyphs reach into the readout's band is not skipped"
    )
    assert re.search(r"(?<![\w.])y\s*<\s*STARFIELD_LABEL_RESERVED_MAX_Y\b", helper) is None, (
        "label_rectangle_over_readout still compares the baseline y itself against "
        "the reserved rectangle's bottom bound -- the below-the-anchor model that "
        "lets a label anchored at y 53..60 print glyphs over the readout"
    )
    assert re.search(r"\by\s*>\s*0\.0f\b", helper), (
        "label_rectangle_over_readout does not keep the rectangle's far edge clear "
        "of the screen's top bound, so the overlap test is not the general "
        "rectangle one the stage's comment names"
    )


# ---------------------------------------------------------------------------
# The C-up label tiers (docs/specs/N64P-6-prd.yaml EPIC-4 / US-7 "C-up cycles
# all labels, bodies only, none"): a three-state cycle -- every label of the
# night, the seven solar-system bodies with text labels only (the middle tier
# the interview's Q01 answer defines), and none -- advanced by C-up on the same
# pressed edge as the C-down line toggle and read by the label stage alone.
#
# What the source can be held to here, because no emulator runs in the host
# gates:
# * the tier is a file-scope static opening on the all-labels tier, its states
#   named as constants in cycle order with the count the advance wraps at, and
#   no build-time knob initialises it -- the LINES knob belongs to g_lines_on
#   alone;
# * C-up advances exactly one tier per press: the same joypad_get_buttons_
#   pressed snapshot C-down reads (so a held button advances once), a
#   three-state modulo, and the frame loop writes the tier nowhere else;
# * draw_labels() skips its whole pass in the none tier, walks the star and
#   constellation tables in the all-labels tier alone and the body table in
#   both text-printing tiers, and reads no other state -- g_lines_on is not
#   one of them;
# * the two toggles stay independent: draw_constellations() is gated on
#   g_lines_on only, never on the tier, the C-up branch never writes
#   g_lines_on or the view cache, and the markers draw in every tier.
# ---------------------------------------------------------------------------


def _c_up_branch() -> str:
    """The whole ``if (pressed.c_up) { ... }`` branch of the frame loop, comments
    stripped: everything one C-up press does."""
    loop = _frame_loop()
    match = re.search(r"if\s*\(\s*pressed\.c_up\s*\)\s*\{", loop)
    assert match is not None, "the frame loop has no if (pressed.c_up) branch at all"
    return _brace_block(loop, loop.index("{", match.start()))


def _label_tier_constants() -> dict[str, int]:
    """The tier constants rom/main.c names, read out of its own #defines rather
    than restated here: the three states of the C-up cycle and the count the
    advance wraps at."""
    code = _strip_c_comments(_MAIN_C)
    constants: dict[str, int] = {}
    for name in ("LABEL_TIER_ALL", "LABEL_TIER_BODIES", "LABEL_TIER_NONE",
                 "LABEL_TIER_COUNT"):
        match = re.search(rf"#define\s+{name}\s+([0-9]+)\b", code)
        assert match is not None, (
            f"rom/main.c does not define {name} as an integer, so the C-up cycle "
            "has no constant for the gate to read"
        )
        constants[name] = int(match.group(1))
    return constants


def test_the_label_tier_is_a_file_scope_static_that_opens_on_all_labels() -> None:
    """The tier is frame-to-frame state like the C-down flag: a file-scope static
    initialised to the all-labels tier, so the opening view prints every label
    before any button is pressed, and not a local of the frame loop, which would
    be back to its initialiser every frame and make C-up a button that does
    nothing.  Its states are named constants in cycle order -- one press from
    all lands on bodies, one from bodies on none, and none wraps back to all at
    LABEL_TIER_COUNT -- distinct from each other, and no build-time knob
    initialises it: the LINES knob is g_lines_on's alone, and the tier opens the
    same in every build (docs/specs/N64P-6-prd.yaml's "adds no build-time
    knob")."""
    constants = _label_tier_constants()
    states = {constants["LABEL_TIER_ALL"], constants["LABEL_TIER_BODIES"],
              constants["LABEL_TIER_NONE"]}
    assert len(states) == 3, (
        f"the tier constants name {sorted(states)}, not three distinct states, so "
        "the cycle would revisit a tier or skip one"
    )
    assert constants["LABEL_TIER_COUNT"] == len(states), (
        f"LABEL_TIER_COUNT is {constants['LABEL_TIER_COUNT']} over {len(states)} "
        "named states, so the modulo the C-up advance wraps at is not the cycle"
    )
    assert constants["LABEL_TIER_ALL"] + 1 == constants["LABEL_TIER_BODIES"], (
        "one C-up press from the all-labels tier does not land on the bodies-only "
        "tier: the cycle order lives in the constant values the +1 modulo walks"
    )
    assert constants["LABEL_TIER_BODIES"] + 1 == constants["LABEL_TIER_NONE"], (
        "one C-up press from the bodies-only tier does not land on the none tier"
    )
    assert (constants["LABEL_TIER_NONE"] + 1) % constants["LABEL_TIER_COUNT"] == (
        constants["LABEL_TIER_ALL"]
    ), "the none tier does not wrap back to the all-labels tier at LABEL_TIER_COUNT"

    main_at = _MAIN_C.index("int main(void)")
    declaration = re.search(
        r"^static\s+int\s+g_label_tier\s*=\s*LABEL_TIER_ALL\s*;", _MAIN_C, re.M
    )
    assert declaration is not None, (
        "rom/main.c declares no file-scope int g_label_tier initialised to "
        "LABEL_TIER_ALL, so the opening view is not the all-labels one"
    )
    assert declaration.start() < main_at, "g_label_tier is declared inside main()"
    assert re.search(r"\bint\s+g_label_tier\b", _MAIN_C[main_at:]) is None, (
        "g_label_tier is also a local of main(), which resets the tier every frame"
    )
    assert re.search(r"#\s*ifndef\s+LABEL_TIER", _MAIN_C) is None, (
        "rom/main.c carries a #ifndef fallback for a tier constant, i.e. a "
        "build-time knob shapes the tier's opening state"
    )
    makefile = _strip_make_comments(ROM_MAKEFILE.read_text(encoding="utf-8"))
    assert not re.search(r"\bLABEL", makefile), (
        "rom/Makefile defines a label-tier knob; the C-up tier has no build-time "
        "knob and its opening state is the all-labels constant in every build"
    )


def test_c_up_advances_one_tier_per_press_through_the_transition_api() -> None:
    """One press is one tier advance because C-up reads the same transition
    snapshot C-down does: joypad.h's joypad_get_buttons_pressed reports the
    buttons that went from released to pressed since joypad_poll, so a held
    button reports pressed on one frame only -- the edge the C-down toggle is
    built on is the edge this advance shares, with no second read, no held or
    absolute variant and no hand-rolled previous state of its own.  The branch
    is the three-state modulo over the named count and nothing else, and the
    frame loop writes g_label_tier exactly once, so one press cannot advance
    two tiers and a held button cannot walk the cycle."""
    loop = _frame_loop()

    assert re.search(
        r"pressed\s*=\s*joypad_get_buttons_pressed\s*\(\s*JOYPAD_PORT_1\s*\)\s*;", loop
    ), (
        "the frame loop does not read the transition buttons of JOYPAD_PORT_1, so "
        "the C-up advance has no per-frame edge to step on"
    )
    assert loop.index("joypad_get_buttons_pressed") < loop.index("if (pressed.c_up)"), (
        "the C-up branch reads the pressed snapshot before the frame loop took it"
    )
    assert len(re.findall(r"joypad_get_buttons_pressed\s*\(", loop)) == 1, (
        "the frame loop reads the transition buttons more than once per frame: the "
        "C-up advance shares the C-down snapshot instead of taking a read of its own"
    )

    branch = _c_up_branch()
    assert re.fullmatch(
        r"\{\s*if\s*\(\s*g_ui_mode\s*!=\s*UI_MODE_SET_TIME\s*\)\s*\{\s*"
        r"g_label_tier\s*=\s*\(\s*g_label_tier\s*\+\s*1\s*\)\s*%\s*"
        r"LABEL_TIER_COUNT\s*;\s*\}\s*\}",
        branch,
        re.S,
    ), (
        f"the C-up branch is {branch!r} rather than the three-state modulo of "
        "g_label_tier over LABEL_TIER_COUNT inside the set-time guard that keeps "
        "the drawn sky unchanged while the set-time screen is open, so one press "
        "does more or less than advance exactly one tier"
    )
    assert len(re.findall(r"g_label_tier\s*=[^=]", loop)) == 1, (
        "the frame loop writes g_label_tier more than once per frame, so one press "
        "is more than one tier advance"
    )

    code = _strip_c_comments(_MAIN_C)
    assert re.search(r"\bjoypad_get_buttons_held\s*\(", code) is None, (
        "rom/main.c cycles the tier on the held buttons, which a button held "
        "across frames reports every frame -- the repeated advance the acceptance "
        "criteria rule out"
    )
    assert re.search(r"\bjoypad_get_buttons_released\s*\(", code) is None, (
        "rom/main.c cycles the tier on the released buttons instead of the "
        "pressed transition"
    )


def test_draw_labels_walks_each_table_only_as_far_as_the_tier_allows() -> None:
    """docs/specs/N64P-6-prd.yaml EPIC-4's gating over the label stage: the none
    tier returns before any table and skips the whole pass -- the frame is the
    pre-ticket one as far as text goes -- the all-labels tier walks the star and
    constellation tables inside its own gate, and the body table sits outside
    that gate so the bodies-only tier prints the seven body names alone, which
    is what makes that tier add text labels to the markers rather than being a
    second view of the markers.  The stage reads the tier and nothing else:
    g_lines_on is not one of its states, so a constellation name in the
    all-labels tier is drawn whether or not the stick figures are toggled on."""
    body = _function_body("draw_labels")

    none_gate = re.search(
        r"if\s*\(\s*g_label_tier\s*==\s*LABEL_TIER_NONE\s*\)\s*\{\s*return;\s*\}", body
    )
    assert none_gate is not None, (
        "draw_labels does not return before its tables in the none tier, so the "
        "none tier does not skip the whole label pass"
    )
    first_loop = body.index("for (int i = 0;")
    assert body.index("return;") < first_loop, (
        "the none tier's return is not ahead of every label table, so a table is "
        "walked in the tier that hides all label text"
    )

    all_gate = re.search(r"if\s*\(\s*g_label_tier\s*==\s*LABEL_TIER_ALL\s*\)\s*\{", body)
    assert all_gate is not None, (
        "draw_labels has no all-labels gate, so the star and constellation names "
        "are not held to the one tier that prints them"
    )
    all_block = _brace_block(body, body.index("{", all_gate.start()))
    for count in ("STARFIELD_STAR_NAME_COUNT", "STARFIELD_CONSTELLATION_NAME_COUNT"):
        assert re.search(rf"for\s*\(\s*int i = 0;\s*i < {count};\s*i\+\+\s*\)", all_block), (
            f"the {count} table is not inside the all-labels gate, so a star or "
            "constellation name is printed outside the tier that alone prints it"
        )

    body_loop = re.search(r"for\s*\(\s*int i = 0;\s*i < BODY_COUNT;\s*i\+\+\s*\)", body)
    assert body_loop is not None, "draw_labels does not walk the body table at all"
    assert body_loop.start() > all_gate.start() + len(all_block), (
        "the body label table is inside the all-labels gate, so the bodies-only "
        "tier prints no body names and is not the tier that adds them"
    )

    assert "g_lines_on" not in body, (
        "draw_labels reads g_lines_on, so the stick-figure toggle hides the "
        "constellation names with the lines instead of the names following "
        "g_label_tier only"
    )


def test_the_tier_never_reaches_the_line_stage_and_the_two_toggles_stay_independent() -> None:
    """docs/specs/N64P-6-prd.yaml's Decision from both sides.  The line stage
    stays gated on g_lines_on alone: the gate is the draw_constellations() call
    and nothing about it reads the tier, and draw_constellations() itself never
    does either.  The C-up branch writes the tier and nothing else -- no
    g_lines_on, no view-cache invalidation, no stick -- while the C-down branch
    stays the flip plus the invalidation with no tier in it, and the frame loop
    names the tier only in the advance's two sides, so no drawing decision
    outside the label stage follows the C-up cycle.  The combined state is the
    point: C-down off with C-up anywhere still draws no lines, C-up at none
    still leaves the stick figures and the markers as they were, and neither
    button reaches the other's state."""
    loop = _frame_loop()

    gate = _lines_gate()
    assert re.fullmatch(r"\{\s*draw_constellations\s*\(\s*\)\s*;\s*\}", gate, re.S), (
        f"the g_lines_on branch is {gate!r} rather than the line stage alone, so "
        "the toggle decides something other than the lines"
    )
    assert "g_label_tier" not in gate, (
        "the line-stage gate reads the label tier, so the two toggles are coupled "
        "through the gate docs/specs/N64P-6-prd.yaml keeps independent"
    )
    assert "g_label_tier" not in _function_body("draw_constellations"), (
        "draw_constellations reads the label tier, so the stick figures follow the "
        "C-up cycle instead of the C-down toggle alone"
    )

    c_up = _c_up_branch()
    assert "g_lines_on" not in c_up, (
        f"the C-up branch writes g_lines_on: {c_up!r} -- the tier advance is not "
        "the line toggle"
    )
    assert "g_view_cache_valid" not in c_up, (
        f"the C-up branch invalidates the view cache: {c_up!r} -- only the C-down "
        "toggle's guarded segment projection needs that"
    )
    assert "stick" not in c_up, f"the C-up branch touches the stick pan: {c_up!r}"
    assert "g_label_tier" not in _c_down_branch(), (
        "the C-down branch touches the label tier, so the line toggle is part of "
        "the tier cycle"
    )

    assert "g_label_tier" not in _function_body("draw_bodies"), (
        "draw_bodies reads the label tier, so a tier hides the markers instead of "
        "the label text -- the markers draw in every tier"
    )
    assert len(re.findall(r"\bg_label_tier\b", loop)) == 2, (
        "the frame loop names g_label_tier anywhere but the C-up advance's two "
        "sides, so a frame's drawing or projection reads the tier outside the "
        "label stage"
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
        loop.index("rdpq_attach(surface, NULL)"),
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
        r"\{\s*if\s*\(\s*g_ui_mode\s*!=\s*UI_MODE_SET_TIME\s*\)\s*\{\s*"
        r"g_lines_on\s*=\s*!\s*g_lines_on\s*;\s*g_view_cache_valid\s*=\s*0\s*;\s*\}\s*\}",
        branch,
        re.S,
    ), (
        f"the C-down branch is {branch!r} rather than the flip of g_lines_on plus the view "
        "cache invalidation the guarded segment projection needs, inside the set-time guard "
        "that keeps the drawn sky unchanged while the set-time screen is open, so one press "
        "does more or less than toggle the lines"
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
    positions = [loop.index("rdpq_attach(surface, NULL)"), loop.index("rdpq_set_mode_standard"),
                 gate_at, loop.index("rdpq_set_mode_fill"), loop.index("draw_stars();"),
                 loop.index("rdpq_text_printf"), loop.index("rdpq_detach_show")]
    assert positions == sorted(positions), (
        "the gated line stage is not between the standard mode it needs and the fill mode "
        f"the stars need: {positions}"
    )

    for token in ("view_cache_refresh();", "starfield_apply_view", "rdpq_attach(surface, NULL)",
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


# ---------------------------------------------------------------------------
# The tinted colour the startup draw table carries (docs/specs/N64P-10-prd.yaml
# EPIC-3 and its data_model: "a derived packed RGB triple for each star is added to
# the draw table at startup, computed from bv and grey_level(size), never packed from
# stars.bin").
# ---------------------------------------------------------------------------


def test_the_draw_table_carries_three_packed_channels_per_star() -> None:
    """struct star_draw_data is the only place a frame reads a star's look from, so the
    tint has to live in it as three uint8 channels: the PRD's api_contracts state the
    render layer writes "three uint8 RGB channels", and a channel of another width would
    either be a colour the fill cannot take or a table the frame has to convert."""
    match = re.search(r"struct star_draw_data \{(.*?)\n\};", _MAIN_C, re.S)
    assert match is not None, "rom/main.c declares no struct star_draw_data"
    fields = match.group(1)
    assert re.search(r"uint8_t\s+rgb\s*\[\s*3\s*\]\s*;", fields), (
        "struct star_draw_data carries no uint8 rgb[3]: the tinted channels the draw "
        "stage is meant to fill with are not in the table the frame reads"
    )

    declaration = re.search(
        r"^static struct star_draw_data g_star_draw\[\s*STARS_MAX_RECORDS\s*\]"
        r"\s*__attribute__\(\(aligned\(8\)\)\);",
        _MAIN_C,
        re.M,
    )
    assert declaration is not None, (
        "the draw table with the channels in it is no longer one aligned file-scope table "
        "sized for every catalog record, i.e. no longer a table the frame loop allocates "
        "nothing to fill"
    )


def test_the_tint_comes_from_the_bv_of_the_star_it_tints() -> None:
    """sky_precompute keeps only the stars above the horizon, so the draw index i and the
    catalog index i are not the same star: taking bv from g_stars[i] compiles, fills every
    channel with a number in [0, 255], and gives each drawn star the colour of some other
    catalog record.  The only bv that belongs to a drawn star is the one that travelled with
    it in g_sky_stars."""
    assert re.search(r"struct sky_star \{[^}]*\bfloat bv;", _MAIN_C, re.S), (
        "struct sky_star carries no bv, so the packed colour index of a kept star is not "
        "available where its tint is computed"
    )
    sky = _function_body("sky_precompute")
    assert re.search(r"g_sky_stars\[g_sky_star_count\]\.bv\s*=\s*g_stars\[i\]\.bv;", sky), (
        "sky_precompute does not copy the bv of the catalog record it keeps, so the kept "
        "star's colour is whatever the zeroed table holds"
    )

    body = _function_body("draw_precompute")
    assert re.search(
        r"starfield_bv_to_rgb\s*\(\s*g_sky_stars\[i\]\.bv\s*,\s*\(float\)grey\s*,\s*"
        r"g_star_draw\[i\]\.rgb\s*\)\s*;",
        body,
    ), (
        "draw_precompute does not ask starfield_bv_to_rgb for the channels of this star's "
        "own B-V at this star's own grey, written into this star's own draw record"
    )
    assert re.search(r"g_stars\[i\]\.bv", body) is None, (
        "draw_precompute reads bv out of the catalog table with the draw table's index: "
        "the kept stars are the catalog's above-horizon subset, so that index names a "
        "different star and every tint would land on the wrong dot"
    )


def test_the_luma_order_pass_runs_over_the_tinted_records_once_at_startup() -> None:
    """The cross-colour guard docs/specs/N64P-10-prd.yaml EPIC-3 names only works on an
    array ordered brightest to faintest, and only after every record holds the channels
    starfield_bv_to_rgb wrote: run it before the tint, or on the catalog order the draw
    table is filled in, and the inversions it exists to repair are never seen."""
    precompute = _function_body("draw_precompute")
    order = re.search(r"draw_luma_order\s*\(\s*g_sky_star_count\s*\)\s*;", precompute)
    assert order is not None, (
        "draw_precompute never runs the luma order pass over the draw records, so the "
        "clamped channels starfield_bv_to_rgb left are drawn as they came out"
    )
    assert precompute.index("starfield_bv_to_rgb") < order.start(), (
        "the pass runs before the tints are in the table, so it has nothing to order"
    )

    body = _function_body("draw_luma_order")
    assert re.search(
        r"starfield_luma_order_pass\s*\(\s*\(size_t\)count\s*,\s*g_colour_order\s*\)\s*;",
        body,
    ), (
        "draw_luma_order does not hand the render layer the array it repairs, so the "
        "ordering rule the ROM depends on is a rule rom/main.c invented instead of the one "
        "src/render/starfield.h documents"
    )
    assert re.search(
        r"for\s*\(\s*int bucket = STARS_GREY_BUCKETS - 1;\s*bucket >= 0;\s*bucket--\s*\)",
        body,
    ), (
        "the grey buckets are laid out faintest first, so the array the pass walks runs "
        "the wrong way and its guarantee covers the pairs the draw order does not"
    )
    assert re.search(r"g_colour_order_index\s*\[\s*slot\s*\]\s*=\s*i;", body), (
        "the ordered array does not remember which draw record each slot came from, so the "
        "repaired channels cannot be put back on the star they belong to"
    )
    assert re.search(
        r"g_star_draw\[i\]\.rgb\[0\]\s*=\s*g_colour_order\[slot\]\.rgb\[0\];", body
    ), (
        "draw_luma_order repairs its own copy and leaves the draw table holding the tint "
        "the clamping produced"
    )

    scratch = re.search(
        r"^static struct star_colour_record g_colour_order\[\s*STARS_MAX_RECORDS\s*\]"
        r"\s*__attribute__\(\(aligned\(8\)\)\);",
        _MAIN_C,
        re.M,
    )
    assert scratch is not None, (
        "the array the pass walks is not an aligned file-scope table sized for every "
        "catalog record, i.e. it is a local of the startup pass or too small for the night"
    )


def test_the_write_back_returns_each_repair_to_the_record_it_was_tinted_for() -> None:
    """The pass repairs its own scratch copy, and the write-back is the one step that puts
    the repaired channels back on the stars they belong to: it names the draw record through
    g_colour_order_index, so a slot loop that writes its channels to its own slot instead --
    which compiles, keeps every channel in [0, 255], and leaves the luma pass itself
    satisfied -- hands each star the tint another star's colour index produced at another
    star's grey.  The pairing check of the finished table and this gate are the two ends of
    that: this one says the write-back reads its index, the other says the table it produced
    is paired on the night the ROM actually drew."""
    body = _function_body("draw_luma_order")
    assert re.search(r"int i = g_colour_order_index\[slot\];", body), (
        "the write-back does not name the draw record through the index the scratch array "
        "was built with, so the repaired channels are put back by slot position"
    )
    for channel in range(3):
        assert re.search(
            rf"g_star_draw\[i\]\.rgb\[{channel}\]\s*=\s*g_colour_order\[slot\]\.rgb\[{channel}\];",
            body,
        ), (
            f"channel {channel} of a repaired record is not written back to the draw record "
            "it came from, so that channel is the tint of some other star"
        )
        assert re.search(
            rf"g_star_draw\[slot\]\.rgb\[{channel}\]\s*=\s*g_colour_order", body
        ) is None, (
            f"channel {channel} of a repaired record is written back to its own slot in the "
            "scratch order rather than to the draw record that slot came from"
        )
    assert re.search(r"g_star_draw\[i\]\.(size|grey)\s*=", body) is None, (
        "the write-back rewrites a draw record's size or grey from the scratch array, so the "
        "reordering moves the brightness a star's magnitude gave it instead of its colour"
    )
    assert re.search(
        r"g_colour_order\[slot\]\.grey\s*=\s*\(float\)g_star_draw\[i\]\.grey;", body
    ), (
        "the scratch record is handed a grey derived from its bucket instead of the grey of "
        "the draw record it was copied from, so the pass orders and repairs against a number "
        "the star was not drawn at"
    )



def test_no_frame_tints_a_star_or_reorders_the_table() -> None:
    """docs/specs/N64P-10-prd.yaml's architecture constraint: "draw_stars reads cached
    g_star_screen positions and cached g_star_draw size/grey; it projects nothing and calls
    no starfield entry point per frame.  The colour tint is precomputed into g_star_draw at
    draw_precompute time."  A per-frame tint is the exact cost this ticket's frame-time
    numbers are measured against, and a per-frame reorder is the same cost in another name."""
    for stage in ("draw_stars", "view_cache_refresh"):
        body = _function_body(stage)
        for call in ("starfield_bv_to_rgb", "starfield_luma_order_pass", "draw_luma_order"):
            assert re.search(rf"\b{call}\s*\(", body) is None, (
                f"{stage} reaches {call}, so the colour of a star is derived every frame "
                "instead of read from the startup table"
            )
        assert re.search(r"\bbv\b", body) is None, (
            f"{stage} reads a B-V index, so the packed colour index is still in the frame "
            "loop's way"
        )
        assert "g_colour_order" not in body, (
            f"{stage} touches the startup ordering scratch, i.e. the reorder is per frame"
        )

    loop = _frame_loop()
    for call in ("starfield_bv_to_rgb", "starfield_luma_order_pass", "draw_luma_order"):
        assert re.search(rf"\b{call}\s*\(", loop) is None, (
            f"the frame loop reaches {call} directly, so the tinting or the ordering is "
            "back in the per-frame path"
        )


def test_the_rom_holds_every_cached_tint_against_the_grey_it_was_tinted_from() -> None:
    """The one property of the finished table no host gate can see: the triple sitting in
    g_star_draw[i] is the tint of star i's own colour index at star i's own grey.  The luma
    order pass repairs a copy and hands the repaired channels back through
    g_colour_order_index, and a write-back that names the wrong record compiles, fills
    every channel in [0, 255], and paints a star the colour another star was tinted for --
    which moves a record's luma tens of units off its own grey, far outside the rounding
    band src/render/starfield.h documents.  draw_tint_pairing_violations counts exactly
    those records over the same [0, g_sky_star_count) range the frame reads, and the stage
    line prints the count, so a run says on the emulator's stdout whether its own table is
    paired."""
    assert re.search(r'#define\s+STAGE_LOG_TINT\s+"stage: draw table tinted"', _MAIN_C), (
        "rom/main.c defines no stage name for the tinted draw table, so the count of "
        "unpaired records is reported nowhere a reader of the run can see it"
    )

    code = _strip_c_comments(_MAIN_C)
    start = code.index("static int draw_tint_pairing_violations(")
    body = _brace_block(code, code.index("{", start))
    assert re.search(r"for\s*\(\s*int i = 0;\s*i < g_sky_star_count;\s*i\+\+\s*\)", body), (
        "the pairing check does not walk the same [0, g_sky_star_count) range the draw "
        "stage draws from, so the records the frame reads are not the records checked"
    )
    assert re.search(
        r"starfield_luma\s*\(\s*g_star_draw\[i\]\.rgb\[0\]\s*,\s*g_star_draw\[i\]\.rgb\[1\]\s*,"
        r"\s*g_star_draw\[i\]\.rgb\[2\]\s*\)",
        body,
    ), (
        "the pairing check does not take the luma of this record's own three channels "
        "through the render layer's starfield_luma"
    )
    assert re.search(
        r"luma\s*-\s*\(float\)g_star_draw\[i\]\.grey\s*>\s*STARFIELD_LUMA_ORDER_TOLERANCE",
        body,
    ), (
        "the pairing check does not hold that luma against this record's own grey with the "
        "render layer's own rounding band, so the band it enforces is one rom/main.c made up"
    )
    for weight in ("0.299", "0.587", "0.114"):
        assert weight not in _strip_c_comments(_MAIN_C), (
            f"rom/main.c restates the Rec. 601 weight {weight} instead of asking the render "
            "layer for the luma it tinted with, which is how a check drifts from what it checks"
        )

    precompute = _function_body("draw_precompute")
    assert precompute.index("draw_luma_order") < precompute.index("draw_tint_pairing_violations"), (
        "the pairing check runs before the luma order pass wrote the repaired channels back, "
        "so it checks the tint the clamping left instead of the table the frame draws"
    )
    log = re.search(
        r"debugf\s*\(\s*\"%s: records=%d pairing_violations=%d\\n\"\s*,\s*STAGE_LOG_TINT\s*,"
        r"\s*g_sky_star_count\s*,\s*draw_tint_pairing_violations\(\)\s*\)\s*;",
        precompute,
    )
    assert log is not None, (
        "draw_precompute does not log the records it tinted and the unpaired records it "
        "found, so the check runs and reports nothing"
    )

    for stage in ("draw_stars", "view_cache_refresh"):
        assert "draw_tint_pairing_violations" not in _function_body(stage), (
            f"{stage} runs the pairing check, so the startup check became a per-frame walk "
            "over the whole table"
        )
    assert "draw_tint_pairing_violations" not in _frame_loop(), (
        "the frame loop runs the pairing check, i.e. the table is rechecked every frame"
    )

    stars = _draw_stars_body()
    assert re.search(r"for\s*\(\s*int i = 0;\s*i < g_sky_star_count;\s*i\+\+\s*\)", stars), (
        "draw_stars does not stop at the kept records, so it fills a star from the rgb of a "
        "table slot draw_precompute never tinted"
    )


def _disc_strip_table() -> list[tuple[int, int, list[int]]]:
    """g_star_disc_geometry as rom/main.c writes it: one ``(diameter, row_count, widths)``
    per supported disc diameter, read out of the initialiser rather than restated here."""
    match = re.search(
        r"struct star_disc_geometry g_star_disc_geometry\[\s*STARS_DISC_DIAMETERS\s*\]"
        r"\s*=\s*\{(.*?)\n\};",
        _MAIN_C,
        re.S,
    )
    assert match is not None, (
        "rom/main.c declares no g_star_disc_geometry[STARS_DISC_DIAMETERS] strip table"
    )

    entries = re.findall(
        r"\{\s*([0-9]+)\s*,\s*([0-9]+)\s*,\s*\{([^}]*)\}\s*\}",
        match.group(1),
    )
    assert entries, f"rom/main.c's disc strip table holds no entry: {match.group(1)!r}"

    return [
        (int(diameter), int(row_count), [int(w) for w in widths.split(",") if w.strip()])
        for diameter, row_count, widths in entries
    ]


def _circle_chord_rows(diameter: int) -> list[int]:
    """The widths a disc of this diameter has when every row is the chord of the circle of
    that diameter measured at the row's centre -- the scanline raster a circle is, generated
    here rather than remembered, which is what the table's numbers are written from."""
    radius = diameter / 2.0
    return [
        sum(1 for column in range(diameter)
            if (column + 0.5 - radius) ** 2 + (row + 0.5 - radius) ** 2 <= radius ** 2)
        for row in range(diameter)
    ]


def _disc_diameter_of(size: float, diameter_min: int, diameter_max: int) -> int:
    """The diameter disc_geometry_for_size gives a star of this point size: the size
    rounded up to whole pixels, clamped into the diameters the table has entries for."""
    diameter = int(size)
    if float(diameter) < size:
        diameter += 1
    return max(min(diameter, diameter_max), diameter_min)


@pytest.mark.skipif(not RDPQ_RECT_HEADER.is_file(), reason=f"{RDPQ_RECT_HEADER} is not installed")
def test_the_disc_strip_table_is_a_round_dot_no_row_of_which_the_rdp_drops() -> None:
    """docs/specs/N64P-10-prd.yaml US-2's geometry, pinned at source level before draw_stars
    queues a single strip of it: a per-size table of stacked strips, one per row, whose
    widths peak at the centre row so the stack reads as a disc, whose every strip is a whole
    pixel wide and tall so the rdpq_rect.h subpixel rule drops none of it, and whose rows add
    up to the disc's height so the disc's width and height meet the star's size.

    The numbers are checked against the circle they are written from (the chord raster
    _circle_chord_rows generates from the circle equation) and against the drop rule read out
    of rdpq_rect.h, not against a second copy of either: a strip typed 0 wide, a table that
    steps wider towards the edge than the middle, a stack one row short of its diameter, and a
    disc entry for a size that is still a single rectangle all fail here."""
    header = RDPQ_RECT_HEADER.read_text(encoding="utf-8")
    scale = re.search(r"__rdpq_fill_rectangle_fx\(\(x0\)\*([0-9]+),\s*\(y0\)\*([0-9]+)", header)
    assert scale is not None and scale.group(1) == scale.group(2), (
        f"{RDPQ_RECT_HEADER} no longer feeds rdpq_fill_rectangle's coordinates to the RDP "
        "times four, so the subpixel arithmetic below is unverified"
    )
    subpixels = int(scale.group(1))
    drop = re.search(r"if\s*\(__UNLIKELY\(\s*x0\+([0-9]+)\s*>=\s*x1", header)
    assert drop is not None, (
        f"{RDPQ_RECT_HEADER} no longer drops a rectangle under {subpixels} subpixels wide or "
        "tall, so this test's rule that no strip is that thin is unverified"
    )
    thin = int(drop.group(1))

    min_size = _define_number(_MAIN_C, "STARS_DISC_MIN_SIZE", ROM_MAIN)
    diameter_min = _define_number(_MAIN_C, "STARS_DISC_DIAMETER_MIN", ROM_MAIN)
    diameter_max = _define_number(_MAIN_C, "STARS_DISC_DIAMETER_MAX", ROM_MAIN)
    row_height = _define_number(_MAIN_C, "STARS_DISC_ROW_HEIGHT", ROM_MAIN)
    max_rows = _define_number(_MAIN_C, "STARS_DISC_MAX_ROWS", ROM_MAIN)
    assert min_size == 2.0, (
        f"rom/main.c turns a star of {min_size} px into a disc; the spec keeps the "
        "single-rectangle path for the stars of about 2 px and under"
    )
    assert row_height == 1.0, (
        f"rom/main.c stacks its disc strips {row_height} px tall, so the 1 px minimum the "
        "RDP's drop rule needs is no longer what a row of the table is"
    )
    assert max_rows >= diameter_max, (
        f"rom/main.c's row_width slots hold {max_rows} widths while the table's largest "
        f"diameter needs {diameter_max} rows, so the widest entry cannot state its rows"
    )

    table = _disc_strip_table()
    assert len(table) == int(diameter_max - diameter_min + 1), (
        f"the strip table has {len(table)} entries for the {int(diameter_max - diameter_min + 1)} "
        f"diameters between STARS_DISC_DIAMETER_MIN {diameter_min:g} and "
        f"STARS_DISC_DIAMETER_MAX {diameter_max:g}"
    )
    assert [entry[0] for entry in table] == list(
        range(int(diameter_min), int(diameter_max) + 1)
    ), f"the strip table is not one entry per supported diameter, in order: {table}"
    assert diameter_min >= min_size + 1.0, (
        f"the table reaches diameter {diameter_min:g}, i.e. a size at or under the "
        f"{min_size} px that keeps the single-rectangle path has a disc entry too"
    )

    starfield = STARFIELD_C.read_text(encoding="utf-8")
    size_max = _define_number(starfield, "STARFIELD_SIZE_MAX", STARFIELD_C)
    assert size_max <= diameter_max, (
        f"src/render/starfield.c sizes a star up to {size_max} px while the table tops out at "
        f"diameter {diameter_max:g}, so the largest star's disc is a clamp rather than a disc"
    )

    for diameter, row_count, widths in table:
        assert len(widths) == max_rows, (
            f"the {int(diameter)} px disc entry lists {len(widths)} widths for the "
            f"{int(max_rows)} row_width slots the struct has"
        )
        assert row_count == diameter * row_height, (
            f"the {int(diameter)} px disc stacks {row_count} rows of {row_height:g} px, which "
            "is not the height its diameter states, so the disc's height does not meet the "
            "star's size"
        )

        used = widths[:int(row_count)]
        assert all(width >= 1 for width in used), (
            f"the {int(diameter)} px disc has a row of {used} widths: a 0 px strip is the "
            "rectangle rdpq_rect.h drops, so the star loses that row"
        )
        assert all(width <= diameter for width in used), (
            f"the {int(diameter)} px disc has a row wider than its own diameter: {used}"
        )
        assert all(width == 0 for width in widths[int(row_count):]), (
            f"the {int(diameter)} px disc lists widths past its {int(row_count)} rows, so "
            "which rows are geometry and which are padding is not decidable"
        )
        centre = int(row_count) // 2
        assert used[centre] == max(used), (
            f"the {int(diameter)} px disc is widest at row {used.index(max(used))} of "
            f"{len(used)}, not at its centre row {centre}: {used}"
        )
        assert used == used[::-1], (
            f"the {int(diameter)} px disc is not symmetric about its middle: {used}"
        )
        assert all(used[row] <= used[row + 1] for row in range(centre)), (
            f"the {int(diameter)} px disc narrows before its centre row: {used}"
        )
        assert all(used[row] >= used[row + 1] for row in range(centre, len(used) - 1)), (
            f"the {int(diameter)} px disc widens after its centre row: {used}"
        )
        assert used[0] < used[centre] and used[-1] < used[centre], (
            f"the {int(diameter)} px disc's widest row of {used[centre]} px is one of its end "
            f"rows, i.e. the plateau {used} is the stepped square and not a round dot"
        )

        chords = _circle_chord_rows(int(diameter))
        if diameter > diameter_min:
            assert used == chords, (
                f"the {int(diameter)} px disc lists {used} where the chord raster of a circle "
                f"of that diameter is {chords}"
            )
        else:
            assert used[0] < chords[0] and used[0] > 1, (
                f"the smallest disc entry is {used}: it is neither the chord raster {chords} "
                "nor the chamfer of it that makes a 3 px dot read round rather than square"
            )
            assert used[1:-1] == chords[1:-1], (
                f"the smallest disc entry chamfers rows other than its two end rows: {used}"
            )

        for width in used:
            assert not (width * subpixels <= thin), (
                f"a {width} px wide strip is {width * subpixels} subpixels, which "
                f"rdpq_rect.h drops at x0+{thin} >= x1"
            )
        assert not (row_height * subpixels <= thin), (
            f"a {row_height:g} px tall row is {row_height * subpixels} subpixels, which "
            f"rdpq_rect.h drops at y0+{thin} >= y1"
        )


def test_the_disc_lookup_holds_every_bigger_star_and_only_bigger_stars_to_a_table_entry() -> None:
    """disc_geometry_for_size is the one place a star's size becomes a disc, so its two
    jobs are pinned here: a star over STARS_DISC_MIN_SIZE always gets an entry, at the
    diameter its size rounds up to (the disc's width and height then meet the size the
    magnitude layer gave it), and a star at or under it gets none, because that star is
    still the single rectangle draw_stars has always drawn it as.  The clamps are what keep
    the index inside g_star_disc_geometry for any size the render layer can report, which is
    why they are checked rather than trusted.

    The behaviour is replayed in Python over the whole size band starfield.c states, with the
    table's own entry list as the only geometry it is allowed to name."""
    code = _strip_c_comments(_MAIN_C)
    start = code.index("disc_geometry_for_size(float size)")
    body = _brace_block(code, code.index("{", start))

    assert re.search(r"if\s*\(\s*size\s*<=\s*STARS_DISC_MIN_SIZE\s*\)\s*\{\s*return NULL;", body), (
        "disc_geometry_for_size does not hand a star at or under STARS_DISC_MIN_SIZE no disc, "
        "so a 1 px star stops being a single pixel"
    )
    assert re.search(r"diameter\s*=\s*\(int\)size;", body) and re.search(
        r"if\s*\(\s*\(float\)diameter\s*<\s*size\s*\)\s*\{\s*diameter\+\+;", body
    ), (
        "disc_geometry_for_size does not round the point size up to whole pixels, so the disc "
        "it names is smaller than the size starfield_magnitude_scale gave the star"
    )
    for name in ("STARS_DISC_DIAMETER_MIN", "STARS_DISC_DIAMETER_MAX"):
        assert re.search(rf"if\s*\(\s*diameter\s*[<>]\s*{name}\s*\)\s*\{{\s*diameter\s*=", body), (
            f"disc_geometry_for_size does not clamp its diameter against {name}, so a size "
            "past the table indexes outside it"
        )
    assert re.search(
        r"g_star_disc_geometry\[\s*diameter\s*-\s*STARS_DISC_DIAMETER_MIN\s*\]", body
    ), (
        "disc_geometry_for_size does not index the table from the clamped diameter, so the "
        "clamp above is not the clamp the lookup uses"
    )

    min_size = _define_number(_MAIN_C, "STARS_DISC_MIN_SIZE", ROM_MAIN)
    diameter_min = int(_define_number(_MAIN_C, "STARS_DISC_DIAMETER_MIN", ROM_MAIN))
    diameter_max = int(_define_number(_MAIN_C, "STARS_DISC_DIAMETER_MAX", ROM_MAIN))
    table = {entry[0]: entry for entry in _disc_strip_table()}
    starfield = STARFIELD_C.read_text(encoding="utf-8")
    size_min = _define_number(starfield, "STARFIELD_SIZE_MIN", STARFIELD_C)
    size_max = _define_number(starfield, "STARFIELD_SIZE_MAX", STARFIELD_C)

    def lookup(size: float) -> tuple[int, int, list[int]] | None:
        if size <= min_size:
            return None
        diameter = int(size)
        if float(diameter) < size:
            diameter += 1
        return table[max(min(diameter, diameter_max), diameter_min)]

    steps = int((size_max - size_min) * 100) + 1
    for step in range(steps + 1):
        size = size_min + (size_max - size_min) * step / steps
        disc = lookup(size)

        if size <= min_size:
            assert disc is None, f"a star of {size} px gets the disc entry {disc}"
            continue

        assert disc is not None, f"a star of {size} px gets no disc at all"
        assert disc[0] >= size, (
            f"a star of {size} px gets the {disc[0]} px disc, which is smaller than its size"
        )
        assert disc[0] == max(min(int(size) + (float(int(size)) < size), diameter_max),
                              diameter_min), (
            f"a star of {size} px gets the {disc[0]} px disc, not the diameter its size "
            "rounds up to"
        )
        assert disc[1] == disc[0] and len(disc[2][:disc[1]]) == disc[1], (
            f"the disc a {size} px star gets does not have one row per pixel of its height"
        )


def test_the_disc_geometry_report_is_startup_work_that_names_what_it_counted() -> None:
    """The strip table is data, and the lookup over it is code, so the pair is only known
    good against the sizes the night actually produced: draw_disc_geometry_check walks the
    finished draw table once, counts the stars that get a disc, the diameters that is, and the
    rules the table or the lookup broke, and prints all three on a stage line of its own.

    What this pins is that the check exists, runs after the sizes were written, reports what
    it counted, and stays out of the frame: a per-frame walk over 8355 records is exactly the
    cost the draw table was built to remove, and a check that prints nothing is a check nobody
    can read."""
    precompute = _function_body("draw_precompute")

    assert "draw_disc_geometry_check" in precompute, (
        "draw_precompute never looks at the disc geometry, so nothing says whether the night's "
        "sizes all found a table entry"
    )
    fill = re.search(r"g_star_draw\[i\]\.size\s*=\s*\w+\s*;", precompute)
    assert fill is not None, (
        "draw_precompute no longer writes the point size of each kept record into the draw "
        "table, so the disc geometry has no size to look up"
    )
    assert fill.start() < precompute.index("draw_disc_geometry_check"), (
        "the disc geometry check runs before the sizes it looks up were written to the draw "
        "table, so it counts an empty table"
    )

    log = re.search(
        r"debugf\s*\(\s*\"%s: disc_stars=%d disc_diameters=%d disc_violations=%d\\n\"\s*,\s*"
        r"STAGE_LOG_DISC\s*,\s*disc_stars\s*,\s*disc_diameters\s*,\s*disc_violations\s*\)\s*;",
        precompute,
    )
    assert log is not None, (
        "draw_precompute does not log how many stars are discs, how many diameters that is and "
        "how many geometry rules broke, so the check runs and reports nothing"
    )
    assert re.search(r'#define\s+STAGE_LOG_DISC\s+"stage: disc geometry"', _MAIN_C), (
        "rom/main.c defines no stage name for the disc geometry line, so the report cannot be "
        "grepped for the way the other stage lines can"
    )

    check = _function_body("draw_disc_geometry_check")
    assert re.search(
        r"if\s*\(\s*g_star_draw\[i\]\.size\s*>\s*STARS_DISC_MIN_SIZE\s*\)\s*\{\s*\(\*violations\)\+\+;",
        check,
    ), (
        "draw_disc_geometry_check skips a star the lookup handed no disc instead of counting "
        "it, so the clamps disc_geometry_for_size relies on are never checked against a night "
        "whose sizes are outside the table"
    )
    assert re.search(
        r"disc->row_width\[0\]\s*>=\s*disc->row_width\[centre\]",
        check,
    ), (
        "draw_disc_geometry_check does not reject a disc whose widest strip is also one of its "
        "end rows, so a plateau -- the stepped square the table replaces -- passes as a disc"
    )

    for stage in ("draw_stars", "view_cache_refresh"):
        assert "draw_disc_geometry_check" not in _function_body(stage), (
            f"{stage} runs the disc geometry check, so a startup look over the whole table "
            "became per-frame work again"
        )
    assert "draw_disc_geometry_check" not in _frame_loop(), (
        "the frame loop runs the disc geometry check every frame, i.e. the table is rewalked "
        "on a frame that drew nothing new"
    )


# ---------------------------------------------------------------------------
# draw_stars itself, now that the strip table is the geometry it draws from: the tint
# comes from the draw table's rgb triple -- scaled by the star's EPIC-3 fade factor
# -- and is set once per star, and the shape a star gets is the one its size looks up
# -- one rectangle at or under STARS_DISC_MIN_SIZE, the clamped row stack of a disc
# entry above it.
# ---------------------------------------------------------------------------

def test_draw_stars_tints_each_star_from_its_own_rgb_once_before_its_primitives() -> None:
    """The packed B-V tint reaches the screen through the fill colour of the star it was
    computed for: one rdpq_set_fill_color call, fed the three faded channels scaled from
    g_star_draw[i].rgb by the star's own fade factor, taken after the visibility skip
    and before any rectangle of that star is queued, so a blue star's neighbour is still
    red.

    The grey the dot used to be filled with is gone from the draw stage: it stays what
    draw_precompute tinted from, and a fill that rebuilt it per frame would draw the
    untinted field the ticket exists to replace.  The fade of
    docs/specs/N64P-8-prd.yaml EPIC-3 scales the cached triple's channels instead --
    their Rec. 601 luma is that grey, so the grey and the tint dim together -- and the
    fill reads the faded channels the star's own factor produced, never another star's
    and never the unfaded table."""
    body = _draw_stars_body()

    colour = re.search(
        r"rdpq_set_fill_color\s*\(\s*RGBA32\s*\(\s*"
        r"faded\[0\]\s*,\s*faded\[1\]\s*,\s*faded\[2\]\s*,\s*255\s*\)\s*\)\s*;",
        body,
    )
    assert colour is not None, (
        "rom/main.c does not fill a star with RGBA32 of the faded channels scaled from "
        "the rgb triple draw_precompute tinted for it, so the packed B-V index never "
        "reaches the screen"
    )
    assert len(re.findall(r"rdpq_set_fill_color\s*\(", body)) == 1, (
        "rom/main.c sets the star fill colour more than once, so a star is drawn with the "
        "tint of another one"
    )
    assert colour.start() > body.index("continue;"), (
        "the fill colour is set before the visibility skip, i.e. outside the per-star loop "
        "the one-call-per-star rule is about"
    )
    assert colour.start() < body.index("rdpq_fill_rectangle"), (
        "rom/main.c sets a star's fill colour after queueing its primitives, so every star "
        "draws in the tint of the previous one"
    )
    assert re.search(r"RGBA32\s*\(\s*grey", body) is None, (
        "rom/main.c still fills a star with the grey of g_star_draw instead of the tinted "
        "channels of the same record"
    )
    assert ".grey" not in body, (
        "draw_stars reads the grey field of the draw table, which the tint replaced as the "
        "fill colour"
    )


def test_draw_stars_scales_the_star_channels_by_its_fade_factor_and_skips_the_vanished() -> None:
    """docs/specs/N64P-8-prd.yaml EPIC-3 / US-3's draw rule, pinned at source level:
    each visible star's fill is scaled by the star's own fade factor and a vanished
    star is skipped whole.

    The factor is starfield_star_fade of the latest *recomputed* sun altitude -- the
    g_sun_altitude_degrees static sky_phase_state_refresh records -- and that star's
    own vmag, the pair the render layer's fade contract names, computed once per star
    per frame after the visibility skip so a culled star pays nothing for it.  A star
    the factor reports as 0 is skipped before any channel work or primitive, so faded
    stars cost no draw queue entries.  The drawn channels are the draw table's tinted
    triple scaled by that factor: each channel rounded to the nearest whole channel
    (the +0.5f before the int cast) and clamped into the [0, 255] byte range, so no
    faded channel can be negative or above 255.  The triple's luma is the grey
    draw_precompute tinted from, so this dims the star's grey and its tint together,
    while the size keeps coming from the untouched magnitude ramp: the fade scales
    colour only.  The constellation lines and the bodies keep their current brightness:
    no fade reaches their stages."""
    body = _draw_stars_body()

    factor = re.search(
        r"factor\s*=\s*starfield_star_fade\s*\(\s*g_sun_altitude_degrees\s*,\s*"
        r"g_sky_stars\[i\]\.vmag\s*\)\s*;",
        body,
    )
    assert factor is not None, (
        "draw_stars does not compute the star's factor as starfield_star_fade of "
        "g_sun_altitude_degrees and g_sky_stars[i].vmag, so the EPIC-3 fade does not "
        "run on the recomputed sun altitude and the star's own magnitude"
    )
    assert factor.start() > body.index("continue;"), (
        "the fade factor is computed before the visibility skip, so a culled star pays "
        "for the fade it never draws"
    )

    skip = re.search(
        r"if\s*\(\s*factor\s*<=\s*0\.0f\s*\)\s*\{\s*"
        r"g_ticks_added\s*\+=\s*TICKS_SINCE\s*\(\s*fade_tick\s*\)\s*;\s*"
        r"continue;\s*\}",
        body,
    )
    assert skip is not None, (
        "draw_stars does not skip a star whose factor is 0 -- closing the star's "
        "added-work fade window on the way out -- so a vanished star still costs "
        "draw queue entries or leaves its fade window open"
    )
    assert skip.start() > factor.end(), (
        "the zero-factor skip does not follow the factor computation, so it cannot "
        "skip on the factor the star just got"
    )
    assert skip.end() < body.index("rdpq_set_fill_color"), (
        "the zero-factor skip does not precede the fill colour, so a vanished star "
        "would still be filled"
    )

    scaled = re.search(
        r"\(\s*float\s*\)\s*g_star_draw\[i\]\.rgb\[channel\]\s*\*\s*factor\s*\+\s*0\.5f",
        body,
    )
    assert scaled is not None, (
        "draw_stars does not scale the draw table's tinted channels by the factor with "
        "round-to-nearest, so the star's grey and tint do not dim proportionally"
    )
    assert scaled.start() > skip.end(), (
        "the channel scaling does not follow the zero-factor skip, so the vanished "
        "star would still be scaled"
    )
    assert re.search(r"if\s*\(\s*scaled\s*>\s*255\s*\)\s*\{\s*scaled\s*=\s*255;\s*\}", body), (
        "the faded channel is not clamped at 255, so a fade factor above 1 -- which "
        "starfield_star_fade's band forbids but the draw stage must not rely on it "
        "blindly -- could overflow the byte"
    )
    assert re.search(r"if\s*\(\s*scaled\s*<\s*0\s*\)\s*\{\s*scaled\s*=\s*0;\s*\}", body), (
        "the faded channel is not clamped at 0, so a negative channel could underflow "
        "the byte"
    )
    assert re.search(
        r"faded\[channel\]\s*=\s*\(uint8_t\)\s*scaled\s*;",
        body,
    ), "the clamped, rounded channel is not written into the faded triple the fill reads"

    assert re.search(r"size\s*=\s*g_star_draw\[i\]\.size\s*;", body), (
        "the star's size no longer comes from the untouched magnitude ramp, i.e. the "
        "fade scaled the size as well as the colour"
    )

    for stage in ("draw_constellations", "draw_bodies"):
        assert "starfield_star_fade" not in _function_body(stage), (
            f"{stage} reaches starfield_star_fade, so the EPIC-3 fade reached the "
            "constellation lines or the body markers, which keep their brightness"
        )


def _rdpq_subpixel_drop_rule() -> tuple[int, int]:
    """``(subpixels per pixel, the subpixel extent rdpq_rect.h drops at)``, read out of
    the header rather than restated: the coordinates rdpq_fill_rectangle hands the RDP and
    the x0 + thin >= x1 test that silently discards a thinner rectangle.  The exact shape
    of both is asserted here so the two gates that replay star geometry share one reading
    of the rule they hold those primitives to."""
    header = RDPQ_RECT_HEADER.read_text(encoding="utf-8")
    assert re.search(
        r"__rdpq_fill_rectangle_fx\(\(x0\)\*4,\s*\(y0\)\*4,\s*\(x1\)\*4,\s*\(y1\)\*4\)",
        header,
    ), (
        f"{RDPQ_RECT_HEADER} no longer feeds rdpq_fill_rectangle's coordinates to the "
        "FILL_RECTANGLE command times four, so the subpixel arithmetic below is unverified"
    )
    scale = re.search(r"__rdpq_fill_rectangle_fx\(\(x0\)\*([0-9]+),\s*\(y0\)\*([0-9]+)", header)
    assert scale is not None and scale.group(1) == scale.group(2), (
        f"{RDPQ_RECT_HEADER} no longer feeds rdpq_fill_rectangle's coordinates to the RDP "
        "times four, so the subpixel arithmetic below is unverified"
    )
    subpixels = int(scale.group(1))
    assert re.search(
        r"if\s*\(__UNLIKELY\(\s*x0\+3\s*>=\s*x1\s*\|\|\s*y0\+3\s*>=\s*y1\s*\)\)\s*return;",
        header,
    ), (
        f"{RDPQ_RECT_HEADER} no longer drops a rectangle under {subpixels} subpixels wide "
        "or tall, so the rule these gates hold the star primitives to is unverified"
    )
    drop = re.search(r"if\s*\(__UNLIKELY\(\s*x0\+([0-9]+)\s*>=\s*x1", header)
    assert drop is not None, (
        f"{RDPQ_RECT_HEADER} no longer drops a rectangle under {subpixels} subpixels wide "
        "or tall, so the rule these gates hold the star primitives to is unverified"
    )
    return subpixels, int(drop.group(1))


def test_draw_stars_stacks_a_bigger_star_into_clamped_disc_strips() -> None:
    """docs/specs/N64P-10-prd.yaml US-2's drawing step, pinned against the table the
    previous bead built: draw_stars asks disc_geometry_for_size and nothing else about its
    shape -- a star at or under STARS_DISC_MIN_SIZE is still the one clamped rectangle, a
    bigger star queues one strip per row of its disc entry, centred on the cached x and
    stacked from the top of a diameter-tall box centred on the cached y -- so its bounding
    box is the diameter wide and tall and it is not the single axis-aligned square the
    ticket replaces.

    The clamp itself -- the far edge capped at STARS_SCREEN_WIDTH/HEIGHT, the near edge
    floored at 0, the box moved inside the surface rather than cut, and the guarantee that
    no primitive of either path is under the pixel rdpq_rect.h drops -- is pinned in
    test_no_star_primitive_is_thinner_than_the_pixel_the_rdp_would_drop over the same
    positions and sizes.  What is pinned here is the shape that replay is built from: the
    diameter box is centred on the cached position, every strip is inset by half what the
    row lacks of the diameter, and the rows stack one STARS_DISC_ROW_HEIGHT after another
    from the top of that box, so the disc straddles the star's own position and is not the
    single axis-aligned square the ticket replaces."""
    body = _draw_stars_body()

    branch = re.search(r"disc\s*=\s*disc_geometry_for_size\s*\(\s*size\s*\)\s*;", body)
    assert branch is not None, (
        "draw_stars does not ask disc_geometry_for_size which shape the star's size gets, "
        "so the strip table is data nothing draws from"
    )
    single = _draw_stars_single_branch()
    assert re.search(r"rdpq_fill_rectangle\s*\(\s*x0,\s*y0,\s*x1,\s*y1\s*\)\s*;\s*continue;",
                     single), (
        "the single-rectangle path does not queue its one fill and skip the disc path"
    )

    for pattern, missing in (
        (r"disc_x\s*=\s*screen\.x\s*-\s*\(float\)disc->diameter\s*\*\s*0\.5f;",
         "the disc's left edge is not half a diameter left of the cached x"),
        (r"disc_y\s*=\s*screen\.y\s*-\s*\(float\)disc->diameter\s*\*\s*0\.5f;",
         "the disc's top edge is not half a diameter above the cached y"),
        (r"for\s*\(\s*int row = 0;\s*row < disc->row_count;\s*row\+\+\s*\)",
         "draw_stars does not queue one strip per row of the disc entry"),
        (r"inset\s*=\s*\(\(float\)disc->diameter\s*-\s*\(float\)disc->row_width\[row\]\)"
         r"\s*\*\s*0\.5f;",
         "a strip is not inset by half the difference between its width and the diameter, "
         "i.e. it is not centred on the star's position"),
        (r"x0\s*=\s*disc_x\s*\+\s*inset;", "a strip does not start at the clamped box edge"),
        (r"x1\s*=\s*x0\s*\+\s*\(float\)disc->row_width\[row\];",
         "a strip's width is not its table row width"),
        (r"y0\s*=\s*disc_y\s*\+\s*\(float\)row\s*\*\s*\(float\)STARS_DISC_ROW_HEIGHT;",
         "a strip's row is not STARS_DISC_ROW_HEIGHT steps below the top of the box"),
        (r"y1\s*=\s*y0\s*\+\s*\(float\)STARS_DISC_ROW_HEIGHT;",
         "a strip is not STARS_DISC_ROW_HEIGHT tall"),
    ):
        assert re.search(pattern, body), f"rom/main.c's draw_stars: {missing}"

    for call in ("sinf", "cosf", "sqrtf", "atan2f", "sky_sqrtf", "starfield_magnitude_scale"):
        assert re.search(rf"\b{call}\s*\(", body) is None, (
            f"draw_stars calls {call}, so the disc path brought per-frame maths back into "
            "the frame loop"
        )

    geometry = _star_geometry()

    # Every position a visible star can be reported at, sampled across the surface and
    # walked along all four edges, against the whole size band starfield.c states.  The
    # whole-pixel and inside-the-surface half of that replay is pinned in
    # test_no_star_primitive_is_thinner_than_the_pixel_the_rdp_would_drop; what these
    # samples hold here is where a disc sits relative to the star's own position, which is
    # the half the strip statements above are written for.
    discs = 0
    for x, y in _star_surface_samples(geometry):
        for size in _star_size_band(geometry):
            if size <= geometry.disc_min:
                continue

            rects = _star_primitives(geometry, x, y, size)
            diameter, row_count, widths = _star_disc(geometry, size)
            discs += 1
            assert len(rects) == row_count, (
                f"a star of {size} px queued {len(rects)} strips for the {row_count}-row disc "
                f"of diameter {diameter}"
            )
            assert len(set(widths[:row_count])) > 1, (
                f"the disc a {size} px star gets stacks the equal widths {widths[:row_count]}, "
                "i.e. the axis-aligned square the ticket replaces"
            )
            assert rects[0][1] <= y + 1e-4 and rects[-1][3] >= y - 1e-4, (
                f"the {row_count}-row disc a star at y={y} gets spans {rects[0][1]}.."
                f"{rects[-1][3]}, which does not straddle the star's own position"
            )
            assert rects[-1][3] - rects[0][1] == row_count * geometry.row_height, (
                f"the disc a {size} px star gets is {rects[-1][3] - rects[0][1]} px tall "
                f"rather than the {row_count * geometry.row_height} px its rows stack to"
            )
            assert max(rect[2] - rect[0] for rect in rects) >= size, (
                f"the widest strip of the disc a {size} px star gets is "
                f"{max(rect[2] - rect[0] for rect in rects)} px, under the size "
                "starfield_magnitude_scale gave the star"
            )

            left = x - diameter / 2.0
            top = y - diameter / 2.0
            if left >= 0.0 and left + diameter <= geometry.screen_width:
                for rect in rects:
                    assert abs((rect[0] + rect[2]) / 2.0 - x) < 1e-4, (
                        f"the strip {rect} of a star at x={x} is not centred on the cached x"
                    )
            if top >= 0.0 and top + diameter <= geometry.screen_height:
                assert abs(rects[0][1] - top) < 1e-4, (
                    f"the disc a star at y={y} starts at {rects[0][1]} rather than the top of "
                    f"its diameter box, {top}"
                )
                assert abs(rects[-1][3] - (top + diameter)) < 1e-4, (
                    f"the disc a star at y={y} ends at {rects[-1][3]} rather than the bottom "
                    f"of its diameter box, {top + diameter}"
                )
            if left < 0.0:
                assert min(rect[0] for rect in rects) == 0.0, (
                    f"the {diameter} px disc of a star at x={x} hangs left of the surface and "
                    "its near edge is not floored at 0"
                )
            if left + diameter > geometry.screen_width:
                assert max(rect[2] for rect in rects) == geometry.screen_width, (
                    f"the {diameter} px disc of a star at x={x} passes the last column and "
                    "its far edge is not capped at STARS_SCREEN_WIDTH"
                )
            if top < 0.0:
                assert min(rect[1] for rect in rects) == 0.0, (
                    f"the {diameter} px disc of a star at y={y} hangs above the surface and "
                    "its near edge is not floored at 0"
                )
            if top + diameter > geometry.screen_height:
                assert max(rect[3] for rect in rects) == geometry.screen_height, (
                    f"the {diameter} px disc of a star at y={y} passes the last row and its "
                    "far edge is not capped at STARS_SCREEN_HEIGHT"
                )

    assert discs > 0, (
        "no size the render layer can report reaches a disc entry, so the disc path above "
        "replayed over an empty set"
    )


# ---------------------------------------------------------------------------
# The boot time source: which clock the night was built from (N64P-7)
# ---------------------------------------------------------------------------


def _time_source_boot() -> str:
    """time_source_boot's body, comments stripped: the boot resolution
    docs/specs/N64P-7-prd.yaml's EPIC-1 names, read whole so the rules below
    can hold its shape rather than a copy of it."""
    return _function_body("time_source_boot")


@pytest.mark.skipif(not RTC_HEADER.is_file(), reason=f"{RTC_HEADER} is not installed")
def test_the_rom_resolves_the_time_source_once_at_boot_and_never_writes_the_clock() -> None:
    """docs/specs/N64P-7-prd.yaml EPIC-1: the cartridge RTC is initialized and
    read once, at boot and before the night is computed -- rtc_init()'s bool
    kept beside rtc_get_source(), the outcome named through rtc_error_str --
    and the clock's write side is never reached.  The PRD's acceptance criteria
    hold that no RTC write API is called anywhere in rom/main.c, so an applied
    reading is the clock's and not the ROM's, and a reset returns to the same
    source."""
    header = RTC_HEADER.read_text(encoding="utf-8")
    for declaration in (r"bool\s+rtc_init\s*\(\s*void\s*\)\s*;",
                        r"rtc_source_t\s+rtc_get_source\s*\(\s*void\s*\)\s*;",
                        r"const char\s*\*\s*rtc_error_str\s*\(\s*int\s+error\s*\)\s*;"):
        assert re.search(declaration, header), (
            f"{RTC_HEADER} no longer declares {declaration!r}, so the boot resolution's "
            "contract has changed under it"
        )
    for source in ("RTC_SOURCE_NONE", "RTC_SOURCE_JOYBUS", "RTC_SOURCE_DD", "RTC_SOURCE_BB"):
        assert source in header, f"{RTC_HEADER} no longer defines {source}"

    code = _strip_c_comments(_MAIN_C)
    inits = [match.start() for match in re.finditer(r"\brtc_init\s*\(\s*\)", code)]
    assert len(inits) == 1, (
        f"rom/main.c calls rtc_init() {len(inits)} times: the PRD resolves the time "
        "source once, at boot, and a second init could re-detect a different source "
        "under a night already computed from the first"
    )
    boot = _time_source_boot()
    assert re.search(r"\brtc_init\s*\(\s*\)", boot), (
        "the one rtc_init() call is not inside time_source_boot, so the resolution does "
        "not own the init it reads the source from"
    )
    assert re.search(r"\brtc_get_source\s*\(\s*\)", boot), (
        "time_source_boot does not keep rtc_get_source()'s source beside rtc_init()'s "
        "bool, so the hardware-versus-software decision is not the PRD's"
    )
    assert re.search(r"\brtc_error_str\s*\(", boot), (
        "time_source_boot does not name its outcome through rtc_error_str, so the stage "
        "log carries a number instead of the header's own wording"
    )
    assert re.search(r"\btime\s*\(\s*NULL\s*\)", boot) and re.search(r"\bgmtime\s*\(", boot), (
        "time_source_boot does not read the clock as time(NULL) plus gmtime wall-calendar "
        "fields, the reading docs/specs/N64P-7-prd.yaml's Decision names"
    )
    assert re.search(r"\blocaltime\s*\(", code) is None, (
        "rom/main.c calls localtime(): the PRD's Decision takes the RTC reading as "
        "time(NULL) plus gmtime under libdragon's newlib hooks, per the ticket's "
        "'treat the RTC as local time' rule"
    )

    main_body = _strip_c_comments(_main_body())
    calls = [match.start() for match in re.finditer(r"\btime_source_boot\s*\(\s*\)\s*;", main_body)]
    assert len(calls) == 1, (
        f"main() calls time_source_boot() {len(calls)} times: the resolution runs once, "
        "before the night is computed"
    )
    assert calls[0] < main_body.index("sky_recompute_chain();"), (
        "time_source_boot runs after the recompute chain, so the night would be "
        "computed before the source was resolved"
    )

    for forbidden in ("settimeofday", "rtc_set", "rtc_set_source", "rtc_get"):
        assert re.search(rf"\b{forbidden}\s*\(", code) is None, (
            f"rom/main.c calls {forbidden}(): the PRD's acceptance criteria keep the ROM "
            "off the clock's write side, so the applied reading stays the clock's and a "
            "reset returns to the same source"
        )


def test_the_rtc_path_fills_g_time_through_the_library_jd_entry_points() -> None:
    """The RTC branch never calls sky_time_build -- the builder takes calendar
    parts and the reading arrives as a JD.  It converts the wall reading with
    skytime_jd_from_local under the session offset and populates struct sky_time
    through the same downstream path the builder runs: the centuries against the
    J2000 epoch src/sky/sky.h documents, the GMST and the site's LST, each
    downcast to float where the per-body layers read them.  The fixed instant
    stays the one sky_time_build call in the program, guarded by g_fixed_source
    so an applied RTC reading is not rebuilt over by it, and the reading's year
    stays inside the library calendar's 1900-2050 accepted-RTC window."""
    code = _strip_c_comments(_MAIN_C)
    builds = [match.start() for match in re.finditer(r"\bsky_time_build\s*\(", code)]
    assert len(builds) == 1, (
        f"rom/main.c calls sky_time_build {len(builds)} times: the fixed instant is the "
        "builder's one call and the RTC path fills g_time from the JD instead"
    )
    precompute = _function_body("sky_precompute")
    assert re.search(r"if\s*\(\s*g_fixed_source\s*\)\s*\{[^{}]*sky_time_build", precompute), (
        "sky_precompute's sky_time_build is not inside the g_fixed_source branch: an "
        "applied RTC reading would be rebuilt over by the fixed instant"
    )

    boot = _time_source_boot()
    assert "sky_time_build" not in boot, (
        "time_source_boot calls sky_time_build: the builder takes calendar parts, the "
        "reading arrives as a JD, and a second call would rebuild the night twice"
    )
    for entry in ("skytime_jd_from_local", "skytime_julian_centuries",
                  "skytime_gmst_hours", "skytime_lst_hours"):
        assert re.search(rf"\b{entry}\s*\(", boot), (
            f"time_source_boot does not fill g_time through {entry}(), so the RTC "
            "instant does not follow the library's own downstream path"
        )
    assert re.search(r"skytime_julian_centuries\s*\(\s*jd\s*,\s*SKYTIME_J2000_EPOCH_JD\s*\)",
                     boot), (
        "the centuries are not taken against the J2000 epoch define, so they are not "
        "the centuries src/sky/sky.h documents skytime_julian_centuries for"
    )
    assert _define_number(_MAIN_C, "SKYTIME_J2000_EPOCH_JD", ROM_MAIN) == 2451545.0
    sky = SKY_HEADER.read_text(encoding="utf-8")
    assert "skytime_julian_centuries(jd, 2451545.0)" in sky, (
        f"{SKY_HEADER} no longer documents the J2000 epoch the define copies"
    )

    assert _define_number(_MAIN_C, "SKY_RTC_YEAR_MIN", ROM_MAIN) == 1900
    assert _define_number(_MAIN_C, "SKY_RTC_YEAR_MAX", ROM_MAIN) == 2050
    assert "1900-2050 for accepted RTC readings" in sky, (
        f"{SKY_HEADER} no longer names 1900-2050 as the range of accepted RTC readings"
    )
    assert re.search(
        r"local\.year\s*>=\s*SKY_RTC_YEAR_MIN\s*&&\s*local\.year\s*<=\s*SKY_RTC_YEAR_MAX",
        boot,
    ), (
        "time_source_boot does not bound the reading's year by the library calendar's "
        "range, so an out-of-range cart clock would reach the JD conversion"
    )


def test_the_frame_loop_prints_the_applied_instant_readout_the_prd_names() -> None:
    """docs/specs/N64P-11-prd.yaml US-6 with docs/specs/N64P-7-prd.yaml US-1
    and docs/specs/N64P-8-prd.yaml EPIC-1 / US-1 as the N64P-11-10 Decision
    narrows them: the applied instant's date, time and offset print on one line
    with the panel font at the title-safe position main() derives -- the title-
    safe margin across, the margin plus one loaded glyph height down, the second
    line one glyph height below the first -- and verified at boot through
    starfield_text_inside_bounds against the widest line either format prints,
    because the title-safe area is 256 px wide and the one line US-1 and the
    N64P-8 speed tag named together print 33 characters and more, so the source
    name, the DST state, the speed tag and the units -- the offset's hour mark
    and the frame line's ms, which the uppercase-only panel charset
    (data/fonts/panel-charset.txt) cannot carry and rdpq would skip silently --
    stay on the boot's "stage: time source" line, the set-time screen's fields
    and README's frame-time section.  The date and time fields are
    the applied instant's civil reading, the struct sky_local_time
    sky_local_time_from_jd fills from g_time.jd and the session UTC offset,
    refreshed wherever the applied instant changes -- a clamped instant keeping
    the reading of the bound it stuck at -- and the line stays the frame's last
    text written (docs/specs/N64P-6-prd.yaml US-6's decision), with no second
    text block."""
    loop = _frame_loop()
    readouts = [
        match for match in re.finditer(
            r'rdpq_text_printf\(\s*NULL,\s*STARS_PANEL_FONT_ID,\s*'
            r'\(int\)readout_x,\s*\(int\)readout_(?P<line>\w+),\s*"([^"]*)"',
            loop)
        if "%04d-%02d-%02d" in match.group(2)
    ]
    assert len(readouts) == 1, (
        f"the frame loop prints {len(readouts)} date-carrying readout lines: the PRD "
        "asks for the applied instant in one line at the derived title-safe "
        "position, and no second text block carries what it drops"
    )
    match = readouts[0]
    assert match.group("line") == "instant_y", (
        f"the date-carrying readout prints on the {match.group('line')} line, not "
        "the applied-instant line the derivation names"
    )
    fmt = match.group(2)
    assert fmt == "%04d-%02d-%02d %02d:%02d %+.0f", (
        f"the readout's format {fmt!r} is not the date, time and offset the "
        "title-safe area can carry in the uppercase-only panel charset: every "
        "field the line drops would push the rectangle past column 288, and a "
        "unit mark the charset does not carry would print as nothing at all"
    )
    arguments = loop[match.end():match.end() + 500]
    for state in ("g_readout_local.year", "g_readout_local.month",
                  "g_readout_local.day", "g_readout_local.hour",
                  "g_readout_local.minute", "g_applied_offset_hours"):
        assert state in arguments, (
            f"the readout's arguments do not carry {state}, so the line does not name "
            "what the PRD's US-1 asks to be readable on screen"
        )
    for dropped in ("g_time_source_name", "g_applied_dst", "skytime_speed_steps"):
        assert dropped not in arguments, (
            f"the readout's arguments carry {dropped}, which the title-safe area "
            "cannot hold on the line: the field belongs to the boot's stage log "
            "and the set-time screen, not to this line"
        )

    code = _strip_c_comments(_MAIN_C)
    main_body = code[code.index("int main(void)"):]
    assert re.search(r"readout_x\s*=\s*STARFIELD_TITLE_SAFE_MARGIN_X\s*;", main_body), (
        "main() does not take the readout's column from the header's title-safe "
        "margin, so the position is laid out by hand"
    )
    assert re.search(
        r"readout_instant_y\s*=\s*STARFIELD_TITLE_SAFE_MARGIN_Y\s*\+\s*"
        r"g_panel_glyph_height_px\s*;", main_body), (
        "main() does not derive the first readout baseline from the title-safe "
        "margin plus the loaded glyph height, so the glyph tops are not flush "
        "with the safe bound's top"
    )
    assert re.search(
        r"readout_frame_y\s*=\s*readout_instant_y\s*\+\s*g_panel_glyph_height_px\s*;",
        main_body), (
        "main() does not stack the frame-time line one loaded glyph height below "
        "the applied-instant line, so the two lines are not the bbox pitch"
    )
    assert _define_number(_MAIN_C, "READOUT_INSTANT_MAX_CHARS", ROM_MAIN) == 21, (
        "the applied-instant line is not verified at 21 characters, the width the "
        "band was recorded at while the line carried its hour mark (the format "
        "without it prints at most 20)"
    )
    assert _define_number(_MAIN_C, "READOUT_FRAME_MAX_CHARS", ROM_MAIN) == 9, (
        "the frame-time line is not verified at 9 characters, the width the band "
        "was recorded at while the line carried its ms (the format without them "
        "prints at most 6)"
    )
    assert re.search(
        r"if\s*\(\s*!\s*starfield_text_inside_bounds\(\s*readout_x,\s*"
        r"readout_instant_y,\s*READOUT_INSTANT_MAX_CHARS,\s*"
        r"g_panel_glyph_advance_px,\s*g_panel_glyph_height_px\s*\)\s*\|\|\s*!\s*"
        r"starfield_text_inside_bounds\(\s*readout_x,\s*readout_frame_y,\s*"
        r"READOUT_FRAME_MAX_CHARS,\s*g_panel_glyph_advance_px,\s*"
        r"g_panel_glyph_height_px\s*\)\s*\)\s*\{\s*fail\(", main_body, re.S), (
        "main() does not verify both derived readout placements through "
        "starfield_text_inside_bounds against the widest lines and stop the ROM "
        "through fail() when a font's metrics would put a line out of the "
        "title-safe area"
    )

    refresh = _function_body("readout_local_refresh")
    assert re.search(
        r"sky_local_time_from_jd\s*\(\s*g_time\.jd\s*,[^;]*?"
        r"g_session_offset_hours\s*,\s*&g_readout_local\s*\)",
        refresh), (
        "readout_local_refresh does not split the applied instant g_time carries "
        "against the session UTC offset through sky_local_time_from_jd into "
        "g_readout_local, so the readout's date and time are not the applied "
        "instant's civil reading the PRD asks for"
    )
    for writer in ("time_source_boot", "sky_precompute", "sky_time_run_advance",
                   "sky_clock_poll", "set_time_close"):
        assert "readout_local_refresh();" in _function_body(writer), (
            f"{writer} writes the applied instant but never refreshes the "
            "readout's civil reading, so the line would keep naming a superseded "
            "instant wherever that path runs"
        )
    advance = _function_body("sky_time_run_advance")
    stuck = advance.index("if (advanced == g_time.jd)")
    assert advance.index("readout_local_refresh();") > stuck, (
        "the running clock's refresh does not sit behind the stuck-instant "
        "return, so a clamped instant at a DE421 bound would keep being refreshed "
        "as if it had moved"
    )
    loop_body = _strip_c_comments(_MAIN_C)
    loop_at = loop_body.index("while (1) {")
    assert "readout_local_refresh" not in loop_body[loop_at:], (
        "the frame loop refreshes the readout's civil reading per frame, so an "
        "idle frame would reach double arithmetic the file's single-precision "
        "rule keeps out of idle frames"
    )

    assert loop.index("draw_labels();") < match.start(), (
        "the time-source readout prints before the label stage, so a label can land "
        "over it with no later text to win the collision"
    )
    frame_time = re.search(
        r'rdpq_text_printf\(\s*NULL,\s*STARS_PANEL_FONT_ID,\s*'
        r'\(int\)readout_x,\s*\(int\)readout_frame_y,\s*"([^"]*)"', loop)
    assert frame_time is not None and frame_time.start() > match.start(), (
        "the frame-time readout is no longer the last text written after the "
        "time-source line, so the N64P-6 US-6 decision that the readout wins any "
        "residual collision with a label no longer holds"
    )
    assert frame_time.group(1) == "%.1f", (
        f"the frame-time line's format {frame_time.group(1)!r} carries unit "
        "characters the panel charset does not hold: rdpq would skip them and the "
        "line would print a number with no mark and a hole where the ms were"
    )
    assert match.start() < loop.index("rdpq_detach_show();"), (
        "the time-source readout prints after the surface is handed over"
    )

    code = _strip_c_comments(_MAIN_C)
    start = code.index("static const char *time_source_name(")
    names = _brace_block(code, code.index("{", start))
    for source, word in (("RTC_SOURCE_JOYBUS", "joybus"), ("RTC_SOURCE_DD", "dd"),
                         ("RTC_SOURCE_BB", "bb")):
        assert re.search(rf'case\s+{source}:\s*return\s+"{word}";', names), (
            f"time_source_name does not map {source} to the PRD's \"{word}\", so the "
            "readout cannot name the hardware source US-1 lists"
        )
    assert re.search(r'default:\s*return\s+"fixed";', names), (
        "time_source_name does not fall back to \"fixed\", so a source the PRD does "
        "not name would print under no name at all"
    )
    boot = _time_source_boot()
    assert '"fixed"' in boot, (
        "time_source_boot does not open on the \"fixed\" name, so the fallback the "
        "PRD asks the readout to say is not what it says"
    )


# ---------------------------------------------------------------------------
# The recompute-on-time-change gate (docs/specs/N64P-7-prd.yaml EPIC-4 / US-6):
# the five precompute stages behind one named chain, run once at startup and
# once per dirty flag; the clock poll on its 60-frame counter; and the sky
# stamp, dirty flag and recompute counter that drive the gate.  What the source
# can be held to here, because no emulator runs in the host gates: the chain is
# the one caller of every stage and is defined ahead of the frame loop, the
# poll's counter gate precedes every clock read inside it, and the flag's only
# writers are the poll's minute-change apply, the set-time screen's apply, the
# L+R live-time reset, the running clock's EPIC-2 throttle and the gate's own
# clear -- so an idle frame reaches neither sky_time_build nor a body position
# entry point, and one minute change or one edit recomputes the whole chain
# exactly once.
# ---------------------------------------------------------------------------


def _sky_dirty_branch() -> str:
    """The whole ``if (g_sky_dirty) { ... }`` branch of the frame loop, comments
    stripped: everything the recompute gate does in the one frame the flag is
    set."""
    loop = _frame_loop()
    match = re.search(r"if\s*\(\s*g_sky_dirty\s*\)\s*\{", loop)
    assert match is not None, "the frame loop has no if (g_sky_dirty) branch at all"
    return _brace_block(loop, loop.index("{", match.start()))


def test_the_precompute_chain_is_one_function_called_at_startup_and_behind_the_dirty_flag() -> None:
    """The five precompute stages ride on one named chain, called once at startup
    and once per dirty flag -- and nowhere else: each stage call appears exactly
    once in the whole program, inside sky_recompute_chain, in the order the
    stages depend on (the instant before the endpoints, the bodies before the
    anchors that copy their vectors), and the chain is defined ahead of the frame
    loop, so the first frame never projects an unfilled table.  main() calls the
    chain exactly twice -- the startup call before the loop and the one inside
    the if (g_sky_dirty) branch -- the loop itself reaches no stage directly, and
    the two tables the stages fill by appending or counting are reset per run, so
    one minute change or one edit recomputes the whole chain exactly once
    (docs/specs/N64P-7-prd.yaml US-6)."""
    code = _strip_c_comments(_MAIN_C)
    loop_at = code.index("while (1) {")
    chain_at = code.index("static void sky_recompute_chain(void)")
    assert chain_at < loop_at, (
        "sky_recompute_chain is not defined before the frame loop, so its "
        "precompute calls do not precede the first frame"
    )

    chain = _function_body("sky_recompute_chain")
    stages = ("sky_precompute();", "constellation_precompute();", "bodies_precompute();",
              "label_precompute();", "draw_precompute();")
    positions = []
    for stage in stages:
        assert code.count(stage) == 1, (
            f"rom/main.c calls {stage} {code.count(stage)} times in the whole program: "
            "the one recompute chain is the only caller, so a minute change or one "
            "edit recomputes each stage exactly once"
        )
        positions.append(chain.index(stage))
    assert positions == sorted(positions), (
        f"sky_recompute_chain does not run the five stages in their dependency order: "
        f"{positions}"
    )

    assert chain.index("g_sky_star_count = 0;") < chain.index("sky_precompute();"), (
        "the kept-star table is not reset before the chain's sky stage, so a "
        "recompute would append the new night onto the old one"
    )
    for reset in ("g_body_placed = 0;", "g_body_above_horizon = 0;"):
        assert chain.index(reset) < chain.index("bodies_precompute();"), (
            f"{reset} does not precede bodies_precompute, so the chain's body line "
            "would report the counts of every run before it"
        )

    main_body = _strip_c_comments(_main_body())
    main_loop_at = main_body.index("while (1) {")
    calls = [match.start() for match in
             re.finditer(r"\bsky_recompute_chain\s*\(\s*\)\s*;", main_body)]
    assert len(calls) == 2, (
        f"main() calls sky_recompute_chain() {len(calls)} times: the startup call and "
        "the one behind the dirty flag are all of them"
    )
    assert calls[0] < main_loop_at, (
        "the startup recompute-chain call does not run before the frame loop"
    )
    assert calls[1] > main_loop_at, (
        "the second sky_recompute_chain() call does not run inside the frame loop"
    )
    assert _sky_dirty_branch().count("sky_recompute_chain();") == 1, (
        "the dirty-flag branch does not run the chain exactly once"
    )

    loop = _frame_loop()
    for stage in ("sky_precompute", "constellation_precompute", "bodies_precompute",
                  "label_precompute", "draw_precompute"):
        assert re.search(rf"\b{stage}\s*\(", loop) is None, (
            f"the frame loop reaches {stage} directly, so an idle frame runs a "
            "precompute stage instead of going through the dirty-flag chain"
        )


def test_the_clock_poll_is_gated_by_the_sixty_frame_counter() -> None:
    """The poll reads the clock at most once per SKY_CLOCK_POLL_FRAMES frames: the
    counter gate is the first thing sky_clock_poll does, ahead of the fixed-source
    guard, the time(NULL)/gmtime read and every conversion, so an idle frame -- and
    every frame but the polled one -- reaches no clock call at all (the PRD's
    Decision: the poll runs once per second and never per frame).  The frame loop
    calls the poll every frame -- paused while the set-time screen is open, so no
    reading applies over the edit -- and reads no clock of its own, the dirty flag
    is set in exactly four places, the poll's whole-minute apply, the set-time
    screen's apply, the L+R live-time reset of docs/specs/N64P-8-prd.yaml
    US-1 and the running clock's EPIC-2 throttle, and cleared in one, the
    recompute gate, and the stamp moves with the applied minute, so the same
    minute never goes dirty twice
    (docs/specs/N64P-7-prd.yaml US-6: view-only actions never set the flag)."""
    assert re.search(r"#define\s+SKY_CLOCK_POLL_FRAMES\s+60\b", _MAIN_C), (
        "rom/main.c does not name the clock-poll counter as 60 frames, so the gate "
        "the PRD's Decision pins has no constant to read"
    )
    main_at = _MAIN_C.index("int main(void)")
    counter = re.search(r"^static\s+uint32_t\s+g_sky_poll_frames\s*;", _MAIN_C, re.M)
    assert counter is not None, "rom/main.c keeps no file-scope clock-poll counter"
    assert counter.start() < main_at, "the clock-poll counter is a local of main()"

    poll = _function_body("sky_clock_poll")
    gate = re.search(r"g_sky_poll_frames\s*\+\+\s*;\s*if\s*\(\s*g_sky_poll_frames\s*<\s*"
                     r"SKY_CLOCK_POLL_FRAMES\s*\)\s*\{\s*return;\s*\}\s*"
                     r"g_sky_poll_frames\s*=\s*0\s*;", poll)
    assert gate is not None, (
        "sky_clock_poll does not open with the 60-frame counter gate and its reset, "
        "so the clock would be read every frame"
    )
    for read in (r"\btime\s*\(\s*NULL\s*\)", r"\bgmtime\s*\(",
                 r"\bsky_us_eastern_offset_hours\s*\(", r"\bskytime_\w+\s*\("):
        found = re.search(read, poll)
        assert found is not None, f"sky_clock_poll never reaches {read}"
        assert gate.end() < found.start(), (
            f"sky_clock_poll reads the clock or converts a reading ({read}) before "
            "the counter gate, so the poll runs every frame"
        )

    stamp = re.search(r"if\s*\(\s*minute\s*==\s*g_sky_stamp\s*\)\s*\{\s*return;\s*\}", poll)
    dirty = re.search(r"g_sky_dirty\s*=\s*1\s*;", poll)
    assert stamp is not None and dirty is not None, (
        "sky_clock_poll does not compare the reading's minute key against the sky "
        "stamp before setting the dirty flag, so every poll would recompute"
    )
    assert stamp.start() < dirty.start(), (
        "the dirty flag is set before the whole-minute stamp comparison, so the "
        "poll would recompute on every poll of the same minute"
    )
    assert re.search(r"g_sky_stamp\s*=\s*minute\s*;", poll), (
        "the poll does not move the stamp to the minute it applied, so the same "
        "minute would go dirty again on the next poll"
    )

    loop = _frame_loop()
    assert re.search(r"\bsky_clock_poll\s*\(\s*\)\s*;", loop), (
        "the frame loop does not run the clock poll, so the stamp never sees a "
        "new minute"
    )
    assert loop.index("sky_clock_poll();") < loop.index("if (g_sky_dirty)"), (
        "the frame loop does not run the clock poll ahead of the dirty-flag branch, "
        "so the branch would act on the previous frame's flag"
    )
    assert re.search(r"\btime\s*\(\s*NULL\s*\)", loop) is None, (
        "the frame loop reads the clock directly instead of through the "
        "counter-gated poll"
    )
    assert re.search(r"\bgmtime\s*\(", loop) is None, (
        "the frame loop breaks the clock down directly instead of through the "
        "counter-gated poll"
    )

    code = _strip_c_comments(_MAIN_C)
    assert code.count("g_sky_dirty = 1;") == 4, (
        f"rom/main.c sets g_sky_dirty in {code.count('g_sky_dirty = 1;')} places: "
        "the counter-gated poll's minute change, the set-time screen's apply, "
        "the L+R live-time reset and the running clock's EPIC-2 throttle are "
        "the four setters, and no view-only action sets it"
    )
    assert code.count("g_sky_dirty = 0;") == 1, (
        "the dirty flag is cleared somewhere other than the recompute gate"
    )


def test_the_sky_stamp_dirty_flag_and_recompute_counter_drive_the_gate() -> None:
    """The gate's state is file-scope: the minute-resolution sky stamp, the dirty
    flag, the recompute counter and the clock-poll counter are statics declared
    before main(), the boot resolution pins the stamp to the reading it applies,
    and the dirty branch runs the chain, rebuilds the tonight list from g_time
    while the panel is open, clears the flag and invalidates the view cache --
    with the loop's view_cache_refresh following the branch, so the same frame
    rebuilds the screen tables from the new vectors (docs/specs/N64P-7-prd.yaml
    EPIC-4: run the chain once when dirty, then invalidate the view cache)."""
    code = _strip_c_comments(_MAIN_C)
    main_at = code.index("int main(void)")
    for declaration in (r"^static\s+int64_t\s+g_sky_stamp\s*;",
                        r"^static\s+int\s+g_sky_dirty\s*;",
                        r"^static\s+int\s+g_sky_recompute_count\s*;",
                        r"^static\s+uint32_t\s+g_sky_poll_frames\s*;",
                        r"^static\s+int\s+g_tonight_panel_open\s*;",
                        r"^static\s+struct\s+star_tonight_list\s+g_tonight_list\s*;"):
        found = re.search(declaration, code, re.M)
        assert found is not None, (
            f"rom/main.c declares no file-scope {declaration!r}, so the recompute "
            "gate has no state to read"
        )
        assert found.start() < main_at, "the recompute state is a local of main()"

    boot = _time_source_boot()
    assert re.search(r"g_sky_stamp\s*=\s*sky_jd_minute_key\s*\(\s*jd\s*\)\s*;", boot), (
        "time_source_boot does not pin the sky stamp to the reading it applies, so "
        "the first poll would go dirty on the boot instant itself"
    )

    branch = _sky_dirty_branch()
    chain_at = branch.index("sky_recompute_chain();")
    clear_at = branch.index("g_sky_dirty = 0;")
    invalidate_at = branch.index("g_view_cache_valid = 0;")
    assert chain_at < clear_at < invalidate_at, (
        "the dirty branch does not run the chain, clear the flag and invalidate the "
        "view cache in that order, so the flag could outlive the recompute it "
        "asked for"
    )
    assert re.search(
        r"if\s*\(\s*g_tonight_panel_open\s*\)\s*\{\s*"
        r"starfield_tonight_build\s*\(\s*&g_time,\s*&SKY_OBSERVER_BEACON,\s*"
        r"&g_tonight_list\s*\)\s*;\s*\}",
        branch,
    ), (
        "the dirty branch does not rebuild the tonight list from g_time while the "
        "panel is open, so the list would keep the instant the previous recompute "
        "gathered it at"
    )

    loop = _frame_loop()
    assert loop.index("if (g_sky_dirty)") < loop.index("view_cache_refresh();"), (
        "the loop's view_cache_refresh does not follow the dirty-flag branch, so "
        "the invalidated cache would not be rebuilt from the new vectors until a "
        "later frame"
    )


# ---------------------------------------------------------------------------
# The set-time screen gate (docs/specs/N64P-7-prd.yaml EPIC-2 / US-3): the
# pressed-edge Start branch beside the C-down and C-up branches, the file-scope
# edit state it moves, the D-pad block that edits it, the paused clock poll and
# frozen stick pan that keep the drawn sky unchanged while the screen is open,
# the apply that recomputes exactly once and shows the new time in the
# readout, and the screen's own text.  The no-RTC-write half of US-3 is held
# for the whole program by the boot resolution's gate above; the gates here
# hold the set-time paths to it too, because the screen is the one place an
# edited instant could reach a clock.
# ---------------------------------------------------------------------------


def _start_branch() -> str:
    """The whole ``if (pressed.start) { ... }`` branch of the frame loop, comments
    stripped: what one Start press does."""
    loop = _frame_loop()
    match = re.search(r"if\s*\(\s*pressed\.start\s*\)\s*\{", loop)
    assert match is not None, "the frame loop has no if (pressed.start) branch at all"
    return _brace_block(loop, loop.index("{", match.start()))


def test_the_start_branch_opens_and_closes_the_set_time_screen_through_the_transition_api() -> None:
    """docs/specs/N64P-7-prd.yaml EPIC-2 / US-3: Start opens the set-time screen
    and Start closes it, through the same pressed-edge reading the C-down and
    C-up branches use -- the same joypad_get_buttons_pressed snapshot, so one
    press opens or closes the screen exactly once and a button held through
    several frames does it once.  The branch is the open/close pair on the UI
    mode and writes no state of its own: set_time_open seeds the editor,
    set_time_close applies it, and the recompute gate behind the dirty flag
    runs the chain in the closing frame."""
    loop = _frame_loop()
    snapshot = re.search(
        r"pressed\s*=\s*joypad_get_buttons_pressed\s*\(\s*JOYPAD_PORT_1\s*\)\s*;", loop)
    assert snapshot is not None, (
        "the frame loop reads no joypad_get_buttons_pressed snapshot, so the Start "
        "branch has no pressed edge to read"
    )
    start = _start_branch()
    assert loop.index("joypad_get_buttons_pressed") < loop.index("if (pressed.start)"), (
        "the Start branch reads the pressed edge after the snapshot, so one press "
        "would open or close the screen on a frame that already reported the button "
        "as held"
    )
    assert re.search(
        r"if\s*\(\s*g_ui_mode\s*==\s*UI_MODE_SKY\s*\)\s*\{\s*"
        r"set_time_open\s*\(\s*\)\s*;\s*\}\s*"
        r"else\s+if\s*\(\s*g_ui_mode\s*==\s*UI_MODE_SET_TIME\s*\)\s*\{\s*"
        r"set_time_close\s*\(\s*\)\s*;\s*\}",
        start,
    ), (
        f"the Start branch is {start!r} rather than the UI_MODE_SKY open and the "
        "UI_MODE_SET_TIME close, so Start does not open and close the screen"
    )
    for token in ("g_sky_dirty", "g_set_time_local", "g_set_time_offset_hours",
                  "g_applied_local"):
        assert token not in start, (
            f"the Start branch writes {token} itself: the open and the apply own "
            "that state, and a second writer in the branch is a second source of "
            "truth for the edit"
        )


def test_the_dpad_edits_the_cursor_field_while_the_set_time_screen_is_open() -> None:
    """The D-pad block edits only while the screen is open: left and right move
    the cursor across the six fields and wrap over SET_TIME_FIELD_COUNT, up and
    down move the field under the cursor by one whole step through the library's
    wrap helpers, on the same pressed-edge snapshot.  The step function is the
    one caller of the sky_local_step_* family, so the calendar arithmetic stays
    in src/sky/localtime.c where the host harness proves it (the PRD's EPIC-2:
    the wrap rules live in the library, not in the emulator)."""
    loop = _frame_loop()
    match = re.search(
        r"if\s*\(\s*g_ui_mode\s*==\s*UI_MODE_SET_TIME\s*\)\s*\{\s*"
        r"if\s*\(\s*pressed\.d_left\s*\)",
        loop)
    assert match is not None, (
        "the frame loop has no set-time editing block at all, so the D-pad edits "
        "nothing"
    )
    block = _brace_block(loop, loop.index("{", match.start()))
    assert re.search(r"if\s*\(\s*pressed\.d_left\s*\)\s*\{\s*g_set_time_cursor\s*=", block), (
        "the editing block does not move the cursor with D-pad left"
    )
    assert re.search(r"if\s*\(\s*pressed\.d_right\s*\)\s*\{\s*g_set_time_cursor\s*=", block), (
        "the editing block does not move the cursor with D-pad right"
    )
    assert re.search(
        r"if\s*\(\s*pressed\.d_up\s*\)\s*\{\s*set_time_step_field\s*\(\s*1\s*\)\s*;\s*\}",
        block), (
        "the editing block does not step the field up with D-pad up"
    )
    assert re.search(
        r"if\s*\(\s*pressed\.d_down\s*\)\s*\{\s*set_time_step_field\s*\(\s*-1\s*\)\s*;\s*\}",
        block), (
        "the editing block does not step the field down with D-pad down"
    )
    assert "SET_TIME_FIELD_COUNT" in block, (
        "the cursor movement does not wrap over SET_TIME_FIELD_COUNT, so the cursor "
        "walks off the end of the field list"
    )

    step = _function_body("set_time_step_field")
    for call in ("sky_local_step_year", "sky_local_step_month", "sky_local_step_day",
                 "sky_local_step_hour", "sky_local_step_minute",
                 "sky_local_step_offset_hours"):
        assert re.search(rf"\b{call}\s*\(", step), (
            f"set_time_step_field does not reach {call}, so the field under the "
            "cursor does not step through the library's wrap helper"
        )


def test_the_set_time_state_is_file_scope_static() -> None:
    """The mode and the editor's three fields are file-scope statics declared
    before main(), like every other piece of frame-to-frame state: the mode
    opens on UI_MODE_SKY and the three UI modes are named, and no local of
    main() shadows any of them, which would reset the edit every frame."""
    code = _strip_c_comments(_MAIN_C)
    main_at = code.index("int main(void)")
    for declaration in (r"^static\s+int\s+g_ui_mode\s*=\s*UI_MODE_SKY\s*;",
                        r"^static\s+struct\s+sky_local_time\s+g_set_time_local\s*;",
                        r"^static\s+float\s+g_set_time_offset_hours\s*;",
                        r"^static\s+int\s+g_set_time_cursor\s*;"):
        found = re.search(declaration, code, re.M)
        assert found is not None, (
            f"rom/main.c declares no file-scope {declaration!r}, so the set-time "
            "screen has no state to edit"
        )
        assert found.start() < main_at, "the set-time state is a local of main()"
    for mode in ("UI_MODE_SKY", "UI_MODE_SET_TIME", "UI_MODE_TONIGHT"):
        assert re.search(rf"#define\s+{mode}\s+\d+", code), (
            f"rom/main.c does not define {mode}, so the mode state is not the "
            "sky / set_time / tonight trio EPIC-2 names"
        )
    assert re.search(r"\bstruct\s+sky_local_time\s+g_set_time_local\b", code[main_at:]) is None, (
        "g_set_time_local is also a local of main(), which resets the edit every frame"
    )
    assert re.search(r"\bint\s+g_set_time_cursor\b", code[main_at:]) is None, (
        "g_set_time_cursor is also a local of main(), which resets the cursor every frame"
    )
    assert re.search(r"\bfloat\s+g_set_time_offset_hours\b", code[main_at:]) is None, (
        "g_set_time_offset_hours is also a local of main(), which resets the offset "
        "every frame"
    )


def test_the_set_time_screen_leaves_the_sky_unchanged_while_it_is_open() -> None:
    """US-3's first acceptance criterion at source level: the drawn sky is
    unchanged while the screen is open.  The clock poll is paused, so no reading
    applies over the edit and no recompute runs; the stick pan is frozen, so a
    pan moves nothing; opening applies nothing -- no dirty flag, no stamp, no
    g_time write -- and the editor is seeded from the applied reading and the
    session offset.  Closing is the one apply: the applied statics move, the
    instant is built through the library's JD entry points exactly as the boot
    resolution and the poll build theirs, the stamp moves to the edited
    instant's minute, and the dirty flag -- set exactly once -- asks the frame
    loop's gate for exactly one recompute, so the readout's civil reading,
    refreshed from the edited instant, shows the new time.  Neither path
    reaches a clock write: the edited instant lives in RAM only and is lost on
    reset."""
    loop = _frame_loop()

    poll_guard = re.search(
        r"if\s*\(\s*g_ui_mode\s*!=\s*UI_MODE_SET_TIME\s*\)\s*\{\s*sky_clock_poll\s*\(\s*\)\s*;\s*\}",
        loop)
    assert poll_guard is not None, (
        "the frame loop does not pause the clock poll while the set-time screen is "
        "open, so a reading could apply over the edit and recompute the sky while "
        "it is open"
    )
    pan_guard = re.search(
        r"if\s*\(\s*g_ui_mode\s*!=\s*UI_MODE_SET_TIME\s*\)\s*\{\s*"
        r"stick_azimuth\s*=\s*stick_delta_degrees\s*\(\s*inputs\.stick_x,\s*delta_time\s*\)\s*;\s*"
        r"stick_altitude\s*=\s*stick_delta_degrees\s*\(\s*inputs\.stick_y,\s*delta_time\s*\)\s*;\s*\}",
        loop)
    assert pan_guard is not None, (
        "the frame loop does not freeze the stick pan while the set-time screen is "
        "open, so a pan would move the drawn sky while it is open"
    )

    open_body = _function_body("set_time_open")
    assert re.search(r"g_set_time_local\s*=\s*g_applied_local\s*;", open_body), (
        "set_time_open does not seed the editor from the applied reading, so the "
        "screen would not open on what is applied"
    )
    assert re.search(r"g_set_time_offset_hours\s*=\s*g_session_offset_hours\s*;", open_body), (
        "set_time_open does not seed the editor from the session offset"
    )
    assert re.search(r"g_ui_mode\s*=\s*UI_MODE_SET_TIME\s*;", open_body), (
        "set_time_open does not move the mode to UI_MODE_SET_TIME"
    )
    for token in ("g_sky_dirty", "g_sky_stamp", "g_time.", "skytime_"):
        assert token not in open_body, (
            f"set_time_open reaches {token}: opening the screen must apply nothing, "
            "so no recompute can run while it is open"
        )

    close_body = _function_body("set_time_close")
    assert re.search(r"g_applied_local\s*=\s*g_set_time_local\s*;", close_body), (
        "set_time_close does not apply the edited reading to g_applied_local, so "
        "the applied-state fields the stage log and the editor seed name would "
        "not be the edit's"
    )
    assert re.search(r"g_session_offset_hours\s*=\s*g_set_time_offset_hours\s*;", close_body), (
        "set_time_close does not apply the edited offset to the session offset"
    )
    assert re.search(r"\bskytime_jd_from_local\s*\(", close_body), (
        "set_time_close does not build the edited instant through "
        "skytime_jd_from_local, so the applied JD would not be the library's"
    )
    assert re.search(r"g_sky_stamp\s*=\s*sky_jd_minute_key\s*\(\s*jd\s*\)\s*;", close_body), (
        "set_time_close does not move the sky stamp to the edited instant's minute, "
        "so the next poll would go dirty on the instant the screen applied"
    )
    assert close_body.count("g_sky_dirty = 1;") == 1, (
        "set_time_close does not set the dirty flag exactly once, so closing the "
        "screen would not recompute exactly once"
    )
    assert re.search(r"g_ui_mode\s*=\s*UI_MODE_SKY\s*;", close_body), (
        "set_time_close does not return the mode to UI_MODE_SKY"
    )
    for body in (open_body, close_body):
        for token in ("rtc_set", "rtc_set_source", "rtc_get", "settimeofday"):
            assert re.search(rf"\b{token}\s*\(", body) is None, (
                f"the set-time screen reaches {token}(): US-3 keeps the ROM off the "
                "clock's write side, so an edited instant is lost on reset"
            )


def test_the_c_toggles_are_inert_while_the_set_time_screen_is_open() -> None:
    """US-3's first acceptance criterion's other half, for the two sky toggles:
    the drawn sky is unchanged while the screen is open.  The C-down and C-up
    branches are the frame loop's only writers of the drawn sky's toggles --
    g_lines_on plus the view-cache invalidation behind it, and the label tier --
    so a press over the edit would change visible lines or labels on the sky
    still drawn behind the screen.  Both branches therefore guard their write
    with ``g_ui_mode != UI_MODE_SET_TIME``, and the write happens inside that
    guard and nowhere else in the branch."""
    for name, branch, write in (("C-down", _c_down_branch(), "g_lines_on"),
                                ("C-up", _c_up_branch(), "g_label_tier")):
        guard = re.search(
            r"if\s*\(\s*g_ui_mode\s*!=\s*UI_MODE_SET_TIME\s*\)\s*\{", branch)
        assert guard is not None, (
            f"the {name} branch is not guarded on the set-time mode, so pressing "
            "that button while the set-time screen is open changes the drawn sky "
            "(US-3: the sky is unchanged while the screen is open)"
        )
        guarded = _brace_block(branch, branch.index("{", guard.start()))
        assert re.search(rf"\b{write}\b", guarded), (
            f"the {name} branch's set-time guard does not contain the {write} "
            "write, so the guard does not gate the toggle"
        )
        assert not re.search(rf"\b{write}\b", branch.replace(guarded, "", 1)), (
            f"the {name} branch writes {write} outside the set-time guard, so the "
            "toggle still reaches the drawn sky while the screen is open"
        )


def test_the_set_time_screen_shows_the_edited_fields_offset_and_dst() -> None:
    """US-3's screen content: the edited local fields, the field under the
    cursor, the session offset with its provenance -- build default or session
    override -- and the DST state and applied offset the edited reading will
    get, read from the library's own rule and not restated.  The screen prints
    in the text stage between the labels and the readouts, so the readouts stay
    the last text written and the applied instant stays readable beside the
    edit, and every line starts below the reserved readout rectangle's bottom
    bound src/render/starfield.h declares, so the screen and the readouts never
    share a pixel."""
    draw = _function_body("draw_set_time_screen")
    for field in ("g_set_time_local.year", "g_set_time_local.month", "g_set_time_local.day",
                  "g_set_time_local.hour", "g_set_time_local.minute"):
        assert field in draw, (
            f"the set-time screen does not show {field}, so the edited local fields "
            "are not fully on screen"
        )
    assert "g_set_time_offset_hours" in draw, (
        "the set-time screen does not show the edited session offset"
    )
    assert "SKY_UTC_OFFSET_DEFAULT" in draw, (
        "the set-time screen does not compare the offset with the build default, so "
        "it cannot name the offset's provenance"
    )
    assert re.search(r"sky_us_eastern_offset_hours\s*\(\s*&g_set_time_local\s*\)", draw), (
        "the set-time screen does not read the DST state of the edited reading from "
        "the library's own rule"
    )
    assert "SKY_DST_OFFSET_HOURS" in draw, (
        "the set-time screen does not name the DST offset it applies, so the applied "
        "offset is not on screen"
    )

    loop = _frame_loop()
    call = re.search(
        r"if\s*\(\s*g_ui_mode\s*==\s*UI_MODE_SET_TIME\s*\)\s*\{\s*"
        r"draw_set_time_screen\s*\(\s*\)\s*;\s*\}",
        loop)
    assert call is not None, (
        "the frame loop does not draw the set-time screen while the screen is open"
    )
    assert loop.index("draw_labels();") < call.start(), (
        "the set-time screen prints before the label stage, so a label can land "
        "over it with no later text to win the collision"
    )
    readout = re.search(
        r'rdpq_text_printf\(\s*NULL,\s*STARS_PANEL_FONT_ID,\s*'
        r'\(int\)readout_x,\s*\(int\)readout_instant_y,', loop)
    assert readout is not None, "the frame loop prints no time-source readout at all"
    assert call.end() < readout.start(), (
        "the set-time screen prints after the time-source readout, so the readout "
        "is no longer the last text written"
    )

    bound = _define_number(STARFIELD_H.read_text(encoding="utf-8"),
                           "STARFIELD_LABEL_RESERVED_MAX_Y", STARFIELD_H)
    panel = re.search(
        r"rdpq_fill_rectangle\(\s*([0-9.]+)f?\s*,\s*([0-9.]+)f?\s*,\s*"
        r"([0-9.]+)f?\s*,\s*([0-9.]+)f?\s*\)",
        draw)
    assert panel is not None, "the set-time screen draws no background panel"
    assert float(panel.group(2)) > bound, (
        f"the panel starts at y {panel.group(2)}, inside the reserved readout "
        f"rectangle's band below y {bound:g}, so the screen and the readouts share pixels"
    )
    for baseline in re.findall(
            r"rdpq_text_printf\(\s*NULL,\s*STARS_FONT_ID,\s*\d+,\s*(\d+),", draw):
        assert int(baseline) > bound, (
            f"the screen prints a line at baseline {baseline}, inside the reserved "
            f"readout rectangle's band below y {bound:g}"
        )


# ---------------------------------------------------------------------------
# The tonight panel gate (docs/specs/N64P-7-prd.yaml EPIC-3 / US-5): the
# pressed-edge Z and A branches beside Start, the open/close pair that gathers
# the list once on open and leaves the drawn sky alone, the aim that writes
# g_view through starfield_view_aim and nothing else, the list that is built
# on open and on recompute while open but never per frame, the panel's rows
# and its empty-list reason line inside a reserved rectangle below the
# readouts, and the D-pad cursor move with its paging.  The gathering's own
# rules -- the gate, the ordering, the cap and the compass names -- are held
# by the render harness over src/render/starfield.c; what these gates hold is
# the ROM's wiring to them.
# ---------------------------------------------------------------------------


def _z_branch() -> str:
    """The whole ``if (pressed.z) { ... }`` branch of the frame loop, comments
    stripped: what one Z press does."""
    loop = _frame_loop()
    match = re.search(r"if\s*\(\s*pressed\.z\s*\)\s*\{", loop)
    assert match is not None, "the frame loop has no if (pressed.z) branch at all"
    return _brace_block(loop, loop.index("{", match.start()))


def _a_branch() -> str:
    """The whole ``if (pressed.a) { ... }`` branch of the frame loop, comments
    stripped: what one A press does."""
    loop = _frame_loop()
    match = re.search(r"if\s*\(\s*pressed\.a\s*\)\s*\{", loop)
    assert match is not None, "the frame loop has no if (pressed.a) branch at all"
    return _brace_block(loop, loop.index("{", match.start()))


def _tonight_dpad_block() -> str:
    """The ``if (g_ui_mode == UI_MODE_TONIGHT) { ... }`` D-pad block of the
    frame loop, comments stripped: what the D-pad does while the panel is
    open."""
    loop = _frame_loop()
    match = re.search(
        r"if\s*\(\s*g_ui_mode\s*==\s*UI_MODE_TONIGHT\s*\)\s*\{\s*"
        r"if\s*\(\s*pressed\.d_up\s*\)", loop)
    assert match is not None, (
        "the frame loop has no tonight D-pad block at all, so the list's "
        "cursor moves on nothing"
    )
    return _brace_block(loop, loop.index("{", match.start()))


def test_the_z_branch_opens_and_closes_the_tonight_panel_without_disturbing_the_field() -> None:
    """docs/specs/N64P-7-prd.yaml EPIC-3 / US-5: Z toggles the tonight panel
    beside Start, on the same joypad_get_buttons_pressed snapshot the C-down,
    C-up and Start branches read, so one press opens or closes the panel
    exactly once and a button held through several frames does it once.  The
    branch is the open/close pair on the UI mode and writes no state of its
    own: tonight_open gathers the list once and tonight_close shuts it, and
    neither touches the look direction, the view cache, the sky stamp or the
    dirty flag -- the star field keeps drawing behind the panel exactly as it
    drew before the press, which is also why no mode gate may wrap the star
    or body draw stages."""
    loop = _frame_loop()
    start = re.search(r"if\s*\(\s*pressed\.start\s*\)\s*\{", loop)
    z = re.search(r"if\s*\(\s*pressed\.z\s*\)\s*\{", loop)
    assert start is not None and z is not None, (
        "the frame loop has no Start or Z branch at all"
    )
    assert loop.index("joypad_get_buttons_pressed") < z.start(), (
        "the Z branch reads the pressed edge before the snapshot, so one press "
        "would toggle on a frame that already reported the button as held"
    )
    assert start.start() < z.start(), (
        "the Z branch does not sit beside the Start branch, so the two "
        "open/close controls are not in the documented frame-loop order"
    )

    branch = _z_branch()
    assert re.search(
        r"if\s*\(\s*g_ui_mode\s*==\s*UI_MODE_SKY\s*\)\s*\{\s*"
        r"tonight_open\s*\(\s*\)\s*;\s*\}\s*"
        r"else\s+if\s*\(\s*g_ui_mode\s*==\s*UI_MODE_TONIGHT\s*\)\s*\{\s*"
        r"tonight_close\s*\(\s*\)\s*;\s*\}",
        branch,
    ), (
        f"the Z branch is {branch!r} rather than the UI_MODE_SKY open and the "
        "UI_MODE_TONIGHT close, so Z does not toggle the tonight panel"
    )
    for token in ("g_sky_dirty", "g_sky_stamp", "g_time", "g_view",
                  "starfield_tonight_build"):
        assert token not in branch, (
            f"the Z branch reaches {token} itself: the open and the close own "
            "the panel's state, and a sky or view write in the toggle branch "
            "is the disturbance US-5 rules out"
        )

    open_body = _function_body("tonight_open")
    close_body = _function_body("tonight_close")
    assert re.search(
        r"starfield_tonight_build\s*\(\s*&g_time,\s*&SKY_OBSERVER_BEACON,\s*"
        r"&g_tonight_list\s*\)\s*;", open_body), (
        "tonight_open does not gather the list through "
        "starfield_tonight_build(&g_time, &SKY_OBSERVER_BEACON, "
        "&g_tonight_list), so the panel would open on a list the open never "
        "built"
    )
    for body, name, mode, flag in ((open_body, "open", "UI_MODE_TONIGHT", "1"),
                                   (close_body, "close", "UI_MODE_SKY", "0")):
        assert re.search(rf"g_tonight_panel_open\s*=\s*{flag}\s*;", body), (
            f"tonight_{name} does not move g_tonight_panel_open with the mode, "
            "so the recompute gate and the panel would disagree about whether "
            "it is open"
        )
        assert re.search(rf"g_ui_mode\s*=\s*{mode}\s*;", body), (
            f"tonight_{name} does not move the mode to {mode}"
        )
        for token in ("g_view", "g_view_cache_valid", "g_sky_dirty", "g_sky_stamp"):
            assert token not in body, (
                f"tonight_{name} writes {token}: the panel is an overlay on the "
                "drawn field, and the toggle must leave the sky and the view "
                "exactly as they were"
            )
        assert re.search(r"g_time\s*\.\s*\w+\s*=", body) is None, (
            f"tonight_{name} writes g_time: the gathering reads the applied "
            "instant, it never moves it"
        )
    assert re.search(r"g_tonight_cursor\s*=\s*0\s*;", open_body), (
        "tonight_open does not reset the cursor, so a reopened panel would "
        "select the row the last visit left on it"
    )
    assert re.search(r"g_tonight_page\s*=\s*0\s*;", open_body), (
        "tonight_open does not reset the page, so a reopened panel could open "
        "mid-list on a page the new list never reached"
    )

    code = _strip_c_comments(_MAIN_C)
    for call in ("tonight_open();", "tonight_close();"):
        assert code.count(call) == 1, (
            f"rom/main.c calls {call} {code.count(call)} times: the Z branch is "
            "the one caller of each, and a second caller is a second toggle"
        )
    assert re.search(r"if\s*\(\s*g_ui_mode[^)]*\)\s*\{\s*draw_stars\s*\(", loop) is None, (
        "the frame loop gates draw_stars on the UI mode: the star field must "
        "keep drawing behind the open panel, which is what Z toggles over it"
    )


def test_the_a_branch_aims_the_view_through_starfield_view_aim_and_nothing_else() -> None:
    """docs/specs/N64P-7-prd.yaml EPIC-3 / US-5: A turns the view to the
    selected entry -- the entry's own altitude and azimuth into g_view through
    starfield_view_aim, the render layer's aim helper that keeps the documented
    view ranges -- and invalidates the view cache so the field recentres on it
    in the same frame.  It sits beside the Z branch in the documented order
    (Start, then Z, then A), acts only while the panel is open on a list that
    holds a row, and is the view-only action US-6 names: it never writes the
    sky stamp or the dirty flag, so aiming never triggers a recompute.  And it
    is the only selection write to g_view in the program: no line of rom/main.c
    assigns a view field directly, and starfield_view_aim is called exactly
    once, in this branch."""
    loop = _frame_loop()
    start = re.search(r"if\s*\(\s*pressed\.start\s*\)\s*\{", loop)
    z = re.search(r"if\s*\(\s*pressed\.z\s*\)\s*\{", loop)
    a = re.search(r"if\s*\(\s*pressed\.a\s*\)\s*\{", loop)
    assert start is not None and z is not None and a is not None, (
        "the frame loop has no Start, Z or A branch at all"
    )
    assert loop.index("joypad_get_buttons_pressed") < a.start(), (
        "the A branch reads the pressed edge before the snapshot, so one press "
        "would aim on a frame that already reported the button as held"
    )
    assert start.start() < z.start() < a.start(), (
        "the A branch does not sit in the documented frame-loop order beside "
        "Start and Z"
    )

    branch = _a_branch()
    assert re.search(
        r"g_ui_mode\s*==\s*UI_MODE_TONIGHT\s*&&\s*g_tonight_list\.count\s*>\s*0",
        branch), (
        f"the A branch is {branch!r} rather than the panel-open and non-empty "
        "list it acts on, so A could aim at a selection the panel does not show"
    )
    assert re.search(
        r"starfield_view_aim\s*\(\s*entry->altitude_degrees\s*,\s*"
        r"entry->azimuth_degrees\s*,\s*&g_view\s*\)\s*;",
        branch), (
        "the A branch does not aim g_view at the selected entry's own altitude "
        "and azimuth through starfield_view_aim, so the field would not "
        "recentre on the selection"
    )
    assert re.search(r"g_view_cache_valid\s*=\s*0\s*;", branch), (
        "the A branch does not invalidate the view cache, so the aimed view "
        "would not re-project the field until some later action moved it"
    )
    for token in ("g_sky_dirty", "g_sky_stamp"):
        assert token not in branch, (
            f"the A branch writes {token}: aiming is a view-only action "
            "(docs/specs/N64P-7-prd.yaml US-6), and a dirty write would make "
            "one press recompute the sky"
        )

    code = _strip_c_comments(_MAIN_C)
    assert code.count("starfield_view_aim") == 1, (
        f"rom/main.c reaches starfield_view_aim {code.count('starfield_view_aim')} "
        "times: the A branch is the one selection write to g_view, and a second "
        "caller is a second aim path the gate cannot see"
    )
    assert re.search(r"g_view\s*\.\s*(azimuth|altitude)_degrees\s*=(?!=)", code) is None, (
        "rom/main.c assigns a g_view field directly: the look direction moves "
        "only through starfield_apply_view and starfield_view_aim, the two "
        "helpers that keep the documented view ranges"
    )


def test_the_tonight_list_is_built_on_open_and_on_recompute_never_per_frame() -> None:
    """docs/specs/N64P-7-prd.yaml EPIC-3 / US-5 and EPIC-4: the list is built
    by starfield_tonight_build in exactly two places -- once by tonight_open,
    the open path, and once by the recompute gate's rebuild while the panel is
    open, so the list reflects the newest applied instant -- and nowhere else:
    the frame loop's only occurrence is the one inside the dirty-flag branch,
    behind the flag and behind g_tonight_panel_open, so an idle frame with the
    panel open reaches no gathering call, and the Z branch reaches the builder
    only through tonight_open.  The list is the static g_tonight_list the
    builder was given, never a copy or a table the precompute chain reads."""
    code = _strip_c_comments(_MAIN_C)
    assert code.count("starfield_tonight_build(") == 2, (
        f"rom/main.c calls starfield_tonight_build {code.count('starfield_tonight_build(')} "
        "times: tonight_open's build on the open path and the recompute gate's "
        "rebuild while the panel is open are the two, and a third caller -- or "
        "one in the frame loop's ungated path -- builds the list per frame"
    )

    open_body = _function_body("tonight_open")
    assert open_body.count("starfield_tonight_build(") == 1, (
        "tonight_open does not build the list exactly once, so the open path "
        "either skips the gather or gathers it twice"
    )
    assert code.index("static void tonight_open(void)") < code.index("int main(void)"), (
        "tonight_open is not defined ahead of main(), so the Z branch would "
        "call it before the file has seen it"
    )

    dirty = _sky_dirty_branch()
    assert dirty.count("starfield_tonight_build(") == 1, (
        "the dirty-flag branch does not rebuild the tonight list exactly once"
    )
    assert re.search(
        r"if\s*\(\s*g_tonight_panel_open\s*\)\s*\{\s*"
        r"starfield_tonight_build\s*\(\s*&g_time,\s*&SKY_OBSERVER_BEACON,\s*"
        r"&g_tonight_list\s*\)\s*;\s*\}",
        dirty), (
        "the recompute gate does not rebuild the list into g_tonight_list "
        "while the panel is open, so the list would keep the instant the "
        "previous build gathered it at"
    )

    loop = _frame_loop()
    assert loop.count("starfield_tonight_build(") == 1, (
        "the frame loop reaches starfield_tonight_build more than once: the "
        "dirty branch's rebuild is the one occurrence a frame may have"
    )
    assert loop.replace(dirty, "").count("starfield_tonight_build(") == 0, (
        "the frame loop calls starfield_tonight_build outside the dirty-flag "
        "branch: an idle frame with the panel open would gather the list every "
        "frame instead of only when the sky recomputes"
    )
    assert "starfield_tonight_build" not in _z_branch(), (
        "the Z branch calls starfield_tonight_build itself instead of through "
        "tonight_open, so the open path and the toggle branch build separately"
    )


def test_the_tonight_panel_draws_the_cursor_row_and_the_empty_list_reason() -> None:
    """docs/specs/N64P-7-prd.yaml EPIC-3 / US-5: the panel is the existing
    rdpq text stage's -- one opaque reserved rectangle and one line per entry
    -- inside a rectangle that never reaches into the reserved readout band
    the frame-time and time-source readouts own, with the name, the compass
    point and the whole-degree altitude of each row and the cursor marker on
    the selected one.  An empty list draws the builder's reason string in
    place of rows, never a blank panel: the count-of-zero branch prints
    g_tonight_list.reason and returns before the row loop.  The stage prints
    after the labels and before the readouts, so the readouts stay the last
    text written and win any residual collision."""
    draw = _function_body("draw_tonight_panel")

    reason = re.search(
        r"if\s*\(\s*g_tonight_list\.count\s*<=\s*0\s*\)\s*\{[^{}]*\}", draw)
    assert reason is not None, (
        "draw_tonight_panel has no count-of-zero branch, so an empty list "
        "would draw a blank panel instead of the builder's reason"
    )
    assert "g_tonight_list.reason" in reason.group(0), (
        "the empty-list branch does not print g_tonight_list.reason, so the "
        "panel would show no deterministic reason string"
    )
    assert re.search(r"return\s*;", reason.group(0)), (
        "the empty-list branch does not return before the row loop, so the "
        "reason line and rows could both print on one frame"
    )

    assert '"%s%-15s %s %3d deg"' in draw, (
        "draw_tonight_panel does not print the row format -- cursor marker, "
        "name, compass point and whole-degree altitude -- the US-5 rows are"
    )
    for field in ("entry->name", "entry->direction", "(int)entry->altitude_degrees"):
        assert field in draw, (
            f"the panel's rows do not print {field}, so a row is missing the "
            "name, the compass point or the integer altitude of its entry"
        )
    assert re.search(r"index\s*==\s*g_tonight_cursor\s*\?\s*\"> \"\s*:\s*\"  \"", draw), (
        "the panel does not mark the cursor's row, so the selection is not "
        "visible on the list"
    )
    assert "g_tonight_page" in draw and "TONIGHT_PANEL_VISIBLE_ROWS" in draw, (
        "the panel does not walk the page's window of TONIGHT_PANEL_VISIBLE_ROWS "
        "rows, so a list longer than the rectangle would walk off the panel"
    )

    bound = _define_number(STARFIELD_H.read_text(encoding="utf-8"),
                           "STARFIELD_LABEL_RESERVED_MAX_Y", STARFIELD_H)
    for name in ("TONIGHT_PANEL_Y0", "TONIGHT_PANEL_HEADER_Y", "TONIGHT_PANEL_ROW_Y0"):
        value = _define_number(_MAIN_C, name, ROM_MAIN)
        assert value > bound, (
            f"rom/main.c places the panel at {name} {value:g}, inside the "
            f"reserved readout rectangle's band below y {bound:g}, so the panel "
            "and the readouts share pixels"
        )
    last_row = (_define_number(_MAIN_C, "TONIGHT_PANEL_ROW_Y0", ROM_MAIN)
                + (int(_define_number(_MAIN_C, "TONIGHT_PANEL_VISIBLE_ROWS", ROM_MAIN)) - 1)
                * _define_number(_MAIN_C, "TONIGHT_PANEL_ROW_PITCH", ROM_MAIN))
    assert _define_number(_MAIN_C, "TONIGHT_PANEL_Y1", ROM_MAIN) > last_row, (
        "the panel's rectangle does not reach below its last visible row's "
        "baseline, so the bottom row would print off the panel"
    )

    loop = _frame_loop()
    call = re.search(
        r"if\s*\(\s*g_ui_mode\s*==\s*UI_MODE_TONIGHT\s*\)\s*\{\s*"
        r"draw_tonight_panel\s*\(\s*\)\s*;\s*\}",
        loop)
    assert call is not None, (
        "the frame loop does not draw the tonight panel while the panel is open"
    )
    assert loop.index("draw_labels();") < call.start(), (
        "the tonight panel prints before the label stage, so a label can land "
        "over it with no later text to win the collision"
    )
    for readout in (
            r'rdpq_text_printf\(\s*NULL,\s*STARS_PANEL_FONT_ID,\s*'
            r'\(int\)readout_x,\s*\(int\)readout_instant_y,',
            r'rdpq_text_printf\(\s*NULL,\s*STARS_PANEL_FONT_ID,\s*'
            r'\(int\)readout_x,\s*\(int\)readout_frame_y,'):
        found = re.search(readout, loop)
        assert found is not None, "the frame loop prints no readout line at all"
        assert call.end() < found.start(), (
            "the tonight panel prints after a readout, so the readout is no "
            "longer the last text written"
        )


def test_the_tonight_dpad_moves_the_cursor_and_pages_the_window() -> None:
    """docs/specs/N64P-7-prd.yaml EPIC-3 / US-5: the D-pad moves the list's
    cursor while the panel is open -- up and down one row per press on the
    same pressed-edge snapshot as every other branch -- and pages the window
    when the list runs longer than the visible rows, so the cursor is always a
    row the panel shows marked.  The paging and the clamping are one fit
    function, called after every move and after the recompute gate's rebuild,
    because a rebuild can shrink the count under a cursor that stood near its
    end; it clamps at both list ends, keeps the cursor inside the page's
    window, never pages past the last window the list can show, and parks both
    numbers at zero on an empty list.  The cursor, the page and the visible-row
    count are file-scope statics and defines before main(), and the visible
    rows are fewer than the list's capacity, which is what makes paging
    reachable at all."""
    block = _tonight_dpad_block()
    assert re.search(r"if\s*\(\s*pressed\.d_up\s*\)\s*\{\s*"
                     r"g_tonight_cursor--\s*;\s*"
                     r"tonight_fit_cursor\s*\(\s*\)\s*;\s*\}", block), (
        "the tonight D-pad block does not move the cursor up one row per press "
        "and fit it, so D-pad up does not walk the selection"
    )
    assert re.search(r"if\s*\(\s*pressed\.d_down\s*\)\s*\{\s*"
                     r"g_tonight_cursor\+\+\s*;\s*"
                     r"tonight_fit_cursor\s*\(\s*\)\s*;\s*\}", block), (
        "the tonight D-pad block does not move the cursor down one row per "
        "press and fit it, so D-pad down does not walk the selection"
    )
    assert "pressed.d_left" not in block and "pressed.d_right" not in block, (
        "the tonight D-pad block reads the horizontal edges: the list pages "
        "and walks vertically, and the left/right cursor move belongs to the "
        "set-time editor alone"
    )

    fit = _function_body("tonight_fit_cursor")
    assert re.search(r"if\s*\(\s*count\s*<=\s*0\s*\)\s*\{[^{}]*\}", fit), (
        "tonight_fit_cursor has no empty-list branch, so an empty list would "
        "leave the cursor and page pointing at rows that do not exist"
    )
    assert re.search(r"g_tonight_cursor\s*>\s*count\s*-\s*1", fit), (
        "tonight_fit_cursor does not clamp the cursor at the list's last row"
    )
    assert "TONIGHT_PANEL_VISIBLE_ROWS" in fit, (
        "tonight_fit_cursor does not page over TONIGHT_PANEL_VISIBLE_ROWS, so "
        "a list longer than the window would walk the cursor off the panel"
    )
    assert re.search(r"g_tonight_page\s*>\s*last_page", fit), (
        "tonight_fit_cursor does not clamp the page at the last window the "
        "list can show, so a shrunk list could leave the panel on empty rows"
    )

    dirty = _sky_dirty_branch()
    assert re.search(r"tonight_fit_cursor\s*\(\s*\)\s*;", dirty), (
        "the recompute gate does not fit the cursor and page after the "
        "rebuild, so a rebuild that shrank the list would leave the cursor "
        "past its end until the next D-pad press"
    )

    code = _strip_c_comments(_MAIN_C)
    main_at = code.index("int main(void)")
    for declaration in (r"^static\s+int\s+g_tonight_cursor\s*;",
                        r"^static\s+int\s+g_tonight_page\s*;"):
        found = re.search(declaration, code, re.M)
        assert found is not None, (
            f"rom/main.c declares no file-scope {declaration!r}, so the panel's "
            "selection state is a local of main() and resets every frame"
        )
        assert found.start() < main_at, "the tonight selection state is a local of main()"
    visible = int(_define_number(_MAIN_C, "TONIGHT_PANEL_VISIBLE_ROWS", ROM_MAIN))
    capacity = int(_define_number(STARFIELD_H.read_text(encoding="utf-8"),
                                  "STARFIELD_TONIGHT_CAPACITY", STARFIELD_H))
    assert visible < capacity, (
        f"TONIGHT_PANEL_VISIBLE_ROWS is {visible}, not fewer than the list's "
        f"capacity {capacity}, so the list never exceeds the window and the "
        "paging the PRD names is unreachable"
    )
    assert visible >= 1, (
        "TONIGHT_PANEL_VISIBLE_ROWS is under one row, so the panel would show "
        "no entries at all"
    )


# ---------------------------------------------------------------------------
# The N64P-7 source gates the bead rom-source-gates extends: the frame loop's
# new stages and branches named in order (the token-order gate above carries
# them), the pressed-edge one-flip-per-press pattern for Start, Z and A read
# from joypad.h, the rtc.h / time.h includes confined to rom/main.c, no RTC
# write symbol anywhere in the ROM's sources, and the SKY_UTC_OFFSET_DEFAULT
# define read by the ROM.  sky_recompute_chain as the named precompute wrapper
# called at startup and from the dirty-flag block is held by the recompute
# gate above, whose two calls the token-order gate names among the stages.
# ---------------------------------------------------------------------------


@pytest.mark.skipif(not JOYPAD_HEADER.is_file(), reason=f"{JOYPAD_HEADER} is not installed")
def test_the_start_z_and_a_branches_read_the_pressed_edge_joypad_h_declares() -> None:
    """docs/specs/N64P-7-prd.yaml EPIC-2 / US-3 and EPIC-3 / US-5: Start, Z and A
    each act once per press because the frame loop reads them from the transition
    edge /opt/libdragon-src/include/joypad.h declares -- joypad_get_buttons_pressed
    reports the buttons that went from released to pressed since the joypads were
    last read, and joypad_buttons_t carries the a, z and start bits the branches
    condition on.  One snapshot per frame, taken after joypad_poll and ahead of all
    three branches, is what makes one press one flip: a button held through several
    frames reports as held rather than as pressed on the later frames, so the
    branches fire once.  A branch rewritten on the level-based reads --
    joypad_get_buttons, joypad_get_buttons_held or joypad_get_buttons_released --
    fires on every frame of the hold instead, which is the regression this gate
    fails on."""
    header = JOYPAD_HEADER.read_text(encoding="utf-8")
    assert re.search(r"joypad_buttons_t\s+joypad_get_buttons_pressed\s*\(\s*"
                     r"joypad_port_t\s+\w+\s*\)\s*;", header), (
        f"{JOYPAD_HEADER} does not declare joypad_get_buttons_pressed returning "
        "joypad_buttons_t"
    )
    assert "buttons that were pressed since the last" in header, (
        f"{JOYPAD_HEADER} no longer documents joypad_get_buttons_pressed as the "
        "transition read, which is what makes one press one flip"
    )
    buttons = header[header.index("typedef union joypad_buttons_u"):]
    buttons = buttons[:buttons.index("joypad_buttons_t;")]
    for bit in ("a", "z", "start"):
        assert re.search(rf"unsigned\s+{bit}\s*:\s*1\s*;", buttons), (
            f"{JOYPAD_HEADER} no longer declares the {bit} bit of joypad_buttons_t, "
            "so the branch that reads it has no pressed edge to condition on"
        )

    loop = _frame_loop()
    assert len(re.findall(r"joypad_get_buttons_pressed\s*\(", loop)) == 1, (
        "the frame loop reads the transition buttons more than once per frame, so "
        "the branches no longer share the one snapshot the one-flip-per-press "
        "pattern is built on"
    )
    assert loop.index("joypad_poll();") < loop.index("joypad_get_buttons_pressed"), (
        "the transition read comes before joypad_poll, so the branches would read "
        "the previous frame's edge rather than this frame's"
    )
    for button in ("start", "z", "a"):
        branch = re.search(rf"if\s*\(\s*pressed\.{button}\s*\)\s*\{{", loop)
        assert branch is not None, (
            f"the frame loop has no if (pressed.{button}) branch, so the {button} "
            "button acts on nothing"
        )
        assert loop.index("joypad_get_buttons_pressed") < branch.start(), (
            f"the {button} branch reads the pressed edge after the snapshot, so one "
            "press would act on a frame that already reported the button as held"
        )
    for level in ("joypad_get_buttons_held", "joypad_get_buttons_released",
                  "joypad_get_buttons"):
        assert re.search(rf"\b{level}\s*\(", loop) is None, (
            f"the frame loop reads the level-based {level}, which cannot tell a new "
            "press from a held button: the branch would fire on every frame of the "
            "hold instead of once per press"
        )


def test_the_rtc_and_time_includes_are_confined_to_rom_main_c() -> None:
    """The clock the boot resolution reads is named by two headers -- rtc.h the
    init/source/error API and time.h the time()/gmtime() reading beside it -- and
    both includes live in rom/main.c alone: no src/ library file pulls a console
    clock header (the library's own gate in tests/test_c_source_rules.py forbids
    the OS and console headers there, which is what keeps src/sky host-testable),
    and no other ROM file reaches the clock behind time_source_boot's back.  A
    second includer is a second reader of a clock the PRD resolves once."""
    sources = sorted([*ROOT.glob("rom/**/*.c"), *ROOT.glob("rom/**/*.h"),
                      *ROOT.glob("src/**/*.c"), *ROOT.glob("src/**/*.h")])
    assert ROM_MAIN in sources, "the gate does not see rom/main.c, so the rule is vacuous"
    for path in sources:
        text = path.read_text(encoding="utf-8")
        for header in ("rtc.h", "time.h"):
            included = re.search(rf'#\s*include\s*[<"]{re.escape(header)}[>"]', text)
            if included is not None:
                assert path == ROM_MAIN, (
                    f"{path} includes {header}: the clock headers belong to the boot "
                    "resolution in rom/main.c alone"
                )
    for header in ("rtc.h", "time.h"):
        assert re.search(rf"#\s*include\s*<\s*{re.escape(header)}\s*>", _MAIN_C), (
            f"rom/main.c no longer includes {header}, so the clock headers are "
            "confined to the one file that does not include them"
        )


@pytest.mark.skipif(not RTC_HEADER.is_file(), reason=f"{RTC_HEADER} is not installed")
def test_no_rtc_write_symbol_appears_in_any_rom_source() -> None:
    """docs/specs/N64P-7-prd.yaml's error_handling_rules keep the ROM off the
    clock's write side -- no settimeofday, no rtc_set_source, no RTC write API --
    so an applied reading is the clock's and not the ROM's, a reset returns to the
    same source, and the set-time screen's edit lives in RAM only.  The write side
    is read out of rtc.h rather than restated here: every rtc_ function the header
    declares whose name carries a setter, plus the settimeofday hook the header
    names as the POSIX write path rtc_init installs.  None of them appears as a
    call in any source the ROM is built from -- rom/main.c's boot resolution, a
    src/ library file, or one of their headers -- and the boot resolution's gate
    above holds rom/main.c to the same rule for the whole program."""
    header = RTC_HEADER.read_text(encoding="utf-8")
    writers = sorted(set(re.findall(r"\b(rtc_set\w*)\s*\(", header)))
    assert writers, f"{RTC_HEADER} declares no rtc_set* write API, so this gate is vacuous"
    assert "settimeofday" in header, (
        f"{RTC_HEADER} no longer names the settimeofday hook rtc_init installs, so "
        "the PRD's write-side list has no POSIX half to read"
    )
    writers.append("settimeofday")

    sources = sorted([*ROOT.glob("rom/**/*.c"), *ROOT.glob("rom/**/*.h"),
                      *ROOT.glob("src/**/*.c"), *ROOT.glob("src/**/*.h")])
    assert ROM_MAIN in sources, "the gate does not see rom/main.c, so the rule is vacuous"
    for path in sources:
        code = _strip_c_comments(path.read_text(encoding="utf-8"))
        for writer in writers:
            assert re.search(rf"\b{writer}\s*\(", code) is None, (
                f"{path} calls {writer}(): the PRD keeps the ROM off the clock's "
                "write side, so an applied reading stays the clock's and the "
                "set-time screen's edit lives in RAM only"
            )


def test_the_utc_offset_default_define_is_read_by_the_session_offset() -> None:
    """N64P-7's Decision: the session's default UTC offset has one source,
    SKY_UTC_OFFSET_DEFAULT -- the define the rom/Makefile knob feeds as
    -DSKY_UTC_OFFSET_DEFAULT, carried by the #ifndef fallback that gives the
    default build its -5 for a compile that never saw the Makefile.  The gate
    reads the define's number out of rom/main.c rather than restating it, keeps
    the fallback inside the real-world UTC offset band, and holds the
    session-offset static to the define as its initialiser: the set-time screen
    overrides the session offset in RAM only, never the define, and a session
    offset that opens on a second literal is a default the knob does not move.
    The knob's own stamps and the Makefile's default number are held by
    tests/test_utc_offset_knob.py; what this gate adds is that the ROM reads the
    define."""
    fallback = re.search(
        r"#\s*ifndef\s+SKY_UTC_OFFSET_DEFAULT\s*\n\s*"
        r"#\s*define\s+SKY_UTC_OFFSET_DEFAULT\s*\(\s*(-?[0-9.]+)f?\s*\)\s*\n\s*#\s*endif",
        _MAIN_C,
    )
    assert fallback is not None, (
        "rom/main.c does not carry the #ifndef SKY_UTC_OFFSET_DEFAULT fallback, so "
        "a compile that never saw rom/Makefile would have no default session offset"
    )
    value = float(fallback.group(1))
    assert -12.0 <= value <= 14.0, (
        f"the SKY_UTC_OFFSET_DEFAULT fallback is {value} hours, outside the "
        "real-world UTC offset band, so the default build's session offset is not "
        "an offset any site keeps"
    )
    assert re.search(
        r"static\s+float\s+g_session_offset_hours\s*=\s*SKY_UTC_OFFSET_DEFAULT\s*;",
        _MAIN_C,
    ), (
        "the session offset does not open on SKY_UTC_OFFSET_DEFAULT, so the define "
        "is not the one default-offset source the set-time screen overrides in RAM "
        "only"
    )


# ---------------------------------------------------------------------------
# The shoulder-button time-speed ladder gate (docs/specs/N64P-8-prd.yaml
# EPIC-1 / US-1): the pressed.l / pressed.r branches beside the existing
# pressed-edge branches, gated on the pannable night so the set-time screen and
# the tonight panel ignore the controls (interview Q01c), the both-bits
# live-time reset that is never also a step (Q01b), the one-press-one-rung
# step through the library's clamped skytime_speed_index_step with time never
# running backward (Q01a), the reset's re-anchor to the boot source and its
# resumed clock poll, and the PRD data_model's running-clock statics with the
# DE421 JD bounds computed once at boot from skytime_jd_from_utc.
# ---------------------------------------------------------------------------


def _shoulder_branch() -> str:
    """The whole ``if (pressed.l || pressed.r) { ... }`` branch of the frame
    loop, comments stripped: what one L or R press -- or both together -- does
    to the speed ladder."""
    loop = _frame_loop()
    match = re.search(r"if\s*\(\s*pressed\.l\s*\|\|\s*pressed\.r\s*\)\s*\{", loop)
    assert match is not None, (
        "the frame loop has no if (pressed.l || pressed.r) branch, so the "
        "shoulder buttons act on nothing"
    )
    return _brace_block(loop, loop.index("{", match.start()))


def test_the_shoulder_ladder_steps_one_rung_per_press_and_resets_on_both() -> None:
    """docs/specs/N64P-8-prd.yaml EPIC-1 / US-1 and interview Q01a/Q01b/Q01c:
    the R and L bits join the a/z/start bits on the transition edge
    /opt/libdragon-src/include/joypad.h declares -- the frame loop's one
    joypad_get_buttons_pressed snapshot, taken after joypad_poll -- so one
    press is one rung and a button held through several frames steps once,
    because the later frames report the button as held rather than as pressed.
    R steps the ladder up (+1) and L steps it down (-1), both through the
    library's own clamped skytime_speed_index_step, so the rung stays inside
    [0, 3], no rung is negative and time never runs backward (Q01a): L only
    ever lowers the speed magnitude.  Both bits in the same snapshot are the
    reset and never also a step -- the both-bits branch runs live_time_reset
    and the step branches hang off it as else-if/else, so the reset frame is
    not a step frame too.  The whole branch is gated on UI_MODE_SKY, so the
    set-time screen and the tonight panel ignore the controls (Q01c), and it
    sits ahead of the dirty-flag gate, so the reset's dirty flag is consumed in
    the same frame it is set."""
    header = JOYPAD_HEADER.read_text(encoding="utf-8")
    buttons = header[header.index("typedef union joypad_buttons_u"):]
    buttons = buttons[:buttons.index("joypad_buttons_t;")]
    for bit in ("l", "r"):
        assert re.search(rf"unsigned\s+{bit}\s*:\s*1\s*;", buttons), (
            f"{JOYPAD_HEADER} no longer declares the {bit} bit of "
            "joypad_buttons_t, so the ladder branch has no pressed edge to "
            "condition on"
        )

    loop = _frame_loop()
    assert len(re.findall(r"joypad_get_buttons_pressed\s*\(", loop)) == 1, (
        "the frame loop reads the transition buttons more than once per frame, "
        "so the ladder no longer shares the one snapshot the one-flip-per-press "
        "pattern is built on"
    )
    assert loop.index("if (pressed.l || pressed.r)") > loop.index(
        "joypad_get_buttons_pressed"
    ), (
        "the ladder branch reads the pressed edge before the snapshot, so one "
        "press would act on a frame that already reported the buttons as held"
    )
    assert loop.index("if (pressed.l || pressed.r)") < loop.index("if (g_sky_dirty)"), (
        "the ladder branch does not sit ahead of the dirty-flag gate, so the "
        "reset's dirty flag would not be consumed in the frame that set it"
    )

    branch = _shoulder_branch()
    guard = re.search(r"if\s*\(\s*g_ui_mode\s*==\s*UI_MODE_SKY\s*\)", branch)
    assert guard is not None, (
        "the ladder branch is not gated on g_ui_mode == UI_MODE_SKY, so the "
        "set-time screen and the tonight panel would not ignore the shoulder "
        "controls (the PRD's Q01c)"
    )

    chain = re.search(
        r"if\s*\(\s*pressed\.l\s*&&\s*pressed\.r\s*\)\s*\{(?P<both>.*?)\}"
        r"\s*else\s+if\s*\(\s*pressed\.r\s*\)\s*\{(?P<up>.*?)\}"
        r"\s*else\s*\{(?P<down>.*?)\}",
        branch,
        re.S,
    )
    assert chain is not None, (
        "the ladder branch has no if (pressed.l && pressed.r) / else if "
        "(pressed.r) / else chain, so the both-bits press is not the reset and "
        "the single-bit presses are not one rung each"
    )
    assert chain.start() > guard.start(), (
        "the both-bits/step chain does not sit inside the UI_MODE_SKY guard, "
        "so the ladder would act outside the pannable night"
    )
    assert "live_time_reset" in chain.group("both"), (
        "the both-bits press does not run the live-time reset, so L+R is not "
        "the return to live time the PRD's Q01b names"
    )
    assert "skytime_speed_index_step" not in chain.group("both"), (
        "the both-bits press also steps the ladder: pressing both is never "
        "also a step"
    )
    assert re.search(
        r"skytime_speed_index_step\s*\(\s*g_time_speed_index\s*,\s*1\s*\)",
        chain.group("up"),
    ), (
        "R does not step the ladder up one rung through "
        "skytime_speed_index_step(g_time_speed_index, 1)"
    )
    assert re.search(
        r"skytime_speed_index_step\s*\(\s*g_time_speed_index\s*,\s*-1\s*\)",
        chain.group("down"),
    ), (
        "L does not step the ladder down one rung through "
        "skytime_speed_index_step(g_time_speed_index, -1)"
    )
    assert branch.count("live_time_reset();") == 1, (
        "the ladder branch runs the live-time reset more than once per press"
    )


def test_the_live_time_reset_reanchors_to_the_boot_source_and_resumes_the_poll() -> None:
    """docs/specs/N64P-8-prd.yaml US-1 / Q01b and the security constraint
    ("the live re-anchor only re-reads the boot source"): the reset the
    both-bits press runs returns the ladder to rung 0, the live-time rung, and
    runs time_source_boot again -- the boot resolution re-read, the cartridge
    RTC when a hardware source answers and the reading is inside the library
    calendar's range, the fixed 2026-11-29T03:00:00Z fallback otherwise --
    which is the re-anchor to the live source and not a write to any clock.
    On the fixed path the sky stamp is pinned to the fixed instant's own
    minute key, computed from the same skytime_jd_from_utc the builder runs
    inside, so the stamp names the instant the session re-anchored on
    whichever path ran (on the RTC path time_source_boot pins the stamp to
    the reading's minute key itself).  The reset sets the dirty flag exactly
    once, so the recompute gate rebuilds the night at the re-anchored instant
    in the same frame, clears the scrubbed flag -- the poll's suspension has
    nothing to suspend for -- and restarts the counter-gated clock poll, so
    the poll resumes from a fresh window against the re-anchored stamp, and
    restarts the running clock's EPIC-2 throttle counter with it, so a re-run
    marks the sky dirty on a full 15-frame window instead of a remainder of
    the run that just ended.  The reset is called from the ladder branch and
    nowhere else."""
    reset = _function_body("live_time_reset")
    assert re.search(r"g_time_speed_index\s*=\s*0\s*;", reset), (
        "the live-time reset does not return the ladder to rung 0, the "
        "live-time rung"
    )
    assert re.search(r"\btime_source_boot\s*\(\s*\)\s*;", reset), (
        "the live-time reset does not re-read the boot source through "
        "time_source_boot, so L+R is not the re-anchor to the live source the "
        "PRD's Q01b names"
    )
    boot_at = reset.index("time_source_boot();")
    assert re.search(
        r"if\s*\(\s*g_fixed_source\s*\)\s*\{[^{}]*?g_sky_stamp\s*=\s*"
        r"sky_jd_minute_key\s*\(\s*skytime_jd_from_utc\s*\(",
        reset,
        re.S,
    ), (
        "the reset does not pin the sky stamp to the fixed instant's minute "
        "key on the fixed path, so the stamp would not name the instant the "
        "session re-anchored on"
    )
    assert reset.count("g_sky_dirty = 1;") == 1, (
        f"the live-time reset sets g_sky_dirty {reset.count('g_sky_dirty = 1;')} "
        "times: the recompute gate rebuilds the night at the re-anchored "
        "instant exactly once"
    )
    dirty_at = reset.index("g_sky_dirty = 1;")
    assert boot_at < dirty_at, (
        "the reset asks for the recompute before it has re-read the boot "
        "source, so the chain could rebuild the night at the instant the "
        "reset is replacing"
    )
    assert re.search(r"g_scrubbed\s*=\s*0\s*;", reset), (
        "the reset does not clear the scrubbed flag, so the poll's suspension "
        "would keep suspending on a session that is back on the live source"
    )
    assert re.search(r"g_sky_poll_frames\s*=\s*0\s*;", reset), (
        "the reset does not restart the clock poll's frame counter, so the "
        "poll does not resume from a fresh window against the re-anchored "
        "stamp"
    )
    assert re.search(r"g_run_recompute_frames\s*=\s*0\s*;", reset), (
        "the reset does not restart the running clock's EPIC-2 throttle "
        "counter, so a re-run could mark the sky dirty after a remainder of "
        "one frame instead of a full 15-frame window"
    )

    code = _strip_c_comments(_MAIN_C)
    assert code.count("live_time_reset();") == 1, (
        f"rom/main.c runs live_time_reset() {code.count('live_time_reset();')} "
        "times in the whole program: the both-bits ladder branch is the one "
        "caller, and the reset is not a second path into the boot resolution"
    )
    loop = _frame_loop()
    assert "live_time_reset();" in loop, (
        "the one live_time_reset() call is not in the frame loop, so the "
        "both-bits press runs no reset at all"
    )


def test_the_running_clock_statics_and_the_de421_bounds_are_file_scope() -> None:
    """docs/specs/N64P-8-prd.yaml's data_model names the rom/main.c statics:
    the speed index the ladder steps (g_time_speed_index, 0..3), a scrubbed
    flag, the sidereal angle the star vectors were frozen at, the latest
    recomputed sun altitude, and the moon's illuminated fraction plus
    bright-limb side -- the state the speed ladder's running clock and the
    4 Hz recompute carry, declared file-scope before main() like every other
    frame-to-frame state of the frame loop, which allocates nothing.  The
    speed index is the one the R/L branch steps, the running advance reads,
    the poll suspends on and the readout prints its rung's speed from, so a
    local of main() would reset the rung every frame; tests/test_time_speed_knob.py
    owns SKY_TIME_SPEED_DEFAULT's value and the static initialising from it,
    and this gate adds that the static is among the data_model's file-scope
    statics.  And the PRD's US-1 implementation step holds the DE421
    JD bounds to "skytime_jd_from_utc once at boot": the 1900-01-01 and
    2050-01-01 midnights -- the years SKY_RTC_YEAR_MIN and SKY_RTC_YEAR_MAX
    name for the library calendar's RANGE, re-read here so the gate is
    self-contained on the 1900 and 2050 -- computed through the library's own
    entry point into double statics ahead of the frame loop, the window
    skytime_advance_jd clamps the per-frame advance into, with no pair of JD
    literals restating them."""
    code = _strip_c_comments(_MAIN_C)
    main_at = code.index("int main(void)")
    for declaration in (
        r"^static\s+int\s+g_time_speed_index\s*=\s*SKY_TIME_SPEED_DEFAULT\s*;",
        r"^static\s+int\s+g_scrubbed\s*(?:__attribute__\(\(unused\)\)\s*)?;",
        r"^static\s+float\s+g_frozen_sidereal_angle\s*"
        r"(?:__attribute__\(\(unused\)\)\s*)?;",
        r"^static\s+float\s+g_sun_altitude_degrees\s*"
        r"(?:__attribute__\(\(unused\)\)\s*)?;",
        r"^static\s+float\s+g_moon_illuminated_fraction\s*"
        r"(?:__attribute__\(\(unused\)\)\s*)?;",
        r"^static\s+int\s+g_moon_bright_side\s*(?:__attribute__\(\(unused\)\)\s*)?;",
        r"^static\s+double\s+g_de421_min_jd\s*;",
        r"^static\s+double\s+g_de421_max_jd\s*;",
    ):
        found = re.search(declaration, code, re.M)
        assert found is not None, (
            f"rom/main.c declares no file-scope {declaration!r}, so the "
            "running clock the PRD's data_model names has no state to carry"
        )
        assert found.start() < main_at, (
            f"rom/main.c's {declaration!r} is a local of main(), not the "
            "file-scope static the frame loop reads"
        )

    assert _define_number(_MAIN_C, "SKY_RTC_YEAR_MIN", ROM_MAIN) == 1900
    assert _define_number(_MAIN_C, "SKY_RTC_YEAR_MAX", ROM_MAIN) == 2050
    loop_at = code.index("while (1) {")
    for bound, year_define in (
        ("g_de421_min_jd", "SKY_RTC_YEAR_MIN"),
        ("g_de421_max_jd", "SKY_RTC_YEAR_MAX"),
    ):
        pattern = (
            rf"{bound}\s*=\s*skytime_jd_from_utc\s*\(\s*{year_define}\s*,"
            r"\s*1\s*,\s*1\s*,\s*0\s*,\s*0\s*,\s*0\s*\)\s*;"
        )
        matches = [m.start() for m in re.finditer(pattern, code)]
        assert len(matches) == 1, (
            f"rom/main.c computes {bound} from skytime_jd_from_utc "
            f"({year_define}, 1, 1, 0, 0, 0) {len(matches)} times: the DE421 "
            "bounds come from the library's entry point once at boot, ahead "
            "of the frame loop"
        )
        assert matches[0] < loop_at, (
            f"{bound} is not computed ahead of the frame loop, so the bounds "
            "are not the once-at-boot computation the PRD's US-1 names"
        )


# ---------------------------------------------------------------------------
# The running-clock advance and the poll suspension (docs/specs/N64P-8-prd.yaml
# EPIC-1 / US-1 and the PRD's Decision): while the speed ladder is above the
# live-time rung the frame loop advances the applied instant through
# skytime_advance_jd with the rung's speed, the frame's delta_time and the
# boot-computed DE421 bounds, rebuilds struct sky_time through the library's
# JD entry-point chain, and marks the sky dirty through the EPIC-2 15-frame
# throttle rather than the minute stamp; the clock poll's RTC application is
# skipped while the speed is above 1x or the scrubbed flag is set, so the poll
# never fights a scrubbed instant; any manual step on the ladder marks the
# scrubbed flag; and at 1x on the live source the N64P-7 counter-gated poll,
# stamp and dirty behaviour is untouched.
# ---------------------------------------------------------------------------


def test_the_running_advance_uses_the_boot_bounds_and_the_library_jd_chain() -> None:
    """docs/specs/N64P-8-prd.yaml EPIC-1 / US-1 and interview Q02: while the
    ladder is above the live-time rung the applied instant advances every
    frame by speed x delta_time through skytime_advance_jd -- the rung's own
    speed out of skytime_speed_steps, the frame's delta_time and the DE421
    bounds the boot computation filled, never a pair of JD literals -- so the
    clock never leaves the DE421 window and a clamped bound sticks the instant
    there instead of wrapping past it.  The advance is inert at the live rung,
    the stuck instant rebuilds nothing and marks nothing dirty, and on a
    changed jd the rest of struct sky_time is rebuilt through the same
    skytime_julian_centuries / skytime_gmst_hours / skytime_lst_hours chain
    the boot resolution, the poll and the set-time apply run.  The sky follows
    through the EPIC-2 throttle -- a 15-frame counter that sets the existing
    dirty flag, the N64P-7 recompute chain and not a second one -- while the
    minute stamp stays the poll's alone: the advance never writes it.  The
    frame loop feeds the advance the frame's own delta_time after it reads it,
    paused while the set-time screen is open like the poll, so the drawn sky
    is unchanged while the screen is open (the PRD's US-3)."""
    code = _strip_c_comments(_MAIN_C)
    main_at = code.index("int main(void)")
    throttle = re.search(r"^static\s+int\s+g_run_recompute_frames\s*;", code, re.M)
    assert throttle is not None, (
        "rom/main.c keeps no file-scope EPIC-2 throttle counter, so the "
        "running clock's dirty markings have no cadence to carry"
    )
    assert throttle.start() < main_at, (
        "the EPIC-2 throttle counter is a local of main(), so it would reset "
        "every frame and the 4 Hz cadence would never come round"
    )
    assert re.search(r"#define\s+SKY_RUN_RECOMPUTE_FRAMES\s+15\b", _MAIN_C), (
        "rom/main.c does not name the EPIC-2 throttle as 15 frames, so the "
        "4 Hz cadence the PRD's Decision sets for the running recompute has "
        "no constant to read"
    )

    advance = _function_body("sky_time_run_advance")
    assert re.search(r"if\s*\(\s*g_time_speed_index\s*<=\s*0\s*\)\s*\{\s*return;\s*\}",
                     advance), (
        "the running advance is not inert at the live-time rung, so the "
        "N64P-7 fixed and live paths would advance too"
    )
    assert re.search(
        r"skytime_advance_jd\s*\(\s*g_time\.jd\s*,\s*"
        r"skytime_speed_steps\s*\[\s*g_time_speed_index\s*\]\s*,\s*"
        r"delta_time\s*,\s*g_de421_min_jd\s*,\s*g_de421_max_jd\s*\)",
        advance,
    ), (
        "the advance does not call skytime_advance_jd with the applied jd, "
        "the rung's own speed, the frame's delta_time and the boot-computed "
        "DE421 bounds, so the instant would not advance by speed x "
        "delta_time clamped into the window"
    )
    stuck = re.search(r"if\s*\(\s*advanced\s*==\s*g_time\.jd\s*\)\s*\{\s*return;\s*\}",
                      advance)
    assert stuck is not None, (
        "the advance has no stuck-instant return: a jd the clamp left "
        "unchanged would be rebuilt and marked dirty as if it had moved"
    )
    assert advance.index("g_time.jd = advanced;") > stuck.end(), (
        "the rebuild runs before the stuck-instant return, so a clamped "
        "bound would not leave the instant stuck"
    )
    for rebuild in ("g_time.t_centuries = skytime_julian_centuries(",
                    "skytime_gmst_hours(", "g_time.gmst_hours = ",
                    "g_time.lst_hours = ", "skytime_lst_hours("):
        assert rebuild in advance, (
            f"the running advance does not rebuild struct sky_time through "
            f"{rebuild!r}, so the rebuilt fields would not be the library's "
            "chain's answer at the advanced jd"
        )
    assert re.search(r"g_run_recompute_frames\s*\+\+\s*;", advance), (
        "the running advance does not count the frames its jd moved, so the "
        "EPIC-2 throttle has no cadence"
    )
    assert re.search(
        r"if\s*\(\s*g_run_recompute_frames\s*>=\s*SKY_RUN_RECOMPUTE_FRAMES\s*\)\s*\{\s*"
        r"g_run_recompute_frames\s*=\s*0\s*;\s*g_sky_dirty\s*=\s*1\s*;\s*\}",
        advance,
    ), (
        "the running advance does not mark the sky dirty through the 15-frame "
        "EPIC-2 throttle counter, so the recompute would run per frame "
        "instead of at the PRD's 4 Hz"
    )
    assert "g_sky_stamp" not in advance, (
        "the running advance writes the sky stamp: the minute stamp is the "
        "N64P-7 live-time key the clock poll compares readings against, and "
        "the running clock marking dirty through it would fight the poll"
    )

    loop = _frame_loop()
    assert re.search(r"delta_time\s*=\s*display_get_delta_time\s*\(\s*\)\s*;", loop), (
        "the frame loop reads no delta_time, so the advance has no frame time "
        "to carry"
    )
    assert loop.index("display_get_delta_time") < loop.index(
        "sky_time_run_advance(delta_time);"), (
        "the frame loop feeds the advance a delta_time it has not read yet"
    )
    assert re.search(
        r"if\s*\(\s*g_ui_mode\s*!=\s*UI_MODE_SET_TIME\s*\)\s*\{\s*"
        r"sky_time_run_advance\s*\(\s*delta_time\s*\)\s*;\s*\}",
        loop,
    ), (
        "the frame loop does not run the advance paused while the set-time "
        "screen is open, so the drawn sky would change behind the edit the "
        "PRD's US-3 keeps unchanged"
    )


def test_the_clock_poll_is_suspended_while_the_ladder_runs_or_the_instant_is_scrubbed() -> None:
    """docs/specs/N64P-8-prd.yaml's Decision: sky_clock_poll's RTC application
    is suspended while the speed is above 1x or the scrubbed flag is set, so
    the poll never fights a scrubbed instant -- an RTC reading applied over a
    scrubbed instant would yank the session back to live time mid-scrub.  The
    suspension sits inside the counter-gated poll, ahead of the clock read and
    of every apply-path write, so a suspended poll reaches no time(NULL), no
    gmtime and no conversion, and the N64P-7 structure -- the 60-frame counter
    gate, the fixed-source guard, the whole-minute stamp comparison and the
    apply -- is untouched behind it: at 1x on the live source the poll is the
    poll this ticket left alone, and the L+R reset's re-anchor and resumed
    counter land on it unchanged."""
    poll = _function_body("sky_clock_poll")
    suspension = re.search(
        r"if\s*\(\s*g_time_speed_index\s*>\s*0\s*\|\|\s*g_scrubbed\s*\)\s*\{\s*return;\s*\}",
        poll)
    assert suspension is not None, (
        "sky_clock_poll has no suspension gated on the speed index and the "
        "scrubbed flag, so the poll's RTC application would fight a scrubbed "
        "instant (the PRD's Decision)"
    )
    counter = re.search(r"g_sky_poll_frames\s*=\s*0\s*;", poll)
    assert counter is not None and counter.end() < suspension.start(), (
        "the poll's suspension does not sit inside the 60-frame counter gate, "
        "so the N64P-7 counter-gated poll cadence is not the one suspended"
    )
    for read in (r"\btime\s*\(\s*NULL\s*\)", r"\bgmtime\s*\(",
                 r"\bsky_us_eastern_offset_hours\s*\(", r"\bskytime_\w+\s*\(",
                 r"\bg_time\s*\."):
        found = re.search(read, poll)
        assert found is not None, f"sky_clock_poll never reaches {read}"
        assert found.start() > suspension.end(), (
            f"sky_clock_poll reaches {read} ahead of the suspension, so a "
            "suspended poll would still read the clock or apply a reading "
            "over the scrubbed instant"
        )


def test_a_manual_ladder_step_marks_the_scrubbed_flag_and_the_reset_clears_it() -> None:
    """The rule that the poll cannot fight a scrubbed instant, held on the
    ladder branch itself: every single-bit step -- any manual step, R or L --
    marks the scrubbed flag, so the poll's suspension holds from the first
    rung the session moves under manual control and keeps holding even after L
    walks the ladder back to the live rung, where the speed gate alone would
    let the poll through.  The both-bits press never marks it itself: L+R is
    the reset, and live_time_reset -- which the both-bits branch runs and the
    gate above pins clearing the flag -- is the only way the poll resumes."""
    branch = _shoulder_branch()
    chain = re.search(
        r"if\s*\(\s*pressed\.l\s*&&\s*pressed\.r\s*\)\s*\{(?P<both>.*?)\}"
        r"\s*else\s+if\s*\(\s*pressed\.r\s*\)\s*\{(?P<up>.*?)\}"
        r"\s*else\s*\{(?P<down>.*?)\}",
        branch,
        re.S,
    )
    assert chain is not None, (
        "the ladder branch has no both-bits/step chain, so the scrubbed "
        "marking has no step branches to live in"
    )
    for name in ("up", "down"):
        assert re.search(r"g_scrubbed\s*=\s*1\s*;", chain.group(name)), (
            f"the {name} step does not mark the scrubbed flag, so the poll "
            "could fight a scrubbed instant after a manual step"
        )
    assert "g_scrubbed" not in chain.group("both"), (
        "the both-bits press marks the scrubbed flag itself: L+R is the reset, "
        "and live_time_reset owns clearing the flag"
    )


def test_the_recompute_chain_records_the_sun_altitude_and_the_moon_phase_state() -> None:
    """docs/specs/N64P-8-prd.yaml's data_model and EPIC-2's Decision: the
    recompute chain records, at every run -- startup, the 1x poll's dirty
    flag, the set-time apply and the running clock's 15-frame-throttled runs
    alike -- the latest sun altitude, the Moon's illuminated fraction and the
    bright-limb side derived from the Sun-Moon position angle, the statics the
    twilight ramp, the per-star fade and the phase-shaded moon disc read
    instead of re-deriving per frame (the PRD's performance constraint: no
    star, sun or moon position entry point runs per frame while time runs).
    The source holds the shape that claim needs: one file-scope
    sky_phase_state_refresh, called exactly once from sky_recompute_chain and
    the one writer of each of the three statics, reading every value from a
    library entry point that already places the Sun and the Moon --
    sky_sun_altitude for the geometric altitude at the applied instant and
    site, sky_moon_illuminated_fraction for the lit area, and the bright-limb
    side from the Sun-Moon position angle computed off sky_sun_apparent_position
    and sky_moon_geocentric_position's two places, the side stored from the
    computed east component's west-or-east split and never a hard-coded
    constant -- so no new astronomy runs and the state always names the
    instant the tables were just built at."""
    code = _strip_c_comments(_MAIN_C)
    main_at = code.index("int main(void)")

    declaration = re.search(r"^static\s+void\s+sky_phase_state_refresh\s*\(",
                            code, re.M)
    assert declaration is not None, (
        "rom/main.c defines no file-scope sky_phase_state_refresh, so the "
        "recompute chain has no step to record the sun altitude and the "
        "Moon's phase state for the draw stages"
    )
    assert declaration.start() < main_at, (
        "sky_phase_state_refresh is defined inside main(), so the recompute "
        "chain cannot reach it"
    )

    body = _function_body("sky_phase_state_refresh")
    assert re.search(
        r"g_sun_altitude_degrees\s*=\s*sky_sun_altitude\s*\(\s*&g_time\s*,\s*"
        r"&SKY_OBSERVER_BEACON\s*\)\s*;", body), (
        "sky_phase_state_refresh does not record sky_sun_altitude of the "
        "applied instant at the Beacon site into g_sun_altitude_degrees, so "
        "the twilight ramp and the per-star fade would read an altitude no "
        "recompute fills"
    )
    assert re.search(
        r"g_moon_illuminated_fraction\s*=\s*sky_moon_illuminated_fraction\s*\(\s*"
        r"&g_time\s*\)\s*;", body), (
        "sky_phase_state_refresh does not record sky_moon_illuminated_"
        "fraction of the applied instant into g_moon_illuminated_fraction, "
        "so the phase-shaded disc would draw a fraction no recompute fills"
    )
    sun_read = re.search(r"sky_sun_apparent_position\s*\(\s*&g_time\s*\)", body)
    assert sun_read is not None, (
        "sky_phase_state_refresh never reads sky_sun_apparent_position, so "
        "the bright-limb side is not derived from the Sun-Moon position angle "
        "the PRD's Decision names"
    )
    moon_read = re.search(r"sky_moon_geocentric_position\s*\(\s*&g_time\s*\)", body)
    assert moon_read is not None, (
        "sky_phase_state_refresh never reads sky_moon_geocentric_position, so "
        "the bright-limb side is not derived from the Sun-Moon position angle "
        "the PRD's Decision names"
    )
    assert re.search(r"sky_moon_phase_angle_degrees", body) is None, (
        "sky_phase_state_refresh still reads sky_moon_phase_angle_degrees: "
        "the bright-limb side must follow the Sun-Moon position angle "
        "computed off the two places, not the elongation's waxing-or-waning "
        "halves"
    )
    east = re.search(r"position_angle_east\s*=\s*(?P<expr>[^;]*);", body)
    assert east is not None and "sun_vector" in east.group("expr") \
        and "moon_vector" in east.group("expr"), (
        "the position angle's east component is not computed from the Sun and "
        "Moon unit vectors, so the side does not follow the computed geometry"
    )
    side = re.search(r"g_moon_bright_side\s*=\s*(?P<expr>[^;]*);", body)
    assert side is not None and side.start() > moon_read.end(), (
        "sky_phase_state_refresh does not store the bright-limb side after "
        "reading the Sun and Moon places, so the side is not the position "
        "angle's answer"
    )
    assert "east" in side.group("expr"), (
        "the bright-limb side is not stored from the position angle's east "
        "component, so a hard-coded waxing-right or waning-left constant "
        "would pass"
    )

    chain = _function_body("sky_recompute_chain")
    assert chain.count("sky_phase_state_refresh();") == 1, (
        "sky_recompute_chain calls sky_phase_state_refresh() "
        f"{chain.count('sky_phase_state_refresh();')} times: the phase state "
        "is recorded once per run of the chain, so it always names the "
        "instant the night was just built at"
    )

    for static_name in ("g_sun_altitude_degrees", "g_moon_illuminated_fraction",
                        "g_moon_bright_side"):
        writers = len(re.findall(
            rf"\b{static_name}\s*(?:\+=|-=|\*=|/=|%=|=[^=])", code))
        assert writers == 1, (
            f"rom/main.c writes {static_name} {writers} times: the phase-state "
            "step of the recompute chain is the one writer, so the draw "
            "stages read a state only the chain refreshes"
        )


def test_the_bright_limb_side_stores_the_values_starfield_reads_as_left_and_right() -> None:
    """docs/specs/N64P-8-prd.yaml EPIC-4's Decision -- the bright limb is the
    limb facing the Sun -- held through the value boundary rom/main.c and
    src/render/starfield.c share: starfield_moon_lit_rows reads the side as
    ``lit_right = (bright_side != 0)``, so 0 is the only left-limb value and
    every other int is the right limb.  The side sky_phase_state_refresh
    stores must therefore be 0 on the east-component-positive (Sun east of
    the Moon) half and a nonzero value on the negative (Sun west) half, and
    each half must land on the limb the geometry names: Sun west lights the
    right limb, Sun east the left.  A side constant that is nonzero on both
    halves -- a -1 that starfield reads as right -- fails here even though it
    reads as the intended left in rom/main.c's own comment, because the two
    files disagree and starfield is the one that draws."""
    body = _function_body("sky_phase_state_refresh")
    side = re.search(r"g_moon_bright_side\s*=\s*(?P<expr>[^;]*);", body)
    assert side is not None, (
        "sky_phase_state_refresh does not store the bright-limb side"
    )
    tern = re.search(
        r"position_angle_east\s*(?P<op><=|>=|<|>)\s*(?P<thresh>[-+]?[0-9.]+)f?\s*\?\s*"
        r"(?P<yes>[-+]?[0-9]+)\s*:\s*(?P<no>[-+]?[0-9]+)",
        side.group("expr"),
    )
    assert tern is not None, (
        "the bright-limb side is not stored as a ternary on position_angle_east "
        f"with two integer branch values, so the value boundary cannot be checked "
        f"against starfield's: {side.group('expr')!r}"
    )
    assert float(tern.group("thresh")) == 0.0, (
        "the position angle's east component is split at a threshold other than "
        "zero, so the west-or-east halves are not the Sun-west/Sun-east split "
        "the bright-limb Decision names"
    )

    starfield = _strip_c_comments(STARFIELD_C.read_text(encoding="utf-8"))
    rule = re.search(r"lit_right\s*=\s*\(\s*bright_side\s*!=\s*0\s*\)", starfield)
    assert rule is not None, (
        "src/render/starfield.c no longer reads the side as (bright_side != 0), "
        "so this test's left/right interpretation is stale and must move with it"
    )

    yes = int(tern.group("yes"))
    no = int(tern.group("no"))
    op = tern.group("op")

    def fires(east_component: float) -> bool:
        if op == "<":
            return east_component < 0.0
        if op == "<=":
            return east_component <= 0.0
        if op == ">":
            return east_component > 0.0
        return east_component >= 0.0

    for east_component, want_right, half in (
        (-1.0, True, "the Sun west of the Moon lights the right limb"),
        (1.0, False, "the Sun east of the Moon lights the left limb"),
    ):
        stored = yes if fires(east_component) else no
        lit_right = stored != 0
        assert lit_right == want_right, (
            f"with the east component {east_component:+.1f} ({half}), "
            f"sky_phase_state_refresh stores {stored}, which "
            f"starfield_moon_lit_rows reads as {'right' if lit_right else 'left'}: "
            "the two files disagree on the value boundary and the wrong limb is "
            "drawn (0 is the only left-limb value starfield recognises)"
        )


def test_the_frame_clears_with_the_twilight_colour_of_the_recomputed_sun_altitude() -> None:
    """docs/specs/N64P-8-prd.yaml EPIC-3 / US-4: the background follows the
    Sun's altitude through the five twilight rungs, so the frame's clear is no
    longer the opaque-black rdpq_attach_clear fill but an explicit clear to the
    colour starfield_twilight_rgb walks the latest *recomputed* sun altitude
    to -- the g_sun_altitude_degrees static sky_phase_state_refresh records at
    every recompute, read here, never a per-frame sky_sun_altitude or any other
    sun position entry point (the PRD's performance constraint).  The colour is
    computed inside the frame loop every frame, ahead of the clear that carries
    it, and the attach-and-clear pair sits inside the draw stage's tick window
    -- after the projection stage's bound and ahead of the CPU stage's bound --
    so the measurement stage attributes the fill to the frame's CPU work like
        the clear it replaces."""
    loop = _frame_loop()

    assert "rdpq_attach_clear" not in loop, (
        "the frame loop still clears through rdpq_attach_clear: the opaque-black "
        "fill the EPIC-3 twilight background replaces is still what the frame "
        "clears with"
    )
    assert re.search(r"rdpq_attach\s*\(\s*surface\s*,\s*NULL\s*\)\s*;", loop), (
        "the frame loop attaches the surface without rdpq_attach_clear's own "
        "clear, so nothing attaches the render target before the twilight clear"
    )

    ramp = re.search(
        r"starfield_twilight_rgb\s*\(\s*g_sun_altitude_degrees\s*,\s*(?P<out>\w+)\s*\)\s*;",
        loop)
    assert ramp is not None, (
        "the frame loop does not compute the clear colour as "
        "starfield_twilight_rgb of g_sun_altitude_degrees, so the background "
        "does not track the recomputed Sun altitude through the five rungs"
    )
    out = ramp.group("out")
    clear = re.search(
        rf"rdpq_clear\s*\(\s*RGBA32\s*\(\s*{out}\[0\]\s*,\s*{out}\[1\]\s*,\s*"
        rf"{out}\[2\]\s*,\s*255\s*\)\s*\)\s*;",
        loop)
    assert clear is not None, (
        f"the frame loop does not clear with rdpq_clear of the RGBA32 triple "
        f"{out}[0..2] the ramp wrote, opaque alpha and all, so the computed "
        "twilight colour never reaches the surface"
    )
    assert ramp.end() < clear.start(), (
        "the frame clears before it has computed the twilight colour, so the "
        "clear would carry the previous frame's altitude's colour at best"
    )
    assert loop.index("rdpq_attach(surface, NULL)") < clear.start(), (
        "the frame clears before it has attached the surface, so the clear has "
        "no render target to clear"
    )

    assert loop.index("proj_tick = TICKS_READ();") < ramp.start(), (
        "the twilight colour is computed ahead of the projection stage's tick "
        "bound, so the fill is not inside the draw stage's tick window the "
        "measurement stages attribute it with"
    )
    assert clear.end() < loop.index("cpu_end_tick = TICKS_READ();"), (
        "the twilight clear runs past the CPU stage's tick bound, so the "
        "measurement bead cannot attribute the fill to the frame's CPU work"
    )

    assert re.search(r"\bsky_sun_altitude\s*\(", loop) is None, (
        "the frame loop calls sky_sun_altitude itself: the clear colour must "
        "come from the altitude the recompute chain recorded, not from a "
        "per-frame sun position call (the PRD's performance constraint)"
    )
    declaration = re.search(
        rf"uint8_t\s+{out}\s*\[\s*3\s*\]\s*;", loop)
    assert declaration is not None, (
        f"the frame loop clears with a colour buffer {out} it never declares "
        "as a three-byte local"
    )


# ---------------------------------------------------------------------------
# The per-frame sidereal rotation (docs/specs/N64P-8-prd.yaml EPIC-2 / US-2):
# while the speed ladder runs, view_cache_refresh's projection pass invalidates
# the view cache every frame -- the instant, and with it the sidereal angle
# accrued since the freeze, moves every frame the clock moves it -- rotates
# each kept g_star_draw vector around the pole axis main() built once from the
# observer latitude by that accrued angle, and projects the rotated vector
# through the cached basis.  The freeze anchor is recorded with the table it
# anchors by sky_precompute, the frozen table is never rewritten, and no star
# position entry point -- no instant build, no RA/Dec conversion, no site-frame
# unit vector, no tonight gathering, no label anchor, no body placement --
# appears in the per-frame path: the frame loop names them only inside the
# dirty-gated recompute block, and neither the projection pass nor a draw stage
# reaches one at all.  With time and view both static the N64P-9 stamp early
# return is still the whole pass, with zero per-star work.
# ---------------------------------------------------------------------------

#: The star position entry points that must not appear in the per-frame path:
#: the instant builder, the two RA/Dec conversion steps, the site-frame unit
#: vector builder, the tonight gathering, the label anchor builder and the
#: three body placement entry points.
STAR_POSITION_ENTRY_POINTS = (
    "sky_time_build",
    "sky_precess",
    "sky_altaz_from_equatorial",
    "starfield_unit_vector",
    "starfield_tonight_build",
    "starfield_label_anchor",
    "sky_sun_apparent_position",
    "sky_moon_altaz",
    "sky_planet_altaz",
)

#: The frame loop's four draw stages: the per-frame path outside the projection
#: pass, held to the same no-entry-point rule.
DRAW_STAGE_NAMES = ("draw_constellations", "draw_stars", "draw_bodies", "draw_labels")


def test_the_running_frame_rotates_the_frozen_vectors_instead_of_recomputing_places() -> None:
    """docs/specs/N64P-8-prd.yaml EPIC-2 / US-2: while time runs, star screen
    places advance by rotation about the north celestial pole with no star
    position entry point called per frame.  The source holds the shape that
    claim needs: the pole axis is a file-scope table built once ahead of the
    frame loop through starfield_unit_vector of the observer latitude and
    azimuth north -- the PRD's Decision's axis, never hand-computed from
    sin/cos components; sky_precompute records g_time.lst_hours into the
    freeze anchor exactly once in the whole program, so the anchor is always
    the sidereal angle of the newest table; view_cache_refresh invalidates the
    cache ahead of the stamp check while the ladder runs, computes the accrued
    angle as the wrapped LST delta since the anchor turned into degrees at
    15 deg/h, rotates the frozen vectors around the axis into locals with
    starfield_rotate_around_axis at the STARS_ROTATE_CADENCE round-robin
    cadence (one cadence-th of them per running frame, so each kept vector is
    turned once per cadence frames rather than every frame -- the added-work
    budget the stage line's added_ticks field is judged on does not fit a pass
    that turns all 4161 every frame) and projects the rotated locals with
    starfield_project_vector through the cached basis, and still projects the
    frozen vector itself at the live rung; the frozen table is never rewritten;
    and no star position entry point appears in the projection pass, anywhere
    in the frame loop outside the dirty-gated recompute block, or in any draw
    stage -- so the running frame advances the field by rotation alone, and
    the static frame returns from the stamp check having touched no star."""
    code = _strip_c_comments(_MAIN_C)
    main_at = code.index("int main(void)")
    loop_at = code.index("while (1) {")

    # The pole axis: a file-scope static star_unit_vector table, built exactly
    # once ahead of the frame loop through starfield_unit_vector(latitude, 0),
    # and never rebuilt anywhere else.
    axis = re.search(
        r"^static\s+struct\s+star_unit_vector\s+g_pole_axis\s*"
        r"(?:__attribute__\(\(aligned\(8\)\)\)\s*)?;",
        code, re.M)
    assert axis is not None, (
        "rom/main.c declares no file-scope star_unit_vector table for the pole "
        "axis, so the per-frame rotation has no axis to turn the frozen vectors "
        "around"
    )
    assert axis.start() < main_at, (
        "the pole axis table is a local of main(), so the frame loop would "
        "rebuild it every frame"
    )
    builds = [
        match.start() for match in re.finditer(
            r"starfield_unit_vector\(\s*SKY_OBSERVER_BEACON\.latitude_degrees\s*,"
            r"\s*0\.0f\s*,\s*&g_pole_axis\s*\)\s*;", code)
    ]
    assert len(builds) == 1, (
        f"rom/main.c builds the pole axis from the observer latitude "
        f"{len(builds)} times: the axis is built once at boot, neither per frame "
        "nor per recompute"
    )
    assert builds[0] < loop_at, (
        "the pole axis is not built ahead of the frame loop, so the rotation "
        "would turn the frozen vectors around an axis no frame has filled"
    )

    # The freeze anchor: sky_precompute records the LST of the instant it
    # builds the table at, and that is the one write the anchor ever takes.
    precompute = _function_body("sky_precompute")
    assert "g_frozen_sidereal_angle = g_time.lst_hours;" in precompute, (
        "sky_precompute does not record g_time.lst_hours into "
        "g_frozen_sidereal_angle, so the per-frame rotation has no anchor to "
        "accrue the sidereal angle from"
    )
    assert code.count("g_frozen_sidereal_angle =") == 1, (
        f"rom/main.c writes g_frozen_sidereal_angle "
        f"{code.count('g_frozen_sidereal_angle =')} times: the freeze is "
        "recorded with the table it anchors, and a second write would move the "
        "anchor out from under the accrued angle"
    )

    # The projection pass: the running gate invalidates the cache ahead of the
    # stamp check, the star pass rotates the frozen vectors by the accrued
    # angle at the rotation cadence and projects the rotated locals, and the
    # static pass still projects the frozen vector itself.
    refresh = _view_cache_body()
    invalidation = re.search(
        r"if\s*\(\s*g_time_speed_index\s*>\s*0\s*\)\s*\{\s*g_view_cache_valid\s*=\s*0\s*;\s*\}",
        refresh)
    assert invalidation is not None, (
        "view_cache_refresh does not invalidate the view cache while the speed "
        "ladder runs, so the stamp check could reuse a cache of a field the "
        "rotation has moved on from"
    )
    stamp = re.search(r"if\s*\(\s*g_view_cache_valid\s*&&", refresh)
    assert stamp is not None, (
        "view_cache_refresh has no stamp check, so the N64P-9 static-case early "
        "return is gone"
    )
    assert invalidation.end() < stamp.start(), (
        "the running invalidation does not sit ahead of the stamp check, so a "
        "running frame could return from the stamp check with a stale field"
    )

    angle = re.search(
        r"float\s+delta_hours\s*=\s*g_time\.lst_hours\s*-\s*g_frozen_sidereal_angle\s*;",
        refresh)
    assert angle is not None, (
        "view_cache_refresh does not compute the accrued sidereal angle as the "
        "LST delta between the freeze anchor and the instant the running clock "
        "carries, so the rotation would not be the angle the sky has turned "
        "since the table was frozen"
    )
    wrap = re.search(
        r"if\s*\(\s*delta_hours\s*>=\s*12\.0f\s*\)\s*\{\s*delta_hours\s*-=\s*24\.0f\s*;\s*\}"
        r"\s*else\s+if\s*\(\s*delta_hours\s*<\s*-12\.0f\s*\)\s*\{\s*delta_hours\s*\+=\s*24\.0f\s*;\s*\}",
        refresh)
    assert wrap is not None, (
        "the accrued LST delta is not wrapped into the half-open sidereal day, "
        "so a run past the anchor's own wrap would rotate the field by a whole "
        "turn plus a stale angle"
    )

    rotate = re.search(
        r"starfield_rotate_around_axis\(\s*&g_star_draw\[\s*i\s*\]\.vector\s*,\s*"
        r"&g_pole_axis\s*,\s*delta_hours\s*\*\s*15\.0f\s*,\s*&rotated\s*\)\s*;",
        refresh)
    assert rotate is not None, (
        "view_cache_refresh's running star pass does not call "
        "starfield_rotate_around_axis with the frozen vector, the pole axis, "
        "the accrued angle in degrees and a caller-provided out, so the "
        "rotation is not fused into the projection pass"
    )
    project_rotated = re.search(
        r"starfield_project_vector\(\s*&rotated\s*,\s*&g_basis\s*,\s*"
        r"&g_star_screen\[\s*i\s*\]\s*\)\s*;",
        refresh)
    assert project_rotated is not None, (
        "the rotated vector is not projected through the cached basis with "
        "starfield_project_vector, so the running frame would not draw the "
        "rotated field"
    )
    assert rotate.end() < project_rotated.start(), (
        "the running pass projects before it rotates, so it would project the "
        "unrotated frozen vector"
    )
    project_frozen = re.search(
        r"starfield_project_vector\(\s*&g_star_draw\[\s*i\s*\]\.vector\s*,\s*&g_basis\s*,\s*"
        r"&g_star_screen\[\s*i\s*\]\s*\)\s*;",
        refresh)
    assert project_frozen is not None, (
        "the static star pass no longer projects the frozen vector itself, so "
        "the live rung would not draw the field the live session froze"
    )

    # The frozen table is never rewritten: the rotation pass hands the frozen
    # vector over as a const input and writes the rotated vector into a local,
    # and no line of the projection pass assigns into g_star_draw.
    assert re.search(r"g_star_draw\s*\[[^\]]*\]\s*\.\s*\w+\s*=[^=]", refresh) is None, (
        "view_cache_refresh writes into g_star_draw: the frozen table is the "
        "precompute output and the rotation is fused into the projection, so "
        "the table is never rewritten"
    )

    # No star position entry point in the per-frame path: none at all in the
    # projection pass, none anywhere in the frame loop outside the dirty-gated
    # recompute block, and none in any draw stage.
    for entry in STAR_POSITION_ENTRY_POINTS:
        assert re.search(rf"\b{entry}\s*\(", refresh) is None, (
            f"view_cache_refresh reaches {entry}: the running frame must advance "
            "the field by rotating the frozen vectors, not by recomputing a place"
        )

    loop = _frame_loop()
    dirty = re.search(r"if\s*\(\s*g_sky_dirty\s*\)\s*\{", loop)
    assert dirty is not None, (
        "the frame loop has no dirty-gated recompute block, so the star position "
        "entry points have no gated home"
    )
    block = _brace_block(loop, loop.index("{", dirty.start()))
    block_end = dirty.start() + len(block)
    for entry in STAR_POSITION_ENTRY_POINTS:
        for match in re.finditer(rf"\b{entry}\s*\(", loop):
            assert dirty.start() <= match.start() < block_end, (
                f"the frame loop reaches {entry} outside the dirty-gated "
                "recompute block, so a star place would be recomputed per frame"
            )

    for stage in DRAW_STAGE_NAMES:
        body = _function_body(stage)
        for entry in STAR_POSITION_ENTRY_POINTS:
            assert re.search(rf"\b{entry}\s*\(", body) is None, (
                f"the {stage} draw stage reaches {entry}: the draw stages read "
                "the cached screen table and recompute no place"
            )


# ---------------------------------------------------------------------------
# The horizon cache (docs/specs/N64P-11-prd.yaml EPIC-1: "Cache the horizon per
# view in rom/main.c beside the existing cached tables, rebuilt only when the
# view stamp changes in view_cache_refresh").
#
# What the ticket's acceptance criteria turn into source rules: g_horizon is a
# file-scope static declared before main(), like every other cached table, so
# the frame loop allocates nothing and the record carries from frame to frame;
# the one rebuild is starfield_horizon_line(&g_basis, &g_horizon) inside
# view_cache_refresh behind the stamp's early exit and before the stamp moves,
# the same guard the other tables rebuild under; and the frame loop never
# reaches the entry point at all, so a frame that looks where the previous
# frame looked rebuilds no horizon -- the drawing stage reads the cached line
# the way it reads the cached star and segment positions.
# ---------------------------------------------------------------------------

def test_the_horizon_cache_is_a_file_scope_static_declared_before_main() -> None:
    """One horizon record at file scope, beside the cached tables: the line is
    frame-to-frame state like the screens and the stamp, and a record that lived
    in a local of the frame loop would be rebuilt empty every frame -- or, worse,
    not at all, since the entry point writes through a caller-provided pointer."""
    main_at = _MAIN_C.index("int main(void)")
    declaration = re.search(r"^static\s+struct\s+star_horizon\s+g_horizon\s*;", _MAIN_C, re.M)
    assert declaration is not None, (
        "rom/main.c declares no file-scope static struct star_horizon g_horizon, so it "
        "has no cached horizon record beside the star, body and segment tables"
    )
    assert declaration.start() < main_at, "g_horizon is declared inside main()"
    assert re.search(r"\bstruct\s+star_horizon\s+g_horizon\b", _MAIN_C[main_at:]) is None, (
        "g_horizon is also a local of main(), which would reset the cached line every frame"
    )


def test_the_horizon_is_rebuilt_in_view_cache_refresh_under_the_stamp_guard() -> None:
    """The rebuild is the one behind the stamp's early exit: the entry point is
    called with the frame's basis and the cached record, after the reuse path has
    returned and before the stamp records the view, so a frame whose look direction
    did not move keeps the line its last rebuild computed and a frame that moved
    rebuilds it in the same frame it moved -- the same guard the other tables
    rebuild under, with no second stamp and no second validity flag."""
    body = _view_cache_body()

    call = re.search(r"starfield_horizon_line\(\s*&g_basis,\s*&g_horizon\s*\)\s*;", body)
    assert call is not None, (
        "view_cache_refresh does not call starfield_horizon_line(&g_basis, &g_horizon), "
        "so a cache miss does not rebuild the horizon line from the frame's basis"
    )
    assert (body.index("return;") < body.index("starfield_build_basis")
            < call.start() < body.index("g_view_stamp = g_view;")), (
        "the horizon call is not behind the stamp's early exit and before the stamp "
        "moves, so a reused cache still rebuilds the line or a rebuilt one is not "
        "recorded for the view it was built from"
    )

    code = _strip_c_comments(_MAIN_C)
    assert len(re.findall(r"\bstarfield_horizon_line\s*\(", code)) == 1, (
        "rom/main.c reaches starfield_horizon_line more than once: the cached-table "
        "rebuild path is view_cache_refresh alone, and a second call site would be a "
        "rebuild path outside the stamp guard"
    )


def test_the_frame_loop_never_calls_the_horizon_entry_point() -> None:
    """The steady-state frame reads the cached line and projects nothing: no
    starfield_horizon_line between the surface attach and the show -- the band the
    drawing stages run in -- and none anywhere in the frame loop, so the horizon
    costs one rebuild per view and not one pass per frame (docs/specs/N64P-9-prd.yaml's
    cached-view rule the horizon cache reuses)."""
    loop = _frame_loop()

    attach = loop.index("rdpq_attach(surface, NULL)")
    detach = loop.index("rdpq_detach_show")
    band = loop[attach:detach]
    assert re.search(r"\bstarfield_horizon_line\s*\(", band) is None, (
        "the frame loop calls starfield_horizon_line between rdpq_attach and "
        "rdpq_detach_show: the horizon is projected per frame instead of read "
        "from the cache view_cache_refresh keeps"
    )
    assert re.search(r"\bstarfield_horizon_line\s*\(", loop) is None, (
        "the frame loop reaches starfield_horizon_line at all, so the horizon "
        "cache has a second rebuild path outside view_cache_refresh"
    )


# ---------------------------------------------------------------------------
# The horizon draw stage (docs/specs/N64P-11-prd.yaml EPIC-1 / US-2 "The horizon
# draws with a dark ground fill below it"): the cached line's draw stage, in the
# standard-mode line band between the constellation lines and the fill mode the
# stars need, queuing nothing when the cached horizon reports not visible, filling
# the frame area below the line with scanline quads in a triple the smoke checker
# still counts as black, and drawing the line itself as N64P-5's thin quad at the
# existing dim band.
#
# What the source can be held to here, because no emulator runs in the host gates:
# * the queue gate is the cached record's own visible flag, read before any RDP
#   call of the stage, so a straight-up or straight-down view -- and every view
#   that leaves the horizon wholly off the screen -- queues no line and no fill;
# * the stage sits between draw_constellations() and rdpq_set_mode_fill in the
#   frame loop, so the ground fill lands over the clear and under the stars, and
#   the line quad lands over the fill it bounds;
# * the ground triple is three named components whose Rec.601 luma -- the luma
#   tools/check_screenshot.py counts with, under the weights that file already
#   uses -- sits below its BLACK_LUMINANCE_MAX, so the filled ground still counts
#   as black and MAX_NONBLACK_FRACTION is unchanged;
# * the horizon line is the two-triangle TRIFMT_FILL thin quad N64P-5 builds, at
#   STARS_LINE_HALF_WIDTH and in the existing STARS_LINE_R/G/B dim band, queued
#   after the fill's own primitive colour;
# * the stage reads the cached record and projects nothing, changes no RDP mode
#   of its own, and allocates nothing.
# ---------------------------------------------------------------------------

def test_draw_horizon_queues_nothing_unless_the_cached_horizon_is_visible() -> None:
    """The queue gate is the cached record's visible flag, read before any RDP call
    of the stage: starfield_horizon_line reports visible 0 for the straight-up and
    straight-down views and for every view that leaves the horizon wholly off the
    screen, and US-2's "Nothing is queued when the horizon reports visible 0" makes
    those frames draw no line and no fill -- the pre-horizon frame.  The stage is in
    the standard-mode line band: draw_constellations(), draw_horizon(),
    rdpq_set_mode_fill, in that order every frame, so the fill mode the stars need
    is restored after it and the ground never covers a star."""
    body = _function_body("draw_horizon")

    gate = re.search(r"if\s*\(\s*!\s*g_horizon\.visible\s*\)\s*\{\s*return;\s*\}", body)
    assert gate is not None, (
        "draw_horizon does not gate on the cached horizon's visible flag, so a view "
        "whose horizon is off the screen still queues a ground fill and a line"
    )
    first_rdpq = min(body.index(token)
                     for token in ("rdpq_mode_combiner", "rdpq_set_prim_color",
                                   "rdpq_fill_rectangle", "rdpq_triangle"))
    assert gate.start() < first_rdpq, (
        "draw_horizon reaches the RDP before the visible gate, so the gate is not a "
        "gate on the queue"
    )

    loop = _frame_loop()
    positions = [loop.index("draw_constellations()"), loop.index("draw_horizon();"),
                 loop.index("rdpq_set_mode_fill")]
    assert positions == sorted(positions), (
        "draw_horizon is not called in the standard-mode line band between the "
        f"constellation lines and the fill mode the stars need: {positions}"
    )
    assert len(re.findall(r"draw_horizon\s*\(\s*\)\s*;", loop)) == 1, (
        "the frame loop queues the horizon stage more than once per frame"
    )

    for call in ("starfield_horizon_line", "starfield_build_basis", "starfield_project",
                 "starfield_project_vector", "starfield_project_segment_vector",
                 "view_cache_refresh", "sinf", "cosf", "tanf", "atan2f", "sqrtf"):
        assert re.search(rf"\b{call}\s*\(", body) is None, (
            f"draw_horizon calls {call}: the horizon stage re-does projection or "
            "trigonometry the cached record and the quad's one sky_sqrtf already "
            "cover"
        )
    assert re.search(r"\bdouble\b", body) is None, (
        "draw_horizon does line geometry in double precision, which the AGENTS.md "
        "on-console rule and the single-precision render layers rule out"
    )
    assert re.search(r"\b(malloc|calloc|realloc|alloca)\s*\(", body) is None, (
        "draw_horizon allocates at draw time instead of reading the static cache"
    )
    assert re.search(r"\brdpq_set_mode", body) is None, (
        "draw_horizon changes the RDP mode itself: the standard mode the stage needs "
        "is the frame loop's line band, and fill mode is restored there before "
        "draw_stars"
    )


def test_the_ground_fill_is_named_and_counts_as_black_under_the_smoke_checker() -> None:
    """US-2's ground rule: the fill's Rec.601 luma -- the luma
    tools/check_screenshot.py counts with, under the very weights that file already
    uses -- sits below its BLACK_LUMINANCE_MAX, so the filled ground still counts as
    black and MAX_NONBLACK_FRACTION is unchanged when the horizon stage lands.  The
    triple is three named components rather than a literal in the middle of the draw
    stage, and the stage fills with them through the primitive colour the flat
    combiner writes out, as rdpq_fill_rectangle scanline quads -- not with
    rdpq_attach_clear and not in a mode of its own."""
    channels = (
        _define_number(_MAIN_C, "HORIZON_GROUND_R", ROM_MAIN),
        _define_number(_MAIN_C, "HORIZON_GROUND_G", ROM_MAIN),
        _define_number(_MAIN_C, "HORIZON_GROUND_B", ROM_MAIN),
    )
    assert all(channel == int(channel) for channel in channels), (
        f"the ground channels {channels} are not whole 0..255 colour channel values"
    )
    black_max = float(screenshot_checker.BLACK_LUMINANCE_MAX)
    luma = sum(value * weight
               for value, weight in zip(channels, screenshot_checker.LUMA_WEIGHTS,
                                        strict=True))
    assert luma < black_max, (
        f"the ground fill's Rec.601 luma {luma:.2f} reaches the {black_max} "
        "BLACK_LUMINANCE_MAX the smoke checker counts as black, so the filled ground "
        "would stop counting as sky and MAX_NONBLACK_FRACTION would move"
    )

    body = _function_body("draw_horizon")
    assert re.search(
        r"rdpq_set_prim_color\s*\(\s*RGBA32\s*\(\s*HORIZON_GROUND_R,\s*HORIZON_GROUND_G,\s*"
        r"HORIZON_GROUND_B,\s*255\s*\)\s*\)\s*;",
        body,
    ), (
        "draw_horizon does not set the ground's primitive colour from the three named "
        "components with an opaque alpha"
    )
    assert re.search(r"rdpq_fill_rectangle\s*\(", body), (
        "draw_horizon does not fill the ground with rdpq_fill_rectangle scanline quads"
    )
    assert re.search(r"\brdpq_mode_combiner\s*\(\s*RDPQ_COMBINER_FLAT\s*\)\s*;", body), (
        "draw_horizon does not set the flat combiner the fill rectangles and the line "
        "quad need to come out as their primitive colour"
    )
    assert re.search(r"\brdpq_attach_clear\s*\(", body) is None, (
        "draw_horizon clears with rdpq_attach_clear instead of filling the "
        "below-line bands; the anti-pattern docs/specs/N64P-11-prd.yaml's US-2 "
        "names (fail()'s error screen keeps its own clear, outside this stage)"
    )


def test_the_horizon_line_is_the_n64p5_thin_quad_in_the_stars_line_band() -> None:
    """The horizon itself is drawn the way N64P-5 draws a segment -- the PRD's US-2
    Decision: "draw the horizon itself with N64P-5's two-triangle thin quad at the
    existing STARS_LINE_R/G/B band ... at 1 px width" -- so the horizon reads like a
    constellation line rather than a new kind of stroke: the line pushed
    STARS_LINE_HALF_WIDTH to either side of itself along its own normal, tiled from
    its four corners by two TRIFMT_FILL triangles, in the existing dim band, and
    queued after the ground fill's own primitive colour so the line reads on top of
    the ground it bounds."""
    body = _function_body("draw_horizon")

    assert len(re.findall(r"rdpq_triangle\s*\(\s*&TRIFMT_FILL\s*,", body)) == 2, (
        "draw_horizon does not queue the horizon as two TRIFMT_FILL triangles, the "
        "thin quad N64P-5 builds for the line primitive rdpq does not have"
    )
    assert len(re.findall(r"rdpq_triangle\s*\(", body)) == 2, (
        "draw_horizon queues more than the two triangles of one quad"
    )
    assert re.search(
        r"rdpq_set_prim_color\s*\(\s*RGBA32\s*\(\s*STARS_LINE_R,\s*STARS_LINE_G,\s*"
        r"STARS_LINE_B,\s*255\s*\)\s*\)\s*;",
        body,
    ), (
        "draw_horizon does not draw the horizon line at the existing STARS_LINE_R/G/B "
        "dim band the constellation lines use"
    )
    assert body.count("STARS_LINE_HALF_WIDTH") == 2, (
        f"draw_horizon scales the line offset {body.count('STARS_LINE_HALF_WIDTH')} "
        "times; the line is moved by the half width once in each of the two "
        "perpendicular components, the 1 px width N64P-5 pins"
    )
    assert re.search(r"offset_x\s*=\s*\(\s*dy / length\s*\)\s*\*\s*STARS_LINE_HALF_WIDTH;",
                     body) and re.search(
        r"offset_y\s*=\s*\(\s*-dx / length\s*\)\s*\*\s*STARS_LINE_HALF_WIDTH;", body), (
        "the horizon quad's edges are not the line moved by the half width along its "
        "own normal, the way draw_constellations moves a segment"
    )
    assert re.search(r"if\s*\(\s*length <= 0\.0f\s*\)\s*\{\s*return;\s*\}", body), (
        "draw_horizon divides the offset by a line length it never checks, so a "
        "degenerate record is divided by zero"
    )

    ground_at = body.index("HORIZON_GROUND_R")
    fills_at = body.index("rdpq_fill_rectangle")
    line_at = body.index("STARS_LINE_R")
    triangles_at = body.index("rdpq_triangle")
    assert ground_at < fills_at < line_at < triangles_at, (
        "draw_horizon does not queue the ground fill first, then the line's primitive "
        "colour, then the line's triangles, so the horizon line is not queued over "
        f"the ground it bounds: {ground_at} {fills_at} {line_at} {triangles_at}"
    )


# ---------------------------------------------------------------------------
# The compass label cache and draw stage (docs/specs/N64P-11-prd.yaml EPIC-2 /
# US-4: "Label N, NE, E, SE, S, SW, W and NW at their projected horizon
# positions with the existing text drawing, hiding the ones off screen", the
# whole pass "skipped wholly when the horizon is not visible").
#
# What the ticket's acceptance criteria turn into source rules:
# * g_compass_screen is a file-scope static struct star_screen[8] declared
#   before main(), one entry per 45-degree azimuth at altitude 0, like every
#   other cached table, so the frame loop allocates nothing;
# * the one rebuild is the starfield_compass_place loop inside
#   view_cache_refresh behind the stamp's early exit and gated on the cached
#   horizon's visible flag -- a compass point stands on the horizon, so a view
#   that hides it hides all eight labels -- and the frame loop never reaches
#   the placement entry point at all, so the pass costs eight projections per
#   rebuilt view and zero per frame (the ticket's performance constraint);
# * draw_compass_labels sits in the frame loop between draw_bodies() and the
#   readout printfs, gates on g_horizon.visible before any printf, skips an
#   entry whose cached placement is not visible or whose glyph rectangle
#   reaches into the reserved readout rectangle (label_rectangle_over_readout,
#   the clearance rule N64P-6 pinned), and prints each remaining entry with
#   rdpq_text_printf under STARS_FONT_ID -- the 8x8 debug mono the labels are
#   pinned to draw with, never the panel font, whose metrics would move the
#   pinned placement maths -- with the name starfield_compass_direction's
#   existing 45-degree buckets give for the slot's own azimuth, so no second
#   name table exists (the PRD's US-3 rule).
# ---------------------------------------------------------------------------

def test_the_compass_cache_is_a_file_scope_static_declared_before_main() -> None:
    """One compass placement slot per 45-degree azimuth at file scope, beside
    the cached tables: the eight placements are frame-to-frame state like the
    star and body screens, and a table that lived in a local of the frame loop
    would be rebuilt empty every frame -- or, worse, not at all, since the
    placement entry point writes through a caller-provided pointer."""
    main_at = _MAIN_C.index("int main(void)")
    declaration = re.search(
        r"^static\s+struct\s+star_screen\s+g_compass_screen\s*\[\s*8\s*\]", _MAIN_C, re.M
    )
    assert declaration is not None, (
        "rom/main.c declares no file-scope static struct star_screen "
        "g_compass_screen[8], so it has no cached placement per compass azimuth "
        "beside the star, body and segment tables"
    )
    assert declaration.start() < main_at, "g_compass_screen is declared inside main()"
    assert re.search(r"\bstruct\s+star_screen\s+g_compass_screen\b", _MAIN_C[main_at:]) is None, (
        "g_compass_screen is also a local of main(), which would reset the cached "
        "placements every frame"
    )


def test_the_compass_table_is_rebuilt_in_view_cache_refresh_under_the_stamp_guard() -> None:
    """The rebuild is the one behind the stamp's early exit: one
    starfield_compass_place per 45-degree azimuth through the frame's basis
    into the cached slot of the same index, after the reuse path has returned
    and before the stamp records the view, with the character count the
    placement's title-safe rule needs read from starfield_compass_direction's
    buckets rather than a second table -- and gated on the cached horizon's
    visible flag, because a compass point stands on the horizon: a view that
    hides it hides all eight labels with it, and the stale slots the skip
    leaves are never drawn, the draw stage gating on the same flag.  The
    entry point is reached nowhere else: not a second time in the file, and
    never in the frame loop, so the pass costs eight projections per rebuilt
    view and zero per frame (docs/specs/N64P-11-prd.yaml's performance
    constraint, the cached-view rule the other tables reuse)."""
    body = _view_cache_body()

    gate = re.search(r"if\s*\(\s*g_horizon\.visible\s*\)\s*\{", body)
    assert gate is not None, (
        "view_cache_refresh does not gate the compass rebuild on the cached "
        "horizon's visible flag, so a view that hides the horizon still pays for "
        "eight projections of labels it never draws"
    )

    walk = re.search(
        r"for\s*\(\s*int i = 0;\s*i < 8;\s*i\+\+\s*\)\s*\{[^{}]*"
        r"45\.0f\s*\*\s*\(float\)i",
        body,
    )
    assert walk is not None, (
        "view_cache_refresh does not walk the eight 45-degree azimuths from the "
        "slot index, so the cached table is not one placement per compass point"
    )

    place = re.search(r"starfield_compass_place\([^;]*;", body)
    assert place is not None, (
        "view_cache_refresh does not call starfield_compass_place, so a cache "
        "miss does not rebuild the compass placements from the frame's basis"
    )
    assert "&g_compass_screen[i]" in place.group(0), (
        "the compass placement is not written into g_compass_screen[i], so the "
        "cached slot the draw stage reads is never rebuilt"
    )
    assert "starfield_compass_direction" in place.group(0), (
        "the compass placement's character count is not read from "
        "starfield_compass_direction's buckets, so the ROM carries a second "
        "name table or a guessed count (docs/specs/N64P-11-prd.yaml US-3)"
    )

    assert gate.start() < walk.start() < place.start(), (
        "the compass rebuild is not inside the g_horizon.visible gate, so a "
        "hidden horizon still projects all eight labels"
    )
    assert (body.index("return;") < body.index("starfield_build_basis")
            < gate.start() < body.index("g_view_stamp = g_view;")), (
        "the compass rebuild is not behind the stamp's early exit and before "
        "the stamp moves, so a reused cache still rebuilds the placements or a "
        "rebuilt one is not recorded for the view it was built from"
    )

    code = _strip_c_comments(_MAIN_C)
    assert len(re.findall(r"\bstarfield_compass_place\s*\(", code)) == 1, (
        "rom/main.c reaches starfield_compass_place more than once: the "
        "cached-table rebuild path is view_cache_refresh alone, and a second "
        "call site would be a rebuild path outside the stamp guard"
    )

    loop = _frame_loop()
    assert re.search(r"\bstarfield_compass_place\s*\(", loop) is None, (
        "the frame loop reaches starfield_compass_place at all, so the compass "
        "placements are projected per frame instead of read from the cache "
        "view_cache_refresh keeps"
    )


def test_draw_compass_labels_is_gated_on_the_horizon_and_prints_with_stars_font() -> None:
    """docs/specs/N64P-11-prd.yaml US-4's criteria over the compass stage: the
    whole pass is skipped when the cached horizon reports not visible, the gate
    read before any printf of the stage; every printed label is one whose
    cached placement the entry point reported visible -- behind the view, off
    the screen, inside the reserved readout rectangle or past the title-safe
    bounds, the cases the flag folds -- and whose own glyph rectangle the
    clearance rule label_rectangle_over_readout keeps off the readout; and the
    label prints through rdpq_text_printf with STARS_FONT_ID, the 8x8 debug
    mono the labels are pinned to draw with (the PRD's Decision -- the panel
    font's metrics would move the pinned placement maths), with the name
    starfield_compass_direction's buckets give for the slot's own azimuth.
    The stage projects nothing, does no trig, allocates nothing and changes no
    RDP mode of its own."""
    body = _function_body("draw_compass_labels")

    gate = re.search(r"if\s*\(\s*!\s*g_horizon\.visible\s*\)\s*\{\s*return;\s*\}", body)
    assert gate is not None, (
        "draw_compass_labels does not gate on the cached horizon's visible "
        "flag, so a view that hides the horizon still prints labels on it"
    )
    printf_at = body.index("rdpq_text_printf")
    assert gate.start() < printf_at, (
        "draw_compass_labels reaches rdpq_text_printf before the visible gate, "
        "so the gate is not a gate on the pass"
    )

    walk = re.search(r"for\s*\(\s*int i = 0;\s*i < 8;\s*i\+\+\s*\)\s*\{", body)
    assert walk is not None, (
        "draw_compass_labels does not walk the eight compass slots, so the "
        "labels are not drawn one per 45-degree azimuth"
    )
    stage = _brace_block(body, body.index("{", walk.start()))

    assert re.search(r"const struct star_screen screen = g_compass_screen\[i\];", stage), (
        "draw_compass_labels does not read the cached placement of "
        "g_compass_screen[i], so the label is not drawn where "
        "view_cache_refresh put it"
    )
    assert re.search(
        r"starfield_compass_direction\(\s*45\.0f\s*\*\s*\(float\)i\s*\)", stage
    ), (
        "draw_compass_labels does not name the slot from "
        "starfield_compass_direction's buckets at the slot's own azimuth, so "
        "the label would carry a name of its own table or of another point"
    )

    visible_at = stage.index("if (!screen.visible)")
    rectangle_at = stage.index("label_rectangle_over_readout")
    stage_printf_at = stage.index("rdpq_text_printf")
    assert visible_at < rectangle_at < stage_printf_at, (
        "draw_compass_labels prints a label before the visible-flag skip or "
        "before the label-rectangle skip, so a label can be drawn off screen, "
        "over the reserved readout rectangle or over the frame-time readout"
    )
    assert stage.index("continue;", rectangle_at) < stage_printf_at, (
        "draw_compass_labels does not skip the label when its rectangle "
        "reaches into the reserved readout rectangle"
    )

    assert re.search(
        r'rdpq_text_printf\(\s*NULL,\s*STARS_FONT_ID,\s*screen\.x,\s*screen\.y,\s*'
        r'"%s",\s*name\s*\)\s*;',
        stage,
    ), (
        "draw_compass_labels does not print the name through "
        "rdpq_text_printf with STARS_FONT_ID at the cached placement, so the "
        "label is not drawn with the one registered font"
    )
    assert "STARS_PANEL_FONT_ID" not in body, (
        "draw_compass_labels draws with STARS_PANEL_FONT_ID: the panel font's "
        "metrics move the pinned placement and clearance maths the PRD's "
        "Decision keeps on the 8x8 debug mono"
    )

    for call in ("starfield_compass_place", "starfield_project", "starfield_project_vector",
                 "starfield_project_segment_vector", "starfield_build_basis",
                 "starfield_horizon_line", "starfield_label_place", "view_cache_refresh",
                 "sinf", "cosf", "tanf", "atanf", "atan2f"):
        assert re.search(rf"\b{call}\s*\(", body) is None, (
            f"draw_compass_labels calls {call}: the compass stage re-does "
            "projection or trigonometry the cached placements cover"
        )
    assert re.search(r"\bdouble\b", body) is None, (
        "draw_compass_labels does label geometry in double precision, which "
        "the AGENTS.md on-console rule and the single-precision render layers "
        "rule out"
    )
    assert re.search(r"\b(malloc|calloc|realloc|alloca|free)\s*\(", body) is None, (
        "draw_compass_labels allocates at draw time instead of reading the "
        "static cache"
    )
    assert re.search(r"\brdpq_set_mode", body) is None, (
        "draw_compass_labels changes the RDP mode itself: the fill mode the "
        "text pass runs in is the frame loop's"
    )


def test_the_compass_stage_sits_between_the_bodies_and_the_readout() -> None:
    """US-4's placement: the compass pass runs in the frame loop after
    draw_bodies() and before the readout printfs -- beside the label stage,
    inside the text stage's tick window -- so the readout is the last text
    written and wins any residual collision with a compass label, and it runs
    exactly once per frame."""
    loop = _frame_loop()

    positions = [loop.index("draw_bodies();"), loop.index("draw_compass_labels();"),
                 loop.index("rdpq_text_printf")]
    assert positions == sorted(positions), (
        "draw_compass_labels is not called between draw_bodies() and the "
        f"readout printfs: {positions}"
    )
    assert len(re.findall(r"draw_compass_labels\s*\(\s*\)\s*;", loop)) == 1, (
        "the frame loop queues the compass stage more than once per frame"
    )


# ---------------------------------------------------------------------------
# The info panel's D-down toggle (docs/specs/N64P-11-prd.yaml EPIC-4 / US-7,
# interview Q02): the hidden-by-default file-scope static, the UI_MODE_SKY-gated
# pressed.d_down branch after the L/R time-rung branch in the pressed chain, the
# transition edge joypad.h declares that makes one press one toggle, and the
# set-time field step and tonight cursor step d_down branches the toggle leaves
# untouched -- which is what makes D-down clash-free.
# ---------------------------------------------------------------------------


@pytest.mark.skipif(not JOYPAD_HEADER.is_file(), reason=f"{JOYPAD_HEADER} not installed")
def test_the_info_panel_toggle_is_a_hidden_by_default_file_scope_static() -> None:
    """US-7's first criterion at source level: the panel is hidden at boot, so
    the default picture -- the one `make smoke` judges with no button pressed --
    shows no extra text.  The state is frame-to-frame state like the other
    toggles, so it is a file-scope static before main() carrying an explicit 0
    initialiser, and no local of main() shadows it, which would reset the toggle
    every frame and make D-down a button that does nothing."""
    code = _strip_c_comments(_MAIN_C)
    main_at = code.index("int main(void)")
    found = re.search(r"^static\s+int\s+g_panel_on\s*=\s*0\s*;", code, re.M)
    assert found is not None, (
        "rom/main.c declares no file-scope int g_panel_on = 0, so the panel is "
        "not hidden by default at boot"
    )
    assert found.start() < main_at, "g_panel_on is declared inside main()"
    assert re.search(r"\bint\s+g_panel_on\b", code[main_at:]) is None, (
        "g_panel_on is also a local of main(), which resets the toggle every frame"
    )


@pytest.mark.skipif(not JOYPAD_HEADER.is_file(), reason=f"{JOYPAD_HEADER} not installed")
def test_d_down_toggles_the_panel_only_in_the_sky_view_after_the_ladder_branch() -> None:
    """docs/specs/N64P-11-prd.yaml EPIC-4 / US-7 and interview Q02: D-down is
    the info-panel toggle and is accepted only in UI_MODE_SKY, on the frame
    loop's one joypad_get_buttons_pressed snapshot -- the transition edge the
    header declares, so one press is one toggle and a held button does not
    flicker.  The branch sits after the L/R time-rung branch in the pressed
    chain and ahead of the mode blocks that follow it, and it leaves the D-pad's
    two other jobs alone: the set-time field step (set_time_step_field(-1) under
    UI_MODE_SET_TIME) and the tonight cursor walk (g_tonight_cursor++ plus
    tonight_fit_cursor under UI_MODE_TONIGHT) keep their own d_down handling,
    which is what makes D-down free in the sky view and clash-free overall."""
    header = JOYPAD_HEADER.read_text(encoding="utf-8")
    buttons = header[header.index("typedef union joypad_buttons_u"):]
    buttons = buttons[:buttons.index("joypad_buttons_t;")]
    assert re.search(r"unsigned\s+d_down\s*:\s*1\s*;", buttons), (
        f"{JOYPAD_HEADER} no longer declares the d_down bit of joypad_buttons_t, "
        "so the panel toggle has no pressed edge to condition on"
    )

    loop = _frame_loop()
    assert len(re.findall(r"joypad_get_buttons_pressed\s*\(", loop)) == 1, (
        "the frame loop reads the transition buttons more than once per frame, "
        "so the panel toggle no longer shares the one snapshot the one-toggle-"
        "per-press pattern is built on"
    )
    assert loop.index("joypad_get_buttons_pressed") < loop.index("if (pressed.d_down)"), (
        "the panel toggle reads the pressed edge before the snapshot, so one "
        "press would act on a frame that already reported the button as held"
    )

    shape = (r"if\s*\(\s*pressed\.d_down\s*\)\s*\{\s*"
             r"if\s*\(\s*g_ui_mode\s*==\s*UI_MODE_SKY\s*\)\s*\{\s*"
             r"g_panel_on\s*=\s*!\s*g_panel_on\s*;\s*\}\s*\}")
    toggle = re.search(shape, loop)
    assert toggle is not None, (
        "the frame loop has no if (pressed.d_down) { if (g_ui_mode == "
        "UI_MODE_SKY) { g_panel_on = !g_panel_on; } } branch, so D-down does "
        "not toggle the panel in the sky view"
    )
    block = _brace_block(loop, loop.index("{", toggle.start()))
    assert re.fullmatch(
        r"\{\s*if\s*\(\s*g_ui_mode\s*==\s*UI_MODE_SKY\s*\)\s*\{\s*"
        r"g_panel_on\s*=\s*!\s*g_panel_on\s*;\s*\}\s*\}",
        block, re.S), (
        f"the panel toggle branch is {block!r} rather than exactly the "
        "UI_MODE_SKY-gated flip of g_panel_on, so one press does more or less "
        "than toggle the panel"
    )
    assert len(re.findall(r"g_panel_on\s*=[^=]", loop)) == 1, (
        "the frame loop writes g_panel_on more than once per frame, so one "
        "press is not one toggle"
    )

    ladder_at = loop.index("if (pressed.l || pressed.r)")
    ladder_brace = loop.index("{", ladder_at)
    ladder_end = ladder_brace + len(_brace_block(loop, ladder_brace))
    assert ladder_end <= toggle.start(), (
        "the panel toggle branch does not sit after the L/R time-rung branch in "
        "the pressed chain, where docs/specs/N64P-11-prd.yaml EPIC-4 places it"
    )
    assert loop[ladder_end:toggle.start()].strip() == "", (
        "another statement sits between the L/R time-rung branch and the panel "
        "toggle, so the toggle is not the branch the PRD places right after it"
    )

    set_time = re.search(
        r"if\s*\(\s*g_ui_mode\s*==\s*UI_MODE_SET_TIME\s*\)\s*\{\s*"
        r"if\s*\(\s*pressed\.d_left\s*\)", loop)
    assert set_time is not None, (
        "the frame loop has no set-time D-pad block at all, so the field step "
        "the panel toggle must leave alone is gone"
    )
    set_time_block = _brace_block(loop, loop.index("{", set_time.start()))
    assert re.search(
        r"if\s*\(\s*pressed\.d_down\s*\)\s*\{\s*set_time_step_field\s*\(\s*-1\s*\)\s*;\s*\}",
        set_time_block), (
        "the set-time field step's d_down branch is no longer "
        "set_time_step_field(-1): the panel toggle touched the editor it must "
        "leave alone"
    )
    assert toggle.start() < set_time.start(), (
        "the panel toggle branch does not sit ahead of the set-time D-pad block "
        "in the pressed chain"
    )

    tonight_block = _tonight_dpad_block()
    assert re.search(
        r"if\s*\(\s*pressed\.d_down\s*\)\s*\{\s*g_tonight_cursor\+\+\s*;\s*"
        r"tonight_fit_cursor\s*\(\s*\)\s*;\s*\}", tonight_block), (
        "the tonight cursor step's d_down branch is no longer "
        "g_tonight_cursor++ plus tonight_fit_cursor(): the panel toggle touched "
        "the cursor walk it must leave alone"
    )


# ---------------------------------------------------------------------------
# The info panel's printfs (docs/specs/N64P-11-prd.yaml EPIC-4 / US-8): the
# two lines the D-down state reveals -- the frame-time milliseconds line off
# the existing stage tick windows and the render layer's direction line off
# g_view -- gated on g_panel_on alone, printed with the panel font in the
# band main() derives below the readouts, and the panel's timing held to the
# stage windows and the formatter alone.
# ---------------------------------------------------------------------------


def test_the_info_panel_prints_the_frame_time_and_direction_when_shown() -> None:
    """US-8's first two criteria at source level: when g_panel_on is set the
    frame loop prints exactly two panel-font lines just below the readouts --
    the frame-time milliseconds line and the direction line the render layer's
    formatter writes -- and neither line reaches for a timing source beyond
    the existing stage tick windows.  The ms line's value is the frame's total
    window through TICKS_TO_MS, the tick-to-milliseconds the stage log's
    total_ms and README's frame-time table use, cast to the float the existing
    "%.1f" format takes: no new clock or timing API and no per-frame maths
    beyond that cast, and no unit mark, because the panel charset is
    uppercase-only and rdpq_text_printf skips a glyph the font does not carry
    (the N64P-11-10 Decision keeps the units off every panel-font line).  The
    direction line is starfield_view_readout of g_view written into a buffer
    the formatter's own STARFIELD_READOUT_MAX_BYTES contract guards and
    printed as one "%s" string -- the ticket's 'S 180 / 30' form the render
    harness holds at exact-string equality -- so no formatting maths happens
    in the frame loop at all.  The block sits inside the text stage's tick
    window, after the compass pass and before the two screens and the readouts:
    the screens' opaque panels cover the panel's text while either is open and
    the readout stays the last text written."""
    loop = _frame_loop()

    gates = list(re.finditer(r"if\s*\(\s*g_panel_on\s*\)\s*\{", loop))
    assert len(gates) == 1, (
        f"the frame loop has {len(gates)} if (g_panel_on) branches: the panel's "
        "two printfs hang off the one toggle state in one block, so the default "
        "picture -- which presses no button -- shows no panel text"
    )
    gate = gates[0]
    block = _brace_block(loop, loop.index("{", gate.start()))

    printfs = re.findall(r"rdpq_text_printf\s*\(", block)
    assert len(printfs) == 2, (
        f"the g_panel_on block prints {len(printfs)} lines: the panel is the "
        "milliseconds line and the formatter's direction line, and no third "
        "text hangs off the toggle"
    )
    assert len(re.findall(
        r"rdpq_text_printf\(\s*NULL,\s*STARS_PANEL_FONT_ID,", block)) == 2, (
        "the panel does not print both lines with STARS_PANEL_FONT_ID: the "
        "panel font's metrics are what the derived baselines and the "
        "title-safe verification were built for"
    )
    assert "g_readout_local" not in block and "%04d" not in block, (
        "the panel's block carries the applied-instant readout's fields: the "
        "date and time stay the always-on line, never folded into the panel "
        "(the interview's non-goal)"
    )

    assert re.search(
        r'rdpq_text_printf\(\s*NULL,\s*STARS_PANEL_FONT_ID,\s*\(int\)readout_x,\s*'
        r'\(int\)panel_ms_y,\s*"%\.1f",\s*'
        r'\(float\)TICKS_TO_MS\(\s*g_ticks_total\s*\)\s*\)', block), (
        "the panel has no frame-time line printing (float)TICKS_TO_MS of "
        'g_ticks_total with the existing "%.1f" format: the milliseconds come '
        "from the frame's total stage window through the project's "
        "tick-to-milliseconds, at the format the old debug-font frame line "
        "used, and without the unit mark the uppercase-only charset cannot "
        "carry -- a format naming it would print a number with a hole where "
        "the unit was"
    )
    windows = re.findall(r"g_ticks_\w+", block)
    assert windows == ["g_ticks_total"], (
        f"the panel's block reads {windows} as its timing: the existing stage "
        "tick windows are the panel's only timing source, and the frame time "
        "is the total window"
    )
    for api in ("TICKS_READ", "TICKS_SINCE", "TICKS_DISTANCE", "get_ticks",
                "delta_time", "display_get"):
        assert api not in block, (
            f"the panel's block reaches for {api}: no new clock or timing API "
            "and no wall-clock read feeds the panel, the stage windows alone do"
        )

    buffer_decl = re.search(
        r"char\s+(?P<buf>\w+)\[\s*STARFIELD_READOUT_MAX_BYTES\s*\]\s*;", block)
    assert buffer_decl is not None, (
        "the panel's block declares no STARFIELD_READOUT_MAX_BYTES buffer for "
        "the formatter: the direction line is written into a caller-provided "
        "buffer the formatter's own size contract guards"
    )
    buf = buffer_decl.group("buf")
    assert re.search(
        rf"starfield_view_readout\(\s*&g_view,\s*{buf},\s*"
        rf"sizeof\(\s*{buf}\s*\)\s*\)\s*;", block), (
        "the panel does not feed the printf from starfield_view_readout of "
        "g_view into the whole buffer: the direction line is the render "
        "layer's formatter's output, not formatting maths in the frame loop"
    )
    assert re.search(
        rf'rdpq_text_printf\(\s*NULL,\s*STARS_PANEL_FONT_ID,\s*\(int\)readout_x,\s*'
        rf'\(int\)panel_dir_y,\s*"%s",\s*{buf}\s*\)', block), (
        "the panel's direction line does not print the formatter's buffer as "
        'one "%s" string at the derived direction baseline'
    )

    text_tick = loop.index("text_tick = TICKS_READ();")
    text_end = loop.index("g_ticks_text = TICKS_SINCE(text_tick);")
    gate_end = gate.start() + len(block)
    assert text_tick < gate.start() < gate_end < text_end, (
        "the panel's block does not sit inside the text stage's tick window, "
        "so the panel's printfs and the formatter call fall outside the text "
        "window the frame-time measurement reads"
    )
    assert loop.index("draw_compass_labels();") < gate.start(), (
        "the panel prints before the compass pass, so a compass label can "
        "land over the panel with no later text to win the collision"
    )
    for screen in ("draw_set_time_screen", "draw_tonight_panel"):
        assert gate_end < loop.index(screen), (
            f"the panel prints after {screen}: the screens' opaque panels "
            "cover the panel's text while either is open, and the panel does "
            "not fight the screens over the rows"
        )
    readout = re.search(
        r'rdpq_text_printf\(\s*NULL,\s*STARS_PANEL_FONT_ID,\s*'
        r'\(int\)readout_x,\s*\(int\)readout_instant_y,', loop)
    assert readout is not None, "the frame loop prints no readout line at all"
    assert gate_end < readout.start(), (
        "the panel prints after the readout lines, so the readout is no "
        "longer the last text written"
    )


def test_the_info_panel_baselines_are_derived_below_the_readouts_and_verified() -> None:
    """US-8's third criterion at source level: the panel's two baselines are
    derived in main() from the loaded metrics, never laid out by hand -- the
    first at the reserved readout rectangle's bottom bound plus one glyph
    height, so the panel's whole text rectangles start at STARFIELD_LABEL_
    RESERVED_MAX_Y and never reach into the band the two readouts own, the
    second one glyph height below the first, the pitch the readout pair
    stacks at -- and both are verified at boot through starfield_text_inside_bounds
    against the widest line each format prints (PANEL_MS_MAX_CHARS and
    PANEL_DIR_MAX_CHARS, the formatter's longest line less its NUL), stopping
    the ROM through fail() when a font's metrics would put a panel line out of
    the title-safe area.  The band the derived baselines name is also the one
    above the compass label band: the view's altitude stays within [0, 90], so
    the horizon's image sits at or below the screen's middle row and every
    compass label's rectangle starts a debug glyph height above it, rows this
    panel never reaches."""
    code = _strip_c_comments(_MAIN_C)
    main_body = code[code.index("int main(void)"):]

    assert re.search(
        r"panel_ms_y\s*=\s*STARFIELD_LABEL_RESERVED_MAX_Y\s*\+\s*"
        r"g_panel_glyph_height_px\s*;", main_body), (
        "main() does not derive the panel's first baseline from the reserved "
        "readout rectangle's bottom bound plus the loaded glyph height, so "
        "the panel's rectangle top is not flush with the band the readouts own"
    )
    assert re.search(
        r"panel_dir_y\s*=\s*panel_ms_y\s*\+\s*g_panel_glyph_height_px\s*;",
        main_body), (
        "main() does not stack the direction line one loaded glyph height "
        "below the milliseconds line, so the two panel lines are not the "
        "pitch the readout pair stacks at"
    )
    assert re.search(
        r"if\s*\(\s*!\s*starfield_text_inside_bounds\(\s*readout_x,\s*"
        r"panel_ms_y,\s*PANEL_MS_MAX_CHARS,\s*g_panel_glyph_advance_px,\s*"
        r"g_panel_glyph_height_px\s*\)\s*\|\|\s*!\s*"
        r"starfield_text_inside_bounds\(\s*readout_x,\s*panel_dir_y,\s*"
        r"PANEL_DIR_MAX_CHARS,\s*g_panel_glyph_advance_px,\s*"
        r"g_panel_glyph_height_px\s*\)\s*\)\s*\{\s*"
        r'fail\(\s*"panel outside the title-safe bounds"', main_body, re.S), (
        "main() does not verify both derived panel baselines through "
        "starfield_text_inside_bounds against the widest lines and stop the "
        "ROM through fail() when a font's metrics would put a panel line out "
        "of the title-safe area"
    )
    assert _define_number(_MAIN_C, "PANEL_MS_MAX_CHARS", ROM_MAIN) == 8, (
        "the frame-time line is not verified at 8 characters, the widest "
        '"%.1f" prints for an int32_t tick distance through TICKS_TO_MS '
        '("-45812.0", the signed range\'s negative bound)'
    )
    assert re.search(
        r"#define\s+PANEL_DIR_MAX_CHARS\s+\(\s*STARFIELD_READOUT_MAX_BYTES\s*"
        r"-\s*1\s*\)", _MAIN_C), (
        "the direction line is not verified at the formatter's longest line "
        'less its NUL, STARFIELD_READOUT_MAX_BYTES - 1 ("SW 359 / -90", 12 '
        "characters), so the verification width and the formatter's buffer "
        "contract can drift apart"
    )


# ---------------------------------------------------------------------------
# The zoom ladder's C-left/C-right rung steps (docs/specs/N64P-12-prd.yaml
# EPIC-2 / US-2): the two pressed-edge branches in the sky-view pressed chain,
# the starfield_zoom step with the +1/-1 delta the spec names and the cache
# invalidation behind its return-1 test, the rung's carrier -- the file-scope
# g_view.fov_degrees field, written directly only by the boot initialiser --
# and the transition edge joypad.h declares that makes one press one rung.  The
# stamp side of the same rule is held by
# test_the_view_cache_is_reused_only_when_the_stamped_view_is_unchanged above,
# which compares fov_degrees against the stamp with the other two fields.
# ---------------------------------------------------------------------------


def _c_left_branch() -> str:
    """The whole ``if (pressed.c_left) { ... }`` branch of the frame loop, comments
    stripped: what one C-left press does."""
    loop = _frame_loop()
    match = re.search(r"if\s*\(\s*pressed\.c_left\s*\)\s*\{", loop)
    assert match is not None, "the frame loop has no if (pressed.c_left) branch at all"
    return _brace_block(loop, loop.index("{", match.start()))


def _c_right_branch() -> str:
    """The whole ``if (pressed.c_right) { ... }`` branch of the frame loop, comments
    stripped: what one C-right press does."""
    loop = _frame_loop()
    match = re.search(r"if\s*\(\s*pressed\.c_right\s*\)\s*\{", loop)
    assert match is not None, "the frame loop has no if (pressed.c_right) branch at all"
    return _brace_block(loop, loop.index("{", match.start()))


@pytest.mark.skipif(not JOYPAD_HEADER.is_file(), reason=f"{JOYPAD_HEADER} not installed")
def test_the_zoom_branches_step_one_rung_per_press_through_the_transition_api() -> None:
    """docs/specs/N64P-12-prd.yaml EPIC-2 / US-2: C-left zooms in one rung and
    C-right zooms out one rung, both on the frame loop's one
    joypad_get_buttons_pressed snapshot -- the transition edge joypad.h declares,
    so one press is one rung and a button held through several frames steps once.
    Each branch is the UI_MODE_SKY-gated starfield_zoom step on g_view with the
    delta the spec names -- +1 for C-left, -1 for C-right -- and the view-cache
    invalidation sits behind the return-1 test, so a press at rung 0 or rung 4,
    where starfield_zoom clamps silently and returns 0, is a no-op that leaves
    the cache serving the frame while a real rung change rebuilds every cached
    table through the single stamp.  The branches write nothing else: no
    g_lines_on, no label tier, no panel flag, no sky stamp and no dirty flag --
    zoom moves the view, never the sky -- and they sit in the pressed chain ahead
    of the frame's projection, so a press lands in the same frame's
    view_cache_refresh.  Reading the held, released or absolute button state
    instead of the transition snapshot is what makes a held button walk the
    whole ladder, which the acceptance criteria rule out."""
    header = JOYPAD_HEADER.read_text(encoding="utf-8")
    buttons = header[header.index("typedef union joypad_buttons_u"):]
    buttons = buttons[:buttons.index("joypad_buttons_t;")]
    for bit in ("c_left", "c_right"):
        assert re.search(rf"unsigned\s+{bit}\s*:\s*1\s*;", buttons), (
            f"{JOYPAD_HEADER} no longer declares the {bit} bit of joypad_buttons_t, "
            "so the zoom branches have no pressed edge to condition on"
        )

    loop = _frame_loop()
    snapshot = re.search(
        r"pressed\s*=\s*joypad_get_buttons_pressed\s*\(\s*JOYPAD_PORT_1\s*\)\s*;", loop)
    assert snapshot is not None, (
        "the frame loop reads no joypad_get_buttons_pressed snapshot, so the zoom "
        "branches have no pressed edge to step on"
    )
    refresh_at = loop.index("view_cache_refresh();")
    for button in ("c_left", "c_right"):
        branch_at = loop.index(f"if (pressed.{button})")
        assert snapshot.end() < branch_at, (
            f"the {button} branch reads the pressed edge before the snapshot, so one "
            "press would step on a frame that already reported the button as held"
        )
        assert branch_at < refresh_at, (
            f"the {button} branch does not sit in the pressed chain ahead of the "
            "frame's projection, so a press would not reach this frame's cache "
            "decision"
        )

    left = _c_left_branch()
    assert re.fullmatch(
        r"\{\s*if\s*\(\s*g_ui_mode\s*==\s*UI_MODE_SKY\s*\)\s*\{\s*"
        r"if\s*\(\s*starfield_zoom\s*\(\s*&g_view\s*,\s*\+1\s*\)\s*\)\s*\{\s*"
        r"g_view_cache_valid\s*=\s*0\s*;\s*\}\s*\}\s*\}",
        left, re.S), (
        f"the C-left branch is {left!r} rather than the starfield_zoom(g_view, +1) "
        "step inside the sky-view guard with the cache invalidation behind the "
        "return-1 test, so one C-left press does more or less than zoom in one "
        "rung and rebuild only on a real change"
    )
    right = _c_right_branch()
    assert re.fullmatch(
        r"\{\s*if\s*\(\s*g_ui_mode\s*==\s*UI_MODE_SKY\s*\)\s*\{\s*"
        r"if\s*\(\s*starfield_zoom\s*\(\s*&g_view\s*,\s*-1\s*\)\s*\)\s*\{\s*"
        r"g_view_cache_valid\s*=\s*0\s*;\s*\}\s*\}\s*\}",
        right, re.S), (
        f"the C-right branch is {right!r} rather than the starfield_zoom(g_view, -1) "
        "step inside the sky-view guard with the cache invalidation behind the "
        "return-1 test, so one C-right press does more or less than zoom out one "
        "rung and rebuild only on a real change"
    )

    code = _strip_c_comments(_MAIN_C)
    assert re.search(r"\bjoypad_get_buttons_held\s*\(", code) is None, (
        "rom/main.c reads the held buttons, which a button held across frames "
        "reports every frame -- the repeated rung step the acceptance criteria "
        "rule out"
    )
    assert re.search(r"\bjoypad_get_buttons_released\s*\(", code) is None, (
        "rom/main.c steps the rung on the released buttons instead of the pressed "
        "transition"
    )
    assert re.search(r"\bjoypad_get_buttons\s*\(", code) is None, (
        "rom/main.c reads the absolute button state, which cannot tell a new press "
        "from a held button without a previous state of its own"
    )


def test_the_zoom_rung_is_the_view_field_and_the_two_branches_are_its_only_step() -> None:
    """The rung the C-left/C-right branches step is g_view.fov_degrees itself --
    the file-scope struct star_view the stamp, the basis and the readout all read
    -- initialised from the ZOOM_STEP knob at boot (tests/test_zoom_knob.py pins
    that write) and moved at runtime only through starfield_zoom, which reads the
    rung off the view's current field and writes the ladder's own value back.  So
    the one direct write to g_view.fov_degrees in rom/main.c is the boot
    initialiser, starfield_fov_degrees is the ladder lookup the boot reads once
    and no frame re-reads, and the two pressed-edge branches above are the only
    starfield_zoom calls: one rung lives in one field, the stamp comparison reads
    the same field the branches write, and no rung path can move the rung behind
    the stamp's back."""
    code = _strip_c_comments(_MAIN_C)
    main_at = code.index("int main(void)")

    declaration = re.search(r"^static\s+struct\s+star_view\s+g_view\s*=", code, re.M)
    assert declaration is not None, (
        "rom/main.c declares no file-scope struct star_view g_view, so the zoom "
        "rung has no carrier at the view the stamp and the basis are built from"
    )
    assert declaration.start() < main_at, "g_view is declared inside main()"
    assert re.search(r"\bstruct\s+star_view\s+g_view\s*;", code[main_at:]) is None, (
        "g_view is also a local of main(), which resets the rung every frame"
    )

    writes = re.findall(r"g_view\s*\.\s*fov_degrees\s*=(?!=)", code)
    assert len(writes) == 1, (
        f"rom/main.c assigns g_view.fov_degrees {len(writes)} times: the boot "
        "initialiser is the one direct write, and every runtime step goes through "
        "starfield_zoom, which reads the rung off the same field the stamp compares"
    )
    assert re.search(
        r"g_view\.fov_degrees\s*=\s*starfield_fov_degrees\s*\(\s*ZOOM_STEP\s*\)\s*;",
        code), (
        "the one direct write to g_view.fov_degrees is not the boot initialiser "
        "from the ZOOM_STEP knob through the ladder's own lookup"
    )
    assert len(re.findall(r"\bstarfield_fov_degrees\s*\(", code)) == 1, (
        "rom/main.c reads the ladder lookup more than once: the boot initialiser "
        "is the one place the rung opens from the knob, and no frame re-derives it"
    )

    deltas = re.findall(r"\bstarfield_zoom\s*\(\s*&g_view\s*,\s*([+-]1)\s*\)", code)
    assert len(re.findall(r"\bstarfield_zoom\s*\(", code)) == 2, (
        "rom/main.c reaches starfield_zoom more than twice: the C-left and "
        "C-right pressed-edge branches are the only rung steps, and a third caller "
        "moves the rung behind the stamp's back"
    )
    assert sorted(deltas) == ["+1", "-1"], (
        f"the two starfield_zoom steps carry {sorted(deltas)}, not the +1 and -1 "
        "the spec names: C-left zooms in one rung and C-right zooms out one rung"
    )


def test_the_stick_pan_rate_is_scaled_by_the_views_field_of_view() -> None:
    """docs/specs/N64P-12-prd.yaml EPIC-2 / US-3: the pan rate scales with the rung, so
    a full-deflection pan crosses roughly the same number of screen widths per second at
    every rung.  ``stick_delta_degrees`` reads the factor through the render layer's
    ``starfield_pan_scale(g_view.fov_degrees)`` -- never an inline ``fov / 90`` restatement
    of the ladder -- and multiplies the stick-scaled rate by it: exactly 1.0 at rung 0, so
    the pinned 60 deg/s opening rate is bit-identical there, and about 6.7 deg/s at rung
    4's 10-degree field.  The deadzone rule and STARS_PAN_DEGREES_PER_SECOND are
    untouched -- only the rung factor moves -- and the function adds no clamp of its own:
    ``starfield_apply_view``'s azimuth wrap through ``skytime_normalize_deg`` stays the
    only view clamp."""
    code = _strip_c_comments(_MAIN_C)
    start = code.index("static float stick_delta_degrees(")
    body = _brace_block(code, code.index("{", start))

    assert re.search(
        r"starfield_pan_scale\s*\(\s*g_view\.fov_degrees\s*\)", body
    ), (
        "stick_delta_degrees does not read the pan factor through the render layer's "
        "starfield_pan_scale(g_view.fov_degrees), so the rate cannot scale with the rung"
    )
    assert re.search(r"\bfov\w*\s*/\s*90", body) is None, (
        "stick_delta_degrees restates the fov/90 ratio inline instead of reading "
        "starfield_pan_scale, so the ladder has a second statement to drift"
    )
    assert re.search(
        r"if\s*\(\s*stick\s*>=\s*-STARS_STICK_DEADZONE\s*&&\s*"
        r"stick\s*<=\s*STARS_STICK_DEADZONE\s*\)\s*\{\s*return\s+0\.0f;\s*\}",
        body,
    ), (
        "the deadzone rule is not the pinned early return, so the rung scaling moved "
        "something other than the rate"
    )
    assert re.search(
        r"return\s+\(float\)stick\s*\*\s*\(STARS_PAN_DEGREES_PER_SECOND\s*"
        r"/\s*\(float\)STARS_STICK_MAX\)\s*\*\s*\w+\s*\*\s*delta_time\s*;",
        body,
    ), (
        "the stick-scaled rate is not the pinned STARS_PAN_DEGREES_PER_SECOND expression "
        "multiplied by one factor and the frame time, so the scaling moved the rate "
        "constant or the deadzone instead of the rung factor"
    )
    assert re.search(r"\b(normalize|clamp|fmod|wraptor)\w*\s*\(", body, re.I) is None, (
        "stick_delta_degrees clamps or wraps the view itself; the azimuth wrap through "
        "skytime_normalize_deg in starfield_apply_view is the only view clamp"
    )

