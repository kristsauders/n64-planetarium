"""Checks for README.md: commands, layout map, accuracy link, documented omissions.

The README is the entry point later tickets (the C port in particular) read, so the
three things it promises are asserted here rather than eyeballed: every `make` target
it names exists in the Makefile and every target the Makefile has is named, every
module under `src/skymodel/` appears in the layout table, and every number in its
Accuracy summary is a number docs/ACCURACY.md records as measured.
"""

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
README_PATH = ROOT / "README.md"
MAKEFILE_PATH = ROOT / "Makefile"
ACCURACY_PATH = ROOT / "docs" / "ACCURACY.md"

MAKE_TARGET_RE = re.compile(r"^([A-Za-z][A-Za-z0-9_-]*):", re.MULTILINE)
README_MAKE_REF_RE = re.compile(r"`make ([a-z][a-z0-9-]*)`")
PYTEST_REF_RE = re.compile(r"python3 -m pytest -q (tests/[A-Za-z0-9_/]+\.py)(?:::(\w+))?")
TOL_NAME_RE = re.compile(r"\bTOL_[A-Z_]+[A-Z]\b")
NUMBER_RE = re.compile(r"\d+\.\d+")

MODEL_MODULES = sorted(p.name for p in (ROOT / "src" / "skymodel").glob("*.py"))

REQUIRED_PATHS = (
    "conftest.py",
    "tools/generate_vectors.py",
    "tests/",
    "tests/oracle.py",
    "tests/vectors/",
    "data/",
    "docs/PLAN.md",
    "docs/ACCURACY.md",
)

REQUIRED_SECTIONS = ("## Commands", "## Layout", "## Accuracy", "## Ignored effects")

REQUIRED_OMISSIONS = (
    "refraction",
    "nutation",
    "light time",
    "parallax",
    "DUT1 = 0.0",
    "Proper motion",
    "-0.8333",
    "float32",
    "double",
)

REQUIRED_SOURCES = ("Meeus", "Standish", "IAU 2006", "Circular 179", "DE421")


@pytest.fixture(scope="module")
def readme() -> str:
    return README_PATH.read_text(encoding="utf-8")


def _make_targets() -> set[str]:
    return set(MAKE_TARGET_RE.findall(MAKEFILE_PATH.read_text(encoding="utf-8")))


def _section(readme: str, heading: str) -> str:
    start = readme.index(heading)
    rest = readme[start + len(heading) :]
    end = rest.find("\n## ")
    return rest if end < 0 else rest[:end]


def test_readme_documents_every_make_target(readme):
    targets = _make_targets()
    assert targets, "the Makefile exposes no target"
    for target in sorted(targets):
        assert f"make {target}" in readme, f"README does not document: make {target}"


def test_readme_names_no_make_target_that_does_not_exist(readme):
    targets = _make_targets()
    for ref in README_MAKE_REF_RE.findall(readme):
        assert ref in targets, f"README documents a target the Makefile does not have: {ref}"


def test_readme_links_the_plan_and_the_accuracy_doc(readme):
    assert "docs/PLAN.md" in readme
    assert "docs/ACCURACY.md" in readme
    assert "[docs/ACCURACY.md](docs/ACCURACY.md)" in readme


def test_readme_has_the_sections_a_later_ticket_needs(readme):
    for heading in REQUIRED_SECTIONS:
        assert heading in readme, f"README has no {heading!r} section"


def test_readme_maps_every_model_module(readme):
    assert MODEL_MODULES, "src/skymodel has no modules"
    for name in MODEL_MODULES:
        assert f"src/skymodel/{name}" in readme, f"layout table misses src/skymodel/{name}"


def test_readme_maps_the_supporting_directories(readme):
    layout = _section(readme, "## Layout")
    for rel in REQUIRED_PATHS:
        assert rel in layout, f"layout table misses {rel}"


def test_readme_documents_a_single_file_pytest_invocation(readme):
    refs = PYTEST_REF_RE.findall(readme)
    assert refs, "README documents no single-file pytest invocation"
    files = [ref[0] for ref in refs]
    assert any("tests/test_" in f for f in files), files
    for rel, test_name in refs:
        assert (ROOT / rel).is_file(), f"README points at a missing file: {rel}"
        if test_name:
            source = (ROOT / rel).read_text(encoding="utf-8")
            assert f"def {test_name}(" in source, f"{rel} has no {test_name}"


def test_readme_accuracy_summary_quotes_measured_numbers_only(readme):
    measured = ACCURACY_PATH.read_text(encoding="utf-8")
    numbers = NUMBER_RE.findall(_section(readme, "## Accuracy"))
    assert len(numbers) >= 10, numbers
    missing = [n for n in numbers if n not in measured]
    assert not missing, f"numbers not recorded in docs/ACCURACY.md: {missing}"


def test_readme_tolerance_names_exist_in_the_tests(readme):
    sources = "\n".join(
        p.read_text(encoding="utf-8") for p in sorted((ROOT / "tests").glob("*.py"))
    )
    names = set(TOL_NAME_RE.findall(readme))
    assert names, "README quotes no tolerance constant"
    for name in sorted(names):
        assert name in sources, f"{name} is not a constant in any test file"


def test_readme_states_the_ignored_effects(readme):
    omissions = _section(readme, "## Ignored effects")
    for phrase in REQUIRED_OMISSIONS:
        assert phrase in omissions, f"ignored-effects section omits {phrase!r}"


def test_readme_states_the_formula_sources(readme):
    sources = _section(readme, "### Formula sources")
    for phrase in REQUIRED_SOURCES:
        assert phrase in sources, f"formula sources omit {phrase!r}"
