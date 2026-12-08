# N64P-17 final review (reviewer-hy4)

- Start: 2026-12-08T16:33:52Z
- End: 2026-12-08T18:50:35Z
- Elapsed: ~17 minutes
- Scope: `git diff f986a0d68727d6832084ce040a2081881415e548..HEAD -- . ':(exclude)docs/specs/' ':(exclude)tests/references/' ':(exclude)data/'`
  (16 files, 1363 insertions, 111 deletions; docs/specs/, committed reference PNGs and data excluded)
- PRD: docs/specs/N64P-17-prd.yaml
- Reviewer: reviewer-hy4 (single call, no follow-up per the final-review bead exception)
- Findings below are recorded as returned; this bead changes no code.

## Reviewer reply (verbatim)

VERDICT: REQUEST_CHANGES (high 0, medium 2, low 1)

FINDINGS:
- [severity: medium] Makefile:672-674,682 — a `compare` timeout (`rc` 124/137) is classified as `compare_failed=1`, so the recipe exits 1 at Makefile:682, but the PRD declares timeout an environment gap with exit 2 (docs/specs/N64P-17-prd.yaml:104-105). Automation would blame a display regression for a hung tool and use the wrong exit code. Smallest fix: track `compare_timeout` separately and exit 2 after cleanup for that branch, while keeping AE-above-ceiling failures on the exit-1 path.
- [severity: medium] rom/main.c:498,4147-4161 — scene 1 uses `LABEL_TIER_BODIES`, but `draw_labels()` at rom/main.c:4161 draws star/constellation names only for `LABEL_TIER_ALL`; therefore scene 1 cannot show the constellation labels the PRD requires to be dominant with lines on (docs/specs/N64P-17-prd.yaml:59-60). The tests pin the same wrong tier, so they cannot catch it. Smallest fix: add/select a tier that draws body plus constellation labels but not star labels for scene 1, then regenerate the scene 1 reference deliberately.
- [severity: low] tests/test_make_gate_smoke.py:289-301 and tests/test_smoke_gate_integration.py:287-319 — the bounded-step test omits `compare`, and the compare integration tests only exercise raw ImageMagick exit codes, not the gate's `count <= SMOKE_MAX_DIFF_PIXELS` and timeout classification branches. These tests pass even if those gate behaviors break, and they missed the timeout finding above. Smallest fix: add `compare` to the bounded-step tuple and add gate-level replay tests for within-ceiling, above-ceiling, and timeout compare outcomes.

TESTS: `make test` passed: lint `All checks passed!`, pytest `1916 passed, 11 skipped in 449.24s (0:07:29)`, render harness `183 failures 0 result PASS`. `make smoke` was not run because the tool permission rule denied the call; no emulator-gate result was available in this review.

## Verdicts (review-fixes bead, 2026-12-08)

Each finding verified against the code and docs/specs/N64P-17-prd.yaml. No reviewer was
called: this bead's scope forbids it, and the verdicts below close the review.

- [medium] Makefile compare timeout classified as a display-regression failure:
  **confirmed and fixed**. The PRD's api_contracts (docs/specs/N64P-17-prd.yaml:104-105)
  and README.md's exit-code list both put a step "killed by its time bound" on the exit-2
  environment path, but the recipe's compare-timeout branch set `compare_failed=1`, exited
  1 on the display-regression path, and carried the remaining scenes after a hung tool.
  The branch now names the bound, calls the timeout an environment gap, not a display
  regression, and exits 2 in place -- like every other timeout in the recipe -- and the
  recipe's comment block lists the comparison among the five bounded steps. Behavioural
  test: tests/test_make_gate_smoke.py
  `test_make_smoke_reports_an_environment_gap_when_the_comparison_is_killed[124/137]`
  (stubbed compare killed by its bound) fails before the fix -- the run marched on into
  scenes 1-3 and ended on the `Error 1` display-failure path with no environment-gap
  words -- and passes after, stopping at scene 0. Two companion gate-level replays pin
  the paths the fix must not move: within-ceiling (run finishes 0, diff dropped) and
  above-ceiling (scene, measured count and ceiling named, diff kept). Note: GNU make
  reports every recipe failure as exit 2, so the recipe's own 1-vs-2 distinction is
  observable through the run's words and its stopping at the failing scene, not through
  make's status.
- [medium] scene 1 cannot show constellation labels under LABEL_TIER_BODIES:
  **rejected**. The PRD pins LABEL_TIER_BODIES for scene 1 twice, in normative places:
  the architecture Decision (docs/specs/N64P-17-prd.yaml:59-60, "scene 1 is the same
  instant/view but LABEL_TIER_BODIES") and US-1's acceptance criterion
  (docs/specs/N64P-17-prd.yaml:183, "Scene 1 has lines on with LABEL_TIER_BODIES so
  labels are visible"). The implementation matches the pin exactly (row 1 of
  rom/main.c's `g_smoke_scenes`), and "labels are visible" holds: the tier prints the
  seven body names. The finding's proposed tier (body plus constellation names, no star
  names) would contradict both pins, would either add a fourth C-up state -- breaking
  N64P-6 EPIC-4's three-state all/bodies-only/none cycle -- or introduce an off-cycle
  tier no spec names, and would force a deliberate regeneration of the committed scene 1
  reference. The descriptive clause "so constellation lines and labels are the dominant
  content" is satisfied as far as the pinned tier allows: the constellation lines draw
  (lines on) and the star/constellation-name clutter of LABEL_TIER_ALL is gone, leaving
  the lines and the tier's own labels dominant against the star field. If constellation
  names in scene 1 are truly wanted, the fix is a PRD amendment, not a code change in
  this bead; the code is not changed to satisfy this finding, and
  tests/test_smoke_scene_knob.py keeps pinning the PRD's Decision.
- [low] compare missing from the bounded-step test; no gate-level compare replays:
  **confirmed; addressed by the new gate-level replays**. The three tests above replay
  the gate's within-ceiling, above-ceiling and timeout compare outcomes end to end
  (stubbed compare, real build, crop-resize chain, checker and reference files) -- the
  behaviours the finding says were untested, including the timeout classification the
  first finding exposed. The bounded-step tuple in
  `test_smoke_bounds_every_step_that_can_block` was deliberately left without `compare`:
  this repo's test-quality rule keeps new assertions off source-text matching, and the
  bounding property is recorded here instead -- the recipe runs the comparison under
  `timeout -k 5 <seconds left>` at its "remaining the reference comparison" step, as
  the finding describes, and the Makefile comment now names it among the bounded steps.