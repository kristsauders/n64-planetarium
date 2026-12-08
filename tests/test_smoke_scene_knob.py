"""The build-time smoke-scene knob (``rom/Makefile``'s ``SMOKE_SCENE``).

docs/specs/N64P-17-prd.yaml EPIC-1 gives the fixed smoke picture four compile-time
scenes -- 0 = today's fixed night (the picture the ROM shipped with), 1 = the same
instant and view on the bodies-only label tier, 2 = a distinct instant with the bodies
that scene names above the horizon on the bodies-only tier, 3 = the fixed night at altitude 2
on the widest rung so the horizon and compass fill the frame -- and ``rom/Makefile``
takes ``SMOKE_SCENE`` (its own default 0, scene 0), fed to the console build as
``-DSMOKE_SCENE`` and read once at boot by ``rom/main.c``'s ``smoke_scene_apply``,
which seeds the opening view, the line state, the label tier and the applied instant
from the selected row of ``g_smoke_scenes``.  So ``make smoke SMOKE_SCENE=<row>``
boots the ROM straight into that scene and captures it deterministically, with no
controller press on an emulated console mid-capture.  The shape is the ``LINES`` /
``SIMULATED_PAN_FRAMES`` / ``UTC_OFFSET`` / ``TIME_SPEED`` / ``ZOOM_STEP`` knob
pattern: a command-line variable in ``CFLAGS``, a stamp file the objects depend on
that is rewritten only when the value changed, and no recipe-level define that n64.mk's
``%.z64`` rule would miss.

What this gate holds:

* ``SMOKE_SCENE`` is a ``CFLAGS`` input of the console build with the 0 default, so
  ``make rom`` builds the scene-0 ROM the session opens in and a command-line value
  reaches the compiler instead of being swallowed by the root recipe's
  ``$(MAKE) -C rom``;
* the console objects depend on the value through their own stamp file that is
  rewritten only when the value changed, so a ``make rom SMOKE_SCENE=2`` straight after
  a default build cannot relink the objects compiled with the old define, a repeat
  build of the same value compiles nothing, and one knob keeps one stamp rather than
  sharing the lines, pan-frame, UTC-offset, time-speed or zoom-step stamps;
* ``rom/main.c`` names ``SMOKE_SCENE`` with the 0 fallback for a compile that never saw
  ``rom/Makefile``, the scene table is a compile-time constant array, and the boot's
  ``smoke_scene_apply`` indexes it at ``SMOKE_SCENE`` so the scene the ROM opens at is
  the knob's row and never a hard-coded one;
 * the scene table's rows hold the four scenes the PRD names -- the instant, the opening
   look direction, the nominal rung and line state and the label tier of each -- read out
   of the source by position, so a reordered row or a mistyped instant fails the gate;
 * the one row that is not the fixed night opens at the instant the Skyfield oracle puts
   the bodies that scene names above the geometric horizon at Beacon, the Sun excluded
   because the statistical gate measures a night sky (docs/DECISIONS.md records it);
 * the Makefile default and the main.c fallback carry the same number, so the two
   sources of the 0 default cannot drift apart.

Run with `python3 -m pytest -q tests/test_smoke_scene_knob.py` or as part of `make test`.
The build gate skips when the N64 toolchain (``N64_INST``) is not installed.
"""

from __future__ import annotations

import os
import re
import subprocess
from datetime import UTC, datetime
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
ROM_MAKEFILE = ROOT / "rom" / "Makefile"
ROM_MAIN = ROOT / "rom" / "main.c"
STAMP = ROOT / "rom" / "build" / "smoke_scene.flags"

#: The define the knob feeds and rom/main.c reads.
DEFINE = "SMOKE_SCENE"

#: ``struct smoke_scene``'s fields, in the order the table rows state them: the six UTC
#: calendar parts of the instant, the opening look direction, and the three nominal
#: values a row states alongside the tier it seeds.
SCENE_FIELDS = (
    "year",
    "month",
    "day",
    "hour",
    "minute",
    "second",
    "azimuth_degrees",
    "altitude_degrees",
    "zoom_rung",
    "lines_on",
    "label_tier",
)

#: The instant the fixed night is named by -- the ``SKY_*`` defines rom/main.c builds the
#: session's opening sky at -- as scenes 0, 1 and 3 write it rather than restating it.
SKY_INSTANT = ("SKY_YEAR", "SKY_MONTH", "SKY_DAY", "SKY_HOUR", "SKY_MINUTE", "SKY_SECOND")

#: The bodies scene 2 must open with above the geometric horizon, under the names
#: Skyfield's DE421 kernel holds them: the outer planets only as barycenters, as
#: tests/test_oracle_planets.py's ``_kernel_name`` does.  This is the set that is up at the
#: instant rom/main.c's scene-2 row names, measured with tests/oracle.py over the committed
#: data/de421.bsp rather than picked for convenience, so the gate fails if the row's instant
#: moves any of these four below the horizon.
#:
#: The Sun is not in the list, which is a deliberate departure from the PRD's
#: Sun/Moon/planets-above-the-horizon wording for this scene: the statistical gate measures a
#: night sky, and at a Sun-up instant starfield_twilight_rgb fills the frame with the day
#: colour, so ``mostly_black_sky`` fails at any threshold the gate is allowed to keep (the PRD
#: puts changing those thresholds out of scope).  docs/DECISIONS.md records the departure.
#: Mercury and Saturn are under the horizon at this instant and so are not required to be up;
#: Saturn, the second outer planet, is the one barycenter name this list therefore lacks.
SCENE_BODIES = (
    ("Moon", "moon"),
    ("Venus", "venus"),
    ("Mars", "mars"),
    ("Jupiter", "jupiter barycenter"),
)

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


def _function_body(code: str, name: str) -> str:
    """The brace-matched body of ``name``'s definition in comment-stripped rom/main.c, or an
    empty string when no such function is defined -- the shape tests/test_rom_source.py's
    own ``_function_body`` slices, here for the one boot-time writer the scene knob adds."""
    match = re.search(rf"\b{name}\s*\([^)]*\)\s*\{{", code)
    if match is None:
        return ""
    start = code.index("{", match.start())
    depth = 0
    for i in range(start, len(code)):
        if code[i] == "{":
            depth += 1
        elif code[i] == "}":
            depth -= 1
            if depth == 0:
                return code[start + 1 : i]
    return ""


def _brace_body(code: str, pattern: str) -> str:
    """The brace-matched body that follows the first match of ``pattern``, or an empty
    string when the pattern does not match or its braces never close: the slice
    ``_function_body`` takes for a function, here for the struct and the table."""
    match = re.search(pattern, code)
    if match is None:
        return ""
    start = code.index("{", match.start())
    depth = 0
    for i in range(start, len(code)):
        if code[i] == "{":
            depth += 1
        elif code[i] == "}":
            depth -= 1
            if depth == 0:
                return code[start + 1 : i]
    return ""


def _smoke_scene_fields(code: str) -> list[str]:
    """``struct smoke_scene``'s field names, in declaration order."""
    body = _brace_body(code, r"struct\s+smoke_scene\s*\{")
    return re.findall(r"^\s*[A-Za-z_]\w*\s+(\w+)\s*(?:\[[^\]]*\])?\s*;", body, re.M)


def _smoke_scene_rows(code: str) -> list[list[str]]:
    """rom/main.c's ``g_smoke_scenes`` as rows of comma-separated field values, so a test
    reads the four scenes out of the source instead of out of the comment above them."""
    body = _brace_body(code, r"g_smoke_scenes\s*\[\s*\]\s*=\s*\{")
    return [
        [field.strip() for field in row.split(",")]
        for row in re.findall(r"\{([^{}]*)\}", body)
    ]


def _make(*args: str) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(
        ["make", *args], cwd=ROOT, capture_output=True, text=True, timeout=900
    )
    assert result.returncode == 0, (
        f"make {' '.join(args)} failed:\n{result.stdout}\n{result.stderr}"
    )
    return result


def _stamp_value() -> str:
    """The knob value the last console build stamped into ``rom/build/smoke_scene.flags``."""
    text = STAMP.read_text(encoding="utf-8")
    match = re.fullmatch(r"SMOKE_SCENE=(\d+)\n", text)
    assert match is not None, f"rom/build/smoke_scene.flags holds {text!r}"
    return match.group(1)


def test_the_rom_makefile_defaults_the_smoke_scene_knob():
    """``SMOKE_SCENE`` is a ``CFLAGS`` input of the console build with the 0 default, so
    ``make rom`` needs nothing on the command line to get scene 0 -- the picture the ROM
    shipped with -- and ``make rom SMOKE_SCENE=2`` reaches the compiler rather than being
    dropped by the root recipe's ``$(MAKE) -C rom``."""
    makefile = _strip_make_comments(_MAKEFILE)
    assert re.search(r"^SMOKE_SCENE\s*\?=\s*0$", makefile, re.M), (
        "rom/Makefile must default SMOKE_SCENE to 0 with ?= so the default build keeps "
        "scene 0 and a command-line value can override it"
    )
    assert re.search(
        rf"^CFLAGS\s*\+=\s*-D{DEFINE}=\$\(SMOKE_SCENE\)$", makefile, re.M
    ), (
        "SMOKE_SCENE must reach the compiler through CFLAGS, where both of the Makefile's "
        "compile rules pick it up, as SIMULATED_PAN_FRAMES, LINES, UTC_OFFSET, TIME_SPEED "
        "and ZOOM_STEP do"
    )
    assert re.search(r"^SMOKE_SCENE\s*:", makefile, re.M) is None, (
        "SMOKE_SCENE is a variable of the existing console build, not a make target: the "
        "knob is measured with `make smoke SMOKE_SCENE=<row>`, not with a recipe of its own"
    )


def test_the_console_objects_depend_on_the_smoke_scene_knob_value():
    """A ``make rom SMOKE_SCENE=2`` run straight after a default build finds every source
    older than its objects and the ROM newer than its objects: make would relink the
    objects compiled with ``-DSMOKE_SCENE=0`` and still call the result a scene-2 ROM.
    The stamp rule pins the knob value into a file the objects depend on, rewritten only
    when the value changed -- the arrangement tests/test_zoom_knob.py pins for the zoom
    rung, here for the fixed smoke scene."""
    makefile = _strip_make_comments(_MAKEFILE)
    assert "$(obj): $(BUILD_DIR)/smoke_scene.flags" in makefile, (
        "the console objects must depend on the stamp that carries the knob value"
    )
    assert re.search(
        r"^\$\(BUILD_DIR\)/smoke_scene\.flags:\s*FORCE$", makefile, re.M
    ), (
        "the stamp rule must depend on FORCE, which is never up to date, so the recipe is "
        "what compares the value"
    )
    recipe = _recipe(makefile, "$(BUILD_DIR)/smoke_scene.flags")
    assert "SMOKE_SCENE=%s" in recipe and "$(SMOKE_SCENE)" in recipe, (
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
    smoke-scene value belongs to its own stamp and to no other, and no other stamp's
    recipe may name it."""
    makefile = _strip_make_comments(_MAKEFILE)
    for other in ("lines.flags", "sim_pan.flags", "utc_offset.flags", "time_speed.flags",
                  "zoom_step.flags"):
        other_recipe = _recipe(makefile, f"$(BUILD_DIR)/{other}")
        assert DEFINE not in other_recipe, (
            f"the {other} stamp carries {DEFINE}: one knob, one stamp"
        )
    recipe = _recipe(makefile, "$(BUILD_DIR)/smoke_scene.flags")
    for foreign in ("LINES_DEFAULT", "SIMULATED_PAN_FRAMES", "SKY_UTC_OFFSET_DEFAULT",
                    "SKY_TIME_SPEED_DEFAULT", "ZOOM_STEP"):
        assert foreign not in recipe, (
            f"the smoke_scene stamp carries {foreign}: one knob, one stamp"
        )


def test_smoke_scene_apply_seeds_the_view_tier_and_instant_and_nothing_the_gates_pin():
    """smoke_scene_apply is the one boot-time writer the scene knob adds, and the
    look-direction and line-stage gates in tests/test_rom_source.py pin it to a narrow
    shape: the opening look direction moves through the stick's own starfield_apply_view
    helper -- the two deltas off the pinned g_view initialiser -- the label tier is the
    one draw field it writes, and it never touches g_view.fov_degrees or g_lines_on.  The
    rung and the line state belong to the boot ZOOM_STEP line and the LINES_DEFAULT
    initialiser, each pinned to exactly one write, and every smoke row opens on the rung
    0 and lines-on they already supply (docs/specs/N64P-17-prd.yaml EPIC-1)."""
    code = _code_without_comments(_MAIN_C)
    body = _function_body(code, "smoke_scene_apply")
    assert body, "rom/main.c defines no smoke_scene_apply for the scene knob to run"
    assert len(re.findall(r"\bstarfield_apply_view\s*\(", body)) == 1, (
        "smoke_scene_apply does not reach the look direction through exactly one "
        "starfield_apply_view call, the helper the look-direction gate allows at boot"
    )
    assert re.search(
        r"starfield_apply_view\s*\(\s*scene->azimuth_degrees\s*-\s*g_view\.azimuth_degrees\s*,"
        r"\s*scene->altitude_degrees\s*-\s*g_view\.altitude_degrees\s*,\s*&g_view\s*\)",
        body,
    ), (
        "smoke_scene_apply's starfield_apply_view call does not carry the two deltas off "
        "the pinned g_view initialiser, so the scene's look direction is not the row's"
    )
    assert re.search(r"g_view\s*\.\s*(azimuth|altitude)_degrees\s*=(?!=)", body) is None, (
        "smoke_scene_apply assigns a g_view field directly: the look direction moves only "
        "through starfield_apply_view"
    )
    assert re.search(r"g_view\s*\.\s*fov_degrees\s*=(?!=)", body) is None, (
        "smoke_scene_apply writes g_view.fov_degrees: the rung is the boot ZOOM_STEP line's "
        "to set, pinned to exactly one write"
    )
    assert "g_lines_on" not in body, (
        "smoke_scene_apply names g_lines_on: the line state is the LINES_DEFAULT "
        "initialiser's to set, pinned to exactly five names"
    )
    assert len(re.findall(r"g_label_tier\s*=(?!=)", body)) == 1, (
        "smoke_scene_apply does not write g_label_tier exactly once, the one draw field "
        "the scene seeds"
    )


def test_the_fallback_and_the_scene_application_name_the_knob_define():
    """``rom/main.c`` names ``SMOKE_SCENE`` with the 0 fallback for a compile that never saw
    ``rom/Makefile``, the scene table is a compile-time constant array, and the boot's
    ``smoke_scene_apply`` indexes it at ``SMOKE_SCENE`` -- so the scene the ROM opens at is
    the knob's row of the table and never a hard-coded one (docs/specs/N64P-17-prd.yaml
    EPIC-1's architecture constraint: compile-time constants only, no wall clock, no
    random state, no controller input)."""
    code = _code_without_comments(_MAIN_C)
    guard = re.search(
        rf"#ifndef\s+{DEFINE}\s*#define\s+{DEFINE}\s+0\s*#endif", code
    )
    assert guard is not None, (
        "rom/main.c lacks the #ifndef SMOKE_SCENE (0) fallback, so a compile that never saw "
        "rom/Makefile would have no scene to boot"
    )
    assert re.search(
        r"static\s+const\s+struct\s+smoke_scene\s+g_smoke_scenes\s*\[\s*\]", code
    ), (
        "rom/main.c's scene table is not a static const array, so the scenes are not the "
        "compile-time constants the PRD's architecture constraint names"
    )
    assert re.search(rf"g_smoke_scenes\[\s*{DEFINE}\s*\]", code), (
        "rom/main.c's smoke_scene_apply does not index g_smoke_scenes at SMOKE_SCENE, so the "
        "scene the ROM boots at is not the knob's row"
    )


def test_the_scene_table_holds_the_four_scenes_the_prd_names():
    """``g_smoke_scenes`` is what the knob selects, so its rows are the scene: everything
    else in this file only says how a row is reached.  The rows are read out of the source
    and compared with docs/specs/N64P-17-prd.yaml EPIC-1's four scenes -- today's fixed
    night as the ROM shipped it, the same instant and view on the bodies-only tier, the
    distinct Sun/Moon/planets instant on that tier, and the fixed night at altitude 2 on
    the widest rung -- so a reordered row, a swapped tier or a mistyped instant fails here
    instead of turning up as a screenshot nobody looked at."""
    code = _code_without_comments(_MAIN_C)
    fields = _smoke_scene_fields(code)
    assert tuple(fields) == SCENE_FIELDS, (
        f"struct smoke_scene declares {tuple(fields)} rather than {SCENE_FIELDS}: the row "
        "values below are read by position, so the field order is part of the gate"
    )
    rows = _smoke_scene_rows(code)
    assert len(rows) == 4, (
        f"g_smoke_scenes holds {len(rows)} rows, but SMOKE_SCENE selects a row of the four "
        "scenes the PRD names"
    )
    expected = (
        (SKY_INSTANT, "180.0f", "30.0f", "0", "1", "LABEL_TIER_ALL"),
        (SKY_INSTANT, "180.0f", "30.0f", "0", "1", "LABEL_TIER_BODIES"),
        (("2026", "11", "30", "9", "0", "0"), "180.0f", "30.0f", "0", "1",
         "LABEL_TIER_BODIES"),
        (SKY_INSTANT, "180.0f", "2.0f", "0", "1", "LABEL_TIER_ALL"),
    )
    for number, (row, want) in enumerate(zip(rows, expected, strict=True)):
        assert len(row) == len(fields), (
            f"scene {number} states {len(row)} values for {len(fields)} fields"
        )
        instant, azimuth, altitude, rung, lines_on, tier = want
        assert tuple(row[:6]) == tuple(instant), (
            f"scene {number} opens at {tuple(row[:6])} rather than {tuple(instant)}"
        )
        assert row[6:8] == [azimuth, altitude], (
            f"scene {number} opens looking at azimuth {row[6]} / altitude {row[7]} rather "
            f"than {azimuth} / {altitude}"
        )
        assert row[8:10] == [rung, lines_on], (
            f"scene {number} states rung {row[8]} and lines {row[9]}, but every row opens "
            f"on the rung and the line state the boot ZOOM_STEP line and the "
            f"LINES_DEFAULT initialiser already supply ({rung} and {lines_on})"
        )
        assert row[10] == tier, (
            f"scene {number} opens on the label tier {row[10]} rather than {tier}"
        )


def test_the_scene_that_is_not_the_fixed_night_is_the_instant_the_oracle_raises(oracle):
    """Scene 2 is the one row whose instant is a literal rather than the ``SKY_*`` fixed
    night, and that instant is re-measured here against Skyfield over the committed
    ``data/de421.bsp`` -- the same oracle the repository's accuracy claims are measured with
    -- so the scene cannot quietly drift to an instant with one of its bodies under the
    horizon.

    The bodies it requires up are ``SCENE_BODIES``, the set that sits above the geometric
    horizon at Beacon at that instant, the Sun among them excluded on purpose: the PRD asked
    for a Sun-above-the-horizon instant, but the statistical gate measures a night sky, so a
    Sun-up scene fills the frame with the day colour and fails ``mostly_black_sky`` at any
    threshold the gate is allowed to keep (docs/DECISIONS.md records the departure)."""
    rows = _smoke_scene_rows(_code_without_comments(_MAIN_C))
    literals = [row for row in rows if row[0] != SKY_INSTANT[0]]
    assert len(literals) == 1, (
        f"{len(literals)} rows name a literal instant instead of {SKY_INSTANT[0]}: the "
        "fixed night is one decision in one place, and scene 2 is its one exception"
    )
    year, month, day, hour, minute, second = (
        int(field) for field in literals[0][: len(SKY_INSTANT)]
    )
    when = datetime(year, month, day, hour, minute, second, tzinfo=UTC)
    for name, kernel in SCENE_BODIES:
        reading = oracle.skyfield_altaz(kernel, when)
        assert reading.altitude_degrees > 0.0, (
            f"{name} sits {reading.altitude_degrees:.1f} deg against the geometric horizon "
            f"at {when:%Y-%m-%dT%H:%M:%SZ}, so that scene does not open with every body it "
            "names up"
        )


def test_the_makefile_default_and_the_main_c_fallback_carry_the_same_number():
    """The 0 default lives in two places -- the Makefile's ``SMOKE_SCENE ?= 0`` and the
    main.c fallback -- and they are one decision: if they ever drift, a default build and
    a compile that never saw the Makefile would boot the session at different scenes, so
    the two numbers are compared rather than trusted."""
    makefile = _strip_make_comments(_MAKEFILE)
    make_default = re.search(r"^SMOKE_SCENE\s*\?=\s*(\d+)$", makefile, re.M)
    assert make_default is not None, "rom/Makefile no longer defaults SMOKE_SCENE to a number"
    code = _code_without_comments(_MAIN_C)
    fallback = re.search(rf"#define\s+{DEFINE}\s+(\d+)\b", code)
    assert fallback is not None, f"rom/main.c no longer carries a numeric {DEFINE} fallback"
    assert int(make_default.group(1)) == int(fallback.group(1)), (
        f"rom/Makefile defaults SMOKE_SCENE to {make_default.group(1)} while rom/main.c's "
        f"fallback is {fallback.group(1)}: the two sources of the default disagree"
    )


@pytest.mark.skipif(NEEDS_TOOLCHAIN, reason="needs the N64 toolchain (N64_INST)")
def test_make_rom_rebuilds_on_a_knob_change_and_nothing_on_a_repeat():
    """The acceptance criteria as a build, in the ordering the stamp rule exists for.  The
    default build stamps 0; a repeat build of the same value recompiles nothing; the
    ``SMOKE_SCENE=2`` build that follows it straight after recompiles the objects that
    depend on the stamp and stamps 2; and restoring the default rebuilds again and
    stamps 0, leaving the tree with the ROM every other gate measures.  The compiled ROM
    is not compared across knob values: the scene the ROM opens at is written at boot, so
    the rebuild behaviour is the criterion."""
    _make("rom")
    assert _stamp_value() == "0", "make rom did not stamp the 0 default"

    repeat = _make("rom")
    assert "[CC]" not in repeat.stdout, (
        "a build of the same knob value recompiled objects nothing changed, so the stamp is "
        "rewritten on every build rather than only when the value changed"
    )

    scene_two = _make("rom", "SMOKE_SCENE=2")
    try:
        assert "[CC] main.c" in scene_two.stdout, (
            "the knob change did not rebuild the objects that depend on the stamp: make "
            "relinked the objects compiled with the previous SMOKE_SCENE"
        )
        assert _stamp_value() == "2", "make rom SMOKE_SCENE=2 did not stamp the knob"
    finally:
        restored = _make("rom")
    assert "[CC] main.c" in restored.stdout, "restoring the default knob did not rebuild"
    assert _stamp_value() == "0"
