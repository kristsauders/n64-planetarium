# N64 Planetarium

A planetarium app for the Nintendo 64: the real sky over Beacon, NY
(41.4897° N, -73.9713° east-positive, 60 m), with time travel, twilight and
constellations. Built with libdragon; runs on an EverDrive 64 X7 and in the ares
emulator.

- Plan, features and build order: [docs/PLAN.md](docs/PLAN.md)
- Accuracy budgets and the measured worst errors: [docs/ACCURACY.md](docs/ACCURACY.md)
- Rules and tool locations for coding agents: [AGENTS.md](AGENTS.md)
- Reference data: [data/README.md](data/README.md)

Status: build order step 1 (Python reference model) — stars, Sun, Moon, planets,
sidereal time and twilight are in and measured against Skyfield 1.49 with JPL DE421.
Step 2 (the portable C library) is in too: `src/sky/` reads the committed float32 vectors
in `tests/vectors/` behind `make test-c`, and `make cross` proves the same code compiles
and links for the VR4300.

## Commands

Every target is offline: nothing here runs `pip install`, an ephemeris download or
any other fetch. Inputs are either committed in the repo (`src/`, `tools/`,
`tests/`, `data/`) or produced by another target in the same `Makefile`.
Run them from the repository root; there is no install step.

### Gate targets

| command | what it actually runs |
| --- | --- |
| `make test` | `make lint`, then `make vectors-check`, then `python3 -m pytest -q tests`, then `make test-c` — the whole host-side gate, serialized even under `make -j` |
| `make test-c` | compiles every `src/sky/` unit plus `tests/c/main.c` with the library's own flags (`-std=c99 -Wall -Wextra -Werror -O2`), links them into `build/c/sky_harness` and runs it: every committed vector at Beacon and at both cross-check sites, inside the bands the generated header publishes; then compiles `src/render/starfield.c` with the `src/sky/` units it reaches (`coords.c`, `time.c`, `observer.c`) plus `tests/c/render_main.c`, links them into `build/c/render_harness` and runs it. `make test-c CC=/path/to/cc` picks the compiler |
| `make cross` | writes the MIPS stub main into `build/mips_stub.c`, compiles every `src/sky/` unit and that stub with `$(N64_INST)/bin/mips64-elf-gcc` (`-march=vr4300 -mtune=vr4300 -mabi=o64 -std=c99 -Wall -Wextra -Werror -O2`) into `build/mips/`, links `build/mips/mips_stub.elf` with `-lm` and `-Wl,--no-undefined`, and fails if `mips64-elf-nm -u` still reports an undefined symbol. `make cross N64_INST=/path/to/libdragon` or `CROSS_CC=`/`CROSS_NM=` picks the toolchain |
| `make lint` | alias of `make lint-python`: `python3 -m ruff check src tools tests` with the config in [pyproject.toml](pyproject.toml) |
| `make typecheck` | `python3 -m compileall -q src tools tests conftest.py`, then `python3 -m ruff check --select ANN src tools` |
| `make vectors` | `python3 tools/generate_vectors.py` — regenerates `tests/vectors/` |
| `make vectors-check` | `python3 tools/generate_vectors.py --check` — fails on any drift from the committed vectors |
| `make clean` | deletes `build/`, ROM outputs and the Python caches; never touches `tests/vectors/` or `data/` |

`make test` is the one command that must pass before any change is done. Its last
step is `make test-c`, the host C half of the gate; the Python half is the pytest
run before it.

Ruff is invoked as a Python module (`python3 -m ruff`) because no ruff console
script is guaranteed to be on PATH, and `make lint` / `make typecheck` stop with an
explanatory message if `$(PYTHON)` cannot import ruff rather than reporting a
vacuous pass. Point `PYTHON` at an interpreter that has it to change that:
`make lint PYTHON=/path/to/python`.

The C gate guards itself the same way: `make test-c` first compiles a trivial C
file with `$(CC)` (`gcc` by default), so a compiler that is missing, or a name that
is not one, stops the gate with a message naming `$(CC)` instead of comparing
nothing. Point it at a compiler with `make test-c CC=/path/to/cc`.

`make cross` is the console-side gate and the only target that touches the MIPS
toolchain: it proves that the portable library compiles and links for the VR4300
with the CPU/ABI flags `n64.mk` uses, on its own, without `n64.mk`, libdragon or a
ROM link script — `-ffast-math`, `-std=gnu17`, `-include ktls.h`, `-ldragon`,
`-ldragonsys` and `-Tn64.ld` are deliberately absent, because the numbers the
committed vectors were generated with depend on that.  A missing cross compiler
stops it with a message naming the path it expected, and no `make test` target
depends on the toolchain, so the host gates still run without it.

`make typecheck` is the static gate available offline on this machine: no mypy,
pyright or pytype is installed and installing one is not allowed here. It checks
what can be checked here — that every Python file compiles, and that the `src/` and
`tools/` APIs carry annotations. A real type checker replaces this target when one
becomes available; the other gates do not change.

### Console target

| command | what it actually runs |
| --- | --- |
| `make rom` | `python3 tools/pack_catalog.py --out-dir rom/filesystem` — stage the packed star catalog into the directory `rom/Makefile` names as its DragonFS root — then `make -C rom`, which compiles `rom/main.c` plus the `src/sky/` and `src/render/` units with the libdragon flags, links `rom/build/rom.elf`, packs `rom/build/rom.dfs` from `rom/filesystem/` with `mkdfs`, and assembles `rom/rom.z64` with `n64tool` |
| `make smoke` | `make rom`'s staging and build, then boot `rom/rom.z64` with `ares --setting Audio/Driver=None` under `Xvfb` (display `:99`, audio off) so `rom/main.c` logs its stages to `build/ares_stdout.log`; wait the fixed `SMOKE_WAIT_SECONDS` (`20`) for a presented frame, capture it with ImageMagick's `import`, derive the render-surface rectangle at runtime from `xwininfo` (the largest unnamed child, so the menu/status chrome is excluded), point-scale it to `build/smoke.png` at `320x240`, and run `python3 tools/check_screenshot.py --image build/smoke.png`. `ares` and `Xvfb` are trapped and reaped on every exit path. Needs `ares`, `Xvfb`, ImageMagick and `xwininfo` on `PATH`; a missing one is named and the gate stops before anything starts. `$(SMOKE_RDP_GUARD)` then reads `build/ares_stdout.log`: if ares reported no RDP renderer (`No RDP rendering support`, `Vulkan init failed`, `Failed to create Vulkan instance`, `Found no Vulkan GPU`), the gate names the Vulkan driver ares needs and exits 2 instead of capturing a picture no emulator drew |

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
evidence behind them is in [docs/specs/N64P-9-measurements.md](docs/specs/N64P-9-measurements.md).

`make rom` is the only target here that needs the N64 toolchain (`N64_INST`, default
`/opt/libdragon`), because it is the one that reaches `rom/Makefile` — the only Makefile
in the repository that includes `n64.mk`. That is where the console compile flags and the
ROM link inputs (`-ldragon`, `-ldragonsys`, `-Tn64.ld`) apply; none of them appears in a
host recipe in the root `Makefile`, so `make test` still passes on a machine with no MIPS
toolchain: `rom` is not a prerequisite of `test`. The catalog is staged by the root target
and never produced by `rom/`, which stops with a message naming `rom/filesystem/stars.bin`
if it is missing. `make clean` removes `rom/build/` and `rom/filesystem/stars.bin`, and no
ROM output is committed.

`make test` and `make rom` together are the completion commands of this repository: the
first is the host gate every change must pass, the second is the ROM build the console
steps are done when they produce. Any change that touches the ROM has a third: it must also
pass `make smoke`, the emulator gate over the screen that ROM draws.

### Running one test file

The suite is plain pytest over the repository, so a single file (or a single
test within it) is a normal pytest invocation from the repository root:

```sh
python3 -m pytest -q tests/test_sun.py
python3 -m pytest -q tests/test_oracle_planets.py -k every_body
python3 -m pytest -q tests/test_twilight.py::test_boundaries_are_ordered_and_inside_the_utc_day
python3 -m pytest -q tests/test_sky_time.py
python3 -m pytest -q tests/test_sky_coords.py
python3 -m pytest -q tests/test_sky_sun_c.py
python3 -m pytest -q tests/test_sky_twilight_c.py
python3 -m pytest -q tests/test_sky_moon_c.py
python3 -m pytest -q tests/test_sky_planets_c.py
python3 -m pytest -q tests/test_sky_harness_c.py
python3 -m pytest -q tests/test_render_starfield_c.py
```

`conftest.py` at the repository root puts `src/` and `tests/` on `sys.path` and
holds the session fixtures (`catalog`, `beacon`, `oracle`) that load the BSC5
catalog, the Beacon observer and the DE421 kernel once per session instead of once
per test, so no `pythonpath` ini option or install step is needed.

The console side runs through the same runner. `tests/test_sky_time.py` compiles
`src/sky/time.c` with the library's own `gcc -std=c99 -Wall -Wextra -Werror -O2` flags,
links it with `tests/c/time_main.c`, and runs that harness, which diffs every
committed instant against `tests/vectors/sky_vectors.h`. `tests/test_sky_coords.py`
does the same for `src/sky/coords.c` and `src/sky/observer.c` through
`tests/c/coords_main.c`: the precession matrices, the Beacon horizon basis, the star
altaz on the committed instants, the two polar sites, and the convention counts that
prove azimuth, longitude and elevation are read the way the committed vectors read
them.  `tests/test_sky_sun_c.py` does it for `src/sky/sun.c` through
`tests/c/sun_main.c`: the truncated Meeus series, the folded
`-(0.00569 + 0.00479 sin Omega)` correction, the distance law and the twilight sun
altitude, on the same instants and the same two polar sites, with the constants and
coefficient tables compared against `skymodel.sun`.  `tests/test_sky_twilight_c.py`
does it for `src/sky/twilight.c` through `tests/c/twilight_main.c`: the committed
`twilight.class` strings compared exactly at all 60 site instants, the ladder fed the
committed sun altitudes as well as the ported ones, and the four limits approached from
both sides as float32 altitudes, since they stay double.  `tests/test_sky_moon_c.py` does
it for `src/sky/moon.c` through `tests/c/moon_main.c`: the 34 DE421-fitted rows and every
coefficient transcribed in `skymodel.moon`'s declaration order, the distance inverted from
the horizontal parallax, and the phase angle, illuminated fraction, mean age and phase
name at Beacon and at both polar sites.  `tests/test_sky_planets_c.py` does it for
`src/sky/planets.c` through `tests/c/planets_main.c`: the committed element table and body
order, the float32 Kepler solve, and each body's place, distance and altaz at every
instant and site, each compared against the column its own name points at.  No emulator is
needed for those gates, so `make test` covers the C port too.  `tests/c/main.c` is the
harness that runs
the whole `src/sky/` path at once: every committed field at Beacon and at both
cross-check sites, each measured against the band the generated header publishes for
it, with a worst-error table printed and written to `build/worst_errors.txt` on a pass
and on a failure alike.  `tests/test_sky_harness_c.py` is its gate and `make test-c` is
its command.  `tests/test_render_starfield_c.py` does it for the first render unit,
`src/render/starfield.c`, through `tests/c/starfield_main.c`: the 90 x 67.5 degree gnomonic
projection on the 320x240 screen, the star at the look direction landing at (160, 120), the
cull of every star past the 90 degree asymptote (invisible, and with finite small coordinates
rather than a tangent-plane number), the off-screen bound rule, and the analog-stick look
control wrapping azimuth into [0, 360) and clamping altitude into [0, 90], and the
magnitude map: `starfield_magnitude_scale` giving 3 px at vmag 0.0 and 1 px at vmag 6.5,
clamping every magnitude outside that packed range onto the end it is past, strictly
decreasing over a 0.0 .. 6.5 sweep, and never leaving [1, 3] px.  It has no
committed vector column yet — `tests/vectors/` describes the sky, not the screen — so the
gate re-derives every printed position from its own double-precision tangent-plane oracle
and every printed size from a double-precision two-point interpolation, and compares in
 float32 terms.  `make test-c` also builds `src/render/starfield.c` together with
the `src/sky/` units its link reaches — `coords.c`, `time.c` and `observer.c` — and
`tests/c/render_main.c` into `build/c/render_harness` and runs it, so the render unit is
compiled and checked by `make test` on the library's own flags without needing pytest.

Beyond the unit level, `tests/test_catalog_render_pipeline.py` compiles
`tests/c/pipeline_main.c` with the same units and runs the whole part-1 frame pipeline on
real bytes: it loads the `stars.bin` that `tools/pack_catalog.py` writes, computes the
one fixed night at Beacon with the `src/sky/` core, keeps the stars above the horizon, and
projects them through the opening view (azimuth 180, altitude 30) onto the 320 x 240 screen
with `starfield_project`.  It is the gate that ties the packer's layout, the fixed-instant
horizon filter and the projection together — the ROM's own pipeline, run headlessly on the
host here rather than in the emulator, which checks the same pipeline through `make smoke` —
and it runs under `make test`, or on its own with
`python3 -m pytest -q tests/test_catalog_render_pipeline.py`.

### Vectors

`tools/generate_vectors.py` is the only thing that writes `tests/vectors/`, so both
vector targets fail loudly if it is missing rather than passing with nothing
checked. `tests/` and the C side read those committed files instead of importing
Skyfield: the vectors are the contract between the Python model and the console
code. `python3 tools/generate_vectors.py --out-dir DIR` writes a regeneration
somewhere else, so a check can byte-compare without touching the committed files.
`tests/test_vectors.py` is the schema half of that contract: it regenerates into a
scratch directory and byte-compares, and it pins the counts (20 instants, 50 stars,
8 planets), the value ranges, the 6-decimal float32 form, the mandatory instant
`2026-11-29T03:00:00Z` and the four named stars the vectors carry (Sirius HR 2491,
Polaris HR 424, Vega HR 7001, Betelgeuse HR 2061, plus the catalog's brightest
fill).  `tests/vectors/sky_vectors.h` is generated next to the three JSONs by the same
run and carries the same contract in C: the 20 instants as UTC calendar components
plus their committed Julian dates, the 50 star inputs, the 8 planet names, the
observer block, one array per committed output field, and a `{field, value}` band per
tolerance map, so the C port reads its margins from the same file that names the
numbers.  `tests/vectors/site_crosscheck.json` is the same model at the two polar
sites `tests/test_twilight.py` uses (78° N and 78° S at 15° E): 20 instants at each,
borrowing the Beacon bands through `tolerances_from` rather than adding any of its
own, and the header mirrors it with a `SkySite` table and one
`SKY_SITE_XCHECK_<SITE>_<FIELD>` array per committed field.  The generator refuses to
write a record set with a field that has no band and no categorical entry.

## Running the ROM

`make rom` writes `rom/rom.z64`: a big-endian N64 ROM titled "Star Field" whose
DragonFS image carries the packed star catalog at the DFS root. Two gates cover the ROM
here. The code linked into it is gated by the host gates — `make test-c` over `src/sky/`
and `src/render/`, `make cross` for the VR4300 compile and link — and the ROM itself is
built by `make rom`, the only host target that needs `N64_INST`. What the ROM puts on the
screen is gated by the emulator gate `make smoke`, which boots this same `rom/rom.z64` in
ares under `Xvfb` and hands the captured frame to `tools/check_screenshot.py`. That gate is
deliberately separate from `make test`: `smoke` is not a prerequisite of `test`, so the host
gates stay runnable where an emulator cannot run while the screen is still checked where one
can. It passes on the current ROM. No gate asserts how fast it runs; the frame-time tables in
`### Frame time before and after (N64P-9)` are reported measurements, not a gate.

`rom/Makefile` also takes a build-time measurement input, `SIMULATED_PAN_FRAMES` (its own
default `0`): `make rom SIMULATED_PAN_FRAMES=120` builds a ROM in which the first 120 frames
move the look direction by `0.5°` of azimuth and `0.1°` of altitude per frame instead of
whatever the stick says, which is how the frame loop is measured while panning without
shipping a control for it (docs/specs/N64P-9-prd.yaml US-7). Pass it to `make smoke` the
same way to get it under the emulator: `build/ares_stdout.log` then carries a
`stage: simulated pan: frames=<int> az_delta_deg=<float> alt_delta_deg=<float> az_deg=<float>
alt_deg=<float>` line on each measurement frame, and the deltas are `frames * 0.5` and
`frames * 0.1` exactly. A build of the default `0` compiles none of that code: the branch,
the counters, the line and its macros all sit inside `#if SIMULATED_PAN_FRAMES > 0`, and
`make rom` writes the same program it wrote before the define existed.

### Frame time before and after (N64P-9)

Measured by `make smoke` on this worktree: the default build (opening view, azimuth 180 / altitude 30, 21
`stage: frame timing:` lines) and `SIMULATED_PAN_FRAMES=120` (22 lines: 4 inside the simulated pan, 18 with the
view at rest again). Before = HEAD `470d910` (no cached basis, no view cache), after = HEAD `1df7c1f` (cached
basis + idle-view cache; the grey-quantisation epic was skipped, so nothing drawn changed). Ticks are raw COP0
`COUNT` distances and are host-speed independent; ms is those ticks through `TICKS_TO_MS` (46,875 ticks/ms).
`cpu` is the window from before `starfield_apply_view` to after `draw_stars` and therefore **contains** `proj`;
the draw queue on its own is `cpu − proj`. Values are medians; every table's min .. max range and both runs' full
stage lines are in [docs/specs/N64P-9-measurements.md](docs/specs/N64P-9-measurements.md), which these tables are
copies of.

Opening view, steady frames:

| stage | before ticks | before ms | after ticks | after ms |
| --- | --- | --- | --- | --- |
| projection+draw-queue (cpu) | 8049557 | 171 | 252715 | 5 |
| — projection (proj) | not split before | — | 680 | 0 |
| — draw-queue (cpu − proj) | not split before | — | 252099 | 5 |
| star-draw (rdp drain) | 11343 | 0 | 11265 | 0 |
| text | 11545 | 0 | 11507 | 0 |
| **total** | **8073455** | **172** | **276115** | **5** |

Panning, frames with the view moving (before, every pan frame re-projected the field, so this is the before
counterpart of the after rebuilt-frame median):

| stage | before ticks | before ms | after ticks | after ms |
| --- | --- | --- | --- | --- |
| projection+draw-queue (cpu) | 7245980 | 154 | 1050063 | 22 |
| — projection (proj) | not split before | — | 800043 | 17 |
| — draw-queue (cpu − proj) | not split before | — | 250020 | 5 |
| star-draw (rdp drain) | 13052 | 0 | 11064 | 0 |
| text | 11495 | 0 | 12491 | 0 |
| **total** | **7269906** | **155** | **1074466** | **22** |

Panning run, frames at rest after the 120 simulated frames (the before run has no such frames — it re-projected
every frame, which is why its column is the same before numbers):

| stage | before ticks | before ms | after ticks | after ms |
| --- | --- | --- | --- | --- |
| projection+draw-queue (cpu) | 7245980 | 154 | 263415 | 5 |
| — projection (proj) | not split before | — | 0 | 0 |
| — draw-queue (cpu − proj) | not split before | — | 262971 | 5 |
| star-draw (rdp drain) | 13052 | 0 | 14869 | 0 |
| text | 11495 | 0 | 11520 | 0 |
| **total** | **7269906** | **155** | **291431** | **6** |

The ares wall-clock readout (`delta_ms`, the number in the top-left corner) beside those totals, reported only and
gating nothing:

| readout | before | after |
| --- | --- | --- |
| opening view, first presented frame | 16.715 | 16.715 |
| opening view, steady frames | 183.866 (11 VI intervals; one outlier 187.413) | 16.715 on 20 of 21 lines (first timing line 26.001) |
| panning, first measured frame | 16.715 | 56.223 |
| panning, view-moving frames | 16.715 on every measured frame | 33.430 on 3 of 4 lines |
| panning, frames at rest after the simulated pan | — | 16.715 on 17 of 18 lines (one 16.723) |

**The acceptance metric is the emulated tick total, not the readout** (docs/specs/N64P-9-interview.yaml Q01). At
`TICKS_PER_SECOND / 60` = 781,250 ticks per 60 fps frame (16.7 ms), and 1,562,500 ticks for the 30 fps fallback
docs/specs/N64P-9-interview.yaml Q03 accepts:

| frame kind | after total ticks | 60 fps budget | 30 fps fallback |
| --- | --- | --- | --- |
| opening view at rest | 269346 .. 290012 (median 276115, 5.9 ms) | under | under |
| at rest after the simulated pan | 283171 .. 301052 (median 291431, 6.2 ms) | under | under |
| view moving (projection rebuilt) | 1074391 .. 1101269 (median 1074466, 22.9 ms) | **over** | under |

So 16.7 ms is reached on every steady-state frame and **not** reached on a frame that rebuilds the projection: that
rebuild alone is 783,936 .. 819,823 ticks, above the 781,250-tick budget. The limit hit there is the ROM's own CPU
math for the projection rebuild (the per-kept-star dot products, the forward-component cull and the two gnomonic
divisions), on top of the ~250k-tick draw-queue stage, which is host-side RDP (`rdpq_fill_rectangle` queueing
against paraLLEl-RDP) rather than CPU math. The **measured best** on a moving view is **1,074,391 ticks
(22.92 ms)** — over 60 fps, inside the 30 fps fallback, and 6.8x better than the 7,269,906-tick before pan median.
The on-screen frame-time readout in the ROM is unchanged by this ticket.

### Emulator smoke test

`make smoke` is the emulator gate, and the only target that boots the ROM in an emulator:

- **Prerequisites:** `ares`, `Xvfb`, ImageMagick (`import` and `convert`), `xwininfo` and
  coreutils `timeout` on `PATH` — exactly the launchers `SMOKE_TOOLS` names and the recipe
  runs. Each is probed with `command -v`, so a missing one is named and the gate exits 2
  before Xvfb or ares is started rather than starting a partial run.
- **What it runs:** `make rom`'s staging and build, then `Xvfb :99`, then
  `DISPLAY=:99 ares --setting Audio/Driver=None rom/rom.z64` (stdout to
  `build/ares_stdout.log`), a poll for the ares window, then the fixed settle wait
  `SMOKE_WAIT_SECONDS` (`20` s), the render-surface rectangle read from `xwininfo`, and
  `convert` cropping and point-resizing the capture to `build/smoke.png` for
  `python3 tools/check_screenshot.py --image build/smoke.png`. `ares` and `Xvfb` are reaped
  by a trap on every exit path, and an INT or TERM reaps them and ends the run (130, 143)
  instead of carrying on with a dead emulator.
- **Time bounds:** the settle wait is the fixed `SMOKE_WAIT_SECONDS`; ares runs uncapped, so
  no frame count is asserted. `SMOKE_WINDOW_TIMEOUT_SECONDS` (`30`) bounds the window poll
  and `SMOKE_TIMEOUT_SECONDS` (`90`) the whole run: the time left under it is recomputed
  after every phase, and the steps that can block (`import`, the two `convert`s, the
  checker) each run under `timeout -k 5 <seconds left>`, so a stalled one fails the gate
  rather than hanging it.
- **Exit codes:** 0 on a pass; 2 for a missing tool, a window that never appeared, a step
  that spent or was killed by its time bound, or an ares log reporting no RDP renderer
  (which is an environment gap, not a ROM fault); 1 when the checker refuses the captured
  picture.
- **Separation from `make test`:** `smoke` is not a prerequisite of `test` and no host gate
  reaches it, so `make test` still passes on a machine that cannot run an emulator, while
  `make smoke` is the gate that requires one. `build/smoke.png` is build output under the
  gitignored `build/` tree, and no screenshot or PNG fixture is committed.
- **Planned, not current:** comparing the captured picture against a committed reference
  image is a later addition. Today the checker measures statistics only — the 320x240 size,
  enough lit pixels outside the frame-time text box, and a black sky around them.

To see it on a real console or in an emulator, copy or load the one file it produces:

- **EverDrive 64 (X7, the hardware this project targets):** copy `rom/rom.z64` onto
  the EverDrive's SD card exactly as any other N64 ROM is copied, then boot it from
  the EverDrive menu. The catalog travels inside the `.z64` — `rom/main.c` does
  `dfs_init(DFS_DEFAULT_LOCATION)` and `dfs_open("stars.bin")`, so the card holds
  that single file and no companion data next to it.
- **ares:** load `rom/rom.z64` as a normal N64 ROM. The emulator gate `make smoke` boots
  the same file headlessly here (`ares` under `Xvfb`, audio off) and checks the captured
  frame, so the emulated path is exercised on this machine by `make smoke` and not by
  `make test`.

What it draws: the one fixed instant `2026-11-29T03:00:00Z` over `SKY_OBSERVER_BEACON`
(docs/specs/N64P-3-prd.yaml fixes it), computed once at boot by `sky_time_build`,
precessed and put on Beacon's horizon per catalog record, then shown through the fixed
90 x 67.5 degree gnomonic view of `src/render/starfield.h` on the 320x240 screen,
panned by the port 1 analog stick (`starfield_apply_view`, altitude clamped to
`[0, 90]`). Each visible star is a filled rectangle whose size comes from
`starfield_magnitude_scale` (1..3 px over the packed vmag range); the frame time is
printed in the top-left corner. B-V is in every record and is not consulted by any of
that in part 1.

If the catalog is not in the image, or its header is not what the format says, the ROM
does not draw a broken sky: `catalog_load` in `rom/main.c` checks the magic, the version,
the record size against its own `struct star_entry`, the count against the file length and
the `STARS_MAX_RECORDS` capacity, and stops with an on-screen message naming which of
those failed.

## stars.bin format

`tools/pack_catalog.py` writes `stars.bin` (into `build/` by default, into
`rom/filesystem/` under `make rom`). It is a 16-byte header followed by fixed 16-byte
records, all fields little-endian, i.e. the byte order the VR4300's own reader has to
byte-assemble on its big-endian o64 ABI.

Header, 16 bytes:

| bytes | type | field |
| --- | --- | --- |
| 0-3 | `char[4]` | magic `N64P` |
| 4-5 | `u16` | format version, `1` |
| 6-7 | `u16` | record size, `16` |
| 8-11 | `u32` | record count |
| 12-15 | `u32` | magnitude cutoff as IEEE-754 binary32 bits (`6.5` → `0x40D00000`) |

Record, 16 bytes — the mirror of `struct star_entry` in `src/render/starfield.h`:

| bytes | type | field |
| --- | --- | --- |
| 0-3 | `f32` | J2000 right ascension, hours (`ra_hours`) |
| 4-7 | `f32` | J2000 declination, degrees (`dec_degrees`) |
| 8-11 | `f32` | visual magnitude (`vmag`) |
| 12-15 | `f32` | B-V colour index (`bv`), or the quiet NaN `0x7FC00000` when BSC5 leaves B-V blank |

What the packer puts in those records:

- **Magnitude cutoff:** only records with `vmag` strictly less than the cutoff are
  packed (`--limit-mag`, default `6.5`), so a star at exactly the cutoff is out, and the
  cutoff that was applied is written into the header as float32 bits.
- **Ordering:** records are sorted by `(vmag, hr)` — the same total order
  `skymodel.catalog.brightest` commits — not by the order the BSC5 lines were read in.
- **Selection first, cut second:** the position-less BSC5 rows (the 14 novae and
  extragalactic entries `catalog.py` skips) are already gone before the magnitude cut,
  and the record count is counted from the data rather than written by hand.
- **Blank B-V is a value, not a missing field:** it is written as the quiet NaN
  `0x7FC00000`, which `unpack_catalog` reads back as `None` and the ROM never touches.
- **B-V is packed and unused in part 1:** it is in the file so a later tinting step can
  use it; no part of the current star field reads it.
- **Every number is float32:** a catalog value that is not a finite float32 is a hard
  pack failure naming its HR, so no NaN position reaches the console.

`python3 tools/pack_catalog.py --check --out-dir DIR` regenerates the blob in memory and
fails on any byte of drift against the file already there, which is what `make rom`
depends on: the same catalog always gives the same bytes.

## Layout

| path | responsibility |
| --- | --- |
| `conftest.py` | root pytest config: `sys.path` for `src/` and `tests/`, session fixtures `catalog`, `beacon`, `oracle` |
| `src/skymodel/__init__.py` | the package: `__version__` (written into the vector headers so the C side can tell which model produced them) and lazy PEP 562 submodule imports |
| `src/skymodel/precision.py` | float32 helpers (`sinf`, `cosf`, `atan2f`, `sqrtf`, …) that every angular and positional computation goes through, so the Python values match the console's `sinf`/`cosf` bit for bit |
| `src/skymodel/observer.py` | the `Observer` value object and the `BEACON` constant: the only place the site numbers live; longitude is east-positive, so Beacon is `-73.9713` |
| `src/skymodel/timeutils.py` | UTC ↔ Julian date, Julian centuries `T`, GMST and local sidereal time (IAU 2000 earth-rotation polynomial plus the IAU Circular 179 precession-in-RA series), and the `DUT1 = 0.0` scale policy |
| `src/skymodel/coordinates.py` | the shared frame spine: unit vectors, IAU 2006 precession, the equatorial ↔ horizon conversion (azimuth north through east), mean obliquity, separations |
| `src/skymodel/catalog.py` | the Yale BSC5 reader: the only module that knows the fixed-width byte offsets of `data/bsc5.dat.gz`; returns 9,096 `StarRecord`s of the 9,110 entries (the 14 position-less novae and galaxies are skipped) |
| `src/skymodel/sun.py` | the truncated Meeus ch. 25 Sun: mean longitude/anomaly, equation of centre, the `-0.00569 - 0.00479 sin Ω` apparent correction, distance; `sun_altitude`/`sun_altaz` put it on Beacon's horizon |
| `src/skymodel/moon.py` | the truncated Meeus ch. 47 Moon (34 DE421-fitted rows: 22 longitude, 12 latitude, 8 parallax terms): geocentric place, distance, phase angle, illuminated fraction, mean age, phase names |
| `src/skymodel/planets.py` | nine bodies (eight planets plus Earth) as six Standish-style `value + rate · T` elements fitted to DE421 over 1900–2050, the float32 Kepler solve and the geocentric place into RA/Dec and alt/az |
| `src/skymodel/twilight.py` | the Sun-altitude ladder `night → astronomical → nautical → civil → day`, the class at an instant, and the crossing instants of a UTC day |
| `src/sky/sky.h` | the single public header of the portable C99 sky library: every struct, every `sky_`/`skytime_` entry point, and the caller-valid input ranges each one binds — see the [C API](#c-api) section |
| `src/sky/time.c` | the once-per-frame time setup: UTC calendar ↔ Julian date, Julian centuries `T`, GMST and LST, the `DUT1 = 0.0` policy, and the degree/hour wraps |
| `src/sky/coords.c` | the frame spine: the `sky_sinf`/`sky_cosf`/`sky_atan2f`/`sky_asinf`/`sky_sqrtf` wrappers (the only place the library calls libc trig), unit vectors, the IAU 2006 precession matrix, `sky_precess`, the equatorial ↔ horizon conversion, mean obliquity |
| `src/sky/observer.c` | `sky_observer_beacon` (`SKY_OBSERVER_BEACON`) and `sky_observer_horizon_basis`: the site numbers, and the latitude trig a caller caches while iterating bodies |
| `src/sky/sun.c` | the truncated Meeus ch. 25 Sun series as `double` element lines wrapped into float32 angles: apparent place, distance, and the geometric altitude the twilight ladder reads |
| `src/sky/moon.c` | the truncated Meeus ch. 47 Moon on the same 34 DE421-fitted rows: geocentric place, distance, parallax, phase angle, illuminated fraction, mean age, phase names |
| `src/sky/planets.c` | the committed `SKY_PLANET_ELEMENTS` table (`value + rate · T`, the eight bodies), the float32 Kepler solve, and the heliocentric/geocentric state and place |
| `src/sky/twilight.c` | the `double` ladder thresholds (`−0.8333`, `−6`, `−12`, `−18` deg) and `sky_twilight_class` / `sky_twilight_class_at` |
| `src/render/` | the console render layer directory: `starfield.h` and `starfield.c` below, `src/sky/` units on its link reach, and the units `make test-c` builds into `build/c/render_harness` and `make rom` compiles for the VR4300 |
| `src/render/starfield.h` | the render layer's public header: the packed catalog record, the `star_view` look direction, the `star_screen` result and the fixed 90 x 67.5 degree view on the 320x240 screen |
| `src/render/starfield.c` | the gnomonic projection (`starfield_project`), the magnitude-to-point-size map (`starfield_magnitude_scale`, 1..3 px over the packed vmag range) and the analog-stick look control (`starfield_apply_view`); plain C99 on `<math.h>` and `src/sky/sky.h`, every angle, coordinate, magnitude and size float32 |
| `rom/` | the console program: `rom/main.c` (DragonFS catalog load with header validation, the one fixed night at Beacon, the stick-panned frame loop and the `SIMULATED_PAN_FRAMES` measurement branch), `rom/Makefile` (the only Makefile that includes `n64.mk`; `N64_MKDFS_ROOT := filesystem`, `SIMULATED_PAN_FRAMES ?= 0`), `rom/filesystem/stars.bin` and `rom/rom.z64` as staged and built output — never committed, `make clean` removes them |
| `tools/generate_vectors.py` | writes `tests/vectors/`: byte-deterministic, host-independent, model called exactly the way the C port will call it |
| `tools/pack_catalog.py` | writes `stars.bin` from the catalog module's own `StarRecord`s: the cut at `vmag < 6.5`, the `(vmag, hr)` order, the 16-byte header and records of [the format section](#starsbin-format), and `--check` for byte drift |
| `tools/check_screenshot.py` | the checker `make smoke` runs on `build/smoke.png`: a stdlib PNG reader plus the three named-threshold rules (the 320x240 size, `MIN_LIT_PIXELS` lit pixels outside `TEXT_REGION_EXCLUDE`, and a black sky within `MAX_NONBLACK_FRACTION`); exits 0 on a pass, 1 on a threshold violation, 2 on an unusable input |
| `tests/` | the pytest suite; `tests/oracle.py` is the Skyfield + DE421 oracle handle that every oracle test goes through |
| `tests/vectors/` | the committed float32 vector contract (`instants.json`, `model_outputs.json`, `site_crosscheck.json` for the 78 N / 78 S cross-check) plus the generated C header `sky_vectors.h` the C port diffs against |
| `tests/c/` | the host C harnesses: `main.c` (the whole `src/sky/` path at once) and `render_main.c` (the projection, look control and magnitude map of `src/render/starfield.c`), both of which `make test-c` builds and runs, plus the harnesses the pytest gates compile and run — per-unit `time_main.c`, `coords_main.c`, `sun_main.c`, `twilight_main.c`, `moon_main.c`, `planets_main.c`, `starfield_main.c`, the end-to-end `pipeline_main.c` (the packed `stars.bin` through the fixed-instant sky core into the opening-view projection), and the N64P-9 cost gate `n64p9_cost_main.c` (the cached unit-vector/basis path against `starfield_project` at the opening view and the views a pan walks it through) |
| `tests/test_screenshot_checker.py` | the gate over `tools/check_screenshot.py`: `classify_pixels` on in-memory RGB arrays and `check_image`/`main` on PNGs written into `build/screenshot_fixtures/` by its own stdlib writer — the drawn field it must accept and the four refusals (all black, too few lit, mostly white, text only inside `TEXT_REGION_EXCLUDE`), each with its exit code, plus the calibration pin of `MIN_LIT_PIXELS` to the pipeline harness's drawn-star count; no PNG fixture is committed |
| `data/` | `de421.bsp` (JPL DE421, 1900–2050), `bsc5.dat.gz` and its format description `bsc5-readme.txt`; see `data/README.md` |
| `docs/` | `docs/PLAN.md` (plan, features, build order) and `docs/ACCURACY.md` (budgets and measured worst errors) |

## C API

`src/sky/sky.h` is the single public header of the portable C99 sky library: every struct
(`sky_observer`, `sky_time`, `sky_radec`, `sky_altaz`, `sky_vector`, `sky_state`,
`sky_geocentric`, `sky_moon`, `sky_horizon_basis`), every entry point, and the ranges
below are declared there, and the seven `.c` files under `src/sky/` only implement them.
The library includes no libdragon or platform header, allocates nothing, returns no status
code, and every `out_*` result is caller-provided; the usual frame is one
`sky_time_build` call plus the per-body calls that read the resulting
`const struct sky_time *`.

| area | entry points, all in `src/sky/sky.h` |
| --- | --- |
| time | `skytime_jd_from_utc`, `skytime_julian_centuries`, `skytime_gmst_hours`, `skytime_lst_hours`, `skytime_normalize_deg`, `skytime_normalize_hours`, `sky_time_build` |
| coordinates | `sky_sinf`, `sky_cosf`, `sky_atan2f`, `sky_asinf`, `sky_sqrtf`, `sky_deg_to_rad`, `sky_rad_to_deg`, `sky_unit_vector`, `sky_precession_matrix`, `sky_precess`, `sky_altaz_from_equatorial`, `sky_mean_obliquity_degrees`, `sky_radec_from_vector` |
| observer | `sky_observer_horizon_basis`, `SKY_OBSERVER_BEACON` |
| Sun | `sky_sun_apparent_position`, `sky_sun_distance_au`, `sky_sun_altitude` |
| Moon | `sky_moon_geocentric_position`, `sky_moon_distance_km`, `sky_moon_parallax_degrees`, `sky_moon_altaz`, `sky_moon_phase_angle_degrees`, `sky_moon_illuminated_fraction`, `sky_moon_age_days`, `sky_moon_phase_name` |
| planets | `sky_heliocentric_state_vector`, `sky_geocentric_state_vector`, `sky_planet_geocentric_radec`, `sky_planet_altaz` |
| twilight | `sky_twilight_class`, `sky_twilight_class_at` |

Valid caller input (the header states each range next to the declaration that binds it,
and `src/sky/sky.h` restates all of them once at the top):

- **Calendar:** the `year`, `month`, `day`, `hour`, `minute`, `second` of
  `skytime_jd_from_utc` and `sky_time_build` are a Gregorian instant from `1900-01-01`
  through `2050-01-01` inclusive (JD 2415020.5 through 2469807.5, the window the fitted
  element table covers), with `hour` in `[0, 23]` and `minute`/`second` in `[0, 59]`; UTC
  is read as UT1, so no leap-second table is consulted.
- **Site:** `struct sky_observer` `latitude_degrees` within `±90`, `longitude_degrees`
  within `±180` **east-positive** (Beacon is `-73.9713`), `elevation_m` as measured.
- **Angles:** every angle, hour, degree, vector component, distance and fraction handed to
  any entry point is finite — no NaN, no infinity — and a `dec_degrees` is within
  `[-90, +90]`.
- **Planet names:** the `const char *name` of the four planet entry points is one of the
  eight supported names `mercury`, `venus`, `mars`, `jupiter`, `saturn`, `uranus`,
  `neptune`, `pluto`.

The library does not validate any of this: input outside a documented range, or a
non-finite angle, is undefined behaviour rather than an error it reports.

```c
#include "sky.h"

struct sky_time t;
sky_time_build(2026, 11, 29, 3, 0, 0, &SKY_OBSERVER_BEACON, &t);
float sun_altitude = sky_sun_altitude(&t, &SKY_OBSERVER_BEACON);
const char *twilight = sky_twilight_class(sun_altitude);
struct sky_radec venus = sky_planet_geocentric_radec("venus", &t);
const char *phase = sky_moon_phase_name(&t);
```

## Accuracy

The budgets are the numbers the tests assert, and the measured column is what those
tests measured with Skyfield 1.49 against the committed `data/de421.bsp` — never a
figure from memory. `docs/ACCURACY.md` opens with one tolerance table of every quantity
(`quantity | tolerance | measured worst | oracle | notes`), then has the full tables, the
per-instant breakdowns and why each row is charged to the thing it is charged to.

| area | tolerance in the tests | measured worst |
| --- | --- | --- |
| local sidereal time (`timeutils`) | 1.0 s on the model's own error (`TOL_LST_SECONDS`) | 2.233e-05 s given the same UT1 instant; 0.928 s mean-vs-apparent; 13.086 s when UTC is fed as UT1 (15.0 s budget for that row alone) |
| stars (`coordinates` + `catalog`) | 0.05° (`TOL_STARS_DEG`) | 0.010025° precessed RA/Dec, 0.006684° altitude, 0.020211° azimuth above 10°; 0.120975° as-fed (0.15° budget) |
| Sun (`sun`) | 0.05° (`TOL_SUN_DEG`), 120 s on the day line | 0.007715° RA/Dec, 0.008293° altitude, 0.012681° azimuth; 3.886 s at a sunrise/sunset crossing |
| twilight (`twilight`) | 0.03° on Sun altitude (`TOL_ALT_DEG`), 15 s on boundaries | 0.009122° altitude, 2.603 s at a crossing, 0 class disagreements away from the limits |
| Moon (`moon`) | 0.3° on the geocentric place (`TOL_MOON_DEG`), 0.005 on illuminated fraction | 0.052953° RA/Dec, 0.045273° altitude, 0.065226° azimuth, 0.002132 fraction |
| planets (`planets`) | 0.5° per body (`TOL_PLANET_DEG`) | Pluto 0.1831°, Neptune 0.1745°, Saturn 0.1140°, Jupiter 0.0848°, inner four under 0.03° |

`docs/ACCURACY.md` is the authority for any accuracy claim; the numbers above are a
summary of its machine-checked rows, and a row that goes stale fails
`tests/test_oracle_stars.py::test_recorded_worst_errors_within_tolerance`, the matching
re-check in the file that measured it, or `tests/test_accuracy_doc.py`, which checks that
the tolerance table itself still carries a measured number for every quantity.

### The C port's worst error, per quantity

`make test-c` compares `src/sky/` against the same committed vectors and prints one worst
error per band; the run recorded in [docs/ACCURACY.md](docs/ACCURACY.md) is 16 400 checks
with 0 failures, and its table gives every band and the sample each worst came from.
Grouped per quantity, the worst of those measured errors is:

| quantity | worst error measured by `make test-c` | band in `tests/vectors/sky_vectors.h` |
| --- | --- | --- |
| sidereal time (`lst_hours`) | abs 1.106e-06 h | 1e-05 |
| Julian date (`jd`) | abs 4.997e-07 d | 1e-06 |
| stars | abs 3.972e-04° azimuth | 0.005 |
| Sun | abs 6.127e-05° azimuth | 0.005 |
| Moon | abs 4.614e-05° phase angle | 0.01 |
| planets | abs 2.006e-03° azimuth | 0.05 |
| twilight (`sun_altitude_degrees`) | abs 3.936e-05° | 0.005 |

Each number is quoted from that C table, which `tests/test_accuracy_doc.py` re-reads
against the committed bands, so a README figure that drifts from the measured one fails
with it.

Which declarations stay `double` in `src/sky/` — one row per declaration, with the reason
each one is there — is inventoried in
[docs/ACCURACY.md → "The doubles used, one row per double declaration"](docs/ACCURACY.md#the-doubles-used-one-row-per-double-declaration);
this README links that table instead of repeating it, and
`tests/test_accuracy_doc.py` keeps it in step with the source.

## Ignored effects

These are the effects the model deliberately does not compute, and how big each
omission was measured to be. They are the reason the tolerances above are what they
are, and the C port inherits all of them.

- **Atmospheric refraction: nowhere.** No altitude anywhere in the model is
  refracted. Refraction lifts a body at the geometric horizon by ~34′ = 0.57°, so a
  body this model puts exactly on the horizon is really about 0.57° higher.
- **Nutation: not modelled.** Precession only (the IAU 2006 Capitaine matrix), and
  mean sidereal time. Measured in the star comparison as 16.63″ against Skyfield's
  of-date place before aberration, and as 0.928 s of sidereal time (0.0039° of sky)
  at the worst sampled instant — the equation of the equinoxes.
- **Planetary light time: not corrected.** `planet_geocentric_radec` returns the
  geometric place. Measured as the angle between DE421's body at `jd` and at
  `jd - light_time`: 0.0188° worst (Mars at opposition), and 0.0105° for Mercury at
  a 5.8 min delay in the oracle comparison — the *near* bodies pay most, because it
  is their own motion during the light travel. Budget: 0.025°.
- **Annual aberration and the Sun's deflection: not applied to any body but the
  Sun.** Skyfield applies them in the same call it returns a planet's place;
  measured 19.8″–21.1″ (20.5″ is the constant of aberration). The Sun gets its
  aberration and nutation folded into the Meeus `-0.00569 - 0.00479 sin Ω` term.
- **Lunar topocentric parallax: not applied.** The Moon is geocentric. The whole
  gap to a real observer at Beacon is the parallax itself — measured 0.999952° of
  altitude at the worst near-horizon instant, against the model's own
  `moon_parallax_degrees()` answer of 1.004262° — and is held as a 1.1° bound
  (`TOL_MOON_TOPOCENTRIC_DEG`), not as an error to close. Planetary topocentric
  parallax is omitted for the same reason (13″ at 0.55 AU).
- **`DUT1 = 0.0`: UTC is read as UT1.** The N64 has no clock and the date is typed
  in, so the model makes no UT1 - UTC prediction. It costs 13.086 s of sidereal time
  at 1950-01-01 (where UTC did not yet follow UT1 with leap seconds), 0.120975° of
  a circumpolar star's azimuth as fed, and 15.482 s of a sunrise instant as fed.
  `timeutils.dut1_sidereal_seconds` exists so a test can attribute that cost instead
  of charging it to the position maths.
- **Proper motion: loaded, never propagated in time.** `catalog.py` parses
  `pmRA`/`pmDE` and the vectors are generated at fixed instants, so no star's
  position moves with date. Measured as 0.059897° for a 4.1″/yr star 50 years off
  J2000 (0.10° budget); the oracle tests zero the catalog proper motion so the 0.05°
  star row says something about precession.
- **The -0.8333° horizon line is a threshold, not an atmosphere.** The
  civil↔day limit is the USNO/Skyfield convention — 16′ of solar semidiameter plus
  34′ of average refraction — kept as `HORIZON_DEG` so the model tabulates sunrise
  the way an almanac does while still applying no refraction to any altitude.
- **float32 versus double.** Julian dates and the Julian centuries `T` stay Python
  doubles (a float32 JD near 2.46e6 has 0.25-day spacing; `T` is ~1e-3 and the
  polynomial terms need it at 1e-12). Every angle, position and distance comes back
  float32 through `skymodel.precision`, matching the VR4300's `sinf`/`cosf`/
  `atan2f`/`sqrtf` — the VR4300 is slow at double, and the vectors are float32 so
  the C port can diff against them.

### Formula sources

- Stars: BSC5 catalog positions, precessed with the IAU 2006 (Capitaine et al.
  2003) precession matrix; horizon maths by the site's latitude and local sidereal
  time.
- Sidereal time: IAU 2000 earth-rotation-angle polynomial (Resolution B1.8) plus
  the precession-in-RA arcsecond series of IAU Circular 179 eq. (42) — the form the
  *Astronomical Almanac* and Skyfield both use.
- Sun: Meeus, *Astronomical Algorithms*, ch. 25, truncated (the same series the
  *Astronomical Almanac* used for 1984–2010).
- Moon: Meeus, ch. 47, truncated to 34 merged rows whose coefficients were fitted to
  DE421 rather than copied from Meeus' tables.
- Planets: Standish-style "approximate elements" — six `value + rate · T` elements
  per body, each fitted to DE421 heliocentric ecliptic state vectors over
  1900-01-01…2050-01-01 and referred to the mean ecliptic and equinox of J2000; the
  five outer rows are planet barycenters. No element was copied from a printed table.
- Twilight: the USNO/Skyfield twilight definitions and the -0.8333° day limit.
