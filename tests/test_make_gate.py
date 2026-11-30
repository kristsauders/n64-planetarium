"""Checks for the top-level Makefile gate chain.

The Makefile has a frozen set of gate targets -- ``lint``, ``vectors``,
``vectors-check``, ``test``, ``clean`` -- because the console (C) side of the
build only appends a ``test-c`` target to ``test``. These tests pin:

* the targets exist and are ``.PHONY``;
* ``test`` runs lint, then the vector check, then pytest, in that order;
* the vector targets drive ``tools/generate_vectors.py``, with ``--check`` only
  on the checking one, and fail loudly if that generator is missing;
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
GATE_TARGETS = ("lint", "vectors", "vectors-check", "test", "clean")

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


@pytest.mark.parametrize("target", GATE_TARGETS)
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
    for target in GATE_TARGETS:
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
