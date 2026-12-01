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
| `make test-c` | compiles every `src/sky/` unit plus `tests/c/main.c` with the library's own flags (`-std=c99 -Wall -Wextra -Werror -O2`), links them into `build/c/sky_harness` and runs it: every committed vector at Beacon and at both cross-check sites, inside the bands the generated header publishes. `make test-c CC=/path/to/cc` picks the compiler |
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
its command.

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
| `tools/generate_vectors.py` | writes `tests/vectors/`: byte-deterministic, host-independent, model called exactly the way the C port will call it |
| `tests/` | the pytest suite; `tests/oracle.py` is the Skyfield + DE421 oracle handle that every oracle test goes through |
| `tests/vectors/` | the committed float32 vector contract (`instants.json`, `model_outputs.json`, `site_crosscheck.json` for the 78 N / 78 S cross-check) plus the generated C header `sky_vectors.h` the C port diffs against |
| `tests/c/` | the host C harnesses: `main.c` (the whole `src/sky/` path at once, which `make test-c` builds and runs) plus one per-unit harness the pytest gates compile and run — `time_main.c`, `coords_main.c`, `sun_main.c`, `twilight_main.c`, `moon_main.c`, `planets_main.c` |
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
