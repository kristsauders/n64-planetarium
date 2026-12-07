"""The staged DragonFS assets the ROM build depends on: stars.bin, constellations.bin
and DejaVuSansMono.font64.

docs/PLAN.md step 4 stages both packed binaries into ``rom/filesystem/`` (the
``rom/Makefile`` DragonFS root) so ``make rom`` packs them into ``rom/build/rom.dfs``
and the ROM that opens ``dfs_open("stars.bin")`` carries the stick figures next to the
catalog; docs/specs/N64P-11-prd.yaml (EPIC-3) adds the panel font, built from the
committed DejaVu Sans Mono TTF with ``mkfont --charset`` into the same directory and
packed into the same image.  What this gate pins:

* the root ``rom`` and ``smoke`` recipes stage *every* asset into ``rom/filesystem`` --
  both packers and mkfont -- no new make target, just the existing recipes extended --
  and ``clean`` removes all three staged assets so none is ever committed;
* ``rom/Makefile`` makes ``$(BUILD_DIR)/rom.dfs`` depend on every staged asset, and
  each one has its own named-failure rule in the style of the ``stars.bin`` rule: a
  missing asset stops the ROM build with a message naming the file and the stager that
   builds it, rather than letting ``mkdfs`` pack a half-empty filesystem;
* it also makes the image depend on a ``pack_constellations.py --check`` run, so a staged
  ``constellations.bin`` that is present but no longer matches the committed GeoJSON
  fails the build on the packer's ``DRIFT`` line instead of being packed into the ROM;
* the staged panel font is the glyph-limited build: smaller than a wide-glyph build of
  the same TTF with the same flags, which is what ``--charset`` is for;
* the whole thing as a build: ``make rom`` stages every asset and builds the ROM, and a
  ``make -C rom`` against a filesystem missing one of them fails with a message naming
  that asset and its stager (and the same holds for the ``stars.bin`` rule).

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
FONT_TTF = ROOT / "data" / "fonts" / "DejaVuSansMono.ttf"

_INST = Path(os.environ.get("N64_INST", "/opt/libdragon"))
#: The console build is the only requirement of the build gates: no toolchain, no build gate.
NEEDS_TOOLCHAIN = not (_INST / "include" / "n64.mk").is_file()

#: (staged asset name, the command fragment the root ``rom`` and ``smoke`` recipes run to
#: stage it, the fragment its named-failure rule names as the stager), the rows this gate
#: holds to the DragonFS prerequisites and the named-failure rules.  The two packed
#: binaries are staged by the tools/ packers; the panel font is staged by mkfont itself,
#: ``$(N64_MKFONT)`` -- the mkfont n64.mk:73 names -- limited to the glyphs the ROM
#: prints with ``--charset data/fonts/panel-charset.txt``, per N64P-11's Decision.
STAGED_ASSETS = (
    (
        "stars.bin",
        "tools/pack_catalog.py --out-dir rom/filesystem",
        "tools/pack_catalog.py",
    ),
    (
        "constellations.bin",
        "tools/pack_constellations.py --out-dir rom/filesystem",
        "tools/pack_constellations.py",
    ),
    (
        "DejaVuSansMono.font64",
        "$(N64_MKFONT) --charset data/fonts/panel-charset.txt -s 16 --outline 1 "
        "--compress 0 -o rom/filesystem",
        "mkfont",
    ),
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
def test_console_recipes_stage_every_dfs_asset(target: str) -> None:
    """The existing ``rom`` and ``smoke`` recipes stage every DragonFS asset into the
    DragonFS root -- both packers and mkfont -- all behind the existing recipes, never
    behind a new target."""
    recipe = "\n".join(_recipes()[target])
    assert recipe, f"the {target} recipe is empty"
    for name, stage, _stager in STAGED_ASSETS:
        assert stage in recipe, (
            f"the make {target} recipe never stages {name} with: {stage}"
        )
    assert "$(MAKE) -C rom" in recipe, f"the make {target} recipe never builds the ROM"


def test_clean_removes_every_staged_dfs_asset() -> None:
    """``make clean`` deletes every staged asset, so a clean checkout regenerates them
    and none of the generated assets is ever committed."""
    recipe = "\n".join(_recipes()["clean"])
    for name, _stage, _stager in STAGED_ASSETS:
        assert f"rom/filesystem/{name}" in recipe, f"make clean leaves rom/filesystem/{name}"


def test_dfs_image_depends_on_every_staged_asset() -> None:
    """``rom/Makefile`` makes the DragonFS image depend on each staged asset, so a build
    against a filesystem missing one reaches that asset's rule instead of packing an empty
    or half-empty image."""
    text = re.sub(r"#[^\n]*", "", _rom_makefile_text())
    for name, _stage, _stager in STAGED_ASSETS:
        needle = f"$(BUILD_DIR)/rom.dfs: $(N64_MKDFS_ROOT)/{name}"
        assert needle in text, f"rom/Makefile does not make rom.dfs depend on {name}:\n{needle}"


def test_every_staged_asset_has_a_named_failure_rule() -> None:
    """Each missing asset stops the build with a message naming the file and the stager
    that builds it -- the same voice the existing ``stars.bin`` rule uses -- and exits 2."""
    text = _rom_makefile_text()
    for name, _stage, stager in STAGED_ASSETS:
        rule = re.search(
            rf"^\$\(N64_MKDFS_ROOT\)/{re.escape(name)}:\n((?:\t.*\n)+)", text, re.M
        )
        assert rule is not None, f"rom/Makefile has no rule for a missing {name}"
        body = rule.group(1)
        assert f"/{name}" in body, f"the {name} failure does not name {name}"
        assert stager in body, f"the {name} failure does not name its stager {stager}"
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
def test_make_rom_stages_every_asset_and_builds_the_rom() -> None:
    """The acceptance criteria as a build: ``make rom`` stages every DragonFS asset --
    the packed catalog, the packed constellation lines and the panel font -- into the
    DragonFS root and produces the ROM whose image carries them."""
    _make("rom")
    for name, _stage, _stager in STAGED_ASSETS:
        staged = FILESYSTEM / name
        assert staged.is_file(), f"make rom did not stage rom/filesystem/{name}"
    assert (ROOT / "rom" / "rom.z64").is_file(), "make rom produced no ROM"
    assert (ROOT / "rom" / "build" / "rom.dfs").is_file(), "make rom packed no DragonFS image"


@pytest.mark.skipif(NEEDS_TOOLCHAIN, reason="needs the N64 toolchain (N64_INST)")
def test_staged_font64_is_smaller_than_a_wide_glyph_build(tmp_path: Path) -> None:
    """The ``--charset`` limit is what keeps the panel font small: the staged
    ``DejaVuSansMono.font64`` is far smaller than a build of the same TTF with the same
    flags over a wide glyph range.  A literal ``--range all`` build of this TTF at 16 pt
    exceeds mkfont's 64-atlas limit and aborts, so the comparison uses a wide range that
    completes (Latin, Greek, Cyrillic and beyond) -- still no whole-font build ships,
    and the glyph limit is what the size difference proves."""
    _make("rom")
    staged = FILESYSTEM / "DejaVuSansMono.font64"
    assert staged.is_file(), "make rom did not stage the panel font"
    wide_out = tmp_path / "wide"
    wide_out.mkdir()
    result = subprocess.run(
        [
            str(_INST / "bin" / "mkfont"),
            "--range",
            "20-2FFF",
            "-s",
            "16",
            "--outline",
            "1",
            "--compress",
            "0",
            "-o",
            str(wide_out),
            str(FONT_TTF),
        ],
        capture_output=True,
        text=True,
        timeout=300,
    )
    assert result.returncode == 0, (
        f"mkfont --range 20-2FFF failed:\n{result.stdout}\n{result.stderr}"
    )
    wide = wide_out / "DejaVuSansMono.font64"
    assert wide.is_file(), "mkfont --range 20-2FFF produced no .font64"
    assert staged.stat().st_size < wide.stat().st_size, (
        f"the staged font ({staged.stat().st_size} B) is not smaller than a wide-glyph "
        f"build of the same TTF ({wide.stat().st_size} B): --charset is not limiting it"
    )


@pytest.mark.skipif(NEEDS_TOOLCHAIN, reason="needs the N64 toolchain (N64_INST)")
@pytest.mark.parametrize("missing,_stage,stager", STAGED_ASSETS)
def test_missing_staged_asset_fails_the_rom_build_by_name(
    missing: str, _stage: str, stager: str
) -> None:
    """A ``make -C rom`` against a filesystem missing a staged asset names that asset and
    the stager that builds it, and fails -- it never packs the image without it.  The build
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
        assert stager in output, f"the failure does not name the stager {stager}:\n{output}"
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
