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
  reads, the settle wait and the two time bounds, the display) are present with the
  documented values;
* the recipe runs the ``$(SMOKE_PROBE)`` tool guard first, installs a trap that reaps
  both the ares and the Xvfb child PIDs on ``EXIT`` before Xvfb is started, derives the
  crop from ``xwininfo`` at runtime (no hardcoded offset), scales to ``320x240`` and hands
  the image to ``tools/check_screenshot.py``;
* the guard fails by name when any of the five tools is off ``PATH``: it exits nonzero,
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

# The six tools the guard probes with command -v; each one gets its own "absent" run.
# They are exactly the launchers the recipe shells out to, which
# test_smoke_guard_probes_every_tool_the_recipe_runs pins from the recipe itself.
SMOKE_TOOLS = ("ares", "Xvfb", "import", "convert", "xwininfo", "timeout")

# The named constants the PRD (docs/specs/N64P-4-prd.yaml) freezes, and the values it
# fixes. SMOKE_IMAGE is composed from SMOKE_BUILD_DIR, which is pinned to `build`, so the
# image the checker reads resolves to build/smoke.png as the PRD requires.
SMOKE_CONSTANTS = {
    "SMOKE_BUILD_DIR": "build",
    "SMOKE_ROM": "rom/rom.z64",
    "SMOKE_IMAGE": "$(SMOKE_BUILD_DIR)/smoke.png",
    "SMOKE_ARES_LOG": "$(SMOKE_BUILD_DIR)/ares_stdout.log",
    "SMOKE_WAIT_SECONDS": "20",
    "SMOKE_WINDOW_TIMEOUT_SECONDS": "30",
    "SMOKE_TIMEOUT_SECONDS": "90",
    "SMOKE_DISPLAY": ":99",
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
    assert "compare" not in recipe, "the recipe runs compare, which the guard does not probe"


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


