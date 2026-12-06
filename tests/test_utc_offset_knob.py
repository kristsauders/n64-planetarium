"""The build-time UTC-offset default knob (``rom/Makefile``'s ``UTC_OFFSET``).

N64P-7 gives the ROM a session UTC offset that the set-time screen can edit, and
docs/specs/N64P-7-prd.yaml's Decision records where its default comes from: a build-time
knob, ``UTC_OFFSET`` in ``rom/Makefile`` (its own default -5, US Eastern standard time),
fed to the console build as ``-DSKY_UTC_OFFSET_DEFAULT`` and read by ``rom/main.c``'s
single default-offset source of the same name.  ``make rom UTC_OFFSET=-8`` therefore
builds a ROM whose default session offset is -8, and the set-time screen overrides the
session offset in RAM only -- an edited instant is lost on reset, never written to this
define.  The shape is the ``LINES`` / ``SIMULATED_PAN_FRAMES`` knob pattern: a command-line
variable in ``CFLAGS``, a stamp file the objects depend on that is rewritten only when the
value changed, and no recipe-level define that n64.mk's ``%.z64`` rule would miss.

What this gate holds:

* ``UTC_OFFSET`` is a ``CFLAGS`` input of the console build with the -5 default, so
  ``make rom`` builds the ROM the session starts in and a command-line value reaches the
  compiler instead of being swallowed by the root recipe's ``$(MAKE) -C rom``;
* the console objects depend on the value through their own stamp file that is rewritten
  only when the value changed, so a ``make rom UTC_OFFSET=-8`` straight after a default
  build cannot relink the objects compiled with the old define, a repeat build of the same
  value compiles nothing, and one knob keeps one stamp rather than sharing the lines or
  pan-frame stamps;
* ``rom/main.c`` names ``SKY_UTC_OFFSET_DEFAULT`` as its one default-offset source, with
  the -5.0f fallback for a compile that never saw ``rom/Makefile``, and reads it in the
  code exactly once -- the session-offset initializer the boot time-source resolution
  starts from -- so no other default offset can creep in beside the knob;
* the Makefile default and the main.c fallback carry the same number, so the two sources
  of the -5 default cannot drift apart.

Run with `python3 -m pytest -q tests/test_utc_offset_knob.py` or as part of `make test`.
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
STAMP = ROOT / "rom" / "build" / "utc_offset.flags"

#: The define the knob feeds and rom/main.c reads.
DEFINE = "SKY_UTC_OFFSET_DEFAULT"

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
    which is what the single-source rule may not reach -- a mention inside a comment is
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
    """The knob value the last console build stamped into ``rom/build/utc_offset.flags``."""
    text = STAMP.read_text(encoding="utf-8")
    match = re.fullmatch(r"SKY_UTC_OFFSET_DEFAULT=(-?\d+(?:\.\d+)?)\n", text)
    assert match is not None, f"rom/build/utc_offset.flags holds {text!r}"
    return match.group(1)


def test_the_rom_makefile_defaults_the_utc_offset_knob():
    """``UTC_OFFSET`` is a ``CFLAGS`` input of the console build with the -5 default, so
    ``make rom`` needs nothing on the command line to get the US Eastern standard offset
    the session starts in, and ``make rom UTC_OFFSET=-8`` reaches the compiler rather than
    being dropped by the root recipe's ``$(MAKE) -C rom``."""
    makefile = _strip_make_comments(_MAKEFILE)
    assert re.search(r"^UTC_OFFSET\s*\?=\s*-5$", makefile, re.M), (
        "rom/Makefile must default UTC_OFFSET to -5 with ?= so the default build keeps the "
        "US Eastern standard offset and a command-line value can override it"
    )
    assert re.search(
        rf"^CFLAGS\s*\+=\s*-D{DEFINE}=\$\(UTC_OFFSET\)$", makefile, re.M
    ), (
        "UTC_OFFSET must reach the compiler through CFLAGS, where both of the Makefile's "
        "compile rules pick it up, as SIMULATED_PAN_FRAMES and LINES do"
    )
    assert re.search(r"^UTC_OFFSET\s*:", makefile, re.M) is None, (
        "UTC_OFFSET is a variable of the existing console build, not a make target: the "
        "knob is measured with `make rom UTC_OFFSET=-8`, not with a recipe of its own"
    )


def test_the_console_objects_depend_on_the_utc_offset_knob_value():
    """A ``make rom UTC_OFFSET=-8`` run straight after a default build finds every source
    older than its objects and the ROM newer than its objects: make would relink the objects
    compiled with ``-DSKY_UTC_OFFSET_DEFAULT=-5`` and still call the result a -8-offset ROM.
    The stamp rule pins the knob value into a file the objects depend on, rewritten only
    when the value changed -- the arrangement tests/test_lines_knob.py pins for the lines
    knob, here for the session's default UTC offset."""
    makefile = _strip_make_comments(_MAKEFILE)
    assert "$(obj): $(BUILD_DIR)/utc_offset.flags" in makefile, (
        "the console objects must depend on the stamp that carries the knob value"
    )
    assert re.search(
        r"^\$\(BUILD_DIR\)/utc_offset\.flags:\s*FORCE$", makefile, re.M
    ), (
        "the stamp rule must depend on FORCE, which is never up to date, so the recipe is "
        "what compares the value"
    )
    recipe = _recipe(makefile, "$(BUILD_DIR)/utc_offset.flags")
    assert "SKY_UTC_OFFSET_DEFAULT=%s" in recipe and "$(UTC_OFFSET)" in recipe, (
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
    UTC-offset value belongs to its own stamp and to no other, and no other stamp's recipe
    may name it."""
    makefile = _strip_make_comments(_MAKEFILE)
    for other in ("lines.flags", "sim_pan.flags"):
        other_recipe = _recipe(makefile, f"$(BUILD_DIR)/{other}")
        assert DEFINE not in other_recipe, (
            f"the {other} stamp carries {DEFINE}: one knob, one stamp"
        )
    recipe = _recipe(makefile, "$(BUILD_DIR)/utc_offset.flags")
    assert "LINES_DEFAULT" not in recipe and "SIMULATED_PAN_FRAMES" not in recipe, (
        "the utc_offset stamp carries another knob's value: one knob, one stamp"
    )


def test_the_knob_is_the_single_default_offset_source_in_main_c():
    """``rom/main.c`` names ``SKY_UTC_OFFSET_DEFAULT`` as its one default-offset source:
    the fallback's ``#ifndef`` and ``#define``, plus exactly the two code reads the
    single source may be -- the ``g_session_offset_hours`` initializer the boot
    time-source resolution starts from, and the set-time screen's comparison that names
    the edited offset build default or session override (docs/specs/N64P-7-prd.yaml
    EPIC-2) -- so no second default offset can creep in beside the knob, and the
    fallback's -5.0f is the number the Makefile's -5 default builds when nobody passes
    a value: a compile that never saw ``rom/Makefile`` still opens the session at -5."""
    code = _code_without_comments(_MAIN_C)
    guard = re.search(
        rf"#ifndef\s+{DEFINE}\s*#define\s+{DEFINE}\s+\(?\s*-5\.0f\s*\)?\s*#endif", code
    )
    assert guard is not None, (
        "rom/main.c lacks the #ifndef SKY_UTC_OFFSET_DEFAULT (-5.0f) fallback, so a compile "
        "that never saw rom/Makefile would open the session without a default offset"
    )
    occurrences = []
    for match in re.finditer(rf"\b{DEFINE}\b", code):
        line_number = code[: match.start()].count("\n") + 1
        occurrences.append((line_number, code.splitlines()[line_number - 1].strip()))
    assert len(occurrences) == 4, (
        f"rom/main.c names {DEFINE} {len(occurrences)} times: the fallback's #ifndef and "
        "its #define, the one code read that carries the knob into the session and the "
        "set-time screen's provenance comparison are all the single default-offset "
        "source may be"
    )
    session_reads = 0
    screen_reads = 0
    for line_number, stripped in occurrences:
        if re.match(rf"^#(ifndef|define)\s+{DEFINE}\b", stripped):
            continue
        if re.match(
            rf"^static float g_session_offset_hours = {DEFINE};$", stripped
        ):
            session_reads += 1
            continue
        assert re.match(
            rf"^const int override = \(g_set_time_offset_hours != {DEFINE}\);$", stripped
        ), (
            f"rom/main.c:{line_number} names {DEFINE} outside the fallback, outside "
            f"the session-offset initializer the boot resolution reads it into, and "
            f"outside the set-time screen's provenance comparison: {stripped}"
        )
        screen_reads += 1
    assert session_reads == 1 and screen_reads == 1, (
        "rom/main.c does not read SKY_UTC_OFFSET_DEFAULT in exactly the two code places "
        "the single default-offset source may be: the session-offset initializer the "
        "boot time-source resolution starts from and the set-time screen's "
        "build-default-versus-session-override comparison"
    )


def test_the_makefile_default_and_the_main_c_fallback_carry_the_same_number():
    """The -5 default lives in two places -- the Makefile's ``UTC_OFFSET ?= -5`` and the
    main.c fallback -- and they are one decision: if they ever drift, a default build and a
    compile that never saw the Makefile would open the session at different offsets, so
    the two numbers are compared rather than trusted."""
    makefile = _strip_make_comments(_MAKEFILE)
    make_default = re.search(r"^UTC_OFFSET\s*\?=\s*(-?\d+(?:\.\d+)?)$", makefile, re.M)
    assert make_default is not None, "rom/Makefile no longer defaults UTC_OFFSET to a number"
    code = _code_without_comments(_MAIN_C)
    fallback = re.search(
        rf"#define\s+{DEFINE}\s+\(?\s*(-?\d+(?:\.\d+)?)f?\s*\)?", code
    )
    assert fallback is not None, f"rom/main.c no longer carries a numeric {DEFINE} fallback"
    assert float(make_default.group(1)) == float(fallback.group(1)), (
        f"rom/Makefile defaults UTC_OFFSET to {make_default.group(1)} while rom/main.c's "
        f"fallback is {fallback.group(1)}: the two sources of the default disagree"
    )


@pytest.mark.skipif(NEEDS_TOOLCHAIN, reason="needs the N64 toolchain (N64_INST)")
def test_make_rom_rebuilds_on_a_knob_change_and_nothing_on_a_repeat():
    """The acceptance criteria as a build, in the ordering the stamp rule exists for.  The
    default build stamps -5; a repeat build of the same value recompiles nothing; the
    ``UTC_OFFSET=-8`` build that follows it straight after recompiles the objects that
    depend on the stamp and stamps -8; and restoring the default rebuilds again and
    stamps -5, leaving the tree with the ROM every other gate measures.  The compiled ROM
    is not compared across knob values: no code path reads the define yet, so the bytes
    are the same at every value and the rebuild behaviour is the criterion."""
    _make("rom")
    assert _stamp_value() == "-5", "make rom did not stamp the -5 default"

    repeat = _make("rom")
    assert "[CC]" not in repeat.stdout, (
        "a build of the same knob value recompiled objects nothing changed, so the stamp is "
        "rewritten on every build rather than only when the value changed"
    )

    offset_eight = _make("rom", "UTC_OFFSET=-8")
    try:
        assert "[CC] main.c" in offset_eight.stdout, (
            "the knob change did not rebuild the objects that depend on the stamp: make "
            "relinked the objects compiled with the previous SKY_UTC_OFFSET_DEFAULT"
        )
        assert _stamp_value() == "-8", "make rom UTC_OFFSET=-8 did not stamp the knob"
    finally:
        restored = _make("rom")
    assert "[CC] main.c" in restored.stdout, "restoring the default knob did not rebuild"
    assert _stamp_value() == "-5"
