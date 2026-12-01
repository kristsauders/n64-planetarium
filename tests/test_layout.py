"""Checks for the repository layout, the package version and .gitignore."""

import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"

if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

REQUIRED_DIRS = (
    "tools",
    "src/skymodel",
    "src/sky",
    "tests",
    "tests/c",
    "tests/vectors",
    "docs",
)


def _git_check_ignore(path):
    return subprocess.run(
        ["git", "check-ignore", "-q", str(path)],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )


def _require_git():
    probe = subprocess.run(
        ["git", "--version"], cwd=ROOT, capture_output=True, text=True
    )
    if probe.returncode != 0:
        pytest.skip("git is not available")


@pytest.mark.parametrize("rel", REQUIRED_DIRS)
def test_required_directory_exists(rel):
    assert (ROOT / rel).is_dir(), f"missing directory: {rel}"


def test_package_exposes_version():
    import skymodel

    assert isinstance(skymodel.__version__, str)
    assert skymodel.__version__.strip() == skymodel.__version__
    assert skymodel.__version__


def test_package_file_is_the_only_module_so_far():
    import skymodel

    assert Path(skymodel.__file__).parent == SRC / "skymodel"


def test_missing_submodule_raises_attribute_error():
    import skymodel

    with pytest.raises(AttributeError):
        # The bare attribute access is the thing under test: it must go through
        # the package's module __getattr__ and raise, not resolve to None.
        skymodel.not_a_real_model_module  # noqa: B018
    with pytest.raises(ImportError):
        from skymodel import not_a_real_model_module  # noqa: F401


def test_build_and_bytecode_artifacts_stay_ignored():
    _require_git()
    ignored = (
        ROOT / "build" / "planetarium.z64",
        ROOT / "planetarium.v64",
        ROOT / "planetarium.n64",
        ROOT / "planetarium.dfs",
        ROOT / "planetarium.elf",
        ROOT / "src" / "skymodel" / "__pycache__" / "timeutils.pyc",
        ROOT / "src" / "skymodel" / "timeutils.pyc",
        ROOT / ".pytest_cache" / "v" / "cache",
        ROOT / ".venv" / "bin" / "python",
        ROOT / "build" / "main.o",
        ROOT / "build" / "main.d",
    )
    for path in ignored:
        proc = _git_check_ignore(path)
        assert proc.returncode == 0, f"should be ignored: {path.relative_to(ROOT)}"


@pytest.mark.parametrize(
    "pattern",
    (
        "build/",
        "*.z64",
        "*.v64",
        "*.n64",
        "*.dfs",
        "*.elf",
        "__pycache__/",
        "*.pyc",
        ".pytest_cache/",
        ".ruff_cache/",
        ".venv/",
        "*.o",
        "*.d",
    ),
)
def test_gitignore_keeps_required_patterns(pattern):
    lines = (ROOT / ".gitignore").read_text().splitlines()
    assert pattern in lines, f".gitignore no longer ignores {pattern}"


def test_reference_vectors_are_not_ignored():
    _require_git()
    vectors = (
        ROOT / "tests" / "vectors" / "model_outputs.json",
        ROOT / "tests" / "vectors" / "planets.json",
    )
    for path in vectors:
        proc = _git_check_ignore(path)
        assert proc.returncode == 1, f"must stay tracked: {path.relative_to(ROOT)}"


def test_vectors_directory_is_tracked_by_git():
    _require_git()
    tracked = subprocess.run(
        ["git", "ls-files", "tests/vectors"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert tracked.returncode == 0
    assert tracked.stdout.split(), "tests/vectors has no tracked files"
