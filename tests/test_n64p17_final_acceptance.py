"""Final acceptance gate for N64P-17: the emulator reference gate, end to end.

The per-bead tests each hold one piece of the ticket: the ``SMOKE_SCENE`` build
knob and its four scene rows (tests/test_smoke_scene_knob.py), the smoke
recipe's named constants, tool guard, RDP guard and the single-scene compare
verdicts (tests/test_make_gate_smoke.py), the capture chain and the real
``compare`` binary on synthetic pairs (tests/test_smoke_gate_integration.py),
the checker's per-scene statistical profile (tests/test_screenshot_checker.py),
and the committed references' size and count
(tests/test_make_gate_smoke.py::test_the_four_committed_references_are_320x240_pngs).

This module is the ticket's end-to-end host proof for the two acceptance
criteria of docs/specs/N64P-17-prd.yaml US-4 that no single-bead gate holds
together, by carrying the real ``make smoke`` recipe to its reference
comparison with the emulator side stubbed -- the build, the crop-and-point-
resize chain, the statistical checker and the tool probe are the real ones, so
what is judged here is the recipe's own per-scene loop and verdict
classification, not a stand-in:

* **one run evaluates every scene and reports each verdict** -- with the
  compare stand-in failing scenes 1 and 3 above the ``SMOKE_MAX_DIFF_PIXELS``
  ceiling and passing scenes 0 and 2 within it, the run reaches all four
  scenes, prints each scene's measured AE count and its verdict, keeps the
  diff image only for the two failing scenes, keeps ``build/smoke.png`` as
  scene 0's capture alias, and ends on the display-failure path -- the run's
  own words say it evaluated the remaining scenes before exiting, and no
  environment-gap wording appears;
* **a missing reference stops the run as an environment gap** -- with
  ``SMOKE_REFERENCE_DIR`` pointed at a directory that holds no references, the
  run names the missing path, exits on the environment-gap path, stops before
  the next scene, and does not blame the display.

The emulator side is stubbed exactly as tests/test_make_gate_smoke.py's
compare replays stub it: ``ares`` reports a healthy RDP, ``Xvfb`` and ``sleep``
stay out of the way, ``xwininfo`` answers the window and geometry queries with
the surface rectangle the replayed capture was built for, and ``import``
replays the pre-built lit star field that
tests/test_smoke_gate_integration.py proves survives the crop-and-resize chain
to a checker PASS for every scene (the dense field clears the global hue
minima, and scene 3's horizon profile only lowers them).  ``compare`` is the
one tool whose verdict the tests drive, through a stand-in that branches on
the reference path it is handed -- the same argument the real ``compare``
receives from the recipe.

The real ``compare`` binary against the real committed references is not
replayed here: that is what ``make smoke`` itself measures on a real emulator
(the ticket's sensitivity demonstration in docs/reviews/
N64P-17-sensitivity-demo.md is the evidence the gate bites), and a synthetic
capture is nothing like a reference frame.  The real ``compare`` on synthetic
fixture pairs under the recipe's own metric and fuzz is held by
tests/test_smoke_gate_integration.py.

Run with `python3 -m pytest -q
tests/test_n64p17_final_acceptance.py` or as part of `make test`.  The two
tests skip cleanly when ImageMagick's ``convert`` is absent, mirroring the
existing gate replays; no ares, no Xvfb and no display are needed.
"""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
TESTS_DIR = ROOT / "tests"
if str(TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_DIR))

# The stub builders, the lit capture replay and the make runner the gate
# replays in tests/test_make_gate_smoke.py carry, reused rather than restated
# so this file adds verdict coverage, not a second harness.
import test_make_gate_smoke as gate_replays  # noqa: E402

_NEEDS_IMAGEMAGICK = shutil.which("convert") is None

#: The scenes the branching compare stand-in fails, mapped to how many pixels
#: above the Makefile's calibrated ``SMOKE_MAX_DIFF_PIXELS`` ceiling their AE
#: count sits.  The stand-in's reported count is the ceiling plus this margin,
#: so the replay tracks the calibrated ceiling rather than a frozen number, and
#: the two margins are distinct so each failing scene's own measured count is
#: asserted in its own verdict line.  Both margins are far above the fuzz's
#: absorption band, so neither verdict can be argued into the pass path.
FAILING_SCENES_ABOVE_CEILING = {
    "scene1.png": 1,
    "scene3.png": 500,
}


def _branching_compare_stub(failing: dict[str, int]) -> str:
    """A ``compare`` stand-in that branches on the reference path it is handed.

    The recipe invokes ``compare -metric AE -fuzz <fuzz>% <reference> <scene>
    <diff>``, so the stand-in reads its fifth argument: a reference named in
    *failing* prints that scene's AE count on stderr, touches the diff image
    (the last argument) like the real compare does on a mismatch, and exits
    with compare's mismatch exit 1; every other reference passes at AE 0 with
    no diff, exactly as the real compare behaves on a match.  The recipe's own
    classification -- the digits-only count check, the ``rc <= 1`` band, the
    ceiling comparison -- is what runs against this, not a shortcut.
    """
    body = "#!/bin/sh\n"
    body += 'ref="$5"\n'
    body += 'out=""\n'
    body += 'for a in "$@"; do out="$a"; done\n'
    body += 'case "$ref" in\n'
    for name in sorted(failing):
        body += f"  *{name})\n"
        body += f"    echo {failing[name]} >&2\n"
        body += '    touch "$out"\n'
        body += "    exit 1\n"
        body += "    ;;\n"
    body += "  *)\n"
    body += "    echo 0 >&2\n"
    body += "    exit 0\n"
    body += "    ;;\nesac\n"
    return body


@pytest.mark.skipif(_NEEDS_IMAGEMAGICK, reason="ImageMagick convert is not installed")
def test_one_run_evaluates_every_scene_and_keeps_only_the_failing_diffs(tmp_path):
    """US-3 and US-4 in one run: the loop reaches all four scenes, each scene's
    verdict carries its own measured AE count, the diff image is kept only for
    the scenes that failed their reference, ``build/smoke.png`` stays scene 0's
    alias, and the run ends on the display-failure path -- having evaluated the
    remaining scenes after the first failure -- rather than the environment-gap
    path.  Before the per-scene loop existed a single scene's verdict decided
    the whole run; this is the criterion that a broken scene is reported without
    hiding the others."""
    ceiling = int(gate_replays._makefile_variable("SMOKE_MAX_DIFF_PIXELS"))
    failing = {
        name: ceiling + margin for name, margin in FAILING_SCENES_ABOVE_CEILING.items()
    }
    capture = gate_replays._lit_capture(tmp_path)
    stub = gate_replays._stub_bin_with_compare_replay(
        tmp_path, capture, _branching_compare_stub(failing)
    )
    env = gate_replays._make_env(PATH=f"{stub}{os.pathsep}{os.environ['PATH']}")
    proc = gate_replays._run_make(gate_replays.SMOKE_TARGET, env=env)
    output = f"stdout:\n{proc.stdout}\nstderr:\n{proc.stderr}"
    build = ROOT / gate_replays._makefile_variable("SMOKE_BUILD_DIR")

    # GNU make reports every recipe failure as exit 2, so the 1-versus-2 story
    # is the run's own words below; what matters here is that the run failed at
    # all and carried every scene to its verdict.
    assert proc.returncode == 2, f"the gate did not fail the run: {output}"

    # Every scene was built and captured: the loop did not stop at the first
    # failing scene.
    for scene in range(4):
        assert f"smoke scene {scene}: make -C rom SMOKE_SCENE={scene}" in proc.stdout, (
            f"scene {scene} was never built: {output}")
        assert (build / f"smoke_scene{scene}.png").exists(), (
            f"scene {scene} produced no capture: {output}")

    # The two passing scenes print their measured AE count and the ceiling they
    # stayed within (US-4: passing scenes print their measured AE count).
    for scene in (0, 2):
        assert f"smoke scene {scene}: AE 0 differing pixels" in proc.stdout, (
            f"the passing scene {scene} did not print its AE count: {output}")
    assert "within the SMOKE_MAX_DIFF_PIXELS ceiling" in proc.stdout, (
        f"no passing scene was judged within the ceiling: {output}")

    # The two failing scenes name themselves, their own measured count and the
    # ceiling (US-4: scene id, measured AE count, threshold and diff path).
    for scene, name in ((1, "scene1.png"), (3, "scene3.png")):
        count = failing[name]
        assert f"smoke scene {scene}: the capture differs from" in proc.stderr, (
            f"the failing scene {scene} is not named: {output}")
        assert f"in {count} pixels" in proc.stderr, (
            f"the failing scene {scene} does not carry its measured count "
            f"{count}: {output}")
        assert "above the SMOKE_MAX_DIFF_PIXELS ceiling" in proc.stderr, (
            f"the failing scene {scene} was not judged above the ceiling: {output}")

    # The diff image is kept only for the failing scenes (US-4: written on
    # failure; the recipe drops it on the pass path).
    for scene in (1, 3):
        assert (build / f"smoke_scene{scene}_diff.png").exists(), (
            f"the failing scene {scene} did not keep its diff image: {output}")
    for scene in (0, 2):
        assert not (build / f"smoke_scene{scene}_diff.png").exists(), (
            f"the passing scene {scene} kept a diff image: {output}")

    # build/smoke.png stays the alias for scene 0's capture (the PRD's data
    # model: existing docs and habits keep working).
    alias = build / gate_replays._makefile_variable("SMOKE_IMAGE").split("/")[-1]
    assert alias.exists(), f"build/smoke.png was not written: {output}"
    assert alias.read_bytes() == (build / "smoke_scene0.png").read_bytes(), (
        "build/smoke.png is not scene 0's capture"
    )

    # The run says it evaluated the remaining scenes before exiting, and this is
    # a display verdict, not an environment stop.
    assert "the run evaluates the remaining scenes before exiting 1" in proc.stderr, (
        f"the run did not promise to evaluate the remaining scenes: {output}")
    assert "environment gap" not in output, (
        f"a display regression was reported as an environment gap: {output}")
    assert "killed by its" not in output, (
        f"a comparison verdict was reported as a timeout: {output}")
    assert "Traceback" not in proc.stderr, proc.stderr


@pytest.mark.skipif(_NEEDS_IMAGEMAGICK, reason="ImageMagick convert is not installed")
def test_a_missing_reference_stops_the_run_as_an_environment_gap(tmp_path):
    """US-4's error rule: a reference file that is not there reports the missing
    path and exits on the environment-gap path rather than reporting a display
    regression.  ``SMOKE_REFERENCE_DIR`` is pointed at an empty directory through
    make's own command-line override of the recipe's variable, which is the same
    ``$(SMOKE_REFERENCE_DIR)/scene<n>.png`` path the real run reads -- the
    committed references stay untouched."""
    capture = gate_replays._lit_capture(tmp_path)
    stub = gate_replays._stub_bin_with_compare_replay(
        tmp_path, capture, gate_replays._compare_stub("0", 0)
    )
    reference_dir = tmp_path / "no_references"
    reference_dir.mkdir()
    missing = reference_dir / "scene0.png"
    env = gate_replays._make_env(PATH=f"{stub}{os.pathsep}{os.environ['PATH']}")
    proc = gate_replays._run_make(
        gate_replays.SMOKE_TARGET, "SMOKE_SCENES=0 1",
        f"SMOKE_REFERENCE_DIR={reference_dir}", env=env,
    )
    output = f"stdout:\n{proc.stdout}\nstderr:\n{proc.stderr}"

    assert proc.returncode == 2, f"the gate did not report the environment gap: {output}"
    assert str(missing) in proc.stderr, (
        f"the missing reference path is not named: {output}")
    assert "does not exist" in proc.stderr, output
    assert "environment gap, not a display regression" in proc.stderr, (
        f"the missing reference was not classified as an environment gap: {output}")
    # The run stops at the scene whose reference is missing: scene 1 is never
    # built, so its build line never appears.
    assert "smoke scene 1" not in output, (
        f"the run carried a missing reference into the next scene: {output}")
    assert "above the SMOKE_MAX_DIFF_PIXELS ceiling" not in output, (
        f"the missing reference was blamed on the display: {output}")
    assert "Traceback" not in proc.stderr, proc.stderr
