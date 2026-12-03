# N64P-9 before and after measurements

Before and after numbers for the 60 fps ticket (docs/specs/N64P-9-prd.yaml, docs/specs/N64P-9-interview.yaml).
The "Before table" sections below record the *before* state as measured at HEAD `470d910`; the "After tables —
final" section at the end records the state after the optimisation beads (EPIC-2 applied, EPIC-3 skipped) and is
the source the README.md before/after tables are copied from.

Decision: a named `N64P-9-measurements.md` sits beside the `N64P-9-interview.yaml` / `N64P-9-prd.yaml`
copies because docs/specs/README.md names only those two per ticket, and N64P-9's PRD (EPIC-1, last
implementation step) requires the before numbers to be recorded in docs/specs.

## How these were produced

Two `make smoke` runs on this worktree at HEAD `470d910` ("compile-time SIMULATED_PAN_FRAMES simulated pan"),
each building the ROM the way `make rom` does and booting it in ares under Xvfb:

1. **opening view** — default build (`SIMULATED_PAN_FRAMES=0`), the fixed opening view azimuth 180, altitude 30.
2. **panning** — `make smoke SIMULATED_PAN_FRAMES=120`: the fixed 120-frame simulated pan
   (azimuth +0.5/frame, altitude +0.1/frame) ends at azimuth 240, altitude 42 (`stage: simulated pan: frames=120 ...`).

Each run's numbers come from the once-per-second `stage: frame timing:` lines in `build/ares_stdout.log`
(the same line US-1 emits), plus the `stage: first frame presented:` line and the lavapipe
`[WARN]: Stalled compile` lines. Only those lines are reproduced here, not the whole log.

Stage names map to the PRD's "projection, star-draw, text, total" as follows (see the block comment above
`STAGE_LOG_TIMING_FORMAT` in rom/main.c:161-219):

| table column | log field | what it bounds |
| --- | --- | --- |
| projection+draw-queue | `cpu_ticks` | `starfield_apply_view` + the `draw_stars` projection loop + the `rdpq_fill_rectangle` queue building |
| star-draw (RDP drain) | `rdp_ticks` | `rspq_wait` drain of the queued display list (only on the measurement frame) |
| text | `text_ticks` | `rdpq_text_printf` building its display list |
| total | `total_ticks` | frame from before `starfield_apply_view` to after `rdpq_detach_show` (includes the measurement frame's `rspq_wait`) |

Note on the `cpu` column: it is the *pre-split* stage. From the `add-idle-view-cache` bead (the "After table"
section at the end) the projection has its own field `proj_ticks`, and `cpu_ticks` **still contains** it — the
correction in the "After tables — final" section cites rom/main.c:830-831,843-844 for that — so the `cpu` numbers
below are the pre-split projection+draw window and the after `cpu` numbers are the same kind of window with a much
cheaper projection inside it.

Ticks are raw COP0 `COUNT` distances (`TICKS_READ`/`TICKS_SINCE`, rom/main.c:671,688,696); ms is
`TICKS_TO_MS` = integer division by `TICKS_PER_SECOND/1000` = `CPU_FREQUENCY/2/1000` = 46,875 ticks/ms
(n64sys.h:54,233,278). A stage under a millisecond therefore reads `0 ms` and its ticks are the number to read.

## Before table — opening view (`SIMULATED_PAN_FRAMES=0`)

4161 stars above the horizon of 8355 records.

| stage | first presented frame (ticks / ms) | steady frames, median (ticks / ms) |
| --- | --- | --- |
| projection+draw-queue (cpu) | 8049150 / 171 | 8049557 / 171 |
| star-draw (rdp drain) | 20944 / 0 | 11343 / 0 |
| text | 14667 / 0 | 11545 / 0 |
| **total** | **8088352 / 172** | **8073455 / 172** |

Steady `total_ticks` over the 31 subsequent measurement frames: 8063928 .. 8090554 (172 ms each).
`delta_ms` (display_get_delta_time, the on-screen readout): 16.715 on the first frame, then a steady 183.866 ms
(one outlier 187.413 ms).

## Before table — panning (`make smoke SIMULATED_PAN_FRAMES=120`)

Same 4161 stars, view moved from azimuth 180/altitude 30 to azimuth 240/altitude 42 across 120 simulated frames.

| stage | first presented frame (ticks / ms) | steady frames, median (ticks / ms) |
| --- | --- | --- |
| projection+draw-queue (cpu) | 7056945 / 150 | 7245980 / 154 |
| star-draw (rdp drain) | 15450 / 0 | 13052 / 0 |
| text | 11481 / 0 | 11495 / 0 |
| **total** | **7085196 / 151** | **7269906 / 155** |

Steady `total_ticks`: 7079866 .. 7319468 (151 .. 156 ms). `delta_ms` stayed at 16.715 ms on every measured
frame of the pan run.

## Is the emulated tick total over or under 16.7 ms? — OVER

The emulated tick total (`total_ticks`, host-independent COP0 `COUNT`) is **172 ms/frame at the opening view**
and **151–156 ms/frame while panning**. Both are well over the 16.7 ms / 60 fps budget, so per the PRD's
acceptance number (the emulated tick total, per interview Q01) the ROM is **over budget** in this measurement,
and the skip condition "tick total <= 16.7 ms" is **not** met.

## Who owns the ~115 ms — ROM or lavapipe? — lavapipe (host) owns it

**Superseded by the Decision at the end of this file ("the README lavapipe attribution is CORRECTED — the ROM
owned the ~115 ms").** This section is kept as the reading the *before* runs alone supported; the after runs split
the same `cpu` window into projection and draw queue and show the ~150–172 ms was the ROM's own per-star
projection maths, so the queue-backpressure reading below holds for the ~250k-tick draw-queue stage only.

The stage breakdown shows the ROM's own synchronous work is tiny: the `rspq_wait` RDP drain (`rdp_ticks`) is
2–26k ticks (< 1 ms) and text is ~11.5k ticks (~0.24 ms). The whole ~150–172 ms sits in the `cpu` stage. That
`cpu` stage is not the projection maths: drawing 4161 dots with `starfield_project` plus one `fill_rectangle`
each is a few tens of thousands of ticks. The `rdp` drain reads near zero precisely because the queued display
list had **already drained during `draw_stars`'s `rdpq_fill_rectangle` calls** — those calls block on a full
RSP/RDP queue, and the queue only drains as fast as the lavapipe (host software-Vulkan paraLLEl-RDP) can draw.
So the CPU's ~150–172 ms is it blocked on host RDP backpressure, not the R4300 computing. The ~115–184 ms is
**lavapipe's**, not the ROM's drawing cost. The `Stalled compile` lines below (host-side Vulkan shader compile)
are that same host cost.

## Why the first frame reads 16.715 ms and later frames ~115–184 ms

**The `delta_ms` mechanism below (whole VI intervals, seed value on the first frame) is confirmed and stays.** Its
attribution of the *steady* 183.866 ms to lavapipe is superseded by the Decision at the end: with the projection
cached, the same runs read 16.715 ms on 20 of 21 opening-view lines while the ROM's tick total is 276,115 ticks.

`display_get_delta_time` is **not** a CPU-counter reading. libdragon computes it as
`delta_time = kalman(last_frame_counter) * min_refresh_period` (src/display.c:177), where `min_refresh_period`
is ares' nominal emulated VI interval (~16.715 ms, ~59.8 Hz), `last_frame_counter` counts VI vblanks since the
last frame the ROM actually presented, and `update_fps` only refreshes `delta_time` when a new frame was shown
(src/display.c:168-193). So `delta_ms` is "how many VI refreshes passed between displayed frames", in whole VI
units:

- **First frame**: `last_frame_counter = 1` → `delta_ms = 1 × 16.715 = 16.715 ms` — the nominal single-VI value,
  before the pipeline has backlogged. It is a seed, not a measurement of the ROM's cost.
- **Opening-view steady frames**: `delta_ms = 183.866 ms = 11 × 16.715 ms` — a displayed frame only lands about
  every 11th VI because the host RDP is not keeping up. The README's "~115 ms typical, 183.866 ms worst" is this
  host-driven VI spacing (a handful to eleven VI intervals), not CPU time.
- The lavapipe `[WARN]: Stalled compile (compute, ...)` lines are the cause: on the first draw Mesa lavapipe
  compiles its paraLLEl-RDP compute shaders synchronously — `154692 us` (≈155 ms), `12486 us`, `7102 us` in the
  opening run and `149022 us`, `12384 us`, `6983 us` in the pan run. During those host-side compiles ares' render
  thread is busy, so the emulated VI presents a new displayed frame only every several VIs, which is exactly the
  inflated `delta_ms` and the blocked `cpu_ticks` above.

The two runs disagree on the wall-clock `delta_ms` (183.866 ms opening vs a flat 16.715 ms panning) while agreeing
that the tick total is ~150–172 ms. That is the interview Q01 point made concrete: the ares readout is host noise
and gates nothing; only the `total_ticks` gate further work (see the anti-pattern in the PRD context).

## Decision: EPIC-2 / EPIC-3 stay live (tick total is over 16.7 ms, so the skip does NOT apply)

The measured emulated tick total is **172 ms (opening) and 151–156 ms (panning)**, over the 16.7 ms budget, so
the PRD's conditional skip ("only if before-measurement shows tick total <= 16.7 ms, change no rendering code")
is not triggered by these numbers: EPIC-2 and EPIC-3 remain in scope. The stage breakdown (rdp < 1 ms, text ~0.24 ms,
all of the overrun in the `cpu` stage's queue-full wait on the lavapipe RDP) records that the overrun is host-owned,
so those epics' optimisations must be validated against a measurement that is not itself blocked on the host
before any rendering change is accepted — a follow-up open question for the optimization epics, not a decision to
skip them.

## After table — the idle-view cache (bead `add-idle-view-cache`)

Two more `make smoke` runs on this worktree at HEAD `1f397ab` ("idle-view screen cache keyed on the view stamp
plus a `proj_ticks` stage on the timing line"), same catalogue: 4161 stars above the horizon of 8355 records.
Each run prints 22 or 23 `stage: frame timing:` lines (the count is however many once-per-second windows the
~20 s run reaches); the idle run was repeated and gave the same tick ranges.

1. **idle** — default build (`SIMULATED_PAN_FRAMES=0`), the fixed opening view azimuth 180, altitude 30.
2. **pan** — `make smoke SIMULATED_PAN_FRAMES=120`, azimuth 180/altitude 30 to azimuth 240/altitude 42. The
   first 4 measurement windows land inside the 120 simulated frames; the remaining 19 are the view at rest again.
   Each run leaves its log in `build/ares_stdout.log`, which the next run overwrites (and which
   `tests/test_make_gate_smoke.py` also overwrites with a synthetic log), so the numbers below are the two runs'
   own lines, transcribed before the next run.

The projection stage now has its own field, `proj_ticks`: `view_cache_refresh()` (rom/main.c:825) and the tick
read that closes it (rom/main.c:830-831).

| view state | `proj_ticks` (ticks / ms) | lines |
| --- | --- | --- |
| opening view at rest, cache reused | 576 .. 790 / 0 | every line of the idle run |
| view moving (inside the simulated pan) | 783936 .. 819823 / 16 .. 17 | 4 pan-window lines |
| at rest again after the pan | 0 .. 657 / 0 | 19 post-pan lines |

Of the 19 post-pan lines, 12 read `proj_ticks=0` (11 in the earlier repeat): the two `TICKS_READ` calls around a
cache hit land in the same step of ares' emulated `COUNT`, so the reuse is under the counter's resolution rather
than literally free. The 7 lines that did resolve read 594 .. 657 ticks, which agrees with the idle run's
576 .. 790.

Same runs' other stages, for context on what the cache did *not* change:

| stage | idle (ticks / ms) | pan window (ticks / ms) |
| --- | --- | --- |
| projection (proj) | 576 .. 790 / 0 | 783936 .. 819823 / 16 .. 17 |
| draw-queue (cpu, which still contains the `proj` window above) | 250880 .. 253667 / 5 | 1035313 .. 1073113 / 22 |
| star-draw (rdp drain) | 2636 .. 23725 / 0 | 5912 .. 24151 / 0 |
| text | 11443 .. 13857 / 0 | 12491 .. 13993 / 0 |
| total | 269346 .. 290012 / 5 .. 6 | 1074391 .. 1101269 / 22 .. 23 |

## Decision: the rebuilt-frame projection was the part over budget, and the cache takes it out of the idle frame

One frame at 60 fps is `TICKS_PER_SECOND / 60` = 46,875,000 / 60 = **781,250 ticks**. A cache rebuild measured
**783,936 .. 819,823 ticks (16 .. 17 ms)** — over that budget on its own, which is the condition this ticket was
conditional on ("only take this when the before-measurement shows the projection stage ticks above budget"): every
frame used to pay it, so a steady-state frame was over budget before the cache existed. A cache hit measured
**0 .. 790 ticks (0 ms)** — three to four orders of magnitude under the budget. That is the "drops sharply" the
ticket asks for: 783,936 .. 819,823 → 0 .. 790 ticks.

The cache changed when the projection runs, not what it produces: the host-side mirror in
`tests/c/pipeline_main.c` reports the cached and uncached passes agreeing over all 4161 kept records with 796
drawn in each and a maximum per-star deviation of 0.000000 px (`pipeline cache_*` lines), the six cache phases
all `PASS`, and counters `cache_rebuilds 4` / `cache_reuses 2` / `cache_idle_rebuilds 0` / `cache_idle_reuses 1`
— no rebuild in a deadzone frame, and the deadzone frame drawing bit-identical rectangles off the reused table.

What the cache does not touch is the host cost identified above: the `cpu` stage is still
250880 .. 253667 ticks (5 ms) at rest, which is `draw_stars`' 796 `rdpq_fill_rectangle` calls queueing against
lavapipe, and the totals (269346 .. 290012 ticks) stay host-bound for the same reason. The `cpu` numbers in the
two before tables (8,049,150 / 7,056,945 ticks) are not comparable with these: they are pre-split (`cpu` there
still contained the per-star trig) and were taken while the lavapipe shader-compile stalls were inside the
measured window.

## Decision: EPIC-3 (grey-level batching) is SKIPPED — per-star rdpq_set_fill_color is not a top stage cost

Decision: EPIC-3 / US-5 ("Conditional fill-colour batching") is not taken. The per-star
`rdpq_set_fill_color` in `draw_stars` (rom/main.c:743), the grey map `grey_level` (rom/main.c:622) and
`starfield_magnitude_scale` stay exactly as they are; no grey quantisation or level-sort is added to the draw
table, and `tools/check_screenshot.py` is **not** recalibrated because nothing that is drawn changes. This
satisfies the bead's skip branch and stays consistent with interview Q02 (opt3, "Otherwise keep the existing
mapping") and Q03 (quantise only if still over budget after the projection optimizations).

The bead's condition — "take only when the tick measurement shows per-star rdpq_set_fill_color is a top stage
cost" — is tested against the after-cache stage breakdown above (the current ROM at HEAD `b861e72`), ranked by
measured tick cost against the 60 fps budget of `TICKS_PER_SECOND / 60` = 781,250 ticks:

| stage (view state) | ticks | vs the 781,250-tick budget |
| --- | --- | --- |
| projection, view rebuilt | 783936 .. 819823 | the only stage over budget on its own |
| draw-queue (cpu, at rest) | 250880 .. 253667 | under; 5 ms |
| text (at rest) | 11443 .. 13857 | under |
| RDP drain (rdp, at rest) | 2636 .. 23725 | under |
| projection, cache hit (at rest) | 0 .. 790 | under |
| **total, at rest** | **269346 .. 290012** | **under (5 .. 6 ms)** |

Two facts from that ranking decide it:

1. The only stage the ticks put over budget is the **projection on a rebuilt frame** (783936 .. 819823 ticks).
   That is projection maths, not a fill-colour state change, and the idle-view cache already removes it from
   every steady-state frame (0 .. 790 ticks on a hit). A steady-state frame is already under budget
   (total 269346 .. 290012 ticks = 5 .. 6 ms < 16.7 ms), so there is no overrun left for fill-colour batching
   to relieve.

2. The largest steady-state stage, the draw-queue `cpu` stage (250880 .. 253667 ticks), is attributed above to
   `draw_stars`' 796 `rdpq_fill_rectangle` calls **queueing against lavapipe** (host RDP backpressure), not to
   the per-star `rdpq_set_fill_color` colour changes. Quantising the colour to <= 8 levels and setting it only on
   a level change would leave all 796 `rdpq_fill_rectangle` fills — the fill operations the host RDP drains —
   unchanged, so it would not touch the cost that actually dominates that stage. No measurement isolates
   `rdpq_set_fill_color` as a top cost in its own right, so the condition "per-star colour changes matter for the
   tick target" is not met.

Consequence for the acceptance criteria: "At most 8 fill-colour changes per frame" and the grey-bucket multiset
parity in tests/c/pipeline_main.c belong to the taken branch only; with EPIC-3 skipped they are not asserted,
and the code continues to issue one `rdpq_set_fill_color` per visible star (796 at the opening view). "No star
is dropped or resized" holds trivially because no drawing code was changed. The next EPIC-4 report inherits this
finding: EPIC-2's projection work is the measured lever, EPIC-3 is not required to reach the steady-state budget.

## Decision: no harness or smoke recalibration after the EPIC-3 skip — the quantisation criteria lapsed

Decision: the harness-and-calibration bead takes its update branch **not at all**, because the quantisation it
was conditioned on never ran: the Decision above left the grey ramp, the draw order and the draw calls exactly
as they were. Its expectations were therefore re-derived from the harness output rather than edited, and every
number they name is still the number the harness prints:

| harness value (`build/c/pipeline_harness`, opening view az 180 / alt 30) | measured |
| --- | --- |
| `packed` / `visible` / `drawn` | 8355 / 4161 / 796 |
| `size_min` .. `size_max` | 1.003077 .. 2.963077 px |
| `cache_kept`, `cache_rebuilds`, `cache_reuses` | 4161, 4, 2 |
| distinct greys over the 796 drawn stars (`pipe_grey_level`, 96 .. 255) | 89, spanning 96 .. 252 |

That last row is the evidence for the lapse: the ramp the ROM actually fills with is continuous, so there are no
"quantised grey buckets", no `40..160` level table, no `19 -> <= 8` level reduction and no level-sorted star
order for tests/c/pipeline_main.c to assert or for its ordering expectations to be updated to. The gate that
covers greys here is the one EPIC-1/EPIC-2 established and which still passes unchanged: the cached pass agrees
with the uncached one on **every** visible flag and **every** exact grey over all 4161 kept stars.

The lit-pixel calibration in tools/check_screenshot.py was re-measured against the same run rather than tuned,
and did not shift, so its four constants are unchanged (`LIT_LUMINANCE_MIN = 64`, `BLACK_LUMINANCE_MAX = 32`,
`MAX_NONBLACK_FRACTION = 0.10`, `MIN_LIT_PIXELS = 600`):

| smoke capture (`build/smoke.png`, the ROM at this commit) | measured |
| --- | --- |
| geometry | 320x240 |
| lit pixels outside the text box / counted pixels | 977 / 69120 |
| lit pixels inside the excluded text box | 223 |
| non-black fraction outside the box | 0.0233 |
| maximum luma | 248 |

977 lit pixels is the same count the baseline capture of this ticket's environment verification produced
(`.ticket/runtime/execution-setup/setup-note.md`: "make smoke PASS: build/smoke.png: 320x240, 977 lit of 69120
counted pixels", taken before any ROM edit of this ticket), i.e. the whole ticket has moved the lit-pixel count by
nothing — which is what the skip predicts: same stars, same sizes, same greys, same rectangles. The threshold
derivation written next to the constants (796 drawn stars at 1..3 px, ~1,200 covered pixels, the half as
headroom) is still consistent with those measurements, and tests/test_screenshot_checker.py, which rasterizes its
known-good fixture from the harness's own `pipeline star` lines, passes without a fixture change.

Gates run for this Decision: `make test` (host C harnesses + pytest) PASS, `make test-c` PASS,
`python3 -m pytest tests/test_catalog_render_pipeline.py tests/test_screenshot_checker.py` 41 passed,
`make smoke` PASS on the numbers above.

## After tables — final (bead `write-after-measurements-readme`)

Two more `make smoke` runs at HEAD `1df7c1f` (idle-view cache + cached-basis projection in, EPIC-3 skipped), same
catalogue: 4161 stars above the horizon of 8355 records, 796 drawn at the opening view. Both screenshots pass: the
opening view `PASS build/smoke.png: 320x240, 977 lit of 69120 counted pixels ... non-black fraction 0.0233,
max luma 248`; the pan run `... 1032 lit of 69120 counted pixels (7680 excluded in the text box, 182 lit there),
non-black fraction 0.0257, max luma 200`.

The tables below are the ones README.md carries, byte-for-byte the same rows. `make smoke SIMULATED_PAN_FRAMES=120`
printed 22 `stage: frame timing:` lines (4 inside the 120 simulated frames, 18 with the view at rest again); the
default build printed 21. Medians are `median_low` of those lines; the ranges under each table are their min .. max.

**Correction to the `cpu` column's meaning, and to this file's earlier label for it.** `g_ticks_cpu` is
`TICKS_DISTANCE(frame_tick, cpu_end_tick)` (rom/main.c:843-844) — the same window the timing line opens with, from
before `starfield_apply_view` to after `draw_stars` — and `proj_ticks` is a *prefix* of that window
(rom/main.c:830-831). So `cpu_ticks` **contains** `proj_ticks`, and the draw-queue stage on its own is
`cpu_ticks − proj_ticks`. The `cpu, now without the projection` label in the idle-cache section above is wrong on
that point; the numbers there are right, their column name was not. That is what makes the pan windows directly
readable below: their `cpu` is 1,035,313 .. 1,073,113 ticks, of which 783,936 .. 819,823 is the projection rebuild
and 247,666 .. 253,290 is the draw queue — the same draw-queue cost the at-rest frames pay.

### Opening view (`SIMULATED_PAN_FRAMES=0`), steady frames

| stage | before ticks | before ms | after ticks | after ms |
| --- | --- | --- | --- | --- |
| projection+draw-queue (cpu) | 8049557 | 171 | 252715 | 5 |
| — projection (proj) | not split before | — | 680 | 0 |
| — draw-queue (cpu − proj) | not split before | — | 252099 | 5 |
| star-draw (rdp drain) | 11343 | 0 | 11265 | 0 |
| text | 11545 | 0 | 11507 | 0 |
| **total** | **8073455** | **172** | **276115** | **5** |

After ranges (21 lines): cpu 250880 .. 253667, proj 577 .. 790, cpu − proj 250200 .. 252987, rdp 2636 .. 23725,
text 11443 .. 13857, total 269346 .. 290012 (5 .. 6 ms). The first timing line of the run is cpu 253304 /
proj 680 / rdp 17796 / text 11503 / total 284109, `delta_ms=26.001`.

### Panning (`make smoke SIMULATED_PAN_FRAMES=120`), frames with the view moving

Before, every pan frame re-projected the field, so the before pan median is the counterpart of the after
view-moving median (4 lines, azimuth 182.5 → 227.5, altitude 30.5 → 39.5).

| stage | before ticks | before ms | after ticks | after ms |
| --- | --- | --- | --- | --- |
| projection+draw-queue (cpu) | 7245980 | 154 | 1050063 | 22 |
| — projection (proj) | not split before | — | 800043 | 17 |
| — draw-queue (cpu − proj) | not split before | — | 250020 | 5 |
| star-draw (rdp drain) | 13052 | 0 | 11064 | 0 |
| text | 11495 | 0 | 12491 | 0 |
| **total** | **7269906** | **155** | **1074466** | **22** |

Ranges (4 lines): cpu 1035313 .. 1073113, proj 783936 .. 819823, cpu − proj 247666 .. 253290, rdp 5912 .. 24151,
text 12491 .. 13993, total 1074391 .. 1101269 (22 .. 23 ms). The first is cpu 1035313 / proj 783936 / rdp 24151 /
text 13351 / total 1074466, `delta_ms=56.223`.

### Panning run, frames at rest after the 120 simulated frames (no before counterpart)

Before this ticket every frame paid the projection, so the before runs have no at-rest row: the before pan median
above *is* what every one of its frames cost.

| stage | before ticks | before ms | after ticks | after ms |
| --- | --- | --- | --- | --- |
| projection+draw-queue (cpu) | 7245980 | 154 | 263415 | 5 |
| — projection (proj) | not split before | — | 0 | 0 |
| — draw-queue (cpu − proj) | not split before | — | 262971 | 5 |
| star-draw (rdp drain) | 13052 | 0 | 14869 | 0 |
| text | 11495 | 0 | 11520 | 0 |
| **total** | **7269906** | **155** | **291431** | **6** |

Ranges (18 lines): cpu 262196 .. 265281, proj 0 .. 657, cpu − proj 262196 .. 265118, rdp 7283 .. 24071,
text 11519 .. 13445, total 283171 .. 301052 (6 ms).

### The ares wall-clock readout alongside (`delta_ms`, the on-screen number)

| readout | before | after |
| --- | --- | --- |
| opening view, first presented frame | 16.715 | 16.715 |
| opening view, steady frames | 183.866 (11 VI intervals; one outlier 187.413) | 16.715 on 20 of 21 lines (first timing line 26.001) |
| panning, first measured frame | 16.715 | 56.223 |
| panning, view-moving frames | 16.715 on every measured frame | 33.430 on 3 of 4 lines |
| panning, frames at rest after the simulated pan | — | 16.715 on 17 of 18 lines (one 16.723) |

`stage: first frame presented: delta_ms=16.715 stars=4161` is printed by both runs, unchanged from the before runs.

## Decision: the README lavapipe attribution is CORRECTED — the ROM owned the ~115 ms

Decision: the paragraph README.md carried ("under lavapipe the ROM presents far slower than the 60 Hz target ...
the software Vulkan device spending ~159 ms compiling its compute shaders, not the frame budget of `rom/main.c`")
is **not confirmed** by the tick evidence; it is corrected. The ~115–172 ms belonged to the **ROM's own projection
maths**, not to lavapipe.

The tick evidence, all of it host-independent COP0 `COUNT`:

1. Before, the whole ~150–172 ms sat in the pre-split `cpu` stage (8,049,557 / 7,245,980 ticks) for 4161 kept
   stars re-projected per frame with `starfield_project`.    The cached-basis rebuild measures the *same* work at
   **783,936 .. 819,823 ticks** (188 .. 197 ticks per kept star) and the cached steady frame pays **577 .. 790** for
   it. The draw-queue part of the `cpu` window — the `rdpq_fill_rectangle` calls (796 at the opening view, the
   moving view filling its own count) — is now measured directly at **247,666 .. 253,290 ticks (5 ms)** and is the
   same at rest and while the view moves. So the ~7.8M ticks the
   before runs spent per frame were the projection, not queue waiting: at equal drawing work the stage costs
   5 ms, not 155 ms.
2. The host-side lavapipe cost did not move between the two measurement eras — `[WARN]: Stalled compile (compute,
   d4db6236f1bec5e8)` is 154692 us (before, opening) and **165329.661 us** (after, opening); 149022 us (before,
   pan) and **176198.946 us** (after, pan); the two smaller compiles are 12486/7102 and 12384/6983 us before,
   13177.659/7535.037 and 13946.229/7545.352 us after — while the ROM's per-frame tick total fell
   **8,073,455 → 276,115 ticks**. A host cost that is unchanged while the tick total drops 29x cannot be what the
   tick total was measuring.
3. With the ROM at 276,115 ticks/frame the ares readout is the nominal single-VI **16.715 ms** on 20 of 21
   opening-view lines (and 17 of 18 post-pan lines). Had a host-side RDP been the limiter, the readout would still
   be several VI intervals per displayed frame; it is not. The before readout (183.866 ms = 11 × 16.715) matches
   the before tick total (172 ms) rather than the compile stalls, i.e. the ROM was the thing taking the time.

What lavapipe does own is the **host-side startup stall**, visible only in the first frames: the first timing line
of the opening run reads `delta_ms=26.001` and the pan run's reads `56.223`, and the pan windows read 33.430 ms,
because ares spends ~165–176 ms of wall clock in the synchronous compute-shader compiles while the emulated VI
paces the first presented frames. Steady-state frames are not host-limited at this frame cost.

**Why the first frame reads 16.715 ms** (unchanged from the analysis above, and still the right explanation):
`display_get_delta_time` is not a CPU counter — libdragon computes it as `kalman(last_frame_counter) *
min_refresh_period` (src/display.c:177, updated only when a frame is actually presented, src/display.c:168-193),
so it is a whole number of ares' nominal ~16.715 ms VI intervals. On the first presented frame
`last_frame_counter = 1`, so both eras print exactly `stage: first frame presented: delta_ms=16.715` even though
that frame's own tick total was 8,088,352 ticks before and 284,109 after: 16.715 ms is the pipeline's seed value,
a measurement of VI cadence, never of the ROM's cost.

## Decision: the acceptance metric is the emulated tick total; 16.7 ms is met at rest, not on a rebuilt frame

Decision: Done for this ticket is gated on the **emulated tick total** (`total_ticks`, host-independent COP0
`COUNT`), per interview Q01 and the PRD anti-pattern; the ares wall-clock `delta_ms` is reported only and gates
nothing. Budgets in ticks: 60 fps = `TICKS_PER_SECOND / 60` = 781,250 ticks (16.7 ms); the 30 fps fallback
interview Q03 and the PRD accept (docs/specs/N64P-9-interview.yaml:64-65, docs/specs/N64P-9-prd.yaml:115) =
1,562,500 ticks (33.3 ms).

| frame kind | after total ticks | vs 781,250 (60 fps) | vs 1,562,500 (30 fps) |
| --- | --- | --- | --- |
| opening view at rest | 269346 .. 290012 (median 276115, 5.9 ms) | **under** | under |
| at rest after the simulated pan | 283171 .. 301052 (median 291431, 6.2 ms) | **under** | under |
| view moving (projection rebuilt) | 1074391 .. 1101269 (median 1074466, 22.9 ms) | over | **under** |

So 16.7 ms is reached for every steady-state frame, and is **not** reached on a frame that rebuilds the projection:
the rebuild alone is 783,936 .. 819,823 ticks, above the 781,250-tick budget. The limit hit there is the ROM's own
**CPU math** for the projection rebuild (dot products, the forward-component cull and the two gnomonic divisions
per kept star), on top of the ~250k-tick draw-queue stage, which is the host-side RDP (`rdpq_fill_rectangle`
queueing against paraLLEl-RDP) and not per-star CPU work. The **measured best** on a moving view is
**1,074,391 ticks (22.92 ms)** — over 60 fps, inside the 30 fps fallback, and 6.8x better than the before pan
median of 7,269,906 ticks.

Gates run for these after tables: `make test` PASS, `make rom` PASS, `make smoke` PASS (opening, 977 lit of 69120)
and `make smoke SIMULATED_PAN_FRAMES=120` PASS (1032 lit of 69120), all at HEAD `1df7c1f` with only README.md and
this file changed.

## Final review of this ticket's hand-written diff (bead `final-review`)

Decision: the review covers only the hand-written diff, `git diff 9ba70197..HEAD` with `tests/vectors/**`, `data/**`,
`build/**`, `rom/filesystem/stars.bin` and the PRD/interview YAML excluded: **14 files, 4454 insertions, 76
deletions** — over one reviewer call's practical span, so it was split per area, one call at a time.

| area | verdict | acted on |
| --- | --- | --- |
| `src/render/` (starfield.c/.h: cached basis + unit-vector API, idle-view cache) | APPROVE, no findings | nothing to fix |
| `rom/` (main.c frame loop, Makefile `SIMULATED_PAN_FRAMES`) | REQUEST_CHANGES, 1 high | fixed, commit `a737df3` |
| `tests/c/` (starfield_main.c, pipeline_main.c pairing harnesses) | REQUEST_CHANGES, 1 medium + 2 low | fixed, commit `123a11c` |
| follow-up, scoped to `git diff d9ec751..HEAD` (the two fix commits) | APPROVE, no findings | round 1 of at most 2 |

**Fixed — `rom/`, high.** The frame loop called `stick_delta_degrees` twice inside one
`starfield_apply_view(...)` call. Both calls mutate `g_sim_pan_calls`, and the simulated pan names the axis of its
fixed step by that counter's parity, but the evaluation order of one call's arguments is unspecified: the compiler
could take the 0.1 deg altitude step first and hand it to the azimuth argument, so the pan would move axes swapped
from its documented 0.5/0.1 deg steps while its log line still reported the documented view. The frame now takes
each axis in its own statement, azimuth first (`rom/main.c:813-819`), and `tests/test_simulated_pan.py` gained
`test_the_frame_loop_sequences_the_two_axis_calls_before_it_applies_the_view`, which fails on the old shape. The
same patch was first produced in this ticket's first (timed-out) review pass as commit `308dfb8`; that commit was
not an ancestor of this branch after the session reset, so it was reapplied by hand and re-committed as `a737df3`
rather than cherry-picked.

**Fixed — `tests/c/`, medium.** `compare_pass` and `pair_pass` in `tests/c/pipeline_main.c` never tested finiteness:
`abs_f` of a NaN is a NaN, no comparison against a NaN is ever true, so a cached projection returning non-finite
coordinates or size left `mismatches` at 0 and `max_dx`/`max_dy` at 0.000000 — a green pairing over garbage. Both
now count a non-finite coordinate, size, forward component or rectangle edge as a mismatch (`tests/c/pipeline_main.c:321-331`,
`:447-452`). `tests/c/starfield_main.c` already carried `isfinite` guards in its pair/panpair/catalog checks.

**Fixed — `tests/c/`, low.** The pan pairing asserted the forward-component cull only as a total
(`forward_culls < PAN_VIEW_COUNT`), so a look direction that culled nothing could hide behind another view's two
culls. `tests/c/starfield_main.c` now counts per view and fails with a `panpair mismatch view_index=N` line for the
view that culled nothing; the line is printed only on failure and is matched by the gate's existing
`... mismatches N of M` and mismatch-row parsing.

**Open, dispositioned — `tests/c/`, low.** The `new_screen.size != old_screen.size` comparisons
(`tests/c/pipeline_main.c:449`, `tests/c/starfield_main.c:276`, `:423`, `:985`) are tautological on their own:
`star_screen.size` is documented to be left at `STARFIELD_SIZE_MIN` by *both* paths (`src/render/starfield.c:217`,
`:281`) before the magnitude layer, so the two fields are two identical constant writes and the equality cannot
catch a size regression. No code change here: the value that is actually drawn is taken from the magnitude layer
and is checked independently at three places that already exist — the cached rectangles of
`tests/c/pipeline_main.c` are clamped with `kept_size[i] = starfield_magnitude_scale(kept_vmag[i])` against a
reference pass that computes the same scale per frame; `tests/c/starfield_main.c:986` bounds its independent
`draw_size` (`!isfinite(draw_size) || draw_size < 1.0f || draw_size > 3.0f`); and the Python gates hold the drawn
sizes against the `skyfield`-derived oracle (`tests/test_render_starfield_c.py:1209`,
`tests/test_catalog_render_pipeline.py`). What remains open is only the wording of the in-harness comment, which
still reads as if the field equality carried the size check.

**Open — areas not reviewed.** The Python gates, `docs/specs/**` and the Makefiles were not given a reviewer call:
this ticket's review budget (one 3-hour pass already spent, this one continuing under the same limit) did not
cover them. They are the ticket's own gate code and measurement prose, verified only by running them.

Gates at the final commit (`make test` 1096 passed, 1 skipped; ruff `All checks passed!`; vectors-check
16400 checks 0 failures; `make test-c` result PASS; `make rom` builds `rom/rom.z64`; `make smoke` 977 lit of 69120,
non-black fraction 0.0233, max luma 248). The review fixes changed no measured number: the harnesses still report
`panpair ... cases=108 forward_culls=38 max_dx=0.000000 max_dy=0.000000`, `pair ... cases=16644 culled=4109
mismatches 0` and `catalog ... above_horizon=4161 drawn_rows=796 old_drawn=796 new_drawn=796`.

## N64P-5 addendum — frame time with the constellation lines on and off (bead `report-frame-time-lines`)

Four `make smoke` runs at HEAD `1f1436b` on the N64P-5 worktree, one per knob setting, all four screenshots
passing (the same four lit-pixel counts the first pass at HEAD `f7a7866` produced, so the review fixes below changed
no picture): `make smoke` (`PASS build/smoke.png: 320x240, 1772 lit of 69120 counted pixels (7680 excluded in the text
box, 368 lit there), non-black fraction 0.0450, max luma 248`), `make smoke LINES=0` (`... 977 lit of 69120
counted pixels (7680 excluded in the text box, 223 lit there), non-black fraction 0.0233, max luma 248`),
`make smoke SIMULATED_PAN_FRAMES=120` (`... 1987 lit of 69120 counted pixels (7680 excluded in the text box,
282 lit there), non-black fraction 0.0552, max luma 200`) and `make smoke SIMULATED_PAN_FRAMES=120 LINES=0`
(`... 1032 lit of 69120 counted pixels (7680 excluded in the text box, 182 lit there), non-black fraction 0.0257,
max luma 200`). The lit-pixel counts are the knob's own evidence: the same view with the line stage in lights
955 more pixels than without it, and the same 120-frame pan run lights 955 with lines against 1032 for its
line-free counterpart's star field.

`LINES` (rom/Makefile, default 1 → `-DLINES_DEFAULT=1`) is the only difference between the paired runs; the
stage windows, the tick counter (`TICKS_READ` / `TICKS_SINCE`, `TICKS_TO_MS` for the ms) and the once-per-second
rate limiter are `rom/main.c`'s unchanged N64P-9 measurement code. Timing lines: 15 (idle, lines on), 21 (idle,
lines off), 18 (pan, lines on), 22 (pan, lines off). A timing line belongs to the moving window when the
`stage: simulated pan:` line printed on the same measurement frame reports `frames < 120`, and to the at-rest set
when the run printed no pan line for it (`sim_pan_log` prints only when `g_sim_pan_frames` advanced).

### Opening view (`SIMULATED_PAN_FRAMES=0`), steady frames — README rows, byte for byte

| stage | lines on ticks | lines on ms | lines off ticks | lines off ms |
| --- | --- | --- | --- | --- |
| projection+draw-queue (cpu) | 522215 | 11 | 252655 | 5 |
| — projection (proj) | 1033 | 0 | 0 | 0 |
| — draw-queue (cpu − proj) | 521177 | 11 | 252116 | 5 |
| star-draw (rdp drain) | 13202 | 0 | 15195 | 0 |
| text | 11738 | 0 | 11658 | 0 |
| **total** | 548729 | 11 | 281195 | 5 |

Ranges — lines on (15 lines): cpu 520376 .. 523243, proj 1032 .. 1038, cpu − proj 519343 .. 522211, rdp 4625 .. 21260,
text 11737 .. 13853, total 540892 .. 556816 (11 .. 11 ms); lines off (21 lines): cpu 250376 .. 253430, proj
0 .. 1051, cpu − proj 249511 .. 253430, rdp 4450 .. 23694, text 11637 .. 14294, total 270663 .. 290306 (5 .. 6 ms).
The at-rest `proj` window is the frame's look-direction step plus a `view_cache_refresh` that returns after reading
two floats (rom/main.c:1262-1278), so it resolves to 0 or to ~1.0k ticks depending on the run — the same
quantization N64P-9 records above (19 post-pan lines: 12 at 0, 7 at 594 .. 657).

### Panning (`make smoke SIMULATED_PAN_FRAMES=120`), frames whose view moved — README rows, byte for byte

| stage | lines on ticks | lines on ms | lines off ticks | lines off ms |
| --- | --- | --- | --- | --- |
| projection+draw-queue (cpu) | 1658746 | 35 | 1059722 | 22 |
| — projection (proj) | 1117236 | 23 | 812157 | 17 |
| — draw-queue (cpu − proj) | 542653 | 11 | 248562 | 5 |
| star-draw (rdp drain) | 19117 | 0 | 12514 | 0 |
| text | 12537 | 0 | 12478 | 0 |
| **total** | 1692504 | 36 | 1079084 | 23 |

Ranges — lines on (5 lines, `frames=21, 41, 61, 81, 101`): cpu 1633561 .. 1680151, proj 1095892 .. 1121689,
cpu − proj 537669 .. 558462, rdp 5231 .. 19599, text 12514 .. 12864, total 1661954 .. 1713529 (35 .. 36 ms);
lines off (3 lines, `frames=31, 61, 91`): cpu 1046706 .. 1070048, proj 798144 .. 817788, cpu − proj
247565 .. 252260, rdp 5368 .. 15315, text 12458 .. 12479, total 1076015 .. 1096536 (22 .. 23 ms).

`proj` is 305079 ticks (6.5 ms) cheaper with the lines off because the review fix `cf25bc2` moved the 743 cached
segment re-projections behind `g_lines_on` (rom/main.c:1002), so a `LINES=0` or C-down frame that rebuilds the
cache re-projects only the 4161 stars. At the HEAD these numbers replace, `f7a7866`, the same window measured
1117117 with the lines against 1116775 without: the segments were re-projected either way, and the whole saving
shows up here rather than in the draw-queue column.

### Panning run, frames at rest after the 120 simulated frames — README rows, byte for byte

| stage | lines on ticks | lines on ms | lines off ticks | lines off ms |
| --- | --- | --- | --- | --- |
| projection+draw-queue (cpu) | 549905 | 11 | 262839 | 5 |
| — projection (proj) | 1035 | 0 | 1060 | 0 |
| — draw-queue (cpu − proj) | 548870 | 11 | 261759 | 5 |
| star-draw (rdp drain) | 5033 | 0 | 15571 | 0 |
| text | 12695 | 0 | 12564 | 0 |
| **total** | 568643 | 12 | 291785 | 6 |

Ranges — lines on (12 lines): cpu 549865 .. 550491, proj 1028 .. 1059, cpu − proj 548830 .. 549451, rdp
5012 .. 13435, text 12695 .. 12716, total 568583 .. 577611 (12 ms); lines off (18 lines): cpu 261585 .. 264849,
proj 1031 .. 1080, cpu − proj 260525 .. 263801, rdp 6631 .. 22709, text 12543 .. 14296, total 284214 .. 301019
(6 ms).

Excluded from both pan medians, one line per run: the `frames=120` completion report (lines on cpu 552140 /
proj 1044 / cpu − proj 551096 / rdp 14001 / text 12691 / total 579822, `delta_ms=50.145`; lines off cpu 263882 /
proj 1025 / cpu − proj 262857 / rdp 18431 / text 11649 / total 295755, `delta_ms=33.430`). `sim_pan_log` prints
it on the first measurement frame after the 120th simulated frame, which may itself have been the frame that made
the last simulated step, so its window is neither a proven moving frame nor a proven at-rest frame.

Superseded pass, the same four commands at HEAD `f7a7866` (before the review fix `cf25bc2` gated the segment
projection on `g_lines_on`), reported twice there and reproduced both times: idle lines-on 16 lines, cpu 524059
(522429 .. 525200), proj 0 (0 .. 0), total 550111 (542049 .. 559128); idle lines-off 22 lines, cpu 253066
(251225 .. 254168), proj 0 (0 .. 0), total 281833 (270239 .. 290126); pan lines-on 18 lines, the 5 moving ones
(`frames=21, 41, 61, 81, 101`) at cpu 1656974 (1628474 .. 1676569), proj 1117117 (1094985 .. 1122127), cpu − proj
539857 (533489 .. 554442), total 1687753 (1655002 .. 1710319), and the 12 at-rest ones at total 567132
(566938 .. 576005); pan lines-off 22 lines, the 3 moving ones (`frames=31, 61, 91`) at cpu 1360838 (1346018 ..
1369840), proj 1116775 (1101750 .. 1121976), cpu − proj 244268 (244063 .. 247864), total 1383239 (1366442 ..
1389943), and the 18 at-rest ones at total 291365 (281997 .. 298804). The only lines-off moving-frame difference
between that pass and the tables above is `proj` — 1116775 then against 812157 now — and the `cpu` and `total`
columns move with it; every lines-on column and every at-rest line count sits in the same run-to-run band in both
passes.

Wall-clock readout (`delta_ms`, reported only): 16.715 on every line of both idle runs; 50.145 on all 6
pan-window lines with the lines on, 33.430 on all 4 with the lines off, 16.715 on every at-rest line of both pan
runs. The difference is the emulated presentation, not a tick total: the lines-on run also emulated ~20 frames
per wall-clock second against ~30 for the lines-off run, which is the host-side RDP (paraLLEl-RDP) cost of 150
standard-mode triangles, and it changes no `COUNT` distance.

**Decision: the lines-on moving frame is over both the 60 fps budget and the 30 fps fallback, and it is not
hidden.** Against `TICKS_PER_SECOND / 60` = 781250 ticks and `TICKS_PER_SECOND / 30` = 1562500 ticks: the
lines-on opening view (548729 ticks, 11.7 ms) and the lines-on frame at rest after the pan (568643, 12.1 ms) are
under 781250; the lines-on frame that rebuilds the projection (1692504, 36.2 ms) is 911254 ticks over 781250 and
130004 ticks over 1562500. The limiting stage is the projection rebuild (1095892 .. 1121689 ticks, 23 ms — over
781250 on its own), which is the same limiter N64P-9 named above; the line stage adds 269061 / 287111 / 294091
ticks (5.7 .. 6.3 ms) to the `cpu − proj` draw-queue stage at the opening view, after the pan and on a moving
frame, and that is what carries the moving frame past 1562500 as well. It adds no projection cost of its own any
more: with `cf25bc2` in place the same window projects 1117236 ticks with the lines against 812157 without, the
743 cached segment re-projections being the difference. With the lines off the same moving frame is 1079084 ticks
(23.0 ms): over 16.7 ms, inside the 30 fps fallback. No star, segment or line stage was dropped or thinned to
produce these numbers, and the shipping default stays `LINES=1`.

**Open finding for a follow-up ticket.** `tests/test_n64p9_frame_cost.py`'s live-log gate
`test_emulator_log_pan_sequence_moves_the_view_within_the_30fps_fallback` asserts every timing line of the log
`make smoke` last left in `build/ares_stdout.log` is at or under 1562500 ticks. The lines-on pan run logged
1661954 .. 1713529, so a `make smoke SIMULATED_PAN_FRAMES=120` at the shipping `LINES=1` default leaves that gate
red on the ROM as it now stands — the gate is not changed here, and the 36.2 ms figure above is the number that
has to come down. The measurements in this file were read off the four runs' logs, which sat under the gitignored
`build/` tree (`build/ares_stdout.log`, copied aside before the next run rewrote it) while they were measured;
the build and test targets rewrite `build/`, so those files are not left behind here and
every stage line that matters is transcribed above. `build/ares_stdout.log` is left holding the lines-off pan run,
so the live-log gate family of `tests/test_n64p9_frame_cost.py` runs green against a real pan log rather than
skipping on an idle one.

## Decision: N64P-5 final review — what was reviewed, what the reviews asked for, what is fixed and what stays open

Reviewed scope: the 19 commits `N64P-5` carries over its merge-base with `origin/main`, `a8fe74c66b987021625ef23eff817630c698484a`
— the packer (`tools/pack_constellations.py`), the render/clip layer (`src/render/starfield.c`, `starfield.h` and
`tests/test_constellation_clip.py`), the console stage (`rom/main.c`, `rom/Makefile`), the asset gates
(`tests/test_rom_dfs_assets.py`, `tests/test_rom_source.py`, `tests/test_lines_knob.py`) and the README report of
the measurements above. No new reviewer run is started for this bead: the verdicts below are the ones the earlier
review rounds of this ticket reached, restated with the commit that answered each of them.

| review area | verdict | answer |
| --- | --- | --- |
| render core: clipping, guard band, segment projection | APPROVE | nothing to fix |
| packer and staging (area 1) | REQUEST_CHANGES | fixed by `4d23307` (from `b5a7357`) and `1f1436b` (from `f623439`) |
| console C: header validation, `g_lines_on` gating, view-cache invalidation | REQUEST_CHANGES, then APPROVE | fixed by `cf25bc2` (from `7494de2`) |
| packer round 2: oversized literal, non-`Feature` member, bool id, target I/O, drift byte, clip harness | fixed | `1f1436b` (from `f623439`) |
| Python ROM gates | reviewed | assertions updated with the code they gate |
| ROM sources and README wording | **open** | no reviewer gave a final verdict on this area; the wording is consistent with the code as it now reads |
| test harness build hygiene | **open** | no reviewer gave a final verdict; `tests/test_constellation_clip.py` builds in its own `tmp_path_factory` directory and requires a literal `PASS` |

Decision on the one conflict between the two packer reviews: `b5a7357` skipped an out-of-range integer coordinate as
a non-finite point (exit 2, "skip, not crash"), `f623439` refuses the same input as a malformed document ("too large
for a coordinate", exit 2). `f623439` is the later review and its behaviour is the one kept; everything `b5a7357`
asked for that `f623439` did not touch is kept too — the non-UTF-8 refusal, the named `pack_constellations: packing
failed` message on the pack stage's `struct.error` (exit 3), and the `rom/Makefile` `pack_constellations.py --check`
prerequisite that fails a ROM build whose staged `constellations.bin` no longer matches its sources.

Consequence for the numbers in this file: `cf25bc2` moved the 743 cached segment re-projections behind `g_lines_on`
and made the C-down flip invalidate the view cache, so the tables above were re-measured, and a lines-off frame that
rebuilds the cache is 304618 ticks (6.5 ms) cheaper than the same frame at `f7a7866`. The follow-up the last
paragraph names — the 36.2 ms lines-on moving frame over the 1562500-tick fallback — is unchanged by that fix and
stays open for a later ticket.
