"""The staged DragonFS assets the ROM build depends on: stars.bin and constellations.bin.

docs/PLAN.md step 4 stages both packed binaries into ``rom/filesystem/`` (the
``rom/Makefile`` DragonFS root) so ``make rom`` packs them into ``rom/build/rom.dfs``
and the ROM that opens ``dfs_open("stars.bin")`` carries the stick figures next to the
catalog.  What this gate pins:

* the root ``rom`` and ``smoke`` recipes run *both* packers into ``rom/filesystem`` --
  no new make target, just the existing recipes extended -- and ``clean`` removes both
  staged binaries so neither is ever committed;
* ``rom/Makefile`` makes ``$(BUILD_DIR)/rom.dfs`` depend on both staged binaries, and
  each one has its own named-failure rule in the style of the ``stars.bin`` rule: a
  missing asset stops the ROM build with a message naming the file and the packer that
   stages it, rather than letting ``mkdfs`` pack a half-empty filesystem;
* it also makes the image depend on a ``pack_constellations.py --check`` run, so a staged
  ``constellations.bin`` that is present but no longer matches the committed GeoJSON
  fails the build on the packer's ``DRIFT`` line instead of being packed into the ROM;
* the whole thing as a build: ``make rom`` stages ``constellations.bin`` and builds the
  ROM, and a ``make -C rom`` against a filesystem missing that asset fails with a message
  naming ``constellations.bin`` (and the same holds for the ``stars.bin`` rule).

Run with `python3 -m pytest -q tests/test_rom_dfs_assets.py` or as part of `make test`.
The build gates skip when the N64 toolchain (``N64_INST``) is not installed; the source
gates need nothing but the Makefiles.
"""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
MAKEFILE = ROOT / "Makefile"
ROM_MAKEFILE = ROOT / "rom" / "Makefile"
FILESYSTEM = ROOT / "rom" / "filesystem"

_INST = Path(os.environ.get("N64_INST", "/opt/libdragon"))
#: The console build is the only requirement of the build gates: no toolchain, no build gate.
NEEDS_TOOLCHAIN = not (_INST / "include" / "n64.mk").is_file()

#: (staged asset name, the packer the root recipe runs to stage it), the pairs this gate
#: holds to the DragonFS prerequisites and the named-failure rules.
STAGED_ASSETS = (
    ("stars.bin", "pack_catalog.py"),
    ("constellations.bin", "pack_constellations.py"),
)


def _makefile_text() -> str:
    return MAKEFILE.read_text(encoding="utf-8")


def _rom_makefile_text() -> str:
    return ROM_MAKEFILE.read_text(encoding="utf-8")


def _recipes() -> dict[str, list[str]]:
    """Return ``{target: recipe_lines}`` for every target with its own recipe, comments
    and shell/make string literals stripped so prose is not read as code."""
    recipes: dict[str, list[str]] = {}
    target: str | None = None
    for line in _makefile_text().splitlines():
        if line.startswith("\t"):
            if target is not None:
                unquoted = re.sub(r'"(?:[^"\\]|\\.)*"', '""', line)
                recipes.setdefault(target, []).append(unquoted)
            continue
        match = re.match(r"^([A-Za-z0-9_.-]+):", line)
        target = match.group(1) if match else None
    return recipes


@pytest.mark.parametrize("target", ("rom", "smoke"))
def test_console_recipes_stage_both_packed_assets(target: str) -> None:
    """The existing ``rom`` and ``smoke`` recipes run both packers into the DragonFS root;
    the constellation packer is added to the existing recipes, never behind a new target."""
    recipe = "\n".join(_recipes()[target])
    assert recipe, f"the {target} recipe is empty"
    for name, packer in STAGED_ASSETS:
        del name
        assert f"tools/{packer} --out-dir rom/filesystem" in recipe, (
            f"the make {target} recipe never stages the DragonFS asset with tools/{packer}"
        )
    assert "$(MAKE) -C rom" in recipe, f"the make {target} recipe never builds the ROM"


def test_clean_removes_every_staged_dfs_asset() -> None:
    """``make clean`` deletes both staged binaries, so a clean checkout regenerates them
    and neither generated asset is ever committed."""
    recipe = "\n".join(_recipes()["clean"])
    for name, _packer in STAGED_ASSETS:
        assert f"rom/filesystem/{name}" in recipe, f"make clean leaves rom/filesystem/{name}"


def test_dfs_image_depends_on_every_staged_asset() -> None:
    """``rom/Makefile`` makes the DragonFS image depend on each staged binary, so a build
    against a filesystem missing one reaches that asset's rule instead of packing an empty
    or half-empty image."""
    text = re.sub(r"#[^\n]*", "", _rom_makefile_text())
    for name, _packer in STAGED_ASSETS:
        needle = f"$(BUILD_DIR)/rom.dfs: $(N64_MKDFS_ROOT)/{name}"
        assert needle in text, f"rom/Makefile does not make rom.dfs depend on {name}:\n{needle}"


def test_every_staged_asset_has_a_named_failure_rule() -> None:
    """Each missing asset stops the build with a message naming the file and the packer
    that stages it -- the same voice the existing ``stars.bin`` rule uses -- and exits 2."""
    text = _rom_makefile_text()
    for name, packer in STAGED_ASSETS:
        rule = re.search(
            rf"^\$\(N64_MKDFS_ROOT\)/{re.escape(name)}:\n((?:\t.*\n)+)", text, re.M
        )
        assert rule is not None, f"rom/Makefile has no rule for a missing {name}"
        body = rule.group(1)
        assert f"/{name}" in body, f"the {name} failure does not name {name}"
        assert f"tools/{packer}" in body, f"the {name} failure does not name tools/{packer}"
        assert "exit 2" in body, f"the missing-{name} rule does not fail the build"


def _make(*args: str, allow_failure: bool = False) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(
        ["make", *args], cwd=ROOT, capture_output=True, text=True, timeout=900
    )
    if not allow_failure:
        assert result.returncode == 0, (
            f"make {' '.join(args)} failed:\n{result.stdout}\n{result.stderr}"
        )
    return result


@pytest.mark.skipif(NEEDS_TOOLCHAIN, reason="needs the N64 toolchain (N64_INST)")
def test_make_rom_stages_constellations_and_builds_the_rom() -> None:
    """The acceptance criteria as a build: ``make rom`` stages ``constellations.bin`` into
    the DragonFS root and produces the ROM whose image carries it."""
    _make("rom")
    staged = FILESYSTEM / "constellations.bin"
    assert staged.is_file(), "make rom did not stage rom/filesystem/constellations.bin"
    assert (ROOT / "rom" / "rom.z64").is_file(), "make rom produced no ROM"
    assert (ROOT / "rom" / "build" / "rom.dfs").is_file(), "make rom packed no DragonFS image"


@pytest.mark.skipif(NEEDS_TOOLCHAIN, reason="needs the N64 toolchain (N64_INST)")
@pytest.mark.parametrize("missing,packer", STAGED_ASSETS)
def test_missing_staged_asset_fails_the_rom_build_by_name(missing: str, packer: str) -> None:
    """A ``make -C rom`` against a filesystem missing a staged asset names that asset and
    the packer that stages it, and fails -- it never packs the image without it.  The build
    is restored afterwards so the tree is left holding a complete ROM."""
    _make("rom")
    target = FILESYSTEM / missing
    built = ROOT / "rom" / "build" / "rom.dfs"
    rom = ROOT / "rom" / "rom.z64"
    target.unlink(missing_ok=True)
    built.unlink(missing_ok=True)
    rom.unlink(missing_ok=True)
    try:
        result = _make("-C", "rom", allow_failure=True)
        assert result.returncode != 0, f"make -C rom packed an image without {missing}"
        output = f"{result.stdout}\n{result.stderr}"
        assert f"filesystem/{missing}" in output, f"the failure does not name {missing}:\n{output}"
        assert packer in output, f"the failure does not name tools/{packer}:\n{output}"
    finally:
        _make("rom")
    assert (FILESYSTEM / missing).is_file(), "the restored build did not re-stage the asset"


@pytest.mark.skipif(NEEDS_TOOLCHAIN, reason="needs the N64 toolchain (N64_INST)")
def test_stale_constellations_bin_fails_the_rom_build_with_drift() -> None:
    """A staged ``constellations.bin`` that is present but no longer the bytes the
    committed GeoJSON gives is refused by the ``--check`` prerequisite -- the build names
    the drift instead of packing the stale blob.  The build is restored afterwards."""
    _make("rom")
    target = FILESYSTEM / "constellations.bin"
    original = target.read_bytes()
    tampered = bytearray(original)
    tampered[-1] ^= 0xFF
    target.write_bytes(bytes(tampered))
    (ROOT / "rom" / "build" / "rom.dfs").unlink(missing_ok=True)
    (ROOT / "rom" / "rom.z64").unlink(missing_ok=True)
    try:
        result = _make("-C", "rom", allow_failure=True)
        assert result.returncode != 0, "make -C rom packed a stale constellations.bin"
        output = f"{result.stdout}\n{result.stderr}"
        assert "DRIFT" in output, f"the failure does not name the drift:\n{output}"
        assert "constellations.bin" in output, f"the failure does not name the file:\n{output}"
        assert not (ROOT / "rom" / "build" / "rom.dfs").exists(), (
            "the stale constellations.bin was packed into a DragonFS image"
        )
    finally:
        target.write_bytes(original)
        _make("rom")
    assert target.read_bytes() == original, "the restored build did not re-stage the asset"
