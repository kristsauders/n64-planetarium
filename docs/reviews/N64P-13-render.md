# N64P-13 render-layer review record

## Header

| Field | Value |
| --- | --- |
| Ticket | N64P-13 |
| Review doc date | 2026-12-04 (UTC) |
| Reviewer model | reviewer-hy4 (subagent `reviewer-hy4`, single call, no retry, no split) |
| Reviewer session id | ses_dc1cf9da5ffeeg3rkl1c5hsNfQ |
| Review start (UTC) | 2026-12-03T23:14:40Z (epoch 1796339680) |
| Review end (UTC) | 2026-12-04T00:10:52Z (epoch 1796343052) |
| Wall time | 3372 seconds elapsed (56 min 12 s wall clock) |
| Files reviewed | src/render/starfield.c, src/render/starfield.h, rom/main.c |
| Governing specs | docs/specs/N64P-3-prd.yaml, docs/specs/N64P-5-prd.yaml, docs/specs/N64P-9-prd.yaml |
| Command in brief | `make test` |
| Raw reviewer record | docs/reviews/N64P-13-reviewer-raw.md |
| Render diff reviewed by the reviewer | `git diff a8fe74c HEAD -- src/render/starfield.c src/render/starfield.h rom/main.c` |

Wall time is reported, never a gate (PRD performance_constraints: under 45 minutes is good,
up to 2 hours acceptable). 3372 s is beyond the 45-minute "good" mark and within the 2-hour cap,
so the ticket proceeds with the returned verdict.

## Findings

Findings are transcribed verbatim from the reviewer response, trimmed to
severity / file:line / why / minimal fix.

### Finding 1 — `RECORDED_TICKETS` omits N64P-13, so `make test` is red

- Severity: medium
- File:line: tests/test_spec_records.py:35
- Reviewer's reason (why, verbatim):
  `RECORDED_TICKETS` still lists only `N64P-3`, `N64P-4`, `N64P-9`, `N64P-5` while
  `.ticket/prd.yaml` and `.ticket/interview.yaml` now declare `N64P-13`; the byte-comparison
  loop therefore skips both artifacts, `checked` stays 0, and `make test` fails at
  `tests/test_spec_records.py:191`, leaving the required gate red.
- Reviewer's minimal fix (verbatim):
  add `N64P-13` to `RECORDED_TICKETS` plus matching `EXPECTED_SUMMARY`, `EXPECTED_TITLE` and
  `RECORDED_SHA256` entries, or drive the loop from the artifacts' declared `ticket_id`.

### Reviewer test evidence (verbatim)

- `TESTS:` `make test` initially timed out after 120s; rerun with 300000ms timeout: lint passed,
  vectors-check passed, pytest reported `1 failed, 1272 passed, 9 skipped` with the same failure
  at `tests/test_spec_records.py:191`. Focused
  `python3 -m pytest -q tests/test_spec_records.py tests/test_render_starfield_c.py tests/test_constellation_clip.py`:
  `1 failed, 76 passed`. I reviewed `git diff a8fe74c HEAD -- src/render/starfield.c src/render/starfield.h rom/main.c`
  and found no render-layer functional defect.

The reviewer reported no finding against src/render/starfield.c, src/render/starfield.h or
rom/main.c. There is therefore nothing to triage in the render layer, and no render-layer fix
bead follows from this review.

## Verdicts

### Finding 1 — verdict: confirmed

One-line justification: the gate is red for exactly the reason the reviewer states — the code in
the cited range plainly contradicts the ticket's own requirement that `make test` passes.

Verified against the code (read-only checks, no code changed):

- tests/test_spec_records.py:35 — `RECORDED_TICKETS = ("N64P-3", "N64P-4", "N64P-9", "N64P-5")`;
  `N64P-13` is absent, as are entries in `EXPECTED_TITLE` (tests/test_spec_records.py:59-64) and
  `RECORDED_SHA256` (tests/test_spec_records.py:68-77).
- `.ticket/prd.yaml:2` declares `ticket_id: N64P-13`, so `_artifact_ticket()`
  (tests/test_spec_records.py:165-172) returns `N64P-13` for both present artifacts and the
  `!= ticket` guard at tests/test_spec_records.py:184 `continue`s on all four loop iterations;
  `checked` stays 0 and `assert checked` at tests/test_spec_records.py:191 fails.
- Reproduced in this worktree: `python3 -m pytest -q tests/test_spec_records.py` →
  `1 failed, 23 passed`, FAILED
  `tests/test_spec_records.py::test_spec_copies_are_identical_to_the_ticket_artifacts_while_present`
  at line 191 with `assert 0`.

Verified against the governing specs / PRD:

- The ticket's reliability_constraints require "make test (lint, vectors-check, pytest, test-c),
  make rom and make smoke pass when the ticket is Done" (.ticket/prd.yaml:93-94), and
  test_spec_records.py:176 documents the acceptance criterion as
  "cmp .ticket/<artifact> docs/specs/<copy>". A present `.ticket/` artifact plus committed
  `docs/specs/README.md` row (docs/specs/README.md:11) and byte-identical copies, with no
  `RECORDED_TICKETS` entry, is an inconsistent state, not a spec conflict.
- Evidence that the reviewer's minimal fix is sufficient and touches no constant:
  `cmp .ticket/prd.yaml docs/specs/N64P-13-prd.yaml` and
  `cmp .ticket/interview.yaml docs/specs/N64P-13-interview.yaml` both report byte-identical;
  digests `599fde48…f1b31e` (prd) and `515111d8…298df` (interview) match the values recorded by
  the setup profile. `docs/specs/README.md:11` already carries the N64P-13 row with its title and
  summary, so `test_specs_readme_lists_every_recorded_ticket`
  (tests/test_spec_records.py:96-99), `test_index_row_titles_and_summaries`
  (tests/test_spec_records.py:130-134) and `test_every_indexed_ticket_has_both_spec_copies`
  (tests/test_spec_records.py:137-142) already pass for N64P-13.
- Out of this bead's and the render layer's scope: the fix lives in tests/test_spec_records.py,
  not in src/render/ or the render callers in rom/main.c. It changes no spec constant and no
  smoke threshold, so it is a host-side gate fix, not an "open: needs owner decision" conflict.
  It is left unfixed here; the ticket's gate-preservation step applies it.

### Reviewer's render-layer statement — verdict: confirmed-consistent with the specs (no finding to triage)

One-line justification: the render-layer constants the reviewer was briefed on match their
governing spec passages, so the reviewer's "no render-layer functional defect" statement is
consistent with an independent constant-by-constant check.

| Constant | Code | Spec passage | Result |
| --- | --- | --- | --- |
| FOV | src/render/starfield.c:92-93 `STARFIELD_FOV_X_DEGREES 90.0f`, `STARFIELD_FOV_Y_DEGREES 67.5f` | docs/specs/N64P-3-prd.yaml:86 "Gnomonic projection: 90 deg horizontal x 67.5 deg vertical on 320x240" | matches |
| Magnitude size bounds | src/render/starfield.c:109-110 `STARFIELD_SIZE_MIN 1.0f`, `STARFIELD_SIZE_MAX 3.0f` | docs/specs/N64P-3-prd.yaml:88 "Magnitude mapping: monotonic, 1-3 px"; :237 "size confined to 1..3 px over packed range" | matches |
| Cull | src/render/starfield.c:108 `STARFIELD_CULL_DEGREES 90.0f`, :136 `STARFIELD_CULL_FORWARD_EPSILON 1e-6f` | docs/specs/N64P-9-prd.yaml:97-98 "project one precomputed unit vector through that basis into star_screen with the same cull"; docs/specs/N64P-5-prd.yaml:74 "whole-segment skipping only for endpoints that are culled (behind the view) or below the horizon" | matches |
| Guard band | src/render/starfield.h:209-212 `-1000.0f / 1320.0f / -1000.0f / 1240.0f` | docs/specs/N64P-5-prd.yaml:78 "within a guard band (e.g. -1000..1320 x, -1000..1240 y; name the constant)" | matches |
| Line colour / width | rom/main.c:196-198 `STARS_LINE_R 56`, `STARS_LINE_G 68`, `STARS_LINE_B 96`; :204 `STARS_LINE_HALF_WIDTH 0.5f` | .ticket/prd.yaml:75-77 "Constants to hold to spec: … STARS_LINE_R/G/B and STARS_LINE_HALF_WIDTH in rom/main.c" | unchanged in this ticket |

## Open (needs owner decision)

None. No reviewer finding requires a spec constant (FOV, SIZE_MIN/MAX, CULL epsilon,
GUARD_BAND bounds, STARS_LINE_*) or a smoke threshold to change, so nothing is parked here and
no code or test change is attached to an open finding.

Recorded for completeness, as a pre-existing spec ambiguity rather than a reviewer finding
(the PRD lists it under risks, "Unresolved contradiction: N64P-9 measurements target a tick
budget while N64P-5 records the lines-on moving frame as over budget"): the lines-on simulated
pan frames (1661954..1713529 ticks) exceed the 1562500-tick budget in
tests/test_n64p9_frame_cost.py:559-574, which docs/specs/N64P-9-measurements.md records as an
open finding for a follow-up ticket. Gate impact: `tests/test_n64p9_frame_cost.py` turns red if
`tests/test_simulated_pan.py` rewrites build/ares_stdout.log with a lines-on run; the documented
recovery (`make smoke SIMULATED_PAN_FRAMES=120 LINES=0`) changes no tracked file. No constant was
changed here.

## Constants untouched (review-only stage)

- `git diff --stat 7c05e8d HEAD` (the N64P-13 ticket commits only) touches
  `docs/reviews/N64P-13-reviewer-raw.md`, `docs/specs/N64P-13-interview.yaml`,
  `docs/specs/N64P-13-prd.yaml` and `docs/specs/README.md` — 4 files, 534 insertions, and no
  source file.
- `git diff 7c05e8d HEAD -- tests/test_spec_records.py` is empty; the cited file was last changed
  by the N64P-5 commits, so the confirmed finding is still open in code at this stage.
- `src/render/starfield.h` holds only the guard-band `#define`s (lines 209-212) and
  `src/render/starfield.c` holds the FOV / cull / size `#define`s (lines 92-136), all at the spec
  values in the table above; `STARS_LINE_*` in rom/main.c:196-204 are unchanged.

## Gate results observed for this record

- `python3 -m pytest -q tests/test_spec_records.py` → `1 failed, 23 passed` (the confirmed
  Finding 1 failure at tests/test_spec_records.py:191).
- `python3 -m pytest -q tests/test_render_starfield_c.py tests/test_catalog_render_pipeline.py
  tests/test_constellation_clip.py tests/test_n64p9_frame_cost.py` → 87 passed (render-layer
  gates green, consistent with the reviewer's focused run of `1 failed, 76 passed` where the only
  failure was the spec-records gate).

## Verdict line

Reviewer verdict: **REQUEST_CHANGES** (elapsed 3372 seconds wall time; a verdict was returned
within the 2-hour cap, so this is not a "no verdict" record).

Counts reported by the reviewer: 1 finding (1 medium, 0 high, 0 low); 0 render-layer functional
defects in `git diff a8fe74c HEAD -- src/render/starfield.c src/render/starfield.h rom/main.c`.

Triage counts recorded here: 1 confirmed, 0 rejected, 0 open, 0 unsure.

## Gate results

Recorded by the gate-verification bead (`verify-gates`) after the render-layer fix beads
(`fix-projection-defects`, `fix-segment-defects`) confirmed that the reviewer reported no
render-layer functional defect, so no change was made to `src/render/` or to `rom/main.c`.
Base commit before this bead: `3c23286`.

### Gate applied for Finding 1

The confirmed Finding 1 fix was applied here (it is a host-side gate fix, not a render change):
`tests/test_spec_records.py` gained `"N64P-13"` in `RECORDED_TICKETS` (line 35), the matching
`EXPECTED_SUMMARY` (lines 56-59), `EXPECTED_TITLE` (line 68) and `RECORDED_SHA256`
(lines 82-83: `599fde48…f1b31e` prd, `515111d8…298df` interview) entries, plus
`test_specs_readme_n64p13_row_is_present_and_approved` (tests/test_spec_records.py:135-142), the
row assertion that would have caught the missing entry. No existing assertion was weakened; the byte-identity and digest gates are
unchanged and now also cover N64P-13.

### `make test` — pass (exit 0)

- `lint: python3 -m ruff check src tools tests` → `All checks passed!`
- `vectors-check: python3 tools/generate_vectors.py --check` → no drift.
- `python3 -m pytest -q tests` → `1278 passed, 9 skipped in 130.55s` (was
  `1 failed, 1272 passed, 9 skipped` before the Finding 1 fix: the failure is gone and the
  N64P-13 entries add 5 collected tests — 2 digest params, 2 plain-text params and the new
  index-row test — so 1272 + 1 + 5 = 1278).
- `test-c`: `build/c/sky_harness` → `result PASS`; `build/c/render_harness` →
  `render harness checks 30 failures 0`, `result PASS`.
- `make typecheck` (independently rerun) → exit 0: `compileall -q src tools tests conftest.py`
  and `ruff check --select ANN src tools` → `All checks passed!`.

### `make rom` — pass (exit 0)

- `wrote rom/filesystem/stars.bin: 133696 bytes` — version 1, record_size 16, 8355 records,
  cutoff 6.5, 9096 read / 14 skipped for no position or Vmag / 741 fainter than 6.5.
- `wrote rom/filesystem/constellations.bin: 11904 bytes` — version 1, record_size 16,
  743 segments, 89 features, 150 lines, 893 points.
- `[DFS] build/rom.dfs`, `[Z64] rom/rom.z64` (360448 bytes). Neither the `.z64` ROM, the
  `.dfs` image nor `build/` is committed: `git status --short` after `make rom` shows only
  ` M tests/test_spec_records.py`.

### `make smoke` — pass (exit 0, no environment gap)

- `smoke: Xvfb :99 -screen 0 1280x960x24`, then `DISPLAY=:99 ares --setting Audio/Driver=None
  rom/rom.z64` (stdout → `build/ares_stdout.log`).
- No `Vulkan init failed` and no `No RDP rendering support` appears in the emulator output, so
  this is a real render pass rather than an exit-2 environment gap.
- `PASS build/smoke.png: 320x240, 1772 lit of 69120 counted pixels (7680 excluded in the text
  box, 368 lit there), non-black fraction 0.0450, max luma 248`.

### `tests/test_n64p9_frame_cost.py` — pass (no projection-cost regression)

Passes inside `make test` (it is part of the 1278 passed) and standalone
(`130 passed, 1 skipped` with `tests/test_c_source_rules.py` and `tests/test_rom_source.py`).
From the `make smoke` log (`build/ares_stdout.log`, 16 idle frames with constellation lines off):
`proj_ticks` 1032–1038 and `total_ticks` 540892–556816 per frame, i.e. well under the 1562500-tick
30 fps fallback of tests/test_n64p9_frame_cost.py:559-574 and consistent with the per-stage
baseline in docs/specs/N64P-9-measurements.md.

Related, unchanged pre-existing finding (already recorded above under "Open" as a spec
ambiguity, not a new one): a pytest run of `tests/test_n64p9_frame_cost.py` alone against a
**stale** `build/ares_stdout.log` left by an earlier lines-on simulated-pan smoke reproduces the
documented over-budget frames (`total_ticks=1661954`, FAILED at
tests/test_n64p9_frame_cost.py:571). `make smoke` regenerates the log with the lines-off idle
frames above, which is the documented recovery; `make test` (which runs the whole suite in order,
and therefore regenerates the log before that test reads it) is green either way. No constant,
threshold or assertion was changed for this.

### Source-rule tests — pass unmodified

- `tests/test_c_source_rules.py` (no forbidden includes in `src/render/`, no TODO markers):
  passes; those files were not touched in this ticket.
- `tests/test_rom_source.py` (frame-loop token order, `draw_constellations` presence): passes
  with no modification — no fix moved a render call, so no narrow update was needed.
