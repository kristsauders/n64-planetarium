"""The compile-time simulated pan (docs/specs/N64P-9-prd.yaml US-7).

The ticket measures the frame loop "at the opening view and while panning", and its
Decision produces the panning case at build time instead of shipping a control for it:
``rom/Makefile`` defines ``SIMULATED_PAN_FRAMES`` (default 0) and ``rom/main.c``'s
``stick_delta_degrees`` feeds the view a fixed azimuth/altitude step for that many frames.
What this gate holds that design to:

* the define is a ``CFLAGS`` input of the console build with an off default, so
  ``make rom`` builds the ROM it built before the define existed and
  ``make rom SIMULATED_PAN_FRAMES=N`` builds the measurement ROM;
* the objects depend on the value, not just on the source timestamps -- without that, a
  ``make rom SIMULATED_PAN_FRAMES=N`` straight after a default build would find every
  object up to date, relink the objects of the old define and still be called a
  simulated-pan ROM;
* every line of the feature is inside a ``#if SIMULATED_PAN_FRAMES > 0`` region, and the
  only such region in the frame path is inside ``stick_delta_degrees``, whose deadzone
  rule is untouched for every other frame and whose stick-scaled rate and simulated step
  both carry the rung's ``starfield_pan_scale(g_view.fov_degrees)`` factor -- exactly 1.0
  at rung 0, so the rung-0 sequence is numerically unchanged;
* the frame loop stays as ``tests/test_rom_source.py`` pins it: no fifth ``debugf``, no
  new ``joypad_*`` call, and the pan line reached through one call in a measurement
  branch, so no frame logs a line per frame and no runtime control appears;
* the pan line's documented shape (frames, the two axis deltas, the view it reached) is
  what a reader of ``build/ares_stdout.log`` parses, and a real simulated-pan smoke log is
  matched against it: the deltas are exactly ``frames * SIMULATED_PAN_AZIMUTH_DEGREES``,
  which is what makes the sequence fixed rather than merely non-zero.

Run with `python3 -m pytest -q tests/test_simulated_pan.py` or as part of `make test`.
Both build-time gates skip when the N64 toolchain (``N64_INST``) is not installed; the log
gate runs `make smoke SIMULATED_PAN_FRAMES=<N>` itself -- carrying a ``SMOKE_ARES_LOG``
override so the measurement run writes its own log and never the shared
``build/ares_stdout.log`` the frame-cost gate judges -- and skips when that gate exits 2 on
an emulator that cannot render.
"""

from __future__ import annotations

import os
import re
import subprocess
from itertools import pairwise
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
ROM_MAKEFILE = ROOT / "rom" / "Makefile"
ROM_MAIN = ROOT / "rom" / "main.c"

#: The frame count the build gate asks the simulated-pan ROM for.  It is this test's own
#: input, not a contract: any N > 0 exercises the same code path, and 120 is the value the
#: ticket's measurements run used.
BUILD_GATE_FRAMES = 120

#: The stage name the pan line carries, and the log the smoke gate writes it into.
PAN_LOG_NAME = "stage: simulated pan"
SMOKE_ARES_LOG = ROOT / "build" / "ares_stdout.log"

#: The measurement run's own log.  ``make smoke SIMULATED_PAN_FRAMES=<N>`` carries
#: this ``SMOKE_ARES_LOG`` override so the run -- whose moving frames sit over the
#: 30 fps fallback, the projection rebuild every moving frame has carried since
#: N64P-9 -- never writes the shared artifact above: ``tests/test_frame_cost.py``'s
#: live gate judges ``build/ares_stdout.log`` after this suite, and it must judge
#: the log ``make smoke`` left, not this run's.
PAN_ARES_LOG = ROOT / "build" / "pan_ares_stdout.log"

_INST = Path(os.environ.get("N64_INST", "/opt/libdragon"))
#: The console build is this gate's only build-time requirement: no toolchain, no build gate.
NEEDS_TOOLCHAIN = not (_INST / "include" / "n64.mk").is_file()

_MAKEFILE = ROM_MAKEFILE.read_text(encoding="utf-8")
_MAIN_C = ROM_MAIN.read_text(encoding="utf-8")


def _strip_make_comments(text: str) -> str:
    """The Makefile without its comment text, as tests/test_rom_source.py strips it."""
    return re.sub(r"#[^\n]*", "", text)


def _guarded_regions(text: str) -> list[tuple[int, int]]:
    """``(start, end)`` of every ``#if SIMULATED_PAN_FRAMES > 0`` region of rom/main.c,
    including its ``#endif`` line: the regions the preprocessor drops from a build of the
    default (0-frame) ROM."""
    regions: list[tuple[int, int]] = []
    open_at: int | None = None
    depth = 0
    position = 0
    for line in text.splitlines(keepends=True):
        stripped = line.strip()
        if stripped.startswith("#if SIMULATED_PAN_FRAMES > 0"):
            if open_at is None:
                open_at = position
            depth += 1
        elif stripped.startswith("#endif") and open_at is not None:
            depth -= 1
            if depth == 0:
                regions.append((open_at, position + len(line)))
                open_at = None
        position += len(line)
    assert not regions or all(start < end for start, end in regions), "unbalanced guard"
    return regions


def _unguarded(text: str) -> str:
    """rom/main.c with every simulated-pan region and every comment cut out: what the
    default build compiles, which is what the feature must leave untouched."""
    cut = re.sub(r"/\*.*?\*/", " ", text, flags=re.S)
    for start, end in reversed(_guarded_regions(cut)):
        cut = cut[:start] + cut[end:]
    return cut


def _stick_delta_body(text: str) -> str:
    """The body of ``stick_delta_degrees``, from its opening brace to the column-0 close,
    comments stripped: the code shape the gate pins, not the prose around it."""
    start = text.index("static float stick_delta_degrees(")
    brace = text.index("{", text.index(")", start))
    end = text.index("\n}", start)
    return re.sub(r"/\*.*?\*/", " ", text[brace : end + 2], flags=re.S)


def _main_body(text: str) -> str:
    """``main()`` and everything after it, comments stripped."""
    return re.sub(r"/\*.*?\*/", " ", text[text.index("int main(void") :], flags=re.S)


def _define_value(text: str, name: str) -> str:
    match = re.search(rf"#define\s+{name}\s+(-?\d+(?:\.\d+)?)", text)
    assert match is not None, f"no #define {name} found"
    return match.group(1)


_CONV = re.compile(r"%(?:\.\d+)?[fdi]")


def _pan_format_string() -> str:
    """The pan line's printf format as the compiler sees it: the fragments of the
    multi-line ``SIM_PAN_LOG_FORMAT`` macro, joined and unescaped."""
    macro = re.search(r"#define\s+SIM_PAN_LOG_FORMAT((?:[^\n]*\\\n)*[^\n]*)", _MAIN_C)
    assert macro is not None, "no #define SIM_PAN_LOG_FORMAT found"
    fragments = re.findall(r'"([^"\n]*)"', macro.group(1))
    assert fragments, "SIM_PAN_LOG_FORMAT holds no string fragment"
    return "".join(fragments).encode("utf-8").decode("unicode_escape")


def _pan_line_pattern() -> re.Pattern[str]:
    """The documented printf format turned into the regex a reader of the log needs, in
    field order: frames, az_delta_deg, alt_delta_deg, az_deg, alt_deg."""
    fmt = _pan_format_string().rstrip("\n")
    assert fmt.startswith("%s"), "SIM_PAN_LOG_FORMAT must start with the stage name"
    body = fmt[len("%s") :]
    out: list[str] = [re.escape(PAN_LOG_NAME)]
    cursor = 0
    for conv in _CONV.finditer(body):
        out.append(re.escape(body[cursor : conv.start()]))
        out.append(r"(-?\d+\.\d{3})" if "." in conv.group() else r"(-?\d+)")
        cursor = conv.end()
    out.append(re.escape(body[cursor:]))
    return re.compile("".join(out))


PAN_FIELDS = ("frames", "az_delta_deg", "alt_delta_deg", "az_deg", "alt_deg")


def _pan_lines(log: str) -> list[dict[str, float]]:
    """Every pan line of a smoke log, in the order printed, as ``{field: value}``."""
    pattern = _pan_line_pattern()
    lines = []
    for line in log.splitlines():
        match = pattern.fullmatch(line)
        if match is not None:
            lines.append(dict(zip(PAN_FIELDS, (float(g) for g in match.groups()), strict=True)))
    return lines


def test_the_rom_makefile_defines_the_pan_frame_count_with_an_off_default():
    """``SIMULATED_PAN_FRAMES`` is a ``CFLAGS`` input of the console build, defaulted to 0
    in the Makefile, so ``make rom`` needs nothing and a command-line value reaches the
    compiler instead of being swallowed by the root recipe."""
    makefile = _strip_make_comments(_MAKEFILE)
    assert re.search(r"^SIMULATED_PAN_FRAMES\s*\?=\s*0$", makefile, re.M), (
        "rom/Makefile must default SIMULATED_PAN_FRAMES to 0 with ?= so a command-line "
        "value can override it"
    )
    assert re.search(
        r"^CFLAGS\s*\+=\s*-DSIMULATED_PAN_FRAMES=\$\(SIMULATED_PAN_FRAMES\)$",
        makefile,
        re.M,
    ), "SIMULATED_PAN_FRAMES must reach the compiler through CFLAGS"
    assert _define_value(_MAIN_C, "SIMULATED_PAN_FRAMES") == "0", (
        "rom/main.c keeps its own 0 default, for a compile that never saw the Makefile"
    )


def test_the_objects_depend_on_the_frame_count_not_only_on_timestamps():
    """A ``make rom SIMULATED_PAN_FRAMES=N`` run straight after a default build finds every
    ``.o`` newer than its sources and the ROM newer than its objects: make would relink the
    objects compiled with the *old* define and still call the result a simulated-pan ROM.
    The recipe pins the value into a stamp file the objects depend on."""
    makefile = _strip_make_comments(_MAKEFILE)
    assert "$(obj): $(BUILD_DIR)/sim_pan.flags" in makefile, (
        "the console objects must depend on the stamp that carries the frame count"
    )
    assert re.search(r"^\$\(BUILD_DIR\)/sim_pan\.flags:\s*FORCE$", makefile, re.M), (
        "the stamp rule must depend on FORCE, which is never up to date"
    )
    assert "cmp -s" in makefile and "FORCE:" in makefile, (
        "the stamp must be rewritten only when the value changed, so a repeat build of "
        "the same frame count stays a no-op"
    )
    assert re.search(r"^\.PHONY:.*\bFORCE\b", makefile, re.M), "FORCE must be phony"


def test_the_simulated_step_replaces_the_stick_only_inside_the_frame_window():
    """The pan exists in one function and one window of it: ``stick_delta_degrees`` returns
    its fixed step for the first ``SIMULATED_PAN_FRAMES`` frames and the deadzone-then-
    stick-scaled rate for every other frame, both paths carrying the rung's
    ``starfield_pan_scale(g_view.fov_degrees)`` factor (docs/specs/N64P-12-prd.yaml
    EPIC-2 / US-3) so the pan rate scales with the field of view -- exactly 1.0 at rung
    0, where the pinned sequence is numerically unchanged, and about 6.7 deg/s worth of
    rate at rung 4.  The axis is named by the parity of the call count because main asks
    for azimuth first and altitude second."""
    body = _stick_delta_body(_MAIN_C)
    assert body.count("#if SIMULATED_PAN_FRAMES > 0") == 1, (
        "the simulated branch must be the single guarded region of stick_delta_degrees"
    )
    assert "g_sim_pan_calls < 2 * SIMULATED_PAN_FRAMES" in body, (
        "two axis calls make one simulated frame, so the window is 2 * SIMULATED_PAN_FRAMES "
        "calls"
    )
    assert "(g_sim_pan_calls % 2) == 0" in body, "the call parity names the axis"
    assert "SIMULATED_PAN_AZIMUTH_DEGREES" in body and "SIMULATED_PAN_ALTITUDE_DEGREES" in body
    assert "return step;" in body, "the simulated frame returns its fixed step"
    assert _define_value(_MAIN_C, "SIMULATED_PAN_AZIMUTH_DEGREES") == "0.5"
    assert _define_value(_MAIN_C, "SIMULATED_PAN_ALTITUDE_DEGREES") == "0.1"
    # The rung factor: read once through the render layer's accessor, never restated as
    # an inline fov/90, and carried on both the simulated step and the stick rate.
    assert re.search(
        r"starfield_pan_scale\s*\(\s*g_view\.fov_degrees\s*\)", body
    ), "stick_delta_degrees does not read the pan factor through starfield_pan_scale"
    assert not re.search(r"fov\w*\s*/\s*90", body), (
        "stick_delta_degrees restates the fov/90 ratio inline instead of reading "
        "starfield_pan_scale"
    )
    assert "step *= pan_scale;" in body, (
        "the simulated step does not carry the rung's pan-scale factor, so a measurement "
        "run at a narrower rung pans at the rung-0 rate"
    )
    # What every frame outside the window, and every frame of a 0-frame build, still gets:
    # the deadzone rule verbatim from before the define existed, and the stick-scaled
    # rate -- STARS_PAN_DEGREES_PER_SECOND untouched -- multiplied by the rung factor.
    assert "if (stick >= -STARS_STICK_DEADZONE && stick <= STARS_STICK_DEADZONE) {" in body
    assert re.search(
        r"return\s+\(float\)stick\s*\*\s*\(STARS_PAN_DEGREES_PER_SECOND\s*"
        r"/\s*\(float\)STARS_STICK_MAX\)\s*\*\s*pan_scale\s*\*\s*delta_time\s*;",
        body,
    ), "the stick-scaled rate is not the pinned expression multiplied by the rung factor"


def test_the_frame_loop_sequences_the_two_axis_calls_before_it_applies_the_view():
    """The axis the simulated step belongs to is the parity of the calls
    ``stick_delta_degrees`` has already made, and both calls write that counter.  Two calls
    written as one call's arguments are unsequenced with respect to each other, so the
    compiler would be free to make the altitude axis the first call of the pair and hand its
    step to the azimuth argument -- a pan whose axes are swapped, and a pan line that reports
    a view it did not move.  The frame must therefore take each axis in its own statement,
    azimuth first, and pass the two results."""
    body = _main_body(_MAIN_C)
    loop = body[body.index("while (1) {") :]

    azimuth_at = re.search(
        r"stick_azimuth\s*=\s*stick_delta_degrees\s*\(\s*inputs\.stick_x,\s*delta_time\s*\)\s*;",
        loop,
    )
    altitude_at = re.search(
        r"stick_altitude\s*=\s*stick_delta_degrees\s*\(\s*inputs\.stick_y,\s*delta_time\s*\)\s*;",
        loop,
    )
    assert azimuth_at is not None and altitude_at is not None, (
        "the frame does not take the two axis steps in sequenced statements, so which axis "
        "the simulated step names is up to the compiler's argument evaluation order"
    )
    assert azimuth_at.start() < altitude_at.start(), "the azimuth axis must be asked for first"

    apply_at = re.search(
        r"starfield_apply_view\s*\(\s*stick_azimuth,\s*stick_altitude,\s*&g_view\s*\)\s*;",
        loop,
    )
    assert apply_at is not None, (
        "starfield_apply_view is not passed the two sequenced results, so the axis steps are "
        "back in an unsequenced argument list"
    )
    assert altitude_at.end() <= apply_at.start()
    assert loop.count("stick_delta_degrees(") == 2, (
        "the frame asks one of the axes for its step twice, or the other one not at all"
    )


def test_a_default_build_compiles_no_pan_code_at_all():
    """Cut out the guarded regions and no trace of the feature is left, which is the
    strongest form of "``make rom`` builds the ROM it always built": the pan has no statics,
    no helper and no branch that a 0-frame build carries and then never runs."""
    compiled = _unguarded(_MAIN_C)
    for token in (
        "g_sim_pan_calls",
        "g_sim_pan_frames",
        "g_sim_pan_azimuth_delta",
        "g_sim_pan_altitude_delta",
        "g_sim_pan_reported",
        "sim_pan_log",
        "SIM_PAN_LOG_NAME",
        "SIM_PAN_LOG_FORMAT",
        "SIMULATED_PAN_AZIMUTH_DEGREES",
        "SIMULATED_PAN_ALTITUDE_DEGREES",
    ):
        assert token not in compiled, f"{token} is outside a #if SIMULATED_PAN_FRAMES > 0 region"
    assert len(_guarded_regions(_MAIN_C)) == 5, (
        "the step and line macros, the counters, the branch, the helper and its call are "
        "the five guarded regions; a sixth would put pan code where the default build has "
        "to compile it, and one fewer would leave a macro or a call outside the guard"
    )


def test_the_frame_loop_gains_a_pan_line_but_no_control_and_no_extra_line_per_frame():
    """main() keeps the shape tests/test_rom_source.py pins -- three ``debugf`` calls,
    the catalog and first-frame startup lines plus the rate-limited timing line
    (the sky, bodies and label-anchor lines ride on sky_recompute_chain with the
    stages they report, and its recompute-count line with the chain), and the input
    calls it already had, plus the one C-down read N64P-5 adds -- and reaches the
    pan line through one guarded call in the measurement branch, so a simulated-pan
    ROM logs one line per measurement window rather than paying for a line on every
    frame it measures."""
    body = _main_body(_MAIN_C)
    assert body.count("debugf(") == 3, "the pan line must not become an extra debugf in main"
    assert sorted(set(re.findall(r"\bjoypad_\w+(?=\()", body))) == [
        "joypad_get_buttons_pressed",
        "joypad_get_inputs",
        "joypad_init",
        "joypad_poll",
    ], "the pan is a build-time define, so it may add no input call of its own; the only "
    "input call beyond the stick trio is the C-down line toggle tests/test_rom_source.py pins"
    after_timing = body[body.index("g_tick_last_timing_log = frame_tick;") :]
    assert after_timing.startswith(
        "g_tick_last_timing_log = frame_tick;\n#if SIMULATED_PAN_FRAMES > 0\n"
        "            sim_pan_log();\n#endif\n"
    ), "sim_pan_log() must be called on the measurement frame, guarded, after the timing line"
    assert body.count("sim_pan_log();") == 1
    match = re.search(r'#define\s+SIM_PAN_LOG_NAME\s+"([^"]+)"', _MAIN_C)
    assert match is not None and match.group(1) == PAN_LOG_NAME


def test_the_pan_line_reports_the_frame_count_and_both_axis_deltas():
    """The documented shape of the line a reader of ``build/ares_stdout.log`` parses, and
    the shape the ROM prints: the same number of fields, in that order."""
    pattern = _pan_line_pattern()
    sample = (
        "stage: simulated pan: frames=120 az_delta_deg=60.000 alt_delta_deg=12.000 "
        "az_deg=240.000 alt_deg=42.000"
    )
    match = pattern.fullmatch(sample)
    assert match is not None, f"the printed line {sample!r} does not match the format macro"
    assert match.groups() == ("120", "60.000", "12.000", "240.000", "42.000")
    assert pattern.fullmatch("stage: simulated pan: frames=120 az_delta_deg=60.000") is None
    assert pattern.fullmatch("stage: simulated pan: frames=x") is None


def _make(*args: str, allow_failure: bool = False) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(
        ["make", *args], cwd=ROOT, capture_output=True, text=True, timeout=900
    )
    if not allow_failure:
        assert result.returncode == 0, (
            f"make {' '.join(args)} failed:\n{result.stdout}\n{result.stderr}"
        )
    return result


def _build_rom(frame_count: int | None) -> tuple[bytes, bytes]:
    """Build the console ROM through the root recipe, and return the ROM image together
    with the linked ELF it was cut from (the ELF is uncompressed, so its literals and
    symbol names are readable; the ROM's ELF payload is compressed)."""
    args = ["rom"] if frame_count is None else ["rom", f"SIMULATED_PAN_FRAMES={frame_count}"]
    _make(*args)
    rom = (ROOT / "rom" / "rom.z64").read_bytes()
    elf = (ROOT / "rom" / "build" / "rom.elf").read_bytes()
    return rom, elf


_PAN_LITERALS = (b"stage: simulated pan", b"simulated pan", b"sim_pan_log")


@pytest.mark.skipif(NEEDS_TOOLCHAIN, reason="needs the N64 toolchain (N64_INST)")
def test_make_rom_builds_the_default_rom_and_a_simulated_pan_rom():
    """The acceptance criteria as a build: ``make rom`` builds a ROM with no pan code in it
    at all, and ``make rom SIMULATED_PAN_FRAMES=<N>`` builds one that has, from the same
    tree and with nothing but the command line different.  The second build follows the
    first directly, which is the ordering the stamp rule exists for: without it make would
    find every object up to date and relink the default objects under the simulated name.
    The tree is left holding the default ROM, the one every other gate measures."""
    default_rom, default_elf = _build_rom(None)
    try:
        simulated_rom, simulated_elf = _build_rom(BUILD_GATE_FRAMES)
    finally:
        restored_rom, _ = _build_rom(None)
    for literal in _PAN_LITERALS:
        assert literal not in default_elf, f"{literal!r} is in the default ROM's code"
    for literal in _PAN_LITERALS:
        assert literal in simulated_elf, f"{literal!r} is missing from the simulated ROM"
    assert simulated_rom != default_rom, "the frame count changed nothing in the built ROM"
    assert restored_rom == default_rom, "rebuilding the same frame count must be reproducible"


def _opening_view() -> tuple[float, float]:
    """The azimuth and altitude the view starts at, read from main.c's own initializer:
    the pan line's deltas are measured from these, so a test that hardcoded 180/30 would
    pass even after someone moved the opening view."""
    match = re.search(
        r"static struct star_view g_view = \{\s*"
        r"\.azimuth_degrees = ([\d.]+)f?,\s*"
        r"\.altitude_degrees = ([\d.]+)f?,",
        _MAIN_C,
    )
    assert match is not None, "no g_view initializer found"
    return float(match.group(1)), float(match.group(2))


def _timing_stage_name() -> str:
    match = re.search(r'#define\s+STAGE_LOG_TIMING\s+"([^"]+)"', _MAIN_C)
    assert match is not None, "no STAGE_LOG_TIMING define found"
    return match.group(1)


#: The line prints three decimals of a float32 running sum, so the printed value carries
#: both the rounding of the print and the accumulation of the steps; 0.01 deg covers both
#: and is far below the 0.5 deg / 0.1 deg of one simulated frame.
PAN_TOLERANCE_DEGREES = 0.01


def _shared_ares_log_bytes() -> bytes | None:
    """The shared smoke log's current bytes, or ``None`` when no run left one.

    The snapshot the simulated-pan test holds across its measurement run: that
    run carries its own ``SMOKE_ARES_LOG`` override, so the shared artifact --
    the log ``make smoke`` leaves and ``tests/test_frame_cost.py``'s live gate
    judges -- must hold exactly these bytes after the run, whatever the run's
    own verdict.
    """
    return SMOKE_ARES_LOG.read_bytes() if SMOKE_ARES_LOG.exists() else None


@pytest.mark.skipif(NEEDS_TOOLCHAIN, reason="needs the N64 toolchain (N64_INST)")
def test_make_smoke_with_the_pan_frames_logs_the_fixed_sequence():
    """What ``make smoke SIMULATED_PAN_FRAMES=<N>`` must log for the ticket's
    measurement: a run of pan lines, each printed on the measurement frame right
    after its stage timing line, whose azimuth and altitude deltas are exactly
    the fixed sequence -- ``frames * SIMULATED_PAN_AZIMUTH_DEGREES`` and
    ``frames * SIMULATED_PAN_ALTITUDE_DEGREES`` -- with the view the opening view
    moved by exactly those deltas.  Non-zero deltas alone would not be enough:
    only the exact multiples say the ROM panned the same sequence in every run.
    The gate builds the default rung (``ZOOM_STEP ?= 0``), where the rung's
    ``starfield_pan_scale`` factor is exactly 1.0, so the scaled steps are
    numerically the rung-0 steps the deltas are measured against.

    The measurement run carries its own ``SMOKE_ARES_LOG`` override, so it never
    writes the shared ``build/ares_stdout.log``: this run's moving frames sit
    over the 30 fps fallback -- the projection rebuild every moving frame has
    carried since N64P-9, recorded and reported rather than fixed -- and leaving
    them as the shared artifact would fail ``tests/test_frame_cost.py``'s live
    gate, which judges that log after this suite, on a log ``make smoke`` never
    left (the N64P-18 review-fixes bead).  The test holds the shared log's bytes
    across the run and fails if the run touched them.  It runs the gate itself
    rather than reading whatever log a previous run left, because
    ``tests/test_make_gate.py``'s stubbed replays deliberately overwrite
    ``build/ares_stdout.log`` with a stub emulator's output; and it restores the
    default ROM afterwards, since the gate it runs built the simulated one.  It
    skips when the gate exits 2, which is how this repository reports an emulator
    that cannot render rather than blaming the ROM."""
    shared_before = _shared_ares_log_bytes()
    run = _make(
        "smoke",
        f"SIMULATED_PAN_FRAMES={BUILD_GATE_FRAMES}",
        f"SMOKE_ARES_LOG={PAN_ARES_LOG.relative_to(ROOT)}",
        allow_failure=True,
    )
    try:
        assert _shared_ares_log_bytes() == shared_before, (
            "the simulated-pan measurement run wrote the shared ares log: "
            f"{SMOKE_ARES_LOG} must stay byte-identical to what it held before the "
            "run, because tests/test_frame_cost.py's live gate judges it after this "
            "suite and this run's over-budget moving frames would fail it on a log "
            "`make smoke` never left"
        )
        if run.returncode == 2:
            pytest.skip(
                f"make smoke could not run the emulator (exit 2):\n{run.stdout}\n{run.stderr}"
            )
        assert run.returncode == 0, f"make smoke failed:\n{run.stdout}\n{run.stderr}"
        _assert_pan_sequence(PAN_ARES_LOG.read_text(encoding="utf-8", errors="replace"))
    finally:
        _build_rom(None)


def _assert_pan_sequence(log: str) -> None:
    pattern = _pan_line_pattern()
    lines = log.splitlines()
    pan_at = [i for i, line in enumerate(lines) if pattern.fullmatch(line) is not None]
    pans = _pan_lines(log)
    assert pans, f"the simulated-pan ROM logged no {PAN_LOG_NAME} line"
    assert len(pans) >= 2, "a fixed sequence needs at least two consecutive pan lines"

    timing = _timing_stage_name()
    for previous, following in pairwise(pan_at):
        between = lines[previous + 1 : following]
        stage_lines = [line for line in between if "stage:" in line]
        assert all(line.startswith(timing) for line in stage_lines), (
            f"a {PAN_LOG_NAME} run must be consecutive stage-timing lines, but "
            f"{stage_lines} sits between two of its lines"
        )
        assert any(line.startswith(timing) for line in stage_lines), (
            "each pan line is printed on the measurement frame, right after its timing line"
        )

    az_step = float(_define_value(_MAIN_C, "SIMULATED_PAN_AZIMUTH_DEGREES"))
    alt_step = float(_define_value(_MAIN_C, "SIMULATED_PAN_ALTITUDE_DEGREES"))
    opening_az, opening_alt = _opening_view()
    for pan in pans:
        frames = pan["frames"]
        assert frames > 0
        assert pan["az_delta_deg"] > 0.0 and pan["alt_delta_deg"] > 0.0, (
            "a pan line with a zero delta is the view standing still, not a pan"
        )
        assert abs(pan["az_delta_deg"] - frames * az_step) < PAN_TOLERANCE_DEGREES
        assert abs(pan["alt_delta_deg"] - frames * alt_step) < PAN_TOLERANCE_DEGREES
        assert abs((opening_az + pan["az_delta_deg"]) % 360.0 - pan["az_deg"]) < (
            PAN_TOLERANCE_DEGREES
        )
        assert abs(opening_alt + pan["alt_delta_deg"] - pan["alt_deg"]) < PAN_TOLERANCE_DEGREES
    frames_seen = [pan["frames"] for pan in pans]
    assert frames_seen == sorted(frames_seen) and len(set(frames_seen)) == len(frames_seen), (
        "the frame counts must run forward, once per measurement window"
    )
    assert pans[-1]["az_deg"] > pans[0]["az_deg"], "the sequence pans the view along"
    assert max(pan["frames"] for pan in pans) <= BUILD_GATE_FRAMES, (
        "the pan window must close after its SIMULATED_PAN_FRAMES frames; the stick's own "
        "rule is what every later frame gets"
    )
