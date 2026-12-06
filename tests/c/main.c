/* tests/c/main.c -- the whole-library host harness: every committed vector,
 * every site, one runner, no framework and no JSON parser.
 *
 * Built and run by `make test-c` (and through it by `make test`): it links
 * against every src/sky/ translation unit, i.e. exactly how the library is
 * assembled for the console, and it reads the committed numbers *and their
 * tolerance bands* out of tests/vectors/sky_vectors.h.  Nothing here restates a
 * band: change a band in the generated header and this file compares against
 * the changed band, which is what proves the bands are the published ones.
 *
 * What it does at each of the 20 committed instants, at Beacon and at each
 * cross-check site in SKY_SITE_XCHECK_SITES (78 N and 78 S at longitude 15):
 *
 *   1. the frame: sky_time_build from the calendar components in SKY_INSTANTS
 *      -- so every instant reaches the library through skytime_jd_from_utc,
 *      never from a pre-computed Julian date -- then jd, gmst_hours and
 *      lst_hours against SKY_*[instant];
 *   2. the 50 committed stars: sky_precess of the J2000 input place gives the
 *      of-date place, sky_altaz_from_equatorial of that place gives the horizon
 *      place, and the input magnitude is carried through unchanged;
 *   3. the Sun: sky_sun_apparent_position for place, sky_sun_distance_au for
 *      distance, sky_sun_altitude for the altitude the twilight ladder reads and
 *      sky_altaz_from_equatorial for azimuth;
 *   4. twilight: sky_twilight_class_at compared as an exact string, and
 *      twilight.sun_altitude_degrees against the same Sun altitude;
 *   5. the Moon: place, distance, horizon place, parallax, phase angle,
 *      illuminated fraction, age and the exact phase-name string;
 *   6. the 8 planets: sky_planet_geocentric_radec, sky_planet_altaz and the
 *      geocentric distance, each body compared against the column its own
 *      SKY_PLANET_INDEX slot points at, so a body in the wrong row fails
 *      against a real committed number.
 *
 * A field only compared where the header commits it: the cross-check arrays
 * carry the positions (stars, Sun, Moon place/distance/parallax, planets), the
 * sidereal times, the jd and the twilight class, so the phase bookkeeping and
 * the magnitudes -- which do not depend on the site -- are compared at Beacon.
 *
 * Beyond the committed vectors the harness holds the N64P-8 speed-ladder rows:
 * the {1, 60, 600, 3600} rungs, the one-press index step with its 0..3 clamp,
 * the per-frame JD advance at each rung and its clamp at the DE421 1900-2050
 * bounds.  Those are arithmetic identities rather than committed vectors, so
 * they carry no published band -- every expectation is derived from plain
 * arithmetic at a 1e-9 day tolerance, and tests/test_sky_time.py re-derives
 * the same expectations and checks the printed rows against them.
 *
 * The harness also holds the N64P-8 JD-to-local readout rows: the round-trip
 * of nine known local readings through skytime_jd_from_local and back through
 * sky_local_time_from_jd, the instants one hour and one second to either side
 * of every 2026-2030 DST transition with the offset each side implies, and the
 * two clamped DE421 bound JDs plus the stuck instant the readout shows.  Like
 * the speed rows these are identities, judged exactly on the fields and at a
 * 1e-9 day tolerance on the re-conversion, and tests/test_sky_utc_c.py
 * re-derives every expectation from the skymodel.localtime reference.
 *
 * Degrees, hours, days and unitless numbers are compared by absolute difference,
 * the distances by difference relative to the committed value, and the
 * categorical fields exactly.  Each quantity carries its worst error over all
 * sites and instants; that table is printed sorted by error-over-band, written
 * to build/worst_errors.txt, and the Kepler iteration count and final residual
 * observed per body are printed as diagnostics rather than passed silently.
 *
 * Exit status 0 only when every committed field landed inside its published
 * band; any violation prints the field, instant, body, site, computed value,
 * committed value and band, and makes the run fail.
 */

#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "src/sky/sky.h"
#include "tests/vectors/sky_vectors.h"

#define INSTANT_COUNT ((int)(sizeof(SKY_INSTANTS) / sizeof((SKY_INSTANTS)[0])))
#define PLANET_COUNT ((int)(sizeof(SKY_PLANET_NAMES) / sizeof((SKY_PLANET_NAMES)[0])))
#define STAR_COUNT ((int)(sizeof(SKY_STAR_INPUT_HRS) / sizeof((SKY_STAR_INPUT_HRS)[0])))
#define SITE_COUNT ((int)(sizeof(SKY_SITE_XCHECK_SITES) / sizeof((SKY_SITE_XCHECK_SITES)[0])))

#define TOLERANCE_COUNT(table) (sizeof(table) / sizeof((table)[0]))

/* src/skymodel/planets.py's own Kepler bookkeeping, restated here only so the
 * harness can reproduce the solve and report its convergence as a diagnostic.
 * The library keeps its solve private in src/sky/planets.c, so the harness
 * recovers the mean anomaly and eccentricity of each body from the public
 * heliocentric state and iterates the same four lines in float. */
#define HARNESS_MU_SUN_AU3_PER_DAY2 0.00029591220828572624 /* double: the model constant */
#define HARNESS_J2000_JD 2451545.0 /* the J2000 epoch, the speed-advance base instant */
#define HARNESS_KEPLER_CONVERGENCE_RADIANS 1e-6f
#define HARNESS_KEPLER_MAX_ITERATIONS 10
#define HARNESS_TWO_PI 6.283185307179586 /* double: the angle a mean anomaly wraps over */

/* Where the worst-error table is written, as the bead specifies. */
#define WORST_ERROR_REPORT "build/worst_errors.txt"

#define MAX_QUANTITIES 64

static int total_checks;
static int total_failures;

/* One banded quantity of the committed contract, with the worst error the
 * harness saw for it over every instant, body and site. */
struct Quantity {
    const char *field;
    double band;
    int relative; /* the band is a fraction of the committed value */
    double worst;
    int checks;
    int failures;
    const char *worst_site;
    const char *worst_instant;
    char worst_body[40];
};

static struct Quantity quantities[MAX_QUANTITIES];
static int quantity_count;

/* One comparing table of the generated header: which unit it bands in, and
 * whether the band is absolute or relative. */
struct BandTable {
    const SkyTolerance *table;
    size_t count;
    const char *unit;
    int relative;
};

static int band_tables(const struct BandTable **out_tables) {
    static const struct BandTable tables[] = {
        {SKY_TOLERANCES_DEGREES, TOLERANCE_COUNT(SKY_TOLERANCES_DEGREES), "degrees", 0},
        {SKY_TOLERANCES_HOURS, TOLERANCE_COUNT(SKY_TOLERANCES_HOURS), "hours", 0},
        {SKY_TOLERANCES_DAYS, TOLERANCE_COUNT(SKY_TOLERANCES_DAYS), "days", 0},
        {SKY_TOLERANCES_RELATIVE, TOLERANCE_COUNT(SKY_TOLERANCES_RELATIVE), "relative", 1},
        {SKY_TOLERANCES_UNITLESS, TOLERANCE_COUNT(SKY_TOLERANCES_UNITLESS), "unitless", 0},
    };
    *out_tables = tables;
    return (int)(sizeof(tables) / sizeof(tables[0]));
}

/* The published band of one field, read out of the generated header.  A field
 * the header does not band is a harness bug, not a comparison: stop loudly. */
static struct Quantity *quantity_of(const char *field) {
    for (int i = 0; i < quantity_count; ++i) {
        if (strcmp(quantities[i].field, field) == 0) {
            return &quantities[i];
        }
    }

    const struct BandTable *tables;
    const int table_count = band_tables(&tables);
    for (int t = 0; t < table_count; ++t) {
        for (size_t i = 0; i < tables[t].count; ++i) {
            if (strcmp(tables[t].table[i].field, field) != 0) {
                continue;
            }
            if (quantity_count == MAX_QUANTITIES) {
                fprintf(stderr, "harness: no room for the quantity %s\n", field);
                exit(2);
            }
            struct Quantity *quantity = &quantities[quantity_count++];
            quantity->field = field;
            quantity->band = tables[t].table[i].value;
            quantity->relative = tables[t].relative;
            quantity->worst = 0.0;
            quantity->checks = 0;
            quantity->failures = 0;
            quantity->worst_site = "-";
            quantity->worst_instant = "-";
            snprintf(quantity->worst_body, sizeof(quantity->worst_body), "-");
            return quantity;
        }
    }

    fprintf(stderr, "harness: the generated header has no band for %s\n", field);
    exit(2);
}

static double abs_delta(double a, double b) {
    return (a > b) ? (a - b) : (b - a);
}

/* The error of one comparison: absolute in the field's own unit, or relative to
 * the committed value for the fields the header bands as a fraction. */
static double comparison_error(const struct Quantity *quantity, double got, double expected) {
    const double delta = abs_delta(got, expected);
    if (!quantity->relative) {
        return delta;
    }
    /* A committed value of exactly zero has no relative scale; the absolute
     * difference is the only meaningful one, and no committed distance is zero. */
    return (expected == 0.0) ? delta : delta / abs_delta(expected, 0.0);
}

static void check_numeric(const char *field, const char *site_label, const char *instant,
                          const char *body, double got, double expected) {
    struct Quantity *slot = quantity_of(field);
    const double error = comparison_error(slot, got, expected);

    total_checks += 1;
    slot->checks += 1;
    if (error > slot->worst) {
        slot->worst = error;
        slot->worst_site = site_label;
        slot->worst_instant = instant;
        snprintf(slot->worst_body, sizeof(slot->worst_body), "%s", (body != NULL) ? body : "-");
    }
    if (error > slot->band) {
        slot->failures += 1;
        total_failures += 1;
        printf("FAIL field %s instant %s body %s site %s got %.6f expected %.6f band %.1e error %.1e\n",
               field, instant, (body != NULL) ? body : "-", site_label, got, expected,
               slot->band, error);
    }
}

static void check_string(const char *field, const char *site_label, const char *instant,
                         const char *body, const char *got, const char *expected) {
    total_checks += 1;
    if (strcmp(got, expected) == 0) {
        return;
    }
    total_failures += 1;
    printf("FAIL field %s instant %s body %s site %s got %s expected %s band exact\n",
           field, instant, (body != NULL) ? body : "-", site_label, got, expected);
}

/* One site to run every instant at, with the committed columns it commits.  A
 * NULL column means the header does not commit that field at that site, which
 * is how the cross-check (positions only) differs from Beacon. */
struct RunSite {
    const char *label;
    struct sky_observer observer;
    const double *jd;
    const double *gmst_hours;
    const double *lst_hours;
    const char *const *twilight_class;
    const double *twilight_sun_altitude_degrees;
    const double *sun_altitude_degrees;
    const double *sun_azimuth_degrees;
    const double *sun_dec_degrees;
    const double *sun_ra_hours;
    const double *sun_distance_au;
    const double *moon_altitude_degrees;
    const double *moon_azimuth_degrees;
    const double *moon_dec_degrees;
    const double *moon_ra_hours;
    const double *moon_distance_km;
    const double *moon_parallax_degrees;
    const double *moon_phase_angle_degrees;
    const double *moon_illuminated_fraction;
    const double *moon_age_days;
    const char *const *moon_phase_name;
    const double *planets_altitude_degrees;
    const double *planets_azimuth_degrees;
    const double *planets_dec_degrees;
    const double *planets_ra_hours;
    const double *planets_distance_au;
    const double *stars_altitude_degrees;
    const double *stars_azimuth_degrees;
    const double *stars_dec_degrees;
    const double *stars_ra_hours;
    const double *stars_vmag;
};

static struct RunSite beacon_site(void) {
    struct RunSite site;
    site.label = "beacon"; /* SKY_OBSERVER_NAME, printed as a line of its own */
    site.observer = SKY_OBSERVER_BEACON;
    site.jd = SKY_JD;
    site.gmst_hours = SKY_GMST_HOURS;
    site.lst_hours = SKY_LST_HOURS;
    site.twilight_class = SKY_TWILIGHT_CLASS;
    site.twilight_sun_altitude_degrees = SKY_TWILIGHT_SUN_ALTITUDE_DEGREES;
    site.sun_altitude_degrees = SKY_SUN_ALTITUDE_DEGREES;
    site.sun_azimuth_degrees = SKY_SUN_AZIMUTH_DEGREES;
    site.sun_dec_degrees = SKY_SUN_DEC_DEGREES;
    site.sun_ra_hours = SKY_SUN_RA_HOURS;
    site.sun_distance_au = SKY_SUN_DISTANCE_AU;
    site.moon_altitude_degrees = SKY_MOON_ALTITUDE_DEGREES;
    site.moon_azimuth_degrees = SKY_MOON_AZIMUTH_DEGREES;
    site.moon_dec_degrees = SKY_MOON_DEC_DEGREES;
    site.moon_ra_hours = SKY_MOON_RA_HOURS;
    site.moon_distance_km = SKY_MOON_DISTANCE_KM;
    site.moon_parallax_degrees = SKY_MOON_PARALLAX_DEGREES;
    site.moon_phase_angle_degrees = SKY_MOON_PHASE_ANGLE_DEGREES;
    site.moon_illuminated_fraction = SKY_MOON_ILLUMINATED_FRACTION;
    site.moon_age_days = SKY_MOON_AGE_DAYS;
    site.moon_phase_name = SKY_MOON_PHASE_NAME;
    site.planets_altitude_degrees = SKY_PLANETS_ALTITUDE_DEGREES;
    site.planets_azimuth_degrees = SKY_PLANETS_AZIMUTH_DEGREES;
    site.planets_dec_degrees = SKY_PLANETS_DEC_DEGREES;
    site.planets_ra_hours = SKY_PLANETS_RA_HOURS;
    site.planets_distance_au = SKY_PLANETS_DISTANCE_AU;
    site.stars_altitude_degrees = SKY_STARS_ALTITUDE_DEGREES;
    site.stars_azimuth_degrees = SKY_STARS_AZIMUTH_DEGREES;
    site.stars_dec_degrees = SKY_STARS_DEC_DEGREES;
    site.stars_ra_hours = SKY_STARS_RA_HOURS;
    site.stars_vmag = SKY_STARS_VMAG;
    return site;
}

static struct RunSite cross_check_site(int index) {
    const SkySite *committed = &SKY_SITE_XCHECK_SITES[index];
    const int arctic = (strcmp(committed->key, "arctic") == 0);
    const int antarctic = (strcmp(committed->key, "antarctic") == 0);
    struct RunSite site = beacon_site();

    if (!arctic && !antarctic) {
        fprintf(stderr, "harness: cross-check site %d has the key %s, which names no array set\n",
                index, committed->key);
        exit(2);
    }
    site.label = committed->key;
    site.observer.latitude_degrees = (float)committed->latitude_degrees;
    site.observer.longitude_degrees = (float)committed->longitude_degrees;
    site.observer.elevation_m = (float)committed->elevation_m;
    if (arctic) {
        site.jd = SKY_SITE_XCHECK_ARCTIC_JD;
        site.gmst_hours = SKY_SITE_XCHECK_ARCTIC_GMST_HOURS;
        site.lst_hours = SKY_SITE_XCHECK_ARCTIC_LST_HOURS;
        site.twilight_class = SKY_SITE_XCHECK_ARCTIC_TWILIGHT_CLASS;
        site.sun_altitude_degrees = SKY_SITE_XCHECK_ARCTIC_SUN_ALTITUDE_DEGREES;
        site.sun_azimuth_degrees = SKY_SITE_XCHECK_ARCTIC_SUN_AZIMUTH_DEGREES;
        site.sun_dec_degrees = SKY_SITE_XCHECK_ARCTIC_SUN_DEC_DEGREES;
        site.sun_ra_hours = SKY_SITE_XCHECK_ARCTIC_SUN_RA_HOURS;
        site.sun_distance_au = SKY_SITE_XCHECK_ARCTIC_SUN_DISTANCE_AU;
        site.moon_altitude_degrees = SKY_SITE_XCHECK_ARCTIC_MOON_ALTITUDE_DEGREES;
        site.moon_azimuth_degrees = SKY_SITE_XCHECK_ARCTIC_MOON_AZIMUTH_DEGREES;
        site.moon_dec_degrees = SKY_SITE_XCHECK_ARCTIC_MOON_DEC_DEGREES;
        site.moon_ra_hours = SKY_SITE_XCHECK_ARCTIC_MOON_RA_HOURS;
        site.moon_distance_km = SKY_SITE_XCHECK_ARCTIC_MOON_DISTANCE_KM;
        site.moon_parallax_degrees = SKY_SITE_XCHECK_ARCTIC_MOON_PARALLAX_DEGREES;
        site.planets_altitude_degrees = SKY_SITE_XCHECK_ARCTIC_PLANETS_ALTITUDE_DEGREES;
        site.planets_azimuth_degrees = SKY_SITE_XCHECK_ARCTIC_PLANETS_AZIMUTH_DEGREES;
        site.planets_dec_degrees = SKY_SITE_XCHECK_ARCTIC_PLANETS_DEC_DEGREES;
        site.planets_ra_hours = SKY_SITE_XCHECK_ARCTIC_PLANETS_RA_HOURS;
        site.planets_distance_au = SKY_SITE_XCHECK_ARCTIC_PLANETS_DISTANCE_AU;
        site.stars_altitude_degrees = SKY_SITE_XCHECK_ARCTIC_STARS_ALTITUDE_DEGREES;
        site.stars_azimuth_degrees = SKY_SITE_XCHECK_ARCTIC_STARS_AZIMUTH_DEGREES;
        site.stars_dec_degrees = SKY_SITE_XCHECK_ARCTIC_STARS_DEC_DEGREES;
        site.stars_ra_hours = SKY_SITE_XCHECK_ARCTIC_STARS_RA_HOURS;
    } else {
        site.jd = SKY_SITE_XCHECK_ANTARCTIC_JD;
        site.gmst_hours = SKY_SITE_XCHECK_ANTARCTIC_GMST_HOURS;
        site.lst_hours = SKY_SITE_XCHECK_ANTARCTIC_LST_HOURS;
        site.twilight_class = SKY_SITE_XCHECK_ANTARCTIC_TWILIGHT_CLASS;
        site.sun_altitude_degrees = SKY_SITE_XCHECK_ANTARCTIC_SUN_ALTITUDE_DEGREES;
        site.sun_azimuth_degrees = SKY_SITE_XCHECK_ANTARCTIC_SUN_AZIMUTH_DEGREES;
        site.sun_dec_degrees = SKY_SITE_XCHECK_ANTARCTIC_SUN_DEC_DEGREES;
        site.sun_ra_hours = SKY_SITE_XCHECK_ANTARCTIC_SUN_RA_HOURS;
        site.sun_distance_au = SKY_SITE_XCHECK_ANTARCTIC_SUN_DISTANCE_AU;
        site.moon_altitude_degrees = SKY_SITE_XCHECK_ANTARCTIC_MOON_ALTITUDE_DEGREES;
        site.moon_azimuth_degrees = SKY_SITE_XCHECK_ANTARCTIC_MOON_AZIMUTH_DEGREES;
        site.moon_dec_degrees = SKY_SITE_XCHECK_ANTARCTIC_MOON_DEC_DEGREES;
        site.moon_ra_hours = SKY_SITE_XCHECK_ANTARCTIC_MOON_RA_HOURS;
        site.moon_distance_km = SKY_SITE_XCHECK_ANTARCTIC_MOON_DISTANCE_KM;
        site.moon_parallax_degrees = SKY_SITE_XCHECK_ANTARCTIC_MOON_PARALLAX_DEGREES;
        site.planets_altitude_degrees = SKY_SITE_XCHECK_ANTARCTIC_PLANETS_ALTITUDE_DEGREES;
        site.planets_azimuth_degrees = SKY_SITE_XCHECK_ANTARCTIC_PLANETS_AZIMUTH_DEGREES;
        site.planets_dec_degrees = SKY_SITE_XCHECK_ANTARCTIC_PLANETS_DEC_DEGREES;
        site.planets_ra_hours = SKY_SITE_XCHECK_ANTARCTIC_PLANETS_RA_HOURS;
        site.planets_distance_au = SKY_SITE_XCHECK_ANTARCTIC_PLANETS_DISTANCE_AU;
        site.stars_altitude_degrees = SKY_SITE_XCHECK_ANTARCTIC_STARS_ALTITUDE_DEGREES;
        site.stars_azimuth_degrees = SKY_SITE_XCHECK_ANTARCTIC_STARS_AZIMUTH_DEGREES;
        site.stars_dec_degrees = SKY_SITE_XCHECK_ANTARCTIC_STARS_DEC_DEGREES;
        site.stars_ra_hours = SKY_SITE_XCHECK_ANTARCTIC_STARS_RA_HOURS;
    }

    /* The cross-check commits the geometry only: no separate twilight altitude
     * column, no lunar phase bookkeeping and no magnitudes, none of which
     * depend on the site. */
    site.twilight_sun_altitude_degrees = NULL;
    site.moon_phase_angle_degrees = NULL;
    site.moon_illuminated_fraction = NULL;
    site.moon_age_days = NULL;
    site.moon_phase_name = NULL;
    site.stars_vmag = NULL;
    return site;
}

static void check_committed(const char *field, const struct RunSite *site, const char *instant,
                            const char *body, const double *committed, int index, double got) {
    if (committed == NULL) {
        return;
    }
    check_numeric(field, site->label, instant, body, got, committed[index]);
}

/* Every committed field of one instant at one site, the frame built through
 * sky_time_build and therefore through skytime_jd_from_utc on the calendar
 * components of the header. */
static void run_instant(const struct RunSite *site, int instant) {
    const SkyInstant *entry = &SKY_INSTANTS[instant];
    const char *instant_label = SKY_INSTANT_STRINGS[instant];
    struct sky_time frame;
    sky_time_build(entry->year, entry->month, entry->day, entry->hour, entry->minute,
                   entry->second, &site->observer, &frame);

    check_committed("jd", site, instant_label, "-", site->jd, instant, frame.jd);
    check_committed("gmst_hours", site, instant_label, "-", site->gmst_hours, instant,
                    frame.gmst_hours);
    check_committed("lst_hours", site, instant_label, "-", site->lst_hours, instant,
                    frame.lst_hours);

    for (int star = 0; star < STAR_COUNT; ++star) {
        char body[40];
        snprintf(body, sizeof(body), "hr %d", SKY_STAR_INPUT_HRS[star]);
        const int slot = SKY_STAR_INDEX(instant, star);
        struct sky_radec place;
        sky_precess((float)SKY_STAR_INPUT_RA_HOURS[star], (float)SKY_STAR_INPUT_DEC_DEGREES[star],
                    &frame, &place);
        const struct sky_altaz horizon =
            sky_altaz_from_equatorial(place.ra_hours, place.dec_degrees, &frame, &site->observer);
        check_committed("stars.ra_hours", site, instant_label, body, site->stars_ra_hours, slot,
                        place.ra_hours);
        check_committed("stars.dec_degrees", site, instant_label, body, site->stars_dec_degrees,
                        slot, place.dec_degrees);
        check_committed("stars.altitude_degrees", site, instant_label, body,
                        site->stars_altitude_degrees, slot, horizon.altitude_degrees);
        check_committed("stars.azimuth_degrees", site, instant_label, body,
                        site->stars_azimuth_degrees, slot, horizon.azimuth_degrees);
        check_committed("stars.vmag", site, instant_label, body, site->stars_vmag, slot,
                        SKY_STAR_INPUT_VMAG[star]);
    }

    const struct sky_radec sun = sky_sun_apparent_position(&frame);
    const float sun_altitude = sky_sun_altitude(&frame, &site->observer);
    const struct sky_altaz sun_horizon =
        sky_altaz_from_equatorial(sun.ra_hours, sun.dec_degrees, &frame, &site->observer);
    check_committed("sun.ra_hours", site, instant_label, "sun", site->sun_ra_hours, instant,
                    sun.ra_hours);
    check_committed("sun.dec_degrees", site, instant_label, "sun", site->sun_dec_degrees, instant,
                    sun.dec_degrees);
    check_committed("sun.altitude_degrees", site, instant_label, "sun", site->sun_altitude_degrees,
                    instant, sun_altitude);
    check_committed("sun.azimuth_degrees", site, instant_label, "sun", site->sun_azimuth_degrees,
                    instant, sun_horizon.azimuth_degrees);
    check_committed("sun.distance_au", site, instant_label, "sun", site->sun_distance_au, instant,
                    sky_sun_distance_au(&frame));
    check_committed("twilight.sun_altitude_degrees", site, instant_label, "sun",
                    site->twilight_sun_altitude_degrees, instant, sun_altitude);
    check_string("twilight.class", site->label, instant_label, "sun",
                 sky_twilight_class_at(&frame, &site->observer), site->twilight_class[instant]);

    const struct sky_radec moon = sky_moon_geocentric_position(&frame);
    const struct sky_altaz moon_horizon = sky_moon_altaz(&frame, &site->observer);
    check_committed("moon.ra_hours", site, instant_label, "moon", site->moon_ra_hours, instant,
                    moon.ra_hours);
    check_committed("moon.dec_degrees", site, instant_label, "moon", site->moon_dec_degrees,
                    instant, moon.dec_degrees);
    check_committed("moon.altitude_degrees", site, instant_label, "moon",
                    site->moon_altitude_degrees, instant, moon_horizon.altitude_degrees);
    check_committed("moon.azimuth_degrees", site, instant_label, "moon",
                    site->moon_azimuth_degrees, instant, moon_horizon.azimuth_degrees);
    check_committed("moon.distance_km", site, instant_label, "moon", site->moon_distance_km,
                    instant, sky_moon_distance_km(&frame));
    check_committed("moon.parallax_degrees", site, instant_label, "moon",
                    site->moon_parallax_degrees, instant, sky_moon_parallax_degrees(&frame));
    check_committed("moon.phase_angle_degrees", site, instant_label, "moon",
                    site->moon_phase_angle_degrees, instant, sky_moon_phase_angle_degrees(&frame));
    check_committed("moon.illuminated_fraction", site, instant_label, "moon",
                    site->moon_illuminated_fraction, instant, sky_moon_illuminated_fraction(&frame));
    check_committed("moon.age_days", site, instant_label, "moon", site->moon_age_days, instant,
                    sky_moon_age_days(&frame));
    if (site->moon_phase_name != NULL) {
        check_string("moon.phase_name", site->label, instant_label, "moon",
                     sky_moon_phase_name(&frame), site->moon_phase_name[instant]);
    }

    for (int planet = 0; planet < PLANET_COUNT; ++planet) {
        const char *name = SKY_PLANET_NAMES[planet];
        const int slot = SKY_PLANET_INDEX(instant, planet);
        const struct sky_radec place = sky_planet_geocentric_radec(name, &frame);
        const struct sky_altaz horizon = sky_planet_altaz(name, &frame, &site->observer);
        struct sky_geocentric geocentric;
        sky_geocentric_state_vector(name, &frame, &geocentric);
        check_committed("planets.ra_hours", site, instant_label, name, site->planets_ra_hours, slot,
                        place.ra_hours);
        check_committed("planets.dec_degrees", site, instant_label, name,
                        site->planets_dec_degrees, slot, place.dec_degrees);
        check_committed("planets.altitude_degrees", site, instant_label, name,
                        site->planets_altitude_degrees, slot, horizon.altitude_degrees);
        check_committed("planets.azimuth_degrees", site, instant_label, name,
                        site->planets_azimuth_degrees, slot, horizon.azimuth_degrees);
        check_committed("planets.distance_au", site, instant_label, name,
                        site->planets_distance_au, slot, geocentric.distance_au);
    }
}

/* ---------------------------------------------------------------------------
 * Kepler diagnostics.  src/sky/planets.c keeps its solve private, so the
 * harness recovers each body's mean anomaly and eccentricity from the public
 * heliocentric state (a, e and E from the position and velocity of the focus,
 * M = E - e sin E) and then iterates the same Newton correction in float.  What
 * it reports is the convergence the library's solve runs in, per body, over the
 * 20 committed instants -- a diagnostic the harness prints, never a pass/fail
 * branch it takes.
 * ------------------------------------------------------------------------- */

struct KeplerObservation {
    int valid;
    int iterations;
    double residual_radians;
};

static struct KeplerObservation observe_kepler(const char *name, const struct sky_time *frame) {
    struct sky_state state;
    sky_heliocentric_state_vector(name, frame, &state);

    const double x = state.x_au, y = state.y_au, z = state.z_au;
    const double vx = state.vx_au_per_day, vy = state.vy_au_per_day, vz = state.vz_au_per_day;
    const double radius = sqrt(x * x + y * y + z * z);
    const double speed_squared = vx * vx + vy * vy + vz * vz;
    const double hx = y * vz - z * vy, hy = z * vx - x * vz, hz = x * vy - y * vx;
    const double h_squared = hx * hx + hy * hy + hz * hz;

    struct KeplerObservation observation;
    observation.valid = 0;
    observation.iterations = 0;
    observation.residual_radians = 0.0;

    /* Vis-viva for the semi-major axis and |h|^2 / mu for the semi-latus rectum. */
    const double inverse_axis = 2.0 / radius - speed_squared / HARNESS_MU_SUN_AU3_PER_DAY2;
    if (!(inverse_axis > 0.0) || !(h_squared > 0.0)) {
        return observation;
    }
    const double semi_major_axis = 1.0 / inverse_axis;
    const double semi_latus_rectum = h_squared / HARNESS_MU_SUN_AU3_PER_DAY2;
    double eccentricity_squared = 1.0 - semi_latus_rectum / semi_major_axis;
    if (eccentricity_squared < 0.0) {
        eccentricity_squared = 0.0;
    }
    const double eccentricity = sqrt(eccentricity_squared);
    if (!(eccentricity < 1.0)) {
        return observation;
    }

    double eccentric_anomaly;
    if (eccentricity < 1e-9) {
        eccentric_anomaly = atan2(y, x);
    } else {
        const double radial_velocity = x * vx + y * vy + z * vz;
        eccentric_anomaly = atan2(radial_velocity / (eccentricity * sqrt(HARNESS_MU_SUN_AU3_PER_DAY2 * semi_major_axis)),
                                  1.0 - radius / semi_major_axis);
    }
    if (eccentric_anomaly < 0.0) {
        eccentric_anomaly += 2.0 * HARNESS_TWO_PI;
    }
    double mean_anomaly = eccentric_anomaly - eccentricity * sin(eccentric_anomaly);
    while (mean_anomaly < 0.0) {
        mean_anomaly += 2.0 * HARNESS_TWO_PI;
    }
    while (mean_anomaly >= 2.0 * HARNESS_TWO_PI) {
        mean_anomaly -= 2.0 * HARNESS_TWO_PI;
    }

    /* The library's four Newton lines, in float, from the same Meeus start. */
    const float anomaly_start = (float)mean_anomaly;
    const float ecc = (float)eccentricity;
    float anomaly = anomaly_start + ecc * sky_sinf(anomaly_start);
    int iterations = 0;
    double residual = anomaly - ecc * sky_sinf(anomaly) - anomaly_start;
    while (iterations < HARNESS_KEPLER_MAX_ITERATIONS && fabs(residual) >= HARNESS_KEPLER_CONVERGENCE_RADIANS) {
        const float derivative = 1.0f - ecc * sky_cosf(anomaly);
        anomaly -= (float)(residual / derivative);
        ++iterations;
        residual = anomaly - ecc * sky_sinf(anomaly) - anomaly_start;
    }

    observation.valid = 1;
    observation.iterations = iterations;
    observation.residual_radians = fabs(residual);
    return observation;
}

static void print_kepler_diagnostics(void) {
    printf("kepler diagnostics: harness solve of E - e sin E = M on the mean anomaly\n");
    printf("recovered from sky_heliocentric_state_vector, bound %.1e rad, cap %d\n",
           (double)HARNESS_KEPLER_CONVERGENCE_RADIANS, HARNESS_KEPLER_MAX_ITERATIONS);

    const struct RunSite beacon = beacon_site();
    int overall_iterations = 0;
    double overall_residual = 0.0;

    for (int planet = 0; planet < PLANET_COUNT; ++planet) {
        const char *name = SKY_PLANET_NAMES[planet];
        int max_iterations = 0;
        double max_residual = 0.0;
        int solves = 0;

        for (int instant = 0; instant < INSTANT_COUNT; ++instant) {
            struct sky_time frame;
            sky_time_build(SKY_INSTANTS[instant].year, SKY_INSTANTS[instant].month,
                           SKY_INSTANTS[instant].day, SKY_INSTANTS[instant].hour,
                           SKY_INSTANTS[instant].minute, SKY_INSTANTS[instant].second,
                           &beacon.observer, &frame);
            const struct KeplerObservation observation = observe_kepler(name, &frame);
            if (!observation.valid) {
                printf("kepler %s unresolved state at %s\n", name, SKY_INSTANT_STRINGS[instant]);
                continue;
            }
            solves += 1;
            if (observation.iterations > max_iterations) {
                max_iterations = observation.iterations;
            }
            if (observation.residual_radians > max_residual) {
                max_residual = observation.residual_radians;
            }
        }

        printf("kepler %s solves %d max_iterations %d final_residual %.3e\n", name, solves,
               max_iterations, max_residual);
        if (max_iterations > overall_iterations) {
            overall_iterations = max_iterations;
        }
        if (max_residual > overall_residual) {
            overall_residual = max_residual;
        }
    }

    printf("kepler worst max_iterations %d worst final_residual %.3e\n", overall_iterations,
           overall_residual);
}

/* ---------------------------------------------------------------------------
 * The time-speed ladder and its clamped JD advance (N64P-8).  These rows are
 * arithmetic identities rather than committed vectors, so they carry no
 * published band from the generated header: every expectation is derived here
 * from plain arithmetic -- speed * delta_seconds / 86400 -- at the bead's
 * 1e-9 day tolerance, and tests/test_sky_time.py re-derives the same
 * expectations and checks the rows this section prints against them.
 * ------------------------------------------------------------------------- */

#define SPEED_RUNG_COUNT ((int)(sizeof(skytime_speed_steps) / sizeof((skytime_speed_steps)[0])))
#define SPEED_FRAME_SECONDS (1.0f / 60.0f)
#define SPEED_TOLERANCE_DAYS 1e-9

/* The DE421 window the advance clamps to: JD 2415020.5 (1900-01-01) through
 * 2469807.5 (2050-01-01), the range the committed element table was fitted
 * to, as src/sky/sky.h's RANGE calendar names it. */
#define SPEED_MIN_JD 2415020.5
#define SPEED_MAX_JD 2469807.5

static int speed_checks;
static int speed_failures;

/* One failed ladder row: exact comparisons carry no band, day comparisons do. */
static void speed_fail(const char *row, double got, double expected, double band) {
    speed_failures += 1;
    if (band < 0.0) {
        printf("FAIL field %s got %.17g expected %.17g band exact\n", row, got, expected);
    } else {
        printf("FAIL field %s got %.17g expected %.17g band %.1e error %.3e\n",
               row, got, expected, band, abs_delta(got, expected));
    }
}

static void speed_check_exact(const char *row, double got, double expected) {
    speed_checks += 1;
    if (got != expected) {
        speed_fail(row, got, expected, -1.0);
    }
}

static void speed_check_days(const char *row, double got, double expected) {
    speed_checks += 1;
    if (abs_delta(got, expected) > SPEED_TOLERANCE_DAYS) {
        speed_fail(row, got, expected, SPEED_TOLERANCE_DAYS);
    }
}

static void run_speed_ladder_checks(void) {
    printf("speed ladder count %d\n", SPEED_RUNG_COUNT);
    speed_check_exact("speed ladder count", (double)SPEED_RUNG_COUNT, 4.0);

    /* The ladder values, from plain arithmetic: 1x, 60x, 600x, 3600x. */
    static const double expected_rungs[4] = {1.0, 60.0, 600.0, 3600.0};
    for (int rung = 0; rung < SPEED_RUNG_COUNT; ++rung) {
        const double value = (double)skytime_speed_steps[rung];
        printf("speed ladder rung %d %.17g\n", rung, value);
        char row[64];
        snprintf(row, sizeof(row), "speed ladder rung %d value", rung);
        speed_check_exact(row, value, expected_rungs[rung]);
    }

    /* One press is one rung: up from the 3600x rung stays at 3600x, down from
     * the 1x rung stays at 1x, and direction 0 leaves the rung alone. */
    static const int steps[][3] = {
        {0, 1, 1}, {1, 1, 2}, {2, 1, 3}, {3, 1, 3},
        {3, -1, 2}, {2, -1, 1}, {1, -1, 0}, {0, -1, 0},
        {0, 0, 0}, {2, 0, 2},
    };
    for (size_t i = 0; i < sizeof(steps) / sizeof(steps[0]); ++i) {
        const int from = steps[i][0];
        const int direction = steps[i][1];
        const int expected = steps[i][2];
        const int next = skytime_speed_index_step(from, direction);
        printf("speed step from %d dir %d to %d\n", from, direction, next);
        char row[64];
        snprintf(row, sizeof(row), "speed step from %d dir %d", from, direction);
        speed_check_exact(row, (double)next, (double)expected);
    }

    /* No index or direction escapes the ladder: every input steps into 0..3. */
    int step_violations = 0;
    for (int index = -8; index <= 8; ++index) {
        for (int direction = -1; direction <= 1; ++direction) {
            const int next = skytime_speed_index_step(index, direction);
            if (next < 0 || next > 3) {
                step_violations += 1;
            }
        }
    }
    printf("speed step sweep violations %d\n", step_violations);
    speed_check_exact("speed step sweep violations", (double)step_violations, 0.0);

    /* The advance over one 1/60 s frame at each rung: the day delta is
     * speed * (1/60) / 86400, derived here from plain arithmetic in double.
     * The base sits well inside the DE421 window so no clamp interferes, and
     * a positive expected delta with a 1e-9 band also proves the advance only
     * ever moves forward. */
    const double base_jd = HARNESS_J2000_JD;
    for (int rung = 0; rung < SPEED_RUNG_COUNT; ++rung) {
        const float speed = skytime_speed_steps[rung];
        const double advanced =
            skytime_advance_jd(base_jd, speed, SPEED_FRAME_SECONDS, SPEED_MIN_JD, SPEED_MAX_JD);
        const double delta = advanced - base_jd;
        const double expected = (double)speed * (1.0 / 60.0) / 86400.0;
        printf("speed advance rung %d delta %.17g\n", rung, delta);
        char row[64];
        snprintf(row, sizeof(row), "speed advance rung %d delta", rung);
        speed_check_days(row, delta, expected);
    }

    /* The clock sticks at the DE421 bounds: an advance that would pass a
     * bound returns the bound exactly, from on the bound or from beyond it. */
    const double at_max =
        skytime_advance_jd(SPEED_MAX_JD, 3600.0f, 1.0f, SPEED_MIN_JD, SPEED_MAX_JD);
    printf("speed clamp at max returned %.17g bound %.17g\n", at_max, SPEED_MAX_JD);
    speed_check_exact("speed clamp at max", at_max, SPEED_MAX_JD);

    const double past_max =
        skytime_advance_jd(SPEED_MAX_JD + 100.0, 1.0f, 1.0f, SPEED_MIN_JD, SPEED_MAX_JD);
    printf("speed clamp past max returned %.17g bound %.17g\n", past_max, SPEED_MAX_JD);
    speed_check_exact("speed clamp past max", past_max, SPEED_MAX_JD);

    const double past_min =
        skytime_advance_jd(SPEED_MIN_JD - 100.0, 3600.0f, 1.0f, SPEED_MIN_JD, SPEED_MAX_JD);
    printf("speed clamp past min returned %.17g bound %.17g\n", past_min, SPEED_MIN_JD);
    speed_check_exact("speed clamp past min", past_min, SPEED_MIN_JD);

    /* No call ever returns out of range: stepping every rung upward from the
     * lower bound -- far past both bounds and on -- never leaves [min, max]. */
    for (int rung = 0; rung < SPEED_RUNG_COUNT; ++rung) {
        double jd = SPEED_MIN_JD;
        int violations = 0;
        for (int step = 0; step < 4000; ++step) {
            jd = skytime_advance_jd(jd, skytime_speed_steps[rung], 10000.0f,
                                    SPEED_MIN_JD, SPEED_MAX_JD);
            if (jd < SPEED_MIN_JD || jd > SPEED_MAX_JD) {
                violations += 1;
            }
        }
        printf("speed range sweep rung %d violations %d\n", rung, violations);
        char row[64];
        snprintf(row, sizeof(row), "speed range sweep rung %d violations", rung);
        speed_check_exact(row, (double)violations, 0.0);
    }

    /* The running clock's own shape near the upper bound: the repeated 3600x
     * advances a frame at the top rung makes -- one minute of simulated time
     * per 1/60 s frame, 3600 x (1/60) / 86400 days -- from a few days below
     * the 2050 bound, carried past the bound and on: 12000 frames cover
     * 8.33 days, past the 7.5 days that separate the start from the bound,
     * so the clock sticks with frames to spare.  Every result stays inside
     * the DE421 window and the clock sticks at the max bound exactly: the
     * stuck instant the ROM keeps displaying, with no out-of-range call and
     * no wrap (docs/specs/N64P-8-prd.yaml's reliability constraint, interview
     * Q02).  The expectation is plain arithmetic again -- the bound itself --
     * so the row needs no committed vector or oracle. */
    double near_max_jd = 2469800.0; /* 2049-12-24, days below the 2050 bound */
    int near_max_violations = 0;
    for (int step = 0; step < 12000; ++step) {
        near_max_jd = skytime_advance_jd(near_max_jd, 3600.0f, SPEED_FRAME_SECONDS,
                                         SPEED_MIN_JD, SPEED_MAX_JD);
        if (near_max_jd < SPEED_MIN_JD || near_max_jd > SPEED_MAX_JD) {
            near_max_violations += 1;
        }
    }
    printf("speed 3600x from near 2050 violations %d stuck %.17g bound %.17g\n",
           near_max_violations, near_max_jd, SPEED_MAX_JD);
    speed_check_exact("speed 3600x near-2050 violations",
                      (double)near_max_violations, 0.0);
    speed_check_exact("speed 3600x near-2050 stuck at max", near_max_jd, SPEED_MAX_JD);

    printf("speed ladder checks %d failures %d\n", speed_checks, speed_failures);
    total_checks += speed_checks;
    total_failures += speed_failures;
}

/* ---------------------------------------------------------------------------
 * The JD-to-local readout rows (N64P-8 EPIC-1).  sky_local_time_from_jd is the
 * inverse of skytime_jd_from_local, so the rows walk three properties: nine
 * known local readings round-trip through the two directions back to the same
 * fields; the instants one hour and one second to either side of every
 * 2026-2030 DST transition convert to the civil reading the site's clock shows
 * then, on the correct offset side; and the two clamped DE421 bound JDs -- plus
 * the stuck instant skytime_advance_jd returns at the upper bound -- convert
 * without a garbage field.  The transition days are fixture data here, the
 * same way the committed vectors are: tests/test_sky_utc_c.py derives them
 * from skymodel.localtime's second_sunday_of_march and first_sunday_of_november
 * and checks every printed row against that derivation, so a day pasted wrong
 * here fails the Python gate even though it would round-trip inside this file.
 *
 * The readings and the expectations are exact: the fields are whole numbers
 * and the JDs are built from whole seconds, so a field comparison is a real
 * comparison and not a band.  The one tolerance is the re-conversion identity,
 * at the speed rows' 1e-9 days.
 * ------------------------------------------------------------------------- */

/* The re-conversion tolerance of the round-trip rows, in days: the same
 * 1e-9 the speed rows carry, far below the 1/86400 day of one second. */
#define JD_LOCAL_ROUNDTRIP_TOLERANCE_DAYS 1e-9

/* The DE421 bounds again under the readout's names: the JDs a stuck clock
 * sits at, which the clamp rows convert as given. */
#define JD_LOCAL_MIN_JD SPEED_MIN_JD
#define JD_LOCAL_MAX_JD SPEED_MAX_JD

struct JdLocalReading {
    const char *label;
    int year;
    int month;
    int day;
    int hour;
    int minute;
    int second;
    float base_offset_hours;
};

/* The nine round-trip readings: one per shape the conversion has to hold --
 * mid-window summer, a non-rule year, both sides of the spring-forward jump on
 * the start Sunday, the fold reading and the reading after the fall-back on the
 * end Sunday, a leap day inside the window, the last rule year with seconds,
 * and a session offset override outside the window. */
static const struct JdLocalReading JD_LOCAL_ROUNDTRIPS[] = {
    {"summer-evening", 2026, 7, 15, 21, 30, 0, -5.0f},
    {"winter-noon", 2025, 1, 15, 12, 0, 0, -5.0f},
    {"pre-jump", 2026, 3, 8, 1, 30, 0, -5.0f},
    {"post-jump", 2026, 3, 8, 3, 30, 0, -5.0f},
    {"fold", 2026, 11, 1, 1, 30, 0, -5.0f},
    {"post-fall", 2026, 11, 1, 2, 30, 0, -5.0f},
    {"leap-day", 2028, 2, 29, 12, 0, 0, -5.0f},
    {"last-rule-year", 2030, 6, 1, 8, 45, 30, -5.0f},
    {"session-override", 2026, 1, 15, 6, 0, 0, -8.0f},
};

struct JdLocalTransition {
    int year;
    int spring_month;
    int spring_day;
    int fall_month;
    int fall_day;
};

/* The 2026-2030 transition days: the second Sunday of March starts the window
 * and the first Sunday of November ends it, per skymodel.localtime's rule. */
static const struct JdLocalTransition JD_LOCAL_TRANSITIONS[] = {
    {2026, 3, 8, 11, 1},
    {2027, 3, 14, 11, 7},
    {2028, 3, 12, 11, 5},
    {2029, 3, 11, 11, 4},
    {2030, 3, 10, 11, 3},
};

/* The four deltas the adjacent rows walk: one hour and one second to either
 * side of the transition instant. */
static const int JD_LOCAL_DELTAS[] = {-3600, -1, 1, 3600};

/* The UTC hour each transition happens at: 02:00 local is 07:00 UTC on the
 * spring-forward Sunday (02:00 EST before the jump) and 06:00 UTC on the
 * fall-back Sunday (02:00 EDT before the turn-back), for every rule year. */
static int jd_local_transition_utc_hour(int spring) {
    return spring ? 7 : 6;
}

/* The civil reading the rule predicts delta seconds from a transition, in
 * (year, month, day, hour, minute, second) order: an hour or a second before
 * the spring-forward is the 01:xx hour that precedes the jump and an hour or a
 * second after it is the 03:00:01 / 04:00 hour the clock lands on; before the
 * fall-back is the fold hour on the DST side and after it is the 02:00 hour
 * standard, except one second after, when the clock's second pass through the
 * fold reads 01:00:01. */
static void jd_local_expected_reading(const struct JdLocalTransition *transition,
                                      int spring, int delta_seconds, int out[6]) {
    out[0] = transition->year;
    out[1] = spring ? transition->spring_month : transition->fall_month;
    out[2] = spring ? transition->spring_day : transition->fall_day;
    if (delta_seconds < -1) {
        /* one hour before: the 01:00 hour either side of the rule reads */
        out[3] = 1;
        out[4] = 0;
        out[5] = 0;
    } else if (delta_seconds < 0) {
        /* one second before: 01:59:59, the last second of the fold or of the
         * hour before the jump */
        out[3] = 1;
        out[4] = 59;
        out[5] = 59;
    } else if (delta_seconds == 1) {
        /* one second after: the spring-forward lands the clock on 03:00:01
         * EDT; the fall-back lands it on the second pass, 01:00:01 EST */
        out[3] = spring ? 3 : 1;
        out[4] = 0;
        out[5] = 1;
    } else {
        /* one hour after: 04:00 EDT past the jump, 02:00 EST past the
         * turn-back */
        out[3] = spring ? 4 : 2;
        out[4] = 0;
        out[5] = 0;
    }
}

/* The offset the civil side implies at delta seconds from a transition, the
 * one the harness compares sky_us_eastern_offset_hours of the converted
 * fields against: standard before the spring-forward, DST after it, DST on the
 * fold side before the fall-back and standard an hour after it. */
static float jd_local_expected_offset(int spring, int delta_seconds) {
    if (spring) {
        return (delta_seconds < 0) ? -5.0f : -4.0f;
    }
    return (delta_seconds < 0) ? -4.0f : -5.0f;
}

static int jdlocal_checks;
static int jdlocal_failures;

static void jdlocal_check_field(const char *row, const char *name, int got,
                                int expected) {
    jdlocal_checks += 1;
    if (got != expected) {
        jdlocal_failures += 1;
        printf("FAIL field %s %s got %d expected %d band exact\n", row, name,
               got, expected);
    }
}

static void jdlocal_check_days(const char *row, double got, double expected) {
    jdlocal_checks += 1;
    if (abs_delta(got, expected) > JD_LOCAL_ROUNDTRIP_TOLERANCE_DAYS) {
        jdlocal_failures += 1;
        printf("FAIL field %s got %.17g expected %.17g band %.1e error %.3e\n",
               row, got, expected, JD_LOCAL_ROUNDTRIP_TOLERANCE_DAYS,
               abs_delta(got, expected));
    }
}

static void jdlocal_check_in_range(const char *row, const char *name, int value,
                                   int low, int high) {
    jdlocal_checks += 1;
    if (value < low || value > high) {
        jdlocal_failures += 1;
        printf("FAIL field %s %s got %d expected %d-%d band range\n", row, name,
               value, low, high);
    }
}

/* One round-trip row: the reading converts to a JD through
 * skytime_jd_from_local and back through sky_local_time_from_jd to the same
 * fields, and the fields convert back to the same JD. */
static void run_jd_local_roundtrip(const struct JdLocalReading *reading) {
    char row[96];
    snprintf(row, sizeof(row), "jd-to-local roundtrip %s", reading->label);
    struct sky_local_time in;
    in.year = reading->year;
    in.month = reading->month;
    in.day = reading->day;
    in.hour = reading->hour;
    in.minute = reading->minute;
    in.second = reading->second;
    const double jd = skytime_jd_from_local(&in, reading->base_offset_hours);
    struct sky_local_time out;
    sky_local_time_from_jd(jd, reading->base_offset_hours, &out);
    printf("jd-to-local roundtrip %s base %.1f jd %.12f fields %d-%d-%d %d:%d:%d\n",
           reading->label, (double)reading->base_offset_hours, jd, out.year,
           out.month, out.day, out.hour, out.minute, out.second);
    jdlocal_check_field(row, "year", out.year, reading->year);
    jdlocal_check_field(row, "month", out.month, reading->month);
    jdlocal_check_field(row, "day", out.day, reading->day);
    jdlocal_check_field(row, "hour", out.hour, reading->hour);
    jdlocal_check_field(row, "minute", out.minute, reading->minute);
    jdlocal_check_field(row, "second", out.second, reading->second);
    const double back = skytime_jd_from_local(&out, reading->base_offset_hours);
    jdlocal_check_days(row, back, jd);
}

/* One adjacent row: the instant delta seconds from a transition converts to
 * the reading the rule predicts, and at a whole hour the offset the fields
 * imply is the side the instant sits on. */
static void run_jd_local_adjacent(const struct JdLocalTransition *transition,
                                  int spring, int delta_seconds) {
    const int month = spring ? transition->spring_month : transition->fall_month;
    const int day = spring ? transition->spring_day : transition->fall_day;
    const double jd =
        skytime_jd_from_utc(transition->year, month, day,
                            jd_local_transition_utc_hour(spring), 0, 0)
        + (double)delta_seconds / 86400.0;
    struct sky_local_time out;
    sky_local_time_from_jd(jd, -5.0f, &out);
    int expected[6];
    jd_local_expected_reading(transition, spring, delta_seconds, expected);
    char row[96];
    snprintf(row, sizeof(row), "jd-to-local adjacent year %d kind %s side %s delta %d",
             transition->year, spring ? "spring" : "fall",
             delta_seconds < 0 ? "before" : "after", delta_seconds);
    printf("jd-to-local adjacent year %d kind %s side %s delta %d jd %.12f "
           "fields %d-%d-%d %d:%d:%d offset %.1f\n",
           transition->year, spring ? "spring" : "fall",
           delta_seconds < 0 ? "before" : "after", delta_seconds, jd,
           out.year, out.month, out.day, out.hour, out.minute, out.second,
           (double)sky_us_eastern_offset_hours(&out));
    static const char *const field_names[6] = {"year", "month", "day", "hour",
                                               "minute", "second"};
    const int got[6] = {out.year, out.month, out.day, out.hour, out.minute,
                        out.second};
    for (int field = 0; field < 6; ++field) {
        jdlocal_check_field(row, field_names[field], got[field], expected[field]);
    }
    if (delta_seconds == -3600 || delta_seconds == 3600) {
        jdlocal_checks += 1;
        const float offset = sky_us_eastern_offset_hours(&out);
        const float wanted = jd_local_expected_offset(spring, delta_seconds);
        if (offset != wanted) {
            jdlocal_failures += 1;
            printf("FAIL field %s offset got %.1f expected %.1f band exact\n",
                   row, (double)offset, (double)wanted);
        }
    }
}

/* One clamp row: a DE421 bound JD, or the stuck instant the advance returns at
 * a bound, converts to the civil reading the rule names -- every field inside
 * its own range, no garbage -- and matches the reading derived for that bound.
 * The re-conversion identity runs only where the reading is inside the
 * 1900-2050 range skytime_jd_from_local accepts: the min bound reads 1899, a
 * day before the range opens, and that reading is checked against its derived
 * fields instead of being converted back. */
static void run_jd_local_clamp(const char *edge, double jd, const int expected[6]) {
    char row[96];
    snprintf(row, sizeof(row), "jd-to-local clamp %s", edge);
    struct sky_local_time out;
    sky_local_time_from_jd(jd, -5.0f, &out);
    printf("jd-to-local clamp %s jd %.12f fields %d-%d-%d %d:%d:%d\n", edge, jd,
           out.year, out.month, out.day, out.hour, out.minute, out.second);
    static const char *const field_names[6] = {"year", "month", "day", "hour",
                                               "minute", "second"};
    const int got[6] = {out.year, out.month, out.day, out.hour, out.minute,
                        out.second};
    for (int field = 0; field < 6; ++field) {
        jdlocal_check_field(row, field_names[field], got[field], expected[field]);
    }
    jdlocal_check_in_range(row, "month", out.month, 1, 12);
    jdlocal_check_in_range(row, "day", out.day, 1, 31);
    jdlocal_check_in_range(row, "hour", out.hour, 0, 23);
    jdlocal_check_in_range(row, "minute", out.minute, 0, 59);
    jdlocal_check_in_range(row, "second", out.second, 0, 59);
    if (out.year >= 1900) {
        struct sky_local_time in = {out.year, out.month, out.day, out.hour,
                                    out.minute, out.second};
        const double back = skytime_jd_from_local(&in, -5.0f);
        jdlocal_check_days(row, back, jd);
    }
}

/* The civil readings the two clamped bounds name at the site offset: the JD
 * 1900-01-01 00:00 UTC reads 1899-12-31 19:00 and the JD 2050-01-01 00:00 UTC
 * reads 2049-12-31 19:00, both standard time, no DST rule year in sight.
 * tests/test_sky_utc_c.py derives the same two readings from the Python
 * reference. */
static const int JD_LOCAL_MIN_READING[6] = {1899, 12, 31, 19, 0, 0};
static const int JD_LOCAL_MAX_READING[6] = {2049, 12, 31, 19, 0, 0};

static void run_jd_local_readout_checks(void) {
    for (size_t i = 0; i < sizeof(JD_LOCAL_ROUNDTRIPS) / sizeof(JD_LOCAL_ROUNDTRIPS[0]); ++i) {
        run_jd_local_roundtrip(&JD_LOCAL_ROUNDTRIPS[i]);
    }
    for (size_t t = 0; t < sizeof(JD_LOCAL_TRANSITIONS) / sizeof(JD_LOCAL_TRANSITIONS[0]); ++t) {
        for (int spring = 1; spring >= 0; --spring) {
            for (size_t d = 0; d < sizeof(JD_LOCAL_DELTAS) / sizeof(JD_LOCAL_DELTAS[0]); ++d) {
                run_jd_local_adjacent(&JD_LOCAL_TRANSITIONS[t], spring,
                                      JD_LOCAL_DELTAS[d]);
            }
        }
    }
    run_jd_local_clamp("edge min", JD_LOCAL_MIN_JD, JD_LOCAL_MIN_READING);
    run_jd_local_clamp("edge max", JD_LOCAL_MAX_JD, JD_LOCAL_MAX_READING);
    const double stuck =
        skytime_advance_jd(JD_LOCAL_MAX_JD, 3600.0f, 60.0f, JD_LOCAL_MIN_JD,
                           JD_LOCAL_MAX_JD);
    run_jd_local_clamp("stuck", stuck, JD_LOCAL_MAX_READING);
    printf("jd-to-local checks %d failures %d\n", jdlocal_checks, jdlocal_failures);
    total_checks += jdlocal_checks;
    total_failures += jdlocal_failures;
}

/* ---------------------------------------------------------------------------
 * The worst-error table: one row per committed quantity, sorted by how much of
 * its published band the worst observed error used, printed and written to
 * build/worst_errors.txt so a pass reports its margins and a failure reports
 * the same numbers next to its field list.
 * ------------------------------------------------------------------------- */

static double band_usage(const struct Quantity *quantity) {
    return (quantity->band > 0.0) ? (quantity->worst / quantity->band) : quantity->worst;
}

static int compare_by_band_usage(const void *left, const void *right) {
    const struct Quantity *a = *(const struct Quantity *const *)left;
    const struct Quantity *b = *(const struct Quantity *const *)right;
    const double usage_a = band_usage(a);
    const double usage_b = band_usage(b);
    if (usage_a > usage_b) {
        return -1;
    }
    if (usage_a < usage_b) {
        return 1;
    }
    return strcmp(a->field, b->field);
}

static void print_quantity_row(const struct Quantity *quantity) {
    printf("worst field %s kind %s error %.3e band %.1e band_used %.3f checks %d failures %d "
           "worst_at instant %s site %s body %s\n",
           quantity->field, quantity->relative ? "relative" : "absolute", quantity->worst,
           quantity->band, band_usage(quantity), quantity->checks, quantity->failures,
           quantity->worst_instant, quantity->worst_site, quantity->worst_body);
}

static int write_worst_error_report(const struct Quantity *const *ordered, int count) {
    FILE *report = fopen(WORST_ERROR_REPORT, "w");
    if (report == NULL) {
        fprintf(stderr, "harness: cannot write %s (run from the repository root, after "
                        "`make test-c` has created build/)\n", WORST_ERROR_REPORT);
        return 0;
    }

    fprintf(report, "model_version %s\n", SKY_VECTORS_MODEL_VERSION);
    fprintf(report, "checks %d failures %d\n", total_checks, total_failures);
    for (int i = 0; i < count; ++i) {
        const struct Quantity *quantity = ordered[i];
        fprintf(report,
                "worst field %s kind %s error %.3e band %.1e band_used %.3f checks %d failures %d "
                "worst_at instant %s site %s body %s\n",
                quantity->field, quantity->relative ? "relative" : "absolute", quantity->worst,
                quantity->band, band_usage(quantity), quantity->checks, quantity->failures,
                quantity->worst_instant, quantity->worst_site, quantity->worst_body);
    }
    fclose(report);
    printf("worst_errors_written %s\n", WORST_ERROR_REPORT);
    return 1;
}

int main(void) {
    printf("model_version %s\n", SKY_VECTORS_MODEL_VERSION);
    printf("harness %s: %d instants at %d sites: %d stars, sun, twilight, moon, %d planets\n",
           SKY_VECTORS_GENERATED_BY, INSTANT_COUNT, SITE_COUNT + 1, STAR_COUNT, PLANET_COUNT);
    printf("site beacon name %s lat %.6f lon %.6f elev %.6f\n", SKY_OBSERVER_NAME,
           SKY_OBSERVER_LATITUDE_DEGREES, SKY_OBSERVER_LONGITUDE_DEGREES,
           SKY_OBSERVER_ELEVATION_M);
    for (int site = 0; site < SITE_COUNT; ++site) {
        const SkySite *committed = &SKY_SITE_XCHECK_SITES[site];
        printf("site %s name cross-check lat %.6f lon %.6f elev %.6f\n", committed->key,
               committed->latitude_degrees, committed->longitude_degrees, committed->elevation_m);
    }

    const struct RunSite beacon = beacon_site();
    for (int instant = 0; instant < INSTANT_COUNT; ++instant) {
        run_instant(&beacon, instant);
    }
    for (int site = 0; site < SITE_COUNT; ++site) {
        const struct RunSite cross_check = cross_check_site(site);
        for (int instant = 0; instant < INSTANT_COUNT; ++instant) {
            run_instant(&cross_check, instant);
        }
    }

    print_kepler_diagnostics();

    run_speed_ladder_checks();

    run_jd_local_readout_checks();

    const struct Quantity *ordered[MAX_QUANTITIES];
    for (int i = 0; i < quantity_count; ++i) {
        ordered[i] = &quantities[i];
    }
    qsort(ordered, (size_t)quantity_count, sizeof(ordered[0]), compare_by_band_usage);

    printf("worst-error table (%d quantities, sorted by fraction of band used):\n", quantity_count);
    for (int i = 0; i < quantity_count; ++i) {
        print_quantity_row(ordered[i]);
    }

    printf("checks %d failures %d\n", total_checks, total_failures);
    const int written = write_worst_error_report(ordered, quantity_count);
    printf("result %s\n", (total_failures == 0 && written) ? "PASS" : "FAIL");

    if (total_failures != 0) {
        return 1;
    }
    return written ? 0 : 2;
}
