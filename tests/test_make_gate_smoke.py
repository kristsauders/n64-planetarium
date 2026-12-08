"""Checks for the emulator smoke gate `make smoke`.

`smoke` builds the ROM the way `rom` does and then boots it headlessly (ares under
Xvfb) and captures the picture, so it is the only target that asserts the screen.
It reaches the MIPS toolchain only through `$(MAKE) -C rom`, and it needs `ares`,
`Xvfb`, ImageMagick and `xwininfo`. For exactly those reasons it is kept out of the
host gate chain, the way `rom` is: `make test` must still pass with no emulator.

These tests pin, without ever booting a real emulator:

* ``smoke`` exists and is ``.PHONY``, but is never a prerequisite of ``test`` or of
  any other gate target -- the host gates never reach ares or the ROM through it;
* the frozen named constants the PRD fixes (the ROM it boots, the image the checker
  reads, the settle wait and the two time bounds, the display, the scene table, the
  reference directory and the two compare thresholds) are present with the documented
  values;
* the reference directory holds exactly the four committed scene references and each
  is a 320x240 PNG, read from the PNG header rather than assumed;
* the recipe runs the ``$(SMOKE_PROBE)`` tool guard first, installs a trap that reaps
  both the ares and the Xvfb child PIDs on ``EXIT`` before Xvfb is started, derives the
  crop from ``xwininfo`` at runtime (no hardcoded offset), scales to ``320x240``, hands
  the image to ``tools/check_screenshot.py`` and measures it against the scene's
  committed reference with ``compare -metric AE -fuzz``;
* the guard fails by name when any of the tools is off ``PATH``: it exits nonzero,
  names the missing tool, starts no build and launches no emulator;
* ``$(SMOKE_RDP_GUARD)`` reads the emulator's own report from the ares log: when ares could
  not start its RDP renderer it names the Vulkan driver ares needs and exits 2, before the
  settle wait and the capture, so an environment gap is not reported as a ROM that draws a
  black sky (the missing Vulkan driver is what the black picture turned out to be).

The end-to-end run (real ``ares``, real capture, checker exit) is not asserted here:
it would couple ``make test`` to an emulator. It is verified with ``make smoke`` directly
instead.
"""

import os
import re
import shutil
import stat
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
MAKEFILE = ROOT / "Makefile"

SMOKE_TARGET = "smoke"
GATE_TARGETS = (
    "lint",
    "lint-python",
    "typecheck",
    "vectors",
    "vectors-check",
    "test",
    "test-c",
    "cross",
    "clean",
)

# The seven tools the guard probes with command -v; each one gets its own "absent" run.
# They are exactly the launchers the recipe shells out to, which
# test_smoke_guard_probes_every_tool_the_recipe_runs pins from the recipe itself.
SMOKE_TOOLS = ("ares", "Xvfb", "import", "convert", "compare", "xwininfo", "timeout")

# The named constants the PRDs freeze (docs/specs/N64P-4-prd.yaml for the capture chain,
# docs/specs/N64P-17-prd.yaml for the scene loop), and the values they fix. SMOKE_IMAGE is
# composed from SMOKE_BUILD_DIR, which is pinned to `build`, so the image the checker reads
# resolves to build/smoke.png as the PRD requires.
SMOKE_CONSTANTS = {
    "SMOKE_BUILD_DIR": "build",
    "SMOKE_ROM": "rom/rom.z64",
    "SMOKE_IMAGE": "$(SMOKE_BUILD_DIR)/smoke.png",
    "SMOKE_ARES_LOG": "$(SMOKE_BUILD_DIR)/ares_stdout.log",
    "SMOKE_WAIT_SECONDS": "20",
    "SMOKE_WINDOW_TIMEOUT_SECONDS": "30",
    "SMOKE_TIMEOUT_SECONDS": "90",
    "SMOKE_DISPLAY": ":99",
    # The per-scene loop's inputs (docs/specs/N64P-17-prd.yaml EPIC-2): the scene ids
    # each boot captures, the directory the committed 320x240 references live in, and
    # the two thresholds the reference comparison runs under.  SMOKE_MAX_DIFF_PIXELS is
    # the calibrated ceiling: 17 captures of the four scenes gave a largest pairwise AE
    # of 298 at 6% fuzz (the frame-time readout line, the one per-run variable), and
    # 1000 is twice the bound on the widest unmeasured readout pair -- the derivation is
    # in the Makefile comment and docs/MEASUREMENTS.md.
    "SMOKE_SCENES": "0 1 2 3",
    "SMOKE_REFERENCE_DIR": "tests/references",
    "SMOKE_DIFF_FUZZ": "6",
    "SMOKE_MAX_DIFF_PIXELS": "1000",
    # Every alternative here is a line ares actually prints when it cannot get a Vulkan
    # device, and so cannot run paraLLEl-RDP at all.
    "SMOKE_RDP_FAILURE_PATTERN": (
        "No RDP rendering support|Vulkan init failed"
        "|Failed to create Vulkan instance|Found no Vulkan GPU"
    ),
}


def _makefile_text() -> str:
    return MAKEFILE.read_text(encoding="utf-8")


def _recipes() -> dict[str, str]:
    """``{target: recipe}`` joining every tab line under each target header."""
    recipes: dict[str, list[str]] = {}
    target = None
    for line in _makefile_text().splitlines():
        if line.startswith("\t"):
            if target is not None:
                recipes.setdefault(target, []).append(line)
            continue
        match = re.match(r"^([A-Za-z0-9_.-]+):", line)
        target = match.group(1) if match else None
    return {name: "\n".join(lines) for name, lines in recipes.items()}


def _declared_targets() -> dict[str, list[str]]:
    declared = {}
    for line in _makefile_text().splitlines():
        if line.startswith(("\t", "#", ".")):
            continue
        match = re.match(r"^([A-Za-z0-9_.-]+):(.*)$", line)
        if match:
            declared[match.group(1)] = match.group(2).split()
    return declared


def _phony_targets() -> set[str]:
    names: set[str] = set()
    for line in _makefile_text().splitlines():
        if line.startswith(".PHONY:"):
            names.update(line.split(":", 1)[1].split())
    return names


def _smoke_recipe() -> str:
    return _recipes().get(SMOKE_TARGET, "")


def _make_env(**extra) -> dict[str, str]:
    env = dict(os.environ)
    env.pop("PYTHONPATH", None)
    env.update(extra)
    return env


def _run_make(*args, env=None) -> subprocess.CompletedProcess:
    probe = subprocess.run(
        ["make", "--version"], cwd=ROOT, capture_output=True, text=True, env=_make_env()
    )
    if probe.returncode != 0:
        pytest.skip("make is not available")
    return subprocess.run(
        ["make", *args], cwd=ROOT, capture_output=True, text=True, env=env
    )


def _stub_bin(tmp_path: Path, present: tuple[str, ...]) -> Path:
    """An executable dir holding dummy stand-ins for exactly ``present`` tool names.

    ``make`` and ``sh`` are linked from the real binaries so the subprocess can still
    run the gate and make can spawn its recipe shell; the tools under test are dummies
    or genuinely absent, so the guard's PATH is the only thing that decides the outcome.
    """
    bin_dir = tmp_path / "stubbin"
    bin_dir.mkdir()
    for tool in ("make", "sh"):
        real = shutil.which(tool)
        assert real is not None, f"the harness needs a real {tool} to build a stub PATH"
        (bin_dir / tool).symlink_to(real)
    for tool in present:
        handle = bin_dir / tool
        handle.write_text("#!/bin/sh\nexit 0\n")
        handle.chmod(handle.stat().st_mode | stat.S_IEXEC | stat.S_IXGRP | stat.S_IXOTH)
    return bin_dir


def test_smoke_target_is_declared_and_phony():
    declared = _declared_targets()
    assert SMOKE_TARGET in declared, f"{SMOKE_TARGET} is not a Makefile target: {sorted(declared)}"
    assert SMOKE_TARGET in _phony_targets(), sorted(_phony_targets())


def test_smoke_is_never_a_prerequisite_of_test_or_any_gate():
    """The host gates must stay runnable with no emulator, so none of them depends on smoke."""
    declared = _declared_targets()
    for name in GATE_TARGETS:
        prereqs = declared.get(name, [])
        assert SMOKE_TARGET not in prereqs, f"{name} depends on {SMOKE_TARGET}: {prereqs}"


def test_smoke_is_excluded_from_test_prerequisites_exactly_like_rom():
    declared = _declared_targets()
    assert declared["test"] == ["lint", "vectors-check"], declared["test"]


@pytest.mark.parametrize("name,value", sorted(SMOKE_CONSTANTS.items()))
def test_smoke_constants_are_named_with_their_frozen_values(name, value):
    pattern = rf"^{name}\s*:=\s*{re.escape(value)}\s*$"
    assert re.search(pattern, _makefile_text(), re.M), f"{name} is not pinned to {value}"


REFERENCE_NAMES = tuple(f"scene{n}.png" for n in range(4))


def _png_size(path: Path) -> tuple[int, int]:
    """(width, height) straight from the PNG IHDR header, in big-endian bytes."""
    data = path.read_bytes()
    assert data.startswith(b"\x89PNG\r\n\x1a\n"), f"{path} is not a PNG file"
    assert data[12:16] == b"IHDR", f"{path} does not open with an IHDR chunk"
    return int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")


def test_the_four_committed_references_are_320x240_pngs():
    """The gate compares every scene against tests/references/scene<n>.png, so the
    directory holds exactly those four files and each is a 320x240 PNG -- the size the
    capture chain point-resizes to and the checker reads."""
    directory = ROOT / _makefile_variable("SMOKE_REFERENCE_DIR")
    names = sorted(path.name for path in directory.iterdir())
    assert names == sorted(REFERENCE_NAMES), (
        f"{directory} holds {names}, not exactly the four scene references"
    )
    for name in REFERENCE_NAMES:
        width, height = _png_size(directory / name)
        assert (width, height) == (320, 240), f"{name} is {width}x{height}, not 320x240"


def test_smoke_recipe_runs_the_tool_guard_first():
    recipe = _smoke_recipe()
    assert recipe, "make smoke has no recipe"
    probe_pos = recipe.find("$(SMOKE_PROBE)")
    build_pos = recipe.find("$(MAKE) -C rom")
    xvfb_pos = recipe.find("Xvfb")
    assert probe_pos >= 0, "make smoke never runs $(SMOKE_PROBE)"
    assert build_pos >= 0, "make smoke never builds the ROM the way rom: does"
    assert probe_pos < build_pos, "make smoke builds the ROM before probing its tools"
    assert probe_pos < xvfb_pos, "make smoke starts Xvfb before probing its tools"


def test_smoke_recipe_reaps_both_children_on_every_exit_path():
    recipe = _smoke_recipe()
    assert re.search(r"trap\s+\w+\s+EXIT", recipe), "make smoke installs no EXIT trap"
    assert "ares_pid" in recipe and "xvfb_pid" in recipe, "make smoke does not track both PIDs"
    cleanup = recipe[recipe.find("cleanup()") : recipe.find("trap ")]
    assert "ares_pid" in cleanup and "xvfb_pid" in cleanup, "the cleanup trap reaps neither PID"
    assert "kill" in cleanup, "the cleanup trap does not kill the children"


def test_smoke_capture_is_derived_at_runtime_and_handed_to_the_checker():
    recipe = _smoke_recipe()
    assert "xwininfo -root -tree" in recipe, "make smoke does not locate the ares window"
    assert "xwininfo -id" in recipe, "make smoke does not read the render-surface geometry"
    assert "import -window root" in recipe, "make smoke does not grab the screen"
    assert " -crop " in recipe, "make smoke does not crop the captured window"
    assert "-resize 320x240!" in recipe, "make smoke does not scale the crop to 320x240"
    assert "tools/check_screenshot.py --image" in recipe, "make smoke never runs the checker"
    assert "-crop $(SMOKE_" not in recipe, "make smoke hardcodes the crop rectangle"


@pytest.mark.parametrize("missing", SMOKE_TOOLS)
def test_smoke_guard_names_any_tool_that_is_off_path(tmp_path, missing):
    present = tuple(tool for tool in SMOKE_TOOLS if tool != missing)
    stub = _stub_bin(tmp_path, present)
    proc = _run_make(SMOKE_TARGET, env=_make_env(PATH=str(stub)))
    output = f"stdout:\n{proc.stdout}\nstderr:\n{proc.stderr}"
    assert proc.returncode != 0, f"make smoke passed with {missing} off PATH: {output}"
    assert missing in proc.stderr, f"the missing tool {missing!r} is not named: {output}"
    assert "Traceback" not in proc.stderr, proc.stderr
    build_msg = f"make smoke built the ROM despite {missing} missing: {output}"
    assert "staging the catalog" not in proc.stdout, build_msg
    xvfb_msg = f"make smoke started Xvfb despite {missing} missing: {output}"
    assert "Xvfb :" not in proc.stdout, xvfb_msg


def test_smoke_guard_probes_every_tool_the_recipe_runs():
    """The guard's list is the recipe's own launcher list, not a guess at one."""
    recipe = _smoke_recipe()
    tools = _makefile_variable("SMOKE_TOOLS").split()
    assert tuple(tools) == SMOKE_TOOLS, sorted(tools)
    assert "$(SMOKE_TOOLS)" in _makefile_variable("SMOKE_PROBE"), (
        "the guard does not probe the named tool list"
    )
    for tool in SMOKE_TOOLS:
        assert re.search(rf"(?<![\w/-]){tool}(?=\s)", recipe), (
            f"the recipe never runs {tool}, so it must not be in SMOKE_TOOLS"
        )


def test_smoke_bounds_every_step_that_can_block():
    """The wall-clock ceiling is enforced per step, not only at checkpoints."""
    recipe = _smoke_recipe()
    assert re.search(r"remaining\(\)\s*\{", recipe), "make smoke computes no remaining budget"
    assert re.search(r"if \[ \$\$left -le 0 \]; then.*exit 2", recipe, re.S), (
        "make smoke does not exit 2 once its time is spent"
    )
    for step in (r"import -window root", r"convert $(SMOKE_CAPTURE)",
                 r"convert $(SMOKE_CROP)", r"tools/check_screenshot.py --image"):
        match = re.search(rf"timeout -k 5 \$\$left [^\n]*{re.escape(step)}", recipe)
        assert match, f"{step} is not bounded by the ceiling"
        window = recipe[max(0, match.start() - 260):match.start()]
        assert "remaining " in window, f"{step} runs without checking the time left"


def test_smoke_signal_traps_stop_the_recipe_after_reaping_the_children():
    """INT and TERM must end the run, not just clean up and resume the capture."""
    recipe = _smoke_recipe()
    assert re.search(r"trap cleanup EXIT;", recipe), "make smoke has no plain EXIT trap"
    for sig, code in (("INT", "130"), ("TERM", "143")):
        assert re.search(rf"trap 'cleanup; exit {code}' {sig};", recipe), (
            f"the {sig} trap does not reap the children and exit {code}"
        )


def _makefile_variable(name: str) -> str:
    """The value of a top-level ``NAME := value`` assignment, joins its continuations."""
    collected: list[str] = []
    collecting = False
    for line in _makefile_text().splitlines():
        if not collecting:
            match = re.match(rf"^{name}\s*:=\s*(.*)$", line)
            if match is None:
                continue
            collecting = True
            part = match.group(1)
        else:
            part = line
        if part.endswith("\\"):
            collected.append(part[:-1])
            continue
        collected.append(part)
        break
    assert collecting, f"{name} is not assigned in the Makefile"
    return " ".join(chunk.strip() for chunk in collected if chunk.strip())


def _run_rdp_guard(tmp_path: Path, log_lines: list[str]) -> subprocess.CompletedProcess:
    """Run the expanded $(SMOKE_RDP_GUARD) shell text against a stand-in ares log."""
    log = tmp_path / "ares_stdout.log"
    log.write_text("".join(f"{line}\n" for line in log_lines), encoding="utf-8")
    guard = (
        _makefile_variable("SMOKE_RDP_GUARD")
        .replace("$(SMOKE_ARES_LOG)", str(log))
        .replace("$(SMOKE_RDP_FAILURE_PATTERN)",
                 _makefile_variable("SMOKE_RDP_FAILURE_PATTERN"))
        .replace("$$", "$")
    )
    return subprocess.run(["sh", "-c", f"set -e; {guard}"], capture_output=True, text=True)


def test_smoke_recipe_checks_the_emulator_report_before_it_captures():
    recipe = _smoke_recipe()
    guard_pos = recipe.find("$(SMOKE_RDP_GUARD)")
    assert guard_pos >= 0, "make smoke never runs $(SMOKE_RDP_GUARD)"
    window_pos = recipe.find("xwininfo -root -tree")
    assert window_pos < guard_pos, "make smoke reads the log before it has an ares window"
    settle_pos = recipe.find("sleep $(SMOKE_WAIT_SECONDS)")
    capture_pos = recipe.find("import -window root")
    assert guard_pos < settle_pos, "make smoke waits out the settle window before the RDP check"
    assert guard_pos < capture_pos, "make smoke captures a picture before the RDP check"


@pytest.mark.parametrize("failure_line", sorted(
    _makefile_variable("SMOKE_RDP_FAILURE_PATTERN").split("|")
))
def test_rdp_guard_exits_2_and_names_vulkan_for_every_emulator_failure(tmp_path,
                                                                        failure_line):
    proc = _run_rdp_guard(tmp_path, ["Loaded rom", failure_line, "stage: catalog loaded"])
    output = f"stdout:\n{proc.stdout}\nstderr:\n{proc.stderr}"
    assert proc.returncode == 2, f"the guard did not report an unusable environment: {output}"
    assert "RDP" in proc.stderr, output
    assert "Vulkan" in proc.stderr, output
    assert failure_line in proc.stderr, f"the guard did not quote the ares log line: {output}"


def test_rdp_guard_quotes_the_log_it_read(tmp_path):
    proc = _run_rdp_guard(
        tmp_path, ["Vulkan init failed: No RDP rendering support"]
    )
    assert "ares_stdout.log" in proc.stderr, proc.stderr


def test_rdp_guard_stays_quiet_when_the_emulator_reported_its_rdp(tmp_path):
    proc = _run_rdp_guard(
        tmp_path,
        [
            "OpenGL Version: 4.5 (Core Profile) Mesa 22.3.6, GLSL: 4.50",
            "Loaded rom",
            "Vulkan Enabled: using paraLLEl-RDP",
            "stage: catalog loaded: records=8355",
        ],
    )
    assert proc.returncode == 0, f"{proc.returncode}\n{proc.stdout}\n{proc.stderr}"


def _stub_bin_with_emulator_scripts(tmp_path: Path) -> Path:
    """A PATH prefix holding stand-ins for the emulator side of the gate only.

    ``ares`` reports the Vulkan failure ares really prints when it has no RDP renderer and
    then hangs, ``Xvfb`` just stays alive, and ``xwininfo`` answers the two queries the
    recipe makes (find the "rom" window, report its unnamed render surface).  Everything
    else -- make, coreutils, python3 -- resolves through the real PATH, so the run reaches
    the real build and the real guard.
    """
    bin_dir = tmp_path / "emustub"
    bin_dir.mkdir()
    scripts = {
        "ares": '#!/bin/sh\necho "Loaded rom"\n'
                'echo "Vulkan init failed: No RDP rendering support"\nsleep 30\n',
        "Xvfb": "#!/bin/sh\nsleep 30\n",
        "xwininfo": '#!/bin/sh\ncase "$*" in\n'
                    '"-root -tree") echo \'   0x00400007 "rom": ("") '
                    '768x622+236+155  +236+155\' ;;\n'
                    '*"-id "*|*"-id") echo \'      0x400022 (has no name). '
                    '768x576+0+22  +236+177\' ;;\n'
                    "*) exit 0 ;;\nesac\nexit 0\n",
    }
    for name, body in scripts.items():
        handle = bin_dir / name
        handle.write_text(body, encoding="utf-8")
        handle.chmod(handle.stat().st_mode | stat.S_IEXEC | stat.S_IXGRP | stat.S_IXOTH)
    return bin_dir


def test_make_smoke_exits_2_when_the_emulator_cannot_render_at_all(tmp_path):
    """End-to-end: a stubbed ares that logs its RDP failure makes the gate exit 2."""
    stub = _stub_bin_with_emulator_scripts(tmp_path)
    env = _make_env(PATH=f"{stub}{os.pathsep}{os.environ['PATH']}")
    proc = _run_make(SMOKE_TARGET, env=env)
    output = f"stdout:\n{proc.stdout}\nstderr:\n{proc.stderr}"
    assert proc.returncode == 2, f"the gate did not report the unusable emulator: {output}"
    assert "no RDP renderer" in proc.stderr, output
    assert "Vulkan" in proc.stderr, output
    assert "paraLLEl" in proc.stderr, output
    assert "Traceback" not in proc.stderr, proc.stderr
    capture_msg = f"the gate captured a picture from an emulator with no RDP: {output}"
    assert "import -window root" not in proc.stdout, capture_msg


# The gate-level compare replays below (docs/specs/N64P-17-prd.yaml api_contracts: the
# comparison's outcome decides the run's verdict, and a comparison the time bound killed
# is an environment gap on the exit-2 path, not a display regression) carry the whole
# recipe to the compare step with a stubbed compare, so they reuse the capture chain
# tests/test_smoke_gate_integration.py pins: its synthetic lit star field is the frame
# the import stub replays, and its geometry is the one the xwininfo stub below reports.
TESTS_DIR = ROOT / "tests"
if str(TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_DIR))

import test_smoke_gate_integration as capture_chain  # noqa: E402

_NEEDS_IMAGEMAGICK = shutil.which("convert") is None


def _lit_capture(tmp_path: Path) -> Path:
    """The 1280x960 capture the import stub replays: the same lit star field
    test_smoke_gate_integration proves survives the crop-and-point-resize chain to
    a checker PASS, at the surface rectangle the xwininfo stub reports."""
    convert = shutil.which("convert")
    assert convert is not None, "the compare replay needs ImageMagick convert"
    capture = tmp_path / "gate_compare_capture.png"
    subprocess.run(
        [convert, "-size",
         f"{capture_chain.CAPTURE_W}x{capture_chain.CAPTURE_H}", "xc:black",
         *capture_chain._draw_star_field(), str(capture)],
        check=True, capture_output=True, text=True,
    )
    return capture


def _stub_bin_with_compare_replay(tmp_path: Path, capture: Path, compare_body: str) -> Path:
    """A PATH prefix that carries the gate to the reference comparison.

    ares reports a healthy RDP so the guard passes, Xvfb and sleep stand in so the
    settle wait does not stall the test, xwininfo answers the window and geometry
    queries with the surface rectangle the capture replay was built for, import
    replays the pre-built lit capture, and compare is exactly ``compare_body`` --
    the gate's own classification of the compare result is what these tests run.
    convert, timeout, date, python3 and the toolchain resolve through the real
    PATH, so the build, the crop-resize chain and the checker are the real ones.
    """
    bin_dir = tmp_path / "comparestub"
    bin_dir.mkdir()
    for tool in ("make", "sh"):
        real = shutil.which(tool)
        assert real is not None, f"the harness needs a real {tool} to build a stub PATH"
        (bin_dir / tool).symlink_to(real)
    scripts = {
        "ares": '#!/bin/sh\necho "Loaded rom"\n'
                'echo "Vulkan Enabled: using paraLLEl-RDP"\n'
                'exit 0\n',
        "Xvfb": "#!/bin/sh\nexit 0\n",
        "sleep": "#!/bin/sh\nexit 0\n",
        "xwininfo": '#!/bin/sh\ncase "$*" in\n'
                    '"-root -tree") echo \'   0x00400007 "rom": ("") '
                    '768x622+236+155  +236+155\' ;;\n'
                    '*"-id "*|*"-id") echo \'      0x400022 (has no name). '
                    '768x576+0+22  +236+177\' ;;\n'
                    "*) exit 0 ;;\nesac\nexit 0\n",
        "import": "#!/bin/sh\n"
                  "out=\"\"\n"
                  "for a in \"$@\"; do out=\"$a\"; done\n"
                  f"cp '{capture}' \"$out\"\n",
        "compare": compare_body,
    }
    for name, body in scripts.items():
        handle = bin_dir / name
        handle.write_text(body, encoding="utf-8")
        handle.chmod(handle.stat().st_mode | stat.S_IEXEC | stat.S_IXGRP | stat.S_IXOTH)
    return bin_dir


def _compare_stub(count_line: str | None, exit_code: int) -> str:
    """A compare stand-in: prints ``count_line`` on stderr as the AE count when
    given, touches its diff-image argument (the last one) like the real compare
    does on a mismatch, and exits with ``exit_code``."""
    body = "#!/bin/sh\n"
    if count_line is not None:
        body += f"echo {count_line} >&2\n"
    body += ("out=\"\"\n"
             "for a in \"$@\"; do out=\"$a\"; done\n"
             "touch \"$out\"\n"
             f"exit {exit_code}\n")
    return body


@pytest.mark.skipif(_NEEDS_IMAGEMAGICK, reason="ImageMagick convert is not installed")
@pytest.mark.parametrize("kill_rc", (124, 137))
def test_make_smoke_reports_an_environment_gap_when_the_comparison_is_killed(
        tmp_path, kill_rc):
    """A compare killed by its time bound is an environment gap, not a display
    regression (docs/specs/N64P-17-prd.yaml api_contracts: timeout exits 2), so the
    gate says so and stops the run instead of carrying a hung tool into the
    remaining scenes.  GNU make reports every recipe failure as exit 2, so the
    classification is asserted through the run's own words and through the run
    stopping at the scene whose comparison was killed -- before the fix the branch
    only flagged the failure and the loop marched on into scene 1."""
    capture = _lit_capture(tmp_path)
    stub = _stub_bin_with_compare_replay(tmp_path, capture,
                                         _compare_stub(None, kill_rc))
    env = _make_env(PATH=f"{stub}{os.pathsep}{os.environ['PATH']}")
    proc = _run_make(SMOKE_TARGET, env=env)
    output = f"stdout:\n{proc.stdout}\nstderr:\n{proc.stderr}"
    assert proc.returncode == 2, f"the gate did not fail the run: {output}"
    assert "smoke scene 0" in proc.stderr, output
    assert "killed by its" in proc.stderr, output
    assert "environment gap" in proc.stderr, (
        f"the killed comparison was not reported as an environment gap: {output}")
    assert "smoke scene 1" not in proc.stdout + proc.stderr, (
        f"the gate carried a killed comparison into the next scene: {output}")
    assert "above the SMOKE_MAX_DIFF_PIXELS ceiling" not in proc.stderr, (
        f"the killed comparison was blamed on the display: {output}")
    assert "Traceback" not in proc.stderr, proc.stderr


@pytest.mark.skipif(_NEEDS_IMAGEMAGICK, reason="ImageMagick convert is not installed")
def test_make_smoke_reports_an_above_ceiling_comparison_as_a_display_failure(tmp_path):
    """The AE-above-ceiling path stays a display-regression failure the timeout
    fix must not move: the run names the scene, the measured count and the
    ceiling, keeps the diff image, and ends on the failure path (make reports it
    as 2 like every recipe failure; the gate's own words are the 1-vs-2 story)."""
    ceiling = int(_makefile_variable("SMOKE_MAX_DIFF_PIXELS"))
    capture = _lit_capture(tmp_path)
    stub = _stub_bin_with_compare_replay(
        tmp_path, capture, _compare_stub(str(ceiling + 1), 1))
    env = _make_env(PATH=f"{stub}{os.pathsep}{os.environ['PATH']}")
    proc = _run_make(SMOKE_TARGET, "SMOKE_SCENES=0", env=env)
    output = f"stdout:\n{proc.stdout}\nstderr:\n{proc.stderr}"
    assert proc.returncode == 2, f"the gate did not fail the run: {output}"
    assert "smoke scene 0" in proc.stderr, output
    assert "above the SMOKE_MAX_DIFF_PIXELS ceiling" in proc.stderr, output
    assert str(ceiling + 1) in proc.stderr, (
        f"the measured count is not named: {output}")
    assert str(ceiling) in proc.stderr, f"the ceiling is not named: {output}"
    diff = ROOT / "build" / "smoke_scene0_diff.png"
    assert diff.exists(), f"the failing comparison did not keep its diff image: {output}"


@pytest.mark.skipif(_NEEDS_IMAGEMAGICK, reason="ImageMagick convert is not installed")
def test_make_smoke_passes_a_within_ceiling_comparison_and_drops_its_diff(tmp_path):
    """The pass path: a compare inside the ceiling lets the run finish at 0, and
    the diff image the real compare would have written is dropped, not kept."""
    capture = _lit_capture(tmp_path)
    stub = _stub_bin_with_compare_replay(tmp_path, capture, _compare_stub("0", 0))
    env = _make_env(PATH=f"{stub}{os.pathsep}{os.environ['PATH']}")
    proc = _run_make(SMOKE_TARGET, "SMOKE_SCENES=0", env=env)
    output = f"stdout:\n{proc.stdout}\nstderr:\n{proc.stderr}"
    assert proc.returncode == 0, f"the gate failed a within-ceiling comparison: {output}"
    assert "within the SMOKE_MAX_DIFF_PIXELS ceiling" in proc.stdout, output
    diff = ROOT / "build" / "smoke_scene0_diff.png"
    assert not diff.exists(), f"the passing comparison kept its diff image: {output}"


