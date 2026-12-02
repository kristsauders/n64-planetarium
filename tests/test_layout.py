"""Checks for the repository layout, the package version and .gitignore."""

import fnmatch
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
    "src/render",
    "rom",
    "tests",
    "tests/c",
    "tests/vectors",
    "docs",
)


def _git_check_ignore(path, no_index=False):
    argv = ["git", "check-ignore", "-q"]
    if no_index:
        argv.append("--no-index")
    argv.append(str(path))
    return subprocess.run(argv, cwd=ROOT, capture_output=True, text=True)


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
        ROOT / "rom" / "build" / "rom.elf",
        ROOT / "rom" / "build" / "rom.dfs",
        ROOT / "rom" / "build" / "rom.z64.tmp",
        ROOT / "rom" / "rom.z64",
        ROOT / "build" / "smoke.png",
        ROOT / "build" / "smoke_crop.png",
        ROOT / "build" / "ares_stdout.log",
    )
    for path in ignored:
        proc = _git_check_ignore(path)
        assert proc.returncode == 0, f"should be ignored: {path.relative_to(ROOT)}"


def test_staged_rom_catalog_is_build_output_not_an_input():
    """``make rom`` stages rom/filesystem/stars.bin with tools/pack_catalog.py and
    ``make clean`` deletes it, so the whole staging directory is .gitignore territory:
    the packed catalog is regenerated from data/bsc5.dat.gz byte for byte, and a ROM
    build from a clean checkout is a clean build.

    The check runs with --no-index on purpose: a copy of stars.bin was committed by an
    earlier step of this ticket, and the index is not what decides whether a *newly
    generated* stars.bin lands in git -- the ignore rule is, and git lets a tracked path
    win over an ignore rule.  What this pins is the rule: an untracked
    rom/filesystem/stars.bin -- the one `make rom` writes on any machine that has just
    run `make clean` -- is ignored, and so is everything else the staging directory
    holds.
    """
    _require_git()
    staged = (
        ROOT / "rom" / "filesystem" / "stars.bin",
        ROOT / "rom" / "filesystem" / "any_generated_asset.bin",
    )
    for path in staged:
        proc = _git_check_ignore(path, no_index=True)
        assert proc.returncode == 0, f"should be ignored: {path.relative_to(ROOT)}"


@pytest.mark.parametrize(
    "pattern",
    (
        "build/",
        "rom/filesystem/",
        "build/smoke.png",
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


def test_gitignore_has_no_blanket_png_rule_that_could_hide_a_committed_fixture():
    """`make smoke` writes build/smoke.png, and the checker gate writes its PNG fixtures
    under build/ too, so screenshots stay out of git through the ``build/`` line and the
    ``build/smoke.png`` line that names the captured picture explicitly.

    No ``*.png`` (or equivalent) rule is ever added for that: a test-vector PNG committed
    under tests/ or tools/ must stay committable, the way tests/vectors/*.json are.  What
    is pinned here is that no rule in .gitignore matches a PNG at any path outside build/,
    and git confirms it for concrete fixture paths.
    """
    lines = [
        line.strip()
        for line in (ROOT / ".gitignore").read_text().splitlines()
        if line.strip() and not line.startswith("#")
    ]
    fixtures = (
        "tests/vectors/known_good.png",
        "tests/fixtures/screenshot_fixture.png",
        "tools/fixture.png",
    )
    swallowed = [
        (fixture, rule)
        for fixture in fixtures
        for rule in lines
        if fnmatch.fnmatch(fixture, rule)
    ]
    assert not swallowed, f".gitignore rules would hide committed PNG fixtures: {swallowed}"

    _require_git()
    for fixture in fixtures:
        proc = _git_check_ignore(ROOT / fixture, no_index=True)
        assert proc.returncode == 1, f"a PNG fixture path is ignored: {fixture}"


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
