"""The build-time lines default knob (``rom/Makefile``'s ``LINES``).

N64P-5 makes the constellation lines switchable at runtime with C-down, which is awkward to
measure: a screenshot or a frame-time run wants the line-drawn field and the field without
the line stage, with no hand on an emulated controller between the two.  ``rom/Makefile``
therefore takes ``LINES`` (its own default 1) and hands it to ``rom/main.c`` as
``-DLINES_DEFAULT``, the initialiser of the file-scope ``g_lines_on`` flag -- the same shape
as the ``SIMULATED_PAN_FRAMES`` measurement knob of docs/specs/N64P-9-prd.yaml US-7, and a
measurement aid rather than a player-facing feature: ``make rom LINES=0`` starts with the
lines off, and ``rom/main.c``'s C-down branch still flips the very same flag in every build.

What this gate holds:

* ``LINES`` is a ``CFLAGS`` input of the console build with an *on* default, so ``make rom``
  builds the ROM the shipping opening view opens in and a command-line value reaches the
  compiler instead of being swallowed by the root recipe;
* the console objects depend on the value through a stamp file that is rewritten only when
  the value changed, so a ``make rom LINES=0`` straight after a default build cannot relink
  the objects compiled with the old define, and a repeat build of the same value compiles
  nothing;
* the define reaches the flag initialiser and nothing else: ``rom/main.c`` names
  ``LINES_DEFAULT`` in its own 1 fallback and in the ``g_lines_on`` declaration, so the knob
  cannot switch off the clipping, the star drawing or the line stage itself;
* the runtime toggle survives the knob in every build: the C-down branch still flips the
  flag, the flag still gates the line stage alone, and the guarded segment projection means a
  lines-off frame projects no segments at all -- which is why the toggle also invalidates the
  view cache.

Run with `python3 -m pytest -q tests/test_lines_knob.py` or as part of `make test`.  Both
build gates skip when the N64 toolchain (``N64_INST``) is not installed.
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
ROM_Z64 = ROOT / "rom" / "rom.z64"
ROM_ELF = ROOT / "rom" / "build" / "rom.elf"
MAIN_O = ROOT / "rom" / "build" / "main.o"
STAMP = ROOT / "rom" / "build" / "lines.flags"

#: The flag the knob initialises, named as the toolchain names it.
FLAG = "g_lines_on"

_INST = Path(os.environ.get("N64_INST", "/opt/libdragon"))
#: The console build is this gate's only build-time requirement: no toolchain, no build gate.
NEEDS_TOOLCHAIN = not (_INST / "include" / "n64.mk").is_file()
_NM = _INST / "bin" / "mips64-elf-nm"
_OBJDUMP = _INST / "bin" / "mips64-elf-objdump"

_MAKEFILE = ROM_MAKEFILE.read_text(encoding="utf-8")
_MAIN_C = ROM_MAIN.read_text(encoding="utf-8")


def _strip_make_comments(text: str) -> str:
    """The Makefile without its comment text, as tests/test_rom_source.py strips it."""
    return re.sub(r"#[^\n]*", "", text)


def _code_without_comments(text: str) -> str:
    """rom/main.c with every comment blanked out, line for line: what the compiler sees,
    which is what the knob may not reach -- a mention inside a comment is documentation, and
    the line numbers of the code are the line numbers of rom/main.c."""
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


def _frame_loop(text: str) -> str:
    """``main()``'s ``while (1)`` loop, comments stripped: where the runtime toggle lives."""
    body = re.sub(r"/\*.*?\*/", " ", text[text.index("int main(void") :], flags=re.S)
    return body[body.index("while (1) {") :]


def _make(*args: str) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(
        ["make", *args], cwd=ROOT, capture_output=True, text=True, timeout=900
    )
    assert result.returncode == 0, (
        f"make {' '.join(args)} failed:\n{result.stdout}\n{result.stderr}"
    )
    return result


def _stamp_value() -> str:
    """The knob value the last console build stamped into ``rom/build/lines.flags``."""
    text = STAMP.read_text(encoding="utf-8")
    match = re.fullmatch(r"LINES_DEFAULT=(-?\d+)\n", text)
    assert match is not None, f"rom/build/lines.flags holds {text!r}"
    return match.group(1)


def _nm_type() -> str:
    """The nm symbol type letter of the flag in the last linked ELF: ``d`` for the
    small-data section (its initialiser is carried in the image) and ``b`` for small .bss
    (zero-initialised, which is what an off default compiles to)."""
    result = subprocess.run(
        [str(_NM), str(ROM_ELF)], capture_output=True, text=True, timeout=300
    )
    assert result.returncode == 0, f"nm {ROM_ELF} failed:\n{result.stderr}"
    for line in result.stdout.splitlines():
        parts = line.split()
        if len(parts) == 3 and parts[2] == FLAG:
            return parts[1]
    raise AssertionError(f"the linked ELF has no {FLAG} symbol")


#: One objdump ``-s`` content row: the address column, then objdump's groups of four bytes
#: (the trailing printable column is deliberately not part of the group pattern).
_HEX_ROW = re.compile(r"^\s*[0-9a-f]+((?: [0-9a-f]{8})+(?: [0-9a-f]{2,6})?)\s+\S*\s*$")


def _sdata_value() -> int | None:
    """The value ``rom/main.c``'s initialiser put in the image, read out of the
    ``.sdata.g_lines_on`` section of ``rom/build/main.o``, or ``None`` when the flag has no
    such section because its initialiser put it in small .bss."""
    result = subprocess.run(
        [str(_OBJDUMP), "-s", "-j", f".sdata.{FLAG}", str(MAIN_O)],
        capture_output=True,
        text=True,
        timeout=300,
    )
    if result.returncode != 0:
        return None
    payload = bytearray()
    for row in result.stdout.splitlines():
        match = _HEX_ROW.match(row)
        if match is None:
            continue
        for token in match.group(1).split():
            payload.extend(bytes.fromhex(token))
    if not payload:
        return None
    assert len(payload) == 4, f"{FLAG} is {len(payload)} bytes in .sdata"
    return int.from_bytes(payload, "big")


def test_the_rom_makefile_defaults_the_lines_knob_on():
    """``LINES`` is a ``CFLAGS`` input of the console build with an on default, so ``make
    rom`` needs nothing on the command line to get the line-drawn opening view
    (docs/specs/N64P-5-prd.yaml's reliability constraint) and ``make rom LINES=0`` reaches
    the compiler rather than being dropped by the root recipe's ``$(MAKE) -C rom``."""
    makefile = _strip_make_comments(_MAKEFILE)
    assert re.search(r"^LINES\s*\?=\s*1$", makefile, re.M), (
        "rom/Makefile must default LINES to 1 with ?= so the default build keeps the lines "
        "on and a command-line value can override it"
    )
    assert re.search(r"^CFLAGS\s*\+=\s*-DLINES_DEFAULT=\$\(LINES\)$", makefile, re.M), (
        "LINES must reach the compiler through CFLAGS, where both of the Makefile's compile "
        "rules pick it up, as SIMULATED_PAN_FRAMES does"
    )
    assert re.search(r"#define\s+LINES_DEFAULT\s+1\b", _MAIN_C), (
        "rom/main.c carries no 1 fallback for LINES_DEFAULT, so a compile that never saw "
        "rom/Makefile would open with the lines off"
    )
    assert re.search(r"^LINES\s*:", makefile, re.M) is None, (
        "LINES is a variable of the existing console build, not a make target: the knob is "
        "measured with `make rom LINES=0`, not with a recipe of its own"
    )


def test_the_console_objects_depend_on_the_lines_knob_value():
    """A ``make rom LINES=0`` run straight after a default build finds every source older
    than its objects and the ROM newer than its objects: make would relink the objects
    compiled with ``-DLINES_DEFAULT=1`` and still call the result a lines-off ROM.  The
    stamp rule pins the knob value into a file the objects depend on, rewritten only when
    the value changed -- the arrangement tests/test_simulated_pan.py pins for the pan
    frames, here for the starting state of the lines."""
    makefile = _strip_make_comments(_MAKEFILE)
    assert "$(obj): $(BUILD_DIR)/lines.flags" in makefile, (
        "the console objects must depend on the stamp that carries the knob value"
    )
    assert re.search(r"^\$\(BUILD_DIR\)/lines\.flags:\s*FORCE$", makefile, re.M), (
        "the stamp rule must depend on FORCE, which is never up to date, so the recipe is "
        "what compares the value"
    )
    recipe = _recipe(makefile, "$(BUILD_DIR)/lines.flags")
    assert "LINES_DEFAULT=%s" in recipe and "$(LINES)" in recipe, (
        "the stamp must hold the knob value, not just exist"
    )
    assert "cmp -s" in recipe, (
        "the stamp must be rewritten only when the value changed, so a repeat build of the "
        "same knob value stays a no-op"
    )
    assert re.search(r"^\.PHONY:.*\bFORCE\b", makefile, re.M), "FORCE must be phony"


def test_the_knob_initialises_the_lines_flag_and_reaches_nothing_else():
    """The knob is the initialiser of ``g_lines_on`` and nothing more: the only
    ``LINES_DEFAULT`` tokens rom/main.c compiles are its own 1 fallback and that
    initialiser, so no clip, no star draw and no line stage can be switched off by the
    build -- those stay under the runtime flag, exactly as N64P-5 drew them."""
    code = _code_without_comments(_MAIN_C)
    assert re.search(r"^static\s+int\s+g_lines_on\s*=\s*LINES_DEFAULT\s*;", code, re.M), (
        "rom/main.c does not initialise g_lines_on from LINES_DEFAULT"
    )
    guard = re.search(r"#ifndef\s+LINES_DEFAULT\s*#define\s+LINES_DEFAULT\s+1\s*#endif", code)
    assert guard is not None, "rom/main.c lacks the #ifndef LINES_DEFAULT 1 fallback"
    occurrences = []
    for match in re.finditer(r"\bLINES_DEFAULT\b", code):
        line_number = code[: match.start()].count("\n") + 1
        occurrences.append((line_number, code.splitlines()[line_number - 1].strip()))
    assert len(occurrences) == 3, (
        f"rom/main.c names LINES_DEFAULT {len(occurrences)} times: the fallback's #ifndef, "
        "its #define and the g_lines_on initialiser are all the knob may reach"
    )
    for line_number, stripped in occurrences:
        in_fallback = re.match(r"^#(ifndef|define)\s+LINES_DEFAULT\b", stripped) is not None
        in_flag = re.match(r"^static\s+int\s+g_lines_on\s*=\s*LINES_DEFAULT\s*;$", stripped)
        assert in_fallback or in_flag, (
            f"rom/main.c:{line_number} names LINES_DEFAULT outside the fallback and the "
            f"flag: {stripped}"
        )


def test_the_knob_leaves_the_runtime_c_down_toggle_in_place():
    """Every build -- the lines-on one and the lines-off one -- keeps C-down as the runtime
    switch: the transition-button branch still flips the flag, the flag is
    written nowhere else in the frame, and the gate that reads it is still the line stage
    alone (tests/test_rom_source.py pins the stage it gates and what it must not gate)."""
    loop = _frame_loop(_MAIN_C)
    assert re.search(
        r"if\s*\(\s*pressed\.c_down\s*\)\s*\{\s*"
        r"if\s*\(\s*g_ui_mode\s*!=\s*UI_MODE_SET_TIME\s*\)\s*\{\s*"
        r"g_lines_on\s*=\s*!\s*g_lines_on\s*;",
        loop,
        re.S,
    ), ("the C-down branch no longer flips g_lines_on inside its set-time guard, "
        "which keeps the drawn sky unchanged while the set-time screen is open")
    assert re.search(r"if\s*\(\s*g_lines_on\s*\)\s*\{", loop), (
        "the frame no longer gates the line stage on g_lines_on"
    )
    assert len(re.findall(r"g_lines_on\s*=[^=]", loop)) == 1, (
        "the frame loop writes g_lines_on more than once per frame"
    )
    assert len(re.findall(r"\bg_lines_on\b", loop)) == 3, (
        "the frame loop names g_lines_on more than the flip's two sides and the line-stage "
        "gate, so the knob's flag reached a stage it should not"
    )


def test_the_knob_switches_the_segment_projection_off_with_the_lines():
    """The lines-off frame is the frame the measurements compare against, so it must not pay
    for line maths at all: the segment half of the cached refresh is guarded by the same flag
    the draw stage is guarded by, and a toggle invalidates the cache so the frame that turns
    the lines back on re-projects the segments instead of drawing the coordinates the hidden
    frames left in the cache.  tests/test_lines_knob.py's own build gate only proves the knob
    is wired, which is why the guard itself belongs here."""
    code = _code_without_comments(_MAIN_C)
    start = code.index("static void view_cache_refresh(void)")
    brace = code.index("{", start)
    depth = 0
    for index in range(brace, len(code)):
        if code[index] == "{":
            depth += 1
        elif code[index] == "}":
            depth -= 1
            if depth == 0:
                break
    refresh = code[brace + 1 : index]

    assert re.search(r"if\s*\(\s*g_lines_on\s*\)\s*\{\s*for\s*\(\s*int i = 0; i < "
                     r"g_segment_count; i\+\+\s*\)\s*\{", refresh, re.S), (
        "view_cache_refresh re-projects the segment table whatever the knob or the toggle "
        "said, so a lines-off frame pays for the projection of lines it never draws"
    )
    assert len(re.findall(r"starfield_project_segment_vector\s*\(", refresh)) == 1, (
        "the guarded refresh projects segments more than once per moved view"
    )

    loop = _frame_loop(_MAIN_C)
    assert re.search(r"if\s*\(\s*pressed\.c_down\s*\)\s*\{[^}]*g_view_cache_valid\s*=\s*0\s*;",
                     loop, re.S), (
        "the C-down branch leaves the view cache stamped valid, so the frame that turns the "
        "lines on reuses segment coordinates an idle frame never projected"
    )


@pytest.mark.skipif(NEEDS_TOOLCHAIN, reason="needs the N64 toolchain (N64_INST)")
def test_make_rom_builds_a_lines_on_rom_and_lines_0_a_lines_off_one():
    """The acceptance criteria as a build, in the ordering the stamp rule exists for.  The
    default build stamps 1 and puts the flag in small data with the value 1 in it; a repeat
    build of the same knob recompiles nothing; the ``LINES=0`` build that follows it
    straight after recompiles rom/main.c and links the flag into small .bss, which the
    startup zeroes, so the very first frame of that ROM has the lines off; and rebuilding
    the default afterwards reproduces the default ROM byte for byte, leaving the tree with
    the ROM every other gate measures."""
    _make("rom")
    assert _stamp_value() == "1", "make rom did not stamp the on default"
    assert _nm_type() == "d", "the default ROM's g_lines_on is not in small data"
    assert _sdata_value() == 1, "the default ROM's g_lines_on does not start at 1"
    default_rom = ROM_Z64.read_bytes()

    repeat = _make("rom")
    assert "[CC]" not in repeat.stdout, (
        "a build of the same knob value recompiled objects nothing changed, so the stamp is "
        "rewritten on every build rather than only when the value changed"
    )

    lines_off = _make("rom", "LINES=0")
    try:
        assert "[CC] main.c" in lines_off.stdout, (
            "the knob change did not rebuild the object that reads it: make relinked the "
            "objects compiled with the previous LINES_DEFAULT"
        )
        assert _stamp_value() == "0", "make rom LINES=0 did not stamp the knob"
        assert _nm_type() == "b", "with LINES=0 the flag is not the zero-initialised one"
        assert _sdata_value() is None, "a lines-off ROM still carries an initialiser for the flag"
        assert ROM_Z64.read_bytes() != default_rom, "the knob changed nothing in the built ROM"
    finally:
        restored = _make("rom")
    assert "[CC] main.c" in restored.stdout, "restoring the default knob did not rebuild main.o"
    assert _stamp_value() == "1"
    assert _sdata_value() == 1, "the restored ROM no longer opens with the lines on"
    assert ROM_Z64.read_bytes() == default_rom, "the default ROM is not reproducible"
