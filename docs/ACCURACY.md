# Accuracy budgets

Every number the sky model produces has a budget: how far it may sit from the
Skyfield reference before a test calls it a bug.  The budgets below are the ones
the tests assert, and the **measured** column is what the tests actually measured
with Skyfield 1.49 over the committed `data/de421.bsp` — never a figure quoted from
memory.

`tests/test_oracle_stars.py::test_recorded_worst_errors_within_tolerance`,
`tests/test_oracle_sun_moon.py::test_recorded_worst_errors_within_tolerance`,
`tests/test_oracle_sun_moon.py::test_recorded_moon_worst_errors_within_tolerance` and
`tests/test_oracle_planets.py::test_recorded_worst_errors_match_this_run` re-run the
measurements and fail if a row here goes stale, if a measured worst passes its own
tolerance, or if a tolerance written here stops matching the constant in the test file.
`tests/test_accuracy_doc.py` checks the shape of the whole file: that the table below
has its five columns, that no measured-worst cell is blank or guessed, that every
quantity the ticket names has a row, that each row's measured worst is inside its own
tolerance, that each row agrees with the detailed section row it summarises, and that
the ignored effects, the porting contract and the formula sources are all recorded.
Rows whose key is in backticks in a section table are the machine-checked ones.

## Tolerance table (every quantity, every measured worst)

One row per quantity the app draws, per planet, and per time-scale decision.  The
**tolerance** column is the constant the test asserts, the **measured worst** column is
what that test measured over the samples named in the notes and in the section below,
and the **oracle** column names the Skyfield (or DE421) answer it was compared with.
`tests/test_accuracy_doc.py::test_table_rows_match_the_detailed_section_rows` ties each
row to the backticked key of the section row it comes from, so a number cannot live in
one table and not the other.

| quantity | tolerance | measured worst | oracle | notes |
| --- | --- | --- | --- | --- |
| Local sidereal time, same UT1 instant (lst-same-ut1-instant) | 1.0e-03 s (`TOL_LST_SAME_UT1_SECONDS`) | 2.233e-05 s | Skyfield GMST at the same UT1 Julian date | the earth-rotation polynomial plus Circular 179 alone: 0.0003° of sky |
| Local sidereal time, DUT1 attributed (lst-after-dut1-attribution) | 1.0 s (`TOL_LST_SECONDS`) | 0.928 s | Skyfield GAST − GMST at the same UT1 | the equation of the equinoxes the model skips: 0.0039° of sky, a tenth of the Moon's disc |
| Local sidereal time, UTC fed as UT1 (lst-utc-fed-as-ut1) | 15.0 s (`TOL_LST_UTC_SECONDS`) | 13.086 s | Skyfield LST at the true UT1 (IERS `DUT1`) | the `DUT1 = 0.0` policy, not the maths: 15 s is the size of the unmodelled `UT1 - UTC`, not a loosened polynomial; worst at 1950-01-01, where UTC had no leap seconds yet |
| Star RA/Dec, precessed (stars-precessed-radec) | 0.05 deg (`TOL_STARS_DEG`) | 0.010025 deg | Skyfield `radec(epoch='date')`, catalog proper motion zeroed | 20 BSC5 stars × 10 instants 1950–2049; the residual is aberration plus nutation |
| Star altitude, above 10° (stars-altitude-above-10-deg) | 0.05 deg (`TOL_STARS_DEG`) | 0.006684 deg | Skyfield unrefracted `altaz()` | the pairs the app actually draws; the same bound holds on the pairs deeper than −10° (worst 0.017248 deg) |
| Star azimuth, above 10° (stars-azimuth-above-10-deg) | 0.05 deg (`TOL_STARS_DEG`) | 0.020211 deg | Skyfield unrefracted `altaz()` | azimuth reads the place gap divided by `cos(altitude)`, so it is the largest of the three |
| Star altitude and azimuth, −10° to +10° (stars-near-horizon-band) | 0.05 deg (`TOL_STARS_DEG`) | 0.006283 deg | Skyfield unrefracted `altaz()` | the band where a body rises or sets and where omitted refraction lives |
| Star place as fed, above 10° (stars-as-fed-above-10-deg) | 0.15 deg (`TOL_STARS_AS_FED_DEG`) | 0.120975 deg | Skyfield asked at the UTC datetime instead | the `DUT1 = 0.0` policy on a circumpolar star near culmination |
| Star place as fed, −10° to +10° (stars-as-fed-near-horizon-band) | 0.15 deg (`TOL_STARS_AS_FED_DEG`) | 0.047010 deg | Skyfield asked at the UTC datetime instead | same policy at the horizon, worst at 1950-01-01 |
| Star proper motion, not propagated (stars-real-proper-motion-residual) | 0.10 deg (`TOL_STARS_PROPER_MOTION_DEG`) | 0.059897 deg | Skyfield star with real `pmRA`/`pmDE` | 4.1″/yr star 50 yr off J2000: a feature the model does not have |
| Sun apparent RA/Dec (sun-radec-vs-oracle) | 0.05 deg (`TOL_SUN_DEG`) | 0.007715 deg | Skyfield geocentric apparent place of date, DE421 | 89 instants 1950–2049; 27.8 arcsec, a fifth of the ticket's budget |
| Sun geocentric RA/Dec (sun-geocentric-radec-vs-oracle) | 0.05 deg (`TOL_SUN_DEG`) | 0.007578 deg | Skyfield astrometric geocentric place of date | no parallax on either side; the 8.89 arcsec it adds at Beacon is the Sun's horizontal parallax |
| Sun altitude, oracle samples (sun-altitude-vs-oracle) | 0.05 deg (`TOL_SUN_DEG`) | 0.008293 deg | Skyfield unrefracted topocentric `altaz()` | 29.9 arcsec at 1975-01-15 03:00 UTC, pre-dawn and low |
| Sun azimuth, oracle samples (sun-azimuth-vs-oracle) | 0.05 deg (`TOL_SUN_DEG`) | 0.012681 deg | Skyfield unrefracted topocentric `altaz()` | 45.7 arcsec with the Sun 8° up: the same altitude error over `cos(altitude)` |
| Sun altitude, twilight samples (twilight-sun-altitude) | 0.03 deg (`TOL_ALT_DEG`) | 0.009122 deg | Skyfield unrefracted topocentric `altaz()` | 156 instants: 32.8 arcsec, of which 8.8 arcsec is the Sun's parallax |
| Sun distance from the Earth | 2.0e-4 AU (`TOL_SUN_DISTANCE_AU`) | 7.9e-5 AU | DE421 Earth–Sun distance | 12,000 km: the planetary perturbation a two-body ellipse cannot have |
| Sun apparent ecliptic longitude | 0.02 deg (`TOL_SUN_PLACE_DEG`) | 0.007444 deg | Skyfield `ecliptic_latlon(epoch='date')` | 26.8 arcsec; Skyfield's solar latitude 1.04 arcsec against the model's exact 0.0 |
| Sunrise and sunset instants (sun-sunrise-sunset-seconds) | 120 s (`TOL_SUNRISE_SECONDS`) | 3.886 s | `almanac.sunrise_sunset` at 28 crossings on 14 days | altitude residual over the model's own altitude rate; no horizon search in the measurement. 120 s is room for a *published* almanac's rounding, not for this model, which uses a thirtieth of it |
| Sunrise and sunset as fed (sun-sunrise-sunset-as-fed-seconds) | 120 s (`TOL_SUNRISE_AS_FED_SECONDS`) | 15.482 s | the same events, model fed a UTC instant | 13.237 s of that is Skyfield's own 1950 UT1 − UTC |
| Sunrise and sunset from `twilight_boundaries` (twilight-sunrise-sunset-seconds) | 120 s (`TOL_SUNRISE_SECONDS`) | 2.919 s | `almanac.sunrise_sunset` over three Beacon days | both sides cross the same −0.8333° |
| Twilight boundary instants (twilight-boundary-instants) | 15 s (`TOL_BOUNDARY_SECONDS`) | 2.603 s | `find_discrete` on `dark_twilight_day()` | 25 arcsec of altitude error over 0.165°–0.182° per minute |
| Twilight class (twilight-class-agreement) | 0.05 deg of margin (`TOL_CLASS_MARGIN_DEG`) | 0 disagreements | Skyfield `dark_twilight_day()` | 168 hourly samples, each at least 0.05 deg from a limit |
| Twilight class flip at a limit (sun-twilight-edge-flip) | 0.05 deg (`TOL_SUN_DEG`) | 0.004163 deg | the same, at 1–15 s either side of 56 crossings | 44 disagreements over 448 edge samples, all inside the band; recorded, not failed |
| Moon geocentric RA/Dec (moon-radec-vs-oracle) | 0.3 deg (`TOL_MOON_DEG`) | 0.052953 deg | Skyfield geocentric apparent place of date | 94 instants incl. Skyfield's five principal phases; three fifths of the budget is the Moon's own disc |
| Moon altitude in the model's frame (moon-altitude-vs-oracle) | 0.3 deg (`TOL_MOON_DEG`) | 0.045273 deg | the same place through the model's own sidereal time and `altaz_from_equatorial` | the frame the C port has to reproduce; no parallax on either side |
| Moon azimuth in the model's frame (moon-azimuth-vs-oracle) | 0.3 deg (`TOL_MOON_DEG`) | 0.065226 deg | as above | 47 of the 94 instants have the Moon below Beacon's horizon |
| Moon geocentric RA/Dec, dense sweep (moon-geocentric-radec) | 0.10 deg (`TOL_MOON_PLACE_DEG`) | 0.0574 deg | Skyfield geocentric astrometric place of date | 1950–2050 at 0.5-day steps; 0.0446 deg over the 48 sampled instants |
| Moon geocentric distance (moon-distance) | 1000 km (`TOL_MOON_DISTANCE_KM`) | 586 km | DE421 geocentric distance | 0.15 %; 510 km over the 48 sampled instants |
| Illuminated fraction (moon-illuminated-vs-oracle) | 0.005 (`TOL_MOON_ILLUMINATED`) | 0.002132 | `almanac.fraction_illuminated` | 94 instants + 5,702 hourly instants of eight lunations 1950–2049 |
| Illuminated fraction, one lunation (moon-illuminated) | 0.01 (`TOL_ILLUMINATED`) | 0.00189 | `almanac.fraction_illuminated` | 713 hourly instants of the 2026-11 lunation |
| Phase angle, convention pinned (moon-phase-angle-vs-oracle) | 5.5 deg (`TOL_MOON_PHASE_ANGLE_DEG`) | 4.943193 deg | `almanac.phase_angle`, compared as magnitudes | the whole gap is the 4.94° lunar latitude a longitude difference ignores; Skyfield's zero point is the supplement |
| Phase angle vs observed separation (moon-phase-vs-separation) | 3.5 deg (`TOL_PHASE_VS_SEPARATION_DEG`) | 3.352 deg | observed Sun–Moon separation | a definitional difference, not a fit error |
| Mean lunar age (moon-age) | 1.0 d (`TOL_AGE_DAYS`) | 0.769 d | elapsed time since Skyfield's own new moon | a mean-age formula cannot carry the real 11.8–14.5 deg/day elongation rate |
| Lunar horizontal parallax, omitted (moon-topocentric-parallax-gap) | 1.1 deg (`TOL_MOON_TOPOCENTRIC_DEG`) | 0.999952 deg | Skyfield **topocentric** `altaz()` at Beacon | a bound on an omitted term, not a budget: 0.684023 deg above 45° of altitude, 0.065441 deg of azimuth |
| Mercury RA/Dec | 0.5 deg (`TOL_PLANET_DEG`) | 0.015335 deg | Skyfield apparent place of date | 12 instants over 1950–2049; worst horizon place 0.014590 deg altitude, 0.012232 deg azimuth |
| Venus RA/Dec | 0.5 deg (`TOL_PLANET_DEG`) | 0.019547 deg | Skyfield apparent place of date | worst horizon place 0.010941 deg altitude, 0.019189 deg azimuth |
| Mars RA/Dec | 0.5 deg (`TOL_PLANET_DEG`) | 0.023083 deg | Skyfield apparent place of date | worst horizon place 0.018849 deg altitude, 0.020035 deg azimuth |
| Jupiter RA/Dec | 0.5 deg (`TOL_PLANET_DEG`) | 0.084840 deg | Skyfield apparent place of date | barycentric row; worst horizon place 0.146344 deg azimuth |
| Saturn RA/Dec | 0.5 deg (`TOL_PLANET_DEG`) | 0.114007 deg | Skyfield apparent place of date | barycentric row; worst horizon place 0.187509 deg azimuth |
| Uranus RA/Dec | 0.5 deg (`TOL_PLANET_DEG`) | 0.051601 deg | Skyfield apparent place of date | barycentric row; worst horizon place 0.096154 deg azimuth |
| Neptune RA/Dec | 0.5 deg (`TOL_PLANET_DEG`) | 0.174481 deg | Skyfield apparent place of date | barycentric row; worst horizon place 0.104192 deg altitude, 0.149352 deg azimuth |
| Pluto RA/Dec | 0.5 deg (`TOL_PLANET_DEG`) | 0.183126 deg | Skyfield apparent place of date | barycentric row; worst horizon place 0.207307 deg azimuth; the worst of the eight |
| Planet horizon place, all bodies | 0.5 deg (`TOL_PLANET_ALT_AZ_DEG`) | 0.207307 deg | Skyfield unrefracted `altaz()`, samples at least 10° up | azimuth; worst altitude 0.104192 deg (Neptune) |
| Planet place against the geometric table | 0.30 deg (`TOL_PLANET_GEOMETRIC_DEG`) | 0.180299 deg | Skyfield with aberration switched off | the Keplerian table alone: worst Neptune 0.178422 deg |
| Planet geocentric direction in the J2000 ecliptic (planet-geocentric-direction) | 0.25 deg (`TOL_VECTOR_PLACE_DEG`) | 0.1871 deg | DE421 Earth-to-body vector, every 15 days over the fitted window | Pluto 0.1871, Neptune 0.1821, Jupiter 0.1619, Saturn 0.1596 deg |
| Planet geocentric distance (planet-geocentric-distance) | 0.08 AU (`TOL_DISTANCE_AU`) | 0.0692 AU | DE421 distance on the same sweep | Pluto 0.0692, Neptune 0.0593, Uranus 0.0376, Saturn 0.0294 AU |
| Kepler eccentric anomaly, float32 Newton (planet-kepler-solve) | 1e-6 rad residual (`KEPLER_CONVERGENCE_RADIANS`), under 10 corrections | 9.9e-7 rad | the same solve in double precision | 1.7e-6 rad at Pluto `e = 0.2498` (`TOL_KEPLER_ANOMALY_RADIANS` = 2e-6 rad) |
| Light time the planets omit (planet-light-time-omitted) | 0.025 deg (`TOL_LIGHT_TIME_DEG`) | 0.0188 deg | DE421 body at `jd` against the body at `jd - light_time` | 67.8 arcsec, Mars at opposition; 0.010456 deg for Mercury at a 5.8 min delay |
| Annual aberration the planets omit (planet-aberration-omitted) | 22 arcsec (`TOL_ABERRATION_ARCSEC`) | 21.1 arcsec | the aberration step Skyfield applies in the same call | measured 19.8–21.1 arcsec over the sample |

## Local sidereal time (step 1, `skymodel.timeutils`)

| key | measured (s) | tolerance (s) | why |
| --- | --- | --- | --- |
| `lst-same-ut1-instant` | 2.233e-05 | 1.0e-03 | The IAU 2000 earth-rotation polynomial plus the Circular 179 precession-in-RA series against Skyfield's GMST, both given the *same* UT1 Julian date: the sky-model maths itself. |
| `lst-after-dut1-attribution` | 0.928 | 1.0 | The ticket's 1 s bound.  After the `DUT1 = 0.0` term is subtracted, what is left is the model's *mean* sidereal time against Skyfield's *apparent* one — the equation of the equinoxes, which the model does not compute and which reaches ±1 s of sidereal time on its own. |
| `lst-utc-fed-as-ut1` | 13.086 | 15.0 | The raw end-to-end number: the app hands `gmst_hours` a UTC Julian date because `DUT1 = 0.0` is this model's policy, and Skyfield answers at the true UT1.  Looser than 1 s entirely because of that policy, justified below. |

`TOL_LST_SECONDS` (1.0 s) is the bound the ticket asks for and it holds on the
sidereal error the model is responsible for.  The 15.0 s on the raw row is not a
loosened polynomial: it is the size of the UT1 - UTC this model declines to model.

### Where the raw gap comes from

Per instant (10 samples: the ticket's 2026-11-29T03:00Z reference, a Beacon night
hour on the same date, the 1950-01-01 and 2049-12-31 window endpoints, J2000.0,
1972-01-01, and Skyfield's four 2026 equinox and solstice instants):

| instant | model LST (h) | Skyfield LST (h) | gap (s) | Skyfield DUT1 (s) | policy term (s) | attributed = gap + policy (s) |
| --- | --- | --- | --- | --- | --- | --- |
| 2026-11-29T03:00Z | 2.603178 | 2.603355 | -0.636 | +0.0816 | +0.0819 | -0.555 |
| 2026-11-29T21:30Z | 21.153830 | 21.154007 | -0.639 | +0.0816 | +0.0819 | -0.557 |
| 1950-01-01T00:00Z | 1.740295 | 1.743930 | -13.086 | +13.2520 | +13.2883 | +0.202 |
| 2049-12-31T23:59:59Z | 1.791349 | 1.790915 | +1.560 | -2.4814 | -2.4882 | -0.928 |
| 2000-01-01T12:00Z | 13.765955 | 13.765817 | +0.496 | +0.3550 | +0.3560 | +0.852 |
| 1972-01-01T00:00Z | 1.718729 | 1.718982 | -0.910 | +0.0395 | +0.0396 | -0.870 |
| 2026-03-20T14:45:57Z (vernal equinox) | 21.711055 | 21.711180 | -0.451 | +0.0701 | +0.0703 | -0.381 |
| 2026-06-21T08:24:30Z (summer solstice) | 21.447134 | 21.447288 | -0.552 | +0.0749 | +0.0751 | -0.477 |
| 2026-09-23T00:05:13Z (autumn equinox) | 19.279636 | 19.279810 | -0.626 | +0.0791 | +0.0793 | -0.547 |
| 2026-12-21T20:50:14Z (winter solstice) | 21.934902 | 21.935091 | -0.678 | +0.0824 | +0.0826 | -0.595 |

Signs: `gap = model - Skyfield`, `policy term = Skyfield DUT1 x SIDEREAL_RATE` (what
feeding UTC to a UT1 function costs), `attributed = gap + policy`, so
`gap ≈ -(policy term) + attributed`.  The last column is the mean-vs-apparent
allowance, always under 1.0 s, and `test_lst_gap_is_the_dut1_term_plus_the_equation_of_the_equinoxes`
shows it is Skyfield's own equation of the equinoxes (`gast - gmst`) to within 1 ms —
nothing is left over for the earth-rotation series.

* **The policy term** is `dut1 * SIDEREAL_RATE` seconds of sidereal time
  (`skymodel.timeutils.dut1_sidereal_seconds`), with `dut1` taken from Skyfield's
  own `Time.dut1`.  It is what feeding a UTC Julian date to a UT1 function costs.
* **The 1950 endpoint is the worst case** (+13.25 s of DUT1) because UTC did not yet
  follow UT1 with leap seconds: Skyfield's bundled IERS table gives a large
  historical UT1 - UTC, not a model error.  Everything from 1972 on is inside a
  second of DUT1.
* **The 2049 endpoint** (-2.48 s) is Skyfield *extrapolating* its DUT1 table past
  its last leap-second prediction; the model deliberately makes no such prediction.
* **The mean-vs-apparent residual** (largest: 0.928 s at 2049-12-31) is the equation
  of the equinoxes, which the model skips because it works in mean sidereal time.
  0.93 s of sidereal time is 0.0039° of sky — about a tenth of the Moon's disc, and
  below what the N64 point sprite can show.
* **The polynomial itself is not in question**: given the same UT1 instant it agrees
  with Skyfield to 2.2e-05 s of sidereal time (0.0003° of sky), which is why the
  15 s row is charged to the time-scale policy and not chased into the series.

The app's clock granularity is 1 s (docs/PLAN.md: the N64 has no clock and the date
is typed in on a set-the-date screen), and one sidereal second moves the sky by
0.0042°.  A budget below one sidereal second is therefore finer than the input that
feeds it; only the raw `DUT1 = 0.0` row exceeds it, and only at instants no player
will pick.

## Star positions (step 1, `skymodel.coordinates`)

Twenty naked-eye BSC5 entries (`tests/test_oracle_stars.py`: `STAR_SAMPLE`, Vmag ≤ 4.43,
declinations from −60.8° to +56.0°, three that never rise over Beacon, one circumpolar
pair, three with proper motion above 2″/yr) at ten UTC instants across the model's
1950–2049 window (`STAR_INSTANTS`, including the ticket's 2026-11-29 03:00 UTC and both
window endpoints): 200 (star, instant) pairs.  Each is run through
`coordinates.precess` and `coordinates.altaz_from_equatorial` and compared with Skyfield's
`radec(epoch='date')` and its unrefracted `altaz()`, with the catalog proper motion zeroed
and Skyfield asked at the model's own instant.

| key | measured (deg) | tolerance (deg) | why |
| --- | --- | --- | --- |
| `stars-precessed-radec` | 0.010025 | 0.05 | Angle between `precess()` and Skyfield's of-date position (HR 6527 at 2010-06-21 22:00 UTC).  Almost all of it is Skyfield's aberration and nutation, which the model does not carry — see the decomposition below. |
| `stars-altitude-above-10-deg` | 0.006684 | 0.05 | Altitude error on the pairs above 10° (HR 1708 at 2049-12-31 23:59:59 UTC): the ticket's 0.05° bound, on the pairs the app actually draws. |
| `stars-azimuth-above-10-deg` | 0.020211 | 0.05 | Azimuth error on the same pairs (HR 7001 Vega at 1979-09-01 23:00 UTC), reduced to [0, 180]° so a wrap at north is not read as a large error. |
| `stars-near-horizon-band` | 0.006283 | 0.05 | Worse of altitude/azimuth on the pairs between −10° and +10° (HR 5340 Arcturus at 1990-05-01 21:00 UTC), recorded separately because azimuth is steepest at the horizon and because horizon refraction, which the model omits, lives here. |
| `stars-as-fed-above-10-deg` | 0.120975 | 0.15 | The same pairs with Skyfield answered at the **UTC** datetime instead: HR 1017 Mirfak at 1965-03-01 22:00 UTC, where 6.96 s of real UT1 − UTC moves a circumpolar star's azimuth by 0.12° because azimuth turns fastest near culmination (the model's own arithmetic, run at the true UT1 instant, moves it 0.109° of that 0.121°).  The `DUT1 = 0.0` policy, not the position model — the same story as `lst-utc-fed-as-ut1`. |
| `stars-as-fed-near-horizon-band` | 0.047010 | 0.15 | The near-horizon band of the same as-fed comparison (HR 7557 Altair at 1950-01-01 00:00 UTC, where DUT1 is +13.25 s). |
| `stars-real-proper-motion-residual` | 0.059897 | 0.10 | Skyfield's star with its real `pmRA`/`pmDE` against the model's precessed catalog position (HR 1325 at 1950-01-01 00:00 UTC, 4.1″/yr): the drift the model does not model at all, over the 50 years on one side of J2000. |

`TOL_STARS_DEG` (0.05° = 3.0′, about a fifth of the Moon's disc) is the bound the ticket
asks for, and it holds on the precessed position and on altitude and azimuth at every
sampled altitude — the pairs deeper than −10° are held to it too (worst 0.017248°, 75 of
the 200 pairs) but get no row because the app never draws a star below the horizon.  It is
asserted on the comparison where Skyfield is asked at the model's own instant, because that
is the only one that measures the sky maths; the two as-fed rows are the `DUT1 = 0.0`
policy's size, and the proper-motion row is a feature the model deliberately does not have.

### What the star comparison leaves out, and by how much

`tests/test_oracle_stars.py::test_refraction_and_nutation_are_excluded_from_the_model`
measures the omissions instead of quoting them:

| step | bound in the test | measured worst | note |
| --- | --- | --- | --- |
| `precess()` vs Skyfield's precession matrix (mean equator and equinox of date) | 1″ | 0.10″ | The model carries **precession only**: no nutation, no aberration, no refraction.  What is left is float32 round-off in the matrix and in the `atan2` back into RA/Dec. |
| Skyfield's aberration step | 22″ | 20.94″ | IAU 2006 constant of aberration 20.496″, plus the solar-deflection term. |
| model vs Skyfield's of-date position *before* aberration | 27″ | 16.63″ | Nutation: the equation of the equinoxes reaches 16.5″ of right ascension (1.1 s of sidereal time), nutation in the obliquity 9.2″.  docs/PLAN.md's "nutation < 1 s of sidereal time" is the smaller, hour-angle half. |
| horizon refraction, on both sides excluded | 0.30° guard | 0.006283° | Refraction lifts a body at the geometric horizon by ~34′ = 0.57°.  `oracle.skyfield_altaz` calls `altaz()` with no `temperature_C`/`pressure_mbar`, and `skymodel.coordinates` has no refraction term, so the near-horizon residual above stays two orders of magnitude below it. |

Those three close the 0.010025° radec row: by the triangle inequality the asserted residual
is at most the aberration step plus the nutation step, and the test asserts that per pair.
Proper motion is kept out of the asserted comparison for the same reason the sidereal tests
subtract DUT1: zeroing `pmRA`/`pmDE` is what makes the 0.05° row say something about
precession.

## Sun (step 1, `skymodel.sun`)

`sun.sun_apparent_position` is the truncated Meeus place of date — Mercury-to-Neptune
longitude terms, the low-order nutation series, the 8.3-minute light-time step and the
20.49″ aberration step, all in float32 — and `sun.sun_altitude` / `sun.sun_altaz` rotate
that place into Beacon's horizon frame with no refraction and no semidiameter.
`tests/test_oracle_sun_moon.py` compares it with Skyfield's DE421 Sun at 89 instants
spread over the 1950–2049 window (the 2026-11-29 03:00 reference instant, both window
endpoints, the J2000 epoch, 1972-01-01, Beacon's four 2026 season middays, and
03:00/12:00/21:00/06:00 UTC on Jan 15 / Apr 15 / Jul 15 / Oct 15 every fifth year), and
compares the day line against `almanac.sunrise_sunset` at 28 crossings on 14 days.

| key | measured | tolerance | why |
| --- | --- | --- | --- |
| `sun-radec-vs-oracle` | 0.007715 | 0.05 | Angle between `sun_apparent_position()` and Skyfield's light-time-corrected, aberrated geocentric place of date (`aberration=False` from `oracle.skyfield_radec`, which carries aberration in its own step) at 89 instants, 27.8″ at 2015-01-15 03:00 UTC.  A fifth of the ticket's 0.05° budget. |
| `sun-geocentric-radec-vs-oracle` | 0.007578 | 0.05 | The same angle with the model's place compared at the Earth's centre instead of at Beacon (2025-04-15 12:00 UTC): the truncated Meeus place, light time and aberration alone, with no parallax on either side.  The 8.89″ that the topocentric row adds to this one is exactly the Sun's horizontal parallax the model does not carry, and the test asserts that gap times four is inside the budget. |
| `sun-altitude-vs-oracle` | 0.008293 | 0.05 | `sun_altitude()` against Skyfield's **unrefracted** topocentric `altaz()` at the same 89 instants: 29.9″ at 1975-01-15 03:00 UTC, pre-dawn and low, where the 27.8″-class place error projects almost whole onto altitude. |
| `sun-azimuth-vs-oracle` | 0.012681 | 0.05 | Azimuth at the same instants, reduced to [0, 180]° so a wrap at north is not read as a large error: 45.7″ at the same 1975-01-15 03:00 UTC instant, the same altitude error divided by `cos(altitude)` with the Sun 8° above the horizon and turning 15°/hour in hour angle. |
| `sun-sunrise-sunset-seconds` | 3.886 | 120 | A crossing measured the robust way round: **Skyfield's** sunrise and sunset instants (`oracle.skyfield_sunrise_sunset` over 14 days from 1950 to 2049, both solstices, both equinoxes and 2026-11-29) are fed to `sun_altitude()`, and the altitude the model reports there is divided by the model's own central-difference altitude rate at that instant — the time by which the model's own crossing would sit from Skyfield's, with no horizon search of its own adding a second error.  Worst 3.886 s at the 1957-06-22 00:32:51.837Z sunset, where `sun_altitude()` is 36.6″ away from the −0.8333° the two sides share and the Sun is sinking at the shallowest rate in the sample, 226°/day; the guard is that no crossing in the sample is shallower than `MIN_ALTITUDE_RATE_DEG_PER_DAY` = 30°/day.  The 120 s the ticket names is room for a *published* almanac, whose tabulated times carry minute-level rounding and site conventions; nothing here needs it. |
| `sun-sunrise-sunset-as-fed-seconds` | 15.482 | 120 | The same crossings fed to the model the way the app feeds a clock: `timeutils.julian_date_from_utc()`, i.e. a UTC instant read as UT1 under the `DUT1 = 0.0` policy.  Worst 15.482 s at the 1950-01-15 21:50:23.767Z sunset, of which 13.237 s is Skyfield's own 1950 `UT1 - UTC` — the policy, not the Sun — and the test asserts the whole difference between the two rows is that DUT1 term to within 0.5 s at every crossing. |
| `sun-twilight-edge-flip` | 0.004163 | 0.05 | Distance from the limit crossed in the worst of the 44 edge-class disagreements below: 15.0″ at 2026-11-29 21:27:27.568Z, 15 s before Skyfield reaches the civil limit, where the model still says `day` and Skyfield says `civil`.  Inside `TOL_SUN_DEG`, which is what makes the disagreements an edge effect rather than a place failure. |

Twilight-class equality is categorical, so it is only *asserted* away from a threshold: at
the 168 hourly Beacon instants of seven days spread over 1950–2049, Skyfield's own
`dark_twilight_day()` and `twilight_class_at()` agree exactly (0 disagreements), and each
of those samples is first shown to sit at least `TWILIGHT_EDGE_BAND_DEG` = 0.05° from
every one of the four limits — the closest of them is 0.0756° away, seven times the
15.0″ flip above.  Seconds either side of each of the 56 Skyfield twilight crossings on
those same seven days, the classes do disagree: **44 disagreements over 448 edge samples**,
taken 1, 2, 5 and 15 s on either side of each crossing, every one of them inside the 0.05°
band around a limit (the furthest is 0.0469° from it).  That is recorded, not failed: a
class is a threshold, and a 0.01° place error has to flip it some of the time.

## Twilight (step 1, `skymodel.twilight`)

`twilight.sun_altitude` is the model's apparent Sun place (`skymodel.sun`, aberration and
light time included) rotated into the observer's horizon frame: unrefracted, with no
semidiameter, in float32.  `twilight.twilight_class` sorts that altitude into
night → astronomical → nautical → civil → day on the almanac's own four thresholds, and
`twilight.twilight_boundaries` scans a UTC day in one-minute steps and bisects each
transition 24 times.  The day limit is the almanac's −0.8333° convention (16′ of solar
semidiameter plus 34′ of average horizon refraction) kept as a *threshold*, which is how an
almanac tabulates sunrise without carrying an atmosphere; the model still applies no
refraction to any altitude, so this row and the star rows are consistent.

| key | measured | tolerance | why |
| --- | --- | --- | --- |
| `twilight-sun-altitude` | 0.009122° (32.8″) | 0.03° (`TOL_ALT_DEG`) | `sun_altitude()` against Skyfield's **unrefracted** topocentric `altaz()` at 156 instants at Beacon: the 24 hours of 2026-11-29, 2026-06-21 and 2026-03-20, plus 03:00/09:00/15:00/21:00 UTC on Jan 15, Apr 15, Jul 15 and Nov 15 every fifth year from 1950 to 2050 (worst at 2026-03-20 00:00 UTC).  Roughly 28″ of it is the truncated Meeus place (`sun-apparent-radec` above) and 8.8″ is the Sun's topocentric parallax, which an RA/Dec-to-horizon conversion cannot have because it treats every body as being at infinite distance. |
| `twilight-class-agreement` | 0 disagreements | 0.05° of margin (`TOL_CLASS_MARGIN_DEG`) | Skyfield's own `dark_twilight_day()` class at every one of the 72 hourly Beacon instants of those three days, against `twilight_class_at()`.  The samples are only admitted once each is shown to sit at least 0.123° from a limit — four times `TOL_ALT_DEG`, thirteen times the 32.8″ above — so this row tests the thresholds and the ladder order, not the size of the Sun-position error. |
| `twilight-boundary-instants` | 2.603 s | 15 s (`TOL_BOUNDARY_SECONDS`) | The eight crossings `twilight_boundaries(date(2026, 11, 29), BEACON)` finds, against `find_discrete` on Skyfield's `dark_twilight_day()` over the same UTC day (worst at the 21:27Z sunset; the four morning crossings land within 0.31 s).  Both sides threshold the same four altitudes, so a crossing is off by the model's altitude error there divided by the Sun's altitude rate: at the four evening crossings `sun_altitude()` sits 24.9″–25.5″ away from Skyfield's altitude while the Sun sinks 0.165°–0.182° per minute, which is 2.4–2.6 s, and at the four morning crossings it is only 0.4″–2.5″ away against the same rates, which is 0.1–0.3 s.  The sign flip across the meridian is the same position error projecting onto the altitude with the opposite geometry; the rest of the gap is the `DUT1 = 0.0` sidereal-time policy and the 0.5 ms bisection resolution.  Evaluated the other way round — `sun_altitude()` at Skyfield's eight crossing instants, which reads the error across the limit instead of along it — the model is 0.000950° (3.4″) to 0.007343° (26.4″) away from the limit being crossed, inside `TOL_ALT_DEG`. |
| `twilight-sunrise-sunset-seconds` | 2.919 s | 120 s (`TOL_SUNRISE_SECONDS`) | The CIVIL↔DAY boundaries of 2026-11-29, 2026-06-21 and 2026-03-20 at Beacon against Skyfield's `almanac.sunrise_sunset` events from `oracle.skyfield_sunrise_sunset()` (worst the 2026-03-20 23:08:09Z sunset, best the 2026-11-29 12:00:44Z sunrise).  Skyfield's sunrise and sunset cross the same −0.8333° of the apparent centre this module uses as `HORIZON_DEG`, so the two agree to the 25–26″ altitude gap divided by Beacon's 0.165°–0.182° per minute horizon rate — a few seconds.  The 120 s the ticket names is room for comparing against a *published* almanac, whose tabulated times carry minute-level rounding and site conventions; nothing in this model needs it. |

## Moon (step 1, `skymodel.moon`)

Geocentric truncated Meeus ch. 47 Moon with 34 merged table rows: 22 longitude terms,
12 latitude terms and 8 parallax terms, fit against Skyfield's DE421 geocentric Moon over
1950-01-01 through 2050-01-01.  The model does not apply topocentric parallax.

| key | measured | tolerance | why |
| --- | --- | --- | --- |
| `moon-geocentric-radec` | 0.0446 deg over 48 samples; 0.0574 deg over 1950-2050 at 0.5-day steps | 0.10 deg (`TOL_MOON_PLACE_DEG`) | `moon_geocentric_position()` against Skyfield's geocentric astrometric place of date.  The ticket budget is 0.3 deg; the tested tolerance is one third of it. |
| `moon-distance` | 510 km over 48 samples; 586 km over the dense sweep | 1000 km (`TOL_MOON_DISTANCE_KM`) | `moon_distance_km()` against DE421 geocentric distance.  Model band is 356,617-406,507 km against DE421's 356,452-406,709 km. |
| `moon-illuminated` | 0.00189 | 0.01 (`TOL_ILLUMINATED`) | `(1 - cos(phase)) / 2` against Skyfield's `fraction_illuminated` across one 2026 synodic month in hourly steps. |
| `moon-age` | 0.769 d | 1.0 d (`TOL_AGE_DAYS`) | Mean age from phase angle against elapsed time since Skyfield's own new moon.  A mean-age formula cannot carry the real 11.8-14.5 deg/day elongation rate. |
| `moon-phase-vs-separation` | 3.352 deg | 3.5 deg (`TOL_PHASE_VS_SEPARATION_DEG`) | Phase angle against observed Sun-Moon separation.  This is a definitional difference: phase angle is longitude difference and ignores lunar latitude. |
| `moon-topocentric-parallax-omitted` | 0.996 deg worst, 0.263 deg best | 0.95-1.1 deg | Geocentric model against Beacon topocentric Skyfield Moon.  This is the omitted horizontal parallax, not an error to close in the position model. |
| `moon-radec-vs-oracle` | 0.052953 | 0.3 | `tests/test_oracle_sun_moon.py`, `TOL_MOON_DEG`: `moon_geocentric_position()` against Skyfield's **geocentric apparent** place of date at 94 instants — the 89 Sun instants plus the five principal-phase instants Skyfield's `almanac.moon_phases` gives for the lunation holding 2026-11-29 (new 2026-11-09 07:02Z, first quarter 2026-11-17 11:47Z, full 2026-11-24 14:53Z, last quarter 2026-12-01 06:08Z, new 2026-12-09 00:51Z), so the Moon is sampled at every phase and not only where a Sun test happens to stand.  Worst 190.6″: the ticket's 0.3° is three fifths of the 0.5° the Moon's own disc spans, and this is a sixth of that budget. |
| `moon-altitude-vs-oracle` | 0.045273 | 0.3 | `TOL_MOON_DEG`: the model's Moon and Skyfield's geocentric place of date put through the **same** `gmst_hours`/`lst_hours` sidereal time and the same `altaz_from_equatorial` conversion at Beacon: 163.0″ worst.  This is the place gap in the horizon frame the app draws in, with no parallax on either side — the frame the C port will have to reproduce. |
| `moon-azimuth-vs-oracle` | 0.065226 | 0.3 | `TOL_MOON_DEG`: azimuth of those two places, reduced to [0, 180]° so a wrap at north is not read as a large error: 234.8″ worst, larger than the altitude gap for the usual reason — azimuth reads the place gap divided by `cos(altitude)`, and 47 of the 94 instants have the Moon below Beacon's horizon. |
| `moon-illuminated-vs-oracle` | 0.002132 | 0.005 | `TOL_MOON_ILLUMINATED`: `illuminated_fraction()` against `almanac.fraction_illuminated` over the 94 instants above plus 5,702 hourly instants walking one lunation from each decade of 1950-2049: worst 1979-01-25 05:35Z, the model 0.1313 against Skyfield's 0.1335.  At Skyfield's four principal instants of the 2026-11 lunation the model answers 0.000000, 0.499983, 1.000000 and 0.499895 where Skyfield answers 0.001860, 0.501294, 0.998138 and 0.501331 — Skyfield is the one that cannot answer exactly 0 or 1 at conjunction and opposition, because its phase angle is a three-dimensional separation that the Moon's 4.94° of latitude keeps off 0° and 180°. |
| `moon-phase-angle-vs-oracle` | 4.943193 | 5.5 | `TOL_MOON_PHASE_ANGLE_DEG`: the definitional gap `moon-phase-vs-separation` above measures, recorded against the oracle now and with its **convention** pinned down.  `moon_phase_angle_degrees()` is the Sun-Moon **longitude** difference: 0° at new, 90° at first quarter, 180° at full, 270° at last, once round the circle per lunation.  Skyfield's `phase_angle` is the angle at the Moon between the Sun and the geocentre: 180° at new, 90° at **either** quarter, 0° at full — the supplement, and folded.  Compared as magnitudes (`min(E, 360-E)` against `180 - phase_angle`) the whole 4.94° is the lunar latitude the longitude definition ignores, the largest |latitude| in the 5,796 samples being 5.293936°, and the bound is that band rather than a fit.  The direction is asserted separately, at Skyfield's own principal instants, so the C port cannot quietly adopt Skyfield's opposite zero point. |
| `moon-topocentric-parallax-gap` | 0.999952 | 1.1 | `TOL_MOON_TOPOCENTRIC_DEG`, a bound on an omitted term rather than a budget: the model's Moon altitude against Skyfield's **topocentric** `altaz()` at the 94 instants: 3599.8″ worst at JD 2435304.375, where Skyfield's Moon stands 2.34° below Beacon's horizon.  The gap is the parallax and nothing else — Skyfield's own geocentre-to-Beacon direction shift there is 1.001625° while `moon_parallax_degrees()` answers 1.004262°, and at every one of the 94 instants the model's own parallax is the larger of the two.  The test asserts that pair by pair, along with two identities: the model's geocentric and topocentric direction gaps differ by no more than that shift, and the topocentric altitude gap is no more than the geocentric direction gap plus it (an altitude being a component of a direction, which is why the altitude gap is chained through an angle rather than through another altitude).  Azimuth is not chained — near the horizon it reads a separation divided by `cos(altitude)` — and is held to the 1.1° instead, measuring 0.065441°.  Both identities and the altitude row also run against a second reading of the topocentric Moon, Skyfield's topocentric place of date put through the model's own `gmst_hours`/`altaz_from_equatorial` (0.997073° and 0.067207° worst); the two readings sit 0.003442° of altitude and 0.010923° of azimuth apart, which is the frame difference between the model's Circular 179 sidereal time and Skyfield's apparent place of date and is asserted under `TOL_MOON_FRAME_DEG` = 0.02° so it cannot hide inside an identity.  Above 45° of altitude the same comparison measures 0.684023° worst over 13 samples.  Same quantity as `moon-topocentric-parallax-omitted` above, on this file's instants; a bound rather than a budget, because the model reports the geocentre. |

Phase **names** are checked categorically, not as a number: over the lunation holding
2026-11-29, walked hour by hour with 3 days of padding past each of its new moons so that no
name is measured from a cut, all eight names of `skymodel.moon.PHASE_NAMES` appear in that
order with exactly one sector advanced at each of the ten crossings the walk finds, and each
name lasts 3.25–4.125 d against the 3.69 d of `SYNODIC_MONTH_DAYS / 8` — 0.88–1.12 of it,
inside `PHASE_NAME_BAND` = 0.75–1.35, which is the 45° sector divided by the real
11.8–14.5°/day elongation rate.  At all four of Skyfield's principal instants of that lunation
`phase_name()` answers the name `almanac.moon_phases` gives it.

## Planets (step 1, `skymodel.planets`)

Nine bodies (eight planets plus the Earth) as six Standish-style elements each, every
element a straight line `value + rate * T` fitted to DE421 heliocentric ecliptic state
vectors over 1900-01-01 through 2050-01-01 and referred to the mean ecliptic and equinox
of J2000; the five outer rows are planet barycenters.  One float32 Kepler solve plus one
rotation per body per frame, with no light time, no annual aberration and no topocentric
parallax.

| key | measured | tolerance | why |
| --- | --- | --- | --- |
| `planet-kepler-solve` | 9.9e-7 rad residual inside 2 Newton corrections; 1.7e-6 rad against the same solve in double precision (Pluto, `e = 0.2498`) | 1e-6 rad, under 10 corrections (`KEPLER_CONVERGENCE_RADIANS`, `KEPLER_MAX_ITERATIONS`) | `kepler_eccentric_anomaly()` over `M` in `[0, 360)` at every eccentricity in the table, plus `e = 0.5` and `e = 0.9` to show where the budget would start to bite.  A non-converging case (`M = 1 deg`, `e = 0.999999`) returns `iterations == 10` instead of hanging. |
| `planet-geocentric-direction` | 0.1871 deg (Pluto), 0.1821 Neptune, 0.1619 Jupiter, 0.1596 Saturn, 0.0796 Uranus, 0.0664 Venus, 0.0566 Mars, 0.0401 Mercury | 0.25 deg (`TOL_VECTOR_PLACE_DEG`) | `geocentric_state_vector()` against DE421's Earth-to-body vector in the same J2000 ecliptic, every 15 days over the whole fitted window.  This is the Keplerian model alone: a straight line cannot carry the Jupiter-Saturn inequality or Pluto's 366-year node turn, which is why the outer planets pay the most. |
| `planet-geocentric-distance` | 0.0692 AU (Pluto), 0.0593 Neptune, 0.0376 Uranus, 0.0294 Saturn, 0.0099 Jupiter, 5.4e-4 Mars, 1.6e-4 Venus, 1.1e-4 Mercury | 0.08 AU (`TOL_DISTANCE_AU`) | Same sweep, on the length of the same vector.  A two-body radius vector has no planetary perturbation, so the outer figures are the secular drift of a fitted `a`. |
| `planet-radec-vs-oracle` | 0.177 deg (Pluto), 0.148 Saturn, 0.168 Neptune, 0.139 Jupiter, 0.038 Mars, 0.033 Venus, 0.058 Uranus, 0.018 Mercury | 0.25 deg (`TOL_PLACE_DEG`) | `planet_geocentric_radec()` against Skyfield's light-time-corrected (`aberration=False`) topocentric place of date at Beacon, 1970-2045 in 3-year steps.  The sample window is narrower than the vector sweep because this comparison also carries the model's `DUT1 = 0.0` sidereal policy, which grows with the distance from 2000. |
| `planet-altaz-vs-oracle` | 0.172 deg (Pluto), 0.153 Saturn, 0.159 Neptune, 0.140 Jupiter, 0.034 Mars, 0.030 Venus, 0.056 Uranus, 0.022 Mercury | 0.30 deg (`TOL_ALTAZ_DEG`) | `planet_altaz()` against Skyfield's unrefracted `altaz()` at the same instants: the place error carried into the horizon frame, plus the omitted topocentric parallax (13 arcsec at 0.55 AU) and the sidereal policy. |
| `planet-light-time-omitted` | 0.0188 deg (67.8 arcsec, Mars at opposition), 0.0181 Venus, 0.0113 Mercury, 0.0033 Jupiter, 0.0022 Saturn, 0.0014 Uranus, 0.0011 Neptune, 0.0012 Pluto | 0.025 deg (`TOL_LIGHT_TIME_DEG`) | The angle between DE421's body at `jd` and at `jd - light_time`, both against the Earth at `jd` — the step the model does not take.  It is the body's own motion during the light travel, so the near bodies are the worst, not the slow outer ones. |
| `planet-aberration-omitted` | 21.1 arcsec worst, 19.8 arcsec best; 20.5 arcsec is the constant of aberration | 22 arcsec (`TOL_ABERRATION_ARCSEC`) | `planet_geocentric_radec` returns the geometric place.  The Sun module applies aberration to the Sun; no body module applies it to anything else, and 21 arcsec is a tenth of the Keplerian error above. |

The ticket's budget for the planets is 0.5 deg: the model is honest to about 0.2 deg,
which is ten times the star budget and far under the arcminute dots the renderer draws.

### The 0.5 deg budget, per body (`tests/test_oracle_planets.py`)

The ticket's own bound, asserted one body at a time rather than averaged, at twelve UTC
instants over 1950–2049 (including 2026-11-29 03:00 Z and both window ends).  Both sides are
read in the true equator and equinox of date — `oracle.skyfield_radec` uses
`radec(epoch='date')`, the model precesses to the same date — because comparing an of-date
model place with Skyfield's default ICRS/J2000 `radec()` is a frame error of its own: the
worst such comparison in the sample is 0.876 deg (Neptune at 2049-12-31), i.e. it busts the
whole budget with a perfect model.  Worst error per body, in degrees:

| body | RA/Dec vs apparent | RA/Dec vs no-aberration | altitude | azimuth | light time omitted | delay |
| --- | --- | --- | --- | --- | --- | --- |
| Mercury | 0.0153 | 0.0145 | 0.0146 | 0.0122 | 0.0105 | 5.8 min |
| Venus | 0.0195 | 0.0143 | 0.0109 | 0.0192 | 0.0067 | 14.2 min |
| Mars | 0.0231 | 0.0279 | 0.0188 | 0.0200 | 0.0047 | 18.9 min |
| Jupiter | 0.0848 | 0.0803 | 0.0527 | 0.1463 | 0.0026 | 47.8 min |
| Saturn | 0.1140 | 0.1188 | 0.0913 | 0.1875 | 0.0019 | 67.1 min |
| Uranus | 0.0516 | 0.0526 | 0.0317 | 0.0962 | 0.0014 | 2.40 h |
| Neptune | 0.1745 | 0.1784 | 0.1042 | 0.1494 | 0.0010 | 4.04 h |
| Pluto | 0.1831 | 0.1803 | 0.0388 | 0.2073 | 0.0012 | 4.01 h |

`TOL_PLANET_DEG` = 0.5 deg on the apparent place (the outer four use 0.08–0.18 of it, the
inner four under 0.03), `TOL_PLANET_GEOMETRIC_DEG` = 0.30 deg on the place compared with
aberration switched off (the Keplerian table alone), `TOL_PLANET_ALT_AZ_DEG` = 0.5 deg on the
horizon place at samples Skyfield puts at least 10 deg up, and
`TOL_KEPLER_ANOMALY_RADIANS` = 2e-6 rad with `KEPLER_MAX_ITERATIONS` = 10 on the Kepler solve
at the anomalies the model actually asks for.  The two omissions are recorded, not absorbed:
the light time the model does not correct for (`TOL_LIGHT_TIME_DEG` = 0.025 deg, worst Mercury
0.0105 deg at a 5.8 min delay — the *near* bodies, because it is their own motion during the
light travel, and the delay column is that same light path, `distance / c`, which the test
ties to the oracle's distance to within 0.001 AU) and the annual-aberration step plus the
Sun's deflection Skyfield applies in the same call (`TOL_ABERRATION_ARCSEC` = 22 arcsec,
measured 19.8–21.1).  Each body's worst is written into `RECORDED_WORST_DEG` in the test file
and re-checked against the run, so a doubling that stays inside 0.5 deg still fails the build.

## Ignored effects, each with the size of the omission

Everything below is something the model deliberately does not compute.  Each row gives
the omission, the quantity it would have changed, the size it was measured to be, and
the test that measured it; `tests/test_accuracy_doc.py` asserts that this table names
every one of them and that each size is a number the tests produce, not an estimate.
The C port inherits all of them.

| effect | quantity it would change | measured size | measured by |
| --- | --- | --- | --- |
| Atmospheric refraction, on no altitude anywhere | every altitude and every rise/set instant | ~0.57 deg (34′) of lift at the geometric horizon; the model's own near-horizon residual stays at 0.006283 deg because both sides are unrefracted | `tests/test_oracle_stars.py` (`TOL_STARS_UNREFRACTED_GUARD_DEG` = 0.30 deg guard, 0.006283 deg measured) |
| Nutation, and therefore apparent sidereal time | RA/Dec of date, hour angle, LST | 16.63 arcsec of right ascension, 9.2 arcsec of obliquity, 0.928 s of sidereal time (0.0039 deg of sky) | `tests/test_oracle_stars.py` (`TOL_STARS_NUTATION_DEG` = 27 arcsec bound, 16.63 measured) and `lst-after-dut1-attribution` |
| Annual aberration and the Sun's deflection, applied to nothing but the Sun | every planet's place, and the stars' | 20.94 arcsec in the star comparison; 19.8–21.1 arcsec in the planet comparison | `TOL_STARS_ABERRATION_DEG` = 22 arcsec, `TOL_ABERRATION_ARCSEC` = 22 arcsec |
| Planetary light time | every planet's place | 0.0188 deg (Mars at opposition), 0.010456 deg (Mercury at a 5.8 min delay), 0.001047 deg (Neptune at 4.04 h) | `TOL_LIGHT_TIME_DEG` = 0.025 deg in both `tests/test_planets.py` and `tests/test_oracle_planets.py` |
| Lunar topocentric parallax | the Moon's altitude and azimuth at Beacon | 0.999952 deg of altitude worst, 0.684023 deg above 45 deg of altitude, 0.065441 deg worst azimuth — against the model's own `moon_parallax_degrees()` answer of 1.004262 deg | `TOL_MOON_TOPOCENTRIC_DEG` = 1.1 deg, held as a bound on the omitted term |
| Solar topocentric parallax | the Sun's altitude and azimuth | 8.89 arcsec (0.008293 deg altitude against 0.007578 deg geocentric) | asserted in `tests/test_oracle_sun_moon.py` as four times the gap inside `TOL_SUN_DEG` |
| Planetary topocentric parallax | a planet's altitude and azimuth | 13 arcsec at 0.55 AU | inside `TOL_PLANET_ALT_AZ_DEG` = 0.5 deg; `tests/test_planets.py` quotes it |
| `UT1 - UTC` (`DUT1 = 0.0`) | LST, every as-fed place, every as-fed rise/set instant | 13.086 s of sidereal time, 0.120975 deg of a circumpolar star's azimuth, 15.482 s of a sunset instant | `TOL_LST_UTC_SECONDS` = 15 s, `TOL_STARS_AS_FED_DEG` = 0.15 deg, `TOL_SUNRISE_AS_FED_SECONDS` = 120 s |
| Stellar proper motion in time | a star's place over the 1950–2049 window | 0.059897 deg for a 4.1 arcsec/yr star 50 yr off J2000 | `TOL_STARS_PROPER_MOTION_DEG` = 0.10 deg; the oracle comparison zeroes `pmRA`/`pmDE` |
| Solar semidiameter and solar latitude | the Sun's place and the day line | 16 arcmin of semidiameter, kept only inside the −0.8333 deg threshold; 1.04 arcsec of latitude Skyfield has and this model does not | `tests/test_sun.py` (`TOL_SUN_PLACE_DEG` latitude comparison), `twilight.HORIZON_DEG` |
| Planetary mutual perturbations beyond the fitted straight lines | every planet's place and distance | 0.1871 deg of place and 0.0692 AU of distance (Pluto), 0.1821 deg (Neptune) | `TOL_VECTOR_PLACE_DEG` = 0.25 deg, `TOL_DISTANCE_AU` = 0.08 AU in `tests/test_planets.py` |
| The equation of the equinoxes in the horizon frame | the app's hour angle | 0.928 s of sidereal time = 0.0039 deg of sky, the same number as the nutation row | `TOL_MOON_FRAME_DEG` = 0.02 deg keeps it out of the Moon identities (measured 0.010923 deg of azimuth) |

### The near-horizon gaps, stated plainly

These are the places where the model is furthest from what an observer at Beacon would
see, and they are recorded rather than smoothed over:

- A body this model puts exactly on the geometric horizon is really about **0.57 deg
  higher**, because no refraction is applied.  The day line hides that inside its
  −0.8333 deg threshold instead of modelling it.
- The Moon is the worst case: **0.999952 deg** at JD 2435304.375, where Skyfield's Moon
  stands 2.34 deg below Beacon's horizon while the model, reading the geocentre, is a
  whole lunar parallax away.  Above 45 deg of altitude the same comparison is
  0.684023 deg.
- Planet horizon comparisons are only admitted at samples Skyfield puts at least
  `MIN_ALTITUDE_DEG` = 10 deg up (`MIN_ABOVE_CUT_SAMPLES` = 2 samples), so a body that
  never rises over Beacon cannot pass unmeasured; the worst azimuth in that band is
  0.207307 deg (Pluto).
- Star alt/az is reported in three altitude bands (above 10°, −10° to +10°, below −10°)
  rather than as one number, because azimuth is steepest at the horizon; the
  near-horizon band measures 0.006283 deg and the deep band 0.017248 deg.
- The Sun's azimuth error at Beacon is largest low in the sky: 0.012681 deg at 8 deg of
  altitude against 0.008293 deg of altitude.

### Omitted with no number attached

- **Equation of time, solar time scales, the apparent Sun's RA/Dec-to-clock conversion.**
  Nothing in the app reads solar time: everything is placed with sidereal time, so this
  model never needs it and nothing measures it.
- **Lunar physical libration, the Moon's apparent diameter and orientation, atmospheric
  extinction and the zodiacal light.** These are rendering concerns (docs/PLAN.md step 5
  and 6), not position maths; no module here produces them, so this file records no size.
- **The `bsc5` magnitudes' variability, and the catalogue's non-stellar entries** (novae,
  galaxies) that `skymodel.catalog` skips rather than crash on — see `data/bsc5-readme.txt`.

## The float32 / double porting contract

The N64's VR4300 is slow at double, so the model is written as a float32 model that
uses doubles only where a float32 would destroy the answer.  The split is the contract
the C port (docs/PLAN.md step 2) implements; `skymodel.precision` states the same rule,
and the committed float32 vectors in `tests/vectors/` are what the port diffs against.

- **Stays double.** Julian dates (a float32 JD near 2.46e6 has 0.25-day spacing, i.e.
  hours of error; a double resolves 40 microseconds there), the Julian centuries
  `T = (JD - 2451545.0) / 36525` (the model's polynomial terms depend on `T` at the
  1e-12 level; a float32 `T` at `T = 0.5` costs 7 arcsec of its own error), the fitted
  planet element lines `value + rate * T`, and the twilight thresholds (`float32` moves
  −0.8333 deg by 1e-7 deg, and a class boundary must not move at all).
- **Comes back float32.** Every angle, every unit vector, every RA/Dec, every altitude
  and azimuth, the Sun's distance in AU and the Moon's distance in km, all through
  `skymodel.precision`'s `sinf`/`cosf`/`atan2f`/`sqrtf` equivalents, which round to the
  nearest float32 and keep subnormals, matching the VR4300.
- **What the port is allowed to differ by.** The bands in `tests/vectors/model_outputs.json`
  are per quantity and sit orders of magnitude above the float32 ulp of that quantity,
  so a C port may reorder an expression or use the toolchain's own `sinf` and still
  pass; they also sit far below the model-vs-Skyfield numbers in the table above, so a
  missing precession, a flipped azimuth sign, a geocentric place used as a topocentric
  one, or radians where degrees were meant all fail the vectors.
- **What the port must reproduce, not improve.** The omitted effects above are part of
  the reference values: the vectors are generated from a model that does not refract,
  does not nutate, does not correct light time and reads UTC as UT1, so a C port that
  added any of them would stop matching its own oracle.
- **What the port must compile with.** The ROM build of the next ticket (docs/PLAN.md
  step 3) compiles every `src/sky/` unit with the same `$(CROSS_FLAGS)` `make cross`
  uses: `-march=vr4300 -mtune=vr4300 -mabi=o64 -std=c99 -Wall -Wextra -Werror -O2`.
  Those flags, not a looser set, are what the `make cross` gate proves and what
  `make test-c` compares against, so the code the vectors were measured on is the code
  the cartridge runs; a ROM target that dropped `-O2`, `-Werror` or the `-mabi=o64` ABI
  switch would be measuring a different program than it ships.

### The doubles used, one row per double declaration

The bullets above say which kinds of number stay double; this is the inventory of the
declarations that actually do, one row per `double` declaration in `src/sky/`.  Each row
names the file, the function that owns the declaration (or `file scope`, or the struct a
field sits in) and the name the declaration introduces.  A `(double)x` cast declares
nothing and has no row; a prototype's return type is listed under `file scope` because
that is where a prototype sits, while its parameters are listed under the prototype.
`tests/test_accuracy_doc.py::test_doubles_used_table_has_exactly_one_row_per_double_declaration`
scans `src/sky/` and compares the two sets in both directions, so a `double` added to
the library without a row here, or a row written without the declaration behind it,
fails.

| file | function | reason |
| --- | --- | --- |
| `src/sky/time.c` | `wrap_turns` | `wrap_turns` returns double: 9.1e4 turns at 1950 wrap to 1e-5 hours of GMST |
| `src/sky/time.c` | `wrap_turns` | `turns`: the Earth-rotation turn count handed to that wrap |
| `src/sky/time.c` | `wrap_hours` | `wrap_hours` returns double: the same 24-hour turn wrap before the GMST/LST downcast |
| `src/sky/time.c` | `wrap_hours` | `hours`: hours of sidereal time about to be normalized |
| `src/sky/time.c` | `wrap_hours` | `wrapped`: `fmod` before the downcast, so 24 h costs no float32 rounding |
| `src/sky/time.c` | `precession_in_ra_arcseconds` | `precession_in_ra_arcseconds` returns double: the Circular 179 quintic in T |
| `src/sky/time.c` | `precession_in_ra_arcseconds` | `t_centuries`: the Julian century the quintic is a polynomial of, to 1e-12 |
| `src/sky/time.c` | `precession_in_ra_arcseconds` | `total`: the Horner accumulator for a 2.9 arcsec series value |
| `src/sky/time.c` | `sky_time_build` | `jd`: the Julian date built once per frame, spacing 0.25 day in float32 |
| `src/sky/time.c` | `sky_time_build` | `gmst`: the wrapped sidereal time stored into `sky_time` |
| `src/sky/time.c` | `sky_time_build` | `lst`: the same wrap with Beacon's longitude added |
| `src/sky/time.c` | `skytime_gmst_hours` | `skytime_gmst_hours` returns double: JD spacing at 2.4e6 and a wrap at 1e-5 hours |
| `src/sky/time.c` | `skytime_gmst_hours` | `jd`: the Julian date argument, 15 significant digits of it |
| `src/sky/time.c` | `skytime_gmst_hours` | `jd_ut1`: JD plus the 0.17 s `DUT1`, a difference a float32 JD cannot hold |
| `src/sky/time.c` | `skytime_gmst_hours` | `days_since_j2000`: the 18 000-day difference the polynomials read |
| `src/sky/time.c` | `skytime_gmst_hours` | `era_turns`: the Earth-rotation angle as turns, 9.1e4 of them at 1950 |
| `src/sky/time.c` | `skytime_gmst_hours` | `era_hours`: that wrap times 24, before the float32 store |
| `src/sky/time.c` | `skytime_gmst_hours` | `t_centuries`: 1e-3 order T, needed at 1e-12 |
| `src/sky/time.c` | `skytime_gmst_hours` | `precession_hours`: the arcsecond series scaled to hours |
| `src/sky/time.c` | `skytime_jd_from_utc` | `skytime_jd_from_utc` returns double: 2 460 000 days with 40 microseconds of resolution |
| `src/sky/time.c` | `skytime_jd_from_utc` | `seconds_of_day`: 86 400 s built from int arguments |
| `src/sky/time.c` | `skytime_jd_from_utc` | `day_fraction`: that over 86 400, added to a 2.46e6 Julian date |
| `src/sky/time.c` | `skytime_julian_centuries` | `skytime_julian_centuries` returns double: T at 1e-12 from two 2.4e6 Julian dates |
| `src/sky/time.c` | `skytime_julian_centuries` | `jd`: the Julian date argument |
| `src/sky/time.c` | `skytime_julian_centuries` | `epoch_jd`: the epoch it is measured about, J2000 here |
| `src/sky/time.c` | `skytime_lst_hours` | `skytime_lst_hours` returns double: the sidereal sum before the 24-hour wrap |
| `src/sky/time.c` | `skytime_lst_hours` | `gmst_hours`: the GMST handed in by `sky_time_build` |
| `src/sky/time.c` | `skytime_advance_jd` | `skytime_advance_jd` returns double: the clamped JD advance at 2.4e6 spacing |
| `src/sky/time.c` | `skytime_advance_jd` | `jd`: the Julian date being advanced, 15 significant digits of it |
| `src/sky/time.c` | `skytime_advance_jd` | `min_jd`: the DE421 lower bound the advance clamps to |
| `src/sky/time.c` | `skytime_advance_jd` | `max_jd`: the DE421 upper bound the advance clamps to |
| `src/sky/time.c` | `skytime_advance_jd` | `advanced`: jd + speed·Δt / 86 400, before the clamp |
| `src/sky/coords.c` | `psi_a_arcseconds` | `psi_a_arcseconds` returns double: the IAU 2006 quartic in T |
| `src/sky/coords.c` | `psi_a_arcseconds` | `t_centuries`: T to 1e-12, the same century the matrix is a polynomial of |
| `src/sky/coords.c` | `psi_a_arcseconds` | `total`: the accumulator for a series value of 1e3 arcsec |
| `src/sky/coords.c` | `omega_a_arcseconds` | `omega_a_arcseconds` returns double: the second IAU 2006 quartic in T |
| `src/sky/coords.c` | `omega_a_arcseconds` | `t_centuries`: T to 1e-12 |
| `src/sky/coords.c` | `omega_a_arcseconds` | `total`: its Horner accumulator |
| `src/sky/coords.c` | `chi_a_arcseconds` | `chi_a_arcseconds` returns double: the third IAU 2006 quartic in T |
| `src/sky/coords.c` | `chi_a_arcseconds` | `t_centuries`: T to 1e-12 |
| `src/sky/coords.c` | `chi_a_arcseconds` | `total`: its Horner accumulator |
| `src/sky/coords.c` | `sky_precession_matrix` | `t_centuries`: `sky_time.t_centuries`, read once per frame |
| `src/sky/coords.c` | `sky_precession_matrix` | `omega_arcseconds`: the sum of the three series before the arcsec-to-radian scale |
| `src/sky/coords.c` | `sky_mean_obliquity_degrees` | `degrees`: 23.4392911 − 0.0130042 T evaluated in T before the float32 store |
| `src/sky/sun.c` | `file scope` | `SKY_SUN_MEAN_LONGITUDE_DEGREES`: the L0 line 280.46646 + 36000.76983 T + 0.0003032 T² at T to 1e-12 |
| `src/sky/sun.c` | `file scope` | `SKY_SUN_MEAN_ANOMALY_DEGREES`: the M line 357.52911 + 35999.05029 T − 0.0001534 T² at T to 1e-12 |
| `src/sky/sun.c` | `file scope` | `SKY_SUN_ECCENTRICITY`: the e line 0.016708634 − 0.000011512 T − 3.37e-8 T², dimensionless |
| `src/sky/sun.c` | `file scope` | `SKY_SUN_CENTRE_FIRST_DEGREES`: the sin M coefficient of the equation of centre, 1.914602 − 0.004817 T − 0.000014 T² |
| `src/sky/sun.c` | `file scope` | `SKY_SUN_CENTRE_SECOND_DEGREES`: the sin 2M coefficient, 0.019993 − 0.000101 T |
| `src/sky/sun.c` | `file scope` | `SKY_SUN_NODE_LONGITUDE_DEGREES`: the Moon's node Ω = 125.04 − 1934.136 T, a 1934 deg/century rate |
| `src/sky/sun.c` | `angle_degrees` | `degrees`: the series value about to be wrapped, 1.8e4 deg at 2026 |
| `src/sky/sun.c` | `angle_degrees` | `wrapped`: `fmod` before the downcast; a float32 wrap of 1.8e4 deg costs 1e-3 deg |
| `src/sky/sun.c` | `sun_mean_longitude` | `t_centuries`: T to 1e-12 |
| `src/sky/sun.c` | `sun_mean_longitude` | `total`: the Horner accumulator for a 3.6e4 deg/century series value |
| `src/sky/sun.c` | `sun_mean_anomaly` | `t_centuries`: T to 1e-12 |
| `src/sky/sun.c` | `sun_mean_anomaly` | `total`: the accumulator for a 3.6e4 deg/century series value |
| `src/sky/sun.c` | `sun_orbit_eccentricity` | `t_centuries`: T to 1e-12 |
| `src/sky/sun.c` | `sun_orbit_eccentricity` | `total`: 0.016708634 with a 1e-5 century rate, kept as a divisor in double |
| `src/sky/sun.c` | `sun_equation_of_centre` | `t_centuries`: T to 1e-12 |
| `src/sky/sun.c` | `sun_equation_of_centre` | `first_coefficient`: the sin M coefficient evaluated at T |
| `src/sky/sun.c` | `sun_equation_of_centre` | `second_coefficient`: the sin 2M coefficient evaluated at T |
| `src/sky/sun.c` | `sun_lunar_node_longitude_degrees` | `t_centuries`: T to 1e-12 |
| `src/sky/sun.c` | `sun_lunar_node_longitude_degrees` | `total`: the Ω accumulator before the float32 wrap |
| `src/sky/sun.c` | `sun_nutation_aberration_degrees` | `t_centuries`: T to 1e-12, the argument of the 1e-3 deg correction |
| `src/sky/sun.c` | `sun_true_anomaly` | `t_centuries`: T to 1e-12 |
| `src/sky/sun.c` | `sun_true_longitude` | `t_centuries`: T to 1e-12 |
| `src/sky/sun.c` | `sun_apparent_longitude` | `t_centuries`: T to 1e-12 |
| `src/sky/sun.c` | `sun_distance` | `t_centuries`: T to 1e-12, the argument of the 0.983–1.017 AU orbit |
| `src/sky/moon.c` | `file scope` | `SKY_MOON_MEAN_LONGITUDE_DEGREES`: L′ = 218.3164477 + 481267.88123421 T − … to the fourth degree, at T to 1e-12 |
| `src/sky/moon.c` | `file scope` | `SKY_MOON_MEAN_ELONGATION_DEGREES`: D, same degree and precision |
| `src/sky/moon.c` | `file scope` | `SKY_MOON_ARGUMENT_OF_LATITUDE_DEGREES`: F, same degree and precision |
| `src/sky/moon.c` | `file scope` | `SKY_MOON_SUN_MEAN_ANOMALY_DEGREES`: M, same degree and precision |
| `src/sky/moon.c` | `file scope` | `SKY_MOON_MOON_MEAN_ANOMALY_DEGREES`: M′, same degree and precision |
| `src/sky/moon.c` | `horner_degrees` | `horner_degrees` returns double: a mean element at T is 2.4e5 deg, float32 resolving 0.03 deg of it |
| `src/sky/moon.c` | `horner_degrees` | `t_centuries`: T to 1e-12 |
| `src/sky/moon.c` | `horner_degrees` | `coefficients`: the double element line being folded |
| `src/sky/moon.c` | `horner_degrees` | `total`: the accumulator, 2.4e5 deg at T = 0.5 |
| `src/sky/moon.c` | `angle_degrees` | `degrees`: the folded element before the wrap |
| `src/sky/moon.c` | `angle_degrees` | `wrapped`: `fmod` before the downcast, so the 2.4e5 deg wrap costs 4e-12 deg |
| `src/sky/moon.c` | `signed_angle_degrees` | `degrees`: the same wrap for a series that may go negative |
| `src/sky/moon.c` | `signed_angle_degrees` | `wrapped`: `fmod` shifted back into [0, 360) in double |
| `src/sky/moon.c` | `lunar_arguments` | `t_centuries`: the T the five fifth-degree arguments are evaluated at, to 1e-12 |
| `src/sky/planets.c` | `file scope` | `SKY_PLANET_ELEMENTS`: the fitted value + rate · T table, 8 bodies × 7 elements × 2, transcribed from `skymodel.planets.KEPLERIAN_ELEMENTS` |
| `src/sky/planets.c` | `sky_elements_at` | `jd`: `sky_time.jd`, the 2.4e6-day argument the table is linear in |
| `src/sky/planets.c` | `sky_elements_at` | `t_centuries`: `sky_time.t_centuries`, T to 1e-12 |
| `src/sky/planets.c` | `sky_elements_at` | `semi_major_axis`: value + rate · T, read once per body |
| `src/sky/planets.c` | `sky_elements_at` | `eccentricity`: value + rate · T, the divisor of the anomaly solve |
| `src/sky/planets.c` | `sky_elements_at` | `degrees`: value + rate · T for each angle element, a 1e5 deg/century node rate, before the wrap |
| `src/sky/twilight.c` | `file scope` | `SKY_TWILIGHT_HORIZON_DEG`: −0.8333 deg, the day/twilight rung; float32 moves it by 6e-8 deg |
| `src/sky/twilight.c` | `file scope` | `SKY_TWILIGHT_CIVIL_LIMIT`: −6 deg, the civil/nautical rung |
| `src/sky/twilight.c` | `file scope` | `SKY_TWILIGHT_NAUTICAL_LIMIT`: −12 deg, the nautical/astronomical rung |
| `src/sky/twilight.c` | `file scope` | `SKY_TWILIGHT_ASTRONOMICAL_LIMIT`: −18 deg, the last fixed point a class is decided against |
| `src/sky/twilight.c` | `sky_twilight_class` | `altitude_degrees`: the float32 altitude promoted to double so the rung is compared, not the store, that decided it |
| `src/sky/localtime.c` | `skytime_jd_from_local` | `skytime_jd_from_local` returns double: a 2.46e6 Julian date built from local wall time, JD spacing at 2.4e6 |
| `src/sky/localtime.c` | `skytime_jd_from_local` | `utc_seconds`: the UTC seconds of the reading, whose offset term a float32 cannot hold |
| `src/sky/localtime.c` | `skytime_jd_from_local` | `day_shift`: the whole-day carry, the floor in the double seconds domain the JD is built in |
| `src/sky/localtime.c` | `skytime_jd_from_local` | `seconds_of_day`: the carried seconds of the UTC day, the fraction added to the 2.46e6-day JD |
| `src/sky/localtime.c` | `sky_local_split_jd` | `jd`: the UTC Julian date being split, JD spacing at 2.4e6 |
| `src/sky/localtime.c` | `sky_local_split_jd` | `local_jd`: the UTC JD shifted by the offset, the reading's own JD |
| `src/sky/localtime.c` | `sky_local_split_jd` | `day_value`: that minus the March origin, whose floor is the day number |
| `src/sky/localtime.c` | `sky_local_split_jd` | `seconds_of_day`: the carried fraction at 86 400 s/day, rounded to the whole second |
| `src/sky/localtime.c` | `sky_local_time_from_jd` | `jd`: the UTC Julian date the readout converts, JD spacing at 2.4e6 |
| `src/sky/sky.h` | `file scope` | `skytime_jd_from_utc` returns double: a 2.46e6 Julian date holding 40 microseconds |
| `src/sky/sky.h` | `file scope` | `skytime_julian_centuries` returns double: T at 1e-12 |
| `src/sky/sky.h` | `file scope` | `skytime_gmst_hours` returns double: the sidereal sum before the 24-hour wrap |
| `src/sky/sky.h` | `file scope` | `skytime_lst_hours` returns double: the same sum with Beacon's longitude added |
| `src/sky/sky.h` | `file scope` | `skytime_jd_from_local` returns double: the local-to-UTC Julian date, 40 microseconds of it |
| `src/sky/sky.h` | `file scope` | `skytime_advance_jd` returns double: the clamped JD advance at 2.4e6 spacing |
| `src/sky/sky.h` | `skytime_julian_centuries` | `jd` (prototype parameter): the date to measure |
| `src/sky/sky.h` | `skytime_julian_centuries` | `epoch_jd` (prototype parameter): the epoch to measure about |
| `src/sky/sky.h` | `skytime_gmst_hours` | `jd` (prototype parameter): the double-only time interface's argument |
| `src/sky/sky.h` | `skytime_lst_hours` | `gmst_hours` (prototype parameter): the GMST the longitude is added to |
| `src/sky/sky.h` | `skytime_advance_jd` | `jd` (prototype parameter): the Julian date to advance |
| `src/sky/sky.h` | `skytime_advance_jd` | `min_jd` (prototype parameter): the DE421 lower bound |
| `src/sky/sky.h` | `skytime_advance_jd` | `max_jd` (prototype parameter): the DE421 upper bound |
| `src/sky/sky.h` | `sky_local_time_from_jd` | `jd` (prototype parameter): the UTC Julian date the readout converts |
| `src/sky/sky.h` | `struct sky_time` | `jd`: the frame's Julian date, 0.25 day spacing in float32 |
| `src/sky/sky.h` | `struct sky_time` | `t_centuries`: the frame's T, computed once and read by every series |

### The worst error the host C harness measures, per quantity

`make test-c` compares the cross-compiled `src/sky/` against the same committed vectors
the Python oracles use, prints one worst error per band, and writes `build/worst_errors.txt`.
This table is those numbers as printed on the run recorded here (16 787 checks, 0 failures),
with the band from `tests/vectors/sky_vectors.h` beside each and the sample the worst came
from.  `abs` and `rel` say which kind of error the harness measured, and the band cells are
the committed literals, which `tests/test_accuracy_doc.py::test_c_worst_errors_are_recorded_inside_the_committed_bands`
re-reads from the header so a quoted worst cannot drift past the band it is claimed to sit in.
Any number quoted elsewhere in this repository — `README.md` included — is quoted *from here*.

| C field | worst error | band | worst at |
| --- | --- | --- | --- |
| `jd` | abs 4.997e-07 | 1e-06 | 2026-11-29T11:30:45Z, beacon |
| `planets.distance_au` | rel 1.670e-05 | 0.0001 | 2026-11-29T12:00:45Z, beacon, venus |
| `lst_hours` | abs 1.106e-06 | 1e-05 | 2026-11-29T21:57:29Z, beacon |
| `gmst_hours` | abs 9.473e-07 | 1e-05 | 2026-11-29T11:30:45Z, beacon |
| `stars.azimuth_degrees` | abs 3.972e-04 | 0.005 | 2015-01-15T03:00:00Z, beacon, HR 6553 |
| `sun.distance_au` | rel 4.542e-07 | 1e-05 | 1979-01-25T05:35:00Z, beacon |
| `planets.azimuth_degrees` | abs 2.006e-03 | 0.05 | 2049-12-31T23:59:59Z, arctic, mercury |
| `planets.ra_hours` | abs 1.216e-04 | 0.004 | 2049-12-31T23:59:59Z, beacon, mercury |
| `planets.altitude_degrees` | abs 1.343e-03 | 0.05 | 2049-12-31T23:59:59Z, beacon, mercury |
| `moon.distance_km` | rel 1.546e-07 | 1e-05 | 1993-12-21T21:00:00Z, beacon |
| `sun.azimuth_degrees` | abs 6.127e-05 | 0.005 | 2007-12-03T03:00:00Z, beacon |
| `stars.ra_hours` | abs 3.954e-06 | 0.0004 | 1962-03-20T12:00:00Z, beacon, HR 8728 |
| `stars.altitude_degrees` | abs 4.606e-05 | 0.005 | 1950-01-01T00:00:00Z, beacon, HR 7557 |
| `sun.altitude_degrees` | abs 3.936e-05 | 0.005 | 2026-11-29T12:00:45Z, beacon |
| `twilight.sun_altitude_degrees` | abs 3.936e-05 | 0.005 | 2026-11-29T12:00:45Z, beacon |
| `planets.dec_degrees` | abs 3.814e-04 | 0.05 | 2026-03-20T00:00:00Z, beacon, mercury |
| `sun.ra_hours` | abs 2.316e-06 | 0.0004 | 2007-12-03T03:00:00Z, beacon |
| `moon.phase_angle_degrees` | abs 4.614e-05 | 0.01 | 2026-11-29T12:00:45Z, beacon |
| `moon.azimuth_degrees` | abs 4.598e-05 | 0.01 | 2000-01-01T12:00:00Z, beacon |
| `stars.dec_degrees` | abs 1.559e-05 | 0.005 | 2007-12-03T03:00:00Z, beacon, HR 4853 |
| `moon.ra_hours` | abs 1.474e-06 | 0.0007 | 2026-11-29T03:00:00Z, beacon |
| `moon.altitude_degrees` | abs 1.921e-05 | 0.01 | 2021-06-21T21:00:00Z, beacon |
| `moon.age_days` | abs 3.864e-06 | 0.003 | 2026-11-29T12:00:45Z, beacon |
| `sun.dec_degrees` | abs 5.897e-06 | 0.005 | 2026-11-29T12:00:45Z, beacon |
| `moon.dec_degrees` | abs 5.737e-06 | 0.01 | 2026-11-29T03:00:00Z, beacon |
| `moon.illuminated_fraction` | abs 4.648e-07 | 0.001 | 2026-11-29T21:27:29Z, beacon |
| `moon.parallax_degrees` | abs 4.764e-07 | 0.01 | 2026-11-29T20:57:29Z, beacon |
| `stars.vmag` | abs 0.000e+00 | 1e-06 | 1000 checks, none disagreeing: the C table copies the catalogue value |

## Formula sources

| module | source | what was taken from it |
| --- | --- | --- |
| `skymodel.timeutils` | IAU 2000 Resolution B1.9 Expression 0 (the Earth-rotation angle) with the IAU 2006 Capitaine precession rates, and the Circular 179 series for precession in right ascension | mean sidereal time, GMST/LST, and the `DUT1` term the tests attribute with |
| `skymodel.coordinates` | IAU 2006 Capitaine precession matrix; the classical obliquity rotation | precession to the mean equator and equinox of date, RA/Dec ↔ unit vector ↔ ecliptic, and the horizon conversion |
| `skymodel.sun` | Meeus, *Astronomical Algorithms*, ch. 25, truncated | mean longitude and anomaly, eccentricity, three-term equation of centre, the `125.04 - 1934.136 T` lunar node and the `-(0.00569 + 0.00479 sin Omega)` apparent correction, and the two-body radius vector |
| `skymodel.moon` | Meeus, ch. 47, truncated to 34 merged rows (22 in longitude, 12 in latitude, 8 in parallax) whose constants were fitted to DE421 over 1950–2050 | geocentric longitude, latitude and parallax, hence distance, phase angle, illuminated fraction and mean age |
| `skymodel.planets` | Standish-style Keplerian element lines (`value + rate * T`, J2000 mean ecliptic and equinox, five outer bodies as barycenters) fitted by least squares to DE421 over 1900–2050 | heliocentric elements, the float32 Kepler solve, and the geocentric place |
| `skymodel.twilight` | the USNO/Skyfield −0.8333 deg convention (16′ of semidiameter plus 34′ of average refraction) and the almanac's −6°, −12°, −18° rung limits | the four twilight thresholds and the day line |
| `skymodel.catalog` | Yale Bright Star Catalog, 5th revised edition (`data/bsc5.dat.gz`) | 9,110 entries, positions at J2000, magnitudes, and the proper motion that is parsed but not propagated |
| `tests/oracle.py` | JPL DE421 (`data/de421.bsp`) through Skyfield 1.49 | every oracle answer in this file, and the ephemeris the model was fitted to |

Both the fit and the check use DE421, which is why the planet rows are the model against
the ephemeris it was fitted to rather than against an independent source; the ticket's
cross-check with JPL Horizons (docs/PLAN.md step 1) is a later step's job.

## How this table stays true

Every measured worst above comes from a run in this repository, quoted with the same
digits the test reports, and re-measured by the test that produced it:
`tests/test_oracle_stars.py`, `tests/test_oracle_sun_moon.py`, `tests/test_oracle_planets.py`
for the oracle rows, and `tests/test_sun.py`, `tests/test_moon.py`, `tests/test_planets.py`,
`tests/test_twilight.py` for the model-level sweeps.
`tests/test_accuracy_doc.py` checks the document itself: the table's columns, the filled
measured column, the coverage of every quantity, the ignored effects, the porting
contract and the formula sources.  A model change that moves a number has to move it in
both places in the same commit, or a test says so.

The C halves are kept honest the same way: `make test-c` re-runs every band on the
cross-compiled library and writes `build/worst_errors.txt`, and
`tests/test_accuracy_doc.py` compares the numbers quoted above with the bands committed in
`tests/vectors/sky_vectors.h`, while its doubles scan re-reads `src/sky/` for `double`
declarations, so a `double` added to the library, or a threshold retuned, has to appear in
this file in the same commit.
