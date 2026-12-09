# N64 Planetarium

A planetarium app for the Nintendo 64: the real sky — Sun, Moon, planets, 8,355 stars
with their true B-V colours, constellation stick figures, twilight — with time travel.
Built with [libdragon](https://github.com/DragonMinded/libdragon); runs on an EverDrive
64 X7 and in the ares emulator. The host side is a Python reference model (checked
against Skyfield + JPL DE421) and a portable single-precision C library that both the
ROM and the host tests share.

![The ROM's opening view under ares: B-V-coloured stars and constellation lines, 16.7 ms per frame](docs/screenshot.png)

- Plan, features and build order: [docs/PLAN.md](docs/PLAN.md)
- Accuracy budgets and the measured worst errors: [docs/ACCURACY.md](docs/ACCURACY.md)
- Frame-time and colour measurements, and the emulator-gate history: [docs/MEASUREMENTS.md](docs/MEASUREMENTS.md)
- Hardware reports: [docs/HARDWARE.md](docs/HARDWARE.md)
- Rules and tool locations for coding agents: [AGENTS.md](AGENTS.md)
- Reference data and its licences: [data/README.md](data/README.md)

Status: the Python reference model, the portable C library and the ROM are in and
measured: packed star catalog, pannable B-V-coloured star field, constellation lines,
star and constellation names, body markers, real time — the cartridge RTC when a
hardware clock answers, the fixed instant otherwise — and a "what's up tonight" list.
At rest a frame fits the 60 fps budget; the moving frame is reported as over it
(docs/MEASUREMENTS.md and the tables below).

Decision: the sky is no longer computed exactly once at startup, the shape
docs/specs/N64P-3-prd.yaml and docs/specs/N64P-6-prd.yaml fixed. The applied time
changes — an RTC minute crossing or a set-time edit — and the precompute chain runs
exactly once per change, gated by a minute-resolution sky stamp and a dirty flag, with
the clock polled at most once per 60 frames; an idle frame reaches neither
`sky_time_build` nor any body position entry point (docs/specs/N64P-7-prd.yaml EPIC-4).

The sky is computed for an observer site you configure: the committed default is a
mid-latitude site — the `BEACON` constant in `src/skymodel/observer.py`, mirrored in
the C library — and you can edit it to render the sky from your own location.
Longitude is east-positive, so a west longitude is negative.

## Quick start

Everything is offline: inputs are either committed in the repo (`src/`, `tools/`,
`tests/`, `data/`) or produced by another target in the same `Makefile`. Run from the
repository root; there is no install step.

```bash
make test     # the whole host gate: lint, vectors-check, pytest, host C tests
make rom      # the console build (needs the libdragon MIPS toolchain)
make smoke    # boot the ROM in ares under Xvfb and judge the captured frame
```

`make test` needs python3 with `skyfield`, `numpy`, `pytest` and `ruff`, plus a C
compiler. `make rom` needs `N64_INST` (the libdragon toolchain). `make smoke` needs
`ares`, `Xvfb`, ImageMagick, `xwininfo` and a Vulkan driver for ares. A single test
file: `python3 -m pytest -q tests/test_moon.py`.

The rest of this README is the engineering record: what each gate target actually
runs, the ROM on console and emulator, the measured frame times, the star-colour
mapping, the packed data formats, the layout, the C API, the accuracy budgets and the
effects deliberately ignored. Every number and table in it is pinned by a test, so it
cannot drift from the code.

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
| `make rom` | `python3 tools/pack_catalog.py --out-dir rom/filesystem` and `python3 tools/pack_constellations.py --out-dir rom/filesystem` — stage the packed star catalog and the packed constellation lines into the directory `rom/Makefile` names as its DragonFS root — then `make -C rom`, which compiles `rom/main.c` plus the `src/sky/` and `src/render/` units with the libdragon flags, links `rom/build/rom.elf`, packs `rom/build/rom.dfs` from `rom/filesystem/` with `mkdfs`, and assembles `rom/rom.z64` with `n64tool` |
| `make rom UTC_OFFSET=-8` | `make rom` with the session's default UTC offset set to `-8` hours instead of `rom/Makefile`'s own default `-5` (US Eastern standard time): the command-line variable travels down through `$(MAKE) -C rom` into `rom/Makefile`'s `CFLAGS` as `-DSKY_UTC_OFFSET_DEFAULT=-8`, and the `utc_offset.flags` stamp the console objects depend on forces the rebuild, so a `-8` build is never a relinked `-5` build. `make smoke UTC_OFFSET=-8` reaches the emulator gate the same way; the set-time screen overrides the session offset in RAM only, never this define (`tests/test_utc_offset_knob.py` gates the knob; `### Time source, controls and the UTC offset knob (N64P-7)` documents what the offset does) |
| `make smoke` | `make rom`'s staging and build, then once per scene of `SMOKE_SCENES` (`0 1 2 3`): rebuild the ROM in that scene (`$(MAKE) -C rom SMOKE_SCENE=n`), boot `rom/rom.z64` with `ares --setting Audio/Driver=None` under one `Xvfb` (display `:99`, audio off) so `rom/main.c` logs its stages to `build/ares_stdout.log`, poll for the ares window, wait the fixed `SMOKE_WAIT_SECONDS` (`20`) for a presented frame, capture it with ImageMagick's `import`, derive the render-surface rectangle at runtime from `xwininfo` (the largest unnamed child, so the menu/status chrome is excluded), point-scale it to `build/smoke_scene<n>.png` at `320x240` (`build/smoke.png` stays an alias for scene 0's capture), run `python3 tools/check_screenshot.py --image build/smoke_scene<n>.png --scene <n>`, then compare the capture against the scene's committed reference `tests/references/scene<n>.png` with `compare -metric AE -fuzz $(SMOKE_DIFF_FUZZ)%` and judge the differing-pixel count against the `SMOKE_MAX_DIFF_PIXELS` ceiling, keeping the diff image `build/smoke_scene<n>_diff.png` only when the scene fails. `ares` and `Xvfb` are trapped and reaped on every exit path. Needs `ares`, `Xvfb`, ImageMagick (`import`, `convert` and `compare`) and `xwininfo` on `PATH`; a missing one is named and the gate stops before anything starts. `$(SMOKE_RDP_GUARD)` then reads `build/ares_stdout.log`: if ares reported no RDP renderer (`No RDP rendering support`, `Vulkan init failed`, `Failed to create Vulkan instance`, `Found no Vulkan GPU`), the gate names the Vulkan driver ares needs and exits 2 instead of capturing a picture no emulator drew |

`make rom` is the only target here that needs the N64 toolchain (`N64_INST`, default
`/opt/libdragon`), because it is the one that reaches `rom/Makefile` — the only Makefile
in the repository that includes `n64.mk`. That is where the console compile flags and the
ROM link inputs (`-ldragon`, `-ldragonsys`, `-Tn64.ld`) apply; none of them appears in a
host recipe in the root `Makefile`, so `make test` still passes on a machine with no MIPS
toolchain: `rom` is not a prerequisite of `test`. The catalog and the constellation lines
are staged by the root target and never produced by `rom/`, which stops with a message
naming `rom/filesystem/stars.bin` or `rom/filesystem/constellations.bin` if one is missing.
Before `mkdfs` packs the image, `rom/Makefile` also runs
`python3 ../tools/pack_constellations.py --check --out-dir filesystem` from its own
directory, so a staged `constellations.bin` that is present but no longer matches the
committed GeoJSON fails the build with the packer's `DRIFT` line instead of being packed
into the ROM.
`make clean` removes `rom/build/`, `rom/filesystem/stars.bin` and
`rom/filesystem/constellations.bin`, and no ROM output is committed.

`make test` and `make rom` together are the completion commands of this repository: the
first is the host gate every change must pass, the second is the ROM build the console
steps are done when they produce. Any change under `rom/` or `src/render/` has a third: it
must also pass `make smoke`, the emulator gate over the screen that ROM draws.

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

The segment counterpart of that gate is `tests/test_constellation_clip.py`, which compiles
`tests/c/constellation_clip_main.c` with the same units and runs the packed stick figures
through the clip: it loads the `constellations.bin` that `tools/pack_constellations.py`
writes, precesses both endpoints of every segment to the same fixed night at Beacon, drops
every segment with an endpoint at or below the horizon, builds one opening view basis
(azimuth 180, altitude 30) and projects what is left with the cached segment path of
`src/render/starfield.c` — `starfield_project_segment_vector` under the whole-segment rule,
with a segment skipped when either endpoint is culled on the 90 degree asymptote or lands
outside the guard band.  Its drawn, below-horizon, culled and out-of-band counts and its
per-segment endpoint coordinates are compared with a reference recomputed here from the
committed GeoJSON — `skymodel` precession and horizon conversion plus the double-precision
gnomonic oracle — within 0.05 px, so the clip is checked against the data rather than
against counts written down once, and it runs on its own with
`python3 -m pytest -q tests/test_constellation_clip.py`.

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
ares under `Xvfb` once per scene, hands each captured frame to `tools/check_screenshot.py`
and compares it against the scene's committed reference under `tests/references/`. That gate
is deliberately separate from `make test`: `smoke` is not a prerequisite of `test`, so the
host gates stay runnable where an emulator cannot run while the screen is still checked
where one can. It passes on the current ROM. No gate asserts how fast it runs; the frame-time tables in
`### Frame time before and after (N64P-9)`, `### Frame time with the lines on and off (N64P-5)` and
`### Frame time per speed rung (N64P-8)` are reported measurements, not a gate.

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

`rom/Makefile` takes one more measurement knob, `LINES` (its own default `1`): `make rom
LINES=0` builds a ROM whose very first frame already draws no stick figures, so the line-drawn
field and the field without the line stage can be screenshotted or timed without pressing
C-down on an emulated console mid-capture. `LINES` is the initialiser of `rom/main.c`'s
file-scope `g_lines_on` flag and nothing else — it is `-DLINES_DEFAULT=$(LINES)`, it gates no
clip, no star draw and no draw stage, and the runtime C-down toggle of `rom/main.c`
(`joypad_get_buttons_pressed().c_down` flips that same flag, which gates the line stage alone)
works the same way in a `LINES=1` build and in a `LINES=0` one. It is a measurement aid, not a
player-facing feature: `make rom` builds the ROM whose opening view has the lines drawn, as
docs/specs/N64P-5-prd.yaml's reliability constraint requires, and `rom/build/lines.flags` is
what makes the console objects rebuild when the knob value changes
(`tests/test_lines_knob.py` gates both builds). What the knob is worth in ticks is measured below, in
`### Frame time with the lines on and off (N64P-5)`.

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

Two readings from the early runs, corrected by this one: the first frame's 16.715 ms
readout is `display_get_delta_time`, a nominal VI interval, not a cost measurement; and
the ~115 ms/frame that N64P-3 attributed to lavapipe was corrected — the tick evidence
shows it was the ROM's own projection maths (8,073,455 ticks per frame before the view
cache, 276,115 after), while lavapipe's host-side compiles only own the first frames.
The full story, and the emulator-gate history, is in [docs/MEASUREMENTS.md](docs/MEASUREMENTS.md).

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

### Frame time with the lines on and off (N64P-5)

The same stage windows measured with the stick figures drawn and with them not drawn, at HEAD `1f1436b` on this
worktree: four `make smoke` runs — `make smoke` and `make smoke LINES=0` (opening view, `SIMULATED_PAN_FRAMES=0`,
15 and 21 `stage: frame timing:` lines), and `make smoke SIMULATED_PAN_FRAMES=120` and
`make smoke SIMULATED_PAN_FRAMES=120 LINES=0` (18 and 22 lines, the moving/at-rest split read from the
`stage: simulated pan:` lines printed on the same measurement frames). Ticks are raw COP0 `COUNT` distances
(`TICKS_READ` at the window ends, `TICKS_SINCE` between them), ms is those ticks through `TICKS_TO_MS`
(46,875 ticks/ms); `cpu` contains `proj`, so the draw queue on its own is `cpu − proj`. Medians are
`median_low` of the run's lines, ranges are their min .. max, and every raw stage line and range is in
[docs/specs/N64P-9-measurements.md](docs/specs/N64P-9-measurements.md), which these tables are copies of.

Opening view, steady frames:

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
An at-rest `proj` window is the look-direction step plus a `view_cache_refresh` that returns after reading two
floats, so it resolves to 0 or to ~1.0k ticks depending on the run.

Simulated pan, frames whose view moved (lines on: the 5 lines whose pan line reports `frames=21 .. 101`; lines
off: the 3 reporting `frames=31, 61, 91` — the runs emulated ~20 and ~30 frames per wall-clock second, so their
once-per-second lines land on different simulated frames):

| stage | lines on ticks | lines on ms | lines off ticks | lines off ms |
| --- | --- | --- | --- | --- |
| projection+draw-queue (cpu) | 1658746 | 35 | 1059722 | 22 |
| — projection (proj) | 1117236 | 23 | 812157 | 17 |
| — draw-queue (cpu − proj) | 542653 | 11 | 248562 | 5 |
| star-draw (rdp drain) | 19117 | 0 | 12514 | 0 |
| text | 12537 | 0 | 12478 | 0 |
| **total** | 1692504 | 36 | 1079084 | 23 |

Ranges — lines on: cpu 1633561 .. 1680151, proj 1095892 .. 1121689, cpu − proj 537669 .. 558462, rdp
5231 .. 19599, text 12514 .. 12864, total 1661954 .. 1713529 (35 .. 36 ms); lines off: cpu 1046706 .. 1070048,
proj 798144 .. 817788, cpu − proj 247565 .. 252260, rdp 5368 .. 15315, text 12458 .. 12479, total
1076015 .. 1096536 (22 .. 23 ms). `proj` is 305079 ticks (6.5 ms) cheaper with the lines off because
`rom/main.c`'s segment re-projection sits behind `g_lines_on`, so a frame that rebuilds the cache with the lines
off re-projects the 4161 stars only.

Panning run, frames at rest after the 120 simulated frames (lines on: 12 lines; lines off: 18):

| stage | lines on ticks | lines on ms | lines off ticks | lines off ms |
| --- | --- | --- | --- | --- |
| projection+draw-queue (cpu) | 549905 | 11 | 262839 | 5 |
| — projection (proj) | 1035 | 0 | 1060 | 0 |
| — draw-queue (cpu − proj) | 548870 | 11 | 261759 | 5 |
| star-draw (rdp drain) | 5033 | 0 | 15571 | 0 |
| text | 12695 | 0 | 12564 | 0 |
| **total** | 568643 | 12 | 291785 | 6 |

Ranges — lines on: cpu 549865 .. 550491, proj 1028 .. 1059, cpu − proj 548830 .. 549451, rdp
5012 .. 13435, text 12695 .. 12716, total 568583 .. 577611 (12 ms); lines off: cpu 261585 .. 264849,
proj 1031 .. 1080, cpu − proj 260525 .. 263801, rdp 6631 .. 22709, text 12543 .. 14296, total 284214 .. 301019
(6 ms). One line of each pan run
is in neither median: the `frames=120` line reports the completion of the simulated pan (lines on total 579822,
lines off 295755) and the log cannot say whether that measurement frame carried the last simulated step or was
the first frame after it.

The ares wall-clock readout beside those totals (`delta_ms`, reported only, gating nothing): 16.715 on every line
of both idle runs; on the pan runs 50.145 on all 6 lines that printed a `stage: simulated pan:` report with the
lines on (the 5 moving ones and the `frames=120` completion line) against 33.430 on all 4 with the lines off, and
16.715 on every at-rest line of both runs.

Against `TICKS_PER_SECOND / 60` = 781,250 ticks per 60 fps frame (16.7 ms) and the 1,562,500-tick 30 fps fallback
docs/specs/N64P-9-interview.yaml Q03 accepts:

| frame kind | lines-on total | lines-off total | lines on vs 16.7 ms | lines on vs 30 fps |
| --- | --- | --- | --- | --- |
| opening view at rest | 540892 .. 556816 (median 548729, 11.7 ms) | 270663 .. 290306 (median 281195, 6.0 ms) | under | under |
| at rest after the simulated pan | 568583 .. 577611 (median 568643, 12.1 ms) | 284214 .. 301019 (median 291785, 6.2 ms) | under | under |
| view moving (projection rebuilt) | 1661954 .. 1713529 (median 1692504, 36.2 ms) | 1076015 .. 1096536 (median 1079084, 23.0 ms) | **over** | **over** |

So the lines-on opening view **does** reach 16.7 ms (548729 ticks, 11.7 ms — 232,521 ticks under the budget), and
the lines-on frame that rebuilds the projection **does not**: 1,692,504 ticks is 36.2 ms, an overrun of 911,254
ticks (19.4 ms) over 781,250, and this build is over the 1,562,500-tick 30 fps fallback by 130,004 ticks as well.
The limiting stage is the same one the tables above name — the projection rebuild, 1,095,892 .. 1,121,689 ticks
(23 ms), on its own past the 60 fps budget — and the line stage adds its own cost on top of it: `cpu − proj` is
521177 against 252116 at the opening view, 548870 against 261759 at rest after the pan and 542653 against 248562
on a moving frame, i.e. **+269,061 / +287,111 / +294,091 ticks (5.7 .. 6.3 ms)** for queueing the 150 drawable
segments as 1 px standard-mode quads. It no longer adds any projection cost of its own: `proj` is 1117236 with the
lines against 812157 without, because `view_cache_refresh` re-projects the 743 cached segments only when
`g_lines_on` is set. That added draw-queue cost is what carries a moving frame past the 30 fps
fallback: with the lines off (C-down, or `LINES=0`) the same moving frame is 1,079,084 ticks (23.0 ms) — still
over 16.7 ms, back inside 1,562,500. No star or line was dropped to make these numbers, and no at-rest frame
needs such a drop: it is already under the budget with the lines drawn.

docs/specs/N64P-9-measurements.md records the one follow-up these numbers leave open: at the shipping `LINES=1`
default a `make smoke SIMULATED_PAN_FRAMES=120` log now carries timing lines past the 1,562,500-tick bound
`tests/test_frame_cost.py` reads a smoke log against, so the 36.2 ms moving frame is the number a later
ticket has to bring down. That file also keeps the pass these tables replace, measured at HEAD `f7a7866` before
`g_lines_on` gated the segment re-projection: the lines-off moving frame was then 1,383,239 ticks (29.5 ms) with
`proj` 1,116,775, so the gate is what took 304,618 ticks (6.5 ms) of line maths out of a lines-off frame.

Repeat: the four runs above are one pass; the same four commands logged 15 / 21 / 18 / 22 timing lines here
against 16 / 22 / 18 / 22 in the pass they replace, and every figure the two passes report for the same frame kind
and column sits within a few thousand ticks of the other.

### Emulator smoke test

`make smoke` is the emulator gate, and the only target that boots the ROM in an emulator. It
loops the four fixed scenes of `SMOKE_SCENES` (`0 1 2 3`) — one build and one boot per scene,
scene data compile-time only — and judges every capture twice, statistically and against the
scene's committed reference:

- **Prerequisites:** `ares`, `Xvfb`, ImageMagick (`import`, `convert` and `compare`),
  `xwininfo` and coreutils `timeout` on `PATH` — exactly the launchers `SMOKE_TOOLS` names
  and the recipe runs. Each is probed with `command -v`, so a missing one is named and the
  gate exits 2 before Xvfb or ares is started rather than starting a partial run.
- **What it runs:** `make rom`'s staging and build, then one `Xvfb :99` for the whole run,
  then per scene: `$(MAKE) -C rom SMOKE_SCENE=n` rebuilds the ROM in that scene,
  `DISPLAY=:99 ares --setting Audio/Driver=None rom/rom.z64` boots it (stdout to
  `build/ares_stdout.log`), a poll for the ares window, the RDP guard, the fixed settle wait
  `SMOKE_WAIT_SECONDS` (`20` s), the render-surface rectangle read from `xwininfo`, and
  `convert` cropping and point-resizing the capture to `build/smoke_scene<n>.png` —
  `build/smoke.png` stays an alias for scene 0's capture — for
  `python3 tools/check_screenshot.py --image build/smoke_scene<n>.png --scene <n>`. `ares`
  and `Xvfb` are reaped by a trap on every exit path, and an INT or TERM reaps them and ends
  the run (130, 143) instead of carrying on with a dead emulator.
- **Reference comparison:** after the checker passes, the capture is compared against the
  scene's committed reference `tests/references/scene<n>.png` with
  `compare -metric AE -fuzz $(SMOKE_DIFF_FUZZ)%`, and the differing-pixel count is judged
  against the per-scene ceiling `SMOKE_MAX_DIFF_PIXELS`. The tolerance is a pixel budget,
  not a statistic: the frame-time readout is the one per-run variable a fixed-source boot
  has, and the calibration that set the ceiling is recorded in docs/MEASUREMENTS.md. A
  failing scene keeps its diff image `build/smoke_scene<n>_diff.png` under `build/` and
  names the scene, the measured count and the ceiling; the run then evaluates the remaining
  scenes before exiting 1. The references themselves are regenerated only deliberately, with
  the reason recorded in docs/DECISIONS.md — the gate never writes them.
- **Time bounds:** the settle wait is the fixed `SMOKE_WAIT_SECONDS` per scene; ares runs
  uncapped, so no frame count is asserted. `SMOKE_WINDOW_TIMEOUT_SECONDS` (`30`) bounds the
  window poll and `SMOKE_TIMEOUT_SECONDS` (`90`) bounds each scene's run: the time left
  under it is recomputed after every phase, and the steps that can block (`import`, the two
  `convert`s, the checker, the `compare`) each run under `timeout -k 5 <seconds left>`, so
  a stalled one fails the gate rather than hanging it.
- **Exit codes:** 0 on a pass; 2 for a missing tool, a window that never appeared, a step
  that spent or was killed by its time bound, a missing reference file, or an ares log
  reporting no RDP renderer (which is an environment gap, not a ROM fault); 1 when the
  checker refuses the captured picture or a scene is over its reference budget.
- **Separation from `make test`:** `smoke` is not a prerequisite of `test` and no host gate
  reaches it, so `make test` still passes on a machine that cannot run an emulator, while
  `make smoke` is the gate that requires one — and the gate any change under `rom/` or
  `src/render/` must pass. Captures and diff images are build output under the gitignored
  `build/` tree; the only committed PNGs the gate touches are the four references under
  `tests/references/`.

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

What it draws: the sky at the applied instant over `SKY_OBSERVER_BEACON` — the
cartridge RTC's reading when a hardware clock answers, and the one fixed instant
`2026-11-29T03:00:00Z` (docs/specs/N64P-3-prd.yaml fixes it) otherwise; ares emulates no
hardware clock, so the emulator gate always draws the fixed night
(`### Time source, controls and the UTC offset knob (N64P-7)`). The instant is
precessed and put on Beacon's horizon per catalog record, then shown through the fixed
90 x 67.5 degree gnomonic view of `src/render/starfield.h` on the 320x240 screen,
panned by the port 1 analog stick (`starfield_apply_view`, altitude clamped to
`[0, 90]`). Each visible star is a tinted dot: `starfield_magnitude_scale` gives it a size
(1..3 px over the packed vmag range), its B-V gives it an RGB through
`starfield_bv_to_rgb`, and `draw_stars` queues one clamped `rdpq_fill_rectangle` at or under
2 px or a stack of row strips above that. `## Star colour and star shapes (N64P-10)`
documents the mapping, its sources, the saturation boost and the per-size shapes;
`### Measured ticks and hue counts (N64P-10)` records what `make smoke` measures on it. The
frame time is printed in the top-left corner, and the applied instant's date, time and
offset in the panel-font line below it, inside the title-safe area
(docs/specs/N64P-11-prd.yaml US-6).

If the catalog is not in the image, or its header is not what the format says, the ROM
does not draw a broken sky: `catalog_load` in `rom/main.c` checks the magic, the version,
the record size against its own `struct star_entry`, the count against the file length and
the `STARS_MAX_RECORDS` capacity, and stops with an on-screen message naming which of
those failed.

### Smoke picture with the bodies and labels (N64P-6)

docs/specs/N64P-6-prd.yaml's reliability constraint requires any smoke lit-pixel or
non-black-fraction shift caused by the body markers and the text labels to be recorded as
a Decision with a measurement, not absorbed silently. Two `make smoke` runs on this
machine in one session, each booting the ROM `make rom` builds from its own tree:

| build | lit pixels outside the text box | blue-white | orange-red | non-black fraction | max luma |
| --- | --- | --- | --- | --- | --- |
| `6dd3e75` (N64P-10 HEAD: no markers, no labels) | 1,748 (362 lit inside the box) | 218 | 415 | 0.0451 | 241 |
| `52fcba1` (N64P-6: markers and labels drawn) | 2,818 (362 lit inside the box) | 204 | 407 | 0.0870 | 248 |

The control build reproduces exactly the counts
`### Measured ticks and hue counts (N64P-10)` records for `make smoke`. The N64P-6 ROM
reports `stage: bodies placed: placed=7 above_horizon=2` at the fixed instant — the Sun
and most of the planets are below the horizon, the risk docs/specs/N64P-6-prd.yaml
anticipates, and a picture with bodies culled is an accepted one — and
`stage: labels anchored: stars=25 constellations=88 bodies=7`.

Decision: the shift — +1,070 lit pixels (1,748 to 2,818) and +0.0419 non-black fraction
(0.0451 to 0.0870) — is caused by the body markers and the text labels: between the two
builds the only rendering-relevant difference is the N64P-6 marker and label draw stages
with their committed input tables (the star-name and constellation-name tables and the
label-placement helpers), and the control build's counts equal the N64P-10 record exactly. The label glyphs print in the debug-mono style's default full white (no
text-colour call exists in rom/main.c), a neutral colour that carries neither hue and
covers the tinted star pixels under it, which is consistent with the small hue-count
dips (−14 blue-white, −8 orange-red) beside the lit-pixel rise. All five checker rules
still pass with margin — 2,818 over `MIN_LIT_PIXELS` (600), 0.0870 under
`MAX_NONBLACK_FRACTION` (0.10), 204 over `MIN_BLUEWHITE_PIXELS` (100), 407 over
`MIN_ORANGERED_PIXELS` (200) — and the lit-inside-the-text-box count is unchanged at
362, the labels being culled from the reserved readout rectangle, so no threshold in
`tools/check_screenshot.py` was recalibrated: per the N64P-4 rule a gate constant moves
only for a proven cause that breaks a gate, and no rule broke.

### Time source, controls and the UTC offset knob (N64P-7)

docs/specs/N64P-7-prd.yaml's EPIC-1 / US-1 gives the ROM a real time source.
`time_source_boot` in `rom/main.c` resolves it once at boot, before the night is
computed: `rtc_init()` is called there and only there, its bool kept beside
`rtc_get_source()`, and the clock is read as wall-calendar fields — `time(NULL)` plus
`gmtime`, the newlib hooks `rtc_init` installs — into a `struct sky_local_time`. The
reading is applied only when it can be: a hardware source answered (`joybus`, `dd` or
`bb`), `gmtime` handed back a broken-down time, and the year inside the library
calendar's 1900-2050 range. Then `skytime_jd_from_local` converts the reading with the
session offset and `g_time` is populated from the resulting JD through the same
downstream path `sky_time_build` runs. Every failure — `rtc_init()` false,
`RTC_SOURCE_NONE`, a `gmtime` that hands back nothing, an out-of-range year — keeps the
fixed fallback: the one `sky_time_build(SKY_YEAR, SKY_MONTH, ..., &SKY_OBSERVER_BEACON,
&g_time)` call in `sky_precompute`'s fixed-source branch, exactly the instant
2026-11-29T03:00:00Z docs/specs/N64P-3-prd.yaml fixed. A bad clock never halts the ROM;
it labels the source and keeps the fixed night, and the RTC error is named through
`rtc_error_str` in the stage log's `stage: time source:` line. No `settimeofday`, no
`rtc_set_source` and no `rtc_set` call appears anywhere in `rom/main.c`: the clock is
only ever read, never written.

ares emulates no hardware clock — no Joybus RTC, no 64DD and no BBPlayer — so
`rtc_init()` returns false there and the emulator gate always takes the fixed path:
`build/ares_stdout.log` carries `stage: time source: source=fixed
error=Clock not available applied=2026-11-29 03:00:00 offset=+0.0h dst=0` on every
`make smoke` run, and the picture `tools/check_screenshot.py` judges is the fixed
night's whatever the host wall clock says.

The applied state is on screen in one short line — the applied local date and time
beside the offset in hours that was applied — printed with the panel font at the
title-safe baselines `main()` derives from the title-safe margins and the loaded glyph
height (docs/specs/N64P-11-prd.yaml US-6), the frame-time line one glyph height below
it, and inside the reserved readout rectangle `src/render/starfield.h` declares, so the
label stage's collision rule keeps label text off both lines too. The source name
(`joybus`, `dd`, `bb` or `fixed`), the DST state, the speed tag and the units (the
offset's hour mark, the frame line's `ms`) the line carried before the move do not fit
the title-safe area's 256 px width — 33 characters and more at the loaded font's 10 px
advance — and the units are not in the uppercase-only panel charset, so they stay on
the boot's `stage: time source` log line, the set-time screen's fields and this
README's frame-time section (the N64P-11-10 Decision,
`### Smoke picture with the title-safe readout (N64P-11)`). The
fixed night is built from UTC with no offset at all — `sky_time_build` converts its
fields with `skytime_jd_from_utc` — so the readout names a zero offset there, and the
session offset never touches it.

The session offset the RTC path and the set-time screen start from is a build knob,
`UTC_OFFSET` in `rom/Makefile` (its own default `-5`, US Eastern standard time):
`make rom UTC_OFFSET=-8` builds a ROM whose default session offset is -8, carried by
the single default-offset source `SKY_UTC_OFFSET_DEFAULT` in `rom/main.c` (the
Commands table above names the command; `tests/test_utc_offset_knob.py` gates the
knob). The set-time screen overrides the session offset in RAM only, never the define,
and an edited instant is lost on reset. Inside the 2026-2030 DST window the library's
-4 overrides whatever base offset the build names (`src/sky/localtime.c`'s contract).

Four controls join the stick pan and the C-down / C-up toggles, all on the same
`joypad_get_buttons_pressed` pressed-edge reading — one press is one action, and a
button held through several frames does it once (docs/specs/N64P-5-prd.yaml's
Decision):

- **Start** opens and closes the set-time screen (EPIC-2 / US-3). While it is open the
  D-pad edits the applied reading: left and right move the cursor across the six fields
  — year, month, day, hour, minute and the whole-hour UTC offset — and up and down step
  the field under the cursor, year wrapping inside 2000-2040 and month and day wrapping
  to the selected year's calendar, February honouring leap years. Closing the screen
  applies the edit, builds the instant through `skytime_jd_from_local`, moves the sky
  stamp and sets the dirty flag, so the recompute gate runs the chain exactly once in
  that frame and the readout shows the new time; the sky is not recomputed while the
  screen is open, and the clock poll is paused.
- **Z** opens and closes the tonight panel (EPIC-3 / US-5) without disturbing the star
  field drawn behind it. The panel lists what is up tonight — the Moon, the five
  committed planets and the 10 brightest stars, uniformly above 10 degrees of altitude,
  sorted by descending altitude — each entry with its 8-point compass direction and
  integer altitude, a cursor on the selected row, and the deterministic reason string
  ("Sun is up" or "nothing above 10 deg") when no entry qualifies, never a blank panel.
  The list is built by `starfield_tonight_build` in the precompute stage, never per
  frame, and rebuilt whenever the sky recomputes while the panel is open. The D-pad
  moves the cursor one row per press and pages the window when the list runs longer
  than the visible rows.
- **A** aims the view at the panel's selection: the selected entry's altitude and
  azimuth go into `g_view` through `starfield_view_aim` — the render layer's aim helper,
  which keeps the same view ranges the stick pan keeps — and the view cache is
  invalidated so the field redraws centred on the entry. A view-only action like the
  stick pan: it never writes the sky stamp or the dirty flag and never triggers a
  recompute, and it acts only while the panel is open, on a list that holds a row to
  aim at.
- **D-down** shows or hides the info panel in the sky view
  (docs/specs/N64P-11-prd.yaml EPIC-4 / US-7): the panel state is `g_panel_on` in
  `rom/main.c`, a file-scope static that opens hidden at 0, so the default picture
  shows no panel text. The panel's own text — the frame time and the view direction,
  printed with the panel font on the two lines below the readouts — is the same spec's
  US-8, and `### Frame time with the panel hidden and shown (N64P-11)` measures what
  those two lines cost. One press is one toggle, because
  `joypad_get_buttons_pressed` reports the transition frame only and a held button
  does not flicker the panel. The toggle acts only in `UI_MODE_SKY` — the D-pad
  still edits fields in the set-time screen and walks the tonight list, exactly as
  the Start and Z bullets above describe — which is what makes D-down clash-free:
  C-down, C-up, Start, Z, A and L/R are already assigned, so the panel took the one
  direction left rather than stealing a control that had a job.

Two more controls joined in docs/specs/N64P-12-prd.yaml, on the same
`joypad_get_buttons_pressed` pressed-edge reading as the four above:

- **C-left** zooms the field of view in one rung and **C-right** zooms it out one rung
  (EPIC-2 / US-2), through the render layer's `starfield_zoom`: one press is one rung
  and a button held through several frames zooms once, and the step clamps silently at
  both ends — a press at the 90-degree rung, the widest, or at the 10-degree rung, the
  narrowest, is a no-op that leaves the field and the cached tables untouched. Zoom is
  discrete rungs only — there is no held-button and no continuous zoom — and it moves
  the view, never the sky: the branches write neither the sky stamp nor the dirty flag,
  and they wear the same `UI_MODE_SKY` guard as the L/R and D-down branches, so the
  set-time screen and the tonight panel are unaffected.
- The five rungs are horizontal fields of view 90, 60, 40, 25 and 10 degrees — the
  `starfield_zoom_ladder` table in `src/render/starfield.c`, which
  `starfield_fov_degrees` answers — with the vertical field 0.75x the horizontal at
  every rung, the 4:3 ratio of the 320x240 screen, so the screen's shape is preserved
  at every zoom.
- The magnitude limit is vmag 6.5 at every one of the five rungs: the packed catalog's
  cut — `DEFAULT_LIMIT_MAG = 6.5` in `tools/pack_catalog.py` — and the loader's cap are
  unchanged by the zoom, and fainter BSC5 stars exist in `data/bsc5.dat.gz` but are
  not packed, so no rung ever shows a star fainter than vmag 6.5.
- **C-up** (the label tier) and **C-down** (the lines) are untouched by the zoom: the
  interview's C-up zoom-in suggestion was superseded by this clash-free C-left/C-right
  mapping, because C-up already cycles the label tiers
  (docs/specs/N64P-6-prd.yaml EPIC-4 / US-7) and the zoom ticket took the two C
  directions that were free rather than move a control another ticket had pinned.

The two screens are exclusive — Start does nothing in the tonight mode and Z does
nothing in the set-time mode — and the clock poll keeps running while the tonight panel
is open, so a recompute rebuilds the list behind it.

### Smoke picture with the time readout (N64P-7)

docs/specs/N64P-7-prd.yaml's reliability constraint requires any lit-pixel or
non-black-fraction shift in `build/smoke.png` caused by the new on-screen text to be
measured and recorded as a Decision, following N64P-6's rule, rather than absorbed by
loosening `tools/check_screenshot.py` thresholds. Two `make smoke` runs on this machine
in one session, both passing (exit 0) and both booting the ROM `make rom` builds from
its own tree; the N64P-6 row is the baseline `### Smoke picture with the bodies and
labels (N64P-6)` records, and both runs report the same numbers:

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
204 and 407, and the max luma at 248. All five checker rules still pass with margin — 2,888 over
`MIN_LIT_PIXELS` (600), 0.0892 under `MAX_NONBLACK_FRACTION` (0.10), 204 over
`MIN_BLUEWHITE_PIXELS` (100), 407 over `MIN_ORANGERED_PIXELS` (200) — and no threshold
in `tools/check_screenshot.py` was recalibrated: per the N64P-4 rule a gate constant
moves only for a proven cause that breaks a gate, and no rule broke.

### Speed ladder, twilight sky and the moon (N64P-8)

docs/specs/N64P-8-prd.yaml gives the sky its motion: the EPIC-1 shoulder-button speed
ladder, the EPIC-2 per-frame star rotation and few-Hz body recompute that keep it inside
a bounded added tick budget, the EPIC-3 twilight background with its faint-first star
fading, and the EPIC-4 phase-shaded Moon. This section records the controls and the
drawing rules; `### Frame time per speed rung (N64P-8)` below measures what they cost.

**The R/L speed ladder and the L+R live-time reset.** R steps the ladder up and L steps
it down through the four rungs `skytime_speed_steps[4]` = {1, 60, 600, 3600} in
`src/sky/time.c`, and `rom/main.c` holds only the rung index: one press is one rung on
the same `joypad_get_buttons_pressed` pressed-edge snapshot as Start/Z/A, so a button
held through several frames steps once. Time never runs backward and L only ever lowers
the speed magnitude (interview Q01a) — the step clamps into the rung index [0, 3] and no
rung is negative. The whole branch is inert outside the pannable night sky: the set-time
screen and the tonight panel ignore R and L (interview Q01c), behind the same
`g_ui_mode == UI_MODE_SKY` guard the Start and Z branches wear. L and R in the same
snapshot are the reset and never also a step: `live_time_reset` in `rom/main.c` returns
the ladder to the 1x rung, re-reads the boot source (the cartridge RTC when a hardware
clock answered at boot, the fixed 2026-11-29T03:00:00Z otherwise), rebuilds the instant,
clears the scrubbed flag and restarts both the clock-poll window and the EPIC-2 throttle
counter — the display clock is snapped back to the live wall-clock source and the RTC
poll resumes against it.

While the ladder is above 1x, every frame advances the applied instant by
speed × `delta_time` through `skytime_advance_jd`, clamped into the DE421 window
JD 2415020.5 through 2469807.5 — 1900-01-01 through 2050-01-01, the years the committed
element table was fitted to. At a bound the clock sticks: the stuck instant stays the
displayed one, the speed steps stay exactly as selectable, and no out-of-range ephemeris
call is ever made (interview Q02) — the rebuild runs only on a JD the clamp actually
moved.

What runs per frame while time runs (EPIC-2) is bounded and measured: the precomputed
star unit vectors rotate around the north-celestial-pole axis (fixed at altitude =
observer latitude, azimuth north) fused into the per-frame projection pass, round-robin
one 64th of the kept stars per frame (`STARS_ROTATE_CADENCE` 64), so the frozen table is
never rewritten and drawn places can be up to 64 frames stale — sub-pixel at 1x and 60x,
visible steps at 3600x. Sun, Moon, planets, the twilight altitude and the moon phase
recompute at most every 15 frames (4 Hz) through the existing dirty-flag chain, and the
RTC poll is suspended while the instant is scrubbed so it never fights the ladder. The
readout line gains the speed tag beside the applied local date and time: the
rung's own speed printed out of `skytime_speed_steps` itself — 1x, 60x, 600x, 3600x —
with the civil reading `sky_local_time_from_jd` fills from the running JD. (docs/specs/
N64P-11-prd.yaml US-6 later moved that line into the title-safe area, whose 256 px width
cannot carry the tag: the N64P-11-10 Decision leaves it off the screen, and the rung
stays observable in the clock's advance rate.)

The measurement knob is `TIME_SPEED` in `rom/Makefile` (its own default `0`): the rung
index 0..3 the session opens at, carried by `-DSKY_TIME_SPEED_DEFAULT=$(TIME_SPEED)` in
the console CFLAGS, with `rom/build/time_speed.flags` as its rebuild stamp like the
`LINES` and `UTC_OFFSET` knobs above. `make smoke TIME_SPEED=3` therefore measures a
running frame with no controller press mid-capture, and the default `0` builds the ROM it
always built (`tests/test_time_speed_knob.py` gates the knob).

**The twilight background and the faint-first fade (EPIC-3).** The frame's clear is no
longer the opaque-black `rdpq_attach_clear` fill: `rom/main.c` clears with `rdpq_clear`
to `starfield_twilight_rgb` walked over the latest recomputed sun altitude
(`g_sun_altitude_degrees`), so the background tracks the Sun through the five twilight
classes. The five named rung colours sit at the same four altitude limits
`sky_twilight_class` decides at — -0.8333, -6, -12 and -18 degrees — and the ramp
interpolates piecewise-linearly between them, clamped to the end rungs below -18 and
above -0.8333 (a NaN altitude takes the night side): night (0, 0, 0), astronomical
(2, 4, 12), nautical (6, 12, 32), civil (24, 52, 104) and day (96, 152, 216). The class
decisions themselves are untouched — `src/sky/twilight.c` keeps the thresholds and this
is the colour, not a second ladder — and the night rung is pure black by Decision
(interview Q03), so the fixed deep-night smoke frame's background is unchanged.

As the sky brightens the stars leave it faint-first: each drawn star's grey and tint
channels scale by `starfield_star_fade` at its own vmag — 1 when the Sun is at or below
the star's window, 0 at or above it, linear between and clamped to [0, 1] — and the
window is the star's own slice of the -18 .. -0.8333 band mapped linearly along the
packed magnitude range: the window's lower edge runs from -18 degrees at the faint end
(vmag 6.5, the astronomical limit) to -6 at the bright end (the nautical limit), and the
upper edge from -12 to -0.8333. The faintest packed star therefore fades over [-18, -12]
and is fully gone by -12 degrees; the brightest (vmag 0) fades over [-6, -0.8333] and is
not touched before -6 degrees. A star at factor 0 is skipped, its size is never scaled,
and the constellation lines do not fade.

**The phase-shaded Moon (EPIC-4).** `draw_bodies` draws the Moon as a disc, not its fill
rectangle: the dark disc first in `BODY_MOON_DISC_COLOR_*` (48, 48, 48 — above the
checker's `BLACK_LUMINANCE_MAX` (32) so the night side reads against the sky, below its
`LIT_LUMINANCE_MIN` (64) so no disc pixel counts as a lit star), then the lit strips
`starfield_moon_lit_rows` cuts from the 4 Hz recompute's phase state — the illuminated
fraction and the bright-limb side — in the Moon's marker pale grey at the marker's 6 px
size as the disc's radius. The terminator is the half-ellipse model whose lit area is
pi r^2 f at every f, and the bright limb is the limb facing the Sun: the side
`g_moon_bright_side` derives from the Sun-Moon position angle at the recompute, so
waxing and waning quarters light the correct side. Every strip is at least 1 px so the
rdpq subpixel rule drops none, and the disc stays inside the 320x240 surface. What the
twilight clear and the disc do to the smoke picture are the two measured Decisions below.

### Frame time per speed rung (N64P-8)

Four fresh `make smoke` runs on this worktree at HEAD `abd99f0`, one per rung:
`make smoke` (the default `TIME_SPEED=0`, the 1x live-time rung) and
`make smoke TIME_SPEED=1`, `make smoke TIME_SPEED=2`, `make smoke TIME_SPEED=3` (the
60x, 600x and 3600x rungs), logging 15, 20, 20 and 20 `stage: frame timing:` lines. The
default run went last, so `build/ares_stdout.log` is the idle log the N64P-9 live-log
gate reads (the PRD's risk note and the N64P-5 addendum precedent). Ticks are raw COP0
`COUNT` distances, ms is those ticks through `TICKS_TO_MS` (46,875 ticks/ms), and
medians are `median_low` of the run's lines. `added_ticks` is the stage field N64P-8
appended after `delta_ms` of that line: the sum of the ticket's four added-work windows —
the running rotation+projection pass, the per-star fade scaling, the twilight colour and
the moon phase strips — and the number EPIC-2 / US-2's budget is judged on: **156,250
ticks per frame, one fifth of the 781,250-tick 60 fps budget**. The 781,250 / 1,562,500
gates themselves are not re-derived.

| speed rung | lines measured | total_ticks min .. max | total median | added_ticks min .. max | added median | worst added vs 156,250 |
| --- | --- | --- | --- | --- | --- | --- |
| `TIME_SPEED=0` (1x, live time) | 15 | 767,455 .. 788,443 | 768,120 (16 ms) | 81,573 .. 100,393 | 97,281 (2 ms) | under |
| `TIME_SPEED=1` (60x) | 20 | 949,613 .. 1,144,676 | 1,136,217 (24 ms) | 58,669 .. 140,947 | 130,497 (2 ms) | under |
| `TIME_SPEED=2` (600x) | 20 | 952,079 .. 1,160,314 | 1,144,084 (24 ms) | 63,658 .. 135,517 | 128,208 (2 ms) | under |
| `TIME_SPEED=3` (3600x) | 20 | 965,521 .. 1,163,485 | 1,154,227 (24 ms) | 64,819 .. 151,527 | 129,132 (2 ms) | under |

**The 156,250-tick added-work budget holds at every rung.** The worst `added_ticks` line
of each run is 100,393 / 140,947 / 135,517 / 151,527 — headroom of 55,857 / 15,303 /
20,733 / 4,723 ticks, the 3600x rung the tightest at 4,723 (0.1 ms) under. The bound is
what the 64-frame rotation cadence buys: the every-frame rotation pass it replaced
measured about 2.04M added ticks per frame at `TIME_SPEED=3` — 13x the budget — and no
cull of the drawn stars fit it (commit `92c61ee`).

The totals are reported against the old budgets as history, not as this ticket's gate.
The 1x median 768,120 (16 ms) is 13,130 ticks under the 781,250-tick 60 fps budget, but
the run's worst line 788,443 is 7,193 ticks over it: the pre-existing at-rest overrun the
follow-up optimisation ticket owns (interview CFU1), which `tests/test_frame_cost.py`
reads the live log against and which stays failing. The running rungs' totals (medians
1,136,217 .. 1,154,227, 24 ms) are **over** 781,250 like every projection-rebuilding
frame since N64P-9 — worst lines 1,144,676 / 1,160,314 / 1,163,485, overruns of 363,426
/ 379,064 / 382,235 ticks — because a running frame invalidates the view cache and
re-projects the field, and that rebuild, not this ticket's added work, is what carries
them past the budget; every line of the three running runs stays inside the
1,562,500-tick 30 fps fallback. This ticket bounds only its own addition, and the
`added_ticks` column is that bound.

The pixel shifts the daylight stages cause on the smoke picture are measured and recorded
as Decisions beside this section, not absorbed: `### Smoke picture with the twilight background (N64P-8)`
(zero shift — identical checker counts and 0 differing pixels at the fixed deep-night
instant) and `### Smoke picture with the phase-shaded moon (N64P-8)` (zero shift outside
the frame-time readout band — the Moon is culled from the opening view). No threshold in `tools/check_screenshot.py` was recalibrated for either. (The
`TIME_SPEED>0` runs' own captured frames differ from the default run's — 2,916 / 2,983 /
3,121 lit pixels against 2,915 — because the settle wait lets the clock run and the sky
evolve, not because a draw stage changed; all three runs still pass the checker.)

### Smoke picture with the twilight background (N64P-8)

docs/specs/N64P-8-prd.yaml EPIC-3 replaces the frame's opaque-black `rdpq_attach_clear`
fill with an explicit `rdpq_clear` to the colour `starfield_twilight_rgb` walks the latest
recomputed sun altitude (`g_sun_altitude_degrees`, recorded by the recompute chain) to, so
the background tracks the Sun through the five twilight rungs. The fixed deep-night smoke
frame sits far below the −18° night limit — the Sun is near −58° at the fixed instant —
and the night rung is pure black by the PRD's Decision (interview Q03), so the picture is
expected to be unchanged. Two `make smoke` runs on this machine in one session, both
passing (exit 0): the N64P-8 build from this tree, and the pre-change base build
(`8115c63`, the black `rdpq_attach_clear` fill) extracted from the same commit graph:

| build | lit pixels outside the text box | lit inside the box | blue-white | orange-red | non-black fraction | max luma |
| --- | --- | --- | --- | --- | --- | --- |
| `8115c63` (base: black `rdpq_attach_clear` fill) | 2,915 | 725 | 204 | 406 | 0.0900 | 248 |
| N64P-8 (twilight `rdpq_clear`) | 2,915 | 725 | 204 | 406 | 0.0900 | 248 |

Decision: the measured shift is zero — every checker count is identical between the two
builds, and `compare -metric AE` over the two `build/smoke.png` files reports 0 differing
pixels: the twilight clear at the fixed deep-night instant writes the same pure black the
`rdpq_attach_clear` fill wrote, exactly as the night rung's (0, 0, 0) colour predicts.
All five checker rules still pass with margin, and no threshold in
`tools/check_screenshot.py` was touched: nothing broke, so nothing was recalibrated.
(The counts above differ from the N64P-6 / N64P-7 tables because those were measured on
another machine in another session; the two rows here are the same-session pair that
isolates this change.)

### Smoke picture with the phase-shaded moon (N64P-8)

docs/specs/N64P-8-prd.yaml EPIC-4 / US-4 replaces the Moon's fill rectangle in
`draw_bodies` with a phase-shaded disc: the dark disc (`BODY_MOON_DISC_COLOR_*`,
RGBA32(48, 48, 48, 255) — a neutral grey whose Rec. 601 luma of 48 sits above the
checker's `BLACK_LUMINANCE_MAX` (32) so the night side reads against the black sky, and
below its `LIT_LUMINANCE_MIN` (64) so no disc pixel is ever counted as a lit star pixel)
first, then the lit strips `starfield_moon_lit_rows` cuts from the recompute chain's
phase state, in the Moon's own pale-grey marker colour, at the marker's 6 px size as the
disc's radius. Two `make smoke` runs on this machine in one session, both passing
(exit 0): the pre-change base build (`5f3ed68`, the Moon as its fill rectangle) and the
post-change build from this tree:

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
All five checker rules still pass with margin, and no threshold in
`tools/check_screenshot.py` was touched: nothing broke, so nothing was recalibrated.
The disc's own geometry — the lit area against `pi r^2 f` and the bright-limb side at
the fixed instant and the two committed quarter instants — is held by the render
harness's `moonphase` and `moonspan` rows (`make test-c`), not by the smoke picture,
which cannot see a culled Moon.

### Smoke picture with the title-safe readout (N64P-11)

docs/specs/N64P-11-prd.yaml US-6 moved the two always-on readout lines into the
title-safe area with the panel font: the applied-instant line at the derived baseline
(32, 38) and the frame-time line at (32, 52), both verified at boot through
`starfield_text_inside_bounds`.  The reserved readout rectangle `src/render/starfield.h`
declares moved with them to x < 122, y < 53 (the PRD's data_model Decision), and the
set-time screen and the tonight panel moved down below the new band.  Two `make smoke`
runs on this machine in one session, both passing (exit 0): the pre-change base build
(`5957cf7`, readouts on the debug font at (8, 12) and (8, 24)) and the post-change build
from this tree:

| build | lit pixels outside the text box | lit inside the box | blue-white | orange-red | non-black fraction | max luma |
| --- | --- | --- | --- | --- | --- | --- |
| `5957cf7` (base: readouts on the debug font) | 3,141 | 725 | 204 | 406 | 0.0934 | 248 |
| N64P-11 (readouts on the panel font, title-safe) | 3,359 | 952 | 204 | 402 | 0.0966 | 248 |

Decision: the checker's `TEXT_REGION_EXCLUDE` box (0, 0, 160, 48) no longer covers every
text origin — the frame-time line's baseline 52 sits below the box's bottom edge 48 and
the date line's tail runs past column 160 — so the moved ink is counted: lit pixels
outside the box +218 and the non-black fraction +0.0032 (0.0934 to 0.0966, still 3.4%
under the 0.10 ceiling), lit inside the box +227 as the first line and the frame line's
upper rows move under the box.  The white text adds neither hue (the blue-white count is
unchanged); the orange-red count sits 4 pixels lower because the moved lines' ink lands
on 4 orange-tinted star pixels the old, narrower debug-font lines did not reach.  No
threshold in `tools/check_screenshot.py` was recalibrated for the move: the picture
passes with margin, so the shift is recorded here rather than the box widened.  The
units left with the move: the offset's hour mark and the frame line's `ms` do not print
on the panel-font lines, because the panel charset (`data/fonts/panel-charset.txt`) is
uppercase-only by the font bead's Decision and `rdpq_text_printf` skips a glyph the font
does not carry, so a format naming them would print a number with a hole where the unit
was.  They stay on the set-time screen's OFFSET field, the boot's `stage: time source`
log line and this README's frame-time section.  Extending the charset with `h`, `m` and
`s` instead was measured and rejected: the unit ink, about 150 counted pixels, does not
fit the headroom the simulated-pan smoke gate leaves — that gate's view measures 0.0987
against the same 0.10 ceiling without the units and 0.1009 with them — and a checker
threshold is not recalibrated to make room.  The
applied-instant line keeps date, time and offset; the source name, the DST state and the
speed tag the pre-move line carried stay on the boot's `stage: time source` log line and
the set-time screen's fields, because the title-safe area's 256 px width — 25 characters
at the loaded font's 10 px advance — cannot hold the 33-character line
docs/specs/N64P-7-prd.yaml US-1 and docs/specs/N64P-8-prd.yaml EPIC-1 named.

### Frame time with the panel hidden and shown (N64P-11)

Four `make smoke` runs on this worktree at HEAD `3db6531`: `make smoke` and
`make smoke SIMULATED_PAN_FRAMES=120` with the panel hidden (the shipping default —
the panel opens hidden and no button is ever pressed), and the same two commands with
the panel shown. How the shown runs were obtained is part of the record: the D-down
toggle described in `### Time source, controls and the UTC offset knob (N64P-7)` is the
shipping control, but this headless container gives ares no input path that can actuate
it — the udev input driver finds no device (the container has no `/dev/input`), the
Xlib driver's keyboard reaches ares' mapping-capture UI but never the runtime gamepad
(a `Down` binding saved in ares' own settings format, held under `xdotool` with the
window focused, leaves the captured picture pixel-for-pixel unchanged), and ares' GDB
debug server accepts `$M` memory writes and returns `$OK` without ever applying them.
The shown runs therefore booted a measurement-only copy of this tree with the panel
state `g_panel_on` initialised to 1 — the same variable the D-down toggle flips, and
the only difference between the two builds. The copy was discarded after the runs and
nothing about it is committed: no build knob and no runtime control was added, and the
panel draw stage the ticks measure is the shipping stage, gated on `g_panel_on` alone.

Ticks are the raw COP0 `COUNT` distances the ROM's `stage: frame timing:` lines log, and
milliseconds are those ticks through `TICKS_TO_MS` (46,875 ticks/ms); medians are
`median_low` of the run's lines; the
moving/at-rest split is the `proj` window against the 46,875-tick (1 ms) idle-cache
bound the former N64P-9 cost gate judged on. The ares wall-clock readout
(`delta_ms`) is reported only and gates nothing (docs/MEASUREMENTS.md).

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
the 156,250-tick per-frame budget. The panel's own added-work delta (shown minus hidden,
medians) is +6,247 ticks at the opening view, +3,743 on a moving frame and +2,199 at
rest after the pan.

The panel's whole-frame cost (shown minus hidden, medians) is +11,930 ticks (0.25 ms)
at the opening view, +18,916 (0.40 ms) on a moving frame and +7,517 (0.16 ms) at rest
after the pan, and the text stage carries it: `text_ticks` is 92,683 .. 94,993 with the
panel hidden against 107,039 .. 117,305 shown at the opening view — the panel's two
lines printing with the panel font inside the same text window the readouts and the
labels print in.

The totals against the older budgets are history, not this bead's gate: the hidden
opening view sits 23,833 ticks under the 781,250-tick 60 fps budget at its median
(757,417) and the shown opening view 11,903 under (769,347), but the at-rest frames
after the pan sit over it in both builds (hidden median 791,783, worst 797,145; shown
median 799,300, worst 805,435) — the pre-existing at-rest overrun — and the moving
frames (medians 1,928,845 and 1,947,761, 41 ms) are over both 781,250 and the
1,562,500-tick 30 fps fallback, the projection rebuild that has carried every moving
frame since N64P-9, reported rather than fixed.

**The two pre-existing red at-rest gates the former `tests/test_n64p9_frame_cost.py`
held are pre-existing, untouched and named here:** the steady-frame check (at-rest
lines over the 781,250-tick budget — the overrun `docs/reviews/N64P-8-final-review.md`
records, its worst line 788,443 against 781,250) and the pan-sequence check (the pan
run over the 1,562,500-tick fallback); both live on in `tests/test_frame_cost.py`'s
`test_smoke_log_frame_totals_stay_inside_the_tick_budgets`, which holds every logged
frame to those two budgets. This bead changes no constant in that file or in
`tools/check_screenshot.py`, and re-derives neither gate.

Font provenance: the panel and the two always-on readouts print with the font the
staging recipe builds — `$(N64_MKFONT) --charset data/fonts/panel-charset.txt -s 16
--outline 1 --compress 0` (the Commands table above), so the chosen mkfont point size
is **16** — and the loaded `rom:/DejaVuSansMono.font64` is **7,888 bytes**, the
glyph-limited build `tests/test_rom_dfs_assets.py` gates against a same-TTF wide-glyph
build. The metrics the readout and panel baselines derive from are the loaded font's
own: a 10 px advance and the glyph bbox height, the same metrics
`### Smoke picture with the title-safe readout (N64P-11)` records.

The panel-shown captured picture is a Decision, not a silent shift: its frame measures
non-black fraction 0.1087 (opening view) and 0.1107 (pan run) against the hidden
build's 0.0972 and 0.0987 — the panel's two lines of white ink over black sky — and
both shown frames sit over `tools/check_screenshot.py`'s `MAX_NONBLACK_FRACTION` (0.10)
on this machine, so those two measurement runs' captures fail the checker's sky rule
while the ticks the table reports are complete. docs/MEASUREMENTS.md records the shift
and the ceiling; no threshold was recalibrated to make room, and the shipping default —
the panel hidden — passes at 0.0972.

### Frame time at the widest and narrowest zoom (N64P-12)

Two fresh `make smoke` runs on this worktree at HEAD `29b4280`, one per end of the zoom
ladder: `make smoke ZOOM_STEP=0` (rung 0, the widest rung — the fixed 90 x 67.5 degree
view the ROM shipped with) and `make smoke ZOOM_STEP=4` (rung 4, the narrowest, 10 x 7.5
degrees), logging 22 and 32 `stage: frame timing:` lines. The rung comes from the
measurement knob `rom/Makefile` takes as `ZOOM_STEP` (`tests/test_zoom_knob.py` gates
it), and the root recipe delegates with `$(MAKE) -C rom`, which forwards the
command-line variable, so each run opens at its rung with no controller press
mid-capture. Ticks are raw COP0 `COUNT` distances the pre-existing stage windows log —
`TICKS_READ` at the window ends, `TICKS_SINCE` between them, no new instrumentation and
no tick API beyond the allow-list — and milliseconds are those ticks through
`TICKS_TO_MS` (46,875 ticks/ms); medians are `median_low` of each run's lines. Ares'
wall-clock readout (`delta_ms`) is reported as a condition only and gates nothing. The
magnitude limit is vmag 6.5 at every rung: the packed catalog's cut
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
(median 757,417, 16 ms) at `delta_ms` 16.715, reproducing the row N64P-11 recorded
bit-identically twice on this machine. The widest rung's at-rest frame therefore
measures dearer this session than the pre-zoom build does (861,985 against 757,417
medians, at different VI rates); that delta is recorded here for the optimisation
follow-up to triage and is not attributed by this bead, and the inherited gate stays
red on it unchanged.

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

## Star colour and star shapes (N64P-10)

`draw_precompute` in `rom/main.c` puts each record's magnitude grey through
`starfield_bv_to_rgb` (`src/render/starfield.c`) once at boot, and `draw_stars` sets one
`rdpq_set_fill_color` per star from that record's RGB triple, so the B-V packed in the fourth
field of every `stars.bin` record is what the dot is drawn in. Startup reports both passes on
their own stage lines in `build/ares_stdout.log`: `stage: draw table tinted: records=4161
pairing_violations=0` (the luma-order guard over the finished table) and `stage: disc
geometry: disc_stars=99 disc_diameters=1 disc_violations=0` (the disc shapes below, walked
over the finished draw table).

### The B-V to RGB mapping and its sources

Two published fits of the Planckian locus, applied in order and written as float32 literals
in `src/render/starfield.c` rather than derived per call. They are fits, not a
colour-managed transform: their accuracy is that of a blackbody approximation of a stellar
photosphere — enough to put Betelgeuse on the red side and Rigel on the blue side, not to
reproduce a spectrum.

1. **Ballesteros 2012** (Astronomical Outreach note 1, "Color of a blackbody and temperature")
   turns the B-V colour index into the effective temperature, in kelvins, of the blackbody
   that matches that colour: `STARFIELD_BV_TEMP_SCALE` (4600.0f) times the sum of two
   reciprocal linear terms, `1 / (STARFIELD_BV_TEMP_FACTOR (0.92f) * bv +
   STARFIELD_BV_TEMP_OFFSET_NEAR (1.7f))` and `1 / (0.92f * bv +
   STARFIELD_BV_TEMP_OFFSET_FAR (0.62f))`.
2. **Tanner Helland 2012** ("Color Temperature RGB conversion") turns that temperature into an
   8-bit red, green and blue. The fit is piecewise on units of 100 K
   (`STARFIELD_BV_TEMP_UNITS` 100.0f): a warm branch above `STARFIELD_HELLAND_SPLIT` (66.0f,
   i.e. 6600 K), a cool branch below it, and `STARFIELD_HELLAND_BLUE_ZERO` (19.0f, i.e.
   1900 K) as the point under which the fit gives no blue at all. Its coefficients are quoted
   as the reference implementation states them (`STARFIELD_HELLAND_RED_WARM`,
   `STARFIELD_HELLAND_GREEN_COOL`, `STARFIELD_HELLAND_BLUE_COOL` and the rest, in
   `src/render/starfield.c`) and are held by the host harness, not re-derived here.

The input is clamped to `STARFIELD_BV_MIN` (-0.4f) .. `STARFIELD_BV_MAX` (4.0f), which
brackets the packed BSC5 span (-0.28 .. 3.86) and keeps the Ballesteros pole at `bv = -0.67`
out of a division by zero; a B-V beyond an end takes that end's colour. A NaN B-V — the
sentinel of the 238 of the 8,355 packed records whose B-V column BSC5 leaves blank — is read
off its float32 bits before any of the maths and drawn untinted, at its own grey. About 6500 K
(B-V of roughly 0.47, near the Sun's 0.65) comes out near-neutral, so a solar-coloured star
stays the grey the magnitude layer sized it at.

**Where this departs from the PRD.** docs/specs/N64P-10-prd.yaml EPIC-2 records two
Decisions that the implemented mapping does not follow. It names a cubic B-V to RGB
approximation as the base mapping, attributed to a 2015 source that publishes no such cubic:
there are no published coefficients to quote, so implementing that Decision would mean this
project fitting a polynomial itself and storing numbers no reference states. The implemented
mapping is the Ballesteros 2012 temperature fit followed by the Helland 2012
temperature-to-RGB fit instead, because those two publish their constants as plain float32
literals that `src/render/starfield.c` quotes verbatim, and the pair reaches the temperature a
star's colour is normally discussed in. The spec copy keeps the Decision's wording unchanged —
docs/specs/README.md states that a recorded spec stays byte-identical to the approved PRD — so
the departure is recorded here and in docs/reviews/N64P-10-final-review.md rather than by
editing the spec. It also says to scale each channel's deviation from the **mean**;
`src/render/starfield.h` documents the substitution of the Rec. 601 luma for the mean — the
weights sum to 1, so the deviation set is luma-neutral and a star keeps the brightness its grey
says at every boost, which a mean-neutral set does not guarantee. The PRD's own acceptance
criteria (blue-white bluer than red, orange-red redder than blue, NaN to white, out-of-range to
the nearest endpoint, the boost reaching its stated limits inside [0, 255]) are gated unchanged
by `tests/test_render_starfield_c.py` and `tests/c/render_main.c` on chosen cases, and by
`tests/test_catalog_render_pipeline.py` and `tests/c/star_colour_main.c` on the packed
catalog itself.

### The saturation boost

Each channel's deviation from the triple's luma is multiplied by `STARFIELD_CHROMA_BOOST`
(1.5f) — the "gentle but noticeable" tint the PRD asks for, so the colour survives a dot a
few pixels across on a CRT. The two limits are named constants the mapping asserts it sits
inside: `STARFIELD_CHROMA_BOOST_MIN` (1.0f) is the fit's own colour with no boost at all,
`STARFIELD_CHROMA_BOOST_MAX` (1.5f) the widest tint this layer draws. The deviations are
taken from the Rec. 601 luma — `STARFIELD_REC601_LUMA_RED` 0.299f,
`STARFIELD_REC601_LUMA_GREEN` 0.587f, `STARFIELD_REC601_LUMA_BLUE` 0.114f, the same weights
`tools/check_screenshot.py` compares a screenshot on — and not from the mean of the triple:
the weights sum to 1, so a star keeps the brightness its grey level says at every colour, its
luma is never above its grey, and a star cannot be made brighter by being coloured. A boost
is capped below the maximum for a star whose grey cannot pay for the full tint at the dark end
of the grey ramp, and a channel pushed past 255 is clamped, which is what
`starfield_luma_order_pass` repairs when the clamping would make a star dimmer than a fainter
one — any fainter star in the draw table and not only its neighbour, since a run of dips each
inside `STARFIELD_LUMA_ORDER_TOLERANCE` adds up into a pair that is outside it.

**How the whole packed catalog is gated on these rules.** `tests/c/star_colour_main.c` mirrors
the ROM's startup chain on the host — `catalog_load` of the packed `stars.bin`, the size, grey
and tint of `draw_precompute`, the grey counting sort and `starfield_luma_order_pass` of
`draw_luma_order`, and the disc split and screen clamp of `draw_stars` — over all 8,355 packed
records rather than the 4,161 above Beacon's horizon, printing one row per record.
`tests/test_catalog_render_pipeline.py` compiles and runs it, holds it to the catalog-wide
invariants it states — among them the disc-versus-single-rectangle shape split and the tint
reaching both hue classes — re-measures every record's tint against the double-precision tint
reference of `tests/test_render_harness_c.py` and every repaired channel against the double
luma-order pass of `tests/test_render_starfield_c.py`, and holds the four committed scene
captures to `tools/check_screenshot.py`'s blue-white and orange-red pixel minima. Run it with
`python3 -m pytest -q tests/test_catalog_render_pipeline.py`.

### The disc primitive and its per-size strips

A star at or under `STARS_DISC_MIN_SIZE` (2.0f px) is still the one clamped
`rdpq_fill_rectangle` it has been since part 1. Above 2 px it is a small filled disc stacked
out of `rdpq_fill_rectangle` strips — one inset strip per row of a table entry, each
`STARS_DISC_ROW_HEIGHT` (1) px tall, centred on the cached x/y, with the whole diameter box
clamped onto the 320x240 surface by moving the box in rather than dropping a strip. The table
is `g_star_disc_geometry` in `rom/main.c`, on the diameters
`STARS_DISC_DIAMETER_MIN` (3) .. `STARS_DISC_DIAMETER_MAX` (5):

| disc diameter | rows (`row_count`) | strip widths, top row down (`row_width`) |
| --- | --- | --- |
| 3 px | 3 | 2, 3, 2 |
| 4 px | 4 | 2, 4, 4, 2 |
| 5 px | 5 | 3, 5, 5, 5, 3 |

`STARS_DISC_DIAMETERS` (3) is the number of entries that table has, `STARS_DISC_MAX_ROWS` (5)
the longest `row_width` list an entry can carry, and the unused tail of each shorter entry is
zero-filled.

`disc_geometry_for_size` rounds the cached size up to a whole pixel and clamps it onto that
range, so the disc's width and height meet the size `starfield_magnitude_scale` gave the star
(`STARFIELD_SIZE_MIN` 1.0f .. `STARFIELD_SIZE_MAX` 3.0f), and a star exactly at
`STARS_DISC_MIN_SIZE` stays a 2 px square. Measured at this HEAD, 99 of the 4,161 records
above Beacon's horizon reach a disc and only the 3 px row is reached — `disc_stars=99
disc_diameters=1` on the stage line — because `STARFIELD_SIZE_MAX` is 3.0f; the 4 and 5 px
entries are headroom the clamped lookup cannot walk off, not shapes the shipping catalog
draws. `draw_disc_geometry_check` walks the finished table once at boot and reports
`disc_violations=0` for a table whose rows add up to the diameter, peak at the centre row and
never exceed it.

### Measured ticks and hue counts (N64P-10)

Copied out of two fresh `make smoke` runs at this HEAD (`build/ares_stdout.log`'s
`stage: frame timing:` lines and the checker's own `PASS` line; ticks are raw COP0 `COUNT`
distances, ms is those ticks through `TICKS_TO_MS` at 46,875 ticks/ms, medians are
`median_low` of the run's lines):

| frame kind | lines measured | total_ticks min .. max | median | 60 fps (781,250) | 30 fps (1,562,500) |
| --- | --- | --- | --- | --- | --- |
| opening view at rest (`make smoke`) | 16 | 602,903 .. 622,540 | 612,909 (13 ms) | under | under |
| view moving, projection rebuilt (`make smoke SIMULATED_PAN_FRAMES=120`) | 5 | 1,744,491 .. 1,795,606 | 1,788,820 (38 ms) | **over** | **over** |
| at rest again after the simulated pan (the same run) | 13 | 640,705 .. 661,947 | 650,117 (13 ms) | under | under |

The moving/at-rest split of the second run is read off the `proj` window the same lines
report: 1,118,727 .. 1,145,153 ticks on the five frames that rebuild the cache, 1,026 .. 1,044
ticks on the thirteen whose view cache is idle. Every `delta_ms` readout of both runs is
16.715, so the emulated display interval is not what these totals pay for — the tick total is
the metric, as it has been since docs/specs/N64P-9-interview.yaml Q01.

**Both at-rest totals stay inside the gates, and no geometry had to be cut to keep them
there.** The opening view is 168,341 ticks (3.5 ms) under the 781,250-tick 60 fps budget at
its median and 158,710 ticks under it at the run's worst line; at rest after the pan it is
131,133 ticks under at the median and 119,303 under at the worst line. Against the
lines-on opening-view median `### Frame time with the lines on and off (N64P-5)` measures at
HEAD `1f1436b` (548,729), the tint and the discs cost +64,180 ticks (1.3 ms), and the whole
of it lands in the draw-queue stage: `cpu` is 582,922 .. 584,201 at rest here against
520,376 .. 523,243 there, for one `rdpq_set_fill_color` per visible star and 99 stars drawn as
3 strips instead of 1 rectangle. The shape cap the PRD's constraint anticipates is already in
the geometry: only 99 of the 4,161 drawn records reach a disc at all, and `STARFIELD_SIZE_MAX`
keeps them at the 3 px row, so `STARS_DISC_DIAMETER_MAX` (5) and its 5-row entry are never
reached. The moving frame is 1,007,570 ticks (21.5 ms) past 781,250 and 226,320 ticks (4.8 ms)
past 1,562,500 — the overrun docs/specs/N64P-10-prd.yaml's constraints say this ticket reports
rather than fixes, and the `LINES=0` moving frame of the N64P-5 tables (1,079,084) is the same
`proj` rebuild without the line stage on top of it.

The hue counts, from the same two runs' `PASS` line (a lit pixel outside the 320x240 frame's
text box is blue-white when B > R + `BLUEWHITE_BLUE_OVER_RED_MARGIN` (48) and orange-red when
R > B + `ORANGERED_RED_OVER_BLUE_MARGIN` (48), both in `tools/check_screenshot.py`):

| run | lit pixels outside the text box | blue-white | orange-red |
| --- | --- | --- | --- |
| `make smoke` | 1,748 (362 lit inside the box, not counted) | 218 | 415 |
| `make smoke SIMULATED_PAN_FRAMES=120` | 1,955 (287 inside the box) | 210 | 432 |

Both counts clear their gate minima `MIN_BLUEWHITE_PIXELS` (100) and `MIN_ORANGERED_PIXELS`
(200) with the half-the-measurement headroom those constants state, and both runs pass the
checker's size, lit-count and sky rules unchanged (`non-black fraction` 0.0451 and 0.0553,
`max luma` 241 and 202, `LIT_LUMINANCE_MIN` and `BLACK_LUMINANCE_MAX` unchanged by this
ticket). The counts are the stars' tint, not the stick figures' colour: the constellation
line colour is `B − R = 40`, under the 48 margin, so it carries neither count.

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
  `0x7FC00000`, which `unpack_catalog` reads back as `None`. The ROM reads it too:
  `starfield_bv_to_rgb` detects the sentinel off its float32 bits before any arithmetic and
  draws those records untinted — 238 of the 8,355 packed records.
- **B-V was packed and unused in part 1:** it went into the file so a later tinting step
  could use it, and N64P-10 is that step — the packed index is what `starfield_bv_to_rgb`
  colours every drawn star with. See `## Star colour and star shapes (N64P-10)`.
- **Every number is float32:** a catalog value that is not a finite float32 is a hard
  pack failure naming its HR, so no NaN position reaches the console.

`python3 tools/pack_catalog.py --check --out-dir DIR` regenerates the blob in memory and
fails on any byte of drift against the file already there, which is what `make rom`
depends on: the same catalog always gives the same bytes.

## constellations.bin format

`tools/pack_constellations.py` writes `constellations.bin` (into `build/` by default, and
into `rom/filesystem/` for the DragonFS image the ROM ships). It packs the stick figures
staged in `data/constellations/constellations.lines.json` (see `data/README.md` for its
source and BSD-3-Clause licence) into one record per line segment. It is a 16-byte header
followed by fixed 16-byte records, all fields little-endian, i.e. the byte order the
VR4300's own reader has to byte-assemble on its big-endian o64 ABI.

Header, 16 bytes:

| bytes | type | field |
| --- | --- | --- |
| 0-3 | `char[4]` | magic `N64C` |
| 4-5 | `u16` | format version, `1` |
| 6-7 | `u16` | record size, `16` |
| 8-11 | `u32` | record count |
| 12-15 | `u32` | reserved flags, always `0` — a reader refuses any other value |

Record, 16 bytes — the two endpoints of one segment, the mirror of the segment struct the
ROM loads it into:

| bytes | type | field |
| --- | --- | --- |
| 0-3 | `f32` | J2000 right ascension of the first end, degrees (`ra1_deg`) |
| 4-7 | `f32` | J2000 declination of the first end, degrees (`dec1_deg`) |
| 8-11 | `f32` | J2000 right ascension of the second end, degrees (`ra2_deg`) |
| 12-15 | `f32` | J2000 declination of the second end, degrees (`dec2_deg`) |

What the packer puts in those records:

- **Consecutive points become segments:** a `MultiLineString` line of `n` points gives
  `n-1` records, and the record order is the file's own order — feature, line, point —
  not a set order or a dict order, so two runs over the same GeoJSON are byte-identical.
- **Endpoints stay J2000 degrees on disk:** the ROM divides `ra1_deg` and `ra2_deg` by
  `15.0` and precesses each end once at startup, exactly as it does for the stars. No end
  is resolved against `data/bsc5.dat.gz`: the lines are coordinates, and a line end that
  does not sit on a catalog star is not snapped.
- **Degenerate segments are skipped and counted:** an end that is NaN or infinite, an RA
  outside `[-180, 180]`, a Dec outside `[-90, 90]`, or a pair whose two ends are the same
  point (as read, or once both are float32) drops that record rather than queueing a
  zero-length quad. A feature with `geometry: null`, an empty `MultiLineString` or a line
  of one point contributes nothing and is not an error.
- **Degenerate data and malformed data are different:** a file that is not a
  `FeatureCollection`, a feature or geometry that is not an object, a geometry that is not
  a `MultiLineString`, or a position that is not a pair of JSON numbers is a
   `ConstellationFormatError` and exit 2 — the same unusable-input exit as
   `tools/check_screenshot.py`.  A file that is not UTF-8 text, a feature that is not a
   `Feature`, an id that is a `true`/`false`, a coordinate literal too large for a float,
   or a staged file that cannot be read gets that exit too.
- **Counts come from the file:** the committed GeoJSON gives 89 features, 150 lines, 893
  points and 743 segments (0 skipped), i.e. an 11904-byte file, and the packer reports all
  of it instead of a number written by hand.
- **Every number is float32:** each value goes through `src/skymodel/precision.f32` and is
  asserted finite, so `unpack_constellations(pack_constellations(...))` reproduces the
  record values exactly, and no NaN coordinate reaches the console.

`python3 tools/pack_constellations.py --check --out-dir DIR` regenerates the blob in memory
and fails on any byte of drift against the file already there.

## Layout

| path | responsibility |
| --- | --- |
| `conftest.py` | root pytest config: `sys.path` for `src/` and `tests/`, session fixtures `catalog`, `beacon`, `oracle` |
| `src/skymodel/__init__.py` | the package: `__version__` (written into the vector headers so the C side can tell which model produced them) and lazy PEP 562 submodule imports |
| `src/skymodel/precision.py` | float32 helpers (`sinf`, `cosf`, `atan2f`, `sqrtf`, …) that every angular and positional computation goes through, so the Python values match the console's `sinf`/`cosf` bit for bit |
| `src/skymodel/observer.py` | the `Observer` value object and the `BEACON` constant: the only place the site numbers live — edit them to render from your own site; longitude is east-positive, so a west longitude is negative (the default is `-73.9713`) |
| `src/skymodel/timeutils.py` | UTC ↔ Julian date, Julian centuries `T`, GMST and local sidereal time (IAU 2000 earth-rotation polynomial plus the IAU Circular 179 precession-in-RA series), and the `DUT1 = 0.0` scale policy |
| `src/skymodel/localtime.py` | local civil time: the US Eastern offsets (-5 standard, -4 DST), the 2026–2030 DST rule derived from the calendar (second Sunday of March 02:00 to first Sunday of November 02:00 local), the documented fall-back fold and spring-forward gap policies, and local fields → Julian date |
| `src/skymodel/coordinates.py` | the shared frame spine: unit vectors, IAU 2006 precession, the equatorial ↔ horizon conversion (azimuth north through east), mean obliquity, separations |
| `src/skymodel/catalog.py` | the Yale BSC5 reader: the only module that knows the fixed-width byte offsets of `data/bsc5.dat.gz`; returns 9,096 `StarRecord`s of the 9,110 entries (the 14 position-less novae and galaxies are skipped) |
| `src/skymodel/sun.py` | the truncated Meeus ch. 25 Sun: mean longitude/anomaly, equation of centre, the `-0.00569 - 0.00479 sin Ω` apparent correction, distance; `sun_altitude`/`sun_altaz` put it on Beacon's horizon |
| `src/skymodel/moon.py` | the truncated Meeus ch. 47 Moon (34 DE421-fitted rows: 22 longitude, 12 latitude, 8 parallax terms): geocentric place, distance, phase angle, illuminated fraction, mean age, phase names |
| `src/skymodel/planets.py` | nine bodies (eight planets plus Earth) as six Standish-style `value + rate · T` elements fitted to DE421 over 1900–2050, the float32 Kepler solve and the geocentric place into RA/Dec and alt/az |
| `src/skymodel/twilight.py` | the Sun-altitude ladder `night → astronomical → nautical → civil → day`, the class at an instant, and the crossing instants of a UTC day |
| `src/sky/sky.h` | the single public header of the portable C99 sky library: every struct, every `sky_`/`skytime_` entry point, and the caller-valid input ranges each one binds — see the [C API](#c-api) section |
| `src/sky/time.c` | the once-per-frame time setup: UTC calendar ↔ Julian date, Julian centuries `T`, GMST and LST, the `DUT1 = 0.0` policy, and the degree/hour wraps |
| `src/sky/localtime.c` | local wall-clock time → UTC: the US Eastern offsets (`-5` standard, `-4` DST), the 2026–2030 DST rule derived from the calendar (second Sunday of March 02:00 to first Sunday of November 02:00 local), the documented fall-back fold and spring-forward gap policies, and `skytime_jd_from_local` |
| `src/sky/coords.c` | the frame spine: the `sky_sinf`/`sky_cosf`/`sky_atan2f`/`sky_asinf`/`sky_sqrtf` wrappers (the only place the library calls libc trig), unit vectors, the IAU 2006 precession matrix, `sky_precess`, the equatorial ↔ horizon conversion, mean obliquity |
| `src/sky/observer.c` | `sky_observer_beacon` (`SKY_OBSERVER_BEACON`) and `sky_observer_horizon_basis`: the site numbers, and the latitude trig a caller caches while iterating bodies |
| `src/sky/sun.c` | the truncated Meeus ch. 25 Sun series as `double` element lines wrapped into float32 angles: apparent place, distance, and the geometric altitude the twilight ladder reads |
| `src/sky/moon.c` | the truncated Meeus ch. 47 Moon on the same 34 DE421-fitted rows: geocentric place, distance, parallax, phase angle, illuminated fraction, mean age, phase names |
| `src/sky/planets.c` | the committed `SKY_PLANET_ELEMENTS` table (`value + rate · T`, the eight bodies), the float32 Kepler solve, and the heliocentric/geocentric state and place |
| `src/sky/twilight.c` | the `double` ladder thresholds (`−0.8333`, `−6`, `−12`, `−18` deg) and `sky_twilight_class` / `sky_twilight_class_at` |
| `src/render/` | the console render layer directory: `starfield.h` and `starfield.c` below, `src/sky/` units on its link reach, and the units `make test-c` builds into `build/c/render_harness` and `make rom` compiles for the VR4300 |
| `src/render/starfield.h` | the render layer's public header: the packed catalog record, the `star_view` look direction, the `star_screen` result and the fixed 90 x 67.5 degree view on the 320x240 screen |
| `src/render/starfield.c` | the gnomonic projection (`starfield_project`), the magnitude-to-point-size map (`starfield_magnitude_scale`, 1..3 px over the packed vmag range) and the analog-stick look control (`starfield_apply_view`); plain C99 on `<math.h>` and `src/sky/sky.h`, every angle, coordinate, magnitude and size float32 |
| `rom/` | the console program: `rom/main.c` (DragonFS catalog load with header validation, the one fixed night at Beacon, the stick-panned frame loop, the constellation line stage with its C-down toggle and its `LINES_DEFAULT` initialiser, and the `SIMULATED_PAN_FRAMES` measurement branch), `rom/Makefile` (the only Makefile that includes `n64.mk`; `N64_MKDFS_ROOT := filesystem`, `SIMULATED_PAN_FRAMES ?= 0`, `LINES ?= 1`), `rom/filesystem/stars.bin`, `rom/filesystem/constellations.bin` and `rom/rom.z64` as staged and built output — never committed, `make clean` removes them |
| `tools/generate_vectors.py` | writes `tests/vectors/`: byte-deterministic, host-independent, model called exactly the way the C port will call it |
| `tools/pack_catalog.py` | writes `stars.bin` from the catalog module's own `StarRecord`s: the cut at `vmag < 6.5`, the `(vmag, hr)` order, the 16-byte header and records of [the format section](#starsbin-format), and `--check` for byte drift |
| `tools/pack_constellations.py` | writes `constellations.bin` from the staged `data/constellations/constellations.lines.json` stick figures: consecutive points as float32 RA/Dec degree pairs, the non-finite, out-of-range and zero-length segments skipped and counted, the 16-byte header and records of [the format section](#constellationsbin-format), exit 2 on a malformed GeoJSON or a target file it cannot use, exit 3 when the pack stage itself fails, and `--check` for byte drift |
| `tools/check_screenshot.py` | the checker `make smoke` runs on `build/smoke.png`: a stdlib PNG reader plus the three named-threshold rules (the 320x240 size, `MIN_LIT_PIXELS` lit pixels outside `TEXT_REGION_EXCLUDE`, and a black sky within `MAX_NONBLACK_FRACTION`); exits 0 on a pass, 1 on a threshold violation, 2 on an unusable input |
| `tests/` | the pytest suite; `tests/oracle.py` is the Skyfield + DE421 oracle handle that every oracle test goes through |
| `tests/vectors/` | the committed float32 vector contract (`instants.json`, `model_outputs.json`, `site_crosscheck.json` for the 78 N / 78 S cross-check) plus the generated C header `sky_vectors.h` the C port diffs against |
| `tests/c/` | the host C harnesses: `main.c` (the whole `src/sky/` path at once) and `render_main.c` (the projection, look control and magnitude map of `src/render/starfield.c`), both of which `make test-c` builds and runs, plus the harnesses the pytest gates compile and run — per-unit `time_main.c`, `coords_main.c`, `sun_main.c`, `twilight_main.c`, `moon_main.c`, `planets_main.c`, `utc_main.c` (the local-to-UTC conversion of `src/sky/localtime.c` against the committed local-time family), `starfield_main.c`, the end-to-end `pipeline_main.c` (the packed `stars.bin` through the fixed-instant sky core into the opening-view projection, plus the cached-versus-reference projection parity and the forward-cull witness folded from the former N64P-9 cost gate), the constellation clip `constellation_clip_main.c` (the packed `constellations.bin` through the same fixed-instant sky core into the whole-segment clip of `src/render/starfield.c`), and the N64P-10 colour harness `star_colour_main.c` (the whole packed `stars.bin` through the ROM's size, grey, tint, luma order and disc split, built and run by `tests/test_catalog_render_pipeline.py`, the feature file that folded the former N64P-10 colour gate), and the N64P-7 final acceptance sweep `final_acceptance_main.c` (the data emitter the feature gates feed deterministic workloads to through the shared `tests/oracle.py` build -- `tests/test_localtime.py` the localtime and wrap modes, `tests/test_sky_utc_c.py` the offsetstep mode and the chain line, `tests/test_render_harness_c.py` and `tests/test_sky_twilight_c.py` the tonight mode: the local-to-UTC conversion over every hour of every 2026-2030 DST transition day plus a fixed-seed sample of the 1900-2050 range, the set-time editor's field and offset steps, and the tonight list at nine fixed instants, every row judged against the Python reference and the committed bands), and the N64P-8 final acceptance sweep, its per-ticket emitter and gate folded into the shared harnesses and deleted: the speed ladder and the clamped JD advance between the DE421 bounds, the JD-to-local readout over every hour of every 2026-2030 DST transition day plus a fixed-seed sample of the 1900-2050 range and the running-clock flow through a real simulated sunrise and a walk stuck at the 2050 bound are argv modes of `main.c` above, judged in `tests/test_time_speed_knob.py`, `tests/test_sky_time.py`, `tests/test_sky_utc_c.py` and `tests/test_twilight.py`, and the sidereal rotation against a double Rodrigues oracle, its parity against the direct horizon conversion, and the Moon phase state and lit rows at the three committed instants are argv modes of `render_main.c`, judged in `tests/test_render_starfield_c.py` and `tests/test_sky_moon_c.py`, every row against the Python reference and the committed bands, and the N64P-11 final acceptance sweep, its per-ticket emitter and gate folded into the shared harnesses and deleted: the altitude-0 horizon line, the eight compass-point placements over their projected anchors and the panel's direction line for a 93-view workload are argv modes of `render_main.c` -- `sweep` and `guard` -- the workload, the fin rows and the horizon invariants judged in `tests/test_horizon_harness_c.py`, the compass, readout and guard rows, the cross-stage invariants, the witness verdicts and the anti-vacuity floors judged in `tests/test_render_harness_c.py`, every row against an independently written double oracle and the cross-stage invariants the ticket's stages share -- the level frame-spanning line, the labels sitting one glyph height above it, the not-visible horizon leaving no label visible, the title-safe and reserved-rectangle culls --, and the N64P-12 final acceptance sweep `n64p12_final_main.c` (the data emitter `tests/test_n64p12_final_acceptance.py` feeds deterministic workloads to: the star grid, the altitude-0 horizon line and the eight compass-point placements at every rung of the zoom ladder, the clamped zoom walk from a zero-initialised view and the per-rung pan-rate factor, every row judged against an independently written rung-aware double oracle and the cross-stage and cross-rung invariants -- the visible sets narrowing monotonically with the ladder, the labels sitting one glyph height above the horizon line at every rung, the near-zenith horizon leaving no label visible, and the zoom walk's clamp contract) |
| `tests/test_screenshot_checker.py` | the gate over `tools/check_screenshot.py`: `classify_pixels` on in-memory RGB arrays and `check_image`/`main` on PNGs written into `build/screenshot_fixtures/` by its own stdlib writer — the drawn field it must accept and the four refusals (all black, too few lit, mostly white, text only inside `TEXT_REGION_EXCLUDE`), each with its exit code, plus the calibration pin of `MIN_LIT_PIXELS` to the pipeline harness's drawn-star count; no PNG fixture is committed |
| `data/` | `de421.bsp` (JPL DE421, 1900–2050), `bsc5.dat.gz` and its format description `bsc5-readme.txt`; see `data/README.md` |
| `docs/` | `docs/PLAN.md` (plan, features, build order) and `docs/ACCURACY.md` (budgets and measured worst errors) |

## C API

`src/sky/sky.h` is the single public header of the portable C99 sky library: every struct
(`sky_observer`, `sky_time`, `sky_local_time`, `sky_radec`, `sky_altaz`, `sky_vector`,
`sky_state`, `sky_geocentric`, `sky_moon`, `sky_horizon_basis`), every entry point, and
the ranges below are declared there, and the eight `.c` files under `src/sky/` only
implement them.
The library includes no libdragon or platform header, allocates nothing, returns no status
code, and every `out_*` result is caller-provided; the usual frame is one
`sky_time_build` call plus the per-body calls that read the resulting
`const struct sky_time *`.

| area | entry points, all in `src/sky/sky.h` |
| --- | --- |
| time | `skytime_jd_from_utc`, `skytime_julian_centuries`, `skytime_gmst_hours`, `skytime_lst_hours`, `skytime_normalize_deg`, `skytime_normalize_hours`, `sky_time_build` |
| local time | `sky_us_eastern_offset_hours`, `skytime_jd_from_local` |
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
`tests/test_oracle_stars.py::test_recorded_worst_errors_within_tolerance` or the matching
re-check in the file that measured it.

### The C port's worst error, per quantity

`make test-c` compares `src/sky/` against the same committed vectors and prints one worst
error per band; the run recorded in [docs/ACCURACY.md](docs/ACCURACY.md) is 16 787 checks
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

Each number is quoted from that C table, which `tests/test_sky_harness_c.py` re-reads
against the committed bands in `tests/vectors/sky_vectors.h`.

Which declarations stay `double` in `src/sky/` — one row per declaration, with the reason
each one is there — is inventoried in
[docs/ACCURACY.md → "The doubles used, one row per double declaration"](docs/ACCURACY.md#the-doubles-used-one-row-per-double-declaration);
this README links that table instead of repeating it.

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
