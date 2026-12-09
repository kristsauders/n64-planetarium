# Measurements and emulator-gate history

Engineering measurements kept here because tickets and reviews cite them: frame-time
tables, the star-colour census, and the history of the `make smoke` emulator gate. The
README carries the same material in pinned form (the tables it shows are checked by
tests); this file is the prose and the history around them.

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
284,109-tick after frame print `stage: first frame presented: delta_ms=16.715`. The tables are below, and the
evidence behind them is in [docs/specs/N64P-9-measurements.md](specs/N64P-9-measurements.md).

Current gate output, after the N64P-10 star-colour work (`make smoke`, default build):
`PASS build/smoke.png: 320x240, 1748 lit of 69120 counted pixels (7680 excluded in the
text box, 362 lit there), 218 blue-white and 415 orange-red of the lit pixels, non-black
fraction 0.0451, max luma 241`.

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

Ticks are raw COP0 `COUNT` distances; the milliseconds the README quotes are those ticks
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
fraction (the README's title-safe section).  None of the three widened the box or
lowered the ceiling.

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