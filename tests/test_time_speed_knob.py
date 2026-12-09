"""The build-time time-speed default knob (``rom/Makefile``'s ``TIME_SPEED``).

docs/specs/N64P-8-prd.yaml's Decision records where the session's starting time-speed
rung comes from for measurement: a build-time knob, ``TIME_SPEED`` in ``rom/Makefile``
(its own default 0, the live-time rung), fed to the console build as
``-DSKY_TIME_SPEED_DEFAULT`` and read by ``rom/main.c``'s default-rung source of the
same name.  The rung index 0..3 selects the starting speed -- 0 = 1x, 1 = 60x,
2 = 600x, 3 = 3600x, the rungs of src/sky/sky.h's ``skytime_speed_steps`` -- so
``make smoke TIME_SPEED=<rung>`` measures a running frame deterministically, with no
controller press on an emulated console mid-capture.  The shape is the ``LINES`` /
``SIMULATED_PAN_FRAMES`` / ``UTC_OFFSET`` knob pattern: a command-line variable in
``CFLAGS``, a stamp file the objects depend on that is rewritten only when the value
changed, and no recipe-level define that n64.mk's ``%.z64`` rule would miss.

What this gate holds:

* ``TIME_SPEED`` is a ``CFLAGS`` input of the console build with the 0 default, so
  ``make rom`` builds the ROM the session starts in and a command-line value reaches
  the compiler instead of being swallowed by the root recipe's ``$(MAKE) -C rom``;
* the console objects depend on the value through their own stamp file that is
  rewritten only when the value changed, so a ``make rom TIME_SPEED=2`` straight after
  a default build cannot relink the objects compiled with the old define, a repeat
  build of the same value compiles nothing, and one knob keeps one stamp rather than
  sharing the lines, pan-frame or UTC-offset stamps;
* ``rom/main.c`` names ``SKY_TIME_SPEED_DEFAULT`` with the 0 fallback for a compile
  that never saw ``rom/Makefile``, and the speed-index static opens on the define, so
  the rung the ROM starts at is the knob's value and not a second literal;
* the Makefile default and the main.c fallback carry the same number, so the two
  sources of the 0 default cannot drift apart;
* the folded N64P-8 ladder clamp -- the speed knob's runtime behaviour -- is
  swept over every rung index and direction against the clamp reference, read
  from the `make test-c` harness's folded ladder mode.

Run with `python3 -m pytest -q tests/test_time_speed_knob.py` or as part of `make test`.
The build gate skips when the N64 toolchain (``N64_INST``) is not installed.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
ROM_MAKEFILE = ROOT / "rom" / "Makefile"
ROM_MAIN = ROOT / "rom" / "main.c"
STAMP = ROOT / "rom" / "build" / "time_speed.flags"

#: The define the knob feeds and rom/main.c reads.
DEFINE = "SKY_TIME_SPEED_DEFAULT"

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
    """The knob value the last console build stamped into ``rom/build/time_speed.flags``."""
    text = STAMP.read_text(encoding="utf-8")
    match = re.fullmatch(r"SKY_TIME_SPEED_DEFAULT=(\d+)\n", text)
    assert match is not None, f"rom/build/time_speed.flags holds {text!r}"
    return match.group(1)


def test_the_rom_makefile_defaults_the_time_speed_knob():
    """``TIME_SPEED`` is a ``CFLAGS`` input of the console build with the 0 default, so
    ``make rom`` needs nothing on the command line to get the live-time rung the session
    opens in, and ``make rom TIME_SPEED=2`` reaches the compiler rather than being dropped
    by the root recipe's ``$(MAKE) -C rom``."""
    makefile = _strip_make_comments(_MAKEFILE)
    assert re.search(r"^TIME_SPEED\s*\?=\s*0$", makefile, re.M), (
        "rom/Makefile must default TIME_SPEED to 0 with ?= so the default build keeps the "
        "live-time rung and a command-line value can override it"
    )
    assert re.search(
        rf"^CFLAGS\s*\+=\s*-D{DEFINE}=\$\(TIME_SPEED\)$", makefile, re.M
    ), (
        "TIME_SPEED must reach the compiler through CFLAGS, where both of the Makefile's "
        "compile rules pick it up, as SIMULATED_PAN_FRAMES, LINES and UTC_OFFSET do"
    )
    assert re.search(r"^TIME_SPEED\s*:", makefile, re.M) is None, (
        "TIME_SPEED is a variable of the existing console build, not a make target: the "
        "knob is measured with `make smoke TIME_SPEED=<rung>`, not with a recipe of its own"
    )


def test_the_console_objects_depend_on_the_time_speed_knob_value():
    """A ``make rom TIME_SPEED=2`` run straight after a default build finds every source
    older than its objects and the ROM newer than its objects: make would relink the
    objects compiled with ``-DSKY_TIME_SPEED_DEFAULT=0`` and still call the result a
    600x-speed ROM.  The stamp rule pins the knob value into a file the objects depend
    on, rewritten only when the value changed -- the arrangement
    tests/test_utc_offset_knob.py pins for the UTC-offset knob, here for the starting
    time-speed rung."""
    makefile = _strip_make_comments(_MAKEFILE)
    assert "$(obj): $(BUILD_DIR)/time_speed.flags" in makefile, (
        "the console objects must depend on the stamp that carries the knob value"
    )
    assert re.search(
        r"^\$\(BUILD_DIR\)/time_speed\.flags:\s*FORCE$", makefile, re.M
    ), (
        "the stamp rule must depend on FORCE, which is never up to date, so the recipe is "
        "what compares the value"
    )
    recipe = _recipe(makefile, "$(BUILD_DIR)/time_speed.flags")
    assert "SKY_TIME_SPEED_DEFAULT=%s" in recipe and "$(TIME_SPEED)" in recipe, (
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
    time-speed value belongs to its own stamp and to no other, and no other stamp's
    recipe may name it."""
    makefile = _strip_make_comments(_MAKEFILE)
    for other in ("lines.flags", "sim_pan.flags", "utc_offset.flags"):
        other_recipe = _recipe(makefile, f"$(BUILD_DIR)/{other}")
        assert DEFINE not in other_recipe, (
            f"the {other} stamp carries {DEFINE}: one knob, one stamp"
        )
    recipe = _recipe(makefile, "$(BUILD_DIR)/time_speed.flags")
    for foreign in ("LINES_DEFAULT", "SIMULATED_PAN_FRAMES", "SKY_UTC_OFFSET_DEFAULT"):
        assert foreign not in recipe, (
            f"the time_speed stamp carries {foreign}: one knob, one stamp"
        )


def test_the_fallback_and_the_speed_index_static_name_the_knob_define():
    """``rom/main.c`` names ``SKY_TIME_SPEED_DEFAULT`` with the 0 fallback for a compile
    that never saw ``rom/Makefile``, and the speed-index static -- the rung the session
    opens at and the rung the R/L shoulder control steps from -- initialises from the
    define, so the starting rung is the knob's value and no second literal can carry a
    different one (docs/specs/N64P-8-prd.yaml's Decision).  The attribute on the static
    is tolerated here and nowhere else: the console build runs -Wall -Werror, so the
    static carries the unused attribute until the frame-loop control reads it."""
    code = _code_without_comments(_MAIN_C)
    guard = re.search(
        rf"#ifndef\s+{DEFINE}\s*#define\s+{DEFINE}\s+0\s*#endif", code
    )
    assert guard is not None, (
        "rom/main.c lacks the #ifndef SKY_TIME_SPEED_DEFAULT (0) fallback, so a compile "
        "that never saw rom/Makefile would have no starting speed rung"
    )
    occurrences = []
    for match in re.finditer(rf"\b{DEFINE}\b", code):
        line_number = code[: match.start()].count("\n") + 1
        occurrences.append((line_number, code.splitlines()[line_number - 1].strip()))
    assert len(occurrences) == 3, (
        f"rom/main.c names {DEFINE} {len(occurrences)} times: the fallback's #ifndef and "
        "its #define and the speed-index static's initialiser are all the default-rung "
        "source may be"
    )
    static_reads = 0
    for line_number, stripped in occurrences:
        if re.match(rf"^#(ifndef|define)\s+{DEFINE}\b", stripped):
            continue
        assert re.match(
            rf"^static\s+int\s+g_time_speed_index"
            rf"(?:\s*__attribute__\(\(unused\)\))?\s*=\s*{DEFINE}\s*;$",
            stripped,
        ), (
            f"rom/main.c:{line_number} names {DEFINE} outside the fallback and outside "
            f"the speed-index static's initialiser: {stripped}"
        )
        static_reads += 1
    assert static_reads == 1, (
        "rom/main.c does not initialise the speed-index static from SKY_TIME_SPEED_DEFAULT, "
        "so the rung the session opens at is not the knob's value"
    )


def test_the_makefile_default_and_the_main_c_fallback_carry_the_same_number():
    """The 0 default lives in two places -- the Makefile's ``TIME_SPEED ?= 0`` and the
    main.c fallback -- and they are one decision: if they ever drift, a default build and
    a compile that never saw the Makefile would open the session at different rungs, so
    the two numbers are compared rather than trusted."""
    makefile = _strip_make_comments(_MAKEFILE)
    make_default = re.search(r"^TIME_SPEED\s*\?=\s*(\d+)$", makefile, re.M)
    assert make_default is not None, "rom/Makefile no longer defaults TIME_SPEED to a number"
    code = _code_without_comments(_MAIN_C)
    fallback = re.search(rf"#define\s+{DEFINE}\s+(\d+)\b", code)
    assert fallback is not None, f"rom/main.c no longer carries a numeric {DEFINE} fallback"
    assert int(make_default.group(1)) == int(fallback.group(1)), (
        f"rom/Makefile defaults TIME_SPEED to {make_default.group(1)} while rom/main.c's "
        f"fallback is {fallback.group(1)}: the two sources of the default disagree"
    )


@pytest.mark.skipif(NEEDS_TOOLCHAIN, reason="needs the N64 toolchain (N64_INST)")
def test_make_rom_rebuilds_on_a_knob_change_and_nothing_on_a_repeat():
    """The acceptance criteria as a build, in the ordering the stamp rule exists for.  The
    default build stamps 0; a repeat build of the same value recompiles nothing; the
    ``TIME_SPEED=2`` build that follows it straight after recompiles the objects that
    depend on the stamp and stamps 2; and restoring the default rebuilds again and
    stamps 0, leaving the tree with the ROM every other gate measures.  The compiled ROM
    is not compared across knob values: no code path reads the define yet, so the bytes
    are the same at every value and the rebuild behaviour is the criterion."""
    _make("rom")
    assert _stamp_value() == "0", "make rom did not stamp the 0 default"

    repeat = _make("rom")
    assert "[CC]" not in repeat.stdout, (
        "a build of the same knob value recompiled objects nothing changed, so the stamp is "
        "rewritten on every build rather than only when the value changed"
    )

    rung_two = _make("rom", "TIME_SPEED=2")
    try:
        assert "[CC] main.c" in rung_two.stdout, (
            "the knob change did not rebuild the objects that depend on the stamp: make "
            "relinked the objects compiled with the previous SKY_TIME_SPEED_DEFAULT"
        )
        assert _stamp_value() == "2", "make rom TIME_SPEED=2 did not stamp the knob"
    finally:
        restored = _make("rom")
    assert "[CC] main.c" in restored.stdout, "restoring the default knob did not rebuild"
    assert _stamp_value() == "0"


# ---------------------------------------------------------------------------
# The folded N64P-8 ladder clamp: the speed knob's runtime behaviour, judged
# against the rows the `make test-c` harness's folded ladder mode prints.
# ---------------------------------------------------------------------------

#: tests/c/main.c linked against every src/sky/ unit, exactly how `make test-c`
#: builds it: the whole-library host harness the folded emitter modes live in.
HARNESS_MAIN_C = ROOT / "tests" / "c" / "main.c"
HOST_CFLAGS = ("-std=c99", "-Wall", "-Wextra", "-Werror", "-O2")
SKY_SOURCES = (
    ROOT / "src" / "sky" / "time.c",
    ROOT / "src" / "sky" / "localtime.c",
    ROOT / "src" / "sky" / "coords.c",
    ROOT / "src" / "sky" / "observer.c",
    ROOT / "src" / "sky" / "sun.c",
    ROOT / "src" / "sky" / "moon.c",
    ROOT / "src" / "sky" / "planets.c",
    ROOT / "src" / "sky" / "twilight.c",
)

#: The four ladder rungs, in index order -- the ticket's {1, 60, 600, 3600}.
SPEED_STEPS = (1.0, 60.0, 600.0, 3600.0)

_STEPS_ROW = re.compile(
    r"^steps v0=([0-9.eE+-]+) v1=([0-9.eE+-]+) v2=([0-9.eE+-]+) v3=([0-9.eE+-]+)$",
    re.MULTILINE,
)
_SPD_ROW = re.compile(
    r"^spd i=(\d+) index=(-?\d+) dir=(-?\d+) next=(-?\d+)$", re.MULTILINE
)


def _compiler() -> str:
    compiler = shutil.which("gcc") or shutil.which("cc")
    assert compiler is not None, (
        "no host C compiler on PATH: install gcc or run the gate with "
        "make test-c CC=/path/to/cc"
    )
    return compiler


@pytest.fixture(scope="session")
def sky_harness(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Build tests/c/main.c against every src/sky/ unit exactly how `make test-c`
    builds it and return the executable, for the folded N64P-8 emitter modes.  A
    pytest-only run never depends on a prior `make test-c`, and a mode run writes
    no report, so nothing here touches the repository-root build/ artifact."""
    build = tmp_path_factory.mktemp("speed_knob_harness")
    objects = []
    for source in (*SKY_SOURCES, HARNESS_MAIN_C):
        obj = build / f"{source.stem}.o"
        completed = subprocess.run(
            [_compiler(), *HOST_CFLAGS, "-I", str(ROOT), "-c", str(source), "-o", str(obj)],
            capture_output=True, text=True, check=False,
        )
        assert completed.returncode == 0, (
            f"{source} does not compile:\n{completed.stdout}{completed.stderr}"
        )
        assert not completed.stderr.strip(), (
            f"{source} compiles with diagnostics:\n{completed.stderr}"
        )
        objects.append(obj)
    executable = build / "sky_harness"
    link = subprocess.run(
        [_compiler(), *HOST_CFLAGS, "-o", str(executable),
         *(str(obj) for obj in objects), "-lm"],
        capture_output=True, text=True, check=False,
    )
    assert link.returncode == 0, (
        f"linking the whole-library harness failed:\n{link.stdout}{link.stderr}"
    )
    return executable


def _run_sky_mode(executable: Path, *args: str) -> str:
    """Run one folded emitter mode and return its stdout, asserting the run
    passed: the mode prints its rows, then the checks tally and `result PASS`."""
    run = subprocess.run(
        [str(executable), *args], capture_output=True, text=True, check=False,
        cwd=executable.parent,
    )
    assert run.returncode == 0, f"the mode failed:\n{run.stdout}\n{run.stderr}"
    assert not run.stderr, run.stderr
    assert run.stdout.rstrip().endswith("result PASS"), run.stdout
    return run.stdout


def _ladder_cases() -> list[tuple[int, int]]:
    """Every in-range rung index against every legal direction, plus the
    out-of-range indices a stuck index could carry: the clamp reference and
    the C clamp must agree on all of them."""
    cases: list[tuple[int, int]] = []
    for index in (-1, 0, 1, 2, 3, 4):
        for direction in (-1, 0, 1):
            cases.append((index, direction))
    return cases


def _ladder_reference(index: int, direction: int) -> int:
    """The rung clamp re-derived: one step is one rung, clamped at both
    ends of the ladder."""
    return min(max(index + direction, 0), 3)


def test_the_folded_ladder_sweep_matches_the_clamp_over_every_index(
    sky_harness: Path,
) -> None:
    """Every swept index and direction lands where the clamp reference says,
    the four rung values are the ticket's {1, 60, 600, 3600} in index order,
    and the full walk closes 0 -> 3 -> 0: one press one rung, the ends hold,
    and time never runs backward because no rung is negative.  The rows are
    the folded ladder mode's, read from the `make test-c` harness."""
    cases = _ladder_cases()
    out = _run_sky_mode(sky_harness, "ladder", str(len(cases)),
                        *(str(value) for case in cases for value in case))

    steps = _STEPS_ROW.search(out)
    assert steps is not None, f"the ladder walk printed no steps line:\n{out}"
    got_steps = tuple(float(steps.group(k)) for k in range(1, 5))
    assert got_steps == SPEED_STEPS, (
        f"the ladder carries {got_steps}, the ticket names {SPEED_STEPS}"
    )
    assert all(speed > 0.0 for speed in got_steps), "a ladder rung is not a magnitude"

    rows = list(_SPD_ROW.finditer(out))
    assert len(rows) == len(cases), f"{len(rows)} of {len(cases)} rows parsed"
    for row, (index, direction) in zip(rows, cases, strict=True):
        assert int(row.group(2)) == index and int(row.group(3)) == direction, row.group(0)
        expected = _ladder_reference(index, direction)
        got = int(row.group(4))
        assert got == expected, (
            f"index {index} direction {direction:+d}: harness says {got}, the "
            f"clamp reference says {expected}"
        )
        assert 0 <= got <= 3, f"index {index} stepped out of the ladder to {got}"

    # The full walk the shoulder buttons drive: up from 1x to 3600x in three
    # presses, then down to 1x in three.
    index = 0
    for _ in range(3):
        index = _ladder_reference(index, 1)
    assert index == 3, "three R presses do not reach the top rung"
    for _ in range(3):
        index = _ladder_reference(index, -1)
    assert index == 0, "three L presses do not bring the clock back to 1x"


def test_the_ladder_mode_refuses_a_malformed_row_and_a_size_mismatch(
    sky_harness: Path,
) -> None:
    """The ladder mode fails loudly instead of printing a plausible walk: a
    direction field that is not a number and a workload whose size does not
    match its count each exit 2 and name the problem on stderr, so the sweep
    above cannot pass on a harness that silently dropped its input.  The
    folded acceptance gate's ladder refusals, against the whole-library
    harness's ladder mode."""
    malformed = subprocess.run(
        [str(sky_harness), "ladder", "1", "0", "not-a-number"],
        capture_output=True, text=True, check=False,
    )
    assert malformed.returncode == 2, malformed.stdout + malformed.stderr
    assert "malformed" in malformed.stderr

    short = subprocess.run(
        [str(sky_harness), "ladder", "2", "0", "1"],
        capture_output=True, text=True, check=False,
    )
    assert short.returncode == 2, short.stdout + short.stderr
    assert "mismatch" in short.stderr
