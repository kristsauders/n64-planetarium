"""The build-time zoom-step default knob (``rom/Makefile``'s ``ZOOM_STEP``).

docs/specs/N64P-12-prd.yaml EPIC-1's ladder gives the session five rungs of field of
view -- 0 = 90 deg, 1 = 60 deg, 2 = 40 deg, 3 = 25 deg and 4 = 10 deg, the rungs of
src/render/starfield.h's zoom ladder -- and ``rom/Makefile`` takes ``ZOOM_STEP`` (its
own default 0, the widest rung, today's 90-degree view), fed to the console build as
``-DZOOM_STEP`` and read once at boot by ``rom/main.c``, which writes
``g_view.fov_degrees`` through ``starfield_fov_degrees`` -- the ladder's own lookup,
which clamps an out-of-range step onto the rung it is past.  So ``make smoke
ZOOM_STEP=<rung>`` opens the ROM at that rung and measures a frame at it
deterministically, with no controller press on an emulated console mid-capture.  The
shape is the ``LINES`` / ``SIMULATED_PAN_FRAMES`` / ``UTC_OFFSET`` / ``TIME_SPEED``
knob pattern: a command-line variable in ``CFLAGS``, a stamp file the objects depend
on that is rewritten only when the value changed, and no recipe-level define that
n64.mk's ``%.z64`` rule would miss.

What this gate holds:

* ``ZOOM_STEP`` is a ``CFLAGS`` input of the console build with the 0 default, so
  ``make rom`` builds the rung-0 ROM the session opens in and a command-line value
  reaches the compiler instead of being swallowed by the root recipe's
  ``$(MAKE) -C rom``;
* the console objects depend on the value through their own stamp file that is
  rewritten only when the value changed, so a ``make rom ZOOM_STEP=4`` straight after
  a default build cannot relink the objects compiled with the old define, a repeat
  build of the same value compiles nothing, and one knob keeps one stamp rather than
  sharing the lines, pan-frame, UTC-offset or time-speed stamps;
* ``rom/main.c`` names ``ZOOM_STEP`` with the 0 fallback for a compile that never saw
  ``rom/Makefile``, and the boot writes ``g_view.fov_degrees`` from
  ``starfield_fov_degrees(ZOOM_STEP)`` so the rung the ROM opens at is the knob's
  value through the ladder table and never a raw literal;
* the Makefile default and the main.c fallback carry the same number, so the two
  sources of the 0 default cannot drift apart.

Run with `python3 -m pytest -q tests/test_zoom_knob.py` or as part of `make test`.
The build gate skips when the N64 toolchain (``N64_INST``) is not installed.
"""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
ROM_MAKEFILE = ROOT / "rom" / "Makefile"
ROM_MAIN = ROOT / "rom" / "main.c"
STAMP = ROOT / "rom" / "build" / "zoom_step.flags"

#: The define the knob feeds and rom/main.c reads.
DEFINE = "ZOOM_STEP"

_INST = Path(os.environ.get("N64_INST", "/opt/libdragon"))
#: The console build is this gate's only build-time requirement: no toolchain, no build gate.
NEEDS_TOOLCHAIN = not (_INST / "include" / "n64.mk").is_file()

_MAKEFILE = ROM_MAKEFILE.read_text(encoding="utf-8")
_MAIN_C = ROM_MAIN.read_text(encoding="utf-8")


def _strip_make_comments(text: str) -> str:
    """The Makefile without its comment text, as tests/test_rom_source.py strips it."""
    return re.sub(r"#[^\n]*", "", text)


def _code_without_comments(text: str) -> str:
    """rom/main.c with every comment blanked out, line for line: what the compiler sees,
    which is what the source rule may not reach -- a mention inside a comment is
    documentation, and the line numbers of the code are the line numbers of rom/main.c."""
    return re.sub(r"/\*.*?\*/", lambda match: "\n" * match.group(0).count("\n"), text, flags=re.S)


def _recipe(makefile: str, target: str) -> str:
    """The recipe of ``target`` -- its tab-indented continuation lines -- or an empty string
    when the rule has none."""
    lines = makefile.splitlines()
    at = next(
        (i for i, line in enumerate(lines) if line.startswith(f"{target}:")),
        None,
    )
    assert at is not None, f"rom/Makefile has no rule for {target}"
    body = []
    for line in lines[at + 1 :]:
        if line.startswith("\t"):
            body.append(line)
        elif line.strip():
            break
    return "\n".join(body)


def _make(*args: str) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(
        ["make", *args], cwd=ROOT, capture_output=True, text=True, timeout=900
    )
    assert result.returncode == 0, (
        f"make {' '.join(args)} failed:\n{result.stdout}\n{result.stderr}"
    )
    return result


def _stamp_value() -> str:
    """The knob value the last console build stamped into ``rom/build/zoom_step.flags``."""
    text = STAMP.read_text(encoding="utf-8")
    match = re.fullmatch(r"ZOOM_STEP=(\d+)\n", text)
    assert match is not None, f"rom/build/zoom_step.flags holds {text!r}"
    return match.group(1)


def test_the_rom_makefile_defaults_the_zoom_step_knob():
    """``ZOOM_STEP`` is a ``CFLAGS`` input of the console build with the 0 default, so
    ``make rom`` needs nothing on the command line to get the widest rung the session
    opens in today, and ``make rom ZOOM_STEP=4`` reaches the compiler rather than being
    dropped by the root recipe's ``$(MAKE) -C rom``."""
    makefile = _strip_make_comments(_MAKEFILE)
    assert re.search(r"^ZOOM_STEP\s*\?=\s*0$", makefile, re.M), (
        "rom/Makefile must default ZOOM_STEP to 0 with ?= so the default build keeps the "
        "widest rung and a command-line value can override it"
    )
    assert re.search(
        rf"^CFLAGS\s*\+=\s*-D{DEFINE}=\$\(ZOOM_STEP\)$", makefile, re.M
    ), (
        "ZOOM_STEP must reach the compiler through CFLAGS, where both of the Makefile's "
        "compile rules pick it up, as SIMULATED_PAN_FRAMES, LINES, UTC_OFFSET and "
        "TIME_SPEED do"
    )
    assert re.search(r"^ZOOM_STEP\s*:", makefile, re.M) is None, (
        "ZOOM_STEP is a variable of the existing console build, not a make target: the "
        "knob is measured with `make smoke ZOOM_STEP=<rung>`, not with a recipe of its own"
    )


def test_the_console_objects_depend_on_the_zoom_step_knob_value():
    """A ``make rom ZOOM_STEP=4`` run straight after a default build finds every source
    older than its objects and the ROM newer than its objects: make would relink the
    objects compiled with ``-DZOOM_STEP=0`` and still call the result a 10-degree ROM.
    The stamp rule pins the knob value into a file the objects depend on, rewritten only
    when the value changed -- the arrangement tests/test_time_speed_knob.py pins for the
    time-speed rung, here for the starting zoom rung."""
    makefile = _strip_make_comments(_MAKEFILE)
    assert "$(obj): $(BUILD_DIR)/zoom_step.flags" in makefile, (
        "the console objects must depend on the stamp that carries the knob value"
    )
    assert re.search(
        r"^\$\(BUILD_DIR\)/zoom_step\.flags:\s*FORCE$", makefile, re.M
    ), (
        "the stamp rule must depend on FORCE, which is never up to date, so the recipe is "
        "what compares the value"
    )
    recipe = _recipe(makefile, "$(BUILD_DIR)/zoom_step.flags")
    assert "ZOOM_STEP=%s" in recipe and "$(ZOOM_STEP)" in recipe, (
        "the stamp must hold the knob value, not just exist"
    )
    assert "cmp -s" in recipe, (
        "the stamp must be rewritten only when the value changed, so a repeat build of the "
        "same knob value stays a no-op"
    )
    assert re.search(r"^\.PHONY:.*\bFORCE\b", makefile, re.M), "FORCE must be phony"


def test_one_knob_keeps_one_stamp():
    """The anti-pattern the knob pattern warns against: reusing an existing stamp for the
    new value, so a build changing only one knob leaves the other value unstamped.  The
    zoom-step value belongs to its own stamp and to no other, and no other stamp's recipe
    may name it."""
    makefile = _strip_make_comments(_MAKEFILE)
    for other in ("lines.flags", "sim_pan.flags", "utc_offset.flags", "time_speed.flags"):
        other_recipe = _recipe(makefile, f"$(BUILD_DIR)/{other}")
        assert DEFINE not in other_recipe, (
            f"the {other} stamp carries {DEFINE}: one knob, one stamp"
        )
    recipe = _recipe(makefile, "$(BUILD_DIR)/zoom_step.flags")
    for foreign in ("LINES_DEFAULT", "SIMULATED_PAN_FRAMES", "SKY_UTC_OFFSET_DEFAULT",
                    "SKY_TIME_SPEED_DEFAULT"):
        assert foreign not in recipe, (
            f"the zoom_step stamp carries {foreign}: one knob, one stamp"
        )


def test_the_fallback_and_the_view_initialiser_name_the_knob_define():
    """``rom/main.c`` names ``ZOOM_STEP`` with the 0 fallback for a compile that never saw
    ``rom/Makefile``, and the boot writes ``g_view.fov_degrees`` from
    ``starfield_fov_degrees(ZOOM_STEP)`` -- the ladder's own lookup, which clamps an
    out-of-range step -- ahead of the frame loop, so the rung the ROM opens at is the
    knob's value through the ladder table and no raw literal can carry a different one
    (docs/specs/N64P-12-prd.yaml EPIC-1)."""
    code = _code_without_comments(_MAIN_C)
    guard = re.search(
        rf"#ifndef\s+{DEFINE}\s*#define\s+{DEFINE}\s+0\s*#endif", code
    )
    assert guard is not None, (
        "rom/main.c lacks the #ifndef ZOOM_STEP (0) fallback, so a compile that never saw "
        "rom/Makefile would have no starting zoom rung"
    )
    occurrences = []
    for match in re.finditer(rf"\b{DEFINE}\b", code):
        line_number = code[: match.start()].count("\n") + 1
        occurrences.append((line_number, code.splitlines()[line_number - 1].strip()))
    assert len(occurrences) == 3, (
        f"rom/main.c names {DEFINE} {len(occurrences)} times: the fallback's #ifndef and "
        "its #define and the boot fov_degrees initialiser are all the default-rung "
        "source may be"
    )
    main_at = code.index("int main(void)")
    main_line = code[:main_at].count("\n") + 1
    loop_at = code.index("while (1) {", main_at)
    loop_line = code[:loop_at].count("\n") + 1
    static_reads = 0
    for line_number, stripped in occurrences:
        if re.match(rf"^#(ifndef|define)\s+{DEFINE}\b", stripped):
            continue
        assert re.match(
            rf"^g_view\.fov_degrees\s*=\s*starfield_fov_degrees\(\s*{DEFINE}\s*\)\s*;$",
            stripped,
        ), (
            f"rom/main.c:{line_number} names {DEFINE} outside the fallback and outside "
            f"the boot fov_degrees initialiser: {stripped}"
        )
        assert main_line < line_number < loop_line, (
            f"rom/main.c:{line_number} writes g_view.fov_degrees from {DEFINE} outside "
            "main(), or after the frame loop: the boot rung is written once at boot, "
            "ahead of the first frame"
        )
        static_reads += 1
    assert static_reads == 1, (
        "rom/main.c does not initialise g_view.fov_degrees from starfield_fov_degrees"
        f"({DEFINE}), so the rung the session opens at is not the knob's value"
    )


def test_the_makefile_default_and_the_main_c_fallback_carry_the_same_number():
    """The 0 default lives in two places -- the Makefile's ``ZOOM_STEP ?= 0`` and the
    main.c fallback -- and they are one decision: if they ever drift, a default build and
    a compile that never saw the Makefile would open the session at different rungs, so
    the two numbers are compared rather than trusted."""
    makefile = _strip_make_comments(_MAKEFILE)
    make_default = re.search(r"^ZOOM_STEP\s*\?=\s*(\d+)$", makefile, re.M)
    assert make_default is not None, "rom/Makefile no longer defaults ZOOM_STEP to a number"
    code = _code_without_comments(_MAIN_C)
    fallback = re.search(rf"#define\s+{DEFINE}\s+(\d+)\b", code)
    assert fallback is not None, f"rom/main.c no longer carries a numeric {DEFINE} fallback"
    assert int(make_default.group(1)) == int(fallback.group(1)), (
        f"rom/Makefile defaults ZOOM_STEP to {make_default.group(1)} while rom/main.c's "
        f"fallback is {fallback.group(1)}: the two sources of the default disagree"
    )


@pytest.mark.skipif(NEEDS_TOOLCHAIN, reason="needs the N64 toolchain (N64_INST)")
def test_make_rom_rebuilds_on_a_knob_change_and_nothing_on_a_repeat():
    """The acceptance criteria as a build, in the ordering the stamp rule exists for.  The
    default build stamps 0; a repeat build of the same value recompiles nothing; the
    ``ZOOM_STEP=4`` build that follows it straight after recompiles the objects that
    depend on the stamp and stamps 4; and restoring the default rebuilds again and
    stamps 0, leaving the tree with the ROM every other gate measures.  The compiled ROM
    is not compared across knob values: the rung the ROM opens at is written at boot, so
    the rebuild behaviour is the criterion."""
    _make("rom")
    assert _stamp_value() == "0", "make rom did not stamp the 0 default"

    repeat = _make("rom")
    assert "[CC]" not in repeat.stdout, (
        "a build of the same knob value recompiled objects nothing changed, so the stamp is "
        "rewritten on every build rather than only when the value changed"
    )

    rung_four = _make("rom", "ZOOM_STEP=4")
    try:
        assert "[CC] main.c" in rung_four.stdout, (
            "the knob change did not rebuild the objects that depend on the stamp: make "
            "relinked the objects compiled with the previous ZOOM_STEP"
        )
        assert _stamp_value() == "4", "make rom ZOOM_STEP=4 did not stamp the knob"
    finally:
        restored = _make("rom")
    assert "[CC] main.c" in restored.stdout, "restoring the default knob did not rebuild"
    assert _stamp_value() == "0"
