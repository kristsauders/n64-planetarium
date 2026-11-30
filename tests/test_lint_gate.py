"""Checks for the ruff configuration and the `make lint` gate.

The gate has two contracts, both checked here:

* ``python3 -m ruff check src tools tests`` exits 0 against the committed
  sources, with the line length and rule selection taken from ``pyproject.toml``.
* ``make lint`` fails with an explanatory message when the interpreter cannot
  import ruff, instead of reporting success without having linted anything.
"""

import inspect
import os
import re
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
CONFIG = ROOT / "pyproject.toml"
MAKEFILE = ROOT / "Makefile"
LINT_PATHS = ("src", "tools", "tests")

if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))


def _base_env():
    """Environment for subprocess gates, with PYTHONPATH removed.

    The shadowing tests below set PYTHONPATH themselves, and a value inherited
    from whoever invoked pytest would change which ruff gets imported.
    """
    env = dict(os.environ)
    env.pop("PYTHONPATH", None)
    return env


def _ruff_importable():
    probe = subprocess.run(
        [sys.executable, "-c", "import ruff"], cwd=ROOT, capture_output=True, text=True
    )
    return probe.returncode == 0


def _require_make():
    probe = subprocess.run(
        ["make", "--version"], cwd=ROOT, capture_output=True, text=True
    )
    if probe.returncode != 0:
        pytest.skip("make is not available")


def _shadow_ruff(tmp_path):
    """Return a PYTHONPATH entry that makes ``import ruff`` fail in a subprocess."""
    (tmp_path / "ruff.py").write_text('raise ImportError("simulated: ruff is not installed")\n')
    return str(tmp_path)


def _config():
    with CONFIG.open("rb") as handle:
        return tomllib.load(handle)


def _unquoted(line):
    """Blank out shell string literals so message text is not read as code."""
    return re.sub(r'"(?:[^"\\]|\\.)*"', '""', line)


def test_ruff_config_file_is_present():
    assert CONFIG.is_file(), "pyproject.toml with the ruff configuration is missing"


def test_ruff_config_sets_line_length_and_rules():
    tool_ruff = _config()["tool"]["ruff"]
    assert 90 <= tool_ruff["line-length"] <= 110, tool_ruff["line-length"]
    select = tool_ruff["lint"]["select"]
    assert isinstance(select, list) and select, "the ruff rule selection is empty"
    for code in ("E", "F", "I", "UP", "B"):
        assert code in select, f"expected {code} in the ruff rule selection"


def test_ruff_config_targets_this_repos_source_dirs():
    src = _config()["tool"]["ruff"]["src"]
    assert sorted(src) == sorted(LINT_PATHS), src


def test_makefile_lints_through_the_python_module():
    text = MAKEFILE.read_text()
    assert "-m ruff check" in text, "make lint must invoke python -m ruff"
    assert "import ruff" in text, "make lint must probe that the ruff module imports"
    # No recipe may call a bare `ruff` console script: every ruff invocation in
    # a recipe has to be a `-m ruff` on the configured interpreter. Message
    # strings are blanked out first so that prose about ruff is not code.
    recipes = [line for line in text.splitlines() if line.startswith("\t")]
    offenders = [
        line for line in recipes if re.search(r"(?<!-m )\bruff\b", _unquoted(line))
    ]
    assert not offenders, f"bare ruff script usage in the Makefile: {offenders}"


@pytest.mark.skipif(not _ruff_importable(), reason="the ruff module is not installed")
def test_ruff_over_src_tools_tests_reports_no_violations():
    proc = subprocess.run(
        [sys.executable, "-m", "ruff", "check", *LINT_PATHS],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, f"stdout:\n{proc.stdout}\nstderr:\n{proc.stderr}"


def test_make_lint_passes_on_the_committed_sources():
    _require_make()
    if not _ruff_importable():
        pytest.skip("the ruff module is not installed")
    proc = subprocess.run(
        ["make", "lint"], cwd=ROOT, capture_output=True, text=True, env=_base_env()
    )
    assert proc.returncode == 0, f"stdout:\n{proc.stdout}\nstderr:\n{proc.stderr}"
    assert "All checks passed" in proc.stdout


def test_make_lint_fails_loudly_when_ruff_cannot_be_imported(tmp_path):
    _require_make()
    env = _base_env()
    env["PYTHONPATH"] = _shadow_ruff(tmp_path)
    proc = subprocess.run(
        ["make", "lint"], cwd=ROOT, capture_output=True, text=True, env=env
    )
    output = f"stdout:\n{proc.stdout}\nstderr:\n{proc.stderr}"
    assert proc.returncode != 0, f"make lint passed without ruff: {output}"
    assert "ruff" in proc.stderr, f"no explanation on stderr: {output}"
    assert "import" in proc.stderr.lower(), f"the import failure is not named: {output}"
    assert "All checks passed" not in output, f"vacuous lint success: {output}"


def test_make_lint_stops_before_invoking_ruff_when_ruff_is_missing(tmp_path):
    _require_make()
    env = _base_env()
    env["PYTHONPATH"] = _shadow_ruff(tmp_path)
    proc = subprocess.run(
        ["make", "lint"], cwd=ROOT, capture_output=True, text=True, env=env
    )
    assert proc.returncode != 0
    # The probe aborts the recipe: ruff is never started, so no ruff run is
    # echoed and no stub traceback appears.
    assert "ruff check" not in proc.stdout, proc.stdout
    assert "Traceback" not in proc.stderr, proc.stderr


def _recipe_of(target):
    """Return the recipe lines of a Makefile target, or None if it has none."""
    lines = MAKEFILE.read_text().splitlines()
    recipe = []
    inside = False
    for line in lines:
        if not line.startswith("\t"):
            inside = line.strip().startswith(f"{target}:")
            continue
        if inside:
            recipe.append(line)
    return recipe or None


def test_makefile_declares_a_typecheck_gate():
    recipe = _recipe_of("typecheck")
    assert recipe is not None, "the Makefile has no typecheck target"
    body = "\n".join(recipe)
    assert "-m compileall" in body, "typecheck must compile every Python file"
    assert "-m ruff check --select ANN" in body, "typecheck must gate on annotations"
    assert "$(RUFF_PROBE)" in body, "typecheck must share the missing-ruff guard"


def test_make_lint_and_typecheck_share_the_missing_checker_guard():
    lint_recipe = _recipe_of("lint-python")
    typecheck_recipe = _recipe_of("typecheck")
    assert lint_recipe is not None and typecheck_recipe is not None
    assert "$(RUFF_PROBE)" in "\n".join(lint_recipe)
    assert "$(RUFF_PROBE)" in "\n".join(typecheck_recipe)
    probe = MAKEFILE.read_text()
    assert "cannot import the ruff module" in probe, "the guard has no explanatory message"


def test_make_typecheck_passes_on_the_committed_sources():
    _require_make()
    if not _ruff_importable():
        pytest.skip("the ruff module is not installed")
    proc = subprocess.run(
        ["make", "typecheck"], cwd=ROOT, capture_output=True, text=True, env=_base_env()
    )
    assert proc.returncode == 0, f"stdout:\n{proc.stdout}\nstderr:\n{proc.stderr}"
    assert "All checks passed" in proc.stdout


def test_make_typecheck_fails_loudly_when_ruff_cannot_be_imported(tmp_path):
    _require_make()
    env = _base_env()
    env["PYTHONPATH"] = _shadow_ruff(tmp_path)
    proc = subprocess.run(
        ["make", "typecheck"], cwd=ROOT, capture_output=True, text=True, env=env
    )
    output = f"stdout:\n{proc.stdout}\nstderr:\n{proc.stderr}"
    assert proc.returncode != 0, f"make typecheck passed without ruff: {output}"
    assert "ruff" in proc.stderr, f"no explanation on stderr: {output}"
    assert "All checks passed" not in output, f"vacuous typecheck success: {output}"


def test_annotation_gate_rejects_an_unannotated_api(tmp_path):
    if not _ruff_importable():
        pytest.skip("the ruff module is not installed")
    (tmp_path / "unannotated.py").write_text("def add(a, b):\n    return a + b\n")
    proc = subprocess.run(
        [sys.executable, "-m", "ruff", "check", "--select", "ANN", str(tmp_path)],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert proc.returncode != 0, f"the annotation gate accepted an unannotated API: {proc.stdout}"
    assert "ANN001" in proc.stdout and "ANN201" in proc.stdout, proc.stdout


def test_compile_gate_rejects_a_file_that_does_not_compile(tmp_path):
    (tmp_path / "broken.py").write_text("def broken(:\n    pass\n")
    proc = subprocess.run(
        [sys.executable, "-m", "compileall", "-q", str(tmp_path)],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert proc.returncode != 0, f"compileall accepted a broken file: {proc.stdout}"


def test_src_api_is_fully_annotated():
    import skymodel

    for name in skymodel.precision.__all__:
        func = getattr(skymodel.precision, name)
        if not callable(func):
            continue
        signature = inspect.signature(func)
        missing = [
            parameter.name
            for parameter in signature.parameters.values()
            if parameter.annotation is inspect.Parameter.empty
        ]
        assert not missing, f"skymodel.precision.{name} has unannotated parameters: {missing}"
        assert signature.return_annotation is not inspect.Parameter.empty, (
            f"skymodel.precision.{name} has no return annotation"
        )
