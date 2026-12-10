# N64 Planetarium

A planetarium app for the Nintendo 64: the real sky — Sun, Moon, planets, 8,355 stars
with their true B-V colours, constellation stick figures, twilight — with time travel.
Built with [libdragon](https://github.com/DragonMinded/libdragon); runs on an EverDrive
64 X7 and in the ares emulator. The host side is a Python reference model (checked
against Skyfield + JPL DE421) and a portable single-precision C library that both the
ROM and the host tests share.

![The ROM's opening view under ares: B-V-coloured stars and constellation lines](docs/screenshot.png)

- Plan, features and build order: [docs/PLAN.md](docs/PLAN.md)
- How to build, test and gate the project: [docs/DEVELOPING.md](docs/DEVELOPING.md)
- The decisions behind every completed ticket: [docs/DECISIONS.md](docs/DECISIONS.md)
- Accuracy budgets and the measured worst errors: [docs/ACCURACY.md](docs/ACCURACY.md)
- Frame-time and colour measurements, and the emulator-gate history: [docs/MEASUREMENTS.md](docs/MEASUREMENTS.md)
- Hardware reports and running on a real console: [docs/HARDWARE.md](docs/HARDWARE.md)
- The approved ticket specs: [docs/specs/](docs/specs/)
- Rules and tool locations for coding agents: [AGENTS.md](AGENTS.md)
- Reference data and its licences: [data/README.md](data/README.md)

Status: the Python reference model, the portable C library and the ROM are in and
measured: packed star catalog, pannable B-V-coloured star field, constellation lines,
star and constellation names, body markers, real time — the cartridge RTC when a
hardware clock answers, the fixed instant otherwise — and a "what's up tonight" list.
The measured frame times and the emulator-gate history live in
[docs/MEASUREMENTS.md](docs/MEASUREMENTS.md); this README names mechanisms, never
figures.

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

The prerequisites for each target — python3 with `skyfield`, `numpy`, `pytest` and
`ruff`, a host C compiler, `N64_INST` for the MIPS toolchain, and `ares`, `Xvfb`,
ImageMagick, `xwininfo` and a Vulkan driver for the emulator gate — are tabulated in
[docs/DEVELOPING.md](docs/DEVELOPING.md). `make test` needs neither the MIPS
toolchain nor the emulator: `rom`, `smoke` and `cross` are not prerequisites of
`test`, so the host gate passes on a machine with neither installed.

## Controls

One press of a button is one action: the ROM reads
`joypad_get_buttons_pressed` pressed-edge transitions, so a button held through
several frames acts once.

| control | action |
| --- | --- |
| Stick | Pan the view: the azimuth wraps into [0, 360) and the altitude clamps to the sky |
| C-up | Cycle the label tiers: all labels, bodies only, none. The tiers hide text labels only; the constellation lines and the body markers are drawn in every tier |
| C-down | Toggle the constellation stick figures, independent of the label tiers |
| C-left / C-right | Zoom the field of view in / out one rung of the five-rung ladder — 90, 60, 40, 25 and 10 degrees of horizontal field, the vertical field always 0.75x so the 4:3 screen shape is preserved. The step clamps silently at both ends, and zoom moves the view, never the sky |
| D-down | Show or hide the info panel: the frame time and the view direction, printed below the readouts. The panel opens hidden, so the default picture shows no panel text |
| Start | Open or close the set-time screen. While it is open the D-pad edits the applied reading: left and right move the cursor across the six fields — year, month, day, hour, minute and the whole-hour UTC offset — and up and down step the field under the cursor, year wrapping inside 2000-2040 and month and day wrapping to the selected year's calendar, February honouring leap years. Closing the screen applies the edit, moves the sky stamp and rebuilds the sky exactly once; the sky is not recomputed while the screen is open |
| Z | Open or close the "what's up tonight" list: the Moon, the five committed planets and the ten brightest stars uniformly above 10 degrees of altitude, sorted by descending altitude, each with its 8-point compass direction and integer altitude, and a deterministic reason string when no entry qualifies. The D-pad moves the cursor one row per press and pages the window when the list runs longer than the visible rows |
| A | Aim the view at the tonight list's selected entry — the entry's altitude and azimuth go into the view, the same ranges the stick pan keeps — a view-only action that never triggers a recompute, and only while the panel is open |
| L / R | Step the time-speed ladder down / up through the four rungs 1x, 60x, 600x and 3600x; time never runs backward and the step clamps into the ladder. L and R in the same press are the reset: the ladder returns to 1x, the boot source is re-read and the clock poll resumes against it |

The two screens are exclusive — Start does nothing in the tonight mode and Z does
nothing in the set-time mode — and every control above acts only in the pannable night
sky, never inside a screen. The clock poll keeps running while the tonight panel is
open, so a recompute rebuilds the list behind it.

## The sky on screen

Time comes from the cartridge RTC when a hardware clock answers at boot — the Joybus
RTC, the 64DD or the BBPlayer — read as wall-calendar fields once per second. Every
failure (no clock, a broken reading, a year outside the library's 1900-2050 range)
keeps the fixed fallback instant 2026-11-29T03:00:00Z, and the applied source and
instant are named on the boot's stage log; a bad clock never halts the ROM. ares
emulates no hardware clock, so the emulator gate always takes the fixed path. The
applied local date and time, beside the offset that was applied, is on screen in one
short line below the readouts.

The background tracks the Sun through the five twilight classes — night, astronomical,
nautical, civil and day — at the four altitude limits the sky library decides at, and
as the sky brightens the stars leave it faint-first: each star's grey and tint scale
by its own magnitude, so the faintest vanish first and the brightest last, and the
constellation lines do not fade. The phase-shaded Moon is a disc, not its fill
rectangle: the dark side first, then the lit strips cut from the recompute's phase
state, with the bright limb the limb facing the Sun, so waxing and waning quarters
light the correct side.

Above 1x the sky's motion is the ladder's: every frame advances the applied instant by
speed × delta time, clamped into the DE421 window 1900-01-01 through 2050-01-01 — at a
bound the clock sticks, the stuck instant stays the displayed one, and no out-of-range
ephemeris call is ever made. The precomputed star unit vectors rotate around the north
celestial pole fused into the per-frame projection pass, and the bodies, the twilight
altitude and the moon phase recompute at a few hertz through the dirty-flag chain, so
no sky entry point runs per frame.

## Star colour

Every star is drawn in its own B-V colour. `starfield_bv_to_rgb` in
`src/render/starfield.c` turns each star's B-V colour index into red, green and blue
with two published fits of the Planckian locus — Ballesteros 2012 for the effective
temperature, Helland 2012 for the channels — quoted as float32 literals rather than
derived per call, then scales each channel's deviation from the triple's luma for a
gentle tint that keeps the star's grey level, so a star is never made brighter by
being coloured. A catalog star with no B-V draws untinted at its own grey. The N64P-10
PRD's Decision named a Mitchell-Charbonneau 2015 cubic as the base mapping; that
source publishes no such cubic, so the shipped mapping is the pair above, and the
departure is recorded in [docs/DECISIONS.md](docs/DECISIONS.md). The derivation, the
clamp range and the saturation limits are documented in `src/render/starfield.h`.

## Testing

`make test` is the one command that must pass before any change is done: `make lint`,
then `make vectors-check`, then `python3 -m pytest -q tests`, then `make test-c`, the
whole host-side gate serialized even under `make -j`. The C half of the gate is
`make test-c`, which compiles every `src/sky/` and `src/render/` unit with the
library's own flags (`-std=c99 -Wall -Wextra -Werror -O2`) and runs the two host
harnesses against the committed vectors; `make cross` is the console-side gate, which
compiles and links the `src/sky/` units and the stub for the VR4300 with
`mips64-elf-gcc` and fails if any symbol is left undefined.

The rest of the targets: `make lint` (an alias of `make lint-python`, ruff over
`src`, `tools` and `tests`), `make typecheck` (every Python file compiles and the
`src/` and `tools/` APIs carry annotations), `make vectors` and `make vectors-check`
(the committed test vectors regenerate, or fail on any drift), and `make clean`
(deletes build output and caches; never touches `tests/vectors/` or `data/`).

The vectors are the contract between the Python model and the console code:
`tools/generate_vectors.py` is the only thing that writes `tests/vectors/`, and the
tests and the C side read those committed files instead of importing Skyfield. The
two harnesses `make test-c` runs are the sky harness — every committed vector at
Beacon and at both cross-check sites, inside the bands the generated header
publishes — and the render harness, whose printed rows the pytest side re-derives
from its own double-precision oracle, because `tests/vectors/` describes the sky, not
the screen.

A single test file — or a single test within it — is a normal pytest invocation from
the repository root:

```sh
python3 -m pytest -q tests/test_moon.py
python3 -m pytest -q tests/test_oracle_planets.py -k every_body
```

`conftest.py` at the repository root puts `src/` and `tests/` on `sys.path` and holds
the session fixtures that load the BSC5 catalog, the Beacon observer and the DE421
kernel once per session instead of once per test, so no install step is needed. The
console side runs through the same runner: each C unit has a pytest file that
compiles it with the library's own flags, links it with its harness under `tests/c/`
and runs that harness against the committed vectors, so `make test` covers the C port
too without an emulator.

## Running the ROM

`make rom` writes `rom/rom.z64`: a big-endian N64 ROM titled "Star Field" whose
DragonFS image carries the packed star catalog, the packed constellation lines and
the panel font. `make rom`, `make cross` and `make smoke` are the targets that need
the libdragon toolchain (`N64_INST`, default `/opt/libdragon`); both `make rom`
and `make smoke` reach `rom/Makefile`, while `make cross` compiles its stub
without it.

`rom/Makefile` also takes build-time knobs, each with a stamp file that forces a
rebuild when its value changes: `UTC_OFFSET` (the session's default UTC offset,
default `-5`; `make rom UTC_OFFSET=-8` builds a `-8` ROM), `LINES` (default `1`;
`LINES=0` builds a ROM whose first frame already draws no stick figures),
`TIME_SPEED` (the rung index the session opens at, default `0` = 1x), `ZOOM_STEP`
(the opening zoom rung, default `0` = the widest) and `SIMULATED_PAN_FRAMES`
(default `0`; a positive value moves the look direction by a fixed delta per frame,
which is how the frame loop is measured while panning without shipping a control for
it). The set-time screen overrides the session offset in RAM only, never the build
define.

### Under ares

`make smoke` builds and boots `rom/rom.z64` once per scene of `SMOKE_SCENES` —
rebuilding it through `$(MAKE) -C rom SMOKE_SCENE=n` for each scene — in ares under
`Xvfb`, hands each captured frame to `tools/check_screenshot.py` and compares it
against the scene's committed reference under `tests/references/` with a fuzz and a
differing-pixel budget, keeping the diff image only when a scene fails. The gate is
deliberately separate from `make test` — `smoke` is not a prerequisite of `test` — so
the host gates stay runnable where an emulator cannot run while the screen is still
checked where one can. A run that logs `Vulkan init failed` is an environment gap and
exits 2 naming the Vulkan driver ares needs, not a ROM fault.

### On a real console

The ROM loads from an EverDrive 64 X7 flash cart; UNFLoader does USB ROM upload and
debug printf to the X7, and the fallback is copying ROMs to the SD card. The
cartridge RTC is read once per second when a hardware clock answers, and the
set-time screen (Start) overrides the session in RAM only; a bad clock never halts
the ROM, it labels the source and keeps the fixed night. [docs/HARDWARE.md](docs/HARDWARE.md)
is the real-console home: loading, console and memory, the clock status, and the
dated hardware reports.

## Data

The repo is fully offline: the reference data is committed under `data/` and needs no
download.

- `data/bsc5.dat.gz`: the Yale Bright Star Catalog, 5th revised edition — 9,110
  entries, the source of the packed star catalog. Position-less novae and
  extragalactic entries are skipped, not crashed on.
- `data/de421.bsp`: the JPL DE421 planetary ephemeris, 1900-2050, the oracle the
  Python reference model is checked against with Skyfield.
- `data/constellations/constellations.lines.json`: the 88 constellations' stick
  figures, the source of the packed constellation lines.
- `data/fonts/`: the DejaVu Sans Mono TTF and the panel charset the mkfont build
  turns into the ROM's panel font.

Each file's source and licence is recorded in [data/README.md](data/README.md). The
two packed binaries the ROM reads — `stars.bin` and `constellations.bin` — are build
output, staged by `make rom` and documented in
[docs/DEVELOPING.md](docs/DEVELOPING.md).

## Repository layout

- `src/skymodel/`: the Python reference sky model (catalog, coordinates, Sun, Moon,
  planets, twilight, local time), checked against Skyfield and DE421.
- `src/sky/`: the portable single-precision C sky core — the same maths in C99,
  compiled by both the host harnesses and the ROM.
- `src/render/`: the render layer — projection, star field, constellation clip,
  labels, twilight and moon drawing — free of libdragon headers so the host tests
  link it.
- `rom/`: the console build (`rom/main.c`, `rom/Makefile`), the only place
  libdragon's `n64.mk` is included.
- `tools/`: the catalog and constellation packers, the vector generator and the
  screenshot checker.
- `tests/`: the pytest suite, the C harness mains under `tests/c/`, the committed
  vectors under `tests/vectors/` and the four scene references under
  `tests/references/`.
- `docs/`: the plan, the decisions, the measured figures and the developing guide.

## Gates and further reading

`make smoke` is the gate any change under `rom/` or `src/render/` must pass, over and
above `make test` (root [AGENTS.md](AGENTS.md)'s ares bullet). The four committed
references under `tests/references/` are regenerated only deliberately — never by
`make smoke` or a failing comparison — and every regeneration records its reason in
[docs/DECISIONS.md](docs/DECISIONS.md); the per-scene tolerance figures live in
[docs/MEASUREMENTS.md](docs/MEASUREMENTS.md) only. For the make targets in detail,
the build prerequisites, the packed data formats and the test layout, see
[docs/DEVELOPING.md](docs/DEVELOPING.md); for the accuracy budgets, the ignored
effects and the formula sources, see [docs/ACCURACY.md](docs/ACCURACY.md).