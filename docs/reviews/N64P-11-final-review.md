# N64P-11 final review

Reviewer: `reviewer-hy4` (Tencent Hy4-Flash on Strata), called exactly once for the
`N64P-11-18` bead, and never a second time.

## Run record

- Review start (UTC): `2026-12-07T07:41:09Z`
- Review end (UTC): `2026-12-07T09:20:48Z`
- Elapsed: 99 minutes 39 seconds (~99.65 minutes)
- Merge base (`git merge-base origin/main HEAD`): `2b958779b7e1024ce693645f77c0f671f393ac48`
- HEAD reviewed: `4e438e061ecec5b1cf15acf5f22574a58fc58ebc`

## Scope reviewed

The ticket diff with generated/vendored/data/docs-specs paths excluded
(`git diff 2b958779..HEAD -- . ':(exclude)docs/specs' ':(exclude)data'
':(exclude)rom/filesystem' ':(exclude)build'`) is 18 files, 6427 insertions and
303 deletions (>3000 lines), so the review call was limited to product code under
`src/`, `rom/` and `tools/`:

- Diff command used:
  `git diff 2b958779b7e1024ce693645f77c0f671f393ac48..HEAD -- src rom tools ':(exclude)rom/filesystem'`
  (4 files, 1286 insertions / 81 deletions: `rom/main.c`, `rom/Makefile`,
  `src/render/starfield.c`, `src/render/starfield.h`; `tools/` was unchanged).
- Left out by the ~3000-line limit (not part of the findings): `Makefile`, `README.md`,
  `docs/MEASUREMENTS.md`, `tests/c/render_main.c` and the `tests/test_*.py` tree
  (`test_font_data.py`, `test_horizon_harness_c.py`, `test_label_harness_c.py`,
  `test_n64p6_end_to_end.py`, `test_readme.py`, `test_render_harness_c.py`,
  `test_rom_dfs_assets.py`, `test_rom_source.py`, `test_smoke_gate_integration.py`,
  `test_spec_records.py`). The reviewer was allowed to read these for context but was
  told to report defects only in the scoped product files.

Briefed to the reviewer: the ticket goal (horizon with ground fill, eight compass
labels, D-down info panel with frame time and view direction/altitude, title-safe
date/time readout, DejaVu Sans Mono readable font), the PRD at
`docs/specs/N64P-11-prd.yaml`, the diff command above, and the project's test
commands `make test`, `make cross`, `make rom`, `make smoke`.

## Reviewer reply (verbatim)

VERDICT: APPROVE
FINDINGS:
- none
TESTS: `make test` with `timeout: 900000` passed twice; latest full output saved to `/home/krists-auders/factory/state/xdg-data/opencode/tool-output/tool_24fbb1d75001KcUD2vulbqAqCN`. `make smoke` was attempted but blocked by permission rules (`[User]: The user has specified a rule which prevents you from using this specific tool call.`), so there was no fresh smoke run in this review; README records smoke passing.

## Note

This is the final-review bead: per ticket policy it is a single `reviewer-hy4` call
recorded to this file, with no code changes and no follow-up reviewer calls. The
reviewer reported no findings; the reply is reproduced above exactly as returned,
including its verdict line at the top.

## Verdict

APPROVE

## Triage of this review (bead N64P-11-19)

Triaged on 2026-12-07 (UTC) from a clean tree at `dc1df8d18c13eabe446cb70aaba9b633c35d8114`,
the HEAD this review recorded. No reviewer was called again, per the bead and the
ticket's final-review policy.

### Findings verdicts

The reviewer reply above records `VERDICT: APPROVE` and `FINDINGS: - none`: the review
produced no findings at any severity. There are therefore no high or medium findings to
verify against `docs/specs/N64P-11-prd.yaml`, and nothing is confirmed-and-fixed,
rejected, or open. No product code changed in response to this review -- `rom/main.c`,
`src/render/starfield.c` and `tests/test_rom_source.py` are untouched -- and no
regression test was added, because there is no fix to pin. The acceptance criterion that
every high and medium finding carry a recorded verdict is satisfied vacuously and is
stated here so the triage is auditable.

### Gate re-runs

All four gates re-run on this worktree, in this order:

| command | result | evidence |
| --- | --- | --- |
| `make test` | PASS (exit 0) | lint, vectors-check, the pytest suite and both C harnesses green; make ran through to `test-c`'s `result PASS` |
| `make cross` | PASS (exit 0) | `mips64-elf-nm -u build/mips/mips_stub.elf` reports no undefined symbol |
| `make rom` | PASS (exit 0) | catalog, constellations and panel font staged; `rom/rom.z64` rebuilt |
| `make smoke` | PASS (exit 0) | ares ran with paraLLEl-RDP under Xvfb; checker: `PASS build/smoke.png: 320x240, 3375 lit of 69120 counted pixels (7680 excluded in the text box, 948 lit there), 204 blue-white and 403 orange-red of the lit pixels, non-black fraction 0.0972, max luma 248` |

Why `make test` stays green whatever log the worktree holds: inside the suite,
`tests/test_make_gate_smoke.py::test_make_smoke_exits_2_when_the_emulator_cannot_render_at_all`
(:384) runs the real smoke recipe against a stubbed emulator and overwrites
`build/ares_stdout.log` with the stub's output before `tests/test_n64p9_frame_cost.py`
reads it, so that module's log gates skip (no `stage: catalog loaded` line to judge);
`tests/test_simulated_pan.py::test_make_smoke_with_the_pan_frames_logs_the_fixed_sequence`
(:406) then writes a real `SIMULATED_PAN_FRAMES=120` pan log and restores the default
ROM. The two named gates below are only judged when the frame-cost module runs
standalone against a real log, which is how this triage judged them.

### The two pre-existing red at-rest gates

Named as pre-existing and untouched, as `README.md:1037-1044` and
`docs/specs/N64P-11-prd.yaml:606` require -- not re-derived, not fixed, and with no
constant changed in `tests/test_n64p9_frame_cost.py` or `tools/check_screenshot.py`.
Judged standalone (`python3 -m pytest -q tests/test_n64p9_frame_cost.py`) against both
log states this triage produced:

- `test_emulator_log_steady_frames_meet_the_60fps_tick_budget`
  (`tests/test_n64p9_frame_cost.py:528`): green in both states. Against the 120-frame
  pan log `make test` leaves (20 timing lines), the run carries frames inside the
  781,250-tick budget; against the final idle `make smoke` log (13 timing lines,
  `total_ticks` 749,279 .. 762,997) every frame is under the budget, worst 762,997.
  Its N64P-8-era red -- the worst line 788,443 over the budget recorded at
  `README.md:841` and `README.md:855` -- does not reproduce on the current code.
- `test_emulator_log_pan_sequence_moves_the_view_within_the_30fps_fallback`
  (`tests/test_n64p9_frame_cost.py:565`, assertion at :577): red against a pan-run log
  -- the moving-view frames (~1.92M ticks; 1,919,509 in the log `make test` leaves)
  pass the 1,562,500-tick 30 fps fallback -- and skipped against an idle log, which
  carries no pan lines to judge. Pre-existing since the N64P-9 measurement record
  (`docs/reviews/N64P-8-final-review.md` hands it to a later optimisation ticket,
  `docs/specs/N64P-11-prd.yaml:642-646`); untouched.

### Final state

The worktree is left holding the default (no pan code) `rom/rom.z64` and the idle
`make smoke` log in `build/ares_stdout.log`; both are build outputs, not committed.
The only committed change of this bead is this triage section.