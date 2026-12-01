"""Checks for the cross half of the Makefile gate: ``make cross``.

``test_make_gate.py`` pins the frozen Python gates and ``test_make_gate_c.py``
pins the host C half.  This file pins the console half, which is a gate of its
own rather than a step of ``make test``:

* ``cross`` is a target and is ``.PHONY``, has no prerequisites, and nothing in
  ``test`` reaches it, so the host gates stay runnable with no cross compiler;
* the compiler and the symbol checker default to the installed toolchain and are
  overridable (``N64_INST``, ``CROSS_CC``, ``CROSS_NM``);
* the compile flags are exactly the ``n64.mk`` CPU/ABI flags plus the library's
  own C flags -- one optimization flag, and none of the flags ``n64.mk`` adds on
  top (fast math, gnu17, the ktls.h prefix);
* the link is done by the compiler driver with ``-lm`` and ``--no-undefined``,
  and no ROM link input (``-ldragon``, ``-ldragonsys``, ``n64.ld``) appears;
* every ``src/sky/`` unit and the generated stub are compiled, the stub calls one
  entry point per area, and the linked ELF is checked for undefined symbols.

``make test`` is never invoked here: that would start a pytest run inside the
pytest run that asked for it.
"""

import os
import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
MAKEFILE = ROOT / "Makefile"
STUB_SOURCE = ROOT / "build" / "mips_stub.c"

# The three CPU/ABI flags taken from n64.mk:80, and the library's own C flags.
ABI_FLAGS = ("-march=vr4300", "-mtune=vr4300", "-mabi=o64")
LIBRARY_CFLAGS = ("-std=c99", "-Wall", "-Wextra", "-Werror", "-O2")

# Fast math and gnu17 move or reinterpret exactly the trig the committed vectors
# pin; a second -O level or the libdragon header prefix is not what this gate
# compiles the library with.
FORBIDDEN_TOKENS = ("-ffast-math", "-Ofast", "-O0", "-O1", "-O3", "-std=gnu17", "ktls.h")

# ROM link inputs: this gate links the library on its own, before any ROM target
# exists, so none of them may appear in its link line.
ROM_LINK_TOKENS = ("-ldragon", "-ldragonsys", "n64.ld", "n64.mk", "-T")

# One entry point per area of the library; the stub main must call each one.
AREA_ENTRY_POINTS = {
    "time": "sky_time_build",
    "coords": "sky_altaz_from_equatorial",
    "observer": "sky_observer_horizon_basis",
    "sun": "sky_sun_apparent_position",
    "moon": "sky_moon_geocentric_position",
    "planets": "sky_planet_geocentric_radec",
    "twilight": "sky_twilight_class",
}

BOGUS_TOOLCHAINS = ("/nonexistent-toolchain", "/tmp")


def _makefile_text() -> str:
    return MAKEFILE.read_text()


def _unquoted(line: str) -> str:
    """Blank out shell and make string literals so prose is not read as code."""
    return re.sub(r'"(?:[^"\\]|\\.)*"', '""', line)


def _lines() -> list[str]:
    return _makefile_text().splitlines()


def _declared_targets() -> dict[str, list[str]]:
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
        value = " ".join(part.strip() for part in parts)
        if name == "CROSS_FLAGS":
            value = value.replace("$(CROSS_ABI_FLAGS)", _variable("CROSS_ABI_FLAGS"))
        return value
    raise AssertionError(f"the Makefile does not define {name}")


def _recipes() -> dict[str, list[str]]:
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


def _expanded_path(variable: str) -> str:
    """Expand a make path variable against the variables the Makefile defines it from."""
    value = _variable(variable)
    for name in ("N64_INST", "CROSS_BUILD_DIR"):
        value = value.replace(f"$({name})", _variable(name))
    return value


@pytest.fixture(scope="module")
def cross_run() -> subprocess.CompletedProcess[str]:
    """One real ``make cross``, shared by the tests that need its outputs."""
    _require_make()
    run = _run_make("cross")
    if run.returncode != 0 and "cross compiler" in run.stderr:
        pytest.skip(f"no MIPS cross compiler here, so make cross built nothing: {run.stderr}")
    return run


def test_cross_target_is_declared_phony_and_has_no_prerequisites():
    declared = _declared_targets()
    assert "cross" in declared, f"the Makefile has no cross target: {sorted(declared)}"
    assert declared["cross"] == [], declared["cross"]
    assert "cross" in _phony_targets(), sorted(_phony_targets())


def test_the_host_gate_chain_never_reaches_the_cross_toolchain():
    assert _declared_targets()["test"] == ["lint", "vectors-check"]
    assert not re.search(r"make\S*\s+cross\b", _recipe("test")), _recipe("test")
    assert not re.search(r"make\S*\s+cross\b", _dry_run("test")), "make -n test invokes cross"
    assert "-march=vr4300" not in _dry_run("test"), "make test compiles for the console"


def test_compiler_and_symbol_checker_default_to_the_toolchain_and_are_overridable():
    text = _makefile_text()
    assert re.search(r"^N64_INST\s*\?=\s*\S+", text, re.M), "N64_INST must be a ?= variable"
    assert re.search(r"^CROSS_CC\s*\?=\s*\$\(N64_INST\)/bin/\S+", text, re.M), _variable("CROSS_CC")
    assert re.search(r"^CROSS_NM\s*\?=\s*\$\(N64_INST\)/bin/\S+", text, re.M), _variable("CROSS_NM")
    assert "mips64-elf-gcc" in _expanded_path("CROSS_CC"), _expanded_path("CROSS_CC")
    assert "mips64-elf-nm" in _expanded_path("CROSS_NM"), _expanded_path("CROSS_NM")


def test_cross_flags_are_the_cpu_abi_flags_plus_the_library_own_c_flags():
    flags = _variable("CROSS_FLAGS").split()
    for flag in ABI_FLAGS + LIBRARY_CFLAGS:
        assert flag in flags, f"{flag} missing from CROSS_FLAGS: {flags}"
    for token in FORBIDDEN_TOKENS:
        assert token not in flags, f"{token} is not a flag this gate compiles with: {flags}"


def test_dry_run_carries_exactly_one_optimization_flag_and_it_is_two():
    output = _dry_run("cross")
    levels = re.findall(r"(?<![\w.])-O\S*", output)
    assert levels == ["-O2"], f"expected exactly one -O2, found {levels} in:\n{output}"


def test_dry_run_is_free_of_every_flag_n64_mk_adds_on_top():
    output = _dry_run("cross")
    offenders = [token for token in FORBIDDEN_TOKENS if token in output]
    assert not offenders, f"n64.mk extras in make cross: {offenders}\n{output}"


def test_link_line_uses_the_driver_with_lm_and_no_undefined_and_no_rom_inputs():
    link_lines = [line for line in _dry_run("cross").splitlines() if "mips_stub.elf" in line]
    assert link_lines, "make -n cross links no ELF"
    link = " ".join(link_lines)
    assert "mips64-elf-gcc" in link, f"the link is not done by the compiler driver: {link}"
    separate_linker = re.search(r"mips64-elf-ld\b|\sld\s", link)
    assert separate_linker is None, f"a separate linker is invoked: {link}"
    assert "-lm" in link, link
    assert "--no-undefined" in link, link
    offenders = [token for token in ROM_LINK_TOKENS if token in link]
    assert not offenders, f"ROM link inputs in the cross link line: {offenders}\n{link}"


def test_every_sky_unit_and_the_stub_are_compiled_into_the_build_directory():
    units = sorted(f"src/sky/{path.name}" for path in (ROOT / "src" / "sky").glob("*.c"))
    assert units, "src/sky/ has no translation units to compile"
    sources = _variable("CROSS_SOURCES")
    sources = sources.replace("$(SKY_SRCS)", _variable("SKY_SRCS"))
    sources = sources.replace("$(CROSS_STUB_SOURCE)", _variable("CROSS_STUB_SOURCE"))
    for unit in units:
        assert unit in sources, f"{unit} is not compiled by make cross: {sources}"
    assert "build/mips_stub.c" in sources, sources
    build_dir = _variable("CROSS_BUILD_DIR")
    assert build_dir.startswith("build"), f"cross output must live under build/: {build_dir}"
    recipe = _recipe("cross")
    assert re.search(r"\$\(CROSS_CC\)[^\n]*\s-c\b", recipe), recipe
    assert "$(CROSS_SOURCES)" in recipe and "$(CROSS_BUILD_DIR)" in recipe, recipe


def test_recipe_checks_the_linked_elf_for_undefined_symbols():
    recipe = _recipe("cross")
    assert "$(CROSS_NM) -u" in recipe, recipe
    assert "exit 2" in recipe, recipe
    assert "$(CROSS_PROBE)" in recipe, recipe
    assert recipe.index("$(CROSS_PROBE)") < recipe.index("$(CROSS_BUILD_DIR)"), recipe


def test_probe_guard_names_the_compiler_it_expected_and_how_to_point_at_one():
    probe = _variable("CROSS_PROBE")
    assert "$(CROSS_CC)" in probe, probe
    assert "exit 2" in probe, probe
    assert "N64_INST=/path/to/libdragon" in probe, probe


@pytest.mark.parametrize("bogus", BOGUS_TOOLCHAINS)
def test_cross_fails_loudly_when_the_cross_compiler_is_missing(bogus):
    run = _run_make("cross", f"N64_INST={bogus}")
    output = f"stdout:\n{run.stdout}\nstderr:\n{run.stderr}"
    expected = f"{bogus}/bin/mips64-elf-gcc"
    assert run.returncode != 0, f"make cross N64_INST={bogus} passed without a compiler: {output}"
    assert expected in run.stderr, f"the missing compiler is not named by path: {output}"
    assert "N64_INST=/path/to/libdragon" in run.stderr, "no hint on pointing at a toolchain"
    assert "Traceback" not in run.stderr, run.stderr


def test_cross_run_prints_no_compiler_diagnostics(cross_run):
    output = f"{cross_run.stdout}\n{cross_run.stderr}"
    assert cross_run.returncode == 0, output
    assert re.search(r"\b(?:warning|error|fatal)[^\n]*:", output) is None, output


def test_cross_run_writes_a_stub_that_calls_one_entry_point_per_area(cross_run):
    assert STUB_SOURCE.is_file(), f"make cross wrote no {STUB_SOURCE}"
    stub = STUB_SOURCE.read_text()
    for area, entry_point in AREA_ENTRY_POINTS.items():
        called = re.search(rf"\b{entry_point}\s*\(", stub)
        assert called, f"the stub calls no {area} entry point: {stub}"


def test_linked_elf_has_no_undefined_symbol(cross_run):
    elf = ROOT / _expanded_path("CROSS_ELF")
    assert elf.is_file(), f"make cross produced no ELF at {elf}"
    nm = _expanded_path("CROSS_NM")
    probe = subprocess.run([nm, "-u", str(elf)], cwd=ROOT, capture_output=True, text=True)
    assert probe.returncode == 0, f"{nm} -u {elf} failed: {probe.stderr}"
    assert probe.stdout.strip() == "", f"undefined symbols in the linked ELF: {probe.stdout}"


def test_linked_elf_actually_pulls_in_the_math_library(cross_run):
    """The stub keeps its arguments volatile so libm is linked, not folded away."""
    elf = ROOT / _expanded_path("CROSS_ELF")
    nm = _expanded_path("CROSS_NM")
    probe = subprocess.run([nm, str(elf)], cwd=ROOT, capture_output=True, text=True)
    assert probe.returncode == 0, probe.stderr
    defined = {
        parts[-1]
        for line in probe.stdout.splitlines()
        if len(parts := line.split()) == 3 and parts[1] == "T"
    }
    math_symbols = {"sinf", "cosf", "atan2f", "asinf", "sqrtf"} & defined
    assert math_symbols, f"no libm symbol is linked into {elf}:\n{probe.stdout}"
    for area, entry_point in AREA_ENTRY_POINTS.items():
        assert entry_point in defined, f"the {area} entry point is not linked into {elf}"
