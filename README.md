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
sidereal time and twilight are in and measured against Skyfield 1.49 with JPL DE421;
the C port (step 2) reads the committed float32 vectors in `tests/vectors/`.

## Commands

Every target is offline: nothing here runs `pip install`, an ephemeris download or
any other fetch. Inputs are either committed in the repo (`src/`, `tools/`,
`tests/`, `data/`) or produced by another target in the same `Makefile`.
Run them from the repository root; there is no install step.

### Gate targets

| command | what it actually runs |
| --- | --- |
| `make test` | `make lint`, then `make vectors-check`, then `python3 -m pytest -q tests` — the whole host-side gate, serialized even under `make -j` |
| `make lint` | alias of `make lint-python`: `python3 -m ruff check src tools tests` with the config in [pyproject.toml](pyproject.toml) |
| `make typecheck` | `python3 -m compileall -q src tools tests conftest.py`, then `python3 -m ruff check --select ANN src tools` |
| `make vectors` | `python3 tools/generate_vectors.py` — regenerates `tests/vectors/` |
| `make vectors-check` | `python3 tools/generate_vectors.py --check` — fails on any drift from the committed vectors |
| `make clean` | deletes `build/`, ROM outputs and the Python caches; never touches `tests/vectors/` or `data/` |

`make test` is the one command that must pass before any change is done. The
console (C) side appends a `test-c` target to `test` later rather than
restructuring these names.

Ruff is invoked as a Python module (`python3 -m ruff`) because no ruff console
script is guaranteed to be on PATH, and `make lint` / `make typecheck` stop with an
explanatory message if `$(PYTHON)` cannot import ruff rather than reporting a
vacuous pass. Point `PYTHON` at an interpreter that has it to change that:
`make lint PYTHON=/path/to/python`.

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
```

`conftest.py` at the repository root puts `src/` and `tests/` on `sys.path` and
holds the session fixtures (`catalog`, `beacon`, `oracle`) that load the BSC5
catalog, the Beacon observer and the DE421 kernel once per session instead of once
per test, so no `pythonpath` ini option or install step is needed.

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
fill).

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
| `tools/generate_vectors.py` | writes `tests/vectors/`: byte-deterministic, host-independent, model called exactly the way the C port will call it |
| `tests/` | the pytest suite; `tests/oracle.py` is the Skyfield + DE421 oracle handle that every oracle test goes through |
| `tests/vectors/` | the committed float32 vector contract (`instants.json`, `model_outputs.json`) the C port diffs against |
| `data/` | `de421.bsp` (JPL DE421, 1900–2050), `bsc5.dat.gz` and its format description `bsc5-readme.txt`; see `data/README.md` |
| `docs/` | `docs/PLAN.md` (plan, features, build order) and `docs/ACCURACY.md` (budgets and measured worst errors) |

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
