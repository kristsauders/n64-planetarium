"""Checks for the top-level Makefile gate chain, observed through make itself.

The Makefile's gate target names are frozen -- ``lint``, ``lint-python``,
``typecheck``, ``vectors``, ``vectors-check``, ``test``, ``test-c``, ``cross``,
``rom``, ``smoke`` and ``clean`` -- because the console (C) side of the build
only appends a ``test-c`` target to ``test``, and the emulator gate ``smoke``
stays out of the host chain so ``make test`` never needs ares.  Every check here
asks make directly -- a dry run, an existence probe, a real gate run, or a
stubbed replay of one of the gate's guards -- instead of reading the Makefile as
text: recipe text proves nothing about what make actually runs, and each
structural check carries a one-line reason why only make can observe it.

This file is the whole make gate's home, folded from the former per-half files.
Beyond the dry-run order and flag checks it holds:

* the failure replays -- a bogus ``CC`` (``/nonexistent/cc`` and ``/bin/cat``),
  a missing cross compiler, a missing vector generator and each of the seven
  smoke tools off ``PATH`` all fail their gate with exit 2 naming the missing
  thing;
* the cross gate's real run -- one shared ``make cross`` feeds the ELF
  inspection (big-endian MIPS o64, ``nm -u`` empty, the float32 trig defined in
  text, one entry point per library area);
* the smoke guards that never boot an emulator -- the RDP guard exits 2 naming
  the Vulkan driver ares needs when the stubbed ares log says it cannot render,
  the reference-comparison verdict replays (whose harness
  tests/test_n64p17_final_acceptance.py imports rather than restates), and the
  four committed references read as 320x240 PNGs from their headers.

Two properties are deliberately not checked here, because make cannot witness
them:

* ``.PHONY`` membership -- no dry run tells a phony target from a stale file
  rule, so the frozen-name pin stops at existence, which the README keeper
  probes for every target the README names;
* the inside of the ``smoke`` recipe -- make executes every recipe line that
  contains ``$(MAKE)`` even under ``-n``, ``-q`` and ``-p``, and smoke's recipe
  is one such line, so a bare ``make -n smoke`` would boot an emulator against
  whatever ROM is on disk.  The smoke dry runs below all carry
  ``SHELL=/bin/true``, which no-ops every recipe line -- the ``$(MAKE)`` ones
  included -- so they print the recipe without booting anything; the smoke
  checks that do execute run the gate itself against stubbed tools, so
  ``make test`` never boots a real emulator.

``test``'s recipe carries a ``$(MAKE)`` line too, so ``make -n test`` does run
the ``test-c`` sub-make -- but the sub-make itself runs under the same ``-n``,
so it only prints its recipe and executes nothing, and the dry run stays
side-effect-free.  The prerequisite check below reads its ``cc_probe`` marker
out of that printed sub-make recipe, and the ordering check asserts the
standalone ``$(MAKE) test-c`` invocation line itself.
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
README = ROOT / "README.md"
DEVELOPING = ROOT / "docs" / "DEVELOPING.md"
MAKEFILE = ROOT / "Makefile"
VECTOR_DIR = ROOT / "tests" / "vectors"
GENERATOR = "tools/generate_vectors.py"

C_GATE_TARGETS = ("test-c", "cross")
GATE_TARGETS = ("lint", "vectors", "vectors-check", "test", *C_GATE_TARGETS, "clean")

# Every gate except cross: cross is the one host gate that legitimately reaches
# the MIPS toolchain, so it is judged by its own compile and link checks instead.
HOST_GATE_TARGETS = ("lint", "vectors", "vectors-check", "test", "test-c", "clean")

# The flags the C gates must compile with: the library's own, with exactly one
# optimization level per command line.  -ffast-math and -Ofast move digits the
# committed vector bands cannot absorb.
REQUIRED_C_FLAGS = ("-std=c99", "-Wall", "-Wextra", "-Werror", "-O2")
REQUIRED_OPTIMIZATION = "-O2"
FORBIDDEN_C_FLAGS = ("-ffast-math", "-Ofast")
OPTIMIZATION_RE = re.compile(r"(?<![\w.])-O\S*")

# The VR4300 CPU and ABI flags the cross gate takes from n64.mk.
ABI_FLAGS = ("-march=vr4300", "-mtune=vr4300", "-mabi=o64")

# What only the ROM link in n64.mk may name, and the tools only the console
# build uses: a host gate that reached them would carry the MIPS toolchain into
# `make test`, which must stay runnable with no toolchain installed.
ROM_LINK_TOKENS = ("-ldragon", "-ldragonsys", "-Tn64.ld")
CONSOLE_BUILD_TOKENS = ("n64.mk", "mips64-elf", "n64tool", "mksprite", "n64sym", "N64_INST")

# The two host harnesses `make test-c` links and runs, in the order it runs them,
# and the one line each of them prints when every check it makes holds.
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

# The backtick-quoted `make <target>` references the README uses to name its
# gates, with or without command-line arguments ("`make smoke LINES=0`" names
# smoke); "`make -C rom`" and "`make -j`" name flags, not targets, and never match.
README_MAKE_REF_RE = re.compile(r"`make ([a-z][a-z0-9-]*)[^`]*`")

# The docs/ entry points README.md must link and that must exist, and the band
# README.md's length may occupy (N64P-19 PRD US-1: about 250 lines, 240-260
# acceptable).  The band is the entry-point ticket's own bound, not a style
# preference: a README that grows past it is the regression this ticket cut.
README_LINKED_DOCS = (
    "docs/DEVELOPING.md",
    "docs/DECISIONS.md",
    "docs/HARDWARE.md",
    "docs/ACCURACY.md",
    "docs/MEASUREMENTS.md",
    "docs/specs/",
)
README_LINE_BAND = (240, 260)

# The root make targets docs/DEVELOPING.md must document faithfully to the
# root Makefile (N64P-19 PRD US-2).
DEVELOPING_TARGETS = (
    "lint",
    "lint-python",
    "typecheck",
    "vectors",
    "vectors-check",
    "test",
    "test-c",
    "cross",
    "rom",
    "smoke",
    "clean",
)

# Number shapes that must not appear in README.md or docs/DEVELOPING.md: the
# PRD's "no volatile numbers" rule -- no frame times, no tick figures, no test
# counts.  The figures' homes are docs/MEASUREMENTS.md, docs/ACCURACY.md and
# docs/specs/; these two documents name mechanisms, never figures.
VOLATILE_NUMBER_RES = (
    re.compile(r"\b\d+(?:\.\d+)?\s*(?:ms|ticks)\b"),
    re.compile(r"\b\d+\s+passed\b"),
)

# The standalone `$(MAKE) test-c` recipe line of `test`.  The CC_PROBE message
# that also contains "make test-c" sits inside a longer line, so it never matches.
TEST_C_INVOCATION_RE = re.compile(r"(?m)^\S*make\S* test-c$")

# A path that is not a compiler at all, and a real program that is not one
# either: the CC_PROBE guard has to catch both, and each must fail the gate.
BOGUS_COMPILERS = ("/nonexistent/cc", "/bin/cat")

# The seven tools the smoke gate's guard probes with command -v; each one gets
# its own "absent" run, because the guard has to name whichever is missing.
SMOKE_TOOLS = ("ares", "Xvfb", "import", "convert", "compare", "xwininfo", "timeout")

SMOKE_TARGET = "smoke"

# The committed scene references the smoke gate compares every capture against:
# exactly these four files, each a 320x240 PNG -- the size the capture chain
# point-resizes to and the checker reads.
REFERENCE_DIR = ROOT / "tests" / "references"
REFERENCE_NAMES = tuple(f"scene{n}.png" for n in range(4))
REFERENCE_SIZE = (320, 240)

# The cross gate's linked ELF, and the symbol checks folded in from the ticket's
# C integration gate: the float32 trig src/sky/ calls, which the linked libm
# must define, and one entry point per area of the library.
CROSS_ELF = ROOT / "build" / "mips" / "mips_stub.elf"
TRIG_SYMBOLS = ("sinf", "cosf", "atan2f", "asinf", "sqrtf")
AREA_SYMBOLS = (
    "sky_time_build",
    "sky_altaz_from_equatorial",
    "sky_observer_horizon_basis",
    "sky_sun_apparent_position",
    "sky_moon_geocentric_position",
    "sky_planet_altaz",
    "sky_twilight_class",
)

# ELF identity of the VR4300 target: EM_MIPS, ELFCLASS32 (the o64 ABI), big endian.
ELF_MAGIC = b"\x7fELF"
EM_MIPS = 8
ELFCLASS32 = 1
ELF_BIG_ENDIAN = 2


def _base_env():
    """Environment for subprocess gates, with PYTHONPATH removed."""
    env = dict(os.environ)
    env.pop("PYTHONPATH", None)
    return env


def _make_env(**extra):
    """Environment for a gate run, with the extra variables set on top."""
    env = _base_env()
    env.update(extra)
    return env


def _require_make():
    probe = subprocess.run(["make", "--version"], cwd=ROOT, capture_output=True, text=True)
    if probe.returncode != 0:
        pytest.skip("make is not available")


def _unquoted(line):
    """Blank out shell and make string literals so prose is not read as code."""
    return re.sub(r'"(?:[^"\\]|\\.)*"', '""', line)


def _dry_run(target):
    proc = subprocess.run(
        ["make", "-n", target], cwd=ROOT, capture_output=True, text=True, env=_base_env()
    )
    assert proc.returncode == 0, f"make -n {target} failed: {proc.stdout}\n{proc.stderr}"
    return proc.stdout


def _run_make(*args, env=None):
    _require_make()
    return subprocess.run(
        ["make", *args], cwd=ROOT, capture_output=True, text=True,
        env=env if env is not None else _base_env(),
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


def _png_size(path: Path) -> tuple[int, int]:
    """(width, height) straight from the PNG IHDR header, in big-endian bytes."""
    data = path.read_bytes()
    assert data.startswith(b"\x89PNG\r\n\x1a\n"), f"{path} is not a PNG file"
    assert data[12:16] == b"IHDR", f"{path} does not open with an IHDR chunk"
    return int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")


def _nm_path() -> str:
    """The cross gate's symbol checker, as the Makefile resolves CROSS_NM."""
    toolchain = os.environ.get("CROSS_NM") or os.environ.get("N64_INST", "/opt/libdragon")
    if not toolchain.endswith("mips64-elf-nm"):
        toolchain = f"{toolchain}/bin/mips64-elf-nm"
    assert Path(toolchain).is_file(), f"{toolchain} does not exist"
    return toolchain


def _makefile_variable(name: str) -> str:
    """The value of a top-level ``NAME := value`` assignment, joins its continuations.

    Only the compare-replay harness reads the Makefile with this: the ceiling the
    replayed verdicts are judged against and the build paths they write to are the
    gate's own configured values, not numbers restated in the test.
    """
    collected: list[str] = []
    collecting = False
    for line in MAKEFILE.read_text(encoding="utf-8").splitlines():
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


def _paragraph_containing(text: str, needle: str) -> str:
    """The blank-line-delimited block of ``text`` that contains ``needle``."""
    for block in re.split(r"\n\s*\n", text):
        if needle in block:
            return block
    raise AssertionError(f"no paragraph of the document mentions {needle!r}")


def test_make_n_test_runs_lint_then_vectors_check_then_pytest_then_test_c():
    # Why only make: the run order of prerequisites and recipe lines exists only in make's dry run.
    output = _dry_run("test")
    positions = {
        "lint": output.find("-m ruff check"),
        "vectors-check": output.find(f"{GENERATOR} --check"),
        "pytest": output.find("-m pytest -q tests"),
    }
    for name, position in positions.items():
        assert position >= 0, f"make -n test does not run the {name} step:\n{output}"
    invocation = TEST_C_INVOCATION_RE.search(output)
    assert invocation is not None, f"make -n test never invokes test-c:\n{output}"
    positions["test-c"] = invocation.start()
    steps = [positions[name] for name in ("lint", "vectors-check", "pytest", "test-c")]
    assert steps == sorted(steps) and len(set(steps)) == 4, (positions, output)


def test_make_n_test_never_makes_test_c_a_prerequisite_or_reaches_another_gate():
    # Why only make: only the dry-run order reveals a prerequisite recipe running first.
    output = _dry_run("test")
    pytest_at = output.find("-m pytest -q tests")
    assert pytest_at >= 0, output
    probe_at = output.find("cc_probe")
    assert probe_at > pytest_at, (
        "test-c's recipe runs before pytest, so test-c is a prerequisite of test:\n" + output
    )
    offenders = [
        token for token in ("mips64-elf", "pack_catalog", "ares", "Xvfb") if token in output
    ]
    assert not offenders, (
        f"make -n test reaches the console build or the emulator via {offenders}:\n{output}"
    )


@pytest.mark.parametrize("target", C_GATE_TARGETS)
def test_c_gates_compile_with_the_library_flags_and_no_fast_math(target):
    # Why only make: the flags make assembles for every compile line exist only in its dry run.
    output = _dry_run(target)
    for flag in REQUIRED_C_FLAGS:
        assert flag in output, f"make {target} does not compile with {flag}:\n{output}"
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


def test_cross_compiles_with_the_vr4300_cpu_and_abi_flags():
    # Why only make: the ABI flags ride on every compile line make assembles for the cross gate.
    output = _dry_run("cross")
    for flag in ABI_FLAGS:
        assert flag in output, f"make cross does not compile with {flag}:\n{output}"


def test_cross_links_the_stub_elf_with_libm_and_no_undefined():
    # Why only make: the link line only exists once make has expanded the recipe.
    output = _dry_run("cross")
    link_lines = [
        line
        for line in output.splitlines()
        if "-o build/mips/mips_stub.elf" in line and not line.lstrip().startswith("echo")
    ]
    assert link_lines, f"make -n cross links no ELF:\n{output}"
    link = " ".join(link_lines)
    assert "mips64-elf-gcc" in link, f"the link is not done by the compiler driver: {link}"
    assert "-lm" in link, f"the cross link does not pull in libm: {link}"
    assert "--no-undefined" in link, f"the cross link tolerates undefined symbols: {link}"
    offenders = [token for token in ROM_LINK_TOKENS if token in output]
    assert not offenders, f"ROM link inputs in the cross dry run: {offenders}\n{output}"


@pytest.mark.parametrize("target", HOST_GATE_TARGETS)
def test_no_host_gate_dry_run_reaches_the_console_build(target):
    # Why only make: only make's dry run shows what each gate reaches, sub-make output included.
    output = _dry_run(target)
    offenders = [token for token in ROM_LINK_TOKENS + CONSOLE_BUILD_TOKENS if token in output]
    assert not offenders, f"make {target} reaches the console build via {offenders}:\n{output}"


def test_vector_dry_runs_write_and_check_with_the_committed_generator():
    # Why only make: only the dry run shows which flags each vector target assembles.
    write = _dry_run("vectors")
    check = _dry_run("vectors-check")
    assert GENERATOR in write, f"make vectors does not run {GENERATOR}:\n{write}"
    assert "--check" not in write, f"make vectors must write the vectors:\n{write}"
    assert GENERATOR in check, f"make vectors-check does not run {GENERATOR}:\n{check}"
    assert "--check" in check, f"make vectors-check must pass --check:\n{check}"


def test_rom_dry_run_never_defines_ndebug():
    # Why only make: whether -DNDEBUG lands shows only in the flags make assembles for the ROM.
    proc = _run_make("-n", "-C", "rom")
    if proc.returncode != 0 and "n64.mk" in proc.stderr and "No such file" in proc.stderr:
        pytest.skip(f"MIPS toolchain absent, so make -n -C rom cannot dry-run: {proc.stderr}")
    assert proc.returncode == 0, f"make -n -C rom failed: {proc.stderr}"
    assert "-DNDEBUG" not in proc.stdout, (
        "the ROM build defines -DNDEBUG, so debug.h turns the stage log off:\n" + proc.stdout
    )


def test_every_target_the_readme_names_exists():
    # Why only make: only make proves a target exists; SHELL=/bin/true no-ops the $(MAKE) lines.
    readme = README.read_text(encoding="utf-8")
    targets = sorted(set(README_MAKE_REF_RE.findall(readme)))
    assert targets, "the README names no make target at all"
    for target in targets:
        proc = _run_make("-n", target, "SHELL=/bin/true")
        assert proc.returncode == 0 and "No rule to make target" not in proc.stderr, (
            f"the README names make {target}, but make has no such rule: {proc.stderr}"
        )
    # The keeper also pins the docs' claims about which targets reach the
    # console build, each against the make dry run that witnesses it (SHELL=/bin/true
    # no-ops every recipe line, so these dry runs boot nothing): the N64P-19 final
    # review (docs/reviews/N64P-19-final-review.md) found three of them wrong.
    smoke_dry = _run_make("-n", "smoke", "SHELL=/bin/true")
    assert smoke_dry.returncode == 0, f"make -n smoke SHELL=/bin/true failed: {smoke_dry.stderr}"
    assert "bin/mkfont" in smoke_dry.stdout, (
        "make smoke no longer stages the panel font with $(N64_INST)'s mkfont; "
        "re-derive the README's toolchain claim from the Makefile"
    )
    assert "-C rom" in smoke_dry.stdout, (
        "make smoke no longer reaches rom/Makefile; re-derive the README's "
        "toolchain claim from the Makefile"
    )
    assert "src/render" not in _dry_run("cross"), (
        "make cross now compiles a src/render/ unit; re-derive the README's "
        "cross claim from the Makefile"
    )
    # The toolchain claim must name every target the Makefile hands the tool
    # to: rom and smoke reach rom/Makefile and stage the panel font with
    # $(N64_INST)/bin/mkfont, and cross compiles the stub with CROSS_CC.
    toolchain_claim = _paragraph_containing(readme, "libdragon toolchain")
    for target in ("rom", "cross", "smoke"):
        assert f"`make {target}`" in toolchain_claim, (
            f"the README's toolchain claim does not name `make {target}`, but the "
            f"Makefile hands the toolchain to {target} too"
        )
    # The same claim in docs/DEVELOPING.md, pinned by the same sentence.
    developing_claim = _paragraph_containing(
        DEVELOPING.read_text(encoding="utf-8"), "N64 toolchain"
    )
    for target in ("rom", "cross", "smoke"):
        assert f"`make {target}`" in developing_claim, (
            f"docs/DEVELOPING.md's toolchain claim does not name `make {target}`, "
            "but the Makefile hands the toolchain to it too"
        )
    # The cross claim must name what cross compiles -- the src/sky/ units and
    # the stub, per the dry run above -- not "the same units" make test-c builds.
    cross_claim = re.search(r"`make cross` is the console-side gate[^.]*\.", readme)
    assert cross_claim is not None, "the README no longer calls make cross the console-side gate"
    assert "src/sky/" in cross_claim.group(0), (
        "the README's cross claim does not say what make cross compiles; its dry "
        "run compiles the src/sky/ units and the stub, no src/render/ unit"
    )
    assert "the same units" not in cross_claim.group(0), (
        "the README says make cross compiles 'the same units' as make test-c, "
        "but the cross dry run names no src/render/ unit"
    )
    # The smoke claim must say the ROM is rebuilt per scene, not that one
    # already-built ROM is booted: the smoke recipe runs $(MAKE) -C rom
    # SMOKE_SCENE=n once per scene, the dry run above shows the line.
    smoke_claim = _paragraph_containing(readme, "SMOKE_SCENES")
    assert "rebuild" in smoke_claim, (
        "the README's smoke claim does not say the ROM is rebuilt per scene, but "
        "the smoke recipe rebuilds it through $(MAKE) -C rom SMOKE_SCENE=n"
    )


def test_readme_stays_a_short_linked_entry_point():
    # Why the document: the entry-point shape -- length, links and the
    # screenshot caption -- exists only in the README itself; no make run
    # witnesses it.  The band and the link list are the N64P-19 PRD US-1
    # acceptance criteria, and the caption rule is the PRD's recorded Decision
    # that the screenshot keeps its link but loses its frame-time figure.
    readme = README.read_text(encoding="utf-8")
    lines = readme.splitlines()
    low, high = README_LINE_BAND
    assert low <= len(lines) <= high, (
        f"README.md is {len(lines)} lines, outside the {low}-{high} line band "
        f"of the entry-point ticket (N64P-19 PRD US-1)"
    )
    for rel in README_LINKED_DOCS:
        assert f"]({rel})" in readme, f"the README does not link {rel}"
        assert (ROOT / rel).exists(), f"the README links {rel}, but {rel} does not exist"
    assert "](docs/screenshot.png)" in readme, (
        "the README no longer links docs/screenshot.png"
    )
    assert (ROOT / "docs" / "screenshot.png").is_file(), (
        "the README links docs/screenshot.png, but the file does not exist"
    )
    image_lines = [line for line in lines if "](docs/screenshot.png)" in line]
    assert len(image_lines) == 1, f"docs/screenshot.png is linked more than once: {image_lines}"
    caption = image_lines[0].split("![", 1)[1].split("](", 1)[0]
    volatile = [
        match.group(0) for pattern in VOLATILE_NUMBER_RES for match in pattern.finditer(caption)
    ]
    assert not volatile, (
        f"the screenshot caption carries a volatile figure {volatile} again; the "
        f"PRD's Decision dropped the '16.7 ms per frame' figure from it"
    )


def test_readme_and_developing_hold_no_volatile_numbers():
    # Why the document: the figures' absence is a property of the two documents
    # only; the gates that own the figures (frame-cost, smoke, oracle) never
    # read them.  N64P-19 PRD performance_constraints: no test counts, no frame
    # times or tick figures in README.md or docs/DEVELOPING.md.
    for path in (README, DEVELOPING):
        text = path.read_text(encoding="utf-8")
        for pattern in VOLATILE_NUMBER_RES:
            hits = [match.group(0) for match in pattern.finditer(text)]
            assert not hits, (
                f"{path.relative_to(ROOT)} carries volatile numbers {hits}; the "
                f"figures live in docs/MEASUREMENTS.md, docs/ACCURACY.md and "
                f"docs/specs/, this document names mechanisms only"
            )


def test_developing_documents_every_root_make_target():
    # Why the document plus make: the coverage claim exists only in the
    # document, and whether each target it names is a real rule is make's to
    # say -- the same keeper the README gets, for docs/DEVELOPING.md.
    developing = DEVELOPING.read_text(encoding="utf-8")
    for target in DEVELOPING_TARGETS:
        assert f"`make {target}`" in developing, (
            f"docs/DEVELOPING.md does not document `make {target}`"
        )
    named = sorted(set(README_MAKE_REF_RE.findall(developing)))
    assert named, "docs/DEVELOPING.md names no make target at all"
    for target in named:
        proc = _run_make("-n", target, "SHELL=/bin/true")
        assert proc.returncode == 0 and "No rule to make target" not in proc.stderr, (
            f"docs/DEVELOPING.md names make {target}, but make has no such rule: "
            f"{proc.stderr}"
        )


def test_developing_states_the_smoke_gate_reach_and_the_no_emulator_rule():
    # Why the document: the two reach rules the PRD requires the guide to state
    # exist only as its prose -- that `make smoke` is the gate any change under
    # rom/ or src/render/ must pass (AGENTS.md's ares bullet), and that `make
    # test` does not boot the emulator (docs/specs/N64P-18-prd.yaml's Decision).
    developing = DEVELOPING.read_text(encoding="utf-8")
    # Prose wraps mid-phrase, so the claims are matched on whitespace-normalized
    # text; the paragraph split for the reach rule still needs the raw blocks.
    flat = re.sub(r"\s+", " ", developing)
    reaches = [
        re.sub(r"\s+", " ", block)
        for block in re.split(r"\n\s*\n", developing)
        if "rom/" in block and "src/render/" in block and "make smoke" in block
    ]
    assert reaches, (
        "docs/DEVELOPING.md does not state that `make smoke` is the gate any "
        "change under `rom/` or `src/render/` must pass"
    )
    assert "does not boot the emulator" in flat, (
        "docs/DEVELOPING.md no longer states that `make test` does not boot the "
        "emulator"
    )


@pytest.mark.parametrize("bogus", BOGUS_COMPILERS)
def test_test_c_fails_by_name_when_cc_cannot_compile(bogus):
    # Why only make: the guard's exit code and its message exist only in a real run.
    proc = _run_make("test-c", f"CC={bogus}")
    output = f"stdout:\n{proc.stdout}\nstderr:\n{proc.stderr}"
    assert proc.returncode == 2, f"make test-c CC={bogus} did not fail the gate: {output}"
    assert bogus in proc.stderr, f"the unusable compiler is not named: {output}"
    assert "Traceback" not in proc.stderr, proc.stderr


def test_cross_fails_by_name_when_the_cross_compiler_is_absent():
    proc = _run_make("cross", "N64_INST=/nonexistent-toolchain")
    output = f"stdout:\n{proc.stdout}\nstderr:\n{proc.stderr}"
    assert proc.returncode != 0, f"make cross passed with no cross compiler: {output}"
    assert "/nonexistent-toolchain/bin/mips64-elf-gcc" in proc.stderr, (
        f"the missing cross compiler is not named: {output}"
    )
    assert "Traceback" not in proc.stderr, proc.stderr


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


@pytest.mark.parametrize("missing", SMOKE_TOOLS)
def test_smoke_guard_names_any_tool_that_is_off_path(tmp_path, missing):
    # Why only make: the guard's exit code, its message and the run it stops all
    # exist only in a real run, against a PATH where exactly one tool is absent.
    present = tuple(tool for tool in SMOKE_TOOLS if tool != missing)
    stub = _stub_bin(tmp_path, present)
    proc = _run_make(SMOKE_TARGET, env=_make_env(PATH=str(stub)))
    output = f"stdout:\n{proc.stdout}\nstderr:\n{proc.stderr}"
    assert proc.returncode == 2, f"make smoke passed with {missing} off PATH: {output}"
    assert missing in proc.stderr, f"the missing tool {missing!r} is not named: {output}"
    assert "Traceback" not in proc.stderr, proc.stderr
    build_msg = f"make smoke built the ROM despite {missing} missing: {output}"
    assert "staging the catalog" not in proc.stdout, build_msg
    xvfb_msg = f"make smoke started Xvfb despite {missing} missing: {output}"
    assert "Xvfb :" not in proc.stdout, xvfb_msg


@pytest.mark.parametrize("target", GATE_TARGETS)
def test_no_gate_reaches_the_network(target):
    # Why only make: the dry run is the only place every command a gate would run appears together.
    _require_make()
    lines = [_unquoted(line) for line in _dry_run(target).splitlines()]
    offenders = [
        token
        for token in NETWORK_TOKENS
        for line in lines
        if re.search(_network_pattern(token), line)
    ]
    assert not offenders, f"make {target} would touch the network via {offenders}"


def _network_pattern(token: str) -> str:
    """A bare command name is matched as a word, so `capture` is not `apt`."""
    if re.fullmatch(r"[A-Za-z]+", token):
        return rf"\b{re.escape(token)}\b"
    return re.escape(token)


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


@pytest.fixture(scope="module")
def cross_run() -> subprocess.CompletedProcess[str]:
    """One real ``make cross``, shared by the tests that need its outputs."""
    run = _run_make("cross")
    if run.returncode != 0 and "cross compiler" in run.stderr:
        pytest.skip(f"no MIPS cross compiler here, so make cross built nothing: {run.stderr}")
    assert run.returncode == 0, f"make cross failed:\n{run.stdout}\n{run.stderr}"
    return run


def test_cross_elf_is_a_big_endian_mips_binary_of_the_o64_abi(cross_run):
    # Why only a real run: the ELF header is what the link actually wrote, not what
    # the recipe claims it will write.
    assert CROSS_ELF.is_file(), f"make cross produced no {CROSS_ELF}: {cross_run.stderr}"
    header = CROSS_ELF.read_bytes()[:20]
    assert header[:4] == ELF_MAGIC, header
    endianness = "little" if header[5] == 1 else "big"
    machine = int.from_bytes(header[18:20], endianness)
    assert machine == EM_MIPS, f"{CROSS_ELF} is ELF machine {machine}, not EM_MIPS ({EM_MIPS})"
    assert header[4] == ELFCLASS32, (
        f"{CROSS_ELF} is ELF class {header[4]}, not ELFCLASS32 ({ELFCLASS32}): "
        "the o64 ABI the cross gate compiles for is 32-bit"
    )
    assert header[5] == ELF_BIG_ENDIAN, (
        f"{CROSS_ELF} is {endianness}-endian, and the N64's VR4300 is big-endian"
    )


def test_cross_elf_leaves_no_symbol_undefined(cross_run):
    # Why only a real run: only the linked ELF can say whether every symbol resolved.
    undefined = subprocess.run(
        [_nm_path(), "-u", str(CROSS_ELF)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert undefined.returncode == 0, undefined.stderr
    assert not undefined.stdout.strip(), (
        f"{CROSS_ELF} has undefined symbols, so it would not run on the console:\n"
        f"{undefined.stdout}"
    )


def test_cross_elf_defines_the_trig_and_one_entry_point_per_area(cross_run):
    # Why only a real run: the symbol table is what the link pulled in, and a stub
    # that folded its calls away would link nothing and prove nothing.
    listed = subprocess.run(
        [_nm_path(), str(CROSS_ELF)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert listed.returncode == 0, listed.stderr
    defined = {
        parts[-1]
        for line in listed.stdout.splitlines()
        if len(parts := line.split()) >= 3 and parts[-2] == "T"
    }
    missing_trig = [symbol for symbol in TRIG_SYMBOLS if symbol not in defined]
    assert not missing_trig, (
        f"{CROSS_ELF} does not define the trig the library calls: {missing_trig}"
    )
    missing_area = [symbol for symbol in AREA_SYMBOLS if symbol not in defined]
    assert not missing_area, (
        f"{CROSS_ELF} does not define one entry point per area: {missing_area}"
    )


def _stub_bin_with_failing_emulator(tmp_path: Path) -> Path:
    """A PATH prefix holding stand-ins for the emulator side of the smoke gate only.

    ``ares`` reports the Vulkan failure ares really prints when it has no RDP renderer
    and then hangs, ``Xvfb`` just stays alive, and ``xwininfo`` answers the two queries
    the recipe makes (find the "rom" window, report its unnamed render surface).
    Everything else -- make, coreutils, python3 -- resolves through the real PATH, so
    the run reaches the real build and the real RDP guard, and no emulator is booted.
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
    """The gate reads the emulator's own report: an ares log line saying it has no
    RDP renderer exits 2 naming the Vulkan driver ares needs, before the settle wait
    and the capture, so an environment gap is not reported as a ROM that draws a
    black sky (the missing Vulkan driver is what the black picture turned out to be).
    """
    stub = _stub_bin_with_failing_emulator(tmp_path)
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


def test_the_four_committed_references_are_320x240_pngs():
    """The gate compares every scene against tests/references/scene<n>.png, so the
    directory holds exactly those four files and each is a 320x240 PNG -- the size the
    capture chain point-resizes to and the checker reads."""
    names = sorted(path.name for path in REFERENCE_DIR.iterdir())
    assert names == sorted(REFERENCE_NAMES), (
        f"{REFERENCE_DIR} holds {names}, not exactly the four scene references"
    )
    for name in REFERENCE_NAMES:
        width, height = _png_size(REFERENCE_DIR / name)
        assert (width, height) == REFERENCE_SIZE, f"{name} is {width}x{height}, not 320x240"


# The gate-level compare replays below (docs/specs/N64P-17-prd.yaml api_contracts: the
# comparison's outcome decides the run's verdict, and a comparison the time bound killed
# is an environment gap on the exit-2 path, not a display regression) carry the whole
# recipe to the compare step with a stubbed compare, so they reuse the capture chain
# tests/test_smoke_gate_integration.py pins: its synthetic lit star field is the frame
# the import stub replays, and its geometry is the one the xwininfo stub below reports.
# tests/test_n64p17_final_acceptance.py imports this harness rather than restating it.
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

    proc = subprocess.run(
        ["make", "clean"], cwd=ROOT, capture_output=True, text=True, env=_base_env()
    )
    assert proc.returncode == 0, f"stdout:\n{proc.stdout}\nstderr:\n{proc.stderr}"

    for rel in artifacts:
        assert not (ROOT / rel).exists(), f"make clean left {rel} behind"
    assert VECTOR_DIR.is_dir(), "make clean removed the vectors directory"
    after = sorted(p.name for p in VECTOR_DIR.rglob("*") if p.is_file())
    assert after == before, f"make clean changed {VECTOR_DIR.relative_to(ROOT)}: {after}"
