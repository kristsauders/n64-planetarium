"""Checks for the top-level Makefile gate chain.

The Makefile has a frozen set of gate targets -- ``lint``, ``vectors``,
``vectors-check``, ``test``, ``test-c``, ``cross``, ``clean`` -- because the
console (C) side of the build only appends a ``test-c`` target to ``test``.
The console build target ``rom`` is a target of this Makefile as well, but it stays
outside that set on purpose: it needs the MIPS toolchain, and no gate waits for it.
These tests pin:

* the targets exist and are ``.PHONY``;
* ``test`` runs lint, then the vector check, then pytest, then ``test-c``, in
  that order, and its prerequisites are ``lint`` and ``vectors-check`` only;
* the vector targets drive ``tools/generate_vectors.py``, with ``--check`` only
  on the checking one, and fail loudly if that generator is missing;
* the C targets guard themselves: they reference the compiler probe, they fail
  by name when a compiler path is absent, each recipe carries exactly one -O
  flag (-O2) with no -ffast-math or -Ofast, and the cross link line uses -lm
  and --no-undefined without any ROM link input;
* ``test-c`` builds and runs both host harnesses -- the ``src/sky/`` vector harness and
  the ``src/render/starfield.c`` render harness -- and passes only when both exit 0;
* the console build target ``rom`` exists and is ``.PHONY``, and it is not a prerequisite
  of ``test``: the host gates never reach the MIPS toolchain through it, and no host
  recipe (``lint``, ``vectors``, ``vectors-check``, ``test``, ``test-c``, ``cross``,
  ``clean``) names a ROM link input -- those live in n64.mk, which only rom/Makefile
  includes;
* no recipe reaches the network;
* ``make clean`` deletes caches and build output but leaves ``tests/vectors``
  and its committed contents alone.
"""

import os
import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
MAKEFILE = ROOT / "Makefile"
VECTOR_DIR = ROOT / "tests" / "vectors"
GENERATOR = "tools/generate_vectors.py"
GEN_VAR = "VECTOR_GENERATOR"
C_GATE_TARGETS = ("test-c", "cross")
GATE_TARGETS = ("lint", "vectors", "vectors-check", "test", *C_GATE_TARGETS, "clean")

# The console build target: it is a Makefile target, it is .PHONY, and it is not part of
# the gate chain -- `test` never depends on it, so the host gates stay runnable with no
# MIPS toolchain.  It is listed apart from GATE_TARGETS for exactly that reason.
ROM_TARGETS = ("rom",)

# Every recipe `make test` reaches, plus clean: the host side of the build.  None of
# them may name a ROM link input; those belong to n64.mk, which only rom/ includes.
HOST_RECIPE_TARGETS = ("lint", "vectors", "vectors-check", "test", *C_GATE_TARGETS, "clean")

# Flags the C gates must not compile with: -ffast-math and -Ofast move digits the
# committed vector bands cannot absorb.  Only one optimization level is allowed
# per recipe line, and it is the -O2 the library is built with.
OPTIMIZATION_RE = re.compile(r"(?<![\w.])-O\S*")
FORBIDDEN_C_FLAGS = ("-ffast-math", "-Ofast")
REQUIRED_OPTIMIZATION = "-O2"

# The cross gate links a plain ELF with the compiler driver: no ROM link input.
ROM_LINK_TOKENS = ("-ldragon", "-ldragonsys", "-Tn64.ld")

# The two host harnesses `make test-c` links and runs, in the order it runs them, and
# the one line each of them prints when every check it makes holds.
HOST_HARNESSES = ("sky_harness", "render_harness")
HARNESS_PASS = "result PASS"

# Commands that would make a gate depend on the network or on installing things.
NETWORK_TOKENS = (
    "pip",
    "curl",
    "wget",
    "http://",
    "https://",
    "urllib",
    "git clone",
    "conda",
    "apt",
)


def _base_env():
    """Environment for subprocess gates, with PYTHONPATH removed."""
    env = dict(os.environ)
    env.pop("PYTHONPATH", None)
    return env


def _require_make():
    probe = subprocess.run(["make", "--version"], cwd=ROOT, capture_output=True, text=True)
    if probe.returncode != 0:
        pytest.skip("make is not available")


def _makefile_text():
    return MAKEFILE.read_text()


def _unquoted(line):
    """Blank out shell and make string literals so prose is not read as code."""
    return re.sub(r'"(?:[^"\\]|\\.)*"', '""', line)


def _recipes():
    """Return ``{target: recipe_lines}`` for every target with its own recipe."""
    recipes = {}
    target = None
    for line in _makefile_text().splitlines():
        if line.startswith("\t"):
            if target is not None:
                recipes.setdefault(target, []).append(_unquoted(line))
            continue
        match = re.match(r"^([A-Za-z0-9_.-]+):", line)
        target = match.group(1) if match else None
    return recipes


def _declared_targets():
    """Return ``{target: prerequisites}`` for every target line in the Makefile."""
    declared = {}
    for line in _makefile_text().splitlines():
        if line.startswith(("\t", "#", ".")):
            continue
        match = re.match(r"^([A-Za-z0-9_.-]+):(.*)$", line)
        if match:
            declared[match.group(1)] = match.group(2).split()
    return declared


def _phony_targets():
    names = set()
    for line in _makefile_text().splitlines():
        if line.startswith(".PHONY:"):
            names.update(line.split(":", 1)[1].split())
    return names


def _dry_run(target):
    proc = subprocess.run(
        ["make", "-n", target], cwd=ROOT, capture_output=True, text=True, env=_base_env()
    )
    assert proc.returncode == 0, f"make -n {target} failed: {proc.stdout}\n{proc.stderr}"
    return proc.stdout


def _run_make(*args):
    _require_make()
    return subprocess.run(
        ["make", *args], cwd=ROOT, capture_output=True, text=True, env=_base_env()
    )


@pytest.mark.parametrize("target", GATE_TARGETS + ROM_TARGETS)
def test_gate_target_is_declared_and_phony(target):
    declared = _declared_targets()
    assert target in declared, f"the Makefile has no {target} target: {sorted(declared)}"
    phony = sorted(_phony_targets())
    assert target in phony, f"{target} is not declared .PHONY: {phony}"


def test_test_target_depends_on_lint_then_vectors_check():
    declared = _declared_targets()
    prereqs = declared["test"]
    assert "lint" in prereqs and "vectors-check" in prereqs, prereqs
    assert prereqs.index("lint") < prereqs.index("vectors-check"), prereqs
    assert "test-c" not in prereqs, "test-c is appended by the console side, not here"


def test_phony_list_covers_the_frozen_gate_names():
    phony = _phony_targets()
    for target in GATE_TARGETS + ROM_TARGETS:
        assert target in phony, sorted(phony)


def test_test_target_lints_checks_vectors_then_runs_pytest():
    output = _dry_run("test")
    steps = {
        "lint": output.find("-m ruff check"),
        "vectors-check": output.find("--check"),
        "pytest": output.find("-m pytest -q tests"),
    }
    for name, position in steps.items():
        assert position >= 0, f"make -n test does not run the {name} step:\n{output}"
    assert steps["lint"] < steps["vectors-check"] < steps["pytest"], (steps, output)


def test_test_target_keeps_pytest_as_its_own_recipe():
    """The C ticket appends test-c to this recipe, so pytest must live here."""
    recipe = "\n".join(_recipes()["test"])
    assert "-m pytest -q tests" in recipe, recipe


def test_test_prerequisites_are_lint_and_vectors_check_only():
    """test-c runs from the test recipe, never as a prerequisite of test."""
    declared = _declared_targets()
    assert declared["test"] == ["lint", "vectors-check"], declared["test"]


def test_dry_run_of_test_prints_lint_vectors_pytest_then_test_c():
    output = _dry_run("test")
    steps = {
        "lint": output.find("-m ruff check"),
        "vectors-check": output.find("--check"),
        "pytest": output.find("-m pytest -q tests"),
        "test-c": re.search(r"\bmake\S* test-c\b", output),
    }
    assert steps["test-c"] is not None, f"make -n test never invokes test-c:\n{output}"
    steps["test-c"] = steps["test-c"].start()
    for name, position in steps.items():
        assert position >= 0, f"make -n test does not run the {name} step:\n{output}"
    order = (steps["lint"], steps["vectors-check"], steps["pytest"], steps["test-c"])
    assert order == tuple(sorted(order)) and len(set(order)) == 4, (steps, output)


@pytest.mark.parametrize("target", C_GATE_TARGETS)
def test_console_gate_targets_extend_the_gate_names_without_entering_test(target):
    declared = _declared_targets()
    assert target in declared, f"the Makefile has no {target} target: {sorted(declared)}"
    assert target in _phony_targets(), sorted(_phony_targets())
    assert target not in declared["test"], declared["test"]


@pytest.mark.parametrize("target", ROM_TARGETS)
def test_rom_target_is_declared_phony_and_never_a_prerequisite_of_test(target):
    """The console build target exists, but `test` must not reach it."""
    declared = _declared_targets()
    assert target in declared, f"the Makefile has no {target} target: {sorted(declared)}"
    assert target in _phony_targets(), sorted(_phony_targets())
    assert target not in declared["test"], declared["test"]


@pytest.mark.parametrize("target", ROM_TARGETS)
def test_no_gate_target_depends_on_the_rom_build_target(target):
    """Nothing in the gate chain names rom, so the gates run without a MIPS toolchain."""
    declared = _declared_targets()
    for name in GATE_TARGETS:
        assert target not in declared[name], f"{name} depends on {target}: {declared[name]}"


@pytest.mark.parametrize("target", HOST_RECIPE_TARGETS)
def test_no_host_recipe_names_rom_link_inputs(target):
    """Host recipes stay plain host commands: -ldragon, -ldragonsys and -Tn64.ld do not
    appear in them, because the ROM link belongs to n64.mk inside rom/Makefile."""
    own_recipe = "\n".join(_recipes().get(target, []))
    offenders = [token for token in ROM_LINK_TOKENS if token in own_recipe]
    assert not offenders, f"the make {target} recipe names {offenders}:\n{own_recipe}"
    output = _dry_run(target)
    lines = [_unquoted(line) for line in output.splitlines()]
    reached = [token for token in ROM_LINK_TOKENS for line in lines if token in line]
    assert not reached, f"make {target} reaches ROM link inputs via {reached}:\n{output}"


@pytest.mark.parametrize(
    "target,guard",
    (("test-c", "CC_PROBE"), ("cross", "CROSS_PROBE")),
)
def test_c_gate_recipe_runs_its_compiler_guard_first(target, guard):
    recipe = "\n".join(_recipes()[target])
    assert f"$({guard})" in recipe, f"make {target} never runs $({guard}): {recipe}"


def test_test_c_fails_by_name_when_the_host_compiler_is_absent():
    proc = _run_make("test-c", "CC=/nonexistent/cc")
    output = f"stdout:\n{proc.stdout}\nstderr:\n{proc.stderr}"
    assert proc.returncode != 0, f"make test-c passed with no compiler: {output}"
    assert "/nonexistent/cc" in proc.stderr, f"the missing compiler is not named: {output}"
    assert "Traceback" not in proc.stderr, proc.stderr


def test_cross_fails_by_name_when_the_cross_compiler_is_absent():
    proc = _run_make("cross", "N64_INST=/nonexistent-toolchain")
    output = f"stdout:\n{proc.stdout}\nstderr:\n{proc.stderr}"
    assert proc.returncode != 0, f"make cross passed with no cross compiler: {output}"
    assert "/nonexistent-toolchain/bin/mips64-elf-gcc" in proc.stderr, (
        f"the missing cross compiler is not named: {output}"
    )
    assert "Traceback" not in proc.stderr, proc.stderr


@pytest.mark.parametrize("target", C_GATE_TARGETS)
def test_each_c_recipe_prints_exactly_one_optimization_flag(target):
    output = _dry_run(target)
    levels = []
    for line in output.splitlines():
        found = OPTIMIZATION_RE.findall(line)
        assert len(found) <= 1, f"make {target} passes {found} on one command:\n{line}"
        levels.extend(found)
    assert levels, f"make {target} compiles with no -O flag:\n{output}"
    wrong = sorted({flag for flag in levels if flag != REQUIRED_OPTIMIZATION})
    assert not wrong, f"make {target} compiles with {wrong}, not exactly {REQUIRED_OPTIMIZATION}"
    offenders = [flag for flag in FORBIDDEN_C_FLAGS if flag in output]
    assert not offenders, f"make {target} would speed up the trig via {offenders}:\n{output}"


def test_cross_link_line_uses_the_driver_with_the_math_library_and_no_rom_inputs():
    lines = [line for line in _dry_run("cross").splitlines() if ".elf" in line]
    assert lines, "make -n cross links no ELF:\nno link line found"
    link = " ".join(lines)
    assert "mips64-elf-gcc" in link, f"the link is not done by the compiler driver: {link}"
    assert "-lm" in link, f"the cross link does not pull in libm: {link}"
    assert "--no-undefined" in link, f"the cross link tolerates undefined symbols: {link}"
    offenders = [token for token in ROM_LINK_TOKENS if token in link]
    assert not offenders, f"ROM link inputs in the cross link line: {offenders}\n{link}"


@pytest.mark.parametrize("target", C_GATE_TARGETS)
def test_no_c_gate_recipe_links_against_rom_inputs(target):
    """Every host recipe stays a plain host link: -lm only, never the ROM link inputs."""
    output = _dry_run(target)
    lines = [_unquoted(line) for line in output.splitlines()]
    offenders = [token for token in ROM_LINK_TOKENS for line in lines if token in line]
    assert not offenders, f"make {target} links against ROM inputs via {offenders}:\n{output}"


def test_test_c_builds_and_runs_both_host_harnesses():
    """``make test-c`` links and runs the sky vector harness and then the render harness.

    Each harness prints exactly one ``result PASS`` line and exits nonzero on any failed
    check, and the recipe runs under ``set -e``, so a passing ``make test-c`` with two
    ``result PASS`` lines in its output means both harnesses were built, both ran, and
    both exited 0.
    """
    proc = _run_make("test-c")
    output = f"stdout:\n{proc.stdout}\nstderr:\n{proc.stderr}"
    assert proc.returncode == 0, f"make test-c failed: {output}"

    marks = {}
    for harness in HOST_HARNESSES:
        built = ROOT / "build" / "c" / harness
        assert built.is_file(), f"make test-c never built {built}: {output}"
        link = output.find(f"-o build/c/{harness} ")
        run = output.find(f"test-c: build/c/{harness}\n")
        assert link >= 0, f"make test-c never links build/c/{harness}: {output}"
        assert run >= 0, f"make test-c never runs build/c/{harness}: {output}"
        assert link < run, f"make test-c runs build/c/{harness} before linking it: {output}"
        marks[harness] = (link, run)

    sky_run = marks["sky_harness"][1]
    render_link = marks["render_harness"][0]
    assert sky_run < render_link, f"make test-c builds the render harness first:\n{output}"
    passes = proc.stdout.count(HARNESS_PASS)
    assert passes == len(HOST_HARNESSES), (
        f"make test-c printed {passes} {HARNESS_PASS!r} lines, one per harness expected:\n{output}"
    )


def test_vector_targets_drive_the_generator_and_only_one_checks():
    recipes = _recipes()
    vectors = "\n".join(recipes["vectors"])
    check = "\n".join(recipes["vectors-check"])
    assert f"$({GEN_VAR})" in vectors, vectors
    assert f"$({GEN_VAR})" in check, check
    assert "--check" not in vectors, f"make vectors must write the vectors: {vectors}"
    assert "--check" in check, f"make vectors-check must pass --check: {check}"
    pattern = rf"^{GEN_VAR}\s*[:?+]=\s*{re.escape(GENERATOR)}\s*$"
    assert re.search(pattern, _makefile_text(), re.M), f"{GEN_VAR} must point at {GENERATOR}"


@pytest.mark.parametrize("target", ("vectors", "vectors-check"))
def test_vector_gates_fail_loudly_when_the_generator_is_missing(target):
    _require_make()
    proc = subprocess.run(
        ["make", target, "VECTOR_GENERATOR=tools/absent_generator.py"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        env=_base_env(),
    )
    output = f"stdout:\n{proc.stdout}\nstderr:\n{proc.stderr}"
    assert proc.returncode != 0, f"make {target} passed without a generator: {output}"
    assert "tools/absent_generator.py" in proc.stderr, f"the missing file is not named: {output}"
    assert "Traceback" not in proc.stderr, proc.stderr


@pytest.mark.parametrize("target", GATE_TARGETS)
def test_no_gate_reaches_the_network(target):
    _require_make()
    # The dry run covers the target and everything it depends on.
    lines = [_unquoted(line) for line in _dry_run(target).splitlines()]
    offenders = [token for token in NETWORK_TOKENS for line in lines if token in line]
    assert not offenders, f"make {target} would touch the network via {offenders}"


def test_clean_removes_caches_and_build_output_but_not_the_vectors():
    _require_make()
    artifacts = (
        "build/planetarium.z64",
        "build/main.o",
        ".pytest_cache/v/cache/lastfailed",
        ".ruff_cache/CACHEDIR.TAG",
        "src/skymodel/__pycache__/gate.cpython-311.pyc",
        "tests/__pycache__/gate.cpython-311.pyc",
    )
    for rel in artifacts:
        path = ROOT / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("cache or build artifact\n")

    before = sorted(p.name for p in VECTOR_DIR.rglob("*") if p.is_file())
    assert before, f"{VECTOR_DIR.relative_to(ROOT)} has no committed files to protect"

    proc = subprocess.run(["make", "clean"], cwd=ROOT, capture_output=True, text=True)
    assert proc.returncode == 0, f"stdout:\n{proc.stdout}\nstderr:\n{proc.stderr}"

    for rel in artifacts:
        assert not (ROOT / rel).exists(), f"make clean left {rel} behind"
    assert VECTOR_DIR.is_dir(), "make clean removed the vectors directory"
    after = sorted(p.name for p in VECTOR_DIR.rglob("*") if p.is_file())
    assert after == before, f"make clean changed {VECTOR_DIR.relative_to(ROOT)}: {after}"


def test_clean_recipe_never_names_the_vector_directory_or_the_test_paths():
    recipe = "\n".join(_recipes()["clean"])
    for forbidden in ("tests/vectors", "VECTOR_DIR", "tests", "data"):
        assert forbidden not in recipe, f"make clean touches {forbidden}: {recipe}"
