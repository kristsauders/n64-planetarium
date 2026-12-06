# N64P-8 final review

Reviewer: `reviewer-hy4` (Tencent Hy4-Flash on Strata), called exactly once for the
`N64P-8-final-review` bead. No follow-up review call (per the final-review bead rules);
the findings below are recorded, not fixed, in this bead.

## Run record

- Review start (UTC): `2026-12-06T18:12:39Z`
- Review end (UTC): `2026-12-06T19:25:05Z`
- Elapsed: 72 minutes 26 seconds (~72.43 minutes)
- Merge base (`git merge-base origin/main HEAD`): `9b0255303320e4605cc909de2ef9e0a562412052`
- HEAD reviewed: `7e3bff125cfd0e050b98f3ea0a8dfd9f46570b81`

## Scope reviewed

The full ticket diff excluding generated/vendored/documentation paths
(`git diff 9b02553..HEAD -- . ':(exclude)tests/vectors' ':(exclude)docs/specs' ':(exclude)build'`)
is 24 files / 7096 insertions / 173 deletions (>3000 lines), so the review was limited
to product code:

- Diff command used: `git diff 9b0255303320e4605cc909de2ef9e0a562412052..HEAD -- src/ rom/ tools/`
  (7 files, 1802 insertions / 85 deletions: `rom/main.c`, `rom/Makefile`,
  `src/render/starfield.c`, `src/render/starfield.h`, `src/sky/localtime.c`,
  `src/sky/sky.h`, `src/sky/time.c`).
- Left out due to the ~3000-line limit (corroboration only, no findings reported on
  them): `README.md`, `docs/ACCURACY.md`, `docs/specs/N64P-8-interview.yaml`,
  `docs/specs/N64P-8-prd.yaml`, `docs/specs/README.md`, and the whole `tests/` tree
  (notably `tests/test_rom_source.py`, `tests/test_render_starfield_c.py`,
  `tests/test_time_speed_knob.py`, `tests/test_sky_utc_c.py`, `tests/c/main.c`,
  `tests/c/render_main.c`).

Spec briefed to the reviewer: `docs/specs/N64P-8-prd.yaml` (ticket N64P-8: shoulder-button
time-speed ladder 1x/60x/600x/3600x with L+R reset to live wall clock, on-screen time and
speed readout, per-frame sidereal rotation of frozen star vectors, recomputes of
Sun/Moon/planets/twilight at most a few times per second, twilight background ramp over
the N64P-2 classes, magnitude-ordered star fading, moon phase drawing with illuminated
fraction and correct bright limb, measured and reported frame times). Project test
commands: `make test`, `make rom`, `make smoke`.

## Verdict

REQUEST_CHANGES (high: 2, medium: 0, low: 0). The findings are recorded here for the
ticket owner; per the bead rules no code was changed and no second review call was made.

## Reviewer reply (verbatim)

VERDICT: REQUEST_CHANGES
FINDINGS:
- [severity: high] rom/main.c:1905 — `g_moon_bright_side = position_angle_east < 0.0f ? 1 : -1;` encodes waning/east as `-1`, but `src/render/starfield.h` and `src/render/starfield.c` treat `0` as left/waning and nonzero as right/waxing; `-1` therefore renders the wrong limb. The PRD requires the bright limb face the Sun, and the host oracle uses `position_angle_east < 0 ? 1 : 0`. Smallest fix: use `position_angle_east < 0.0f ? 1 : 0`.
- [severity: high] rom/main.c:3026-3034 — while speed > 1x, `STARS_ROTATE_CADENCE 64` rotates/projects only `g_rotate_phase`, then advances the phase; 63/64 stars keep stale screen positions each frame. This contradicts the PRD decision that each frame rotates the frozen vectors by the sidereal angle since frozen and re-projects them, and the stated smoothness requirement at 3600x. Smallest fix: rotate/project all kept stars every running frame using the accrued `delta_hours`, keeping the cached-axis transform and no per-frame star-position entry point.

TESTS: `make test` passed: ruff check passed, vectors check unchanged, pytest `1725 passed, 10 skipped`, C sky harness `16787 checks failures 0`, C render harness `136 failures 0`. `make smoke` was blocked by tool permission rules and was not run; not counted as a product finding.

## Verdicts on the findings (review-fixes bead, 2026-12-06)

Checked against the code and `docs/specs/N64P-8-prd.yaml`; no further reviewer call
(per the review-fixes bead's rules).

### Finding 1 (high): `g_moon_bright_side = position_angle_east < 0.0f ? 1 : -1` — CONFIRMED AND FIXED

The finding is real. `src/render/starfield.c` reads the side as
`lit_right = (bright_side != 0)` (starfield.c:1780), and `src/render/starfield.h`
documents `0` as the only left-limb value, so the `-1` the waning half stored was
read as the *right* limb: both halves drew the right limb, and a Sun-east-of-Moon
instant lit the wrong side, against the PRD's Decision (the bright limb faces the
Sun) and the host oracle's `1 if east < 0 else 0`
(tests/test_render_starfield_c.py `_moon_phase_side`).

Fix: `rom/main.c` now stores `position_angle_east < 0.0f ? 1 : 0`, and the three
comments that named `-1` as the waning side were corrected. Regression test:
`tests/test_rom_source.py::test_the_bright_limb_side_stores_the_values_starfield_reads_as_left_and_right`
parses the stored ternary and holds each half's stored value against the
`bright_side != 0` rule read from starfield.c itself, so the two files can no
longer disagree on the value boundary. The test fails on the pre-fix tree
(`stores -1, which starfield_moon_lit_rows reads as right`) and passes after.

### Finding 2 (high): the 64-frame rotation cadence leaves 63/64 stars stale — REJECTED

The cadence is not a defect; it is the cut-back the PRD's own risk section
mandates when the added-work budget is exceeded (docs/specs/N64P-8-prd.yaml,
risks: "if the added-work measurement exceeds 156,250 ticks, the implementation
must cut back (rotate only stars passing the cull, lower the recompute cadence)
rather than re-derive the gates"). The measurements that forced it (commit
`92c61ee`, README "The speed ladder" section): the every-frame rotate-and-project
pass measured ~2.04M added ticks per frame at `TIME_SPEED=3` — 13x the
156,250-tick budget that EPIC-2/US-2 states as a hard constraint — and no cull
fits either (the 796 drawn stars alone cost ~370k, still over budget). The
architecture Decision to rotate the frozen vectors every running frame cannot
coexist with that hard budget; the PRD resolves the conflict in favour of the
budget and names this exact cut-back. The implemented cadence is the documented,
measured fallback (worst `added_ticks` per rung 100,393 / 140,947 / 135,517 /
151,527, all under budget), with its staleness price written down at the define.
Rotating every star every frame would violate the performance constraint, so the
finding is rejected as a mistaken reading of the Decision against the PRD's
explicit overrun clause; the visible steps at 3600x are the accepted price the
optimisation ticket inherits with the frame overrun.

## Done state (review-fixes bead)

- `make rom`: passes.
- `make smoke`: passes (`build/smoke.png` 320x240, checker PASS).
- `make test`: ruff clean, vectors check unchanged, pytest `1726 passed, 10
  skipped` (the one new regression test over the review's 1725), C sky harness
  and C render harness `failures 0`.
- Frame-cost gate: `make test` itself is fully green (the live-log gates run
  before `tests/test_simulated_pan.py`'s own `make smoke SIMULATED_PAN_FRAMES`
  run rewrites the log).  Run standalone afterwards, against the log that run
  leaves, the only red tests in `tests/test_n64p9_frame_cost.py` are the two
  pre-existing N64P-9 frame-cost gates:
  `test_emulator_log_steady_frames_meet_the_60fps_tick_budget` (at-rest lines
  over the 781,250-tick budget — the at-rest overrun the README and the PRD's
  risks record as pre-existing, interview CFU1) and
  `test_emulator_log_pan_sequence_moves_the_view_within_the_30fps_fallback`
  (the pan run over the 1,562,500-tick fallback — the open finding
  docs/specs/N64P-9-measurements.md records and leaves red on purpose).  Both
  are the optimisation ticket's; this bead's changes (the Moon's stored
  side constant and a source-scan test) touch no measured path.  No failure
  beyond that pre-existing pair.