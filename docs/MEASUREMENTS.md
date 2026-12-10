# Measurements and emulator-gate history

Engineering measurements kept here because tickets and reviews cite them: frame-time
tables, the star-colour census, and the history of the `make smoke` emulator gate.
N64P-19 retires the per-ticket measurement tables README.md used to carry: this file,
with [docs/specs/N64P-9-measurements.md](specs/N64P-9-measurements.md) as the full
record of the N64P-9 and N64P-5 frame-time tables, is the canonical home of those
figures, and the trimmed README links here instead of restating them.

## The emulator smoke gate, as written at N64P-4

The paragraphs below were in the README's "Console target" section when the gate was
young. The `PASS` line they quote is from the N64P-4-era ROM; the current gate's output
is at the end of this section. The story is kept because it is the reason the gate
names a missing Vulkan driver instead of blaming the ROM.

`make smoke` is the emulator smoke gate: it is the only target that boots the ROM in an
emulator, and it is deliberately **not** a prerequisite of `test` and not a host gate — it
needs `ares`, `Xvfb`, ImageMagick and `xwininfo`, none of which the host gates use. It builds
the ROM exactly the way `make rom` does and adds the headless-boot-and-capture pipeline on
top. It passes on the current ROM (`PASS build/smoke.png: 320x240, 977 lit of 69120 counted
pixels ... non-black fraction 0.0233, max luma 248`). The all-black picture that N64P-4 opened
with was **not** the ROM: ares presents the N64 screen through paraLLEl-RDP, which needs a
Vulkan driver, and this container had none — every run logged `Vulkan init failed: No RDP
rendering support`, and the known-good `examples/rdpqdemo` ROM captured as pixel-black as our
ROM did. With a Vulkan driver present (`libvulkan.so.1` plus Mesa's lavapipe software device)
the unmodified N64P-3 ROM draws the star field and the frame-time readout, so the gate now
names that missing driver and exits 2 rather than blaming the ROM.

One measurement, now settled rather than just recorded. What N64P-3 recorded was that under lavapipe the ROM
presents far slower than the 60 Hz target: the on-screen readout settled at **183.866 ms** for the steady frames of
the opening view (and ~115 ms/frame over 360 frames in the 45 s of a headless run), while the first frame read
**16.715 ms**, and it attributed that to the software Vulkan device spending ~159 ms compiling its compute shaders
(`[WARN]: Stalled compile (compute, ...)` lines in `build/ares_stdout.log`). N64P-9 measures it with
host-independent COP0 `COUNT` ticks instead, and the attribution is **corrected**: the ~115 ms was the **ROM's own
projection maths**, not lavapipe. The before frame cost 8,073,455 ticks (172 ms) per frame, all of it in one
`cpu` window; that window is now split, and the same 4161-star projection costs 783,936 .. 819,823 ticks when a
frame rebuilds it and 577 .. 790 when the view cache reuses it, while the fill rectangles behind it (796 at the
opening view; a moving view fills its own count) cost 247,666 .. 253,290 (5 ms) at rest and while panning. lavapipe's host-side compiles are real and unchanged —
165,329.661 us (opening) and 176,198.946 us (pan) in the after runs against 154,692 us and 149,022 us in the
before ones — and they own the **first frames**: the first timing line of those runs reads `delta_ms=26.001` and
`delta_ms=56.223`. A host cost that does not move while the ROM's tick total drops 29x (8,073,455 → 276,115) is
not what the 172 ms was measuring. The first-frame 16.715 ms is also not a cost measurement: `delta_ms` is
`display_get_delta_time`, a whole number of ares' nominal ~16.715 ms VI intervals (libdragon `src/display.c:177`),
seeded at one interval on the first presented frame — the reason both the 8,088,352-tick before frame and the
284,109-tick after frame print `stage: first frame presented: delta_ms=16.715`. The before/after stage tables,
their ranges, the `delta_ms` readout table and the full evidence — and the N64P-5 addendum with the
lines-on/lines-off tables, their ranges and their budget verdicts — are in
[docs/specs/N64P-9-measurements.md](specs/N64P-9-measurements.md), of which the README's N64P-9 and N64P-5
blocks were copies; N64P-19 retires those copies in that file's favour. Two derived
differences the README stated and that file does not repeat are recorded here: the
lines-on opening view sits 232,521 ticks under the 781,250-tick 60 fps budget at its
548,729-tick median (11.7 ms), and the lines-on moving frame's 911,254-tick overrun of
that budget is 19.4 ms.

Current gate output, after the N64P-10 star-colour work (`make smoke`, default build):
`PASS build/smoke.png: 320x240, 1748 lit of 69120 counted pixels (7680 excluded in the
text box, 362 lit there), 218 blue-white and 415 orange-red of the lit pixels, non-black
fraction 0.0451, max luma 241`.

## The smoke picture with bodies and labels, as measured at N64P-6

docs/specs/N64P-6-prd.yaml's reliability constraint requires any smoke lit-pixel or
non-black-fraction shift caused by the body markers and the text labels to be recorded
as a Decision with a measurement, not absorbed silently. Two `make smoke` runs in one
session, each booting the ROM `make rom` builds from its own tree:

| build | lit pixels outside the text box | blue-white | orange-red | non-black fraction | max luma |
| --- | --- | --- | --- | --- | --- |
| `6dd3e75` (N64P-10 HEAD: no markers, no labels) | 1,748 (362 lit inside the box) | 218 | 415 | 0.0451 | 241 |
| `52fcba1` (N64P-6: markers and labels drawn) | 2,818 (362 lit inside the box) | 204 | 407 | 0.0870 | 248 |

The control build reproduces exactly the counts the N64P-4 section's N64P-10 gate output
records. The N64P-6 ROM reports `stage: bodies placed: placed=7 above_horizon=2` at the
fixed instant — the Sun and most of the planets are below the horizon, the risk
docs/specs/N64P-6-prd.yaml anticipates, and a picture with bodies culled is an accepted
one — and `stage: labels anchored: stars=25 constellations=88 bodies=7`.

Decision: the shift — +1,070 lit pixels (1,748 to 2,818) and +0.0419 non-black fraction
(0.0451 to 0.0870) — is caused by the body markers and the text labels: between the two
builds the only rendering-relevant difference is the N64P-6 marker and label draw stages
with their committed input tables (the star-name and constellation-name tables and the
label-placement helpers), and the control build's counts equal the N64P-10 record
exactly. The label glyphs print in the debug-mono style's default full white (no
text-colour call exists in rom/main.c), a neutral colour that carries neither hue and
covers the tinted star pixels under it, which is consistent with the small hue-count dips
(−14 blue-white, −8 orange-red) beside the lit-pixel rise. All five checker rules still
pass with margin — 2,818 over `MIN_LIT_PIXELS` (600), 0.0870 under
`MAX_NONBLACK_FRACTION` (0.10), 204 over `MIN_BLUEWHITE_PIXELS` (100), 407 over
`MIN_ORANGERED_PIXELS` (200) — and the lit-inside-the-text-box count is unchanged at
362, the labels being culled from the reserved readout rectangle, so no threshold in
`tools/check_screenshot.py` was recalibrated: per the N64P-4 rule a gate constant moves
only for a proven cause that breaks a gate, and no rule broke.

## The smoke picture with the time readout, as measured at N64P-7

docs/specs/N64P-7-prd.yaml's reliability constraint requires any lit-pixel or
non-black-fraction shift in `build/smoke.png` caused by the new on-screen text to be
measured and recorded as a Decision, following N64P-6's rule, rather than absorbed by
loosening `tools/check_screenshot.py` thresholds. Two `make smoke` runs in one session,
both passing (exit 0), the N64P-6 row the baseline recorded above; both runs report the
same numbers:

| build | lit pixels outside the text box | blue-white | orange-red | non-black fraction | max luma |
| --- | --- | --- | --- | --- | --- |
| `52fcba1` (N64P-6: markers and labels drawn) | 2,818 (362 lit inside the box) | 204 | 407 | 0.0870 | 248 |
| `1d0fba7` (N64P-7: the time-source readout line added) | 2,888 (731 lit inside the box) | 204 | 407 | 0.0892 | 248 |

Decision: the shift — +70 lit pixels outside the text box (2,818 to 2,888), +369 lit
inside it (362 to 731) and +0.0022 non-black fraction (0.0870 to 0.0892) — is caused by
the time-source readout line `rom/main.c` prints at (8, 24): between the two builds the
only rendering-relevant difference in the always-on draw is that line (the set-time
screen and the tonight panel draw only in their own modes, and `make smoke` presses no
button). The line's anchor sits inside the checker's text box `TEXT_REGION_EXCLUDE`
(0, 0, 160, 48) of `tools/check_screenshot.py`, but the line is wider than the box, so
its right end runs past the box's x=160 bound and is counted outside it — the bulk of
the line lands inside the box (the +369) and the spilled tail is the +70. The readout
prints in the debug-mono style's full white like the frame-time readout, a neutral
colour that carries neither hue: the blue-white and orange-red counts are unchanged at
204 and 407, and the max luma at 248. All five checker rules still pass with margin —
2,888 over `MIN_LIT_PIXELS` (600), 0.0892 under `MAX_NONBLACK_FRACTION` (0.10), 204
over `MIN_BLUEWHITE_PIXELS` (100), 407 over `MIN_ORANGERED_PIXELS` (200) — and no
threshold in `tools/check_screenshot.py` was recalibrated: per the N64P-4 rule a gate
constant moves only for a proven cause that breaks a gate, and no rule broke.

## Frame time per speed rung, as measured at N64P-8

Four fresh `make smoke` runs at HEAD `abd99f0`, one per rung of the EPIC-1 speed ladder:
`make smoke` (the default `TIME_SPEED=0`, the 1x live-time rung) and `make smoke
TIME_SPEED=1`, `make smoke TIME_SPEED=2`, `make smoke TIME_SPEED=3` (the 60x, 600x and
3600x rungs), logging 15, 20, 20 and 20 `stage: frame timing:` lines. Ticks are raw COP0
`COUNT` distances, ms is those ticks through `TICKS_TO_MS` (46,875 ticks/ms), and medians
are `median_low` of the run's lines. `added_ticks` is the stage field N64P-8 appended
after `delta_ms` of that line: the sum of the ticket's four added-work windows — the
running rotation+projection pass, the per-star fade scaling, the twilight colour and the
moon phase strips — and the number EPIC-2 / US-2's budget is judged on: **156,250 ticks
per frame, one fifth of the 781,250-tick 60 fps budget**. The 781,250 / 1,562,500 gates
themselves are not re-derived here.

| speed rung | lines measured | total_ticks min .. max | total median | added_ticks min .. max | added median | worst added vs 156,250 |
| --- | --- | --- | --- | --- | --- | --- |
| `TIME_SPEED=0` (1x, live time) | 15 | 767,455 .. 788,443 | 768,120 (16 ms) | 81,573 .. 100,393 | 97,281 (2 ms) | under |
| `TIME_SPEED=1` (60x) | 20 | 949,613 .. 1,144,676 | 1,136,217 (24 ms) | 58,669 .. 140,947 | 130,497 (2 ms) | under |
| `TIME_SPEED=2` (600x) | 20 | 952,079 .. 1,160,314 | 1,144,084 (24 ms) | 63,658 .. 135,517 | 128,208 (2 ms) | under |
| `TIME_SPEED=3` (3600x) | 20 | 965,521 .. 1,163,485 | 1,154,227 (24 ms) | 64,819 .. 151,527 | 129,132 (2 ms) | under |

**The 156,250-tick added-work budget holds at every rung.** The worst `added_ticks` line
of each run is 100,393 / 140,947 / 135,517 / 151,527 — headroom of 55,857 / 15,303 /
20,733 / 4,723 ticks, the 3600x rung the tightest at 4,723 (0.1 ms) under. The bound is
what the 64-frame rotation cadence (`STARS_ROTATE_CADENCE`) buys: the every-frame
rotation pass it replaced measured about 2.04M added ticks per frame at `TIME_SPEED=3` —
13x the budget — and no cull of the drawn stars fit it (commit `92c61ee`).

The totals are reported against the old budgets as history, not as this ticket's gate.
The 1x median 768,120 (16 ms) is 13,130 ticks under the 781,250-tick 60 fps budget, but
the run's worst line 788,443 is 7,193 ticks over it: the pre-existing at-rest overrun the
follow-up optimisation ticket owns (interview CFU1), which `tests/test_frame_cost.py`
reads the live log against and which stays failing. The running rungs' totals (medians
1,136,217 .. 1,154,227, 24 ms) are **over** 781,250 like every projection-rebuilding
frame since N64P-9 — worst lines 1,144,676 / 1,160,314 / 1,163,485, overruns of 363,426 /
379,064 / 382,235 ticks — because a running frame invalidates the view cache and
re-projects the field, and that rebuild, not this ticket's added work, is what carries
them past the budget; every line of the three running runs stays inside the 1,562,500-tick
30 fps fallback. This ticket bounds only its own addition, and the `added_ticks` column
is that bound.

The `TIME_SPEED>0` runs' own captured frames differ from the default run's — 2,916 /
2,983 / 3,121 lit pixels against 2,915 — because the settle wait lets the clock run and
the sky evolve, not because a draw stage changed; all three runs still pass the checker.

## The twilight background and the phase-shaded moon, as measured at N64P-8

The pixel shifts the two daylight stages cause on the smoke picture are measured and
recorded as Decisions beside the rung table above, not absorbed. No threshold in
`tools/check_screenshot.py` was recalibrated for either.

**The twilight clear (EPIC-3).** The fixed deep-night smoke frame sits far below the
−18° night limit — the Sun is near −58° at the fixed instant — and the night rung is pure
black by the PRD's Decision (interview Q03), so the picture was expected to be unchanged.
Two `make smoke` runs in one session, both passing (exit 0): the N64P-8 build, and the
pre-change base build (`8115c63`, the black `rdpq_attach_clear` fill):

| build | lit pixels outside the text box | lit inside the box | blue-white | orange-red | non-black fraction | max luma |
| --- | --- | --- | --- | --- | --- | --- |
| `8115c63` (base: black `rdpq_attach_clear` fill) | 2,915 | 725 | 204 | 406 | 0.0900 | 248 |
| N64P-8 (twilight `rdpq_clear`) | 2,915 | 725 | 204 | 406 | 0.0900 | 248 |

Decision: the measured shift is zero — every checker count is identical between the two
builds, and `compare -metric AE` over the two `build/smoke.png` files reports 0 differing
pixels: the twilight clear at the fixed deep-night instant writes the same pure black the
`rdpq_attach_clear` fill wrote, exactly as the night rung's (0, 0, 0) colour predicts.
All five checker rules still pass with margin, and no threshold was touched: nothing
broke, so nothing was recalibrated. (The counts above differ from the N64P-6 / N64P-7
tables because those were measured on another machine in another session; the two rows
here are the same-session pair that isolates this change.)

**The phase-shaded moon (EPIC-4 / US-4).** Two `make smoke` runs in one session, both
passing (exit 0): the pre-change base build (`5f3ed68`, the Moon as its fill rectangle)
and the post-change build with the Moon as the phase-shaded disc:

| build | lit pixels outside the text box | lit inside the box | blue-white | orange-red | non-black fraction | max luma |
| --- | --- | --- | --- | --- | --- | --- |
| `5f3ed68` (base: the Moon as its fill rectangle) | 2,915 | 725 | 204 | 406 | 0.0900 | 248 |
| N64P-8 (the Moon as the phase-shaded disc) | 2,915 | 725 | 204 | 406 | 0.0900 | 248 |

Decision: the measured shift is zero across every checker count — the Moon is culled
from the default opening view, standing at altitude +13.96° and azimuth 77.5° at the
fixed instant, more than 90 degrees from the look direction (azimuth 180°, altitude
30°), so the cached projection reports it not visible and `draw_bodies` queues no disc
primitive at all, exactly the cull the fill rectangle was subject to.
`compare -metric AE` over the two `build/smoke.png` files reports 81 differing pixels,
every one of them inside the frame-time readout band (x 7-31, y 4-12, within the
checker's `TEXT_REGION_EXCLUDE` box (0, 0, 160, 48)), where the readout prints the
run-to-run frame-time digits; outside that band the two pictures are pixel-identical.
All five checker rules still pass with margin, and no threshold was touched. The disc's
own geometry — the lit area against `pi r^2 f` and the bright-limb side at the fixed
instant and the two committed quarter instants — is held by the render harness's
`moonphase` and `moonspan` rows (`make test-c`), not by the smoke picture, which cannot
see a culled Moon.

## The star-colour ticks and hue counts, as measured at N64P-10

Copied out of two fresh `make smoke` runs at the N64P-10 HEAD (`build/ares_stdout.log`'s
`stage: frame timing:` lines and the checker's own `PASS` line; ticks are raw COP0
`COUNT` distances, ms is those ticks through `TICKS_TO_MS` at 46,875 ticks/ms, medians
are `median_low` of the run's lines):

| frame kind | lines measured | total_ticks min .. max | median | 60 fps (781,250) | 30 fps (1,562,500) |
| --- | --- | --- | --- | --- | --- |
| opening view at rest (`make smoke`) | 16 | 602,903 .. 622,540 | 612,909 (13 ms) | under | under |
| view moving, projection rebuilt (`make smoke SIMULATED_PAN_FRAMES=120`) | 5 | 1,744,491 .. 1,795,606 | 1,788,820 (38 ms) | **over** | **over** |
| at rest again after the simulated pan (the same run) | 13 | 640,705 .. 661,947 | 650,117 (13 ms) | under | under |

The moving/at-rest split of the second run is read off the `proj` window the same lines
report: 1,118,727 .. 1,145,153 ticks on the five frames that rebuild the cache, 1,026 ..
1,044 ticks on the thirteen whose view cache is idle. Every `delta_ms` readout of both
runs is 16.715, so the emulated display interval is not what these totals pay for — the
tick total is the metric, as it has been since docs/specs/N64P-9-interview.yaml Q01.

**Both at-rest totals stay inside the gates, and no geometry had to be cut to keep them
there.** The opening view is 168,341 ticks (3.5 ms) under the 781,250-tick 60 fps budget
at its median and 158,710 ticks under it at the run's worst line; at rest after the pan
it is 131,133 ticks under at the median and 119,303 under at the worst line. Against the
N64P-5 lines-on opening-view median of 548,729 (HEAD `1f1436b`, recorded in
[docs/specs/N64P-9-measurements.md](specs/N64P-9-measurements.md)), the tint and the
discs cost +64,180 ticks (1.3 ms), and the whole of it lands in the draw-queue stage:
`cpu` is 582,922 .. 584,201 at rest here against 520,376 .. 523,243 there, for one
`rdpq_set_fill_color` per visible star and 99 stars drawn as 3 strips instead of 1
rectangle. The shape cap the PRD's constraint anticipates is already in the geometry:
only 99 of the 4,161 drawn records reach a disc at all — `stage: disc geometry:
disc_stars=99 disc_diameters=1 disc_violations=0`, beside `stage: draw table tinted:
records=4161 pairing_violations=0` — and `STARFIELD_SIZE_MAX` keeps them at the 3 px
row, so `STARS_DISC_DIAMETER_MAX` (5) and its 5-row entry are never reached. The moving
frame is 1,007,570 ticks (21.5 ms) past 781,250 and 226,320 ticks (4.8 ms) past
1,562,500 — the overrun docs/specs/N64P-10-prd.yaml's constraints say this ticket reports
rather than fixes, and the N64P-5 lines-off moving frame (1,079,084, same specs file) is
the same `proj` rebuild without the line stage on top of it.

The hue counts, from the same two runs' `PASS` line (a lit pixel outside the 320x240
frame's text box is blue-white when B > R + `BLUEWHITE_BLUE_OVER_RED_MARGIN` (48) and
orange-red when R > B + `ORANGERED_RED_OVER_BLUE_MARGIN` (48), both in
`tools/check_screenshot.py`):

| run | lit pixels outside the text box | blue-white | orange-red |
| --- | --- | --- | --- |
| `make smoke` | 1,748 (362 lit inside the box, not counted) | 218 | 415 |
| `make smoke SIMULATED_PAN_FRAMES=120` | 1,955 (287 inside the box) | 210 | 432 |

Both counts clear their gate minima `MIN_BLUEWHITE_PIXELS` (100) and
`MIN_ORANGERED_PIXELS` (200) with the half-the-measurement headroom those constants
state, and both runs pass the checker's size, lit-count and sky rules unchanged
(`non-black fraction` 0.0451 and 0.0553, `max luma` 241 and 202, `LIT_LUMINANCE_MIN`
and `BLACK_LUMINANCE_MAX` unchanged by this ticket). The counts are the stars' tint, not
the stick figures' colour: the constellation line colour is `B − R = 40`, under the 48
margin, so it carries neither count.

## The horizon stage's lit-pixel shift, as measured at N64P-11

Current gate output after the N64P-11 horizon draw stage (`make smoke`, default build,
the opening view's horizon visible at row ~223.7):
`PASS build/smoke.png: 320x240, 3141 lit of 69120 counted pixels (7680 excluded in the
text box, 725 lit there), 204 blue-white and 406 orange-red of the lit pixels, non-black
fraction 0.0934, max luma 248`.

docs/specs/N64P-11-prd.yaml's US-2 asks that any lit-pixel shift from the added line be
recorded here rather than absorbed by touching tools/check_screenshot.py's constants, and
no constant was touched. The shift is the two-run difference at this HEAD: the same tree
built once with `draw_horizon()` queueing its ground fill and line quad and once with the
stage standing down behind its visible gate (the A/B run), then diffed pixel by pixel:

* lit pixels 2915 -> 3141, **+226**: the horizon line's own pixels, drawn at the
  STARS_LINE_R/G/B band whose Rec.601 luma 67.6 sits over LIT_LUMINANCE_MIN 64 but whose
  B - R = 40 sits under the 48 hue margins, so the blue-white and orange-red counts (204
  and 406, unchanged) and the text box's 725 lit do not move;
* non-black fraction 0.0900 -> 0.0934, **+0.0034** (about +235 counted pixels): the same
  line pixels crossing BLACK_LUMINANCE_MAX 32, minus the ones that landed on stars that
  were already non-black. The ground fill itself adds none: rows 224..239 recolour from
  black sky to RGBA32(8, 10, 16), whose Rec.601 luma is about 10, under the threshold, so
  MAX_NONBLACK_FRACTION's 0.10 bound still carries the frame at 0.0934;
* max luma 248 unchanged, and the two pictures differ in 5,177 pixels, every one of them
  in rows 223..239: row 223 the line quad, rows 224..239 the ground fill.

The gap between this run's 2,915-lit baseline and the 1,748/1,772-lit records above
belongs to no stage of this ticket: those records were measured before the N64P-7 and
N64P-8 merges landed (their time-source readout line, lengthened by the speed tag, runs
past the text box's 160-column exclusion and into the counted field, and the twilight,
body-marker and label work changes the counted picture with it). The A/B run above is
the attribution this ticket's stage gets: against the HEAD it lands on, the horizon costs
+226 lit pixels and +0.0034 of non-black fraction, and leaves every other rule's count
where it was.

## The title-safe readout's lit-pixel shift, as measured at N64P-11

docs/specs/N64P-11-prd.yaml US-6 moved the two always-on readout lines into the
title-safe area with the panel font: the applied-instant line at the derived baseline
(32, 38) and the frame-time line at (32, 52), both verified at boot through
`starfield_text_inside_bounds`. The reserved readout rectangle `src/render/starfield.h`
declares moved with them to x < 122, y < 53 (the PRD's data_model Decision), and the
set-time screen and the tonight panel moved down below the new band. Two `make smoke`
runs in one session, both passing (exit 0): the pre-change base build (`5957cf7`,
readouts on the debug font at (8, 12) and (8, 24)) and the post-change build:

| build | lit pixels outside the text box | lit inside the box | blue-white | orange-red | non-black fraction | max luma |
| --- | --- | --- | --- | --- | --- | --- |
| `5957cf7` (base: readouts on the debug font) | 3,141 | 725 | 204 | 406 | 0.0934 | 248 |
| N64P-11 (readouts on the panel font, title-safe) | 3,359 | 952 | 204 | 402 | 0.0966 | 248 |

Decision: the checker's `TEXT_REGION_EXCLUDE` box (0, 0, 160, 48) no longer covers every
text origin — the frame-time line's baseline 52 sits below the box's bottom edge 48 and
the date line's tail runs past column 160 — so the moved ink is counted: lit pixels
outside the box +218 and the non-black fraction +0.0032 (0.0934 to 0.0966, still 3.4%
under the 0.10 ceiling), lit inside the box +227 as the first line and the frame line's
upper rows move under the box. The white text adds neither hue (the blue-white count is
unchanged); the orange-red count sits 4 pixels lower because the moved lines' ink lands
on 4 orange-tinted star pixels the old, narrower debug-font lines did not reach. No
threshold in `tools/check_screenshot.py` was recalibrated for the move: the picture
passes with margin, so the shift is recorded here rather than the box widened.

The units left with the move: the offset's hour mark and the frame line's `ms` do not
print on the panel-font lines, because the panel charset (`data/fonts/panel-charset.txt`)
is uppercase-only by the font bead's Decision and `rdpq_text_printf` skips a glyph the
font does not carry, so a format naming them would print a number with a hole where the
unit was. They stay on the set-time screen's OFFSET field, the boot's `stage: time
source` log line and the measurement records. Extending the charset with `h`, `m` and `s`
instead was measured and rejected: the unit ink, about 150 counted pixels, does not fit
the headroom the simulated-pan smoke gate leaves — that gate's view measures 0.0987
against the same 0.10 ceiling without the units and 0.1009 with them — and a checker
threshold is not recalibrated to make room. The applied-instant line keeps date, time
and offset; the source name, the DST state and the speed tag the pre-move line carried
stay on the boot's `stage: time source` log line and the set-time screen's fields,
because the title-safe area's 256 px width — 25 characters at the loaded font's 10 px
advance — cannot hold the 33-character line docs/specs/N64P-7-prd.yaml US-1 and
docs/specs/N64P-8-prd.yaml EPIC-1 named.

## The panel hidden and shown, as measured at N64P-11

Run record: four `make smoke` runs at HEAD `3db6531` on this machine (Xvfb `:99`, ares'
lavapipe Vulkan device), two against the shipping tree with the panel hidden —
`make smoke` and `make smoke SIMULATED_PAN_FRAMES=120` — and the same two against a
measurement-only copy of the tree with the panel state `g_panel_on` initialised to 1,
the D-down toggle's own variable.  The shown runs could not be actuated through the
shipping control: this headless container gives ares no input path that reaches the
runtime gamepad — the udev driver finds no device (the container has no `/dev/input`),
the Xlib driver's keyboard reaches ares' mapping-capture UI but never the gamepad
evaluation (a `Down` binding saved in ares' own settings format, held under `xdotool`
with the window focused, leaves the captured picture pixel-for-pixel unchanged), and
ares' GDB debug server accepts `$M` memory writes and returns `$OK` without applying
them.  The copy differed from the shipping tree in that one initialiser and nowhere
else; it was discarded after the runs, and no build knob or runtime control was added.

Ticks are raw COP0 `COUNT` distances; the milliseconds this file quotes are those ticks
through `TICKS_TO_MS` (46,875 ticks/ms).  The ares wall-clock readout (`delta_ms`) is
reported only and gates nothing: it is `display_get_delta_time`, a whole number of
nominal ~16.715 ms VI intervals (libdragon `src/display.c:177`), seeded at one interval
on the first presented frame, and under lavapipe it carries host-side shader-compilation
cost the ROM's ticks do not see (the N64P-4 section above).  The moving/at-rest split is
the `proj` window against the 46,875-tick (1 ms) idle-cache bound
the former N64P-9 cost gate judged on; medians are `median_low`.

| frame kind | lines measured | total_ticks min .. max | total median | added_ticks min .. max | added median | worst added vs 156,250 |
| --- | --- | --- | --- | --- | --- | --- |
| opening view at rest, panel hidden | 14 | 749,279 .. 762,997 | 757,417 (16 ms) | 90,909 .. 102,251 | 95,003 (2 ms) | under |
| opening view at rest, panel shown | 16 | 768,132 .. 791,562 | 769,347 (16 ms) | 85,678 .. 115,933 | 101,250 (2 ms) | under |
| view moving (projection rebuilt), panel hidden | 5 | 1,919,509 .. 1,966,972 | 1,928,845 (41 ms) | 84,509 .. 107,405 | 98,428 (2 ms) | under |
| view moving (projection rebuilt), panel shown | 5 | 1,929,338 .. 1,978,190 | 1,947,761 (41 ms) | 86,927 .. 114,301 | 102,171 (2 ms) | under |
| at rest after the simulated pan, panel hidden | 16 | 773,230 .. 797,145 | 791,783 (16 ms) | 98,216 .. 105,567 | 101,321 (2 ms) | under |
| at rest after the simulated pan, panel shown | 19 | 790,998 .. 805,435 | 799,300 (17 ms) | 88,869 .. 116,035 | 103,520 (2 ms) | under |

**The 156,250-tick added-work budget holds at every row, with the panel shown or not.**
The worst `added_ticks` of each run is 102,251 / 115,933 / 107,405 / 114,301 / 105,567 /
116,035 — headroom of 53,999 / 40,317 / 48,845 / 41,949 / 50,683 / 40,215 ticks against
the 156,250-tick per-frame budget.  The panel's own added-work delta (shown minus
hidden, medians) is +6,247 ticks at the opening view, +3,743 on a moving frame and
+2,199 at rest after the pan.

The panel's whole-frame cost (shown minus hidden, medians) is +11,930 ticks (0.25 ms)
at the opening view, +18,916 (0.40 ms) on a moving frame and +7,517 (0.16 ms) at rest
after the pan, and the text stage carries it: `text_ticks` is 92,683 .. 94,993 with the
panel hidden against 107,039 .. 117,305 shown at the opening view — the panel's two
lines printing with the panel font inside the same text window the readouts and the
labels print in.

The totals against the older budgets are history, not this measurement's gate: the
hidden opening view sits 23,833 ticks under the 781,250-tick 60 fps budget at its median
(757,417) and the shown opening view 11,903 under (769,347), but the at-rest frames
after the pan sit over it in both builds (hidden median 791,783, worst 797,145; shown
median 799,300, worst 805,435) — the pre-existing at-rest overrun — and the moving
frames (medians 1,928,845 and 1,947,761, 41 ms) are over both 781,250 and the
1,562,500-tick 30 fps fallback, the projection rebuild that has carried every moving
frame since N64P-9, reported rather than fixed.  The two pre-existing red at-rest gates
the former `tests/test_n64p9_frame_cost.py` held are pre-existing, untouched and named
here: the steady-frame check (at-rest lines over the 781,250-tick budget — the overrun
`docs/reviews/N64P-8-final-review.md` records, its worst line 788,443 against 781,250)
and the pan-sequence check (the pan run over the 1,562,500-tick fallback); both live on
in `tests/test_frame_cost.py`'s `test_smoke_log_frame_totals_stay_inside_the_tick_budgets`,
which holds every logged frame to those two budgets.  No constant in that file or in
`tools/check_screenshot.py` was changed for these runs, and neither gate is re-derived.

Font provenance: the panel and the two always-on readouts print with the font the
staging recipe builds — `$(N64_MKFONT) --charset data/fonts/panel-charset.txt -s 16
--outline 1 --compress 0` (docs/DEVELOPING.md's Panel font build) — so the chosen mkfont
point size is **16**, and the loaded `rom:/DejaVuSansMono.font64` is **7,888 bytes**,
the glyph-limited build `tests/test_rom_dfs_assets.py` gates against a same-TTF
wide-glyph build.  The metrics the readout and panel baselines derive from are the
loaded font's own: a 10 px advance and the glyph bbox height, the same metrics the
title-safe section above records.

Decision: the shown runs are a measurement-only build.  The D-down toggle is the shipping
control and stays as shipped; the panel-shown column measures the shipping draw stage
gated on `g_panel_on`, booted with that variable set to 1 because no input path in this
container can actuate the toggle.  Nothing about the copy is committed, and no gate or
threshold constant was touched to make the runs possible.

Decision: the panel-ink shift over the checker's ceiling is recorded, not calibrated
away.  The panel-shown captured frames measure non-black fraction 0.1087 (opening view)
and 0.1107 (simulated pan) against the hidden build's 0.0972 and 0.0987 — the panel's
two lines of white ink over black sky — and both sit over `tools/check_screenshot.py`'s
`MAX_NONBLACK_FRACTION` (0.10), so those two runs' captures fail the sky rule while the
ticks above are complete.  The shipping default — the panel hidden — passes at 0.0972.
No threshold was recalibrated; the ceiling belongs to the picture the gate ships with.

Decision: the lit-pixel shifts this ticket's stages cause are recorded here rather than
absorbed by touching `tools/check_screenshot.py`'s constants: the horizon stage's +226
lit pixels and +0.0034 non-black fraction (the section above), the ground fill's zero
counted-pixel contribution (its rows recolour to a luma under `BLACK_LUMINANCE_MAX`),
and the moved readouts' +218 lit outside the box, +227 inside and +0.0032 non-black
fraction (the title-safe section below).  None of the three widened the box or
lowered the ceiling.

## Frame time at the zoom ladder's extremes, as measured at N64P-12

Two fresh `make smoke` runs at HEAD `29b4280`, one per end of the zoom ladder:
`make smoke ZOOM_STEP=0` (rung 0, the widest rung — the fixed 90 x 67.5 degree view the
ROM shipped with) and `make smoke ZOOM_STEP=4` (rung 4, the narrowest, 10 x 7.5
degrees), logging 22 and 32 `stage: frame timing:` lines. The rung comes from the
measurement knob `ZOOM_STEP` in `rom/Makefile` (gated by `tests/test_zoom_knob.py`), and
each run opens at its rung with no controller press mid-capture. Ticks are raw COP0
`COUNT` distances the pre-existing stage windows log, and milliseconds are those ticks
through `TICKS_TO_MS` (46,875 ticks/ms); medians are `median_low` of each run's lines.
Ares' wall-clock readout (`delta_ms`) is reported as a condition only and gates nothing.
The magnitude limit is vmag 6.5 at every rung: the packed catalog's cut
(`tools/pack_catalog.py`'s default limit) and the loader's cap are unchanged by the
zoom, so the column reads the same at both ends.

| zoom rung | field of view | magnitude limit | lines measured | total_ticks min .. max | total median | added_ticks min .. max | added median |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `ZOOM_STEP=0` (rung 0, widest) | 90 x 67.5 deg | vmag 6.5 | 22 | 855,767 .. 872,462 | 861,985 (18 ms) | 119,161 .. 148,003 | 136,296 (2 ms) |
| `ZOOM_STEP=4` (rung 4, narrowest) | 10 x 7.5 deg | vmag 6.5 | 32 | 269,377 .. 279,281 | 271,058 (5 ms) | 0 .. 6,181 | 2,065 (0 ms) |

**The narrow rung is the cheaper one, by the margin the ladder predicts.** Rung 4's
worst total line, 279,281 ticks (6 ms), sits 501,969 ticks under the 781,250-tick 60 fps
budget, and its worst `added_ticks`, 6,181, sits 150,069 under the 156,250-tick
added-work budget: the 10-degree opening field holds 13 of the 8,355 packed records (the
gnomonic count over the packed catalog at the fixed instant; rung 0's field holds
1,439), so per-frame draw work falls when zooming in — the direction
docs/specs/N64P-12-prd.yaml's performance constraint predicts. Both rungs' worst
`added_ticks` — 148,003 and 6,181 — stay inside the 156,250-tick added-work budget,
headroom 8,247 and 150,069 ticks: the zoom work adds nothing over that bound at either
extreme.

The widest rung's at-rest lines are over the 781,250 budget, and that is the
pre-existing red at-rest gate, inherited and untouched: `tests/test_frame_cost.py`
reads the live log against that budget and has stayed failing since N64P-8 recorded its
worst at-rest line at 788,443 against the 781,250 budget. This session's rung-0 run
lands in that same over-budget class — all 22 lines over it, worst 872,462, an overrun
of 91,212 ticks — and the measurement condition is stated rather than hidden: the run
presents at `delta_ms` 33.430 because the frame's own tick total, 18 ms, exceeds the
16.7 ms VI period and ares misses alternate VIs, while a same-session pre-zoom build
(`4e78e2d`, the commit before the zoom ladder landed) measures 749,279 .. 762,997
(median 757,417, 16 ms) at `delta_ms` 16.715, reproducing the row the panel section
above recorded bit-identically twice on this machine. The widest rung's at-rest frame
therefore measures dearer this session than the pre-zoom build does (861,985 against
757,417 medians, at different VI rates); that delta is recorded here for the
optimisation follow-up to triage and is not attributed by this ticket, and the inherited
gate stays red on it unchanged.

**The zoom numbers are not redder on the surfaces this ticket owns:** neither rung's
worst `added_ticks` exceeds the 156,250-tick added-work budget, the narrow rung's totals
sit under both the 781,250-tick and the 1,562,500-tick budgets by wide margins, no new
gate turns red, and no threshold in `tools/check_screenshot.py` was recalibrated; the
inherited at-rest gate stays failing exactly as it was, and the widest rung's
over-budget at-rest line is the inherited class reported above, not a new one.

Decision: the rung-4 run's captured picture fails `tools/check_screenshot.py`'s sky
rule — 421 lit of 69,120 counted pixels against `MIN_LIT_PIXELS` (600), 0 blue-white
against 100 and 4 orange-red against 200, non-black fraction 0.0111 — because the
10-degree field genuinely holds only 13 packed stars in the opening view plus the one
constellation segment crossing it, while the ticks the table reports are complete and
the run's boot stage lines are all present. The shipping default build passes the
checker on the same tree at 3,378 lit, 204 blue-white, 402 orange-red and non-black
fraction 0.0972. No threshold was recalibrated to make room — the ticket's
anti-pattern — and the failure is recorded here the way N64P-11 recorded its
panel-shown measurement runs' capture failure: a measurement run whose picture is not
the shipping picture, with its ticks intact.

With `ZOOM_STEP` unset the build logs stage lines identical to `ZOOM_STEP=0` — the same
22 lines with the same totals to the tick, the only difference in the two logs being a
host-side Vulkan compile-stall warning — so the shipping default reproduces today's
rung-0 picture exactly, which is the reliability constraint docs/specs/N64P-12-prd.yaml
sets for rung 0.

## The four smoke references and the AE ceiling, as measured at N64P-17

The gate compares every scene against a committed 320x240 reference
(`tests/references/scene0.png` .. `scene3.png`).  The references and the
`SMOKE_MAX_DIFF_PIXELS` ceiling both come from measurement, not from guesswork: 17
captures of the four fixed scenes (scene 0 five times, scenes 1-3 four times) ran the
gate's own chain -- `make -C rom SMOKE_SCENE=n`, ares under Xvfb `:99`, the
`xwininfo`-derived crop (768x576+236+177 on this machine), `import -window root`,
`convert -filter point -resize 320x240!` -- and the 28 pairwise
`compare -metric AE -fuzz 6%` counts between same-scene captures are the table below.
The scene column the table states is the one `rom/main.c`'s `g_smoke_scenes` row and
`tests/oracle.py` over `data/de421.bsp` agree on; the bodies column names what the
oracle places above the geometric horizon at Beacon at that instant, with the screen
position the rung-0 gnomonic projection puts an in-view body at.

| scene | instant (UTC) | view az/alt | rung | label tier | bodies above the horizon (oracle alt/az) | pairwise AE at 6% fuzz |
| --- | --- | --- | --- | --- | --- | --- |
| 0 | 2026-11-29T03:00:00Z | 180 / 30 | 0 (90 deg) | all | Moon +9.3 / 73.5 (off-screen), Saturn +40.8 / 222.3 at (260, 57) | 6 pairs 0, 4 pairs 296; max 296 |
| 1 | 2026-11-29T03:00:00Z | 180 / 30 | 0 (90 deg) | bodies | same as scene 0 | 6 pairs 0; max 0 |
| 2 | 2026-11-30T09:00:00Z | 180 / 30 | 0 (90 deg) | bodies | Moon +55.9 / 145.2 at (97, 12), Mars +54.5 / 136.3 at (77, 5), Jupiter +57.4 / 144.1 at (97, 5), Venus +4.2 / 106.4 (off-screen left); Sun -33.4 below | 3 pairs 0, 3 pairs 298; max 298 |
| 3 | 2026-11-29T03:00:00Z | 180 / 2 | 0 (90 deg) | all | Moon +9.3 / 73.5 and Saturn +40.8 / 222.3, both off-screen at this view; horizon line at row ~128 | 6 pairs 0; max 0 |

Every nonzero pair is exactly 296 or 298 pixels and its diff bounding boxes stay inside
one text row -- the frame-time readout, the `"%.1f"` of ares' wall-clock `delta_time`,
observed as 16.7 and 33.4 ms on this machine.  That line is the only per-run variable a
fixed-source boot has: the sky, the horizon and the labels are run-for-run identical
(every identical-readout pair compares 0), the date line never moves because a run on
the fixed fallback has no hardware clock to poll, and scenes 1-3, whose captures all
landed on the same reading, compare 0 everywhere.  A differing glyph cell in that line
costs about 99 pixels at 6% fuzz (296 and 298 over the three cells that change between
"33.4" and "16.7"), and the widest plausible pair of `"%.1f"` readings -- a
four-character reading against a five-character one, five cells changing -- bounds an
unmeasured capture at about 495 pixels.

Decision: `SMOKE_MAX_DIFF_PIXELS` is 1000 -- about twice the bound on the widest
unmeasured readout pair and about 3.4x the largest measured spread (298) -- so a host
whose frame timing lands the readout on a reading none of the 17 captures happened to
show still passes, while a real picture regression, which moves far more than one text
row, fails.  The derivation sits next to the constant in the root Makefile, and
`tests/test_make_gate.py` replays the gate's above-ceiling verdict against that
ceiling.

Decision: each scene's reference is the capture whose worst AE against its sibling
captures is smallest (ties to the earliest run): scene 0 from the first run, scenes 1-3
from the second.  The references are committed as captured -- no retouching, no
re-encoding -- and are regenerated only deliberately, with the reason recorded in
docs/DECISIONS.md.