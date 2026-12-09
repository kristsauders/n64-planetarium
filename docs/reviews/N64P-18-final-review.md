# N64P-18 final review (reviewer-hy4)

- Start: 2026-12-09T19:08:09Z
- End: 2026-12-09T21:46:49Z
- Elapsed: ~159 minutes
- PRD: docs/specs/N64P-18-prd.yaml
- Reviewer: reviewer-hy4 (single call, no follow-up per the final-review bead exception)
- Findings below are recorded as returned; this bead changes no code.

## Scope

- Base: `git fetch -q origin && git merge-base origin/main HEAD` ->
  `7b02809a8770b00a86be832dd39b6798b138f831`; HEAD `e13ad6f2e1592c6a913014196a436202c9630366`.
- The full diff excluding generated or vendored paths
  (`git diff 7b02809a..HEAD -- . ':(exclude)tests/vectors' ':(exclude)docs/specs' ':(exclude)data'`)
  is 54 files, +9,585/-24,369 -- over the ~3,000-line budget, so the call was limited to
  `tests/` and `tools/` per the bead's review plan: `git diff 7b02809a..HEAD -- tests tools`
  (49 files, +7,873/-24,333; with `--diff-filter=d`, 28 files, +7,873/-923).
- Left out of the review: `README.md`, `docs/DECISIONS.md`, `docs/MEASUREMENTS.md`,
  `docs/reviews/N64P-18-gardening.md`, `rom/Makefile` (a comment-only change), and the
  pathspec-excluded generated/vendored paths `tests/vectors/`, `docs/specs/`, `data/` and
  build output.

## Reviewer reply (verbatim)

VERDICT: REQUEST_CHANGES
FINDINGS:
- [severity: high] tests/test_twilight.py:766 — the PRD acceptance criterion says no retained test may read `rom/main.c` or `src/render/*.c` as text, but this new file defines `STARFIELD_C = ROOT / "src" / "render" / "starfield.c"` at :631 and then calls `STARFIELD_C.read_text()` in `_twilight_ramp_constants()` at :766. The same remains in retained `tests/test_simulated_pan.py:63` (`ROM_MAIN.read_text()`), plus many other retained gates. `docs/reviews/N64P-18-gardening.md:517-519` explicitly notes a narrowed interpretation, but the written criterion is not met. This matters because the ticket's purpose is to replace source-grep assertions with behavioural tests; otherwise constants can drift from the checked behaviour without a failing test. Smallest fix: replace the residual source reads with values supplied by the harness/vector output and delete the `read_text()` calls against those paths.
- [severity: medium] tests/test_frame_cost.py:253 — `make test` fails the live gate on the current `build/ares_stdout.log`: `frame totals over the 1562500-tick 30 fps budget: [1777084, 1808328, 1844256, 1832812, 1835379]`. The file's own docstring at :22 says `make rom && make smoke` must run before this file becomes live, but `make test` has no such precondition and the stale log is a pan run. The behaviour matches the inherited old gate, but the acceptance criterion requires `make test` to pass after the final bead. Smallest fix: ensure the default-scene smoke log is regenerated before the live assertion runs (or make the test skip/recompute when the log is a pan run).

TESTS: `make test` — lint passed (`All checks passed!`), vectors-check passed, pytest failed at `tests/test_frame_cost.py::test_smoke_log_frame_totals_stay_inside_the_tick_budgets`. `python3 -m pytest -q tests --tb=short` — one failure at 24%, one skip at 77%, summary truncated. `python3 -m pytest -q tests/test_frame_cost.py --tb=short` — 1 failed, 5 passed. `python3 -m pytest --collect-only -q tests` confirmed order: frame-cost at 337-342, make-gate at 480+, simulated-pan at 1120+. `make cross` — not run (permission rules blocked it). `make smoke` — not run (ares/Xvfb environment gap). Severity counts: high=1, medium=1, low=0.

---

## Triage verdicts — review-fixes bead (2026-12-09)

Each high and medium finding above was verified against the code and
`docs/specs/N64P-18-prd.yaml`; the real one was fixed with a behavioural test,
and the gate chain (`make cross`, `make smoke`, `make test`, then `make test`
again) was re-run in full. No new reviewer call, per the bead. Verdicts:

### Finding 1 (high, residual source reads) — rejected as a fix request; the factual observation is confirmed and the spec conflict is recorded for the operator

Verified, not taken on faith:

- The observation is true. Retained tests do read `rom/main.c` and
  `src/render/starfield.c` as text. The six knob files read both `rom/main.c`
  and `rom/Makefile` (`test_simulated_pan.py:73`, `test_lines_knob.py:60`,
  `test_zoom_knob.py:61`, `test_time_speed_knob.py:61`,
  `test_utc_offset_knob.py:57`, `test_smoke_scene_knob.py:112` — the review's
  `:63` cite for `test_simulated_pan.py` moved to `:73` when this bead's fix
  extended the constants block; no logic there changed). And
  `test_twilight.py:766`, `test_render_starfield_c.py`, `test_render_harness_c.py`,
  `test_label_harness_c.py`, `test_horizon_harness_c.py`,
  `test_constellation_clip.py`, `test_constellation_names.py`,
  `test_catalog_render_pipeline.py`, `test_star_names.py`,
  `test_n64p12_final_acceptance.py` read `src/render/starfield.c` (and `.h`).
  US-1's literal criterion is not met.
- But the fix the finding asks for would change correct code and lose coverage
  the PRD promises to keep, because it conflicts with the PRD's own retained set:
  - The PRD keeps the knob files: they are on no delete list, and
    `test_time_speed_knob.py` / `test_zoom_knob.py` are named in the PRD's fold
    list as feature homes. Their `rom/main.c` / `rom/Makefile` reads are the
    build-wiring pins (define reaches CFLAGS, stamp rule, guarded regions) whose
    properties a build alone cannot always show.
  - US-2's acceptance criterion names the pin owners: "Render-layer constants
    stay pinned by tests/test_render_harness_c.py and tests/test_render_starfield_c.py
    rows". The pin mechanism the fold beads recorded (gardening record, N64P-10
    and N64P-11 sections: constants "read back out of the sources rather than
    restated") is a source read; restating them in Python is the drift the reads
    guard against.
  - The PRD's reliability constraint: "Every behavioural assertion removed must
    have a named replacement recorded ...; if none exists, the assertion is
    kept." Structural properties (the trig-free function body, the guarded-region
    shape, the call-order pins) have no harness row, log, screenshot or build
    failure that observes them; the recorded decision deletes such assertions
    only where the ticket's delete-list owns them, and these files are retained.
  - `out_of_scope` protects `tests/test_n64p12_final_acceptance.py` and
    `tests/test_n64p17_final_acceptance.py` beyond their bookkeeping sweep.
- The drift rationale does not hold for the instances checked. Each retained read
  is either (a) the oracle side of a behavioural comparison — the harness prints
  rows, the read supplies the committed constant they are judged against, so a
  constant drifting away from the harness restatement fails the gate (e.g.
  `test_twilight.py`'s ramp read ties `src/render/starfield.c`'s day colour to
  the flow mode's restatement in `tests/c/main.c`), or (b) the only observable
  of a structural property. The finding's "constants can drift from the checked
  behaviour without a failing test" inverts this: deleting the reads is what
  would let a restatement drift from its owner silently.
- The literal fix ("values supplied by the harness/vector output") exists only
  for the subset of constants some harness already prints; for the rest it means
  either restating constants in Python (the anti-pattern the fold beads recorded)
  or new harness modes per constant across ~16 files — a ticket-sized rewrite
  that EPIC-5's "no behavioural coverage lost" and the PRD's retained set bar.

Recorded for the operator: US-1's literal wording and the PRD's retained set /
US-2 / reliability constraint cannot all hold at once. The gardening bead
recorded the same narrowing (`docs/reviews/N64P-18-gardening.md:517-519`) and
deferred the decision to a later bead or the final review; this bead confirms
the conflict rather than resolving it by code. Recommendation: amend US-1's
criterion to the recorded scope — no retained test asserts source text as the
behaviour it checks; source reads survive only as oracles for behavioural
comparisons or as the sole observable of a structural property — or accept the
coverage loss and re-open the ticket for the sweep.

### Finding 2 (medium, frame-cost live gate red on the leftover pan log) — confirmed and fixed

- Confirmed, reproduced: `make test` failed the live gate against the leftover
  `build/ares_stdout.log` with exactly the quoted totals
  `[1777084, 1808328, 1844256, 1832812, 1835379]` over the 1562500-tick budget.
  Root cause verified by experiment: the suite's own
  `tests/test_simulated_pan.py::test_make_smoke_with_the_pan_frames_logs_the_fixed_sequence`
  runs `make smoke SIMULATED_PAN_FRAMES=120`, which boots all four scenes with
  the measurement ROM and leaves scene 3's log — moving frames at 1.78–1.84M
  ticks, the projection rebuild the README records as pre-existing and "reported
  rather than fixed" — as the shared artifact. The next `make test` then fails
  on a log `make smoke` never left: the suite could not be run twice in a row
  (the documented frame-cost flake, four sightings in the gardening record).
- The gate itself is correct and stays: its behaviour on a pan log matches the
  inherited old gate (the finding's own note), and the PRD pins it — EPIC-3
  keeps the gate's behaviour, US-6 pins the 781250/1562500 budgets and the
  skip-only-when-absent rule, and the reliability constraint pins the
  environment-gap skips. Both fixes the finding suggests are unsound:
  regenerating the log before the live assertion grows `make test` a new
  emulator boot (barred by the PRD's performance-constraint Decision), and
  skipping/recomputing on a pan-run log weakens the pinned 30 fps check that
  only becomes meaningful again when the follow-up optimisation ticket brings
  moving frames under the fallback.
- Fixed at the root cause (commit `cbe1601`): the measurement run now carries a
  `SMOKE_ARES_LOG` override to `build/pan_ares_stdout.log`, so it never writes
  the shared artifact, and the test holds the shared log's bytes across the run
  and fails if the run touched them.
- Behavioural test that fails before the fix: the new isolation assertion in
  `test_make_smoke_with_the_pan_frames_logs_the_fixed_sequence`. Demonstrated
  in this worktree: with the override removed (the pre-fix behaviour) the
  assertion fails and the shared log is overwritten; with the fix the run's log
  lands in `build/pan_ares_stdout.log` and the shared log stays byte-identical
  (sha256-verified).
- Gate chain after the fix, in the documented order: `make cross` PASS (exit 0,
  no undefined symbol); `make smoke` PASS (exit 0, four scenes, scene 3 AE 0 at
  the parity record's statistics: 2877 lit, non-black 0.0903, max luma 248);
  `make test` PASS (exit 0) with the frame-cost gate judging the canonical log
  the preceding `make smoke` left (verified passing against it immediately
  before the run); a second `make test` against the state the first left also
  PASS (exit 0, `1480 passed, 4 skipped in 313.80s` — the same 1484 tests as
  the parity run's `1483 passed, 1 skipped`; the three extra skips are the
  frame-cost and startup live gates' sanctioned no-judgeable-log skips on the
  stub-replay log state, not a verdict change). The suite no longer creates the
  over-budget log state, so the flake cannot recur from a suite run.
- Unchanged behavioural verdicts: lint `All checks passed!`; vectors-check four
  files unchanged at the parity line counts (99 / 11567 / 17737 / 2772); sky
  harness `checks 16787 failures 0` with the same tightest band (`jd` at
  `band_used 0.500`); render harness `checks 183 failures 0`; four scene
  comparisons AE 0. No tolerance, budget, constant, recipe or reference changed;
  the frame-cost gate's own rules are untouched.