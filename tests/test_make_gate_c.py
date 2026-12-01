"""Checks for the host C half of the Makefile gate chain.

``test_make_gate.py`` pins the frozen Python gates.  This file pins what the
console side appends to them:

* ``test-c`` is a target, is ``.PHONY``, and is a *recipe line* of ``test`` --
  never a prerequisite of it;
* ``make -n test`` runs ruff, then the vector check, then pytest, then ``test-c``
  in that order;
* the compiler is overridable (``CC ?= gcc``) and the harness is built with the
  library's own flags, with no console-link flags and no fast-math shortcuts;
* the ``CC_PROBE`` guard proves that ``$(CC)`` really compiles a trivial C file
  and fails loudly, naming ``$(CC)``, when it cannot;
* ``clean`` stays out of the test and data paths.

No test here runs ``make test``: that would start a pytest run inside the pytest
run that asked for it.  The full gate is what the README tells a person to run.
"""

import os
import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
MAKEFILE = ROOT / "Makefile"

# The flags the harness must be built with: the same ones src/sky/ is shipped with.
REQUIRED_CFLAGS = ("-std=c99", "-Wall", "-Wextra", "-Werror", "-O2")

# -ffast-math/-Ofast move digits the vector bands cannot absorb; -pedantic and
# -Wconversion are noise the library's own build does not use.
FORBIDDEN_CFLAGS = ("-ffast-math", "-Ofast", "-pedantic", "-Wconversion")

# Console (ROM) link inputs must not leak into a host gate, and a host gate may
# not reach the network or install anything.
CONSOLE_TOKENS = ("-ldragon", "-ldragonsys", "n64.ld", "-march=vr4300", "-G0")
NETWORK_TOKENS = ("pip", "curl", "wget", "http://", "https://", "urllib", "git clone")

# A path that is not a compiler at all, and a real program that is not one
# either: the probe has to catch both.
BOGUS_COMPILERS = ("/nonexistent/cc", "/bin/cat")


def _makefile_text() -> str:
    return MAKEFILE.read_text()


def _unquoted(line: str) -> str:
    """Blank out shell and make string literals so prose is not read as code."""
    return re.sub(r'"(?:[^"\\]|\\.)*"', '""', line)


def _lines() -> list[str]:
    return _makefile_text().splitlines()


def _recipes() -> dict[str, list[str]]:
    """Return ``{target: recipe_lines}`` for every target with its own recipe."""
    recipes: dict[str, list[str]] = {}
    target = None
    for line in _lines():
        if line.startswith("\t"):
            if target is not None:
                recipes.setdefault(target, []).append(_unquoted(line))
            continue
        match = re.match(r"^([A-Za-z0-9_.-]+):", line)
        target = match.group(1) if match else None
    return recipes


def _declared_targets() -> dict[str, list[str]]:
    """Return ``{target: prerequisites}`` for every target line in the Makefile."""
    declared: dict[str, list[str]] = {}
    for line in _lines():
        if line.startswith(("\t", "#", ".")):
            continue
        match = re.match(r"^([A-Za-z0-9_.-]+):(.*)$", line)
        if match:
            declared[match.group(1)] = match.group(2).split()
    return declared


def _phony_targets() -> set[str]:
    names: set[str] = set()
    for line in _lines():
        if line.startswith(".PHONY:"):
            names.update(line.split(":", 1)[1].split())
    return names


def _variable(name: str) -> str:
    """Return the value assigned to a make variable, joined across its lines."""
    lines = _lines()
    for index, line in enumerate(lines):
        match = re.match(rf"^{name}\s*[:?+]=(.*)$", line)
        if match is None:
            continue
        parts = [match.group(1)]
        while parts and parts[-1].rstrip().endswith("\\"):
            parts[-1] = parts[-1].rstrip()[:-1]
            index += 1
            if index >= len(lines):
                break
            parts.append(lines[index])
        return " ".join(part.strip() for part in parts)
    raise AssertionError(f"the Makefile does not define {name}")


def _recipe(target: str) -> str:
    recipes = _recipes()
    assert target in recipes, f"the Makefile has no recipe for {target}: {sorted(recipes)}"
    return "\n".join(recipes[target])


def _base_env() -> dict[str, str]:
    env = dict(os.environ)
    env.pop("PYTHONPATH", None)
    return env


def _require_make() -> None:
    probe = subprocess.run(["make", "--version"], cwd=ROOT, capture_output=True, text=True)
    if probe.returncode != 0:
        pytest.skip("make is not available")


def _dry_run(target: str) -> str:
    _require_make()
    proc = subprocess.run(
        ["make", "-n", target], cwd=ROOT, capture_output=True, text=True, env=_base_env()
    )
    assert proc.returncode == 0, f"make -n {target} failed: {proc.stdout}\n{proc.stderr}"
    return proc.stdout


def _run_make(*args: str) -> subprocess.CompletedProcess[str]:
    _require_make()
    return subprocess.run(
        ["make", *args], cwd=ROOT, capture_output=True, text=True, env=_base_env()
    )


def _invocation_position(output: str, target: str) -> int:
    """Position of the line that invokes ``make <target>``, or -1 when absent."""
    pattern = rf"(?:^|\n)[ \t]*\S*make\S*\s+{re.escape(target)}[ \t]*$"
    match = re.search(pattern, output, re.M | re.IGNORECASE)
    return -1 if match is None else match.start()


def test_test_c_target_is_declared_and_phony():
    declared = _declared_targets()
    assert "test-c" in declared, f"the Makefile has no test-c target: {sorted(declared)}"
    assert declared["test-c"] == [], declared["test-c"]
    assert "test-c" in _phony_targets(), sorted(_phony_targets())


def test_test_prerequisites_are_lint_and_vectors_check_only():
    prereqs = _declared_targets()["test"]
    assert prereqs == ["lint", "vectors-check"], prereqs


def test_test_c_is_a_recipe_line_of_test_not_a_prerequisite():
    recipe = _recipe("test")
    assert "-m pytest -q tests" in recipe, recipe
    assert _invocation_position(recipe, "test-c") >= 0, recipe
    assert recipe.index("-m pytest -q tests") < _invocation_position(recipe, "test-c"), recipe
    assert "test-c" not in _declared_targets()["test"], "test-c must not be a prerequisite"


def test_dry_run_runs_lint_vectors_pytest_then_test_c():
    output = _dry_run("test")
    steps = {
        "lint": output.find("-m ruff check"),
        "vectors-check": output.find("--check"),
        "pytest": output.find("-m pytest -q tests"),
        "test-c": _invocation_position(output, "test-c"),
    }
    for name, position in steps.items():
        assert position >= 0, f"make -n test does not run the {name} step:\n{output}"
    assert (
        steps["lint"] < steps["vectors-check"] < steps["pytest"] < steps["test-c"]
    ), (steps, output)


def test_test_c_subtree_of_the_gate_is_network_free():
    lines = [_unquoted(line) for line in _dry_run("test-c").splitlines()]
    offenders = [token for token in NETWORK_TOKENS for line in lines if token in line]
    assert not offenders, f"make test-c would touch the network via {offenders}"


def test_compiler_defaults_to_cc_and_is_overridable():
    assert re.search(r"^CC\s*\?=\s*\S+", _makefile_text(), re.M), "CC must be a ?= variable"
    assert "gcc" in _variable("CC"), _variable("CC")
    run = _run_make("test-c", "CC=/nonexistent/cc")
    assert run.returncode != 0, f"make honoured no CC override: {run.stdout}\n{run.stderr}"


def test_harness_is_built_with_the_library_own_flags():
    flags = _variable("HOST_CFLAGS").split()
    for flag in REQUIRED_CFLAGS:
        assert flag in flags, f"{flag} missing from HOST_CFLAGS: {flags}"
    for flag in FORBIDDEN_CFLAGS:
        assert flag not in flags, f"{flag} is not a flag the vector bands allow: {flags}"
    assert "-lm" in _recipe("test-c"), "the harness needs libm for the host build"


def test_test_c_recipe_stays_a_host_build():
    recipe = _recipe("test-c")
    offenders = [token for token in CONSOLE_TOKENS if token in recipe]
    assert not offenders, f"console link inputs in the host gate: {offenders}"


def test_test_c_compiles_every_sky_unit_and_the_harness_under_build():
    units = sorted(f"src/sky/{path.name}" for path in (ROOT / "src" / "sky").glob("*.c"))
    assert units, "src/sky/ has no translation units to compile"
    sources = _variable("C_HARNESS_SOURCES")
    expanded = sources.replace("$(SKY_SRCS)", _variable("SKY_SRCS"))
    for unit in units:
        assert unit in expanded, f"{unit} is not built by the C harness: {expanded}"
    assert "tests/c/main.c" in expanded, expanded
    build_dir = _variable("C_BUILD_DIR")
    assert build_dir.startswith("build"), f"C output must live under build/: {build_dir}"
    recipe = _recipe("test-c")
    assert "$(C_BUILD_DIR)" in recipe, recipe
    assert "$(C_HARNESS_SOURCES)" in recipe, recipe
    assert re.search(r"\$\(CC\)[^\n]*\s-c\b", recipe), recipe


def test_cc_probe_compiles_a_trivial_c_file_before_anything_else():
    probe = _variable("CC_PROBE")
    assert re.search(r"\$\(CC\)[^\n]*\s-c\b", probe), f"CC_PROBE compiles no probe file: {probe}"
    assert "$(C_BUILD_DIR)" in probe, f"CC_PROBE must keep its probe under build/: {probe}"
    assert "exit 2" in probe, probe
    recipe = _recipe("test-c")
    assert "$(CC_PROBE)" in recipe, recipe
    assert recipe.index("$(CC_PROBE)") < recipe.index("$(C_BUILD_DIR)"), recipe


def test_cc_probe_failure_names_the_compiler_and_how_to_point_at_one():
    probe = _variable("CC_PROBE")
    assert "$(CC)" in probe, probe
    assert "make test-c CC=/path/to/cc" in probe, probe


@pytest.mark.parametrize("bogus", BOGUS_COMPILERS)
def test_test_c_fails_loudly_when_cc_is_not_a_compiler(bogus):
    run = _run_make("test-c", f"CC={bogus}")
    output = f"stdout:\n{run.stdout}\nstderr:\n{run.stderr}"
    assert run.returncode != 0, f"make test-c CC={bogus} passed without a compiler: {output}"
    assert bogus in run.stderr, f"the unusable compiler is not named: {output}"
    assert "CC=/path/to/cc" in run.stderr, f"no hint on pointing at a compiler: {output}"
    assert "Traceback" not in run.stderr, run.stderr


def test_clean_stays_out_of_the_c_gate_inputs_and_the_committed_data():
    recipe = _recipe("clean")
    for forbidden in ("tests", "VECTOR_DIR", "data"):
        assert forbidden not in recipe, f"make clean touches {forbidden}: {recipe}"
