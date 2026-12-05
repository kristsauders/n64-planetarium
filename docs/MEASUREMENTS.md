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