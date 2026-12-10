# Developing

How to build, test and gate the project. Every command here is offline: nothing
runs `pip install`, an ephemeris download or any other fetch. Inputs are either
committed in the repo (`src/`, `tools/`, `tests/`, `data/`) or produced by another
target in the same `Makefile`. Run them from the repository root; there is no
install step. User-facing facts live in [README.md](../README.md); measured
numbers live in [MEASUREMENTS.md](MEASUREMENTS.md), [ACCURACY.md](ACCURACY.md)
and the per-ticket files under [specs/](specs/) — this file names mechanisms,
never figures.

## Build prerequisites

| targets | what they need |
| --- | --- |
| `make test`, `make lint`, `make lint-python`, `make typecheck`, `make vectors`, `make vectors-check` | python3 with `skyfield`, `numpy`, `pytest` and `ruff`; the ruff-using targets invoke it as `python3 -m ruff` because no ruff console script is guaranteed to be on `PATH`, and `PYTHON` selects the interpreter |
| `make test-c` | the above plus a host C compiler (`CC`, `gcc` by default) |
| `make cross` | the libdragon MIPS toolchain: `N64_INST` (default `/opt/libdragon`) with `bin/mips64-elf-gcc` and `bin/mips64-elf-nm` |
| `make rom` | the same toolchain plus `$(N64_INST)/include/n64.mk` and `$(N64_INST)/bin/mkfont`, and python3 as above |
| `make smoke` | everything `make rom` needs, plus `ares`, `Xvfb`, ImageMagick (`import`, `convert` and `compare`), `xwininfo` and coreutils `timeout` on `PATH`, and a Vulkan driver for ares — its N64 core renders through paraLLEl-RDP, which needs libvulkan |

No host gate needs the MIPS toolchain or the emulator: `rom`, `smoke` and `cross`
are not prerequisites of `test`, so `make test` passes on a machine with neither
installed.

## Gate targets

| command | what it actually runs |
| --- | --- |
| `make lint` | alias of `make lint-python` |
| `make lint-python` | `python3 -m ruff check src tools tests` with the config in [pyproject.toml](../pyproject.toml) |
| `make typecheck` | `python3 -m compileall -q src tools tests conftest.py`, then `python3 -m ruff check --select ANN src tools` — that every Python file compiles and the `src/` and `tools/` APIs carry annotations. It is the static gate available offline on this machine: no mypy, pyright or pytype is installed and installing one is not allowed here. A real type checker replaces this target when one becomes available; the other gates do not change |
| `make vectors` | `python3 tools/generate_vectors.py` — regenerates `tests/vectors/` |
| `make vectors-check` | `python3 tools/generate_vectors.py --check` — regenerates into a scratch copy and fails on any drift from the committed vectors |
| `make test` | `make lint`, then `make vectors-check`, then `python3 -m pytest -q tests`, then `make test-c` — the whole host-side gate, serialized even under `make -j` (the Makefile's `.NOTPARALLEL`) |
| `make test-c` | compiles every `src/sky/` unit plus `tests/c/main.c` with the library's own flags (`-std=c99 -Wall -Wextra -Werror -O2`), links them into `build/c/sky_harness` with `-lm` and runs it: every committed vector at Beacon and at both cross-check sites, inside the bands `tests/vectors/sky_vectors.h` publishes; then compiles `src/render/starfield.c` with the `src/sky/` units its link reaches — `coords.c`, `time.c`, `observer.c`, `sun.c`, `moon.c`, `planets.c` — plus `tests/c/render_main.c`, links them into `build/c/render_harness` and runs it. `make test-c CC=/path/to/cc` picks the compiler |
| `make cross` | writes the MIPS stub main into `build/mips_stub.c` — one volatile call per library area, so constant folding cannot empty it — compiles every `src/sky/` unit and that stub with `$(N64_INST)/bin/mips64-elf-gcc` (`-march=vr4300 -mtune=vr4300 -mabi=o64` on top of the library's own flags) into `build/mips/`, links `build/mips/mips_stub.elf` with the compiler driver, `-lm` and `-Wl,--no-undefined`, and fails if `mips64-elf-nm -u` still reports an undefined symbol. `make cross N64_INST=/path/to/libdragon`, `CROSS_CC=` or `CROSS_NM=` picks the toolchain |
| `make clean` | deletes `build/`, `rom/build/`, the staged `rom/filesystem/` binaries, every `*.z64`/`*.o`/`*.elf`/`*.dfs` the tree names and the Python caches; never touches `tests/vectors/` or `data/` |

`make test` is the one command that must pass before any change is done: its last
step is `make test-c`, the host C half of the gate, and the Python half is the
pytest run before it. `make test` and `make rom` together are the completion
commands of this repository — the first is the host gate every change must pass,
the second is the ROM build the console steps are done when they produce — and any
change under `rom/` or `src/render/` has a third: it must also pass `make smoke`.

Each gate guards its own prerequisites rather than passing vacuously:

- `make lint` and `make typecheck` first probe that `$(PYTHON)` can import ruff;
  a missing ruff stops the gate with an explanatory message. Point `PYTHON` at an
  interpreter that has it: `make lint PYTHON=/path/to/python`.
- `make test-c` first compiles a trivial C file with `$(CC)`, so a compiler that
  is missing, or a name that is not one, stops the gate with a message naming
  `$(CC)` instead of comparing nothing. Point it at a compiler with
  `make test-c CC=/path/to/cc`.
- `make vectors` and `make vectors-check` fail loudly if the generator is missing,
  because it is the only thing that writes `tests/vectors/`.
- `make cross` names the cross compiler and cross nm by their expected paths when
  either is missing. It is the console-side gate and the only host target that
  touches the MIPS toolchain: it proves the portable library compiles and links
  for the VR4300 with the CPU/ABI flags `n64.mk` uses, on its own, without
  `n64.mk`, libdragon or a ROM link script — `-ffast-math`, `-std=gnu17`,
  `-include ktls.h`, `-ldragon`, `-ldragonsys` and `-Tn64.ld` are deliberately
  absent, because the numbers the committed vectors were generated with depend on
  that. Nothing in `make test` depends on the toolchain, so the host gates still
  run without it.

## Console targets

| command | what it actually runs |
| --- | --- |
| `make rom` | `python3 tools/pack_catalog.py --out-dir rom/filesystem` and `python3 tools/pack_constellations.py --out-dir rom/filesystem` — stage the packed star catalog and the packed constellation lines into the directory `rom/Makefile` names as its DragonFS root — then builds the panel font with mkfont (below), then `make -C rom`, which compiles `rom/main.c` plus the `src/sky/` and `src/render/` units with the libdragon flags, links `rom/build/rom.elf`, packs `rom/build/rom.dfs` from `rom/filesystem/` with `mkdfs`, and assembles `rom/rom.z64` with `n64tool` |
| `make rom UTC_OFFSET=-8` | `make rom` with the session's default UTC offset set to `-8` hours instead of `rom/Makefile`'s own default `-5` (US Eastern standard time): the command-line variable travels down through `$(MAKE) -C rom` into `rom/Makefile`'s `CFLAGS` as `-DSKY_UTC_OFFSET_DEFAULT=-8`, and the `utc_offset.flags` stamp the console objects depend on forces the rebuild, so a `-8` build is never a relinked `-5` build. `make smoke UTC_OFFSET=-8` reaches the emulator gate the same way; the set-time screen overrides the session offset in RAM only, never this define (`tests/test_utc_offset_knob.py` gates the knob) |
| `make smoke` | `make rom`'s staging and build, then once per scene of `SMOKE_SCENES` (scenes 0 through 3): rebuild the ROM in that scene (`$(MAKE) -C rom SMOKE_SCENE=n`), boot `rom/rom.z64` with `ares --setting Audio/Driver=None` under one `Xvfb` (display `:99`, audio off) so `rom/main.c` logs its stages to `build/ares_stdout.log`, poll for the ares window (bounded by `SMOKE_WINDOW_TIMEOUT_SECONDS`), read the emulator's own log through the RDP guard, wait the fixed settle time `SMOKE_WAIT_SECONDS`, capture the screen with ImageMagick's `import`, derive the render-surface rectangle at runtime from `xwininfo` (the largest unnamed child, so the menu/status chrome is excluded), point-scale it to `build/smoke_scene<n>.png` at `320x240` (`build/smoke.png` stays an alias for scene 0's capture), run `python3 tools/check_screenshot.py --image build/smoke_scene<n>.png --scene <n>`, then compare the capture against the scene's committed reference `tests/references/scene<n>.png` with `compare -metric AE -fuzz $(SMOKE_DIFF_FUZZ)%` and judge the differing-pixel count against the `SMOKE_MAX_DIFF_PIXELS` ceiling, keeping the diff image `build/smoke_scene<n>_diff.png` only when the scene fails. Every scene gets a fresh `SMOKE_TIMEOUT_SECONDS` wall-clock ceiling and the steps that can block (`import`, the two `convert`s, the checker, the `compare`) each run under `timeout -k 5 <seconds left>`. `ares` and `Xvfb` are trapped and reaped on every exit path, and an INT or TERM reaps them and ends the run (130, 143) instead of carrying on with a dead emulator. Needs `ares`, `Xvfb`, ImageMagick (`import`, `convert` and `compare`), `xwininfo` and coreutils `timeout` on `PATH`; a missing one is named and the gate stops before anything starts. The RDP guard reads `build/ares_stdout.log`: if ares reported no RDP renderer (`No RDP rendering support`, `Vulkan init failed`, `Failed to create Vulkan instance`, `Found no Vulkan GPU`), the gate names the Vulkan driver ares needs and exits 2 instead of capturing a picture no emulator drew |

Exit codes: 0 on a pass; 2 for a missing tool, a window that never appeared, a
step that spent or was killed by its time bound, a missing reference file, or an
ares log reporting no RDP renderer — each an environment gap, not a ROM fault; 1
when the checker refuses a captured picture or a scene is over its reference
budget, after the run has evaluated the remaining scenes.

`make smoke` is the gate any change under `rom/` or `src/render/` must pass, over
and above `make test` (AGENTS.md's ares bullet). It is deliberately separate from
`make test`: `smoke` is not a prerequisite of `test`, and `make test` does not
boot the emulator at all (docs/specs/N64P-18-prd.yaml's Decision: `make test` must
not grow a new emulator boot), so the host gates stay runnable where an emulator
cannot run while the screen is still checked where one can. The per-scene
tolerance calibration lives in [MEASUREMENTS.md](MEASUREMENTS.md); the references
under `tests/references/` are regenerated only deliberately, with the reason
recorded in [DECISIONS.md](DECISIONS.md) — the gate never writes them.

The targets that need the N64 toolchain (`N64_INST`) are `make rom`, `make cross`
and `make smoke`: `make smoke` stages the panel font with `$(N64_INST)/bin/mkfont`
just as `make rom` does, and both reach `rom/Makefile` — the only Makefile in the
repository that includes `n64.mk`. That is where the console compile flags and the
ROM link inputs (`-ldragon`, `-ldragonsys`, `-Tn64.ld`) apply; none of them
appears in a host recipe in the root `Makefile`. The catalog, the constellation
lines and the panel font are staged by the root target and never produced by
`rom/`, which stops with a message naming `rom/filesystem/stars.bin`,
`rom/filesystem/constellations.bin` or `rom/filesystem/DejaVuSansMono.font64` if
one is missing. Before `mkdfs` packs the image, `rom/Makefile` also runs
`python3 ../tools/pack_constellations.py --check --out-dir filesystem` from its
own directory, so a staged `constellations.bin` that is present but no longer
matches the committed GeoJSON fails the build with the packer's `DRIFT` line
instead of being packed into the ROM. `make clean` removes the staged binaries and
every ROM output, and no ROM output is committed.

### Panel font build

The panel font is build output, not a committed file: the root `rom` target (and
`smoke`'s staging) builds `rom/filesystem/DejaVuSansMono.font64` by running
`$(N64_MKFONT)` — `$(N64_INST)/bin/mkfont` — with the arguments the Makefile
records:

```
$(N64_MKFONT) --charset data/fonts/panel-charset.txt -s 16 --outline 1 --compress 0 -o rom/filesystem data/fonts/DejaVuSansMono.ttf
```

The committed inputs are `data/fonts/DejaVuSansMono.ttf` and
`data/fonts/panel-charset.txt`; the charset names the glyphs the ROM prints, and
limiting the glyph set is what keeps the font texture small — a whole-font build
would grow text cost. A missing input is named by the font probe before mkfont
runs, so the step fails rather than staging a partial font. The output lands in
`rom/filesystem/`, `rom/Makefile`'s `N64_MKDFS_ROOT`, which is gitignored build
output that `make clean` removes. Decision (docs/specs/N64P-19-prd.yaml):
docs/specs/N64P-11-prd.yaml asked that font facts be written into README.md; this
ticket documents the font and the mkfont target here instead, a deliberate
departure from that earlier request.

## Data formats

The two packed binaries `make rom` stages into `rom/filesystem/` and the ROM reads at
startup. The constellations section's counts are not hand-written:
`tests/test_constellation_pack.py` derives them from the committed GeoJSON, so the
documented numbers and the packed blob cannot drift apart silently.

### stars.bin format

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
  colours every drawn star with. The mapping's derivation is documented in
  `src/render/starfield.h` beside the entry point.
- **Every number is float32:** a catalog value that is not a finite float32 is a hard
  pack failure naming its HR, so no NaN position reaches the console.

`python3 tools/pack_catalog.py --check --out-dir DIR` regenerates the blob in memory and
fails on any byte of drift against the file already there, which is what `make rom`
depends on: the same catalog always gives the same bytes.

### constellations.bin format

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

## Running one test file

The suite is plain pytest over the repository, so a single file (or a single test
within it) is a normal pytest invocation from the repository root:

```sh
python3 -m pytest -q tests/test_sun.py
python3 -m pytest -q tests/test_oracle_planets.py -k every_body
python3 -m pytest -q tests/test_twilight.py::test_boundaries_are_ordered_and_inside_the_utc_day
```

`conftest.py` at the repository root puts `src/` and `tests/` on `sys.path` and
holds the session fixtures (`catalog`, `beacon`, `oracle`) that load the BSC5
catalog, the Beacon observer and the DE421 kernel once per session instead of once
per test, so no `pythonpath` ini option or install step is needed.

The console side runs through the same runner: each C unit has a pytest file that
compiles it with the library's own flags, links it with its harness under
`tests/c/` and runs that harness against the committed vectors —
`tests/test_sky_time.py` (`src/sky/time.c` via `tests/c/time_main.c`),
`tests/test_sky_coords.py` (`coords.c` and `observer.c` via
`tests/c/coords_main.c`), `tests/test_sky_sun_c.py` (`sun.c`),
`tests/test_sky_twilight_c.py` (`twilight.c`), `tests/test_sky_moon_c.py`
(`moon.c`), `tests/test_sky_planets_c.py` (`planets.c`),
`tests/test_sky_harness_c.py` (the whole-library sky harness `make test-c` also
runs, which prints its worst-error table to `build/worst_errors.txt` on a pass and
on a failure alike) and `tests/test_render_starfield_c.py`
(`src/render/starfield.c` via `tests/c/starfield_main.c`; it re-derives every
printed position and size from its own double-precision oracle, because
`tests/vectors/` describes the sky, not the screen). No emulator is needed for
those gates, so `make test` covers the C port too. Beyond the unit level,
`tests/test_catalog_render_pipeline.py` runs the whole catalog-to-screen pipeline
on the bytes `tools/pack_catalog.py` writes, and `tests/test_constellation_clip.py`
runs the packed stick figures through the segment clip against a reference
recomputed from the committed GeoJSON; both run under `make test` or on their own
with the same pytest invocation.

## Vectors

`tools/generate_vectors.py` is the only thing that writes `tests/vectors/`, so
both vector targets fail loudly if it is missing rather than passing with nothing
checked. `tests/` and the C side read those committed files instead of importing
Skyfield: the vectors are the contract between the Python model and the console
code. `python3 tools/generate_vectors.py --out-dir DIR` writes a regeneration
somewhere else, so a check can byte-compare without touching the committed files.
`tests/test_vectors.py` is the schema half of that contract: it regenerates into a
scratch directory and byte-compares, and pins the record counts, the value ranges,
the float32 form, the mandatory instant and the named stars the vectors carry.
`tests/vectors/sky_vectors.h` is generated next to the JSONs by the same run and
carries the same contract in C: the instants as UTC calendar components plus their
committed Julian dates, the star inputs, the planet names, the observer block, one
array per committed output field, and a `{field, value}` band per tolerance map,
so the C port reads its margins from the same file that names the numbers.
`tests/vectors/site_crosscheck.json` is the same model at the two polar sites
`tests/test_twilight.py` uses, borrowing the Beacon bands through
`tolerances_from` rather than adding any of its own, and the header mirrors it
with a `SkySite` table and one `SKY_SITE_XCHECK_<SITE>_<FIELD>` array per
committed field. The generator refuses to write a record set with a field that has
no band and no categorical entry.